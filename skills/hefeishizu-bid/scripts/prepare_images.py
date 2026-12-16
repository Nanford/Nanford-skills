"""Turn a generated scene picture into a reviewed manifest entry (v1.1, 2026-12-15 用户定：场景效果图自动出).

INPUT: <project>/analysis/visual-assets.json (the scene job: prompt, caption, purpose, source_refs, optional aspect
       and layout); a raw picture from analysis/images/raw/ (the API route logs it in generation-log.json; a picture
       from the session's own tool comes with --raw, --tool and --mode); the confirmed project format (单黑色 → 灰度；不设时随暗标).
OUTPUT: --show-prompts prints the final prompts for the session's own picture tool; the default run writes the
        processed picture to analysis/images/candidates/<id>.jpg (a new -vN name when one with other bytes is
        already there) and records it in analysis/images/candidates.json; --approve copies a candidate the Agent
        has looked at to output/实施方案/images/ and adds it to the manifest's assets with its review record,
        checked by visual_assets.py first. Pictures that are never approved stay out of output/.
POS: stage 5 between generating and assembling. Processing is what the tender's format needs: 灰度（格式为单黑色时）,
     long side at most 2000 px, JPEG. The raw picture stays in the project as generated, and the caption carries
     the visible “AI 生成” label (image-generation.md), so nothing here sets out to remove the generator's marks.
     It never marks a picture as checked by itself: --approve needs the Agent's note of what it looked at.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from generate_images import final_prompt
from image_jobs import (CANDIDATE_DIR, CANDIDATE_SCHEMA, CANDIDATES_PATH, LOG_PATH, MANIFEST, OUTPUT_DIR, RAW_DIR,
                        single_black_project, generation_log, manifest, now_text, read_json, scene_jobs, write_json)
from visual_assets import CHECKS, load_visual_assets

MAX_LONG_SIDE = 2000  # 15 厘米宽约 340 dpi，够印刷；再大只是让 DOCX 和上传包变重
JPEG_QUALITY = 88
CAPTION_WORDS = ("示意", "AI 生成")  # 示意：不冒充实拍；AI 生成：显式标识，写在图题里（image-generation.md）
JOB_FIELDS = ("caption", "purpose", "source_refs")


def find_job(project: Path, job_id: str) -> dict:
    job = next((job for job in scene_jobs(project) if job["id"] == job_id), None)
    if job is None:
        raise ValueError(f"图文清单里没有写了提示词的场景图作业 {job_id}")
    missing = [key for key in JOB_FIELDS if not job.get(key)]
    if missing:
        raise ValueError(f"场景图作业 {job_id} 还缺 {'、'.join(missing)}：登记前在图文清单的作业里补上")
    # 组图里每张只写短图名的，“示意”“AI 生成”写在整组的组图题（group）上（2026-12-16 用户定 B）
    lacking = [word for word in CAPTION_WORDS if word not in job["caption"] + str(job.get("group") or "")]
    if lacking:
        raise ValueError(f"场景图作业 {job_id} 的图题须写明“{'”“'.join(lacking)}”，如“图 2-3 基槽开挖与验槽示意（AI 生成）”；"
                         "组图里的图可写在组图题 group 上")
    return job


def raw_from_log(project: Path, job_id: str) -> tuple[Path, dict]:
    """没给 --raw 时取这一张最近一次成功的出图记录（API 出的，或会话工具交进来过的）。"""
    entries = [entry for entry in generation_log(project)["entries"]
               if entry.get("id") == job_id and entry.get("status") == "ok"]
    if not entries:
        raise ValueError(f"{job_id} 没有出图记录：会话自带工具出的图用 --raw、--tool、--mode 交进来")
    entry = entries[-1]
    mode = f"{entry['mode']}（{entry['model']}）" if entry.get("model") else entry["mode"]
    return project / entry["file"], {"tool": entry["provider"], "mode": mode, "prompt": entry["prompt"]}


def raw_from_session(project: Path, job: dict, raw: Path, tool: str, mode: str, mono: bool) -> tuple[Path, dict]:
    """会话自带工具出的图：先复制进项目留底，提示词按 --show-prompts 给的那一版记。"""
    if not tool.strip() or not mode.strip():
        raise ValueError("会话自带工具出的图要写 --tool（实际调用的工具名）和 --mode（如“会话内置工具”）")
    if not raw.is_file():
        raise ValueError(f"找不到图片 {raw}")
    folder = (project / RAW_DIR).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    if raw.resolve().parent == folder:
        kept = raw.resolve()  # 已经存在原图目录里的，不再复制一份
    else:
        number = 1
        while any(folder.glob(f"{job['id']}-{number}.*")):
            number += 1
        kept = folder / f"{job['id']}-{number}{raw.suffix.lower() or '.png'}"
        shutil.copyfile(raw, kept)
    generation = {"tool": tool.strip(), "mode": mode.strip(), "prompt": final_prompt(job, mono)}
    # 会话工具出的图也记进出图记录：重出次数和来源跟 API 出的图一样可查；同一张交两次只记一次
    log = generation_log(project)
    if any(entry.get("file") == kept.relative_to(project.resolve()).as_posix() for entry in log["entries"]):
        return kept, generation
    log["entries"].append({"id": job["id"], "provider": generation["tool"], "model": "", "mode": generation["mode"],
                           "prompt": generation["prompt"], "aspect": job.get("aspect", "16:9"),
                           "created_at": now_text(), "status": "ok",
                           "file": kept.relative_to(project.resolve()).as_posix(),
                           "sha256": hashlib.sha256(kept.read_bytes()).hexdigest()})
    write_json(project / LOG_PATH, log)
    return kept, generation


def processed(raw: Path, grayscale: bool) -> Image.Image:
    try:
        with Image.open(raw) as source:
            picture = ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, UnidentifiedImageError) as exc:
        raise ValueError(f"{raw.name} 不是能打开的图片：{exc}") from exc
    if grayscale:
        picture = picture.convert("L")
    if max(picture.size) > MAX_LONG_SIDE:
        picture.thumbnail((MAX_LONG_SIDE, MAX_LONG_SIDE), Image.Resampling.LANCZOS)
    return picture


def versioned_path(folder: Path, job_id: str, data: bytes) -> Path:
    """同名文件内容不同就另起 -v2、-v3：已经看过、登记过的图不被覆盖。"""
    folder.mkdir(parents=True, exist_ok=True)
    candidate, version = folder / f"{job_id}.jpg", 1
    while candidate.exists() and candidate.read_bytes() != data:
        version += 1
        candidate = folder / f"{job_id}-v{version}.jpg"
    return candidate


def encode(picture: Image.Image) -> bytes:
    buffer = io.BytesIO()
    picture.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue()


def candidates(project: Path) -> dict:
    data = read_json(project / CANDIDATES_PATH, {"schema": CANDIDATE_SCHEMA, "items": []})
    if data.get("schema") != CANDIDATE_SCHEMA or not isinstance(data.get("items"), list):
        raise ValueError(f"{CANDIDATES_PATH.as_posix()} 格式不对")
    return data


def prepare(project: Path, job_id: str, raw: Path | None, tool: str, mode: str, monochrome: bool) -> dict:
    job = find_job(project, job_id)
    mono = single_black_project(project) or monochrome
    raw_path, generation = (raw_from_session(project, job, raw, tool, mode, mono) if raw is not None
                            else raw_from_log(project, job_id))
    data = encode(processed(raw_path, mono))
    target = versioned_path(project / CANDIDATE_DIR, job_id, data)
    target.write_bytes(data)
    item = {"id": job_id, "candidate": target.relative_to(project).as_posix(), "kind": "ai-illustration",
            "caption": job["caption"], "section": job["section"], "purpose": job["purpose"],
            "source_refs": job["source_refs"], "generation": generation,
            "raw": raw_path.resolve().relative_to(project.resolve()).as_posix(),
            "sha256": hashlib.sha256(data).hexdigest(),
            "grayscale": mono, "prepared_at": now_text()}
    for key in ("layout", "group"):
        if job.get(key):
            item[key] = job[key]
    store = candidates(project)
    store["items"] = [entry for entry in store["items"] if entry.get("id") != job_id] + [item]
    write_json(project / CANDIDATES_PATH, store)
    return item


def approved_entry(candidate: dict, file_text: str, note: str) -> dict:
    entry = {"file": file_text, **{key: candidate[key] for key in ("id", "kind", "caption", "section", "purpose",
                                                                   "source_refs", "generation") if key in candidate}}
    for key in ("layout", "group"):
        if candidate.get(key):
            entry[key] = candidate[key]
    return {**entry, "review": {"sha256": candidate["sha256"], **{check: True for check in CHECKS},
                                "note": note.strip()}}


def check_alone(project: Path, job: dict, entry: dict) -> None:
    """只拿这一张和它的作业过一遍 visual_assets 的校验，别的图还没做不算错。"""
    folder = (project / MANIFEST).parent
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", dir=folder, delete=False, encoding="utf-8")
    probe = Path(handle.name)
    handle.close()
    try:
        write_json(probe, {"schema_version": 1, "required_jobs": [job], "assets": [entry]})
        load_visual_assets(probe)
    finally:
        probe.unlink(missing_ok=True)


def approve(project: Path, job_id: str, note: str) -> dict:
    """Agent 打开看过、四项（内容、安全、身份、可读）都合格后才调；图在看过之后变了就不收。"""
    if len(note.strip()) < 10:
        raise ValueError("--note 写清看过什么：动作和构造对不对、防护是否合规、有没有字和标志、灰度下是否清楚")
    store = candidates(project)
    candidate = next((item for item in store["items"] if item.get("id") == job_id), None)
    if candidate is None:
        raise ValueError(f"{job_id} 没有候选图：先运行 prepare_images.py 处理")
    source = project / candidate["candidate"]
    blob = source.read_bytes() if source.is_file() else b""
    if hashlib.sha256(blob).hexdigest() != candidate["sha256"]:
        raise ValueError(f"{job_id} 的候选图在处理后变了或不见了：重新处理、重新看")
    job = find_job(project, job_id)
    # 图题、小节、用途和依据取作业里现在的写法：处理之后改了图题不用重出图
    candidate = {**candidate, **{key: job[key] for key in ("caption", "section", "purpose", "source_refs")},
                 "layout": job.get("layout"), "group": job.get("group")}
    target = versioned_path(project / OUTPUT_DIR, job_id, blob)
    created = not target.exists()
    target.write_bytes(blob)
    entry = approved_entry(candidate, Path("..", target.relative_to(project)).as_posix(), note)
    try:
        check_alone(project, job, entry)
    except ValueError:
        if created:
            target.unlink(missing_ok=True)
        raise
    data = manifest(project)
    data["assets"] = [item for item in data.get("assets") or [] if item.get("id") != job_id] + [entry]
    write_json(project / MANIFEST, data)
    store["items"] = [item for item in store["items"] if item.get("id") != job_id]
    write_json(project / CANDIDATES_PATH, store)
    return entry


def show_prompts(project: Path, only: list[str]) -> str:
    mono = single_black_project(project)
    jobs = [job for job in scene_jobs(project) if not only or job["id"] in only]
    return "\n".join(f"- {job['id']}（{job.get('aspect', '16:9')}）：{final_prompt(job, mono)}" for job in jobs)


def main() -> int:
    parser = argparse.ArgumentParser(description="场景图处理（灰度、压缩）成候选，看过后登记进图文清单。")
    parser.add_argument("project", type=Path, help="项目目录")
    parser.add_argument("--id", dest="job_id", help="场景图作业的图号")
    parser.add_argument("--raw", type=Path, help="会话自带工具出的原图；API 出的图不用给，按出图记录取最近一张")
    parser.add_argument("--tool", default="", help="会话自带工具的实际名称")
    parser.add_argument("--mode", default="", help="调用方式，如“会话内置工具”")
    parser.add_argument("--monochrome", action="store_true", help="项目格式不是单黑色、这张图仍要黑白时转灰度")
    parser.add_argument("--approve", action="store_true", help="看过候选图、四项都合格后登记进图文清单")
    parser.add_argument("--note", default="", help="--approve 时写看过什么、结论是什么")
    parser.add_argument("--show-prompts", action="store_true", help="列出给会话自带工具用的完整提示词")
    parser.add_argument("--only", action="append", default=[], metavar="图号", help="--show-prompts 只列这几张")
    args = parser.parse_args()
    project = args.project.expanduser().resolve()
    try:
        if args.show_prompts:
            print(show_prompts(project, args.only))
            return 0
        if not args.job_id:
            parser.error("要给 --id")
        if args.approve:
            entry = approve(project, args.job_id, args.note)
            print(f"已登记 {entry['id']}：{entry['caption']}")
            return 0
        item = prepare(project, args.job_id, args.raw, args.tool, args.mode, args.monochrome)
    except (OSError, ValueError) as exc:
        print(f"处理失败：{exc}", file=sys.stderr)
        return 2
    print(f"候选图：{project / item['candidate']}（{'灰度' if item['grayscale'] else '彩色'}）\n"
          "打开看过：动作和构造、安全防护、有没有字和标志、灰度下是否清楚。合格的运行 "
          f"--id {item['id']} --approve --note \"看过的内容和结论\"；不合格的改提示词重出。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
