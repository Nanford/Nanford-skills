"""Step-4 draft gates of hefeishizu-bid: run the content gates on one item or on every item, apply the reasons
the user gave for dismissing a hit, and report.

INPUT: <project>/project-state.json; analysis/response-matrix.json, rule-card.json, fact-card.json,
       resource-card.json, schedule-plan.json and identity-terms.json; output/实施方案/NN-<评审内容原文>.md;
       review/gate-notes.json; the category knowledge cards the rule card selects (category_cards, for W9);
       the fact card's site limits (site_limits, for W10).
OUTPUT: item_gate_result() for writing_gate.check_item (--check-item / --confirm-item); section_gate_result()
        for writing_gate.check_section (长篇按小节确认, local gates only); full_run() for a
        whole-draft pass (check_qingtian_final runs it at stage 7); dismiss() records a user-stated reason in
        review/gate-notes.json; read_notes_file() / write_notes_file() / split_hits(), shared with the stage-7
        notes on the finished DOCX; a CLI that prints the hits (exit 1 while blocking hits remain).
POS: orchestrator of the step-4 Markdown gates (design v1 §9 第 4a 步) over text_gates, consistency_gates,
     check_content_quality, check_reference_similarity (W4 local sample <=15% check) and category_cards
     (W9, 第 5 步); W10 (第 6b 步)、W11、W12 及 W13（专有原词匹配与错词检查） sit in text_gates; W14 (不利天气与
     环境因素测算, its body-text measures compared across all drafts) comes with the schedule-plan check in
     consistency_gates; B14 (图纸和招标资料里的专业没写到, the W15 hint until 2026-12-07) and B15 (补疑和合同条款的
     原词没写到) come from coverage_gates on the whole run; W16 (劳动力计划表结构) comes from consistency_gates on every
     item and W17 (措施没写责任岗位或验收标准) on the 质量、安全、工期、文明施工 items; W18 (读起来像代码表: table
     share, long sentences, 第N日 codes, no reasons) comes from readability_gates on every item. Long form (上限超过
     100 页, 长篇第 4 步) adds whole-draft W4 and W3 shares (跨章近似长段、空话段) to the whole run. Levels follow
     gate-catalog.md: B blocks, W only
     hints until stage 7 (决策 4a-2A); B5 blocks on T-暗标 and hints elsewhere (D3), and identity-terms.json is
     required only on T-暗标 (optional on non-blind tracks, though scanned if present and still validated if malformed).
     A blocking hit is fixed
     in the draft, except B4, B5, B7, B13, B14 and B15, whose catalog entry says 人工复核: the user may judge such a
     hit a false positive and give a reason (决策 4a-1A; B13 blocks on every track, an amount unrelated to
     the bid price takes a reason; B14 takes the reason a system is out of this contract's scope, B15 the reason
     the 施组 does not need a confirmed addenda or contract fact).
     W hits take a 不改理由 the same way. Each note is locked to the draft's sha256, so an edited draft is
     judged again. Whole-draft hits are item 0: B14, B15 and the W hints there take a note locked to every draft at
     once (drafts_sha), while B1, B4 and B9 found on the whole run are only ever fixed. Notes keep no matched
     text, so names that B5 finds never land in a file.

review/gate-notes.json:
  {"schema": "hfsz-gate-notes/1",
   "notes": [{id, gate, item, kind: 误报|不改理由, reason, draft_sha256, recorded_at}]}
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from category_cards import project_cards, w9_hits
from check_content_quality import w6_hits
from check_reference_similarity import project_sample_w4_hits
from consistency_gates import (
    b1_hits,
    b4_hits,
    b4_schedule_plan_hits,
    b9_hits,
    b9_landing_hits,
    b9_manual,
    b10_hits,
    b11_hits,
    w1_hits,
    w3_whole_hits,
    w14_hits,
    w16_hits,
    w17_hits,
)
from coverage_gates import b14_hits, b15_hits
from docx_font_profiles import format_field_value
from format_state import load_state
from project_cards import file_sha256, load_project, now_text
from readability_gates import w18_hits
from response_matrix import (LONGFORM_MIN_LIMIT, item_heading, item_path, matrix_context, matrix_items, page_limit_value,
                             writing_inputs)
from text_gates import (b5_hits, b7_hits, b8_hits, b13_hits, load_identity_terms, w2_hits, w3_hits, w4_hits, w4_whole_hits,
                        w7_hits, w10_hits, w11_hits, w12_hits, w13_hits)

NOTES_FILE = "review/gate-notes.json"
NOTES_SCHEMA = "hfsz-gate-notes/1"
# 门禁目录里判定方式写了"人工复核"的阻断项：误报可以说明理由放行（决策 4a-1A）
REVIEWED_BLOCKS = ("B4", "B5", "B7", "B13", "B14", "B15")
# 整份中间稿的命中记在第 0 项。整份的阻断里只有 B14（不在本次范围）、B15（施组用不上）能说明理由；
# B1 全覆盖、B9 落点和进度计划文件的 B4 只能改。W 提示照常可以写不改理由
WHOLE = 0
WHOLE_REVIEWED_BLOCKS = ("B14", "B15")
W4_LIMIT = "W4 只在本机比对规范写法、各项之间的重复长句及已登记响应样本（连续13字重复率≤15%），查不到网络文本（R26）"


def hit_id(gate: str, no: int, match: str) -> str:
    """门禁、项号、命中文字定出编号：同一处稿件不改，编号就不变；B4 的参照值也在 match 里。"""
    return hashlib.sha256(f"{gate}|{no}|{match}".encode("utf-8")).hexdigest()[:10]


def finalize(raw: list[dict], no: int, track: str) -> list[dict]:
    """补上编号、级别和能否放行；同一处多次命中合并计数。"""
    hits: dict[str, dict] = {}
    for entry in raw:
        identifier = hit_id(entry["gate"], no, entry["match"])
        if identifier in hits:
            hits[identifier]["count"] += 1
            continue
        gate = entry["gate"]
        warn = gate.startswith("W") or (gate == "B5" and track != "T-暗标")
        dismissable = not entry.get("fixed") and (gate.startswith("W") or gate in REVIEWED_BLOCKS)
        hits[identifier] = {**entry, "id": identifier, "item": no, "level": "warn" if warn else "block",
                            "dismissable": dismissable, "count": 1}
    return list(hits.values())


def identity_terms(project_dir: Path) -> tuple[list[dict] | None, str]:
    try:
        return load_identity_terms(project_dir), ""
    except ValueError as exc:
        return None, str(exc)


def other_drafts(project_dir: Path, items: dict[int, dict], no: int) -> dict[int, str]:
    texts = {}
    for other, item in items.items():
        path = item_path(project_dir, other, str(item.get("title") or ""))
        if other != no and path.is_file():
            texts[other] = path.read_text(encoding="utf-8")
    return texts


def framed_layout(project_dir: Path) -> bool:
    """锁定格式打开了“整节带框”（R16 的例外，2026-12-16 用户定）：W6 不查正文表格化、W18 不查表格占比。"""
    try:
        record = load_state(project_dir).get("document_format")
    except ValueError:
        return False
    return bool(record) and bool(format_field_value(record, "framed_sections"))


def raw_item_hits(project_dir: Path, inputs: dict, no: int, text: str) -> tuple[list[dict], list[str]]:
    items = matrix_items(inputs)
    item, rule_card = items[no], inputs["rule_card"]
    context = matrix_context(rule_card, inputs["fact_card"], inputs["resource_card"])
    cited = [context["facts"][ref] for ref in item.get("facts") or [] if ref in context["facts"]]
    clauses = [context["mandatory"][ref] for ref in item.get("mandatory") or [] if ref in context["mandatory"]]
    others = other_drafts(project_dir, items, no)
    terms, list_error = identity_terms(project_dir)
    require_terms = track_of(inputs) == "T-暗标"
    title = str(item.get("title") or "")
    hits = b5_hits(text, terms, list_error, require_terms=require_terms) + b7_hits(text, rule_card, inputs["fact_card"], terms)
    hits += b8_hits(text, (item_heading(no, title), title))
    hits += b4_hits(text, inputs, others, project_dir=project_dir) + b9_hits(text, clauses)
    hits += b10_hits(text, inputs["resource_card"])
    hits += b11_hits(text, no, inputs["matrix"]) + b13_hits(text) + w1_hits(text, item, cited) + w2_hits(text)
    if any(word in title for word in ("工期", "进度")):
        hits += b4_schedule_plan_hits(project_dir, rule_card, inputs["fact_card"])
        hits += w14_hits(project_dir, [text, *others.values()])  # 季节措施可能写在安全、文明施工等别的项里
    hits += w3_hits(text) + w4_hits(text, others) + project_sample_w4_hits(project_dir, text)
    framed = framed_layout(project_dir)
    hits += w6_hits(text, framed=framed) + w7_hits(text, title, cited)
    # 类别知识卡的必备要点：只提示，矩阵里删掉的不再提示（决策 5-4A，第 6b 步改）
    hits += w9_hits(text, title, project_cards(rule_card)[0], list(item.get("control_points") or []))
    hits += w10_hits(text, inputs["fact_card"])  # 与确认过的现场限制矛盾：只提示（第 6b 步）
    hits += w11_hits(text)  # 引用已废止或旧版规范编号：只提示
    hits += w12_hits(text, item_no=no, title=title, inputs=inputs, others=others, project_dir=project_dir)  # 内部代号泄漏或前置悬空引用：只提示
    hits += w13_hits(text, cited, clauses)  # 专有原词改写偏差或异源/叠词笔误：只提示
    hits += w16_hits(text)  # 劳动力计划表工种不在首列、没有合计行：只提示（2026-12-07 方案甲）
    hits += w17_hits(text, title, inputs["resource_card"])  # 措施没写责任岗位或验收标准：只提示（2026-12-07 用户定 A）
    hits += w18_hits(text, title, framed=framed)  # 表格占比、长句、第N日、不写理由：只提示（2026-12-07 用户定 A）
    return hits, b9_manual(clauses) + [W4_LIMIT]


def raw_section_hits(project_dir: Path, inputs: dict, no: int, text: str) -> list[dict]:
    """长篇按小节确认时，一节文字上跑的局部门禁（决策 3A）。★落点（B9）、实施进度组织（B11）、事实引用（W1）、
    首段直答（W7）、必备要点（W9）、专有原词写没写全（W13 第一类）和进度计划（B4 计划文件、W14）要看整项，留到 --check-item。"""
    items = matrix_items(inputs)
    item, rule_card = items[no], inputs["rule_card"]
    context = matrix_context(rule_card, inputs["fact_card"], inputs["resource_card"])
    cited = [context["facts"][ref] for ref in item.get("facts") or [] if ref in context["facts"]]
    clauses = [context["mandatory"][ref] for ref in item.get("mandatory") or [] if ref in context["mandatory"]]
    others = other_drafts(project_dir, items, no)
    terms, list_error = identity_terms(project_dir)
    title = str(item.get("title") or "")
    hits = b5_hits(text, terms, list_error, require_terms=track_of(inputs) == "T-暗标")
    hits += b7_hits(text, rule_card, inputs["fact_card"], terms) + b8_hits(text, (item_heading(no, title), title))
    hits += b4_hits(text, inputs, others, project_dir=project_dir) + b10_hits(text, inputs["resource_card"])
    hits += b13_hits(text) + w2_hits(text) + w3_hits(text) + w4_hits(text, others)
    framed = framed_layout(project_dir)
    hits += project_sample_w4_hits(project_dir, text) + w6_hits(text, framed=framed) + w10_hits(text, inputs["fact_card"])
    hits += w11_hits(text) + w12_hits(text, item_no=no, title=title, inputs=inputs, others=others, project_dir=project_dir)
    hits += w13_hits(text, cited, clauses, require_terms=False) + w16_hits(text) + w17_hits(text, title, inputs["resource_card"])
    return hits + w18_hits(text, title, framed=framed)


def section_gate_result(project_dir: Path, inputs: dict, no: int, text: str) -> dict:
    """一节的门禁：不能放行的 B 挡住本节确认；能说明理由放行的 B（B4、B5、B7、B13）列为项末复核，不挡本节，
    整项自查时改掉或按用户的理由记录（说明锁在整份中间稿上，写下一节就会失效）；W 照常只提示。"""
    hits = finalize(raw_section_hits(project_dir, inputs, no, text), no, track_of(inputs))
    blocks = [entry for entry in hits if entry["level"] == "block"]
    return {"blocking": [entry for entry in blocks if not entry["dismissable"]],
            "deferred": [entry for entry in blocks if entry["dismissable"]],
            "warnings": [entry for entry in hits if entry["level"] == "warn"]}


def track_of(inputs: dict) -> str:
    return str((inputs["rule_card"].get("track") or {}).get("value") or "")


def read_notes_file(project_dir: Path, relative: str, schema: str) -> list[dict]:
    """说明文件（中间稿的 gate-notes.json、成品的 final-gate-notes.json）：没有就是空的，格式不对就报错。"""
    path = project_dir / relative
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{relative} 读不出来: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != schema or not isinstance(data.get("notes"), list):
        raise ValueError(f"{relative} 须是 schema {schema}，notes 为列表")
    return [note for note in data["notes"] if isinstance(note, dict)]


def write_notes_file(project_dir: Path, relative: str, schema: str, notes: list[dict]) -> None:
    path = project_dir / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": schema, "notes": notes}, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def split_hits(hits: list[dict], valid: dict) -> dict:
    """按此刻有效的说明（编号 → 说明）把命中分成阻断、提示、已说明；不能放行的命中写了说明也不算。"""
    noted = [{**entry, "note": valid[entry["id"]]} for entry in hits if entry["dismissable"] and entry["id"] in valid]
    rest = [entry for entry in hits if not (entry["dismissable"] and entry["id"] in valid)]
    return {"blocking": [entry for entry in rest if entry["level"] == "block"],
            "warnings": [entry for entry in rest if entry["level"] == "warn"], "noted": noted}


def load_notes(project_dir: Path) -> list[dict]:
    return read_notes_file(project_dir, NOTES_FILE, NOTES_SCHEMA)


def apply_notes(hits: list[dict], notes: list[dict], no: int, sha: str) -> dict:
    """说明只对写下它时的那版稿件有效（决策 4a-1A）。"""
    valid = {note.get("id"): note for note in notes if note.get("item") == no and note.get("draft_sha256") == sha}
    stale = sum(1 for note in notes if note.get("item") == no and note.get("draft_sha256") != sha)
    return {**split_hits(hits, valid), "stale_notes": stale}


def empty_result() -> dict:
    return {"blocking": [], "warnings": [], "noted": [], "stale_notes": 0, "manual": []}


def item_hits(project_dir: Path, inputs: dict, no: int) -> tuple[list[dict], list[str], Path]:
    item = matrix_items(inputs)[no]
    path = item_path(project_dir, no, str(item.get("title") or ""))
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if not text.strip():
        return [], [], path
    raw, manual = raw_item_hits(project_dir, inputs, no, text)
    return finalize(raw, no, track_of(inputs)), manual, path


def item_gate_result(project_dir: Path, inputs: dict, no: int) -> dict:
    """一项中间稿的内容门禁。B 级未放行的命中挡住 --confirm-item；W 级只提示，阶段 7 统一处理（决策 4a-2A）。"""
    hits, manual, path = item_hits(project_dir, inputs, no)
    if not hits and not manual:  # 中间稿缺失或为空：结构检查已经报了，这里不再跑
        return empty_result()
    return {**apply_notes(hits, load_notes(project_dir), no, file_sha256(path)), "manual": manual}


def save_notes(project_dir: Path, notes: list[dict]) -> None:
    write_notes_file(project_dir, NOTES_FILE, NOTES_SCHEMA, notes)


def dismiss(project_dir: Path, no: int, identifier: str, reason: str) -> dict:
    """记下用户对一条命中的判断和理由。只在用户明确说明理由后调用，不得替用户编理由。"""
    if not reason.strip():
        raise ValueError("理由不能为空：写用户说明的理由")
    if no == WHOLE:
        project_dir, inputs, items, texts = whole_context(project_dir)
        hits, sha, where = whole_hits(project_dir, inputs, items, texts), drafts_sha(project_dir, items), "整份中间稿"
    else:
        project_dir, _ = load_project(project_dir)
        inputs = writing_inputs(project_dir)
        if no not in matrix_items(inputs):
            raise ValueError(f"响应矩阵里没有第 {no} 项")
        hits, _, path = item_hits(project_dir, inputs, no)
        sha, where = file_sha256(path), f"第 {no} 项"
    target = next((entry for entry in hits if entry["id"] == identifier), None)
    if target is None:
        raise ValueError(f"{where}当前没有编号为 {identifier} 的命中：先运行门禁看最新结果")
    if not target["dismissable"]:
        raise ValueError(f"{target['gate']} 的这条命中不能放行，只能改稿：{target['message']}")
    note = {"id": identifier, "gate": target["gate"], "item": no,
            "kind": "误报" if target["level"] == "block" else "不改理由", "reason": reason.strip(),
            "draft_sha256": sha, "recorded_at": now_text()}
    notes = [entry for entry in load_notes(project_dir) if not (entry.get("item") == no and entry.get("id") == identifier)]
    save_notes(project_dir, notes + [note])
    return note


def draft_paths(project_dir: Path, items: dict[int, dict]) -> dict[int, Path]:
    return {no: item_path(project_dir, no, str(item.get("title") or "")) for no, item in sorted(items.items())}


def drafts_sha(project_dir: Path, items: dict[int, dict]) -> str:
    """整份中间稿的指纹：任何一项改了、多了、少了都会变，整份命中的说明随之失效、重新判定。"""
    parts = [f"{no}:{file_sha256(path) if path.is_file() else '-'}" for no, path in draft_paths(project_dir, items).items()]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def longform_whole_hits(inputs: dict, texts: dict[int, str]) -> list[dict]:
    """长篇（上限超过 100 页）整份的自我重复和空话比例（长篇第 4 步，用户定扩展 W4、W3）：只提示。"""
    limit = page_limit_value(inputs["rule_card"])
    if limit is None or limit <= LONGFORM_MIN_LIMIT:
        return []
    return w4_whole_hits(texts) + w3_whole_hits(texts, inputs["resource_card"])


def whole_hits(project_dir: Path, inputs: dict, items: dict[int, dict], texts: dict[int, str]) -> list[dict]:
    """整份中间稿的命中（第 0 项）：B1 全覆盖、B9 全部落点、进度计划文件的 B4、W14、B14、B15，长篇另有整份的
    W4、W3 比例提示。"""
    hits = finalize(
        b1_hits(project_dir, items, texts)
        + b9_landing_hits(inputs["rule_card"], items)
        + b4_schedule_plan_hits(project_dir, inputs["rule_card"], inputs["fact_card"])
        + w14_hits(project_dir, texts.values())
        + b14_hits(project_dir, texts.values())
        + b15_hits(inputs["fact_card"], texts.values())
        + longform_whole_hits(inputs, texts),
        WHOLE,
        track_of(inputs),
    )
    return [{**entry, "dismissable": entry["dismissable"]
             and (entry["level"] == "warn" or entry["gate"] in WHOLE_REVIEWED_BLOCKS)} for entry in hits]


def whole_context(project_dir: Path) -> tuple[Path, dict, dict[int, dict], dict[int, str]]:
    project_dir, _ = load_project(project_dir)
    inputs = writing_inputs(project_dir)
    items = matrix_items(inputs)
    texts = {no: (path.read_text(encoding="utf-8") if path.is_file() else "")
             for no, path in draft_paths(project_dir, items).items()}
    return project_dir, inputs, items, texts


def full_run(project_dir: Path) -> dict:
    """整份中间稿：逐项门禁，加整份的命中（第 0 项）。whole 是整份的全部命中，whole_result 按说明分好。不改状态。"""
    project_dir, inputs, items, texts = whole_context(project_dir)
    whole = whole_hits(project_dir, inputs, items, texts)
    return {"project": str(project_dir), "whole": whole,
            "whole_result": apply_notes(whole, load_notes(project_dir), WHOLE, drafts_sha(project_dir, items)),
            "items": {no: item_gate_result(project_dir, inputs, no) for no in sorted(items) if texts[no].strip()}}


def hit_line(entry: dict) -> str:
    times = f"（{entry['count']} 处）" if entry.get("count", 1) > 1 else ""
    return f"- {entry['gate']} [{entry['id']}] {entry['message']}{times}"


def result_lines(result: dict) -> list[str]:
    """一项的门禁结果：阻断、提示、已说明、人工核对。"""
    lines = []
    if result["blocking"]:
        lines += [f"阻断 {len(result['blocking'])} 条（改稿；B4、B5、B7、B13、B14、B15 经用户复核确属误报、"
                  "不在本次范围或施组用不上的，"
                  "按用户说明的理由记录后放行）："]
        lines += [hit_line(entry) for entry in result["blocking"]]
    if result["warnings"]:
        lines += [f"提示 {len(result['warnings'])} 条（W 项不挡确认，阶段 7 逐条改或写明不改的理由）："]
        lines += [hit_line(entry) for entry in result["warnings"]]
    if result["noted"]:
        lines += [f"已说明 {len(result['noted'])} 条："]
        lines += [f"{hit_line(entry)}（{entry['note']['kind']}：{entry['note']['reason']}）" for entry in result["noted"]]
    if result["stale_notes"]:
        lines.append(f"另有 {result['stale_notes']} 条说明因稿件修改失效，命中已重新判定")
    lines += [f"人工核对：{text}" for text in result["manual"]]
    return lines


def full_run_text(result: dict) -> tuple[str, int]:
    lines = [f"门禁全量检查：{result['project']}"]
    whole = {**result["whole_result"], "manual": []}
    if any(whole[key] for key in ("blocking", "warnings", "noted", "stale_notes")):
        lines += ["整份（第 0 项）："] + result_lines(whole)
    for no, item_result in result["items"].items():
        lines += [f"第 {no} 项："] + (result_lines(item_result) or ["- 无命中"])
    blocking = len(whole["blocking"]) + sum(len(item["blocking"]) for item in result["items"].values())
    lines.append(f"合计阻断 {blocking} 条。" if blocking else "没有阻断项。")
    return "\n".join(lines), 1 if blocking else 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="hefeishizu-bid 第 4 步稿件门禁：逐项或整份检查，记录误报和不改理由。")
    parser.add_argument("project_dir", type=Path, help="项目目录（shizu-projects/ 下）。")
    parser.add_argument("--item", type=int, metavar="N", help="只查第 N 项；--dismiss 时必填，整份中间稿的命中写 0。")
    parser.add_argument("--dismiss", metavar="编号",
                        help="记下用户对这条命中的判断（B4/B5/B7/B13/B14/B15 误报或不在范围的理由，W 不改理由）。")
    parser.add_argument("--reason", default="", help="--dismiss 的理由，写用户说明的原话。")
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> tuple[str, int]:
    if args.dismiss:
        if args.item is None:
            raise ValueError("--dismiss 须同时给 --item N")
        note = dismiss(args.project_dir, args.item, args.dismiss, args.reason)
        where = "整份中间稿" if args.item == WHOLE else f"第 {args.item} 项"
        return f"已记下{where} {note['gate']} [{note['id']}]（{note['kind']}）：{note['reason']}", 0
    if args.item == WHOLE:
        whole = full_run(args.project_dir)["whole_result"]
        lines = result_lines({**whole, "manual": []}) or ["整份中间稿没有命中。"]
        return "\n".join(lines), 1 if whole["blocking"] else 0
    if args.item is not None:
        project_dir, _ = load_project(args.project_dir)
        inputs = writing_inputs(project_dir)
        if args.item not in matrix_items(inputs):
            raise ValueError(f"响应矩阵里没有第 {args.item} 项")
        result = item_gate_result(project_dir, inputs, args.item)
        return "\n".join(result_lines(result) or [f"第 {args.item} 项没有命中。"]), 1 if result["blocking"] else 0
    return full_run_text(full_run(args.project_dir))


def main(argv: list[str] | None = None) -> int:
    try:
        text, code = run(parse_args(argv))
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
