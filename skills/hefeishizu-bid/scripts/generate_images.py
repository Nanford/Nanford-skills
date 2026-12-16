"""Generate scene pictures through the route the user chose (v1.1, 2026-12-15 用户定：场景效果图自动出).

INPUT: <project>/analysis/visual-assets.json required_jobs of kind ai-illustration with a prompt (and optional
       aspect); templates/image-providers.json (endpoint, default model, the environment variable names, the local
       Codex command and its picture folder); an API key from that provider's environment variable only, or the
       local Codex CLI logged in by the user (--provider codex, no key); the confirmed project format (暗标 → 黑白).
OUTPUT: raw pictures in analysis/images/raw/<id>-<n>.<ext>; one entry per call, written as soon as it returns, in
        analysis/images/generation-log.json (provider, model, final prompt, file, sha256 — never the key);
        --list-providers shows which keys are set (not their values), whether codex is installed and the default
        models; --dry-run shows the calls without a key or the network. Exit 0 when every call succeeded, 1 when
        some failed, 2 when nothing could be sent.
POS: the scripted routes of image-generation.md: three picture APIs, and the local Codex CLI (codex exec in an
     empty temporary folder with a read-only sandbox, reading the prompt from stdin; the picture is taken from
     Codex's own picture folder by session id, so Codex never touches the project; 2026-12-15 用户选 B). A
     picture tool inside the current session is called by the Agent directly and handed in through
     prepare_images.py --raw. Runs only with --provider the user picked: no default and no silent switch to
     another route when a call fails. Pictures go through prepare_images.py (灰度、压缩、候选登记) and the
     Agent's own look before they enter the manifest.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from image_jobs import (DEFAULT_ASPECT, LOG_PATH, MAX_ATTEMPTS, RAW_DIR, attempts, single_black_project, generation_log,
                        manifest, now_text, scene_jobs, write_json)

PROVIDERS_PATH = Path(__file__).resolve().parents[1] / "templates" / "image-providers.json"
# 统一加在提示词后面：画面不带字（暗标身份和单黑之外，AI 画的汉字多半是错字），防护合规
NO_TEXT_GUARD = ("画面中不得出现任何文字、字母、数字、标志、logo、横幅标语、水印和企业名称；作业人员按规范佩戴安全帽、"
                 "反光背心等防护用品。No text, letters, numbers, logos, banners or watermarks anywhere in the image.")
MONO_GUARD = "黑白纪实摄影，高对比，主体清晰。Black-and-white documentary photograph, high contrast."
# 各家的横构图尺寸：OpenAI 宽高须为 16 的倍数；Seedream 用约 2K 的推荐尺寸【推断，首次真机出图时复核】
OPENAI_SIZES = {"16:9": "1536x864", "3:2": "1536x1024", "4:3": "1536x1152", "1:1": "1024x1024"}
SEEDREAM_SIZES = {"16:9": "2560x1440", "3:2": "2496x1664", "4:3": "2304x1728", "1:1": "2048x2048"}
RETRY_STATUS = {429, 500, 502, 503, 504}
RETRY_WAITS = (3, 9)


class ProviderError(RuntimeError):
    """A call that failed for a reason the user can act on (key, quota, refusal, network)."""


def load_providers() -> dict:
    data = json.loads(PROVIDERS_PATH.read_text(encoding="utf-8"))
    providers = data.get("providers") if isinstance(data, dict) else None
    if data.get("schema_version") != 1 or not isinstance(providers, dict) or not providers:
        raise ValueError(f"{PROVIDERS_PATH.name} 格式不对")
    return providers


def setting(config: dict, field: str) -> str:
    """环境变量覆盖配置里的默认值（模型名会变，不改模板）。"""
    return os.environ.get(config.get(f"{field}_env", ""), "") or config[field]


def final_prompt(job: dict, mono: bool) -> str:
    return " ".join(part for part in (job["prompt"].strip(), MONO_GUARD if mono else "", NO_TEXT_GUARD) if part)


def build_request(name: str, config: dict, prompt: str, aspect: str, key: str) -> tuple[str, dict, dict]:
    """三家的请求：地址、请求头、请求体。key 只进请求头，不进日志。"""
    model = setting(config, "model")
    url = setting(config, "endpoint").replace("{model}", model)
    if name == "gemini":
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["TEXT", "IMAGE"],
                                     "imageConfig": {"aspectRatio": aspect, "imageSize": "2K"}}}
        return url, {"x-goog-api-key": key}, body
    if name == "openai":
        body = {"model": model, "prompt": prompt, "n": 1, "size": OPENAI_SIZES[aspect], "output_format": "png"}
        return url, {"Authorization": f"Bearer {key}"}, body
    if name == "seedream":
        # 不叠平台水印：画面里不能有字；显式的“AI 生成”标识写在图题里（image-generation.md）
        body = {"model": model, "prompt": prompt, "size": SEEDREAM_SIZES[aspect], "response_format": "b64_json",
                "watermark": False, "stream": False}
        return url, {"Authorization": f"Bearer {key}"}, body
    raise ValueError(f"不认识的图片服务：{name}")


def post_json(url: str, headers: dict, body: dict, timeout: int) -> dict:
    """限流和服务端错误等一会儿再试两次；别的错误直接报，不换家。"""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    for wait in (*RETRY_WAITS, None):
        request = urllib.request.Request(url, data=data, method="POST",
                                         headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            if exc.code not in RETRY_STATUS or wait is None:
                raise ProviderError(f"HTTP {exc.code}：{detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            if wait is None:
                raise ProviderError(f"连不上图片服务：{exc}") from exc
        except json.JSONDecodeError as exc:
            raise ProviderError("图片服务返回的不是 JSON") from exc
        time.sleep(wait)
    raise ProviderError("图片服务没有返回结果")


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def is_cli(config: dict) -> bool:
    return config.get("type") == "cli"


def cli_path(config: dict) -> str | None:
    return shutil.which(setting(config, "command"))


def codex_instruction(prompt: str, aspect: str) -> str:
    return (f"请调用图片生成工具生成一张图片，提示词原样使用，不要改写：\n{prompt}\n画面比例 {aspect}。"
            "只生成这一张图；不要运行命令，不要读写文件，不要做别的事。生成后回复“已生成”。")


def image_files(folder: Path) -> dict[Path, float]:
    if not folder.is_dir():
        return {}
    return {path: path.stat().st_mtime for path in folder.rglob("*") if path.suffix.lower() in IMAGE_SUFFIXES}


def codex_events(stdout: str) -> list[dict]:
    events = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def codex_reply(events: list[dict], stderr: str) -> str:
    """Codex 最后一句回复；没有就取错误输出的末尾，给用户看为什么没出图。"""
    texts = [event["item"].get("text", "") for event in events
             if event.get("type") == "item.completed" and isinstance(event.get("item"), dict)
             and event["item"].get("type") == "agent_message"]
    return (texts[-1] if texts and texts[-1] else stderr.strip()[-300:]) or "没有输出"


def codex_image(config: dict, prompt: str, aspect: str, timeout: int) -> bytes:
    """本机 Codex 出一张：空的临时目录、只读沙箱，Codex 碰不到项目文件；图从它的存图目录按会话号取。"""
    command = cli_path(config)
    if not command:
        raise ProviderError(f"本机没有找到 codex 命令：{config['key_page']}")
    folder = Path(os.path.expanduser(setting(config, "images_dir")))
    before = image_files(folder)
    with tempfile.TemporaryDirectory(prefix="hfsz-codex-") as workdir:
        try:
            done = subprocess.run([command, "exec", "--json", "--skip-git-repo-check", "-s", "read-only", "-C", workdir,
                                   "--enable", "image_generation", "-"], input=codex_instruction(prompt, aspect),
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ProviderError(f"Codex 出图超过 {timeout} 秒没结束") from exc
        except OSError as exc:
            raise ProviderError(f"Codex 启动失败：{exc}") from exc
    events = codex_events(done.stdout)
    thread = next((str(e["thread_id"]) for e in events if e.get("type") == "thread.started" and e.get("thread_id")), "")
    # 只认这次会话目录里的新图，别的 Codex 会话同时出的图不拿；拿不到会话号时才看全部新图
    fresh = sorted((path for path, mtime in image_files(folder).items() if before.get(path) != mtime
                    and (not thread or path.parent.name == thread)), key=lambda path: path.stat().st_mtime)
    if not fresh:
        raise ProviderError(f"Codex 没有出图（退出码 {done.returncode}）：{codex_reply(events, done.stderr)}")
    return fresh[-1].read_bytes()


def download(url: str, timeout: int) -> bytes:
    """Seedream 只给链接时下载；链接有时效，下载失败按这一张失败记，不中断整批。"""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError(f"图片链接下载失败：{exc}") from exc


def image_bytes(name: str, payload: dict, timeout: int) -> bytes:
    """从返回里取图：Gemini 在 inlineData，OpenAI 和 Seedream 在 data[0]。取不到就把返回的说明报出来。"""
    try:
        if name == "gemini":
            parts = payload["candidates"][0]["content"]["parts"]
            inline = next(part.get("inlineData") or part.get("inline_data") for part in parts
                          if not part.get("thought") and (part.get("inlineData") or part.get("inline_data")))
            return base64.b64decode(inline["data"])
        item = payload["data"][0]
        if item.get("b64_json"):
            return base64.b64decode(item["b64_json"])
        if name == "seedream" and item.get("url"):
            return download(item["url"], timeout)
    except (KeyError, IndexError, TypeError, StopIteration, ValueError):
        pass
    reason = payload.get("error") or payload.get("promptFeedback") or payload.get("message") or "返回里没有图片"
    raise ProviderError(f"没有拿到图片：{str(reason)[:500]}")


def extension_for(blob: bytes) -> str:
    if blob.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if blob.startswith(b"RIFF") and blob[8:12] == b"WEBP":
        return ".webp"
    return ".png"


def save_raw(project: Path, job_id: str, blob: bytes) -> Path:
    """原图按出图次序另存，不覆盖前一张：重出的图和原来的都留着，登记时选用哪一张。"""
    folder = project / RAW_DIR
    folder.mkdir(parents=True, exist_ok=True)
    number = 1
    while any(folder.glob(f"{job_id}-{number}.*")):
        number += 1
    path = folder / f"{job_id}-{number}{extension_for(blob)}"
    path.write_bytes(blob)
    return path


def pick_jobs(project: Path, only: list[str], log: dict, extra_note: str) -> list[dict]:
    """没写 --only 时只出还没出过、也没登记的；--only 指名的照出（重出），但每张最多 MAX_ATTEMPTS 次。"""
    jobs = scene_jobs(project)
    known = {job["id"] for job in jobs}
    unknown = [job_id for job_id in only if job_id not in known]
    if unknown:
        raise ValueError(f"图文清单里没有这些写了提示词的场景图作业：{'、'.join(unknown)}")
    if only:
        chosen = [job for job in jobs if job["id"] in only]
    else:
        registered = {item.get("id") for item in manifest(project).get("assets") or [] if isinstance(item, dict)}
        chosen = [job for job in jobs if job["id"] not in registered and attempts(log, job["id"]) == 0]
    over = [job["id"] for job in chosen if attempts(log, job["id"]) >= MAX_ATTEMPTS]
    if over and not extra_note.strip():
        raise ValueError(f"{'、'.join(over)} 已出过 {MAX_ATTEMPTS} 张：按 blind-visual.md 第六节换成脚本绘制的图或删掉；"
                         "用户明确同意再出的，加 --extra-attempts-note 写明同意记录")
    return chosen


def generate_one(project: Path, name: str, config: dict, job: dict, mono: bool, key: str, timeout: int) -> dict:
    aspect = job.get("aspect", DEFAULT_ASPECT)
    prompt = final_prompt(job, mono)
    entry = {"id": job["id"], "provider": name, "model": setting(config, "model"), "mode": config.get("mode", "API"),
             "prompt": prompt, "aspect": aspect, "created_at": now_text()}
    try:
        if is_cli(config):
            blob = codex_image(config, prompt, aspect, max(timeout, int(config.get("timeout", 600))))
        else:
            url, headers, body = build_request(name, config, prompt, aspect, key)
            blob = image_bytes(name, post_json(url, headers, body, timeout), timeout)
    except ProviderError as exc:
        return {**entry, "status": "failed", "error": str(exc)}
    path = save_raw(project, job["id"], blob)
    return {**entry, "status": "ok", "file": path.relative_to(project).as_posix(),
            "sha256": hashlib.sha256(blob).hexdigest()}


def list_providers(providers: dict) -> str:
    lines = ["可用的出图方式（API 只看环境变量有没有设，不显示 key）："]
    for name, config in providers.items():
        if is_cli(config):
            state = "已安装" if cli_path(config) else f"未安装（{config['key_page']}）"
            lines.append(f"- {name}：{config['label']}；{state}；{config['billing']}")
            continue
        state = "已设置" if os.environ.get(config["api_key_env"]) else "未设置"
        lines.append(f"- {name}：{config['label']}；默认模型 {setting(config, 'model')}；{config['api_key_env']} {state}；"
                     f"申请 key：{config['key_page']}")
    lines.append("key 只放在环境变量里，不要贴进对话或写进项目文件；设好后重开终端再运行。")
    return "\n".join(lines)


def dry_run(name: str, config: dict, jobs: list[dict], mono: bool) -> str:
    lines = [f"将用 {config['label']}（{setting(config, 'model')}）出 {len(jobs)} 张，{config.get('billing', 'API 按张计费')}；"
             "这次只列出来，不出图："]
    for job in jobs:
        aspect = job.get("aspect", DEFAULT_ASPECT)
        lines.append(f"- {job['id']}（{aspect}）：{final_prompt(job, mono)}")
    return "\n".join(lines)


def run(project: Path, name: str, only: list[str], timeout: int, extra_note: str = "") -> tuple[int, str]:
    providers = load_providers()
    if name not in providers:
        raise ValueError(f"--provider 只能是 {'、'.join(providers)}")
    config = providers[name]
    log = generation_log(project)
    mono = single_black_project(project)
    jobs = pick_jobs(project, only, log, extra_note)
    if not jobs:
        return 0, "没有要出的场景图：都已出过或已登记；重出某一张用 --only <图号>"
    if is_cli(config) and not cli_path(config):
        return 2, f"本机没有找到 {setting(config, 'command')} 命令，一张也没出。\n" + list_providers(providers)
    key = "" if is_cli(config) else os.environ.get(config["api_key_env"], "")
    if not is_cli(config) and not key:
        return 2, (f"没有设置环境变量 {config['api_key_env']}，一张也没发。\n" + list_providers(providers))
    results = []
    for job in jobs:
        entry = generate_one(project, name, config, job, mono, key, timeout)
        if extra_note.strip():
            entry["extra_attempts_note"] = extra_note.strip()
        results.append(entry)
        # 每张出完就记：按张计费，中途断了也要知道哪几张已经出过
        log["entries"].append(entry)
        write_json(project / LOG_PATH, log)
    failed = [entry for entry in results if entry["status"] == "failed"]
    lines = [f"出了 {len(results) - len(failed)} 张，失败 {len(failed)} 张；记录在 {LOG_PATH.as_posix()}"]
    lines += [f"- {entry['id']}：{entry['file']}" for entry in results if entry["status"] == "ok"]
    lines += [f"- {entry['id']} 失败：{entry['error']}" for entry in failed]
    lines.append("下一步：prepare_images.py 处理成候选图，打开每张看过，合格的再 --approve。")
    return (1 if failed else 0), "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="用用户选定的出图方式（本机 Codex 或图片 API）出场景效果图，先 --dry-run 看清楚。")
    parser.add_argument("project", type=Path, nargs="?", help="项目目录")
    parser.add_argument("--provider", help="用户选定的出图方式：codex、gemini、openai、seedream；没有默认值")
    parser.add_argument("--only", action="append", default=[], metavar="图号", help="只出（或重出）这几张，可重复")
    parser.add_argument("--dry-run", action="store_true", help="只列出要发的请求，不需要 key，不联网")
    parser.add_argument("--list-providers", action="store_true", help="列出各出图方式、默认模型、key 是否已设置、Codex 是否已装")
    parser.add_argument("--timeout", type=int, default=180, help="每次请求最多等几秒（本机 Codex 至少等 600 秒）")
    parser.add_argument("--extra-attempts-note", default="", help="同一张超过次数上限时，用户同意再出的记录")
    args = parser.parse_args()
    try:
        if args.list_providers:
            print(list_providers(load_providers()))
            return 0
        if args.project is None or not args.provider:
            parser.error("要给项目目录和 --provider（用户选定的那一家）")
        project = args.project.expanduser().resolve()
        if args.dry_run:
            providers = load_providers()
            if args.provider not in providers:
                raise ValueError(f"--provider 只能是 {'、'.join(providers)}")
            log = generation_log(project)
            jobs = pick_jobs(project, args.only, log, args.extra_attempts_note)
            print(dry_run(args.provider, providers[args.provider], jobs, single_black_project(project)))
            return 0
        code, message = run(project, args.provider, args.only, args.timeout, args.extra_attempts_note)
    except (OSError, ValueError) as exc:
        print(f"出图失败：{exc}", file=sys.stderr)
        return 2
    print(message)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
