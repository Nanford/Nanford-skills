"""Export and check the unsigned PDF rendition of the approved response.

INPUT: project DOCX (including headings, captions and table labels), ready gate report, current rule card and image build report.
OUTPUT: output/施工组织设计.pdf and review/pdf-delivery.json, bound to the source and PDF hashes, with the
        applicable page count, verified body-page landing count for 施组 mandatory clauses, low-resolution
        technical diagram warnings, the DOCX and PDF sizes against an upload limit the tender wrote (file_sizes,
        长篇第 4 步) and the manual page-review checklist (including image corner/title-block checks).
POS: after the DOCX gates, before submission. Uses local Word/WPS and pypdf; never rewrites a signed input. Word/WPS
     get longer to export a long-form DOCX (report_page_numbers.office_timeout).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

from check_qingtian_final import REPORT_FILE
from consistency_gates import clause_value, price_clause
from docx_effective_format import NS, W, default_paragraph_style_id, paragraph_context, style_roles, visible_text, xml_value
from file_sizes import size_notes
from office_bridge import export_pdf_via_office
from project_cards import (
    FINISHED_DOCX,
    RULE_CARD_FILE,
    TECH_SCOPE,
    clause_keywords,
    clause_values_in_text,
    file_sha256,
    load_json,
    load_project,
    now_text,
    scoped_clauses,
)
from report_page_numbers import (b2_hits, effective_pages, front_allowance, heading_on_page, normalize, office_timeout,
                                 page_limit, pdf_lengths, project_front_pages, project_items)
from response_matrix import item_heading
from text_gates import PRICE_TERM, number_tokens
from visual_assets import technical_diagram_warnings, visual_dependency_issues

FINISHED_PDF = Path(FINISHED_DOCX).with_suffix('.pdf')
PDF_REPORT = Path('review/pdf-delivery.json')
SCHEMA = 'hfsz-pdf-delivery/1'
MANUAL_REVIEW_CHECKLIST = (
    '逐页核对全部插图（含总平面图、节点图、进度图）四角及右下角图签，确认无公司名称、Logo、人员姓名或旧项目水印残留',
    '核对技术图（总平面图、横道图、时标网络图、节点详图）在最终 PDF 版心中的标注文字、时标与图例清晰可读',
    '核对目录页码（暗标目录不带页码，只核对条目齐全）、边框续接、表格跨页重复表头、无截断漏页；暗标项目核对无页眉页脚页码，单黑色项目核对黑白版面',
    '对照响应矩阵与强制条款，核对重难点、危大工序及转序放行证据均已落入对应正文页',
)
# Drop metadata from the page tree and resources as well as the document catalog.
PRIVATE_KEYS = frozenset(('/Metadata', '/PieceInfo', '/LastModified', '/AF', '/Thumb', '/AA'))
PAGE_EXCLUSIONS = ['/Annots', '/B', '/StructParents', '/Parent', *sorted(PRIVATE_KEYS)]


def pdf_objects(root):
    """Walk the reachable objects once, including indirect objects and resource streams."""
    pending, seen = [root], set()
    while pending:
        obj = pending.pop()
        if isinstance(obj, IndirectObject):
            key = (obj.idnum, obj.generation)
            if key in seen:
                continue
            seen.add(key)
            obj = obj.get_object()
        if isinstance(obj, DictionaryObject):
            yield obj
            pending.extend(obj.values())
        elif isinstance(obj, ArrayObject):
            pending.extend(obj)


def page_content(reader: PdfReader) -> list[str]:
    return [normalize(page.extract_text() or '') for page in reader.pages]


def docx_index_text(docx: Path) -> list[tuple[str, str]]:
    """Read visible headings, captions and short lookup labels from the editable source."""
    with ZipFile(docx) as package:
        document = ElementTree.fromstring(package.read('word/document.xml'))
        styles_root = ElementTree.fromstring(package.read('word/styles.xml'))
    styles = {xml_value(s, 'styleId'): s for s in styles_root.findall(W + 'style')}
    roles, default_id = style_roles(styles_root), default_paragraph_style_id(styles_root)
    terms = []
    for paragraph in document.iter(W + 'p'):
        _, _, role, _ = paragraph_context(paragraph, styles, roles, default_id)
        phrase = normalize(visible_text(paragraph))
        if phrase and role in {'Heading1', 'Heading2', 'Heading3', 'BidFigureCaption'}:
            terms.append(('图表题' if role == 'BidFigureCaption' else '章节标题', phrase))
    for table in document.iter(W + 'tbl'):
        for row in table.findall(W + 'tr'):
            cells = row.findall(W + 'tc')
            header = row.find('w:trPr/w:tblHeader', NS) is not None
            for cell in cells if header else cells[:1]:
                for paragraph in cell.findall(W + 'p'):
                    phrase = normalize(visible_text(paragraph))
                    if 2 <= len(phrase) <= 24 and re.search(r'[A-Za-z\u4e00-\u9fff]', phrase):
                        terms.append(('表格检索项', phrase))
    return list(dict.fromkeys(terms))


def check_searchable_index(docx: Path, texts: list[str], image_sources: list[dict]) -> None:
    required = docx_index_text(docx)
    required.extend(('图题', normalize(item['caption'])) for item in image_sources if item.get('caption'))
    required.extend(('图题', normalize(item['group'])) for item in image_sources if item.get('group'))
    missing = []
    for kind, phrase in dict.fromkeys(required):
        # A TOC entry cannot stand in for a heading missing from the exported body.
        found = (any(heading_on_page(phrase, page) for page in texts) if kind == '章节标题'
                 else any(phrase in page for page in texts))
        if not found:
            missing.append(f'{kind}“{phrase}”')
    if missing:
        raise ValueError('PDF 缺少可检索文本：' + '、'.join(missing[:5]) + '。请核对导出后的文字层')


def body_page_texts(texts: list[str], first_heading: str | None) -> list[str]:
    """Locate the first review-item body page so TOC-only matches cannot mask missing body evidence."""
    if not first_heading:
        return texts
    needle = normalize(first_heading)
    start = next((index for index, page in enumerate(texts) if heading_on_page(needle, page)), None)
    return texts[start:] if start is not None else texts


def mandatory_evidence_clauses(project: Path) -> list[dict]:
    rule_path = project / RULE_CARD_FILE
    if not rule_path.is_file():
        return []
    return scoped_clauses(load_json(rule_path, '规则卡'), TECH_SCOPE)


def check_mandatory_evidence(clauses: list[dict], texts: list[str], first_heading: str | None = None) -> int:
    if not clauses:
        return 0
    body_pages = body_page_texts(texts, first_heading)
    body_flat = '\n'.join(body_pages)
    body_numbers = set(number_tokens(body_flat))
    missing = []
    for clause in clauses:
        label = str(clause.get('id') or '')
        for word in clause_keywords(clause):
            if normalize(word) not in body_flat and not PRICE_TERM.search(word):
                missing.append(f'{label}关键词“{word}”')
        # 和 B9 一致：不出现报价的条款不要求照抄（照抄就写出了“投标报价”），由 B13 扫描核对（v1.1 第 6 步回归）
        if not clause_values_in_text(clause) or price_clause(clause):
            continue
        numbers, phrase = clause_value(str(clause.get('text') or ''))
        for number, unit in numbers:
            if (number, unit) not in body_numbers:
                missing.append(f'{label}指标“{number}{unit}”')
        if phrase:
            kw, val = normalize(phrase[0]), normalize(phrase[1])
            if not (kw in body_flat and val in body_flat):
                missing.append(f'{label}“{phrase[0]}：{phrase[1]}”')
    if missing:
        raise ValueError('PDF 正文页缺少必检评审证据：' + '、'.join(missing[:5]) + '。请核对实际递交 PDF 与中间稿')
    return len(clauses)


def unsigned_root(reader: PdfReader) -> DictionaryObject:
    if reader.is_encrypted:
        raise ValueError('PDF 已加密，请从未签章的终稿重新导出')
    root = reader.trailer['/Root']
    for obj in pdf_objects(root):
        if obj.get('/Type') in ('/Sig', '/DocTimeStamp') or obj.get('/FT') == '/Sig' or '/ByteRange' in obj:
            raise ValueError('PDF 已含数字签名或签名域，请从未签章的终稿重新导出')
    return root


def sanitize_export(raw: Path, target: Path) -> list[str]:
    reader = PdfReader(raw)
    root = unsigned_root(reader)
    original_text = page_content(reader)
    if not any(original_text):
        raise ValueError('导出的 PDF 没有可检索正文')
    # Copy only page content to a new file, so stale metadata, attachments, forms,
    # annotations and earlier revisions are not retained as unreachable objects.
    for obj in pdf_objects(root):
        for key in PRIVATE_KEYS:
            obj.pop(key, None)
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page, excluded_keys=PAGE_EXCLUSIONS)
    # Older supported pypdf releases expose add_metadata but no metadata setter.
    if getattr(getattr(type(writer), 'metadata', None), 'fset', None):
        writer.metadata = None
    else:
        writer.add_metadata({'/Producer': ''})
    writer.write(target)
    clean = PdfReader(target)
    if (any((clean.metadata or {}).values()) or '/ID' in clean.trailer
            or any(PRIVATE_KEYS.intersection(obj) for obj in pdf_objects(clean.trailer['/Root']))):
        raise ValueError('PDF 元数据清理后仍有残留')
    if page_content(clean) != original_text:
        raise ValueError('清理前后 PDF 页数或正文不同')
    return original_text


def pdf_count_for_delivery(project: Path, pdf: Path, pages: int, *, texts: list[str] | None = None) -> dict:
    """Locate the body in the delivered PDF when the tender excludes the cover and TOC."""
    limits = page_limit(load_json(project / RULE_CARD_FILE, '规则卡'))
    record = {'total_pages': pages, 'page_limit': limits, 'items': [],
              'front_allowance': front_allowance(limits, project_front_pages(project))}
    if limits and limits.get('scope') == '不含封面和目录':
        items = project_items(project)
        if items:
            # Only the first confirmed item can mark the start. A later heading
            # must not cause missing early body pages to be deducted.
            first = min(items)
            pdf_text = texts if texts is not None else page_content(PdfReader(pdf))
            lengths, _ = pdf_lengths(pdf_text, {first: items[first]})
            record['items'] = list(lengths.values())
    return record


def pdf_delivery_issues(project: Path, docx_sha: str, *, reviewed: bool = True) -> list[str]:
    pdf, report = project / FINISHED_PDF, project / PDF_REPORT
    if not pdf.is_file() or not report.is_file():
        return ['尚未导出清理后的 PDF：运行 export_response_pdf.py <项目目录>']
    try:
        record = load_json(report, 'PDF 交付记录')
    except ValueError as exc:
        return [str(exc)]
    if (record.get('schema') != SCHEMA or record.get('docx_sha256') != docx_sha
            or record.get('pdf_sha256') != file_sha256(pdf)):
        return ['PDF 或来源 DOCX 在导出后发生变化，请重新导出并逐页检查']
    if reviewed and not record.get('reviewed_at'):
        return ['PDF 尚未记录逐页检查，请检查后运行 export_response_pdf.py <项目目录> --reviewed']
    pages = record.get('pages')
    if type(pages) is not int or pages <= 0:
        return ['PDF 交付记录缺少有效页数，请重新导出']
    if b2_hits(pdf_count_for_delivery(project, pdf, pages)):
        return ['交付 PDF 页数不符合当前招标要求，请重新核对篇幅并导出']
    return []


def export_pdf(project: Path, office: str = 'auto') -> dict:
    from final_gate import stage7_issues

    project, state = load_project(project)
    issues = stage7_issues(project, state)
    if issues:
        raise ValueError('DOCX 尚未通过门禁：' + issues[0])
    source = project / FINISHED_DOCX
    gate = load_json(project / REPORT_FILE, '门禁报告')
    source_sha = gate['docx_sha256']
    with ZipFile(source) as archive:
        if any(name.lower().startswith('_xmlsignatures/') for name in archive.namelist()):
            raise ValueError('DOCX 已签章，请使用签章前的终稿导出')
    build = load_json(source.with_suffix('.build-report.json'), '构建报告')
    rule_card = load_json(project / RULE_CARD_FILE, '规则卡')
    target, report = project / FINISHED_PDF, project / PDF_REPORT
    if target.is_file():
        unsigned_root(PdfReader(target))
    report.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as folder:
        folder = Path(folder)
        copy, raw, clean = folder / 'response.docx', folder / 'export.pdf', folder / 'clean.pdf'
        shutil.copyfile(source, copy)
        if file_sha256(copy) != source_sha:
            raise ValueError('DOCX 与门禁报告不一致')
        engine = export_pdf_via_office(copy, raw, office, timeout=office_timeout(page_limit(rule_card)))
        if not engine:
            raise ValueError('未能用 Word/WPS 导出完整 PDF，请检查本机 Office 后重试')
        texts = sanitize_export(raw, clean)
        check_searchable_index(copy, texts, build.get('image_sources', []))
        items = project_items(project)
        first_heading = item_heading(min(items), str(items[min(items)].get('title') or '')) if items else None
        evidence_checked = check_mandatory_evidence(mandatory_evidence_clauses(project), texts, first_heading)
        count = pdf_count_for_delivery(project, clean, len(texts), texts=texts)
        hits = b2_hits(count)
        if hits:
            raise ValueError(hits[0]['message'])
        if file_sha256(source) != source_sha or visual_dependency_issues(build, source):
            raise ValueError('导出期间 DOCX 或图片发生变化，请重新核对')
        counted_pages, page_count_label = effective_pages(count)
        image_warnings = [w['message'] for w in technical_diagram_warnings(build.get('image_sources', []))]
        record = {'schema': SCHEMA, 'docx_sha256': source_sha, 'pdf_sha256': file_sha256(clean),
                  'pdf': FINISHED_PDF.as_posix(), 'pages': len(texts), 'engine': engine, 'exported_at': now_text(),
                  'evidence_checked': evidence_checked, 'image_warnings': image_warnings,
                  'manual_review_checklist': list(MANUAL_REVIEW_CHECKLIST)}
        record.update({'counted_pages': counted_pages, 'page_count_label': page_count_label,
                       # 体积只提示（长篇第 4 步）：招标文件写了上传上限才比对
                       'size_notes': size_notes('成品 DOCX', source, rule_card) + size_notes('交付 PDF', clean, rule_card)})
        candidate = folder / 'report.json'
        candidate.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(clean, target)
        os.replace(candidate, report)
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description='导出并验收匿名属性清理后的完整施组 PDF。')
    parser.add_argument('project', type=Path)
    parser.add_argument('--office', choices=('auto', 'word', 'wps'), default='auto')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--check', action='store_true', help='检查最终 PDF 及逐页检查记录是否对应当前 DOCX。')
    modes.add_argument('--reviewed', action='store_true', help='逐页检查 PDF 后，记录当前文件已经检查。')
    args = parser.parse_args()
    try:
        project, state = load_project(args.project)
        if args.check or args.reviewed:
            from final_gate import stage7_issues

            issues = stage7_issues(project, state) or pdf_delivery_issues(
                project, file_sha256(project / FINISHED_DOCX), reviewed=args.check)
            if issues:
                raise ValueError(issues[0])
            report = project / PDF_REPORT
            record = load_json(report, 'PDF 交付记录')
            if args.reviewed:
                record['reviewed_at'] = now_text()
                report.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        else:
            record = export_pdf(project, args.office)
    except (OSError, ValueError, PdfReadError, BadZipFile) as exc:
        print(f'PDF 交付检查失败：{exc}')
        return 1
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
