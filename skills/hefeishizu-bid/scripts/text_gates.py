"""Text-level gates of hefeishizu-bid on one item draft: B5 (text), B7, B8, B13, W2, W3, W4, W7, W10, W11, W12, W13.

INPUT: one Markdown draft under output/实施方案/ and the other items' drafts (W4, W12); the rule card, fact
       card and resource card (B7 compares names against them; W10 reads its site limits through site_limits;
       W12 reads card IDs across them; W13 checks cited fact verbatim_terms and exact tender term drift);
       analysis/schedule-plan.json (W12 task IDs); templates/deprecated-standards.json (W11 deprecated
       standard mappings); analysis/identity-terms.json, the identity list the user
       provides per project (B5, 决策 4a-3A: required on T-暗标, optional on non-blind tracks);
       build_response_docx.detect_markdown_leaks (B8: the renderer
       decides what leaks; imported at module level, since python-docx is already needed from stage 0).
OUTPUT: hit lists [{gate, match, message, fixed?}] per gate; text helpers (visible_lines, body_lines,
        number_tokens, fact_used) shared with consistency_gates; load_identity_terms(); w11_hits(); w12_hits();
        w13_hits(); cross_item_repeats() and w4_whole_hits() (长篇第 4 步: the share of long paragraphs near-repeated
        in another chapter across the whole draft, the per-item W4 criterion found with a prefix filter). Table
        captions and editable cell text remain visible to the content gates; layout markers do not.
POS: pattern layer of the step-4 gates (design v1 §9 第 4a 步). Every pattern is a heuristic 【推断】: a hit
     points at text for the user to judge, nothing is scored. B8 cannot be dismissed, so it only matches
     what never belongs in a finished 施组 (tender chapter or clause numbers, mechanical clause-anchoring tags,
     writing-process words, Markdown the renderer doesn't digest); the item's own level-1 heading, when it is
     exactly the outline's “第N章 评审内容原文”, is scanned without its chapter number (第 3 步, 用户定 A); text that can be legitimate goes to a
     dismissable B (B5, B7) or a W (决策 4a-1A). B13 flags price words and money amounts, tables included; an
     amount unrelated to the bid price is dismissed with the user's reason. Personnel files are never read
     (决策 3b-1A): B5 finds names only by the 岗位＋姓名 shape. W10 (第 6b 步) flags a sentence that plans a
     facility or operation the confirmed site limits forbid without saying how it is solved. W11 checks cited
     standard codes against 2024-2026 deprecated versions. W12 flags leaked inline bracket footnote refs ([1]),
     internal card/resource/rule IDs (P/E/L/S outside table col 0; F/M/PR/... anywhere; engineering grades
     such as M10砂浆, M15实心砖, M10砌体 and P8抗渗 are exempt), bare relative day
     codes (D1, D1–D35), schedule task IDs (T01) outside schedule chapters, and cross-chapter
     forward-referenced point/zone codes (Q1–Q9, N1–N9, S1–S9). W13 checks exact literal presence of
     verbatim_terms, catches synonym/abbreviation drift on exact statutory terms (e.g. 等保三级 → 等级保护),
     and flags foreign-kanji / consecutive duplicate word typos. Everything runs offline (R26).
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import json
import math
import re
from pathlib import Path

from build_response_docx import TABLE_CELL_BREAK, detect_markdown_leaks, markdown_table_rows
from site_limits import fact_refs, forbidden_objects, unresolved

IDENTITY_FILE = "analysis/identity-terms.json"
IDENTITY_SCHEMA = "hfsz-identity-terms/1"
IDENTITY_KINDS = ("公司全称", "简称", "商标", "网址")
DEPRECATED_STANDARDS_FILE = Path(__file__).resolve().parents[1] / "templates" / "deprecated-standards.json"

# 与 build_response_docx 的 MARKER_PATTERN、HEADING_PATTERN、IMAGE_PATTERN 一致：渲染器怎么认，这里就怎么认。
# 带组图题的组图（gallery-start: 图 N-k …）和整节带框的标签行（frame-row: 标签）也是版式标记，2026-12-16 回归发现漏认
LAYOUT_MARKER = re.compile(
    r"^<!--\s*(?:[a-z-]+|toc-[1-5]|table-widths:\s*[\d.,\s]+|table-caption:\s*.+?|"
    r"table-style:\s*text(?:-color)?|gallery-start:\s*.+?|frame-row:\s*.+?)\s*-->$"
)
TABLE_CAPTION = re.compile(r"^<!--\s*table-caption:\s*(.+?)\s*-->$")
HEADING = re.compile(r"^#{1,6}\s+")
IMAGE = re.compile(r"^!\[([^\]]*)\]\((.+)\)$")
BULLET = re.compile(r"^[-*+]\s+")
TABLE_RULE = re.compile(r"^[|:\-\s]+$")

# 数字＋单位。单位按长度排在前面，mm 不会被拆成 m；前面紧挨字母或数字的不算（QTZ80、C30、HRB400 是型号）
UNITS = ("日历天", "平方米", "立方米", "千米", "公里", "毫米", "厘米", "小时", "分钟", "千克", "公斤",
         "MPa", "kPa", "kN", "kg", "km", "mm", "cm", "min", "m³", "m²", "m3", "m2", "㎡", "dB", "°C",
         "℃", "%", "％", "‰", "米", "吨", "m", "t", "h", "天", "日", "周", "月", "年", "层", "个", "处",
         "组", "道", "台", "套", "辆", "部", "人", "名", "次", "遍", "根", "块", "榀", "班", "级", "倍",
         "项", "批", "段", "座")
NUMBER_UNIT = re.compile(r"(?<![\d.A-Za-z])(\d+(?:\.\d+)?)\s*(" + "|".join(map(re.escape, UNITS)) + r")(?![A-Za-z²³])")
SAME_UNIT = {"m2": "平方米", "m²": "平方米", "㎡": "平方米", "m3": "立方米", "m³": "立方米", "t": "吨",
             "％": "%", "kg": "千克", "公斤": "千克", "km": "千米", "公里": "千米", "°C": "℃", "m": "米"}
DATE_UNITS = {"年", "月", "日"}  # 日期不算可考核的量化指标（W2）

# B5：岗位后面紧跟姓名【推断】。只认常见单姓，姓名后须是标点或"负责""担任"之类，减少把普通词当人名
ROLES = ("项目经理", "项目负责人", "技术负责人", "项目总工", "总工程师", "施工员", "质量员", "安全员", "材料员",
         "资料员", "机械员", "劳务员", "标准员", "预算员", "造价员", "测量员", "试验员", "施工队长", "班组长")
SURNAMES = ("王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘蒋蔡余杜叶程苏魏吕丁"
            "任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵钱覃武戴莫孔汤")
PERSON = re.compile(r"(?:" + "|".join(ROLES) + r")(?:由|为|是|[：:])?\s*([" + SURNAMES + r"][一-龥]{1,2})"
                    r"(?=[，,。、；;：:\s（(）)]|担任|负责|全面|主持|同志|先生|女士|$)")
LONG_DIGITS = re.compile(r"(?<!\d)\d{8,}(?!\d)")  # 证书编号、电话、身份证号
LANDLINE = re.compile(r"(?<!\d)0\d{2,3}-\d{7,8}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+", re.ASCII)  # \w 默认含汉字，会把"邮箱abc@…"的汉字一起吞进去

# B7：地名只认省、市、县、镇、乡（"区"在施组里多是办公区、生活区）；前两个字加尾字，再排除常见泛称
PLACE = re.compile(r"([一-龥]{2})([省市县镇乡])(?![政场区级民容内外面])")
GENERIC_PLACES = {"全市", "本市", "该市", "城市", "超市", "各市", "外市", "省市", "市县", "全省", "本省", "该省",
                  "外省", "各省", "全县", "本县", "该县", "各县", "城镇", "乡镇", "村镇", "集镇", "小镇", "全镇",
                  "本镇", "该镇", "城乡", "本乡", "各乡",
                  # 以乡、市、镇结尾的常用词，不是地名：“工资结清返乡”曾报成地名“清返乡”（v1.1 第 6 步回归）
                  "返乡", "回乡", "下乡", "还乡", "家乡", "老乡", "故乡", "同乡", "外乡", "异乡", "他乡", "离乡",
                  "集市", "门市", "上市", "坐镇", "重镇"}
FUNCTION_CHARS = set("的在于和与及至到从向对为是将把被由按往级所")
NAME_RUN = re.compile(r"[一-龥A-Za-z0-9（）()·]+")
PROJECT_END = re.compile(r"项目|工程")
COMPANY = re.compile(r"[一-龥（）()]{4,30}?(?:有限责任公司|股份有限公司|有限公司|集团)")

# B8：采购文件的章节号、条款号（R17）。紧跟在规范编号后面的"第 x.x.x 条"是依据，不算
NORM_CODE = re.compile(r"(?:GB|JGJ|JG|CJJ|DBJ|DB|JTG|CECS|SL|DL|HG|T/[A-Z]+)\s*/?\s*T?\s*\d{2,5}")
CLAUSE_PATTERNS = (
    re.compile(r"第\s*[一二三四五六七八九十百零〇\d]+\s*章"),
    re.compile(r"(?:须知|前附表|评标办法|招标文件|采购文件|招标公告|合同条款)[^。；;，,\n]{0,8}?第\s*"
               r"[\d一二三四五六七八九十]+(?:\.\d+)*\s*[章节条款项]"),
    re.compile(r"(?:投标人须知|须知前附表|评标办法)(?:前附表)?\s*\d+(?:\.\d+)+"),
    re.compile(r"第\s*\d+(?:\.\d+)+\s*[项款]"),
)
# 写作过程用语、机械条款前置标签和面向评审的话（R17、R18），以及不该进成品的来源标签
PROCESS_WORDS = ("本节将", "本章将", "本项将", "本文将", "本方案将", "下文将", "以下将", "下面将", "下面介绍",
                 "根据招标文件要求", "按照招标文件要求", "按招标文件要求", "依据招标文件要求", "根据评审内容",
                 "评分标准", "评审要点", "评审内容要求", "得分点", "评委", "评审专家", "评标专家",
                 "条款锚定", "条款前置", "评分点响应", "响应条款", "响应评分", "对应评分",
                 "【响应", "【锚定", "【得分",
                 "【推断】", "【一手】", "【二手】", "此处省略")
# 只认真实标签名：施组里"强度<C35，温度>5℃"这样的比较符不能被当成标签（B8 不能放行）
HTML_TAG = re.compile(r"</?(?:br|p|div|span|sup|sub|b|i|u|font|table|tr|td|th|img|a|strong|em|center)\b[^<>]*>",
                      re.IGNORECASE)

# B13：形式评审"未出现投标报价"（真实招标文件原文：商务及技术文件中未出现有关投标报价的内容）【推断】。
# 报价用语按长的先配；金额要数字或大写数字紧跟"元"，"3单元""元件"不算
PRICE_TERMS = ("最高投标限价", "招标控制价", "投标总报价", "投标报价", "投标总价", "总报价", "报价", "投标价", "中标价",
               "合同价", "综合单价", "下浮率", "让利", "费率")
PRICE_TERM = re.compile("|".join(map(re.escape, PRICE_TERMS)))
MONEY = re.compile(r"(?<![\d.])\d+(?:[,，]\d{3})*(?:\.\d+)?\s*[万亿]?元(?![件素旦])|[¥￥]\s*\d[\d,，.]*"
                   r"|[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]{2,}[元圆]|人民币\s*\d[\d,，.]*")

# W3：套话【推断】，每千字 3 处以上报警
STOCK_PHRASES = ("确保万无一失", "高标准、严要求", "高标准严要求", "高度重视", "全力以赴", "精心组织", "精心施工",
                 "严格把关", "切实加强", "科学管理", "优质高效", "狠抓落实", "常抓不懈", "万无一失", "认真贯彻",
                 "积极配合", "密切配合", "全面落实", "层层落实", "扎实推进", "务求实效", "精益求精", "一丝不苟",
                 "尽职尽责", "齐抓共管", "统筹兼顾", "行之有效", "切实可行", "有条不紊", "井然有序", "强有力",
                 "全方位", "多层次")
STOCK = re.compile("|".join(map(re.escape, STOCK_PHRASES)))
STOCK_PER_THOUSAND = 3
# W4：规范条文的写法【推断】；一段里引 3 个以上条文号，多半是逐条转述
NORM_PHRASES = ("应符合下列规定", "应符合以下规定", "应符合下列要求", "应符合下列条件", "应按下列规定",
                "本规范", "本标准", "本规程", "条文说明")
NORM_CLAUSE = re.compile(r"第\s*\d+(?:\.\d+){1,3}\s*条")
REPEAT_CHARS = 40
NEAR_REPEAT_MIN_CHARS = 60
NEAR_REPEAT_NGRAM = 3
NEAR_REPEAT_JACCARD = 0.55
# 长篇整份自我重复（长篇第 4 步，用户定扩展 W4）【推断】：跨章换词近似或相同的长段占全部长段一成以上、且不少于 5 段
WHOLE_REPEAT_SHARE = 0.10
WHOLE_REPEAT_MIN = 5
PUNCT_STRIP = re.compile(r"[^\u4e00-\u9fffA-Za-z0-9]")
# W7：从标题里去掉这些泛词，剩下的两字片段才算"本项的关键词"
TITLE_STOPWORDS = ("技术组织措施", "组织措施", "拟投入的", "拟投入", "主要", "确保", "措施", "计划", "安排", "施工",
                   "工程", "管理", "体系", "的", "与", "和", "及")
OVERVIEW_KEYWORDS = ("建筑面积", "建设地点", "位于", "结构", "工期", "标段", "改造", "新建", "施工范围", "工程范围")


def hit(gate: str, match: str, message: str, fixed: bool = False) -> dict:
    """fixed：不能说明理由放行的命中（门禁本身的前提缺失），只能改。"""
    return {"gate": gate, "match": match, "message": message, **({"fixed": True} if fixed else {})}


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def visible_lines(text: str) -> list[str]:
    """成品里看得见的文字：去掉版式标记，标题去掉 #，图片只留图题，表格去掉竖线和分隔行。"""
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        caption = TABLE_CAPTION.fullmatch(line)
        if caption:
            lines.append(caption.group(1))
            continue
        if not line or LAYOUT_MARKER.match(line) or (line.startswith("|") and TABLE_RULE.match(line)):
            continue
        image = IMAGE.match(line)
        if image:
            line = image.group(1)
        elif line.startswith("|"):
            line = TABLE_CELL_BREAK.sub(" ", " ".join(cell.strip() for cell in line.strip("|").split("|")))
        else:
            line = BULLET.sub("", HEADING.sub("", line))
        if line.strip():
            lines.append(line.strip())
    return lines


