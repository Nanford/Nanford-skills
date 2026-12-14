"""Sizes of the finished DOCX and PDF against the upload limit the tender wrote (长篇第 4 步, 用户定招标文件写了才查).

INPUT: the rule card (texts of its mandatory clauses and format.value.other_rules, where stage 2 records an upload
       size limit in the tender's words); the DOCX or PDF path.
OUTPUT: upload_limit() → (megabytes, excerpt) or None; size_notes() → hint lines for the stage-7 report
        (check_qingtian_final) and the PDF delivery record (export_response_pdf).
POS: a hint, not a gate: what the trading platform takes is the encrypted bid package, which the DOCX and PDF only
     approach, so nothing blocks here. Long-form 施组 carry many drawings and photos, which is where the size comes
     from. The limit is read only from what the confirmed rule card quotes; no typical platform value is assumed.
"""

from __future__ import annotations

import re
from pathlib import Path
from zipfile import BadZipFile, ZipFile

# 招标文件写的上传大小上限【推断】：前面有文件、上传、大小一类的词，后面跟数字和 MB、M、GB、G、兆。
# 单位只认大写和“兆”，免得把“厚度不超过 50mm”认成 50 M
SIZE_CONTEXT = r"(?:文件|附件|上传|大小|容量|体积)[^。；;\n]{0,30}?"
SIZE_NUMBER = r"(\d+(?:\.\d+)?)\s*(GB|MB|G|M|兆)(?![A-Za-z])"
UPLOAD_LIMITS = (
    re.compile(SIZE_CONTEXT + r"(?:不超过|不得超过|不应超过|不能超过|不大于|不得大于|(?<!不)小于|≤|<=|限制在|限于)\s*"
               + SIZE_NUMBER),
    re.compile(SIZE_CONTEXT + SIZE_NUMBER + r"\s*(?:以内|以下)"),
)
UNIT_MB = {"GB": 1024, "G": 1024, "MB": 1, "M": 1, "兆": 1}
NEAR_SHARE = 0.8  # 到上限的八成就提示留余量：加密打包后体积还会变【推断】
MB = 1024 * 1024


def rule_texts(rule_card: dict) -> list[str]:
    """规则卡里可能写着上传上限的原文：各条强制条款和格式记录装不下的其他规定。"""
    clauses = (rule_card.get("mandatory") or {}).get("value") or []
    texts = [str(clause.get("text") or "") for clause in clauses if isinstance(clause, dict)]
    other = ((rule_card.get("format") or {}).get("value") or {}).get("other_rules")
    return texts + ([str(other)] if other else [])


def upload_limit(rule_card: dict) -> tuple[float, str] | None:
    """招标文件写的上传文件大小上限，几条取最小的；规则卡里没写就是 None，不按经验值猜。"""
    found = []
    for text in rule_texts(rule_card):
        for pattern in UPLOAD_LIMITS:
            for match in pattern.finditer(text):
                found.append((float(match[1]) * UNIT_MB[match[2]], match[0].strip()))
    return min(found) if found else None


def media_note(path: Path) -> str:
    """DOCX 里的图片占了多少：体积大多来自照片和大图，超限时先看这里。PDF 和读不了的文件不报。"""
    if path.suffix.lower() != ".docx":
        return ""
    try:
        with ZipFile(path) as archive:
            sizes = [info.compress_size for info in archive.infolist() if info.filename.startswith("word/media/")]
    except (OSError, BadZipFile):
        return ""
    if not sizes:
        return ""
    return f"（其中图片 {len(sizes)} 张共 {sum(sizes) / MB:.1f} MB，最大一张 {max(sizes) / MB:.1f} MB）"


def size_notes(label: str, path: Path, rule_card: dict) -> list[str]:
    """一个文件的体积提示：招标文件写了上限的比一比，超了或快到了说明怎么减；没写的只报体积。"""
    megabytes = path.stat().st_size / MB
    line = f"{label} {megabytes:.1f} MB"
    limit = upload_limit(rule_card)
    if limit is None:
        return [f"{line}（招标文件没写上传文件大小上限，不比对）"]
    ceiling, excerpt = limit
    line += media_note(path)
    if megabytes > ceiling:
        return [f"{line}，超过招标文件写的上传上限 {ceiling:g} MB（“{excerpt}”）：先压缩照片和大图（长边 2000 像素以内、"
                "照片存 JPG），再删装饰图，重新出稿后再查；电子标打包后的体积以投标工具为准"]
    if megabytes > ceiling * NEAR_SHARE:
        return [f"{line}，已到招标文件写的上传上限 {ceiling:g} MB 的 {megabytes / ceiling:.0%}（“{excerpt}”）：加密打包后"
                "体积还会变，留出余量，必要时压缩照片和大图"]
    return [f"{line}，招标文件写的上传上限 {ceiling:g} MB"]
