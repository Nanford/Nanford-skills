"""Local reference / historical bid similarity auditor of hefeishizu-bid (R25, R26, Q10).

INPUT: optional <project> directory (reads output/施工组织设计.docx when present or output/实施方案/*.md drafts,
       plus registered kind='sample' sources from project-state.json / analysis/extraction-report.json);
       optional --target file/directory (DOCX, PDF, MD, TXT) and --reference file/directory (external historical
       bids or reference library, recursively scanning .pdf, .docx, .md, .txt).
OUTPUT: character-level continuous sliding-window containment report (default 13-char continuous overlap <= 15.0%,
        with 10-char and 8-char auxiliary diagnostics, per-reference breakdown, per-item/section breakdown, and
        longest overlapping span lengths); in project mode writes review/similarity-report.json and
        review/similarity-report.md unless --no-report is given; exits 1 when combined or single-reference
        similarity exceeds --max-similarity (default 15.0). Also provides project_sample_w4_hits() for W4.
POS: local offline anti-plagiarism & template-reuse guard (R25: samples are for layout/structure reference only;
     R26: all files stay on local disk; Q10: radar similarity prevention). Never stores raw matched snippets in
     gate-notes, and keeps similarity strictly controlled within 15%.
"""

from __future__ import annotations

import argparse
from functools import lru_cache
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from pypdf import PdfReader

from project_cards import FINISHED_DOCX, load_json, load_project, now_text
from text_gates import HEADING, hit, visible_lines

SIMILARITY_REPORT_JSON = "review/similarity-report.json"
SIMILARITY_REPORT_MD = "review/similarity-report.md"
SIMILARITY_SCHEMA = "hfsz-similarity-report/1"
DEFAULT_MAX_SIMILARITY = 15.0
DEFAULT_WINDOW = 13
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"}
CJK_STREAM_STRIP = re.compile(r"[^\u4e00-\u9fffA-Za-z0-9]")
DRAFT_FILE_RE = re.compile(r"^(?!00-)\d{2}-.*\.md$", re.IGNORECASE)
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def normalize_cjk_stream(text: str) -> str:
    """保留中英文与数字连续字符流，剥离空白与标点，用于连续 k 字重复字数核算。"""
    return CJK_STREAM_STRIP.sub("", text)


def kgram_set(stream: str, k: int = DEFAULT_WINDOW) -> set[str]:
    if k <= 0 or len(stream) < k:
        return set()
    return {stream[idx:idx + k] for idx in range(len(stream) - k + 1)}


def containment_metrics(target_stream: str, ref_kgrams: set[str], k: int = DEFAULT_WINDOW) -> dict:
    """按主流连续 k 字相同计入重复字数口径计算字符覆盖率：(连续命中覆盖字符数 / 目标总字符数) * 100%。"""
    total = len(target_stream)
    if total == 0 or k <= 0 or total < k or not ref_kgrams:
        return {
            "window": k,
            "total_chars": total,
            "covered_chars": 0,
            "similarity_pct": 0.0,
            "max_span_chars": 0,
            "span_count": 0,
            "top_spans": [],
        }
    covered = bytearray(total)
    ones = b"\x01" * k
    spans: list[tuple[int, int]] = []
    run_start: int | None = None
    for idx in range(total - k + 1):
        if target_stream[idx:idx + k] in ref_kgrams:
            covered[idx:idx + k] = ones
            if run_start is None:
                run_start = idx
        elif run_start is not None:
            spans.append((run_start, idx - 1 + k))
            run_start = None
    if run_start is not None:
        spans.append((run_start, total))
    covered_chars = covered.count(1)
    pct = round(covered_chars * 100.0 / total, 2)
    ranked = sorted(spans, key=lambda pair: -(pair[1] - pair[0]))
    top_spans = [
        {
            "length": end - start,
            "preview": target_stream[start:min(end, start + 36)] + ("…" if end - start > 36 else ""),
        }
        for start, end in ranked[:8]
    ]
    return {
        "window": k,
        "total_chars": total,
        "covered_chars": covered_chars,
        "similarity_pct": pct,
        "max_span_chars": (ranked[0][1] - ranked[0][0]) if ranked else 0,
        "span_count": len(spans),
        "top_spans": top_spans,
    }