def body_lines(text: str) -> list[str]:
    """渲染器当正文段落的行（同 build_response_docx）：不含标题、表格、图片和版式标记，列表标记剥掉。"""
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if line and not (LAYOUT_MARKER.match(line) or HEADING.match(line) or line.startswith("|")
                         or IMAGE.match(line)):
            lines.append(BULLET.sub("", line))
    return lines


def plain_number(number: str) -> str:
    return number.rstrip("0").rstrip(".") if "." in number else number


def number_tokens(text: str) -> list[tuple[str, str]]:
    """(数字, 统一后的单位)：4800㎡ 与 4800平方米 算同一个。"""
    return [(plain_number(m.group(1)), SAME_UNIT.get(m.group(2), m.group(2))) for m in NUMBER_UNIT.finditer(text)]


def fact_probes(fact: dict) -> tuple[set[tuple[str, str]], list[str]]:
    """一条事实在正文里的"指纹"：它的数字＋单位、工程量；没有数字时取冒号后的短语。"""
    text = str(fact.get("text") or "")
    numbers = set(number_tokens(text))
    quantity = fact.get("quantity") or {}
    if isinstance(quantity.get("amount"), (int, float)) and quantity.get("unit"):
        numbers |= set(number_tokens(f"{quantity['amount']}{quantity['unit']}"))
    if numbers:
        return numbers, []
    tail = text.split("：", 1)[-1].split(":", 1)[-1]
    return set(), [part for part in re.split(r"[，,。；;、（）()\s]+", tail) if 4 <= len(part) <= 16]


