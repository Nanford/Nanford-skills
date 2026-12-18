"""准备阶段对照、构件定位、危大部位或穿插施工图的底图提示词和离线标注页。"""
import argparse
import json
from pathlib import Path
import sys

from architecture import VIEWS, architecture_review, visual_text, wording
from facades import opening_prompt, visible_faces
from image_tasks import ImageTask, announce, prompt_sheet, review_status
from series_prompts import common, continuity_checks, shot
from site_sequence import STYLE

ROOT = Path(__file__).resolve().parents[1]
MODES = {"phases": "施工阶段对照图", "parts": "构件位置示意图",
         "risks": "危大工程分布与部位对应图", "overlap": "穿插施工示意图"}


def use_focus(spec):
    """新建筑任务默认主图配特写。旧版配置保留原排版。"""
    return spec.get("layout") == "focus" or (
        "layout" not in spec and "view" in spec and len(spec["items"]) <= 3)


def required(row, keys):
    for key in keys:
        if not isinstance(row, dict) or not isinstance(row.get(key), str) or not row[key].strip():
            raise ValueError(f"{key} 必须是非空文字")


def validate(spec):
    required(spec, ["mode", "base", "basis"])
    mode = spec["mode"]
    if mode not in MODES:
        raise ValueError("不支持的组图类型")
    if mode == "overlap":
        required(spec, ["window"])
    rows = spec.get("items")
    # 仅有一个可辨部位也能独立标注，阶段对照和穿插关系至少涉及两项。
    minimum = 2 if mode in ("phases", "overlap") else 1
    if not isinstance(rows, list) or not minimum <= len(rows) <= 6:
        raise ValueError(f"单张版面容纳 {minimum} 至 6 项，更多项目请分图排版")
    if mode != "parts" and any(k in spec for k in ("view", "layout", "assumptions")):
        raise ValueError("建筑视图和主图配特写仅适用于 parts")
    if (spec.get("layout", "labels") not in ("labels", "focus")
            or (use_focus(spec) and len(rows) > 3)):
        raise ValueError("layout 可用 labels 或 focus，后者每版 1 至 3 处")
    if "view" in spec:
        view = spec["view"]
        if not isinstance(view, str) or view not in VIEWS:
            raise ValueError("view 必须是 " + "、".join(VIEWS))
        required(spec, ["object", "setting"])
        if view in ("exterior", "frame"):
            required(spec, ["roof"])
        if view == "exterior":
            required(spec, ["facade"])
            if "facades" in spec or "primary_faces" in spec:
                opening_prompt(spec, visible_faces(spec))
        if view == "frame" and "facade" in spec:
            raise ValueError("结构图请省略 facade，已核定的建成外观用 exterior")
    if "assumptions" in spec:
        required(spec, ["assumptions"])
    if spec.get("font", "微软雅黑") not in ("宋体", "微软雅黑"):
        raise ValueError("font 仅支持宋体或微软雅黑")
    for key, limit in (("caption", 26), ("assumptions", 42)):
        if key in spec and len(visual_text(spec[key])) > limit:
            raise ValueError(f"{key} 最多 {limit} 字")
    for row in rows:
        required(row, ["label", "zone", "show", "source"])
        if "object" in row and row["object"] != spec.get("object"):
            raise ValueError("同一幅构件图的 object 必须一致，其他楼栋请分图核对")
        if "note" in row and len(visual_text(row["note"])) > 24:
            raise ValueError("局部说明 note 最多24字")
        # 保留旧版配置的画面提示。新配置可进一步指定引线应指向的可见对象。
        if mode == "parts" or "target" in row:
            required(row, ["target"])
        if len(row["label"]) > 16 or "\n" in row["label"]:
            raise ValueError("图内短标题限单行 16 字，详细内容放在 show 和本地图注")
    if mode == "phases" and len({r["label"] for r in rows}) != len(rows):
        raise ValueError("阶段标题重复，无法辨认各幅底图")


def prompts(spec, gray):
    mode = spec["mode"]
    if mode == "parts":
        rows = [dict(i, show=f"{visual_text(i['zone'])}，{visual_text(i['show'])}") for i in spec["items"]]
        fields = [shot(spec, rows, "first", spec.get("camera", ""))]
        if spec.get("facade"):
            fields.append(spec["facade"])
        if spec.get("view") == "exterior" and spec.get("primary_faces"):
            fields.append(opening_prompt(spec, visible_faces(spec)))
        view = spec.get("view", "context")
        label = "01 分解底图" if view == "exploded" else "01 原位底图"
        yield label, wording(view, common(spec), fields, gray)
        return
    base = ("横向16:9施工组织设计三维工程示意，主体完整入画，结构边界清晰。" + STYLE
            + common(spec, stage=mode=="phases") + "。仅表现核准的场地条件和构造。无文字、尺寸、图签、标识、引线和水印。"
            + ("全图黑白灰。" if gray else "保留材料固有色，按指定光源统一投影。"))
    if mode == "phases":
        for i, item in enumerate(spec["items"], 1):
            continuity = ("建立后续各阶段共用的机位和裁切。" if i == 1 else
                          "沿用已核首图的镜头、朝向、场地边界和固定参照，依据上一阶段推进，只改变当前进度。")
            yield f"{i:02d} {item['label']}", base + shot(spec, [item], "stage", continuity) + f"。部位为{item['zone']}。"
    else:
        purpose = {
            "risks": "按已核清单和部位做空间索引，允许不同时段的部位合并示意，不暗示同时施工。",
            "overlap": "同一时段分区作业，各作业面只表现本时段状态。保持分区邻接关系，仅按已核剖面说明局部揭示范围。",
        }[mode]
        yield "01 共用底图", base + purpose + "".join(
            f"{item['zone']}，{item['show']}。" for item in spec["items"])


