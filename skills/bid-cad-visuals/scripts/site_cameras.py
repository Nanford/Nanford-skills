"""把同一底图上的机位换算为可核对的视线、可见点和各方向专用约束。"""
from math import atan2, degrees, hypot, isfinite
import re

from site_standards import mapping, vector


# 这些是观察任务。设施是否存在、采用哪几个机位，均由本标段资料决定。
ROLES = {
    "overview": ("全场俯视", "高位斜俯视，完整保留已核场界、周边接点、分区与主要通道，按视线定画面上方"),
    "access": ("进场运输", "沿进场段斜看，入口、路缘和首个转折按可见范围依次衔接，遮住的弯道不得拉直或穿墙"),
    "work": ("作业面衔接", "从作业面回望来料方向，交代交接位置、周转空间与作业边缘，不为露出后排物件搬动料堆"),
    "boundary": ("周边保护", "沿施工界面观察保留侧与作业侧，交代隔离的起止和通行缺口，不把既有用地画成堆场"),
    "fire": ("消防通行", "沿核准通道看转折、净空与救援操作面，区分回车和卸料，不用透视效果证明净距"),
    "utility": ("临水临电", "沿已核管线界面交代接入、交叉防护与去向，只表现可见设施，不透视地下、不补造接点"),
}


def bearing(dx, dy, axes):
    names = ("北", "东北", "东", "东南", "南", "西南", "西", "西北") if axes == "east-north" else (
        "图上", "图右上", "图右", "图右下", "图下", "图左下", "图左", "图左上")
    return names[int((degrees(atan2(dx, dy)) % 360 + 22.5) // 45) % 8]


def project(cam, axes, points, visible, issues):
    """地面参照的平面投影。只用跨视轴的点对判左右，不能据此判定遮挡或像素纵序。"""
    if axes == "relative":
        if "eye" in cam or "aim" in cam:
            raise ValueError("相对机位不用坐标，请核准坐标系后再填 eye 和 aim")
        return "按实物相对方向取景，不推测方位", [], []
    if axes not in ("east-north", "right-up") or not all(k in cam for k in ("eye", "aim")):
        issues.append("缺已核坐标方向或眼点、目标点")
        return "", [], []
    x, y = vector(cam["eye"], 2, "eye")
    u, v = vector(cam["aim"], 2, "aim")
    dx, dy = u-x, v-y
    length = hypot(dx, dy)
    if not length or not isfinite(length):
        raise ValueError("眼点和目标点须确定一个有效方向")
    direction = f"从{bearing(-dx, -dy, axes)}侧朝{bearing(dx, dy, axes)}看"
    if axes == "east-north":
        direction += f"（以北为零，顺时针约{round(degrees(atan2(dx, dy))) % 360}°）"
    positions = []
    for key in visible:
        if "xy" not in points[key]:
            issues.append("缺必见点平面位置 " + key)
            continue
        a, b = vector(points[key]["xy"], 2, "xy")
        front = ((a-x)*dx + (b-y)*dy)/length
        right = ((a-x)*dy - (b-y)*dx)/length
        if not isfinite(front) or not isfinite(right) or front <= 0:
            issues.append(f"{key} 不在机位前方，复核视线或画外原因")
            continue
        positions.append((front, right/front, key))
    if not positions:
        return direction, [], []
    low, high = min(positions, key=lambda p: p[1]), max(positions, key=lambda p: p[1])
    pair = [low[2], high[2]] if low[1] < -1e-6 and high[1] > 1e-6 else []
    order = [p[2] for p in sorted(positions)] if len({p[0] for p in positions}) == len(positions) else []
    return direction, pair, order


def require_detail(value, problems, name):
    if value in ("无", "待查", "同上", "已核", "通过", "不适用", "按招标文件", "按图纸", "按实际情况"):
        problems.append(name+"须给出本标段可查的具体内容")


def describe(spec, row, shared, report, field, notes, locks):
    """返回本阶段可用机位。资料缺口仅影响相关机位，首图未核则暂停其续图。"""
    frame = mapping(spec.get("frame", {}), "frame")
    axes = frame.get("axes")
    if axes not in ("east-north", "right-up", "relative"):
        shared.append("frame.axes 须为 east-north、right-up 或 relative")
    source = field(frame, "source", shared, "定向底图及坐标依据")
    tender = field(frame, "tender", shared, "本标段招标条款及补遗适用结论")
    require_detail(tender, shared, "招标适用结论")
    require_detail(source, shared, "定向依据")
    report.extend(["### 机位与标段依据", "", "招标及补遗　"+tender, "定向依据　"+source, ""])
    cams = mapping(row.get("cameras", {}), "cameras")
    if "angles" in row:
        raise ValueError("cameras 与旧 angles 不能混用")
    if "overview" not in cams:
        shared.append("缺本阶段 overview 总览机位，不能独立生成续图")
    fixed = {o["id"] for o in spec.get("landmarks", [])}
    points = {o["id"]: o for o in spec.get("landmarks", []) + row.get("landmarks", [])}
    # 首图总是先于侧视图，JSON 字段的书写顺序不影响引用。
    result, shots = [], set()
    for key in sorted(cams, key=lambda k: k != "overview"):
        if not re.fullmatch("[a-z][a-z0-9_-]{0,39}", key):
            raise ValueError("机位编号用小写字母开头，限字母、数字、短横线和下划线")
        cam = mapping(cams[key], key)
        unknown = cam.keys() - {"kind", "station", "target", "eye", "aim", "section", "source",
                                "focus", "exclude", "visible", "hidden", "pending", "left_right", "cut"}
        if unknown:
            raise ValueError("未识别的机位字段 " + "、".join(sorted(unknown)))
        kind = cam.get("kind")
        if not isinstance(kind, str) or kind not in ROLES or (key == "overview" and kind != "overview"):
            raise ValueError("overview 为首幅全场总览，其余机位按实际任务填写 kind")
        title, rule = ROLES[kind]
        issues = notes(cam, "pending")
        section = field(cam, "section", issues, "对应招标要求或施组段落")
        basis = field(cam, "source", issues, "本方向图纸及部署依据")
        station = field(cam, "station", issues, "观察位置", visible=True)
        target = field(cam, "target", issues, "观察目标", visible=True)
        focus = field(cam, "focus", issues, "本方向具体可见关系", visible=True)
        exclude = field(cam, "exclude", issues, "本方向禁画项", visible=True)
        cutaway = ""
        if "cut" in cam:
            cut = mapping(cam["cut"], "cut")
            if cut.keys() - {"open", "reveal", "keep", "source"}:
                raise ValueError("cut 仅接受 open、reveal、keep、source")
            ref = field(cut, "source", issues, "剖切大样或剖面出处")
            require_detail(ref, issues, "剖面出处")
            basis += "　剖切依据 " + ref
            opening, reveal, keep = (field(cut, k, issues, "剖切 "+k, visible=True)
                                     for k in ("open", "reveal", "keep"))
            for value in (opening, reveal, keep):
                require_detail(value, issues, "剖切边界及构造")
            cutaway = (f"仅在{opening}作局部剖切，显示{reveal}，完整保留{keep}。"
                       "切口边缘显示真实层次，其他区域不透明，不把剖切画成拆除、破损或未完工。")
        elif any(s in focus for s in ("剖开", "剖切", "揭开屋面", "透视地下")):
            issues.append("请在 cut 中限定剖面出处与揭示范围")
        for name, value in (("对应段落", section), ("机位出处", basis), ("观察位置", station),
                            ("观察目标", target), ("可见关系", focus), ("排除项", exclude)):
            require_detail(value, issues, name)
        if station == target:
            issues.append("观察位置和目标须能区分")
        visible = notes(cam, "visible")
        if visible != cam.get("visible", []):
            raise ValueError("visible 参照编号不能有首尾空白")
        hidden = mapping(cam.get("hidden", {}), "hidden")
        if len(set(visible)) != len(visible) or set(visible) & hidden.keys():
            raise ValueError("必见点不能重复或同时列入遮挡项")
        if (set(visible) | hidden.keys()) - points.keys():
            raise ValueError(f"{key} 引用了不属于该阶段的参照")
        if not 1 <= len(visible) <= 6 or not fixed.intersection(visible):
            issues.append("每图需一至六个必见标注点，其中至少一个为固定参照")
        missing = points.keys() - set(visible) - hidden.keys()
        if missing:
            issues.append("未说明可见或遮挡状态 " + "、".join(sorted(missing)))
        reasons = []
        for k in hidden:
            reason = field(hidden, k, issues, k+" 遮挡原因", visible=True)
            require_detail(reason, issues, k+" 遮挡原因")
            reasons.append(points[k]["label"]+"（"+reason+"）")
        direction, pair, order = project(cam, axes, points, visible, issues)
        if "left_right" in cam:
            manual = notes(cam, "left_right")
            if (manual != cam["left_right"] or len(set(manual)) != 2 or len(manual) != 2
                    or not set(manual) <= set(visible)):
                raise ValueError("left_right 必须是两个不同的必见点，依次在左和右")
            if axes != "relative":
                raise ValueError("有坐标时由视线计算左右，不叠加手填 left_right")
            pair = manual
        pose = (station, target) if axes == "relative" or not direction else (
            tuple(cam["eye"]), tuple(cam["aim"]))
        lock = (kind, pose, station, target)
        if key in locks and locks[key] != lock:
            issues.append("同编号机位跨期改变方向或取景，换机位请另用编号")
        if pose in shots:
            issues.append("同一机位重复取景，请合并或改用原图局部")
        if key != "overview" and not result:
            issues.append("本期总览未核，暂缓续图")
        def label(k):
            return points[k].get("label", k)
        cue = f"机位设在{station}，镜头朝向{target}，{direction}。{rule}。{focus.rstrip('。')}。"
        cue += "必须清楚可辨：" + "、".join(map(label, visible)) + "。"
        if pair:
            cue += f"画面左侧为{label(pair[0])}，右侧为{label(pair[1])}，不得左右互换。"
        if len(order) > 1:
            cue += "沿视线由近至远保持" + "、".join(map(label, order)) + "的地面次序。"
        if reasons:
            cue += "本机位不可见，保持原位且不补画：" + "、".join(reasons) + "。"
        cue += cutaway + "排除：" + exclude.rstrip("。") + "。"
        report.extend([f"#### {key}　{title}　{direction}", "", f"用途　{section}", f"依据　{basis}"])
        if axes != "relative":
            report.append(f"底图视线　{cam.get('eye', '缺眼点')} → {cam.get('aim', '缺目标点')}（仅核方向）")
        report.extend([cue, ""])
        if issues:
            report.extend(f"- 待核机位 {key}　{v}" for v in issues)
            if key == "overview":
                shared.append("总览机位依据不足")
            continue
        shots.add(pose)
        if not shared:
            locks[key] = lock
        result.append((key, title+" · "+station+"望"+target, section, cue))
    if not result and not shared:
        shared.append("缺可核机位")
    return result


def board_rule(spec, stage, view):
    key = view.split("-", 2)[2]
    cam = stage["cameras"][key]
    points = {o["id"]: o for o in spec["landmarks"] + stage.get("landmarks", [])}
    direction, pair, _ = project(cam, spec["frame"]["axes"], points, cam["visible"], [])
    return {"direction": direction, "focus": cam["focus"], "exclude": cam["exclude"],
            "left_right": cam.get("left_right", pair), "hidden": cam.get("hidden", {})}
