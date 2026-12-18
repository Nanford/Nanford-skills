"""本地核图。记录来源和页码，区分图签、模型空间文字与轮廓候选。"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from dxf_outline import inspect, layer_role


def checksum(path):
    digest = sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


def converter_path(explicit):
    if explicit:
        path = explicit.resolve()
        if not path.is_file():
            raise ValueError("指定的 ODA File Converter 不存在")
        return path
    base = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "ODA"
    for path in sorted(base.glob("ODAFileConverter */ODAFileConverter.exe"), reverse=True):
        if path.is_file():
            return path.resolve()
    raise ValueError("未找到本地 ODA File Converter。用 --oda 指定程序或用 CAD 另存 ASCII DXF 副本")


def convert_dwg(source, folder, oda):
    # 转换器按目录工作。仅送入指定副本，隔离同名图、外参和原目录。
    incoming, outgoing = folder/"in", folder/"converted"
    incoming.mkdir()
    outgoing.mkdir()
    copy = incoming/"drawing.dwg"
    shutil.copyfile(source, copy)
    startup = None
    if os.name == "nt":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
    result = subprocess.run([converter_path(oda), incoming, outgoing, "ACAD2018", "DXF",
                             "0", "0", copy.name], cwd=folder, startupinfo=startup,
                            capture_output=True, timeout=180)
    drawing = outgoing/"drawing.dxf"
    if result.returncode or not drawing.is_file() or not drawing.stat().st_size:
        raise ValueError(f"本地转换失败（退出码 {result.returncode}），请在 CAD 中另存 DXF 副本")
    return drawing, checksum(copy)


def cad_index(path, keyword):
    notes = []
    scan = inspect(path, notes=notes)
    layers, issues, candidates, conflicts = Counter(), Counter(), [], Counter()
    for row in scan.pop("candidates"):
        if "issue" in row:
            issues[row["issue"]] += 1
            continue
        points = row["outline_xy"]
        xs, ys = zip(*points)
        layers[row["layer"]] += 1
        role = layer_role(row["layer"])
        if role:
            conflicts[role] += 1
        candidates.append({"layer": row["layer"], "handle": row["handle"], "vertices": len(points),
                           "excluded_from_massing": role,
                           "bbox_native": [min(xs), min(ys), max(xs), max(ys)]})
    counts = scan["entity_counts"]
    flags = []
    if scan["unit"] is None:
        flags.append("单位不明，先看图签并用已知尺寸校尺")
    if counts.get("INSERT"):
        flags.append(f"模型空间有{counts['INSERT']}处块引用，另核块内实体、缩放、旋转与外参")
    if counts.get("POLYLINE"):
        flags.append("含旧式多段线，当前不展开，必要时单独导出轻量多段线")
    if conflicts:
        flags.append("含不宜拉伸为楼体的图层，已单列，仍保留索引")
    remaining = len(candidates)-sum(conflicts.values())
    if not remaining:
        flags.append("无可供选取的单体轮廓，核对图块、布局、外参或配套PDF，不能据此认定空图")
    elif remaining > 1:
        flags.append("多条轮廓待核，按图号、图层和句柄定位，禁止按面积或顺序默认选取")
    if any("\ufffd" in n["text"] for n in notes):
        flags.append("图中文字有解码异常，请对照原图核读")
    matches = [n for n in notes if not keyword or keyword.casefold() in n["text"].casefold()]
    return {**scan, "text_count": len(notes), "keyword": keyword, "texts": matches,
            "massing_exclusions": dict(conflicts), "outline_review_count": remaining,
            "review_flags": flags,
            "candidate_layers": dict(layers.most_common()), "excluded": dict(issues),
            "candidates": candidates}


def pdf_module():
    try:
        import pymupdf as pdf
    except ImportError as exc:
        raise ValueError("核读 PDF 需要 PyMuPDF，安装命令为 python -m pip install pymupdf") from exc
    return pdf


def pdf_search(path, keyword):
    """只返回实际物理页与原文线索，不从目录范围推算图页或覆盖图签。"""
    key = "".join(keyword.split()).casefold()
    if not key:
        raise ValueError("检索词不能为空")
    matches, blank, suspect = [], [], []
    with pdf_module().open(path) as doc:
        if doc.needs_pass or not len(doc):
            raise ValueError("加密或空 PDF")
        for i, page in enumerate(doc, 1):
            lines = ["".join(s.split()) for s in page.get_text().splitlines() if s.strip()]
            text = "".join(lines)
            if not text:
                blank.append(i)
                continue
            # CAD 常将字形写入私用区。保留检索线索，同时明确提示回看图签。
            if "\ufffd" in text or sum("\ue000" <= c <= "\uf8ff" for c in text)*10 >= len(text):
                suspect.append(i)
            pos = text.casefold().find(key)
            if pos < 0:
                continue
            # 同一册中目录图号、平剖面图号和钢筋图号可能不同。
            numbers = [s for s in lines if re.fullmatch(r"[A-Za-z]{1,8}[-－][\w~～、.-]*\d[\w~～、.-]*", s)]
            matches.append({"page": i, "catalog_hint": "图纸目录" in text,
                            "number_candidates": list(dict.fromkeys(numbers)),
                            "context": text[max(0, pos-35):pos+len(key)+80]})
        return {"keyword": keyword, "pages": len(doc), "matches": matches, "no_text_pages": blank,
                "suspect_text_pages": suspect,
                "review": "命中仅供定位。回看图签与版次，分清目录、平剖面及配筋图。空白文字层或乱码需人工看图。"}


def pdf_page(path, page_no, clip, gray, folder):
    pdf = pdf_module()
    left, top, right, bottom = clip
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("裁框按显示页左上角起算，须满足 0 ≤ 左 < 右 ≤ 1，0 ≤ 上 < 下 ≤ 1")
    with pdf.open(path) as doc:
        if doc.needs_pass or not 1 <= page_no <= len(doc):
            raise ValueError(f"PDF 加密或页码无效，共 {len(doc)} 页，页码从 1 开始")
        page = doc[page_no-1]
        w, h = page.rect.width, page.rect.height
        area = pdf.Rect(left*w, top*h, right*w, bottom*h)
        # 旋转图纸的文字坐标基于未旋转页面；渲染裁框基于阅读器显示方向。
        text = page.get_text(clip=area * page.derotation_matrix)
        zoom = min(4, 2600 / max(area.width, area.height))
        if min(area.width, area.height)*zoom < 2:
            raise ValueError("裁框太小，无法辨读")
        pix = page.get_pixmap(matrix=pdf.Matrix(zoom, zoom), clip=area,
                              colorspace=pdf.csGRAY if gray else pdf.csRGB, alpha=False)
        png = folder/"page.local.png"
        pix.save(png)
        return {"page": page_no, "pages": len(doc), "display_rotation": page.rotation,
                "clip_ltrb": clip, "grayscale": gray, "size_px": [pix.width, pix.height],
                "sha256_png": checksum(png), "text": text,
                "review": "逐项核图名、图号、版本、图签、图内印章与标注。提取文字可能为空或乱码。裁图未经脱敏审核。"}


def read(source, out, *, page=None, clip=None, gray=False, keyword=None, oda=None):
    source = source.resolve(strict=True)
    suffix = source.suffix.lower()
    if not source.is_file() or suffix not in (".pdf", ".dwg", ".dxf"):
        raise ValueError("仅支持单份 PDF、DWG 或 ASCII DXF")
    if out.exists():
        raise ValueError("输出目录已存在，请换用新目录")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent.resolve()) as tmp:
        work = Path(tmp)
        result = work/"result"
        result.mkdir()
        if suffix == ".pdf":
            if oda or (keyword is None) == (page is None) or (page is None and (clip or gray)):
                raise ValueError("PDF 使用 --keyword 检索或 --page 指定物理页，仅后者可裁图或转灰度")
            details = (pdf_search(source, keyword) if page is None else
                       pdf_page(source, page, clip or [0, 0, 1, 1], gray, result))
            digest = checksum(source)
        else:
            if clip or page is not None or gray or (oda and suffix != ".dwg"):
                raise ValueError("页码、裁框和灰度仅用于 PDF，--oda 仅用于 DWG")
            if suffix == ".dwg":
                drawing, digest = convert_dwg(source, work, oda)
                drawing = drawing.rename(result/"drawing.dxf")
            else:
                drawing = source
            details = cad_index(drawing, keyword)
            if suffix == ".dxf":
                digest = details["sha256"]
            details["review"] = ("候选仅通过实体初筛。核对图框、洞口、构件、单位、图号和有效版次。"
                                 "未展开块、外参或代理对象，文字与坐标不自动关联。")
        record = {"source": str(source), "source_sha256": digest, "details": details}
        (result/"drawing.local.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        result.rename(out)
    return details


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--page", type=int, help="PDF 物理页，从 1 开始")
    cli.add_argument("--clip", type=float, nargs=4, metavar=("L", "T", "R", "B"))
    cli.add_argument("--gray", action="store_true", help="灰度核对 PDF 样张")
    cli.add_argument("--keyword", help="筛选 CAD 文字或检索整册 PDF 物理页")
    cli.add_argument("--oda", type=Path, help="可信本机 ODA File Converter 程序路径")
    args = cli.parse_args(argv)
    try:
        data = read(**vars(args))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        cli.exit(2, f"未完成核图材料提取，{exc}\n")
    print(f"本地待核材料已保存至 {args.out.resolve()}")
    if "matches" in data:
        print(f"命中 {len(data['matches'])}/{data['pages']} 页，无可提取文字 {len(data['no_text_pages'])} 页")
        if data["suspect_text_pages"]:
            print("文字编码待核页", data["suspect_text_pages"][:20])
        for row in data["matches"][:20]:
            print(row["page"], "目录线索" if row["catalog_hint"] else row["number_candidates"][:4],
                  row["context"])
    if "texts" in data:
        print(f"单位 {data['unit'] or '待核'}，轮廓候选 {len(data['candidates'])}，"
              f"文字命中 {len(data['texts'])}/{data['text_count']}")
        print(f"剔除干扰图层后仍有 {data['outline_review_count']} 条待核。", data["massing_exclusions"])
        for flag in data["review_flags"]:
            print(flag)
        for row in [r for r in data["texts"] if args.keyword or re.search(
                "平面|剖面|做法|大样|断面|详图|规划图", r["text"])][:10]:
            print(row["space"], row["handle"], row["text"][:72])
    print(data["review"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
