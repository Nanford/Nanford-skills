"""Readability hint of hefeishizu-bid: W18, an item draft that reads like a code sheet rather than an argued 施组.

INPUT: one item draft's Markdown text and its title; text helpers from text_gates.
OUTPUT: readability_stats(text) (table share, median sentence length, 第N日 codes and rationale words per 1000
        characters of body prose) and w18_hits(text, title) -> [{gate: "W18", match, message}], one hit per measure
        over its limit; called by check_qingtian_gates.raw_item_hits for every item.
POS: style layer of the step-4 gates next to W6 (check_content_quality). 2026-12-07 用户定 A after a real 青天
     score sheet: on the same project a comparable rival scored about 16 points above ours with prose that gives
     reasons, short sentences and few table blocks; ours put a large share of the text in tables, wrote long
     stacked sentences, relative day codes (第15日) throughout and almost no 因此、避免、以便. The limits are
     heuristics 【推断】 calibrated on those two bids, so W18 only hints (W items never block, 决策 4a-2A); a
     chapter that is tabular by nature (machinery, labour, materials, schedule) is not checked for table share,
     and the 工程概况 (facts, not methods) not for rationale words. Per chapter the rival's median sentence was
     30-38 characters and its 第N日 0-0.2 per 1000, ours 61-106 and 0.7-16.2.
"""

from __future__ import annotations

import re
import statistics

from text_gates import body_lines, compact, hit, visible_lines

TABLE_SHARE_MAX = 0.30  # 表格文字占本项可见文字的比例
SENTENCE_MEDIAN_MAX = 50  # 正文句子长度的中位数（字）
DAY_CODES_PER_K_MAX = 2.0  # 正文每千字“第N日”个数
RATIONALE_PER_K_MIN = 0.5  # 正文每千字说理由的词个数
MIN_PROSE_CHARS = 800  # 正文不足这么多字的项不算密度
MIN_SENTENCES = 8
SENTENCE_MIN_CHARS = 5  # 短于这个的切片（编号、半句）不算句子
SENTENCE_END = re.compile(r"[。；！？!?]")
DAY_CODE = re.compile(r"第\s*\d+\s*(?:[–—\-~～至]\s*\d+\s*)?日")
RATIONALE = re.compile(r"因此|避免|防止|以便|否则|作用是|目的是")
# 天然是表格的项（机械设备、劳动力、物资、进度计划）不查表格占比
TABULAR_TITLE = re.compile(r"机械|设备|劳动力|物资|材料|进度计划|横道|网络图")
# 工程概况写的是事实，不是做法：不查说理由的词（对照的高分标书概况一章每千字也只有 0.15 处）
FACT_TITLE = re.compile(r"概况")


def table_chars(text: str) -> int:
    """表格单元格里看得见的字数：和 visible_lines 同一套渲染，竖线、分隔行和单元格换行标记不算。"""
    rows = "\n".join(raw for raw in text.splitlines() if raw.strip().startswith("|"))
    return sum(len(compact(line)) for line in visible_lines(rows))


def readability_stats(text: str) -> dict:
    """本项的四个读感指标；正文只算段落（不含标题、表格、图片），表格占比按可见文字算。"""
    prose = "".join(compact(line) for line in body_lines(text))
    visible = sum(len(compact(line)) for line in visible_lines(text))
    sentences = [len(part) for part in SENTENCE_END.split(prose) if len(part) >= SENTENCE_MIN_CHARS]
    per_k = 1000 / len(prose) if prose else 0.0
    return {
        "prose_chars": len(prose),
        "table_share": table_chars(text) / visible if visible else 0.0,
        "sentences": len(sentences),
        "sentence_median": statistics.median(sentences) if sentences else 0,
        "day_codes_per_k": len(DAY_CODE.findall(prose)) * per_k,
        "rationale_per_k": len(RATIONALE.findall(prose)) * per_k,
    }


def w18_hits(text: str, title: str, *, framed: bool = False) -> list[dict]:
    """本项读起来像代码表还是像论述（2026-12-07 用户定 A）：表格文字占比过高、长句堆叠、正文满是“第N日”、
    几乎不写为什么这样做，每超一项提示一条。只提示，写不短的长句、确实要用日序的说明理由。"""
    stats = readability_stats(text)
    hits = []
    # 打开“整节带框”的项目照参考施组排表（R16 的例外，2026-12-16 用户定），表格占比不提示
    if not framed and not TABULAR_TITLE.search(title) and stats["table_share"] > TABLE_SHARE_MAX:
        hits.append(hit("W18", "table-share", f"表格文字占本项 {stats['table_share']:.0%}（超过 {TABLE_SHARE_MAX:.0%}）："
                        "措施、做法改回成段论述，表格只留机械、劳动力、物资、进度、控制点这类天然成表的内容（R16）"))
    if stats["prose_chars"] < MIN_PROSE_CHARS:
        return hits
    if stats["sentences"] >= MIN_SENTENCES and stats["sentence_median"] > SENTENCE_MEDIAN_MAX:
        hits.append(hit("W18", "long-sentences", f"正文句子长度中位数 {stats['sentence_median']:.0f} 字（超过 "
                        f"{SENTENCE_MEDIAN_MAX} 字）：一句只说一件事，逗号串起来的几道工序拆成几句，专家复核读得顺（Q6）"))
    if stats["day_codes_per_k"] > DAY_CODES_PER_K_MAX:
        hits.append(hit("W18", "day-codes", f"正文每千字 {stats['day_codes_per_k']:.1f} 个“第N日”（超过 "
                        f"{DAY_CODES_PER_K_MAX:g} 个）：日序留在进度表里，正文写成“主体完成后”“竣工验收前一周”这样的节点"
                        "或几月几日前后，读起来才不像代码表（Q6）"))
    if not FACT_TITLE.search(title) and stats["rationale_per_k"] < RATIONALE_PER_K_MIN:
        hits.append(hit("W18", "no-rationale", f"正文每千字只有 {stats['rationale_per_k']:.1f} 处写为什么这样做（因此、"
                        f"避免、防止、以便、否则、目的是等，少于 {RATIONALE_PER_K_MIN:g} 处）：关键做法后面写一句这样做"
                        "是为了防止什么问题、换来什么结果，评审 AI 要引用理由给分（Q3）"))
    return hits
