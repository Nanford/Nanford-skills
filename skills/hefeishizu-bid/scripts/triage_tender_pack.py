"""Inspect, classify and extract a shizu material plan from raw tender packages (stage 0A).

INPUT: one or more local files or folders provided by the tendering party (for example, a standalone
       tender PDF plus the raw package folder), often mixing the tender PDF, addenda/clarifications,
       drawing Q&A, .18zhzb/.xls bills, control-price spreadsheets, Hefei standard tables
       (可调整价差人工和主要材料一览表, 扬尘污染防治费用和建筑工人实名制管理费用计算表),
       design specs/review replies, drawings (.dwg/.dxf/.pdf/图纸目录) and noise files
       (.bak, duplicate .zip, Thumbs.db, cover/title pages).
OUTPUT: JSON summary on stdout and optional triage-report.json + triage-report.md via --output-dir:
        - every file classified by role, shizu_use (which stage/chapter needs it) and extract_tier
          (core_extract / priority_drawing / reference_drawing / manual_review / redundant_boq /
          isolated / ignore);
        - drawings split into priority_drawings (图纸目录、设计总说明、总图、系统图) and
          reference_drawings (detailed plans kept in an index for on-demand lookup);
        - warnings for missing tender main text, unextracted archives, duplicate filenames and
          scanned PDFs (never silently dropped);
        - desensitized unit-project cost shares (%) computed in memory from control-price summaries
          (ZERO currency amounts are ever printed or saved, obeying B13);
        - ready-to-confirm material plan directly consumable by prepare_project.py --from-triage.
POS: Stage-0A intake & material-extraction planner for hefeishizu-bid. Strictly read-only on the
     user's raw files (R26). Never registers drawings without user confirmation (决策 2A): its output
     is presented to the user for confirmation before running prepare_project.py --from-triage.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from collections import Counter
from pathlib import Path


NOISE_SUFFIXES = {".bak", ".db", ".tmp", ".lnk", ".ds_store"}
ARCHIVE_SUFFIXES = {".zip", ".rar", ".7z"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
DRAWING_SUFFIXES = {".dwg", ".dxf"}
TABULAR_SUFFIXES = {".xls", ".xlsx"}
WORD_TEXT_SUFFIXES = {".docx", ".doc", ".txt", ".md"}
DOC_SUFFIXES = {".pdf", ".docx", ".doc", ".txt", ".md"}

NOISE_NAME = re.compile(r"(?:^thumbs\.db$|封面|扉页|~\$)", re.IGNORECASE)
HEFEI_LABOR_MAT = re.compile(r"可调整价差|人工和主要材料一览表|主材一览表")
HEFEI_DUST = re.compile(r"扬尘污染防治|扬尘防治|实名制管理费用")
ADDENDA_PAT = re.compile(r"补疑|补遗|答疑|澄清|更正")
CONTROL_PRICE_PAT = re.compile(r"最高投标限价|最高限价|控制价|招标控制价")
BOQ_PAT = re.compile(r"工程量清单|清单(?!.*(?:限价|控制价|危大))")
TENDER_MAIN_PAT = re.compile(r"招标文件|招标公告")
SPEC_PAT = re.compile(r"编制说明|总说明|危大|危险性较大|设备规格书|规格书|参考品牌|技术规范")
WORD_TECH_DOC_PAT = re.compile(
    r"设计总?说明|施工图.*说明|审图|审查意见|专家意见|危大|危险性较大|设备规格书|规格书|参考品牌|技术规范|编制说明|总说明"
)
DRAWING_DIR_PAT = re.compile(r"图纸|施工图|审图|建施|结施|电施|水施|暖施|智施|园建|弱电|景观|门卫")
DRAWING_FILE_PAT = re.compile(r"图纸目录|设计总?说明|审图.*意见|平面图|大样图|系统图|施工图")
PRIORITY_DRAWING_PAT = re.compile(
    r"图纸目录|设计总?说明|(?:建筑|结构|给排水|电气|暖通|弱电|智能化|工艺|景观|改造).*说明|"
    r"总平面|总图|施工范围|系统图|材料做法|主要设备表"
)
SKIP_SUMMARY_ROW = re.compile(r"^(?:合计|总计|小计|序号|单项工程名称|单位工程名称|汇总内容|注[:：]|第\d+页)")


def _path_text(path: Path, root: Path, prefix: str = "") -> tuple[str, str]:
    try:
        rel = path.relative_to(root).as_posix()
    except ValueError:
        rel = path.name
    if prefix:
        rel = f"{prefix}/{rel}" if rel != prefix else prefix
    return rel, path.name


def _archive_unpacked_sibling(path: Path) -> bool:
    """Check whether an archive already has an unpacked folder of the same stem beside it."""
    stem_dir = path.parent / path.stem
    if stem_dir.is_dir():
        return True
    # Also check if a sibling folder shares a long normalized prefix (e.g. "xxx.zip" vs "xxx")
    norm_stem = re.sub(r"\s+", "", path.stem)
    if len(norm_stem) >= 6:
        for sibling in path.parent.iterdir():
            if sibling.is_dir() and re.sub(r"\s+", "", sibling.name) == norm_stem:
                return True
    return False


def classify_detail(path: Path, root: Path) -> dict:
    """Return classification detail dict for a single file inside a raw tender package."""
    rel, name = _path_text(path, root)
    suffix = path.suffix.lower()
    parent_rel = path.parent.relative_to(root).as_posix() if path.is_relative_to(root) else ""
    if parent_rel == ".":
        parent_rel = ""

    def result(
        bucket: str,
        reason: str,
        shizu_use: str,
        extract_tier: str,
        drawing_tier: str | None = None,
        archive_unpacked: bool | None = None,
    ) -> dict:
        detail: dict = {
            "bucket": bucket,
            "reason": reason,
            "shizu_use": shizu_use,
            "extract_tier": extract_tier,
        }
        if drawing_tier is not None:
            detail["drawing_tier"] = drawing_tier
        if archive_unpacked is not None:
            detail["archive_unpacked"] = archive_unpacked
        return detail

    if suffix in ARCHIVE_SUFFIXES:
        unpacked = _archive_unpacked_sibling(path)
        reason = (
            "已解压的重复压缩包（同级已有同名目录，无需重复登记）"
            if unpacked
            else "压缩包（未发现同名解压目录，请核对包内是否有遗漏的招标文件或图纸）"
        )
        return result("ignored_noise", reason, "压缩归档文件（仅核对是否遗漏解压，不直接提取）", "ignore", archive_unpacked=unpacked)

    if suffix in NOISE_SUFFIXES or name.startswith("~$"):
        return result("ignored_noise", "临时/备份/系统噪声文件", "无关噪声，忽略", "ignore")

    if NOISE_NAME.search(name):
        return result("ignored_noise", "封面/扉页/临时文件（不参与正文提取）", "封面扉页噪声，忽略", "ignore")

    # 1. Hefei standard tables (highest specificity — must catch before generic control-price/BOQ)
    if HEFEI_LABOR_MAT.search(rel):
        return result(
            "hefei_tables",
            "合肥标配：可调整价差人工和主要材料一览表（提供总工日与主材基线，提取时剥离单价）",
            "第3章主要物资计划基线 + 第5章劳动力总工日与Q19校核（自动脱敏剥离单价）",
            "core_extract",
        )
    if HEFEI_DUST.search(rel):
        return result(
            "hefei_tables",
            "合肥标配：扬尘污染防治与实名制措施表（提供法定措施清单，提取时剥离费率金额）",
            "第9章文明施工与第10章施工总平面布置法定措施落位（自动脱敏剥离费率金额）",
            "core_extract",
        )

    # 2. .18zhzb standard XML BOQ
    if suffix == ".18zhzb":
        return result(
            "boq",
            "安徽 2018 清单标准 XML（优先采用：秒级解析、含智慧工地等级、天然无单价）",
            "阶段2工程类别 + 阶段3工程量/智慧工地等级 + 第2/3/4章施工方法与物资机械核心依据",
            "core_extract",
        )

    # 3. CAD drawings by suffix
    if suffix in DRAWING_SUFFIXES:
        is_priority = bool(PRIORITY_DRAWING_PAT.search(name))
        return result(
            "drawings",
            "高价值 CAD 图纸（设计说明/总图/系统图；由用户确认后按图纸登记）"
            if is_priority
            else "CAD 施工详图/平面图（纳入备查图纸索引，按需由用户确认补登）",
            "第1/2/10章工程概况、施工方法与总平面布置核心参考"
            if is_priority
            else "备查施工详图（写到对应部位或节点做法时按需调阅）",
            "priority_drawing" if is_priority else "reference_drawing",
            drawing_tier="priority" if is_priority else "reference",
        )

    # 4. Reference images (renderings / diagrams)
    if suffix in IMAGE_SUFFIXES:
        if DRAWING_DIR_PAT.search(parent_rel):
            return result("ignored_noise", "图纸目录内参考效果图/意向图素材", "仅作视觉参考，不参与文本提取", "ignore")
        return result("ignored_noise", "零散图片文件", "非文本素材，忽略", "ignore")

    # 5. Tender main document
    if TENDER_MAIN_PAT.search(name) and not ADDENDA_PAT.search(name) and suffix in DOC_SUFFIXES:
        return result(
            "tender_main",
            "招标文件主文本",
            "阶段2解标定轨核心（评分项、实质性要求、工期质量安全、格式与篇幅上限）",
            "core_extract",
        )

    # 6. Addenda / clarifications / Q&A (including 图纸答疑答复 Word/PDF!)
    if ADDENDA_PAT.search(rel) and suffix in DOC_SUFFIXES:
        return result(
            "addenda",
            "答疑/补疑/澄清文件（含图纸答疑答复，优先级高于招标文件正文）",
            "最高优先级依据（变更条款、现场限制、运距/利旧/检测等技术边界，覆盖正文）",
            "core_extract",
        )

    # 7. Spec notes / hazardous works / Word design notes / review opinion replies / equipment specs
    if SPEC_PAT.search(name) or (suffix in WORD_TEXT_SUFFIXES and WORD_TECH_DOC_PAT.search(rel)):
        if CONTROL_PRICE_PAT.search(name):
            return result(
                "control_price_isolated",
                "最高投标限价编制说明（含造价口径，严禁入施组素材池，防 B13）",
                "隔离不入正文（严防报价/造价口径泄露触发B13）",
                "isolated",
            )
        if suffix in WORD_TEXT_SUFFIXES:
            return result(
                "spec_notes",
                "技术说明/编制说明/危大清单/设计说明或审图答复（Word 文本，高价值施组素材）",
                "阶段3技术边界与重难点素材（供第1、2、6、7、10章施工方法与重难点阐述）",
                "core_extract",
            )
        # PDF spec file inside drawings folder: keep general design说明 PDF in priority drawings
        # (CAD-exported PDFs may be vector-stroked; registering as drawing avoids false R9 hard-stop)
        if DRAWING_DIR_PAT.search(parent_rel) and not re.search(r"规格书|危大|危险性较大|参考品牌|技术规范", name):
            return result(
                "drawings",
                "图纸目录内 PDF 设计总说明（高价值图纸，建议用户确认后优先按图纸登记）",
                "第1/2/6章设计做法、材料标准与构造要求核心来源",
                "priority_drawing",
                drawing_tier="priority",
            )
        return result(
            "spec_notes",
            "清单编制说明/危大清单/设备规格书（高价值技术边界）",
            "阶段3技术规格与重难点边界（供第2、3、6、7章；若为扫描件则单列人工核对）",
            "core_extract",
        )

    # 8. Drawing directory items (PDFs, drawing catalogs, tabular equipment lists)
    if DRAWING_DIR_PAT.search(parent_rel) or DRAWING_FILE_PAT.search(name):
        if suffix in TABULAR_SUFFIXES and "设备清单" in name:
            return result(
                "spec_notes",
                "图纸配套设备清单表格",
                "第2/3章主要设备与物资规格数量核对素材",
                "core_extract",
            )
        is_priority = bool(PRIORITY_DRAWING_PAT.search(name)) or (suffix in TABULAR_SUFFIXES and "目录" in name)
        return result(
            "drawings",
            "高价值图纸/图纸目录/设计说明（建议用户确认后优先按图纸登记）"
            if is_priority
            else "施工平面/立面/详图（纳入备查图纸索引，按需由用户确认补登）",
            "第1/2/10章工程范围、设计说明与总平面布置核心参考"
            if is_priority
            else "备查施工详图（写到对应部位或节点做法时按需调阅）",
            "priority_drawing" if is_priority else "reference_drawing",
            drawing_tier="priority" if is_priority else "reference",
        )

    # 9. Control price spreadsheets (strictly isolated to protect B13)
    if CONTROL_PRICE_PAT.search(rel) and suffix in TABULAR_SUFFIXES:
        return result(
            "control_price_isolated",
            "最高投标限价表格（仅用于后台计算脱敏专业占比，严禁入正文）",
            "隔离不入正文（仅内存中算单位工程占比%，零金额落盘，守B13）",
            "isolated",
        )

    # 10. BOQ spreadsheets
    if BOQ_PAT.search(rel) and suffix in TABULAR_SUFFIXES:
        return result(
            "boq",
            "工程量清单表格（如已有 .18zhzb 可优先用 .18zhzb 避免冗余）",
            "阶段2工程类别 + 阶段3工程量基线与第2/3章施工方法/物资计划依据",
            "core_extract",
        )

    # 11. Remaining tabular / doc files
    if suffix in TABULAR_SUFFIXES:
        return result(
            "boq",
            "表格文件（请确认是工程量清单还是控制价）",
            "待确认表格用途（清单入施组素材池，限价须隔离）",
            "core_extract",
        )
    if suffix in DOC_SUFFIXES:
        return result(
            "spec_notes",
            "其他说明文档（请确认是否纳入施组依据）",
            "待确认说明文档（有用则纳入施组技术依据）",
            "core_extract",
        )
    return result("ignored_noise", f"未识别扩展名（{suffix or '无'}）", "未识别格式，忽略", "ignore")


def classify_file(path: Path, root: Path) -> tuple[str, str]:
    """Return (bucket, reason) for a single file inside the raw tender folder."""
    detail = classify_detail(path, root)
    return detail["bucket"], detail["reason"]


def _to_float(val: object) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val) if val > 0 else None
    text = str(val or "").replace(",", "").strip()
    try:
        num = float(text)
        return num if num > 0 else None
    except ValueError:
        return None


def _extract_xls_unit_amounts(path: Path) -> list[tuple[str, float]]:
    """Read D.2 (单项工程最高投标限价汇总表) or D.3 unit names and amounts in memory ONLY.

    Amounts are immediately converted to percentages by the caller and never emitted.
    """
    if path.suffix.lower() != ".xls":
        return []
    try:
        xlrd = importlib.import_module("xlrd")
        book = xlrd.open_workbook(str(path), on_demand=True)
    except Exception:
        return []
    found: list[tuple[str, float]] = []
    try:
        for name in book.sheet_names():
            if "D.2" not in name and "单项工程" not in name:
                continue
            sheet = book.sheet_by_name(name)
            for row_idx in range(sheet.nrows):
                cells = [sheet.cell_value(row_idx, col_idx) for col_idx in range(min(sheet.ncols, 6))]
                texts = [str(c).strip() for c in cells if str(c).strip()]
                if len(texts) < 2 or SKIP_SUMMARY_ROW.match(texts[0]):
                    continue
                if re.fullmatch(r"\d+(?:\.\d+)?", texts[0]) and len(texts) >= 3:
                    unit_name = texts[1]
                    amount = _to_float(cells[2]) if len(cells) > 2 else _to_float(texts[2])
                    if amount is None:
                        amount = next((val for c in cells[2:] if (val := _to_float(c)) is not None), None)
                    if unit_name and amount and not SKIP_SUMMARY_ROW.match(unit_name):
                        found.append((unit_name, amount))
            if found:
                break
    finally:
        book.release_resources()
    return found


def compute_category_ratios(control_files: list[Path]) -> list[dict]:
    """Compute desensitized percentage shares (%) per unit project from control-price summaries.

    ZERO currency amounts are returned (B13 safe).
    """
    totals: dict[str, float] = {}
    for path in control_files:
        for unit_name, amount in _extract_xls_unit_amounts(path):
            totals[unit_name] = max(totals.get(unit_name, 0.0), amount)
    grand = sum(totals.values())
    if grand <= 0 or len(totals) < 1:
        return []
    ordered = sorted(totals.items(), key=lambda pair: -pair[1])
    return [{"unit": name, "share_pct": round(amount / grand * 100.0, 1)} for name, amount in ordered]


def _peek_pdf_scanned(path: Path) -> bool | None:
    if path.suffix.lower() != ".pdf":
        return None
    try:
        pypdf = importlib.import_module("pypdf")
        reader = pypdf.PdfReader(str(path))
        sample_pages = reader.pages[: min(3, len(reader.pages))]
        chars = sum(len(re.sub(r"\s+", "", page.extract_text() or "")) for page in sample_pages)
        return chars < 40
    except Exception:
        return None


def _collect_input_files(paths: list[Path]) -> tuple[list[Path], list[tuple[Path, Path, str]]]:
    """Resolve one or more files/folders into deduplicated (file_path, base_root, label_prefix) tuples."""
    resolved_roots: list[Path] = []
    seen_files: set[Path] = set()
    collected: list[tuple[Path, Path, str]] = []
    multi = len(paths) > 1

    for raw in paths:
        target = raw.expanduser().resolve()
        if not target.exists():
            raise FileNotFoundError(f"路径不存在: {target}")
        resolved_roots.append(target)
        if target.is_file():
            if target not in seen_files:
                seen_files.add(target)
                collected.append((target, target.parent, ""))
        else:
            prefix = target.name if multi else ""
            for item in sorted(p for p in target.rglob("*") if p.is_file()):
                if item not in seen_files:
                    seen_files.add(item)
                    collected.append((item, target, prefix))
    return resolved_roots, collected


def triage_inputs(paths: list[Path]) -> dict:
    """Scan one or more raw tender files/folders and produce a shizu material extraction plan."""
    if not paths:
        raise ValueError("至少需要提供一个招标文件或发标人资料目录路径")
    resolved_roots, file_tuples = _collect_input_files(paths)

    buckets: dict[str, list[dict]] = {
        "tender_main": [],
        "addenda": [],
        "boq": [],
        "hefei_tables": [],
        "spec_notes": [],
        "drawings": [],
        "control_price_isolated": [],
        "ignored_noise": [],
    }
    name_counter: Counter[str] = Counter()
    control_paths: list[Path] = []
    scanned_warnings: list[dict] = []
    archive_warnings: list[dict] = []

    for path, base, prefix in file_tuples:
        detail = classify_detail(path, base)
        bucket = detail["bucket"]
        rel, name = _path_text(path, base, prefix)
        entry: dict = {
            "path": str(path),
            "rel": rel,
            "name": name,
            "suffix": path.suffix.lower(),
            "reason": detail["reason"],
            "shizu_use": detail["shizu_use"],
            "extract_tier": detail["extract_tier"],
        }
        if "drawing_tier" in detail:
            entry["drawing_tier"] = detail["drawing_tier"]
        if detail.get("archive_unpacked") is False:
            archive_warnings.append({
                "path": str(path),
                "rel": rel,
                "note": "同级未发现同名解压目录，请核对压缩包内是否含招标文件、补疑或图纸",
            })
        if bucket in {"tender_main", "addenda", "spec_notes"} and path.suffix.lower() == ".pdf":
            if _peek_pdf_scanned(path) is True:
                entry["scanned_suspect"] = True
                entry["extract_tier"] = "manual_review"
                scanned_warnings.append({
                    "path": str(path),
                    "rel": rel,
                    "bucket": bucket,
                    "shizu_use": detail["shizu_use"],
                    "note": "前 3 页未提取到文字，疑似扫描件（暂不自动入 --tender 防 R9 硬停，请提供电子版/本机 OCR 或转人工核对）",
                })
        buckets[bucket].append(entry)
        if bucket != "ignored_noise":
            name_counter[name.lower()] += 1
        if bucket == "control_price_isolated":
            control_paths.append(path)

    duplicate_names = sorted(name for name, count in name_counter.items() if count > 1)
    has_18zhzb = any(item["suffix"] == ".18zhzb" for item in buckets["boq"])
    ratios = compute_category_ratios(control_paths)

    # Mark redundant .xls/.xlsx BOQ sheets when .18zhzb is present (keep them in buckets["boq"] for visibility)
    redundant_boq: list[dict] = []
    if has_18zhzb:
        for item in buckets["boq"]:
            if item["suffix"] != ".18zhzb":
                item["extract_tier"] = "redundant_boq"
                item["reason"] = "同包已有 .18zhzb 标准清单，此表格标为冗余备查（默认不重复抽离）"
                redundant_boq.append(item)

    recommended_tenders: list[str] = []
    core_materials: list[dict] = []
    manual_review: list[dict] = []

    for key in ("tender_main", "addenda", "hefei_tables", "spec_notes", "boq"):
        for item in buckets[key]:
            tier = item["extract_tier"]
            if tier == "core_extract":
                recommended_tenders.append(item["path"])
                core_materials.append({
                    "path": item["path"],
                    "rel": item["rel"],
                    "bucket": key,
                    "shizu_use": item["shizu_use"],
                })
            elif tier == "manual_review":
                manual_review.append({
                    "path": item["path"],
                    "rel": item["rel"],
                    "bucket": key,
                    "shizu_use": item["shizu_use"],
                    "reason": "疑似扫描件 PDF，需用户决定提供电子版、本机 OCR 或按需人工查图",
                })

    priority_drawings = [item for item in buckets["drawings"] if item.get("drawing_tier") == "priority"]
    reference_drawings = [item for item in buckets["drawings"] if item.get("drawing_tier") != "priority"]
    recommended_drawings = [item["path"] for item in buckets["drawings"]]

    missing_warnings: list[str] = []
    if not buckets["tender_main"]:
        missing_warnings.append(
            "未在扫描路径中发现招标文件主文本（发标人资料包常与招标文件 PDF 分开放置，请补充传入招标文件主文本路径）。"
        )
    if not buckets["addenda"]:
        missing_warnings.append("未发现补疑/答疑文件（如交易平台发布过答疑澄清，请一并补充）。")

    material_summary = {
        "core_extract": len(core_materials),
        "priority_drawings": len(priority_drawings),
        "reference_drawings": len(reference_drawings),
        "manual_review": len(manual_review),
        "redundant_boq": len(redundant_boq),
        "isolated": len(buckets["control_price_isolated"]),
        "ignored_noise": len(buckets["ignored_noise"]),
    }

    return {
        "root": str(resolved_roots[0]),
        "roots": [str(r) for r in resolved_roots],
        "total_files": len(file_tuples),
        "counts": {key: len(items) for key, items in buckets.items()},
        "material_summary": material_summary,
        "has_18zhzb": has_18zhzb,
        "duplicate_names": duplicate_names,
        "missing_warnings": missing_warnings,
        "archive_warnings": archive_warnings,
        "scanned_warnings": scanned_warnings,
        "unit_cost_ratios_pct": ratios,
        "buckets": buckets,
        "recommended_kickoff": {
            "tenders": recommended_tenders,
            "core_materials": core_materials,
            "priority_drawings": [item["path"] for item in priority_drawings],
            "reference_drawings": [item["path"] for item in reference_drawings],
            "drawings_for_user_confirm": recommended_drawings,
            "manual_review": manual_review,
            "redundant_boq": [item["path"] for item in redundant_boq],
            "note": (
                "1) core_materials/tenders 为建议直接抽离进施组素材池的高纯度文件（已优先 .18zhzb、过滤冗余 .xls 与噪声）；"
                "2) priority_drawings 为设计说明/图纸目录/总图等高价值图纸，reference_drawings 为其余详图索引，"
                "两类图纸均须经用户明确确认后才通过 --drawings-from-triage priority|all 或 --drawing 登记（决策 2A）；"
                "3) control_price_isolated 严禁抽离进施组正文来源（守 B13）。"
            ),
        },
    }


def triage_folder(root: Path) -> dict:
    """Backward-compatible single-path entry point."""
    return triage_inputs([root])


def render_markdown(report: dict) -> str:
    labels = {
        "tender_main": "A. 招标文件主文本（必抽离 → tender）",
        "addenda": "B. 答疑 / 补疑 / 图纸答疑（必抽离 → tender，优先级最高）",
        "boq": "C. 工程量清单（优先抽离 .18zhzb，同套 .xls 标为冗余备查）",
        "hefei_tables": "D. 合肥标配附表（必抽离 → tender，脱敏提取工日/主材/扬尘16项）",
        "spec_notes": "E. 技术说明 / 编制说明 / 危大清单 / 审图答复 / 规格书（必抽离 → tender）",
        "drawings": "F. 图纸资料（已分“优先图纸”与“备查详图”，须用户确认后按 --drawing 登记）",
        "control_price_isolated": "G. 最高投标限价（严格隔离，不抽离进正文，防 B13 报价泄露）",
        "ignored_noise": "H. 忽略的噪声 / 备份 / 封面扉页 / 参考图 / 压缩包",
    }
    summary = report.get("material_summary") or {}
    roots_display = "、".join(f"`{r}`" for r in report.get("roots") or [report["root"]])
    lines = [
        "# 招标工程包摸底与施组素材分拣报告（阶段 0A）",
        "",
        f"- 扫描范围：{roots_display}",
        f"- 文件总数：{report['total_files']} 个",
        f"- 含 `.18zhzb` 标准清单 XML：{'是（已设为优先清单源，自动跳过同套冗余 .xls）' if report['has_18zhzb'] else '否'}",
        "",
        "## 施组素材抽离概览",
        "",
        "| 分层 | 数量 | 处理方式 |",
        "|---|---:|---|",
        f"| 1. 必抽离核心施组素材 | {summary.get('core_extract', 0)} | 确认后自动登记为 `--tender` 并抽离进项目素材池 |",
        f"| 2. 高价值优先图纸（设计说明/目录/总图） | {summary.get('priority_drawings', 0)} | 建议用户确认后用 `--drawings-from-triage priority` 抽离 |",
        f"| 3. 备查施工详图（平面/立面/大样） | {summary.get('reference_drawings', 0)} | 默认收入《施组素材清单》图纸备查目录，按需补登 |",
        f"| 4. 待人工/OCR 核对（疑似扫描件） | {summary.get('manual_review', 0)} | 暂不自动入 `--tender` 防 R9 硬停，请确认处理方式 |",
        f"| 5. 同套冗余清单表格（已有 `.18zhzb`） | {summary.get('redundant_boq', 0)} | 不重复抽离，避免卡顿与重复项 |",
        f"| 6. 严格隔离（最高投标限价） | {summary.get('isolated', 0)} | 严禁入施组正文（守 B13）；仅后台算脱敏占比 |",
        f"| 7. 忽略噪声 / 压缩包 / 参考图 | {summary.get('ignored_noise', 0)} | 不抽离 |",
        "",
    ]
    if report.get("missing_warnings"):
        lines += ["## 缺失资料预警", ""]
        for msg in report["missing_warnings"]:
            lines.append(f"- {msg}")
        lines.append("")
    if report.get("archive_warnings"):
        lines += ["## 未解压压缩包提醒", ""]
        for item in report["archive_warnings"]:
            lines.append(f"- `{item['rel']}`：{item['note']}")
        lines.append("")
    if report.get("duplicate_names"):
        lines += [
            "## 同名文件预警",
            f"- 发现跨目录同名文件：`{'`、`'.join(report['duplicate_names'])}`（`prepare_project.py` 已自动加父目录前缀防覆盖，仍建议仅抽离必要版本）。",
            "",
        ]
    if report.get("scanned_warnings"):
        lines += ["## 疑似扫描件预警（待用户确认处理方式）", ""]
        for item in report["scanned_warnings"]:
            lines.append(f"- `{item['rel']}`（{item['bucket']}）：{item['note']}")
        lines.append("")
    if report.get("unit_cost_ratios_pct"):
        lines += [
            "## 单位工程造价占比参考（已脱敏，不含金额；阶段 2 辅助判定主类别 `project_category.main`）",
            "",
            "| 单位工程名称 | 占比（%） |",
            "|---|---:|",
            *[f"| {row['unit']} | {row['share_pct']:.1f}% |" for row in report["unit_cost_ratios_pct"]],
            "",
        ]

    # Actionable shizu material extraction table
    core_items = report.get("recommended_kickoff", {}).get("core_materials") or []
    lines += [f"## 建议抽离进施组素材池清单（共 {len(core_items)} 份核心文件）", ""]
    if core_items:
        lines += ["| 类别 | 相对路径 | 对施组的用途 |", "|---|---|---|"]
        for item in core_items:
            lines.append(f"| `{item['bucket']}` | `{item['rel']}` | {item['shizu_use']} |")
    else:
        lines.append("（无）")
    lines.append("")

    prio_drawings = [d for d in report["buckets"]["drawings"] if d.get("drawing_tier") == "priority"]
    ref_drawings = [d for d in report["buckets"]["drawings"] if d.get("drawing_tier") != "priority"]
    if prio_drawings or ref_drawings:
        lines += [
            f"## 图纸分层清单（优先图纸 {len(prio_drawings)} 份 / 备查详图 {len(ref_drawings)} 份）",
            "",
            "> 图纸必须经用户确认后才登记为 `--drawing`（决策 2A）。建议先确认抽离“优先图纸”，其余详图留作备查索引按需补登。",
            "",
        ]
        if prio_drawings:
            lines += ["### 优先图纸（设计说明 / 图纸目录 / 总图 / 系统图）", "", "| 相对路径 | 对施组的用途 |", "|---|---|"]
            for item in prio_drawings[:40]:
                lines.append(f"| `{item['rel']}` | {item['shizu_use']} |")
            if len(prio_drawings) > 40:
                lines.append(f"| …… | 其余 {len(prio_drawings) - 40} 份见 JSON 报告 |")
            lines.append("")
        if ref_drawings:
            lines += [f"### 备查施工详图（共 {len(ref_drawings)} 份，默认仅建索引不批量提取）", ""]
            for item in ref_drawings[:20]:
                lines.append(f"- `{item['rel']}`")
            if len(ref_drawings) > 20:
                lines.append(f"- …… 其余 {len(ref_drawings) - 20} 份完整索引已保存在 JSON 报告中")
            lines.append("")

    for key, title in labels.items():
        items = report["buckets"][key]
        lines += [f"## {title}（{len(items)} 个）", ""]
        if not items:
            lines += ["（无）", ""]
            continue
        lines += ["| 相对路径 | 抽离层级 | 说明 |", "|---|---|---|"]
        for item in items[:50]:
            flag = " **[疑似扫描件]**" if item.get("scanned_suspect") else ""
            lines.append(f"| `{item['rel']}` | `{item.get('extract_tier', '')}` | {item['reason']}{flag} |")
        if len(items) > 50:
            lines.append(f"| …… | — | 其余 {len(items) - 50} 个文件见 JSON 报告 |")
        lines.append("")

    lines += [
        "## 下一步确认与一键抽离建项目",
        "",
        "请用户核对以上分类与抽离清单（尤其核对缺失资料预警、未解压压缩包、扫描件及哪些图纸确认按图纸登记），确认后运行：",
        "",
        "```powershell",
        'python -X utf8 "<skill目录>/scripts/prepare_project.py" --root <工作区根目录> --project-name "<封面上的项目名称>" `',
        "  --from-triage <triage-report.json> [--drawings-from-triage priority|all] [--tender <补充招标文件>] [--format-preset F2]",
        "```",
        "",
    ]
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="只读扫描发标人原始资料包（支持多个文件或目录），按对施组的用途分类分级，并生成可直接用于建项目抽离素材的分拣报告。"
    )
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="发标人资料目录或单个文件（如同时传入招标文件 PDF 与资料文件夹），可传多个。",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="可选：把 triage-report.json 与 triage-report.md 写到该目录（供用户审阅及 prepare_project.py --from-triage 使用）。",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        report = triage_inputs(args.paths)
    except (OSError, ValueError) as exc:
        print(f"分拣失败: {exc}", file=sys.stderr)
        return 2
    if args.output_dir is not None:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "triage-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (args.output_dir / "triage-report.md").write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
