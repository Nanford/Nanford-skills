"""Response matrix of hefeishizu-bid (stage 4): validation, the outline view, confirmation and the stage-4
gate, plus the item naming shared with stage 5 and the step-4 gate scripts.

INPUT: <project>/analysis/response-matrix.json (scaffold_matrix.py 出骨架后按规则卡、事实卡、资源卡填写);
       analysis/rule-card.json, fact-card.json, resource-card.json; project-state.json (the locked
       document_format feeds optional page estimates); templates/response-matrix.json.
OUTPUT: validation issues; the analysis/response-matrix.md view, which is the outline the user confirms;
        the confirmation record cards.response_matrix (each row locks the rule, fact and resource rows it depends on);
        item_heading() / section_heading() / item_file() naming; page_capacity(); stage4_issues();
        writing_inputs() and matrix_items(), shared by writing_gate and the step-4 gate scripts.
POS: stage-4 card layer on top of project_cards.py and fact_resource_cards.py. JSON is the source of truth
     (决策 1A). One row per review item, in rule-card wording and order (R3、R4、Q1), so the step-4 gates
     read B1 (titles), B9 (★ landings), B10 (resources), B11 (实施/进度/组织), W1 (facts) and W5 (page
     budget) from here instead of guessing. Control points are free text, prefilled from the category cards
     (决策 3c-1A, 5-4A); the view lists each item's card points and the cards' 参考 hints; W9 compares only
     the ones still in the item's control points (第 6b 步改 5-4A). `cites` names the rule rows a row depends on
     (决策 D9): missing means all, [] means none; facts and resources go through their own lists.
     Every row lists its 二级小节 in `sections` (title without numbering, budget pages that add up to the
     row's pages, optional points); stage 5 writes and confirms them one by one. The view shows the budget's
     share of the page limit against the 95%～100% target whatever the limit (2026-12-15 用户定), and on long
     form the items below the floor of 4% of the limit (longform-budget.md; a hint, not a block). The tender's 附表 go
     into the row they belong to (`tables`: the tender's own title, optionally the section and pages, counted in
     the row's budget; each 附表 in one row only; 决策 D-B), so the chapters still equal the review items (B1).
"""

from __future__ import annotations

import math
import re
from pathlib import Path

from category_cards import FOCUS_WORDS, card_hints, card_points, project_cards
from fact_resource_cards import SECTIONS, load_optional, stage3_issues
from format_state import save_state
from project_cards import (
    FACT_CARD_FILE,
    MATRIX_FILE,
    RESOURCE_CARD_FILE,
    RULE_CARD_FILE,
    SUBMISSION_SCOPE,
    TECH_SCOPE,
    UNSPECIFIED,
    card_status,
    cell,
    clause_text,
    load_json,
    load_project,
    record_confirmation,
    scoped_clauses,
    status_lines,
)
from rule_card_rows import CITES_KEY, cites_issues, rule_rows


MATRIX_SCHEMA = "hfsz-response-matrix/3"
MATRIX_VIEW = "analysis/response-matrix.md"
TOP_KEYS = {"schema", "front_pages", "reserve_pages", "items", "coverage"}
ITEM_KEYS = {"no", "title", "source", "points", "facts", "facts_note", "resources", "mandatory",
             "control_points", "pages", "sections", "tables", CITES_KEY}
SECTION_KEYS = {"title", "pages", "points"}
TABLE_KEYS = {"title", "section", "pages"}
SECTION_TITLE_MAX = 16  # 二级标题不含编号不超 16 字，三号字单行排得下（W6）
# 矩阵里的小节标题不带编号：编号出稿时按版式加，写进标题会和版式编号叠在一起
NUMBERED_TITLE = re.compile(r"^(（[一二三四五六七八九十]+）|[一二三四五六七八九十]+、|\d+(\.\d+)*[.、．\s]|第[一二三四五六七八九十\d]+[章节])")
LONGFORM_MIN_LIMIT = 100  # 篇幅上限超过 100 页按长篇排（longform-budget.md）
FILL_TARGET = (0.95, 1.0)  # 成稿页数占上限的目标区间，不论上限多少页（2026-12-15 用户定）【推断】
LONGFORM_FLOOR_SHARE = 0.04  # 长篇每项的保底页数占上限的比例（longform-budget.md 第三节）【推断】
# R13：技术文件必含实施、进度、组织；评审内容没有单列时，写明分布在哪几项及依据（B11 按这里核对）
COVERAGE_ASPECTS = ("实施", "进度", "组织")
PAGE_LIMIT_EXCLUDES_FRONT = "不含封面和目录"
STANDARD_FRONT_PAGES = 2  # 常规 1 页封面 + 1 页目录
MIN_FACTS = 2  # 优秀档要素 1：点名本项目至少 2 条具体事实（W1）
DIGITS = "零一二三四五六七八九"
# Windows 文件名不许的字符换成全角，文件名照样读得出评审内容原文
FILENAME_SAFE = str.maketrans('\\/:*?"<>|', "＼／：＊？＂＜＞｜")
CM_TO_PT = 72 / 2.54
# 设计稿 §5.1：F2 一页最多约 34 字 × 32 行 ≈ 1,080 字，扣除首行缩进、标题、段尾空白和图表后约 800 字
PAGE_FILL = 0.74
SINGLE_LINE = 1.3  # 单倍行距约为字号的 1.3 倍，倍数行距按它折算【推断】


