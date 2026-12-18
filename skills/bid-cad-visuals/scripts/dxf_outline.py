"""Limited, read-only parser for straight closed LWPOLYLINE outlines."""
from collections import Counter
from hashlib import sha256
from math import isfinite
import re

UNIT_M = {"mm": .001, "cm": .01, "m": 1., "in": .0254, "ft": .3048}
UNIT_CODE = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}


def verify_span(measured, expected, tolerance=.001):
    """比较同一对象、同一坐标轴的X向和Y向总跨度，不猜单位或自动交换轴。"""
    for pair in (measured, expected):
        if not isinstance(pair, (tuple, list)) or len(pair) != 2 or not all(
                type(x) in (float, int) and isfinite(x) and x > 0 for x in pair):
            raise ValueError("校尺需提供有效的X、Y向跨度，单位为米")
    if type(tolerance) not in (int, float) or not isfinite(tolerance) or not 0 <= tolerance < min(expected):
        raise ValueError("校尺容差无效")
    if any(abs(a-b) > tolerance+1.e-9 for a, b in zip(measured, expected)):
        raise ValueError(f"校尺不符，读得{measured[0]:.6g}×{measured[1]:.6g}米，"
                         f"依据为{expected[0]}×{expected[1]}米，请核图层、轴向、单位和换算比例")


def layer_role(layer):
    """图层名只用于排除明显干扰，不能作为外轮廓、尺寸或施工范围的证明。"""
    name = re.split(r"\$\d+\$|\|", layer.upper())[-1]
    parts = set(re.findall("[A-Z0-9]+", name))
    if parts & {"FURN", "FURNITURE", "FIXT", "FIXTURE", "FIXTURES"} or re.search(
            "家具|家俱|洁具|卫生器具", name):
        return "家具或器具"
    if parts & {"PAVE", "PAVING", "PAVEMENT"} or "铺装" in name:
        return "铺装"
    if parts & {"DIM", "DIMS", "DIMENSION", "ANNO", "TITLEBLOCK", "TEXT"} or re.search(
            "图框|图签|标注|尺寸线", name):
        return "图框或注记"
    return None


def _pairs(stream, digest):
    """逐对读取组码，合册 DXF 的块定义和填充数据不驻留内存。"""
    first = True
    for line in stream:
        other = stream.readline()
        digest.update(line)
        digest.update(other)
        if first:
            line = line.removeprefix(b"\xef\xbb\xbf")
            first = False
        if line.startswith(b"AutoCAD Binary DXF") or b"\0" in line or b"\0" in other:
            raise ValueError("不支持二进制DXF；请另存ASCII DXF")
        if not other:
            raise ValueError("DXF组码与内容不是成对出现")
        yield int(line), other.strip()


def _records(stream, digest):
    section = kind = None
    fields = []
    found = eof = False
    pairs = _pairs(stream, digest)
    for code, value in pairs:
        if eof:
            raise ValueError("DXF的EOF后仍有数据")
        if code == 0:
            if kind:
                yield kind, fields
                kind, fields = None, []
            if value == b"SECTION":
                key, section_name = next(pairs, (None, None))
                if section or key != 2 or not section_name:
                    raise ValueError("DXF区段不完整")
                section = section_name
                if section == b"ENTITIES":
                    if found:
                        raise ValueError("重复的ENTITIES区段")
                    found = True
            elif value == b"ENDSEC":
                section = None
            elif value == b"EOF":
                eof = True
            elif section == b"ENTITIES":
                kind = value.decode("ascii")
        elif section == b"HEADER" and (code, value) == (9, b"$INSUNITS"):
            key, unit = next(pairs, (None, None))
            if key != 70:
                raise ValueError("DXF单位声明不完整")
            yield "$INSUNITS", int(unit)
        elif kind and (code in (5, 8, 67, 410) or
                       (kind == "LWPOLYLINE" and code in (10, 20, 38, 42, 70, 90, 210, 220, 230)) or
                       (kind in ("TEXT", "MTEXT", "ATTRIB") and code in (1, 3, 10, 20))):
            try:
                decoded = value.decode("utf-8")
            except UnicodeDecodeError:
                decoded = value.decode("gb18030", errors="replace")
            fields.append((code, decoded))
    if section:
        raise ValueError("DXF缺少ENDSEC")
    if not eof or not found:
        raise ValueError("DXF缺少EOF" if not eof else "DXF缺少ENTITIES区段")


