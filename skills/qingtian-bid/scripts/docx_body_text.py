"""Body-text record of a built DOCX for gate B3 (2026-12-07 用户定 A).

INPUT: a .docx (word/document.xml and word/styles.xml); the body_text record in its .build-report.json.
OUTPUT: body_paragraphs() (the body's paragraph texts with their nearest heading), body_record() written into the
        build report by build_response_docx, body_text_issues() comparing the current file with that record, for
        check_qingtian_final's B3 on the finished file (stage 7).
POS: closes the gap where text edited in Word or WPS after the build went unseen: B3 only compared the embedded
     pictures, and a real project's finished file was edited in 46 paragraphs after the build (one edit dropped a
     task code from the network plan) while the gates kept reading the unchanged drafts. Tolerates what stages 6-7
     legitimately change: field results that F9 refreshes (目录、页码、题注编号), paragraphs in TOC styles (in case
     a save flattens the updated TOC), all whitespace (clean_cjk_spacing), and document properties (not in
     document.xml); checked with Word and WPS updating the TOC and saving (2026-12-07). Any other change in the body
     text counts as an edit, and the fix is to edit the drafts and build again.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
SCHEMA = 1
INVISIBLE = re.compile(r"[\s​‌‍⁠﻿]+")
TOC_STYLE = re.compile(r"(?i)^(?:toc|目录)\s*\d$")  # Word 内置样式名是“toc 1”…，中文 WPS 里可能叫“目录 1”
HEADING_STYLE = re.compile(r"(?i)^(?:heading|标题)\s*\d$")
CONTEXT = 12  # 指出改动时前后各带几个字
MAX_LISTED = 5


@dataclass(frozen=True)
class BodyParagraph:
    text: str  # 去掉全部空白后的文字
    heading: str  # 所在的最近一个标题，用来告诉人改动在哪


def _styles(styles_xml: bytes | None) -> tuple[set[str], set[str]]:
    """目录样式和标题样式的 styleId。样式 ID 随软件和语言不同，按样式名认。"""
    if not styles_xml:
        return set(), set()
    toc, heading = set(), set()
    for style in etree.fromstring(styles_xml).iter(f"{W}style"):
        name = style.find(f"{W}name")
        label = (name.get(f"{W}val") or "").strip() if name is not None else ""
        if TOC_STYLE.match(label):
            toc.add(style.get(f"{W}styleId"))
        elif HEADING_STYLE.match(label):
            heading.add(style.get(f"{W}styleId"))
    return toc, heading


def _ancestor(element, tags: tuple[str, ...]):
    parent = element.getparent()
    while parent is not None and parent.tag not in tags:
        parent = parent.getparent()
    return parent


def _visible_texts(body) -> dict:
    """每个段落里不在域结果中的文字。域结果（目录、页码、题注编号）由 F9 刷新，不算正文。"""
    texts: dict = {}
    fields: list[bool] = []  # 每层域是否已过分隔符、进入结果部分
    for element in body.iter(f"{W}fldChar", f"{W}t"):
        if _ancestor(element, (MC_FALLBACK,)) is not None:
            continue  # Word 存盘时给兼容旧版另存的一份，和正文重复
        if element.tag == f"{W}fldChar":
            kind = element.get(f"{W}fldCharType")
            if kind == "begin":
                fields.append(False)
            elif kind == "separate" and fields:
                fields[-1] = True
            elif kind == "end" and fields:
                fields.pop()
        elif not any(fields) and _ancestor(element, (f"{W}fldSimple",)) is None:
            paragraph = _ancestor(element, (f"{W}p",))
            if paragraph is not None:
                texts.setdefault(paragraph, []).append(element.text or "")
    return texts


def body_paragraphs(docx_path: Path) -> list[BodyParagraph]:
    with ZipFile(docx_path) as package:
        document = etree.fromstring(package.read("word/document.xml"))
        names = set(package.namelist())
        toc, heading = _styles(package.read("word/styles.xml") if "word/styles.xml" in names else None)
    body = document.find(f"{W}body")
    if body is None:
        return []
    texts = _visible_texts(body)
    paragraphs, current = [], ""
    for paragraph in body.iter(f"{W}p"):
        style = paragraph.find(f"{W}pPr/{W}pStyle")
        style_id = style.get(f"{W}val") if style is not None else ""
        text = INVISIBLE.sub("", "".join(texts.get(paragraph, [])))
        if style_id in heading and text:
            current = text
        if text and style_id not in toc:
            paragraphs.append(BodyParagraph(text, current))
    return paragraphs


def _digest(texts: list[str]) -> str:
    return hashlib.sha256("\n".join(texts).encode("utf-8")).hexdigest()


def body_record(docx_path: Path) -> dict:
    """出稿时记下的正文：逐段文字和整体摘要，写进构建报告。"""
    texts = [paragraph.text for paragraph in body_paragraphs(docx_path)]
    return {"schema": SCHEMA, "sha256": _digest(texts), "paragraphs": texts}


def _clip(text: str) -> str:
    return text if len(text) <= CONTEXT * 2 else text[:CONTEXT * 2] + "…"


def _char_change(old: str, new: str) -> str:
    """同一段里第一处改动，前后带几个字。"""
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != "equal":
            lead = ("…" if j1 > CONTEXT else "") + new[max(0, j1 - CONTEXT):j1]
            return (f"「{lead}{_clip(old[i1:i2])}{old[i2:i2 + CONTEXT]}」改成"
                    f"「{lead}{_clip(new[j1:j2])}{new[j2:j2 + CONTEXT]}」")
    return f"「{_clip(new)}」分段变了"


def describe_changes(recorded: list[str], current: list[BodyParagraph]) -> list[str]:
    """逐段比对出稿时和现在的正文，每处改动一句话，带所在标题。"""
    changes = []
    after = [paragraph.text for paragraph in current]
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, recorded, after, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        anchor = current[min(j1, len(current) - 1)] if current else None
        where = f"「{_clip(anchor.heading)}」下" if anchor and anchor.heading else ""
        old, new = recorded[i1:i2], after[j1:j2]
        if tag == "replace":
            changes += [where + _char_change(before, now) for before, now in zip(old, new)]
        changes += [f"{where}少了「{_clip(text)}」" for text in old[len(new) if tag == "replace" else 0:]]
        changes += [f"{where}多出「{_clip(text)}」" for text in new[len(old) if tag == "replace" else 0:]]
    return changes


def body_text_issues(report: dict, docx_path: Path) -> list[str]:
    """当前成品的正文与出稿时是否一致；不一致时说出改了哪几处。"""
    record = report.get("body_text") if isinstance(report, dict) else None
    if record is None:
        return []  # 2026-12-07 之前出的稿没有正文记录，照旧只比图片
    recorded = record.get("paragraphs") if isinstance(record, dict) else None
    if (record.get("schema") if isinstance(record, dict) else None) != SCHEMA or not isinstance(recorded, list) \
            or not all(isinstance(text, str) for text in recorded):
        return ["构建报告的正文记录损坏，须重新出稿"]
    try:
        current = body_paragraphs(docx_path)
    except (OSError, KeyError, BadZipFile, etree.XMLSyntaxError):
        return ["成品正文无法读取，须重新出稿"]
    if _digest([paragraph.text for paragraph in current]) == record.get("sha256"):
        return []
    changes = describe_changes(recorded, current) or ["段落有变化"]
    listed = "；".join(changes[:MAX_LISTED]) + ("……" if len(changes) > MAX_LISTED else "")
    return [f"成品正文与出稿时不一致（{len(changes)} 处）：{listed}。出稿后在 Word 或 WPS 里改过字，门禁看的中间稿"
            "已经不是这份成品：改中间稿后重新出稿、重跑门禁（目录页码更新、清属性、清中英文空格不算改动）"]
