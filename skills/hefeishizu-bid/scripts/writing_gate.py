"""Stage-5 writing gate of hefeishizu-bid: one review item at a time, each confirmed by the user.

INPUT: <project>/project-state.json; analysis/response-matrix.json (the confirmed outline), rule-card.json,
       fact-card.json, resource-card.json; the drafts output/实施方案/NN-<评审内容原文>.md.
OUTPUT: per-item checks: structure (prerequisites, order, file, level-1 heading, level-2 headings equal to the
        outline and every section confirmed, the tender 附表 the row lists written under their own titles,
        figures and tables numbered per chapter from 图 N-1 / 表 N-1 in order, 长篇第 3 步; numbered 三级、四级标题
        N.K.j / （n） in order) plus
        the step-4 content gates and reviewed required figures with their placement (in a 暗标 project also no
        colour picture, v1.1), with a length hint;
        per-section checks and confirmations for items with two or more 二级小节 (check_section /
        confirm_section, 长篇第 2 步); confirmation records writing.items.<no> in
        project-state.json; the stage-5 start and completion conditions; a progress summary.
POS: state layer of stage 5 (design v1 §9, 第 3c 步; content gates 第 4a 步). Each confirmation locks the
     draft's sha256 plus its own matrix row and the rule rows, facts and resources that row depends on (决策
     3c-2A, D9), so editing another row leaves it valid. check_item runs check_qingtian_gates on the draft: a B
     hit not dismissed with the user's reason blocks confirmation, W hits are shown as hints until stage 7
     (决策 4a-1A、4a-2A). Enforces 禁止跳章 (R12) and 资料空壳禁写 (R8): a resource card
     confirmed with gaps blocks the whole of stage 5, not item by item. A later draft never confirmed blocks
     the current item, unless the current item was confirmed once and has gone stale (re-confirming it is a
     review, not writing ahead). Long form (决策 3A): an item with
     two or more sections is written and confirmed section by section, in order, with the local gates of
     check_qingtian_gates.section_gate_result; the item check then runs every gate on the whole draft. Section
     locks live in section_gate.py.

project-state.json keys owned here:
  writing.items.<no>   {file (relative to output/), sha256, row: digest, confirmed_at}
  writing.sections     written through section_gate.section_record (keys in section_gate.py)
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from build_response_docx import GALLERY_START_PATTERN, HEADING_PATTERN, IMAGE_PATTERN, strip_markdown_marks
from check_qingtian_gates import item_gate_result, section_gate_result
from consistency_gates import heading_issues
from format_state import save_state
from project_cards import MATRIX_FILE, card_status, file_sha256, load_project, now_text, sha256_bytes
from response_matrix import (
    item_path,
    item_sections,
    matrix_items,
    page_capacity,
    stage4_issues,
    writing_inputs,
)
from row_locks import MATRIX_CARD, cited_contents, row_deps
from rule_card_rows import row_content
from section_gate import (
    appendix_issues,
    caption_number_issues,
    earlier_section_issues,
    has_body,
    heading_line,
    heading_prefix_issues,
    item_section_issues,
    section_key,
    section_progress,
    section_record,
    section_text,
    sections_written_ahead,
    subheading_number_issues,
)
from visual_assets import colour_picture_issues, load_visual_assets, single_black_manifest


def row_digest(inputs: dict, no: int) -> str:
    """这一项依赖的全部内容：矩阵这一行，加上它依赖的规则行、事实和资源此刻的内容（决策 3c-2A、D9）。
    矩阵行没写 cites 时依赖全部规则行（决策 D9-1A）。只比内容，上游改出处不连累已确认的稿子。"""
    item = matrix_items(inputs).get(no)
    if item is None:
        raise ValueError(f"响应矩阵里没有第 {no} 项")
    cited = {name: cited_contents(name, inputs[name], keys) for name, keys in row_deps(MATRIX_CARD, item).items()}
    return sha256_bytes(json.dumps([row_content(item), cited], ensure_ascii=False, sort_keys=True).encode("utf-8"))


def item_records(state: dict) -> dict:
    return (state.get("writing") or {}).get("items") or {}


def item_status(project_dir: Path, state: dict, no: int, inputs: dict) -> dict:
    """confirmed / stale / unconfirmed，附原因。"""
    record = item_records(state).get(str(no))
    if not record:
        return {"status": "unconfirmed", "reason": "未确认"}
    path = project_dir / "output" / record["file"]
    if not path.is_file():
        return {"status": "stale", "reason": f"确认过的中间稿不存在: {record['file']}"}
    if file_sha256(path) != record["sha256"]:
        return {"status": "stale", "reason": "确认后中间稿被修改，须重新自查并请用户确认"}
    try:
        current = row_digest(inputs, no)
    except ValueError as exc:
        return {"status": "stale", "reason": str(exc)}
    if current != record["row"]:
        return {"status": "stale", "reason": "确认后矩阵这一行或它引用的规则、事实、资源有变化，须按新大纲核对"}
    return {"status": "confirmed", "reason": f"已确认（{record['confirmed_at']}）"}


def outline_only_issues(state: dict) -> list[str]:
    record = (state.get("cards") or {}).get("resource_card") or {}
    if record.get("outline_only"):
        return ["资源卡有缺口：只许出大纲和缺口清单，补齐公司资料、重新确认资源卡和大纲后才能逐项撰写（R8）"]
    return []


def writing_issues(project_dir: Path, state: dict) -> list[str]:
    """逐项撰写的前提：阶段 4 已完成、大纲仍有效、资源卡没有缺口（R8）。也是阶段 5 的开始条件。"""
    issues = [] if state["stages"].get("4") == "done" else \
        ["阶段 4 响应矩阵未完成：大纲经用户确认、完成阶段 4 后才能逐项撰写（R12）"]
    issues += outline_only_issues(state)
    status = card_status(project_dir, state, "response_matrix")
    if status["status"] != "confirmed":
        issues.append(f"响应矩阵{status['reason']}：重新校验大纲并请用户确认")
    return issues


def earlier_issues(project_dir: Path, state: dict, inputs: dict, no: int) -> list[str]:
    pending = [str(earlier) for earlier in sorted(matrix_items(inputs)) if earlier < no
               and item_status(project_dir, state, earlier, inputs)["status"] != "confirmed"]
    return [f"第 {'、'.join(pending)} 项未确认或已失效：按顺序一项一确认，不跳项（R12）"] if pending else []


def written_ahead(project_dir: Path, state: dict, items: dict[int, dict], no: int) -> list[str]:
    """一次只写一项（R12）：后面的项有中间稿却从没确认过，就是提前写了。确认过、后来失效的不算，
    否则回头改前面的项时会被后面的项卡住。本项确认过、后来失效的，重新确认时也不查：写后面的项时
    改了事实卡、矩阵让本项失效是常事（长篇第 5 步本机回归，用户定）。"""
    records = item_records(state)
    if str(no) in records:
        return []
    return [f"第 {later} 项的中间稿已经写了，但第 {no} 项还没确认：一次只写一项，先确认本项（R12）"
            for later, item in sorted(items.items()) if later > no and str(later) not in records
            and item_path(project_dir, later, str(item.get("title") or "")).is_file()]


def gate_issue(entry: dict) -> str:
    return f"{entry['gate']} [{entry['id']}] {entry['message']}"


def no_space(text: str) -> str:
    return re.sub(r"\s", "", text)


def item_visual_issues(project_dir: Path, no: int, draft: Path, text: str) -> list[str]:
    manifest = project_dir / "analysis" / "visual-assets.json"
    if not manifest.is_file():
        return []
    try:
        assets = load_visual_assets(manifest, item_no=no)
    except (OSError, ValueError, TypeError) as exc:
        return [f"本项必需配图尚未通过核对：{exc}"]
    if not assets:
        return []
    placements = {path: [] for path in assets}
    heading, gallery = "", None
    for line in map(str.strip, text.splitlines()):
        title = HEADING_PATTERN.fullmatch(line)
        if title:
            heading = strip_markdown_marks(title[2])
        opened = GALLERY_START_PATTERN.fullmatch(line)
        if opened or line == "<!-- gallery-end -->":
            gallery = (opened[1] or "") if opened else None
        image = IMAGE_PATTERN.fullmatch(line)
        if image:
            path = (draft.parent / image[2].strip()).resolve()
            if path in placements:
                placements[path].append((heading, image[1], gallery))
    # 图题比对不管空格：中英文之间的空格自查前会被 clean_cjk_spacing 删掉，登记的“（AI 生成）”在稿里成了
    # “（AI生成）”，原来逐字比对就挡住了确认（v1.1 第 6 步回归）；表题本来就不管空格
    issues = [f"必需配图“{asset['caption']}”须在小节“{asset['required_section']}”以登记图题插入一次"
              for path, asset in assets.items()
              if [(section, no_space(caption)) for section, caption, _ in placements[path]]
              != [(asset["required_section"], no_space(asset["caption"]))]]
    # 登记了组图题的图（2026-12-16 用户定 B）要放在带同一组图题的组图里，组图题在 gallery-start 标记上
    issues += [f"图“{asset['caption']}”登记的组图题是“{asset['group']}”：放进 <!-- gallery-start: {asset['group']} -->"
               for path, asset in assets.items() if asset.get("group")
               and any(no_space(gallery or "") != no_space(asset["group"]) for _, _, gallery in placements[path])]
    # 单黑色（不设时随暗标）：本项的图在逐项确认时就查彩色，不等阶段 6（v1.1）
    return issues + (colour_picture_issues(assets) if single_black_manifest(manifest) else [])


def check_item(project_dir: Path, no: int) -> dict:
    """逐项自查：撰写前提、顺序、文件、一级标题，再跑内容门禁（第 4a 步），附篇幅提示。不改状态。
    B 级命中未经用户说明理由放行的，并入 issues，挡住确认；W 级和人工核对项放在 gates 里另列。"""
    project_dir, state = load_project(project_dir)
    inputs = writing_inputs(project_dir)
    items = matrix_items(inputs)
    if no not in items:
        raise ValueError(f"响应矩阵里没有第 {no} 项（共 {len(items)} 项）")
    item = items[no]
    path = item_path(project_dir, no, str(item.get("title") or ""))
    issues = writing_issues(project_dir, state) + earlier_issues(project_dir, state, inputs, no)
    issues += written_ahead(project_dir, state, items, no)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if text.strip():
        issues += heading_issues(text, no, str(item.get("title") or ""))
        issues += item_section_issues(project_dir, state, inputs, no, text) + appendix_issues(text, item)
        issues += caption_number_issues(text, no) + subheading_number_issues(text, no)
        issues += item_visual_issues(project_dir, no, path, text)
    else:
        issues.append(f"中间稿不存在或为空：output/{path.relative_to(project_dir / 'output').as_posix()}")
    gates = item_gate_result(project_dir, inputs, no)
    issues += [gate_issue(entry) for entry in gates["blocking"]]
    return {"issues": issues, "file": str(path), "chars": len(re.sub(r"\s", "", text)),
            "budget_chars": budget_chars(state, item.get("pages")), "gates": gates}


def confirm_item(project_dir: Path, no: int) -> dict:
    """用户明确同意这一项后才调用；锁定中间稿和它在矩阵里的那一行（决策 3c-2A）。"""
    result = check_item(project_dir, no)
    if result["issues"]:
        raise ValueError(f"第 {no} 项还有 {len(result['issues'])} 个问题，不能确认：{result['issues'][0]}")
    project_dir, state = load_project(project_dir)
    path = Path(result["file"])
    record = {"file": path.relative_to(project_dir / "output").as_posix(), "sha256": file_sha256(path),
              "row": row_digest(writing_inputs(project_dir), no), "confirmed_at": now_text()}
    state.setdefault("writing", {}).setdefault("items", {})[str(no)] = record
    if state["stages"].get("5") == "pending":
        state["stages"]["5"] = "in-progress"
    save_state(project_dir, state)
    return {"project": str(project_dir), "item": no, "file": record["file"]}


def budget_chars(state: dict, pages: object) -> int | None:
    capacity = page_capacity(state.get("document_format"))
    return int(pages * capacity) if capacity and isinstance(pages, (int, float)) else None


def section_item(inputs: dict, no: int, sec_no: int) -> dict:
    """按小节确认只用于排了两节以上的项；只排一节的整项自查确认。"""
    items = matrix_items(inputs)
    if no not in items:
        raise ValueError(f"响应矩阵里没有第 {no} 项（共 {len(items)} 项）")
    sections = item_sections(items[no])
    if len(sections) < 2:
        raise ValueError(f"第 {no} 项只排了 {len(sections)} 节：整项写完直接 --check-item {no}")
    if not 1 <= sec_no <= len(sections):
        raise ValueError(f"第 {no} 项没有第 {sec_no} 节（共 {len(sections)} 节）")
    return items[no]


def check_section(project_dir: Path, no: int, sec_no: int) -> dict:
    """逐节自查（决策 3A）：撰写前提、项和节的顺序、一级标题、已写的二级标题照大纲，再跑本节的局部门禁。
    不能放行的 B 并入 issues；能说明理由放行的 B 列为项末复核（deferred），不挡本节确认。不改状态。"""
    project_dir, state = load_project(project_dir)
    inputs = writing_inputs(project_dir)
    item = section_item(inputs, no, sec_no)
    path = item_path(project_dir, no, str(item.get("title") or ""))
    budget = budget_chars(state, item_sections(item)[sec_no - 1].get("pages"))
    issues = writing_issues(project_dir, state) + earlier_issues(project_dir, state, inputs, no)
    issues += written_ahead(project_dir, state, matrix_items(inputs), no)
    issues += earlier_section_issues(project_dir, state, inputs, no, sec_no)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if not text.strip():
        issues.append(f"中间稿不存在或为空：output/{path.relative_to(project_dir / 'output').as_posix()}")
        return {"issues": issues, "file": str(path), "chars": 0, "budget_chars": budget, "gates": None}
    issues += heading_issues(text, no, str(item.get("title") or "")) + heading_prefix_issues(text, item, sec_no)
    issues += sections_written_ahead(state, no, sec_no, text)
    body = section_text(text, sec_no) or ""
    if body and not has_body(text, sec_no):
        issues.append(f"第 {sec_no} 节只有二级标题，还没写正文")
    issues += (appendix_issues(text, item, sec_no) + caption_number_issues(text, no, sec_no)
               + subheading_number_issues(text, no, sec_no)) if body else []
    gates = section_gate_result(project_dir, inputs, no, f"{heading_line(text)}\n\n{body}") if body else None
    issues += [gate_issue(entry) for entry in gates["blocking"]] if gates else []
    return {"issues": issues, "file": str(path), "chars": len(re.sub(r"\s", "", body)), "budget_chars": budget,
            "gates": gates}


def confirm_section(project_dir: Path, no: int, sec_no: int) -> dict:
    """用户明确同意这一节后才调用；锁定本节切片和它依赖的矩阵内容（section_gate.py）。"""
    result = check_section(project_dir, no, sec_no)
    if result["issues"]:
        raise ValueError(f"第 {no} 项第 {sec_no} 节还有 {len(result['issues'])} 个问题，不能确认：{result['issues'][0]}")
    project_dir, state = load_project(project_dir)
    text = Path(result["file"]).read_text(encoding="utf-8")
    record = section_record(project_dir, writing_inputs(project_dir), no, sec_no, text, now_text())
    state.setdefault("writing", {}).setdefault("sections", {})[section_key(no, sec_no)] = record
    if state["stages"].get("5") == "pending":
        state["stages"]["5"] = "in-progress"
    save_state(project_dir, state)
    return {"project": str(project_dir), "item": no, "section": sec_no, "heading": record["heading"]}


def stage5_start_issues(project_dir: Path, state: dict) -> list[str]:
    return writing_issues(project_dir, state)


def stage5_issues(project_dir: Path, state: dict) -> list[str]:
    """阶段 5 完成条件：资源卡没有缺口；阶段 3、4 的卡片和大纲仍成立；每一项都已确认且未失效。"""
    issues = outline_only_issues(state) + stage4_issues(project_dir, state)
    if issues:
        return issues
    inputs = writing_inputs(project_dir)
    for no in sorted(matrix_items(inputs)):
        status = item_status(project_dir, state, no, inputs)
        if status["status"] != "confirmed":
            issues.append(f"第 {no} 项{status['reason']}：--check-item {no} 自查，用户同意后 --confirm-item {no}")
    return issues


def writing_summary(project_dir: Path, state: dict) -> str:
    if not (project_dir / MATRIX_FILE).is_file():
        return "—"
    try:
        inputs = writing_inputs(project_dir)
    except ValueError as exc:
        return str(exc)
    items = matrix_items(inputs)
    pending = [no for no in sorted(items) if item_status(project_dir, state, no, inputs)["status"] != "confirmed"]
    progress = section_progress(project_dir, state, inputs, pending[0]) if pending else ""
    return f"已确认 {len(items) - len(pending)}/{len(items)} 项" + (f"；{progress}" if progress else "")
