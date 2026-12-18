"""按标段与施工阶段核查场布，按眼点、朝向和可见关系准备各机位。"""
import argparse
import json
from pathlib import Path
import sys

from image_tasks import ImageTask, announce, prompt_sheet, review_status
import site_records
import site_standards
import site_cameras
import site_sequence
from site_schedule import Schedule


ANGLES = (
    ("overview", "全场俯视", "施工总平面布置", "高位近垂直俯视全场，场界和分区完整可辨，保留进场道路接点"),
    ("access", "进场运输", "施工部署", "从入口上方沿进场方向斜俯视，连贯呈现道路转折、接驳和到达位置"),
    ("work", "作业面衔接", "专业施工方案", "从作业面一侧反向斜鸟瞰，交代材料来向、周转空间、工作面及邻区关系"),
)


def field(row, key, problems, title, *, visible=False):
    value = row.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f"{key} 须为文字")
    value = value.strip()
    if not value:
        problems.append("缺" + title)
    # 依据本身也可能带有保留意见。即使四项画面描述齐全，也不能据此放行。
    elif any(t in value for t in ("待核", "待确认", "待定", "未核", "未确认", "未知", "待补", "尚未确定")):
        problems.append(title + "尚未确定")
    if visible and (len(value.splitlines()) > 1 or value.startswith("/") or
                    any(t in value.lower() for t in ("\\", ":/", "file:", "../"))):
        raise ValueError(f"{key} 为可外发的单行描述，文件指引须放在本地依据中")
    return value


def notes(row, key):
    values = row.get(key, [])
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError(f"{key} 须为非空文字组成的列表")
    return [v.strip() for v in values]


def plan(spec, gray=False, *, audit=False, schedule=None):
    return _plan(site_sequence.bind(spec, schedule), gray, audit=audit)


