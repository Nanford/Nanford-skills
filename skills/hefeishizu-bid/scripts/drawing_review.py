"""Build a drawing review from the sources explicitly registered as drawings (stage 1).

INPUT: stage-1 extraction entries, CAD layout/entity records and extracted PDF or table text.
OUTPUT: analysis/drawing-review.json and analysis/图纸核读清单.md, with source-located
        sheet checks, quantity clues, design excerpts and site constraints.
POS: called by extract_text.py; used to verify and select facts in stage 3.
     Sheet matches and excerpts are candidates. Geometry, revision selection and quantity takeoff require review.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path


REVIEW_JSON = "drawing-review.json"
REVIEW_MD = "图纸核读清单.md"
CATALOG = re.compile(r"图纸目录|图纸清单|DRAW(?:ING)?\s+(?:LIST|INDEX)", re.I)
DESIGN = re.compile(r"设计(?:总)?说明|设计总则|设计依据|技术(?:总)?说明")
NUMBER_TAGS = {"图号", "图纸编号", "图纸号", "图纸序号", "TH", "DRAWINGNO", "DRAWINGNUMBER", "DWGNO", "SHEETNO", "SHEETNUMBER"}
TITLE_TAGS = {"图名", "图纸名称", "TM", "DRAWINGTITLE", "SHEETTITLE"}
REVISION_TAGS = {"版本", "版次", "修订号", "REV", "REVISION"}
DRAWING_NUMBER = r"[\u4e00-\u9fffA-Z0-9]+(?:[-_./－—–][\u4e00-\u9fffA-Z0-9]+)*(?:\([A-Z0-9]+\)|（[A-Z0-9]+）)?"
LABEL_NUMBER = re.compile(r"(?:图纸编号|图纸号|图号|DRAWING\s+NO\.?|SHEET\s+NO\.?)\s*[:：]\s*(" + DRAWING_NUMBER + r")", re.I)
CATALOG_ROW = re.compile(r"^\s*\d+[.、]?\s+(" + DRAWING_NUMBER + r")\s+(\S.+)$", re.I)
SHEET_TOTAL = re.compile(r"(?:总张数|图纸张数)\s*[:：]?\s*(\d+)|共\s*(\d+)\s*张")
PAGE = re.compile(r"^--- (第 \d+ 页|工作表：.+) ---$")
QUANTITY = re.compile(
    r"(?:场地|场区|用地|建筑|占地|绿化|铺装|总平|分区|道路|基底|防水)(?:总|红线|设计)?面积|"
    r"工程量|结构尺寸|断面尺寸|截面尺寸|跨度|轴距|长度|宽度|厚度|管线规格|管径|"
    r"\b(?:DN|DE)\s*\d+|[ØΦφ]\s*\d+|\d+(?:\.\d+)?\s*[×xX]\s*\d+|\d\s*(?:m[²³]|㎡|㎥|平方米|立方米)", re.I)
DESIGN_TERMS = re.compile(
    r"混凝土(?:强度|等级)|抗震设防|钢筋(?:等级|保护层)|防水等级|耐火等级|"
    r"设计(?:压力|荷载|标高|强度|参数|流量|坡度|使用年限)|材料(?:要求|强度)|"
    r"焊缝等级|检验(?:标准|要求)|验收(?:标准|要求)|技术参数")
CONSTRAINTS = re.compile(
    r"周边(?:建筑|环境|道路)|既有(?:建筑|厂房|道路|管线|管道|设施|构筑物)|紧邻|相邻|红线|"
    r"地下管线|现状(?:管线|管道|高程|标高|道路|建筑)|迁改|管线保护|净距|"
    r"高程|标高|±\s*0\.0+|临设|临建|临时(?:设施|用地|道路|堆场|办公室|加工区|水电)|"
    r"材料堆场|施工出入口|进场路线|围挡|限高|限载|堆放|场地移交")
UNREADABLE_TEXT = re.compile(r"[\ufffd\u25a1\udc80-\udcff]")


def tag_key(text: str) -> str:
    return re.sub(r"[\s_-]+", "", text).upper()


def id_key(text: str) -> str:
    # For matching only. Keep the original callout, comparison never alters source strings.
    return text.strip().upper().translate(str.maketrans("－—–（）", "---()"))


def valid_number(text: str) -> bool:
    token = text.strip()
    return re.fullmatch(DRAWING_NUMBER, token, re.I) is not None and any(char.isdigit() for char in token)


def unique_strings(values) -> list[str]:
    return list(dict.fromkeys(value for value in values if value.strip()))


def text_sections(text: str) -> list[dict]:
    """Preserve page/worksheet boundaries of already extracted non-CAD drawings."""
    sections = []
    location, records = "提取文本", []
    for line_number, line in enumerate(text.split("\n"), 1):
        mark = PAGE.fullmatch(line)
        if mark:
            if records:
                sections.append({"location": location, "records": records, "issues": []})
            location, records = mark.group(1), []
        elif line.strip():
            records.append({"text": line, "line": line_number})
    if records:
        sections.append({"location": location, "records": records, "issues": []})
    return sections


def make_record(file: str, location: str, record: dict, number: str = "") -> dict:
    return {"file": file, "location": location, "drawing_number": number, **record}


def source_label(record: dict) -> str:
    pieces = [Path(record["file"]).name, record["location"]]
    if record.get("drawing_number"):
        pieces.append(f"图号 {record['drawing_number']}")
    if record.get("block"):
        pieces.append(f"块 {record['block']}")
    if record.get("handle"):
        pieces.append(f"DXF 图元 {record['handle']}")
    if record.get("insert"):
        pieces.append(f"块参照 {record['insert']}")
    if record.get("line"):
        pieces.append(f"提取文本第 {record['line']} 行")
    return " / ".join(pieces)


def catalog_rows(file: str, location: str, records: list[dict]) -> list[dict]:
    rows = []
    columns = {}
    for record in records:
        for line in record["text"].split("\n"):
            cells = line.split("\t")
            if len(cells) > 1:
                header = {tag_key(value): index for index, value in enumerate(cells)}
                headings = {name: next((header[key] for key in sorted(keys) if key in header), None)
                            for name, keys in (("drawing_number", NUMBER_TAGS), ("title", TITLE_TAGS),
                                               ("revision", REVISION_TAGS))}
                if headings["drawing_number"] is not None:
                    columns = {name: index for name, index in headings.items() if index is not None}
                    continue
            fields = {name: cells[index] for name, index in columns.items() if index < len(cells)}
            if not fields and (match := CATALOG_ROW.fullmatch(line)):
                fields = {"drawing_number": match[1], "title": match[2]}
            if valid_number(fields.get("drawing_number", "")):
                rows.append(make_record(file, location, {**record, "text": line, **fields}))
    return rows


def sheet_records(file: str, location: str, records: list[dict]) -> tuple[list[dict], list[str]]:
    """List explicit sheet IDs without assigning shared layout content to individual frames."""
    frames = defaultdict(list)
    for record in records:
        if record.get("type") == "ATTRIB" and not record["block"]:
            frames[record["insert"]].append(record)
    sheets, issues = [], []
    for frame in frames.values():
        values = [unique_strings(record["text"] for record in frame if tag_key(record["tag"]) in keys)
                  for keys in (NUMBER_TAGS, TITLE_TAGS, REVISION_TAGS)]
        numbers, titles, versions = values
        valid = [number for number in numbers if valid_number(number)]
        if not valid:
            continue
        if len(valid) != 1 or len(titles) > 1 or len(versions) > 1:
            issues.append(f"图签属性冲突，核对块参照 {frame[0]['insert']}")
        number = valid[0] if len(valid) == 1 else ""
        sheets.append(make_record(file, location, {"insert": frame[0]["insert"], "number_candidates": valid,
                                                    "title": titles[0] if len(titles) == 1 else "",
                                                    "revision": versions[0] if len(versions) == 1 else ""}, number))
    if not sheets:
        labels = [(record, match[1]) for record in records if record.get("type") != "ATTRIB"
                  for match in LABEL_NUMBER.finditer(record["text"]) if valid_number(match[1])]
        if len(labels) == 1:
            record, number = labels[0]
            locator = {key: record[key] for key in ("line", "handle", "block") if key in record}
            sheets.append(make_record(file, location, {"title": "", "revision": "", **locator}, number))
        else:
            sheets.append(make_record(file, location, {"title": "", "revision": "",
                                                        "number_candidates": unique_strings(value for _, value in labels)}))
            issues.append("未定位唯一图签图号，补核图名、图号及张数")
    elif len(sheets) > 1:
        issues.append("同一布局存在多个图签，工程量、说明及制约条件须按图框确认归属")
    return sheets, issues


def group_numbers(records: list[dict]) -> dict[str, list[dict]]:
    groups = defaultdict(list)
    for record in records:
        if number := record["drawing_number"]:
            groups[id_key(number)].append(record)
    return dict(groups)


def compare_directory(sheets: list[dict], directory: list[dict]) -> list[dict]:
    actual, expected = group_numbers(sheets), group_numbers(directory)
    results = []
    for key in dict.fromkeys([*expected, *actual]):
        listed, seen = expected.get(key, []), actual.get(key, [])
        issues = []
        if len(listed) > 1:
            issues.append("目录图号重复")
        if len(seen) > 1:
            issues.append("登记图件图号重复或同图多格式／多版")
        if not seen:
            issues.append("目录项尚未匹配已识别图签")
        if not listed and expected:
            issues.append("已识别图签未匹配已读目录项")
        if len(listed) == len(seen) == 1:
            for field, label in (("title", "图名"), ("revision", "版次")):
                if listed[0].get(field) and seen[0].get(field) and listed[0][field].strip() != seen[0][field].strip():
                    issues.append(f"{label}与目录不一致")
        status = "待复核" if issues else ("图号初步对应" if listed else "未取得可比对的目录")
        results.append({"drawing_number": (listed or seen)[0]["drawing_number"], "status": status,
                        "issues": issues, "directory": [source_label(item) for item in listed],
                        "directory_titles": unique_strings(item.get("title", "") for item in listed),
                        "directory_revisions": unique_strings(item.get("revision", "") for item in listed),
                        "sheets": [source_label(item) for item in seen]})
    return results


def build_review(drawings: list[tuple[dict, str, list[dict] | None]]) -> dict:
    review = {key: [] for key in ("files", "sheets", "directory", "declared_counts", "quantity_clues", "design_excerpts", "constraints", "review_items")}
    for entry, text, cad_layouts in drawings:
        file = entry["file"]
        review["files"].append({"file": file, "status": entry["status"]})
        file_name = Path(file).stem
        sections = cad_layouts if cad_layouts is not None else text_sections(text)
        if not sections or entry["status"] != "ok":
            issue = entry.get("reason") or "图纸可定位文字不足，按原图补核"
            review["review_items"].append({"file": file, "location": "整份文件", "issue": issue})
        for section in sections:
            location = section["location"]
            records = [record for record in section["records"] if not UNREADABLE_TEXT.search(record["text"])]
            issues = list(section["issues"])
            if len(records) != len(section["records"]):
                issues.append("出现缺字或乱码，核对字体、外部参照和原图文字")
            headings = file_name + " " + location
            # Labels in the original layout name, filename or an explicit heading provide context only.
            headings += " " + " ".join(record["text"].strip() for record in records
                                       if ("\n" not in record["text"] and len(record["text"].strip()) <= 24
                                           and not record["text"].lstrip().startswith(("参见", "详见", "见", "依据"))
                                           and (CATALOG.search(record["text"]) or DESIGN.search(record["text"]))))
            if CATALOG.search(headings):
                rows = catalog_rows(file, location, records)
                review["directory"].extend(rows)
                for record in records:
                    for match in SHEET_TOTAL.finditer(record["text"]):
                        count = int(match[1] or match[2])
                        review["declared_counts"].append(make_record(file, location, {**record, "count": count}))
                if not rows or cad_layouts is not None:
                    issues.append("按目录原图核对行列、总张数及未识别目录项")
            else:
                sheets, sheet_issues = sheet_records(file, location, records)
                review["sheets"].extend(sheets)
                issues.extend(sheet_issues)
                number = sheets[0]["drawing_number"] if len(sheets) == 1 else ""
                design_sheet = bool(DESIGN.search(headings) or
                                    (len(sheets) == 1 and DESIGN.search(sheets[0]["title"])))
                for record in records:
                    value = record["text"]
                    if not value.strip() or record.get("type") == "ATTRIB":
                        continue
                    item = make_record(file, location, record, number)
                    if QUANTITY.search(value) or (record.get("block", "").upper().startswith("*D")
                                                 and re.fullmatch(r"\s*[±+-]?\d+(?:\.\d+)?\s*", value)):
                        review["quantity_clues"].append(item)
                    if (design_sheet and not record.get("block", "").startswith("*")) or DESIGN_TERMS.search(value):
                        review["design_excerpts"].append(item)
                    if CONSTRAINTS.search(value):
                        review["constraints"].append(item)
            review["review_items"].extend({"file": file, "location": location, "issue": issue}
                                          for issue in dict.fromkeys(issues))
    actual = group_numbers(review["sheets"])
    review["summary"] = {"registered_files": len(review["files"]), "identified_sheet_records": sum(map(len, actual.values())),
                         "unique_numbers": len(actual), "recognized_directory_rows": len(review["directory"])}
    for item in review["declared_counts"]:
        rows = group_numbers([row for row in review["directory"]
                              if (row["file"], row["location"]) == (item["file"], item["location"])])
        if item["count"] != len(rows):
            review["review_items"].append({"file": item["file"], "location": item["location"],
                                           "issue": f"目录标示 {item['count']} 张，本段识别到 {len(rows)} 个目录图号，复核目录范围和漏读行"})
    review["number_checks"] = compare_directory(review["sheets"], review["directory"])
    return review


def md_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(
        "|", "\\|").replace("\t", " ⇥ ").replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ↵ ")


def render_review(review: dict) -> str:
    counts = review["summary"]
    lines = ["# 图纸核读清单", "",
             f"登记图纸文件 {counts['registered_files']} 份，识别到图号的图签或页 "
             f"{counts['identified_sheet_records']} 处，去重图号 {counts['unique_numbers']} 个，"
             f"识别到目录条目 {counts['recognized_directory_rows']} 条。",
             "核读范围为本次登记的图纸。实际张数、在用版次及未登记详图由人工对照发图目录确认。", "",
             "## 图纸清单与图号核对", "",
             "| 文件与位置 | 图号 | 图名 | 版次 |", "|---|---|---|---|"]
    for item in review["sheets"]:
        number = item["drawing_number"] or "待核 " + "、".join(item.get("number_candidates", []))
        lines.append("| " + " | ".join(map(md_cell, [source_label(item), number, item["title"], item["revision"]])) + " |")
    for item in review["declared_counts"]:
        lines.extend(["", f"目录明示 {item['count']} 张，见 {md_cell(source_label(item))}。"])
    lines += ["", "| 图号 | 核对结果 | 目录图名／版次 | 目录位置 | 图件位置 |", "|---|---|---|---|---|"]
    for item in review["number_checks"]:
        description = "／".join(filter(None, ["、".join(item["directory_titles"]),
                                               "、".join(item["directory_revisions"])]))
        cells = [item["drawing_number"], "；".join(item["issues"]) or item["status"], description,
                 "；".join(item["directory"]), "；".join(item["sheets"])]
        lines.append("| " + " | ".join(map(md_cell, cells)) + " |")
    for key, title, guidance in [
        ("quantity_clues", "工程量线索", "实测工程量以正式清单或经核实的原图计算依据为准。"),
        ("design_excerpts", "设计说明原文", "报告 JSON 保留提取段落的字符和换行，逐字对图后再引用。"),
        ("constraints", "现场制约条件", "核实既有设施、标高和临设位置及其约束范围。"),
    ]:
        lines += ["", f"## {title}", "", guidance, "", "| 出处 | 提取内容 |", "|---|---|"]
        for item in review[key]:
            lines.append(f"| {md_cell(source_label(item))} | {md_cell(item['text'])} |")
        if not review[key]:
            lines.append("| 待核 | 未自动识别，查阅原图 |")
    lines += ["", "## 待人工复核", ""]
    if not review["directory"]:
        lines.append("- 未识别到可比对的图纸目录，按发图目录补核。")
    for item in review["review_items"]:
        lines.append(f"- {md_cell(source_label(item))}。{md_cell(item['issue'])}")
    return "\n".join(lines) + "\n"


def write_review(directory: Path, drawings: list[tuple[dict, str, list[dict] | None]]) -> None:
    if not drawings:
        for name in (REVIEW_JSON, REVIEW_MD):
            (directory / name).unlink(missing_ok=True)
        return
    review = build_review(drawings)
    (directory / REVIEW_JSON).write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    (directory / REVIEW_MD).write_text(render_review(review), encoding="utf-8")