def chinese_ordinal(no: int) -> str:
    """一级标题序号一～九十九；评审内容不会到三位数，超出就报错，不乱编序号。"""
    if not isinstance(no, int) or isinstance(no, bool) or not 1 <= no <= 99:
        raise ValueError(f"评审内容序号只支持 1～99（当前: {no}）")
    tens, ones = divmod(no, 10)
    head = "" if tens == 0 else ("十" if tens == 1 else f"{DIGITS[tens]}十")
    return head + (DIGITS[ones] if ones else "")


def item_heading(no: int, title: str) -> str:
    """中间稿的一级标题：编号写进文字（第一章），不叠加 Word 自动编号（R19）。长篇编号第一章 / 1.1 / 1.1.1 /
    （1）（第 3 步，用户定 2A）；B8 只放行与这里一字不差的一级标题，正文里的“第X章”照旧阻断。"""
    return f"第{chinese_ordinal(no)}章 {title}"


def section_heading(no: int, sec_no: int, title: str) -> str:
    """中间稿的二级标题：章号.节号写进文字（1.1），与一级标题一样不叠加 Word 自动编号（R19）。"""
    return f"{no}.{sec_no} {title}"


def item_sections(item: dict) -> list[dict]:
    """矩阵这一行排好的二级小节；格式不对的条目跳过（校验另报）。"""
    sections = item.get("sections") if isinstance(item.get("sections"), list) else []
    return [section for section in sections if isinstance(section, dict) and str(section.get("title") or "").strip()]


def item_tables(item: dict) -> list[dict]:
    """矩阵这一行放进来的招标附表；格式不对的条目跳过（校验另报）。"""
    tables = item.get("tables") if isinstance(item.get("tables"), list) else []
    return [table for table in tables if isinstance(table, dict) and str(table.get("title") or "").strip()]


def compact_title(title: str) -> str:
    """比对附表原题时不管空格（"附表一 拟投入……"和"附表一拟投入……"算同一张）。"""
    return re.sub(r"\s", "", title)


def item_file(no: int, title: str) -> str:
    """相对 output/ 的中间稿路径，与 stage-6-assembly.md 组装清单的命名一致。"""
    return f"实施方案/{no:02d}-{title.strip().translate(FILENAME_SAFE)}.md"


def item_path(project_dir: Path, no: int, title: str) -> Path:
    return project_dir / "output" / item_file(no, title)


def expected_items(rule_card: dict) -> list[dict] | None:
    """规则卡的评审内容；"招标文件未规定"（只有 T-合格 允许）时返回 None，章节由用户给出。"""
    entry = rule_card.get("review_items") or {}
    if entry.get("basis") == UNSPECIFIED:
        return None
    return [item for item in entry.get("value") or [] if isinstance(item, dict)]


def card_ids(card: dict | None, sections: tuple[str, ...]) -> dict[str, dict]:
    return {entry["id"]: entry for section in sections for entry in (card or {}).get(section) or []
            if isinstance(entry, dict) and entry.get("id")}


def matrix_context(rule_card: dict, fact_card: dict | None, resource_card: dict | None) -> dict:
    """矩阵能引用的编号：事实 F、资源 P/E/L/S、去处为施组的强制条款 M。去处为提交前清单的 M 单列，
    只用来指出引错了（决策 4c-4A）。"""
    tech = {"mandatory": scoped_clauses(rule_card, TECH_SCOPE)}
    submission = {"mandatory": scoped_clauses(rule_card, SUBMISSION_SCOPE)}
    return {"facts": card_ids(fact_card, ("facts",)), "resources": card_ids(resource_card, tuple(SECTIONS)),
            "mandatory": card_ids(tech, ("mandatory",)), "submission": card_ids(submission, ("mandatory",))}


def is_text_list(value: object, allow_empty: bool) -> bool:
    return isinstance(value, list) and (allow_empty or bool(value)) and \
        all(isinstance(item, str) and item.strip() for item in value)


