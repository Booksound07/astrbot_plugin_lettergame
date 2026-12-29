# -*- coding: utf-8 -*-
"""带别名列的表格 xlsx -> 别名库 json（仅限 Phigros 题目的别名表；通用表格也能用）。

用法：
    把本脚本和 xlsx 放在同一个文件夹，改好下面的「配置区」直接运行即可，
    不加参数时按配置区里的文件名读取、生成；
    也可以在命令行里指定：python tools/xlsx_to_aliases.py "表.xlsx" aliases.json [--sheet 表名]

要改的东西全在下面的「配置区」里：
    EXCEL_FILE      要读的 Excel 文件名
    ALIASES_FILE    生成的别名库 json 文件名（和插件 aliases/<题库>.json 同格式）
    SHEET_NAME      要读的表名，None = 第一张表

做的事：
    1. 读 xlsx 第一张表（或用 --sheet 指定表名）
    2. 表头识别和插件里「导入别名 / 导入题库」一致：
         · 曲名列：曲名
         · 标准列：是否是标准曲名（没有这一列就把所有行都当标准曲目）
         · 别名列：别名 / alias / aliases / 别称 / 缩写
    3. 别名用全角或半角逗号拆开，去空、去重，跳过和曲名相同的项
    4. 输出和 aliases/phigros.json 一样的 {"曲名": ["别名", ...]} 结构
只用标准库，不需要装 openpyxl。
"""

import json
import os
import re
import sys
import unicodedata
import zipfile
import xml.etree.ElementTree as ET

# ======================== 配置区 ========================
EXCEL_FILE = "别名表.xlsx"
ALIASES_FILE = "aliases.json"
SHEET_NAME = None
# ========================================================

NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

TITLE_HEADERS = ("曲名",)
STANDARD_HEADERS = ("是否是标准曲名", "标准曲名")
ALIAS_HEADERS = ("别名", "alias", "aliases", "别称", "缩写")
STANDARD_TRUE = {"1", "1.0", "true", "是"}

ZERO_WIDTH = {"\u200b", "\ufeff"}

# 脚本所在目录。配置区里写相对文件名时会以这里为基准
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def resolve_path(path):
    """相对路径按脚本所在目录解析，绝对路径原样返回"""
    if os.path.isabs(path):
        return path
    return os.path.join(BASE_DIR, path)


def normalize_ws(text):
    """把所有非半角空格的空白字符统一成半角空格 U+0020"""
    out = []
    for ch in str(text):
        if ch == " ":
            out.append(ch)
        elif unicodedata.category(ch) == "Zs" or ch in ZERO_WIDTH:
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _norm(text):
    """表头比对用：NFKC + 小写 + 去掉所有空白"""
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"\s+", "", s)


def _title(text):
    """曲名统一形式：看着像空格的全换成半角空格，连续空白压成一个，去首尾"""
    return " ".join(normalize_ws(str(text or "")).split())


def split_aliases(alias_str):
    """别名以全角逗号为主，半角逗号也认，混写不会漏"""
    return [a.strip() for a in re.split(r"[，,]", str(alias_str or "")) if a.strip()]


def _sheet_files(z):
    """返回 [(表名, 对应 xml 路径), ...]"""
    try:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    except KeyError:
        return []
    relmap = {}
    for r in rels:
        rid = r.attrib.get("Id")
        target = r.attrib.get("Target", "")
        if rid:
            relmap[rid] = target
    ns_r = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    out = []
    for s in wb.findall(".//a:sheet", NS):
        name = s.attrib.get("name", "")
        rid = s.attrib.get(ns_r) or s.attrib.get("r:id", "")
        target = relmap.get(rid, "")
        if not target:
            continue
        if target.startswith("/"):
            path = target.lstrip("/")
        elif target.startswith("xl/"):
            path = target
        else:
            path = "xl/" + target
        out.append((name, path))
    return out


def _cell_text(c, shared):
    t = c.attrib.get("t")
    v = c.find("a:v", NS)
    txt = v.text if v is not None else ""
    if t == "s":
        return shared[int(txt)] if txt else ""
    if t == "inlineStr":
        return "".join(x.text or "" for x in c.iter() if x.tag.endswith("}t"))
    return txt or ""


def _col_num(ref):
    """把单元格坐标（如 B12）的列字母转成 1 开始的列号；坐标缺失返回 None。"""
    letters = []
    for ch in str(ref or ""):
        if ch.isalpha():
            letters.append(ch)
        else:
            break
    if not letters:
        return None
    value = 0
    for ch in letters:
        value = value * 26 + (ord(ch.upper()) - 64)
    return value


