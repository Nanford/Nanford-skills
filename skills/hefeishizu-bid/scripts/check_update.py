"""检查 GitHub 正式版，按用户的明确指令更新当前安装。

INPUT: 当前 SKILL.md、Nanford/Nanford-skills 的 main 分支下 skills/hefeishizu-bid/SKILL.md
       和仓库 ZIP。--source 只接收本地发布目录或 ZIP，供离线验证。
OUTPUT: 默认只读，0 无需更新、10 有新版、2 未能检查。--update 在校验后整目录换版，
        保留平台记录和 skills 目录外的完整旧版，失败返回非零。
POS: SKILL.md《安装与更新》和 references/installation.md 的 ZIP、手动安装入口。
"""
from __future__ import annotations

import argparse
import io
import re
import shutil
import stat
import sys
import tempfile
import time
import urllib.request
import zipfile
import zlib
from datetime import datetime
from http.client import HTTPException
from pathlib import Path

SKILL_NAME = "hefeishizu-bid"
REMOTE_SKILL_MD = "https://raw.githubusercontent.com/Nanford/Nanford-skills/main/skills/hefeishizu-bid/SKILL.md"
REMOTE_ARCHIVE = "https://codeload.github.com/Nanford/Nanford-skills/zip/refs/heads/main"
REPO_PREFIX = f"Nanford-skills-main/skills/{SKILL_NAME}/"
USER_AGENT = "hefeishizu-bid-update-check"
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_SKILL = 32 * 1024 * 1024
MAX_MD = 128 * 1024
VERSION_RE = re.compile(r"""version:[ \t]*(["']?)([0-9]+\.[0-9]+(?:\.[0-9]+)?(?:-dev|-beta\.[0-9]+)?)\1""")
LATEST, NEWER, NOT_CHECKED = 0, 10, 2
REQUIRED = ("LICENSE", "CHANGELOG.md", "requirements.txt", "scripts/check_update.py", "scripts/check_env.py",
            "scripts/project_status.py", "references/installation.md", "templates/submission-checklist.json")


class UpdateError(Exception):
    """检查或更新未完成，给调用者一条可读的原因。"""


def metadata_lines(skill_md: str) -> list[str]:
    # 只读本项目的 YAML 头部。正文里示例的 version: 或同名文件不能当成发布信息。
    lines = skill_md.lstrip("\ufeff").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise UpdateError("SKILL.md 缺少完整头部")
    header = lines[1:lines.index("---", 1)]
    if [line for line in header if line.startswith("name:")] != [f"name: {SKILL_NAME}"]:
        raise UpdateError("SKILL.md 的技能名称不匹配")
    if header.count("metadata:") != 1:
        raise UpdateError("SKILL.md 缺少唯一的 metadata")
    metadata = []
    for line in header[header.index("metadata:") + 1:]:
        if line and not line[0].isspace():
            break
        metadata.append(line)
    # gh 和 ZIP 导出的缩进可能不同，只读 metadata 的直接子项。
    entries = [s for s in metadata if s.strip() and not s.lstrip().startswith("#")]
    width = min((len(s) - len(s.lstrip()) for s in entries), default=0)
    return [s.strip() for s in entries if len(s) - len(s.lstrip()) == width]


def read_version(skill_md: str) -> str:
    versions = [s for s in metadata_lines(skill_md) if s.startswith("version:")]
    match = VERSION_RE.fullmatch(versions[0]) if len(versions) == 1 else None
    if not match:
        raise UpdateError("SKILL.md 头部没有唯一的 metadata.version")
    return match.group(2)


def release_tuple(version: str) -> tuple[int, int, int] | None:
    """按数字比较，1.10 高于 1.9，1.1 和 1.1.0 同版。"""
    if "-" in version:
        return None
    major, minor, *patch = map(int, version.split("."))
    return major, minor, patch[0] if patch else 0


def fetch_bytes(url: str) -> bytes:
    # 日常检查只取入口文件，下载完整仓库仅在确认更新后发生。
    checking = url == REMOTE_SKILL_MD
    limit = MAX_MD if checking else MAX_ARCHIVE
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=6 if checking else 30) as response:
            if response.geturl() != url:
                raise UpdateError("GitHub 下载地址发生跳转，请先核实发布来源")
            data = response.read(limit + 1)
    except (OSError, HTTPException) as exc:
        raise UpdateError(f"无法从 {url.split('/')[2]} 下载：{exc}") from exc
    if len(data) > limit:
        raise UpdateError("下载内容超过大小限制")
    return data


