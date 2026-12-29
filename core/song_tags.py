# -*- coding: utf-8 -*-
"""Phigros 曲目信息表的行 -> songs.json 标签字段。

这份是从 tools/xlsx_to_tags.py 抽出来给插件运行时用的，两边各自独立：
工具脚本自己保留一份，不互相 import。
"""

import datetime
import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET

NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
DIFFS = ["EZ", "HD", "IN", "AT", "LY", "SP"]
EXCEL_EPOCH = datetime.date(1899, 12, 30)


def _cell_text(c, shared):
    t = c.attrib.get("t")
    v = c.find("a:v", NS)
    txt = v.text if v is not None else ""
    if t == "s":
        return shared[int(txt)] if txt else ""
    if t == "inlineStr":
        return "".join(x.text or "" for x in c.iter() if x.tag.endswith("}t"))
    return txt or ""


DEFAULT_SHEET_NAME = "全曲信息表"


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


def read_sheet(xlsx_path, sheet_index=1, sheet_name=None):
    """读表，返回 [dict(表头->值), ...]；空单元格不入 dict。

    sheet_name 给了就按表名找；没给就按第 sheet_index 张表，找不到就报错。
    """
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
                    "找不到表「%s」，这个文件里的表有：%s"
                    % (sheet_name, [n for n, _ in sheets])
                )
        else:
            if sheet_index < 1 or sheet_index > len(sheets):
                raise ValueError(
                    "找不到第 %s 张表，这个文件里的表有：%s"
                    % (sheet_index, [n for n, _ in sheets])
                )
            sheet_path = sheets[sheet_index - 1][1]
        root = ET.fromstring(z.read(sheet_path))
        rows = [_row_cells(r, shared) for r in root.findall(".//a:row", NS)]
    if not rows:
        return []
    header = {}
    for col, text in rows[0].items():
        h = str(text).strip()
        if h:
            header[col] = h
    out = []
    for row in rows[1:]:
        rec = {}
        for col, h in header.items():
            val = row.get(col)
            if val is not None and str(val).strip():
                rec[h] = val
        out.append(rec)
    return out

def _norm(text):
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"\s+", "", s)


def _num(text, as_int=False):
    t = str(text or "").strip()
    if not t:
        return None
    try:
        f = float(t)
    except ValueError:
        return None
    return int(round(f)) if as_int else f


def _date(text):
    t = str(text or "").strip()
    if not t:
        return ""
    try:
        serial = int(float(t))
    except ValueError:
        return t
    return (EXCEL_EPOCH + datetime.timedelta(days=serial)).isoformat()


def _col(rec, name, suffix_check=False):
    """按表头取值，容错：表头里可能有半角/全角空格差异"""
    if name in rec:
        return rec[name]
    target = _norm(name)
    for k, v in rec.items():
        if _norm(k) == target:
            return v
    return ""


def build_tags(row):
    """把一行表数据转成要写进 songs.json 的字段"""
    tags = {}
    artist = _col(row, "曲师名义").strip()
    if artist:
        tags["artist"] = artist
    illustrator = _col(row, "画师名义").strip()
    if illustrator:
        tags["illustrator"] = illustrator
    illustrator_real = _col(row, "画师").strip()
    if illustrator_real:
        tags["illustrator_real"] = illustrator_real

    bpm = _col(row, "BPM").strip()
    if bpm:
        tags["bpm"] = bpm
    duration = _num(_col(row, "时长"))
    if duration is not None:
        tags["duration"] = round(duration, 2)
    chapter = _col(row, "章节").strip()
    if chapter:
        tags["chapter"] = chapter
    version = _col(row, "添加版本").strip()
    if version:
        tags["version"] = version
    date = _date(_col(row, "更新日期"))
    if date:
        tags["date"] = date

    charter = {}
    diffs = {}
    for d in DIFFS:
        name = _col(row, f"{d} 谱师名义").strip()
        if name:
            charter[d] = name
        sub = {
            "charter_real": _col(row, f"{d} 谱师").strip() or None,
            "lvl": _num(_col(row, f"{d} 定数")),
            "notes": _num(_col(row, f"{d} 物量"), as_int=True),
            "tap": _num(_col(row, f"{d} 蓝键数"), as_int=True),
            "drag": _num(_col(row, f"{d} 黄键数"), as_int=True),
            "hold": _num(_col(row, f"{d} 长条数"), as_int=True),
            "flick": _num(_col(row, f"{d} 红键数"), as_int=True),
            "line": _num(_col(row, f"{d} 判定线数"), as_int=True),
            "noise": _num(_col(row, f"{d} 噪域数量"), as_int=True),
        }
        if any(v is not None for v in sub.values()):
            diffs[d] = sub
    if charter:
        tags["charter"] = charter
    if diffs:
        tags["diff"] = diffs

    extra = {
        "id": _col(row, "键名").strip(),
        "relation": _col(row, "曲目关系").strip(),
        "competition": _col(row, "参赛情况").strip(),
    }
    if any(extra.values()):
        tags["extra"] = extra
    return tags