def fact_used(fact: dict, text: str) -> bool:
    numbers, phrases = fact_probes(fact)
    return bool(numbers & set(number_tokens(text))) or any(phrase in compact(text) for phrase in phrases)


def load_identity_terms(project_dir: Path) -> list[dict] | None:
    """用户提供的身份词清单；没有文件返回 None。格式不对报错，不悄悄当成空清单。"""
    path = project_dir / IDENTITY_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{IDENTITY_FILE} 读不出来: {exc}") from exc
    terms = data.get("terms") if isinstance(data, dict) else None
    if not isinstance(terms, list) or data.get("schema") != IDENTITY_SCHEMA:
        raise ValueError(f"{IDENTITY_FILE} 须是 schema {IDENTITY_SCHEMA}，terms 为列表")
    for entry in terms:
        if not isinstance(entry, dict) or len(str(entry.get("term") or "").strip()) < 2 \
                or entry.get("kind") not in IDENTITY_KINDS:
            raise ValueError(f"{IDENTITY_FILE} 每条须写 term（至少 2 个字）和 kind（{'、'.join(IDENTITY_KINDS)}）")
    if not any(entry["kind"] == "公司全称" for entry in terms):
        raise ValueError(f"{IDENTITY_FILE} 至少要有一条公司全称")
    return terms


def identity_term_hits(text: str, terms: list[dict] | None, list_error: str,
                       *, require_terms: bool = True) -> list[dict]:
    if list_error:
        return [hit("B5", "identity-terms-invalid", f"身份词清单有问题：{list_error}", fixed=True)]
    if terms is None:
        if not require_terms:
            return []
        return [hit("B5", "identity-terms-missing", f"没有身份词清单 {IDENTITY_FILE}：暗标轨道须核对公司全称、简称、商标、网址。"
                    "请用户提供，复制 templates/identity-terms.json 填写（决策 4a-3A）", fixed=True)]
    flat = compact(text).lower()
    return [hit("B5", entry["term"], f"出现身份词“{entry['term']}”（{entry['kind']}）")
            for entry in terms if compact(entry["term"]).lower() in flat]


def identity_pattern_hits(text: str) -> list[dict]:
    hits = [hit("B5", m.group(1), f"疑似人名“{m.group(1)}”（岗位后面跟着姓名）：只写岗位和持证类别")
            for m in PERSON.finditer(text)]
    for m in LONG_DIGITS.finditer(text):
        digits = m.group()
        label = "手机号" if re.fullmatch(r"1[3-9]\d{9}", digits) else \
            "身份证号" if len(digits) == 18 else "长串数字（证书编号、电话之类）"
        hits.append(hit("B5", digits, f"疑似{label}“{digits}”"))
    hits += [hit("B5", m.group(), f"疑似电话“{m.group()}”") for m in LANDLINE.finditer(text)]
    hits += [hit("B5", m.group(), f"疑似邮箱“{m.group()}”") for m in EMAIL.finditer(text)]
    return hits


def b5_hits(text: str, terms: list[dict] | None, list_error: str = "",
            *, require_terms: bool = True) -> list[dict]:
    """身份泄露（正文部分；文档属性和页眉图片随第 4b 步）。暗标须提供身份词清单并阻断，其他轨道清单可选且命中为提示（D3）。"""
    visible = "\n".join(visible_lines(text))
    return identity_term_hits(visible, terms, list_error, require_terms=require_terms) + identity_pattern_hits(visible)


def known_text(rule_card: dict, fact_card: dict | None) -> str:
    """B7 的"本项目"范围：规则卡全部内容和事实卡的原文、出处。"""
    facts = [f"{fact.get('text') or ''}{fact.get('source') or ''}" for fact in (fact_card or {}).get("facts") or []
             if isinstance(fact, dict)]
    return compact(json.dumps(rule_card, ensure_ascii=False) + "".join(facts))


def place_names(line: str, known: str = "") -> list[str]:
    names = []
    for match in PLACE.finditer(line):
        name = match.group()
        if name[1:] in GENERIC_PLACES or name[0] in FUNCTION_CHARS or name[1] in FUNCTION_CHARS:
            continue
        # 一个字的地名（“甲镇村”的“甲”）前面的动词会被正则带进来，“转入甲镇村”报成“入甲镇”（长篇第 5 步本机回归）：
        # 去掉头一个字、连上后一个字正好是卡片里的名称，就是本项目的地名
        if known and line[match.start() + 1:match.end() + 1] in known and match.end() < len(line):
            continue
        names.append(name)
    return names


def project_names(line: str, known: str) -> list[str]:
    """带已知地名的"……项目/工程"：从地名起到结尾不在卡片里，就是同一地方的别的项目（地名不认识的由地名报）。"""
    names = []
    for run in NAME_RUN.finditer(line):
        for end in PROJECT_END.finditer(run.group()):
            head = run.group()[:end.end()]
            places = [m for m in PLACE.finditer(head) if m.group() in known]
            if places and head[places[0].start():] not in known:
                names.append(head[places[0].start():])
    return names


def known_suffix(name: str, known: str, shortest: int = 6) -> bool:
    """名称前面常带着"由""与"之类的字：从后往前截，有一段 6 字以上在卡片里就算本项目的。"""
    return any(name[start:] in known for start in range(max(len(name) - shortest + 1, 1)))


def company_names(line: str, own: set[str]) -> list[str]:
    """先抹掉本公司的身份词（归 B5 报），剩下的"……有限公司/集团"才查。"""
    rest = compact(line)
    for term in sorted(own, key=len, reverse=True):
        rest = rest.replace(term, "＃")
    return [m.group() for m in COMPANY.finditer(rest)]