def zip_prefix(archive: zipfile.ZipFile) -> str:
    """只认合集的固定位置或独立分享包，不搜索其他技能里的同名文件。"""
    prefixes = [p for p in (REPO_PREFIX, f"{SKILL_NAME}/") if p + "SKILL.md" in archive.namelist()]
    if len(prefixes) != 1:
        raise UpdateError("ZIP 中没有唯一的发布目录")
    return prefixes[0]


def remote_skill_md(source: Path | None) -> str:
    if source is None:
        return fetch_bytes(REMOTE_SKILL_MD).decode("utf-8")
    if source.is_dir():
        return (source / "SKILL.md").read_text(encoding="utf-8")
    with zipfile.ZipFile(source) as archive:
        info = archive.getinfo(zip_prefix(archive) + "SKILL.md")
        if info.file_size > MAX_MD:
            raise UpdateError("入口文件过大")
        return archive.read(info).decode("utf-8")


def check(skill_dir: Path, source: Path | None = None) -> tuple[int, str, str, str | None]:
    """返回（退出码、一句结论、本地版本、线上版本）。"""
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    local = read_version(text)
    local_key = release_tuple(local)
    if local_key is None:
        return NOT_CHECKED, f"开发版或测试版 {local} 不检查正式版更新", local, None
    if any(s.startswith("github-repo:") for s in metadata_lines(text)):
        return NOT_CHECKED, "此副本由 GitHub CLI 管理，请使用 gh skill update", local, None
    remote = read_version(remote_skill_md(source))
    remote_key = release_tuple(remote)
    if remote_key is None:
        return NOT_CHECKED, f"线上 {remote} 不是正式版，继续使用 {local}", local, remote
    if remote_key > local_key:
        return NEWER, f"{SKILL_NAME} 有新版，已装 {local}，线上 {remote}", local, remote
    if remote_key < local_key:
        return LATEST, f"本地 {local} 高于线上 {remote}，保持当前版本", local, remote
    return LATEST, f"{SKILL_NAME} 已是最新，版本 {local}", local, remote


