"""Addenda answers and contract terms for the fact card of hefeishizu-bid: candidates of the 补疑 and 合同条款 categories.

INPUT: the TextIndex groups of scaffold_facts.text_groups (招标文件 texts; an addenda file is one whose name matches
       scaffold_rule_card.ADDENDA_FILE); text_gates.PRICE_TERM and MONEY (what gate B13 blocks in the 施组).
OUTPUT: addenda_facts() → 补疑 candidates, one per answered question (问…回复…) and one per change sentence (改为、
        取消、不在范围、以…为准); contract_term_facts() → 合同条款 candidates (合同形式、缺陷责任期、质量保修期、工期延误);
        each with suggested verbatim_terms. drop_price_clauses(), suggest_terms() and usable_term() are shared by
        both.
POS: stage-3 helper (2026-12-07 用户定 A, after a real-score review). In a real field of 600-odd scored bids a rival that
     cited the addenda 41 times and wrote the contract's warranty and delay terms scored above a 施组 that cited the
     addenda once and the contract never; the fact scaffold had read neither. Candidates only (checked=false): the
     user deletes what the 施组 does not need and fixes the verbatim_terms, which gate B15 then finds in the drafts.
     Price clauses are cut before they reach a candidate (B13); 价格调整、风险幅度 are not read at all, like the
     可调整价差 table in scaffold_facts. No term under 4 characters and no bare size is suggested (v2.15, 用户定 A):
     C20、B1、12mm match anywhere in a 施组, so finding them proves nothing; such a fact gets no suggestion and the
     user writes the term at confirmation.
"""

from __future__ import annotations

import re

from fact_resource_cards import ADDENDA_CATEGORY, CONTRACT_CATEGORY
from scaffold_rule_card import ADDENDA_FILE, TextIndex, find_all
from text_gates import MONEY, PRICE_TERM

ADDENDA_BASIS = "招标文件"  # 补疑是招标文件的组成部分，出处写补疑文件和行号
MAX_ADDENDA_FACTS = 60
QUESTION_CHARS = 120
ANSWER_CHARS = 200
# 答疑的回复标记；同一行里问、答连写的也认（"……运距?回复：……"）
ANSWER_MARK = re.compile(r"(?:回复|答复|回答|答)\s*[:：]")
ANSWER_LEAD = re.compile(r"^(?:\s*(?:回复|答复|回答|答)\s*[:：])+\s*")  # "回复：回复：……"
QUESTION_END = re.compile(r"[？?]")
# "暖通：""门卫：""土建装饰"这类分组标题：结束上一条回复，不算进下一问
GROUP_HEADING = re.compile(r"^(?:[一-龥]{2,8}[:：]?|[一二三四五六七八九十]{1,3}[、.．].{0,30})$")
# 补疑正文（不是问答）里改了做法或范围的句子
CHANGE_WORDS = re.compile(r"改为|调整为|变更为|更正为|修改为|统一为|取消|增设|不计入|不在[^，。；]{0,6}范围|以[^，。；]{1,12}为准")
CHANGED_TO = re.compile(r"(?:改为|调整为|变更为|更正为|修改为|统一为)([^，。；,;：:？?]{2,20})")
# 只讲费用、报价的分句：施组不写（B13），整条只剩这些的不进候选
PRICE_CLAUSE = re.compile(r"不予调整|单独列项|单独开项|不再另行|费用|计取|计费|综合考虑|报价|让利|价款")
# 只指向图的回复（"补充大样""工程量如下图"），离开那张图没有内容
FIGURE_ONLY = re.compile(r"^(?:回复[:：])?(?:补充)?(?:大样|详图|图纸|如下图|下图|见下图)*(?:详图|图纸|大样)?[:：]?$|下图")
# 规格代号：C20、Q235B、图集号 22J403-1-YP1/4-7、线缆型号 YJV-3*6-PE32
SPEC_CODE = re.compile(r"(?<![A-Za-z0-9])\d{0,3}[A-Z]{1,4}-?\d[A-Za-z0-9./*×\-]*")
# 只有数字和长度单位的（12mm、2～3mm、1300、150米）：施组里到处都有，不当原词建议
SIZE_ONLY = re.compile(r"\d+(?:\.\d+)?(?:[～~\-]\d+(?:\.\d+)?)?(?:mm|MM|㎜|毫米|cm|厘米|m|米)?厚?")
MIN_TERM_CHARS = 4  # 短于 4 个字的（C20、B1、3mm）哪里都碰得上，写到了也看不出响应了补疑
MAX_TERMS = 3
SHORT_CLAUSE = (4, 16)  # 回复的第一个分句这么长又带数字的（"5mm花纹钢板"），整句就是做法
SPLIT_CLAUSES = re.compile(r"[，,；;。]")
TEMPLATE_GAPS = re.compile(rf"[{chr(0xFFFF)}_]+|\s+")  # 合同格式的空白和占位符；空格一并去掉，"24 个月"写成"24个月"

