"""Section layer of stage 5 in hefeishizu-bid: long items are written and confirmed one 二级小节 at a time.

INPUT: the confirmed analysis/response-matrix.json (each row's `sections`) with the rule, fact and resource rows
       the row depends on (through writing_inputs); the drafts output/实施方案/NN-<评审内容原文>.md;
       project-state.json writing.sections.
OUTPUT: split_draft() / section_text() / has_body() (a draft cut at its `##` headings); section_status() and
        section_record(); the per-section order checks earlier_section_issues() / sections_written_ahead();
        item_section_issues() for --check-item (headings equal the outline, every section confirmed);
        appendix_issues() (each tender 附表 the row lists appears under its own title as a table caption, figure
        caption or heading, in its section when one is set); caption_number_issues() (长篇第 3 步: figures and
        tables numbered per chapter, 图 N-1、表 N-1 onwards in order of appearance); subheading_number_issues()
        (numbered 三级标题 N.K.1 onwards under each `## N.K`, 四级标题 （1） onwards under each 三级标题, in order;
        unnumbered headings skipped); section_progress() for the summary.
POS: state helper under writing_gate.py (长篇第 2 步, 决策 3A). A section is the slice from its `##` heading to
     the next one; the lead before the first `##` belongs to section 1. A confirmation locks the slice's sha256
     plus the matrix row without its `sections` and `tables`, the section's own entry, the 附表 placed in it, and
     the rule rows, facts and resources the row cites, so rebudgeting another section or writing the next one
     leaves it valid. A later section with body text that was never confirmed blocks the current one, unless
     the current one was confirmed once and has gone stale. An item with one section is confirmed as a whole
     and may omit the `##` heading. Imports
     nothing from writing_gate.py, which builds --check-section / --confirm-section on top of this module.

project-state.json keys owned here:
  writing.sections.<no>.<k>   {file (relative to output/), heading, sha256 (of the slice), row: digest, confirmed_at}
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from build_response_docx import (GALLERY_START_PATTERN, HEADING_PATTERN, IMAGE_PATTERN, TABLE_CAPTION_PATTERN,
                                  strip_markdown_marks)
from project_cards import sha256_bytes
from response_matrix import compact_title, item_path, item_sections, item_tables, matrix_items, section_heading
from row_locks import MATRIX_CARD, cited_contents, row_deps
from rule_card_rows import row_content


def expected_headings(item: dict) -> list[str]:
    """大纲第六节排的二级标题，编号写进文字。"""
    return [section_heading(item.get("no"), index, str(section["title"]).strip())
            for index, section in enumerate(item_sections(item), 1)]


def split_draft(text: str) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """中间稿按二级标题切开：第一个 ## 之前的行（版式标记、一级标题、引言），和 [(二级标题文字, 本节各行)]。"""
    head: list[str] = []
    parts: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        match = HEADING_PATTERN.fullmatch(line.strip())
        if match and len(match[1]) == 2:
            parts.append((match[2].strip(), [line]))
        elif parts:
            parts[-1][1].append(line)
        else:
            head.append(line)
    return head, parts


def draft_headings(text: str) -> list[str]:
    return [heading for heading, _ in split_draft(text)[1]]


def lead_lines(head: list[str]) -> list[str]:
    """引言：一级标题之后、第一个二级标题之前的行，归第一节。"""
    for index, line in enumerate(head):
        match = HEADING_PATTERN.fullmatch(line.strip())
        if match and len(match[1]) == 1:
            return head[index + 1:]
    return head


def section_text(text: str, sec_no: int) -> str | None:
    """第 sec_no 节的切片（含二级标题行；第 1 节连同引言）；稿里还没有这一节时为 None。"""
    head, parts = split_draft(text)
    if not 1 <= sec_no <= len(parts):
        return None
    lines = (lead_lines(head) if sec_no == 1 else []) + parts[sec_no - 1][1]
    return "\n".join(lines).strip()


