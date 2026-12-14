"""模拟青天的自评：评分标准、评审材料、评分记录和自评报告（2026-11-09 用户定 1A、2A、3A、4A）。

INPUT: <project>/project-state.json；analysis/rule-card.json（评审内容、档次原文）；analysis/extraction-report.json 和
       它列出的招标文件提取文本（ref 回查）；output/施工组织设计.docx；review/gate-report.json（经
       final_gate.report_issues）；review/自评/评分标准.json；--record 指向的评分表 JSON；
       templates/real-score-reference.json（经 real_score_reference，真实得分参照）。
OUTPUT: review/自评/评分标准.json（--init-standard 出候选）；评审材料.md 和 评分-待填.json（--packet；长篇另在
        分批/ 下每项出一份评审材料和评分表，整体打分的再出一份整体评分表）；
        自评记录.json 和 自评报告.md（--record）；外部标书体检.json 和 外部标书体检报告.md（--audit-pdf
        离线体检外部/历史已投 PDF，并支持配合 --real-scores 做真实青天得分分布复盘校准；体检同时对照本项目
        图纸和招标资料，列出 PDF 里没写到或只写到一处的专业、系统，即门禁 B14）；
        自评报告总表下面和外部标书体检报告里都有“真实得分参照”一节（一场真实评标的技术分分布；模拟分只比最高分和
        中位数，不给名次；--real-scores 的均值估一个参照名次）；self_score_summary() 给进度摘要的一行；命令行。
POS: 阶段 7 之后可选的一步，不是门禁：不进任何阶段的完成条件，不进门禁的 ready，也不挡任何确认。分数是模拟的
     【推断】：脚本只按招标文件的评分标准和导则 2.2.2 的打分规则核对格式和边界，总分由脚本算；稿子好不好由独立
     评审人（新会话或子代理）判断，做法见 references/self-score.md。模拟自评只评本 Skill 出的、过了阶段 7
     的成品（2A、3A）；外部或历史已投 PDF 可通过 --audit-pdf 在本机离线体检并结合 --real-scores 复盘校准，
     不改阶段状态、不覆盖本成品自评记录。类人评审预演（rehearsal.py）仍然不出分数。
     打分口径（2026-12-07 用户定 A）：从分值的 75% 起评，高于起评分要写加分依据 gains；本项写了硬伤 defects
     的，分数低于分值的 90%；整体打分的评审因素任一项有硬伤，整体分同样低于 90%。
     硬伤种类（DEFECT_KINDS）在长篇对照复盘（2026-12-09，用户定 a、b）加了两类：预警分级前后不一致或最高一级
     要人留在危险区，正文时段和进度计划不符或分档区间共用端点。门禁抓不到，交给评审人逐章核对。
     长篇（上限超过 100 页，长篇第 4 步，用户定每章一批）：评审人一次读不完几百页，按评审内容一章一批评，各批的
     评分表交给 --record 一起存，脚本拼成一份再按同样的规则核对、加总分。

review/自评/评分标准.json（招标文件怎么打分，对照原文核实后 checked 改 true）:
  {"schema": "hfsz-self-score-standard/1",
   "units": [{"id": "U1", "name": 评审因素原文, "points": 分值, "items": [评审内容编号, ...],
              "method": 区间|固定分值, "bands": [{"name", "low", "high", "low_closed", "high_closed"}]（区间），
              "values": [分值, ...]（固定分值）, "criteria_text": 评分标准原文,
              "points_ref": ref, "criteria_ref": ref, "checked": bool}]}
  示范文本是一个评审因素（施工组织设计 100 分）整体打分，各项评审内容都归它；逐项给分值的招标文件拆成多个。
评分表（--record 的输入，--packet 出空表）:
  {"docx_sha256", "reviewer": 新会话|子代理,
   "items": [{"no", "title"?, "provided", "band", "score", "evidence": [成品原文], "reason", "full_reason",
              "gains": [加分依据], "defects": [硬伤], "lost": [失分点], "fix": [怎么改]}],
   "units": [{"id", "band", "score", "reason", "full_reason"}]（只写含多项评审内容、整体打分的评审因素）}
review/自评/自评记录.json:
  {"schema": "hfsz-self-score/1", "docx_sha256", "standard_sha256", "recorded_at", "reviewer", "items",
   "units": [{"id", "name", "points", "band", "score", "reason", "full_reason"}], "total", "total_points"}
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

from check_content_quality import repetition_hits
from consistency_gates import (code_sequence_hits, facility_conflict_hits, parameter_conflict_hits,
                               relative_timeline_hits, single_crane_group_hits, unit_object_hits)
from coverage_gates import b14_hits
from docx_effective_format import W
from fact_resource_cards import FACT_CARD_FILE
from final_gate import report_issues
from project_cards import (FINISHED_DOCX, RULE_CARD_FILE, TECH_SCOPE, clause_keywords, file_sha256,
                           load_json, load_project, now_text, scoped_clauses)
from real_score_reference import load_reference, position, reference_lines
from response_matrix import LONGFORM_MIN_LIMIT, item_heading, page_limit_value
from rule_card_fields import RefLookup, cell, has_text, ref_issues, ref_text, tender_outputs
from scan_docx_hygiene import is_heading1, load_parts, style_context
from tender_text import TextIndex, build_index, find_all, ref_at
from text_gates import DATE_UNITS, compact, number_tokens, w11_hits

SELF_SCORE_DIR = "review/自评"
STANDARD_FILE = f"{SELF_SCORE_DIR}/评分标准.json"
PACKET_FILE = f"{SELF_SCORE_DIR}/评审材料.md"
BLANK_FILE = f"{SELF_SCORE_DIR}/评分-待填.json"
BATCH_DIR = f"{SELF_SCORE_DIR}/分批"  # 长篇每章一批（长篇第 4 步）
RECORD_FILE = f"{SELF_SCORE_DIR}/自评记录.json"
REPORT_FILE = f"{SELF_SCORE_DIR}/自评报告.md"
AUDIT_FILE = f"{SELF_SCORE_DIR}/外部标书体检.json"
AUDIT_REPORT_FILE = f"{SELF_SCORE_DIR}/外部标书体检报告.md"
FACT_VIEW = "analysis/project-facts.md"
GUIDE = "references/self-score.md"
STANDARD_SCHEMA = "hfsz-self-score-standard/1"
RECORD_SCHEMA = "hfsz-self-score/1"
AUDIT_SCHEMA = "hfsz-pdf-audit/1"
AUDIT_CODE_RE = re.compile(r"(?:GB|JGJ|DB\d+|CJJ|CECS|SL|JTJ|DL|YD|XF)(?:/T|/Z)?\s*\d{3,5}(?:[.\-]\d{1,4})?(?:-\d{4})?")
# 写稿的会话看过矩阵和中间稿，评自己的稿有盲区；分数比预演的薄弱点更容易被带偏，所以只认独立的评审人
REVIEWERS = ("新会话", "子代理")
RANGE_METHOD, VALUE_METHOD = "区间", "固定分值"  # 导则 2.2.2 方法 1、方法 2
METHODS = (RANGE_METHOD, VALUE_METHOD)
NOT_PROVIDED = "未提供"
SIMULATED = "模拟，不是青天的评分"
# 导则 2.2.2 方法 1：评分在该项分值 60% 及以下、90% 及以上的，须提出充足理由；方法 2：100% 和 0 分须写明充足理由
LOW_SHARE, HIGH_SHARE = 0.6, 0.9
# 打分口径（2026-12-07 用户定 A）：一个真实项目同一版成品三次模拟 90.5～92 分，真实技术分 70.86 分，评审人
# "找到证据就给优秀"系统性偏高。改为从分值的 75%（示范文本良好档 60～90 的中值）起评，往上加要说清加在哪；
# 硬伤（HIGH_SHARE 封顶）不再只扣几分。75% 是经验取值【推断】，攒到更多真实得分后再校
ANCHOR_SHARE = 0.75
CALIBRATION_NOTE = ("2026-12 一个真实项目，同一版成品三次模拟 90.5～92 分，真实技术分（5 位评委平均）70.86 分。"
                    "此后改为从分值的 75% 起评、硬伤封顶，仍没有用足够多的真实得分校准")
EPSILON = 1e-9
MIN_QUOTE_CHARS, MAX_QUOTE_CHARS = 6, 200
MAX_REASON_CHARS = 400
MAX_ENTRY_CHARS = 200
# 自评只说得分理由和失分点，不预测入围和中标（不承诺分数）。只抓肯定式的说法，"入围后复核""中标后进场"不算
PROMISE_WORDS = re.compile(
    r"稳了|稳拿|稳进|稳中|必中|必进|包中|十拿九稳"
    r"|(?:能|可以|可|肯定|一定|准能|保证)(?:中标|入围|进入?前\s*[0-9一二三四五六七八九十]+\s*名?)"
    r"|保证(?:得分|高分|优秀)")
SHEET_FIELDS = {"docx_sha256", "reviewer", "items", "units"}
RECORD_ITEM_FIELDS = ("no", "provided", "band", "score", "evidence", "reason", "full_reason", "gains", "defects",
                      "lost", "fix")
ITEM_FIELDS = {"title", *RECORD_ITEM_FIELDS}
UNIT_FIELDS = {"id", "band", "score", "reason", "full_reason"}
LIST_LABELS = {"gains": "加分依据", "defects": "硬伤", "lost": "失分点", "fix": "怎么改"}
DEFECT_MARK = "【硬伤】"
# 硬伤是机器能复算、能查出来的错，青天公开架构里有跨表跨章复算和现行规范核查（hefei-rules.md 第三节）
# 后两类是长篇对照复盘（2026-12-09，用户定 a、b）加的：门禁的正则抓不到，交给评审人逐章核对
DEFECT_KINDS = ("跨章、跨表的数值、编号或代号对不上；规范编号写错或写成已废止的版本；计量单位和对象对不上；"
                "关键内容只在图片里、正文没有对应的数值；和招标文件、补疑、图纸或事实卡不符；"
                "同一预警等级在不同地方的阈值或动作不一致，或最高一级要人留在危险区作业；"
                "正文写的工作时段和进度计划不符，或分档区间相邻两档共用端点")
DONE, STALE, UNREADABLE, NOT_DONE = "已做", "要重评", "记录读不出", "未做"
# 示范文本的档次写法"一般得0分＜F≤60分"；只用来出候选，核实靠人对原文
BAND_TEXT = re.compile(r"(?P<name>[一-鿿]{2,4}?)得?(?P<low>\d+(?:\.\d+)?)分?(?P<lo>[＜<≤])F"
                       r"(?P<hi>[＜<≤])(?P<high>\d+(?:\.\d+)?)分?")
POINTS_TEXT = r"施工组织设计[：:，,（(]?(\d+(?:\.\d+)?)分"
MAX_FACTOR_CHARS = 1200  # 评审因素那句到档次那句之间，示范文本是十项评审内容加一句"包括但不限于"


# ---------- 数字和档次 ----------

def is_number(value: object) -> bool:
    """分值和得分：不收 true/false，最多两位小数（示范文本 3.2.2：技术得分保留小数点后两位）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return False
    return abs(round(value, 2) - value) < EPSILON


