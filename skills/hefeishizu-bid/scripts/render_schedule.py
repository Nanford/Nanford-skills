"""Render two construction schedule charts from one confirmed plan.

INPUT: schedule-plan JSON, output directory and optional font, grayscale or Gantt date columns.
OUTPUT: double-code time-scaled network and Gantt chart as SVG, with optional matching PNG for Word. Colours
        (长篇第 3 步): critical work red, other work dark green on both charts, milestones navy, shutdown bands
        pale yellow on the coloured Gantt chart; grayscale with --monochrome. Day ranges are written 第 X～Y 天.
POS: deterministic stage-5 drawing tool, used before visual review and DOCX assembly.
"""

from __future__ import annotations

import argparse
import math
import os
from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from xml.etree.ElementTree import Element, ElementTree, SubElement

from PIL import Image, ImageDraw, ImageFont

from schedule_plan import Activity, Plan, load_plan


NETWORK = "双代号时标网络图"
GANTT = "进度计划横道图"
WHITE, INK, MUTED = "#FFFFFF", "#202020", "#575757"
GRID, BORDER, SHADE = "#E8E8E8", "#CACACA", "#F5F5F5"
# 长篇配色（第 3 步，用户定红绿蓝）：关键工作红、非关键工作墨绿、里程碑深蓝，彩色横道图的停工带浅黄。
RED, GREEN, NAVY = "#C00000", "#2F6B3A", "#1F4E79"
BAND = "#FFF4CC"
LINK = "#8B8B8B"