def extract_release(source: Path | None, workdir: Path) -> Path:
    """先在安装目录以外完整解包。ZIP 中的反斜线、盘符和大小写重名在 Windows 也须拦截。"""
    target = workdir / SKILL_NAME
    if source is not None and source.is_dir():
        return shutil.copytree(source, target, symlinks=True)
    data = io.BytesIO(fetch_bytes(REMOTE_ARCHIVE)) if source is None else source
    with zipfile.ZipFile(data) as archive:
        prefix = zip_prefix(archive)
        if source is None and prefix != REPO_PREFIX:
            raise UpdateError("下载的仓库归档缺少指定发布目录")
        total = 0
        seen = set()
        for info in archive.infolist():
            name = info.filename
            if not name.startswith(prefix) or info.is_dir():
                continue
            relative = name[len(prefix):]
            parts = relative.split("/")
            if ("\\" in relative or ":" in relative or stat.S_ISLNK(info.external_attr >> 16)
                    or any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in parts)
                    or relative.casefold() in seen):
                raise UpdateError(f"ZIP 中有不安全或重复的路径：{name}")
            seen.add(relative.casefold())
            total += info.file_size
            if total > MAX_SKILL:
                raise UpdateError("解压后的技能超过大小限制")
            destination = target.joinpath(*parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(archive.read(info))
    return target


def validate_release(release: Path, expected: str) -> None:
    if any(p.name.startswith(("_", ".")) for p in release.iterdir()):
        raise UpdateError("发布包不能携带平台安装记录")
    if any(p.is_symlink() for p in release.rglob("*")):
        raise UpdateError("新版含符号链接")
    version = read_version((release / "SKILL.md").read_text(encoding="utf-8"))
    if version != expected:
        raise UpdateError("下载包版本与检查结果不一致，请稍后重新检查")
    for filename in REQUIRED:
        path = release / filename
        if not path.is_file() or not path.stat().st_size:
            raise UpdateError(f"发布包缺少必要文件：{filename}")
    log = (release / "CHANGELOG.md").read_text(encoding="utf-8")
    if not re.search(rf"^## v{re.escape(expected)}(?![0-9A-Za-z.-])", log, re.M):
        raise UpdateError("更新日志没有对应版本")


def rename_directory(source: Path, destination: Path) -> None:
    """Windows 文件扫描可能短暂占用刚解压的目录。仅重试访问冲突，绝不覆盖已有目录。"""
    delays = (0.1, 0.2, 0.4, 0.8)
    for attempt in range(len(delays) + 1):
        if destination.exists():
            raise UpdateError(f"目标目录已存在：{destination}")
        try:
            source.rename(destination)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == len(delays):
                raise
            time.sleep(delays[attempt])


def replace_files(skill_dir: Path, release: Path, root: Path, local: str) -> Path:
    """同卷改名换版。完整备份独立于临时目录，即使回退也失败，旧版仍可手工恢复。"""
    if read_version((skill_dir / "SKILL.md").read_text(encoding="utf-8")) != local:
        raise UpdateError("本地版本已变化，请重新检查")
    for path in skill_dir.iterdir():
        # WorkBuddy 的 _user_meta.json 等安装记录属于平台，不由发布包改写。
        if path.name.startswith(("_", ".")) and path.is_file() and not path.is_symlink():
            shutil.copy2(path, release / path.name)
    saved = root / f"{SKILL_NAME}-备份-{datetime.now():%Y%m%d-%H%M%S-%f}-v{local}"
    rename_directory(skill_dir, saved)
    try:
        # 另一个会话可能已在此次下载期间完成换版，不能用旧确认覆盖它。
        if read_version((saved / "SKILL.md").read_text(encoding="utf-8")) != local:
            raise UpdateError("本地版本已变化，请重新检查")
        rename_directory(release, skill_dir)
    except BaseException:
        try:
            rename_directory(saved, skill_dir)
        except (OSError, UpdateError) as exc:
            raise UpdateError(f"自动恢复失败，旧版完整保留在 {saved}，请将它移回 {skill_dir}") from exc
        raise
    return saved


def update(skill_dir: Path, source: Path | None, backup_root: Path, expected: str | None = None) -> str:
    """确认后复查版本。下载或校验失败时不动原目录，过时的确认不能用于更新到另一版。"""
    status, message, local, remote = check(skill_dir, source)
    if status == NOT_CHECKED:
        raise UpdateError(message)
    if status != NEWER or remote is None:
        return message
    if expected is not None and expected != remote:
        raise UpdateError(f"线上版本已变为 {remote}，请重新确认")
    root = backup_root.resolve()
    if root == skill_dir.parent or skill_dir.parent in root.parents:
        raise UpdateError("备份目录不能放在 skills 目录里")
    if (skill_dir.parent.name.lower() != "skills" or skill_dir.is_symlink()
            or skill_dir.resolve() != skill_dir.absolute()
            or any((p / ".git").exists() for p in (skill_dir, skill_dir.parent.parent))
            or (skill_dir / "shizu-projects").exists()):
        raise UpdateError("只允许更新独立安装的技能目录，请核对位置")
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=f"{SKILL_NAME}-update-") as temp:
        release = extract_release(source, Path(temp))
        validate_release(release, remote)
        saved = replace_files(skill_dir, release, root, local)
    return f"{SKILL_NAME} 已从 {local} 更新到 {remote}。旧版保存在 {saved}。请新开对话载入新版"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="在线检查（默认只读）或更新 hefeishizu-bid")
    parser.add_argument("--update", action="store_true", help="用户同意后备份并更新")
    parser.add_argument("--expected-version", help="用户确认的目标版本，有变化时停止")
    parser.add_argument("--skill-dir", type=Path, default=Path(__file__).absolute().parent.parent,
                        help="当前技能目录，默认使用脚本所在的副本")
    parser.add_argument("--source", type=Path, help="本地正式版目录或 ZIP，仅供离线验证")
    parser.add_argument("--backup-dir", type=Path, help="同一磁盘上的备份位置，默认放在 skills 的上一层")
    args = parser.parse_args(argv)
    skill_dir = args.skill_dir.absolute()
    try:
        if args.update:
            root = args.backup_dir or skill_dir.parent.parent
            print(update(skill_dir, args.source, root, args.expected_version))
            return 0
        status, message, _, _ = check(skill_dir, args.source)
    except (UpdateError, OSError, zipfile.BadZipFile, zlib.error, ValueError, RuntimeError, EOFError) as exc:
        print(f"更新未完成：{exc}" if args.update else f"未能检查更新，继续使用当前版本：{exc}")
        return 1 if args.update else NOT_CHECKED
    print(message)
    return status


if __name__ == "__main__":
    sys.exit(main())
