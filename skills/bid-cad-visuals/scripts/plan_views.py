"""依据施组段落和原图可见性选图。只准备提示词与排版输入，生图由当前 Agent 完成。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile
import re
import sys

from architecture import visual_text, wording
from facades import EXTERIOR_ANGLES, check_photos, opening_prompt, visible_faces
from image_tasks import ImageTask, announce, prompt_sheet, review_status
from prepare_board import board_html, required, validate
from series_prompts import common, continuity_checks, shot


# 提示词不拼接原始段落。这里只提取选镜头所需的信号。
ANGLES = {
    "front": ("正视", "移动到首图主墙正前方，镜头与墙面垂直，端墙不可见，保留整面墙及两侧墙角"),
    "oblique": ("斜向透视", "沿首图入口一侧横移相机，保持同一主立面完整可见，保留核准的转角和墙脚"),
    "roof": ("屋面斜俯视", "从檐口上方斜俯视全屋顶，读清坡面、屋脊与檐边的空间关系，保留部分墙身作方向参照"),
    "rear": ("背面斜视", "机位绕到主体背面，按核定轴网与可见转角确定朝向。按该面开口与地坪重建透视，勿翻转正面复制门窗"),
    "side": ("侧向透视", "转向有依据的侧面，以端墙和相邻转角为主，保留与首图相接的边界"),
    "under": ("檐下仰视", "从外墙附近微仰看檐底及墙顶交接，保留墙角和檐口延伸方向"),
    "inside": ("室内透视", "机位进入核定的内部空间，展示纵深及构件连接，不改变净高和结构跨度"),
    "overhead": ("整体鸟瞰", "从高处斜看整体布局，保留地面方向参照和相邻边界，不补画未核建筑"),
    "foundation": ("基础轴测", "从基础上方侧看已核基础和支承的排列，保持轴网与承托关系，仅展示基础阶段"),
    "utilities": ("地下管线透视", "在核定区间沿管线斜看，局部揭开遮挡土层，保留地面参照和管线走向"),
    "near": ("原位近景", "靠近指定构件，保留与相邻部位的接合，重建清晰细节，不新增结构层次"),
    "cut": ("节点剖切", "按核定剖面仅切开目标界面，显示相邻层次和支承关系，保留未剖侧。严禁画成独立漂浮样块"),
}
CUES = (
    ("front", r"正视|正对入口"),
    ("oblique", r"同面斜视|斜向透视"),
    ("rear", r"背面|背立面|后立面|后侧|背侧|后门|侧后方|另一侧立面"),
    ("under", r"檐底|檐下|仰视|挑檐底"),
    ("side", r"侧墙|山墙|端墙|侧立面|侧向|背阴面"),
    ("inside", r"室内|厅内|内部空间|内部透视|梁柱空间"),
    ("foundation", r"基础布置|基础工程|基础整体|承台|地梁|桩位"),
    ("utilities", r"地下管|室外管网|管线交叉|管网走向|井位"),
    ("roof", r"屋面|屋顶|檐沟|屋脊|坡向|天沟"),
    ("overhead", r"鸟瞰|总平|总体布局|工区划分|场区|总图"),
    ("near", r"近景|特写|接缝|交接处|收口"),
)
KINDS = {"clear": "沿用主图", "small": "原图放大", "blocked": "换视角",
         "internal": "节点剖切", "sequence": "同机位阶段对照", "unknown": "待核"}
CONTINUITY = ("以第一张所附的核准无字首图为同一对象的基准。沿用原有实体及其环境，"
              "不得重新设计、镜像或补造被遮挡的内容。")


def classify(row):
    text = row["text"]
    state = row.get("visibility", "auto")
    if state == "auto":
        if row.get("stages") or re.search(r"分阶段|施工顺序|先后顺序|各阶段|时序对照|施工阶段对比", text):
            state = "sequence"
        elif re.search(r"剖切|剖面|隐蔽层|内部构造|内部层次|分层构造|构造层次|防水收头|埋深|沟槽断面", text):
            state = "internal"
        elif re.search(r"正视|正对入口|同面斜视|斜向透视|背立面|后立面|背面|后门|仰视|俯视|鸟瞰|侧立面|被遮挡", text):
            state = "blocked"
        else:
            state = "unknown"
    if not isinstance(state, str) or state not in KINDS:
        raise ValueError("visibility 需为 auto 或 " + "、".join(KINDS))
    angle = row.get("angle")
    if angle is not None and (not isinstance(angle, str) or angle not in ANGLES):
        raise ValueError("未知 angle，请使用 " + "、".join(ANGLES))
    if state == "internal" and angle not in (None, "cut"):
        raise ValueError("隐蔽构造须按节点剖切处理")
    if angle == "cut" and state == "blocked":
        state = "internal"
    if state == "internal":
        angle = "cut"
    if not angle and state in ("blocked", "unknown"):
        for value in (text, row["section"]):
            angle = next((a for a, pat in CUES if re.search(pat, value)), None)
            if angle:
                break
    return state, angle


def missing(row, *keys):
    return any(not isinstance(row.get(k), str) or not row[k].strip() for k in keys)


def choose(row):
    state, angle = classify(row)
    reason = ""
    if state == "unknown":
        reason = "核对首图可见性" + (f"，可考虑{ANGLES[angle][0]}" if angle else "")
    elif missing(row, "source"):
        reason = "缺同一单体的图纸、清单或计划依据"
    elif state == "sequence":
        if not row.get("stages") or missing(row, "site"):
            reason = "缺分阶段计划或固定场地参照"
    elif state == "internal" and missing(row, "detail_basis"):
        reason = "缺对应剖面或大样，不能从外观推断内部层次"
    elif state == "blocked" and not angle:
        reason = "无法判断观察方向，需核对轴网与遮挡"
    elif state == "blocked" and missing(row, "view_basis"):
        reason = "缺该方向的平立面或定位依据"
    elif state == "small" and missing(row, "target"):
        reason = "缺能看清的原图落点，需核对或改用独立近景"
    elif state != "clear" and missing(row, "show"):
        reason = "缺已核准的可见关系"
    return ("unknown" if reason else state), angle, reason


def make_plan(spec, primary=None, gray=False, demo=False):
    """每一条记录对应正文的一处说明。重复使用镜头时仍保留各段的出处。"""
    required(spec, ["object", "basis", "base", "setting"])
    if spec.get("mode") != "views":
        raise ValueError("请提供 mode 为 views 的单体配置")
    rows = spec.get("items")
    if not isinstance(rows, list) or not rows:
        raise ValueError("至少需要一个施组段落")
    view = spec.get("view", "exterior")
    if view not in ("exterior", "frame", "context", "detail"):
        raise ValueError("首图应为原位外观、主体、构件或节点")
    if view == "frame" and "facade" in spec:
        raise ValueError("主体结构图不应包含建成外立面")
    font = spec.get("font", "微软雅黑")
    if font not in ("宋体", "微软雅黑"):
        raise ValueError("字体应为宋体或微软雅黑")
    caption = visual_text(spec.get("caption", "多视角示意"))
    assumptions = visual_text(spec["assumptions"]) if "assumptions" in spec else ""
    if len(caption) > 26 or len(assumptions) > 42:
        raise ValueError("图题最多26字，意向范围最多42字")
    groups, crops, phases, records = {}, {}, [], []
    for ix, row in enumerate(rows, 1):
        required(row, ["section", "text", "label"])
        if row.get("object", spec["object"]) != spec["object"]:
            raise ValueError("不同楼栋须分开选图")
        if len(visual_text(row["label"])) > 16:
            raise ValueError("图中短标题限16字")
        state, angle, reason = choose(row)
        faces = []
        if state == "blocked" and view == "exterior" and angle in EXTERIOR_ANGLES:
            try:
                faces = visible_faces(spec, row, angle)
                opening_prompt(spec, faces)
            except ValueError as exc:
                state, reason = "unknown", str(exc)
        rec = {"id": ix, "action": state, "angle": angle, "reason": reason, "input": row, "images": []}
        if faces and state == "blocked":
            rec["faces"] = faces
        records.append(rec)
        if state == "small":
            crops.setdefault((row["label"],row["target"]), []).append(rec)
        elif state == "sequence":
            phases.append(rec)
        elif state in ("blocked", "internal"):
            # 同一观察面合并，局部镜头默认按部位分开。
            local = angle in ("near", "inside", "under", "cut", "utilities", "foundation")
            area = row.get("area", row["label"] if local else "")
            if not isinstance(area, str):
                raise ValueError("area 必须是文字")
            groups.setdefault((angle, area, tuple(faces)), []).append(rec)
    tasks, panels = [], {}
    main = primary or "01-main.png"
    needed = any(r["action"] not in ("sequence","unknown") for r in records)
    if needed and view in ("exterior", "frame"):
        required(spec, ["roof"])
    if needed and view == "exterior":
        required(spec, ["facade"])
    main_layout = ""
    if needed and view == "exterior" and ("primary_faces" in spec or "facades" in spec):
        main_layout = opening_prompt(spec, visible_faces(spec))
    identity = common(spec) if needed else ""
    if needed:
        first_shot = shot(spec, [r["input"] for r in records if r["action"] in ("clear","small")],
                          "first", spec.get("camera", ""))
    if needed and not primary:
        features = [first_shot] + ([spec["facade"]] if "facade" in spec else [])
        if main_layout:
            features.append(main_layout)
        tasks.append(ImageTask(main, "01 主图", wording(view, identity, features, gray)))
    for rec in records:
        if rec["action"] in ("clear", "small"):
            rec["images"] = [main]
    views = [(main, spec.get("main_label", "主体全貌"))] if needed else []
    for number, ((angle, _, faces), batch) in enumerate(groups.items(), 2):
        title, camera = ANGLES[angle]
        name = f"{number:02d}-{angle}.png"
        for rec in batch:
            rec["images"] = [name]
        # 背面画面不继承正面左右关系。基础与管线不沿用完成面的围护特征。
        underground = angle in ("foundation","utilities")
        subject = identity if not underground else visual_text(batch[0]["input"].get("site", spec["base"]))
        mode = "cut" if angle == "cut" else "detail" if angle in ("near","under") else "camera"
        fields = [shot(spec, [r["input"] for r in batch], mode, camera, keep=not underground)]
        if faces:
            fields.append(opening_prompt(spec, faces))
            title = visual_text(spec["facades"][faces[0]]["label"]) + " · " + title
        if underground:
            fields.append(spec["setting"])
        local = angle in ("cut", "near", "under")
        framing = ("延续首图的建筑摄影质感，整栋入画，保持自然透视，竖线端正。" if faces else None)
        prompt = wording("detail" if local else "context", subject, fields, gray, "4:3" if local else "16:9",
                         framing=framing)
        continuity = CONTINUITY
        if underground:
            continuity = ("首图只作轴网朝向、轮廓和环境参照。按对应专业图表达本阶段的地下部位，"
                          "不把建成外观、门窗或屋面叠加在地下结构上。")
        tasks.append(ImageTask(name, f"{number:02d} {title}", continuity + prompt, (main,)))
        label = batch[0]["input"]["label"]
        views.append((name, title if label in title else title+" · "+label))
    crop_groups = list(crops.values())
    for i in range(0,len(crop_groups),3):
        name = f"focus-{i//3+1:02d}.local.html"
        items = []
        for batch in crop_groups[i:i+3]:
            row = batch[0]["input"]
            items.append({**row,"zone":row.get("zone", row["label"])})
            for r in batch:
                r["board"] = name
        validate(dict(mode="parts", base=spec["base"], basis=spec["basis"], object=spec["object"], items=items, layout="focus"))
        panels[name] = dict(mode="parts", title=caption, caption=caption, focus=True, labels=[r["label"] for r in items],
                            notes=[r.get("note","") for r in items],
                            cues=[{k:r[k] for k in ("zone","target","show")} for r in items])
    # 主图加最多两个不同方向，更多方向分页。剖切与近景明示图种。
    for n in range(1,len(views),2):
        subset = [views[0], *views[n:n+2]]
        name = f"views-{n//2+1:02d}.local.html"
        labels = [visual_text(tag) for _,tag in subset]
        panels[name] = dict(mode="views", title=caption, labels=labels, filenames=[f for f,_ in subset])
        for rec in records:
            if rec["images"] and rec["images"][0] in panels[name]["filenames"][1:]:
                rec["board"] = name
    for n,rec in enumerate(phases,1):
        row = rec["input"]
        stage_list = row["stages"]
        if not isinstance(stage_list, list) or len(stage_list)<2:
            raise ValueError("阶段对照至少需要两个阶段")
        titles = []
        stage_spec = dict(base=row["site"], series=row.get("stage_series", {}))
        stage_base = common(stage_spec, stage=True)
        for i, stage in enumerate(stage_list,1):
            required(stage, ["label","show"])
            if stage.get("object",spec["object"]) != spec["object"]:
                raise ValueError("不同楼栋须分开选图")
            label = visual_text(stage["label"])
            if label in titles or len(label)>16:
                raise ValueError("同组阶段名须唯一，最多16字")
            titles.append(label)
            files = rec["images"]
            refs = tuple(dict.fromkeys([files[0],files[-1]])) if files else ()
            camera = ("保持阶段首图及上一阶段的机位、焦距、裁切、地块朝向和固定参照，只改变已核施工状态。"
                      if i>1 else "建立整组施工阶段共用的固定机位，完整交代已核范围。")
            prompt = wording("context",stage_base,[shot(stage_spec, [stage], "stage", camera)],gray,work=True)
            filename = f"series-{n:02d}-{i:02d}.png"
            tasks.append(ImageTask(filename, f"第{n}组 阶段{i}", camera + prompt, refs))
            files.append(filename)
        rec["boards"] = []
        for start in range(0,len(titles),6):
            # 末页仅剩一项时，带入上一阶段方便对照。
            begin = start-1 if len(titles)-start==1 else start
            name = f"series-{n:02d}-{start//6+1:02d}.local.html"
            panels[name] = dict(mode="phases",title="施工阶段对照图",labels=titles[begin:start+6],
                                filenames=rec["images"][begin:start+6])
            rec["boards"].append(name)
    for panel in panels.values():
        panel.update(font=font,gray=gray,demo=demo,assumptions=assumptions if panel["mode"]!="phases" else "")
    return tasks, panels, records


def review(spec, tasks, records, main):
    lines=["# 施组配图与视角核对", "", "单体　"+spec["object"],"依据　"+spec["basis"],
           "首图　"+main, "意向范围　"+spec.get("assumptions","按图核验"), "",
           "## 全组不变项", ""]
    if any(r["action"] not in ("unknown", "sequence") for r in records) or main == "01-main.png":
        lines += [common(spec), "", *("- [ ] "+c for c in continuity_checks()), ""]
    if spec.get("view","exterior") == "exterior" and spec.get("facades") and spec.get("primary_faces") and main != "本次无需外观首图":
        lines += ["## 核对可见墙面", ""]
        for key in dict.fromkeys([*spec["primary_faces"], *(k for r in records for k in r.get("faces", []))]):
            face = spec["facades"][key]
            lines += [f"**{face['label']}**　{face['source']}", opening_prompt(spec, [key]), ""]
        lines += ["- [ ] 从图纸逐面、逐层查房间用途、入口去向、墙垛与实墙。按洞口计数，核对门扇、窗格和窗台。",
                  "- [ ] 逐图记录原图像素，不用计划值代填。缺面、错位或多开洞退回返修。", ""]
    for rec in records:
        if rec["action"] == "sequence":
            row = rec["input"]
            lines += ["### "+row["label"], "", common(dict(base=row["site"], series=row.get("stage_series",{})),stage=True), ""]
    lines += ["## 正文与配图", ""]
    for rec in records:
        row=rec["input"]
        dest="、".join(rec["images"] or ["暂不出图"])
        location=rec.get("board") or "、".join(rec.get("boards",[]))
        lines += [f"### {rec['id']}　{row['section']} · {row['label']}", "",row["text"],"",
                  f"{KINDS[rec['action']]}　{dest}　{location}"]
        if rec["reason"]:
            lines.append("待核　"+rec["reason"])
        if rec["action"] not in ("unknown", "sequence") and row.get("visible"):
            lines.append("必须辨认　"+"、".join(row["visible"]))
        if rec["action"] not in ("unknown", "sequence") and row.get("hidden"):
            lines.append("不可见　"+"、".join(row["hidden"]))
        if rec["action"] not in ("unknown", "sequence") and row.get("visible_counts"):
            lines.append("本机位可见数　"+"、".join(f"{k} {v}" for k,v in row["visible_counts"].items()))
        for key,tag in (("source","来源"),("view_basis","方向依据"),("detail_basis","剖面依据"),("target","核图目标")):
            if row.get(key):
                lines.append(f"{tag}　{row[key]}")
        lines.append("")
    lines += ["## 逐图检查","",review_status(tasks) if tasks else "没有新增生图任务。", "",
              "- [ ] 打开实际首图，核对主体轮廓、支承与交接、材料、固定参照及本机位的可见数量，排除镜像。",
              "- [ ] 对照各机位的新信息。重复画面合并，未核准的背面和内部构造不出图。",
              "- [ ] 同一视角可见但偏小才裁切。另绘近景、剖切和阶段图分别标明。",
              "- [ ] 阶段首图与建筑外观分开，阶段间固定机位、边界与参照，按进度核查。",
              "- [ ] 核对匿名、插图尺寸、字体和色彩。效果示意，非施工依据。"]
    return "\n".join(lines)+"\n"


def reference(path, stem):
    """仅处理调用者明确选择的无字 PNG 或 JPEG。源路径不进入生图清单。"""
    from PIL import Image
    with Image.open(path) as img:
        if img.format not in ("JPEG", "PNG"):
            raise ValueError("首图及方向参考图只接受 PNG、JPEG")
        filename = stem + (".jpg" if img.format == "JPEG" else ".png")
        img.load()
    return {"filename": filename, "sha256": sha256(path.read_bytes()).hexdigest()}


def prepare(spec,out,gray=False,primary=None,demo=False,guides=(),observations=None):
    ref = None
    meta = None
    if primary:
        meta = reference(primary, "approved-main")
        ref = meta["filename"]
    tasks,panels,records=make_plan(spec,ref,gray,demo)
    # 首轮只发出真实可执行的任务。独立的施工阶段不使用外观首图。
    if not ref and not demo:
        tasks = [t for t in tasks if "01-main.png" not in t.references]
        panels = {k:p for k,p in panels.items() if p["mode"] != "views"}
        for rec in records:
            if rec["action"] in ("blocked", "internal"):
                rec.update(action="unknown", reason="先核首图，再用 --primary 传入原始图片", images=[])
                rec.pop("board", None)
    copies = {}
    attached = {}
    for raw in guides:
        key, sep, source = raw.partition("=")
        if not (sep and source and key.isdecimal() and 1 <= int(key) <= len(records)):
            raise ValueError("--guide 格式为段落序号=已核脱敏参考图")
        row = records[int(key)-1]
        if row["action"] not in ("blocked", "internal") or "guide" in row:
            raise ValueError("每个补图或剖切段落最多关联一幅方向参考图")
        guide = reference(Path(source),f"guide-{row['id']:02d}")
        row["guide"] = guide
        copies[guide["filename"]] = Path(source)
        attached.setdefault(row["images"][0],[]).append(guide["filename"])
    for i,task in enumerate(tasks):
        if task.filename in attached:
            tasks[i] = task._replace(
                references=(*task.references,*attached[task.filename]),
                prompt="第一幅参考图控制对象及材质，后附的核准图控制该方向的可见关系，禁止照抄图框文字。"+task.prompt)
    main = (ref or "01-main.png") if (any(r["action"] not in ("unknown","sequence") for r in records)
            or any(t.filename == "01-main.png" for t in tasks)) else "本次无需外观首图"
    targets = {}
    if ref and any(r.get("faces") and r["images"] for r in records):
        targets[ref] = visible_faces(spec)
        targets.update({r["images"][0]:r["faces"] for r in records if r.get("faces") and r["images"]})
    checked = {}
    if observations:
        observed = json.loads(observations.read_text(encoding="utf-8-sig"))
        checked = check_photos(spec, targets, observed, observations.parent, meta)
    if meta:
        for page in panels.values():
            if page["mode"] == "views":
                page["hashes"] = [checked.get(f, {}).get("sha256") if f in targets else None
                                  for f in page["filenames"]]
                page["pending"] = not checked and any(f in targets and f != ref for f in page["filenames"])
                page["hashes"][0] = meta["sha256"]
    plan = dict(object=spec["object"],basis=spec["basis"],assumptions=spec.get("assumptions",""),
                primary=meta if main==ref else None,items=records,
                tasks=[dict(file=t.filename,refs=list(t.references)) for t in tasks],
                visible_faces=targets, checked=checked,
                shared_prompt=common(spec) if main != "本次无需外观首图" else "")
    docs={"views.local.json":json.dumps(plan,ensure_ascii=False,indent=2)+"\n",
          "review.local.md":review(spec,tasks,records,main),
          "image-prompts.md":prompt_sheet("施组多视角配图",tasks,demo) if tasks else
          "# 无新增生图任务\n\n按本地核对单复用、裁切或补齐依据。\n"}
    if targets and not checked:
        # 不预填期望洞口，避免把计划当成实见。
        blank = {name:dict(file=name, sha256=meta["sha256"] if name==ref else "",
                     faces={k:dict(wall=[], openings={floor:[] for floor in spec["facades"][k]["openings"]},
                                   checked="") for k in keys}) for name,keys in targets.items()}
        docs["observations.local.json"] = json.dumps(blank,ensure_ascii=False,indent=2)+"\n"
        docs["review.local.md"] += "\n外观对照暂不可导出。记录实见后用 --observations 和同一 --primary 在新目录复核。\n"
    docs.update({key:board_html(val) for key,val in panels.items()})
    out.mkdir(parents=True,exist_ok=False)
    if main==ref:
        copies[ref] = primary
    for filename,path in copies.items():
        copyfile(path, out/filename)
    for name, data in docs.items():
        (out/name).write_text(data,encoding="utf-8")
    return tasks


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    input_file=cli.add_mutually_exclusive_group(required=True)
    input_file.add_argument("--spec",type=Path,help="由 Agent 从各段提取的单体配置")
    input_file.add_argument("--demo",action="store_true")
    cli.add_argument("--primary",type=Path,help="已核准的同一单体无字首图，传入后不再创建首图任务")
    cli.add_argument("--observations",type=Path,help="核验各立面的实见洞口记录及文件指纹，核对通过后启用外观对照导出")
    cli.add_argument("--guide", action="append", default=[], help="段落序号=已核准的脱敏方向或剖面参考图，可重复")
    cli.add_argument("--out",type=Path,required=True)
    cli.add_argument("--monochrome",action="store_true")
    args=cli.parse_args()
    try:
        spec_file=args.spec or Path(__file__).resolve().parents[1]/"examples"/"views.json"
        spec=json.loads(spec_file.read_text(encoding="utf-8-sig"))
        tasks=prepare(spec,args.out,args.monochrome,args.primary,args.demo,args.guide,args.observations)
        if args.observations:
            print("外观记录与图片指纹核对通过，见",args.out/"views.local.json")
        elif tasks:
            announce(args.out,tasks)
        else:
            print("无需新增图片，见",args.out/"review.local.md")
    except (OSError,ValueError,ImportError) as exc:
        cli.exit(2,f"选图未完成，{exc}\n")


if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