def b7_hits(text: str, rule_card: dict, fact_card: dict | None, terms: list[dict] | None) -> list[dict]:
    """残留：卡片里没有的地名、项目名、单位名（Q10）。本公司名称归 B5，不在这里重复报。"""
    known = known_text(rule_card, fact_card)
    own = {compact(entry["term"]) for entry in terms or []}
    hits = []
    for line in visible_lines(text):
        hits += [hit("B7", name, f"疑似非本项目的地名“{name}”：事实卡、规则卡里都没有")
                 for name in place_names(line, known) if name not in known]
        hits += [hit("B7", name, f"疑似别的项目“{name}”：事实卡、规则卡里没有这个名称")
                 for name in project_names(line, known)]
        hits += [hit("B7", name, f"疑似别的单位“{name}”：事实卡、规则卡里没有")
                 for name in company_names(line, own) if not known_suffix(name, known)]
    return hits


def near_norm_code(line: str, start: int) -> bool:
    return bool(NORM_CODE.search(line[max(0, start - 25):start]))


def clause_numbers(line: str) -> list[str]:
    """几条规则可能落在同一段文字上（"须知第3.7.5项"），同一处只报一次。"""
    spans: list[tuple[int, int]] = []
    for pattern in CLAUSE_PATTERNS:
        for m in pattern.finditer(line):
            if not near_norm_code(line, m.start()) and all(m.end() <= start or m.start() >= end for start, end in spans):
                spans.append(m.span())
    return [line[start:end] for start, end in sorted(spans)]


def b8_leak_hits(text: str) -> list[dict]:
    """只查渲染器当正文段落的行（同 build_response_docx 的调用处）：图片、表格、标题、版式标记不进来。"""
    hits = []
    for line in body_lines(text):
        hits += [hit("B8", f"{leak}|{line[:30]}", f"Markdown 痕迹（{leak}）：“{line[:30]}”")
                 for leak in detect_markdown_leaks(line)]
        if line.startswith("<!--") or "-->" in line:
            hits.append(hit("B8", line[:30], f"版式标记以外的 HTML 注释会印进成品：“{line[:30]}”"))
        elif HTML_TAG.search(line):
            hits.append(hit("B8", HTML_TAG.search(line).group(), f"HTML 标签“{HTML_TAG.search(line).group()}”"))
    return hits


def without_own_chapter_number(text: str, own_heading: tuple[str, str] | None) -> str:
    """本施组自己的章号不是采购文件的章节号（R17）。只有一级标题与大纲给出的“第N章 评审内容原文”一字不差时，
    这一行换成不带章号的评审内容原文再扫，标题里别的字照查；正文、表格和下级标题里的“第X章”照旧阻断。"""
    if not own_heading:
        return text
    heading, title = own_heading
    return "\n".join(f"# {title}" if line.strip() == f"# {heading}" else line for line in text.splitlines())


def b8_hits(text: str, own_heading: tuple[str, str] | None = None) -> list[dict]:
    """采购文件章节号和条款号（R17）、写作过程用语（R18）、Markdown 泄漏（R19）。不能放行，误报就改规则。
    own_heading 是本项的（一级标题，评审内容原文），由调用方按大纲给出（item_heading）。"""
    hits = []
    for line in visible_lines(without_own_chapter_number(text, own_heading)):
        hits += [hit("B8", found, f"正文写了采购文件的章节号或条款号“{found}”（R17）") for found in clause_numbers(line)]
        hits += [hit("B8", word, f"写作过程用语或来源标签“{word}”（R18）") for word in PROCESS_WORDS if word in line]
    return hits + b8_leak_hits(text)


def b13_hits(text: str) -> list[dict]:
    """施组出现报价用语或金额（Q0）。表格也查：单价、费用最容易随物资表带进来。所有轨道都阻断；招标文件给的
    投资额、应急资金额度这类与报价无关的，用户复核后说明理由放行。"""
    hits = []
    for line in visible_lines(text):
        hits += [hit("B13", compact(found), f"施组里出现报价用语或金额“{found}”：形式评审要求商务及技术文件不出现"
                     "有关投标报价的内容，删去或改写（Q0）") for found in PRICE_TERM.findall(line) + MONEY.findall(line)]
    return hits


W2_DENSITY_MIN_CHARS = 1200
W2_MIN_PER_THOUSAND = 4


def w2_hits(text: str) -> list[dict]:
    """提示正文与表格数据行缺少量化值，或长章节量化指标密度偏薄。参数是否适用或可追溯由人工判断。"""
    body_text_lines = body_lines(text)
    indicator_count = sum(1 for line in body_text_lines for _, unit in number_tokens(line) if unit not in DATE_UNITS)

    # 用出稿器的表格解析，避免标题、表头或图题里的数字掩盖正文缺项。
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        table = markdown_table_rows(lines, index)
        if table is None:
            index += 1
            continue
        rows, index = table
        indicator_count += sum(1 for row in rows[1:] for _, unit in number_tokens(" ".join(row))
                               if unit not in DATE_UNITS)

    if indicator_count == 0:
        return [hit("W2", "no-indicator", "正文和表格数据行未识别到“数字＋单位”：核对措施的控制值及其依据（R14）")]

    body_len = len(compact("".join(body_text_lines)))
    if body_len >= W2_DENSITY_MIN_CHARS and indicator_count * 1000 < W2_MIN_PER_THOUSAND * body_len:
        density = indicator_count * 1000 / body_len
        return [hit("W2", "low-density",
                    f"量化指标密度偏低（正文与表格数据行合计 {indicator_count} 处，约每千字 {density:.1f} 处，"
                    f"低于建议底线 {W2_MIN_PER_THOUSAND} 处/千字）：补齐构件尺寸、单日产能、检验频次、允许偏差与放行判据（R14、Q3）")]
    return []


def w3_hits(text: str) -> list[dict]:
    body = compact("".join(body_lines(text)))
    found = STOCK.findall(body)
    if len(found) < 2 or len(found) * 1000 < STOCK_PER_THOUSAND * max(len(body), 1):
        return []
    top = "、".join(dict.fromkeys(found))
    return [hit("W3", "stock-density", f"套话 {len(found)} 处，约每千字 {len(found) * 1000 // max(len(body), 1)} 处"
                f"（{top}）：换成本项目的做法和数字（Q6）")]


def sentence_list(text: str) -> list[str]:
    return [part for part in re.split(r"[。！？；!?;]", compact("".join(body_lines(text))))
            if len(part) >= REPEAT_CHARS]


def sentences(text: str) -> set[str]:
    return set(sentence_list(text))


def _norm_paragraph(line: str) -> str:
    return PUNCT_STRIP.sub("", compact(line))


def _ngrams(text: str, n: int = NEAR_REPEAT_NGRAM) -> set[str]:
    return {text[index:index + n] for index in range(len(text) - n + 1)}