def board_html(config):
    """在本机嵌入排版所需字段。原文、证据与单体索引不写入网页。"""
    html = (ROOT/"assets"/"board.html").read_text(encoding="utf-8")
    payload = json.dumps(config, ensure_ascii=False).replace("<", r"\u003c")
    return html.replace("/*BOARD_CONFIG*/", payload)


def prepare(spec, out, gray=False, demo=False):
    validate(spec)
    mode, rows = spec["mode"], spec["items"]
    title = MODES[mode]
    guard = "合成示例，不用于投标" if demo else "仅本地待核，平台与输入范围获授权后方可外发"
    tasks = []
    for i, (label, prompt) in enumerate(prompts(spec, gray), 1):
        filename = f"phase-{i:02d}.png" if mode == "phases" else f"{mode}-base.png"
        # 第二阶段只引用首图，第三阶段起同时引用首图和上一阶段图。
        refs = (tasks[0].filename,) if tasks else ()
        if len(tasks) > 1:
            refs += (tasks[-1].filename,)
        tasks.append(ImageTask(filename, label, prompt, refs))
    checks = {"phases": "各幅同机位、同朝向、同边界，阶段顺序与计划一致，已完成构件不无故消失。",
              "parts": "核对构件外形和相邻参照，图中编号仅指部位，不推断施工时序、完成度或验收状态。",
              "risks": "危大清单逐项核对编号、名称、图示部位与阶段，标注点落在对应对象上，不据图推断危大类别。",
              "overlap": "以进度计划核对共同时间窗、施工区段与移交条件，不在同一位置叠画互斥工序。"}
    review = [f"# {title}核对单", "", guard, "", review_status(tasks), "",
              f"- [ ] {checks[mode]}", "- [ ] 复核所有标签、授权、匿名、配色与插图缩印效果。", ""]
    if mode == "overlap":
        review += [f"共同时间窗　{spec['window']}", "",
                   "本页仅排版人工提供的时段，不检验交集。涉及进度的场布任务先用 plan_site.py --schedule 核查。", ""]
    if mode in ("phases", "parts"):
        review += ["- [ ] "+c for c in continuity_checks()]
    if mode == "parts":
        review += ["核对单体　" + spec.get("object", "按以下依据逐项核实"), ""]
        review += ["- [ ] " + s for s in architecture_review(spec.get("view", "context"))]
        if spec.get("assumptions"):
            review += ["- [ ] 仅作意向表达，图注保留待核范围　" + spec["assumptions"]]
        if use_focus(spec):
            review += ["- [ ] 主图与侧栏为同一张无字底图，特写清晰，编号与目标一致，逐张核验单独导出的局部图。"]
        review.append("")
    review += [f"底图依据　{spec['basis']}", ""]
    if mode != "phases":
        review += ["逐项对照来源、分区和未标注原图。仅在放大图内能辨认目标、排除相邻对象时确认。"
                   "保存 points.local.json，按编号回查实际所见与原图落点。", ""]
    for i, row in enumerate(rows, 1):
        review += [f"- [ ] {i:02d}　{row['label']}　{row['zone']}　{row['show']}　依据 {row['source']}"]
        if mode != "phases":
            review += [f"  - 引线目标　{row.get('target', '从原图辨认具体构件，记录相邻参照')}"]
    # 只传画面描述和定位提示。工程来源、计划时段等记录不进入浏览器或生图输入。
    config = {"title": title, "mode": mode, "labels": [r["label"] for r in rows],
              "gray": gray, "demo": demo, "font": spec.get("font", "微软雅黑")}
    if mode == "parts":
        config.update(focus=use_focus(spec), caption=spec.get("caption", title),
                      assumptions=spec.get("assumptions", ""), notes=[r.get("note", "") for r in rows])
    if mode != "phases":
        config["cues"] = [{"zone": r["zone"], "show": r["show"], "target": r.get("target", "")} for r in rows]
    out.mkdir(parents=True, exist_ok=False)
    for name, body in (("image-prompts.md", prompt_sheet(title, tasks, demo)), ("review.local.md", "\n".join(review)),
                       ("board.local.html", board_html(config))):
        (out/name).write_text(body.rstrip()+"\n", encoding="utf-8")
    return tasks


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    src = cli.add_mutually_exclusive_group(required=True)
    src.add_argument("--demo", choices=tuple(MODES))
    src.add_argument("--spec", type=Path, help="本地核定的单个版面 JSON 对象")
    cli.add_argument("--monochrome", action="store_true")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        spec = json.loads((args.spec or ROOT/"examples"/"boards.json").read_text(encoding="utf-8-sig"))
        tasks = prepare(spec[args.demo] if args.demo else spec, args.out, args.monochrome, bool(args.demo))
        announce(args.out, tasks)
    except (OSError, ValueError) as exc:
        cli.exit(2, f"未完成组图准备，{exc}\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
