"""Consistency gates of hefeishizu-bid: B1, B4, B9, B10, B11, W1, W14, W16 and W17, checked against the cards and the
outline, plus the long-form whole-draft W3 share of empty paragraphs.

INPUT: item drafts (Markdown text) and the confirmed response matrix; the rule card (titles, 工期, ★ clauses
       whose 去处 is 施组; 提交前清单 clauses go to stage 8, 决策 4c-4A),
       the fact card (dates, cited facts), the resource card (roles, machines with optional model, trades,
       materials), and optional analysis/schedule-plan.json (checked against rule_card, fact_card and draft
       durations); text helpers from text_gates.
OUTPUT: hit lists [{gate, match, message}]; heading_issues() (the per-item B1 check, also used by
        writing_gate); b1_hits(), b4_schedule_plan_hits(), and b9_landing_hits() for a full run; b9_manual()
        for clauses with no value to compare and for format clauses (format: true, checked by the locked format
        and the stage-6 validator, not in the text); code_sequence_hits(), unit_object_hits() and
        parameter_conflict_hits() (part of b4_hits, also used by self_score's PDF audit); w14_hits()
        (the W14 weather/environment hint on the schedule plan and, given the drafts, on the body text's
        measures: each registered factor needs a paragraph with its months and trigger threshold, run with the
        工期 item and on the whole run); w16_hits() (the labour
        table layout hint: trades in the first column, stages across the top, a 合计 row); w17_hits() (measures of
        the 质量、安全、工期、文明施工 items that name no responsible role or no acceptance limit); w3_whole_hits()
        (长篇第 4 步: the share of paragraphs of 80 characters or more with no number, role or cited title).
POS: card-comparison layer of the step-4 gates (design v1 §9 第 4a 步). Patterns are heuristics 【推断】.
     One span is reported by one gate only: B4 owns counts and machinery models of names that are on the
     resource card (it can be dismissed after review), B10 owns names that are not on the card at all,
     matched narrowly because it cannot be dismissed. B9 checks clauses that carry a value (number＋unit,
     or a short standard after a colon) and every keyword a clause lists (招标指定 clauses such as the
     tender's 重点难点 are checked by keywords only); clauses with neither, like a format clause, stay
     landed by the matrix and are listed for the stage-7 manual check (B12). A clause whose text carries a
     price term (“未出现投标报价”) is left to B13: quoting it would trip B13. Phase-by-phase breakdown
     tables are skipped for resource counts, while table total-duration/date cells, summary/total rows,
     non-phased resource-total tables and machinery model codes across prose and tables are checked by B4;
     a 合计 row is added up column by column, phase and period columns of people and machine tables included.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path

from build_response_docx import TABLE_CELL_BREAK
from project_cards import TECH_SCOPE, clause_keywords, clause_values_in_text, is_format_clause, scoped_clauses
from response_matrix import COVERAGE_ASPECTS, item_file, item_heading
from schedule_plan import load_plan
from text_gates import PRICE_TERM, body_lines, fact_used, hit, number_tokens, visible_lines

SCHEDULE_PLAN_FILE = "analysis/schedule-plan.json"

CHINESE_COUNTS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
COUNT = r"(\d+|[一二两三四五六七八九十]{1,3})"
PEOPLE_UNITS, MACHINE_UNITS = "人|名", "台|套|部|辆|座"
# 名称后面别把"项目经理部""钢筋工程"当成岗位、工种
NAME_END = r"(?![部程])"
SYNONYMS = (("塔式起重机", "塔吊"), ("施工电梯", "施工升降机"), ("汽车吊", "汽车起重机"),
            ("混凝土输送泵", "地泵", "拖泵"), ("电焊工", "焊工"))
# 机械规格型号编码（至少 1 位大写字母 + 1 位数字，如 QTZ80、SC200/200、PC200-8、QY25K、BX1-500）
MODEL_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9/\.])([A-Z]{1,6}(?:-[A-Z0-9]{1,5})?\d{1,4}(?:[/\-][A-Z0-9]{1,5})?[A-Z]{0,3})(?![A-Za-z0-9])"
)
NON_MODEL_CODE_RE = re.compile(
    r"^(?:C\d{2}|P\d{1,2}|M\d{1,2}|MU\d{1,2}|DN\d+|DE\d+|PN\d+|HRB\d+|HPB\d+|Q235|Q345|Q355[A-Z]?|"
    r"S95|S105|E0\d|P0\d|L0\d|S0\d|F0\d|T0\d|D\d+|GB\d*|JGJ\d*|CJJ\d*|DB\d*|IP\d{2}|LED\d*|"
    r"AC\d+|DC\d+|KV\d*|KW\d*|HZ\d*|PH\d*)$",
    re.IGNORECASE,
)
PHASE_HEADER_RE = re.compile(r"基础|主体|装饰|装修|安装|收尾|阶段|月份|季度|第.{0,3}[周月季期]|进度")
TOTAL_HEADER_RE = re.compile(r"拟投入|计划投入|投入数量|配置数量|总台数|总数量|总人数|高峰人数|峰值人数|数量|台数|人数")
SUMMARY_ROW_RE = re.compile(r"合计|总计|总数|总台数|总人数|高峰|峰值|投入总量|拟投入总")
SUM_LABEL_RE = re.compile(r"\s*(合计|总计|小计)\s*")
# “第1–30日”“3月”这类按时段分的列；PHASE_HEADER_RE 认阶段名和“第1月”
PERIOD_HEADER_RE = re.compile(r"\d+\s*[-–—~～至]\s*\d+\s*[日天周月]|\d+\s*月|第\s*\d+\s*[日天]")
RESOURCE_HEADER_RE = re.compile(r"工种|岗位|劳动力|人员|人数|机械|设备|台数")
# W17（2026-12-07 用户定 A）：措施段落要写到谁负责、按什么验收【推断】。“项目部”不是岗位；“监理”验收归验收那一查
MEASURE_ITEM_RE = re.compile(r"质量|安全|工期|文明")
# 电工、管护负责人、不少于：长篇第 5 步本机回归，农田项目竣工后管护和临电措施多这样写（用户定 A）
DUTY_ROLES = ("项目经理", "项目负责人", "技术负责人", "项目总工", "生产经理", "施工员", "质量员", "质检员", "安全员",
              "材料员", "资料员", "机械员", "劳务员", "测量员", "试验员", "标准员", "班组长", "电工", "管护负责人")
# “机电工程”“水电工程”里的“电工”不是岗位，数岗位前先去掉
NOT_A_ROLE_RE = re.compile(r"电工程")
ACCEPTANCE_RE = re.compile(r"验收|检测|复测|复核|允许偏差|合格|≤|≥|＜|＞|不大于|不小于|不少于|不超过|不低于|不高于|以内|限值|"
                           r"控制在|达到")
MEASURE_MIN_CHARS = 80  # 短于这个的多是承上启下的过渡句
# 长篇整份空话段（长篇第 4 步，用户定扩展 W3）【推断】：80 字以上的正文段里没有数字、岗位和《》引用的，占三成以上、
# 且不少于 10 段时提示。数字含规范编号、尺寸、日期；只看有没有，不看对不对
EMPTY_SHARE = 0.30
EMPTY_MIN = 10
LEAD_HEADER_RE = re.compile(r"\s*(?:序号|编号)?\s*")  # 工种前面只许有序号列
PURE_COUNT_RE = re.compile(r"^\s*(\d+)\s*(?:(" + PEOPLE_UNITS + r"|" + MACHINE_UNITS + r"))?\s*$")
# B10 认得的岗位、工种、机械【推断】：带了人数台数、资源卡里又没有的，才报
VOCAB_PEOPLE = ("项目经理", "项目负责人", "技术负责人", "项目总工", "施工员", "质量员", "安全员", "材料员", "资料员",
                "机械员", "劳务员", "标准员", "预算员", "测量员", "试验员", "钢筋工", "木工", "模板工", "混凝土工",
                "瓦工", "砌筑工", "抹灰工", "架子工", "电工", "焊工", "电焊工", "油漆工", "防水工", "水暖工", "管道工",
                "起重工", "信号工", "司索工", "普工", "装饰工")
VOCAB_MACHINES = ("塔式起重机", "塔吊", "施工电梯", "施工升降机", "物料提升机", "汽车吊", "汽车起重机", "履带吊",
                  "挖掘机", "装载机", "推土机", "压路机", "混凝土泵车", "泵车", "混凝土输送泵", "地泵", "混凝土搅拌机",
                  "砂浆搅拌机", "钢筋切断机", "钢筋弯曲机", "钢筋调直机", "电焊机", "对焊机", "木工圆锯", "打桩机",
                  "旋挖钻机", "发电机", "空压机", "自卸汽车")
SCHEDULE = re.compile(r"(?:总工期|计划工期|合同工期|工期)([^。；;，,\n]{0,10}?)(\d+)\s*个?(?:日历天|天)")
SCHEDULE_SKIP = ("提前", "缩短", "延", "阶段", "节点")  # 这些是分段工期或提前量，不是总工期
RELATIVE_MONTH_RE = re.compile(r"第\s*(\d{1,2})(?:\s*[～~\-—至]\s*(\d{1,2}))?\s*个?月")
RELATIVE_WEEK_RE = re.compile(r"第\s*(\d{1,3})(?:\s*[～~\-—至]\s*(\d{1,3}))?\s*周")
RELATIVE_DAY_RE = re.compile(r"第\s*(\d{1,4})(?:\s*[～~\-—至]\s*(\d{1,4}))?\s*(?:天|日)(?!历天)")
MONTH_POST_CONTRACT_RE = re.compile(r"(?:质保|保修|缺陷责任|养护|维保|回访|运营|移交后|竣工后|交付后|满|历年)[^。；;\n]{0,16}$")
GROUP_CRANE_RE = re.compile(r"群塔作业|群塔防碰撞|群塔碰撞|群塔存在碰撞|多塔交叉")
GROUP_CRANE_NEG_RE = re.compile(r"不构成群塔|无群塔|非群塔|不涉及群塔|不存在群塔|无须群塔|无需群塔")
SINGLE_CRANE_TEXT_RE = re.compile(r"不构成群塔|(?:布置|配置|设|拟投入|安装)\s*1\s*台\s*(?:塔吊|塔式起重机)|(?:塔吊|塔式起重机)\s*1\s*台")
OVERLAP_PRED_RE = re.compile(r"部分|搭接|穿插|并行|同步")
DAY_CELL_RE = re.compile(r"^\s*(?:第\s*)?(\d{1,4})\s*(?:天|日|d)?\s*$", re.IGNORECASE)
TEMP_FACILITIES = ("办公区", "生活区", "钢筋加工场", "加工场", "加工区", "材料堆场", "拌合站")
FACILITY_OFFSITE_RE = re.compile(r"红线外|场外|外置|租用.{0,8}场外|外部租用|场外租|不在现场|现场不设|不设于场内")
FACILITY_ONSITE_RE = re.compile(r"红线内侧|红线内|场内布置|场内设置|现场搭设|沿.{0,6}侧红线内")
FACILITY_NEG_RE = re.compile(r"不设|不在|严禁|禁止|不允许|不具备|取消|拆除|外置|场外|红线外")
# 下面三类（代号断号、单位与对象错配、同一参数跨章不一致）是 2026-12-07 用户定 A 补的：一个真实项目的成品里都出现过，
# 原有 B4 没拦住。规则收得很窄，宁可漏报；误报的说明理由放行。
PADDED_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,2})(\d{2,3})(?![\d.])")
CODE_RUN_MIN = 5  # 同一字母的补零代号至少 5 个才当成一串编号，零星的型号、规格不算
GRADED_CONCRETE_RE = re.compile(r"(?P<grade>C\d{2}(?:P\d{1,2})?)(?:商品|预拌|细石|自密实|水下)?(?:砼|混凝土)"
                                r"(?P<between>[^\d。；;，,]{0,6}?)(?P<number>\d+(?:\.\d+)?)\s*(?P<unit>㎡|m²|m2|平方米)")
REBAR_RE = re.compile(r"钢筋(?!网|混凝土|砼)(?P<between>[^\d。；;，,]{0,4}?)(?P<number>\d+(?:\.\d+)?)\s*"
                      r"(?P<unit>㎡|m²|m2|平方米|m³|m3|立方米)")
AREA_SUBJECT_RE = re.compile(r"层|面|坪|板|散水|路|台阶|铺装|硬化")  # 垫层、地面、楼板这些本来就按面积计
AREA_AFTER_RE = re.compile(r"[^。；;，,]{0,3}?(?:楼承板|模板|面积|地面|楼面|屋面|垫层)")
STAGE_RANGE_RE = re.compile(r"(阶段[一二三四五六七八九十]|第[一二三四五六七八九十]阶段)\s*[（(]?\s*第?\s*(\d{1,4})\s*"
                            r"[–~\-—至～]\s*(\d{1,4})\s*[日天]")
NODE_RE = re.compile(r"节点\s*(\d{1,2})(?![\d.])")
SINGLE_DAY_RE = re.compile(r"第\s*(\d{1,4})\s*[日天](?!历)")
NOISE_LIMIT_RE = re.compile(r"(昼间|夜间)([^\d。；;，,]{0,6}?)(\d{2})\s*(?:dB|分贝)")
NOISE_LIMIT_WORDS = re.compile(r"限值|≤|<=|不超过|不大于|不高于|控制在")
NOISE_SKIP_RE = re.compile(r"内控|自控|目标|敏感点|实测|监测值")  # 比标准更严的自控值、实测值不是限值
# W14 的季节按合肥所在的夏热冬冷地区取【推断】：(起月日, 止月日, 时期, 认可的不利因素)。
# 北方项目的冰冻、暴雪，沿海项目的台风，编制人按当地往年情况自己登记，这里不强求
SEASON_FACTORS = (
    ((12, 1), (2, 29), "冬期（12～2 月）", ("低温", "冰冻", "暴雪")),
    ((3, 1), (5, 31), "春季连阴雨和强对流（3～5 月）", ("降雨", "暴风")),
    ((6, 1), (9, 30), "梅雨和汛期（6～9 月）", ("降雨", "汛期", "暴风", "台风")),
    ((7, 1), (8, 31), "盛夏（7～8 月）", ("高温",)),
)
# 七个法定节日的大致时段，放宽到盖住农历浮动和调休，只用来判断工期跨没跨；
# 具体放假日期以国务院办公厅当年的《部分节假日安排的通知》为准。中秋和国庆挨着时，一条国庆也算测过中秋
HOLIDAY_WINDOWS = (
    ((12, 30), (1, 3), "元旦"),
    ((1, 20), (2, 25), "春节"),
    ((4, 2), (4, 7), "清明"),
    ((4, 28), (5, 6), "劳动节"),
    ((5, 27), (6, 23), "端午"),
    ((9, 6), (10, 8), "中秋"),
    ((9, 28), (10, 9), "国庆"),
)
# W14 正文措施（2026-12-07 视频调研后用户定方案甲）：因素 -> (正文叫法, 启动阈值的写法, 举例)【推断】。
# 节假日、农忙、其他没有阈值可写，不查
TEMPERATURE = r"-?\d+(?:\.\d+)?\s*(?:℃|°C)"
RAINFALL = r"\d+(?:\.\d+)?\s*(?:mm|毫米)|预警"
WIND = r"\d+\s*级|\d+(?:\.\d+)?\s*m/s|预警"
WEATHER_MEASURES = {
    "低温": (r"低温|冬期|冬季|负温|寒潮", TEMPERATURE, "日最低气温低于 5℃ 停止抹灰、涂料作业"),
    "冰冻": (r"冰冻|结冰|防冻|冻融|冻土", TEMPERATURE, "气温低于 0℃ 时覆盖保温、停止湿作业"),
    "暴雪": (r"暴雪|降雪|积雪", r"\d+\s*(?:cm|厘米)|预警", "暴雪预警或积雪 5cm 以上停止吊装、清扫通道"),
    "降雨": (r"降雨|雨季|雨天|阴雨|暴雨|大雨|秋雨", RAINFALL, "日降水量 25mm 以上或暴雨预警时停止室外作业"),
    "汛期": (r"汛期|防汛|梅雨", RAINFALL, "暴雨橙色预警启动防汛应急"),
    "暴风": (r"大风|暴风|强对流|阵风", WIND, "6 级以上大风停止吊装和高处作业"),
    "台风": (r"台风", WIND, "台风蓝色预警加固临设、停止高处作业"),
    "高温": (r"高温|酷暑|盛夏|防暑|中暑", TEMPERATURE + "|预警", "日最高气温 35℃ 以上调整作业时段"),
    "雷暴": (r"雷暴|雷电|雷雨|防雷", r"预警|\d+(?:\.\d+)?\s*Ω", "雷电预警时停止室外用电和高处作业，接地电阻不大于 4Ω"),
    "重污染预警": (r"重污染|污染天气|空气质量", r"预警|AQI", "重污染橙色预警时停止土方、拆除作业"),
    "考试静默": (r"中考|高考|考试", r"\d+\s*(?:dB|分贝)|停止|禁止|暂停", "中考、高考期间停止夜间和高噪声作业"),
}
MEASURE_WINDOW_RE = re.compile(r"\d{1,2}\s*(?:[–~\-—至～、]\s*\d{1,2}\s*)?月|第\s*\d+\s*[–~\-—至～]\s*\d+\s*[日天]")
DATE_AFTER = re.compile(r"(开工|竣工)(?:日期|时间)?[^。；;\n]{0,6}?(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
DATE_BEFORE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(?:正式|计划)?(开工|竣工)")
CLAUSE_VALUE = re.compile(r"^\s*([^：:]{2,8})[：:]\s*([^：:]{1,30}?)[。；;]?\s*$")
# 前附表条款抄进规则卡时带着条款号和勾选框（“1.11.1分包：☑不允许”）：条款号 B8 不许写进正文，勾选框不是字，
# 比对前都去掉，只要正文有一句同时写到“分包”和“不允许”（v1.1 第 6 步回归）
CLAUSE_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)*\s*")
CHECKBOX_MARKS = re.compile("[☑☒■□☐\uf052\uf0fe\uf0a3]")
DRAFT_NAME = re.compile(r"^(?!00-)\d{2}-")
ASPECT_WORDS = {"实施": ("施工方法", "施工工艺", "工艺流程", "施工顺序", "施工流程", "施工方案", "做法"),
                "进度": ("进度", "工期", "节点", "横道图", "网络图"),
                "组织": ("组织", "管理机构", "项目部", "岗位", "职责", "劳动力", "人员")}


def heading_issues(text: str, no: int, title: str) -> list[str]:
    """B1（逐项）：第一行是这一项的一级标题，原文照写；全文只有这一个一级标题。版式标记注释不算。"""
    lines = [line.rstrip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("<!--")]
    expected = f"# {item_heading(no, title)}"
    issues = [] if lines and lines[0] == expected else [f"第一行应为一级标题“{expected}”（标题用评审内容原文，R3、R4）"]
    extra = [line for line in lines[1:] if re.match(r"#\s", line)]
    if extra:
        issues.append(f"只能有一个一级标题，多出“{extra[0]}”：下级标题从 ## 起")
    return issues


def b1_hits(project_dir: Path, items: dict[int, dict], texts: dict[int, str]) -> list[dict]:
    """B1（整份）：每项都有中间稿、标题照原文、顺序照矩阵；没有矩阵以外的中间稿（不合并、不拆散）。"""
    hits, expected = [], set()
    for no, item in sorted(items.items()):
        title = str(item.get("title") or "")
        expected.add(item_file(no, title))
        if not texts.get(no, "").strip():
            hits.append(hit("B1", f"missing|{no}", f"第 {no} 项“{title}”没有中间稿：评审内容须全覆盖（Q1）"))
            continue
        hits += [hit("B1", f"{no}|{issue}", f"第 {no} 项：{issue}") for issue in heading_issues(texts[no], no, title)]
    folder = project_dir / "output" / "实施方案"
    for path in (sorted(folder.glob("*.md")) if folder.is_dir() else []):
        # 只有 01 起编号的才是评审内容中间稿；00- 是封面和目录（stage-6-assembly.md 第三节），由成品扫描查身份
        if not DRAFT_NAME.match(path.name):
            continue
        if f"实施方案/{path.name}" not in expected:
            hits.append(hit("B1", f"extra|{path.name}", f"多出中间稿“{path.name}”：不是矩阵里的评审内容，"
                            "一项评审内容一个中间稿，不拆散"))
    return hits


def count_value(token: str) -> int:
    if token.isdigit():
        return int(token)
    if "十" not in token:
        return CHINESE_COUNTS.get(token, 0)
    tens, _, ones = token.partition("十")
    return CHINESE_COUNTS.get(tens, 1) * 10 + CHINESE_COUNTS.get(ones, 0)


def prose(text: str) -> str:
    """数字比对只看正文段落：表格按阶段列人数、台数，和资源卡的总数本来就不同。"""
    return "\n".join(body_lines(text))


def counts_after(name: str, text: str, units: str, gap: str) -> list[tuple[int, str, tuple[int, int]]]:
    pattern = re.compile(re.escape(name) + NAME_END + gap + COUNT + r"\s*(" + units + ")")
    return [(count_value(m.group(1)), m.group(2), m.span()) for m in pattern.finditer(text)]


def aliases(name: str) -> set[str]:
    return {name}.union(*(set(group) for group in SYNONYMS if name in group))


def card_counts(resource_card: dict | None) -> list[tuple[str, int, str, bool]]:
    """(名称, 资源卡数量, 单位, 是否只许不超过)：劳动力是高峰人数，各阶段可以少于它。"""
    card = resource_card or {}
    rows = [(entry.get("role"), entry.get("count"), PEOPLE_UNITS, False) for entry in card.get("managers") or []]
    rows += [(entry.get("name"), entry.get("count"), MACHINE_UNITS, False) for entry in card.get("machinery") or []]
    rows += [(entry.get("trade"), entry.get("peak_count"), PEOPLE_UNITS, True) for entry in card.get("labor") or []]
    return [(str(name), count, units, ceiling) for name, count, units, ceiling in rows
            if isinstance(name, str) and name.strip() and isinstance(count, int)]


def resource_count_hits(text: str, resource_card: dict | None) -> list[dict]:
    hits = []
    for name, expected, units, ceiling in card_counts(resource_card):
        for alias in aliases(name):
            # 名称和数量之间有“每”的是配置标准（“潜水泵按每个片区两台”），不是总数（v1.1 第 6 步回归）
            for value, unit, _ in counts_after(alias, text, units, r"[^，,。；;：:\n|每]{0,12}?"):
                if (value > expected) if ceiling else (value != expected):
                    rule = "超过资源卡的高峰人数" if ceiling else "与资源卡不一致"
                    hits.append(hit("B4", f"{alias}|{value}|{expected}",
                                    f"“{alias}”写了 {value}{unit}，资源卡为 {expected}：{rule}（R7、R15）"))
    return hits


def material_quantity(entry: dict, facts: dict[str, dict]) -> tuple[str, str] | None:
    quantity = entry.get("quantity") or (facts.get(str(entry.get("quantity_fact"))) or {}).get("quantity") or {}
    tokens = number_tokens(f"{quantity.get('amount')}{quantity.get('unit')}") if quantity.get("unit") else []
    return tokens[0] if tokens else None


def material_hits(text: str, resource_card: dict | None, facts: dict[str, dict]) -> list[dict]:
    """物资名称后面紧跟的数量，与资源卡（或它引用的清单工程量）同单位却不同数时报。"""
    hits = []
    for entry in (resource_card or {}).get("materials") or []:
        name, expected = str(entry.get("name") or ""), material_quantity(entry, facts)
        if not name or expected is None:
            continue
        for m in re.finditer(re.escape(name) + r"([^，,。；;\n|]{0,16})", text):
            same = [number for number, unit in number_tokens(m.group(1)) if unit == expected[1]]
            if same and same[0] != expected[0]:
                hits.append(hit("B4", f"{name}|{same[0]}|{expected[0]}", f"“{name}”写了 {same[0]}{expected[1]}，"
                                f"资源卡为 {expected[0]}{expected[1]}（R15）"))
    return hits


def schedule_values(text: str) -> list[int]:
    return [int(m.group(2)) for m in SCHEDULE.finditer(text) if not any(word in m.group(1) for word in SCHEDULE_SKIP)]


def date_values(text: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {"开工": set(), "竣工": set()}
    for m in DATE_AFTER.finditer(text):
        found[m.group(1)].add(f"{m.group(2)}-{int(m.group(3)):02d}-{int(m.group(4)):02d}")
    for m in DATE_BEFORE.finditer(text):
        found[m.group(4)].add(f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}")
    return found


def keyed_values(text: str) -> dict[str, set[str]]:
    """跨项比对用的键值：总工期天数、开工和竣工日期。"""
    values = {key: dates for key, dates in date_values(text).items()}
    values["工期"] = {str(days) for days in schedule_values(text)}
    return values


def references(rule_card: dict, fact_card: dict | None) -> dict[str, str]:
    """有出处的参照值：工期取规则卡，开工、竣工日期取事实卡。没有参照的键，才在各项之间互相比。"""
    refs = {}
    days = re.search(r"(\d+)\s*个?(?:日历天|天)", str((rule_card.get("schedule") or {}).get("value") or ""))
    if days:
        refs["工期"] = days.group(1)
    for fact in (fact_card or {}).get("facts") or []:
        for key, dates in date_values(str(fact.get("text") or "") if isinstance(fact, dict) else "").items():
            if dates and key not in refs:
                refs[key] = sorted(dates)[0]
    return refs


def b4_value_hits(text: str, rule_card: dict, fact_card: dict | None, others: dict[int, str]) -> list[dict]:
    refs, own = references(rule_card, fact_card), keyed_values(text)
    hits = []
    for key, values in own.items():
        for value in sorted(values):
            if key in refs and value != refs[key]:
                source = "规则卡" if key == "工期" else "事实卡"
                hits.append(hit("B4", f"{key}|{value}|{refs[key]}", f"{key}写作 {value}，{source}为 {refs[key]}（R15、R22）"))
            elif key not in refs:
                hits += [hit("B4", f"{key}|{value}|{other_no}:{other}", f"{key}本项写 {value}，第 {other_no} 项写 {other}")
                         for other_no, other_text in sorted(others.items())
                         for other in sorted(keyed_values(prose(other_text))[key]) if other != value]
    return hits


def _load_schedule_plan(project_dir: Path | None):
    if project_dir is None:
        return None, None
    plan_path = project_dir / SCHEDULE_PLAN_FILE
    if not plan_path.is_file():
        return None, None
    try:
        return load_plan(plan_path), ""
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return None, str(exc)


def b4_schedule_plan_hits(project_dir: Path | None, rule_card: dict, fact_card: dict | None) -> list[dict]:
    """当项目存在 analysis/schedule-plan.json 时，核对计划文件合法性及其工期、开工日期与卡片一致（R15、R22）。"""
    plan, err = _load_schedule_plan(project_dir)
    if err is None:
        return []
    if plan is None:
        return [hit("B4", "schedule-plan|invalid", f"进度计划文件 {SCHEDULE_PLAN_FILE} 不可用或自洽校验失败：{err}")]
    refs = references(rule_card, fact_card)
    hits = []
    if "工期" in refs and str(plan.days) != refs["工期"]:
        hits.append(hit("B4", f"schedule-plan|工期|{plan.days}|{refs['工期']}",
                        f"{SCHEDULE_PLAN_FILE} 工期写作 {plan.days} 天，规则卡为 {refs['工期']} 天（R15、R22）"))
    if plan.start_date is not None and "开工" in refs and plan.start_date.isoformat() != refs["开工"]:
        hits.append(hit("B4", f"schedule-plan|开工|{plan.start_date.isoformat()}|{refs['开工']}",
                        f"{SCHEDULE_PLAN_FILE} 开工日期写作 {plan.start_date.isoformat()}，事实卡为 {refs['开工']}（R15、R22）"))
    return hits


def _in_season(day: date, first: tuple[int, int], last: tuple[int, int]) -> bool:
    key = (day.month, day.day)
    return first <= key <= last if first <= last else key >= first or key <= last  # 跨年的冬期首尾相接


def _period_days(plan, first: tuple[int, int], last: tuple[int, int]) -> set[int]:
    """计划里落在这段月日内的工期日（开工当日为第 1 天）。"""
    return {offset + 1 for offset in range(plan.days)
            if _in_season(plan.start_date + timedelta(days=offset), first, last)}


def _covered(plan, days: set[int], factors: tuple[str, ...]) -> bool:
    """有没有一条认可因素的测算，时段和这段工期日重叠。"""
    return any(entry.factor in factors and days & set(range(entry.start_day, entry.end_day + 1))
               for entry in plan.weather)


def w14_weather_hits(plan) -> list[dict]:
    """不利天气与环境因素测算（2026-12-07 用户定 A）：计划里一条都没登记，或工期跨冬期、汛期、盛夏、法定节日，
    却没有一条对应因素的测算落在那段时间。只提示：影响天数是编制人按往年同期统计和国务院办公厅放假通知推测的，
    数据对不对脚本判断不了。没有开工日期的计划对不上日历，只查有没有登记。"""
    if not plan.weather:
        return [hit("W14", "weather|none",
                    f"{SCHEDULE_PLAN_FILE} 没有登记不利天气与环境因素测算（weather_allowances）：低温、降雨、汛期、暴风、暴雪、"
                    "重污染预警、考试静默、节假日等停工天数没折算进计划，正文写了停工条件、计划却没有余量，前后对不上。"
                    "按 schedule-charts.md 用往年同期统计和国务院办公厅放假通知测算影响天数，写明在计划里怎么消化（Q3）")]
    if plan.start_date is None:
        return []
    hits = []
    for first, last, period, accepted in SEASON_FACTORS:
        days = _period_days(plan, first, last)
        if days and not _covered(plan, days, accepted):
            hits.append(hit("W14", f"weather|{period}",
                            f"工期跨{period}，不利因素测算里没有一条{'、'.join(accepted)}落在这段：按往年同期气候统计推测影响天数（Q3）【推断】"))
    for first, last, name in HOLIDAY_WINDOWS:
        days = _period_days(plan, first, last)
        if days and not _covered(plan, days, ("节假日",)):
            hits.append(hit("W14", f"holiday|{name}",
                            f"工期跨{name}，不利因素测算里没有一条节假日落在这段：按国务院办公厅当年《部分节假日安排的通知》"
                            "登记放假日期和影响天数，不停工的写 0 天并说明怎么安排（Q3）"))
    return hits


def w14_measure_hits(plan, drafts: Iterable[str]) -> list[dict]:
    """登记了测算的不利因素，正文要有一段（或测算表的一行）同时写出时段和启动措施的阈值（2026-12-07 视频调研后
    用户定方案甲）：评审 AI 抽取月份、阈值和影响来比对，只写“雨季做好排水”对不上计划里的测算。只提示。"""
    lines = [line for text in drafts for line in visible_lines(text)]
    hits, seen = [], set()
    for entry in plan.weather:
        if entry.factor not in WEATHER_MEASURES or entry.factor in seen:
            continue
        seen.add(entry.factor)
        names, threshold, example = WEATHER_MEASURES[entry.factor]
        if not any(re.search(names, line) and MEASURE_WINDOW_RE.search(line) and re.search(threshold, line)
                   for line in lines):
            hits.append(hit("W14", f"weather-measure|{entry.factor}",
                            f"进度计划测算了{entry.factor}（第 {entry.start_day}～{entry.end_day} 日），正文没有一段同时写出"
                            f"{entry.factor}的时段（几月，或第几日到第几日）和启动措施的阈值（如“{example}”）："
                            "写明哪几个月、到什么程度、停哪些工序、怎么抢回来（Q3）"))
    return hits


def w14_hits(project_dir: Path | None, drafts: Iterable[str] = ()) -> list[dict]:
    """W14 提示：只在进度计划文件存在且有效时给；文件无效由 B4 报。给了中间稿时再比对正文措施。"""
    plan, err = _load_schedule_plan(project_dir)
    if plan is None or err:
        return []
    drafts = list(drafts)
    return w14_weather_hits(plan) + (w14_measure_hits(plan, drafts) if drafts else [])


def _extract_tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """解析 Markdown 表格为 [(headers, data_rows), ...]，跳过分隔行并清理 <br>。"""
    tables: list[tuple[list[str], list[list[str]]]] = []
    block: list[str] = []

    def flush() -> None:
        if len(block) >= 2:
            parsed = [
                [TABLE_CELL_BREAK.sub(" ", cell.strip()).strip() for cell in line.strip("|").split("|")]
                for line in block
            ]
            if len(parsed) >= 2 and all(re.fullmatch(r"[:\-\s]+", c or "-") for c in parsed[1]):
                headers = parsed[0]
                rows = [r for r in parsed[2:] if any(cell for cell in r)]
                if headers and rows:
                    tables.append((headers, rows))
        block.clear()

    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("|") and "|" in line[1:]:
            block.append(line)
        else:
            flush()
    flush()
    return tables


def extract_model_codes(text: str) -> list[str]:
    """从文本或机械型号字段中提取紧凑规格型号码（如 QTZ80、SC200/200、PC200-8），排除常见材料/规范号。"""
    codes: list[str] = []
    for m in MODEL_CODE_RE.finditer(text):
        code = m.group(1).upper()
        if len(code) < 3 or NON_MODEL_CODE_RE.fullmatch(code):
            continue
        if code not in codes:
            codes.append(code)
    return codes


def _machinery_model_map(resource_card: dict | None) -> list[tuple[str, set[str], set[str]]]:
    """按资源卡机械名称聚合合法型号码集合：[(主名称, 全部别名, 合法型号码集合)]。"""
    grouped: dict[str, set[str]] = {}
    for entry in (resource_card or {}).get("machinery") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        model = str(entry.get("model") or "").strip()
        if not name or not model:
            continue
        codes = set(extract_model_codes(model))
        if codes:
            grouped.setdefault(name, set()).update(codes)
    return [(name, aliases(name), codes) for name, codes in grouped.items()]


def _model_matches_allowed(code: str, allowed: set[str]) -> bool:
    return any(
        code == item or item.startswith(code + "-") or item.startswith(code + "/")
        for item in allowed
    )


def machinery_model_hits(text: str, resource_card: dict | None) -> list[dict]:
    """核对正文与表格中主要机械规格型号与资源卡一致（覆盖施工方法、机械表与总平面说明，R7、R15）。"""
    specs = _machinery_model_map(resource_card)
    if not specs:
        return []
    card_ids = {
        str(entry.get("id") or "").strip().upper()
        for section in ("managers", "machinery", "labor", "materials")
        for entry in (resource_card or {}).get(section) or []
        if isinstance(entry, dict) and entry.get("id")
    }
    hits: list[dict] = []
    seen: set[str] = set()

    def record(alias: str, found_code: str, allowed: set[str]) -> None:
        expected = "/".join(sorted(allowed))
        key = f"model|{alias}|{found_code}|{expected}"
        if key not in seen:
            seen.add(key)
            hits.append(hit(
                "B4",
                key,
                f"“{alias}”型号写作 {found_code}，资源卡登记为 {expected}：机械选型在正文、机械表与总平面中须前后一致（R7、R15）",
            ))

    # 1. 正文短分句窗口内核对（按逗号/顿号/句号/分号隔离，避免相邻两种机械串位）
    for line in body_lines(text):
        for clause in re.split(r"[，,、。；;！？!?\n]", line):
            if not clause.strip():
                continue
            for _, alias_set, allowed in specs:
                for alias in sorted(alias_set, key=len, reverse=True):
                    for m in re.finditer(re.escape(alias) + NAME_END, clause):
                        window = clause[max(0, m.start() - 10):min(len(clause), m.end() + 16)]
                        for code in extract_model_codes(window):
                            if code not in card_ids and not _model_matches_allowed(code, allowed):
                                record(alias, code, allowed)

    # 2. 表格行内核对（优先扫描“型号/规格”列；若无明确型号列则扫描非首列）
    for headers, rows in _extract_tables(text):
        model_cols = [i for i, h in enumerate(headers) if any(k in h for k in ("型号", "规格"))]
        for row in rows:
            joined = " ".join(row)
            for _, alias_set, allowed in specs:
                matched_alias = next(
                    (a for a in sorted(alias_set, key=len, reverse=True) if re.search(re.escape(a) + NAME_END, joined)),
                    None,
                )
                if not matched_alias:
                    continue
                target_cells = (
                    [row[i] for i in model_cols if i < len(row)]
                    if model_cols
                    else (row[1:] if len(row) > 1 else row)
                )
                for cell in target_cells:
                    for code in extract_model_codes(cell):
                        if code not in card_ids and not _model_matches_allowed(code, allowed):
                            record(matched_alias, code, allowed)
    return hits


def _parse_cell_count(cell: str, units: str) -> tuple[int, str] | None:
    m = PURE_COUNT_RE.match(cell)
    if m:
        unit = m.group(2) or ""
        if not unit or re.fullmatch(units, unit):
            return int(m.group(1)), unit
    found = list(re.finditer(COUNT + r"\s*(" + units + r")", cell))
    if len(found) == 1:
        return count_value(found[0].group(1)), found[0].group(2)
    return None


def _sum_label(row: list[str]) -> str:
    """汇总行的标签（合计、总计、小计）：看首列，首列是空的序号格时看第二列。"""
    cells = [cell for cell in row[:2] if cell.strip()]
    found = SUM_LABEL_RE.fullmatch(cells[0]) if cells else None
    return found.group(1) if found else ""


def _sum_columns(headers: list[str], rows: list[list[str]], qty_cols: list[int]) -> list[int]:
    """合计行要逐列核对加总的列：数量列；人员、机械表另加按阶段、时段分的列。
    2026-12-07 补：表头是“第1月”“第1–30日”“基础阶段”的劳动力表，原先因为表头没有“人数”整张跳过，合计行写错查不出。"""
    names = " ".join(" ".join(row[:2]) for row in rows)
    if not (RESOURCE_HEADER_RE.search(" ".join(headers)) or any(term in names for term in VOCAB_PEOPLE + VOCAB_MACHINES)):
        return qty_cols
    periods = [i for i, header in enumerate(headers)
               if i and (PHASE_HEADER_RE.search(header) or PERIOD_HEADER_RE.search(header))]
    return sorted(set(qty_cols) | set(periods))


def _column_sum_hits(headers: list[str], rows: list[list[str]], row_idx: int, cols: list[int]) -> list[dict]:
    """汇总行与上方各行逐列加总比对。小计只加到上一个汇总行为止；合计不把小计再加一遍。
    只按前两格认汇总行：说明列里写了“高峰期”的数据行照样参与加总。"""
    row, units = rows[row_idx], PEOPLE_UNITS + "|" + MACHINE_UNITS
    start = 0
    if _sum_label(row) == "小计":
        start = next((i + 1 for i in range(row_idx - 1, -1, -1) if _sum_label(rows[i])), 0)
    data_rows = [data_row for data_row in rows[start:row_idx]
                 if not _sum_label(data_row) and not SUMMARY_ROW_RE.search(" ".join(data_row[:2]))]
    hits = []
    for col_i in cols:
        summary = _parse_cell_count(row[col_i], units) if col_i < len(row) else None
        if summary is None:
            continue
        values = [parsed[0] for data_row in data_rows if col_i < len(data_row)
                  for parsed in [_parse_cell_count(data_row[col_i], units)] if parsed is not None]
        (summary_val, unit), total = summary, sum(values)
        if len(values) >= 2 and total != summary_val:
            hits.append(hit("B4", f"table-sum|{headers[col_i]}|{summary_val}|{total}",
                            f"表格“{headers[col_i]}”{_sum_label(row)}行写作 {summary_val}{unit}，"
                            f"但上方 {len(values)} 项合计为 {total}{unit}：表内数据须前后自洽（R15）"))
    return hits


def table_b4_hits(
    text: str,
    rule_card: dict,
    fact_card: dict | None,
    resource_card: dict | None,
) -> list[dict]:
    """核对表格中的总工期/开竣工日期、非分阶段资源总表、显式汇总行及表内纵向加总自洽（R7、R15、R22）。"""
    tables = _extract_tables(text)
    if not tables:
        return []
    refs = references(rule_card, fact_card)
    hits: list[dict] = []
    seen: set[str] = set()

    def add_hit(item: dict) -> None:
        key = item["match"]
        if key not in seen:
            seen.add(key)
            hits.append(item)

    # 聚合资源卡同名条目数量：[(name, total_expected, units, ceiling)]
    aggregated: dict[tuple[str, str, bool], int] = {}
    for name, expected, units, ceiling in card_counts(resource_card):
        key = (name, units, ceiling)
        aggregated[key] = aggregated.get(key, 0) + expected
    card_specs = [
        (name, total, units, ceiling, sorted(aliases(name), key=len, reverse=True))
        for (name, units, ceiling), total in aggregated.items()
    ]

    for headers, rows in tables:
        # 1. 表格中的总工期与开工/竣工日期（仅对照规则卡/事实卡已知参照值）
        if refs:
            for row in rows:
                row_text = " ".join(row)
                for key, values in keyed_values(row_text).items():
                    if key in refs:
                        for value in sorted(values):
                            if value != refs[key]:
                                source = "规则卡" if key == "工期" else "事实卡"
                                add_hit(hit("B4", f"{key}|{value}|{refs[key]}",
                                            f"表格中{key}写作 {value}，{source}为 {refs[key]}（R15、R22）"))

        is_phased = any(PHASE_HEADER_RE.search(h) for h in headers)
        qty_cols = [i for i, h in enumerate(headers) if TOTAL_HEADER_RE.search(h)]
        sum_cols = _sum_columns(headers, rows, qty_cols)
        is_total_table = (not is_phased) and bool(qty_cols) and any(
            re.search(r"拟投入|计划投入|投入数量|配置数量|总台数|总数量|总人数|高峰人数|峰值人数|台数|人数", h)
            for h in headers
        )

        # 2. 非分阶段资源总表：按同名累加后与资源卡比对
        if is_total_table and card_specs:
            qty_col = qty_cols[-1]
            default_unit = "台" if "台" in headers[qty_col] else ("人" if "人" in headers[qty_col] else "")
            table_totals: dict[tuple[str, int, str, bool], tuple[int, str]] = {}
            for row in rows:
                if any(SUMMARY_ROW_RE.search(cell) for cell in row):
                    continue
                if qty_col >= len(row):
                    continue
                row_label = " ".join(c for i, c in enumerate(row) if i != qty_col)
                for name, expected, units, ceiling, alias_list in card_specs:
                    matched_alias = next(
                        (a for a in alias_list if re.search(re.escape(a) + NAME_END, row_label)),
                        None,
                    )
                    if not matched_alias:
                        continue
                    parsed = _parse_cell_count(row[qty_col], units)
                    if parsed is None:
                        continue
                    val, unit = parsed
                    spec_key = (name, expected, units, ceiling)
                    prev_val, prev_unit = table_totals.get(spec_key, (0, unit or default_unit))
                    table_totals[spec_key] = (prev_val + val, unit or prev_unit or default_unit)
                    break
            for (name, expected, _, ceiling), (val, unit) in table_totals.items():
                if (val > expected) if ceiling else (val != expected):
                    rule = "超过资源卡的高峰人数" if ceiling else "与资源卡不一致"
                    add_hit(hit("B4", f"{name}|{val}|{expected}",
                                f"表格中“{name}”数量为 {val}{unit}，资源卡为 {expected}：{rule}（R7、R15）"))

        # 3. 显式汇总行（合计/总计/高峰）检查
        for row_idx, row in enumerate(rows):
            row_text = " ".join(row)
            if not SUMMARY_ROW_RE.search(row_text):
                continue
            # 3a. 汇总行内直接点名某资源
            named_hit = False
            for name, expected, units, ceiling, alias_list in card_specs:
                matched_alias = next(
                    (a for a in alias_list if re.search(re.escape(a) + NAME_END, row_text)),
                    None,
                )
                if not matched_alias:
                    continue
                named_hit = True
                target_val: tuple[int, str] | None = None
                for col_i in reversed(qty_cols):
                    if col_i < len(row):
                        target_val = _parse_cell_count(row[col_i], units)
                        if target_val is not None:
                            break
                if target_val is None:
                    found = counts_after(matched_alias, row_text, units, r"[^，,。；;：:\n|]{0,16}?")
                    if found:
                        target_val = (found[0][0], found[0][1])
                if target_val is not None:
                    val, unit = target_val
                    if (val > expected) if ceiling else (val != expected):
                        rule = "超过资源卡的高峰人数" if ceiling else "与资源卡不一致"
                        add_hit(hit("B4", f"{matched_alias}|{val}|{expected}",
                                    f"表格汇总行中“{matched_alias}”为 {val}{unit}，资源卡为 {expected}：{rule}（R7、R15）"))
            # 3b. 全表纵向加总自洽校验（如表末“合计 | 5台”，而上面各行加起来为 3台）
            if not named_hit and sum_cols and _sum_label(row):
                for item in _column_sum_hits(headers, rows, row_idx, sum_cols):
                    add_hit(item)
    return hits


def _labour_table_issue(headers: list[str], rows: list[list[str]]) -> str:
    """一张劳动力表的结构问题；不是劳动力表或没问题时为空。"""
    trade_cols = [i for i, header in enumerate(headers) if "工种" in header]
    header_trades = [header for header in headers
                     if any(term in header for term in VOCAB_PEOPLE if term.endswith("工"))]
    if not trade_cols:
        if len(header_trades) >= 2:
            return f"工种排在表头（{'、'.join(header_trades[:3])}……）：改成一个工种一行，阶段或时段放表头"
        return ""
    lead = trade_cols[0]
    if lead and not all(LEAD_HEADER_RE.fullmatch(header) for header in headers[:lead]):
        return f"工种列在第 {lead + 1} 列：放到第一列（只许序号列在它前面），阶段或时段放表头"
    counted = [i for i, header in enumerate(headers) if i != lead and not LEAD_HEADER_RE.fullmatch(header)
               and sum(_parse_cell_count(row[i], PEOPLE_UNITS) is not None for row in rows if i < len(row)) >= 2]
    if counted and not any(_sum_label(row) in ("合计", "总计") for row in rows):
        return "没有合计行：表末加一行“合计”，逐列加总各阶段人数"
    return ""


def w16_hits(text: str) -> list[dict]:
    """劳动力计划表的结构（2026-12-07 视频调研后用户定方案甲）：评审 AI 按行认工种、按合计行取各阶段总人数，
    工种不在第一列、排进表头或没有合计行，就只能自己拼，容易和正文的高峰人数对不上。只提示。"""
    hits = []
    for number, (headers, rows) in enumerate(_extract_tables(text), 1):
        issue = _labour_table_issue(headers, rows)
        if issue:
            shown = " | ".join(headers)
            shown = shown if len(shown) <= 30 else shown[:30] + "…"
            hits.append(hit("W16", f"labour-table|{number}|{re.split('[（：]', issue)[0]}",
                            f"第 {number} 张表（表头“{shown}”）是劳动力计划表，{issue}。"
                            "评审 AI 按行认工种、按合计行取各阶段人数"))
    return hits


def _duty_roles(resource_card: dict | None) -> tuple[str, ...]:
    """常见管理岗位加资源卡上的岗位；“质量员/质检员”这类拆开认。"""
    names = [str(entry.get("role")) for entry in (resource_card or {}).get("managers") or [] if entry.get("role")]
    return DUTY_ROLES + tuple(part.strip() for name in names for part in re.split(r"[/、,，]", name) if part.strip())


def _names_role(paragraph: str, roles: tuple[str, ...]) -> bool:
    """段里写了哪个岗位负责；“机电工程”里的“电工”不算。"""
    plain = NOT_A_ROLE_RE.sub("", paragraph)
    return any(role in plain for role in roles)


def _openings(paragraphs: list[str]) -> str:
    shown = "、".join(f"「{re.sub(r'[*_]+', '', paragraph)[:12]}…」" for paragraph in paragraphs[:3])
    return shown + ("等" if len(paragraphs) > 3 else "")


def w17_hits(text: str, title: str, resource_card: dict | None) -> list[dict]:
    """措施落到岗位和验收（2026-12-07 用户定 A）：质量、安全、工期、文明施工四项（重点难点项除外），第一段以外
    80 字以上的措施段落，没写由哪个岗位负责、或没写验收标准和控制限值的，每项合并成一条提示。评审 AI 看措施有没有
    责任人、验收标准来判断能不能落地；第一段是总述，归 W7。只提示。"""
    if not MEASURE_ITEM_RE.search(title) or re.search(r"重点|难点", title):
        return []
    roles = _duty_roles(resource_card)
    paragraphs = [line for line in body_lines(text)[1:] if len(line) >= MEASURE_MIN_CHARS]
    no_role = [paragraph for paragraph in paragraphs if not _names_role(paragraph, roles)]
    no_limit = [paragraph for paragraph in paragraphs if not ACCEPTANCE_RE.search(paragraph)]
    parts = ([f"{len(no_role)} 段没写由哪个岗位负责（{_openings(no_role)}）"] if no_role else []) + \
            ([f"{len(no_limit)} 段没写验收标准或控制限值（{_openings(no_limit)}）"] if no_limit else [])
    if not parts:
        return []
    return [hit("W17", "measure-duty",
                f"{len(paragraphs)} 段措施里，{'；'.join(parts)}：每条措施写到谁来做、做到什么程度（数值、允许偏差或规范"
                "条目）、谁检查验收，不写“加强管理”“确保安全”。评审 AI 按责任岗位和验收标准判断措施能不能落地（Q3）")]


def empty_paragraph(paragraph: str, roles: tuple[str, ...]) -> bool:
    """没有数字、岗位和《》引用的长段：只剩表态和泛泛的要求，凑篇幅的多是这种段。"""
    return not (re.search(r"\d", paragraph) or "《" in paragraph or _names_role(paragraph, roles))


def w3_whole_hits(texts: dict[int, str], resource_card: dict | None) -> list[dict]:
    """长篇整份的空话密度（长篇第 4 步，用户定扩展 W3、不加新编号）：逐项 W3 只数套话词，长篇凑字数的段落常常
    不用套话，只是没有数字、岗位和依据。这里报这种段的比例和最多的几项。只提示【推断】。"""
    roles = _duty_roles(resource_card)
    paragraphs = {no: [line for line in body_lines(text) if len(line) >= MEASURE_MIN_CHARS] for no, text in texts.items()}
    empty = {no: [line for line in lines if empty_paragraph(line, roles)] for no, lines in paragraphs.items()}
    total, count = sum(map(len, paragraphs.values())), sum(map(len, empty.values()))
    if count < EMPTY_MIN or count < EMPTY_SHARE * total:
        return []
    worst = sorted((no for no in empty if empty[no]), key=lambda no: (-len(empty[no]), no))[:3]
    shown = "；".join(f"第 {no} 项 {len(empty[no])} 段（{_openings(empty[no])}）" for no in worst)
    return [hit("W3", "whole-empty",
                f"整份 {total} 个 80 字以上的正文段里有 {count} 段（{count / total:.0%}）没有数字、岗位和《》引用，最多的是"
                f"{shown}：换成本项目的部位、数值、责任岗位和依据，写不出就删，长篇不靠空话凑页（Q6【推断】）")]


def _total_duration_days(rule_card: dict, fact_card: dict | None) -> int | None:
    refs = references(rule_card, fact_card)
    days_raw = refs.get("工期")
    if not days_raw:
        return None
    m_days = re.match(r"(\d+)", str(days_raw))
    if not m_days:
        return None
    days = int(m_days.group(1))
    return days if days > 0 else None


def relative_timeline_hits(text: str, rule_card: dict, fact_card: dict | None) -> list[dict]:
    """通用核对正文/表格中出现的相对施工月序、周序、日序是否超出总工期上限（豁免质保/养护/回访期）。"""
    days = _total_duration_days(rule_card, fact_card)
    if days is None:
        return []
    max_months = math.ceil(days / 30) + 1
    max_weeks = math.ceil(days / 7) + 1
    specs = (
        (RELATIVE_MONTH_RE, max_months, "month-over", "个月", "施工月序"),
        (RELATIVE_WEEK_RE, max_weeks, "week-over", "周", "施工周序"),
        (RELATIVE_DAY_RE, days, "day-over", "天", "施工日序"),
    )
    hits: list[dict] = []
    seen: set[str] = set()
    for line in visible_lines(text):
        for pattern, ceiling, code_prefix, unit_label, kind_label in specs:
            for match in pattern.finditer(line):
                prefix = line[max(0, match.start() - 24):match.start()]
                if MONTH_POST_CONTRACT_RE.search(prefix):
                    continue
                hi = int(match.group(2) or match.group(1))
                if hi > ceiling:
                    key = f"{code_prefix}|{hi}|{days}"
                    if key not in seen:
                        seen.add(key)
                        hits.append(hit(
                            "B4",
                            key,
                            f"出现{kind_label}“{match.group(0)}”，超过总工期 {days} 天折算上限（{ceiling}{unit_label}）："
                            "核对进度计划与总工期口径（R15、R22）",
                        ))
    return hits


def month_duration_hits(text: str, rule_card: dict, fact_card: dict | None) -> list[dict]:
    """兼容别名：转调通用相对施工月/周/日序核对 relative_timeline_hits()。"""
    return relative_timeline_hits(text, rule_card, fact_card)


def schedule_table_logic_hits(
    text: str,
    rule_card: dict | None = None,
    fact_card: dict | None = None,
) -> list[dict]:
    """核对进度计划表格（含序号、开始边界、完成边界、紧前工序）的行内、总工期与紧前时序自洽。"""
    days = _total_duration_days(rule_card, fact_card) if rule_card else None
    hits: list[dict] = []
    seen: set[str] = set()
    for headers, rows in _extract_tables(text):
        seq_col = next((i for i, h in enumerate(headers) if re.search(r"序号|编号|代号", h)), None)
        start_col = next((i for i, h in enumerate(headers) if re.search(r"开始(?:边界|时间|日|天)?", h)), None)
        end_col = next((i for i, h in enumerate(headers) if re.search(r"(?:完成|结束)(?:边界|时间|日|天)?", h)), None)
        pred_col = next((i for i, h in enumerate(headers) if re.search(r"紧前", h)), None)
        if None in (seq_col, start_col, end_col, pred_col):
            continue
        parsed_rows: dict[str, tuple[int, int, str]] = {}
        ordered_rows: list[tuple[str, int, int, str]] = []
        for row in rows:
            if max(seq_col, start_col, end_col, pred_col) >= len(row):
                continue
            seq = row[seq_col].strip()
            ms = DAY_CELL_RE.match(row[start_col].strip())
            me = DAY_CELL_RE.match(row[end_col].strip())
            if not seq or not ms or not me:
                continue
            s_day, e_day = int(ms.group(1)), int(me.group(1))
            pred_text = row[pred_col].strip()
            parsed_rows[seq] = (s_day, e_day, pred_text)
            ordered_rows.append((seq, s_day, e_day, pred_text))
        for seq, s_day, e_day, pred_text in ordered_rows:
            if s_day > e_day:
                key = f"schedule-table|{seq}|range"
                if key not in seen:
                    seen.add(key)
                    hits.append(hit("B4", key, f"进度表序号 {seq} 开始边界（第 {s_day} 天）晚于完成边界（第 {e_day} 天）（R15）"))
            if days is not None and e_day > days:
                key = f"schedule-table|{seq}|over-duration"
                if key not in seen:
                    seen.add(key)
                    hits.append(hit("B4", key, f"进度表序号 {seq} 完成边界（第 {e_day} 天）超过总工期 {days} 天（R15、R22）"))
            if not pred_text or pred_text in {"-", "—", "无", "/"}:
                continue
            is_overlap = bool(OVERLAP_PRED_RE.search(pred_text))
            for pred_id in re.findall(r"[A-Za-z]?\d+", pred_text):
                if pred_id not in parsed_rows or pred_id == seq:
                    continue
                p_start, p_end, _ = parsed_rows[pred_id]
                if is_overlap:
                    if p_start >= s_day:
                        key = f"schedule-table|{seq}|{pred_id}"
                        if key not in seen:
                            seen.add(key)
                            hits.append(hit(
                                "B4",
                                key,
                                f"进度表序号 {seq}（第 {s_day} 天开工）标注紧前“{pred_text}”，"
                                f"但紧前序号 {pred_id} 第 {p_start} 天才开始：逻辑倒挂（R15）",
                            ))
                elif p_end > s_day:
                    key = f"schedule-table|{seq}|{pred_id}"
                    if key not in seen:
                        seen.add(key)
                        hits.append(hit(
                            "B4",
                            key,
                            f"进度表序号 {seq}（第 {s_day} 天开工）的紧前序号 {pred_id} 第 {p_end} 天才完成："
                            "紧前未完即开工，须核对或写明搭接关系（R15）",
                        ))
    return hits


def facility_conflict_hits(text: str, others: dict[int, str] | None = None) -> list[dict]:
    """通用核对同一临时设施在同稿或跨章是否同时写成“场外租用/红线外/不设”与“红线内侧/场内搭设”自相矛盾。"""
    chunks = [text, *(others or {}).values()]
    offsite_seen: set[str] = set()
    onsite_evidence: dict[str, str] = {}
    for idx, chunk in enumerate(chunks):
        for line in visible_lines(chunk):
            for sentence in re.split(r"[。！？；\n]", line):
                s = sentence.strip()
                if not s:
                    continue
                for fac in TEMP_FACILITIES:
                    if fac not in s:
                        continue
                    if FACILITY_OFFSITE_RE.search(s):
                        offsite_seen.add(fac)
                    elif idx == 0 and FACILITY_ONSITE_RE.search(s) and not FACILITY_NEG_RE.search(s):
                        onsite_evidence.setdefault(fac, s[:34])
    hits: list[dict] = []
    for fac in TEMP_FACILITIES:
        if fac in offsite_seen and fac in onsite_evidence:
            hits.append(hit(
                "B4",
                f"facility-conflict|{fac}",
                f"临时设施“{fac}”口径前后矛盾：一方面写场外租用/红线外/不设，"
                f"另一方面又写“{onsite_evidence[fac]}”：须统一总平面布置口径（R15）",
            ))
    return hits


def single_crane_group_hits(text: str, resource_card: dict | None, others: dict[int, str] | None = None) -> list[dict]:
    """当资源卡或正文明确仅配 1 台塔吊（不构成群塔）时，拦截后续章节出现“群塔作业/碰撞风险”自相矛盾。"""
    crane_counts = [
        int(entry["count"])
        for entry in (resource_card or {}).get("machinery") or []
        if isinstance(entry, dict)
        and isinstance(entry.get("count"), (int, float))
        and any(word in str(entry.get("name") or "") for word in ("塔吊", "塔式起重机"))
    ]
    is_single = (bool(crane_counts) and sum(crane_counts) == 1) or any(
        SINGLE_CRANE_TEXT_RE.search(chunk)
        for chunk in [text, *(others or {}).values()]
    )
    if not is_single or (crane_counts and sum(crane_counts) >= 2):
        return []
    for line in visible_lines(text):
        for sentence in re.split(r"[。！？；\n]", line):
            if GROUP_CRANE_RE.search(sentence) and not GROUP_CRANE_NEG_RE.search(sentence):
                return [hit(
                    "B4",
                    "single-crane|群塔",
                    f"项目仅配置 1 台塔吊（不构成群塔），但正文出现群塔表述“{sentence.strip()[:28]}”："
                    "删改群塔内容保持前后一致（R7、R15）",
                )]
    return []


def _padded_codes(text: str) -> dict[str, set[str]]:
    """每个字母前缀下出现过的补零编号原文，如 T 前缀下的 "01"、"23"。"""
    found: dict[str, set[str]] = {}
    for line in visible_lines(text):
        for match in PADDED_CODE_RE.finditer(line):
            found.setdefault(match.group(1), set()).add(match.group(2))
    return found


def code_sequence_hits(text: str, others: dict[int, str] | None = None) -> list[dict]:
    """本项成串写了补零代号（T01、T02……）时，从 1 到最大号中间缺的号（R15）。其他项写到的号也算有。"""
    everywhere = _padded_codes("\n".join([text, *(others or {}).values()]))
    hits: list[dict] = []
    for prefix, digits in sorted(_padded_codes(text).items()):
        widths, numbers = {len(d) for d in digits}, {int(d) for d in digits}
        # 只认补零、等宽、从 1 起的一串，C30、Q355 这类强度等级和型号不在其内
        if len(numbers) < CODE_RUN_MIN or len(widths) != 1 or 1 not in numbers or not any(d.startswith("0") for d in digits):
            continue
        width, top = widths.pop(), max(numbers)
        seen = {int(d) for d in everywhere[prefix]}
        missing = [f"{prefix}{n:0{width}d}" for n in range(1, top + 1) if n not in seen]
        if missing and len(missing) * 3 <= top:  # 缺得太多更像零散编号，不是一串
            names = "、".join(missing)
            hits.append(hit("B4", f"code-gap|{prefix}|{names}",
                            f"代号 {prefix}{1:0{width}d}～{prefix}{top:0{width}d} 中缺 {names}：表里漏了工作，或改号没改全（R15）"))
    return hits


def unit_object_hits(text: str) -> list[dict]:
    """计量单位和对象对不上（R15）：带强度等级的混凝土按面积计，钢筋按面积或体积计。垫层、地面、楼板这类本来按面积计的不报。"""
    hits: list[dict] = []
    for line in visible_lines(text):
        for pattern, subject, proper in ((GRADED_CONCRETE_RE, "混凝土", "m³"), (REBAR_RE, "钢筋", "t")):
            for match in pattern.finditer(line):
                if AREA_SUBJECT_RE.search(match.group("between")) or AREA_AFTER_RE.match(line, match.end()):
                    continue
                found = match.group(0)
                hits.append(hit("B4", f"unit-object|{found}",
                                f"“{found}”把{subject}按 {match.group('unit')} 计，计量单位和对象对不上"
                                f"（{subject}一般按 {proper} 计）（R15）"))
    return hits


def _stage_ranges(text: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for line in visible_lines(text):
        for match in STAGE_RANGE_RE.finditer(line):
            # 各种连接号统一记成“～”（长篇写作习惯），稿里写“–”“-”“至”的照样比得上。
            found.setdefault(match.group(1), set()).add(f"第{match.group(2)}～{match.group(3)}日")
    return found


def _node_days(text: str) -> dict[str, set[str]]:
    """一句或一行里只有一个节点号、一个单日序时，记下这个节点在第几日。两个节点同句的分不清，不记。"""
    found: dict[str, set[str]] = {}
    for line in visible_lines(text):
        for sentence in re.split(r"[。；;]", line):
            nodes, days = set(NODE_RE.findall(sentence)), set(SINGLE_DAY_RE.findall(sentence))
            if len(nodes) == 1 and len(days) == 1:
                found.setdefault(f"节点{nodes.pop()}", set()).add(f"第{days.pop()}日")
    return found


def _noise_limits(text: str) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for line in visible_lines(text):
        for sentence in re.split(r"[。；;]", line):
            if NOISE_SKIP_RE.search(sentence):
                continue
            for match in NOISE_LIMIT_RE.finditer(sentence):
                if NOISE_LIMIT_WORDS.search(match.group(2)):
                    found.setdefault(f"{match.group(1)}噪声限值", set()).add(f"{match.group(3)}dB")
    return found


PARAMETER_READERS = (_stage_ranges, _node_days, _noise_limits)


def parameter_conflict_hits(text: str, others: dict[int, str] | None = None) -> list[dict]:
    """同一参数跨章跨表写法不一致（R15）：同名阶段的日区间、同一节点的日序、昼夜噪声限值。"""
    hits: list[dict] = []
    for read in PARAMETER_READERS:
        own = read(text)
        if not own:
            continue
        other_maps = {no: read(other) for no, other in sorted((others or {}).items())}
        for key, values in sorted(own.items()):
            elsewhere = sorted((no, value) for no, found in other_maps.items() for value in found.get(key, ())
                               if value not in values)
            if len(values) < 2 and not elsewhere:
                continue
            where = "，".join(f"第 {no} 项写 {value}" for no, value in elsewhere) or "本项前后不一致"
            distinct = sorted(values | {value for _, value in elsewhere})
            hits.append(hit("B4", f"param-conflict|{key}|{'|'.join(distinct)}",
                            f"{key}本项写 {'、'.join(sorted(values))}，{where}：统一口径（R15）"))
    return hits


def b4_hits(text: str, inputs: dict, others: dict[int, str], project_dir: Path | None = None) -> list[dict]:
    """数值与选型一致（R7、R15、R22）：工期、开工竣工日期、相对月/周/日序、人数台数、机械规格型号、单塔/群塔与临设场内外口径一致、物资数量、表格汇总与进度表紧前逻辑、代号断号、计量单位与对象、同一参数跨章一致。可能误报，人工复核后可说明理由放行。"""
    body = prose(text)
    facts = {fact["id"]: fact for fact in (inputs["fact_card"] or {}).get("facts") or []
             if isinstance(fact, dict) and fact.get("id")}
    raw_hits = (b4_value_hits(body, inputs["rule_card"], inputs["fact_card"], others)
                + resource_count_hits(body, inputs["resource_card"])
                + material_hits(body, inputs["resource_card"], facts)
                + machinery_model_hits(text, inputs["resource_card"])
                + table_b4_hits(text, inputs["rule_card"], inputs["fact_card"], inputs["resource_card"])
                + relative_timeline_hits(text, inputs["rule_card"], inputs["fact_card"])
                + schedule_table_logic_hits(text, inputs["rule_card"], inputs["fact_card"])
                + facility_conflict_hits(text, others)
                + single_crane_group_hits(text, inputs["resource_card"], others)
                + code_sequence_hits(text, others)
                + unit_object_hits(text)
                + parameter_conflict_hits(text, others))
    plan, _ = _load_schedule_plan(project_dir)
    if plan is not None:
        refs = references(inputs["rule_card"], inputs["fact_card"])
        for days in sorted(set(schedule_values(body))):
            if str(days) != str(plan.days) and str(days) == refs.get("工期", str(days)):
                raw_hits.append(hit("B4", f"schedule-plan|draft-工期|{days}|{plan.days}",
                                    f"正文总工期写作 {days} 天，{SCHEDULE_PLAN_FILE} 为 {plan.days} 天（R15、R22）"))
    deduped: list[dict] = []
    seen_matches: set[str] = set()
    for item in raw_hits:
        if item["match"] not in seen_matches:
            seen_matches.add(item["match"])
            deduped.append(item)
    return deduped


def card_names(resource_card: dict | None) -> set[str]:
    card = resource_card or {}
    names = {entry.get(key) for section, key in (("managers", "role"), ("machinery", "name"), ("labor", "trade"))
             for entry in card.get(section) or [] if isinstance(entry, dict)}
    return {alias for name in names if isinstance(name, str) and name for alias in aliases(name)}


def on_card(word: str, names: set[str]) -> bool:
    return any(word in name or name in word for name in names)


def b10_hits(text: str, resource_card: dict | None) -> list[dict]:
    """资源卡里没有的岗位、工种、机械写了人数台数（R7）。只认名称紧跟数量，套在更长名称里的不重复报。"""
    names, found = card_names(resource_card), []
    for vocab, units in ((VOCAB_PEOPLE, PEOPLE_UNITS), (VOCAB_MACHINES, MACHINE_UNITS)):
        for word in vocab:
            found += [(span, word, value, unit) for value, unit, span in counts_after(word, prose(text), units, "[各共约计]{0,2}")
                      if not on_card(word, names)]
    inner = {index for index, (span, *_) in enumerate(found)
             for other, *_ in found if other != span and other[0] <= span[0] and span[1] <= other[1]}
    return [hit("B10", f"{word}|{value}", f"“{word}”写了 {value}{unit}，资源卡里没有：只写资源卡里有的（R7）。"
                "确实要投入的，先补公司资料、重新确认资源卡和大纲")
            for index, (_, word, value, unit) in enumerate(found) if index not in inner]


def clause_value(text: str) -> tuple[list[tuple[str, str]], tuple[str, str] | None]:
    """★条款里能在正文核对的值：数字＋单位；没有数字时取"关键词：短语"（如质量标准：合格），正文须有一句
    同时写到关键词和短语，叫法照条款原文。"""
    numbers = [token for token in number_tokens(text) if token[1] not in {"年", "月", "日"}]
    if numbers:
        return numbers, None
    m = CLAUSE_VALUE.match(text)
    if not m or re.search(r"\d", m.group(2)):
        return [], None
    key, value = CLAUSE_NUMBER.sub("", m.group(1)).strip(), CHECKBOX_MARKS.sub("", m.group(2)).strip()
    return [], ((key, value) if key and value else None)


def b9_hits(text: str, clauses: list[dict]) -> list[dict]:
    """落在本项的★条款和实质性要求，正文里写出条款原文的值（R5）；登记了关键词的，每个关键词都要写到。
    招标指定的内容（重点难点、危大清单）只按关键词核对：原文里的序号、运距这类数字不是要照抄的值。格式条款
    （format: true）的纸张、行距、页边距、字号由锁定格式和版式校验核对，也只按关键词。不出现报价的条款（含报价
    用语，price_clause）不要求照抄：照抄就写出了“投标报价”，B13 阻断；它由 B13 扫描核对。不能放行。"""
    visible = "\n".join(visible_lines(text))
    draft_numbers, hits = set(number_tokens(visible)), []
    for clause in clauses:
        label = f"{clause.get('id')}“{str(clause.get('text') or '')[:30]}”"
        hits += [hit("B9", f"{clause.get('id')}|{word}", f"{label}要求写到的“{word}”在本项正文里没有：照招标文件的叫法写（R5、R15）")
                 for word in clause_keywords(clause) if word not in visible and not PRICE_TERM.search(word)]
        if not clause_values_in_text(clause) or price_clause(clause):
            continue
        numbers, phrase = clause_value(str(clause.get("text") or ""))
        hits += [hit("B9", f"{clause.get('id')}|{number}{unit}", f"{label}的“{number}{unit}”在本项正文里没有：照条款原文写（R5）")
                 for number, unit in numbers if (number, unit) not in draft_numbers]
        if phrase and not any(phrase[1] in sentence and phrase[0] in sentence
                              for sentence in re.split(r"[。；;\n]", visible)):
            hits.append(hit("B9", f"{clause.get('id')}|{phrase[1]}", f"{label}：正文里没有一句同时写到“{phrase[0]}”"
                            f"和“{phrase[1]}”，照条款原文的叫法写（R5、R15）"))
    return hits


def price_clause(clause: dict) -> bool:
    """条款原文带报价用语的（“未出现投标报价：商务及技术文件中未出现有关投标报价的内容”）。B9 要求照抄条款原文，
    B13 又不许正文出现报价用语，两条门禁互相卡死（v1.1 第 6 步回归）；这类条款交给 B13 核对。"""
    return bool(PRICE_TERM.search(str(clause.get("text") or "")))


def b9_manual(clauses: list[dict]) -> list[str]:
    """正文里比对不了的条款：没有数值、标准和关键词的留给阶段 7 人工核对；格式条款、不出现报价的条款说明去哪里核对。"""
    lines = []
    for clause in clauses:
        label = f"{clause.get('id')}“{str(clause.get('text') or '')[:30]}”"
        if is_format_clause(clause):
            lines.append(f"{label}是格式条款：版面数值不在正文里比对，由锁定格式和阶段 6 版式校验核对")
        elif price_clause(clause):
            lines.append(f"{label}是不出现报价的要求：正文不照抄（照抄就有报价用语），由 B13 扫描报价用语和金额核对")
        elif not clause_keywords(clause) and clause_value(str(clause.get("text") or "")) == ([], None):
            lines.append(f"{label}没有可比对的数值或标准：落点由阶段 7 人工核对（B12）")
    return lines


def b9_landing_hits(rule_card: dict, items: dict[int, dict]) -> list[dict]:
    """B9（整份）：去处为施组的每一条强制条款都落在某一项；去处为提交前清单的在阶段 8 核对（决策 4c-4A）。"""
    landed = {ref for item in items.values() for ref in item.get("mandatory") or []}
    return [hit("B9", f"unlanded|{clause.get('id')}", f"{clause.get('id')}“{str(clause.get('text') or '')[:30]}”没有落在任何一项（R5）")
            for clause in scoped_clauses(rule_card, TECH_SCOPE) if clause.get("id") not in landed]


def b11_hits(text: str, no: int, matrix: dict) -> list[dict]:
    """大纲把实施、进度或组织落在本项的，正文里要写到（R13）。标题也算。"""
    visible = "\n".join(visible_lines(text))
    coverage = matrix.get("coverage") or {}
    return [hit("B11", aspect, f"大纲把“{aspect}”落在本项，正文里没写到（{'、'.join(ASPECT_WORDS[aspect][:3])}等）（R13）")
            for aspect in COVERAGE_ASPECTS if no in ((coverage.get(aspect) or {}).get("items") or [])
            and not any(word in visible for word in ASPECT_WORDS[aspect])]


def w1_hits(text: str, item: dict, cited: list[dict]) -> list[dict]:
    """矩阵引用的事实，正文里真用上了几条（Q3、Q4）。少于 2 条（写了原因的按引用数）报警。"""
    flat = "\n".join(visible_lines(text))
    used = [fact for fact in cited if fact_used(fact, flat)]
    needed = min(2, len(cited)) if str(item.get("facts_note") or "").strip() else 2
    if len(used) >= needed:
        return []
    unused = "、".join(str(fact.get("id")) for fact in cited if fact not in used) or "无"
    return [hit("W1", "facts-used", f"正文只用上了 {len(used)} 条项目事实（矩阵引用的 {unused} 没写进正文）（Q3、Q4）")]
