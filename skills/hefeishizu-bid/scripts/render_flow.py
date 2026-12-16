"""Draw a process flowchart or an organisation chart in black and white (v1.1, 2026-12-15 用户定 3A).

INPUT: a flow JSON (schema hfsz-flow/1: name, kind flow|org, source_refs, nodes with id and text; a flow lists
       edges with optional short labels and marks decisions and ends by shape, an org chart gives each node but
       the top one a parent); the width the figure will be inserted at (--project reads the locked format's text
       width and usable height, otherwise --width-cm); optional font; the drawing helpers of render_schedule.py.
OUTPUT: <name>.svg (searchable text) and <name>.png (300 dpi, grayscale) and a JSON summary on stdout: files, PNG
        sha256, the insert width and the font size the figure text prints at once inserted. Refuses a figure whose
        text would print outside 四号～八号 (14～5 pt) or below the readable floor (--min-pt, default 小五 9 pt):
        split it or shorten the texts instead of shrinking the body.
POS: deterministic stage-5 drawing tool beside render_schedule.py and render_quantity_chart.py. Always single
     black (暗标单黑色, 用户定 D2-A) and never draws a title inside the picture: the caption goes in the document.
     Flow layout: ranks by longest path from the first node, the first branch keeps the column, back edges
     (整改后复验) run in a lane to the right, edges skipping ranks in a lane to the left. Org layout: a tidy tree;
     when too wide, the bottom level is stacked under its parent. It does not check the process itself: nodes,
     branches and responsibilities come from the confirmed plan the writer cites in source_refs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from xml.etree.ElementTree import ElementTree

from docx_font_profiles import format_field_value, project_document_format
from render_schedule import INK, WHITE, Drawing, find_font, font, svg_number

SCHEMA = "hfsz-flow/1"
DPI = 300
PX_PER_CM = DPI / 2.54
FONT_PT = 10.5  # 五号：插到版心宽时图内字和正文表格差不多大
FONT_PX = round(FONT_PT * DPI / 72)
MAX_PT, FLOOR_PT = 14.0, 5.0  # 暗标通知【二手】：图表内文字四号至八号
DEFAULT_MIN_PT = 9.0  # 小五：再小评委看着吃力【推断】
LINE_GAP = 1.35
PAD_X, PAD_Y = 30, 18
COL_GAP, ROW_GAP, LANE_GAP, MARGIN = 70, 110, 60, 40
STROKE = 3
LIMITS = {"flow": (2, 24), "org": (2, 40)}
SHAPES = ("box", "decision", "end")
TEXT_MAX, LABEL_MAX, WRAP = 30, 8, {"flow": 10, "org": 7}


def text_value(value: object, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{what} 要写，不超过 {limit} 个字")
    return value.strip()


def check_nodes(data: dict, kind: str) -> list[dict]:
    nodes = data.get("nodes")
    low, high = LIMITS[kind]
    if not isinstance(nodes, list) or not low <= len(nodes) <= high:
        raise ValueError(f"nodes 要有 {low}～{high} 个；更多的拆成两张图")
    checked, seen = [], set()
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("每个节点都要是对象")
        node_id = text_value(node.get("id"), "节点 id", 20)
        if node_id in seen:
            raise ValueError(f"节点 id 重复：{node_id}")
        seen.add(node_id)
        shape = node.get("shape", "box")
        if kind == "flow" and shape not in SHAPES:
            raise ValueError(f"节点 {node_id} 的 shape 只能是 {'、'.join(SHAPES)}")
        text = text_value(node.get("text"), f"节点 {node_id} 的文字", TEXT_MAX)
        checked.append({"id": node_id, "text": text, "shape": shape if kind == "flow" else "box",
                        "parent": node.get("parent")})
    return checked


def check_edges(data: dict, ids: set[str]) -> list[dict]:
    edges = data.get("edges")
    if not isinstance(edges, list) or not edges:
        raise ValueError("流程图要有 edges")
    checked, pairs = [], set()
    for edge in edges:
        if not isinstance(edge, dict) or edge.get("from") not in ids or edge.get("to") not in ids:
            raise ValueError(f"连线的 from、to 要是已有的节点 id：{edge}")
        if edge["from"] == edge["to"] or (edge["from"], edge["to"]) in pairs:
            raise ValueError(f"连线重复或连回自己：{edge['from']} → {edge['to']}")
        pairs.add((edge["from"], edge["to"]))
        label = edge.get("label")
        checked.append({"from": edge["from"], "to": edge["to"],
                        "label": text_value(label, "连线标注", LABEL_MAX) if label is not None else ""})
    return checked


def check_flow_logic(nodes: list[dict], edges: list[dict]) -> None:
    """判断节点至少两条出线且都写了条件（合格/不合格）；每个节点都能从第一个节点走到。"""
    for node in nodes:
        out = [edge for edge in edges if edge["from"] == node["id"]]
        if node["shape"] == "decision" and (len(out) < 2 or not all(edge["label"] for edge in out)):
            raise ValueError(f"判断节点 {node['id']} 要有两条以上出线，每条写条件（如 合格、不合格）")
    reached, stack = set(), [nodes[0]["id"]]
    while stack:
        current = stack.pop()
        if current not in reached:
            reached.add(current)
            stack.extend(edge["to"] for edge in edges if edge["from"] == current)
    missing = [node["id"] for node in nodes if node["id"] not in reached]
    if missing:
        raise ValueError(f"从第一个节点走不到：{'、'.join(missing)}（第一个节点是流程的起点）")


def check_org_tree(nodes: list[dict]) -> None:
    ids = {node["id"] for node in nodes}
    roots = [node for node in nodes if node["parent"] is None]
    if len(roots) != 1 or roots[0] is not nodes[0]:
        raise ValueError("组织机构图只能有一个顶层节点（不写 parent），放在第一个")
    parents = {node["id"]: node["parent"] for node in nodes}
    for node in nodes[1:]:
        if node["parent"] not in ids:
            raise ValueError(f"节点 {node['id']} 的 parent 不是已有的节点 id")
        seen, current = set(), node["id"]
        while current is not None:
            if current in seen:
                raise ValueError(f"上下级关系成环：{node['id']}")
            seen.add(current)
            current = parents[current]


def check_flow(data: object) -> dict:
    """结构只认 JSON 里写的；节点、分支和责任要能在 source_refs 引的方案里找到（R7）。"""
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError(f"流程图数据的 schema 要写 {SCHEMA}")
    name = text_value(data.get("name"), "name", 30)
    if any(mark in name for mark in '\\/:*?"<>|'):
        raise ValueError("name 用作文件名，不能带 \\ / : * ? \" < > |")
    kind = data.get("kind")
    if kind not in LIMITS:
        raise ValueError("kind 只能是 flow（流程图）或 org（组织机构图）")
    refs = data.get("source_refs")
    if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) or not ref.strip() for ref in refs):
        raise ValueError("source_refs 要写节点和分支依据的卡片编号")
    nodes = check_nodes(data, kind)
    edges: list[dict] = []
    if kind == "flow":
        edges = check_edges(data, {node["id"] for node in nodes})
        check_flow_logic(nodes, edges)
    else:
        check_org_tree(nodes)
    return {"name": name, "kind": kind, "refs": [ref.strip() for ref in refs], "nodes": nodes, "edges": edges}


NO_LINE_START = "，。、；：！？）》」』”’%"  # 行首禁则：这些标点跟在上一行末尾，宁可略超宽


def wrap(text: str, text_font, limit_px: float) -> list[str]:
    """按字宽逐字折行；标点不放到行首。"""
    lines, current = [], ""
    for char in text:
        if current and char not in NO_LINE_START and text_font.getlength(current + char) > limit_px:
            lines.append(current)
            current = char.lstrip()
        else:
            current += char
    return lines + ([current] if current else [])


def measure(nodes: list[dict], kind: str, text_font) -> None:
    limit = text_font.getlength("中" * WRAP[kind])
    line_px = FONT_PX * LINE_GAP
    for node in nodes:
        node["lines"] = wrap(node["text"], text_font, limit)
        text_w = max(text_font.getlength(line) for line in node["lines"])
        text_h = line_px * len(node["lines"])
        if node["shape"] == "decision":  # 菱形内切文字：宽高各放大约一倍
            node["w"], node["h"] = text_w * 1.9 + PAD_X, text_h * 2 + PAD_Y * 2
        else:
            node["w"], node["h"] = text_w + PAD_X * 2, text_h + PAD_Y * 2


def classify(nodes: list[dict], edges: list[dict]) -> tuple[set, list[str]]:
    """从第一个节点深度优先：连回还没走完的节点的是回边（整改后复验），其余是前进边；同时给出拓扑顺序。"""
    out = {node["id"]: [edge["to"] for edge in edges if edge["from"] == node["id"]] for node in nodes}
    state: dict[str, int] = {}
    back, finished = set(), []

    def visit(current: str) -> None:  # 最多 24 个节点，递归深度有限
        state[current] = 0
        for target in out[current]:
            if state.get(target) == 0:
                back.add((current, target))
            elif target not in state:
                visit(target)
        state[current] = 1
        finished.append(current)

    visit(nodes[0]["id"])
    return back, finished[::-1]


def flow_grid(nodes: list[dict], edges: list[dict]) -> tuple[dict, dict, set]:
    """层号取从起点出发的最长路径；每个节点的第一条出线保持同一列，其余分支往右。"""
    back, order = classify(nodes, edges)
    forward = [edge for edge in edges if (edge["from"], edge["to"]) not in back]
    rank = {node_id: 0 for node_id in order}
    for current in order:
        for edge in forward:
            if edge["from"] == current:
                rank[edge["to"]] = max(rank[edge["to"]], rank[current] + 1)
    column, used = {order[0]: 0}, {(0, 0)}
    for current in order:
        for offset, target in enumerate(edge["to"] for edge in forward if edge["from"] == current):
            if target in column:
                continue
            wanted = column[current] + offset
            while (rank[target], wanted) in used:
                wanted += 1
            column[target] = wanted
            used.add((rank[target], wanted))
    return rank, column, back


def lane_room(group: list[dict]) -> float:
    """一侧通道的宽度：每条线一道，再留出最长标注的字宽。"""
    if not group:
        return 0
    return len(group) * LANE_GAP + max(len(edge["label"]) for edge in group) * FONT_PX + 20


def flow_layout(nodes: list[dict], edges: list[dict]) -> dict:
    """节点按层、列定位；回边走右侧通道，跨层的前进边走左侧通道，通道宽留出标注的位置。"""
    rank, column, back = flow_grid(nodes, edges)
    skips = [edge for edge in edges if (edge["from"], edge["to"]) not in back
             and rank[edge["to"]] - rank[edge["from"]] > 1]
    backs = [edge for edge in edges if (edge["from"], edge["to"]) in back]
    col_w = max(node["w"] for node in nodes) + COL_GAP
    rows = max(rank.values()) + 1
    row_h = [max([node["h"] for node in nodes if rank[node["id"]] == r], default=0) for r in range(rows)]
    left = lane_room(skips)
    top = [ROW_GAP / 2 + sum(row_h[:r]) + ROW_GAP * r for r in range(rows)]
    for node in nodes:
        r = rank[node["id"]]
        node["cx"] = left + column[node["id"]] * col_w + col_w / 2
        node["top"] = top[r] + (row_h[r] - node["h"]) / 2
    right = left + (max(column.values()) + 1) * col_w
    width = right + lane_room(backs)
    height = top[-1] + row_h[-1] + ROW_GAP / 2
    return {"width": width, "height": height, "rank": rank, "top": top, "row_h": row_h,
            "skips": skips, "backs": backs, "lane_left": left, "lane_right": right}


def gap_y(layout: dict, rank: int, share: float, below: bool) -> float:
    """第 rank 层下方（below）或上方的空隙里，离这一层 share 比例处的纵坐标。"""
    if below:
        return layout["top"][rank] + layout["row_h"][rank] + ROW_GAP * share
    return layout["top"][rank] - ROW_GAP * share


def flow_routes(nodes: list[dict], edges: list[dict], layout: dict) -> list[dict]:
    """每条线给折点和标注位置；线都走层间空隙和两侧通道，不穿过节点。"""
    by_id = {node["id"]: node for node in nodes}
    rank, routes = layout["rank"], []
    for edge in edges:
        source, target = by_id[edge["from"]], by_id[edge["to"]]
        sx, sy, tx, ty = source["cx"], source["top"] + source["h"], target["cx"], target["top"]
        if edge in layout["backs"]:
            lane = layout["lane_right"] + LANE_GAP * (layout["backs"].index(edge) + 0.5)
            out_y = gap_y(layout, rank[source["id"]], 0.75, True)
            in_y = gap_y(layout, rank[target["id"]], 0.25, False)
            points = [(sx, sy), (sx, out_y), (lane, out_y), (lane, in_y), (tx, in_y), (tx, ty)]
            label = (lane + 10, (out_y + in_y) / 2, "lm")
        elif edge in layout["skips"]:
            lane = layout["lane_left"] - LANE_GAP * (layout["skips"].index(edge) + 0.5)
            out_y = gap_y(layout, rank[source["id"]], 0.3, True)
            in_y = gap_y(layout, rank[target["id"]], 0.3, False)
            points = [(sx, sy), (sx, out_y), (lane, out_y), (lane, in_y), (tx, in_y), (tx, ty)]
            label = (lane - 10, (out_y + in_y) / 2, "rm")
        elif abs(sx - tx) < 1:
            points = [(sx, sy), (tx, ty)]
            label = (sx + 12, sy + ROW_GAP * 0.3, "lm")
        else:
            mid = gap_y(layout, rank[source["id"]], 0.5, True)
            points = [(sx, sy), (sx, mid), (tx, mid), (tx, ty)]
            label = ((sx + tx) / 2, mid - 8, "mb")
        routes.append({"points": points, "label": edge["label"], "at": label, "arrow": True})
    return routes


def org_children(nodes: list[dict]) -> dict[str, list[dict]]:
    return {node["id"]: [child for child in nodes if child["parent"] == node["id"]] for node in nodes}


def org_stacks(node: dict, kids: dict, stacked: bool) -> bool:
    """最下一级（子节点都没有下级）在太宽时改成竖排挂在上级下面。"""
    return stacked and node["parent"] is not None and kids[node["id"]] != [] and \
        all(not kids[child["id"]] for child in kids[node["id"]])


def org_width(node: dict, kids: dict, stacked: bool) -> float:
    children = kids[node["id"]]
    if not children:
        return node["w"]
    if org_stacks(node, kids, stacked):
        return max(node["w"], COL_GAP + max(child["w"] for child in children))
    return max(node["w"], sum(org_width(child, kids, stacked) for child in children) + COL_GAP * (len(children) - 1))


def org_place(node: dict, kids: dict, stacked: bool, left: float, depth: int, level_top: list[float]) -> None:
    """上级居中在下级上方；竖排的下级左缩进一格挂在竖线上。"""
    span = org_width(node, kids, stacked)
    children = kids[node["id"]]
    node["top"] = level_top[depth]
    if org_stacks(node, kids, stacked):
        node["cx"] = left + node["w"] / 2
        y = node["top"] + node["h"] + ROW_GAP / 2
        for child in children:
            child["cx"], child["top"] = left + COL_GAP + child["w"] / 2, y
            y += child["h"] + ROW_GAP / 3
        return
    node["cx"] = left + span / 2
    cursor = left + (span - (sum(org_width(c, kids, stacked) for c in children) + COL_GAP * (len(children) - 1))) / 2
    for child in children:
        org_place(child, kids, stacked, cursor, depth + 1, level_top)
        cursor += org_width(child, kids, stacked) + COL_GAP


def org_layout(nodes: list[dict], stacked: bool) -> dict:
    kids = org_children(nodes)
    depth = {nodes[0]["id"]: 0}
    for node in nodes:  # 父节点不一定写在前面，按层逐步求深度
        chain, current = [], node
        while current["id"] not in depth:
            chain.append(current)
            current = next(parent for parent in nodes if parent["id"] == current["parent"])
        for item in reversed(chain):
            depth[item["id"]] = depth[item["parent"]] + 1
    levels = max(depth.values()) + 1
    level_h = [max(node["h"] for node in nodes if depth[node["id"]] == d) for d in range(levels)]
    level_top = [ROW_GAP / 2 + sum(level_h[:d]) + ROW_GAP * d for d in range(levels)]
    org_place(nodes[0], kids, stacked, 0, 0, level_top)
    height = max(node["top"] + node["h"] for node in nodes) + ROW_GAP / 2
    return {"width": org_width(nodes[0], kids, stacked), "height": height, "kids": kids, "stacked": stacked}


def org_routes(nodes: list[dict], layout: dict) -> list[dict]:
    """组织机构图用不带箭头的连线：横向总线挂下级，竖排的挂在左侧竖线上。"""
    routes = []
    for node in nodes:
        children = layout["kids"][node["id"]]
        if not children:
            continue
        bottom = node["top"] + node["h"]
        if org_stacks(node, layout["kids"], layout["stacked"]):
            spine = node["cx"] - node["w"] / 2 + COL_GAP / 2
            last = children[-1]["top"] + children[-1]["h"] / 2
            routes.append({"points": [(spine, bottom), (spine, last)], "arrow": False})
            routes += [{"points": [(spine, c["top"] + c["h"] / 2), (c["cx"] - c["w"] / 2, c["top"] + c["h"] / 2)],
                        "arrow": False} for c in children]
            continue
        bus = bottom + ROW_GAP / 2
        xs = [child["cx"] for child in children] + [node["cx"]]
        routes.append({"points": [(node["cx"], bottom), (node["cx"], bus)], "arrow": False})
        routes.append({"points": [(min(xs), bus), (max(xs), bus)], "arrow": False})
        routes += [{"points": [(child["cx"], bus), (child["cx"], child["top"])], "arrow": False} for child in children]
    return routes


def draw_node(drawing: Drawing, node: dict, text_font) -> None:
    """白底黑框：方框是工序，圆角框是开始和结束，菱形是判断；字逐行居中。"""
    x1, y1 = node["cx"] - node["w"] / 2, node["top"]
    x2, y2 = x1 + node["w"], y1 + node["h"]
    if node["shape"] == "decision":
        points = [(node["cx"], y1), (x2, (y1 + y2) / 2), (node["cx"], y2), (x1, (y1 + y2) / 2)]
        drawing.pixels.polygon(points, fill=WHITE, outline=INK, width=STROKE)
        drawing.element("polygon", points=" ".join(f"{svg_number(x)},{svg_number(y)}" for x, y in points),
                        fill=WHITE, stroke=INK, stroke_width=STROKE)
    else:
        radius = node["h"] / 2 if node["shape"] == "end" else 0
        drawing.pixels.rounded_rectangle((x1, y1, x2, y2), radius=radius, fill=WHITE, outline=INK, width=STROKE)
        drawing.element("rect", x=x1, y=y1, width=x2 - x1, height=y2 - y1, rx=radius, fill=WHITE, stroke=INK,
                        stroke_width=STROKE)
    line_px = FONT_PX * LINE_GAP
    first = (y1 + y2) / 2 - (len(node["lines"]) - 1) * line_px / 2
    for index, line in enumerate(node["lines"]):
        drawing.text(node["cx"], first + index * line_px, line, text_font, INK, "mm", False, False)


def draw_route(drawing: Drawing, route: dict, text_font) -> None:
    drawing.line(route["points"], INK, STROKE)
    if route["arrow"]:
        (px, py), (x, y) = route["points"][-2], route["points"][-1]
        dx, dy = (x > px) - (x < px), (y > py) - (y < py)
        size = 18
        tip = [(x, y), (x - dx * size - dy * size / 2, y - dy * size - dx * size / 2),
               (x - dx * size + dy * size / 2, y - dy * size + dx * size / 2)]
        drawing.polygon(tip, INK)
    if route.get("label"):
        x, y, anchor = route["at"]
        drawing.text(x, y, route["label"], text_font, INK, anchor, False, True)


def shifted(items: list[dict], dx: float, dy: float) -> None:
    for item in items:
        if "cx" in item:
            item["cx"] += dx
            item["top"] += dy
        if "points" in item:
            item["points"] = [(x + dx, y + dy) for x, y in item["points"]]
        if item.get("at"):
            x, y, anchor = item["at"]
            item["at"] = (x + dx, y + dy, anchor)


def printed_pt(canvas: tuple[float, float], width_cm: float, max_height_cm: float) -> float:
    """图插到版心宽、高超了再等比缩时，图内字印出来多大（磅）。"""
    cm_per_px = width_cm / canvas[0]
    if canvas[1] * cm_per_px > max_height_cm:
        cm_per_px *= max_height_cm / (canvas[1] * cm_per_px)
    return FONT_PX * cm_per_px / 2.54 * 72


def laid_out(chart: dict, text_font, width_cm: float, max_height_cm: float, min_pt: float) -> tuple:
    """排版并核字号；组织机构图太宽时先把最下一级竖排再核一次，还不行就拒绝，让作者拆图。"""
    attempts = [False] if chart["kind"] == "flow" else [False, True]
    for stacked in attempts:
        if chart["kind"] == "flow":
            layout = flow_layout(chart["nodes"], chart["edges"])
            routes = flow_routes(chart["nodes"], chart["edges"], layout)
        else:
            layout = org_layout(chart["nodes"], stacked)
            routes = org_routes(chart["nodes"], layout)
        target_px = width_cm * PX_PER_CM
        canvas = (max(layout["width"] + 2 * MARGIN, target_px), layout["height"] + 2 * MARGIN)
        size = printed_pt(canvas, width_cm, max_height_cm)
        if size >= min_pt:
            shifted(chart["nodes"] + routes, (canvas[0] - layout["width"]) / 2, MARGIN)
            return canvas, routes, size, stacked
    raise ValueError(f"图太大：插到 {width_cm:g}×{max_height_cm:g} 厘米内时图内字只有 {size:.1f} 磅，低于 {min_pt:g} 磅；"
                     "拆成两张图，或把节点文字写短、分支写少，不缩正文")


def draw_chart(chart: dict, font_path: Path, width_cm: float, max_height_cm: float, min_pt: float) -> tuple:
    text_font = font(font_path, FONT_PX)
    measure(chart["nodes"], chart["kind"], text_font)
    canvas, routes, size, stacked = laid_out(chart, text_font, width_cm, max_height_cm, min_pt)
    drawing = Drawing(round(canvas[0]), round(canvas[1]), text_font.getname()[0])
    drawing.element("title").text = chart["name"]
    for route in routes:
        draw_route(drawing, route, text_font)
    for node in chart["nodes"]:
        draw_node(drawing, node, text_font)
    return drawing, size, stacked


def insert_box(project: Path | None, width_cm: float | None, max_height_cm: float | None) -> tuple[float, float]:
    """图插进施组时的宽和最大高：给了项目按锁定格式的版心算（组装把技术图排到版心宽，图下留 2.5 厘米给图题）。"""
    if project is None:
        return width_cm or 15.0, max_height_cm or 20.0
    record = project_document_format(project / "analysis" / "placeholder")
    if record is None:
        raise ValueError(f"{project} 没有确认过的格式，改用 --width-cm、--max-height-cm")
    value = lambda key: float(format_field_value(record, key))  # noqa: E731
    text_width = value("page_width_cm") - value("margin_left_cm") - value("margin_right_cm")
    text_height = value("page_height_cm") - value("margin_top_cm") - value("margin_bottom_cm") - 2.5
    return width_cm or text_width, max_height_cm or text_height


def render(data_path: Path, output_dir: Path, *, project: Path | None = None, width_cm: float | None = None,
           max_height_cm: float | None = None, min_pt: float = DEFAULT_MIN_PT, font_path: Path | None = None) -> dict:
    if not FLOOR_PT <= min_pt <= MAX_PT:
        raise ValueError(f"--min-pt 要在 {FLOOR_PT:g}～{MAX_PT:g} 磅之间（八号至四号）")
    chart = check_flow(json.loads(data_path.read_text(encoding="utf-8")))
    width, height = insert_box(project, width_cm, max_height_cm)
    drawing, size, stacked = draw_chart(chart, find_font(font_path), width, height, min_pt)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {kind: output_dir / f"{chart['name']}.{kind}" for kind in ("svg", "png")}
    written = []
    try:  # 不覆盖旧图：图文清单记着旧图的哈希，改了流程要出新版另存
        with paths["svg"].open("xb") as stream:
            written.append(paths["svg"])
            ElementTree(drawing.svg).write(stream, encoding="utf-8", xml_declaration=True)
        with paths["png"].open("xb") as stream:
            written.append(paths["png"])
            drawing.image.convert("L").save(stream, format="PNG", dpi=(DPI, DPI))
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return {"svg": str(paths["svg"].resolve()), "png": str(paths["png"].resolve()),
            "png_sha256": hashlib.sha256(paths["png"].read_bytes()).hexdigest(),
            "insert_width_cm": round(width, 2), "printed_font_pt": round(size, 1), "stacked_bottom_level": stacked,
            "source_refs": chart["refs"],
            "note": "图登记为 technical-diagram、不设 layout（按版心宽排），source_refs 照抄；图题写在正文里；流程改了另出新版"}


def main() -> int:
    parser = argparse.ArgumentParser(description="出黑白流程图或组织机构图，核对插进施组后的图内字号。")
    parser.add_argument("data", type=Path, help="流程图数据 JSON（hfsz-flow/1）")
    parser.add_argument("--output-dir", type=Path, required=True, help="SVG、PNG 的存放目录")
    parser.add_argument("--project", type=Path, help="项目目录：按锁定格式的版心算插图宽高")
    parser.add_argument("--width-cm", type=float, help="插图宽度（厘米），没给项目时默认 15")
    parser.add_argument("--max-height-cm", type=float, help="插图最大高度（厘米），没给项目时默认 20")
    parser.add_argument("--min-pt", type=float, default=DEFAULT_MIN_PT, help="图内字最小磅数，默认 9（小五），不低于 5")
    parser.add_argument("--font", type=Path, help="宋体或兼容中文字体文件")
    args = parser.parse_args()
    try:
        result = render(args.data, args.output_dir, project=args.project, width_cm=args.width_cm,
                        max_height_cm=args.max_height_cm, min_pt=args.min_pt, font_path=args.font)
    except FileExistsError:
        parser.exit(1, "流程图生成失败：目标已有同名文件，请换新目录或改 name 另出新版。\n")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(1, f"流程图生成失败：{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
