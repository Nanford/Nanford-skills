"""核对计划、清单和作业面，生成分期状态。只将核准的可见描述交给画面层。"""
from collections import Counter
from copy import deepcopy

from architecture import visual_text
from site_schedule import integer, name_of, span
from site_standards import mapping


STYLE = ("写实施工现场，低饱和自然光，真实材料纹理、使用痕迹和接地阴影。"
         "保留实际周边环境，机械与人员仅按有依据的作业面配置。"
         "避免缩微玩具感、整齐复制的树阵、装饰性车流、发光箭头、悬浮标签和拼贴。")


def check_fields(obj, keys, title):
    unknown = mapping(obj, title).keys() - set(keys.split())
    if unknown:
        raise ValueError(f"{title} 含未识别字段 " + "、".join(sorted(unknown)))


def fact(row, key, title, *, public=False, limit=0):
    try:
        value = name_of(row, key)
    except ValueError:
        raise ValueError(f"{title} 缺 {key} 或含多行文字") from None
    if value in ("无", "同上", "已核", "通过", "按图纸", "按实际情况", "不适用") or any(
            token in value for token in ("待核", "未核", "未确认", "待确认", "待定", "未知", "待补")):
        raise ValueError(f"{title} 的 {key} 缺明确依据")
    if public:
        value = visual_text(value)
        if ":/" in value or "../" in value or value.startswith("/"):
            raise ValueError(f"{title} 本地路径不能进入画面")
        if limit and len(value) > limit:
            raise ValueError(f"{title} 的 {key} 超过 {limit} 字，请缩短图注")
    return value


def ids(row, key):
    keys = row.get(key, [])
    if not isinstance(keys, list) or any(not isinstance(k, str) or not k.strip() for k in keys):
        raise ValueError(key + " 须为非空文字组成的列表")
    if len(set(keys)) != len(keys):
        raise ValueError(key + " 存在重复项")
    return keys


def resource_data(seq, schedule):
    result = {}
    for key, r in mapping(seq.get("resources", {}), "resources").items():
        check_fields(r, "kind name total start_day end_day source", key)
        if r.get("kind") not in ("plant", "crew", "facility"):
            raise ValueError(f"{key} 资源类型须为 plant、crew 或 facility")
        fact(r, "name", key, public=True)
        fact(r, "source", key)
        integer(r.get("total"), key+" 总量")
        a, b = integer(r.get("start_day"), key+" 启用日"), integer(r.get("end_day"), key+" 末日")
        if not a <= b <= schedule.duration:
            raise ValueError(key+" 进退场区间不符")
        result[key] = r
    return result


def position(row, key, landmarks, camera):
    if not row.get("pin"):
        raise ValueError(f"{key} 缺少能在原图确认的标注位置，请先定位作业面")
    pin = name_of(row, "pin")
    if pin not in landmarks or pin not in camera.get("visible", []):
        raise ValueError(f"{key} 标注点 {pin} 缺定位或在选定机位不可见，换用可辨机位或另取局部")
    return pin


def risk_index(row, schedule, landmarks, camera, log):
    """危大部位引用可见对象。索引缺证不阻断独立的阶段图，不把风险作业加入生图描述。"""
    risks = row.get("risks", [])
    if not isinstance(risks, list):
        raise ValueError("risks 须为清单条目列表")
    result = []
    for r in risks:
        check_fields(r, "no label source drawing task pin note", "风险项")
        n = integer(r.get("no"), "清单序号")
        key = name_of(r, "task")
        if key not in schedule.tasks or not schedule.common([key]):
            raise ValueError(f"清单第{n}项找不到有效计划工作 {key}")
        pin = position(r, key, landmarks, camera)
        title = fact(r, "label", key, public=True, limit=16)
        note = fact(r, "note", key, public=True, limit=22)
        source, drawing = (fact(r, f, title) for f in ("source", "drawing"))
        time = schedule.duration_label(key)
        log.append(f"- 清单第{n}项　{title}　{pin}　关联工作 {key} {time}　{source}　{drawing}")
        result.append(dict(no=n, pin=pin, label=title, note=note, time=time))
    if len({r["no"] for r in result}) != len(result) or len({r["pin"] for r in result}) != len(result):
        raise ValueError("清单编号或落点重复，须拆分部位索引")
    return sorted(result, key=lambda r: r["no"])


