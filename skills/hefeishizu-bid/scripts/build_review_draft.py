"""分章审阅稿：一项中间稿按锁定格式单独出一份 DOCX（可选 PDF），计页后和本项预算比（长篇第 2 步，决策 3A）。

INPUT: <project>/project-state.json（锁定格式经 build_response_docx 从项目读取）；analysis/response-matrix.json
       （本项标题和预算页数）；analysis/visual-assets.json（按本项核对：本项的必需图都要插进来，别项的图不查）；
       output/实施方案/NN-<评审内容原文>.md；output/manifest.json 的 header（有就用，暗标项目这里是空的）；
       本机 Word 或 WPS（计页和导出 PDF，没有就只出 DOCX）。
OUTPUT: review/审阅稿/NN-<评审内容原文>.docx、同名 .pdf；review/审阅稿/NN.json 记录稿件指纹、页数、预算和偏差，
        以及中间稿里的图、表张数；build_review() 和命令行的一段说明，预算 10 页以上、平均每 10 页不到一张图或表的
        另提示图表偏少（长篇对照复盘 2026-12-09，用户定 g，只提示）；格式打开图文模式（暗标）的改按每页一张图提示（组图每张都算，2026-12-16 用户定 B）
        （blind-visual.md 第四节，v1.1，只提示）。
POS: 给用户逐项审阅、给 agent 试排校准用（references/longform-budget.md 第五节；图表偏少的提示见 visual-layout.md）。
     只读中间稿，不改状态，不是门禁，也不是任何阶段的完成条件。成品只在 output/ 出一份，审阅稿放 review/，免得阶段 8 扫到两份施组。审阅稿的页数是
     单项单独排版的结果，和整份成品里这一项的页数会有出入（另起页、图表跨页），校准看趋势，不当成品页数。

review/审阅稿/NN.json:
  {"schema": "hfsz-review-draft/1", "item": N, "title", "draft_sha256", "docx", "pdf" | null, "pages" | null,
   "counted_by", "budget_pages" | null, "figures", "tables", "rich_visuals"（v1.1，图文模式时按每页一张图提示）,
   "built_at"}
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from build_response_docx import build_response_docx
from docx_font_profiles import format_field_value, project_document_format
from office_bridge import export_pdf_via_office
from project_cards import file_sha256, load_project, now_text
from pypdf import PdfReader
from report_page_numbers import count_automatic
from response_matrix import item_path, matrix_items, writing_inputs

REVIEW_DIR = "review/审阅稿"
RECORD_SCHEMA = "hfsz-review-draft/1"
CALIBRATE_SHARE = 0.10  # 偏差超过 10% 时提示调整后面各项的预算（longform-budget.md 第五节）【推断】
# 图表偏少的提示：预算 10 页以上的项平均每 10 页不到一张图或表【推断】。提示只指向带本项目数字的图（分项工程量
# 条形图、规划底图落点）：对照的别家成品 43 张图里 33 张是换个项目也能用的流程卡和简笔断面（长篇对照复盘，用户定 g）
SPARSE_MIN_PAGES = 10
PAGES_PER_VISUAL = 10
# 图文模式（暗标，v1.1）：每页一到两张图，组图每张都算（blind-visual.md 第四节；2026-12-16 用户看过入围暗标施组后定 B，
# 原来 12-15 定的每 1.5～2 页一张），按下限每页一张提示；只数图不数表，只提示
RICH_FIGURES_PER_PAGE = 1
RICH_MIN_PAGES = 1
IMAGE_LINE = re.compile(r"^\s*!\[[^\]]*\]\([^)]+\)\s*$")
# 表按 Markdown 分隔行计，要带竖线，单独一行 --- 是分隔线不是表
TABLE_RULE = re.compile(r"^(?=[^|]*\|)\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def manifest_header(project_dir: Path) -> str:
    """页眉照组装清单写，和成品一致；还没写清单的先不加页眉。"""
    manifest = project_dir / "output" / "manifest.json"
    if not manifest.is_file():
        return ""
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"output/manifest.json 读不出来: {exc}") from exc
    return str(data.get("header") or "") if isinstance(data, dict) else ""


def counted_pages(docx: Path, office: str) -> tuple[int | None, str]:
    """Word/WPS 计页；都不可用时返回 (None, 原因)，审阅稿照出。"""
    result = count_automatic(docx, office)
    if result["method"] == "office":
        return int(result["best"]["total_pages"]), result["best"]["engine"]["label"]
    if result["method"] == "office-pdf":
        return len(result["pdf_texts"]), f"{result['pdf_engine']['label']}（导出 PDF 计页）"
    return None, result.get("error") or "计页失败"


def deviation_line(pages: int | None, budget: float | int | None) -> str:
    if pages is None:
        return "没有计页：本机 Word/WPS 不可用时，请用户打开审阅稿看页数"
    if not isinstance(budget, (int, float)) or budget <= 0:
        return f"审阅稿 {pages} 页；本项没有预算页数，不比较"
    if pages - 1 < budget < pages:
        # 计页按整页，末页往往没排满：预算 2.5 页的项只会排成 2 页或 3 页，排成 3 页不算超（v1.1 第 6 步回归）
        return f"审阅稿 {pages} 页（末页可能没排满），本项预算 {budget:g} 页，在预算附近【推断】"
    share = (pages - budget) / budget
    verdict = ("偏差超过 10%：按 longform-budget.md 第五节调整后面各项的预算，改矩阵要重新确认大纲"
               if abs(share) > CALIBRATE_SHARE else "在预算附近")
    return f"审阅稿 {pages} 页，本项预算 {budget:g} 页，偏差 {share:+.0%}，{verdict}【推断】"


def visual_counts(text: str) -> tuple[int, int]:
    """中间稿里的图（单独一行的 Markdown 图片）和表（Markdown 表格的分隔行）各几张。"""
    lines = text.splitlines()
    return (sum(bool(IMAGE_LINE.match(line)) for line in lines), sum(bool(TABLE_RULE.match(line)) for line in lines))


def density_line(figures: int, tables: int, budget: float | int | None, rich: bool = False) -> str:
    counted = f"本项 {figures} 张图、{tables} 张表"
    if rich:
        # 按整张算：预算 2.5 页约要 1 张，已有 1 张就不提示（原来按 1.25 张比，提示“约要 1 张”自相矛盾，v1.1 第 6 步回归）
        if not isinstance(budget, (int, float)) or budget < RICH_MIN_PAGES or \
                figures >= int(budget * RICH_FIGURES_PER_PAGE):
            return counted
        return (f"{counted}，预算 {budget:g} 页，图文模式默认每页一到两张图（组图每张都算），本项至少约 "
                f"{int(budget * RICH_FIGURES_PER_PAGE)} 张：按 blind-visual.md 第四节补本章该有的场景图组图、流程图或数据图；"
                "画错的图不如不放（只提示）【推断】")
    if not isinstance(budget, (int, float)) or budget < SPARSE_MIN_PAGES or \
            figures + tables >= budget / PAGES_PER_VISUAL:
        return counted
    return (f"{counted}，预算 {budget:g} 页，平均每 {PAGES_PER_VISUAL} 页不到一张：分工点、分批、分阶段的数字可用 "
            "render_quantity_chart.py 出条形图，平面布置可用 render_site_map.py 在规划底图上落点；"
            "不加换个项目也能用的流程图、示意图凑数（只提示）【推断】")


def pdf_page_count(pdf_path: Path) -> int | None:
    """从已导出的 PDF 读总页数；读不出来返回 None。"""
    try:
        count = len(PdfReader(str(pdf_path)).pages)
    except Exception:
        return None
    return count if count > 0 else None


def build_review(project_dir: Path, no: int, *, office: str = "auto", pdf: bool = True, count: bool = True) -> dict:
    """出第 no 项的审阅稿并记录页数。中间稿不存在时报错；计页或导出失败不报错，记在结果里。"""
    project_dir, _ = load_project(project_dir)
    items = matrix_items(writing_inputs(project_dir))
    if no not in items:
        raise ValueError(f"响应矩阵里没有第 {no} 项（共 {len(items)} 项）")
    title = str(items[no].get("title") or "")
    draft = item_path(project_dir, no, title)
    if not draft.is_file() or not draft.read_text(encoding="utf-8").strip():
        raise ValueError(f"第 {no} 项的中间稿不存在或为空：{draft}")
    folder = project_dir / REVIEW_DIR
    docx = folder / f"{draft.stem}.docx"
    # 只排这一项：图文清单按本项核对，别项的必需图（后面的项可能还没写）不要求出现在这份审阅稿里
    build_response_docx([draft], docx, manifest_header(project_dir), visual_item=no)
    pages, counted_by = counted_pages(docx, office) if count else (None, "未计页（--no-count）")
    pdf_path = folder / f"{draft.stem}.pdf"
    exported = export_pdf_via_office(docx, pdf_path, office) if pdf else None
    if count and pages is None and exported:
        pdf_pages = pdf_page_count(pdf_path)
        if pdf_pages is not None:
            pages, counted_by = pdf_pages, f"{exported}（导出 PDF 计页）"
    figures, tables = visual_counts(draft.read_text(encoding="utf-8"))
    locked = project_document_format(draft)
    record = {"schema": RECORD_SCHEMA, "item": no, "title": title, "draft_sha256": file_sha256(draft),
              "docx": docx.relative_to(project_dir).as_posix(),
              "pdf": pdf_path.relative_to(project_dir).as_posix() if exported else None,
              "pages": pages, "counted_by": counted_by, "budget_pages": items[no].get("pages"),
              "figures": figures, "tables": tables,
              "rich_visuals": bool(locked and format_field_value(locked, "rich_visuals")), "built_at": now_text()}
    (folder / f"{no:02d}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return record


def result_text(record: dict, pdf_wanted: bool) -> str:
    lines = [f"第 {record['item']} 项审阅稿：{record['docx']}",
             f"PDF：{record['pdf']}" if record["pdf"] else ("PDF 没有导出：本机 Word/WPS 不可用或导出失败" if pdf_wanted
                                                          else "没有导出 PDF（--no-pdf）"),
             deviation_line(record["pages"], record["budget_pages"]),
             density_line(record.get("figures", 0), record.get("tables", 0), record["budget_pages"],
                          bool(record.get("rich_visuals"))),
             f"计页：{record['counted_by']}",
             "审阅稿只给用户看和试排校准用，不是成品，不放进 output/；用户确认仍按 --check-item、--confirm-item。"]
    return "\n".join(lines)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="出一项中间稿的分章审阅稿（DOCX，可选 PDF），计页后和本项预算比。")
    parser.add_argument("project_dir", type=Path, help="项目目录（shizu-projects/ 下）。")
    parser.add_argument("--item", type=int, required=True, metavar="N", help="第 N 项评审内容。")
    parser.add_argument("--office", choices=("auto", "word", "wps"), default="auto", help="计页和导出 PDF 用的程序。")
    parser.add_argument("--no-pdf", action="store_true", help="只出 DOCX，不导出 PDF。")
    parser.add_argument("--no-count", action="store_true", help="不计页（本机没有 Word/WPS 时省得等）。")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        record = build_review(args.project_dir, args.item, office=args.office, pdf=not args.no_pdf,
                              count=not args.no_count)
    except (OSError, ValueError) as exc:
        print(f"审阅稿生成失败: {exc}", file=sys.stderr)
        return 2
    print(result_text(record, not args.no_pdf))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