def _row_cells(row, shared):
    """按单元格 r 坐标读取一行；空单元格不写入。"""
    cells = {}
    last_col = 0
    for c in row.findall("a:c", NS):
        col = _col_num(c.attrib.get("r", ""))
        if col is None:
            col = last_col + 1
        last_col = col
        text = _cell_text(c, shared)
        if text is not None and str(text).strip():
            cells[col] = str(text)
    return cells


def read_sheet(xlsx_path, sheet_name=None):
    """读表，返回 [dict(表头->值), ...]，第一行当表头；空单元格不入 dict。"""
    with zipfile.ZipFile(xlsx_path) as z:
        shared = []
        try:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("a:si", NS):
                shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        except KeyError:
            pass

        sheets = _sheet_files(z)
        sheet_path = None
        if sheet_name:
            for name, path in sheets:
                if name == sheet_name:
                    sheet_path = path
                    break
            if sheet_path is None:
                raise ValueError(
                    "找不到表：%s，表名有 %s" % (sheet_name, [n for n, _ in sheets])
                )
        else:
            if not sheets:
                raise ValueError("工作簿里找不到工作表")
            sheet_path = sheets[0][1]

        root = ET.fromstring(z.read(sheet_path))
        rows = [_row_cells(r, shared) for r in root.findall(".//a:row", NS)]

    if not rows:
        return [], []
    header = {}
    for col, text in rows[0].items():
        h = normalize_ws(str(text)).strip()
        if h:
            header[col] = h
    headers = [header[col] for col in sorted(header)]
    out = []
    for row in rows[1:]:
        rec = {}
        for col, h in header.items():
            val = row.get(col)
            if val is not None and str(val).strip():
                rec[h] = val
        out.append(rec)
    return headers, out


def _col(rec, names):
    """按表头取值，容错：空白字符差异不影响匹配"""
    normed = {_norm(k): v for k, v in rec.items() if k}
    for name in names:
        key = _norm(name)
        if key in normed:
            return normed[key]
    return ""


def build_aliases(rows):
    """把表数据转成 {"曲名": ["别名", ...]}，并返回统计信息"""
    aliases = {}
    stats = {"rows": 0, "songs": 0, "aliases": 0, "skipped_non_standard": 0, "duplicates": []}
    for rec in rows:
        title = _title(_col(rec, TITLE_HEADERS))
        if not title:
            continue
        stats["rows"] += 1

        if _col(rec, STANDARD_HEADERS) != "":
            raw = str(_col(rec, STANDARD_HEADERS)).strip().lower()
            if raw not in STANDARD_TRUE:
                stats["skipped_non_standard"] += 1
                continue

        raw_alias = _col(rec, ALIAS_HEADERS)
        if not raw_alias:
            continue
        pieces = split_aliases(raw_alias)

        have = aliases.get(title)
        if have is None:
            have = aliases[title] = []
            stats["songs"] += 1
        else:
            stats["duplicates"].append(title)

        seen = {_norm(a) for a in have} | {_norm(title)}
        for piece in pieces:
            k = _norm(piece)
            if not k or k in seen:
                continue
            seen.add(k)
            have.append(piece)
            stats["aliases"] += 1

    # 没别名的曲目不入库
    aliases = {t: v for t, v in aliases.items() if v}
    return aliases, stats


def main(argv):
    args = [a for a in argv[1:]]
    sheet = SHEET_NAME
    if "--sheet" in args:
        i = args.index("--sheet")
        sheet = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    xlsx = args[0] if len(args) >= 1 else EXCEL_FILE
    out_path = args[1] if len(args) >= 2 else ALIASES_FILE
    if not xlsx or not out_path:
        print(__doc__)
        return 1
    xlsx, out_path = resolve_path(xlsx), resolve_path(out_path)
    sheet = sheet or SHEET_NAME

    headers, rows = read_sheet(xlsx, sheet_name=sheet)
    if not rows:
        print("表格里没有内容")
        return 1
    if not any(_norm(h) in {_norm(x) for x in TITLE_HEADERS} for h in headers):
        print("缺少「曲名」列，现有表头：", headers)
        return 1
    if not any(_norm(h) in {_norm(x) for x in ALIAS_HEADERS} for h in headers):
        print("缺少「别名」列（别名 / alias / aliases / 别称 / 缩写 都认），现有表头：", headers)
        return 1

    aliases, stats = build_aliases(rows)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(aliases, f, ensure_ascii=False, indent=2)

    print("读了 %d 行，%d 首有别名，共 %d 个别名 -> %s" % (stats["rows"], stats["songs"], stats["aliases"], out_path))
    if stats["skipped_non_standard"]:
        print("非标准曲目跳过 %d 行" % stats["skipped_non_standard"])
    if stats["duplicates"]:
        print("表里重名的曲目：", stats["duplicates"][:20])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