def _read_plain_utf(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _extract_docx_paragraphs(path: Path) -> list[tuple[str | None, str]]:
    """返回 [(样式或Heading标记, 段落文本)]，按文档与表格阅读顺序提取，避免 python-docx 合并单元格重复读取。"""
    with zipfile.ZipFile(path) as package:
        xml_bytes = package.read("word/document.xml")
        styles_bytes = package.read("word/styles.xml") if "word/styles.xml" in package.namelist() else b""
    heading1_ids = {"Heading1", "1"}
    if styles_bytes:
        styles_root = ElementTree.fromstring(styles_bytes)
        for style in styles_root.findall(f"{W_NS}style"):
            style_id = style.attrib.get(f"{W_NS}styleId", "")
            name_el = style.find(f"{W_NS}name")
            name_val = (name_el.attrib.get(f"{W_NS}val", "") if name_el is not None else "").lower()
            if name_val in {"heading 1", "标题 1", "标题1"} and style_id:
                heading1_ids.add(style_id)
    root = ElementTree.fromstring(xml_bytes)
    out: list[tuple[str | None, str]] = []
    for para in root.iter(f"{W_NS}p"):
        texts = [node.text or "" for node in para.iter(f"{W_NS}t")]
        line = "".join(texts).strip()
        if not line:
            continue
        p_style = para.find(f"{W_NS}pPr/{W_NS}pStyle")
        style_id = p_style.attrib.get(f"{W_NS}val", "") if p_style is not None else ""
        role = "H1" if style_id in heading1_ids else None
        out.append((role, line))
    return out


def read_document_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".md":
        return "\n".join(visible_lines(_read_plain_utf(path)))
    if suffix == ".txt":
        return _read_plain_utf(path)
    if suffix == ".docx":
        return "\n".join(line for _, line in _extract_docx_paragraphs(path))
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    raise ValueError(f"暂不支持的查重文件格式: {path}（支持 {', '.join(sorted(SUPPORTED_EXTENSIONS))}）")


def expand_files(paths: list[Path], *, drafts_only: bool = False) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        resolved = raw.expanduser().resolve()
        if not resolved.exists():
            raise ValueError(f"路径不存在: {resolved}")
        if resolved.is_file():
            if resolved.name.startswith("~$"):
                continue
            if resolved.suffix.lower() not in SUPPORTED_EXTENSIONS:
                raise ValueError(f"不支持的文件格式: {resolved}（支持 {', '.join(sorted(SUPPORTED_EXTENSIONS))}）")
            if resolved not in seen:
                seen.add(resolved)
                found.append(resolved)
            continue
        iterator = sorted(resolved.glob("*.md")) if drafts_only else sorted(resolved.rglob("*"))
        for child in iterator:
            if not child.is_file() or child.name.startswith("~$"):
                continue
            if drafts_only and not DRAFT_FILE_RE.match(child.name):
                continue
            if child.suffix.lower() in SUPPORTED_EXTENSIONS:
                real_child = child.resolve()
                if real_child not in seen:
                    seen.add(real_child)
                    found.append(real_child)
    return found


def target_sections_from_paths(paths: list[Path]) -> list[tuple[str, str]]:
    """将目标文件拆分为章节片段 [(章节名, 文本)]，便于定位哪一章超标。"""
    if len(paths) == 1 and paths[0].suffix.lower() == ".docx":
        paras = _extract_docx_paragraphs(paths[0])
        sections: list[tuple[str, list[str]]] = []
        current_title = "封面与目录"
        current_lines: list[str] = []
        for role, line in paras:
            if role == "H1":
                if current_lines and current_title != "封面与目录":
                    sections.append((current_title, current_lines))
                current_title = line
                current_lines = [line]
            else:
                current_lines.append(line)
        if current_lines:
            sections.append((current_title, current_lines))
        body_sections = [(title, "\n".join(lines)) for title, lines in sections if title != "封面与目录"]
        return body_sections or [(paths[0].name, "\n".join(line for _, line in paras))]

    sections_out: list[tuple[str, str]] = []
    for path in paths:
        if path.suffix.lower() == ".md":
            raw = _read_plain_utf(path)
            first_h1 = next(
                (HEADING.sub("", ln.strip()).strip() for ln in raw.splitlines() if ln.strip().startswith("# ")),
                path.stem,
            )
            sections_out.append((first_h1, "\n".join(visible_lines(raw))))
        else:
            sections_out.append((path.name, read_document_text(path)))
    return sections_out


def _resolve_project_source(project_dir: Path, raw_path: str) -> Path:
    candidate = Path(raw_path)
    return candidate.resolve() if candidate.is_absolute() else (project_dir / candidate).resolve()


def _project_sample_signature(project_dir: Path) -> tuple:
    state_path = project_dir / "project-state.json"
    if not state_path.is_file():
        return ()
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()
    entries = []
    for item in state.get("sources") or []:
        if isinstance(item, dict) and item.get("kind") == "sample" and item.get("path"):
            path = _resolve_project_source(project_dir, str(item["path"]))
            if path.is_file():
                stat = path.stat()
                entries.append((str(path), stat.st_mtime_ns, stat.st_size))
    report_path = project_dir / "analysis" / "extraction-report.json"
    rep_mtime = report_path.stat().st_mtime_ns if report_path.is_file() else 0
    return (str(project_dir.resolve()), rep_mtime, tuple(entries))


@lru_cache(maxsize=8)
def _cached_project_samples(signature: tuple) -> list[tuple[str, str, frozenset[str]]]:
    if not signature:
        return []
    project_dir = Path(signature[0])
    state = json.loads((project_dir / "project-state.json").read_text(encoding="utf-8"))
    extracted_map: dict[str, Path] = {}
    report_path = project_dir / "analysis" / "extraction-report.json"
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            for item in report.get("items") or []:
                if item.get("kind") == "sample" and item.get("status") == "ok" and item.get("output"):
                    out_path = Path(item["output"])
                    if out_path.is_file():
                        extracted_map[str(Path(item["file"]).resolve())] = out_path
        except (OSError, json.JSONDecodeError):
            pass

    loaded: list[tuple[str, str, frozenset[str]]] = []
    for item in state.get("sources") or []:
        if not (isinstance(item, dict) and item.get("kind") == "sample" and item.get("path")):
            continue
        src_path = _resolve_project_source(project_dir, str(item["path"]))
        if not src_path.is_file():
            continue
        txt_path = extracted_map.get(str(src_path))
        try:
            raw_text = _read_plain_utf(txt_path) if txt_path is not None else read_document_text(src_path)
        except (OSError, ValueError):
            continue
        stream = normalize_cjk_stream(raw_text)
        if len(stream) >= DEFAULT_WINDOW:
            loaded.append((src_path.name, stream, frozenset(kgram_set(stream, DEFAULT_WINDOW))))
    return loaded


def project_sample_w4_hits(
    project_dir: Path | None,
    text: str,
    max_similarity: float = DEFAULT_MAX_SIMILARITY,
) -> list[dict]:
    """W4 历史样本查重联动：已登记响应样本（R25）与当前项连续 13 字重复率超过 15% 时报警。"""
    if project_dir is None:
        return []
    samples = _cached_project_samples(_project_sample_signature(project_dir))
    if not samples:
        return []
    target_stream = normalize_cjk_stream("\n".join(visible_lines(text)))
    if len(target_stream) < DEFAULT_WINDOW:
        return []
    best_name = ""
    best_pct = 0.0
    best_max_span = 0
    union_grams: set[str] = set()
    for name, _, grams in samples:
        union_grams.update(grams)
        metrics = containment_metrics(target_stream, set(grams), DEFAULT_WINDOW)
        if metrics["similarity_pct"] > best_pct:
            best_pct = metrics["similarity_pct"]
            best_name = name
            best_max_span = metrics["max_span_chars"]
    if best_pct > max_similarity:
        return [hit(
            "W4",
            f"sample-similarity|{best_name}",
            f"本项与历史响应样本“{best_name}”连续13字重复率达 {best_pct:.2f}%（控制上限 {max_similarity:.1f}%，"
            f"最长连续雷同 {best_max_span} 字）：样本仅参考结构与版式，须结合本项目事实重写（R25、Q10）",
        )]
    if len(samples) > 1:
        union_metrics = containment_metrics(target_stream, union_grams, DEFAULT_WINDOW)
        if union_metrics["similarity_pct"] > max_similarity:
            return [hit(
                "W4",
                "sample-similarity|union",
                f"本项与已登记历史样本库合并连续13字重复率达 {union_metrics['similarity_pct']:.2f}%（控制上限 "
                f"{max_similarity:.1f}%，最长连续雷同 {union_metrics['max_span_chars']} 字）：请删改跨样本套话（R25、Q10）",
            )]
    return []


def compare_similarity(
    target_paths: list[Path],
    reference_paths: list[Path],
    *,
    project_sample_entries: list[tuple[str, str]] | None = None,
    window: int = DEFAULT_WINDOW,
    max_similarity: float = DEFAULT_MAX_SIMILARITY,
) -> dict:
    sections = target_sections_from_paths(target_paths)
    section_streams = [(title, normalize_cjk_stream(body)) for title, body in sections]
    full_stream = "".join(stream for _, stream in section_streams)
    if not full_stream:
        raise ValueError("待查重目标未提取到有效正文字数")

    ref_records: list[tuple[str, str]] = list(project_sample_entries or [])
    seen_names: set[str] = {name for name, _ in ref_records}
    for ref_path in reference_paths:
        if ref_path.resolve() in {p.resolve() for p in target_paths}:
            continue  # 防止把目标文件自身混入参考库自比对
        label = ref_path.name if ref_path.name not in seen_names else str(ref_path)
        seen_names.add(label)
        ref_records.append((label, normalize_cjk_stream(read_document_text(ref_path))))

    if not ref_records:
        return {
            "schema": SIMILARITY_SCHEMA,
            "checked_at": now_text(),
            "window": window,
            "max_similarity_pct": max_similarity,
            "target_files": [str(p) for p in target_paths],
            "reference_count": 0,
            "total_chars": len(full_stream),
            "combined_similarity_pct": 0.0,
            "max_single_similarity_pct": 0.0,
            "diagnostics": {"window_10_pct": 0.0, "window_8_pct": 0.0},
            "passed": True,
            "note": "未提供参考样本或外部历史文件，本次未执行样本比对。",
            "per_reference": [],
            "per_section": [],
            "top_spans": [],
        }

    union_main: set[str] = set()
    union_10: set[str] = set()
    union_8: set[str] = set()
    per_reference = []
    for label, ref_stream in ref_records:
        grams_main = kgram_set(ref_stream, window)
        union_main.update(grams_main)
        union_10.update(kgram_set(ref_stream, 10))
        union_8.update(kgram_set(ref_stream, 8))
        m_main = containment_metrics(full_stream, grams_main, window)
        m_8 = containment_metrics(full_stream, kgram_set(ref_stream, 8), 8)
        per_reference.append({
            "reference": label,
            "reference_chars": len(ref_stream),
            "covered_chars": m_main["covered_chars"],
            "similarity_pct": m_main["similarity_pct"],
            "window_8_pct": m_8["similarity_pct"],
            "max_span_chars": m_main["max_span_chars"],
            "passed": m_main["similarity_pct"] <= max_similarity,
        })
    per_reference.sort(key=lambda row: (-row["similarity_pct"], row["reference"]))

    combined = containment_metrics(full_stream, union_main, window)
    diag_10 = containment_metrics(full_stream, union_10, 10)
    diag_8 = containment_metrics(full_stream, union_8, 8)

    per_section = []
    for title, sec_stream in section_streams:
        sec_m = containment_metrics(sec_stream, union_main, window)
        per_section.append({
            "section": title,
            "total_chars": sec_m["total_chars"],
            "covered_chars": sec_m["covered_chars"],
            "similarity_pct": sec_m["similarity_pct"],
            "max_span_chars": sec_m["max_span_chars"],
            "exceeded": sec_m["similarity_pct"] > max_similarity,
        })

    max_single = max((row["similarity_pct"] for row in per_reference), default=0.0)
    passed = combined["similarity_pct"] <= max_similarity and max_single <= max_similarity
    return {
        "schema": SIMILARITY_SCHEMA,
        "checked_at": now_text(),
        "window": window,
        "max_similarity_pct": max_similarity,
        "target_files": [str(p) for p in target_paths],
        "reference_count": len(per_reference),
        "total_chars": combined["total_chars"],
        "covered_chars": combined["covered_chars"],
        "combined_similarity_pct": combined["similarity_pct"],
        "max_single_similarity_pct": max_single,
        "max_span_chars": combined["max_span_chars"],
        "diagnostics": {
            "window_10_pct": diag_10["similarity_pct"],
            "window_8_pct": diag_8["similarity_pct"],
        },
        "passed": passed,
        "per_reference": per_reference,
        "per_section": per_section,
        "top_spans": combined["top_spans"],
    }


def render_similarity_markdown(report: dict) -> str:
    win = report["window"]
    limit = report["max_similarity_pct"]
    status = "通过" if report["passed"] else "超标（须改写降重）"
    lines = [
        "# 历史样本与参考库查重核验报告",
        "",
        f"- 检查时间：{report['checked_at']}",
        f"- 判定口径：连续 {win} 字相同计入重复字数，控制红线 ≤ {limit:.1f}%（本地离线比对，守 R25、R26、Q10）",
        f"- 目标总字数（净字符）：{report['total_chars']} 字　参考文件数：{report['reference_count']} 份",
        f"- 合并总重复率（连续 {win} 字）：**{report['combined_similarity_pct']:.2f}%**　"
        f"单份最高重复率：**{report['max_single_similarity_pct']:.2f}%**　结论：**{status}**",
    ]
    diag = report.get("diagnostics") or {}
    if report["reference_count"]:
        lines.append(
            f"- 辅助灵敏度诊断：连续 10 字覆盖率 {diag.get('window_10_pct', 0.0):.2f}%，"
            f"连续 8 字短语覆盖率 {diag.get('window_8_pct', 0.0):.2f}%"
        )
    if report.get("note"):
        lines += ["", f"> {report['note']}"]
    if report.get("per_reference"):
        lines += [
            "",
            "## 一、逐份参考文件比对明细",
            "",
            f"| 参考文件 | 参考字数 | 连续{win}字重复率 | 连续8字覆盖率 | 最长连续雷同 | 判定 |",
            "|---|---:|---:|---:|---:|---|",
        ]
        for row in report["per_reference"]:
            verdict = "通过" if row["passed"] else "超标"
            lines.append(
                f"| {row['reference']} | {row['reference_chars']} | {row['similarity_pct']:.2f}% | "
                f"{row['window_8_pct']:.2f}% | {row['max_span_chars']} 字 | {verdict} |"
            )
    if report.get("per_section"):
        lines += [
            "",
            "## 二、分章/分项重复率分布",
            "",
            f"| 章节/分项 | 净字数 | 连续{win}字重复字数 | 章节重复率 | 最长连续雷同 | 状态 |",
            "|---|---:|---:|---:|---:|---|",
        ]
        for sec in report["per_section"]:
            flag = "偏高待改" if sec["exceeded"] else "正常"
            lines.append(
                f"| {sec['section']} | {sec['total_chars']} | {sec['covered_chars']} | "
                f"{sec['similarity_pct']:.2f}% | {sec['max_span_chars']} 字 | {flag} |"
            )
    if report.get("top_spans"):
        lines += ["", "## 三、最长连续重复片段定位（前 8 处）", ""]
        for idx, span in enumerate(report["top_spans"], 1):
            lines.append(f"{idx}. 连续 {span['length']} 字：`{span['preview']}`")
    return "\n".join(lines) + "\n"


def _resolve_project_targets_and_samples(
    project_dir: Path,
    *,
    drafts: bool = False,
) -> tuple[Path, list[Path], list[tuple[str, str]]]:
    project_dir, _ = load_project(project_dir)
    docx = project_dir / FINISHED_DOCX
    draft_dir = project_dir / "output" / "实施方案"
    if not drafts and docx.is_file():
        targets = [docx]
    elif draft_dir.is_dir():
        targets = expand_files([draft_dir], drafts_only=True)
        if not targets:
            raise ValueError(f"{draft_dir} 下还没有评审项中间稿")
    else:
        raise ValueError(f"项目下既无 {FINISHED_DOCX} 也无中间稿目录 {draft_dir}")
    samples = [(name, stream) for name, stream, _ in _cached_project_samples(_project_sample_signature(project_dir))]
    return project_dir, targets, samples


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="hefeishizu-bid 本地历史样本与参考库查重：核验连续 13 字重复率是否控制在 15% 以内。"
    )
    parser.add_argument("project_dir", nargs="?", type=Path,
                        help="项目目录（可选；传入时自动读取成品 DOCX 或中间稿，并加载已登记响应样本）。")
    parser.add_argument("--target", type=Path, action="append", default=[],
                        help="指定待查重文件或目录（DOCX/PDF/MD/TXT）；不传时从项目目录自动定位。")
    parser.add_argument("--drafts", action="store_true",
                        help="项目模式下强制检查 output/实施方案/*.md 各章中间稿。")
    parser.add_argument("--reference", type=Path, action="append", default=[],
                        help="外部历史标书或参考库文件/目录（支持 PDF/DOCX/MD/TXT，可重复传入）。")
    parser.add_argument("--max-similarity", type=float, default=DEFAULT_MAX_SIMILARITY,
                        help=f"允许的最高连续字符重复率百分比（默认 {DEFAULT_MAX_SIMILARITY:.1f}，即 15%%）。")
    parser.add_argument("--window", type=int, default=DEFAULT_WINDOW,
                        help=f"连续字符滑窗长度（默认 {DEFAULT_WINDOW} 字）。")
    parser.add_argument("--output-json", type=Path, help="JSON 查重报告输出路径。")
    parser.add_argument("--output-md", type=Path, help="Markdown 查重报告输出路径。")
    parser.add_argument("--no-report", action="store_true", help="仅打印核验摘要，不写入报告文件。")
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> tuple[str, int]:
    if args.window < 4:
        raise ValueError("--window 至少为 4")
    if args.max_similarity <= 0 or args.max_similarity > 100:
        raise ValueError("--max-similarity 须在 (0, 100] 之间")

    project_dir: Path | None = None
    project_samples: list[tuple[str, str]] = []
    if args.project_dir is not None:
        project_dir, auto_targets, project_samples = _resolve_project_targets_and_samples(
            args.project_dir, drafts=args.drafts
        )
        targets = expand_files(args.target) if args.target else auto_targets
    else:
        if not args.target:
            raise ValueError("未传入 project_dir 时必须通过 --target 指定待查重文件或目录")
        targets = expand_files(args.target)
    if not targets:
        raise ValueError("未找到待查重的目标文件")

    refs = expand_files(args.reference) if args.reference else []
    report = compare_similarity(
        targets,
        refs,
        project_sample_entries=project_samples,
        window=args.window,
        max_similarity=args.max_similarity,
    )

    json_out = args.output_json or (project_dir / SIMILARITY_REPORT_JSON if project_dir and not args.no_report else None)
    md_out = args.output_md or (project_dir / SIMILARITY_REPORT_MD if project_dir and not args.no_report else None)
    if json_out is not None and not args.no_report:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if md_out is not None and not args.no_report:
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(render_similarity_markdown(report), encoding="utf-8")

    verdict = "通过" if report["passed"] else "超标（未通过）"
    summary_lines = [
        f"参考库查重核验：{verdict}（连续 {report['window']} 字重复率 {report['combined_similarity_pct']:.2f}%，"
        f"单份最高 {report['max_single_similarity_pct']:.2f}%，红线 ≤ {report['max_similarity_pct']:.1f}%，"
        f"共比对 {report['reference_count']} 份参考文件）"
    ]
    if report.get("note"):
        summary_lines.append(report["note"])
    exceeded_secs = [s for s in report.get("per_section") or [] if s.get("exceeded")]
    if exceeded_secs:
        sec_str = "、".join(f"{s['section']}（{s['similarity_pct']:.2f}%）" for s in exceeded_secs[:5])
        summary_lines.append(f"超标章节定位：{sec_str}")
    if md_out is not None and not args.no_report:
        summary_lines.append(f"查重报告：{md_out}")
    return "\n".join(summary_lines), (0 if report["passed"] else 1)


def main(argv: list[str] | None = None) -> int:
    try:
        output, code = run(parse_args(argv))
    except (OSError, ValueError) as exc:
        print(f"查重核验失败: {exc}", file=sys.stderr)
        return 2
    print(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
