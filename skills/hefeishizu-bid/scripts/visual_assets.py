"""Validate reviewed visual assets without claiming to detect Agent tools locally.

INPUT: optional visual-assets.json, local images, review hashes and optional review-item number (alone: that item's
       required figures only; with with_unplanned: also the figures no other item's required job claims, for the
       single-item review draft).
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

KINDS = {"ai-illustration", "source-photo", "technical-diagram"}
CHECKS = ("content", "safety", "identity", "legibility")
# 技术图（总平面图、进度横道图/网络图、节点详图等）清晰度建议下限（约 A4 版心 150 DPI），防模糊不可机读
MIN_TECH_DIAGRAM_LONG = 900
MIN_TECH_DIAGRAM_SHORT = 450
TECH_CAPTION_RE = re.compile(r"总平面|平面布置|网络图|横道图|进度计划|进度图|节点详图|系统图|流程图")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
        if item["kind"] == "ai-illustration":
            if "示意" not in item["caption"]:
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


def main() -> int:
    parser = argparse.ArgumentParser(description="检查图文清单及图片审查记录；不探测当前 Agent 的工具。")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        assets = load_visual_assets(args.manifest)
    except (OSError, ValueError, TypeError) as exc:
        print(f"图片检查失败：{exc}")
        return 1
    warnings = technical_diagram_warnings(assets)
    payload = {"assets": len(assets), "status": "passed"}
    if warnings:
        payload["warnings"] = [w["message"] for w in warnings]
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
