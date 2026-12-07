"""Calculate an activity-on-arrow construction schedule.

INPUT: a confirmed schedule JSON with numbered event pairs and calendar-day durations, and optional
       weather_allowances (不利天气与环境因素测算, 2026-12-07 用户定 A).
OUTPUT: shared earliest/latest event times and drawing data for both schedule charts; the validated
        weather allowances (factor, day window, impact days, how the plan absorbs them, method and source).
POS: data validation and critical-path calculation for render_schedule.py; the weather allowances are also
     read by consistency_gates (W14). Impact days are the writer's estimate, the script only checks that each
     one is sourced and actually absorbed by the plan.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path


@dataclass(frozen=True)
class Activity:
    start: int
    end: int
    days: int
    code: str = ""
    name: str = ""

    @property
    def dummy(self) -> bool:
        return self.days == 0


@dataclass(frozen=True)
class Shutdown:
    start: int
    end: int
    name: str


# 按季节和时期分：冬期低温、冰冻、暴雪，汛期降雨，暴风、台风，盛夏高温，以及雾霾预警、考试静默、长假、农忙这类环境限制
# 雷暴 2026-12-07 视频调研后加（用户定方案甲）：夏秋雷雨季停室外用电和高处作业，和降雨分开测
WEATHER_FACTORS = ("低温", "冰冻", "暴雪", "降雨", "汛期", "暴风", "台风", "雷暴", "高温", "重污染预警", "考试静默",
                   "节假日", "农忙", "其他")
# 停工区间：在 shutdowns 里登记成停工；计入工序：受影响工作的持续时间里已含；工期储备：计划里有专门的储备工作
WEATHER_HANDLING = ("停工区间", "计入工序", "工期储备")


@dataclass(frozen=True)
class WeatherAllowance:
    factor: str
    start_day: int
    end_day: int
    days: int
    handling: str
    activities: tuple[str, ...]
    method: str
    source: str


@dataclass(frozen=True)
class Plan:
    title: str
    start_date: date | None
    days: int
    activities: list[Activity]
    earliest: dict[int, int]
    latest: dict[int, int]
    milestones: list[tuple[int, str]]
    shutdowns: list[Shutdown]
    weather: list[WeatherAllowance] = field(default_factory=list)

    def finish(self, activity: Activity) -> int:
        return self.earliest[activity.start] + activity.days

    def critical(self, activity: Activity) -> bool:
        return self.finish(activity) == self.latest[activity.end]

    def free_float(self, activity: Activity) -> int:
        return self.earliest[activity.end] - self.finish(activity)


def rows(data: dict, key: str) -> list[dict]:
    result = data.get(key, [])
    if not isinstance(result, list) or any(not isinstance(row, dict) for row in result):
        raise ValueError(f"{key} 须为对象列表")
    return result


def integer(data: dict, key: str, minimum: int = 1) -> int:
    result = data.get(key)
    if type(result) is not int or result < minimum:
        raise ValueError(f"{key} 须为不小于 {minimum} 的整数")
    return result


def label(data: dict, key: str) -> str:
    result = data.get(key)
    if not isinstance(result, str) or not result.strip() or len(result.splitlines()) != 1:
        raise ValueError(f"{key} 须为非空单行文字")
    if any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF or char in "\ufffe\uffff" for char in result):
        raise ValueError(f"{key} 含有无法写入图件的字符")
    return result.strip()


def event_times(activities: list[Activity]) -> tuple[dict[int, int], dict[int, int]]:
    outgoing, incoming = {}, {}
    for activity in activities:
        outgoing.setdefault(activity.start, []).append(activity)
        incoming.setdefault(activity.end, []).append(activity)
    events = sorted(incoming.keys() | outgoing.keys())
    if (outgoing.keys() - incoming.keys() != {events[0]}
            or incoming.keys() - outgoing.keys() != {events[-1]}):
        raise ValueError("双代号网络须有唯一的起点和终点，所有工作须连入同一个网络")

    # 起点编号小于终点编号，因此按编号正推、倒推即可覆盖全部路径。
    earliest = {events[0]: 0}
    for event in events[1:]:
        earliest[event] = max(earliest[arc.start] + arc.days for arc in incoming[event])
    latest = {events[-1]: earliest[events[-1]]}
    for event in reversed(events[:-1]):
        latest[event] = min(latest[arc.end] - arc.days for arc in outgoing[event])
    return earliest, latest


def parse_plan(data: object) -> Plan:
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("进度计划 schema_version 须为 1")
    title, days = label(data, "project_name"), integer(data, "duration_days")
    start_date = None
    if data.get("start_date") is not None:
        value = label(data, "start_date")
        try:
            start_date = date.fromisoformat(value)
            if start_date.isoformat() != value:
                raise ValueError
            # 工期按含开工当天计算，终点坐标是竣工日末的边界。
            start_date + timedelta(days=days)
        except (ValueError, OverflowError):
            raise ValueError("start_date 须为 YYYY-MM-DD，且计划日期须在有效范围") from None

    activities, pairs, codes = [], set(), set()
    for row in rows(data, "activities"):
        start, end = integer(row, "from"), integer(row, "to")
        if start >= end or (start, end) in pairs:
            raise ValueError(f"工作 {start}→{end} 的起终点须递增，且节点对不得重复")
        pairs.add((start, end))
        duration = integer(row, "days", 0)
        if duration == 0:
            if "id" in row or "name" in row:
                raise ValueError(f"虚工作 {start}→{end} 仅登记节点和 0 天工期")
            activities.append(Activity(start, end, duration))
            continue
        code, name = label(row, "id"), label(row, "name")
        if code in codes:
            raise ValueError(f"工作编号重复：{code}")
        codes.add(code)
        activities.append(Activity(start, end, duration, code, name))
    if not codes:
        raise ValueError("至少登记一项工期大于 0 的实工作")

    earliest, latest = event_times(activities)
    if max(earliest.values()) != days:
        raise ValueError(f"网络计算工期 {max(earliest.values())} 天，与计划工期 {days} 天不一致")
    milestones, milestone_events = [], set()
    for row in rows(data, "milestones"):
        event = integer(row, "event")
        if event not in earliest or event in milestone_events:
            raise ValueError(f"里程碑节点不存在或重复：{event}")
        milestone_events.add(event)
        milestones.append((event, label(row, "name")))
    shutdowns = []
    for row in rows(data, "shutdowns"):
        start = integer(row, "start_day") - 1
        end = start + integer(row, "days")
        if end > days:
            raise ValueError("停工区间超出计划工期")
        shutdowns.append(Shutdown(start, end, label(row, "name")))
    shutdowns.sort(key=lambda item: item.start)
    if any(a.end > b.start for a, b in zip(shutdowns, shutdowns[1:])):
        raise ValueError("停工区间重叠")
    plan = Plan(title, start_date, days, activities, earliest, latest,
                sorted(milestones, key=lambda item: (earliest[item[0]], item[0])), shutdowns)
    return replace(plan, weather=parse_weather(data, plan))


def weather_row(row: dict, plan: Plan) -> WeatherAllowance:
    factor, handling = label(row, "factor"), label(row, "handling")
    if factor not in WEATHER_FACTORS:
        raise ValueError(f"不利因素 factor 须为{'、'.join(WEATHER_FACTORS)}之一：{factor}")
    if handling not in WEATHER_HANDLING:
        raise ValueError(f"{factor} 的 handling 须为{'、'.join(WEATHER_HANDLING)}之一：{handling}")
    # 影响天数可以是 0：测过、但不影响工期（如短假轮休不停工），照样登记，测算表里写清怎么安排
    start_day, end_day, days = integer(row, "start_day"), integer(row, "end_day"), integer(row, "days", minimum=0)
    if end_day < start_day or end_day > plan.days:
        raise ValueError(f"{factor} 的时段第 {start_day}–{end_day} 日须在计划工期 {plan.days} 天内")
    if days > end_day - start_day + 1:
        raise ValueError(f"{factor} 影响 {days} 天，超过时段第 {start_day}–{end_day} 日的天数")
    codes = row.get("activities", [])
    if not isinstance(codes, list) or any(not isinstance(code, str) for code in codes):
        raise ValueError(f"{factor} 的 activities 须为工作编号列表")
    known = {activity.code: activity for activity in plan.activities if activity.code}
    if unknown := [code for code in codes if code not in known]:
        raise ValueError(f"{factor} 写的工作不在计划里：{'、'.join(unknown)}")
    if handling != "停工区间" and not codes:
        raise ValueError(f"{factor} 按{handling}消化，须写明是哪些工作")
    method, source = label(row, "method"), label(row, "source")
    # 气候数据只认能回查的链接；查不到时写明【推断】，不许编一个像真的数
    if not source.startswith(("http://", "https://")) and "【推断】" not in source:
        raise ValueError(f"{factor} 的 source 须为可回查的链接，查不到时写明【推断】")
    # 放假日期以国务院办公厅当年的节假日安排通知为准（2026-12-07 用户要求），当年通知没发时按往年规律推并写明【推断】
    if factor == "节假日" and "gov.cn" not in source and "【推断】" not in source:
        raise ValueError("节假日的 source 须为中国政府网上国务院办公厅当年节假日安排通知的链接，通知未发布时写明【推断】")
    return WeatherAllowance(factor, start_day, end_day, days, handling, tuple(codes), method, source)


def absorbed_issue(entry: WeatherAllowance, plan: Plan) -> str:
    """影响天数有没有真的落进计划：停工区间要有停工，计入工序要和时段重叠，工期储备要有那么多天。"""
    window = (entry.start_day - 1, entry.end_day)  # 换成和 Shutdown 一样的半开区间
    if entry.handling == "停工区间":
        stopped = sum(max(0, min(item.end, window[1]) - max(item.start, window[0])) for item in plan.shutdowns)
        if stopped < entry.days:
            return f"{entry.factor} 按停工区间消化 {entry.days} 天，时段内 shutdowns 只登记了 {stopped} 天"
        return ""
    chosen = [activity for activity in plan.activities if activity.code in entry.activities]
    if entry.handling == "工期储备":
        reserve = sum(activity.days for activity in chosen)
        return "" if reserve >= entry.days else f"{entry.factor} 按工期储备消化 {entry.days} 天，所列储备工作只有 {reserve} 天"
    outside = [activity.code for activity in chosen
               if plan.finish(activity) <= window[0] or plan.earliest[activity.start] >= window[1]]
    return f"{entry.factor} 计入的工作 {'、'.join(outside)} 不在第 {entry.start_day}–{entry.end_day} 日内" if outside else ""


def parse_weather(data: dict, plan: Plan) -> list[WeatherAllowance]:
    entries = [weather_row(row, plan) for row in rows(data, "weather_allowances")]
    for entry in entries:
        if issue := absorbed_issue(entry, plan):
            raise ValueError(issue)
    reserves: dict[tuple[str, ...], int] = {}
    for entry in entries:
        if entry.handling == "工期储备":
            reserves[entry.activities] = reserves.get(entry.activities, 0) + entry.days
    for codes, total in reserves.items():
        # 几条都记到同一组储备工作上时，合计也不能超过储备天数
        capacity = sum(activity.days for activity in plan.activities if activity.code in codes)
        if total > capacity:
            raise ValueError(f"记到储备工作 {'、'.join(codes)} 上的影响合计 {total} 天，超过储备 {capacity} 天")
    return entries


def load_plan(path: Path) -> Plan:
    return parse_plan(json.loads(path.read_text(encoding="utf-8-sig")))