def has_body(text: str, sec_no: int) -> bool:
    """这一节除二级标题外有没有正文（第 1 节的引言也算）。"""
    head, parts = split_draft(text)
    if not 1 <= sec_no <= len(parts):
        return False
    lines = (lead_lines(head) if sec_no == 1 else []) + parts[sec_no - 1][1][1:]
    return bool("".join(lines).strip())


def heading_line(text: str) -> str:
    """一级标题那一行，拼在小节前面送门禁，让小节读起来和整项一样有标题。"""
    head, _ = split_draft(text)
    return next((line.strip() for line in head if (match := HEADING_PATTERN.fullmatch(line.strip()))
                 and len(match[1]) == 1), "")


def slice_sha(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def section_digest(inputs: dict, no: int, sec_no: int) -> str:
    """这一节依赖的内容：矩阵这一行除二级小节外的部分、本节自己的标题页数要点、行里引用的规则事实资源。
    调整别的节的标题或预算不连累本节（决策 3A）。"""
    item = matrix_items(inputs).get(no)
    sections = item_sections(item) if item else []
    if not 1 <= sec_no <= len(sections):
        raise ValueError(f"响应矩阵里没有第 {no} 项第 {sec_no} 节")
    rest = {key: value for key, value in item.items() if key not in ("sections", "tables")}
    placed = [row_content(table) for table in item_tables(item) if table.get("section") == sec_no]
    cited = {name: cited_contents(name, inputs[name], keys) for name, keys in row_deps(MATRIX_CARD, item).items()}
    content = [row_content(rest), sec_no, row_content(sections[sec_no - 1]), placed, cited]
    return sha256_bytes(json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def section_records(state: dict) -> dict:
    return (state.get("writing") or {}).get("sections") or {}


def section_key(no: int, sec_no: int) -> str:
    return f"{no}.{sec_no}"


def section_status(project_dir: Path, state: dict, inputs: dict, no: int, sec_no: int) -> dict:
    """confirmed / stale / unconfirmed，附原因。"""
    record = section_records(state).get(section_key(no, sec_no))
    if not record:
        return {"status": "unconfirmed", "reason": "未确认"}
    path = project_dir / "output" / record["file"]
    if not path.is_file():
        return {"status": "stale", "reason": f"确认过的中间稿不存在: {record['file']}"}
    text = path.read_text(encoding="utf-8")
    headings = draft_headings(text)
    if len(headings) < sec_no or headings[sec_no - 1] != record["heading"]:
        return {"status": "stale", "reason": f"中间稿第 {sec_no} 个二级标题不再是“{record['heading']}”"}
    if slice_sha(section_text(text, sec_no) or "") != record["sha256"]:
        return {"status": "stale", "reason": "确认后这一节被修改，须重新自查并请用户确认"}
    try:
        current = section_digest(inputs, no, sec_no)
    except ValueError as exc:
        return {"status": "stale", "reason": str(exc)}
    if current != record["row"]:
        return {"status": "stale", "reason": "确认后矩阵这一行、这一节或它们引用的规则、事实、资源有变化，须按新大纲核对"}
    return {"status": "confirmed", "reason": f"已确认（{record['confirmed_at']}）"}


def section_record(project_dir: Path, inputs: dict, no: int, sec_no: int, text: str, confirmed_at: str) -> dict:
    path = item_path(project_dir, no, str(matrix_items(inputs)[no].get("title") or ""))
    return {"file": path.relative_to(project_dir / "output").as_posix(), "heading": draft_headings(text)[sec_no - 1],
            "sha256": slice_sha(section_text(text, sec_no) or ""), "row": section_digest(inputs, no, sec_no),
            "confirmed_at": confirmed_at}


def heading_prefix_issues(text: str, item: dict, sec_no: int) -> list[str]:
    """按小节写时：稿里已有的二级标题依次照大纲写，且已经写到第 sec_no 节。"""
    expected, headings = expected_headings(item), draft_headings(text)
    wrong = [f"第 {index} 个二级标题应为“## {want}”，现在是“## {got}”（照大纲第六节写，编号写进文字）"
             for index, (got, want) in enumerate(zip(headings, expected), 1) if got != want]
    if len(headings) > len(expected):
        wrong.append(f"二级标题比大纲多：大纲排了 {len(expected)} 节，多出“## {headings[len(expected)]}”；"
                     "要加节先改矩阵并重新确认大纲")
    if len(headings) < sec_no:
        wrong.append(f"稿里还没有第 {sec_no} 节的二级标题“## {expected[sec_no - 1]}”")
    return wrong


def earlier_section_issues(project_dir: Path, state: dict, inputs: dict, no: int, sec_no: int) -> list[str]:
    pending = [str(earlier) for earlier in range(1, sec_no)
               if section_status(project_dir, state, inputs, no, earlier)["status"] != "confirmed"]
    return [f"第 {no} 项第 {'、'.join(pending)} 节未确认或已失效：按顺序一节一确认，不跳节（R12）"] if pending else []


def sections_written_ahead(state: dict, no: int, sec_no: int, text: str) -> list[str]:
    """一次只写一节：后面的节有正文却从没确认过，就是提前写了。只有标题的空节不算；确认过、后来失效的也不算。
    本节确认过、后来失效（卡片、矩阵或本节文字改了）的，重新确认时不查：写后面的节时发现前面要改是常事，
    本节当初确认时后面还没写，顺序已经守过（长篇第 5 步本机回归，用户定）。"""
    records = section_records(state)
    if section_key(no, sec_no) in records:
        return []
    _, parts = split_draft(text)
    return [f"第 {later} 节“{heading}”已经写了正文，但第 {sec_no} 节还没确认：一次只写一节，先确认本节（R12）"
            for later, (heading, _) in enumerate(parts, 1)
            if later > sec_no and section_key(no, later) not in records and has_body(text, later)]


def item_section_issues(project_dir: Path, state: dict, inputs: dict, no: int, text: str) -> list[str]:
    """--check-item 加查：二级标题与大纲第六节一字不差、不多不少；排了两节以上的，每节都已确认且未失效。
    只排一节的项整项确认，可以不写二级标题。"""
    item = matrix_items(inputs)[no]
    expected, headings = expected_headings(item), draft_headings(text)
    if headings != expected and not (len(expected) == 1 and not headings):
        shown = "、".join(f"“{heading}”" for heading in expected)
        return [f"二级标题应与大纲第六节一致（{len(expected)} 节，依次为 {shown}），现在是 "
                f"{len(headings)} 个：{'、'.join(headings) or '没有'}"]
    if len(expected) < 2:
        return []
    return [f"第 {sec_no} 节{status['reason']}：--check-section {no}.{sec_no} 自查，用户同意后 "
            f"--confirm-section {no}.{sec_no}"
            for sec_no in range(1, len(expected) + 1)
            if (status := section_status(project_dir, state, inputs, no, sec_no))["status"] != "confirmed"]


def caption_of(line: str) -> str | None:
    """一行里的表题（table-caption 标记）、图题（图片说明文字）或组图题（gallery-start: 图 N-k ……）。"""
    match = TABLE_CAPTION_PATTERN.fullmatch(line) or IMAGE_PATTERN.fullmatch(line)
    if match:
        return match[1]
    gallery = GALLERY_START_PATTERN.fullmatch(line)
    return gallery[1] if gallery and gallery[1] else None


def caption_titles(text: str) -> list[str]:
    """稿里的表题、图题、组图题和标题，去掉 Markdown 标记和空格。"""
    titles = []
    for line in map(str.strip, text.splitlines()):
        caption = caption_of(line)
        heading = HEADING_PATTERN.fullmatch(line)
        found = caption if caption else heading[2] if heading else None
        if found:
            titles.append(compact_title(strip_markdown_marks(found)))
    return titles


def appendix_issues(text: str, item: dict, sec_no: int | None = None) -> list[str]:
    """大纲排进本项的招标附表，原题要作为表题、图题或标题写出来（决策 D-B）。sec_no 给定时只查放在这一节的；
    不给时查整项，指定了节的到那一节里找。只排一节的项可以不写二级标题，整项就是那一节。"""
    sections, issues = item_sections(item), []
    for table in item_tables(item):
        section = table.get("section")
        if sec_no is not None and section != sec_no:
            continue
        in_section = len(sections) > 1 and isinstance(section, int) and 1 <= section <= len(sections)
        scope = (section_text(text, section) or "") if in_section else text
        wanted = compact_title(str(table["title"]))
        if not any(wanted in title for title in caption_titles(scope)):
            where = f"第 {section} 节" if in_section else "本项"
            issues.append(f"附表“{table['title']}”没写进{where}：照大纲用原题作表题（表上方 "
                          f"<!-- table-caption: 原题 -->）或图题（图片说明文字）")
    return issues


# 图表按章编号（长篇第 3 步，用户定编号不对挡住确认）：“图”“表”后面紧跟数字的图题、表题算带编号。
NUMBERED_CAPTION = re.compile(r"^([图表])\s*(\d+(?:\s*[-－–—.．]\s*\d+)*)")
CAPTION_NUMBER = re.compile(r"(\d+)\s*[-－–—]\s*(\d+)(?:\s*[-－–—]\s*(\d+))?")


def captions_in_order(text: str) -> list[str]:
    """稿里按出现顺序的表题、图题和组图题，去掉 Markdown 标记。组图里每张的短图名不带编号，不参与编号。"""
    found = (caption_of(line) for line in map(str.strip, text.splitlines()))
    return [strip_markdown_marks(caption).strip() for caption in found if caption]


# 每类（图、表）记上一条应有的编号 (k, j) 和它实际写的 k；j 只有组图才有。
CaptionCursor = dict[str, tuple[int, int | None, int | None]]


def caption_number_issue(caption: str, no: int, last: CaptionCursor) -> str | None:
    """核对一条图题或表题的编号，last 就地前移。应有的编号按位置算（第几张图就是几号），前面错一处，后面跟着
    错的照报，改号时一眼看出要顺延的范围。组图按实际写的 k 认组：同一组往下数 -1、-2，换组从 -1 起。
    不带编号的返回 None；写法不对的（图1、图 2.1-1）也占一个位置。"""
    match = NUMBERED_CAPTION.match(caption)
    if not match:
        return None
    kind, number = match[1], CAPTION_NUMBER.fullmatch(match[2])
    prev_k, prev_j, prev_actual = last[kind]
    k = int(number[2]) if number else None
    j = int(number[3]) if number and number[3] else None
    if j is None:
        expected = (prev_k + 1, None)
    elif prev_j is not None and k == prev_actual:
        expected = (prev_k, prev_j + 1)
    else:
        expected = (prev_k + 1, 1)
    last[kind] = (*expected, k)
    if number and (int(number[1]), k, j) == (no, *expected):
        return None
    wanted = f"{kind} {no}-{expected[0]}" + (f"-{expected[1]}" if expected[1] else "")
    problem = "号不对" if number else "号写法不对"
    return f"{kind}{problem}：“{caption}”应编为“{wanted}”（第 {no} 章的{kind}从“{kind} {no}-1”起按出现顺序连续编号）"


def caption_number_issues(text: str, no: int, sec_no: int | None = None) -> list[str]:
    """图表按章编号：第 N 章的图从“图 N-1”、表从“表 N-1”起按出现顺序连续编号，组图用“图 N-k-1”“图 N-k-2”。
    招标附表照原题写（附表一……，决策 D-B），不带编号的图题、表题不查。sec_no 给定时前面各节的编号接着数，
    只报这一节的；不给时查整项。"""
    last: CaptionCursor = {"图": (0, None, None), "表": (0, None, None)}
    earlier = [section_text(text, index) or "" for index in range(1, sec_no)] if sec_no else []
    for caption in captions_in_order("\n".join(earlier)):
        caption_number_issue(caption, no, last)
    scope = text if sec_no is None else section_text(text, sec_no) or ""
    return [issue for caption in captions_in_order(scope) if (issue := caption_number_issue(caption, no, last))]


# 三、四级标题编号（标题体系 第一章 / 1.1 / 1.1.1 /（1），stage-2-analysis.md 第五节）：编号写进文字，
# 写了编号的按出现顺序连续编号，挪动小节后忘了改号（2.2.6 排在 2.2.4 前面）会挡住确认。
# 点分号后面要有空白（“1.5m宽”不算编号），单个数字后面要跟“.”“、”和非数字（“1.钢筋工程”算编号）。
DOTTED_SUBHEADING = re.compile(r"^(\d+(?:\s*[.．]\s*\d+)+)(?=\s|$)|^(\d+)\s*[.．、](?=\D)")
PAREN_SUBHEADING = re.compile(r"^[（(]\s*(\d+)\s*[）)]")


def subheading_number_issue(level: int, title: str, wanted: str) -> str | None:
    """一个三级或四级标题的编号对不对；没写编号的（如照原题写的附表标题）返回 None。"""
    title = strip_markdown_marks(title).strip()
    if level == 3:
        match = DOTTED_SUBHEADING.match(title)
        if not match:
            return None
        written = re.sub(r"\s", "", match[1] or match[2]).replace("．", ".")
        if written == wanted:
            return None
        parent = wanted.rsplit(".", 1)[0]
        return (f"三级标题号不对：“### {title}”应编为“{wanted}”（“## {parent}”下的三级标题从“{parent}.1”起"
                "按出现顺序连续编号）")
    match = PAREN_SUBHEADING.match(title)
    if not match or match[1] == wanted:
        return None
    return f"四级标题号不对：“#### {title}”应编为“（{wanted}）”（每个三级标题下的四级标题从“（1）”起连续编号）"


def subheading_number_issues(text: str, no: int, sec_no: int | None = None) -> list[str]:
    """三级标题在“## N.K”下从“N.K.1”起、四级标题在每个三级标题下从“（1）”起，按出现顺序连续编号；没写编号的
    标题不查，也不占号。sec_no 给定时只查这一节，不给时查整项；只排一节、没写二级标题的项按第 1 节算。"""
    scope = text if sec_no is None else section_text(text, sec_no) or ""
    section, third, fourth, issues = (sec_no or 1) - 1, 0, 0, []
    for line in map(str.strip, scope.splitlines()):
        match = HEADING_PATTERN.fullmatch(line)
        level = len(match[1]) if match else 0
        if level == 2:
            section, third, fourth = section + 1, 0, 0
        elif level == 3:
            fourth = 0
            numbered = DOTTED_SUBHEADING.match(strip_markdown_marks(match[2]).strip())
            third += 1 if numbered else 0
            issue = subheading_number_issue(3, match[2], f"{no}.{max(section, 1)}.{third}") if numbered else None
            issues += [issue] if issue else []
        elif level == 4 and PAREN_SUBHEADING.match(strip_markdown_marks(match[2]).strip()):
            fourth += 1
            issue = subheading_number_issue(4, match[2], str(fourth))
            issues += [issue] if issue else []
    return issues


def section_progress(project_dir: Path, state: dict, inputs: dict, no: int) -> str:
    """排了多节的项写到哪一节，进度摘要用；只排一节的不显示。"""
    count = len(item_sections(matrix_items(inputs)[no]))
    if count < 2:
        return ""
    done = sum(1 for sec_no in range(1, count + 1)
               if section_status(project_dir, state, inputs, no, sec_no)["status"] == "confirmed")
    return f"第 {no} 项已确认 {done}/{count} 节"
