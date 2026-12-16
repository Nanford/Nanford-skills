"""W6 prose-style gate of hefeishizu-bid: fragment lists, bracket stacking, tabularised body text,
verbose/multi-topic subheadings, and mechanical cross-subsection repetition.

迁移来源见 CHANGELOG《脚本来源》，相对来源的改动：
  * 只留碎片清单、「**引导词：** / **引导词。**」堆砌与跨小节重复、固定段首标签/雷同起句重复、
    括号编号连续起段、单段多重括号文风规则（R16、R20、Q6），
    章内深度和★覆盖率去掉：篇幅由矩阵预算管（W5），★落点由 B9 管；
  * 原 HEADING_RE 只认 ## 到 ####，施组中间稿的开头段落在一级标题下面，这里从 # 起分节；
  * 新增正文表格化：表头和表题都不属于 R16 允许的表（机械设备、劳动力、管理人员配备、物资、进度计划、
    质量控制点、危大工程、风险矩阵、分项工程量、临时用地及招标附表）时报警；
  * 新增反机械化/去模板检测：捕获句号结尾加粗引导语、跨小节重复行首加粗引导语、
    全项行首加粗引导语总量过高、固定段首标签重复及多段雷同八字起句（仅作写作质量提示）；
  * 新增二至四级标题简练度检测：拦截冗长（不含编号超 16 字）或并列串接多项主题的繁琐小节标题
    （一级标题照抄招标评审内容原文，不检查）；
  * 不再自己读目录、写报告：check_qingtian_gates 逐项传入 output/实施方案/ 的中间稿文字，
    返回命中列表，命令行入口去掉。

INPUT: one item draft's Markdown text.
OUTPUT: w6_hits(text) -> [{gate: "W6", match, message}].
POS: style layer of the step-4 gates (design v1 §9 第 4a 步); thresholds are heuristics
     【推断】, hints only (W items never block, 决策 4a-2A).
"""

from __future__ import annotations

from collections import Counter
import re

from text_gates import LAYOUT_MARKER, TABLE_RULE, hit

HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")
# 整节带框（R16 的例外，2026-12-16 用户定）：框里带标签的一行正文少于这么多字、又没有图表，算一格只写几个字【推断】
FRAME_ROW_RE = re.compile(r"^<!--\s*frame-row(?::\s*(.+?))?\s*-->$")
FRAME_ROW_MIN_CHARS = 40
FRAME_VISUAL_PREFIXES = ("![", "|", "<!-- gallery-start", "<!-- side-image-start")
# 二至四级标题前导序号：（一）、(1)、1.、1.1、1.2.1、1、等；避免吞掉紧跟在“3.”后的工程量数字（如“3.6557.44m³”）或无编号的“11.1m”
HEADING_NUMBER_PREFIX_RE = re.compile(
    r"^(?:[（(][一二三四五六七八九十\d]+[）)]|"
    r"\d{1,2}(?:\.\d{1,2}(?!\d))+[.、]?(?=\s|$|[一-龥])|"
    r"\d{1,2}[.、]|"
    r"[一二三四五六七八九十]+[、.．])\s*"
)
HEADING_MAX_CHARS = 16
HEADING_MULTI_TOPIC_MIN_CHARS = 12
HEADING_LEVEL_LABELS = {2: "二级标题", 3: "三级标题", 4: "四级标题"}
LIST_LINE_RE = re.compile(r"^[-*+]\s+\S")
# 行首「**引导词：** / **引导词。**」+ 正文：覆盖冒号或句号在星号内外两种写法；整行加粗小节题（无后续正文）
# 及普通句首/行内加粗术语（后无标点边界）不命中。
LEAD_IN_BOLD_RE = re.compile(
    r"^\s*(?:[-*+]\s+|\d+[.、]\s*)?\*\*([^*]{1,24}?)(?:[:：。.]\*\*|\*\*[:：。.])\s*\S"
)
# 未加粗的固定段首标签（如 `技术参数及工艺控制：……`），用于捕获去星号后的机械骨架；排除“注：”。
PLAIN_LABEL_RE = re.compile(r"^\s*([一-龥A-Za-z0-9、/]{4,18})[:：。]\s*\S")
# 段中/段尾句号或分号后反复出现的固定模板标签（如 `。安全与环保：……`、`。质量控制：……`）
INLINE_LABEL_RE = re.compile(r"[。！？；]\s*([一-龥A-Za-z0-9、/]{3,12})[:：]\s*\S")
INLINE_LABEL_EXEMPT = frozenset({"注", "备注", "其中", "例如", "比如", "包括", "如下", "具体如下", "详见", "说明", "注意", "提示"})
CJK_RE = re.compile(r"[一-龥]")
# 连续用「（1）（2）（3）」起段，或在同一段塞入多组括号补充，容易形成机械说明书文风。
PAREN_NUMBER_PREFIX_RE = re.compile(r"^\s*[（(]\d{1,2}[）)]\s*")
FORMULA_LIKE_RE = re.compile(r"[=≥≤<>＋+*/×÷]")
# R16 允许做成表的内容：表头或表题里出现其中一个词才算【推断】
# 工程量：分工点、分批、分阶段的数量表，和条形图配套（长篇第 5 步本机回归，用户定 A）
# 临时用地、附表：临时用地表和招标文件要求附带的附表（长篇第 5 步本机回归，用户定 A）
ALLOWED_TABLE_WORDS = ("机械", "设备", "劳动力", "工种", "物资", "材料", "进度", "横道", "网络", "控制点", "危大",
                       "危险性较大", "风险", "工程量", "临时用地", "附表")