def compose(row, seq, schedule, resources, previous, log):
    """以自然日为闭区间。自动取景日仅是计划示意，不等于现场状态。"""
    keys = ids(row, "activities")
    if not keys:
        raise ValueError("请按本期图幅指定 activities，不能凭计划名称推断作业位置")
    if not schedule.common(keys):
        raise ValueError("各项工作没有共同作业日，改为分阶段对照")
    floor, ceiling = previous + 1, schedule.duration
    visual, labels, reserved, amounts = [], [], set(), Counter()
    used = {}
    for key in keys:
        item = mapping(seq["works"].get(key, {}), key)
        check_fields(item, "label zone drawing bill method handover show pin after requires occupies use", key)
        label = fact(item, "label", key, public=True, limit=16)
        zone = fact(item, "zone", key, public=True, limit=18)
        show = fact(item, "show", key, public=True)
        if any(x in show for x in ("剖开", "剖切", "透视地下", "揭开屋面")):
            raise ValueError(f"{key} 局部揭示须在对应机位的 cut 单列依据")
        evidence = [fact(item, f, key) for f in ("drawing", "bill", "method", "handover")]
        log.append(f"- {key}　{schedule.tasks[key]['name']}　{schedule.duration_label(key)}　{zone}　"
                   + "　".join(evidence))
        occupied = set(ids(item, "occupies")) | {zone}
        if occupied & reserved:
            raise ValueError(f"{key} 与另一项共用作业面或独占通道，请核对分段、交接或拆时段")
        reserved.update(occupied)
        for before in ids(item, "requires"):
            if before not in schedule.tasks or not schedule.common([before]):
                raise ValueError(f"{key} 的前置工作 {before} 无有效计划")
            if schedule.tasks[before]["end"] >= schedule.tasks[key]["start"]:
                raise ValueError(f"{key} 在前置 {before} 交接前已开工，请核实分段移交计划")
        for rid, count in mapping(item.get("use", {}), key+" 资源分配").items():
            if rid not in resources:
                raise ValueError(f"{key} 缺资源 {rid} 的计划依据")
            r = resources[rid]
            amounts[rid] += integer(count, key+" 用量")
            if amounts[rid] > r["total"]:
                raise ValueError(f"{r['name']} 同期需求 {amounts[rid]} 超过计划 {r['total']}")
            floor, ceiling = max(floor, r["start_day"]), min(ceiling, r["end_day"])
            unit = {"plant":"台", "crew":"人", "facility":"处"}[r["kind"]]
            visual.append(f"{zone}的{r['name']}按{count}{unit}配置，不为展示数量挪动或复制")
            log.append(f"- {zone}　{r['name']} {count}{unit}　{r['source']}")
        visual.append(f"{zone}，{show}")
        labels.append(dict(label=label, zone=zone, task=key))
        used[key] = item
    for key in ids(row, "retain"):
        if key not in schedule.tasks or not schedule.common([key]) or key in keys:
            raise ValueError(f"保留项 {key} 缺有效前期工作或与在施项重复")
        item = mapping(seq["works"].get(key, {}), key)
        note = fact(item, "after", key, public=True)
        for f in ("drawing", "bill", "method"):
            fact(item, f, key)
        floor = max(floor, schedule.tasks[key]["end"]+1)
        visual.append("按计划保留"+note)
        used[key] = item
        log.append(f"- 保留　{key}　{note}　{item['drawing']}　{item['method']}")
    windows = schedule.common(keys, floor, ceiling)
    if not windows:
        raise ValueError("结合上期、完成面和资源进退场后无共同时间，请拆分阶段")
    auto = "day" not in row
    if auto:
        a, b = max(windows, key=lambda w:w[1]-w[0])
        day = (a+b)//2
    else:
        day = integer(row["day"], "取景日")
    if any(a <= day <= b for a, b in schedule.stops):
        raise ValueError(f"第{day}天为停工日，不安排作业画面")
    if not any(a <= day <= b for a, b in windows):
        raise ValueError(f"第{day}天不符合计划、阶段先后、完成面或资源进退场条件")
    for r in resources.values():
        if r["kind"] == "facility" and day > r["end_day"]:
            visual.append(f"{r['name']}已撤除，禁止复现")
    window = "、".join(span(a,b) for a,b in windows)
    log.append(f"- 共同可选时段　{window}。{'建议' if auto else '指定'}取景日为第{day}天。")
    other = [k for k,t in schedule.tasks.items() if t["start"] <= day <= t["end"] and k not in keys]
    if other:
        log.append("- 同期另有 " + "、".join(other)+"，须核对位置、通道及共用资源，未纳入本图不代表停工。")
    return dict(day=day, window=window, labels=labels, works=used, visual="。".join(visual))


