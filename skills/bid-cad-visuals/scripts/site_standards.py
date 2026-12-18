"""房建场布图备图前的资料与数值筛查。判读底图、专业复核和审签仍由项目完成。"""
from math import isfinite


# 记录留在本地，只有 layout 中经过脱敏的实景关系能进入画面描述。
ITEMS = {
    "drawing": "图号版次、方向比例、单位、图例、说明及招标与属地要求",
    "existing": "边界地形、周边道路、既有地上地下设施与保护范围",
    "works": "拟建、在建、保留、拆除范围和本期工程状态",
    "logistics": "分区隔离、运输卸料、加工堆存、垂直运输与作业半径",
    "water": "临水、排水、沉淀处理及排放去向",
    "power": "临电接入、配电走向、外电防护与专项图索引",
    "safety": "防火间距、动火风向、消防水源、救援场地、疏散与警戒",
    "environment": "围挡门禁、冲洗、硬化抑尘、垃圾收运与保卫",
    "changes": "本期新增、保留、迁移、撤除及转换条件",
}
SCOPES = {
    "overall": "施工总平面布置图 · GB/T 50502 第 4.6 节，核对全部拟建工程和全场设施",
    "unit": "单位工程施工现场平面布置图 · GB/T 50502 第 5.6 节，核对层数、占地和设施位置面积",
}
# 仅对经专业判定、另一端明确为在建工程的条目使用 3.2.1A。
GAPS = {
    "hazard": ("易燃易爆危险品库房", 15),
    "combustible": ("可燃材料堆场及其加工场", 10),
    "hot_work": ("固定动火作业场", 10),
    "other": ("其他临时用房或临时设施", 6),
}


def mapping(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} 须为对象")
    return value


def number(value, name):
    try:
        valid = type(value) in (float, int) and isfinite(value)
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(f"{name} 须为有限数字")
    return value


def vector(value, size, name):
    if not isinstance(value, list) or len(value) != size:
        raise ValueError(f"{name} 须有 {size} 个数值")
    return tuple(number(n, name) for n in value)


def intersects(a, b, box):
    """将线段的参数区间依次裁剪到两个坐标轴的范围。贴边也交由人工复核。"""
    start, end = 0.0, 1.0
    for i in (0, 1):
        delta = b[i] - a[i]
        low, high = box[i], box[i+2]
        if not delta:
            if not low <= a[i] <= high:
                return False
            continue
        t, u = (low-a[i])/delta, (high-a[i])/delta
        start, end = max(start, min(t, u)), min(end, max(t, u))
        if start > end:
            return False
    return True


def crossings(path, blocks):
    """核对表和矢量图使用同一批相交结果，线段序号从 1 起算。"""
    for name, box in blocks.items():
        for index, (a, b) in enumerate(zip(path, path[1:]), 1):
            if intersects(a, b, box):
                yield index, name


def route_screen(data, pending, report, field):
    if "geometry" not in data:
        report.append("- 无坐标筛查记录。须在同阶段底图核对全线、转弯和净距。")
        return
    geo = mapping(data["geometry"], "geometry")
    source = field(geo, "source", pending, "运输路线坐标出处")
    path, blocks = geo.get("path_m"), mapping(geo.get("blocks_m"), "blocks_m")
    if not isinstance(path, list) or len(path) < 2 or not blocks:
        raise ValueError("geometry 须列出至少两个路线点和一个避让范围")
    path = [vector(pt, 2, "path_m") for pt in path]
    segments = list(zip(path, path[1:]))
    if any(a == b for a, b in segments):
        raise ValueError("运输路线含连续重复点")
    for name, bounds in blocks.items():
        box = vector(bounds, 4, "blocks_m")
        if not name.strip() or box[0] >= box[2] or box[1] >= box[3]:
            raise ValueError("避让范围须有名称并按 xmin、ymin、xmax、ymax 填写")
    for index, name in crossings(path, blocks):
        pending.append(f"运输中心线第 {index} 段触及或穿过「{name}」避让范围，回查转折点和通行边界")
    report.append(f"- 中心线筛查　{len(segments)} 段 / {len(blocks)} 个矩形范围，依据 {source}。"
                  "不含车宽、转弯扫掠、坡度、净高及承载复核。")