def _near_duplicate_hits(text: str, others: dict[int, str]) -> list[dict]:
    """检测换词近似复读的长正文段（只比对 >= 60 字的非完全相同段落，避免与整句重复双报）。"""
    own = [(line.strip(), _norm_paragraph(line)) for line in body_lines(text)]
    own = [(raw, norm) for raw, norm in own if len(norm) >= NEAR_REPEAT_MIN_CHARS]
    own_grams = [(raw, norm, _ngrams(norm)) for raw, norm in own]
    hits: list[dict] = []
    seen_pairs: set[str] = set()
    for i, (raw_a, norm_a, grams_a) in enumerate(own_grams):
        for raw_b, norm_b, grams_b in own_grams[i + 1:]:
            if norm_a == norm_b:
                continue
            union = len(grams_a | grams_b)
            if union and len(grams_a & grams_b) / union >= NEAR_REPEAT_JACCARD:
                key = f"self|{min(norm_a, norm_b)[:24]}|{max(norm_a, norm_b)[:24]}"
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    hits.append(hit("W4", f"near-repeat|{key}",
                                    f"本项内存在换词近似复读的长段：“{raw_a[:22]}…”与“{raw_b[:22]}…”："
                                    "合并通用描述、差异化写各自工序重点，限页时优先删重（Q6、Q10）"))
    for other_no, other_text in sorted(others.items()):
        other_norm = [(line.strip(), _norm_paragraph(line)) for line in body_lines(other_text)]
        other_grams = [(raw, norm, _ngrams(norm)) for raw, norm in other_norm if len(norm) >= NEAR_REPEAT_MIN_CHARS]
        for raw_a, norm_a, grams_a in own_grams:
            for raw_b, norm_b, grams_b in other_grams:
                if norm_a == norm_b:
                    continue
                union = len(grams_a | grams_b)
                if union and len(grams_a & grams_b) / union >= NEAR_REPEAT_JACCARD:
                    key = f"item{other_no}|{norm_a[:24]}"
                    if key not in seen_pairs:
                        seen_pairs.add(key)
                        hits.append(hit("W4", f"near-repeat|{key}",
                                        f"与第 {other_no} 项长段高度近似（换词重复）：“{raw_a[:22]}…”与第 {other_no} 项“{raw_b[:22]}…”："
                                        "通用要求写清一次即可，其余章节直接引用（Q6、Q10）"))
    return hits


def _long_paragraphs(texts: dict[int, str]) -> list[tuple[int, set[str]]]:
    """各项 60 字以上的正文段（项号、三字片段），与逐项 W4 的近似长段同一口径。"""
    rows = []
    for no, text in sorted(texts.items()):
        for line in body_lines(text):
            norm = _norm_paragraph(line)
            if len(norm) >= NEAR_REPEAT_MIN_CHARS:
                rows.append((no, _ngrams(norm)))
    return rows


def cross_item_repeats(texts: dict[int, str]) -> tuple[int, set[int], Counter]:
    """跨项换词近似或相同的长段：判据和逐项 W4 一样（三字片段 Jaccard ≥ 0.55，相同的段也算）。整份两两比太慢，
    用前缀过滤只比可能相近的段：片段按全份出现次数从少到多排，两段达到阈值，各自前 |x| - ⌈t|x|⌉ + 1 个片段里
    必有一个相同，所以判据不变、不漏。返回长段总数、有近似段的长段序号、各对项之间的近似段数。"""
    rows = _long_paragraphs(texts)
    frequency = Counter(gram for _, grams in rows for gram in grams)
    index: dict[str, list[int]] = {}
    repeated: set[int] = set()
    pairs: Counter = Counter()
    for position, (no, grams) in enumerate(rows):
        ordered = sorted(grams, key=lambda gram: (frequency[gram], gram))
        prefix = ordered[:len(ordered) - math.ceil(NEAR_REPEAT_JACCARD * len(ordered)) + 1]
        for other in sorted({earlier for gram in prefix for earlier in index.get(gram, [])}):
            other_no, other_grams = rows[other]
            if other_no != no and len(grams & other_grams) >= NEAR_REPEAT_JACCARD * len(grams | other_grams):
                repeated.update((position, other))
                pairs[(other_no, no)] += 1
        for gram in prefix:
            index.setdefault(gram, []).append(position)
    return len(rows), repeated, pairs


def w4_whole_hits(texts: dict[int, str]) -> list[dict]:
    """长篇整份的自我重复（长篇第 4 步，用户定扩展 W4、不加新编号）：逐项 W4 一对一对地报，长篇几百段时看不出
    整份有多少是复读，这里报跨章近似长段的比例和重复最多的几对项。只提示【推断】。"""
    total, repeated, pairs = cross_item_repeats(texts)
    if len(repeated) < WHOLE_REPEAT_MIN or len(repeated) < WHOLE_REPEAT_SHARE * total:
        return []
    top = "、".join(f"第 {a} 与第 {b} 项 {count} 对" for (a, b), count in
                    sorted(pairs.items(), key=lambda pair: (-pair[1], pair[0]))[:3])
    return [hit("W4", "whole-repeat",
                f"整份 {total} 个长段里有 {len(repeated)} 段（{len(repeated) / total:.0%}）与别的章换词近似或相同，"
                f"重复最多的是{top}：通用要求写清一次，别的章写本章部位的做法和数字，不靠复读凑页（Q6、Q10【推断】）")]


def w4_hits(text: str, others: dict[int, str]) -> list[dict]:
    """疑似抄录与跨节复制：规范条文写法、一段多个条文号、本项内重复长句、与别的项整句相同及换词近似长段。只在本机比对（R26）。"""
    hits = []
    for line in body_lines(text):
        hits += [hit("W4", phrase, f"规范条文写法“{phrase}”：规范只引编号，不抄条文（Q7）")
                 for phrase in NORM_PHRASES if phrase in line]
        cited = NORM_CLAUSE.findall(line)
        if len(cited) >= 3:
            hits.append(hit("W4", line[:30], f"一段里引了 {len(cited)} 个条文号，疑似逐条转述规范：“{line[:30]}”"))
    own_list = sentence_list(text)
    for sentence, count in sorted(Counter(own_list).items()):
        if count >= 2:
            hits.append(hit("W4", f"self-repeat|{sentence}",
                            f"本项内重复出现同一整句 {count} 次（{len(sentence)} 字）：“{sentence[:24]}…”："
                            "通用措施集中写一次即可，避免跨小节机械复读（Q6、Q10）"))
    own = set(own_list)
    for other_no, other_text in sorted(others.items()):
        for sentence in sorted(own & sentences(other_text)):
            hits.append(hit("W4", sentence, f"与第 {other_no} 项有一整句相同（{len(sentence)} 字）：“{sentence[:24]}…”"))
    hits += _near_duplicate_hits(text, others)
    return hits


def title_keys(title: str) -> set[str]:
    rest = title
    for word in TITLE_STOPWORDS:
        rest = rest.replace(word, " ")
    parts = [part for part in re.split(r"[\s、，,（）()]+", rest) if len(part) >= 2] or [title]
    return {part[index:index + 2] for part in parts for index in range(len(part) - 1)}


def w7_hits(text: str, title: str, cited_facts: list[dict]) -> list[dict]:
    """第一段直接回答本项（Q2）：含标题里的关键词（工程概况允许实体事实开篇），并有数字或本项目事实【推断】。"""
    lines = body_lines(text)
    first = lines[0] if lines else ""
    has_key = any(key in first for key in title_keys(title)) or (
        "概况" in title and any(word in first for word in OVERVIEW_KEYWORDS)
    )
    has_fact = bool(re.search(r"\d", first)) or any(fact_used(fact, first) for fact in cited_facts)
    if has_key and has_fact:
        return []
    missing = "、".join(label for label, ok in (("本项的关键词", has_key), ("数字或本项目事实", has_fact)) if not ok)
    return [hit("W7", "first-paragraph", f"第一段缺{missing}：开头直接回答本项怎么做、达到什么指标（Q2）")]