def bind(spec, schedule):
    """保留原配置和旧图库的指纹。内部核对内容只能由计划推算。"""
    if not isinstance(spec, dict) or not isinstance(spec.get("stages"), list):
        raise ValueError("场布配置须包含 stages")
    for row in spec["stages"]:
        if not isinstance(row, dict) or "_snapshot" in row:
            raise ValueError("阶段须为对象，不能预填内部核对结果")
    if "sequence" not in spec:
        if schedule or any({"activities","day","retain","risks","board_camera"} & r.keys()
                           for r in spec["stages"]):
            raise ValueError("联动进度请按示例补齐 sequence 和 --schedule")
        return spec
    if not schedule or spec.get("local_only"):
        raise ValueError("sequence 需要 --schedule 与全场分阶段依据，不能从局部外推")
    spec = deepcopy(spec)
    seq = mapping(spec["sequence"], "sequence")
    check_fields(seq, "project source sha256 works resources", "sequence")
    if fact(seq, "project", "计划") != schedule.project:
        raise ValueError("进度计划与场布工程名称不一致")
    if "sha256" in seq and seq["sha256"] != schedule.stamp:
        raise ValueError("进度版次已变化，请重新核对工序和机位")
    source = fact(seq, "source", "进度版次")
    mapping(seq.get("works"), "works")
    if seq["works"].keys() - schedule.tasks.keys():
        raise ValueError("works 有计划中不存在的活动，先核进度版本")
    resources = resource_data(seq, schedule)
    previous = 0
    for row in spec["stages"]:
        log = ["### 取景日与作业面", "", f"计划依据　{source}", ""]
        snap = row["_snapshot"] = dict(log=log, stamp=schedule.stamp, resources=resources)
        try:
            snap.update(compose(row, seq, schedule, resources, previous, log))
        except ValueError as exc:
            if not isinstance(row.setdefault("pending", []), list):
                raise ValueError("pending 须为文字列表") from exc
            row["pending"].append(str(exc))
            continue
        previous = snap["day"]
        view = name_of(row, "board_camera") if "board_camera" in row else "overview"
        snap["view"] = view
        camera = mapping(mapping(row.get("cameras", {}), "cameras").get(view, {}), view)
        if not isinstance(camera.get("visible", []), list):
            raise ValueError("visible 须为参照编号列表")
        points = set()
        for owner in (spec, row):
            if not isinstance(owner.get("landmarks", []), list):
                raise ValueError("landmarks 须为参照列表")
            points.update(name_of(mapping(v,"参照"),"id") for v in owner.get("landmarks", []))
        if len(snap["labels"]) >= 2:
            try:
                pins = [position(snap["works"][x["task"]], x["task"], points, camera)
                        for x in snap["labels"]]
                if len(set(pins)) != len(pins):
                    raise ValueError("多个作业面共用同一落点")
                snap["overlap"] = [dict(x, pin=k) for x,k in zip(snap["labels"], pins)]
                log.append(f"- 分区穿插候选　{view}，须核机位、交接及实图。")
            except ValueError as exc:
                log.append(f"- 穿插标注待核　{exc}")
        try:
            snap["risks"] = risk_index(row, schedule, points, camera, log)
        except ValueError as exc:
            log.append(f"- 部位索引待核　{exc}。不将未核风险写入画面。")
    return spec


def storyboards(spec, frames, gray, log):
    """只用 site_records 已验指纹的原图与同版落点。派生版面不进入生图队列。"""
    base = dict(gray=gray, demo=spec.get("demo") is True, font=spec.get("font", "微软雅黑"))
    series = []
    for index, row in enumerate(spec["stages"], 1):
        snap = row["_snapshot"]
        prefix = f"site-{index:02d}-"
        if prefix+"overview" in frames:
            name, config = frames[prefix+"overview"]
            series.append(dict(file=name, digest=config["site"]["sha256"], day=snap["day"],
                               label=row["label"], note="、".join(x["label"] for x in snap["labels"])))
        view = prefix + snap.get("view", "overview")
        for mode, title in (("overlap", "分区穿插施工示意"), ("risks", "危大工程部位索引")):
            rows = snap.get(mode)
            if not rows:
                continue
            if view not in frames:
                log.append(f"- {row['label']}　{title}待核准 {view} 原图及落点。")
                continue
            name, config = frames[view]
            marks = {m["key"]:m for m in config["marks"]}
            if any(item["pin"] not in marks for item in rows):
                raise ValueError("组图落点与核准机位不一致")
            cuts = bool(row["cameras"][snap["view"]].get("cut"))
            entries = []
            for i, item in enumerate(rows, 1):
                mark = marks[item["pin"]]
                if mode == "overlap":
                    detail, note = item["zone"], mark["note"]
                else:
                    detail, note = item["time"], item["note"]
                entries.append(dict(no=item.get("no", i), label=item["label"], detail=detail, note=note,
                                    pixel=mark["pixel"]))
            footer = ("图示为计划同期作业，编号对应分区，不代表先后顺序" if mode == "overlap"
                      else "标注为部位索引，所列时段为关联工序计划，不表示风险同时发生")
            if cuts:
                footer += "　｜　局部剖切仅说明构造"
            yield f"{view}-{mode}.local.html", dict(base, title=title, mode=mode, filenames=[name],
                hashes=[config["site"]["sha256"]], labels=[r["label"] for r in rows],
                schedule=dict(entries=entries, stage=row["label"], day=snap["day"], foot=footer))
    if len(spec["stages"]) < 2:
        return
    if len(series) != len(spec["stages"]):
        log.append(f"- 阶段对照　已核总览 {len(series)}/{len(spec['stages'])}，补齐后再排版，不跳期拼图。")
        return
    # 每版两至六期。七期拆为五加二，避免末版只剩单张。
    while series:
        count = 5 if len(series) == 7 else 6
        group, series = series[:count], series[count:]
        yield f"phases-day-{group[0]['day']:03d}.local.html", dict(
            base, mode="phases", title="施工阶段场布对照", labels=[g["label"] for g in group],
            filenames=[g["file"] for g in group], hashes=[g["digest"] for g in group],
            schedule=dict(entries=group, foot="同一机位与范围　｜　按计划取景日对照场地变化"))