# 管理人员配备表：表头既有岗位、又有人数或持证的归劳动力一类（长篇第 5 步本机回归，用户定 A）；
# 只有“责任岗位”一列、没有人数和持证的是措施表，照旧报
STAFFING_HEADER_RE = re.compile(r"岗位.*(?:人数|持证)|(?:人数|持证).*岗位")

REPEAT_LEAD_IN_MIN = 3
TOTAL_LEAD_IN_MIN = 8
REPEAT_LABEL_MIN = 3
REPEAT_PREFIX_LEN = 8
REPEAT_PREFIX_MIN = 4


def is_prose_line(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped and not LIST_LINE_RE.match(stripped)
                and not stripped.startswith(("|", "#", "!", "<!--")))


def chinese_parenthesis_pairs(line: str) -> int:
    """只统计中文全角括号；英文公式和函数调用不纳入此文风检查。"""
    return min(line.count("（"), line.count("）"))


def parse_sections(md_text: str) -> list[dict]:
    """按 # 到 #### 标题分节，统计每节的列表行、引导词行和正文段。"""
    sections: list[dict] = []
    for line in md_text.splitlines():
        match = HEADING_RE.match(line.strip())
        if match:
            sections.append({"title": match.group(2).strip(), "body_lines": []})
        elif sections:
            sections[-1]["body_lines"].append(line)
    for section in sections:
        lines = section["body_lines"]
        section["list_lines"] = sum(1 for ln in lines if LIST_LINE_RE.match(ln.strip()))
        section["lead_in_bold_lines"] = sum(1 for ln in lines if LEAD_IN_BOLD_RE.match(ln))
        # 「**引导词：** 正文」不算成段论述，从 paragraph_lines 中剔除，否则会掩盖碎片文风
        section["paragraph_lines"] = sum(
            1 for ln in lines
            if ln.strip() and not LIST_LINE_RE.match(ln.strip()) and not LEAD_IN_BOLD_RE.match(ln)
            and not ln.strip().startswith(("|", "#", "!")) and not LAYOUT_MARKER.match(ln.strip()))
    return sections


def section_hits(md_text: str) -> list[dict]:
    hits = []
    for section in parse_sections(md_text):
        title = section["title"][:40]
        if section["list_lines"] >= 5 and section["paragraph_lines"] < 2:
            hits.append(hit("W6", f"fragment|{title}", f"疑似碎片清单文风（列表{section['list_lines']}行/正文段"
                            f"{section['paragraph_lines']}）：{title}——措施成段写（R16）"))
        if section["lead_in_bold_lines"] >= 4:
            hits.append(hit("W6", f"lead-in|{title}", f"行首加粗引导语堆砌（{section['lead_in_bold_lines']}处）："
                            f"{title}——改为自然段，或提升为独立小节标题（R16、Q6）"))
    return hits


