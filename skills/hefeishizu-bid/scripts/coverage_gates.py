"""Coverage gates of hefeishizu-bid: B14, systems on the drawings and in the tender pack that the 施组 leaves out;
B15, confirmed 补疑 and 合同条款 facts whose verbatim_terms the 施组 does not write.

INPUT: analysis/extraction-report.json (drawing and tender texts that extracted ok: 招标文件、补疑、清单、规格书、图纸),
       templates/system-terms.json (专业/系统 names and their patterns), the drafts' text; for B15 the confirmed
       fact card (facts of fact_resource_cards.TERM_CATEGORIES and their verbatim_terms).
OUTPUT: source_texts(), coverage_rows() (per system: mentions per source file and in the 施组, and whether it looks
        left out or too thin), b14_hits() for check_qingtian_gates.full_run and self_score's PDF audit, b15_hits()
        for check_qingtian_gates.full_run with term_form() / term_written() (how a verbatim term is looked up), and
        a CLI that prints the table so stage 4 can plan chapters against it before writing.
POS: whole-document gate (2026-12-07 用户定 A, first as hint W15). A real project lost marks for leaving out systems
     that were on its drawings and bill (无障碍、防排烟、空调室外机), and neither the gates nor the self-score could see
     it; in its field of 600-odd scored bids the one rival we could read wrote 3 such gaps against our 11 and scored 2.7
     points more, so the same day (用户定 A) it blocks as B14. Counting words cannot tell whether a system is in this
     contract's scope: an out-of-scope system is dismissed with the reason the user gives (人工复核, like B4).
     B15 (2026-12-07 用户定 A, same review): that rival cited the addenda 41 times and the contract's warranty and
     delay terms, ours the addenda once and the contract never. Each confirmed 补疑 or 合同条款 fact whose terms are
     not all in the drafts blocks once, and so does a draft that never says 补疑、答疑 or 澄清 when the card has
     补疑 facts; a fact the user judges the 施组 does not need is dismissed with a reason (人工复核). Terms and drafts
     are compared in one written form for sizes (v2.15, 用户定 A): on the real project an answer said 3.0厚橡胶地板
     and the 施组 wrote 3.0mm橡胶地板 29 times, which a literal lookup called missing. Only how numbers are written is
     folded (trailing decimal zeros, mm/毫米, 厚 after a number, 米/m, */×), never the words, and a term that starts or
     ends with a digit is not found inside a longer number (3mm is not written by 13mm).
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

from fact_resource_cards import ADDENDA_CATEGORY, TERM_CATEGORIES
from text_gates import compact, hit, visible_lines

SYSTEM_TERMS_FILE = Path(__file__).resolve().parents[1] / "templates" / "system-terms.json"
REPORT_FILE = "analysis/extraction-report.json"
DRAFT_GLOB = "output/实施方案/[0-9][0-9]-*.md"
# 资料里写明不做的不算：本工程无燃气、不在本次范围、另行招标……
NEGATION = re.compile(r"不含|不包含|不在本次|不属于?本次|另行(?:招标|发包|设计|施工|委托)|甩项|本工程无|不涉及|不设|未设")
NEGATION_REACH = 15  # 命中词前后各看这么多字
MISSING_FLOOR = 3  # 资料里至少这么多处、施组一处没有，才算没写到
THIN_FLOOR, THIN_FILES, THIN_BID = 20, 3, 1  # 资料里 20 处以上、分在 3 份以上，施组只有 1 处，算写得太薄
# B15：有补疑事实时，施组至少要有一处让评审看出响应了补疑
ADDENDA_WORDS = re.compile(r"补疑|补遗|答疑|澄清")
FACT_EXCERPT = 40
# B15 比对前把同一尺寸的几种写法归成一种：3.0厚、3.0mm厚、3mm 都是 3mm，30*30 是 30×30，3米 是 3m
TRAILING_ZEROS = re.compile(r"(\d)\.(\d*?)0+(?!\d)")
THICKNESS = re.compile(r"(\d)(?:mm|MM|㎜|毫米)?厚")
MILLIMETRE = re.compile(r"(\d)(?:MM|㎜|毫米)")
METRE = re.compile(r"(\d)米")
TIMES = re.compile(r"(?<=\d)[*＊×xX](?=\d)")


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
    """提取成功的招标资料和图纸的文字；还没提取或报告读不了时为空，B14 就不报。"""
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


def b14_hits(project_dir: Path, drafts: Iterable[str]) -> list[dict]:
    """整份施组：图纸和招标资料里有、施组没写到或只写到一处的专业和系统（阻断，不在范围的说明理由放行）。"""
    hits = []
    for row in coverage_rows(source_texts(project_dir), "\n".join(drafts)):
        if not row.verdict:
            continue
        where = "、".join(f"{file} {count} 处" for file, count in row.sources.most_common(2))
        written = "一处没写到" if row.bid == 0 else f"只写到 {row.bid} 处"
        hits.append(hit("B14", f"coverage|{row.name}",
                        f"图纸和招标资料里有{row.name}（{len(row.sources)} 份共 {row.total} 处，如 {where}），"
                        f"施组全文{written}：在本次施工范围的补写部位、做法和验收；不在本次范围的，"
                        f"用户说明理由后记下放行（R15、Q3）"))
    return hits


def term_facts(fact_card: dict | None) -> list[dict]:
    return [fact for fact in (fact_card or {}).get("facts") or []
            if isinstance(fact, dict) and fact.get("category") in TERM_CATEGORIES]


def term_form(text: str) -> str:
    """原词和正文比对用的写法：去掉空白，数字的几种写法归成一种，文字不动。"""
    form = TRAILING_ZEROS.sub(lambda match: match.group(1) + (f".{match.group(2)}" if match.group(2) else ""),
                              compact(text))
    form = MILLIMETRE.sub(r"\1mm", THICKNESS.sub(r"\1mm", form))
    return TIMES.sub("×", METRE.sub(r"\1m", form))


def term_written(term: str, body: str) -> bool:
    """body 已经过 term_form。数字开头或结尾的原词，前后不能紧挨着别的数字：3mm 不算在 13mm、2.5mm 里写到。"""
    form = term_form(term)
    lead = r"(?<![\d.])" if form[:1].isdigit() else ""
    tail = r"(?!\.?\d)" if form[-1:].isdigit() else ""
    return re.search(lead + re.escape(form) + tail, body) is not None


def b15_hits(fact_card: dict | None, drafts: Iterable[str]) -> list[dict]:
    """整份施组：确认过的补疑、合同条款事实，登记的原词要全部写到；有补疑事实时全文要提到补疑或答疑。
    一条事实最多一条命中，说明理由也按事实记。比对去掉空白和版式标记，表格里写到的也算；同一尺寸的不同写法
    （3.0厚、3.0mm厚、3mm）算写到。"""
    facts = term_facts(fact_card)
    if not facts:
        return []
    body = term_form("\n".join(line for text in drafts for line in visible_lines(text)))
    hits = []
    for fact in facts:
        fact_id, category = str(fact.get("id") or "事实"), fact["category"]
        excerpt = str(fact.get("text") or "")[:FACT_EXCERPT]
        terms = [str(term) for term in fact.get("verbatim_terms") or [] if len(compact(str(term))) >= 2]
        missing = [term for term in terms if not term_written(term, body)]
        if not terms:
            hits.append(hit("B15", f"fact|{fact_id}", f"{category}事实 {fact_id}（{excerpt}）没登记要原样写出的词，"
                            "核对不了：回阶段 3 补 verbatim_terms，施组用不上的说明理由（Q3）"))
        elif missing:
            quoted = "”“".join(missing)
            hits.append(hit("B15", f"fact|{fact_id}", f"{category}事实 {fact_id}（{excerpt}）的原词“{quoted}”施组全文"
                            "没写到：在相应做法、质量或工期措施里原样写出；施组确实用不上的，用户说明理由后记下放行（Q3）"))
    if any(fact["category"] == ADDENDA_CATEGORY for fact in facts) and not ADDENDA_WORDS.search(body):
        hits.append(hit("B15", "addenda-mention", "事实卡有补疑事实，施组全文没提到补疑、答疑或澄清：在按补疑改过的做法处"
                        "写明依据补疑，评审才看得出响应了补疑（Q3）"))
    return hits


def table_lines(rows: list[CoverageRow]) -> list[str]:
    order = {"没写到": 0, "写得太薄": 1, "": 2}
    lines = ["| 专业/系统 | 资料处数 | 资料份数 | 施组处数 | 结论 | 出现最多的资料 |", "|---|---|---|---|---|---|"]
    for row in sorted(rows, key=lambda row: (order[row.verdict], -row.total)):
        top = "、".join(f"{file}（{count}）" for file, count in row.sources.most_common(2))
        lines.append(f"| {row.name} | {row.total} | {len(row.sources)} | {row.bid} | {row.verdict or '—'} | {top} |")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description="图纸和招标资料里的专业、系统，施组写到了没有（B14）。"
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
