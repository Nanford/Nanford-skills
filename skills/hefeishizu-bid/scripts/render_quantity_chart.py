"""Render a bar chart of this project's quantities split by work site, batch or stage (hefeishizu-bid stage 5).

INPUT: a chart JSON (schema hfsz-quantity-chart/1: name, unit, category_label, categories, 1～3 series with one
       non-negative value per category, source_refs naming the cards the numbers come from), an output directory,
       optional font and --monochrome; the drawing helpers of render_schedule.py.
OUTPUT: <name>.svg and <name>.png (300 dpi, 2000 px ≈ one column wide; text 40–44 px ≈ 9.6–10.6 pt when inserted full
        width) with horizontal bars and the value written at each bar end (thousands separators, as the body writes
        them), and <name>.md,
        a Markdown table of the same numbers with a 合计 row to place next to the figure, so nothing the chart says
        lives only in the picture. A JSON summary (files, PNG sha256, totals) on stdout.
POS: deterministic stage-5 drawing tool beside render_schedule.py (长篇对照复盘 2026-12-09, 用户定 g): figures that
     carry this project's own numbers (分村工程量、分批供应、分阶段人数) instead of generic process cards. The numbers
     are not checked against the cards here; the writer copies them from the cited cards and B4 compares the body.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from xml.etree.ElementTree import ElementTree

from render_schedule import BORDER, GREEN, GRID, INK, MUTED, NAVY, Drawing, find_font, font, svg_number

SCHEMA = "hfsz-quantity-chart/1"
WIDTH = 2000
MAX_CATEGORIES = 20
MAX_SERIES = 3
# 第三组用赭黄，和进度图的红色（关键工作）分开；黑白版用三级灰
COLORS = (GREEN, NAVY, "#B07A12")
GRAYS = ("#3C3C3C", "#8C8C8C", "#C8C8C8")
BAR, GAP = 38, 30  # 每根条的高度、两类之间的空隙（像素），一行放得下 44 像素的类别名
# 图内字号按插进版心后的大小定（v1.1 第 6 步回归）：PNG 300 dpi，2000 像素约 16.9cm，正好一行版心宽，1 像素约
# 0.24 磅。原来 22～28 像素，插进去只有 5～6.7 磅，刻度和数值比八号还小；现在最小 40 像素，约 9.6 磅，不小于小五
LABEL_PX, TEXT_PX = 44, 40


def number_text(value: float) -> str:
    # 正文和事实卡写“245,318.00m³”，图上和表里也加千分位，免得同一个数两种写法（长篇第 5 步本机回归）；
    # 小数照原数保留到两位，末尾的 0 去掉
    plain = svg_number(value)
    whole, _, fraction = plain.partition(".")
    sign = "-" if whole.startswith("-") else ""
    grouped = f"{int(whole.lstrip('-')):,}"
    return sign + grouped + (f".{fraction}" if fraction else "")


def text_field(chart: dict, key: str, limit: int) -> str:
    value = chart.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{key} 要写，不超过 {limit} 个字")
    return value.strip()


def check_chart(chart: object) -> dict:
    """数字只认 JSON 里写的，不换算；每个数要能在 source_refs 引的卡片里找到（R7）。"""
    if not isinstance(chart, dict) or chart.get("schema") != SCHEMA:
        raise ValueError(f"图表数据的 schema 要写 {SCHEMA}")
    name = text_field(chart, "name", 30)
    if any(mark in name for mark in '\\/:*?"<>|'):
        raise ValueError("name 用作文件名，不能带 \\ / : * ? \" < > |")
    unit = text_field(chart, "unit", 10)
    label = text_field(chart, "category_label", 8)
    categories = chart.get("categories")
    if (not isinstance(categories, list) or not 2 <= len(categories) <= MAX_CATEGORIES
            or any(not isinstance(item, str) or not item.strip() or len(item) > 16 for item in categories)
            or len(set(categories)) != len(categories)):
        raise ValueError(f"categories 写 2～{MAX_CATEGORIES} 个不重复的名称，每个不超过 16 个字")
    series = chart.get("series")
    if not isinstance(series, list) or not 1 <= len(series) <= MAX_SERIES:
        raise ValueError(f"series 写 1～{MAX_SERIES} 组")
    names = set()
    for entry in series:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not entry["name"].strip() \
                or entry["name"] in names:
            raise ValueError("每组 series 要有不重复的 name")
        names.add(entry["name"])
        values = entry.get("values")
        if not isinstance(values, list) or len(values) != len(categories) or any(
                isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or value < 0 for value in values):
            raise ValueError(f"“{entry['name']}”的 values 要和 categories 一样多，每个是不小于 0 的数")
    if not any(value > 0 for entry in series for value in entry["values"]):
        raise ValueError("values 全是 0，画不出图")
    refs = chart.get("source_refs")
    if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) or not ref.strip() for ref in refs):
        raise ValueError("source_refs 要写数字出自哪张卡片的哪一条（如 F12、L03）")
    return {"name": name, "unit": unit, "label": label, "categories": categories, "series": series, "refs": refs}


def nice_step(top: float) -> float:
    """刻度取 1、2、5 乘 10 的整数次幂，约 5 格。"""
    raw = top / 5
    power = 10 ** math.floor(math.log10(raw))
    return next(step * power for step in (1, 2, 5, 10) if step * power >= raw)


def draw_chart(chart: dict, font_path: Path, mono: bool) -> Drawing:
    categories, series = chart["categories"], chart["series"]
    colors = GRAYS if mono else COLORS
    label_width = max(font(font_path, LABEL_PX).getlength(item) for item in categories)
    left = int(label_width) + 60
    value_room = max(font(font_path, TEXT_PX).getlength(number_text(value)) for entry in series
                     for value in entry["values"]) + 30
    right = WIDTH - int(value_room) - 20
    top = 150
    band = BAR * len(series) + GAP
    bottom = top + band * len(categories)
    height = max(450, bottom + 90)
    step = nice_step(max(value for entry in series for value in entry["values"]))
    ceiling = step * math.ceil(max(value for entry in series for value in entry["values"]) / step)
    draw = Drawing(WIDTH, height, font(font_path, TEXT_PX).getname()[0])

    def x(value: float) -> float:
        return left + (right - left) * value / ceiling

    def text(px, py, words, size, fill=INK, anchor="lm") -> None:
        draw.text(px, py, words, font(font_path, size), fill, anchor, False, False)

    draw.element("title").text = chart["name"]
    text(WIDTH - 30, 45, f"单位：{chart['unit']}", TEXT_PX, MUTED, "rm")
    legend_x = left
    for entry, color in zip(series, colors) if len(series) > 1 else ():
        draw.rectangle((legend_x, 82, legend_x + 44, 112), color)
        text(legend_x + 56, 97, entry["name"], TEXT_PX)
        legend_x += 56 + font(font_path, TEXT_PX).getlength(entry["name"]) + 60
    tick = 0.0
    while tick <= ceiling + step / 2:
        draw.line((x(tick), top - 10, x(tick), bottom), GRID if tick else BORDER, 2)
        text(x(tick), bottom + 40, number_text(tick), TEXT_PX, MUTED, "mm")
        tick += step
    for row, category in enumerate(categories):
        y0 = top + row * band + GAP / 2
        text(left - 20, y0 + BAR * len(series) / 2, category, LABEL_PX, INK, "rm")
        for index, (entry, color) in enumerate(zip(series, colors)):
            value = entry["values"][row]
            y1 = y0 + index * BAR
            if value > 0:
                draw.rectangle((left, y1 + 3, x(value), y1 + BAR - 3), color)
            text(x(value) + 12, y1 + BAR / 2, number_text(value), TEXT_PX)
    draw.line((left, bottom, right, bottom), BORDER, 2)
    return draw


def table_markdown(chart: dict) -> str:
    """和图同一份数字的表：多组时每行加合计列，末行逐列合计，表题由写作者按章编号加。"""
    series, unit = chart["series"], chart["unit"]
    many = len(series) > 1
    header = [chart["label"], *(f"{entry['name']}（{unit}）" for entry in series)] + ([f"合计（{unit}）"] if many else [])
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for row, category in enumerate(chart["categories"]):
        values = [entry["values"][row] for entry in series]
        cells = [category, *map(number_text, values)] + ([number_text(sum(values))] if many else [])
        lines.append("| " + " | ".join(cells) + " |")
    totals = [sum(entry["values"]) for entry in series]
    lines.append("| 合计 | " + " | ".join(map(number_text, totals + ([sum(totals)] if many else []))) + " |")
    return "\n".join(lines) + "\n"


def render(chart_path: Path, output_dir: Path, font_path: Path | None, mono: bool) -> dict:
    chart = check_chart(json.loads(chart_path.read_text(encoding="utf-8")))
    drawing = draw_chart(chart, find_font(font_path), mono)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {kind: output_dir / f"{chart['name']}.{kind}" for kind in ("svg", "png", "md")}
    written = []
    try:  # 不覆盖旧图：图文清单记着旧图的哈希，改了数字要出新版另存
        with paths["svg"].open("xb") as stream:
            written.append(paths["svg"])
            ElementTree(drawing.svg).write(stream, encoding="utf-8", xml_declaration=True)
        with paths["png"].open("xb") as stream:
            written.append(paths["png"])
            drawing.image.save(stream, format="PNG", dpi=(300, 300))
        with paths["md"].open("x", encoding="utf-8") as stream:
            written.append(paths["md"])
            stream.write(table_markdown(chart))
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return {"svg": str(paths["svg"].resolve()), "png": str(paths["png"].resolve()),
            "table": str(paths["md"].resolve()),
            "png_sha256": hashlib.sha256(paths["png"].read_bytes()).hexdigest(),
            "totals": {entry["name"]: sum(entry["values"]) for entry in chart["series"]},
            "source_refs": chart["refs"],
            "note": "图登记为 technical-diagram，source_refs 照抄；表放在图旁正文里，表题按章编号；数字改了另出新版"}


def main() -> int:
    parser = argparse.ArgumentParser(description="按分工点、分批或分阶段的工程量出条形图和同一份数字的表。")
    parser.add_argument("chart", type=Path, help="图表数据 JSON（hfsz-quantity-chart/1）")
    parser.add_argument("--output-dir", type=Path, required=True, help="SVG、PNG 和表的存放目录")
    parser.add_argument("--font", type=Path, help="宋体或兼容中文字体文件")
    parser.add_argument("--monochrome", action="store_true", help="招标文件要求黑白或暗标时用灰度")
    args = parser.parse_args()
    try:
        result = render(args.chart, args.output_dir, args.font, args.monochrome)
    except FileExistsError:
        parser.exit(1, "条形图生成失败：目标已有同名文件，请换新目录或改 name 另出新版。\n")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(1, f"条形图生成失败：{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