def find_font(path: Path | None) -> Path:
    if path:
        return path
    windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = (
        windows_fonts / "simsun.ttc",
        Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ValueError("未找到可用的中文字体，请通过 --font 指定宋体或兼容中文字体文件")


@lru_cache(maxsize=32)
def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def svg_number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


class Drawing:
    """两种格式共用坐标、形状及文字。PNG 用本机字体，SVG 保留可检索文字和矢量图形。"""

    def __init__(self, width: int, height: int, family: str):
        self.image = Image.new("RGB", (width, height), WHITE)
        self.pixels = ImageDraw.Draw(self.image)
        self.svg = Element("svg", {
            "xmlns": "http://www.w3.org/2000/svg", "viewBox": f"0 0 {width} {height}",
            "width": str(width), "height": str(height), "role": "img",
            "font-family": f"'{family}', 'SimSun', 'Songti SC', 'Noto Serif CJK SC', serif",
        })
        self.rectangle((0, 0, width, height), WHITE)

    def element(self, kind: str, **values: float | str) -> Element:
        return SubElement(self.svg, kind, {
            key.replace("_", "-"): value if isinstance(value, str) else svg_number(value)
            for key, value in values.items()
        })

    def line(self, points, fill, width=1) -> None:
        self.pixels.line(points, fill=fill, width=width)
        if isinstance(points[0], (int, float)):
            x1, y1, x2, y2 = points
            self.element("line", x1=x1, y1=y1, x2=x2, y2=y2, stroke=fill, stroke_width=width)
        else:
            self.element("polyline", points=" ".join(f"{svg_number(x)},{svg_number(y)}" for x, y in points),
                         fill="none", stroke=fill, stroke_width=width)

    def rectangle(self, bounds, fill) -> None:
        self.pixels.rectangle(bounds, fill=fill)
        x1, y1, x2, y2 = bounds
        self.element("rect", x=x1, y=y1, width=x2 - x1, height=y2 - y1, fill=fill)

    def ellipse(self, bounds, fill, outline, width=1) -> None:
        self.pixels.ellipse(bounds, fill=fill, outline=outline, width=width)
        x1, y1, x2, y2 = bounds
        self.element("ellipse", cx=(x1 + x2) / 2, cy=(y1 + y2) / 2, rx=(x2 - x1) / 2, ry=(y2 - y1) / 2,
                     fill=fill, stroke=outline, stroke_width=width)

    def polygon(self, points, fill) -> None:
        self.pixels.polygon(points, fill=fill)
        self.element("polygon", points=" ".join(f"{svg_number(x)},{svg_number(y)}" for x, y in points), fill=fill)

    def text(self, x, y, text, text_font, fill, anchor, bold, halo) -> None:
        stroke_fill = WHITE if halo else fill
        self.pixels.text((x, y), text, font=text_font, fill=fill, anchor=anchor,
                         stroke_width=int(bold or halo), stroke_fill=stroke_fill)
        alignment = {"l": "start", "m": "middle", "r": "end"}
        attributes = {"stroke": stroke_fill, "stroke_width": 1, "paint_order": "stroke fill"} if bold or halo else {}
        self.element("text", x=x, y=y, font_size=text_font.size, fill=fill, text_anchor=alignment[anchor[0]],
                     dominant_baseline="central", **attributes).text = text


class Chart:
    def __init__(self, plan: Plan, font_path: Path, left: int, height: int, mono: bool):
        self.plan, self.font_path = plan, font_path
        self.left, self.right = left, left + 1460
        self.width = self.right + 92  # 留给右端窄条的持续时间标注。
        self.draw = Drawing(self.width, height, font(font_path, 22).getname()[0])
        self.mono = mono
        self.critical = INK if mono else RED
        self.parallel = MUTED if mono else GREEN
        self.milestone = INK if mono else NAVY

    def x(self, day: int) -> float:
        return self.left + (self.right - self.left) * day / self.plan.days

    def width_of(self, text: str, size: int) -> float:
        return font(self.font_path, size).getlength(text)

    def text(self, x, y, text, size=22, fill=INK, anchor="lm", bold=False, halo=False):
        self.draw.text(x, y, text, font(self.font_path, size), fill, anchor, bold, halo)

    def title(self, title: str) -> None:
        full = f"{self.plan.title}　{title}"
        self.draw.element("title").text = full
        size = min(39, int(39 * (self.width - 56) / self.width_of(full, 39)))
        if size < 22:
            raise ValueError("项目名称过长，请使用已确认的图题简称")
        self.text(30, 41, full, size, bold=True)
        parts = [f"计划总工期 {self.plan.days} 日历天"]
        if self.plan.start_date:
            finish = self.plan.start_date + timedelta(days=self.plan.days - 1)
            parts.append(f"{self.plan.start_date:%Y-%m-%d} 开工　{finish:%Y-%m-%d} 竣工")
        parts.append("关键线路以粗线表示" if self.mono else "关键线路以红色表示")
        self.text(30, 82, "　｜　".join(parts), 22, MUTED)

    def axis(self, top: int, bottom: int, network: bool) -> None:
        header, body_top = 28, top + (54 if network else 28)
        self.draw.rectangle((self.left, top, self.right, top + header), fill="#EFEFEF")
        # 月界线按实际日期定位，未确认开工日期时用序日分段。
        for a, b, title in axis_periods(self.plan):
            x1, x2 = self.x(a), self.x(b)
            self.draw.line((x1, top, x1, bottom), fill=BORDER, width=2)
            if x2 - x1 < self.width_of(title, 18) + 8 and title.endswith("月"):
                title = title.split("年")[-1]
            if x2 - x1 >= self.width_of(title, 18) + 4:
                self.text((x1 + x2) / 2, top + header / 2, title, 18, anchor="mm")
            if network and a and x2 - x1 > 33:
                self.text(x1 + 5, top + 41, str(a + 1), 17, MUTED)
        for day in range(tick_step(self.plan.days), self.plan.days, tick_step(self.plan.days)):
            x = self.x(day)
            self.draw.line((x, body_top, x, bottom), fill=GRID)
        for shutdown in self.plan.shutdowns:
            x1, x2 = self.x(shutdown.start), self.x(shutdown.end)
            self.draw.rectangle((x1, body_top + 1, x2, bottom), fill="#EBEBEB" if self.mono or network else BAND)
        for y in (top, top + header, body_top):
            self.draw.line((self.left, y, self.right, y), fill=BORDER, width=2)
        self.draw.line((self.right, top, self.right, bottom), fill=BORDER, width=2)
        if network:
            self.text(self.left - 14, top + 41, "序日", 18, MUTED, "rm")
            self.text(self.left + 5, top + 41, "1", 17, MUTED)

    def shutdown_note(self, y: int, network: bool = False) -> None:
        for item in self.plan.shutdowns:
            self.draw.rectangle((30, y - 7, 45, y + 7), fill="#EBEBEB" if self.mono or network else BAND)
            self.text(55, y, f"{item.name}（第{item.start + 1}～{item.end}天，计入日历工期）", 20, MUTED)
            y += 27


def axis_periods(plan: Plan):
    if not plan.start_date:
        step = max(1, math.ceil(plan.days / 300)) * 30 if plan.days > 30 else max(1, math.ceil(plan.days / 6))
        for start in range(0, plan.days, step):
            end = min(start + step, plan.days)
            yield start, end, f"第{start + 1}～{end}天" if end > start + 1 else f"第{end}天"
        return
    start = plan.start_date
    month_step = 1 if plan.days <= 440 else 3 if plan.days <= 1250 else 12
    offset = 0
    while offset < plan.days:
        current = start + timedelta(days=offset)
        month_index = current.year * 12 + current.month - 1
        next_year, next_month = divmod(month_index - (current.month - 1) % month_step + month_step, 12)
        if next_year > 9999:
            end = plan.days
        else:
            end = min((date(next_year, next_month + 1, 1) - start).days, plan.days)
        title = f"{current.year}年{current.month}月"
        if month_step == 3:
            title = f"{current.year}年{(current.month + 2) // 3}季度"
        elif month_step == 12:
            title = f"{current.year}年"
        yield offset, end, title
        offset = end


def tick_step(days: int) -> int:
    return 1 if days <= 35 else 7 * math.ceil(days / 245)


def reserve(lanes: list[list[tuple[float, float]]], left: float, right: float) -> int:
    """先用已有行，横向相交的箭线、文字或里程碑标签各占不同的行。"""
    for number, row in enumerate(lanes):
        if all(right <= start or end <= left for start, end in row):
            row.append((left, right))
            return number
    lanes.append([(left, right)])
    return len(lanes) - 1


def color_legend(chart: Chart, x: int, y: int, color: str, label: str, weight: int = 5) -> int:
    chart.draw.line((x, y, x + 32, y), fill=color, width=weight)
    chart.text(x + 42, y, label, 20)
    return x + 42 + math.ceil(chart.width_of(label, 20)) + 42


def activity_dates(plan: Plan, activity: Activity) -> tuple[str, str]:
    """Convert the inclusive calendar window from the same offsets used to draw the bar."""
    start = plan.earliest[activity.start]
    end = plan.finish(activity) - 1
    if plan.start_date is None:
        return f"第{start + 1}天", f"第{end + 1}天"
    return ((plan.start_date + timedelta(days=start)).isoformat(),
            (plan.start_date + timedelta(days=end)).isoformat())


def draw_gantt(plan: Plan, font_path: Path, mono: bool, *, details: bool = False) -> Drawing:
    jobs = [a for a in plan.activities if not a.dummy]
    if details:
        jobs.sort(key=lambda a: (plan.earliest[a.start], not plan.critical(a)))
    else:
        jobs.sort(key=lambda a: not plan.critical(a))
    labels = [f"{a.code}  {a.name}" for a in jobs]
    label_width = max(font(font_path, 22).getlength(text) for text in labels)
    if label_width > 750:
        raise ValueError("横道图工作名称过长，请使用可追溯的简称")
    name_edge = max(295, math.ceil(label_width) + 64)
    details_edges = (name_edge, name_edge + 110, name_edge + 244, name_edge + 378)
    left = details_edges[-1] if details else name_edge
    row_height, header_top = 37, 118
    top = header_top + 28
    bottom = top + row_height * len(jobs)
    # 里程碑的文字和序日留在时间轴下方，密集时错行排放。
    probe = Chart(plan, font_path, left, 1, mono)
    milestones, lanes = [], []
    for event, name in plan.milestones:
        day = plan.earliest[event]
        x = probe.x(day)
        half = max(probe.width_of(name, 19), probe.width_of(f"第{day}天", 17), 48) / 2 + 9
        if half > (probe.right - probe.left) / 2:
            raise ValueError("横道图里程碑名称超出版面宽度")
        center = max(probe.left + half, min(x, probe.width - 18 - half))
        lane = reserve(lanes, center - half, center + half)
        milestones.append((x, center, lane, day, name))
    legend_y = bottom + (55 + 49 * len(lanes) if lanes else 40)
    chart = Chart(plan, font_path, left, legend_y + 37 + 27 * len(plan.shutdowns), mono)
    chart.title(GANTT)
    for index in range(1, len(jobs), 2):
        y = top + index * row_height
        chart.draw.rectangle((22, y, chart.right, y + row_height - 1), fill=SHADE)
    chart.axis(header_top, bottom, network=False)
    split = sum(plan.critical(a) for a in jobs)
    if not details and 0 < split < len(jobs):
        y = top + split * row_height
        chart.draw.line((22, y, chart.right, y), fill=BORDER)
    if details:
        chart.draw.rectangle((22, header_top, left, top), fill="#EFEFEF")
        for x in (22, *details_edges):
            chart.draw.line((x, header_top, x, bottom), fill=BORDER)
        for y in (header_top, top, bottom):
            chart.draw.line((22, y, left, y), fill=BORDER)
        chart.text(32, header_top + 14, "工作编号及名称", 19, bold=True)
        centers = [(x1 + x2) / 2 for x1, x2 in zip(details_edges, details_edges[1:])]
        for center, title in zip(centers, ("工期（天）", "计划开始", "计划完成")):
            chart.text(center, header_top + 14, title, 19, anchor="mm", bold=True)
    for index, (activity, label) in enumerate(zip(jobs, labels)):
        y = top + (index + 0.5) * row_height
        critical = plan.critical(activity)
        x1, x2 = chart.x(plan.earliest[activity.start]), chart.x(plan.finish(activity))
        depth = 9 if critical or not mono else 5
        chart.text(30, y, label, bold=details and critical)
        chart.draw.rectangle((x1, y - depth, x2, y + depth),
                             fill=chart.critical if critical else chart.parallel)
        if details:
            for center, value in zip(centers, (str(activity.days), *activity_dates(plan, activity))):
                chart.text(center, y, value, 19, anchor="mm")
        else:
            chart.text(x2 + 7, y, f"{activity.days}天", 18)
    if milestones:
        y = bottom + 19
        chart.text(30, y, "里程碑", 22)
        chart.draw.line((left, y, chart.right, y), fill=BORDER, width=2)
        for x, center, lane, day, name in milestones:
            text_y = y + 25 + 49 * lane
            if abs(x - center) > 3 or lane:
                chart.draw.line((x, y, center, text_y - 9), fill=BORDER)
        for x, center, lane, day, name in milestones:
            text_y = y + 25 + 49 * lane
            chart.draw.polygon(((x, y - 7), (x + 7, y), (x, y + 7), (x - 7, y)), fill=chart.milestone)
            chart.text(center, text_y, f"第{day}天" if day else "开工日", 17, MUTED, "mm")
            chart.text(center, text_y + 21, name, 19, anchor="mm")
    x = color_legend(chart, left, legend_y, chart.critical, "关键工作（关键线路）", 9)
    x = color_legend(chart, x, legend_y, chart.parallel, "非关键工作")
    if milestones:
        chart.draw.polygon(((x + 12, legend_y - 7), (x + 19, legend_y),
                            (x + 12, legend_y + 7), (x + 5, legend_y)), fill=chart.milestone)
        chart.text(x + 29, legend_y, "里程碑节点", 20)
    chart.shutdown_note(legend_y + 30)
    return chart.draw


def network_rows(chart: Chart) -> tuple[dict[Activity, tuple[int, float, int]], dict[int, int], int]:
    plan = chart.plan
    critical_out = defaultdict(list)
    for activity in plan.activities:
        if plan.critical(activity):
            critical_out[activity.start].append(activity)
    # 首行保留一条完整关键线路。存在多条时，其他关键线仍以红色绘制。
    main_path = []
    event = min(plan.earliest)
    while critical_out[event]:
        activity = min(critical_out[event], key=lambda a: a.end)
        main_path.append(activity)
        event = activity.end
    main_events = {node for a in main_path for node in (a.start, a.end)}
    parallel = sorted(set(plan.activities) - set(main_path),
                      key=lambda a: (a.dummy, not plan.critical(a), plan.earliest[a.start], a.start, a.end))
    pending, parallel_out = set(parallel), defaultdict(list)
    for a in parallel:
        if not a.dummy:
            parallel_out[a.start].append(a)
    branches = []
    for seed in parallel:
        if seed not in pending:
            continue
        chain = [seed]
        pending.remove(seed)
        # 同一分支的连续实工作按工序接续排列，主线、汇合和虚工作各自保留。
        last = seed
        while not last.dummy and last.end not in main_events and not plan.free_float(last):
            successor = next((a for a in parallel_out[last.end] if a in pending), None)
            if successor is None:
                break
            chain.append(successor)
            pending.remove(successor)
            last = successor
        branches.append(chain)

    def footprint(a: Activity) -> tuple[float, float, float, float]:
        x1, x2 = chart.x(plan.earliest[a.start]), chart.x(plan.earliest[a.end])
        width = chart.width_of(f"{a.code} {a.name}", 20) if not a.dummy else 0
        center = max(chart.left + width / 2, min((x1 + chart.x(plan.finish(a))) / 2, chart.width - 25 - width / 2))
        return x1, max(x2, x1 + 1), center, width

    parallel_rows, positions, touching = [], {}, defaultdict(list)
    for index, chain in enumerate([main_path, *branches]):
        spans = [footprint(a) for a in chain]
        lane = 0 if index == 0 else 1 + reserve(
            parallel_rows,
            min(min(x1, center - width / 2 - 7) for x1, _, center, width in spans),
            max(max(x2, center + width / 2 + 7) for _, x2, center, width in spans),
        )
        label_rows = []
        for a, (_, _, center, width) in zip(chain, spans):
            label_lane = reserve(label_rows, center - width / 2 - 7, center + width / 2 + 7) if width else 0
            positions[a] = (lane, center, label_lane)
            touching[a.start].append(lane)
            touching[a.end].append(lane)
    occupied, events = defaultdict(list), {}
    count = 1 + len(parallel_rows)
    for event in sorted(plan.earliest, key=lambda event: (plan.earliest[event] != plan.latest[event], event)):
        x = chart.x(plan.earliest[event])
        for lane in dict.fromkeys([*touching[event], *range(1, count + 1)]):
            if all(abs(x - other) > 30 for other in occupied[lane]):
                events[event] = lane
                occupied[lane].append(x)
                count = max(count, lane + 1)
                break
    return positions, events, count


def wave(draw: Drawing, start: float, end: float, y: float, color: str) -> None:
    length = end - start
    if length <= 0:
        return
    cycles = max(1, round(length / 15))
    points = [(start + length * i / (cycles * 8), y + 3 * math.sin(math.tau * i / 8))
              for i in range(cycles * 8 + 1)]
    draw.line(points, fill=color, width=2)


def arrowhead(draw: Drawing, x: float, y: float, dx: int, dy: int, color: str) -> None:
    draw.polygon(((x, y), (x - 8 * dx - 4 * dy, y - 8 * dy + 4 * dx),
                  (x - 8 * dx + 4 * dy, y - 8 * dy - 4 * dx)), fill=color)


def vertical(draw: Drawing, x: float, y1: float, y2: float,
             color: str, width: int, dashed: bool = False) -> None:
    if not dashed:
        draw.line((x, y1, x, y2), fill=color, width=width)
        return
    for y in range(round(min(y1, y2)), round(max(y1, y2)), 12):
        draw.line((x, y, x, min(y + 6, max(y1, y2))), fill=color, width=width)


def draw_network(plan: Plan, font_path: Path, mono: bool) -> Drawing:
    left, header_top = 145, 118
    probe = Chart(plan, font_path, left, 1, mono)
    arcs, events, count = network_rows(probe)
    top = 206 + 26 * max(label_lane for lane, _, label_lane in arcs.values() if lane == 0)
    stacked = max((label_lane for lane, _, label_lane in arcs.values() if lane != 0), default=0)
    pitch = max(78, 68 + 26 * stacked)
    bottom = top + pitch * (count - 1) + 45
    legend_y = bottom + 30
    chart = Chart(plan, font_path, left, legend_y + 38 + 27 * len(plan.shutdowns), mono)
    chart.title(NETWORK)
    chart.axis(header_top, bottom, network=True)
    chart.text(30, top, "关键线路", 20)
    used_rows = {lane for a, (lane, _, _) in arcs.items() if lane and not a.dummy}
    for index, lane in enumerate(sorted(used_rows), 1):
        y = top + pitch * lane
        chart.text(30, y, f"并行 {index}", 19, MUTED)
        chart.draw.line((left, y + pitch / 2, chart.right, y + pitch / 2), fill="#F0F0F0")
    for lane in {lane for a, (lane, _, _) in arcs.items() if lane and a.dummy} - used_rows:
        chart.text(30, top + pitch * lane, "虚工作", 19, MUTED)
    # 引线置于工作线下层。连接、实工作及波形线分色，交叉处优先保留水平工作线。
    geometry = []
    for a in sorted(arcs, key=lambda a: (plan.critical(a), a.dummy)):
        lane, _, _ = arcs[a]
        start, finish, end = chart.x(plan.earliest[a.start]), chart.x(plan.finish(a)), chart.x(plan.earliest[a.end])
        y = top + pitch * lane
        sy, ey = top + pitch * events[a.start], top + pitch * events[a.end]
        critical = plan.critical(a)
        color, width = (chart.critical, 6) if critical else (chart.parallel, 2)
        branch_color = color if a.dummy and critical else LINK
        if a.dummy and start == end:
            y = sy
        elif a.dummy and y == ey:
            y -= 31
        if sy != y:
            vertical(chart.draw, start, sy, y, LINK, 1)
        if ey != y:
            if a.dummy:
                # 保留虚工作虚线在同节点汇合线上的可辨性。
                vertical(chart.draw, end, y, ey, WHITE, width + 2)
            vertical(chart.draw, end, y, ey, branch_color, 3 if a.dummy and critical else 1, a.dummy)
        geometry.append((a, start, finish, end, y, ey, color, width, branch_color))
    for a, start, finish, end, y, ey, color, width, branch_color in geometry:
        if not a.dummy:
            chart.draw.line((start, y, finish, y), fill=color, width=width)
        if plan.free_float(a):
            wave(chart.draw, finish, end, y, LINK)
        if ey != y:
            direction = 1 if ey > y else -1
            arrowhead(chart.draw, end, ey - 13 * direction, 0, direction, branch_color)
            if plan.critical(a) and not a.dummy and end - start >= 10:
                arrowhead(chart.draw, end - 2, y, 1, 0, color)
        elif not a.dummy and end - start > 24:
            arrowhead(chart.draw, end - 13, y, 1, 0, color)
    for a, (lane, center, label_lane) in arcs.items():
        if not a.dummy:
            y = top + pitch * lane
            time_center = (chart.x(plan.earliest[a.start]) + chart.x(plan.finish(a))) / 2
            label_y = y - 23 - 26 * label_lane
            if label_lane:
                chart.draw.line((time_center, y - 6, center, label_y + 8), fill=BORDER)
            chart.text(center, label_y, f"{a.code} {a.name}", 20, anchor="mm", halo=True)
            chart.text(time_center, y + 22, f"{a.days}天", 18, MUTED, "mm", halo=True)
    for event, lane in events.items():
        x, y = chart.x(plan.earliest[event]), top + pitch * lane
        chart.draw.ellipse((x - 13, y - 13, x + 13, y + 13), fill=WHITE, outline=INK, width=2)
        chart.text(x, y, str(event), 17 if event < 100 else 13, anchor="mm")
    x = color_legend(chart, left, legend_y, chart.critical, "关键工作", 6)
    x = color_legend(chart, x, legend_y, chart.parallel, "非关键工作", 2)
    for offset in (0, 12, 24):
        chart.draw.line((x + offset, legend_y, x + offset + 7, legend_y), fill=MUTED, width=2)
    chart.text(x + 42, legend_y, "虚工作（0天）", 20)
    x += 80 + math.ceil(chart.width_of("虚工作（0天）", 20))
    wave(chart.draw, x, x + 32, legend_y, MUTED)
    chart.text(x + 42, legend_y, "自由时差", 20)
    chart.shutdown_note(legend_y + 30, network=True)
    return chart.draw


def main() -> int:
    parser = argparse.ArgumentParser(description="根据同一份进度计划生成双代号时标网络图和进度计划横道图。")
    parser.add_argument("plan", type=Path, help="进度计划 JSON")
    parser.add_argument("--output-dir", type=Path, required=True, help="SVG 和 PNG 的存放目录")
    parser.add_argument("--font", type=Path, help="宋体或兼容中文字体文件")
    parser.add_argument("--monochrome", action="store_true", help="招标文件要求黑白时使用粗细区分关键工作")
    parser.add_argument("--gantt-details", action="store_true", help="横道图左侧列出工期、计划开始及计划完成")
    parser.add_argument("--svg-only", action="store_true", help="只保存两张 SVG 源图")
    args = parser.parse_args()
    try:
        plan = load_plan(args.plan)
        font_path = find_font(args.font)
        gantt = draw_gantt(plan, font_path, args.monochrome, details=args.gantt_details)
        network = draw_network(plan, font_path, args.monochrome)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        outputs = []
        try:
            for title, chart in ((NETWORK, network), (GANTT, gantt)):
                svg_path = args.output_dir / f"{title}.svg"
                png_path = args.output_dir / f"{title}.png"
                with svg_path.open("xb") as stream:
                    outputs.append(svg_path)
                    ElementTree(chart.svg).write(stream, encoding="utf-8", xml_declaration=True)
                if not args.svg_only:
                    with png_path.open("xb") as stream:
                        outputs.append(png_path)
                        chart.image.save(stream, format="PNG", dpi=(300, 300))
        except BaseException:
            for output in outputs:
                output.unlink(missing_ok=True)
            raise
        for output in outputs:
            print(output.resolve())
    except FileExistsError:
        parser.exit(1, "进度图生成失败：目标已有同名图件，请选择新目录保存新版。\n")
    except (OSError, ValueError, OverflowError) as exc:
        parser.exit(1, f"进度图生成失败：{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
