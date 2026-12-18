"""按本地清单批量回归。只生成诊断和指标，不联网、不修改原文件、不调用生图。"""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from bid_visuals import build_model
from dxf_outline import inspect, UNIT_M, verify_span
from facades import measure, opening_prompt
from read_drawing import cad_index, checksum, convert_dwg, pdf_search
from site_schedule import Schedule


def material(path):
    """仅把明确标为颜色的贴图列为色样候选，来源、授权和实际做法另核。"""
    from PIL import Image
    with Image.open(path) as pic:
        width, height = pic.size
        if width*height > 50000000:
            raise ValueError("素材像素过大，请另取核对样张")
        pic.load()
    name = re.sub("[^a-z0-9]+", " ", path.stem.lower())
    if re.search(r"\b(?:ao|ambient ?occlusion|normal(?:dx|gl)?|roughness|metallic|displacement|height|opacity|bump|specular|mask)\b", name):
        use = "channel"
    elif re.search(r"\b(?:color|albedo|base ?color|diffuse)\b", name):
        use = "color"
    else:
        use = "reference"
    return dict(role=use, pixels=[width, height])


def cad(path, item):
    d = cad_index(path, None)
    result = dict(unit=d["unit"], raw=len(d["candidates"]), review=d["outline_review_count"],
                  excludes=d["massing_exclusions"], blocks=d["entity_counts"].get("INSERT", 0),
                  texts=d["text_count"], flags=d["review_flags"])
    if "span_check" in item:
        # 仅用于已确认该层只含一个核对对象的受控样本。合册不可直接套用。
        ref = item["span_check"]
        boxes = [e["bbox_native"] for e in d["candidates"] if e["layer"] == ref["layer"]]
        if not boxes or not d["unit"]:
            raise ValueError("校尺图层没有可读轮廓，或图纸缺少单位")
        x1, y1, x2, y2 = zip(*boxes)
        span = [(max(x2)-min(x1))*UNIT_M[d["unit"]], (max(y2)-min(y1))*UNIT_M[d["unit"]]]
        verify_span(span, ref["xy_m"], ref.get("tolerance_m", .001))
        result["checked_xy_m"] = [round(n, 6) for n in span]
    # 已知反例由清单独立指定。实际调用单体建模入口，不用索引结果替代负测。
    targets = item.get("negative_layers")
    if targets:
        if not isinstance(targets, list) or not all(isinstance(n, str) for n in targets):
            raise ValueError("negative_layers 需为图层名列表")
        src = inspect(path)
        attempts = blocked = 0
        for row in src["candidates"]:
            if row["layer"] not in targets or "issue" in row:
                continue
            if not row["handle"]:
                raise ValueError("反例缺句柄，不能验证指定实体")
            attempts += 1
            try:
                build_model(src, row["layer"], row["handle"], None, 3, "仅供反例测试", False)
            except ValueError as err:
                if "不能直接用作单体体量" not in str(err):
                    raise
                blocked += 1
        if not attempts or blocked != attempts:
            raise ValueError(f"反例拦截 {blocked}/{attempts}，检查图层与建模入口")
        result["blocked"] = blocked
    return result


def facade_cases(spec):
    """用合成像素读数回测门窗核对，不能据此判定已生成的图片正确。"""
    table = spec["facades"]
    if not isinstance(table, dict) or not table:
        raise ValueError("立面算例缺 facades")
    totals = Counter()
    for key, face in table.items():
        opening_prompt(spec, [key])
        floors = face["openings"]
        totals["faces"] += 1
        totals["openings"] += sum(map(len, floors.values()))
        first = None
        for hl, hr in ((700, 700), (700, 460), (440, 735)):
            def project(x):
                return 50+1400*x*hl/((1-x)*hr+x*hl)

            observed = dict(checked="模拟透视坐标", wall=[50, 1450, hl, hr], openings={
                floor: [[kind, project(x-w/2), project(x+w/2)] for kind, x, w in slots]
                for floor, slots in floors.items()})
            result = measure(spec, key, observed, (1500, 800), first)
            if first is None:
                first = result
            totals["projections"] += 1
        for floor, slots in floors.items():
            # 在末个斜视角逐层构造错误。实墙只测试凭空加窗。
            for change in (["extra", "drop", "kind", "shift", "width"] if slots else ["extra"]):
                sample = deepcopy(observed)
                row = sample["openings"][floor]
                if change == "extra":
                    row.append(["窗甲", 70, 90])
                elif change == "drop":
                    row.pop()
                elif change == "kind":
                    row[0][0] = "门甲" if row[0][0].startswith("窗") else "窗甲"
                else:
                    kind, x, w = slots[0]
                    if change == "shift":
                        x += .06 if x < .5 else -.06
                    else:
                        w /= 2
                    row[0] = [kind, project(x-w/2), project(x+w/2)]
                try:
                    measure(spec, key, sample, (1500, 800), first)
                except ValueError:
                    totals["rejected"] += 1
                else:
                    raise ValueError(f"门窗反例未拦截 {key} {floor} {change}")
    return dict(totals)


