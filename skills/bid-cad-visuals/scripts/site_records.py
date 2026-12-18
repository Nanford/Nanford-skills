"""按项目保存已核准的场布原图和标注。脚本核验文件与记录，实际部位由读图者确认。"""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from image_tasks import prompt_sheet
from site_cameras import board_rule
from site_sequence import storyboards


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)


def fingerprint(data):
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def photo(path):
    # 从同一份字节读取格式、像素尺寸和指纹，归档时不转码。
    from PIL import Image
    data = path.read_bytes()
    with Image.open(BytesIO(data)) as img:
        if img.format not in ("JPEG", "PNG") or getattr(img, "is_animated", False):
            raise ValueError("场布底图须为单幅 PNG 或 JPEG")
        img.load()
        if img.getexif().get(274, 1) != 1:
            raise ValueError("底图含 EXIF 旋转，请先核准正向原图")
        ext = ".jpg" if img.format == "JPEG" else ".png"
        return data, ext, img.size


def describe(spec, row, problems, field):
    """同一位置在各幅图沿用名称和相邻关系。工序特有对象只在本阶段出现。"""
    fixed, local = spec.get("landmarks", []), row.get("landmarks", [])
    if not isinstance(fixed, list) or not isinstance(local, list) or (local and not fixed):
        raise ValueError("landmarks 须为列表，并先列出全组共用参照")
    objects = {}
    for obj in fixed + local:
        if not isinstance(obj, dict):
            raise ValueError("landmarks 每项须为对象")
        key = field(obj, "id", problems, "参照编号")
        label = field(obj, "label", problems, "图内名称", visible=True)
        note = field(obj, "note", problems, "位置说明", visible=True)
        field(obj, "source", problems, "标注依据")
        field(obj, "target", problems, "引线目标")
        if not key or key in objects or "=" in key or key != obj["id"]:
            raise ValueError("参照 id 须非空、唯一且不含等号或首尾空白")
        if len(label) > 16 or len(note) > 24 or any(o["label"] == label for o in objects.values()):
            raise ValueError("标注名称须可区分且不超过 16 字，说明不超过 24 字")
        objects[key] = obj
    return "".join(f"{o['label']}，{o['note'].rstrip('。')}。" for o in objects.values())


def board(spec, task, gray, hidden, digest, refs):
    """按当前图生成标注页。来源只写入本地核对单。"""
    index = int(task.filename.split("-")[1])
    stage = spec["stages"][index-1]
    fixed = spec.get("landmarks", [])
    objects = fixed + stage.get("landmarks", [])
    if not isinstance(hidden, dict):
        raise ValueError("隐藏项须为对象")
    camera = None
    if "cameras" in stage:
        camera = board_rule(spec, stage, Path(task.filename).stem)
        if hidden and hidden != camera["hidden"]:
            raise ValueError("不能临时隐藏必见点或更改遮挡依据，请回查本机位")
        hidden = camera["hidden"]
    visible = [obj for obj in objects if obj["id"] not in hidden]
    if not fixed or not any(obj["id"] not in hidden for obj in fixed):
        raise ValueError("须有能在本图核认的固定参照")
    if hidden.keys() - {o["id"] for o in objects} or any(
            not isinstance(v, str) or not v.strip() for v in hidden.values()):
        raise ValueError("隐藏项须有对应编号与本图遮挡或画外原因")
    if len(visible) > 6:
        raise ValueError("一图最多六条标注，请按区域分图")
    # 只绑定本期所用的资料和前置图，不因追加后续阶段而废弃同一首图。
    basis = [spec["basis"], spec["base"], stage["source"], stage["label"],
             task.prompt, objects, len(fixed), refs, hidden]
    # 量测值、依据或布置变化，即使可见描述不变也须重核。旧局部库沿用原指纹。
    if "scope" in spec or "checks" in stage:
        basis.extend([spec.get("scope"), stage.get("checks")])
    if camera:
        basis.extend([spec["frame"], stage["cameras"][Path(task.filename).stem.split("-", 2)[2]]])
    if "_snapshot" in stage:
        # 清单编号和旁表写法不改场地，避免改图注导致原图失效。
        snapshot = stage["_snapshot"]
        basis.extend([spec["sequence"]["source"], snapshot["stamp"], snapshot["day"],
                      snapshot["resources"], snapshot["works"]])
    site = dict(view=Path(task.filename).stem, sha256=digest, basis=fingerprint(basis),
                hidden=hidden, references=list(refs))
    if camera:
        site["camera"] = camera
    # 编号取自全组首次出现的顺序。换机位遮住某处时保留空号，不能让其余图注串号。
    keys = [o["id"] for o in fixed]
    for prior in spec["stages"][:index]:
        keys.extend(o["id"] for o in prior.get("landmarks", []) if o["id"] not in keys)
    cues = [dict(id=keys.index(o["id"])+1, key=o["id"], zone=stage["label"],
                 show=o["note"], note=o["note"],
                 target=o["target"]) for o in visible]
    return dict(mode="site", title=stage["label"]+" · "+task.label.split(" ", 1)[1],
                labels=[o["label"] for o in visible], cues=cues, site=site, gray=gray, demo=spec.get("demo") is True)


