"""Coverage hint of qingtian-bid: W15, systems on the drawings and in the tender pack that the 施组 leaves out.

INPUT: analysis/extraction-report.json (drawing and tender texts that extracted ok: 招标文件、补疑、清单、规格书、图纸),
       templates/system-terms.json (专业/系统 names and their patterns), the drafts' text.
OUTPUT: source_texts(), coverage_rows() (per system: mentions per source file and in the 施组, and whether it looks
        left out or too thin), w15_hits() for check_qingtian_gates.full_run and self_score's PDF audit, and a CLI
        that prints the table so stage 4 can plan chapters against it before writing.
POS: whole-document hint (2026-12-07 用户定 A). A real project lost marks for leaving out systems that were on its
     drawings and bill (无障碍、防排烟、空调室外机), and neither the gates nor the self-score could see it. Counting
     words cannot tell whether a system is in this contract's scope, so it only hints: an out-of-scope system is
     dismissed with a reason.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from text_gates import hit

SYSTEM_TERMS_FILE = Path(__file__).resolve().parents[1] / "templates" / "system-terms.json"
REPORT_FILE = "analysis/extraction-report.json"
DRAFT_GLOB = "output/实施方案/[0-9][0-9]-*.md"
# 资料里写明不做的不算：本工程无燃气、不在本次范围、另行招标……
NEGATION = re.compile(r"不含|不包含|不在本次|不属于?本次|另行(?:招标|发包|设计|施工|委托)|甩项|本工程无|不涉及|不设|未设")
NEGATION_REACH = 15  # 命中词前后各看这么多字
MISSING_FLOOR = 3  # 资料里至少这么多处、施组一处没有，才算没写到
THIN_FLOOR, THIN_FILES, THIN_BID = 20, 3, 1  # 资料里 20 处以上、分在 3 份以上，施组只有 1 处，算写得太薄


@dataclass(frozen=True)
class CoverageRow:
    name: str
    sources: Counter[str]  # 资料文件名 → 处数
    bid: int  # 施组里的处数

    @property
    def total(self) -> int:
        return sum(self.sources.values())

    @property
    def verdict(self) -> str:
        if self.bid == 0 and self.total >= MISSING_FLOOR:
            return "没写到"
        if self.bid <= THIN_BID and self.total >= THIN_FLOOR and len(self.sources) >= THIN_FILES:
            return "写得太薄"
        return ""


def load_terms(path: Path = SYSTEM_TERMS_FILE) -> list[tuple[str, re.Pattern[str]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [(str(entry["name"]), re.compile(str(entry["pattern"]))) for entry in data.get("systems") or []]


def source_texts(project_dir: Path) -> list[tuple[str, str]]:
    """提取成功的招标资料和图纸的文字；还没提取或报告读不了时为空，W15 就不提示。"""
    report_path = project_dir / REPORT_FILE
    try:
        items = json.loads(report_path.read_text(encoding="utf-8")).get("items") or []
    except (OSError, ValueError):
        return []
    texts = []
    for item in items:
        output = Path(str(item.get("output") or ""))
        if item.get("status") != "ok" or item.get("kind") not in ("tender", "drawing") or not output.is_file():
            continue
        texts.append((Path(str(item.get("file") or output)).name, output.read_text(encoding="utf-8", errors="ignore")))
    return texts


def mentions(pattern: re.Pattern[str], text: str) -> int:
    """数命中处；前后几个字里写明不做的不算。"""
    count = 0
    for match in pattern.finditer(text):
        around = text[max(0, match.start() - NEGATION_REACH):match.end() + NEGATION_REACH]
        count += not NEGATION.search(around)
    return count


def coverage_rows(sources: list[tuple[str, str]], bid_text: str,
                  terms: list[tuple[str, re.Pattern[str]]] | None = None) -> list[CoverageRow]:
    """资料里出现过的每个专业、系统：各份资料的处数和施组里的处数。施组里写“本工程不含”也算写到了。"""
    rows = []
    for name, pattern in terms if terms is not None else load_terms():
        found = Counter({file: count for file, text in sources if (count := mentions(pattern, text))})
        if found:
            rows.append(CoverageRow(name, found, len(pattern.findall(bid_text))))
    return rows


def w15_hits(project_dir: Path, drafts: Iterable[str]) -> list[dict]:
    """整份施组：图纸和招标资料里有、施组没写到或只写到一处的专业和系统（只提示）。"""
    hits = []
    for row in coverage_rows(source_texts(project_dir), "\n".join(drafts)):
        if not row.verdict:
            continue
        where = "、".join(f"{file} {count} 处" for file, count in row.sources.most_common(2))
        written = "一处没写到" if row.bid == 0 else f"只写到 {row.bid} 处"
        hits.append(hit("W15", f"coverage|{row.name}",
                        f"图纸和招标资料里有{row.name}（{len(row.sources)} 份共 {row.total} 处，如 {where}），"
                        f"施组全文{written}：在本次施工范围的补写部位、做法和验收，不在的说明理由（R15、Q3）"))
    return hits


def table_lines(rows: list[CoverageRow]) -> list[str]:
    order = {"没写到": 0, "写得太薄": 1, "": 2}
    lines = ["| 专业/系统 | 资料处数 | 资料份数 | 施组处数 | 结论 | 出现最多的资料 |", "|---|---|---|---|---|---|"]
    for row in sorted(rows, key=lambda row: (order[row.verdict], -row.total)):
        top = "、".join(f"{file}（{count}）" for file, count in row.sources.most_common(2))
        lines.append(f"| {row.name} | {row.total} | {len(row.sources)} | {row.bid} | {row.verdict or '—'} | {top} |")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description="图纸和招标资料里的专业、系统，施组写到了没有（W15，只提示）。"
                                                 "阶段 4 列章节前跑一次，对照着把该写的专业排进目录")
    parser.add_argument("project", type=Path, help="项目目录")
    args = parser.parse_args()
    sources = source_texts(args.project)
    if not sources:
        print(f"没有可读的资料：先完成阶段 1 的提取（{REPORT_FILE}）", file=sys.stderr)
        return 1
    drafts = [path.read_text(encoding="utf-8") for path in sorted(args.project.glob(DRAFT_GLOB))]
    print("\n".join(table_lines(coverage_rows(sources, "\n".join(drafts)))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
