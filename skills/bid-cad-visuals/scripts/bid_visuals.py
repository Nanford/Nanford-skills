"""图筑：从受支持的ASCII DXF轮廓生成三维体量配图。"""
import argparse
import json
from math import isfinite
from pathlib import Path
import sys

from dxf_outline import inspect, layer_role, UNIT_M, verify_span
from volume import normalize, paint, VIEWS

ROOT = Path(__file__).resolve().parent.parent


def json_text(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)


def add_span_arguments(parser):
    parser.add_argument("--check-span-m", type=float, nargs=2, metavar=("X", "Y"),
                        help="独立核准的同一轮廓X向及Y向跨度，单位为米")
    parser.add_argument("--span-tolerance-m", type=float, help="校尺比较容差，默认0.001米")


def build_model(source, layer, handle, units, height, height_source, demo, *,
                check_span_m=None, span_tolerance_m=None):
    if not isfinite(height) or not 1e-6 < height <= 1e5 or not height_source.strip():
        raise ValueError("请输入有效米制高度及图纸依据")
    confirmed_unit = source["unit"]
    if not confirmed_unit and source["unit_code"] != 0:
        raise ValueError("当前不支持DXF声明的单位，请在CAD副本中转换")
    if units and confirmed_unit and units != confirmed_unit:
        raise ValueError("手工单位与DXF声明冲突，请核对原图")
    unit = confirmed_unit or units
    if not unit:
        raise ValueError("DXF未声明单位；核对后通过--unit指定")
    selected = [r for r in source["candidates"]
                if (layer is None or r["layer"] == layer)
                and (handle is None or (r["handle"] or "").casefold() == handle.casefold())]
    if len(selected) != 1:
        raise ValueError(f"匹配到{len(selected)}条轮廓；先inspect，再按图层或句柄指定一条")
    entity = selected[0]
    if "issue" in entity:
        raise ValueError(entity["issue"])
    conflict = layer_role(entity["layer"])
    if conflict:
        raise ValueError(f"图层指向{conflict}，不能直接用作单体体量。核准外边界后另存独立轮廓图层")
    xy, origin, (width, depth), area = normalize(entity["outline_xy"], UNIT_M[unit])
    calibration = {}
    if check_span_m is not None:
        tolerance = .001 if span_tolerance_m is None else span_tolerance_m
        verify_span([width, depth], check_span_m, tolerance)
        calibration = dict(check_span_m=list(check_span_m), span_tolerance_m=tolerance)
    elif span_tolerance_m is not None:
        raise ValueError("请同时指定 --check-span-m")
    return {
        "schema": "bid-cad-visuals/model-0.1",
        "kind": "synthetic-demo" if demo else "unreviewed-project-concept",
        "source": {"drawing": source["name"], "sha256": source["sha256"],
                   "unit": unit, "unit_source": "DXF $INSUNITS" if confirmed_unit else "用户确认",
                   "layer": entity["layer"], "entity_handle": entity["handle"], "origin_xy": origin,
                   **calibration},
        "footprint_local_m": xy,
        "dimensions_m": {"width": width, "depth": depth, "height": height},
        "footprint_m2": area, "height_source": height_source,
        "limits": ["单体闭合直线外轮廓", "水平平顶为体量边界，非屋面设计",
                   "无门窗、层数、场地或施工条件推断", "不作为施工依据"],
        "views": [{"file": file, "caption": label, "yaw_deg": yaw, "elevation_deg": angle}
                  for file, label, yaw, angle in VIEWS],
    }


def preview(demo):
    cards = "".join(f'<figure><a href="{file}"><img src="{file}" alt="{label}"></a>'
                    f'<figcaption>{i:02d}　{label}</figcaption></figure>'
                    for i,(file,label,_,_) in enumerate(VIEWS, 1))
    status = "合成样例 · 不用于投标" if demo else "图纸体量示意 · 待核对"
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>图筑｜施组三维配图</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#edf1f3;color:#263c48;font:16px/1.6 system-ui,"Microsoft YaHei",sans-serif}}main{{width:min(1200px,92vw);margin:9vh auto}}small{{color:#526773}}h1{{font-size:clamp(28px,5vw,54px);font-weight:650;letter-spacing:-.04em;margin:.2em 0}}p{{margin:0 0 2.4em}}section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:16px}}figure{{margin:0;background:white;border:1px solid #c7d6db}}img{{width:100%;display:block}}figcaption{{padding:10px 14px;border-top:1px solid #d5dfe3}}a:focus-visible{{outline:2px solid #18536a}}footer{{margin-top:18px;color:#526773}}
</style><main><small>{status}</small><h1>一个模型，三个视角</h1><p>图筑｜施工组织设计配图</p>
<section>{cards}</section><footer>点击图片打开1800×1200 PNG。画面不作为施工依据。</footer></main>
</html>"""


def output(model, destination, demo):
    destination.mkdir(parents=True, exist_ok=False)
    for file, _, yaw, elev in VIEWS:
        paint(model["footprint_local_m"], model["dimensions_m"]["height"], yaw, elev,
              destination / file, demo=demo)
    (destination / "model.json").write_text(json_text(model) + "\n", encoding="utf-8")
    (destination / "index.html").write_text(preview(demo), encoding="utf-8")
    print(f"已输出3张PNG、model.json和离线预览：{destination.resolve()}")


def main(argv=None):
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="生成自制图纸的验证样例")
    demo.add_argument("--out", type=Path, default=ROOT / "outputs" / "demo")
    info = sub.add_parser("inspect", help="检查DXF的单位、图层和轮廓")
    info.add_argument("drawing", type=Path)
    render = sub.add_parser("render", help="仅对已核实的单体轮廓出图")
    render.add_argument("drawing", type=Path)
    render.add_argument("--layer")
    render.add_argument("--handle")
    render.add_argument("--height-m", type=float, required=True)
    render.add_argument("--height-source", required=True)
    render.add_argument("--unit", choices=tuple(UNIT_M))
    add_span_arguments(render)
    render.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            source = inspect(ROOT / "examples" / "demo-outline.dxf")
            model = build_model(source, "BUILDING", None, None, 6.4, "合成样例高度6.4m", True)
            output(model, args.out, True)
        elif args.command == "inspect":
            print(json_text(inspect(args.drawing)))
        else:
            model = build_model(inspect(args.drawing), args.layer, args.handle,
                                args.unit, args.height_m, args.height_source, False,
                                check_span_m=args.check_span_m, span_tolerance_m=args.span_tolerance_m)
            output(model, args.out, False)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"未完成出图或检查：{exc}\n")


if __name__ == "__main__":
    main()

