"""基于已校验的平面坐标输出本地运输路线核对页。不读图，不推断北向或实际可通行性。"""
from html import escape

from site_standards import crossings, intersects


CSS = """
*{box-sizing:border-box}
body{margin:0;background:#eef1f2;color:#183449;font:14px/1.55 'Microsoft YaHei',sans-serif}
article{width:min(1160px,100%);margin:22px auto;background:white;padding:30px 36px}
header,footer,.legend{display:flex;align-items:center;justify-content:space-between;gap:16px}
header{border-bottom:2px solid #16374e;padding-bottom:15px;margin-bottom:20px}
small,footer{color:#486274}small{letter-spacing:1px}h1{font-size:26px;margin:4px 0 0}
h2{font-size:15px;margin:0 0 6px}b{color:#086c65}strong{color:#a32f1b}
main{display:grid;grid-template-columns:2.1fr 1fr;gap:26px}
figure{margin:0}svg{width:100%;display:block;border:1px solid #cad6dc;background:#f7fafb}
.legend{justify-content:flex-start;flex-wrap:wrap;margin:10px 0;font-size:13px}
i{display:inline-block;width:22px;border-bottom:3px solid #08766f;margin:0 6px 4px 0}
i.hit{border-bottom:3px dashed #bb3e25}i.zone{height:10px;border:1px dashed #526e80;background:#dae5ec;margin-bottom:0}
aside{overflow-wrap:anywhere}aside>div{border-bottom:1px solid #d5dfe5;padding:0 0 12px;margin-bottom:14px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
td,th{padding:4px 5px;border-bottom:1px solid #e3e9ec;text-align:right}
td:first-child,th:first-child{text-align:left}th{color:#536c7c;background:#f2f5f6}
footer{border-top:1px solid #9caeba;margin-top:16px;padding-top:12px;font-size:12px;align-items:flex-start}
footer span{flex:1;overflow-wrap:anywhere}svg text{font-weight:700;font-size:14px;text-anchor:middle}
@media screen and (max-width:760px){main{display:block}article{padding:18px}h1{font-size:19px}}
@page{size:A4 landscape;margin:10mm}
@media print{body{background:white;font-size:12px;print-color-adjust:exact}article{margin:0;padding:0}
article+article{break-before:page}header{margin-bottom:14px}h1{font-size:21px}table tr,aside>div{break-inside:avoid}}
"""


def project_points(geometries):
    # 同一底图来源的各期沿用相同窗口，两轴等比。屏幕纵坐标与数学纵坐标方向相反。
    points = []
    for geo in geometries:
        points.extend(geo["path_m"])
        for x1, y1, x2, y2 in geo["blocks_m"].values():
            points.extend(((x1, y1), (x2, y2)))
    x, y = zip(*points)
    scale = min(600/(max(x)-min(x)), 380/(max(y)-min(y)))
    cx, cy = (min(x)+max(x))/2, (min(y)+max(y))/2

    def pixel(a, b):
        return round(350+(a-cx)*scale, 2), round(235-(b-cy)*scale, 2)
    return pixel