def check(path, item, workspace, oda):
    suffix = path.suffix.lower()
    if suffix == ".dwg":
        with TemporaryDirectory(dir=workspace) as tmp:
            copy, digest = convert_dwg(path, Path(tmp), oda)
            if digest != checksum(path):
                raise ValueError("转换期间源文件变化")
            return cad(copy, item)
    if suffix == ".dxf":
        return cad(path, item)
    if suffix == ".pdf":
        d = pdf_search(path, item.get("keyword", "施工"))
        return dict(pages=d["pages"], hits=len(d["matches"]), blank=len(d["no_text_pages"]),
                    encoding_alert=len(d["suspect_text_pages"]))
    if suffix in (".jpg", ".jpeg", ".png", ".webp"):
        return material(path)
    if suffix == ".json" and item.get("type") == "facade":
        return facade_cases(json.loads(path.read_text(encoding="utf-8-sig")))
    if suffix == ".json" and item.get("type") == "schedule":
        schedule = Schedule(json.loads(path.read_text(encoding="utf-8-sig")))
        return dict(days=schedule.duration, tasks=len(schedule.tasks), periods=len(schedule.periods))
    raise ValueError("文件类型不支持或 JSON 未标明 schedule / facade")


def run(root, cases, out, oda=None):
    root = root.resolve(strict=True)
    if not root.is_dir() or not isinstance(cases, list) or not cases:
        raise ValueError("指定素材根目录与非空测试清单")
    out.mkdir(parents=True, exist_ok=False)
    rows, seen = [], set()
    for i, item in enumerate(cases, 1):
        row, start = {"case": i}, perf_counter()
        try:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                raise ValueError("每项应提供相对路径 path")
            part = Path(item["path"])
            if part.anchor or ".." in part.parts:
                raise ValueError("清单只能引用素材根目录内的相对路径")
            path = (root/part).resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError("素材不在指定目录内")
            row.update(path=part.as_posix(), kind=path.suffix.lower(), sha256=checksum(path))
            if item.get("sha256", row["sha256"]) != row["sha256"]:
                raise ValueError("版本指纹不符")
            if row["sha256"] in seen:
                row["duplicate"] = True
            seen.add(row["sha256"])
            result = check(path, item, out.resolve(), oda)
            row["result"] = result
            expected = item.get("expect", {})
            if not isinstance(expected, dict):
                raise ValueError("expect 须为字段与期望值的映射")
            mismatch = [k for k, v in expected.items() if k not in result or v != result[k]]
            if mismatch:
                raise ValueError("与预期不符 " + "、".join(mismatch))
            row["status"] = "matched" if expected or item.get("negative_layers") or item.get("span_check") else "read"
        except Exception as exc:
            # 单份异常不能跳过余下样本，最终以非零状态返回，错误只写本地。
            row.update(status="error", reason=f"{type(exc).__name__} {str(exc)[:240]}")
        row["seconds"] = round(perf_counter()-start, 4)
        rows.append(row)
    counts = Counter(r["status"] for r in rows)
    data = dict(total=len(rows), unique=len(seen), counts=dict(counts), rows=rows)
    (out/"stress.local.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True)
    cli.add_argument("--cases", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--oda", type=Path)
    a = cli.parse_args()
    try:
        data = run(a.root, json.loads(a.cases.read_text(encoding="utf-8-sig")), a.out, a.oda)
    except (ValueError, OSError) as exc:
        cli.exit(2, f"未能创建批次，{exc}\n")
    print(f"测试 {data['total']} 项，去重后 {data['unique']} 份。" + str(data["counts"]))
    if data["counts"].get("error"):
        cli.exit(1, "部分样本未通过，详见 stress.local.json\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
