"""只读指定单体的清单项目名称、特征与行号。不同版本分列，不自动选材。"""
from pathlib import Path
import re
from unicodedata import normalize
from zipfile import BadZipFile


FEATURES = re.compile(r"屋面|瓦|檐|天沟|雨篷|雨棚|外墙|门窗|平开|推拉窗|防盗门|幕墙|坡道|台阶|散水|勒脚|落水管|真石漆|屋顶")


def identifier(value):
    value = normalize("NFKC", value).strip()
    value = re.sub(r"^\d+[.、\s]+(?=\S)", "", value)
    value = re.sub(r"\s+", "", value).replace("号楼", "#楼")
    return re.sub(r"[-_]*(?:\(土建\)|土建工程|土建)?(?:工程量清单|清单)?$", "", value)


def rows_for_sheet(rows, key):
    name = desc = None
    for number, row in enumerate(rows, 1):
        cells = [str(x).strip() if x is not None else "" for x in row]
        texts = [re.sub(r"\s+", "", x) for x in cells]
        # 当文件名与表内的单体名称矛盾时，不把表内内容当成该楼栋材料。
        for v in texts[:2]:
            if v.startswith(("工程名称：", "工程名称:")):
                title = identifier(v[5:])
                if title and key != title:
                    raise ValueError("表内工程名称与选定单体不一致，请人工核对")
        if "项目名称" in texts:
            name = texts.index("项目名称")
            desc = next((i for i, v in enumerate(texts) if v in ("项目特征描述", "项目特征")), None)
            continue
        if desc is None or len(cells) <= max(name, desc):
            continue
        if FEATURES.search(texts[name]) and texts[desc]:
            yield {"row": number, "name": texts[name][:60],
                   "description": " ".join(cells[desc].split())[:360]}


def records(path, key):
    if path.suffix.lower() == ".xls":
        import xlrd
        try:
            workbook = xlrd.open_workbook(str(path), on_demand=True)
        except xlrd.biffh.XLRDError as exc:
            raise ValueError("XLS格式不可读") from exc
        with workbook as book:
            for sheet in book.sheets():
                rows = (sheet.row_values(i) for i in range(sheet.nrows))
                for entry in rows_for_sheet(rows, key):
                    yield dict(sheet=sheet.name, **entry)
    else:
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            for sheet in book.worksheets:
                for entry in rows_for_sheet(sheet.values, key):
                    yield dict(sheet=sheet.title, **entry)
        finally:
            book.close()


def finishes(root, files, building, issues):
    key = identifier(building)
    if not key:
        raise ValueError("请指定完整的单体名称")
    result = []
    for item in files:
        rel = item["path"]
        if (item["role"] != "表格待核" or re.search("最高(?:投标)?限价|控制价|报价|安装", rel)
                or identifier(Path(rel).stem) != key):
            continue
        try:
            rows = list(records(root/rel, key))
        except (ImportError, OSError, ValueError, BadZipFile, KeyError, EOFError) as exc:
            issues.append(f"{rel} 未读取单体材料，{exc}")
            continue
        if rows:
            result.append({"file": rel, "rows": rows})
    if not result:
        issues.append(f"{building} 未取得可识别的同名单体清单，请查原表，不得采用邻栋材料。")
    if len(result) > 1:
        issues.append(f"{building} 有多份同名单体清单，须先查明有效版本，禁止合并套用。")
    return result
