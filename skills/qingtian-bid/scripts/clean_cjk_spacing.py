"""Strip redundant spaces between Chinese characters and ASCII letters/digits (final delivery pre-processing).

INPUT: one or more UTF-8 text/Markdown files or DOCX files, or --project <project_dir> to clean all
       Markdown drafts under output/实施方案/.
OUTPUT: files cleaned in place using the exact CJK–ASCII/digit boundary regex (no spaces between
        [\u4e00-\u9fa5] and [A-Za-z0-9]); JSON summary of processed files and removed-space counts on stdout.
POS: Stage 5 / Stage 6 / pre-delivery hygiene helper for qingtian-bid. Runs before --check-item /
     --confirm-item so confirmed draft hashes match the cleaned text, and can also clean DOCX paragraphs
     and table cells (including cross-run boundaries) without touching styles, fields or images.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from docx import Document


CJK_SPACE_PATTERN = re.compile(
    r"(?<=[\u4e00-\u9fa5])[ \t]+(?=[A-Za-z0-9])|(?<=[A-Za-z0-9])[ \t]+(?=[\u4e00-\u9fa5])"
)
CJK_CHAR = re.compile(r"[\u4e00-\u9fa5]")
ALNUM_CHAR = re.compile(r"[A-Za-z0-9]")


def clean_text(text: str) -> tuple[str, int]:
    """Return (cleaned_text, replacements_count)."""
    return CJK_SPACE_PATTERN.subn("", text)


def clean_text_file(path: Path) -> dict:
    original = path.read_text(encoding="utf-8")
    cleaned, count = clean_text(original)
    if count > 0:
        path.write_text(cleaned, encoding="utf-8")
    return {"file": str(path), "kind": "text", "removed": count}


def _clean_paragraph_runs(paragraph) -> int:
    """Clean spaces within each run and across adjacent text runs inside one Word paragraph."""
    runs = [run for run in paragraph.runs if run.text]
    total = 0
    for run in runs:
        new_text, count = clean_text(run.text)
        if count > 0:
            run.text = new_text
            total += count
    # Also handle spaces split across adjacent runs (e.g., run1="混凝土 ", run2="C30")
    for idx in range(len(runs) - 1):
        left, right = runs[idx], runs[idx + 1]
        lt, rt = left.text, right.text
        if not lt or not rt:
            continue
        # Trailing space on left run
        if lt[-1] in (" ", "\t"):
            stripped_left = lt.rstrip(" \t")
            if stripped_left and (
                (CJK_CHAR.fullmatch(stripped_left[-1]) and ALNUM_CHAR.fullmatch(rt[0]))
                or (ALNUM_CHAR.fullmatch(stripped_left[-1]) and CJK_CHAR.fullmatch(rt[0]))
            ):
                left.text = stripped_left
                total += len(lt) - len(stripped_left)
                lt = left.text
        # Leading space on right run
        if lt and rt and rt[0] in (" ", "\t"):
            stripped_right = rt.lstrip(" \t")
            if stripped_right and (
                (CJK_CHAR.fullmatch(lt[-1]) and ALNUM_CHAR.fullmatch(stripped_right[0]))
                or (ALNUM_CHAR.fullmatch(lt[-1]) and CJK_CHAR.fullmatch(stripped_right[0]))
            ):
                right.text = stripped_right
                total += len(rt) - len(stripped_right)
    return total


def clean_docx_file(path: Path) -> dict:
    doc = Document(str(path))
    total = 0
    for para in doc.paragraphs:
        total += _clean_paragraph_runs(para)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    total += _clean_paragraph_runs(para)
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
