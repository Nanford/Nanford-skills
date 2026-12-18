"""按工程分别检索图纸与配图条款，生成本地选图清单。"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
from zipfile import BadZipFile

from visual_routes import ROUTES
from finishes import finishes

# 以工程目录为边界，避免把历史成稿、回归副本或另一次输出重复计入。
IGNORE = {"outputs", "bid-projects", "shizu-projects", "skill更新", "最终交付文件",
          "__pycache__", "_img", "node_modules"}
CHANGE = r"答疑|补疑|补遗|澄清|更正|答复"
TENDER = r"招标文件|招标正文|投标人须知|评标办法"
DRAW = r"图纸|施工图|建施|结施|平面图|剖面图|立面图|详图|大样图|断面图|改造图|设计图|已替换"
AUX = r"计算书|勘察|试验报告|设计说明|设计总说明|规格书|初步设计|概算|编制说明|审查意见"
CLAUSE = re.compile(
    r"暗标|单黑|单色|黑白|彩色|图表图片|图片大小|图表用纸|页面数量|(?:不超过|不得超过|最多)\d+页"
    r"|施工总平面(?:布置)?图|招标范围|不计入|不在.{0,8}范围|取消(?!其|投标|中标|资格)|替换图纸|以.{1,18}为准|不在本次"
)
EXT = {".dwg", ".dxf", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".zip", ".rar", ".7z"}


def skip(name):
    return name.startswith((".", "~$", "回归-")) or name.casefold() in IGNORE


def sources(root, destination):
    def fail(exc):
        raise exc

    for base, dirs, files in os.walk(root, onerror=fail):
        here = Path(base)
        dirs[:] = sorted(d for d in dirs if not skip(d) and not (here/d).is_symlink()
                         and (here/d).resolve() != destination and (here/d).resolve().is_relative_to(root))
        for name in sorted(files):
            p = here/name
            if ((p.suffix.lower() in EXT or name.casefold() == "schedule-plan.json")
                    and not skip(name) and not p.is_symlink()):
                yield p


def role(path):
    name, ext = path.stem, path.suffix.lower()
    if path.name.casefold() == "schedule-plan.json":
        return "施组进度候选"
    if ext in (".zip", ".rar", ".7z"):
        return "压缩包未展开"
    if ext in (".xls", ".xlsx"):
        return "表格待核"
    # 独立的目录、封面和图框保留路径供对版，不能单凭这些文件启动选图。
    if ext in (".pdf", ".dwg", ".dxf") and re.search(
            r"图纸目录|图框|封面|(?:^|[-、_\s])目录(?:\d+|_A\d)?$|^底图$|^BASE$|^A[0-4](?:\+\d+(?:\.\d+)?)?$", name, re.I):
        return "目录、底图与图框"
    if ext in (".dwg", ".dxf"):
        return "图纸候选"
    if re.search(CHANGE, name) or re.search(r"^(?:\d+[-、 ]*)?(?:答疑|补疑|补遗)$", path.parent.name):
        return "答疑补遗"
    if re.search(TENDER, name):
        return "招标条款"
    if re.search(AUX, name) or "岩土勘察" in str(path.parent):
        return "说明与核对资料"
    if ext == ".pdf" and re.search(DRAW+"|图册|合册", str(path)):
        return "图纸候选"
    return "其他待辨"


def evidence(path, category):
    """只提取定位线索。保留勾选项、上下文和物理页，避免把模板当作要求。"""
    hits = []

    def extract(location, text):
        value = re.sub(r"\s+", "", text)
        end = 0
        for m in CLAUSE.finditer(value):
            if m.start() < end:
                continue
            end = m.end()+145
            hits.append({"location": location, "context": value[max(0, m.start()-65):end]})

    if path.suffix.lower() == ".docx":
        from docx import Document
        from docx.opc.exceptions import PackageNotFoundError
        try:
            doc = Document(path)
        except PackageNotFoundError as exc:
            raise ValueError("DOCX 文件损坏或无法打开") from exc
        paras = [p.text for p in doc.paragraphs]
        for i, para in enumerate(paras):
            if CLAUSE.search(re.sub(r"\s+", "", para)):
                # 补疑常把问、答及排除项分为相邻各段。
                start, stop = max(0, i-1), min(len(paras), i+2)
                extract(f"正文段{start+1}–{stop}", "｜".join(paras[start:stop]))
        for i, table in enumerate(doc.tables, 1):
            for j, row in enumerate(table.rows, 1):
                extract(f"表{i}行{j}", "｜".join(c.text for c in row.cells))
    elif path.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(path) as doc:
            if doc.needs_pass or not len(doc):
                raise ValueError("加密或空 PDF")
            # 有些招标正文只以项目名命名。其他资料只检查首页，不全文套用。
            first = doc[0].get_text()
            if category == "其他待辨":
                if not re.search(TENDER, re.sub(r"\s+", "", first)):
                    return category, hits
                category = "招标条款"
            extract("PDF 第1页", first)
            for n in range(1, len(doc)):
                extract(f"PDF 第{n+1}页", doc[n].get_text())
    return category, hits


def catalog(path):
    """从合册前几页提取分行的图号和图名。目录页不是目标图页。"""
    import pymupdf
    rows = []
    with pymupdf.open(path) as doc:
        for i in range(min(4, len(doc))):
            text = doc[i].get_text()
            if "图纸目录" not in re.sub(r"\s+", "", text):
                continue
            lines = [s.strip() for s in text.splitlines() if s.strip()]
            for number, name in zip(lines, lines[1:]):
                if (re.fullmatch(r"[A-Za-z]{1,6}[-－][\w~～、.-]*\d[\w~～、.-]*", number)
                        and re.search(r"[\u4e00-\u9fff]", name)):
                    rows.append({"catalog_page": i+1, "number": number, "title": name})
    return rows


def survey(root, destination, profile=None, building=None):
    files, issues, clues, books = [], [], [], {}
    for path in sources(root, destination):
        rel = path.relative_to(root)
        category, ext = role(rel), path.suffix.lower()
        # 文件编号和中文楼层名有时沿用不同版本，保留原文件，禁止自动改归楼层。
        conflict = re.search(r"(?:^|[_-])([1-9])F[-_].*?([一二三四五六七八九])层", path.stem, re.I)
        if conflict and int(conflict[1]) != "一二三四五六七八九".index(conflict[2])+1:
            issues.append(f"{rel} 楼层编号与中文图名不一致，需核对轴网、图内标题和图签")
        if category == "图纸候选" and ext == ".pdf" and re.search("已替换|分村|图册|合册|村施工图", str(rel)):
            try:
                books[rel.as_posix()] = catalog(path)
                if not books[rel.as_posix()]:
                    issues.append(f"{rel} 未解析到目录条目，查看目录页与图签")
            except (ImportError, OSError, ValueError, RuntimeError) as exc:
                issues.append(f"{rel} 未解析目录，{exc}")
        if (category in ("招标条款", "答疑补遗") or
                (category == "其他待辨" and ext == ".pdf" and len(rel.parts) == 1)):
            if ext == ".doc":
                issues.append(f"{rel} 为旧版 DOC，需本地打开核对")
            else:
                try:
                    category, matches = evidence(path, category)
                    clues.extend({"file": rel.as_posix(), **m} for m in matches)
                    if not matches and category != "其他待辨":
                        issues.append(f"{rel} 未命中条款，须查看原文或扫描页")
                except (ImportError, OSError, ValueError, RuntimeError, BadZipFile, KeyError) as exc:
                    issues.append(f"{rel} 未提取正文，{exc}")
        files.append({"path": rel.as_posix(), "role": category})
    drawings = [r["path"] for r in files if r["role"] == "图纸候选"]
    counts = Counter(Path(p).suffix.lower()[1:] for p in drawings)
    names = "\n".join(Path(r["path"]).stem for r in files
                      if r["role"] in ("图纸候选", "招标条款", "答疑补遗"))
    # 优先工程名与正式文件标题。普通专业图中夹有园建、排水等配套设计。
    primary = [root.name] + [Path(r["path"]).stem for r in files
                             if r["role"] in ("答疑补遗", "招标条款")]
    possible = [k for k, v in ROUTES.items() if re.search(v.cues, "\n".join(primary))]
    if not possible:
        possible = [k for k, v in ROUTES.items() if re.search(v.cues, names)]
    chosen = profile or (possible[0] if len(possible) == 1 else None)
    plans = []
    if not drawings:
        issues.append("未检出可读格式的图纸候选。核对附件、发图目录和替换图，暂停项目几何与现场复原。")
    elif chosen:
        for title, pattern in ROUTES[chosen].sheets:
            matches = []
            for d in drawings:
                # 池体建施、泵站电气均可能与目标专业同名，不能当作主体平剖面依据。
                if (chosen == "housing" and re.search("污水池|水池建筑|泵房", d)) or (
                        chosen == "farmland" and "电气" in d):
                    continue
                entries = [r for r in books.get(d, []) if re.search(pattern, r["title"])]
                if entries or re.search(pattern, Path(d).stem):
                    matches.append({"path": d, "entries": entries})
            plans.append({"subject": title, "sources": matches})
    else:
        issues.append("工程类型未唯一确定。核对标段后按专业选图，可用 --profile 指定。")
    if not any(r["role"] == "招标条款" for r in files):
        issues.append("未定位招标正文。暗标、颜色、页数和图注均待核。")
    materials = finishes(root, files, building, issues) if building is not None else []
    return {"project": root.name, "root": str(root), "profile": chosen, "suggestions": possible,
            "building": building, "finishes": materials,
            "counts": dict(counts), "files": files, "catalogs": books,
            "plans": plans, "clues": clues, "issues": issues}


def report(projects):
    lines = ["# 施工组织设计配图选题与核图索引", "",
             "仅供本地核读。候选按文件计数，单列可辨的封面、目录和图框，保留不同版次。每项选题须回查原图和有效补遗。",
             "PDF 使用物理页码。条款摘录只作定位，核实勾选状态、适用条件及是否为建议后再定版。", ""]
    for item in projects:
        key = item["profile"]
        title = ROUTES[key].title if key else "类型待核"
        counts = "、".join(f"{k.upper()} {v} 份" for k, v in sorted(item["counts"].items()))
        lines += [f"## {item['project']}", "", f"**{title}**　{counts or '暂无图纸候选'}", ""]
        calendars = [r["path"] for r in item["files"] if r["role"] == "施组进度候选"]
        if calendars:
            lines += ["### 场布取景日", "",
                      "对照正文、横道图和网络图选定同版进度计划，再用 plan_site.py --schedule 核对。"
                      "不同标段、试稿或备份不合并。", ""]
            lines += [f"- {p}" for p in calendars] + [""]
        if key:
            lines += [ROUTES[key].check, ""]
        lines.extend(f"- {issue}" for issue in item["issues"])
        if item.get("building"):
            lines += ["", f"### {item['building']} · 单体清单材料线索", "",
                      "仅列同名清单的名称和特征，行号按工作表从1起算。图纸仍按工程检索，须核实单体、版本与补疑。"]
            for book in item["finishes"]:
                lines += ["", book["file"], ""]
                for r in book["rows"]:
                    lines.append(f"- {r['sheet']} 第{r['row']}行　{r['name']}　{r['description']}")
        for plan in item["plans"]:
            refs = plan["sources"]
            lines += ["", f"### {plan['subject']}", ""]
            if refs:
                for ref in refs[:3]:
                    entries = "、".join(f"{r['number']} {r['title']}（目录第{r['catalog_page']}页）"
                                       for r in ref["entries"][:3])
                    lines.append(f"- {ref['path']}" + (f"　{entries}" if entries else ""))
                if len(refs) > 3:
                    lines.append(f"- 共 {len(refs)} 个文件候选，完整路径见本地索引。")
            else:
                lines.append("未检出对应图名，查合册目录和跨专业索引后再决定是否采用。")
        lines += ["", f"### 条款与答疑线索（{len(item['clues'])} 处）", ""]
        seen = set()
        for c in item["clues"]:
            if (re.search(r"暗标|不超过\d+页|不计入本次|替换图纸|图表图片|页面数量|不在本次范围|取消(?!其|投标|中标|资格)", c["context"])
                    and c["context"] not in seen):
                seen.add(c["context"])
                lines.append(f"- {c['file']} · {c['location']}　{c['context']}")
        lines += ["", "全部线索、待辨资料和表格路径见 survey.local.json。", ""]
    return "\n".join(lines)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--building", help="按完整单体名核查同名土建清单，如村民活动中心或1号楼")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--corpus", action="store_true", help="一级子目录各为一个独立工程")
    mode.add_argument("--profile", choices=tuple(ROUTES))
    args = cli.parse_args(argv)
    try:
        root, out = args.root.resolve(strict=True), args.out.resolve()
        if not root.is_dir() or out.exists():
            raise ValueError("须指定工程目录与尚不存在的输出目录")
        roots = [root]
        if args.corpus:
            if args.building is not None:
                raise ValueError("--building 仅用于单工程，不能跨工程汇总材料")
            roots = [p for p in sorted(root.iterdir()) if p.is_dir() and not p.is_symlink()
                     and not skip(p.name) and p.resolve().is_relative_to(root)]
        if not roots:
            raise ValueError("未找到项目子目录")
        projects = [survey(p, out, args.profile, args.building) for p in roots]
        out.mkdir(parents=True)
        (out/"survey.local.json").write_text(
            json.dumps(projects, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        (out/"plan.local.md").write_text(report(projects), encoding="utf-8")
        for p in projects:
            print(p["project"], p["profile"] or "待核", p["counts"], f"条款线索 {len(p['clues'])} 处")
    except (ValueError, OSError) as exc:
        cli.exit(2, f"未完成选图索引，{exc}\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
