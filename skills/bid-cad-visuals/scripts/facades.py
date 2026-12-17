"""按墙面、楼层核对手工读出的门窗洞口。程序不从像素猜测门窗或设计要求。"""
from hashlib import sha256
from math import isfinite
from pathlib import Path

from architecture import visual_text


EXTERIOR_ANGLES = {"front", "oblique", "roof", "overhead", "side", "rear"}
# 效果图的视觉复核阈值。仅用于竖线已校正、整面可见的照片，非工程公差。
MAX_SHIFT = 0.025
MAX_WIDTH_RATIO = 1.25


def number(value):
    return type(value) in (int, float) and isfinite(value)


def visible_faces(spec, row=None, angle=None):
    primary = spec.get("primary_faces", [])
    default = [] if angle in ("side", "rear") else primary
    if angle == "front" and isinstance(primary, list):
        default = primary[:1]
    faces = primary if row is None else row.get("faces", default)
    table = spec.get("facades", {})
    if not isinstance(table, dict) or not isinstance(faces, list) or not faces:
        raise ValueError("缺立面清单或观察面的依据，核对后填写 primary_faces、facades 和补图 faces")
    if any(not isinstance(f, str) or f not in table for f in faces) or len(set(faces)) != len(faces):
        raise ValueError("可见面重复或没有对应的立面清单")
    if row is not None:
        main = visible_faces(spec)[0]
        if angle == "rear" and main in faces:
            raise ValueError("背面不能套用首图入口面，须另核背面和相邻端墙")
        if angle in ("front", "oblique") and main != faces[0]:
            raise ValueError("同面换机位须保持首图主立面")
        if angle == "front" and len(faces) != 1:
            raise ValueError("正对主立面时不应同时展开侧墙")
    return faces


def layout(spec, key):
    face = spec["facades"][key]
    if not isinstance(face, dict) or not isinstance(face.get("source"), str) or not face["source"].strip():
        raise ValueError("立面缺平面或立面图依据")
    label = visual_text(face.get("label"))
    anchors = visual_text(face.get("anchors"))
    floors = face.get("openings")
    types = spec.get("opening_types", {})
    if not isinstance(floors, dict) or not floors or not isinstance(types, dict):
        raise ValueError("按楼层列出 openings，核实为实墙时该层填空列表")
    details, used = [], {}
    for floor, slots in floors.items():
        floor = visual_text(floor)
        if not isinstance(slots, list):
            raise ValueError("每层洞口须为有序列表")
        previous, doors, order = 0, 0, []
        for slot in slots:
            if not isinstance(slot, list) or len(slot) != 3:
                raise ValueError("每个洞口填写类型、中心占比和宽度占比")
            kind, x, w = slot
            if not isinstance(kind, str) or kind[:1] not in ("窗", "门") or kind not in types:
                raise ValueError("门窗类型须以门或窗开头，并在 opening_types 中说明外观")
            if not (number(x) and number(w) and w > 0 and previous < x-w/2 and x+w/2 < 1):
                raise ValueError(f"{label}{floor}洞口重叠、越界、乱序或未留墙垛")
            previous = x+w/2
            used[visual_text(kind)] = visual_text(types[kind])
            doors += int(kind.startswith("门"))
            order.append(f"{kind}（中心约{x:.1%}，宽约{w:.1%}）")
        if doors > 1:
            access = face.get("access", {})
            uses = access.get(floor) if isinstance(access, dict) else None
            if (not isinstance(uses, list) or len(uses) != doors or
                    any(not isinstance(v, str) or not v.strip() for v in uses)):
                raise ValueError(f"{label}{floor}有多个门洞，须按图逐个核实通往的房间或出入口，填入 access")
        sequence = "、".join(order) or "整面实墙，不开洞"
        details.append(f"{floor}共{len(slots)-doors}个窗洞、{doors}个门洞，{sequence}")
    return f"{label}，{anchors}。" + "。".join(details), used


def opening_prompt(spec, faces):
    lines, styles = [], {}
    for face in faces:
        text, used = layout(spec, face)
        lines.append(text)
        styles.update(used)
    lines += [f"{kind}为{style}" for kind, style in styles.items()]
    return ("严格按各墙面从室外正对时的左至右顺序布置。比例按透视前的整面墙宽计，只控制布局，"
            "不把字母、百分数或标记画进图里。" + "。".join(lines) +
            "。每个双扇门只占一个洞口，窗格不拆成多樘窗。保留墙角、窗间墙和实墙，不为对称或填空增开门窗。"
            "保持窗框分格、窗台高度、门扇、雨篷和落地关系。未列面的开口不作推测，调整机位避开")


