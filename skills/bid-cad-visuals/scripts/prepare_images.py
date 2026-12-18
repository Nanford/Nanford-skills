"""依据已核实的轮廓或施工场景准备本地生图素材，不联网。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from architecture import architecture_review, wording
from bid_visuals import ROOT, add_span_arguments, build_model
from cpu_png import Plate
from dxf_outline import inspect, UNIT_M
from image_tasks import ImageTask, announce, prompt_sheet, review_status
from visual_routes import ROUTES

VIEWS = (
    ("01-birdseye", "建筑体量鸟瞰图", "从局部坐标+X、+Y方向的斜上方看，给出清楚的平面轮廓和凹凸关系。"),
    ("02-low-angle", "建筑体量低视角图", "沿局部坐标−Y方向从低处斜看，不把镜头朝向当作实际入口。"),
    ("03-side", "建筑体量侧向轴测图", "从局部坐标−X、+Y方向斜上方看，保持第1张图的建筑几何，仅切换观察方向。"),
)


def brief(model, monochrome=False, aspect="3:2"):
    xy = model["footprint_local_m"]
    dims = model["dimensions_m"]
    scale = max(dims["width"], dims["depth"])
    geometry = "、".join(f"({x/scale:.6f}, {y/scale:.6f})" for x, y in xy)
    common = (
        f"为施工组织设计制作一张清晰、克制的建筑体量效果示意图，横版{aspect}。"
        "若同时给出轮廓参考图，严格保持其轮廓形状与内外转折；X向右，Y向上。"
        f"同一建筑的归一化平面顶点依次为{geometry}，末点连回首点。"
        f"相对体量高度为{dims['height']/scale:.6f}，与轮廓坐标使用相同的相对比例。"
        "表现一个等高的概念体量，平顶仅是示意边界，并非屋面设计。"
        "不要镜像、旋转平面后当成相同朝向、增减转折、推断门窗、层数或材料。"
        "使用中性浅灰体块、柔和日光和干净浅色背景；不加入周边建筑、道路、绿化、施工机械、人员、企业标识或文字。"
    )
    if monochrome:
        common += "全图只用黑白灰，靠明暗区分相邻面。"
    if model["kind"] == "synthetic-demo":
        common += "这是合成样例，不是真实工程。在左上角仅加一个小字DEMO。"
    result = []
    for number, (key, label, camera) in enumerate(VIEWS):
        continuity = "" if number == 0 else "第一张参考为已核首图，轮廓图辅助校核。只移动相机，严格保持首图的体量、材质、光向与背景。"
        result.append({"key": key, "label": label, "prompt": common + camera + continuity})
    return result


def outline_png(xy, path, monochrome=False):
    size, pad = 800, 64
    width, depth = max(x for x, _ in xy), max(y for _, y in xy)
    scale = (size - 2*pad) / max(width, depth)
    points = [(size/2+(x-width/2)*scale, size/2-(y-depth/2)*scale, 0.) for x,y in xy]
    plate = Plate(size, size, (255,)*3 if monochrome else (250,251,252))
    plate.polygon(points, (220,)*3 if monochrome else (210,227,231))
    for a,b in zip(points, points[1:] + points[:1]):
        plate.edge(a,b,(40,)*3 if monochrome else (35,74,91),thickness=4,clip=False)
    plate.save(path)


def prepare(model, out, monochrome=False, aspect="3:2"):
    out.mkdir(parents=True, exist_ok=False)
    tasks = []
    for spec in brief(model, monochrome, aspect):
        # 后续视角始终参照鸟瞰首图，防止逐张继承上一视角的误差。
        refs = (tasks[0].filename, "outline-reference.png") if tasks else ("outline-reference.png",)
        key = spec["key"]
        tasks.append(ImageTask(f"{key}.png", f"{key} · {spec['label']}", spec["prompt"], refs))
    outline_png(model["footprint_local_m"], out / "outline-reference.png", monochrome)
    local = {key: value for key, value in model.items() if key != "views"}
    local["prepared_assets"] = {
        "aspect": aspect, "monochrome": monochrome,
        "outline-reference.png": sha256((out/"outline-reference.png").read_bytes()).hexdigest(),
        "geometry_fallback": "仅闭合直线轮廓+人工确认高度，无楼层、立面和施工细节",
    }
    (out/"geometry.local.json").write_text(json.dumps(local, ensure_ascii=False,
         indent=2, allow_nan=False)+"\n", encoding="utf-8")
    content = prompt_sheet("建筑体量多视角生图", tasks, model["kind"] == "synthetic-demo")
    (out/"image-prompts.md").write_text(content, encoding="utf-8")
    (out/"review.md").write_text(f"""# 生图核对单

{review_status(tasks)}