def repetition_hits(md_text: str) -> list[dict]:
    """跨小节机械化复读检测（Q6、Q10）：重复行首加粗引导语、总量过多、固定段首标签、段中/段尾重复模板标签与雷同起句。"""
    bold_labels: Counter[str] = Counter()
    bold_total = 0
    plain_labels: Counter[str] = Counter()
    inline_labels: Counter[str] = Counter()
    prefixes: Counter[str] = Counter()
    for line in md_text.splitlines():
        if not is_prose_line(line):
            continue
        stripped = line.strip()
        for inline_match in INLINE_LABEL_RE.finditer(stripped):
            in_label = inline_match.group(1).strip()
            if in_label and in_label not in INLINE_LABEL_EXEMPT and not in_label.startswith("注"):
                inline_labels[in_label] += 1
        bold_match = LEAD_IN_BOLD_RE.match(stripped)
        if bold_match:
            bold_total += 1
            label = bold_match.group(1).strip()
            if label:
                bold_labels[label] += 1
            continue
        plain_match = PLAIN_LABEL_RE.match(stripped)
        if plain_match:
            label = plain_match.group(1).strip()
            if not label.startswith("注"):
                plain_labels[label] += 1
        norm = re.sub(r"[^一-龥A-Za-z0-9]", "", stripped)
        if len(norm) >= REPEAT_PREFIX_LEN and len(CJK_RE.findall(norm[:REPEAT_PREFIX_LEN])) >= 6:
            prefixes[norm[:REPEAT_PREFIX_LEN]] += 1
    hits: list[dict] = []
    for label, count in bold_labels.items():
        if count >= REPEAT_LEAD_IN_MIN:
            hits.append(hit("W6", f"repeat-lead-in|{label}",
                            f"跨小节重复使用行首加粗引导语“{label}”（{count}处）——避免机械套用统一模板开头，"
                            "改为贴合具体工序的自然段起句（R16、Q6）"))
    if bold_total >= TOTAL_LEAD_IN_MIN:
        hits.append(hit("W6", "lead-in-total",
                        f"全项行首加粗引导语过多（{bold_total}处）——避免机械化卡片式堆砌，常规段落直接成段论述（R16、Q6）"))
    flagged_labels = {label: count for label, count in plain_labels.items() if count >= REPEAT_LABEL_MIN}
    for label, count in flagged_labels.items():
        hits.append(hit("W6", f"repeat-label|{label}",
                        f"跨小节重复使用固定段首标签“{label}”（{count}处）——避免机械套用统一段落骨架，"
                        "按各工序逻辑自然起句（R16、Q6）"))
    for label, count in inline_labels.items():
        if count >= REPEAT_LABEL_MIN and label not in flagged_labels:
            hits.append(hit("W6", f"repeat-inline-label|{label}",
                            f"跨小节在段中/段尾重复使用固定模板标签“{label}：”（{count}处）——避免机械模板化收尾，"
                            "将控制要求融入具体工序正文（R16、Q6）"))
    for prefix, count in prefixes.items():
        if count >= REPEAT_PREFIX_MIN and not any(label.startswith(prefix) for label in flagged_labels):
            hits.append(hit("W6", f"repeat-prefix|{prefix}",
                            f"多处段落以相同套话起句“{prefix}…”（{count}处）——避免跨小节机械复读，"
                            "结合具体部位与工序差异化表述（R16、Q6）"))
    return hits


def parenthesis_hits(md_text: str) -> list[dict]:
    lines = md_text.splitlines()
    numbered = sum(1 for line in lines if is_prose_line(line) and PAREN_NUMBER_PREFIX_RE.match(line))
    heavy = sum(1 for line in lines if is_prose_line(line) and chinese_parenthesis_pairs(line) >= 2
                and not FORMULA_LIKE_RE.search(line))
    hits = []
    if numbered >= 2:
        hits.append(hit("W6", "paren-number", f"括号编号连续起段（{numbered}处）——按主题拆成自然段或独立小节（R20）"))
    if heavy >= 1:
        hits.append(hit("W6", "paren-heavy", f"单段多重括号补充（{heavy}处）——把枚举直接写入句子、拆段或改用必要表格（R20）"))
    return hits


def table_blocks(md_text: str) -> list[tuple[str, str]]:
    """(表题, 表头)：表题取表格上方最近一个非空行。"""
    blocks, caption, in_table = [], "", False
    for line in md_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            if not in_table and not TABLE_RULE.match(stripped):
                blocks.append((caption, stripped))
            in_table = True
        else:
            in_table = False
            caption = stripped or caption
    return blocks