@lru_cache(maxsize=2)
def _deprecated_standard_rules() -> list[tuple[re.Pattern[str], dict]]:
    data = json.loads(DEPRECATED_STANDARDS_FILE.read_text(encoding="utf-8"))
    rules: list[tuple[re.Pattern[str], dict]] = []
    for entry in data.get("items") or []:
        code = str(entry["deprecated"]).strip()
        prefix, sep, tail = code.partition(" ")
        body, dash, year = tail.partition("-")
        # 严格区分强制号与推荐号（例如 GB 50720-2011 与现行 GB/T 50720-2011）
        pattern = re.compile(
            r"(?<![A-Za-z0-9/])" + re.escape(prefix) + r"\s*" + re.escape(body) + r"\s*[-—–]\s*" + re.escape(year)
            + r"(?!\d)"
        )
        rules.append((pattern, entry))
    return rules


def w11_hits(text: str) -> list[dict]:
    """W11：正文或表格引用了已废止或被替代的旧版施工规范编号（W11 只提示，可说明理由不改）。"""
    hits = []
    seen: set[str] = set()
    rules = _deprecated_standard_rules()
    for line in visible_lines(text):
        for pattern, entry in rules:
            code = entry["deprecated"]
            if code in seen:
                continue
            if pattern.search(line):
                seen.add(code)
                hits.append(hit(
                    "W11",
                    code,
                    f"引用了已废止或旧版规范“{code}”，应核对替换为现行版“{entry['replacement']}”"
                    f"（{entry['effective']}起实施；{entry['note']}）",
                ))
    return hits


def w10_hits(text: str, fact_card: dict) -> list[dict]:
    """W10：正文要设现场限制禁止的设施（事实卡里补疑、答疑写了不允许设办公区、严禁室外堆放……），这句却没写不设
    或场外怎么解决。每种设施一条提示，同一项里多句合并计数。只是叫法比对，可以说明理由不改（第 6b 步，决策 S5-A）。"""
    forbidden = forbidden_objects(list(fact_card.get("facts") or []))
    hits = []
    for line in visible_lines(text)[1:]:  # 第一行是本项标题
        for sentence in re.split(r"[。！？；!?;]", line):
            hits += [hit("W10", name, f"现场限制（{fact_refs([name], forbidden)}）不能设{name}，这句却照写，没说不设或场外"
                         f"怎么解决：“{sentence.strip()[:30]}”。改成现场不设、写明场外解决方式，或说明理由（Q3、R15）")
                     for name in unresolved(sentence, forbidden)]
    return hits


# W12：内部代号泄漏与前置悬空引用【推断】
BRACKET_REF = re.compile(r"(?<![!\[])\[(\d{1,2})\](?!\()")
CARD_BOUNDARY_L = r"(?<![A-Za-z0-9/\.])(?<![A-Za-z]-)"
CARD_BOUNDARY_R = r"(?![A-Za-z0-9/×x\*\.])(?!-\d)"
STATIC_RESOURCE_CARD_ID = re.compile(CARD_BOUNDARY_L + r"([PELS]0[1-9])" + CARD_BOUNDARY_R)
STATIC_NON_TABLE_CARD_ID = re.compile(
    CARD_BOUNDARY_L + r"(F0[1-9]|M0[1-9]|(?:PR|QU|KD|CB|OT|PF)0[1-9]|(?:PR|QU|KD|CB|OT|PF)[1-9]\d)" + CARD_BOUNDARY_R
)
BARE_DAY_CODE = re.compile(
    CARD_BOUNDARY_L + r"(D([1-9]\d{0,2})(?:[–—\-~～]D?([1-9]\d{0,2}))?)" + r"(?![A-Za-z0-9/×x\*\.])(?!-[A-Za-z0-9])"
)
DAY_ENG_AFTER = re.compile(
    r"^\s*(?:桩|钻孔|灌注|旋挖|管|排水|雨水|污水|给水|热力|顶管|涵|井|mm|毫米|cm|厘米|钢筋|类|级|区|栋|楼|"
    r"座|轴|段|口|点|型|孔|层|号|版|面|线|路|门|窗|灯|箱|柜|阀|泵|机|车|表|图|混凝土|砼|预应力)"
)
DAY_ENG_BEFORE = re.compile(r"(?:直径|管径|桩径|孔径|外径|内径|规格|型号|灌注桩|钻孔桩|排水管|雨水管|污水管|混凝土管|检查井|图号|轴线|编号为)\s*$")
DAY_LEGEND = re.compile(
    r"(?:图中|图例|横道图|网络图|进度图|时标).{0,16}D1"
    r"|D1.{0,12}(?:代表|表示|对应|标识|记为|即为|指代|即|为).{0,12}(?:开工|第1日|第一日|第1天|第一天|日序|施工日)"
)
DAY_SCHEDULE_CUE = re.compile(r"工期|日历天|节点|开工|竣工|阶段|进场|验收|施工|完成|启动|穿插|搭接|里程碑")
STATIC_SCHEDULE_TASK_ID = re.compile(CARD_BOUNDARY_L + r"(T0[1-9]|T[1-4]\d)" + CARD_BOUNDARY_R)
TASK_ENG_AFTER = re.compile(r"^\s*(?:灯|灯管|支架|荧光|LED|梁|柱|板|管|钢|瓦|吨|台|套|℃|°C|级|型|类|号)")
LOCAL_POINT_CODE = re.compile(CARD_BOUNDARY_L + r"([QNS][1-9])" + CARD_BOUNDARY_R)
POINT_ENG_AFTER = re.compile(r"^\s*(?:级|型|类|抗渗|混凝土|砼|钢|材|线|路|号|楼|栋|座|层)")
N2_CHEM_CONTEXT = re.compile(r"吹扫|氮气|充氮|保护气|试压")
ASCII_CARD_ID = re.compile(r"^[A-Z]{1,3}\d{2,3}$")


def _card_id_is_engineering_spec(code: str, line: str, start: int, end: int) -> bool:
    """排除 M16化学锚栓、M5砂浆、M10实心砖砌体、P8抗渗混凝土、S95矿粉、E0级 等正常工程规格。"""
    if re.fullmatch(r"[A-Z]+0\d", code):
        return False
    before = line[max(0, start - 6):start]
    after = line[end:end + 8]
    # 砖、砌块、砌体前的 M10/M15 是清单和详图里常见的砌体强度写法，不是规则卡的 M 编号
    if code.startswith("M") and (
        re.search(r"^\s*(?:螺栓|锚栓|化学锚栓|膨胀|螺母|丝杆|砂浆|砌筑|抹灰|水泥|级|实心|多孔|空心|砖|砌块|砌体)", after)
        or re.search(r"(?:抗压|砂浆|水泥|锚栓|螺栓)\s*$", before)
    ):
        return True
    if code.startswith("P") and (
        re.search(r"^\s*(?:抗渗|混凝土|砼|防水|级)", after)
        or re.search(r"(?:抗渗|混凝土|砼|防水)\s*$", before)
    ):
        return True
    if code.startswith("S") and re.search(r"^\s*(?:级|矿粉|矿渣)", after):
        return True
    if code.startswith("E") and re.search(r"^\s*(?:灯|螺口|级)", after):
        return True
    return False