# 合同条款：(标签, 标签正则, 往后看几个字, 取值正则；None 取到句号为止的整句, 整句是否从标签起取)。
# 价格调整、风险幅度不读（B13）
CONTRACT_SPECS = (
    ("合同形式", r"合同价格形式[:：]", 40, r"单价合同|总价合同|成本加酬金合同", False),
    ("缺陷责任期", r"缺陷责任期的?(?:具体)?期限[:：为]?", 40, r"\d+个月|\d+年|[一二两三四五六]年", False),
    ("质量保修期", r"质量保修期如下[:：]?", 400, None, False),
    ("工期延误", r"因承包人原因(?:造成|导致)工期延误", 220, None, True),
)
# 通用合同条款里的"在专用合同条款中约定"不是本项目的取值
GENERIC_CLAUSE = re.compile(r"专用合同条款中约定|专用合同条款另有约定|见《专用合同条款")
WARRANTY_END = "质量保修期自"
CONTRACT_HITS = 40  # 示范文本里同一标签出现多处，通用条款的在前也要翻到专用条款


def is_price_clause(part: str) -> bool:
    return bool(PRICE_TERM.search(part) or MONEY.search(part) or PRICE_CLAUSE.search(part))


def drop_price_clauses(text: str) -> str:
    """去掉讲报价、费用、金额的分句，留下做法和范围。分句之间统一用逗号接。"""
    return "，".join(part.strip() for part in SPLIT_CLAUSES.split(text) if part.strip() and not is_price_clause(part))


def usable_term(term: str) -> bool:
    """能当原词建议的：不短于 4 个字、不是纯尺寸、不带报价和金额（B13）。"""
    bare = re.sub(r"\s+", "", term)
    return (len(bare) >= MIN_TERM_CHARS and not SIZE_ONLY.fullmatch(bare)
            and not (PRICE_TERM.search(term) or MONEY.search(term)))


def suggest_terms(text: str) -> list[str]:
    """建议的原词：改成的新做法优先，其次带数字的短做法句，再次规格代号。改成的值太短（“改为C20”）就不建议，
    不退到别的取法：那里只剩“统一改为C20”这种原话，施组不会照抄。只是建议，核实时改。"""
    changed = [match.group(1).strip() for match in CHANGED_TO.finditer(text)]
    first = re.sub(r"^按|计入?$", "", SPLIT_CLAUSES.split(text)[0].strip())
    plain = SHORT_CLAUSE[0] <= len(first) <= SHORT_CLAUSE[1] and not re.search(r"是否|[:：？?]", first)
    short = [first] if plain and re.search(r"\d", first) else []
    codes = [code.rstrip(".-/") for code in SPEC_CODE.findall(text)]
    terms = changed or short or codes
    return [term for term in dict.fromkeys(terms) if usable_term(term)][:MAX_TERMS]


def candidate(category: str, text: str, source: str, terms: list[str]) -> dict:
    fact = {"id": "", "category": category, "text": text, "basis": ADDENDA_BASIS, "source": source, "checked": False}
    if terms:
        fact["verbatim_terms"] = terms
    return fact


def addenda_indexes(groups: list[tuple[str, list[TextIndex]]]) -> list[TextIndex]:
    return [index for basis, indexes in groups if basis == "招标文件" for index in indexes if ADDENDA_FILE.search(index.name)]


def tail_lines(lines: list[tuple[int, str]], limit: int) -> list[tuple[int, str]]:
    """从后往前取整行，够 limit 个字为止：问题前面常粘着上一组的标题和说明。"""
    kept, size = [], 0
    for line_no, text in reversed(lines):
        if size >= limit:
            break
        kept.insert(0, (line_no, text))
        size += len(text)
    return kept


class QaReader:
    """逐行读答疑：回复标记以前是问，以后是答；答到下一个问号行或分组标题为止。"""

    def __init__(self) -> None:
        self.pairs: list[tuple[int, str, str, int]] = []  # (问的首行, 问, 答, 答的末行)
        self.question: list[tuple[int, str]] = []
        self.answer: list[tuple[int, str]] | None = None

    def close(self) -> None:
        """结束一条回复；还没有回复时什么都不做，攒着的问留给下一个回复标记。"""
        if self.answer is None:
            return
        asked = tail_lines([line for line in self.question if line[1]], QUESTION_CHARS)
        first = asked[0][0] if asked else self.answer[0][0]
        answer = ANSWER_LEAD.sub("", " ".join(text for _, text in self.answer if text))
        self.pairs.append((first, "".join(text for _, text in asked), answer, self.answer[-1][0]))
        self.question, self.answer = [], None

    def feed(self, line_no: int, line: str) -> None:
        mark = ANSWER_MARK.search(line)
        if mark:
            self.close()
            self.question.append((line_no, line[:mark.start()].strip()))
            self.answer = [(line_no, line[mark.end():].strip())]
            return
        if GROUP_HEADING.match(line):
            self.close()
            self.question = []  # 分组标题以前的说明不算下一问
            return
        if self.answer is not None and QUESTION_END.search(line):
            self.close()
        (self.answer if self.answer is not None else self.question).append((line_no, line))