def fire_screen(data, pending, report, field):
    fire = mapping(data.get("fire", {}), "fire")
    if not fire:
        pending.append("缺消防通行依据、出入口及临时消防车道复核")
        return
    unknown = fire.keys() - {"source", "gates", "mode", "width_m", "clear_m", "turn_m", "height_m",
                             "single_reason", "end_review", "external_review", "to_building"}
    if unknown:
        raise ValueError("未识别的 fire 字段：" + "、".join(sorted(unknown)))
    source = field(fire, "source", pending, "消防通行依据")
    gates, mode = fire.get("gates"), fire.get("mode")
    if type(gates) is not int or gates < 1:
        pending.append("消防通行出入口数须为正整数")
    elif gates == 1:
        field(fire, "single_reason", pending, "仅设一个出入口的受限条件")
        if mode not in ("loop", "end"):
            pending.append("单出入口须核实场内环形路或尽端回车场（3.1.3）")
    if mode not in ("loop", "end", "external"):
        pending.append("缺消防通行形式 loop、end 或 external")
    elif mode == "external":
        field(fire, "external_review", pending, "周边道路满足通行和灭火救援要求的复核依据")
    modes = {"loop": "环路", "end": "尽端回车", "external": "利用周边道路"}
    form = modes.get(str(mode), "待核")
    report.append(f"- 消防通行　出入口 {gates if type(gates) is int else '待核'}，形式 {form}，"
                  f"依据 {source}（GB/T 50720 第 3.1、3.3 节）")
    for key, label in (("width_m", "净宽"), ("clear_m", "净空高度")):
        if key not in fire:
            pending.append("缺临时消防车道" + label)
            continue
        value = number(fire[key], key)
        report.append(f"- 临时消防车道{label}　{value} m，核对值 4 m（3.3.2）")
        if value < 4:
            pending.append(f"临时消防车道{label}不足 4 m（3.3.2）")
    if mode == "end":
        field(fire, "end_review", pending, "环形布置困难、长边通行及救援场地复核依据")
        if "turn_m" not in fire or "height_m" not in fire:
            pending.append("缺尽端回车场两边尺寸或在建工程高度")
        else:
            w, d = vector(fire["turn_m"], 2, "turn_m")
            height = number(fire["height_m"], "height_m")
            if height <= 0:
                pending.append("在建工程高度须为正值")
            report.append(f"- 回车场　{w} m × {d} m，在建工程高 {height} m（3.3.2）")
            if min(w, d) < 12:
                pending.append("尽端回车场不足 12 m × 12 m（3.3.2）")
            elif height > 100 and min(w, d) < 18:
                # “不宜”作为复核提示，不能误报为强制不合格。
                report.append("- 提醒　高度超过 100 m，回车场不宜小于 18 m × 18 m，请专项复核。")
    for key in ("single_reason", "end_review", "external_review"):
        if fire.get(key):
            report.append(f"- 通行条件　{fire[key]}")
    gaps = fire.get("to_building", [])
    if not isinstance(gaps, list):
        raise ValueError("to_building 须为列表")
    for gap in gaps:
        mapping(gap, "to_building 每项")
        pair = field(gap, "pair", pending, "临设与在建工程名称")
        basis = field(gap, "source", pending, "防火间距量测依据")
        kind = gap.get("kind")
        if not isinstance(kind, str) or kind not in GAPS or "gap_m" not in gap:
            pending.append(f"{pair} 缺在建工程对应类别或最近间距，临设之间另查表 3.2.2")
            continue
        label, minimum = GAPS[kind]
        distance = number(gap["gap_m"], "gap_m")
        report.append(f"- {pair}　{label}，{distance} m，核对值 {minimum} m，依据 {basis}（3.2.1A）")
        if distance < minimum:
            pending.append(f"{pair} 距在建工程不足 {minimum} m（3.2.1A）")
    if not gaps:
        report.append("- 未录入对在建工程的间距数值，须查专业复核记录。")
    report.append("- 临设相互间距另查表 3.2.2。核查车道承载、标识、救援场地适用条件和投入时间。")


def assess(row, pending, report, field):
    """只在该阶段收集问题，防止更改某一期资料导致其他已核阶段失效。"""
    data = mapping(row.get("checks", {}), "checks")
    unknown = data.keys() - ITEMS.keys() - {"layout", "fire", "geometry"}
    if unknown:
        raise ValueError("未识别的 checks 字段：" + "、".join(sorted(unknown)))
    layout = field(data, "layout", pending, "经核准可显示的布置关系", visible=True)
    report.extend(["", "### 布置依据与筛查", ""])
    for key, title in ITEMS.items():
        record = mapping(data.get(key, {}), key)
        if not record:
            pending.append(f"缺 {key} · {title}")
            continue
        result = field(record, "result", pending, title)
        source = field(record, "source", pending, title + "的依据")
        if result in ("无", "不适用", "已核", "通过", "同上", "无此项", "N/A", "不涉及"):
            pending.append(f"{title} 须写明布置结论或不适用的原因")
        report.append(f"- {title}　{result}　依据 {source}")
    fire_screen(data, pending, report, field)
    route_screen(data, pending, report, field)
    report.extend([f"- 可见布置　{layout or '待补'}", ""])
    return layout
