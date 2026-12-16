"""Mark a planning map from the tender drawings with this project's facilities, routes and work zones (stage 5).

INPUT: a map JSON (schema hfsz-site-map/1: base from a drawing PDF page or an image, with optional crop and masks as
       fractions; base_source naming the drawing and page; numbered points with status 现状 or 拟设 and source_refs;
       optional routes, zones (each may give label [x, y] for where its name goes) and north arrow), paths
       resolved against the JSON's folder; pypdfium2 (optional package) only when the base is a PDF page; Pillow;
       the font helpers of render_schedule.py; --monochrome for 暗标 or black-and-white tenders; optional --width-cm
       (and --max-height-cm, --min-pt) giving the size the picture will be inserted at.
OUTPUT: <name>.png (300 dpi): the base lightened, masked areas blanked, zones, routes with arrowheads, numbered point
        markers, a north arrow and a legend panel listing every point and only the statuses used (all gray with
        --monochrome); <name>.md, a Markdown table of the same points (编号、名称、性质、面积、说明) for the
        临时设施或临时用地表 next to the figure; a JSON summary on stdout (with --width-cm also printed_pt, the size of
        the smallest text once inserted; below --min-pt nothing is written).
POS: deterministic stage-5 drawing tool (长篇对照复盘 2026-12-09, 用户定底图 A). A 200 页成品的规划底图是在会话里
     临时画的，设施只写在图下的文字里，图上没有落点。This script only draws what the JSON says: the writer reads
     each position off the drawing, cites the fact or drawing it comes from (R7), and marks planned positions 拟设
     (drawn as circles, existing ones as squares). Masks blank the title block and designer's names before use
     (visual-layout.md); the areas in the table are the ones the 临时用地表 must repeat. Text and the legend panel
     scale with the base's long side, not with the width the picture is inserted at, so a map narrowed to a portrait
     column can print its smallest text well under 9 pt (v1.1 回归 2026-12-16: a site plan inside a framed section);
     --width-cm checks the printed size before anything is written and points to a landscape page.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

from render_schedule import INK, MUTED, NAVY, GREEN, WHITE, find_font, font, svg_number

SCHEMA = "hfsz-site-map/1"
STATUSES = ("现状", "拟设")
MAX_POINTS = 40
MIN_BASE_SIDE = 900  # 与技术图清晰度下限一致（visual_assets.py）
TARGET_LONG_SIDE = 2400  # PDF 页按裁切后长边约 2400 像素渲染，最高 600 dpi
MAX_PDF_DPI = 600
FADE = 0.35  # 底图掺白的比例，让标注压得住底图的线条
# 字号按底图长边 1000 像素计。图例各行、底部“底图：……”和点位编号是图上最小的字，三者一样大：原来分别是 20、16 和
# 17（图例里再缩到 0.8 倍），v1.1 回归的总平面图排横向整页时“底图”一行只有 8 磅、图例编号不到 7 磅
LEGEND_TEXT = SOURCE_TEXT = MARKER_TEXT = 20
DEFAULT_MIN_PT, FLOOR_PT, MAX_PT = 9.0, 5.0, 14.0  # 与流程图一致：默认小五，可放宽到八号，最高四号
ROUTE_COLORS = ("#C55A11", "#7030A0", "#2E75B6", "#BF9000")
ZONE_COLORS = ("#2F6B3A", "#1F4E79", "#B07A12", "#7F7F7F")
PYPDFIUM_HINT = ('从 PDF 取底图要装 pypdfium2：python -m pip install "pypdfium2>=4.0"；'
                 "不装的话，把那一页导出成 PNG 后在 base 里写 image")


def fraction_box(value: object, label: str) -> tuple[float, float, float, float]:
    if (not isinstance(value, list) or len(value) != 4
            or any(isinstance(item, bool) or not isinstance(item, (int, float)) for item in value)):
        raise ValueError(f"{label} 写 [左, 上, 右, 下]，都是 0～1 的比例")
    left, top, right, bottom = map(float, value)
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError(f"{label} 写 [左, 上, 右, 下]，都是 0～1 的比例，左小于右、上小于下")
    return left, top, right, bottom


def fraction_point(value: object, label: str) -> tuple[float, float]:
    if (not isinstance(value, list) or len(value) != 2
            or any(isinstance(item, bool) or not isinstance(item, (int, float)) or not 0 <= item <= 1
                   for item in value)):
        raise ValueError(f"{label} 的坐标写 [x, y]，是裁切后底图上 0～1 的比例")
    return float(value[0]), float(value[1])


def text_value(entry: dict, key: str, label: str, limit: int, required: bool = True) -> str:
    value = entry.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{label} 的 {key} 要写，不超过 {limit} 个字")
    return value.strip()


def refs_of(entry: dict, label: str) -> list[str]:
    refs = entry.get("source_refs")
    if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) or not ref.strip() for ref in refs):
        raise ValueError(f"{label} 要写 source_refs：位置出自哪条事实或哪张图纸（R7）")
    return refs


def check_points(points: object) -> list[dict]:
    if not isinstance(points, list) or not 1 <= len(points) <= MAX_POINTS:
        raise ValueError(f"points 写 1～{MAX_POINTS} 个点位")
    checked, numbers = [], set()
    for index, entry in enumerate(points, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"第 {index} 个点位要写成对象")
        no = entry.get("no")
        if isinstance(no, bool) or not isinstance(no, int) or no < 1 or no in numbers:
            raise ValueError(f"第 {index} 个点位的 no 写不重复的正整数")
        numbers.add(no)
        label = f"点位 {no}"
        if entry.get("status") not in STATUSES:
            raise ValueError(f"{label} 的 status 写“现状”或“拟设”：图上本来有的写现状，本项目拟定的写拟设")
        area = entry.get("area_m2")
        if area is not None and (isinstance(area, bool) or not isinstance(area, (int, float)) or area <= 0):
            raise ValueError(f"{label} 的 area_m2 写正数（平方米），没有就不写")
        checked.append({"no": no, "name": text_value(entry, "name", label, 20), "status": entry["status"],
                        "kind": text_value(entry, "kind", label, 8, required=False),
                        "note": text_value(entry, "note", label, 30, required=False),
                        "area": area, "at": fraction_point([entry.get("x"), entry.get("y")], label),
                        "refs": refs_of(entry, label)})
    return sorted(checked, key=lambda point: point["no"])


def check_lines(entries: object, key: str, kind: str, minimum: int, need_refs: bool) -> list[dict]:
    if entries is None:
        return []
    if not isinstance(entries, list) or len(entries) > len(ROUTE_COLORS):
        raise ValueError(f"{kind}最多 {len(ROUTE_COLORS)} 条")
    checked = []
    for index, entry in enumerate(entries, 1):
        label = f"第 {index} 条{kind}"
        if not isinstance(entry, dict) or not isinstance(entry.get(key), list) or len(entry[key]) < minimum:
            raise ValueError(f"{label} 的 {key} 至少写 {minimum} 个点")
        checked.append({"name": text_value(entry, "name", label, 16),
                        "points": [fraction_point(point, label) for point in entry[key]],
                        "refs": refs_of(entry, label) if need_refs else []})
    return checked


def check_zones(entries: object) -> list[dict]:
    """分区和路线一样校验；另可写 label [x, y] 指定分区名的位置。

    分界斜穿底图时（如高速公路斜穿全村），分区外接框的左上角会落进相邻分区，名字就标错了地方，
    这时由编制人按底图读出分区内一处空白写 label；不写的仍写在外接框左上角。
    """
    zones = check_lines(entries, "polygon", "分区", 3, need_refs=False)
    for index, (zone, entry) in enumerate(zip(zones, entries or []), 1):
        if "label" in entry:
            zone["label_at"] = fraction_point(entry["label"], f"第 {index} 条分区的 label")
    return zones


def check_map(data: object) -> dict:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError(f"底图标注的 schema 要写 {SCHEMA}")
    name = text_value(data, "name", "底图标注", 30)
    if any(mark in name for mark in '\\/:*?"<>|'):
        raise ValueError("name 用作文件名，不能带 \\ / : * ? \" < > |")
    base = data.get("base")
    if not isinstance(base, dict) or ("pdf" in base) == ("image" in base):
        raise ValueError("base 写 pdf（加 page）或 image，二选一")
    if "pdf" in base and (isinstance(base.get("page"), bool) or not isinstance(base.get("page"), int)
                          or base["page"] < 1):
        raise ValueError("base 的 page 写 PDF 的第几页（从 1 数）")
    crop = fraction_box(base["crop"], "base 的 crop") if "crop" in base else (0.0, 0.0, 1.0, 1.0)
    masks = base.get("masks") or []
    if not isinstance(masks, list):
        raise ValueError("base 的 masks 写成列表")
    north = data.get("north")
    if north is not None:
        if not isinstance(north, dict) or isinstance(north.get("rotation", 0), bool) \
                or not isinstance(north.get("rotation", 0), (int, float)):
            raise ValueError("north 写 {\"x\":…, \"y\":…, \"rotation\": 顺时针转角}")
        north = {"at": fraction_point([north.get("x"), north.get("y")], "north"),
                 "rotation": float(north.get("rotation", 0))}
    return {"name": name, "base": base, "crop": crop,
            "masks": [fraction_box(mask, f"第 {index} 个 mask") for index, mask in enumerate(masks, 1)],
            "source": text_value(data, "base_source", "底图标注", 60),
            "points": check_points(data.get("points")),
            "routes": check_lines(data.get("routes"), "path", "路线", 2, need_refs=True),
            "zones": check_zones(data.get("zones")), "north": north}


def crop_box(size: tuple[int, int], crop: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    width, height = size
    return (round(crop[0] * width), round(crop[1] * height), round(crop[2] * width), round(crop[3] * height))


def pdf_page(path: Path, page: int, crop: tuple[float, float, float, float]) -> Image.Image:
    """按裁切后的长边约 TARGET_LONG_SIDE 像素渲染那一页，再裁。"""
    try:
        import pypdfium2  # 可选包：只有底图取自 PDF 时才用（check_env.py 提示）
    except ImportError as exc:
        raise ValueError(PYPDFIUM_HINT) from exc
    document = pypdfium2.PdfDocument(str(path))
    try:
        if page > len(document):
            raise ValueError(f"{path.name} 只有 {len(document)} 页，没有第 {page} 页")
        sheet = document[page - 1]
        width_pt, height_pt = sheet.get_size()
        long_pt = max((crop[2] - crop[0]) * width_pt, (crop[3] - crop[1]) * height_pt)
        dpi = min(MAX_PDF_DPI, max(150, TARGET_LONG_SIDE * 72 / long_pt))
        image = sheet.render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        document.close()
    return image.crop(crop_box(image.size, crop))


def load_base(plan: dict, folder: Path) -> Image.Image:
    base = plan["base"]
    path = (folder / (base.get("pdf") or base.get("image"))).resolve()
    if not path.is_file():
        raise ValueError(f"底图文件不存在：{path}")
    if "pdf" in base:
        image = pdf_page(path, base["page"], plan["crop"])
    else:
        with Image.open(path) as opened:
            image = opened.convert("RGB")
        image = image.crop(crop_box(image.size, plan["crop"]))
    if max(image.size) < MIN_BASE_SIDE or min(image.size) < MIN_BASE_SIDE // 2:
        raise ValueError(f"裁切后的底图只有 {image.size[0]}×{image.size[1]} 像素，看不清：换清楚的图纸或少裁一些")
    draw = ImageDraw.Draw(image)
    for mask in plan["masks"]:  # 先遮图签、署名，再掺白，遮过的地方是纯白
        draw.rectangle(crop_box(image.size, mask), fill=WHITE)
    return Image.blend(image, Image.new("RGB", image.size, WHITE), FADE)


class MapCanvas:
    """底图在左、图例在右；线宽、字号和点位大小都按底图长边定，换分辨率版面不变。"""

    def __init__(self, base: Image.Image, font_path: Path, legend_rows: int, widest: float):
        self.base_size = base.size
        self.unit = max(base.size) / 1000
        self.font_path = font_path
        # 图例栏按最长的一行定宽（标记 40 + 文字 + 两侧留白），免得面积、底图来源被截掉
        panel = max(560, round(self.size(16 + 40 + 30) + widest * self.unit))
        height = max(base.size[1], round(self.size(46) * (legend_rows + 4)))
        self.image = Image.new("RGB", (base.size[0] + panel, height), WHITE)
        self.image.paste(base, (0, 0))
        self.draw = ImageDraw.Draw(self.image, "RGBA")
        self.panel_left = base.size[0] + round(self.size(16))

    def size(self, value: float) -> float:
        return value * self.unit

    def text_px(self, value: float) -> int:
        return max(14, round(self.size(value)))

    def font(self, value: float):
        return font(self.font_path, self.text_px(value))

    def xy(self, point: tuple[float, float]) -> tuple[float, float]:
        return point[0] * self.base_size[0], point[1] * self.base_size[1]

    def text(self, at, words: str, value: float, fill=INK, anchor="lm", halo=True) -> None:
        self.draw.text(at, words, font=self.font(value), fill=fill, anchor=anchor,
                       stroke_width=max(1, round(self.size(2))) if halo else 0, stroke_fill=WHITE)

    def zone(self, zone: dict, color: str) -> None:
        points = [self.xy(point) for point in zone["points"]]
        rgb = tuple(int(color[index:index + 2], 16) for index in (1, 3, 5))
        self.draw.polygon(points, fill=(*rgb, 40), outline=color, width=max(2, round(self.size(3))))
        if "label_at" in zone:  # 编制人指定了位置：名字居中写在那里
            self.text(self.xy(zone["label_at"]), zone["name"], 22, color, "mm")
            return
        # 默认写在外接框左上角，点位多在分区中间，免得压住编号
        left, top = min(x for x, _ in points), min(y for _, y in points)
        self.text((left + self.size(10), top + self.size(10)), zone["name"], 22, color, "lt")

    def route(self, route: dict, color: str) -> None:
        points = [self.xy(point) for point in route["points"]]
        width = max(3, round(self.size(5)))
        self.draw.line(points, fill=color, width=width, joint="curve")
        (x1, y1), (x2, y2) = points[-2], points[-1]
        angle, length = math.atan2(y2 - y1, x2 - x1), self.size(22)
        self.draw.polygon([(x2, y2), (x2 - length * math.cos(angle - 0.4), y2 - length * math.sin(angle - 0.4)),
                           (x2 - length * math.cos(angle + 0.4), y2 - length * math.sin(angle + 0.4))], fill=color)

    def marker(self, at: tuple[float, float], status: str, label: str) -> None:
        """现状画方块，拟设画圆；编号写在里面。"""
        x, y = at
        radius = self.size(15)
        box = (x - radius, y - radius, x + radius, y + radius)
        if status == "现状":
            self.draw.rectangle(box, fill=NAVY, outline=WHITE, width=max(1, round(self.size(2))))
        else:
            self.draw.ellipse(box, fill=GREEN, outline=WHITE, width=max(1, round(self.size(2))))
        self.draw.text((x, y), label, font=self.font(MARKER_TEXT), fill=WHITE, anchor="mm")

    def north(self, north: dict) -> None:
        x, y = self.xy(north["at"])
        angle, length = math.radians(north["rotation"]), self.size(45)
        reach = length + self.size(40)  # 箭头加“北”字的半径，整个收进底图里
        x = min(max(x, reach), self.base_size[0] - reach)
        y = min(max(y, reach), self.base_size[1] - reach)
        tip = (x + length * math.sin(angle), y - length * math.cos(angle))
        tail = (x - length * 0.6 * math.sin(angle), y + length * 0.6 * math.cos(angle))
        side = self.size(14)
        left = (tail[0] - side * math.cos(angle), tail[1] - side * math.sin(angle))
        right = (tail[0] + side * math.cos(angle), tail[1] + side * math.sin(angle))
        self.draw.polygon([tip, left, tail], fill=INK)
        self.draw.polygon([tip, right, tail], fill=WHITE, outline=INK)
        self.text((tip[0] + self.size(4) * math.sin(angle), tip[1] - self.size(18)), "北", 22, INK, "mm")


STATUS_LABELS = {"现状": "现状设施（底图已有）", "拟设": "拟设（本工程拟定位置）"}


def point_label(point: dict) -> str:
    area = f"，约 {svg_number(point['area'])} m²" if point["area"] else ""
    return f"{point['name']}{area}"


def statuses_in(plan: dict) -> list[str]:
    """图上实际有的点位性质；只画有依据的现状设施时，图例不列“拟设”，免得读者找不到拟设的点。"""
    return [status for status in STATUSES if any(point["status"] == status for point in plan["points"])]


def legend_width(plan: dict, font_path: Path) -> float:
    """图例最长一行在长边 1000 像素时的宽度；字号和 legend() 一致，按比例放大。"""
    rows = [*(STATUS_LABELS[status] for status in statuses_in(plan)), *(route["name"] for route in plan["routes"]),
            *(zone["name"] for zone in plan["zones"]), *map(point_label, plan["points"])]
    widest = max(font(font_path, LEGEND_TEXT).getlength(row) for row in rows)
    return max(widest, font(font_path, SOURCE_TEXT).getlength(f"底图：{plan['source']}") - 40)


def legend(canvas: MapCanvas, plan: dict) -> None:
    x, y, step = canvas.panel_left, canvas.size(40), canvas.size(46)
    canvas.text((x, y), "图例", 26, INK, "lm", halo=False)
    y += step
    for status in statuses_in(plan):
        canvas.marker((x + canvas.size(15), y), status, "")
        canvas.text((x + canvas.size(40), y), STATUS_LABELS[status], LEGEND_TEXT, INK, "lm", halo=False)
        y += step
    for index, route in enumerate(plan["routes"]):
        color = ROUTE_COLORS[index]
        canvas.draw.line([(x, y), (x + canvas.size(32), y)], fill=color, width=max(3, round(canvas.size(5))))
        canvas.text((x + canvas.size(40), y), route["name"], LEGEND_TEXT, INK, "lm", halo=False)
        y += step
    for index, zone in enumerate(plan["zones"]):
        color = ZONE_COLORS[index % len(ZONE_COLORS)]
        canvas.draw.rectangle((x, y - canvas.size(10), x + canvas.size(32), y + canvas.size(10)), outline=color,
                              width=max(2, round(canvas.size(3))))
        canvas.text((x + canvas.size(40), y), zone["name"], LEGEND_TEXT, INK, "lm", halo=False)
        y += step
    y += step / 2
    for point in plan["points"]:
        canvas.marker((x + canvas.size(15), y), point["status"], str(point["no"]))
        canvas.text((x + canvas.size(40), y), point_label(point), LEGEND_TEXT, INK, "lm", halo=False)
        y += step
    canvas.text((x, canvas.image.size[1] - canvas.size(30)), f"底图：{plan['source']}", SOURCE_TEXT, MUTED, "lm",
                halo=False)


def draw_map(plan: dict, base: Image.Image, font_path: Path) -> tuple[Image.Image, int]:
    """画好的图和图上最小一行字的像素高（字号），给 printed_pt 算插进施组后多大。"""
    rows = 1 + len(statuses_in(plan)) + len(plan["routes"]) + len(plan["zones"]) + len(plan["points"])
    canvas = MapCanvas(base, font_path, rows, legend_width(plan, font_path))
    for index, zone in enumerate(plan["zones"]):
        canvas.zone(zone, ZONE_COLORS[index % len(ZONE_COLORS)])
    for index, route in enumerate(plan["routes"]):
        canvas.route(route, ROUTE_COLORS[index])
    for point in plan["points"]:
        canvas.marker(canvas.xy(point["at"]), point["status"], str(point["no"]))
    if plan["north"]:
        canvas.north(plan["north"])
    legend(canvas, plan)
    return canvas.image, canvas.text_px(min(LEGEND_TEXT, SOURCE_TEXT, MARKER_TEXT))


def printed_pt(size: tuple[int, int], text_px: int, width_cm: float, max_height_cm: float | None) -> float:
    """图按插入宽度等比缩放、高超了再缩时，最小一行字印出来多大（磅）。"""
    cm_per_px = width_cm / size[0]
    if max_height_cm and size[1] * cm_per_px > max_height_cm:
        cm_per_px = max_height_cm / size[1]
    return text_px * cm_per_px / 2.54 * 72


def check_printed(size: tuple[int, int], text_px: int, width_cm: float, max_height_cm: float | None,
                  min_pt: float) -> float:
    """插进施组后最小的字低于 min_pt 就不出图：图例栏和字号随底图长边走，竖排窄版心里会缩得看不清。"""
    if not FLOOR_PT <= min_pt <= MAX_PT:
        raise ValueError(f"--min-pt 要在 {FLOOR_PT:g}～{MAX_PT:g} 磅之间（八号至四号）")
    if width_cm <= 0 or (max_height_cm is not None and max_height_cm <= 0):
        raise ValueError("--width-cm、--max-height-cm 要大于 0")
    size_pt = printed_pt(size, text_px, width_cm, max_height_cm)
    if size_pt < min_pt:
        raise ValueError(f"插到宽 {width_cm:g} 厘米时图上最小的字只有 {size_pt:.1f} 磅，低于 {min_pt:g} 磅：排横向整页"
                         "（图文清单写 layout: landscape，再按横向版心宽给 --width-cm 核对），或把 crop 裁小到工点，"
                         "不缩正文")
    return size_pt


def table_markdown(plan: dict) -> str:
    """图上点位的表：编号和图上一致，面积合计给临时用地表对数用。"""
    lines = ["| 编号 | 名称 | 性质 | 面积（m²） | 说明 |", "|---|---|---|---|---|"]
    for point in plan["points"]:
        area = svg_number(point["area"]) if point["area"] else "—"
        lines.append(f"| {point['no']} | {point['name']} | {point['status']} | {area} | {point['note'] or '—'} |")
    total = sum(point["area"] or 0 for point in plan["points"])
    if total:
        lines.append(f"| 合计 | | | {svg_number(total)} | |")
    return "\n".join(lines) + "\n"


def render(map_path: Path, output_dir: Path, font_path: Path | None, monochrome: bool = False, *,
           width_cm: float | None = None, max_height_cm: float | None = None,
           min_pt: float = DEFAULT_MIN_PT) -> dict:
    plan = check_map(json.loads(map_path.read_text(encoding="utf-8")))
    image, text_px = draw_map(plan, load_base(plan, map_path.parent), find_font(font_path))
    # 先核字号再写文件：不合格的图不落盘，免得登记进图文清单
    size_pt = None if width_cm is None else check_printed(image.size, text_px, width_cm, max_height_cm, min_pt)
    if monochrome:  # 暗标或要求黑白：整张转灰度；现状、拟设靠方块和圆区分，不靠颜色
        image = image.convert("L").convert("RGB")
    output_dir.mkdir(parents=True, exist_ok=True)
    png, table = output_dir / f"{plan['name']}.png", output_dir / f"{plan['name']}.md"
    written = []
    try:  # 不覆盖旧图：图文清单记着旧图的哈希，改了点位要出新版另存
        with png.open("xb") as stream:
            written.append(png)
            image.save(stream, format="PNG", dpi=(300, 300))
        with table.open("x", encoding="utf-8") as stream:
            written.append(table)
            stream.write(table_markdown(plan))
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    refs = list(dict.fromkeys(ref for entry in (*plan["points"], *plan["routes"]) for ref in entry["refs"]))
    summary = {"png": str(png.resolve()), "table": str(table.resolve()),
               "png_sha256": hashlib.sha256(png.read_bytes()).hexdigest(), "size": list(image.size),
               "points": len(plan["points"]), "planned": sum(point["status"] == "拟设" for point in plan["points"]),
               "area_m2": sum(point["area"] or 0 for point in plan["points"]), "source_refs": refs,
               "note": "图登记为 technical-diagram，source_refs 照抄；逐张看图签、署名遮干净没有；"
                       "表里的面积和临时用地表、正文一致；点位改了另出新版；插到多宽先用 --width-cm 核对字号"}
    if size_pt is not None:
        summary["printed_pt"] = round(size_pt, 1)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="在招标图纸的规划底图上标注临设、路线和分区，出图和点位表。")
    parser.add_argument("map", type=Path, help="底图标注 JSON（hfsz-site-map/1）")
    parser.add_argument("--output-dir", type=Path, required=True, help="PNG 和点位表的存放目录")
    parser.add_argument("--font", type=Path, help="宋体或兼容中文字体文件")
    parser.add_argument("--monochrome", action="store_true", help="招标文件要求黑白或暗标时用灰度")
    parser.add_argument("--width-cm", type=float, help="插进施组的宽度（厘米）：给了就核对图上最小的字印出来多大")
    parser.add_argument("--max-height-cm", type=float, help="插图最大高度（厘米），高超了等比缩，和 --width-cm 一起用")
    parser.add_argument("--min-pt", type=float, default=DEFAULT_MIN_PT,
                        help="给 --width-cm 时图上最小的字不低于几磅，默认 9（小五），可放宽到 5")
    args = parser.parse_args()
    if args.max_height_cm is not None and args.width_cm is None:
        parser.exit(1, "底图标注失败：--max-height-cm 要和 --width-cm 一起给。\n")
    try:
        result = render(args.map, args.output_dir, args.font, args.monochrome, width_cm=args.width_cm,
                        max_height_cm=args.max_height_cm, min_pt=args.min_pt)
    except FileExistsError:
        parser.exit(1, "底图标注失败：目标已有同名文件，请换新目录或改 name 另出新版。\n")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(1, f"底图标注失败：{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