def _split_w12_segments(text: str) -> tuple[list[str], list[str], list[str]]:
    """把 Markdown 稿拆成全可见行、非表格首列行（正文/标题/表题/表格非首列）、表格首列单元格。"""
    all_lines: list[str] = []
    non_col0_lines: list[str] = []
    col0_cells: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        caption = TABLE_CAPTION.fullmatch(line)
        if caption:
            cap = caption.group(1).strip()
            if cap:
                all_lines.append(cap)
                non_col0_lines.append(cap)
            continue
        if not line or LAYOUT_MARKER.match(line) or (line.startswith("|") and TABLE_RULE.match(line)):
            continue
        image = IMAGE.match(line)
        if image:
            alt = image.group(1).strip()
            if alt:
                all_lines.append(alt)
                non_col0_lines.append(alt)
            continue
        if line.startswith("|"):
            cells = [TABLE_CELL_BREAK.sub(" ", cell.strip()) for cell in line.strip("|").split("|")]
            joined = " ".join(c for c in cells if c)
            if joined:
                all_lines.append(joined)
            if cells and cells[0].strip():
                col0_cells.append(cells[0].strip())
            for cell in cells[1:]:
                if cell.strip():
                    non_col0_lines.append(cell.strip())
            continue
        cleaned = BULLET.sub("", HEADING.sub("", line)).strip()
        if cleaned:
            all_lines.append(cleaned)
            non_col0_lines.append(cleaned)
    return all_lines, non_col0_lines, col0_cells


def _collect_card_ids(inputs: dict | None) -> tuple[set[str], set[str]]:
    resource_ids: set[str] = set()
    other_ids: set[str] = set()
    if not isinstance(inputs, dict):
        return resource_ids, other_ids
    res_card = inputs.get("resource_card") or {}
    if isinstance(res_card, dict):
        for section in ("managers", "machinery", "labor", "materials"):
            for entry in res_card.get(section) or []:
                if isinstance(entry, dict):
                    cid = str(entry.get("id") or "").strip()
                    if ASCII_CARD_ID.match(cid):
                        resource_ids.add(cid)
    fact_card = inputs.get("fact_card") or {}
    if isinstance(fact_card, dict):
        for entry in fact_card.get("facts") or []:
            if isinstance(entry, dict):
                cid = str(entry.get("id") or "").strip()
                if ASCII_CARD_ID.match(cid):
                    other_ids.add(cid)
    rule_card = inputs.get("rule_card") or {}
    if isinstance(rule_card, dict):
        for field in ("mandatory", "preliminary_review", "qualification", "key_dates",
                      "checkboxes", "outside_fatal", "project_profile"):
            val = rule_card.get(field)
            entries = val.get("value") if isinstance(val, dict) else val
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, dict):
                        cid = str(entry.get("id") or "").strip()
                        if ASCII_CARD_ID.match(cid):
                            other_ids.add(cid)
    return resource_ids, other_ids


def _load_schedule_task_ids(project_dir: Path | None) -> set[str]:
    if not project_dir:
        return set()
    plan_path = project_dir / "analysis" / "schedule-plan.json"
    if not plan_path.is_file():
        return set()
    try:
        data = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    ids: set[str] = set()
    for act in data.get("activities") or []:
        if isinstance(act, dict):
            cid = str(act.get("id") or "").strip()
            if ASCII_CARD_ID.match(cid):
                ids.add(cid)
    return ids


def _compile_id_set_pattern(ids: set[str]) -> re.Pattern[str] | None:
    if not ids:
        return None
    alts = "|".join(re.escape(cid) for cid in sorted(ids, key=len, reverse=True))
    return re.compile(CARD_BOUNDARY_L + "(" + alts + ")" + CARD_BOUNDARY_R)


def _code_defined_in_text(code: str, draft_text: str) -> bool:
    all_lines, _, col0_cells = _split_w12_segments(draft_text)
    standalone = re.compile(CARD_BOUNDARY_L + re.escape(code) + CARD_BOUNDARY_R)
    if any(standalone.search(cell) for cell in col0_cells):
        return True
    inline_def = re.compile(
        CARD_BOUNDARY_L + re.escape(code) + r"(?:\s*[（(][^）)\n]{2,24}[）)]|\s*[：:=为指即])"
    )
    list_def = re.compile(
        r"(?:编号|代号|分别为|划分为|设为|布置于|共设).{0,16}" + CARD_BOUNDARY_L + re.escape(code) + CARD_BOUNDARY_R
    )
    return any(inline_def.search(line) or list_def.search(line) for line in all_lines)


def w12_hits(
    text: str,
    *,
    item_no: int = 0,
    title: str = "",
    inputs: dict | None = None,
    others: dict[int, str] | None = None,
    project_dir: Path | None = None,
) -> list[dict]:
    """W12：检测正文/表格中的内部代号泄漏与前置悬空引用（W12 只提示，可说明理由不改）。"""
    all_lines, non_col0_lines, _ = _split_w12_segments(text)
    hits: list[dict] = []
    seen: set[str] = set()

    def add(match_key: str, message: str) -> None:
        if match_key not in seen:
            seen.add(match_key)
            hits.append(hit("W12", match_key, message))

    # 1. 方括号数字角标
    for line in all_lines:
        for m in BRACKET_REF.finditer(line):
            tok = m.group(0)
            add(f"bracket-ref|{tok}",
                f"正文或表格出现方括号数字角标“{tok}”，AI按项切片阅读时易形成悬空索引；请改为可读中文出处或自然工程表述")

    # 2. 内部卡片/资源/规则代号泄漏
    dyn_res_ids, dyn_other_ids = _collect_card_ids(inputs)
    dyn_res_re = _compile_id_set_pattern(dyn_res_ids)
    dyn_other_re = _compile_id_set_pattern(dyn_other_ids)

    for line in non_col0_lines:
        for pat in (STATIC_RESOURCE_CARD_ID, dyn_res_re):
            if not pat:
                continue
            for m in pat.finditer(line):
                code = m.group(1)
                if _card_id_is_engineering_spec(code, line, m.start(1), m.end(1)):
                    continue
                add(f"card-id-leak|{code}",
                    f"正文、标题或跨表字段泄漏内部资源代号“{code}”（仅允许作为本表首列序号）；请改写为具体中文岗位、设备、工种或材料名称")

    for line in all_lines:
        for pat in (STATIC_NON_TABLE_CARD_ID, dyn_other_re):
            if not pat:
                continue
            for m in pat.finditer(line):
                code = m.group(1)
                if _card_id_is_engineering_spec(code, line, m.start(1), m.end(1)):
                    continue
                add(f"card-id-leak|{code}",
                    f"正文或表格泄漏内部卡片/规则代号“{code}”；请删除内部编号并改为可读中文表述")

    # 3. 裸写相对工期日序
    for line in all_lines:
        if DAY_LEGEND.search(line):
            continue
        for m in BARE_DAY_CODE.finditer(line):
            tok = m.group(1)
            n1 = int(m.group(2))
            n2 = int(m.group(3)) if m.group(3) else None
            before = line[max(0, m.start() - 10):m.start()]
            after = line[m.end():m.end() + 10]
            if DAY_ENG_AFTER.search(after) or DAY_ENG_BEFORE.search(before):
                continue
            if n2 is None and n1 > 366 and not DAY_SCHEDULE_CUE.search(line):
                continue
            add(f"bare-day-code|{tok}",
                f"出现裸写相对工期日序“{tok}”，易与管径/桩径（如D400）混淆且缺乏基准说明；请改为“开工第N日”或“第X～Y日”并在第一章写明工期起算基准")

    # 4A. 非工期进度章提前引用进度任务代号
    if not any(word in title for word in ("工期", "进度")):
        dyn_task_re = _compile_id_set_pattern(_load_schedule_task_ids(project_dir))
        for line in all_lines:
            for pat in (STATIC_SCHEDULE_TASK_ID, dyn_task_re):
                if not pat:
                    continue
                for m in pat.finditer(line):
                    code = m.group(1)
                    if TASK_ENG_AFTER.search(line[m.end(1):m.end(1) + 8]):
                        continue
                    add(f"schedule-id-forward-ref|{code}",
                        f"非工期进度章节出现进度任务代号“{code}”，前置引用易造成AI按项切片评审悬空；请改写为具体工序名称与可读工期时段")

    # 4B. 跨章前置悬空引用（前章裸用、后章才定义）
    if others and item_no > 0:
        for line in all_lines:
            for m in LOCAL_POINT_CODE.finditer(line):
                code = m.group(1)
                if POINT_ENG_AFTER.search(line[m.end(1):m.end(1) + 8]):
                    continue
                if code == "N2" and N2_CHEM_CONTEXT.search(line[max(0, m.start(1) - 8):m.end(1) + 8]):
                    continue
                if _code_defined_in_text(code, text) or any(
                    _code_defined_in_text(code, others[k]) for k in others if k < item_no
                ):
                    continue
                later_no = next(
                    (k for k in sorted(others) if k > item_no and _code_defined_in_text(code, others[k])),
                    None,
                )
                if later_no is not None:
                    add(f"forward-ref|{code}",
                        f"出现后置定义点位/分区代号“{code}”（定义位于第{later_no}项），AI按项切片阅读时无法前向溯源；请直接写出具体中文点位/分区名称或在本处首次给出定义")

    return hits