def board_page(config):
    template = (Path(__file__).resolve().parents[1]/"assets"/"board.html").read_text(encoding="utf-8")
    payload = json.dumps(config, ensure_ascii=False).replace("<", r"\u003c")
    return template.replace("/*BOARD_CONFIG*/", payload)


def verify_points(record, config, size):
    if record.get("mode") != "site" or record.get("site") != config["site"] or (
            record.get("width"), record.get("height")) != size:
        raise ValueError("原图指纹、机位、尺寸或场布依据已变化，须另存版本复核")
    camera = config["site"].get("camera")
    if config["site"]["references"] or camera:
        comparison = record.get("comparison")
        if (not isinstance(comparison, dict) or comparison.get("result") != "match"
                or not isinstance(comparison.get("note"), str) or not comparison["note"].strip()):
            raise ValueError("尚未通过参考图对照，差异图不能入库")
        if camera and any(s in comparison["note"] for s in ("待核", "未确认", "不一致", "看不清", "左右颠倒")):
            raise ValueError("机位对照仍有疑问，请核实朝向与遮挡")
    items = record.get("items")
    if not isinstance(items, list) or len(items) != len(config["labels"]):
        raise ValueError("标注条数与本机位可见对象不符")
    seen = set()
    for i, item in enumerate(items):
        expected = dict(label=config["labels"][i], **config["cues"][i])
        if not isinstance(item, dict) or any(item.get(k) != v for k, v in expected.items()):
            raise ValueError("标注对象、位置说明或编号与核对单不符")
        note = item.get("observation")
        if not isinstance(note, str) or not note.strip() or any(
                k in note for k in ("待核", "未确认", "看不清", "不一致", "无法辨认", "错位", "不符")):
            raise ValueError("标注仍待核，请逐点记录实见部位和相邻参照")
        pixel = item.get("pixel")
        if not isinstance(pixel, dict):
            raise ValueError("缺原图落点")
        x, y = pixel.get("x"), pixel.get("y")
        if (type(x) is not int or type(y) is not int or not 0 <= x < size[0] or
                not 0 <= y < size[1] or (x, y) in seen):
            raise ValueError("标注像素越界或重复")
        seen.add((x, y))
    if camera and camera["left_right"]:
        left, right = camera["left_right"]
        xs = {item["key"]: item["pixel"]["x"] for item in items}
        if xs[left] >= xs[right]:
            raise ValueError("画面左右与本机位视线不符，请回查镜像、机位和引线落点")