def diagram(index, geo, hits, pixel):
    path = [pixel(*point) for point in geo["path_m"]]
    parts = [f"""<svg viewBox="0 0 700 470" role="img" aria-label="路线点和矩形避让区">
<defs><pattern id="z{index}" width="8" height="8" patternUnits="userSpaceOnUse">
<rect width="8" height="8" fill="#e3edf2"/><path d="M0 8L8 0" stroke="#c7d6df"/></pattern></defs>"""]
    tags = []
    for j, (name, (x1, y1, x2, y2)) in enumerate(geo["blocks_m"].items(), 1):
        x, y = pixel(x1, y2)
        right, bottom = pixel(x2, y1)
        parts.append(f'<rect x="{x}" y="{y}" width="{right-x}" height="{bottom-y}" '
                     f'fill="url(#z{index})" stroke="#526e80" stroke-dasharray="6 3" stroke-width="2">'
                     f'<title>B{j} {escape(name)}</title></rect>')
        tags.append(((x+right)/2, (y+bottom)/2, f"B{j}", "#3b596f"))
    for n, ((x, y), (u, v)) in enumerate(zip(path, path[1:]), 1):
        style = 'stroke="#bb3e25" stroke-dasharray="10 5"' if n in hits else 'stroke="#08766f"'
        parts.append(f'<path d="M{x} {y}L{u} {v}" {style} stroke-width="4"><title>第 {n} 段</title></path>')
    # 密集处保留精确点位，文字改由右侧坐标表索引，避免为排字而移动点位。
    occupied = []
    for n, (x, y) in enumerate(path, 1):
        parts.append(f'<circle cx="{x}" cy="{y}" r="5" stroke="white" stroke-width="2" fill="#16374e">'
                     f'<title>P{n} {geo["path_m"][n-1]}</title></circle>')
        tags.insert(n-1, (x, y, f"P{n}", "#16374e"))
    for px, py, label, color in tags:
        # 先试点的上方，再试左右与下方。文字不得盖住折点、线段或已有编号。
        offsets = [(0, -20), (-28, 0), (28, 0), (0, 20)] if label.startswith("P") else [(0, 0)]
        for dx, dy in offsets:
            x, y = px+dx, py+dy
            if any(abs(x-a) < 43 and abs(y-b) < 22 for a, b in occupied):
                continue
            box = x-21, y-12, x+21, y+12
            if any(intersects(a, b, box) for a, b in zip(path, path[1:])):
                continue
            occupied.append((x, y))
            parts.append(f'<text x="{x}" y="{y+5}" fill="{color}" stroke="white" stroke-width="4" '
                         f'paint-order="stroke">{label}</text>')
            break
    return "".join(parts) + "</svg>"


def route_sheet(spec):
    """只对有坐标的阶段形成核对图。用户文字均转义，离线查看无需执行脚本。"""
    stages = [(r["label"], r["checks"]["geometry"]) for r in spec["stages"]
              if "geometry" in r.get("checks", {})]
    if not stages:
        return None
    groups = {}
    for _, geo in stages:
        groups.setdefault(geo.get("source", ""), []).append(geo)
    windows = {key: project_points(items) for key, items in groups.items()}
    html = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<title>运输路线坐标核对图</title><style>', CSS, '</style><body>']
    for index, (label, geo) in enumerate(stages, 1):
        source = geo.get("source", "")
        blocks, path = geo["blocks_m"], geo["path_m"]
        clashes = list(crossings(path, blocks))
        svg = diagram(index, geo, {n for n, _ in clashes}, windows[source])
        status = "".join(f"<strong>第 {n} 段 · 触及或穿过{escape(name)}</strong><br>"
                         for n, name in clashes) or "<b>中心线未触及所列矩形</b>"
        rows = "".join(f"<tr><td>P{n}</td><td>{x}</td><td>{y}</td></tr>"
                       for n, (x, y) in enumerate(path, 1))
        zones = "".join(f"<p>B{n}　{escape(name)}<br><small>({x}, {y}) — ({u}, {v})</small></p>"
                        for n, (name, (x, y, u, v)) in enumerate(blocks.items(), 1))
        html.append(f"""<article><header><div><small>施工场布　/　运输中心线核对　　{index:02d}</small>
<h1>{escape(label)}</h1></div><div>局部平面坐标　·　单位 m<br>
<small>横轴正向向右　纵轴正向向上</small></div></header>
<main><figure>{svg}<div class="legend"><span><i></i>运输中心线</span>
<span><i class="hit"></i>触及范围的线段</span><span><i class="zone"></i>避让范围</span></div>
<small>按 P 点序号由小到大通行。B 区坐标为两对角点。图面仅表达输入坐标关系，不能据此放样。</small></figure>
<aside><div><h2>中心线与避让范围</h2>{status}</div><div><h2>路线点顺序</h2>
<table><tr><th>点号</th><th>横坐标</th><th>纵坐标</th></tr>{rows}</table></div>
<h2>矩形避让范围</h2>{zones}</aside></main>
<footer><span>坐标依据　{escape(source) or '待核'}</span>
<span>核对边界　仅筛查中心线与所列范围。车辆宽度、转弯扫掠、坡度、净空、承载和实际通行条件另行复核。</span></footer></article>""")
    return "".join(html) + "</body></html>"