# W13：专有原词改写偏差与异源/叠词笔误【推断】
EXACT_TERM_DRIFT_PAIRS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("等保三级", ("等级保护", "信息安全等级保护", "网络安全等级保护", "三级安全")),
    ("三级等保", ("等级保护", "信息安全等级保护", "网络安全等级保护")),
    ("网络安全等级保护三级", ("网络安全等级保护", "等级保护")),
    ("信息安全等级保护三级", ("信息安全等级保护", "等级保护")),
    ("商品砼", ("商品混凝土", "预拌混凝土")),
    ("预拌砂浆", ("商品砂浆", "干混砂浆")),
    ("承插型盘扣式", ("扣件式", "碗扣式")),
)
FOREIGN_TYPO_MAP: dict[str, str] = {
    "部屋": "部位/房间（日文汉字泄漏）",
    "手顺": "施工工序/步骤（日文汉字泄漏）",
    "仕样书": "技术规格书（日文汉字泄漏）",
    "仮设": "临时设施（日文汉字泄漏）",
    "足场": "脚手架（日文汉字泄漏）",
    "屋露顶棚": "屋面/露台或顶棚（疑似错字粘连）",
}
DUPLICATE_TYPO_RE = re.compile(
    r"(密闭|施工|检查|验收|安装|拆除|控制|管理|措施|进行|采用|确保|严格|浇筑|回填|支护|调试|混凝土)\1"
)


def _suspected_paraphrase(term: str, visible_compact: str) -> str | None:
    for canonical, drifts in EXACT_TERM_DRIFT_PAIRS:
        if term == canonical:
            found = next((d for d in drifts if d in visible_compact), None)
            if found:
                return found
    return None


def w13_hits(
    text: str,
    cited_facts: list[dict] | None = None,
    clauses: list[dict] | None = None,
    require_terms: bool = True,
) -> list[dict]:
    """W13：核查引用事实登记的专有原词（verbatim_terms）字面100%匹配、高频专有术语改写漂移，以及异源错词/叠词笔误。
    require_terms 为假时不查原词写没写全：逐节自查只有一节文字，别的节写过或要写的原词都会被报成没写（长篇第 5 步本机回归）。"""
    vis_lines = visible_lines(text)
    visible_compact = compact("\n".join(vis_lines))
    hits: list[dict] = []
    seen: set[str] = set()

    def add(match_key: str, message: str) -> None:
        if match_key not in seen:
            seen.add(match_key)
            hits.append(hit("W13", match_key, message))

    # 1. 引用事实显式锁定的 verbatim_terms 逐词原样字面核查
    for fact in (cited_facts or []) if require_terms else []:
        if not isinstance(fact, dict):
            continue
        fact_id = str(fact.get("id") or "事实")
        for raw_term in fact.get("verbatim_terms") or []:
            term = compact(str(raw_term or ""))
            if len(term) < 2 or term in visible_compact:
                continue
            drift = _suspected_paraphrase(term, visible_compact)
            drift_note = f"（正文疑似改写为“{drift}”）" if drift else ""
            add(
                f"verbatim-missing|{fact_id}|{term}",
                f"引用事实 {fact_id} 锁定的专有原词“{raw_term}”在本项未原样写出{drift_note}："
                "专有术语、子系统全称与法定措施须字面100%原样匹配，不得缩写、漏项或同义替换（R15）",
            )

    # 2. 依据原文含高频敏感专有词（如“等保三级”“商品砼”）但草稿改写为泛化简称/同义词
    source_texts = [
        compact(str(entry.get("text") or ""))
        for group in (cited_facts or [], clauses or [])
        for entry in group
        if isinstance(entry, dict)
    ]
    combined_sources = "\n".join(source_texts)
    if combined_sources:
        for canonical, drifts in EXACT_TERM_DRIFT_PAIRS:
            if canonical not in combined_sources or canonical in visible_compact:
                continue
            if any(d in combined_sources.replace(canonical, "") for d in drifts):
                continue
            drift_found = next((d for d in drifts if d in visible_compact), None)
            if drift_found:
                add(
                    f"verbatim-drift|{canonical}",
                    f"依据原文明确写为“{canonical}”，本项未原样写出却改写为“{drift_found}”："
                    "专有等级、材料与体系叫法须与招标/规格书字面100%一致（R15）",
                )

    # 3. 异源汉字（如日文汉字“部屋”）与连续叠词笔误（如“密闭密闭”）
    for bad_word, suggestion in FOREIGN_TYPO_MAP.items():
        if bad_word in visible_compact:
            add(
                f"foreign-typo|{bad_word}",
                f"正文或表格出现异源错词“{bad_word}”，应改为规范中文工程表述：{suggestion}",
            )
    for line in vis_lines:
        for m in DUPLICATE_TYPO_RE.finditer(line):
            dup = m.group(0)
            base = m.group(1)
            add(
                f"dup-typo|{dup}",
                f"正文或表格出现连续叠词笔误“{dup}”，请核对修正为“{base}”",
            )

    return hits