def table_allowed(caption: str, header: str) -> bool:
    """表题或表头属于 R16 允许做成表的内容。不利天气与节假日测算表是进度计划 weather_allowances 的正文表，
    stage-5-writing.md 要求列出，归 R16 的“进度计划”；表题常不带“进度”二字，原来被当成措施表报 W6（v1.1 第 6 步
    回归）。只认“测算”加“不利”或“天气”，措施表照旧报。"""
    text = caption + header
    return (any(word in text for word in ALLOWED_TABLE_WORDS) or bool(STAFFING_HEADER_RE.search(header))
            or ("测算" in text and ("不利" in text or "天气" in text)))


def table_hits(md_text: str) -> list[dict]:
    """正文表格化（R16）：只有天然表格化的内容可以做成表，措施一律成段写。"""
    return [hit("W6", f"table|{header[:40]}", f"表格“{header[:40]}”不属于可以做成表的内容（机械设备、劳动力、管理人员配备、"
                "物资、进度计划、质量控制点、危大工程、风险矩阵、分项工程量、临时用地表及招标附表）：措施成段写，不做措施控制表（R16）")
            for caption, header in table_blocks(md_text)
            if not table_allowed(caption, header)]


def heading_conciseness_hits(md_text: str) -> list[dict]:
    """二至四级标题简练精准检测（Q6）：不查一级标题（一级标题须原文照抄评审内容，守 B1）。"""
    hits: list[dict] = []
    for line in md_text.splitlines():
        match = HEADING_RE.match(line.strip())
        if not match:
            continue
        level = len(match.group(1))
        if level < 2:
            continue
        raw_title = match.group(2).strip()
        pure = HEADING_NUMBER_PREFIX_RE.sub("", raw_title).strip()
        if not pure:
            continue
        label = HEADING_LEVEL_LABELS.get(level, f"{level}级标题")
        if len(pure) > HEADING_MAX_CHARS:
            hits.append(hit(
                "W6",
                f"heading-long|{pure[:30]}",
                f"{label}“{raw_title}”偏长（不含编号 {len(pure)} 字，超过 {HEADING_MAX_CHARS} 字）——"
                "标题应简练精准表达本节核心要点（如将“施工总体顺序、流水段划分与测量放线控制”精简为“施工顺序与流水段划分”），"
                "细节与全部子项写入正文（Q6）",
            ))
        elif len(pure) > HEADING_MULTI_TOPIC_MIN_CHARS and (
            pure.count("、") >= 2 or ("、" in pure and any(conj in pure for conj in ("与", "及", "和")))
        ):
            hits.append(hit(
                "W6",
                f"heading-stacked|{pure[:30]}",
                f"{label}“{raw_title}”并列串接多项内容——避免为涵盖所有细节而堆砌长标题，"
                "只提炼本节核心主题或拆分为平行小节（Q6）",
            ))
    return hits


def frame_fragment_hits(md_text: str) -> list[dict]:
    """格式打开“整节带框”的项不查正文表格化（用户照参考施组排），改查框里带标签的一行是不是只写了几个字。"""
    hits: list[dict] = []
    label, texts, visual = None, [], False
    for line in [*md_text.splitlines(), "<!-- frame-end -->"]:
        stripped = line.strip()
        row = FRAME_ROW_RE.fullmatch(stripped)
        if row or stripped in {"<!-- frame-start -->", "<!-- frame-end -->"}:
            chars = len(re.sub(r"[\s*]", "", "".join(texts)))
            if label and not visual and chars < FRAME_ROW_MIN_CHARS:
                hits.append(hit("W6", f"frame-row|{label[:20]}",
                                f"框里“{label}”一行只写了 {chars} 字：写成完整的段落，交代做法、参数、检查和放行，"
                                "或并进相邻一行（R16 照参考排时框里仍成段写）"))
            label, texts, visual = (row[1].strip() if row and row[1] else None), [], False
            continue
        if stripped.startswith(FRAME_VISUAL_PREFIXES):
            visual = True
        elif stripped and not stripped.startswith(("<!--", "#")):
            texts.append(stripped)
    return hits


def w6_hits(md_text: str, *, framed: bool = False) -> list[dict]:
    """framed：项目格式打开了“整节带框”（R16 的例外），正文表格化不提示，改查框里一格只写几个字。"""
    return (section_hits(md_text) + repetition_hits(md_text) + parenthesis_hits(md_text)
            + (frame_fragment_hits(md_text) if framed else table_hits(md_text)) + heading_conciseness_hits(md_text))
