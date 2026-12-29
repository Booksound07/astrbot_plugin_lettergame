# -*- coding: utf-8 -*-
"""内置题库导入：速查表 / 曲目信息表都能读，合并式写入（只补缺，不覆盖）。"""

import copy
import json
import re
import unicodedata

from .paths import BANK_DIR, ALIAS_DIR, safe_mkdir
from .excel_parser import parse_excel
from . import bank_sync


def _norm(text):
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"\s+", "", s)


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


def _read_rows(xlsx_path):
    """读 xlsx 第一个 sheet，返回 [dict(表头->值), ...]；空单元格不写入"""
    import zipfile
    import xml.etree.ElementTree as ET
    from .song_tags import _sheet_files

    NS = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(xlsx_path) as z:
        shared = []
        try:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("a:si", NS):
                shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        except KeyError:
            pass
        sheets = _sheet_files(z)
        if not sheets:
            raise ValueError("工作簿里找不到工作表")
        root = ET.fromstring(z.read(sheets[0][1]))
        rows = []
        for r in root.findall(".//a:row", NS):
            cells = {}
            last_col = 0
            for c in r.findall("a:c", NS):
                col = _col_num(c.attrib.get("r", ""))
                if col is None:
                    col = last_col + 1
                last_col = col
                t = c.attrib.get("t")
                v = c.find("a:v", NS)
                txt = v.text if v is not None else ""
                if t == "s":
                    text = shared[int(txt)] if txt else ""
                elif t == "inlineStr":
                    text = "".join(x.text or "" for x in c.iter() if x.tag.endswith("}t"))
                else:
                    text = txt or ""
                if text is not None and str(text).strip():
                    cells[col] = str(text)
            rows.append(cells)
    if not rows:
        return [], []
    header = {}
    for col, text in rows[0].items():
        h = str(text).strip()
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


def _col(rec, name):
    if name in rec:
        return rec[name]
    target = _norm(name)
    for k, v in rec.items():
        if _norm(k) == target:
            return v
    return ""


def _parse_standard(raw):
    s = str(raw or "").strip().lower()
    return s in {"1", "1.0", "true", "是", "y", "yes"}


def _detect(headers):
    """返回 (has_standard, has_info)：两个特征可以同时存在"""
    hs = {_norm(h) for h in headers if h}
    has_standard = ("是否是标准曲名" in hs) or ("标准曲名" in hs)
    has_info = "曲名" in hs and (
        any(h in hs for h in ("曲师名义", "画师名义", "章节", "bpm"))
        or any(k.endswith("定数") for k in hs)
    )
    return has_standard, has_info


def parse_bank_upload(xlsx_path):
    """解析上传的 Excel，返回 {"kind", "songs", "translations", "has_standard", "has_info"}

    表里可以同时有速查表的列（是否是标准曲名、别名）和信息表的列（曲师名义、章节、定数…），
    两边都认，缺哪边就只用另一边。
    """
    headers, rows = _read_rows(xlsx_path)
    if not rows:
        raise ValueError("表格里没有内容")
    hs = {_norm(h) for h in headers if h}
    if "曲名" not in hs:
        raise ValueError("缺少「曲名」列")
    has_standard, has_info = _detect(headers)
    if not has_standard and not has_info:
        raise ValueError("表头对不上：既没有「是否是标准曲名」列，也没有信息表的列（曲师名义、章节、定数等）")

    standard_col = "是否是标准曲名" if "是否是标准曲名" in hs else "标准曲名"
    builder = None
    if has_info:
        from .song_tags import build_tags
        builder = build_tags

    songs = []
    translations = {}
    seen = set()
    for rec in rows:
        title = str(_col(rec, "曲名") or "").strip()
        if not title:
            continue
        key = _norm(title)
        if key in seen:
            continue
        seen.add(key)

        item = {"title": title}
        if has_standard:
            item["is_standard"] = _parse_standard(_col(rec, standard_col))
        else:
            item["is_standard"] = True
        if builder is not None:
            item.update(builder(rec))
        songs.append(item)

        pieces = []
        alias_text = str(_col(rec, "别名") or "").strip()
        if alias_text:
            pieces += [x.strip() for x in re.split(r"[，,]", alias_text) if x.strip()]
        if has_info:
            tr = str(_col(rec, "翻译") or "").strip()
            if tr and _norm(tr) != key:
                pieces.append(tr)
        pieces = [x for x in dict.fromkeys(pieces) if x]
        if pieces:
            translations[title] = pieces

    if has_standard and has_info:
        kind = "速查表+信息表"
    elif has_info:
        kind = "信息表"
    else:
        kind = "速查表"
    return {"kind": kind, "songs": songs, "translations": translations,
            "has_standard": has_standard, "has_info": has_info}