def number_text(value: float) -> str:
    """100.0 写成 100，85.50 写成 85.5。"""
    text = format(round(value, 2), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def to_number(text: str) -> int | float:
    value = float(text)
    return int(value) if value.is_integer() else value


def band_text(band: dict) -> str:
    low_mark = "≤" if band["low_closed"] else "＜"
    high_mark = "≤" if band["high_closed"] else "＜"
    return f"{number_text(band['low'])}{low_mark}F{high_mark}{number_text(band['high'])}"


def in_band(band: dict, score: float) -> bool:
    above = score >= band["low"] if band["low_closed"] else score > band["low"]
    below = score <= band["high"] if band["high_closed"] else score < band["high"]
    return above and below


def needs_full_reason(unit: dict, score: float) -> bool:
    points = unit["points"]
    if unit["method"] == VALUE_METHOD:
        return abs(score - points) < EPSILON or abs(score) < EPSILON
    return score <= points * LOW_SHARE + EPSILON or score >= points * HIGH_SHARE - EPSILON


def full_reason_rule(unit: dict) -> str:
    if unit["method"] == VALUE_METHOD:
        return "评为满分或 0 分，要写充足理由 full_reason（导则 2.2.2 方法 2）"
    return "评分在分值的 60% 及以下或 90% 及以上，要写充足理由 full_reason（导则 2.2.2 方法 1）"


def anchor_score(unit: dict) -> float:
    return unit["points"] * ANCHOR_SHARE


def defect_cap(unit: dict) -> float:
    """写了硬伤的，分数要低于这个数。示范文本的区间法就是进不了优秀档。"""
    return unit["points"] * HIGH_SHARE


def scale_text(unit: dict) -> str:
    if unit["method"] == VALUE_METHOD:
        return "、".join(number_text(value) for value in unit["values"]) + " 分（未提供的 0 分）"
    return "；".join(f"{band['name']} {band_text(band)}" for band in unit["bands"])


# ---------- 评分标准 ----------

def band_entry_issues(band: object, index: int, label: str) -> list[str]:
    if not isinstance(band, dict) or not has_text(band.get("name")) or band.get("name") == NOT_PROVIDED \
            or not is_number(band.get("low")) or not is_number(band.get("high")) \
            or not isinstance(band.get("low_closed"), bool) or not isinstance(band.get("high_closed"), bool):
        return [f"{label}第 {index} 档要有 name、low、high、low_closed、high_closed（name 不能叫“{NOT_PROVIDED}”）"]
    if band["low"] >= band["high"]:
        return [f"{label}第 {index} 档“{band['name']}”的下限要小于上限"]
    return []


def band_issues(bands: object, points: float, label: str) -> list[str]:
    """档次要从 0 连到分值，相邻两档的边界只归一边：导则 1.3.3（2）要求打分区间连续不间断。"""
    if not isinstance(bands, list) or not bands:
        return [f"{label}：区间法要按原文列出各档次 bands"]
    issues = [issue for index, band in enumerate(bands, 1) for issue in band_entry_issues(band, index, label)]
    if issues:
        return issues
    names = [band["name"] for band in bands]
    if len(set(names)) != len(names):
        issues.append(f"{label}：档次名称重复")
    if bands[0]["low"] != 0 or bands[-1]["high"] != points:
        issues.append(f"{label}：档次要从 0 分连到分值 {number_text(points)} 分，核对抄录")
    for left, right in zip(bands, bands[1:]):
        if left["high"] != right["low"] or left["high_closed"] == right["low_closed"]:
            issues.append(f"{label}：“{left['name']}”和“{right['name']}”之间断开或重叠，核对抄录；"
                          "招标文件原文确实如此的，告诉用户")
    return issues


def value_issues(values: object, points: float, label: str) -> list[str]:
    if not isinstance(values, list) or not values or not all(is_number(value) for value in values):
        return [f"{label}：固定分值法要按原文列出可取的分值 values"]
    if values != sorted(set(values)) or values[0] <= 0 or values[-1] != points:
        return [f"{label}：values 要从小到大、不重复、都大于 0，最大的等于分值 {number_text(points)} 分（0 分只给未提供的）"]
    return []


def scale_issues_of(unit: dict, label: str) -> list[str]:
    method = unit.get("method")
    if method not in METHODS:
        return [f"{label}：method 只能是 {'、'.join(METHODS)}"]
    unused = "values" if method == RANGE_METHOD else "bands"
    issues = [] if not unit.get(unused) else [f"{label}：{method}不用 {unused}，留空列表"]
    if method == RANGE_METHOD:
        return issues + band_issues(unit.get("bands"), unit["points"], label)
    return issues + value_issues(unit.get("values"), unit["points"], label)


def unit_issues(unit: object, index: int, lookup: RefLookup) -> list[str]:
    label = f"评分标准第 {index} 个评审因素"
    if not isinstance(unit, dict) or unit.get("id") != f"U{index}":
        return [f"{label}：id 要按顺序写 U{index}"]
    issues = [] if has_text(unit.get("name")) else [f"{label}：要写评审因素原文 name"]
    if not is_number(unit.get("points")) or unit["points"] <= 0:
        return issues + [f"{label}：分值 points 要写大于 0 的数字"]
    numbers = unit.get("items")
    if not isinstance(numbers, list) or not numbers or not all(isinstance(no, int) and not isinstance(no, bool)
                                                               for no in numbers):
        issues.append(f"{label}：items 要列出它打分的评审内容编号")
    issues += scale_issues_of(unit, label)
    if not has_text(unit.get("criteria_text")):
        issues.append(f"{label}：要照抄评分标准原文 criteria_text")
    issues += ref_issues(unit.get("points_ref"), f"{label}的分值出处", lookup)
    issues += ref_issues(unit.get("criteria_ref"), f"{label}的评分标准出处", lookup)
    if unit.get("checked") is not True:
        issues.append(f"{label}：待核对（对照招标文件原文核实分值、档次和覆盖哪几项后，把 checked 改为 true）")
    return issues


def coverage_issues(units: list, items: dict[int, str]) -> list[str]:
    """每项评审内容都要归到一个评审因素，只归一个：未提供的，不得分，漏一项就是总分算错。"""
    owners: dict[int, list[str]] = {}
    for unit in units:
        if not isinstance(unit, dict) or not isinstance(unit.get("items"), list):
            continue  # 结构问题由 unit_issues 报
        for no in unit["items"]:
            owners.setdefault(no, []).append(str(unit.get("id")))
    issues = [f"评分标准没有覆盖第 {no} 项“{title}”" for no, title in items.items() if no not in owners]
    issues += [f"第 {no} 项归到了 {'、'.join(ids)} 几个评审因素，只能归一个" for no, ids in owners.items() if len(ids) > 1]
    issues += [f"规则卡没有第 {no} 项评审内容" for no in owners if no not in items]
    return issues


def standard_issues(standard: dict, items: dict[int, str], lookup: RefLookup) -> list[str]:
    if standard.get("schema") != STANDARD_SCHEMA:
        return [f"评分标准的 schema 应为 {STANDARD_SCHEMA}"]
    units = standard.get("units")
    if not isinstance(units, list) or not units:
        return ["评分标准至少要有一个评审因素 units"]
    issues = [issue for index, unit in enumerate(units, 1) for issue in unit_issues(unit, index, lookup)]
    return issues + coverage_issues(units, items)


def rule_items(project_dir: Path) -> dict[int, str]:
    card = load_json(project_dir / RULE_CARD_FILE, "规则卡")
    entries = (card.get("review_items") or {}).get("value") or []
    items = {entry["no"]: str(entry.get("title") or "").strip() for entry in entries
             if isinstance(entry, dict) and isinstance(entry.get("no"), int)}
    if not items:
        raise ValueError("规则卡里没有评审内容，先完成阶段 2")
    return dict(sorted(items.items()))


def load_standard(project_dir: Path) -> dict:
    path = project_dir / STANDARD_FILE
    if not path.is_file():
        raise ValueError(f"还没有评分标准 {STANDARD_FILE}：先运行 --init-standard 出候选，再对照招标文件核实")
    return load_json(path, "评分标准")


# ---------- 评分标准的候选 ----------

def tender_indexes(project_dir: Path) -> list[TextIndex]:
    indexes = []
    for name, output in tender_outputs(project_dir).items():
        try:
            indexes.append(build_index(name, output.read_text(encoding="utf-8")))
        except OSError:
            continue
    return indexes


def first_hit(indexes: list[TextIndex], pattern: str) -> tuple[TextIndex, re.Match] | None:
    hits = find_all(indexes, pattern, limit=1)
    return hits[0] if hits else None


def hit_ref(hit: tuple[TextIndex, re.Match] | None) -> dict | None:
    return ref_at(hit[0], hit[1].start()) if hit else None


def criteria_candidate(points_hit: tuple[TextIndex, re.Match] | None,
                       grading_hit: tuple[TextIndex, re.Match] | None, grading: str) -> str | None:
    """评分标准原文的候选：从"施工组织设计 100 分"连到档次那句；两处离得远或不在一个文件里，只取档次那句。"""
    if points_hit and grading_hit and points_hit[0] is grading_hit[0] \
            and 0 <= grading_hit[1].start() - points_hit[1].start() <= MAX_FACTOR_CHARS:
        return points_hit[0].flat[points_hit[1].start():grading_hit[1].end()]
    return grading or None


def candidate_bands(text: str) -> list[dict]:
    return [{"name": match["name"], "low": to_number(match["low"]), "high": to_number(match["high"]),
             "low_closed": match["lo"] == "≤", "high_closed": match["hi"] == "≤"}
            for match in BAND_TEXT.finditer(compact(text))]


def candidate_unit(project_dir: Path, items: dict[int, str]) -> dict:
    """按示范文本的结构出一个候选：施工组织设计整体打分，各项都归它。逐项给分值的招标文件，核实时按原文拆开。"""
    card = load_json(project_dir / RULE_CARD_FILE, "规则卡")
    grading = str((card.get("grading") or {}).get("value") or "")
    indexes = tender_indexes(project_dir)
    bands = candidate_bands(grading)
    points_hit = first_hit(indexes, POINTS_TEXT)
    grading_hit = first_hit(indexes, re.escape(compact(grading))) if grading else None
    points = to_number(points_hit[1].group(1)) if points_hit else (bands[-1]["high"] if bands else None)
    return {"id": "U1", "name": "施工组织设计", "points": points, "items": list(items),
            "method": RANGE_METHOD if bands else None, "bands": bands, "values": [],
            "criteria_text": criteria_candidate(points_hit, grading_hit, grading),
            "points_ref": hit_ref(points_hit), "criteria_ref": hit_ref(grading_hit), "checked": False}


def init_standard(project_dir: Path) -> dict:
    """出评分标准的候选，不覆盖已有的：核实过的标准被重出一遍，用户的核对就白做了。"""
    project_dir, _ = load_project(project_dir)
    path = project_dir / STANDARD_FILE
    if path.exists():
        raise ValueError(f"已有评分标准 {STANDARD_FILE}，不覆盖；确实要重出，先把它删掉")
    items = rule_items(project_dir)
    standard = {"schema": STANDARD_SCHEMA, "units": [candidate_unit(project_dir, items)]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(standard, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"file": str(path), "issues": standard_issues(standard, items, RefLookup(project_dir))}


def check_standard(project_dir: Path) -> list[str]:
    project_dir, _ = load_project(project_dir)
    return standard_issues(load_standard(project_dir), rule_items(project_dir), RefLookup(project_dir))


# ---------- 成品和评审前提 ----------

def paragraph_text(paragraph: ElementTree.Element) -> str:
    return "".join(node.text or "" for node in paragraph.iter(W + "t")).strip()


def finished_sections(docx: Path, items: dict[int, str]) -> dict[int, list[str]]:
    """成品正文按一级标题分节：评审内容编号 -> 各段文字。第一个一级标题之前是封面和目录，不归哪一项。"""
    parts = load_parts(docx.read_bytes())
    context = style_context(parts)
    document = parts["xml"].get("word/document.xml")
    body = None if document is None else document.find(W + "body")
    numbers = {compact(item_heading(no, title)): no for no, title in items.items()}
    sections: dict[int, list[str]] = {no: [] for no in items}
    current: int | None = None
    for paragraph in [] if body is None else body.iter(W + "p"):
        text = paragraph_text(paragraph)
        if is_heading1(paragraph, context):
            current = numbers.get(compact(text))
        elif current is not None and text:
            sections[current].append(text)
    return sections


def precondition_issues(project_dir: Path, state: dict) -> list[str]:
    """只评过了阶段 7 的成品（2A）：阶段 7 已完成，门禁报告记的就是现在这份成品。"""
    if state["stages"].get("7") != "done":
        return ["阶段 7 还没完成：模拟自评只评过了门禁的成品"]
    docx = project_dir / FINISHED_DOCX
    if not docx.is_file():
        return [f"没有成品 {FINISHED_DOCX}"]
    return [f"阶段 7 之后成品有变化：{issue}" for issue in report_issues(project_dir, file_sha256(docx))]


def bullets(issues: list[str]) -> str:
    return "\n".join(f"- {issue}" for issue in issues)


def scoring_context(project_dir: Path, state: dict) -> dict:
    """出评审材料和存评分都要的东西：前提成立、评分标准核实过，再读成品分节。"""
    issues = precondition_issues(project_dir, state)
    if issues:
        raise ValueError("还不能模拟自评：\n" + bullets(issues))
    items = rule_items(project_dir)
    standard = load_standard(project_dir)
    issues = standard_issues(standard, items, RefLookup(project_dir))
    if issues:
        raise ValueError("评分标准不符合要求：\n" + bullets(issues))
    docx = project_dir / FINISHED_DOCX
    return {"items": items, "standard": standard, "standard_sha256": file_sha256(project_dir / STANDARD_FILE),
            "docx_sha256": file_sha256(docx), "sections": finished_sections(docx, items)}


# ---------- 评审材料 ----------

def unit_lines(unit: dict) -> list[str]:
    covered = "、".join(f"第 {no} 项" for no in unit["items"])
    how = "所列评审内容整体打一个分" if len(unit["items"]) > 1 else "单独打分"
    return [f"### {unit['id']}　{unit['name']}（{number_text(unit['points'])} 分，{unit['method']}，{how}）", "",
            f"- 覆盖：{covered}", f"- 可打的分：{scale_text(unit)}", f"- 原文：{unit['criteria_text']}",
            f"- 出处：{ref_text(unit['criteria_ref'])}", ""]


def rule_lines(units: list[dict]) -> list[str]:
    """打分口径写进评审材料：评审人一打开就看到起评分和封顶线，不靠提示词记住。真实得分不写进来，免得评审人往上凑。"""
    lines = ["## 二、打分口径", ""]
    for unit in units:
        anchor, cap = number_text(anchor_score(unit)), number_text(defect_cap(unit))
        lines.append(f"- {unit['id']}：每项从 {anchor} 分起评（分值的 75%）；高于 {anchor} 分的，在 gains 逐条写加分依据；"
                     f"写了硬伤 defects 的，分数要低于 {cap} 分")
    return lines + [
        "- 加分只认本项目特有的内容：具体部位、工程量、图纸参数、工序安排，去掉项目名后仍然只适用于本项目。"
        "通用做法、规范条文转述、没有依据的数字不加分",
        f"- 硬伤逐条写清在哪、错在哪：{DEFECT_KINDS}。拿不准的（如规范是否已改版、改了编号）不算硬伤，"
        "写进 lost 并标【存疑】：一条硬伤就封顶，误判比漏判代价大",
        "- 整体打分的评审因素，任一项写了硬伤，整体分也要低于分值的 90%", ""]


def packet_text(context: dict) -> str:
    lines = ["# 模拟自评的评审材料", "",
             f"> {SIMULATED}。评审人只看这份材料和事实卡 {FACT_VIEW}，不看响应矩阵、中间稿、门禁报告和写稿时的对话。",
             f"> 成品 {FINISHED_DOCX}，sha256 {context['docx_sha256']}。成品再存过，这份材料作废。", "",
             "## 一、评分标准（招标文件原文）", ""]
    for unit in context["standard"]["units"]:
        lines += unit_lines(unit)
    lines += rule_lines(context["standard"]["units"])
    lines += ["## 三、成品正文（按一级标题分节）", ""]
    for no, title in context["items"].items():
        lines += [f"### 第 {no} 项　{title}", ""]
        for text in context["sections"][no] or ["（这一节没有正文）"]:
            lines += [text, ""]
    return "\n".join(lines)


def blank_sheet(context: dict) -> dict:
    multi = [unit for unit in context["standard"]["units"] if len(unit["items"]) > 1]
    return {"docx_sha256": context["docx_sha256"], "reviewer": "",
            "items": [{"no": no, "title": title, "provided": True, "band": None, "score": None, "evidence": [],
                       "reason": "", "full_reason": "", "gains": [], "defects": [], "lost": [], "fix": []}
                      for no, title in context["items"].items()],
            "units": [{"id": unit["id"], "band": None, "score": None, "reason": "", "full_reason": ""}
                      for unit in multi]}


def batch_packet_text(context: dict, no: int) -> str:
    """长篇一批的评审材料：本项所属评审因素的评分标准、打分口径和本项正文，别的项不放。"""
    unit = next(unit for unit in context["standard"]["units"] if no in unit["items"])
    title = context["items"][no]
    whole = (f"这一批只给本项打分；{unit['id']} 是整体打分，整体分等各项评完、在整体评分表里给。"
             if len(unit["items"]) > 1 else "这一批只给本项打分。")
    lines = [f"# 模拟自评的评审材料（分批：第 {no} 项）", "",
             f"> {SIMULATED}。长篇按评审内容一章一批评。评审人只看这份材料和事实卡 {FACT_VIEW}，不看响应矩阵、中间稿、"
             "门禁报告和写稿时的对话。" + whole,
             f"> 成品 {FINISHED_DOCX}，sha256 {context['docx_sha256']}。成品再存过，这份材料作废。", "",
             "## 一、评分标准（招标文件原文）", "", *unit_lines(unit), *rule_lines([unit]),
             "## 三、本项正文", "", f"### 第 {no} 项　{title}", ""]
    for text in context["sections"][no] or ["（这一节没有正文）"]:
        lines += [text, ""]
    return "\n".join(lines)


def whole_batch_text(context: dict, multi: list[dict]) -> str:
    """整体打分那一批：不再读全文，读各批填好的评分表给整体分。"""
    lines = ["# 模拟自评的整体评分（分批的最后一批）", "",
             f"> {SIMULATED}。各项都评完以后做这一批：读 分批/ 下各项填好的评分表（档次、分数、理由、硬伤和失分点），"
             "给整体打分的评审因素各一个整体分。整体分在所列各项的最低分和最高分之间；任一项写了硬伤，整体分低于分值的 90%。",
             f"> 成品 {FINISHED_DOCX}，sha256 {context['docx_sha256']}。", "", "## 一、评分标准（招标文件原文）", ""]
    for unit in multi:
        lines += unit_lines(unit)
    return "\n".join(lines + rule_lines(multi))


def write_json_file(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_batches(project_dir: Path, context: dict, blank: dict) -> list[str]:
    """长篇每章一批（长篇第 4 步，用户定）：每项一份评审材料和只含本项的评分表；有整体打分的再出一份整体评分表。
    分批/ 下旧的文件先清掉，免得换过成品后混进上一版的表。"""
    folder = project_dir / BATCH_DIR
    if folder.is_dir():
        for old in folder.glob("*"):
            if old.is_file():
                old.unlink()
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for entry in blank["items"]:
        stem = f"第{entry['no']:02d}项"
        (folder / f"{stem}-评审材料.md").write_text(batch_packet_text(context, entry["no"]), encoding="utf-8")
        write_json_file(folder / f"{stem}-评分-待填.json", {**blank, "items": [entry], "units": []})
        written.append(stem)
    multi = [unit for unit in context["standard"]["units"] if len(unit["items"]) > 1]
    if multi:
        (folder / "整体-评审材料.md").write_text(whole_batch_text(context, multi), encoding="utf-8")
        write_json_file(folder / "整体-评分-待填.json", {**blank, "items": []})
        written.append("整体")
    return written


def longform_project(project_dir: Path) -> bool:
    limit = page_limit_value(load_json(project_dir / RULE_CARD_FILE, "规则卡"))
    return limit is not None and limit > LONGFORM_MIN_LIMIT


def write_packet(project_dir: Path) -> dict:
    """给独立评审人的材料和空评分表。评审人只看这两样和事实卡，评完的表用 --record 存。长篇另出分批的材料和表。"""
    project_dir, state = load_project(project_dir)
    context = scoring_context(project_dir, state)
    packet, blank = project_dir / PACKET_FILE, project_dir / BLANK_FILE
    packet.parent.mkdir(parents=True, exist_ok=True)
    packet.write_text(packet_text(context), encoding="utf-8")
    sheet = blank_sheet(context)
    write_json_file(blank, sheet)
    batches = write_batches(project_dir, context, sheet) if longform_project(project_dir) else []
    return {"packet": str(packet), "blank": str(blank), "batches": batches,
            "batch_dir": str(project_dir / BATCH_DIR) if batches else ""}


# ---------- 评分表 ----------

def scale_issues(unit: dict, band: object, score: float, label: str) -> list[str]:
    points = unit["points"]
    if score < 0 or score > points:
        return [f"{label}：score 要在 0～{number_text(points)} 分之间"]
    if unit["method"] == VALUE_METHOD:
        issues = [] if score in unit["values"] else [f"{label}：固定分值只能取 {scale_text(unit)}"]
        return issues + ([] if band in (None, "") else [f"{label}：固定分值不分档次，band 留空"])
    named = next((entry for entry in unit["bands"] if entry["name"] == band), None)
    if named is None:
        return [f"{label}：band 只能是 {'、'.join(entry['name'] for entry in unit['bands'])}"]
    if not in_band(named, score):
        return [f"{label}：{number_text(score)} 分不在“{band}”档（{band_text(named)}）里；0 分只给未提供的"]
    return []


def judged_issues(judged: dict, unit: dict, label: str) -> list[str]:
    """档次和分数对得上评分标准；该写充足理由的写了。未提供的，不得分。"""
    score = judged.get("score")
    if not is_number(score):
        return [f"{label}：score 要写数字，最多两位小数"]
    if judged.get("provided") is False:
        issues = [] if score == 0 else [f"{label}：未提供的，不得分，score 只能是 0"]
        if judged.get("band") not in (None, "", NOT_PROVIDED):
            issues.append(f"{label}：未提供的，band 写“{NOT_PROVIDED}”或留空")
    else:
        issues = scale_issues(unit, judged.get("band"), score, label)
    if needs_full_reason(unit, score) and not has_text(judged.get("full_reason")):
        issues.append(f"{label}：{full_reason_rule(unit)}")
    return issues


def evidence_issues(entry: dict, no: int, sections: dict[int, list[str]], label: str) -> list[str]:
    """出处要逐字摘自本项的章节：给分理由要能溯源到成品（导则 1.3.1 溯源解析），写在别处的不算本项的。"""
    quotes = entry.get("evidence")
    if not isinstance(quotes, list) or not all(isinstance(quote, str) for quote in quotes):
        return [f"{label}：evidence 要写成列表，逐字摘成品原文"]
    if entry.get("provided") is not False and not quotes:
        return [f"{label}：至少摘一句本项章节里的成品原文作出处 evidence"]
    own = compact("".join(sections[no]))
    whole = compact("".join(text for section in sections.values() for text in section))
    issues = []
    for index, quote in enumerate(quotes, 1):
        text = compact(quote)
        if not MIN_QUOTE_CHARS <= len(text) <= MAX_QUOTE_CHARS:
            issues.append(f"{label}出处第 {index} 条要 {MIN_QUOTE_CHARS}～{MAX_QUOTE_CHARS} 个字：摘能定位的一句，不贴整段")
        elif text not in own:
            where = "在别的项的章节里，不在本项；写在别处的内容记进失分点" if text in whole else "在成品里查不到"
            issues.append(f"{label}出处第 {index} 条{where}：照成品原文逐字摘")
    return issues


def loss_issues(entry: dict, unit: dict, label: str) -> list[str]:
    """没给满分就要说清扣在哪；说了扣在哪，就要给怎么改。"""
    lost, fix, score = entry.get("lost"), entry.get("fix"), entry.get("score")
    if not isinstance(lost, list) or not isinstance(fix, list) or not is_number(score):
        return []  # 格式问题由 text_issues 和 judged_issues 报
    issues = []
    if score < unit["points"] - EPSILON and not lost:
        issues.append(f"{label}：没给满分，要在 lost 里写失分点")
    if lost and not fix:
        issues.append(f"{label}：写了失分点，要在 fix 里写怎么改")
    return issues


def calibration_issues(entry: dict, unit: dict, label: str) -> list[str]:
    """打分口径：高于起评分要说清加在哪；写了硬伤的不进分值的 90% 及以上。"""
    score, gains, defects = entry.get("score"), entry.get("gains"), entry.get("defects")
    if not is_number(score) or not isinstance(gains, list) or not isinstance(defects, list):
        return []  # 格式问题由 text_issues 和 judged_issues 报
    issues = []
    if score > anchor_score(unit) + EPSILON and not gains:
        issues.append(f"{label}：高于起评分 {number_text(anchor_score(unit))} 分，要在 gains 写本项目针对性的加分依据")
    if defects and score >= defect_cap(unit) - EPSILON:
        issues.append(f"{label}：写了硬伤 defects，分数要低于 {number_text(defect_cap(unit))} 分（分值的 90%）")
    return issues


def text_value_issues(name: str, text: object, label: str) -> list[str]:
    if text in (None, ""):
        return []
    if not isinstance(text, str):
        return [f"{label}的{name}要写文字"]
    limit = MAX_REASON_CHARS if name in ("理由", "充足理由") else MAX_ENTRY_CHARS
    issues = [] if len(text) <= limit else [f"{label}的{name}超过 {limit} 字：写判断和依据，不贴成品原文"]
    found = PROMISE_WORDS.search(text)
    if found:
        issues.append(f"{label}的{name}写了“{found.group()}”：模拟自评不预测入围和中标，只写得分理由和失分点")
    return issues


def text_issues(entry: dict, label: str, lists: tuple[str, ...] = tuple(LIST_LABELS)) -> list[str]:
    issues = [] if has_text(entry.get("reason")) else [f"{label}：要写理由 reason"]
    texts: list[tuple[str, object]] = [("理由", entry.get("reason")), ("充足理由", entry.get("full_reason"))]
    for key in lists:
        values = entry.get(key)
        if not isinstance(values, list) or not all(has_text(value) for value in values):
            issues.append(f"{label}：{LIST_LABELS[key]} {key} 要写成列表，没有就写空列表，不留空条目")
            continue
        texts += [(LIST_LABELS[key], value) for value in values]
    for name, text in texts:
        issues += text_value_issues(name, text, label)
    return issues


def item_issues(entry: dict, unit: dict, context: dict) -> list[str]:
    no = entry["no"]
    label = f"第 {no} 项"
    issues = [f"{label}：不记这个字段：{name}" for name in sorted(set(entry) - ITEM_FIELDS)]
    if "title" in entry and entry["title"] != context["items"][no]:
        issues.append(f"{label}：title 和规则卡的评审内容原文不一致")
    if not isinstance(entry.get("provided"), bool):
        return issues + [f"{label}：provided 写 true 或 false（成品里有没有这一项的内容）"]
    issues += judged_issues(entry, unit, label)
    issues += evidence_issues(entry, no, context["sections"], label)
    issues += text_issues(entry, label)
    return issues + loss_issues(entry, unit, label) + calibration_issues(entry, unit, label)


def items_issues(entries: object, context: dict, unit_of: dict[int, dict]) -> list[str]:
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        return ["items 要写成列表，每项评审内容一条"]
    if [entry.get("no") for entry in entries] != list(context["items"]):
        return [f"items 要按顺序逐项写第 1～{len(context['items'])} 项，一项不缺、不重复（未提供的也写一条）"]
    return [issue for entry in entries for issue in item_issues(entry, unit_of[entry["no"]], context)]


def spread_issues(entry: dict, unit: dict, scores: dict[int, float], label: str) -> list[str]:
    """整体分不能比最好的一项还高，也不能比最差的一项还低：否则说不清这个分是怎么来的。"""
    own = [scores[no] for no in unit["items"] if no in scores]
    score = entry.get("score")
    if len(own) != len(unit["items"]) or not is_number(score):
        return []
    if not min(own) - EPSILON <= score <= max(own) + EPSILON:
        return [f"{label}：整体分 {number_text(score)} 不在各项分 {number_text(min(own))}～{number_text(max(own))} 之间"]
    return []


def flawed_items(item_entries: object) -> list[int]:
    """写了硬伤的评审内容编号。"""
    if not isinstance(item_entries, list):
        return []
    return [entry["no"] for entry in item_entries
            if isinstance(entry, dict) and isinstance(entry.get("defects"), list) and entry["defects"]]


def unit_cap_issues(entry: dict, unit: dict, flawed: list[int], label: str) -> list[str]:
    """整体分也封顶：否则几项高分就把别处的硬伤摊平了，整体照样进优秀。"""
    own = [no for no in flawed if no in unit["items"]]
    score = entry.get("score")
    if not own or not is_number(score) or score < defect_cap(unit) - EPSILON:
        return []
    where = "、".join(f"第 {no} 项" for no in own)
    return [f"{label}：{where}写了硬伤，整体分要低于 {number_text(defect_cap(unit))} 分（分值的 90%）"]


def item_scores(item_entries: object) -> dict[int, float]:
    if not isinstance(item_entries, list):
        return {}
    return {entry["no"]: entry["score"] for entry in item_entries
            if isinstance(entry, dict) and "no" in entry and is_number(entry.get("score"))}


def units_issues(entries: object, context: dict, item_entries: object) -> list[str]:
    multi = [unit for unit in context["standard"]["units"] if len(unit["items"]) > 1]
    ids = None
    if isinstance(entries, list):
        ids = [entry.get("id") if isinstance(entry, dict) else None for entry in entries]
    if ids != [unit["id"] for unit in multi]:
        expected = "、".join(unit["id"] for unit in multi) or "没有，写空列表"
        return [f"units 只写整体打分的评审因素（{expected}），按顺序各一条；单独打分的评审因素用该项的分"]
    scores, flawed = item_scores(item_entries), flawed_items(item_entries)
    issues = []
    for entry, unit in zip(entries, multi):
        label = f"{unit['id']} {unit['name']}"
        issues += [f"{label}：不记这个字段：{name}" for name in sorted(set(entry) - UNIT_FIELDS)]
        issues += judged_issues(entry, unit, label)
        issues += text_issues(entry, label, lists=())
        issues += spread_issues(entry, unit, scores, label)
        issues += unit_cap_issues(entry, unit, flawed, label)
    return issues


def sheet_issues(sheet: dict, context: dict) -> list[str]:
    """评分表的问题。多余的字段也拒绝，免得写进去的东西被悄悄丢掉、以为记下了。"""
    issues = [f"评分表不记这个字段：{name}" for name in sorted(set(sheet) - SHEET_FIELDS)]
    if sheet.get("docx_sha256") != context["docx_sha256"]:
        issues.append("评分表不是现在这份成品的（docx_sha256 对不上）：重新运行 --packet，按新材料重评")
    if sheet.get("reviewer") not in REVIEWERS:
        issues.append(f"reviewer 只能是 {'、'.join(REVIEWERS)}：写稿的会话评自己的稿有盲区")
    unit_of = {no: unit for unit in context["standard"]["units"] for no in unit["items"]}
    issues += items_issues(sheet.get("items"), context, unit_of)
    return issues + units_issues(sheet.get("units"), context, sheet.get("items"))


# ---------- 记录和报告 ----------

def cleaned(entry: dict) -> dict:
    """存进记录的一项：按固定顺序，去掉首尾空白；title 不存，以规则卡为准。"""
    result = {}
    for key in RECORD_ITEM_FIELDS:
        value = entry.get(key)
        if isinstance(value, str):
            value = value.strip()
        elif isinstance(value, list):
            value = [text.strip() for text in value]
        result[key] = value
    return result


def scored_units(sheet: dict, standard: dict) -> list[dict]:
    """每个评审因素的模拟得分：单独打分的就是该项的分，整体打分的是评审人给的整体分。"""
    items = {entry["no"]: entry for entry in sheet["items"]}
    entries = {entry["id"]: entry for entry in sheet["units"]}
    result = []
    for unit in standard["units"]:
        source = entries[unit["id"]] if len(unit["items"]) > 1 else items[unit["items"][0]]
        band = NOT_PROVIDED if source.get("provided") is False else (source.get("band") or None)
        result.append({"id": unit["id"], "name": unit["name"], "points": unit["points"], "band": band,
                       "score": source["score"], "reason": source["reason"].strip(),
                       "full_reason": (source.get("full_reason") or "").strip()})
    return result


def merged_sheet(sheets: list[dict]) -> dict:
    """长篇分批评的几份评分表拼成一份（长篇第 4 步，用户定每章一批）：成品指纹和评审人要一致，同一项、同一个整体
    评审因素只能在一份里；拼好后照一份表核对，缺项、多余字段照样报。"""
    if len(sheets) == 1:
        return sheets[0]
    issues = [f"第 {index} 份评分表不记这个字段：{name}"
              for index, sheet in enumerate(sheets, 1) for name in sorted(set(sheet) - SHEET_FIELDS)]
    for field, label in (("docx_sha256", "成品指纹 docx_sha256"), ("reviewer", "reviewer")):
        if len({json.dumps(sheet.get(field), ensure_ascii=False) for sheet in sheets}) > 1:
            issues.append(f"各份评分表的 {label} 不一样：分批评的是同一份成品，评审人写法也要一致")
    if any(not isinstance(sheet.get(key), list) for sheet in sheets for key in ("items", "units")):
        issues.append("每份评分表的 items、units 都要写成列表（没有就写空列表）")
    if issues:
        raise ValueError("分批的评分表合不到一起：\n" + bullets(issues))
    items = [entry for sheet in sheets for entry in sheet["items"]]
    units = [entry for sheet in sheets for entry in sheet["units"]]
    for label, keys in (("项", [entry.get("no") if isinstance(entry, dict) else None for entry in items]),
                        ("整体评审因素", [entry.get("id") if isinstance(entry, dict) else None for entry in units])):
        repeated = sorted({str(key) for key in keys if keys.count(key) > 1})
        if repeated:
            raise ValueError(f"分批的评分表里，{label} {'、'.join(repeated)} 评了不止一次：每项只留一份")
    by_no = sorted(items, key=lambda entry: entry.get("no") if isinstance(entry.get("no"), int) else math.inf)
    return {"docx_sha256": sheets[0].get("docx_sha256"), "reviewer": sheets[0].get("reviewer"),
            "items": by_no, "units": units}


def record_self_score(project_dir: Path, source_json: Path | list[Path]) -> dict:
    """核对评分表，存记录、出报告，锁定此刻成品和评分标准的 sha256。哪个一改，记录就显示要重评。长篇分批评的，
    几份评分表一起给，拼成一份再核对。"""
    project_dir, state = load_project(project_dir)
    context = scoring_context(project_dir, state)
    sources = source_json if isinstance(source_json, list) else [source_json]
    sheet = merged_sheet([load_json(path, "评分表") for path in sources])
    issues = sheet_issues(sheet, context)
    if issues:
        raise ValueError("评分表不符合要求：\n" + bullets(issues))
    units = scored_units(sheet, context["standard"])
    saved = {"schema": RECORD_SCHEMA, "docx_sha256": context["docx_sha256"],
             "standard_sha256": context["standard_sha256"], "recorded_at": now_text(), "reviewer": sheet["reviewer"],
             "items": [cleaned(entry) for entry in sheet["items"]], "units": units,
             "total": round(sum(unit["score"] for unit in units), 2),
             "total_points": round(sum(unit["points"] for unit in units), 2)}
    path = project_dir / RECORD_FILE
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (project_dir / REPORT_FILE).write_text(render_report(saved, context["standard"], context["items"]),
                                           encoding="utf-8")
    return saved


def band_cell(unit: dict, band: object) -> str:
    if band == NOT_PROVIDED:
        return NOT_PROVIDED
    return cell(band) if unit["method"] == RANGE_METHOD else "固定分值"


def reason_cell(entry: dict) -> str:
    parts = [entry["reason"]]
    if entry.get("full_reason"):
        parts.append(f"充足理由：{entry['full_reason']}")
    if entry.get("gains"):
        parts.append("加分依据：" + "；".join(entry["gains"]))
    if entry.get("evidence"):
        parts.append("出处：" + "；".join(f"“{quote}”" for quote in entry["evidence"]))
    return cell("\n".join(parts))


def item_row(entry: dict, unit: dict, title: str) -> str:
    whole = len(unit["items"]) > 1
    points = f"整体 {number_text(unit['points'])} 分" if whole else number_text(unit["points"])
    criteria = f"见 {unit['id']}" if whole else cell(unit["criteria_text"])
    band = NOT_PROVIDED if entry["provided"] is False else entry.get("band")
    lost = [f"{DEFECT_MARK}{defect}" for defect in entry.get("defects") or []] + entry["lost"]
    return (f"| {entry['no']}. {cell(title)} | {points} | {criteria} | {band_cell(unit, band)} | "
            f"{number_text(entry['score'])} | {reason_cell(entry)} | {cell('；'.join(lost))} | "
            f"{cell('；'.join(entry['fix']))} |")


def summary_lines(record: dict, standard: dict) -> list[str]:
    units = {unit["id"]: unit for unit in standard["units"]}
    lines = ["## 一、总表", "", "| 评审因素 | 分值 | 评分方法 | 模拟档次 | 模拟得分 |", "|---|---|---|---|---|"]
    for scored in record["units"]:
        unit = units[scored["id"]]
        lines.append(f"| {scored['id']} {cell(scored['name'])} | {number_text(scored['points'])} | {unit['method']} | "
                     f"{band_cell(unit, scored['band'])} | {number_text(scored['score'])} |")
    lines.append(f"| 合计 | {number_text(record['total_points'])} | | | {number_text(record['total'])} |")
    return lines + ["", *whole_lines(record, units)]


def whole_lines(record: dict, units: dict[str, dict]) -> list[str]:
    """整体打分的评审因素：评审人给的整体分和理由，接在总表下面。"""
    lines = []
    for scored in record["units"]:
        if len(units[scored["id"]]["items"]) > 1:
            extra = f"　充足理由：{scored['full_reason']}" if scored["full_reason"] else ""
            lines.append(f"- {scored['id']} {scored['name']}整体打分：{number_text(scored['score'])} 分。"
                         f"{scored['reason']}{extra}")
    return lines + [""] if lines else []


USAGE_LINES = [
    "## 四、怎么用", "",
    "- 失分点和怎么改是评审人的推断。原文告诉用户，改不改、改哪几项由用户定。",
    "- 要改的：回阶段 5 改对应的中间稿（project_status.py <项目目录> --reopen 5），逐项重新确认，"
    "再出稿、过阶段 7 的门禁，按 references/self-score.md 重评。",
    "- 分数只在同一个项目前后两次自评之间比较才有参考意义，不能跟别的项目、别家的标书比。", "",
]


def defect_line(entries: list[dict]) -> str:
    """硬伤单列一行：它们压住档次上限，比一般失分点要先改。"""
    flawed = [(entry["no"], len(entry["defects"])) for entry in entries if entry.get("defects")]
    if not flawed:
        return "- 硬伤：评审人没有记"
    where = "、".join(f"第 {no} 项 {count} 处" for no, count in flawed)
    return (f"- 硬伤：{sum(count for _, count in flawed)} 处（{where}），这些项和所在的整体打分都低于分值的 90%，"
            f"逐项表里标“{DEFECT_MARK}”，建议先改")


def render_report(record: dict, standard: dict, items: dict[int, str]) -> str:
    units = {no: unit for unit in standard["units"] for no in unit["items"]}
    lines = ["# 模拟自评报告", "",
             f"> **{SIMULATED}。** 青天和评委怎么打分没有公开。这份报告按招标文件的评分标准和导则 2.2.2 的打分规则，"
             "由独立评审人模拟打分【推断】，只用来找失分点、决定改哪里；不能当预期得分，也不能据此判断能否入围、中标。", "",
             f"> 已知偏差：{CALIBRATION_NOTE}。", "",
             f"- 成品：{FINISHED_DOCX}（sha256 {record['docx_sha256'][:12]}…）。成品再存过，这份报告作废",
             f"- 评审人：{record['reviewer']}；时间：{record['recorded_at']}",
             f"- 模拟总分：**{number_text(record['total'])} / {number_text(record['total_points'])}**"
             "（脚本按各评审因素的模拟得分相加）",
             defect_line(record["items"]), "",
             *summary_lines(record, standard),
             # 真实得分只进报告、不进评审材料，免得评审人往上凑（2026-12-07 用户定 A）
             *reference_lines(load_reference(), simulated_total=record["total"],
                              total_points=record["total_points"], heading="###"),
             "## 二、评分标准原文", ""]
    for unit in standard["units"]:
        lines.append(f"- {unit['id']} {unit['name']}（{number_text(unit['points'])} 分；{scale_text(unit)}）："
                     f"{unit['criteria_text']}（出处：{ref_text(unit['criteria_ref'])}）")
    lines += ["", "## 三、逐项", "",
              "| 评审内容 | 分值 | 评分标准原文 | 模拟档次 | 模拟得分 | 理由和成稿出处 | 失分点 | 怎么改 |",
              "|---|---|---|---|---|---|---|---|",
              *[item_row(entry, units[entry["no"]], items[entry["no"]]) for entry in record["items"]], ""]
    return "\n".join(lines + USAGE_LINES)


# ---------- 状态 ----------

def read_record(path: Path) -> dict | None:
    """读不出、格式不对的都返回 None：记录坏了不能拖累进度摘要。"""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    keys = {"docx_sha256", "standard_sha256", "recorded_at", "reviewer", "units", "total", "total_points"}
    if not isinstance(record, dict) or record.get("schema") != RECORD_SCHEMA or not keys <= set(record):
        return None
    if record["reviewer"] not in REVIEWERS or not is_number(record["total"]) or not is_number(record["total_points"]):
        return None
    return record


def self_score_status(project_dir: Path, state: dict) -> dict:
    """{status: 已做 / 要重评 / 记录读不出 / 未做, why?, record?}。成品、评分标准一改，或阶段 7 重开，分数就作废。"""
    path = project_dir / RECORD_FILE
    if not path.is_file():
        return {"status": NOT_DONE}
    record = read_record(path)
    if record is None:
        return {"status": UNREADABLE}
    docx, standard = project_dir / FINISHED_DOCX, project_dir / STANDARD_FILE
    if not docx.is_file() or file_sha256(docx) != record["docx_sha256"]:
        return {"status": STALE, "why": "成品在自评之后改过", "record": record}
    if not standard.is_file() or file_sha256(standard) != record["standard_sha256"]:
        return {"status": STALE, "why": "评分标准在自评之后改过", "record": record}
    if state["stages"].get("7") != "done":
        return {"status": STALE, "why": "阶段 7 重开了", "record": record}
    return {"status": DONE, "record": record}


def self_score_summary(project_dir: Path, state: dict) -> str:
    """进度摘要里"模拟自评："后面的一句。"""
    status = self_score_status(project_dir, state)
    if status["status"] == DONE:
        record = status["record"]
        return (f"模拟总分 {number_text(record['total'])}/{number_text(record['total_points'])}"
                f"（{record['reviewer']}，{record['recorded_at']}），见 {REPORT_FILE}；{SIMULATED}，不是门禁")
    if status["status"] == STALE:
        return f"{status['why']}，分数作废，要重评（可选，不挡任何阶段）"
    if status["status"] == UNREADABLE:
        return f"{RECORD_FILE} 读不出或不符合要求，按没做算（可选，不挡任何阶段）"
    if state["stages"].get("7") != "done":
        return "—（阶段 7 完成后可选）"
    return f"还没做。可选，做法见 {GUIDE}，不做也不挡阶段 8"


# ---------- 外部 PDF 离线体检与真实得分复盘校准 ----------

def parse_real_scores(raw: str) -> list[float]:
    """解析逗号、顿号或空格分隔的评委实测得分列表（如 4.23,4.25,4.24）。"""
    tokens = [tok.strip() for tok in re.split(r"[,，、;\s]+", raw.strip()) if tok.strip()]
    if not tokens:
        raise ValueError("--real-scores 不能为空，须给出至少一个数字得分")
    scores: list[float] = []
    for tok in tokens:
        val = to_number(tok)
        if val is None or val < 0:
            raise ValueError(f"--real-scores 含无效得分“{tok}”")
        scores.append(val)
    return scores


def extract_pdf_audit_data(pdf_path: Path) -> dict:
    """纯本机提取外部 PDF 页数、每页文本，以及（本机装有 PyMuPDF 时）字号分布。"""
    pdf_path = pdf_path.expanduser().resolve()
    if not pdf_path.is_file():
        raise ValueError(f"外部 PDF 不存在：{pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise ValueError(f"--audit-pdf 仅支持 PDF 文件：{pdf_path.name}")
    font_sizes: dict[str, int] = {}
    page_texts: list[str] = []
    try:
        import fitz  # type: ignore
        with fitz.open(str(pdf_path)) as doc:
            for page in doc:
                page_texts.append(page.get_text("text") or "")
                for block in (page.get_text("dict") or {}).get("blocks") or []:
                    if block.get("type") != 0:
                        continue
                    for line in block.get("lines") or []:
                        for span in line.get("spans") or []:
                            chars = len((span.get("text") or "").strip())
                            if chars:
                                key = f"{round(float(span.get('size', 0.0)), 1)}pt"
                                font_sizes[key] = font_sizes.get(key, 0) + chars
    except ImportError:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ValueError(f"缺少 pypdf，无法读取 PDF：{exc}") from exc
        reader = PdfReader(str(pdf_path))
        page_texts = [(page.extract_text() or "") for page in reader.pages]
    top_fonts = sorted(font_sizes.items(), key=lambda pair: pair[1], reverse=True)[:5]
    return {"path": str(pdf_path), "sha256": file_sha256(pdf_path), "pages": len(page_texts),
            "page_texts": page_texts, "top_fonts": [{"size": k, "chars": v} for k, v in top_fonts]}


def infer_full_points(rule_card: dict, explicit: float | None = None) -> float | None:
    if explicit is not None:
        if explicit <= 0:
            raise ValueError("--full-points 须大于 0")
        return explicit
    grading = cell(rule_card.get("grading"))
    m = re.search(r"施工组织设计[^\d]{0,12}(\d+(?:\.\d+)?)\s*分", grading) or re.search(r"(\d+(?:\.\d+)?)\s*分", grading)
    return float(m.group(1)) if m else None


def analyze_real_scores(scores: list[float], full_points: float | None = None) -> dict:
    """统计多路评委/AI 类人真实得分的均值、极差、标准差与一致性信号（不预测排名与中标）。"""
    mean = sum(scores) / len(scores)
    lo, hi = min(scores), max(scores)
    spread = round(hi - lo, 4)
    variance = sum((s - mean) ** 2 for s in scores) / len(scores)
    stdev = round(math.sqrt(variance), 4)
    result: dict = {
        "scores": scores,
        "count": len(scores),
        "mean": round(mean, 2),
        "min": lo,
        "max": hi,
        "spread": spread,
        "stdev": stdev,
        "full_points": full_points,
    }
    if full_points and full_points > 0:
        ratio = mean / full_points
        spread_ratio = spread / full_points
        result["score_ratio"] = round(ratio, 4)
        result["spread_ratio"] = round(spread_ratio, 4)
        if len(scores) >= 3:
            if spread_ratio <= 0.015:
                signal = "极窄分差（多路 AI 类人评审强一致特征：各章证据得分较均衡，无明显崩盘短板，也未跨过 90% 优秀门槛）"
            elif spread_ratio <= 0.05:
                signal = "较窄分差（以 AI 基准分为主，各路关注度权重或人工复核呈小幅浮动）"
            else:
                signal = "分差较宽（存在明显关注度差异、单项短板或人工复核改判）"
            result["signal"] = signal
    reference = load_reference()
    if reference and full_points:  # 放进别的项目的真实分布估个名次，只看量级，不预测本项目排名；满分不知道就不折合
        result["reference"] = [{"label": data_set["label"], **position(mean, full_points, data_set)}
                               for data_set in reference["sets"]]
    return result


def audit_external_pdf(
    project_dir: Path,
    pdf_path: Path,
    *,
    real_scores: list[float] | None = None,
    full_points: float | None = None,
) -> dict:
    """离线对照本项目规则卡与事实卡体检外部/历史已投 PDF，并可选结合真实得分生成复盘校准报告。"""
    project_dir, _ = load_project(project_dir)
    extracted = extract_pdf_audit_data(pdf_path)
    full_text = "\n".join(extracted["page_texts"])
    flat = compact(full_text)
    net_chars = len(flat)
    pages = extracted["pages"]
    quant_count = sum(1 for _, unit in number_tokens(full_text) if unit not in DATE_UNITS)
    quant_per_1k = round(quant_count * 1000 / max(net_chars, 1), 2)
    codes = sorted({re.sub(r"\s+", "", code) for code in AUDIT_CODE_RE.findall(full_text)})

    rule_path = project_dir / RULE_CARD_FILE
    fact_path = project_dir / FACT_CARD_FILE
    rule_card = load_json(rule_path, "规则卡") if rule_path.is_file() else {}
    fact_card = load_json(fact_path, "事实卡") if fact_path.is_file() else None

    chapters: list[dict] = []
    for entry in (rule_card.get("review_items") or {}).get("value") or []:
        if not isinstance(entry, dict) or not entry.get("title"):
            continue
        title = str(entry["title"]).strip()
        core = re.sub(r"[（(].*$", "", title).strip() or title
        exact_hit = compact(title) in flat
        core_hit = compact(core) in flat
        chapters.append({"no": entry.get("no"), "title": title, "exact_match": exact_hit, "core_match": core_hit})

    mandatory_hit, mandatory_missed = [], []
    for clause in scoped_clauses(rule_card, TECH_SCOPE) if rule_card else []:
        for word in clause_keywords(clause):
            bucket = mandatory_hit if compact(word) in flat else mandatory_missed
            if word not in bucket:
                bucket.append(word)

    verbatim_hit, verbatim_missed = [], []
    for fact in (fact_card or {}).get("facts") or []:
        if not isinstance(fact, dict):
            continue
        for term in fact.get("verbatim_terms") or []:
            term_s = str(term).strip()
            if not term_s:
                continue
            bucket = verbatim_hit if compact(term_s) in flat else verbatim_missed
            if term_s not in bucket:
                bucket.append(term_s)

    deprecated_hits = w11_hits(full_text)
    repeat_hits = repetition_hits(full_text)
    consistency_hits = (
        (relative_timeline_hits(full_text, rule_card, fact_card) if rule_card else [])
        + facility_conflict_hits(full_text)
        + single_crane_group_hits(full_text, None)
        + code_sequence_hits(full_text)
        + unit_object_hits(full_text)
        + parameter_conflict_hits(full_text)
    )
    # 模拟评审只读评分标准和标书，看不见图纸上有、标书里没写的专业（2026-12-07 一个真实项目因此高估约 20 分）
    coverage_hits = b14_hits(project_dir, [full_text])
    inferred_points = infer_full_points(rule_card, full_points) if rule_card or full_points else None
    calibration = analyze_real_scores(real_scores, inferred_points) if real_scores else None

    record = {
        "schema": AUDIT_SCHEMA,
        "audited_at": now_text(),
        "pdf": Path(extracted["path"]).name,
        "pdf_sha256": extracted["sha256"],
        "metrics": {
            "pages": pages,
            "net_chars": net_chars,
            "chars_per_page": round(net_chars / max(pages, 1), 1),
            "quant_count": quant_count,
            "quant_per_1k": quant_per_1k,
            "standard_codes_count": len(codes),
            "top_fonts": extracted["top_fonts"],
        },
        "chapters": chapters,
        "mandatory_keywords": {"hit": mandatory_hit, "missed": mandatory_missed},
        "verbatim_terms": {"hit": verbatim_hit, "missed": verbatim_missed},
        "warnings": {
            "deprecated_standards": [entry["match"] for entry in deprecated_hits],
            "repetition": [entry["message"] for entry in repeat_hits],
            "consistency": [entry["message"] for entry in consistency_hits],
            "coverage": [entry["message"] for entry in coverage_hits],
        },
        "calibration": calibration,
    }
    out_json = project_dir / AUDIT_FILE
    out_md = project_dir / AUDIT_REPORT_FILE
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_md.write_text(render_audit_report(record), encoding="utf-8")
    return {"record": record, "json": AUDIT_FILE, "report": AUDIT_REPORT_FILE}


def render_audit_report(record: dict) -> str:
    m = record["metrics"]
    lines = [
        "# 外部标书离线体检与得分复盘报告",
        "",
        "> 仅本机离线体检与复盘校准（R26），不改动项目阶段状态，不替代官方评标，不预测入围与中标。",
        "",
        f"- 体检对象：`{record['pdf']}`（sha256 `{record['pdf_sha256'][:12]}`）",
        f"- 体检时间：{record['audited_at']}",
        f"- 规模与量化密度：{m['pages']} 页 / 净字数 {m['net_chars']} 字（约 {m['chars_per_page']} 字/页）"
        f" / 量化指标 {m['quant_count']} 处（{m['quant_per_1k']} 处/千字） / 规范编号 {m['standard_codes_count']} 个",
    ]
    if m.get("top_fonts"):
        fonts_txt = "、".join(f"{f['size']}({f['chars']}字)" for f in m["top_fonts"])
        lines.append(f"- 字号分布（前 5）：{fonts_txt}")
    cal = record.get("calibration")
    if cal:
        ratio = f"（得分率 {cal['score_ratio']:.1%}）" if "score_ratio" in cal else ""
        pts = f"/{number_text(cal['full_points'])}" if cal.get("full_points") else ""
        lines += [
            "",
            "## 真实得分分布校准",
            "",
            f"- 实测得分（共 {cal['count']} 路）：{', '.join(number_text(s) for s in cal['scores'])}",
            f"- 均值：**{number_text(cal['mean'])}{pts}**{ratio}；区间：{number_text(cal['min'])}～{number_text(cal['max'])}"
            f"；极差：{cal['spread']}；标准差：{cal['stdev']}",
        ]
        if cal.get("signal"):
            lines.append(f"- 分布判读：{cal['signal']}")
    lines += ["", *reference_lines(load_reference(), real_mean=cal["mean"] if cal else None,
                                   real_points=cal.get("full_points") if cal else None)[:-1]]
    if record["chapters"]:
        exact_cnt = sum(1 for c in record["chapters"] if c["exact_match"])
        core_cnt = sum(1 for c in record["chapters"] if c["core_match"])
        lines += ["", "## 评审项标题核对", "",
                  f"- 评审内容核心命中：{core_cnt}/{len(record['chapters'])}；原文完整一致：{exact_cnt}/{len(record['chapters'])}"]
        for c in record["chapters"]:
            if not c["exact_match"]:
                state = "仅核心词命中（括号或后缀省略）" if c["core_match"] else "未命中"
                lines.append(f"  - 第 {c['no']} 项「{c['title']}」：{state}")
    mk = record["mandatory_keywords"]
    vt = record["verbatim_terms"]
    lines += [
        "",
        "## 关键原词命中核查",
        "",
        f"- 强制/招标指定关键词：命中 {len(mk['hit'])}/{len(mk['hit']) + len(mk['missed'])}",
    ]
    if mk["missed"]:
        lines.append(f"  - 未命中：{'、'.join(mk['missed'])}")
    if vt["hit"] or vt["missed"]:
        lines.append(f"- 事实卡专有原词（verbatim_terms）：命中 {len(vt['hit'])}/{len(vt['hit']) + len(vt['missed'])}")
        if vt["missed"]:
            lines.append(f"  - 未命中：{'、'.join(vt['missed'])}")
    w = record["warnings"]
    lines += ["", "## 自动核查发现的风险与扣分线索", ""]
    if w["consistency"]:
        lines += [f"- [逻辑一致性] {msg}" for msg in w["consistency"]]
    if w["deprecated_standards"]:
        lines.append(f"- [旧版/废止规范] {'、'.join(w['deprecated_standards'])}")
    if w["repetition"]:
        lines += [f"- [机械模板重复] {msg}" for msg in w["repetition"][:10]]
    coverage = w.get("coverage") or []  # 2026-12-07 之前的体检记录没有这一项
    lines += [f"- [图纸和招标资料里的专业没写到] {msg}" for msg in coverage]
    if not (w["consistency"] or w["deprecated_standards"] or w["repetition"] or coverage):
        lines.append("- 未检出明显月序超工期、单塔/群塔冲突、代号断号、单位与对象错配、同一参数前后不一致、废止规范、高频模板标签，"
                     "也没有图纸和招标资料里多处出现而标书没写到的专业。")
    return "\n".join(lines) + "\n"


# ---------- 命令行 ----------

def status_text(project_dir: Path, state: dict) -> str:
    lines = [f"模拟自评：{self_score_summary(project_dir, state)}"]
    record = self_score_status(project_dir, state).get("record")
    for unit in record["units"] if record else []:
        band = f"{unit['band']}，" if unit.get("band") else ""
        lines.append(f"- {unit['id']} {unit['name']}：{band}{number_text(unit['score'])}/{number_text(unit['points'])}")
    return "\n".join(lines)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=f"hefeishizu-bid 模拟自评（{SIMULATED}）：阶段 7 之后可选，不是门禁。"
                                                 f"做法见 {GUIDE}。")
    parser.add_argument("project_dir", type=Path, help="项目目录（shizu-projects/ 下）。")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--init-standard", action="store_true", help="按规则卡和招标文件出评分标准的候选，不覆盖已有的。")
    action.add_argument("--check-standard", action="store_true", help="校验评分标准（分值、档次、出处、覆盖）。")
    action.add_argument("--packet", action="store_true", help="给独立评审人出评审材料和空评分表（阶段 7 完成后）。")
    action.add_argument("--record", type=Path, nargs="+", metavar="JSON",
                        help="核对评审人填好的评分表，存记录、出自评报告；长篇分批评的，各批的表一起给。")
    action.add_argument("--audit-pdf", type=Path, metavar="PDF",
                        help="本机离线体检外部或历史已投 PDF，对照规则卡与事实卡出复盘报告（不改阶段状态）。")
    parser.add_argument("--real-scores", default="", help="配合 --audit-pdf 使用：多路实测得分（逗号或空格分隔，如 4.23,4.25,4.24）；"
                             "均值另放进 templates/real-score-reference.json 的真实分布估一个参照名次。")
    parser.add_argument("--full-points", type=float, default=None, help="配合 --audit-pdf 使用：满分值（不传时尝试从规则卡识别）。")
    return parser.parse_args(argv)


def issues_text(title: str, issues: list[str]) -> str:
    return f"{title}：没有问题。" if not issues else f"{title}还有 {len(issues)} 个问题：\n" + bullets(issues)


def run(args: argparse.Namespace) -> tuple[str, int]:
    project_dir, state = load_project(args.project_dir)
    if args.init_standard:
        result = init_standard(project_dir)
        text = issues_text(f"已出评分标准候选 {result['file']}，对照招标文件原文核实", result["issues"])
        return text, 0
    if args.check_standard:
        issues = check_standard(project_dir)
        return issues_text("评分标准", issues), 1 if issues else 0
    if args.packet:
        result = write_packet(project_dir)
        text = (f"评审材料：{result['packet']}\n空评分表：{result['blank']}\n"
                f"交给新会话或子代理，按 {GUIDE} 第四节评；评完用 --record 存。")
        if result["batches"]:
            text += (f"\n长篇分批：{result['batch_dir']} 下 {len(result['batches'])} 批（{'、'.join(result['batches'])}），"
                     f"每章一批交给子代理，按 {GUIDE} 第四节“长篇分批评”评；评完用 --record <各批评分表> 一起存。")
        return text, 0
    if args.audit_pdf:
        scores = parse_real_scores(args.real_scores) if args.real_scores.strip() else None
        result = audit_external_pdf(project_dir, args.audit_pdf, real_scores=scores, full_points=args.full_points)
        m = result["record"]["metrics"]
        cal = result["record"].get("calibration")
        cal_line = (f"\n真实得分均值：{number_text(cal['mean'])}（极差 {cal['spread']}，{cal.get('signal', '已记录')}）"
                    if cal else "")
        spots = "；".join(f"{spot['label']}：参照分布里约第 {spot['rank']} 名 / {spot['count']}"
                         for spot in (cal or {}).get("reference") or [])
        cal_line += f"\n{spots}（参照是别的项目，只看量级，不预测本项目排名）" if spots else ""
        return (f"外部标书离线体检完成：{result['report']}\n"
                f"规模：{m['pages']} 页 / 净字数 {m['net_chars']} 字 / 量化指标 {m['quant_count']} 处"
                f"（{m['quant_per_1k']} 处/千字）{cal_line}"), 0
    if args.record:
        record_self_score(project_dir, args.record)
    return status_text(project_dir, state), 0


def main(argv: list[str] | None = None) -> int:
    try:
        text, code = run(parse_args(argv))
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