def is_half_pages(value: object, minimum: float) -> bool:
    """页数以 0.5 页为单位：预算只是给写作分篇幅，不需要更细。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= minimum \
        and float(value * 2).is_integer()


def is_item_no(value: object, count: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= count


def check_refs(item: dict, key: str, known: dict, label: str, what: str) -> list[str]:
    refs = item.get(key)
    if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
        return [f"{label}：{key} 应为{what}编号列表"]
    return [f"{label}：{key} 里的 {ref} 不在{what}里" for ref in refs if ref not in known]


def check_landing_refs(item: dict, label: str, context: dict) -> list[str]:
    """强制条款落点只引去处为施组的；其余在阶段 8 核对（含暂时并入的商务文件、报价文件），不在施组里落点。"""
    issues = check_refs(item, "mandatory", {**context["mandatory"], **context["submission"]}, label, "强制条款清单")
    refs = item.get("mandatory") if isinstance(item.get("mandatory"), list) else []
    return issues + [f"{label}：mandatory 里的 {ref} 去处是提交前清单（阶段 8 逐条核对），不在施组里落点"
                     for ref in refs if ref in context["submission"]]


def check_item(item: dict, label: str, context: dict) -> list[str]:
    issues = [f"{label}：未定义的键 {key}" for key in sorted(set(item) - ITEM_KEYS)]
    if not is_text_list(item.get("points"), allow_empty=False):
        issues.append(f"{label}：points 写这一项必须写到的要点，至少一条（Q2）")
    if not is_text_list(item.get("control_points", []), allow_empty=True):
        issues.append(f"{label}：control_points 应为文字列表（骨架按类别知识卡预填，按本项目删改，可以留空）")
    issues += check_refs(item, "facts", context["facts"], label, "事实卡")
    issues += check_refs(item, "resources", context["resources"], label, "资源卡")
    issues += check_landing_refs(item, label, context)
    facts = item.get("facts") if isinstance(item.get("facts"), list) else []
    if len(set(facts)) < MIN_FACTS and not str(item.get("facts_note") or "").strip():
        issues.append(f"{label}：引用的事实少于 {MIN_FACTS} 条，补事实或在 facts_note 写明原因（W1）")
    return issues + check_sections(item, label) + check_tables(item, label)


def section_title_issues(section: object, where: str) -> list[str]:
    if not isinstance(section, dict):
        return [f"{where}：应为对象，含 title、pages，可加 points"]
    issues = [f"{where}：未定义的键 {key}" for key in sorted(set(section) - SECTION_KEYS)]
    title = section.get("title")
    if not isinstance(title, str) or not title.strip():
        return issues + [f"{where}：title 写二级标题文字"]
    title = title.strip()
    if NUMBERED_TITLE.match(title):
        issues.append(f"{where}：标题“{title}”不写编号，编号出稿时按版式加")
    if len(title) > SECTION_TITLE_MAX:
        issues.append(f"{where}：标题“{title}”{len(title)} 字，超过 {SECTION_TITLE_MAX} 字：只写本节核心要点，"
                      "部位和指标放进本节第一段（W6）")
    if "points" in section and not is_text_list(section["points"], allow_empty=True):
        issues.append(f"{where}：points 应为文字列表")
    return issues


def section_page_issues(item: dict, sections: list, label: str) -> list[str]:
    """每节预算页数合计等于本项预算；本项没有预算（无上限）时各节可以不估。"""
    values = [section.get("pages") for section in sections if isinstance(section, dict)]
    pages = item.get("pages")
    if pages is None:
        return [f"{label}：第 {index} 节 pages 应为正数页数，以 0.5 页为单位，或不估写 null"
                for index, value in enumerate(values, 1) if value is not None and not is_half_pages(value, 0.5)]
    if not is_half_pages(pages, 0.5):
        return []  # 本项页数不对，check_pages 已报
    if not all(is_half_pages(value, 0.5) for value in values):
        return [f"{label}：每节 pages 写预算页数，正数且以 0.5 页为单位，合计等于本项的 {pages:g} 页"]
    if sum(values) != pages:
        return [f"{label}：各节预算合计 {sum(values):g} 页，与本项预算 {pages:g} 页不一致"]
    return []


def check_sections(item: dict, label: str) -> list[str]:
    """二级小节：长篇按小节写、按小节确认，矩阵先排好每节的标题和预算页数（longform-budget.md）。"""
    sections = item.get("sections")
    if not isinstance(sections, list) or not sections:
        return [f"{label}：sections 写本项的二级小节，至少一节，每节写 title 和 pages（longform-budget.md）"]
    issues = [issue for index, section in enumerate(sections, 1)
              for issue in section_title_issues(section, f"{label}第 {index} 节")]
    titles = [str(section.get("title")).strip() for section in item_sections(item)]
    issues += [f"{label}：二级小节“{title}”重复" for title in sorted({t for t in titles if titles.count(t) > 1})]
    return issues + section_page_issues(item, sections, label)


def table_entry_issues(table: object, where: str, section_count: int) -> list[str]:
    if not isinstance(table, dict):
        return [f"{where}：应为对象，含 title，可加 section、pages"]
    issues = [f"{where}：未定义的键 {key}" for key in sorted(set(table) - TABLE_KEYS)]
    if not isinstance(table.get("title"), str) or not table["title"].strip():
        issues.append(f"{where}：title 照招标文件写附表原题，如“附表一：拟投入本标段的主要施工设备表”")
    section = table.get("section")
    if section is not None and (not isinstance(section, int) or isinstance(section, bool)
                                or not 1 <= section <= section_count):
        issues.append(f"{where}：section 写放在本项第几节（1～{section_count}），不指定就删掉这个键")
    if table.get("pages") is not None and not is_half_pages(table["pages"], 0.5):
        issues.append(f"{where}：pages 写预计页数，正数且以 0.5 页为单位，不估就删掉这个键")
    return issues


def table_page_issues(item: dict, label: str) -> list[str]:
    """附表的页数算在本项（指定了节的，算在那一节）的预算里，不另加。"""
    sections, issues = item_sections(item), []
    budgets = [(f"本项预算 {item.get('pages')}", item.get("pages"), item_tables(item))]
    budgets += [(f"第 {index} 节预算 {section.get('pages')}", section.get("pages"),
                 [table for table in item_tables(item) if table.get("section") == index])
                for index, section in enumerate(sections, 1)]
    for where, budget, tables in budgets:
        pages = [table["pages"] for table in tables if is_half_pages(table.get("pages"), 0.5)]
        if pages and is_half_pages(budget, 0.5) and sum(pages) > budget:
            issues.append(f"{label}：附表预计 {sum(pages):g} 页，超过{where} 页：附表页数算在预算里，调预算或附表")
    return issues


def check_tables(item: dict, label: str) -> list[str]:
    """招标附表（可选）：放进它对应的那一项，原题照招标文件写（决策 D-B）。"""
    tables = item.get("tables", [])
    if not isinstance(tables, list):
        return [f"{label}：tables 应为列表，每张附表写 title，可加 section、pages"]
    count = len(item_sections(item))
    issues = [issue for index, table in enumerate(tables, 1)
              for issue in table_entry_issues(table, f"{label}附表第 {index} 条", count)]
    return issues + table_page_issues(item, label)


def duplicate_table_issues(rows: list[dict]) -> list[str]:
    """一张附表只放一项：放两处就是两份，数字一改容易对不上（B4）。"""
    places: dict[str, list[str]] = {}
    for item in rows:
        for table in item_tables(item):
            places.setdefault(compact_title(str(table["title"])), []).append(str(item.get("no")))
    return [f"附表“{title}”排在第 {'、'.join(nos)} 项：每张附表只放一项，别处引用"
            for title, nos in places.items() if len(nos) > 1]


def check_item_titles(items: list, expected: list[dict] | None) -> list[str]:
    """B1 的前置：与规则卡评审内容一一对应，序号、原文、顺序都一致；T-合格未规定时须写章节出处。"""
    issues = []
    if expected is not None and len(items) != len(expected):
        issues.append(f"矩阵有 {len(items)} 项，规则卡评审内容有 {len(expected)} 项：一项对应一项，不合并、不拆散、"
                      "不缺项（Q1）")
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict) or item.get("no") != index or not str(item.get("title") or "").strip():
            issues.append(f"矩阵第 {index} 项须含 no={index} 和评审内容原文 title")
        elif expected is None and not str(item.get("source") or "").strip():
            issues.append(f"矩阵第 {index} 项：评审内容招标文件未规定，章节由用户给出，须在 source 写明出处")
        elif expected is not None and index <= len(expected) and item["title"] != expected[index - 1].get("title"):
            issues.append(f"矩阵第 {index} 项标题与规则卡评审内容原文不一致，应为“{expected[index - 1].get('title')}”"
                          "（R3、R4）")
    return issues


def check_landing(items: list[dict], context: dict) -> list[str]:
    """R5：去处为施组的每一条强制条款都要在某一项里有落点（B9 按这里核对）。"""
    landed = {ref for item in items if isinstance(item.get("mandatory"), list) for ref in item["mandatory"]}
    return [f"强制条款 {clause_id} 没有落点：在落实它的那一项的 mandatory 写上（R5）"
            for clause_id in context["mandatory"] if clause_id not in landed]


def page_total(matrix: dict, items: list[dict]) -> float:
    pages = [item.get("pages") for item in items if is_half_pages(item.get("pages"), 0.5)]
    fixed = [matrix.get(key) for key in ("front_pages", "reserve_pages") if is_half_pages(matrix.get(key), 0)]
    return sum(pages) + sum(fixed)


def body_page_total(matrix: dict, items: list[dict]) -> float:
    """不含封面和目录时的正文预算：各项合计 + 余量。"""
    pages = [item.get("pages") for item in items if is_half_pages(item.get("pages"), 0.5)]
    reserve = matrix.get("reserve_pages") if is_half_pages(matrix.get("reserve_pages"), 0) else 0
    return sum(pages) + reserve


def page_limit_value(rule_card: dict) -> int | None:
    entry = rule_card.get("page_limit") or {}
    value = entry.get("value")
    if entry.get("basis") == UNSPECIFIED or type(value) is not int or value <= 0:
        return None
    return value


def page_limit_scope(rule_card: dict) -> str:
    """篇幅上限计页口径：含封面和目录 / 不含封面和目录 / 未写明（空字符串表示未填）。"""
    entry = rule_card.get("page_limit") or {}
    if entry.get("basis") == UNSPECIFIED:
        return ""
    return str(entry.get("scope") or "").strip()


def check_pages(matrix: dict, items: list[dict], rule_card: dict) -> list[str]:
    """按计页口径核对篇幅预算；不含封面和目录时核对正文（各项 + 余量）≤ 上限，其余按整份核对。"""
    issues = [f"{key} 应为不小于 0 的页数，以 0.5 页为单位" for key in ("front_pages", "reserve_pages")
              if not is_half_pages(matrix.get(key), 0)]
    limit = rule_card.get("page_limit") or {}
    value = page_limit_value(rule_card)
    scope = page_limit_scope(rule_card)
    for item in items:
        pages = item.get("pages")
        if pages is None and value is None:
            continue
        if not is_half_pages(pages, 0.5):
            issues.append(f"第 {item.get('no')} 项：pages 应为正数页数，以 0.5 页为单位")
    if value is not None:
        if scope == PAGE_LIMIT_EXCLUDES_FRONT:
            body = body_page_total(matrix, items)
            if body > value:
                issues.append(f"正文篇幅预算 {body:g} 页（不含封面和目录）超过上限 {value} 页（{limit.get('kind')}）："
                              "压缩各项页数或余量；压缩会删掉评审内容要求的要点时硬停，请用户取舍")
        else:
            total = page_total(matrix, items)
            if total > value:
                issues.append(f"篇幅预算 {total:g} 页超过上限 {value} 页（{limit.get('kind')}）：压缩各项页数或余量；"
                              "压缩会删掉评审内容要求的要点时硬停，请用户取舍")
    return issues


def check_coverage(matrix: dict, count: int) -> list[str]:
    coverage = matrix.get("coverage")
    if not isinstance(coverage, dict) or set(coverage) != set(COVERAGE_ASPECTS):
        return [f"coverage 须且只须含 {'、'.join(COVERAGE_ASPECTS)} 三方面（R13）"]
    issues = []
    for aspect in COVERAGE_ASPECTS:
        entry = coverage[aspect] if isinstance(coverage[aspect], dict) else {}
        nos = entry.get("items")
        if set(entry) - {"items", "note"}:
            issues.append(f"coverage.{aspect}：只收 items 和 note")
        if not isinstance(nos, list) or not nos or not all(is_item_no(no, count) for no in nos):
            issues.append(f"coverage.{aspect}：items 写落在哪几项（矩阵序号），至少一项（R13）")
        elif len(nos) > 1 and not str(entry.get("note") or "").strip():
            issues.append(f"coverage.{aspect}：分布在多项，须在 note 写明已分布覆盖及依据（R13）")
    return issues


def validate_matrix(matrix: dict, rule_card: dict, fact_card: dict | None, resource_card: dict | None) -> list[str]:
    """返回全部问题；空列表才能请用户确认大纲。引用按当前的规则卡、事实卡、资源卡核对。"""
    if matrix.get("schema") != MATRIX_SCHEMA:
        return [f"响应矩阵 schema 应为 {MATRIX_SCHEMA}"]
    items = matrix.get("items")
    if not isinstance(items, list) or not items:
        return ["响应矩阵没有评审内容项：先运行 scaffold_matrix.py 出骨架"]
    issues = [f"响应矩阵不收顶层键 {key}" for key in sorted(set(matrix) - TOP_KEYS)]
    issues += check_item_titles(items, expected_items(rule_card))
    context = matrix_context(rule_card, fact_card, resource_card)
    rows = [item for item in items if isinstance(item, dict)]
    rule_keys = set(rule_rows(rule_card))
    for item in rows:
        label = f"第 {item.get('no')} 项"
        issues += check_item(item, label, context) + cites_issues(item, label, rule_keys)
    return issues + duplicate_table_issues(rows) + check_landing(rows, context) + \
        check_pages(matrix, rows, rule_card) + check_coverage(matrix, len(items))


def page_capacity(document_format: dict | None) -> int | None:
    """按锁定格式估算一页正文约多少字【推断】，只用来分篇幅；真实页数以第 4 步渲染计页为准。"""
    try:
        size, spacing = float(document_format["body_size_pt"]), float(document_format["line_spacing"])
        width = (document_format["page_width_cm"] - document_format["margin_left_cm"]
                 - document_format["margin_right_cm"]) * CM_TO_PT
        height = (document_format["page_height_cm"] - document_format["margin_top_cm"]
                  - document_format["margin_bottom_cm"]) * CM_TO_PT
        rule = document_format["line_spacing_rule"]
    except (KeyError, TypeError, ValueError):
        return None
    pitch = {"exact": spacing, "at_least": max(spacing, size * SINGLE_LINE)}.get(rule, size * SINGLE_LINE * spacing)
    if min(size, pitch, width, height) <= 0:
        return None
    return int(int(width // size) * int(height // pitch) * PAGE_FILL)


def joined(value: object, separator: str = "；") -> str:
    return separator.join(str(part) for part in value) if isinstance(value, list) and value else "—"


def resource_label(entry: dict) -> str:
    return f"{entry.get('id')} {entry.get('role') or entry.get('name') or entry.get('trade') or ''}".strip()


def item_row(item: dict, context: dict, capacity: int | None) -> str:
    no, title, pages = item.get("no"), str(item.get("title") or ""), item.get("pages")
    file = item_file(no, title) if is_item_no(no, 99) and title.strip() else "—"
    facts = joined(item.get("facts"), "、") + (f"（{item['facts_note']}）" if item.get("facts_note") else "")
    resources = [resource_label(context["resources"].get(ref, {"id": ref})) for ref in item.get("resources") or []
                 if isinstance(ref, str)]
    controls = joined(item.get("control_points"))
    words = str(int(pages * capacity)) if capacity and is_half_pages(pages, 0.5) else "—"
    return (f"| {cell(no)} | {cell(title)} | {cell(file)} | {cell(joined(item.get('points')))} | {cell(facts)} | "
            f"{cell(joined(resources, '、'))} | {cell(joined(item.get('mandatory'), '、'))} | {cell(controls)} | "
            f"{cell(pages) if pages is not None else '未预估'} | {words} |")


def landing_rows(items: list[dict], context: dict) -> list[str]:
    lines = ["| 编号 | 类型 | 条款原文 | 落在 |", "|---|---|---|---|"]
    for clause_id, clause in context["mandatory"].items():
        places = [f"第 {item.get('no')} 项" for item in items
                  if isinstance(item.get("mandatory"), list) and clause_id in item["mandatory"]]
        lines.append(f"| {cell(clause_id)} | {cell(clause.get('type'))} | {cell(clause_text(clause))} | "
                     f"{'、'.join(places) or '**没有落点**'} |")
    lines += [f"| {cell(clause_id)} | {cell(clause.get('type'))} | {cell(clause.get('text'))} | 阶段 8 提交前清单 |"
              for clause_id, clause in context["submission"].items()]
    return lines


def coverage_rows(matrix: dict) -> list[str]:
    coverage = matrix.get("coverage") if isinstance(matrix.get("coverage"), dict) else {}
    lines = ["| 方面 | 落在 | 依据 |", "|---|---|---|"]
    for aspect in COVERAGE_ASPECTS:
        entry = coverage.get(aspect) if isinstance(coverage.get(aspect), dict) else {}
        nos = entry.get("items") if isinstance(entry.get("items"), list) else []
        lines.append(f"| {aspect} | {'、'.join(f'第 {no} 项' for no in nos) or '—'} | {cell(entry.get('note'))} |")
    return lines


def budget_lines(matrix: dict, items: list[dict], rule_card: dict, capacity: int | None) -> list[str]:
    estimated = [item["pages"] for item in items if is_half_pages(item.get("pages"), 0.5)]
    limit = rule_card.get("page_limit") or {}
    value = page_limit_value(rule_card)
    scope = page_limit_scope(rule_card)
    scope_tag = f"，{scope}" if scope in {PAGE_LIMIT_EXCLUDES_FRONT, "含封面和目录"} else ""
    ceiling = f"上限 {value} 页（{limit.get('kind')}{scope_tag}）" if value is not None else "招标文件未规定篇幅上限"
    if not items or len(estimated) < len(items):
        return [f"- {ceiling}。已预估 {len(estimated)}/{len(items)} 项，不汇总未估项。"]
    capacity_line = f"- 一页约 {capacity} 字（按锁定格式估算【推断】）" if capacity else "- 格式未锁定，不估字数"
    if value is not None and scope == PAGE_LIMIT_EXCLUDES_FRONT:
        body = body_page_total(matrix, items)
        total = page_total(matrix, items)
        front = matrix.get("front_pages")
        if front == STANDARD_FRONT_PAGES:
            overall = f"常规封面 1 页 + 目录 1 页，总体不超过 {value + STANDARD_FRONT_PAGES} 页"
        elif value > LONGFORM_MIN_LIMIT and is_half_pages(front, 0) and front > STANDARD_FRONT_PAGES:
            # 长篇目录列到二级要好几页，阶段 7 的 W5 按这里登记的页数核对前页（长篇第 4 步）
            overall = f"封面与多页目录按 {math.ceil(front)} 页计，总体不超过 {value + math.ceil(front)} 页"
        else:
            overall = "封面与目录不计入上限"
        return [
            f"- 正文各项合计 {sum(estimated):g} 页 + 余量 {cell(matrix.get('reserve_pages'))} 页 = {body:g} 页；"
            f"正文{ceiling}；封面与目录 {cell(front)} 页，整份预计 {total:g} 页（{overall}）",
            fill_line(body, value), *floor_line(items, value), capacity_line,
        ]
    total = page_total(matrix, items)
    return [f"- 封面与目录计入 {cell(matrix.get('front_pages'))} 页 + 各项合计 {sum(estimated):g} 页 + 余量 "
            f"{cell(matrix.get('reserve_pages'))} 页 = {total:g} 页；{ceiling}",
            *([fill_line(total, value)] if value is not None else []),
            *(floor_line(items, value) if value is not None else []), capacity_line]


def floor_line(items: list[dict], limit: int) -> list[str]:
    """长篇每项不低于上限的 4%（longform-budget.md 第三节）：低于保底的项列出来提示，不挡大纲确认；评审内容
    本身很窄的由用户决定，不硬凑（长篇第 4 步，用户定只提示）。"""
    if limit <= LONGFORM_MIN_LIMIT:
        return []
    floor = limit * LONGFORM_FLOOR_SHARE
    low = [f"第 {item.get('no')} 项 {item['pages']:g} 页" for item in items
           if is_half_pages(item.get("pages"), 0.5) and item["pages"] < floor]
    if not low:
        return []
    return [f"- 低于保底页数 {floor:g} 页（上限的 {LONGFORM_FLOOR_SHARE:.0%}）的项：{'、'.join(low)}。"
            "评审内容本身很窄的，向用户说明，由用户决定，不硬凑（longform-budget.md 第三节）"]


def fill_line(budget: float, limit: int) -> str:
    """预算占上限的比例：把篇幅用足，成稿按上限的 95%～100% 排（longform-budget.md）【推断】。
    不论上限多少页都比（2026-12-15 用户定：限多少页就写多少页），原来只比长篇。"""
    share = budget / limit
    low, high = FILL_TARGET
    verdict = ("在目标区间内" if low <= share <= high
               else "偏低：按 longform-budget.md 补足各项预算" if share < low else "超过上限")
    return f"- 预算占上限的 {share:.0%}，目标 {low:.0%}～{high:.0%}，{verdict}"


def card_section(rule_card: dict, items: list[dict]) -> list[str]:
    """类别知识卡给各项的必备要点（W9 按此比对）和参考；卡片是通用施工知识【推断】，不是招标文件的规则。"""
    cards, missing = project_cards(rule_card)
    skipped = f"；尚未交付、先跳过：{'、'.join(missing)}" if missing else ""
    lines = ["## 五、类别知识卡要点【推断】", "",
             f"> 按规则卡的工程类别用卡：{'、'.join(card['name'] for card in cards) or '无'}{skipped}。"
             "卡片是通用施工知识，不是招标文件的规则：不适用本项目的控制点从上表删掉，写作时不再提示；留下的"
             "（原文或改写后带它的叫法）正文没写到，W9 提示，可以说明理由不写。参考只用来查资源卡缺什么，"
             "不直接写进施组（R7）。", ""]
    if not cards:
        return lines
    lines += ["| 序号 | 评审内容（原文） | 必备要点 | 参考 |", "|---|---|---|---|"]
    for item in items:
        no, title = item.get("no"), str(item.get("title") or "")
        if any(word in title for word in FOCUS_WORDS):
            lines.append(f"| {cell(no)} | {cell(title)} | 招标文件点名的重点难点优先，不套卡片要点 | — |")
            continue
        points = [f"{point['text']}（{name}）" for name, point in card_points(cards, title)]
        hints = [f"{hint}（{name}）" for name, hint in card_hints(cards, title)]
        lines.append(f"| {cell(no)} | {cell(title)} | {cell(joined(points))} | {cell(joined(hints))} |")
    return lines


def section_lines(items: list[dict]) -> list[str]:
    """二级小节与每节预算：阶段 5 按这里的顺序一节一节写、一节一节确认。"""
    lines = ["## 六、二级小节与篇幅", "",
             "> 中间稿里的二级标题照这里写（编号按版式加），顺序一致，不多不少；每节预算合计等于本项预算。", ""]
    for item in items:
        sections = item_sections(item)
        pages = item.get("pages")
        lines += [f"### 第 {cell(item.get('no'))} 项 {cell(item.get('title'))}"
                  f"（{cell(pages) if pages is not None else '未预估'} 页）", ""]
        if not sections:
            lines += ["还没有排二级小节。", ""]
        else:
            lines += ["| 二级标题 | 页数 | 本节要点 |", "|---|---|---|"]
            lines += [f"| {cell(section_heading(item.get('no'), index, str(section['title']).strip()))} | "
                      f"{cell(section.get('pages')) if section.get('pages') is not None else '未预估'} | "
                      f"{cell(joined(section.get('points')))} |" for index, section in enumerate(sections, 1)]
            lines.append("")
        lines += table_lines(item, sections)
    return lines


def table_lines(item: dict, sections: list[dict]) -> list[str]:
    """放进本项的招标附表：原题、放在哪一节、预计页数。"""
    lines = []
    for table in item_tables(item):
        section = table.get("section")
        where = (f"放在 {section_heading(item.get('no'), section, str(sections[section - 1]['title']).strip())}"
                 if isinstance(section, int) and 1 <= section <= len(sections) else "本项内")
        pages = f"，约 {table['pages']:g} 页" if isinstance(table.get("pages"), (int, float)) else ""
        lines.append(f"- 附表：{cell(table['title'])}（{where}{pages}）")
    return lines + [""] if lines else []


def render_matrix(matrix: dict, inputs: dict, project_name: str, issues: list[str]) -> str:
    context = matrix_context(inputs["rule_card"], inputs["fact_card"], inputs["resource_card"])
    items = [item for item in matrix.get("items") or [] if isinstance(item, dict)]
    lines = [f"# 响应矩阵与大纲（{project_name}）", "", *status_lines(issues, "response-matrix"), "",
             "> 由 `analysis/response-matrix.json` 生成，改大纲请改 JSON。一项评审内容对应一个中间稿，标题用原文，顺序与规则卡"
             "一致。页数是预算，真实页数以第 4 步渲染计页为准；控制点由类别知识卡预填（第五节），按本项目删改。", ""]
    if inputs.get("outline_only"):
        lines += ["> **资源卡有缺口：大纲可以确认，补齐资料、重新确认资源卡之前不能逐项撰写（R8）。**", ""]
    lines += ["## 一、逐项矩阵", "",
              "| 序号 | 评审内容（原文） | 中间稿 | 要点 | 事实 | 资源 | ★/实质性 | 控制点 | 页数 | 约字数 |",
              "|---|---|---|---|---|---|---|---|---|---|", *[item_row(item, context, inputs.get("capacity")) for item in items],
              "", "## 二、强制条款落点（R5）", "", *landing_rows(items, context), "",
              "## 三、实施、进度、组织（R13）", "", *coverage_rows(matrix), "",
              "## 四、篇幅预算", "", *budget_lines(matrix, items, inputs["rule_card"], inputs.get("capacity")), "",
              *card_section(inputs["rule_card"], items), "", *section_lines(items)]
    return "\n".join(lines).rstrip("\n") + "\n"


def load_inputs(project_dir: Path, state: dict) -> dict:
    record = (state.get("cards") or {}).get("resource_card") or {}
    return {"rule_card": load_json(project_dir / RULE_CARD_FILE, "规则卡"),
            "fact_card": load_optional(project_dir, FACT_CARD_FILE, "事实卡"),
            "resource_card": load_optional(project_dir, RESOURCE_CARD_FILE, "资源卡"),
            "capacity": page_capacity(state.get("document_format")),
            "outline_only": bool(record.get("outline_only"))}


def writing_inputs(project_dir: Path) -> dict:
    """阶段 5 写作闸和第 4 步门禁共用的输入：确认过的大纲加三张卡。"""
    return {"matrix": load_json(project_dir / MATRIX_FILE, "响应矩阵"),
            "rule_card": load_json(project_dir / RULE_CARD_FILE, "规则卡"),
            "fact_card": load_optional(project_dir, FACT_CARD_FILE, "事实卡"),
            "resource_card": load_optional(project_dir, RESOURCE_CARD_FILE, "资源卡")}


def matrix_items(inputs: dict) -> dict[int, dict]:
    return {item["no"]: item for item in inputs["matrix"].get("items") or []
            if isinstance(item, dict) and isinstance(item.get("no"), int) and not isinstance(item.get("no"), bool)}


def check_matrix(project_dir: Path) -> dict:
    """校验并重出大纲视图，不改状态。"""
    project_dir, state = load_project(project_dir)
    matrix = load_json(project_dir / MATRIX_FILE, "响应矩阵")
    inputs = load_inputs(project_dir, state)
    issues = validate_matrix(matrix, inputs["rule_card"], inputs["fact_card"], inputs["resource_card"])
    view = project_dir / MATRIX_VIEW
    view.write_text(render_matrix(matrix, inputs, state.get("project_name", ""), issues), encoding="utf-8")
    return {"issues": issues, "views": [str(view)], "outline_only": inputs["outline_only"]}


def confirm_matrix(project_dir: Path) -> dict:
    """用户明确同意大纲后才调用；阶段 3 须已完成且仍成立，矩阵每行连带锁定它依赖的规则行、事实和资源。"""
    project_dir, state = load_project(project_dir)
    if state["stages"].get("3") != "done":
        raise ValueError("阶段 3 事实卡与资源卡未完成，大纲不能确认")
    upstream = stage3_issues(project_dir, state)
    if upstream:
        raise ValueError(f"阶段 3 的卡片不再成立，先处理再确认大纲：{upstream[0]}")
    result = check_matrix(project_dir)
    if result["issues"]:
        raise ValueError(f"响应矩阵还有 {len(result['issues'])} 个问题，不能确认：{result['issues'][0]}")
    record_confirmation(project_dir, state, "response_matrix", MATRIX_FILE, ("rule_card", "fact_card", "resource_card"))
    if state["stages"].get("4") == "pending":
        state["stages"]["4"] = "in-progress"
    save_state(project_dir, state)
    return {"project": str(project_dir), "response_matrix": "confirmed", "outline_only": result["outline_only"],
            "views": result["views"]}


def stage4_issues(project_dir: Path, state: dict) -> list[str]:
    """阶段 4 完成条件：阶段 3 的卡片仍成立；大纲已确认且未失效；按当前规则复核仍通过。"""
    issues = stage3_issues(project_dir, state)
    status = card_status(project_dir, state, "response_matrix")
    if status["status"] != "confirmed":
        return issues + [f"响应矩阵{status['reason']}：校验用 --check response-matrix，用户同意后 --confirm response-matrix"]
    if issues:
        return issues
    matrix = load_json(project_dir / MATRIX_FILE, "响应矩阵")
    inputs = load_inputs(project_dir, state)
    current = validate_matrix(matrix, inputs["rule_card"], inputs["fact_card"], inputs["resource_card"])
    # 输入都已锁定；按当前规则再核一次，Skill 升级收紧校验后，旧规则下确认的大纲也要过新规则
    return [f"响应矩阵按当前规则复核不通过：{issue}" for issue in current]