def _title_key(title):
    return bank_sync.loose_key(title)


def merge_bank_upload(name: str, parsed: dict) -> dict:
    """把解析结果合并进目标内置题库，返回要写的数据与统计（不落盘）"""
    songs_file = BANK_DIR / name / "songs.json"
    existing = []
    if songs_file.exists():
        try:
            with open(songs_file, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            existing = []
    if not isinstance(existing, list):
        existing = []

    merged = copy.deepcopy(existing)
    incoming = copy.deepcopy(parsed.get("songs") or [])

    # 纯信息表没有「是否是标准曲名」列，已有题库时对不上的行不新增，只在报告里列出来
    ignored = []
    if not parsed.get("has_standard", True) and existing:
        known = {bank_sync.loose_key(s.get("title")) for s in existing if isinstance(s, dict)}
        kept = []
        for inc in incoming:
            if bank_sync.loose_key(inc.get("title")) in known:
                kept.append(inc)
            else:
                ignored.append(inc.get("title"))
        incoming = kept

    # 带标准列的表：标准标记以表为准更新；纯信息表的行不改标记
    flags_changed = 0
    if parsed.get("has_standard", False):
        by_key = {}
        for s in merged:
            if isinstance(s, dict):
                by_key.setdefault(bank_sync.loose_key(s.get("title")), s)
        for inc in incoming:
            cur = by_key.get(bank_sync.loose_key(inc.get("title")))
            if cur is None or "is_standard" not in inc:
                continue
            want = bool(inc["is_standard"])
            if bool(cur.get("is_standard", True)) != want:
                cur["is_standard"] = want
                flags_changed += 1

    has_std = parsed.get("has_standard", False)
    stats = bank_sync.merge_songs(merged, incoming)
    stats["ignored"] = ignored
    if has_std:
        # 新追加的条目已经带了 is_standard；老条目里刚被改成标准的，如果此前没补过字段，这里再补一遍
        stats["flags_changed"] = flags_changed

    # 速查表带 is_standard：同名曲只在原条目缺这个字段时才补
    if parsed.get("kind") == "速查表":
        by_key = {_title_key(s.get("title")): s for s in merged if isinstance(s, dict)}
        for inc in incoming:
            cur = by_key.get(_title_key(inc.get("title")))
            if cur is not None and "is_standard" not in cur and "is_standard" in inc:
                cur["is_standard"] = inc["is_standard"]

    # 翻译/别名：只补没有的，撞别曲的名就跳过
    alias_file = ALIAS_DIR / f"{name.lower()}.json"
    aliases = {}
    if alias_file.exists():
        try:
            with open(alias_file, "r", encoding="utf-8") as f:
                aliases = json.load(f)
        except Exception:
            aliases = {}
    if not isinstance(aliases, dict):
        aliases = {}

    title_by_key = {_title_key(s.get("title")): s.get("title") for s in merged if isinstance(s, dict) if s.get("is_standard", True)}
    owner = {}
    for t, lst in aliases.items():
        for a in lst or []:
            owner.setdefault(_norm(a), t)

    alias_added = 0
    for raw_title, pieces in (parsed.get("translations") or {}).items():
        title = title_by_key.get(_title_key(raw_title))
        if not title:
            continue
        have = aliases.setdefault(title, [])
        for piece in pieces:
            k = _norm(piece)
            if not k or k == _norm(title):
                continue
            if any(_norm(a) == k for a in have):
                continue
            o = owner.get(k)
            if o and o != title:
                continue
            if k in title_by_key and title_by_key[k] != title:
                continue
            have.append(piece)
            owner[k] = title
            alias_added += 1

    return {
        "songs": merged,
        "aliases": aliases,
        "alias_added": alias_added,
        "summary": stats,
    }
