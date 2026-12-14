"""Create a hefeishizu-bid project workspace and register the four kickoff answers (stage 0).

迁移来源见 CHANGELOG《脚本来源》，按设计稿 v1 第十节改造：
开工五问改为开工四问（招标文件、响应样本、公司资源资料、成品格式）；生成范围固定为
施工组织设计 + 提交前清单，不再询问；项目画像和评审轨道留到阶段 2 判定；成品字体
升级为整套成品格式（预设 + 自定义字段），开工时直接出格式样张，用户确认后才锁定。

公司资料目录：建项目时按 templates/公司资料/ 生成 公司资料/ 和四个子目录（项目管理人员、机械设备、劳动力、
物资），每个目录一份说明，告诉用户这次投标的资料放哪、放什么；这个目录自动登记为公司资源（记相对路径，
项目整体搬走也能编目）。脚本不复制公司资料，资料由用户自己放进来；放在别处的用 --resources 原地登记。

INPUT: workspace root, project name, tender files (招标文件、补遗、工程量清单) — either passed directly
       via --tender/--drawing or loaded from a user-confirmed stage-0A triage report (--from-triage with
       optional --drawings-from-triage none|priority|all), optional response samples (R25), optional
       company resource paths (管理岗位与持证类别、机械设备、劳动力、主要物资), format preset code and
       字段=值 settings; templates/公司资料/ (说明文件); Word/WPS for the PDF sample; optional --plain-sample.
OUTPUT: shizu-projects/<project>-<date>/ with source/ (含 drawings/、response-samples/), analysis/,
        analysis/format/ (格式样张、确认卡), output/实施方案/, review/, 公司资料/ (四个子目录和说明);
        analysis/project-intake.md; when initialized via --from-triage, analysis/material-dossier.json
        and analysis/施组素材清单.md (material role map, desensitized unit-project cost shares %,
        reference drawing index, manual-review & isolated lists with zero amounts); project-state.json
        with stage 0 in progress, the kickoff format parked as format_review (not yet document_format),
        the sources list (path + kind) that stage 1 must extract, and the resources list (公司资料
        relative, other paths absolute, none copied) that stage 3 indexes. New projects require the
        verified PDF at delivery.
POS: stage-0B intake and material-extraction helper for hefeishizu-bid. Everything stays on the local
     disk (R26). Strictly enforces 决策 2A (drawings from triage are imported only when explicitly
     selected via --drawings-from-triage priority|all) and B13 (isolated control-price files are
     rejected from tender/drawing inputs).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

from docx_font_profiles import (
    FIELD_LABELS,
    apply_format_settings,
    load_catalog,
    parse_assignment,
    preset_format,
)
from format_state import save_state, with_blind_mode_defaults
from render_format_sample import custom_fields, propose_review


REQUIRED_DIRS = [
    "source",
    "source/drawings",
    "source/response-samples",
    "analysis",
    "analysis/extracted-text",
    "analysis/format",
    "output/实施方案",
    "review",
]
COMPANY_DIR = "公司资料"  # 子目录名是编目分类的关键词（index_materials.CATEGORY_RULES），改名要同步
COMPANY_TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / COMPANY_DIR
STAGE_COUNT = 9  # 阶段 0～8，见 SKILL.md 流程表
# 临时措辞（v2.0-dev）：第 3～5 步接入商务文件和定标部分后改写，改动范围全文搜“本版本暂不生成”。
SCOPE_TEXT = "施工组织设计 + 提交前清单，含完整 PDF（商务文件、报价和评定分离项目的定标部分由用户另行编制）"


def safe_project_slug(project_name: str) -> str:
    normalized = re.sub(r'[<>:"/\\|?*\r\n\t]+', "-", project_name).strip(" .-")
    return normalized or "未命名施组项目"


SAMPLE_FILE_EXTENSIONS = {".pdf", ".docx", ".doc", ".md", ".txt"}


def resolve_paths(paths: list[Path]) -> list[Path]:
    resolved = []
    for path in paths:
        real_path = path.expanduser().resolve()
        if not real_path.exists():
            raise FileNotFoundError(f"输入路径不存在: {real_path}")
        resolved.append(real_path)
    return resolved


def expand_sample_paths(paths: list[Path]) -> list[Path]:
    """支持将响应样本传入单文件或文件夹（递归展开 .pdf/.docx/.doc/.md/.txt，跳过临时文件）。"""
    expanded: list[Path] = []
    seen: set[Path] = set()
    for path in resolve_paths(paths):
        if path.is_file():
            if not path.name.startswith("~$") and path not in seen:
                seen.add(path)
                expanded.append(path)
            continue
        for child in sorted(path.rglob("*")):
            if child.is_file() and not child.name.startswith("~$") and child.suffix.lower() in SAMPLE_FILE_EXTENSIONS:
                real_child = child.resolve()
                if real_child not in seen:
                    seen.add(real_child)
                    expanded.append(real_child)
    return expanded


def unique_project_dir(root: Path, project_name: str) -> Path:
    base_dir = root / "shizu-projects" / f"{safe_project_slug(project_name)}-{datetime.now():%Y%m%d}"
    if not base_dir.exists():
        return base_dir
    for index in range(2, 100):
        candidate = Path(f"{base_dir}-{index:02d}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"项目目录已存在且无法生成唯一名称: {base_dir}")


def _unique_target(file_path: Path, target_dir: Path, used: set[str]) -> Path:
    """不同子目录下的同名文件（如清单与限价/附表同名 .xls）不能互相覆盖。"""
    name = file_path.name
    if name.lower() not in used and not (target_dir / name).exists():
        used.add(name.lower())
        return target_dir / name
    parent = safe_project_slug(file_path.parent.name)
    if parent:
        prefixed = f"{parent}__{name}"
        if prefixed.lower() not in used and not (target_dir / prefixed).exists():
            used.add(prefixed.lower())
            return target_dir / prefixed
    stem, suffix = file_path.stem, file_path.suffix
    for index in range(2, 1000):
        candidate = f"{stem}-{index}{suffix}"
        if candidate.lower() not in used and not (target_dir / candidate).exists():
            used.add(candidate.lower())
            return target_dir / candidate
    raise FileExistsError(f"同名来源文件过多，无法生成唯一文件名: {file_path}")


def copy_files(file_paths: list[Path], target_dir: Path) -> list[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    used: set[str] = set()
    for file_path in file_paths:
        if file_path.is_file():
            target = _unique_target(file_path, target_dir, used)
            shutil.copy2(file_path, target)
            copied.append(target)
        else:
            copied.append(file_path)
    return copied


def install_company_dir(project_dir: Path) -> Path:
    """按模板建 公司资料/ 和说明文件；已有的文件不覆盖，用户放进去的资料不会被动到。"""
    target_root = project_dir / COMPANY_DIR
    for template in sorted(COMPANY_TEMPLATE.rglob("*")):
        target = target_root / template.relative_to(COMPANY_TEMPLATE)
        if template.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(template, target)
    return target_root


def kickoff_format(preset: str | None, settings: dict, *, plain_sample: bool = False) -> dict:
    """先在建目录之前校验格式，非法值不留下半个项目。"""
    del plain_sample
    record = preset_format(preset)
    if settings:
        record = apply_format_settings(record, with_blind_mode_defaults(settings),
                                       f"开工所选，用户自定义（{date.today().isoformat()}）")
    return record


def path_lines(paths: list[Path], missing: str) -> list[str]:
    return [f"- `{path}`" for path in paths] if paths else [f"- {missing}"]


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen: set[Path] = set()
    ordered: list[Path] = []
    for path in paths:
        resolved = path.expanduser().resolve()
        if resolved not in seen:
            seen.add(resolved)
            ordered.append(resolved)
    return ordered


def load_triage_report(triage_path: Path) -> dict:
    path = triage_path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"分拣报告不存在: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"分拣报告不是有效 JSON: {path}（{exc}）") from exc
    if not isinstance(data, dict) or "buckets" not in data or "recommended_kickoff" not in data:
        raise ValueError(f"分拣报告缺少 buckets 或 recommended_kickoff 字段: {path}")
    return data


def _triage_selections(
    triage_data: dict,
    extra_tenders: list[Path],
    extra_drawings: list[Path],
    drawings_mode: str,
) -> tuple[list[Path], list[Path]]:
    """Combine triage-recommended files with explicit CLI overrides, rejecting isolated control prices (B13)."""
    isolated = {
        Path(item["path"]).expanduser().resolve()
        for item in (triage_data.get("buckets") or {}).get("control_price_isolated") or []
        if item.get("path")
    }
    rec = triage_data.get("recommended_kickoff") or {}
    triage_tenders = [Path(p) for p in (rec.get("tenders") or [])]
    if drawings_mode == "priority":
        triage_drawings = [Path(p) for p in (rec.get("priority_drawings") or [])]
    elif drawings_mode == "all":
        triage_drawings = [Path(p) for p in (rec.get("drawings_for_user_confirm") or [])]
    else:
        triage_drawings = []

    merged_tenders = _dedupe_paths([*triage_tenders, *extra_tenders])
    merged_drawings = _dedupe_paths([*triage_drawings, *extra_drawings])
    leaked = [p for p in (*merged_tenders, *merged_drawings) if p in isolated]
    if leaked:
        names = "、".join(p.name for p in leaked)
        raise ValueError(f"禁止将已隔离的最高投标限价文件登记为施组素材（守 B13）：{names}")
    return merged_tenders, merged_drawings


def write_material_dossier(
    project_dir: Path,
    project_name: str,
    triage_data: dict,
    tender_pairs: list[tuple[Path, Path]],
    drawing_pairs: list[tuple[Path, Path]],
    drawings_mode: str,
) -> tuple[Path, Path]:
    """Persist analysis/material-dossier.json and analysis/施组素材清单.md (zero amounts, B13 safe)."""
    buckets = triage_data.get("buckets") or {}
    meta_by_path: dict[Path, tuple[str, dict]] = {}
    for bucket_name, items in buckets.items():
        for item in items or []:
            raw = item.get("path")
            if raw:
                meta_by_path[Path(raw).expanduser().resolve()] = (bucket_name, item)

    extracted_tenders = []
    for orig, dest in tender_pairs:
        bucket_name, item = meta_by_path.get(orig, ("manual_added", {}))
        extracted_tenders.append({
            "project_path": project_relative(project_dir, dest),
            "original_rel": item.get("rel") or orig.name,
            "bucket": bucket_name,
            "shizu_use": item.get("shizu_use") or "用户补充登记的招标/依据文件",
        })

    extracted_drawing_origs = {orig for orig, _ in drawing_pairs}
    extracted_drawings = []
    for orig, dest in drawing_pairs:
        _, item = meta_by_path.get(orig, ("drawings", {}))
        extracted_drawings.append({
            "project_path": project_relative(project_dir, dest),
            "original_rel": item.get("rel") or orig.name,
            "drawing_tier": item.get("drawing_tier") or "user_declared",
            "shizu_use": item.get("shizu_use") or "用户声明的图纸",
        })

    reference_drawings = []
    for item in buckets.get("drawings") or []:
        raw = item.get("path")
        if not raw:
            continue
        resolved = Path(raw).expanduser().resolve()
        if resolved not in extracted_drawing_origs:
            reference_drawings.append({
                "path": str(resolved),
                "rel": item.get("rel") or resolved.name,
                "drawing_tier": item.get("drawing_tier") or "reference",
                "shizu_use": item.get("shizu_use") or "备查施工详图（需要时用 --add-source --kind drawing 按需补登）",
            })

    isolated_files = [
        {"rel": item.get("rel") or item.get("name", ""), "reason": item.get("reason", "最高投标限价隔离（守 B13）")}
        for item in buckets.get("control_price_isolated") or []
    ]
    manual_review = [
        {
            "rel": item.get("rel", ""),
            "bucket": item.get("bucket", ""),
            "shizu_use": item.get("shizu_use", ""),
            "reason": item.get("reason") or item.get("note", "疑似扫描件，需人工或本机 OCR 核对"),
        }
        for item in (triage_data.get("recommended_kickoff") or {}).get("manual_review") or []
    ]
    archive_warnings = [
        {"rel": item.get("rel", ""), "note": item.get("note", "")}
        for item in triage_data.get("archive_warnings") or []
    ]
    ratios = triage_data.get("unit_cost_ratios_pct") or []

    dossier = {
        "schema": "hfsz-material-dossier/1",
        "project_name": project_name,
        "source_roots": triage_data.get("roots") or ([triage_data["root"]] if triage_data.get("root") else []),
        "drawings_import_mode": drawings_mode,
        "has_18zhzb": bool(triage_data.get("has_18zhzb")),
        "unit_cost_ratios_pct": ratios,
        "extracted_tenders": extracted_tenders,
        "extracted_drawings": extracted_drawings,
        "reference_drawings": reference_drawings,
        "manual_review": manual_review,
        "archive_warnings": archive_warnings,
        "isolated_files": isolated_files,
    }

    json_path = project_dir / "analysis" / "material-dossier.json"
    json_path.write_text(json.dumps(dossier, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        f"# 施组素材清单（{project_name}）",
        "",
        f"> 由阶段 0A 资料包分拣结果经用户确认后抽离生成。仅保留对施工组织设计有用的素材，最高投标限价已严格隔离（零金额落盘，守 B13）。",
        "",
        f"- 已抽离核心依据（tender）：{len(extracted_tenders)} 份",
        f"- 已抽离优先/确认图纸（drawing）：{len(extracted_drawings)} 份（导入模式：`{drawings_mode}`）",
        f"- 备查图纸索引（未批量提取，按需补登）：{len(reference_drawings)} 份",
        f"- 待人工/OCR 核对（疑似扫描件）：{len(manual_review)} 份",
        f"- 已严格隔离（最高投标限价）：{len(isolated_files)} 份",
        "",
    ]
    if ratios:
        md_lines += [
            "## 单位工程造价占比参考（已脱敏，不含金额；供阶段 2 规则卡判定主类别）",
            "",
            "| 单位工程名称 | 占比（%） |",
            "|---|---:|",
            *[f"| {row['unit']} | {row['share_pct']:.1f}% |" for row in ratios],
            "",
        ]
    md_lines += ["## 一、已抽离的核心施组素材（阶段 1 提取，阶段 2/3 解标建卡）", ""]
    if extracted_tenders:
        md_lines += ["| 项目内路径 | 类别 | 对施组的用途 |", "|---|---|---|"]
        for item in extracted_tenders:
            md_lines.append(f"| `{item['project_path']}` | `{item['bucket']}` | {item['shizu_use']} |")
    else:
        md_lines.append("（无）")
    md_lines.append("")

    md_lines += ["## 二、已抽离的图纸素材（阶段 1 读文字，读不出时按图号人工看图）", ""]
    if extracted_drawings:
        md_lines += ["| 项目内路径 | 分层 | 对施组的用途 |", "|---|---|---|"]
        for item in extracted_drawings:
            md_lines.append(f"| `{item['project_path']}` | `{item['drawing_tier']}` | {item['shizu_use']} |")
    else:
        md_lines.append("（未在开工时抽离图纸；阶段 3/4/5 需要时可从下方备查目录按需补登）")
    md_lines.append("")

    if manual_review:
        md_lines += ["## 三、待人工/本机 OCR 核对清单（疑似扫描件）", "", "| 原始相对路径 | 类别 | 用途与处理建议 |", "|---|---|---|"]
        for item in manual_review:
            md_lines.append(f"| `{item['rel']}` | `{item['bucket']}` | {item['shizu_use']}（{item['reason']}） |")
        md_lines.append("")

    if archive_warnings:
        md_lines += ["## 四、未解压压缩包提醒", ""]
        for item in archive_warnings:
            md_lines.append(f"- `{item['rel']}`：{item['note']}")
        md_lines.append("")

    if reference_drawings:
        md_lines += [
            f"## 备查图纸总目录（共 {len(reference_drawings)} 份，按需补登）",
            "",
            "> 阶段 3/4/5 写到具体施工部位或节点大样需要查某张图时，运行 `project_status.py <项目目录> --add-source <图纸路径> --kind drawing` 精准补登，或直接人工看图记图号出处。",
            "",
        ]
        for item in reference_drawings[:100]:
            md_lines.append(f"- `{item['rel']}`")
        if len(reference_drawings) > 100:
            md_lines.append(f"- …… 其余 {len(reference_drawings) - 100} 份见 `analysis/material-dossier.json`")
        md_lines.append("")

    if isolated_files:
        md_lines += ["## 已隔离文件（严禁进入施组素材池，守 B13）", ""]
        for item in isolated_files:
            md_lines.append(f"- `{item['rel']}`：{item['reason']}")
        md_lines.append("")

    md_path = project_dir / "analysis" / "施组素材清单.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    return json_path, md_path


def write_intake(project_dir: Path, tenders: list[Path], drawings: list[Path], samples: list[Path],
                 company_dir: Path, resources: list[Path], record: dict, sample: dict,
                 dossier_md: Path | None = None) -> Path:
    preset = load_catalog()["presets"][record["preset"]]
    changed = custom_fields(record)
    dossier_lines = (
        [
            "## 施组素材抽离清单（来自阶段 0A 分拣）",
            f"- 素材清单视图：`{dossier_md}`（含素材用途映射、脱敏单位工程占比、备查图纸目录与已隔离清单）",
            "",
        ]
        if dossier_md is not None
        else []
    )
    lines = [
        "# 项目输入登记（hefeishizu-bid）",
        "",
        "## 范围（开工时告知用户，不再让用户选）",
        f"- {SCOPE_TEXT}",
        "",
        *dossier_lines,
        "## 招标文件（含补遗、澄清、工程量清单）",
        *path_lines(tenders, "（缺失：没有招标文件不得继续）"),
        "",
        "## 图纸（用户声明为图纸；提取不到文字时按图号人工读取，不触发 R9 硬停）",
        *path_lines(drawings, "（未登记；之后提供的用 project_status.py --add-source --kind drawing 补登）"),
        "",
        "## 响应样本（R25，结构、详略、版式参考）",
        *path_lines(samples, "（未登记；用户之后提供的，补登后在阶段 1 提取）"),
        "",
        "## 公司资源资料（R7、R8：管理岗位与持证类别、机械设备、劳动力、主要物资）",
        f"- `{company_dir}`：本项目的公司资料目录，已登记。这次投标要用的资料按子目录放进去，"
        "放什么见各目录的 说明.md。",
        *[f"- `{path}`（放在别处，原地登记，不复制）" for path in resources],
        "- 阶段 3 建资源卡前要放齐；缺哪一类，资源卡记缺口，施组只出大纲（R8）。",
        "",
        "## 成品格式（开工所选，待用户看样张确认）",
        f"- 基础预设：{record['preset']} {preset['name']}",
        f"- 与预设不同的字段：{'、'.join(FIELD_LABELS[key] for key in changed) if changed else '无'}",
        f"- 样张：{sample['pdf'] or sample['docx']}",
        f"- 确认卡：{sample['card']}",
        "- 用户确认前，格式只登记为待确认，生成器和校验器拒绝出稿。",
        "- 最终格式以 project-state.json 的 document_format 为准；阶段 2 招标文件（含补遗）规定的字段覆盖开工所选（D7）。",
        "",
        "## 留到阶段 2 判定",
        "- 评审轨道：T-AI、T-暗标、T-合格、T-定档，判不清就硬停。",
        "- 青天启用情况和规则依据范围：按招标文件原文判，判不清就硬停。",
        "- 工程类别：主类别取占比最大的工程类型，不限导则 9 类；没有类别知识卡的只按招标文件和红线写。",
        "",
        "## 处理边界",
        "- 招标文件、补遗、澄清是最高优先级来源；响应样本只参考结构、详略和版式，不抄其事实和承诺数字。",
        "- 所有材料只在本机处理，不外传（R26）。",
        "- 机械、劳动力、物资和管理岗位只来自用户确认过的公司资源卡，不编造（R7、R8）。",
        "- 规则卡经用户确认前不写正文；大纲确认后逐项写，每项用户确认（R1）。",
        "",
    ]
    intake_path = project_dir / "analysis" / "project-intake.md"
    intake_path.write_text("\n".join(lines), encoding="utf-8")
    return intake_path


def project_relative(project_dir: Path, path: Path) -> str:
    """项目里的路径记相对路径，项目整体搬走也能用；项目外的记绝对路径。"""
    try:
        return path.relative_to(project_dir).as_posix()
    except ValueError:
        return str(path)


def source_entries(project_dir: Path, groups: list[tuple[list[Path], str]]) -> list[dict]:
    """阶段 1 按这份清单核对是否全部提取。"""
    return [{"path": project_relative(project_dir, path), "kind": kind} for paths, kind in groups for path in paths]


def write_initial_state(project_dir: Path, project_name: str, sources: list[dict],
                        resources: list[Path] | None = None) -> Path:
    """格式在用户确认样张前不进 document_format，阶段 0 保持进行中。公司资源资料只登记路径，
    脚本不复制（少存一份人员资料），阶段 3 由 index_materials.py 原地编目。"""
    stages = {str(stage): "pending" for stage in range(STAGE_COUNT)}
    stages["0"] = "in-progress"
    state = {
        "project_name": project_name,
        "skill": "hefeishizu-bid",
        "scope": SCOPE_TEXT,
        "require_pdf_delivery": True,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "stages": stages,
        "sources": sources,
        "resources": [{"path": project_relative(project_dir, path)} for path in resources or []],
        "format_selection": None,
        "tender_format": None,
        "format_history": [],
    }
    return save_state(project_dir, state)


def prepare_project(
    root: Path,
    project_name: str,
    tender_paths: list[Path] | None = None,
    resource_paths: list[Path] | None = None,
    sample_paths: list[Path] | None = None,
    drawing_paths: list[Path] | None = None,
    copy_sources: bool = True,
    format_preset: str | None = None,
    format_settings: dict | None = None,
    export_pdf: bool = True,
    office: str = "auto",
    *,
    plain_sample: bool = False,
    triage_report_path: Path | None = None,
    drawings_from_triage: str = "none",
) -> dict:
    triage_data: dict | None = None
    raw_tenders = list(tender_paths or [])
    raw_drawings = list(drawing_paths or [])
    if triage_report_path is not None:
        if drawings_from_triage not in ("none", "priority", "all"):
            raise ValueError(f"--drawings-from-triage 只能是 none / priority / all（当前: {drawings_from_triage}）")
        triage_data = load_triage_report(triage_report_path)
        raw_tenders, raw_drawings = _triage_selections(triage_data, raw_tenders, raw_drawings, drawings_from_triage)
    if not raw_tenders:
        raise ValueError("没有招标文件不能开工：先向用户索取招标文件（或先运行 triage_tender_pack.py 并传入 --from-triage）")
    record = kickoff_format(format_preset, format_settings or {}, plain_sample=plain_sample)
    orig_tenders = resolve_paths(raw_tenders)
    resources = resolve_paths(resource_paths or [])
    samples = expand_sample_paths(sample_paths or [])
    orig_drawings = resolve_paths(raw_drawings)
    project_dir = unique_project_dir(root.expanduser().resolve(), project_name)
    for relative_dir in REQUIRED_DIRS:
        (project_dir / relative_dir).mkdir(parents=True, exist_ok=True)
    if copy_sources:
        tenders = copy_files(orig_tenders, project_dir / "source")
        samples = copy_files(samples, project_dir / "source" / "response-samples")
        drawings = copy_files(orig_drawings, project_dir / "source" / "drawings")
    else:
        tenders, drawings = orig_tenders, orig_drawings
    dossier_json: Path | None = None
    dossier_md: Path | None = None
    if triage_data is not None:
        dossier_json, dossier_md = write_material_dossier(
            project_dir,
            project_name,
            triage_data,
            list(zip(orig_tenders, tenders)),
            list(zip(orig_drawings, drawings)),
            drawings_from_triage,
        )
    company_dir = install_company_dir(project_dir)
    sources = source_entries(project_dir, [(tenders, "tender"), (drawings, "drawing"), (samples, "sample")])
    state_path = write_initial_state(project_dir, project_name, sources, [company_dir, *resources])
    sample = propose_review(project_dir, "kickoff", record, None, export_pdf, office, plain_sample=plain_sample)
    intake_path = write_intake(project_dir, tenders, drawings, samples, company_dir, resources, record, sample,
                               dossier_md=dossier_md)
    result = {
        "project_dir": str(project_dir),
        "intake": str(intake_path),
        "state": str(state_path),
        "scope": SCOPE_TEXT,
        "format_preset": record["preset"],
        "format_status": "待用户看样张确认",
        "sample_docx": sample["docx"],
        "sample_pdf": sample["pdf"],
        "format_card": sample["card"],
        "tender_files": [str(path) for path in tenders],
        "drawing_files": [str(path) for path in drawings],
        "sample_files": [str(path) for path in samples],
        "company_dir": str(company_dir),
        "resource_paths": [str(path) for path in resources],
    }
    if dossier_json is not None and dossier_md is not None:
        result["material_dossier"] = str(dossier_json)
        result["material_dossier_md"] = str(dossier_md)
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="建 hefeishizu-bid 项目目录，抽离已确认的施组素材，登记开工四问并出格式样张。")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="工作区根目录，项目建在 shizu-projects/ 下。")
    parser.add_argument("--project-name", required=True, help="项目名称，从招标文件封面核实。")
    parser.add_argument("--from-triage", type=Path,
                        help="阶段 0A 生成并经用户确认的 triage-report.json，自动抽离核心施组素材并沉淀施组素材清单。")
    parser.add_argument("--drawings-from-triage", choices=("none", "priority", "all"), default="none",
                        help="配合 --from-triage 使用：用户明确确认后导入图纸的范围（默认 none，守决策 2A；priority 仅导入设计说明/目录/总图；all 导入全部图纸）。")
    parser.add_argument("--tender", type=Path, action="append", default=[],
                        help="招标文件、补遗、工程量清单；可重复。未传 --from-triage 时必填，也可与 --from-triage 联合补充文件。")
    parser.add_argument("--drawing", type=Path, action="append", default=[],
                        help="用户声明为图纸的文件（决策 2A）；招标文件正文、补遗、清单不得登记为图纸；可重复。")
    parser.add_argument("--sample", type=Path, action="append", default=[], help="响应样本（R25）；可重复。")
    parser.add_argument("--resources", type=Path, action="append", default=[],
                        help="放在项目公司资料目录以外的公司资源资料，原地登记；可重复。")
    parser.add_argument("--no-copy-sources", action="store_true", help="只登记招标文件和样本路径，不复制。")
    parser.add_argument("--format-preset", help="成品格式预设代号（F1～F7），不填用默认预设 F7。")
    parser.add_argument("--format-set", action="append", default=[], metavar="字段=值",
                        help="在预设上改个别字段，如 正文字号=小四；可重复。")
    parser.add_argument("--no-pdf", action="store_true", help="不调用 Word/WPS 导出样张 PDF。")
    parser.add_argument("--plain-sample", action="store_true", help="样张正文不使用分块线框，仍保留图表。")
    parser.add_argument("--office", choices=("auto", "word", "wps"), default="auto", help="导出 PDF 用哪个应用。")
    args = parser.parse_args()
    if args.drawings_from_triage != "none" and args.from_triage is None:
        parser.error("--drawings-from-triage 必须配合 --from-triage 使用")
    return args


def main() -> int:
    args = parse_args()
    try:
        settings = dict(parse_assignment(item) for item in args.format_set)
        result = prepare_project(
            root=args.root,
            project_name=args.project_name,
            tender_paths=args.tender,
            resource_paths=args.resources,
            sample_paths=args.sample,
            drawing_paths=args.drawing,
            copy_sources=not args.no_copy_sources,
            format_preset=args.format_preset,
            format_settings=settings,
            export_pdf=not args.no_pdf,
            office=args.office,
            plain_sample=args.plain_sample,
            triage_report_path=args.from_triage,
            drawings_from_triage=args.drawings_from_triage,
        )
    except (OSError, ValueError) as exc:
        print(f"项目初始化失败: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