def qa_pairs(index: TextIndex) -> list[tuple[int, str, str, int]]:
    reader = QaReader()
    for line_no in index.content_lines():
        line = index.lines[line_no].strip()
        if line:
            reader.feed(line_no, line)
    reader.close()
    return reader.pairs


def qa_fact(index: TextIndex, pair: tuple[int, str, str, int]) -> dict | None:
    first, question, answer, _ = pair
    answer = drop_price_clauses(answer)
    if len(answer) < 2 or FIGURE_ONLY.search(answer) and len(answer) < 12:
        return None
    question = drop_price_clauses(question) or question
    text = f"问：{question[-QUESTION_CHARS:]}；答：{answer[:ANSWER_CHARS]}"
    return candidate(ADDENDA_CATEGORY, text, index.source(first), suggest_terms(answer))


def change_facts(index: TextIndex, answered: list[tuple[int, int]]) -> list[dict]:
    """问答以外的补疑正文里，改了做法或范围的整句。落在问答里的句子已由问答取过。"""
    facts, covered = [], -1
    for match in CHANGE_WORDS.finditer(index.flat):
        if match.start() < covered:
            continue
        begin = max((index.flat.rfind(mark, 0, match.start()) for mark in "。；！？"), default=-1) + 1
        stops = [at for at in (index.flat.find(mark, match.end()) for mark in "。；！？") if at >= 0]
        stop = min(stops) + 1 if stops else len(index.flat)
        covered = stop
        line_no = index.offsets[begin]
        if any(first <= line_no <= last for first, last in answered) or QUESTION_END.search(index.flat[begin:stop]):
            continue  # 问答里的句子由问答取过；没回复的问句不是改动
        sentence = drop_price_clauses(index.flat[begin:stop])
        if len(sentence) >= 6:
            facts.append(candidate(ADDENDA_CATEGORY, sentence[:ANSWER_CHARS], index.source(line_no), suggest_terms(sentence)))
    return facts


def addenda_facts(groups: list[tuple[str, list[TextIndex]]]) -> list[dict]:
    """补疑、答疑、澄清文件里的问答和改动句，类别记补疑；同一句只收一次，最多 MAX_ADDENDA_FACTS 条。"""
    facts, seen = [], set()
    for index in addenda_indexes(groups):
        pairs = qa_pairs(index)
        found = [qa_fact(index, pair) for pair in pairs]
        found += change_facts(index, [(pair[0], pair[3]) for pair in pairs])
        for fact in found:
            if fact is not None and fact["text"] not in seen:
                seen.add(fact["text"])
                facts.append(fact)
    return facts[:MAX_ADDENDA_FACTS]


def contract_value(index: TextIndex, match: re.Match, reach: int, shape: str | None, from_label: bool) -> str:
    window = index.flat[match.start() if from_label else match.end():match.end() + reach]
    if shape is not None:
        found = re.search(shape, TEMPLATE_GAPS.sub("", index.flat[match.end():match.end() + reach]))
        return found.group(0) if found else ""
    if GENERIC_CLAUSE.search(window):
        return ""
    if WARRANTY_END in window:
        window = window[:window.index(WARRANTY_END)]
    elif "。" in window:
        window = window[:window.index("。") + 1]
    return TEMPLATE_GAPS.sub("", window).strip("，。；,; ")


def contract_term_fact(index: TextIndex, match: re.Match, spec: tuple) -> dict | None:
    label, _, reach, shape, from_label = spec
    value = contract_value(index, match, reach, shape, from_label)
    if not value or "专用合同条款" in value:
        return None
    if shape is not None:
        terms = [value] if label == "合同形式" else [label, value]  # "缺陷责任期：2年"的“2年”太短，只留标签
        return candidate(CONTRACT_CATEGORY, f"{label}：{value}", index.source(index.offsets[match.start()]),
                         [term for term in terms if usable_term(term)])
    stripped = any(is_price_clause(part) for part in SPLIT_CLAUSES.split(value))
    kept = drop_price_clauses(value) if stripped else value
    note = "（按合同价款计的比例、金额已剥离，施组不写，守 B13）" if stripped else ""
    terms = ["逾期竣工违约金"] if label == "工期延误" and "逾期竣工违约金" in kept else [label]
    return candidate(CONTRACT_CATEGORY, f"{label}：{kept}{note}", index.source(index.offsets[match.start()]), terms)


def contract_term_facts(groups: list[tuple[str, list[TextIndex]]]) -> list[dict]:
    """招标文件（不含补疑）里的合同形式、缺陷责任期、质量保修期、工期延误，每项取第一处填了值的。"""
    indexes = [index for basis, items in groups if basis == "招标文件" for index in items if not ADDENDA_FILE.search(index.name)]
    facts = []
    for spec in CONTRACT_SPECS:
        for index, match in find_all(indexes, spec[1], limit=CONTRACT_HITS):
            fact = contract_term_fact(index, match, spec)
            if fact is not None:
                facts.append(fact)
                break
    return facts