def _plan(spec, gray, *, audit=False):
    if not isinstance(spec, dict) or not isinstance(spec.get("stages"), list) or not spec["stages"]:
        raise ValueError("stages 须列出至少一个实际布置阶段")
    issues = notes(spec, "pending")
    local = spec.get("local_only", False)
    if type(local) is not bool:
        raise ValueError("local_only 须为布尔值")
    scope = spec.get("scope")
    strict = "scope" in spec or "frame" in spec or "sequence" in spec or any(
        isinstance(r, dict) and ("checks" in r or "cameras" in r) for r in spec["stages"])
    if local and strict:
        raise ValueError("局部原图不能代替全场依据，local_only 与 scope、checks 分开使用")
    strict = strict or (audit and not local)
    basis = field(spec, "basis", issues, "底图及部署出处")
    base = field(spec, "base", issues, "场界与固定参照", visible=True)
    review = ["# 分阶段场布核对单", "", f"底图与部署依据　{basis or '待补'}", "",
              "按标段选择机位，不能替代正式施工总平面图。逐段核对路线、作业空间、临设变动和图例。", ""]
    if "sequence" in spec and spec.get("font", "微软雅黑") not in ("宋体", "微软雅黑"):
        raise ValueError("场布组图 font 仅支持宋体或微软雅黑")
    if local:
        review += ["仅限局部作业区。未核全场，不推导出入口、通行条件和防火间距。", ""]
    elif strict:
        if not isinstance(scope, str) or scope not in site_standards.SCOPES:
            issues.append("缺图纸范围 scope，施工总平面填 overall，单位工程现场平面填 unit")
        else:
            review += [site_standards.SCOPES[scope], ""]
        review += ["仅筛查所填资料与部分数值，未验证原图、全部规范或专项设计，不作为合规结论。", ""]
        if not spec.get("landmarks"):
            review += ["缺少固定参照 landmarks，不能进入三维生图和核图。", ""]
            issues.append("缺固定参照 landmarks")
    else:
        review += ["旧版备图记录，未核场布标准。新全场图须补齐 scope 与逐阶段 checks。", ""]
    if "sequence" in spec:
        review += ["计划取景日仅代表施工组织设想。仅在机位与图像核准后建立对照或索引。"
                   "剖开部位仅说明构造，不代表当期未施工。", ""]
    tasks, first, labels = [], {}, set()
    latest_overview = None
    identities, locks = {}, {}
    style = "全图黑白灰，按明度和纹理区分区域。" if gray else "材料固有色，低饱和度，自然日光。"
    for i, row in enumerate(spec["stages"], 1):
        if not isinstance(row, dict):
            raise ValueError(f"第 {i} 阶段须为对象")
        pending = issues + notes(row, "pending")
        label = field(row, "label", pending, "阶段名")
        if not label or label in labels:
            raise ValueError("阶段名 label 须非空且不重复")
        labels.add(label)
        source = field(row, "source", pending, "阶段依据")
        show = field(row, "show", pending, "当期作业与变化", visible=True)
        route = field(row, "route", pending, "出入口至作业面的路线", visible=True)
        yard = field(row, "yard", pending, "加工堆放及作业面关系", visible=True)
        landmarks = site_records.describe(spec, row, pending, field)
        details = notes(row, "details")
        review += [f"## {i:02d}　{label}", "", f"阶段依据　{source or '待补'}", ""]
        snapshot = row.get("_snapshot")
        if snapshot:
            review += snapshot["log"] + [""]
            if "visual" in snapshot:
                show = show.rstrip("。") + "。" + snapshot["visual"]
        for obj in spec.get("landmarks", []) + row.get("landmarks", []):
            if identities.setdefault(obj["id"], obj.get("label")) != obj.get("label"):
                raise ValueError(f"参照 {obj['id']} 在不同阶段指向不同名称，请区分对象编号")
            review.append(f"- {obj['id']}　{obj.get('label', '')}　{obj.get('note', '')}　"
                          f"落点 {obj.get('target', '')}　依据 {obj.get('source', '')}")
        review += [f"- 局部备选　{item}。核对本阶段母图、相邻参照与裁区。" for item in details]
        layout = site_standards.assess(row, pending, review, field) if strict else ""
        if strict:
            if "cameras" not in row:
                pending.append("缺分方向机位 cameras，旧配置须按本标段资料补录 frame 与 cameras")
                views = []
            else:
                views = site_cameras.describe(spec, row, pending, review, field, notes, locks)
            if snapshot and "view" in snapshot and snapshot["view"] not in {v[0] for v in views}:
                review.append("- 专题图所选机位不可用，保留其他有依据的机位。")
        else:
            angles = row.get("angles", ["overview", "work"] if local else [a[0] for a in ANGLES])
            if (not isinstance(angles, list) or "overview" not in angles or
                    any(k not in ("overview", "access", "work") for k in angles)):
                raise ValueError("angles 须含 overview，选配 access 和 work")
            if local and "access" in angles:
                pending.append("局部范围不能推演全场进场运输机位，门区细节限已核原图裁区")
            views = [a for a in ANGLES if a[0] in angles]
        if pending:
            # 未核的阶段不得作为后续参考，也不进入图片工具的输入文件。
            review += [f"- 待核　{reason}" for reason in pending] + [""]
            continue
        if snapshot:
            review.append("- 阶段对照候选　按同机位总览核对本期新增、保留与撤除。")
        if audit:
            review += ["本阶段可继续核查的机位：" + "、".join(v[0] for v in views) +
                       "。仍须对照原图和专项资料复核。", ""]
            continue
        facts = "".join(part.rstrip("。") + "。" for part in (base, show, route, yard, layout) if part)
        if snapshot:
            facts += site_sequence.STYLE
        if landmarks:
            facts += ("全场位置约束，不要求全入镜，显隐按本机位执行。" if strict
                      else "逐项保持这些可见关系，遮挡处不补画。") + landmarks
        for angle, title, section, camera in views:
            if spec.get("local_only") is True and angle == "overview":
                title, camera = "作业区总览", "仅保留核准原图内的局部作业区，不能外推全场或出入口"
            elif spec.get("local_only") is True and angle == "work":
                camera = "从作业面一侧斜俯视，保留原图可见的材料来向、周转空间及邻区关系，不外推全场"
            filename = f"site-{i:02d}-{angle}.png"
            # 总览先出。此时最近的总览在跨阶段时属于上期，换机位时属于本期。
            sources = (first.get("overview"), latest_overview, first.get(angle))
            refs = tuple(dict.fromkeys(f for f in sources if f))
            if angle == "overview":
                cue = ("保持首幅总览的取景、方向和场界，只改变本阶段已核作业及临设。"
                       if refs else "以核准定位资料为准，建立全组共用的场地参照和光照。")
                latest_overview = filename
            else:
                cue = ("以第一张参考图确定场界，按第二张保留本阶段布置，第三张只参考取景，不沿用早期作业状态。"
                       if angle in first else "服从本阶段总览的作业状态与设施位置，仅移动相机。")
            prompt = ("横版16:9，施工现场三维布置示意。" + facts + camera.rstrip("。") + "。" + cue +
                      "不镜像，不移动保留物，不凭空增设道路、设备或建筑。通道不穿过建筑或开挖面。"
                      "无文字、箭头、尺寸、图签、标识或水印。" + style)
            tasks.append(ImageTask(filename, f"{i:02d} {title}", prompt, refs))
            first.setdefault(angle, filename)
            review.append(f"- {section}　{title}　`{Path(filename).stem}`")
        review.append("")
    if audit:
        review.append("本次仅核对资料，未生成图片任务或变更参考库。")
    elif tasks:
        if not spec.get("landmarks"):
            review += [review_status(tasks), ""]
        review.append("逐幅确认同阶段各机位位置相符、同机位跨阶段变化有依据。")
    else:
        review.append("当前没有已具备定位资料的阶段，不发起场布生图。")
    return tasks, "\n".join(review) + "\n"


