"""Read the layout of a reference 施组 before following it (R16 的例外, 2026-12-16 用户定).

用户提供参考施组（响应样本）、想照它的版式排时，先用本脚本解析它的排版风格：每页字数、图片张数和宽度、
正文有多少放在表格里、是否整节带框（满版大表、窄标签列、通栏标题条）、颜色、目录位置、图题写法，
再按解析结果给出建议（打开“整节带框”、组图一排几张、目录排封面下方等），由用户确认后改格式、排篇幅。
只出统计数字，不摘录样本的正文、项目名称和数字（样本只参考结构与版式，R25、Q10）。配色按用户定用本 Skill
自己的浅色，参考施组的颜色只列出来备查。

INPUT: --project <项目目录>（读 project-state.json 里登记为 sample 的响应样本，PDF 或 DOCX），或直接给一个
       PDF/DOCX 文件；可选 --output-dir。
OUTPUT: <项目>/analysis/reference-layout.json 和 analysis/参考版式.md（单文件模式写到 --output-dir，默认文件旁），
        stdout 打印 JSON 摘要。pdf_layout()、docx_layout()、layout_suggestions() 供测试调用。
POS: 阶段 0（开工时登记了样本）或开工后补登样本时运行（stage-0-init.md 第二节）；结果供阶段 0/2 改格式、
     阶段 4 排篇幅和配图参考。不改项目状态，不是门禁。
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

CM_PER_PT = 2.54 / 72
MIN_IMAGE_CM = 1.5  # 更小的是图标、印章
WATERMARK_SIZE_RATIO = 2.0  # 字号超过正文这么多倍的算水印或封面大字，不计入每页字数
FULL_TABLE_SHARE = 0.5  # 一页上表格占版心面积超过这个比例，算满版大表
FRAMED_TEXT_SHARE = 0.5  # 正文一半以上在表格里，且有窄标签列或通栏标题条，算整节带框【推断】
LABEL_COLUMN_MAX_CM = 2.5
TITLE_BAR_MAX_CM = 1.3
LIGHT_FILL_MIN = 0.80  # 底纹三色都不低于这个值算浅色
CAPTION_GAP_PT = 28  # 图下方这么近的一行文字当图名
NUMBERED_CAPTION = re.compile(r"^图\s*[\d一二三四五六七八九十]")
WIDTH_BUCKETS = ((5.0, "约 4 厘米（一排四张）"), (7.0, "约 6 厘米（一排三张）"), (10.5, "约 8 厘米（一排两张）"),
                 (99.0, "接近整宽"))


def hex_color(rgb: tuple) -> str:
    return "".join(f"{round(channel * 255):02X}" for channel in rgb[:3])


def width_bucket(width_cm: float) -> str:
    return next(label for limit, label in WIDTH_BUCKETS if width_cm <= limit)


def widths_text(buckets: dict) -> str:
    """按宽度从小到大写：约 4 厘米（一排四张）89 张、……"""
    order = [label for _, label in WIDTH_BUCKETS]
    return "、".join(f"{label} {buckets[label]} 张" for label in order if buckets.get(label)) or "—"


# ---------- PDF ----------

def _spans(page) -> list[dict]:
    return [span for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])
            for span in line["spans"] if span["text"].strip()]


def _body_size(pages_spans: list[list[dict]]) -> float | None:
    sizes = Counter()
    for spans in pages_spans:
        for span in spans:
            sizes[round(span["size"], 1)] += len(span["text"].strip())
    return sizes.most_common(1)[0][0] if sizes else None


def _page_chars(spans: list[dict], body_size: float | None) -> int:
    limit = (body_size or 12) * WATERMARK_SIZE_RATIO
    return sum(len(re.sub(r"\s", "", span["text"])) for span in spans if span["size"] <= limit)


def _inside(box, outer) -> bool:
    x = (box[0] + box[2]) / 2
    y = (box[1] + box[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]


def _table_shapes(page, tables) -> dict:
    """满版大表、窄标签列、通栏标题条：整节带框的三个信号。"""
    area = page.rect.width * page.rect.height
    full = [table for table in tables if (table.bbox[2] - table.bbox[0]) * (table.bbox[3] - table.bbox[1]) > area * FULL_TABLE_SHARE * 0.6]
    label_columns = 0
    for table in full:
        firsts = [cell for cell in table.cells if cell and abs(cell[0] - table.bbox[0]) < 2]
        widths = [(cell[2] - cell[0]) * CM_PER_PT for cell in firsts]
        if widths and statistics.median(widths) <= LABEL_COLUMN_MAX_CM:
            label_columns += 1
    bars = 0
    for drawing in page.get_drawings():
        rect, fill = drawing.get("rect"), drawing.get("fill")
        if not rect or not fill or min(fill[:3]) > 0.985:
            continue
        for table in full:
            if rect.width >= (table.bbox[2] - table.bbox[0]) * 0.85 and rect.height * CM_PER_PT <= TITLE_BAR_MAX_CM:
                bars += 1
                break
    return {"full": len(full), "label_columns": label_columns, "title_bars": bars}


def _colours(page) -> tuple[Counter, Counter]:
    fills, strokes = Counter(), Counter()
    for drawing in page.get_drawings():
        if drawing.get("fill") and min(drawing["fill"][:3]) < 0.985:
            fills[hex_color(drawing["fill"])] += 1
        if drawing.get("color") and max(drawing["color"][:3]) - min(drawing["color"][:3]) > 0.1:
            strokes[hex_color(drawing["color"])] += 1
    return fills, strokes


def _captions(page, images: list) -> tuple[int, int]:
    """图下方最近的一行字当图名：返回 (编号的, 不编号的)。"""
    lines = [(line["bbox"], "".join(span["text"] for span in line["spans"]).strip())
             for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])]
    numbered = plain = 0
    for image in images:
        below = [(box[1] - image[3], text) for box, text in lines
                 if text and 0 <= box[1] - image[3] <= CAPTION_GAP_PT and box[0] < image[2] and box[2] > image[0]]
        if below:
            text = min(below)[1]
            numbered, plain = (numbered + 1, plain) if NUMBERED_CAPTION.match(text) else (numbered, plain + 1)
    return numbered, plain


def _pdf_page(page, body_size: float | None, spans: list[dict]) -> dict:
    tables = page.find_tables().tables
    images = [info["bbox"] for info in page.get_image_info()
              if (info["bbox"][2] - info["bbox"][0]) * CM_PER_PT >= MIN_IMAGE_CM]
    limit = (body_size or 12) * WATERMARK_SIZE_RATIO
    in_table = sum(len(re.sub(r"\s", "", span["text"])) for span in spans
                   if span["size"] <= limit and any(_inside(span["bbox"], table.bbox) for table in tables))
    fills, strokes = _colours(page)
    numbered, plain = _captions(page, images)
    text = re.sub(r"\s", "", page.get_text())
    return {"chars": _page_chars(spans, body_size), "table_chars": in_table,
            "image_widths": [round((box[2] - box[0]) * CM_PER_PT, 1) for box in images],
            "images_in_tables": sum(1 for box in images if any(_inside(box, table.bbox) for table in tables)),
            "shapes": _table_shapes(page, tables), "fills": fills, "strokes": strokes,
            "captions": (numbered, plain), "has_toc": "目录" in text}


def pdf_layout(path: Path) -> dict:
    import fitz  # PyMuPDF：只在解析 PDF 时载入

    with fitz.open(path) as document:
        pages_spans = [_spans(page) for page in document]
        body_size = _body_size(pages_spans)
        pages = [_pdf_page(page, body_size, spans) for page, spans in zip(document, pages_spans)]
    return summarize(path, pages, body_size, kind="pdf")


# ---------- DOCX ----------

def docx_layout(path: Path) -> dict:
    """DOCX 没有页的概念：不算每页字数，其余信号照 PDF 的口径。"""
    from docx import Document
    from docx.oxml.ns import qn

    document = Document(str(path))
    body = document.element.body
    chars = table_chars = 0
    sizes = Counter()
    for paragraph in body.iter(qn("w:p")):
        text = re.sub(r"\s", "", "".join(node.text or "" for node in paragraph.iter(qn("w:t"))))
        chars += len(text)
        if any(ancestor.tag == qn("w:tc") for ancestor in paragraph.iterancestors()):
            table_chars += len(text)
        for run in paragraph.iter(qn("w:r")):
            size = run.find(f"{qn('w:rPr')}/{qn('w:sz')}")
            if size is not None:
                sizes[int(size.get(qn("w:val"))) / 2] += len("".join(t.text or "" for t in run.iter(qn("w:t"))))
    widths = [round(int(extent.get("cx")) / 360000, 1) for extent in body.iter(qn("wp:extent"))
              if int(extent.get("cx")) / 360000 >= MIN_IMAGE_CM]
    in_tables = sum(1 for extent in body.iter(qn("wp:extent"))
                    if any(ancestor.tag == qn("w:tc") for ancestor in extent.iterancestors()))
    fills = Counter(shade.get(qn("w:fill")).upper() for shade in body.iter(qn("w:shd"))
                    if (shade.get(qn("w:fill")) or "auto").upper() not in {"AUTO", "FFFFFF"})
    label_columns = sum(1 for grid in body.iter(qn("w:tblGrid"))
                        if (cols := grid.findall(qn("w:gridCol"))) and len(cols) >= 2
                        and int(cols[0].get(qn("w:w"), "0")) / 567 <= LABEL_COLUMN_MAX_CM)
    page = {"chars": chars, "table_chars": table_chars, "image_widths": widths, "images_in_tables": in_tables,
            "shapes": {"full": 0, "label_columns": label_columns, "title_bars": 0}, "fills": fills,
            "strokes": Counter(), "captions": (0, 0),
            "has_toc": any("TOC" in (node.text or "") for node in body.iter(qn("w:instrText")))}
    return summarize(path, [page], sizes.most_common(1)[0][0] if sizes else None, kind="docx")


# ---------- 汇总和建议 ----------

def summarize(path: Path, pages: list[dict], body_size: float | None, *, kind: str) -> dict:
    chars = sum(page["chars"] for page in pages)
    widths = [width for page in pages for width in page["image_widths"]]
    fills, strokes = Counter(), Counter()
    for page in pages:
        fills.update(page["fills"])
        strokes.update(page["strokes"])
    shapes = {key: sum(page["shapes"][key] for page in pages) for key in ("full", "label_columns", "title_bars")}
    pdf = kind == "pdf"
    return {
        "file": path.name, "kind": kind, "pages": len(pages) if pdf else None,
        "chars_per_page": round(statistics.median(page["chars"] for page in pages[1:] or pages)) if pdf else None,
        "body_size_pt": body_size,
        "images": len(widths), "images_per_page": round(len(widths) / len(pages), 1) if pdf else None,
        "image_widths": dict(Counter(width_bucket(width) for width in widths)),
        "images_in_tables": sum(page["images_in_tables"] for page in pages),
        "table_text_share": round(sum(page["table_chars"] for page in pages) / chars, 2) if chars else 0.0,
        "full_page_tables": shapes["full"], "label_column_tables": shapes["label_columns"],
        "title_bars": shapes["title_bars"],
        "colour": bool(strokes) or any(min(int(code[i:i + 2], 16) for i in (0, 2, 4)) < 250 for code in fills),
        "fills": [code for code, _ in fills.most_common(4)], "strokes": [code for code, _ in strokes.most_common(3)],
        "numbered_captions": sum(page["captions"][0] for page in pages),
        "plain_captions": sum(page["captions"][1] for page in pages),
        "toc_on_first_page": bool(pdf and pages and pages[0]["has_toc"]),
    }


def framed_signal(sample: dict) -> bool:
    return sample["table_text_share"] >= FRAMED_TEXT_SHARE and bool(
        sample["label_column_tables"] or sample["title_bars"] or sample["full_page_tables"])


def layout_suggestions(sample: dict, capacity: int | None = None) -> list[str]:
    """按解析结果给建议；每条都要用户确认后才改格式或篇幅。"""
    notes = []
    if framed_signal(sample):
        notes.append(f"正文约 {sample['table_text_share']:.0%} 在表格里（满版大表 {sample['full_page_tables']} 张、窄标签列 "
                     f"{sample['label_column_tables']} 张、通栏标题条 {sample['title_bars']} 条），是整节带框的排法：用户确认照它排的，"
                     "用 render_format_sample.py --project <项目> --set 整节带框=是 出样张再确认（R16 的例外），各节按 "
                     "visual-layout.md 的 frame-start 写")
    else:
        notes.append(f"正文约 {sample['table_text_share']:.0%} 在表格里，不是整节带框的排法：照默认成段写（R16）")
    if sample["images_per_page"] is not None and sample["images"]:
        notes.append(f"配图约每页 {sample['images_per_page']} 张，宽度 {widths_text(sample['image_widths'])}，放在表格格子里的 "
                     f"{sample['images_in_tables']} 张：多数排成带组图题的组图（一排三四张），阶段 4 按这个密度排图")
    if sample["colour"]:
        notes.append(f"参考施组是彩色的（框线 {'、'.join(sample['strokes']) or '—'}，底纹 {'、'.join(sample['fills']) or '—'}）：配色按用户定用本 Skill "
                     "自己的浅色，不照搬；招标文件要求单黑色的以招标文件为准")
    if sample["toc_on_first_page"]:
        notes.append("目录排在封面那一页：招标文件没规定目录的，把 <!-- toc --> 写进 00-封面.md（目录只列章）")
    if sample["plain_captions"] > sample["numbered_captions"]:
        notes.append(f"图名多不编号（{sample['plain_captions']} 个短名、{sample['numbered_captions']} 个编号）：本 Skill 门禁要按章编号，"
                     "组图里每张图下写短名、整组一个编号图题")
    if sample["chars_per_page"] and capacity:
        notes.append(f"参考施组每页约 {sample['chars_per_page']} 字，本项目锁定格式满页约 {capacity} 字：照参考排时阶段 4 "
                     "按字少图多分篇幅，审阅稿计页校准")
    return notes


def render_markdown(result: dict) -> str:
    lines = ["# 参考施组版式解析", "", f"解析时间：{result['analyzed_at']}。只列统计，不摘录样本正文；"
             "每条建议都要用户确认后才改格式或篇幅。", ""]
    for sample in result["samples"]:
        lines += [f"## {sample['file']}", "", "| 指标 | 数值 |", "|---|---|"]
        for key, label in (("pages", "页数"), ("chars_per_page", "每页字数（中位数，不含封面）"), ("body_size_pt", "正文字号（磅）"),
                           ("images", "图片张数"), ("images_per_page", "每页图片"), ("image_widths", "图片宽度"),
                           ("images_in_tables", "放在表格里的图"), ("table_text_share", "表格里的文字占比"),
                           ("full_page_tables", "满版大表"), ("label_column_tables", "窄标签列的表"),
                           ("title_bars", "通栏标题条"), ("colour", "彩色"), ("toc_on_first_page", "目录在封面页"),
                           ("numbered_captions", "编号图题"), ("plain_captions", "不编号的图名")):
            value = widths_text(sample[key]) if key == "image_widths" else sample[key]
            lines.append(f"| {label} | {value if value is not None else '—'} |")
        lines += ["", "建议：", "", *[f"{n}. {note}" for n, note in enumerate(sample["suggestions"], 1)], ""]
    return "\n".join(lines)


def analyze_file(path: Path | str, capacity: int | None = None) -> dict:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        sample = pdf_layout(path)
    elif suffix == ".docx":
        sample = docx_layout(path)
    else:
        raise ValueError(f"只解析 PDF 和 DOCX 的参考施组：{path.name}")
    sample["framed"] = framed_signal(sample)
    sample["suggestions"] = layout_suggestions(sample, capacity)
    return sample


def project_samples(project_dir: Path) -> tuple[list[Path], int | None]:
    from docx_font_profiles import normalize_document_format
    from format_state import load_state
    from response_matrix import page_capacity

    state = load_state(project_dir)
    files = [project_dir / item["path"] for item in state.get("sources") or [] if item.get("kind") == "sample"]
    files = [path for path in files if path.suffix.lower() in {".pdf", ".docx"}]
    if not files:
        raise ValueError("项目里没有登记 PDF 或 DOCX 的参考施组：先 project_status.py --add-source <文件> --kind sample")
    record = state.get("document_format")
    return files, page_capacity(normalize_document_format(record)) if record else None


def write_outputs(samples: list[dict], output_dir: Path) -> dict:
    result = {"schema": "hfsz-reference-layout/1", "analyzed_at": datetime.now().isoformat(timespec="seconds"),
              "samples": samples}
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "reference-layout.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "参考版式.md").write_text(render_markdown(result), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="解析参考施组的版式，给出照它排的建议（R16 的例外）")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--project", type=Path, help="项目目录：解析登记为 sample 的参考施组")
    target.add_argument("file", nargs="?", type=Path, help="单个 PDF 或 DOCX")
    parser.add_argument("--output-dir", type=Path, help="单文件模式的输出目录，默认文件旁")
    args = parser.parse_args()
    try:
        if args.project:
            project = args.project.expanduser().resolve()
            files, capacity = project_samples(project)
            result = write_outputs([analyze_file(path, capacity) for path in files], project / "analysis")
        else:
            path = args.file.expanduser().resolve()
            result = write_outputs([analyze_file(path)], (args.output_dir or path.parent).expanduser().resolve())
    except (OSError, ValueError) as exc:
        print(f"参考版式解析失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps({sample["file"]: {"framed": sample["framed"], "suggestions": sample["suggestions"]}
                      for sample in result["samples"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