- [ ] 核对横版 {aspect} 构图与{'黑白灰输出，逐像素复核色彩' if monochrome else '招标文件配色限制'}。
- [ ] 生图平台和输入范围已有授权；未上传原图、图签、项目名、公司标识或本地证据文件。
- [ ] 逐视图核对CAD轮廓、凹口在不同方向下的相对位置、长宽关系及视线遮挡。
- [ ] 已核对高度与资料一致；未加无依据的门窗、楼层、道路、机械或构件。
- [ ] 三张图是同一建筑，不是三个类似建筑；任一图走形则返修，不交付。
- [ ] 按招标文件确认彩色、图注、匿名要求；注明“效果示意，非施工依据”。
""",encoding="utf-8")
    announce(out, tasks)


def scene(args):
    """只将人工核准的画面描述写入提示词，来源、排除依据与核图记录分开保存。"""
    route = ROUTES[args.profile]
    if any(not v.strip() for v in [args.subject, *args.show, *args.source, *args.exclude]):
        raise ValueError("场景、可见要素、排除项与依据均不得留空")
    visual = [args.subject, *args.show, *args.exclude]
    if any(any(c in s for c in "\r\n\\") or "://" in s for s in visual):
        raise ValueError("画面描述使用单行文字，文件路径和链接请放到 --source")
    detail = args.view == "detail"
    prompt = wording(args.view, args.subject, args.show, args.monochrome, args.aspect, work=not detail)
    prompt += route.scene + "不增加未经确认的周边工程、设施或工序。"
    if args.exclude:
        prompt += f"画面不出现{'、'.join(args.exclude)}。"
    facts = {"kind": "unreviewed-scene", "profile": args.profile, "subject": args.subject,
             "show": args.show, "exclude": args.exclude, "sources": args.source,
             "aspect": args.aspect, "monochrome": args.monochrome, "view": args.view}
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out/"scene.local.json").write_text(json.dumps(facts, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    kind = "原位节点" if detail else "工序示意"
    tasks = [ImageTask("01-detail.png" if detail else "01-scene.png", "01 " + kind, prompt)]
    (args.out/"image-prompts.md").write_text(prompt_sheet(kind+"生图", tasks), encoding="utf-8")
    checks = [route.check, *architecture_review(args.view), "逐项核对标段、图号、版次、补遗与施工阶段。",
              *(f"可见且位置关系正确：{s}" for s in args.show),
              *(f"未出现：{s}" for s in args.exclude),
              "已核实平台与输入授权，提示词及参考素材无项目身份信息。",
              "核查图内做法与防护，按最终插图尺寸检查可读性、颜色、匿名和图注。"]
    if args.monochrome:
        checks.append("复核成图确为灰度，并核查条款是否允许灰阶。")
    (args.out/"review.md").write_text(
        f"# {kind}核对单\n\n{review_status(tasks)}\n\n"
        + "".join(f"- [ ] {s}\n" for s in checks)
        + f"\n图注参考为{kind}，非现场实拍，非施工依据。\n", encoding="utf-8")
    announce(args.out, tasks)


def main(argv=None):
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="准备合成生图素材")
    demo.add_argument("--out", type=Path, default=ROOT/"outputs"/"imagegen-demo")
    build = sub.add_parser("prepare", help="准备真实图纸的本地待审生图素材")
    build.add_argument("drawing", type=Path)
    build.add_argument("--layer")
    build.add_argument("--handle")
    build.add_argument("--unit", choices=tuple(UNIT_M))
    add_span_arguments(build)
    build.add_argument("--height-m", type=float, required=True)
    build.add_argument("--height-source", required=True)
    build.add_argument("--out", type=Path, required=True)
    view = sub.add_parser("scene", help="依据已核实的施工部位与工序准备单幅示意图提示词")
    view.add_argument("--profile", required=True, choices=tuple(ROUTES))
    view.add_argument("--view", choices=("context", "detail"), default="context",
                      help="工序保留作业部位，detail 单独表现原位节点")
    view.add_argument("--subject", required=True, help="无项目名的作业部位和阶段")
    view.add_argument("--show", action="append", required=True, help="已核准的可见要素及相互关系，可重复")
    view.add_argument("--exclude", action="append", default=[], help="不得入画的内容，可重复")
    view.add_argument("--source", action="append", required=True, help="本地依据，含版次、图号或答疑位置，可重复")
    view.add_argument("--out", type=Path, required=True)
    for command, aspect in ((build, "3:2"), (view, "16:9")):
        command.add_argument("--monochrome", action="store_true", help="黑白灰提示，成图仍须核验")
        command.add_argument("--aspect", choices=("3:2", "16:9", "4:3"), default=aspect)
    args = cli.parse_args(argv)
    try:
        if args.command == "scene":
            scene(args)
            return
        if args.command == "demo":
            model = build_model(inspect(ROOT/"examples"/"demo-outline.dxf"),
                 "BUILDING", None, None, 6.4, "合成样例高度6.4m", True)
        else:
            model = build_model(inspect(args.drawing), args.layer, args.handle,
                 args.unit, args.height_m, args.height_source, False,
                 check_span_m=args.check_span_m, span_tolerance_m=args.span_tolerance_m)
        prepare(model, args.out, getattr(args, "monochrome", False), getattr(args, "aspect", "3:2"))
    except (ValueError, OSError) as exc:
        cli.exit(2, f"未完成素材准备：{exc}\n")


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf-8")
    main()