def prepare(spec, out, gray=False, *, library=None, check=None, approve=None, hide=(), guide=None, schedule=None):
    spec = site_sequence.bind(spec, schedule)
    tasks, review = _plan(spec, gray)
    if spec.get("landmarks") or check or approve or hide or guide or (library and library.exists()):
        if not spec.get("landmarks"):
            raise ValueError("核图和续图须先在配置中填写固定参照 landmarks")
        return site_records.run(spec, tasks, review, out, gray, library or out.parent/"site.local",
                                check, approve, hide, guide)
    out.mkdir(parents=True, exist_ok=False)
    (out/"review.local.md").write_text(review, encoding="utf-8")
    if tasks:
        (out/"image-prompts.md").write_text(
            "仅供备图预览。补全固定参照 landmarks 后再核图或续图。\n\n" +
            prompt_sheet("分阶段场布示意", tasks), encoding="utf-8")
    return tasks


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--spec", type=Path, help="本标段场布配置。只查时段可单独传 --schedule")
    cli.add_argument("--schedule", type=Path, help="与施组正文、横道图和网络图同版的进度计划 JSON")
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--monochrome", action="store_true")
    cli.add_argument("--library", type=Path, help="项目固定参考库，默认与配置同目录同名，后缀 .site.local")
    cli.add_argument("--guide", type=Path, help="首幅定位参考图，使用时各轮沿用同一份")
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--audit", action="store_true", help="仅核查资料，输出本地核对单，不读写参考库")
    action.add_argument("--check", nargs=2, metavar=("VIEW", "IMAGE"), help="核对机位无字图并准备标注页")
    action.add_argument("--approve", type=Path, help="含无字图和已确认 points.local.json 的核图目录")
    cli.add_argument("--hide", action="append", default=[], help="该机位不可见的参照，格式为 编号=原因")
    args = cli.parse_args()
    try:
        schedule = Schedule(site_records.read(args.schedule)) if args.schedule else None
        if not args.spec:
            if not schedule or args.check or args.approve or args.hide or args.guide or args.library:
                raise ValueError("请提供 --spec，或只传 --schedule 与 --out 核查时段")
            args.out.mkdir(parents=True, exist_ok=False)
            schedule.write(args.out)
            print(f"只核查计划，不生成画面。见 {args.out.resolve() / 'timeline.local.html'}")
            return
        spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
        if args.audit:
            if args.hide or args.guide or args.library:
                raise ValueError("--audit 不能与核图参数混用")
            _, review = plan(spec, args.monochrome, audit=True, schedule=schedule)
            from site_routes import route_sheet
            sheet = route_sheet(spec)
            args.out.mkdir(parents=True, exist_ok=False)
            if schedule:
                schedule.write(args.out)
                review += "\n[逐日查看作业安排和停工](timeline.local.html)\n"
            if sheet:
                (args.out/"routes.local.html").write_text(sheet, encoding="utf-8")
                review += "\n[运输路线坐标核对图](routes.local.html)\n"
            (args.out/"review.local.md").write_text(review, encoding="utf-8")
            print(f"仅核查资料，结果见 {args.out.resolve() / 'review.local.md'}")
            return
        # 命令行新建全场任务默认核查。旧版函数接口仍可读取原有机位清单。
        if isinstance(spec, dict) and not spec.get("local_only"):
            spec.setdefault("scope", "")
        library = args.library or args.spec.with_suffix(".site.local")
        tasks = prepare(spec, args.out, args.monochrome, library=library, check=args.check,
                        approve=args.approve, hide=args.hide, guide=args.guide, schedule=schedule)
    except (OSError, ValueError, ImportError) as exc:
        cli.exit(2, f"未完成场布准备，{exc}\n")
    if tasks and spec.get("landmarks"):
        announce(args.out, tasks)
    else:
        print(f"场布备图与核对状态见 {args.out.resolve() / 'review.local.md'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