def get(fields, code, fallback=None):
    return next((value for key, value in fields if key == code), fallback)


def dxf_text(value):
    return re.sub(r"\\U\+([0-9A-Fa-f]{4})",
                  lambda match: chr(int(match[1], 16)), value)


def outline(fields):
    if not (int(get(fields, 70, "0")) & 1):
        raise ValueError("轮廓未闭合")
    if any(float(v) != 0 for k, v in fields if k in {38, 42, 210, 220}) or \
            float(get(fields, 230, "1")) != 1:
        raise ValueError("不支持弧段或非默认XY平面的轮廓")
    points = []
    x = None
    for k, v in fields:
        if k == 10:
            if x is not None:
                raise ValueError("顶点缺少Y坐标")
            x = float(v)
        elif k == 20:
            if x is None:
                raise ValueError("顶点缺少X坐标")
            points.append((x, float(v)))
            x = None
    if x is not None or int(get(fields, 90, str(len(points)))) != len(points):
        raise ValueError("顶点数量与声明不一致")
    if points and points[0] == points[-1]:
        points.pop()
    if not 3 <= len(points) <= 512 or not all(isfinite(v) for p in points for v in p):
        raise ValueError("顶点数量或坐标无效")
    return points


def inspect(path, *, notes=None):
    if path.suffix.lower() != ".dxf":
        raise ValueError("当前仅支持ASCII DXF，DWG请在本地另存")
    if path.stat().st_size > 512 * 1024 * 1024:
        raise ValueError("图纸超过512 MB；请在副本中单独导出所需图幅")
    digest, raw_unit = sha256(), None
    candidates, counts = [], Counter()
    with path.open("rb") as stream:
        for kind, fields in _records(stream, digest):
            if kind == "$INSUNITS":
                if raw_unit is not None and raw_unit != fields:
                    raise ValueError("DXF单位声明冲突，请核实来源并重新导出")
                raw_unit = fields
                continue
            layout = get(fields, 410)
            paper = get(fields, 67, "0") == "1" or (layout or "Model").lower() != "model"
            if not paper:
                counts[kind] += 1
            if notes is not None and kind in ("TEXT", "MTEXT", "ATTRIB"):
                # ATTRIB 的组码 3 不是多行正文；仅 MTEXT 需要拼接续行。
                value = "".join(v for k, v in fields if k == 1 or (kind == "MTEXT" and k == 3))
                notes.append({"handle": get(fields, 5), "layer": dxf_text(get(fields, 8, "0")),
                              "space": "paper" if paper else "model", "layout": layout,
                              "kind": kind, "text": dxf_text(value),
                              "insert_xy": [get(fields, 10), get(fields, 20)]})
            # 图签常在布局中。可查其文字，但纸空间图框永远不作建筑轮廓。
            if kind == "LWPOLYLINE" and not paper:
                candidate = {"handle": get(fields, 5), "layer": dxf_text(get(fields, 8, "0"))}
                try:
                    candidate["outline_xy"] = outline(fields)
                except ValueError as exc:
                    candidate["issue"] = str(exc)
                candidates.append(candidate)
    return {"name": path.name, "sha256": digest.hexdigest(),
            "unit_code": raw_unit or 0, "unit": UNIT_CODE.get(raw_unit),
            "entity_counts": dict(counts), "candidates": candidates}
