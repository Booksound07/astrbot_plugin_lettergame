# -*- coding: utf-8 -*-
"""Phigros 曲目信息表 xlsx -> songs.json 标签 + 翻译进别名（仅限 Phigros）。

注意：列名是按 Phigros-曲目信息表 的表头写死的（曲师名义 / 画师名义 / 章节 / 定数…），
目前只支持 Phigros 的信息表。别的游戏的信息表列名不一样，直接拿来跑会认不出字段。

用法：
    把本脚本和 xlsx、songs.json 放在同一个文件夹，改好下面的「配置区」直接运行即可，
    不加参数时按配置区里的文件名读取、写入；
    也可以在命令行里指定：
        python tools/xlsx_to_tags.py "Phigros-曲目信息表 4.0.1.2.xlsx" songs.json [aliases.json] [--sheet 表名]

要改的东西全在下面的「配置区」里：
    EXCEL_FILE    要读的曲目信息表文件名
    SONGS_FILE    要写入标签的 songs.json 文件名
    ALIASES_FILE  别名库 json 文件名，填 "" 就不写翻译进别名
    SHEET_NAME    要读的表名

做的事：
    1. 读 xlsx 的「全曲信息表」那个 sheet（默认；可用 --sheet 指定别的表名）
    2. 按曲名匹配 songs.json 里的条目，把标签写进对应字段
    3. 非标准曲目（is_standard 为 False）一律不动
    4. 翻译写进别名文件里，已有或撞名就跳过
只用标准库，不需要装 openpyxl。
"""


import datetime
import json
import os
import re
import sys
import unicodedata
import zipfile
import xml.etree.ElementTree as ET

# ======================== 配置区 ========================
EXCEL_FILE = "Phigros-曲目信息表.xlsx"
SONGS_FILE = "songs.json"
ALIASES_FILE = "aliases.json"
SHEET_NAME = "全曲信息表"
# ========================================================

NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
DIFFS = ["EZ", "HD", "IN", "AT", "LY", "SP"]
EXCEL_EPOCH = datetime.date(1899, 12, 30)

# 脚本所在目录。配置区里写相对文件名时会以这里为基准
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def resolve_path(path):
    """相对路径按脚本所在目录解析，绝对路径原样返回"""
    if os.path.isabs(path):
        return path
    return os.path.join(BASE_DIR, path)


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


def merge_into_songs(rows, songs, allow_non_standard=False):
    by_title = {}
    dup = []
    for r in rows:
        key = _norm(_col(r, "曲名"))
        if key in by_title:
            dup.append(_col(r, "曲名"))
        by_title.setdefault(key, r)

    stats = {"matched": 0, "skipped_non_standard": 0, "unmatched_songs": []}
    used = set()
    for song in songs:
        title = str(song.get("title", ""))
        row = by_title.get(_norm(title))
        if row is None:
            stats["unmatched_songs"].append(title)
            continue
        if not song.get("is_standard", True) and not allow_non_standard:
            stats["skipped_non_standard"] += 1
            continue
        song.update(build_tags(row))
        used.add(_norm(title))
        stats["matched"] += 1
    stats["dup_rows"] = dup
    stats["unused_rows"] = [_col(r, "曲名") for k, r in by_title.items() if k not in used]
    return stats


def add_translations(rows, songs, alias_path):
    """把翻译写进别名文件：已有就跳过，撞到别的曲名/别名也跳过"""
    with open(alias_path, "r", encoding="utf-8") as f:
        aliases = json.load(f)

    title_by_key = {_norm(s["title"]): s["title"] for s in songs if s.get("is_standard", True)}
    alias_owner = {}
    for t, lst in aliases.items():
        for a in lst or []:
            alias_owner.setdefault(_norm(a), t)

    added, skipped, conflicts = 0, 0, []
    for r in rows:
        tr = _col(r, "翻译").strip()
        if not tr:
            continue
        key = _norm(_col(r, "曲名"))
        title = title_by_key.get(key)
        if not title:
            continue
        if _norm(tr) == _norm(title):
            skipped += 1
            continue
        have = aliases.setdefault(title, [])
        if any(_norm(a) == _norm(tr) for a in have):
            skipped += 1
            continue
        owner = alias_owner.get(_norm(tr))
        if owner and owner != title:
            conflicts.append((tr, title, owner))
            continue
        if _norm(tr) in title_by_key and title_by_key[_norm(tr)] != title:
            conflicts.append((tr, title, title_by_key[_norm(tr)]))
            continue
        have.append(tr)
        alias_owner[_norm(tr)] = title
        added += 1

    with open(alias_path, "w", encoding="utf-8") as f:
        json.dump(aliases, f, ensure_ascii=False, indent=2)
    return {"added": added, "skipped": skipped, "conflicts": conflicts}


def main(argv):
    args = list(argv[1:])
    sheet = SHEET_NAME
    if "--sheet" in args:
        i = args.index("--sheet")
        sheet = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    xlsx = args[0] if len(args) >= 1 else EXCEL_FILE
    songs_path = args[1] if len(args) >= 2 else SONGS_FILE
    alias_path = args[2] if len(args) > 2 else (ALIASES_FILE or None)
    if not xlsx or not songs_path:
        print(__doc__)
        return 1
    xlsx, songs_path = resolve_path(xlsx), resolve_path(songs_path)
    if alias_path:
        alias_path = resolve_path(alias_path)
    sheet = sheet or DEFAULT_SHEET_NAME
    rows = read_sheet(xlsx, sheet_name=sheet)
    if not rows:
        print("表格里没有内容")
        return 1

    with open(songs_path, "r", encoding="utf-8") as f:
        songs = json.load(f)
    stats = merge_into_songs(rows, songs)
    with open(songs_path, "w", encoding="utf-8") as f:
        json.dump(songs, f, ensure_ascii=False, indent=2)
    print(f"表格 {len(rows)} 行，匹配 {stats['matched']} 首，非标准跳过 {stats['skipped_non_standard']}")
    print(f"题库里对不上的 {len(stats['unmatched_songs'])} 首：{stats['unmatched_songs'][:20]}")
    print(f"表里没用上的 {len(stats['unused_rows'])} 行：{stats['unused_rows'][:20]}")
    if stats["dup_rows"]:
        print("表里重名：", stats["dup_rows"])
    if alias_path:
        r = add_translations(rows, songs, alias_path)
        print(f"翻译进别名：加 {r['added']}，跳过 {r['skipped']}，撞名 {len(r['conflicts'])}")
        for c in r["conflicts"][:20]:
            print("  撞名：", c)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
