"""Shared paths and records for scene-picture generation (v1.1, 2026-12-15 用户定：场景效果图自动出).

INPUT: <project>/analysis/visual-assets.json (required_jobs of kind ai-illustration, with the prompt, aspect,
       caption, purpose and source_refs written at stage 5); the confirmed project format (单黑色, which follows 暗标 when unset).
OUTPUT: project paths (raw pictures, generation log, candidates, approved pictures); scene_jobs(); read_json/write_json with an
        atomic replace; single_black_project(); the attempt count per job.
POS: helper for generate_images.py (API route) and prepare_images.py (processing and registration). No network,
     no key handling; the session's own picture tools write into RAW_DIR and go through prepare_images.py too.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path

from docx_font_profiles import format_field_value, project_document_format
from visual_assets import SCENE_ASPECTS

MANIFEST = Path("analysis") / "visual-assets.json"
RAW_DIR = Path("analysis") / "images" / "raw"
LOG_PATH = Path("analysis") / "images" / "generation-log.json"
CANDIDATES_PATH = Path("analysis") / "images" / "candidates.json"
CANDIDATE_DIR = Path("analysis") / "images" / "candidates"  # 处理好、还没看过的图，不进 output/
OUTPUT_DIR = Path("output") / "实施方案" / "images"  # 看过、登记了的图，组装时从这里取
LOG_SCHEMA = "hfsz-image-log/1"
CANDIDATE_SCHEMA = "hfsz-image-candidates/1"
DEFAULT_ASPECT = "16:9"
# 第一次加重出三次（blind-visual.md 第六节）；再多要用户同意，按张计费的 API 不能无限重试
MAX_ATTEMPTS = 4


def now_text() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path: Path, default: dict) -> dict:
    """读不到就用默认值；文件坏了报错，不悄悄覆盖。"""
    if not path.is_file():
        return json.loads(json.dumps(default))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path.name} 读不出来: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 须是 JSON 对象")
    return data


def write_json(path: Path, data: dict) -> Path:
    """先写临时文件再替换；Windows 上目标被短暂占用时稍等重试一次。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.stem, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        try:
            os.replace(temporary, path)
        except PermissionError:
            time.sleep(0.5)
            os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return path


def manifest(project: Path) -> dict:
    data = read_json(project / MANIFEST, {"schema_version": 1, "required_jobs": [], "assets": []})
    if data.get("schema_version") != 1:
        raise ValueError("图片清单 schema_version 必须为 1")
    return data


def scene_jobs(project: Path) -> list[dict]:
    """要自动出的场景图：图文清单里写了提示词的 ai-illustration 作业。"""
    jobs = manifest(project).get("required_jobs") or []
    scenes = [job for job in jobs if isinstance(job, dict) and job.get("kind") == "ai-illustration"]
    for job in scenes:
        if not isinstance(job.get("prompt"), str) or not job["prompt"].strip():
            raise ValueError(f"场景图作业 {job.get('id')} 还没写提示词（prompt）：阶段 5 写到这一节时补上")
        if job.get("aspect", DEFAULT_ASPECT) not in SCENE_ASPECTS:
            raise ValueError(f"场景图作业 {job['id']} 的画面比例只能是 {'、'.join(SCENE_ASPECTS)}")
    return scenes


def single_black_project(project: Path) -> bool:
    """项目格式为单黑色的，场景图提示词要黑白，处理时转灰度。单黑色是格式字段：招标文件写了的是要求，没写的由用户
    选，不设时随暗标（2026-12-16 用户定；原来暗标一律单黑色，2026-12-15 用户定 D2-A）。"""
    record = project_document_format(project / "analysis" / "placeholder")
    if record is None:
        raise ValueError(f"{project} 不是已确认格式的项目（没有 project-state.json 或格式未确认）")
    return bool(format_field_value(record, "single_black"))


def generation_log(project: Path) -> dict:
    log = read_json(project / LOG_PATH, {"schema": LOG_SCHEMA, "entries": []})
    if log.get("schema") != LOG_SCHEMA or not isinstance(log.get("entries"), list):
        raise ValueError(f"{LOG_PATH} 格式不对")
    return log


def attempts(log: dict, job_id: str) -> int:
    """已经出过几张（成功的才算，失败不扣次数）。"""
    return sum(1 for entry in log["entries"] if entry.get("id") == job_id and entry.get("status") == "ok")
