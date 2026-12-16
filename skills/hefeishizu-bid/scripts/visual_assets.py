"""Validate reviewed visual assets without claiming to detect Agent tools locally.

INPUT: optional visual-assets.json, local images, review hashes and optional review-item number (alone: that item's
       required figures only; with with_unplanned: also the figures no other item's required job claims, for the
       single-item review draft).
       Scene jobs may also carry the fields written for automatic generation (prompt, aspect, caption, purpose,
       source_refs; v1.1): checked when present, older manifests without them still load.
       For a 单黑色 project (locked format; unset follows 暗标) the CLI and colour_picture_issues() also refuse
       colour pictures.
OUTPUT: validated image records with optional standalone layout (compact, full-width, or landscape for a technical
        diagram that gets a page of its own turned sideways), required-job coverage, technical-diagram
        resolution warnings and build-dependency issues; CLI exits 1 on errors.
POS: stage-5/6 visual provenance and stage-6/7 change detection, no network calls.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from PIL import Image, UnidentifiedImageError

from docx_font_profiles import format_field_value, project_document_format

KINDS = {"ai-illustration", "source-photo", "technical-diagram"}
CHECKS = ("content", "safety", "identity", "legibility")
# 场景图作业可选的画面比例（v1.1 自动出图）：横构图为主，正方形留给局部特写
SCENE_ASPECTS = ("16:9", "3:2", "4:3", "1:1")
# 场景图作业为自动出图另写的字段（v1.1）：有就查类型，老清单没有照常读
JOB_TEXT_FIELDS = ("prompt", "caption", "purpose", "group")
# 技术图（总平面图、进度横道图/网络图、节点详图等）清晰度建议下限（约 A4 版心 150 DPI），防模糊不可机读
MIN_TECH_DIAGRAM_LONG = 900
MIN_TECH_DIAGRAM_SHORT = 450
TECH_CAPTION_RE = re.compile(r"总平面|平面布置|网络图|横道图|进度计划|进度图|节点详图|系统图|流程图")


# 暗标单黑色：缩略后任一像素 RGB 三通道相差超过这个值算彩色（validate_docx_format 查成品内嵌图用同一个判断）
COLOUR_TOLERANCE = 15


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def picture_has_colour(picture: Image.Image) -> bool:
    """灰度图（1/L/LA）直接算黑白；彩色模式的缩到 128 像素内逐点比三通道，接近灰色的照样算黑白。"""
    if picture.mode in {"1", "L", "LA"}:
        return False
    rgb = picture.convert("RGB")
    rgb.thumbnail((128, 128))
    raw = rgb.tobytes()
    return any(max(abs(raw[i] - raw[i + 1]), abs(raw[i + 1] - raw[i + 2]), abs(raw[i] - raw[i + 2]))
               > COLOUR_TOLERANCE for i in range(0, len(raw), 3))


def colour_picture_issues(assets: dict[Path, dict]) -> list[str]:
    """单黑色项目在登记、逐项确认时就查彩色图，不等到阶段 6 成品校验才发现（v1.1）。"""
    issues = []
    for image_path, meta in assets.items():
        try:
            with Image.open(image_path) as picture:
                coloured = picture_has_colour(picture)
        except (OSError, UnidentifiedImageError):
            continue  # 打不开的图在登记核对里另有报错
        if coloured:
            issues.append(f"项目格式为单黑色，图“{meta.get('caption') or image_path.name}”含彩色：场景图用 prepare_images.py "
                          "转灰度，脚本绘制的图加 --monochrome 重出，重出后重新检查登记")
    return issues


def check_scene_job_fields(job: dict) -> None:
    """自动出图另写的作业字段（v1.1）：写了就要写对，免得出图或登记到一半才报错。"""
    label = job["id"]
    for key in JOB_TEXT_FIELDS:
        if key in job and (not isinstance(job[key], str) or not job[key].strip()):
            raise ValueError(f"必需配图作业 {label} 的 {key} 须是非空文字")
    if "aspect" in job and job["aspect"] not in SCENE_ASPECTS:
        raise ValueError(f"必需配图作业 {label} 的画面比例只能是 {'、'.join(SCENE_ASPECTS)}")
    refs = job.get("source_refs")
    if "source_refs" in job and (not isinstance(refs, list) or not refs
                                 or any(not isinstance(ref, str) or not ref.strip() for ref in refs)):
        raise ValueError(f"必需配图作业 {label} 的 source_refs 须是非空的依据编号列表")


def load_visual_assets(path: Path, *, item_no: int | None = None, with_unplanned: bool = False) -> dict[Path, dict]:
    """A review is valid only for the exact bytes inspected; never auto-approve it.

    item_no 只核对这一项的必需图（别的项可以还没做）。with_unplanned 给单项审阅稿用：另收不属于别项必需作业的图
    （没登记作业的、作业没写项号的），用到时照样核对登记、图题和哈希，但不要求都插进这一项。
    """
    path = path.resolve()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("图片清单 schema_version 必须为 1")
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise ValueError("图片清单 assets 必须是列表")
    jobs = data.get("required_jobs", [])
    if not isinstance(jobs, list):
        raise ValueError("required_jobs 必须为列表")
    planned = {}
    for job in jobs:
        if not isinstance(job, dict) or any(not isinstance(job.get(key), str) or not job[key].strip()
                                            for key in ("id", "kind", "section")):
            raise ValueError("必需配图作业须登记 id、kind、section")
        if job["id"] in planned or job["kind"] not in KINDS:
            raise ValueError(f"必需配图作业编号重复或类型无效：{job['id']}")
        if "item" in job and (type(job["item"]) is not int or job["item"] < 1):
            raise ValueError(f"必需配图的评审项序号须为正整数：{job['id']}")
        check_scene_job_fields(job)
        planned[job["id"]] = job
    if item_no is not None:
        # 逐项写作时只核对本项已登记的必需图，后续评审项可尚未完成。
        other_items = {key for key, job in planned.items() if "item" in job and job["item"] != item_no}
        planned = {key: job for key, job in planned.items() if job.get("item") == item_no}
        assets = [item for item in assets if isinstance(item, dict) and (
            item.get("id") in planned or (with_unplanned and item.get("id") not in other_items))]
        if not planned and not assets:
            return {}
    result, ids, captions = {}, set(), set()
    for item in assets:
        if not isinstance(item, dict):
            raise ValueError("图片条目必须是对象")
        for key in ("id", "file", "caption", "purpose", "section"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"图片条目缺少 {key}")
        label = item["id"]
        job = planned.get(label)
        if job and (item.get("kind") != job["kind"] or item["section"] != job["section"]):
            raise ValueError(f"配图类型或小节与作业不符：{label}")
        if label in ids or item["caption"] in captions:
            raise ValueError(f"图片编号或图题重复：{label}")
        ids.add(label)
        captions.add(item["caption"])
        image_path = (path.parent / item["file"]).resolve()
        if image_path in result or not image_path.is_file():
            raise ValueError(f"图片路径重复或不存在：{label}")
        if not isinstance(item.get("kind"), str) or item["kind"] not in KINDS:
            raise ValueError(f"图片类型无效：{label}")
        if "layout" in item and item["layout"] not in ("compact", "full-width", "landscape"):
            raise ValueError(f"单图版式须为 compact、full-width 或 landscape：{label}")
        # 横向整页只给技术图（长篇进度图，长篇对照复盘用户定 f），示意图和照片放大了也不增加信息
        if item.get("layout") == "landscape" and item.get("kind") != "technical-diagram":
            raise ValueError(f"横向整页只用于技术图：{label}")
        refs = item.get("source_refs")
        if not isinstance(refs, list) or not refs or any(not isinstance(x, str) or not x.strip() for x in refs):
            raise ValueError(f"图片缺少事实/资源/图纸依据：{label}")
        review = item.get("review") or {}
        if not isinstance(review, dict) or any(review.get(k) is not True for k in CHECKS):
            raise ValueError(f"图片尚未完成内容、安全、身份、可读性检查：{label}")
        sha = digest(image_path)
        if review.get("sha256") != sha:
            raise ValueError(f"图片在检查后发生变化，须重新检查：{label}")
        if not isinstance(review.get("note"), str) or not review["note"].strip():
            raise ValueError(f"图片缺少检查说明：{label}")
        if "group" in item and (not isinstance(item["group"], str) or not item["group"].strip()):
            raise ValueError(f"组图题须为非空文字：{label}")
        if item["kind"] == "ai-illustration":
            # 组图里每张只写短图名，“示意”写在整组的组图题上也算（2026-12-16 用户定 B）
            if "示意" not in item["caption"] + item.get("group", ""):
                raise ValueError(f"生成图片图题须明确为示意：{label}")
            generation = item.get("generation") or {}
            if not isinstance(generation, dict) or any(not isinstance(generation.get(k), str) or not generation[k].strip()
                                                       for k in ("tool", "mode", "prompt")):
                raise ValueError(f"生成图片缺少工具、模式或提示词记录：{label}")
        result[image_path] = {**item, "sha256": sha, "required_section": job["section"] if job else None}
    missing = planned.keys() - ids
    if missing:
        raise ValueError(f"必需配图尚未完成：{'、'.join(sorted(missing))}")
    if not result:
        raise ValueError("图片清单 assets 必须是非空列表")
    return result


def visual_dependency_issues(report: dict, docx_path: Path | None = None) -> list[str]:
    """Legacy reports without visual tracking remain readable; new reports fail closed."""
    if not isinstance(report, dict):
        return ["构建报告图片来源记录损坏，须重新出稿"]
    if "image_sources" not in report and "visual_manifest" not in report:
        return []
    sources = report.get("image_sources", [])
    if not isinstance(sources, list):
        return ["构建报告图片来源记录损坏，须重新出稿"]
    records = list(sources)
    if report.get("visual_manifest") is not None:
        records.append(report["visual_manifest"])
    issues = []
    for item in records:
        if not isinstance(item, dict) or not isinstance(item.get("file"), str) or not item.get("file"):
            issues.append("构建报告图片来源记录损坏，须重新出稿")
            continue
        path = Path(item["file"])
        try:
            valid = path.is_file() and digest(path) == item.get("sha256")
        except OSError:
            valid = False
        if not valid:
            issues.append(f"图片或图文清单已变化/缺失，须重新检查并出稿：{path.name}")
    if docx_path is not None and "image_sources" in report:
        # Word can replace an embedded picture without changing any source PNG.
        # Compare media bytes as well, so the approved sources still match delivery.
        expected = {item["sha256"] for item in sources
                    if isinstance(item, dict) and isinstance(item.get("sha256"), str)}
        try:
            with ZipFile(docx_path) as package:
                actual = {hashlib.sha256(package.read(name)).hexdigest()
                          for name in package.namelist() if name.startswith("word/media/") and not name.endswith("/")}
            if actual != expected:
                issues.append("DOCX 内嵌图片与构建记录不一致，须重新检查并出稿")
        except (OSError, BadZipFile):
            issues.append("DOCX 内嵌图片无法核对，须重新检查并出稿")
    return issues


def technical_diagram_warnings(assets_or_sources: dict[Path, dict] | list[dict]) -> list[dict]:
    """对技术类位图（总平面图、进度图、节点详图等）检查像素分辨率，过低时输出可读性预警（不阻断）。"""
    items: list[tuple[Path, str, str]] = []
    if isinstance(assets_or_sources, dict):
        for image_path, meta in assets_or_sources.items():
            items.append((Path(image_path), str(meta.get("kind") or ""), str(meta.get("caption") or image_path.name)))
    elif isinstance(assets_or_sources, list):
        for meta in assets_or_sources:
            if not isinstance(meta, dict) or not meta.get("file"):
                continue
            image_path = Path(str(meta["file"]))
            items.append((image_path, str(meta.get("kind") or ""), str(meta.get("caption") or image_path.name)))

    warnings: list[dict] = []
    seen: set[str] = set()
    for image_path, kind, caption in items:
        is_tech = kind == "technical-diagram" or (not kind and bool(TECH_CAPTION_RE.search(caption)))
        if not is_tech or not image_path.is_file():
            continue
        key = str(image_path.resolve())
        if key in seen:
            continue
        seen.add(key)
        try:
            with Image.open(image_path) as img:
                width, height = img.size
        except (OSError, UnidentifiedImageError):
            continue
        long_side, short_side = max(width, height), min(width, height)
        if long_side < MIN_TECH_DIAGRAM_LONG or short_side < MIN_TECH_DIAGRAM_SHORT:
            warnings.append({
                "file": str(image_path),
                "caption": caption,
                "width": width,
                "height": height,
                "message": (
                    f"技术图“{caption}”分辨率偏低（{width}×{height}px，建议长边≥{MIN_TECH_DIAGRAM_LONG}px、"
                    f"短边≥{MIN_TECH_DIAGRAM_SHORT}px），导出 PDF 后可能导致标注模糊或难以机读；"
                    "建议改用高清重绘或同源 SVG/高清 PNG"
                ),
            })
    return warnings


def single_black_manifest(manifest: Path) -> bool:
    """清单所在项目锁定的格式是单黑色就查彩色（单黑色不设时随暗标，2026-12-16 用户定）；不在项目里或格式没确认的
    不查（成品校验照样会查）。"""
    try:
        record = project_document_format(manifest)
    except ValueError:
        return False
    return bool(record and format_field_value(record, "single_black"))


def main() -> int:
    parser = argparse.ArgumentParser(description="检查图文清单及图片审查记录；不探测当前 Agent 的工具。")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        assets = load_visual_assets(args.manifest)
    except (OSError, ValueError, TypeError) as exc:
        print(f"图片检查失败：{exc}")
        return 1
    colour_issues = colour_picture_issues(assets) if single_black_manifest(args.manifest) else []
    if colour_issues:
        print("图片检查失败：" + "；".join(colour_issues))
        return 1
    warnings = technical_diagram_warnings(assets)
    payload = {"assets": len(assets), "status": "passed"}
    if warnings:
        payload["warnings"] = [w["message"] for w in warnings]
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