def photo(path):
    from PIL import Image
    path = Path(path)
    with Image.open(path) as img:
        if img.format not in ("JPEG", "PNG"):
            raise ValueError("核对图只接受 PNG、JPEG")
        img.load()
        return sha256(path.read_bytes()).hexdigest(), img.size


def measure(spec, face, observed, size, first=None):
    """校正两点透视。x沿同一平面，h取两端同标高范围的像高。"""
    if not isinstance(observed, dict) or not isinstance(observed.get("checked"), str) or not observed["checked"].strip():
        raise ValueError("缺实际观察记录，须核实窗格、门扇、墙垛、方向与外部参照")
    wall = observed.get("wall", [])
    if not isinstance(wall, list) or len(wall) != 4 or not all(map(number, wall)):
        raise ValueError("按原图像素填写左墙角、右墙角、左端墙高、右端墙高")
    left, right, hl, hr = wall
    if not (0 <= left < right <= size[0] and 0 < min(hl, hr) <= max(hl, hr) <= size[1]):
        raise ValueError("墙角或墙高超出画面，遮挡或裁切的立面不能当成完整立面")
    def ratio(x):
        return (x-left)*hr / ((x-left)*hr + (right-x)*hl)

    floors = spec["facades"][face]["openings"]
    actual = observed.get("openings")
    if not isinstance(actual, dict) or set(actual) != set(floors):
        raise ValueError("实见楼层不全或多出楼层")
    result = {}
    for floor, expected in floors.items():
        seen = actual[floor]
        if not isinstance(seen, list) or len(seen) != len(expected):
            raise ValueError(f"{floor}门窗洞口数量与核定立面不符")
        previous = left
        result[floor] = []
        for i, (slot, ref) in enumerate(zip(seen, expected)):
            if not isinstance(slot, list) or len(slot) != 3 or slot[0] != ref[0]:
                raise ValueError(f"{floor}第{i+1}处洞口类型、分格或次序不符")
            kind, a, b = slot
            if not (number(a) and number(b) and previous < a < b < right):
                raise ValueError("实见洞口乱序、重叠或超出该墙面")
            previous = b
            x, w = (ratio(a)+ratio(b))/2, ratio(b)-ratio(a)
            checks = [("立面记录", ref)]
            if first is not None:
                checks.append(("首幅同面图", first[floor][i]))
            for title, (_, cx, width) in checks:
                if abs(x-cx) > MAX_SHIFT or max(w/width, width/w) > MAX_WIDTH_RATIO:
                    raise ValueError(f"{floor}第{i+1}处{kind}与{title}位置或宽度不符，请复核并用首图返修")
            result[floor].append([kind, x, w])
    return result


def check_photos(spec, targets, observations, base, primary):
    """核对输入文件及手工像素记录。只把通过核对的文件指纹传给排版页。"""
    if not primary or not targets or not isinstance(observations, dict) or set(observations) != set(targets):
        raise ValueError("须提交已核首图和每幅外观续图的实见记录")
    checked, first, hashes = {}, {}, set()
    for name, faces in targets.items():
        row = observations[name]
        if not isinstance(row, dict) or not isinstance(row.get("file"), str) or not row["file"].strip():
            raise ValueError(f"{name} 缺实际图片")
        digest, size = photo(base / row["file"])
        if digest != str(row.get("sha256", "")).lower() or (name == primary["filename"] and digest != primary["sha256"]):
            raise ValueError(f"{name} 与核图记录或核准首图不一致，请重新核对")
        if digest in hashes:
            raise ValueError("不同机位不得重复同一张底图")
        hashes.add(digest)
        if not isinstance(row.get("faces"), dict) or set(row["faces"]) != set(faces):
            raise ValueError(f"{name} 可见面与计划不符，请复核朝向和端墙")
        readings = {}
        for face in faces:
            try:
                readings[face] = measure(spec, face, row["faces"][face], size, first.get(face))
            except ValueError as exc:
                raise ValueError(f"{name} {face} {exc}") from exc
            first.setdefault(face, readings[face])
        checked[name] = dict(sha256=digest, measured=readings)
    return checked