def load_frame(folder, view, spec, task, gray, refs, record=None):
    if record is None:
        record = read(folder/(view+".local.json"))
    if not isinstance(record, dict) or not isinstance(record.get("site"), dict):
        raise ValueError("缺场布核对记录")
    paths = [folder/(view+ext) for ext in (".jpg", ".png") if (folder/(view+ext)).is_file()]
    if len(paths) != 1:
        raise ValueError(view+" 缺原图或存在多个版本")
    path, = paths
    data, ext, size = photo(path)
    if ext != path.suffix:
        raise ValueError("场布文件扩展名与实际格式不符")
    digest = sha256(data).hexdigest()
    config = board(spec, task, gray, record["site"].get("hidden"), digest, refs)
    verify_points(record, config, size)
    config["marks"] = record["items"]
    config["image_size"] = size
    config["comparison"] = record.get("comparison")
    return path.name, data, config, record


def comparison_page(spec, frames, files, gray, log):
    """只消费已核准的总览图，保留原图字节。不要把核图笔记或项目资料嵌进网页。"""
    rows = []
    ratio = None
    for i, stage in enumerate(spec["stages"], 1):
        key = f"site-{i:02d}-overview"
        if key not in frames:
            return None
        name, config = frames[key]
        width, height = config["image_size"]
        if ratio is None:
            ratio = width / height
        # 容许不同编码造成的像素取整。幅面差异过大时不拉伸底图来制造机位一致性。
        if abs(width - ratio * height) > max(2, 2 * ratio):
            log.append(f"- {key} 总览图与首图宽高比不一致，请核对原始裁幅后再作拖动对比。")
            return None
        snap = stage["_snapshot"]
        mime = "image/png" if name.endswith(".png") else "image/jpeg"
        marks = []
        for mark in config["marks"]:
            pixel = mark["pixel"]
            marks.append(dict(no=mark["id"], label=mark["label"], note=mark["note"],
                              x=(pixel["x"] + .5) / width, y=(pixel["y"] + .5) / height))
        rows.append(dict(label=stage["label"], day=snap["day"], note=stage["show"],
                         src="data:" + mime + ";base64," + b64encode(files[name]).decode("ascii"),
                         marks=marks))
    if len(rows) < 2:
        return None
    template = Path(__file__).resolve().parents[1] / "assets" / "site-compare.html"
    payload = dict(stages=rows, ratio=ratio, gray=gray, demo=spec.get("demo") is True)
    safe = json.dumps(payload, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    return template.read_text(encoding="utf-8").replace("/*DATA*/", safe).encode("utf-8")


def run(spec, tasks, review, out, gray, library, check=None, approve=None, hide=(), guide=None):
    if library.exists() and not library.is_dir():
        raise ValueError("参考库必须为独立目录")
    by_view = {Path(t.filename).stem: t for t in tasks}
    saved = {p.name.split(".")[0] for p in library.glob("site-[0-9]*") if p.is_file()}
    if saved - by_view.keys():
        raise ValueError("已核机位与当前阶段或待核项冲突，请检查配置与参考库版本")
    if check and approve or (hide and not check):
        raise ValueError("核图和入库须分开，--hide 仅用于本次核图")
    chosen = check[0] if check else None
    if approve:
        record = read(approve/"points.local.json")
        if not isinstance(record, dict) or not isinstance(record.get("site"), dict):
            raise ValueError("请使用场布标注页导出的落点记录")
        chosen = record["site"].get("view")
    if check or approve:
        if not isinstance(chosen, str) or chosen not in by_view or chosen in saved:
            raise ValueError("机位未知、待核或已入库。已核图直接复用，变更须另存版本")
    if out.exists():
        raise FileExistsError(f"输出目录已存在，保留原文件 {out}")
    ready, files, approved, log, frames = [], {}, {}, [], {}
    candidate = None
    # 定位底图随首图一同保存。换会话后直接使用入库版本，不要求再次指定旧路径。
    guides = list(library.glob("site-guide.*"))
    if approve and not guides and not guide:
        supplied = list(approve.glob("site-guide.*"))
        if len(supplied) == 1:
            guide = supplied[0]
    if len(guides) > 1:
        raise ValueError("参考库中存在多个定位图版本")
    locator = None
    if guides or guide:
        data, ext, _ = photo(guides[0] if guides else guide)
        locator = "site-guide"+ext
        if guides and (guides[0].name != locator or (guide and guide.read_bytes() != data)):
            raise ValueError("定位图与首图依据不一致，须另存版本复核")
        files[locator] = data
    for view, task in by_view.items():
        # 只引用已经通过核对的原图，严禁把尚待生成的文件名当作证据。
        missing = [name for name in task.references if name not in approved]
        if missing:
            if view == chosen or view in saved:
                raise ValueError(view+" 缺已核前置图 "+"、".join(missing))
            log.append(f"- {view}　待前置图核定")
            continue
        refs = tuple(approved[f] for f in task.references)
        if not refs and locator:
            refs = (locator,)
        hashes = {f: sha256(files[f]).hexdigest() for f in refs}
        if view in saved or (approve and view == chosen):
            folder = library if view in saved else approve
            name, data, config, points = load_frame(
                folder, view, spec, task, gray, hashes, record if view == chosen else None)
            if any(files[k] == data for k in approved.values()):
                raise ValueError("已核画面不能重复登记为另一机位或阶段")
            approved[task.filename] = name
            files[name] = data
            files[view+".local.html"] = board_page(config).encode()
            frames[view] = (name, config)
            log.append(f"- {view}　复用 `{name}` 和同图已核标注")
            if view == chosen:
                candidate = (view, name, data, points)
            continue
        if check and view == chosen:
            hidden = {}
            for part in hide:
                key, sep, reason = part.partition("=")
                if not sep or key in hidden:
                    raise ValueError("--hide 每项须为唯一的 编号=原因")
                hidden[key] = reason
            data, suffix, _ = photo(Path(check[1]))
            if any(files[k] == data for k in approved.values()):
                raise ValueError("相同图片不能当作另一机位或阶段")
            config = board(spec, task, gray, hidden, sha256(data).hexdigest(), hashes)
            files[view+suffix] = data
            files["board.local.html"] = board_page(config).encode()
            log.append(f"- {view}　逐点核对 `{view+suffix}`，将落点记录保存到此目录")
            log.extend(f"- 本图未标　{k}　{v}" for k, v in config["site"]["hidden"].items())
        elif refs:
            ready.append(task._replace(references=refs))
        else:
            log.append(f"- {view}　请提供已核定位图 --guide 或用 --check 核对已有无字首图")
    if "sequence" in spec:
        for filename, config in storyboards(spec, frames, gray, log):
            files[filename] = board_page(config).encode()
            log.append(f"- {config['title']}　`{filename}`，载入页面列出的同版原图。")
        comparison = comparison_page(spec, frames, files, gray, log)
        if comparison:
            files["site-compare.local.html"] = comparison
            log.append("- 同机位场布对比　`site-compare.local.html`，已嵌入各期总览原图及核准落点，仅供本地对照。")
    # 仅在新目录保存本次副本。参考库中已有的原图与记录不可覆盖。
    out.mkdir(parents=True, exist_ok=False)
    for name, body in files.items():
        (out/name).write_bytes(body)
    if ready:
        (out/"image-prompts.md").write_text(
            prompt_sheet("场布续图", ready, demo=spec.get("demo") is True), encoding="utf-8")
    if candidate:
        view, name, data, points = candidate
        library.mkdir(parents=True, exist_ok=True)
        if locator and not guides:
            with (library/locator).open("xb") as stream:
                stream.write(files[locator])
        with (library/name).open("xb") as stream:
            stream.write(data)
        write(library/(view+".local.json"), points)
    summary = ["# 场布原图与标注", "", *log, "", "以下为备图清单，实际续图仅使用本次提示词文件。", "", review]
    (out/"review.local.md").write_text("\n".join(summary), encoding="utf-8")
    return ready
