"""Strip redundant spaces between Chinese characters and ASCII letters/digits (final delivery pre-processing).

INPUT: one or more UTF-8 text/Markdown files or DOCX files, or --project <project_dir> to clean all
       Markdown drafts under output/实施方案/.
OUTPUT: files cleaned in place using the exact CJK–ASCII/digit boundary regex (no spaces between
        [\u4e00-\u9fa5] and [A-Za-z0-9]); JSON summary of processed files and removed-space counts on stdout.
        Spaces the layout asks for stay: after a heading number (“## 1.1 测量控制”, a DOCX heading
        “1.1 测量控制”) and around a figure or table number (“图 1-1 六村”). clean_text() for one string.
POS: Stage 5 / Stage 6 / pre-delivery hygiene helper for hefeishizu-bid. Runs before --check-section /
     --check-item / --confirm-item so confirmed draft hashes match the cleaned text, and can also clean DOCX
     paragraphs and table cells, nested tables included (整节带框, 2026-12-16), across run boundaries, without
     touching styles, fields or images.
     The kept layout spaces came from 长篇第 5 步本机回归: cleaning used to glue “## 1.1” to its title, and
     the section check then refused the very heading the outline asked for.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph


CJK_SPACE_PATTERN = re.compile(
    r"(?<=[\u4e00-\u9fa5])[ \t]+(?=[A-Za-z0-9])|(?<=[A-Za-z0-9])[ \t]+(?=[\u4e00-\u9fa5])"
)
# 版式要求留着的空格（长篇第 5 步本机回归）：标题编号和标题文字之间，图号、表号前后。中间稿的二级以下标题
# 照大纲写成“## 1.1 测量控制与平整测绘”，图题、表题写成“图 1-1 ……”“表 2-3 ……”，删掉空格就和大纲对不上。
MARKDOWN_HEADING_SPACE = re.compile(r"^#{1,6}[ \t]+\d+(?:\.\d+)*([ \t]+)(?=[\u4e00-\u9fa5])", re.M)
DOCX_HEADING_SPACE = re.compile(r"^[ \t]*\d+(?:\.\d+)*([ \t]+)(?=[\u4e00-\u9fa5])")
CAPTION_NUMBER_SPACE = re.compile(r"(?<=[图表])([ \t]*)\d+(?:[-－–—]\d+)+([ \t]*)")


def kept_spaces(text: str, heading: bool = False) -> list[tuple[int, int]]:
    """版式要求留着的空格位置。heading 为真时 text 是一个 DOCX 标题段，开头的编号前面没有 #，也留空格。"""
    spans = [match.span(1) for match in MARKDOWN_HEADING_SPACE.finditer(text)]
    if heading and (match := DOCX_HEADING_SPACE.match(text)):
        spans.append(match.span(1))
    for match in CAPTION_NUMBER_SPACE.finditer(text):
        spans += [match.span(group) for group in (1, 2) if match.group(group)]
    return spans


def removable_spaces(text: str, heading: bool = False) -> list[tuple[int, int]]:
    """中文和英文、数字之间要删的空格位置，版式要求留着的除外。"""
    keep = kept_spaces(text, heading)
    return [match.span() for match in CJK_SPACE_PATTERN.finditer(text)
            if not any(start <= match.start() and match.end() <= end for start, end in keep)]


def clean_text(text: str, heading: bool = False) -> tuple[str, int]:
    """Return (cleaned_text, replacements_count)."""
    spans = removable_spaces(text, heading)
    pieces, last = [], 0
    for start, end in spans:
        pieces.append(text[last:start])
        last = end
    pieces.append(text[last:])
    return "".join(pieces), len(spans)


def clean_text_file(path: Path) -> dict:
    original = path.read_text(encoding="utf-8")
    cleaned, count = clean_text(original)
    if count > 0:
        path.write_text(cleaned, encoding="utf-8")
    return {"file": str(path), "kind": "text", "removed": count}


def is_heading(paragraph) -> bool:
    style = paragraph.style
    return style is not None and str(style.name).startswith(("Heading", "标题"))


def _clean_paragraph_runs(paragraph) -> int:
    """在整段文字上找要删的空格（含跨 run 的，如 run1="混凝土 "、run2="C30"），再按位置从各 run 里删掉。"""
    runs = [run for run in paragraph.runs if run.text]
    spans = removable_spaces("".join(run.text for run in runs), heading=is_heading(paragraph))
    if not spans:
        return 0
    dropped = {index for start, end in spans for index in range(start, end)}
    offset = 0
    for run in runs:
        text = run.text
        kept = "".join(char for index, char in enumerate(text, offset) if index not in dropped)
        if kept != text:
            run.text = kept
        offset += len(text)
    return len(spans)


def clean_docx_file(path: Path) -> dict:
    doc = Document(str(path))
    total = 0
    # 逐个段落走全文，含表格里套的表格（整节带框的框里还有数据表、组图），合并单元格也只洗一遍
    for element in doc.element.body.iter(qn("w:p")):
        total += _clean_paragraph_runs(Paragraph(element, doc._body))
    if total > 0:
        doc.save(str(path))
    return {"file": str(path), "kind": "docx", "removed": total}


def clean_path(path: Path) -> dict:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"文件不存在: {path}")
    if path.suffix.lower() == ".docx":
        return clean_docx_file(path)
    return clean_text_file(path)


def collect_targets(files: list[Path], project: Path | None) -> list[Path]:
    targets = [p.expanduser().resolve() for p in files]
    if project is not None:
        draft_dir = project.expanduser().resolve() / "output" / "实施方案"
        if draft_dir.is_dir():
            targets.extend(sorted(draft_dir.glob("*.md")))
    return list(dict.fromkeys(targets))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="清除文本/Markdown/DOCX 中中文与英文/数字之间的多余空格（最终交付前必做处理）。"
    )
    parser.add_argument("files", type=Path, nargs="*", help="待清洗的文件路径（.md/.txt/.docx 等）。")
    parser.add_argument("--project", type=Path, help="项目目录：批量清洗 output/实施方案/*.md。")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    targets = collect_targets(args.files, args.project)
    if not targets:
        print("请提供至少一个文件路径，或使用 --project 指定项目目录。", file=sys.stderr)
        return 2
    try:
        results = [clean_path(path) for path in targets]
    except (OSError, ValueError) as exc:
        print(f"空格清洗失败: {exc}", file=sys.stderr)
        return 2
    summary = {
        "files_processed": len(results),
        "total_removed": sum(item["removed"] for item in results),
        "items": results,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
