# -*- coding: utf-8 -*-
"""标签条件解析与筛选。

写法：
    /查曲 in定数>=16 and bpm>=190 and 章节=c8
    /查曲 phigros 物量>=1000 and 谱师真名=野从

    条件之间用 and 连接（不分大小写），比较符两边不能有空格。
    单独的题库名（phigros/phi/rizline/milthm/orzmic）是限定查哪个题库。
"""

import operator
import re

from .tag_fields import (
    BANK_KEYWORDS,
    DIFF_ORDER,
    FIELDS,
    has_diff,
    norm_key,
    norm_text,
    resolve_chapter,
    resolve_field,
)

_AND_SPLIT = re.compile(r"\s+and\s+", re.I)
_COND_RE = re.compile(r"^([^<>=!~]+?)(>=|<=|==|!=|>|<|=|~)(.+)$")

_OPS = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "=": operator.eq,
    "!=": operator.ne,
}

_NUM_OPS = {">", ">=", "<", "<=", "==", "=", "!="}
_TEXT_OPS = {"=", "==", "!=", "~"}

# 章节统称：直接写 主线 / 支线 / 精选集 也能筛
_CHAPTER_PATTERNS = {
    "主线": r"^chapter\d",
    "主线曲": r"^chapter\d",
    "支线": r"^sidestory",
    "支线曲": r"^sidestory",
    "精选集": r"^chapterex",
    "ex": r"^chapterex",
    "ex精选集": r"^chapterex",
}


def _to_span(value):
    """字段值转 (下限, 上限)；单值就是 (v, v)；空值和文本返回 None。

    BPM 有一批是 "156~234" 这种区间写法，所以统一按区间看：
    大于类只比上限，小于类只比下限，等于要求落在区间里面。
    """
    text = ("" if value is None else str(value)).strip()
    if not text:
        return None
    try:
        num = float(text)
        if num != num or num in (float("inf"), float("-inf")):
            return None
        return num, num
    except ValueError:
        pass
    for sep in ("~", "至", "到"):
        if sep in text:
            left, _, right = text.partition(sep)
            try:
                lo, hi = float(left.strip()), float(right.strip())
            except ValueError:
                return None
            return (lo, hi) if lo <= hi else (hi, lo)
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)$", text)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        return (lo, hi) if lo <= hi else (hi, lo)
    return None


_DIFF_WORDS = {d.lower() for d in DIFF_ORDER}


def _parse_diff_word(text):
    """把 AT / 有AT 这种裸词解析成难度名，认不出返回 None"""
    k = norm_key(text)
    if k in _DIFF_WORDS:
        return k.upper()
    if k.startswith("有") and k[1:] in _DIFF_WORDS:
        return k[1:].upper()
    return None


def parse_tag_query(text):
    """把 /查曲 后面的参数解析成条件。

    返回 {"banks": [...], "conds": [...], "errors": [...], "is_tag": bool}
    is_tag 为 False 时说明这串东西不像标签条件，调用方按曲名搜索处理。
    """
    result = {"banks": [], "conds": [], "errors": [], "is_tag": False}
    raw = (text or "").strip()
    if not raw:
        return result

    for part in _AND_SPLIT.split(raw):
        part = part.strip()
        if not part:
            continue

        # 允许「phigros in定数>=16」这种写法：开头是题库名就先摘出来
        tokens = part.split()
        while len(tokens) > 1 and BANK_KEYWORDS.get(norm_key(tokens[0])):
            bank = BANK_KEYWORDS[norm_key(tokens[0])]
            if bank not in result["banks"]:
                result["banks"].append(bank)
            result["is_tag"] = True
            tokens.pop(0)
        part = " ".join(tokens)

        m = _COND_RE.match(part)
        if not m:
            bank = BANK_KEYWORDS.get(norm_key(part))
            if bank:
                if bank not in result["banks"]:
                    result["banks"].append(bank)
                result["is_tag"] = True
                continue

            # 裸写的章节别名或统称：c9 / 凌日潮汐 / 主线
            chapter_def = resolve_field("章节")
            chapter_hit = resolve_chapter(part) or _CHAPTER_PATTERNS.get(norm_key(part))
            if chapter_def is not None and chapter_hit:
                result["conds"].append({
                    "field": chapter_def,
                    "op": "=",
                    "value": norm_text(part),
                    "raw": part,
                    "text": f"章节={part}",
                })
                result["is_tag"] = True
                continue

            # 裸写的难度名：AT / 有AT → 有该难度谱面
            d = _parse_diff_word(part)
            if d:
                result["conds"].append({
                    "field": {
                        "name": f"{d.lower()}谱面",
                        "kind": "hasdiff",
                        "scope": "phigros",
                        "get": (lambda s, d=d: has_diff(s, d)),
                    },
                    "op": "=",
                    "value": True,
                    "raw": part,
                    "text": f"有{d}谱面",
                })
                result["is_tag"] = True
                continue

            result["errors"].append(f"看不懂「{part}」")
            continue

        raw_field, op, raw_value = m.group(1), m.group(2), m.group(3)
        if raw_field != raw_field.strip() or raw_value != raw_value.strip():
            result["errors"].append(f"「{part}」比较符两边不能有空格")
            continue

        fdef = resolve_field(raw_field)
        if fdef is None:
            # 认不出就给点提示：是不是漏了难度前缀
            k = norm_key(raw_field)
            hints = [f["name"] for f in FIELDS if f["name"].endswith(k) and f["name"] != k]
            if hints:
                shown = "、".join(hints[:6])
                result["errors"].append(f"没有「{raw_field}」这个字段，要带难度前缀：{shown}…")
            else:
                result["errors"].append(f"没有「{raw_field}」这个字段")
            continue

        value_text = raw_value.strip()
        if fdef["kind"] == "num":
            if op not in _NUM_OPS:
                result["errors"].append(f"「{fdef['name']}」是数值字段，只能用 > >= < <= =")
                continue
            try:
                threshold = float(value_text)
            except ValueError:
                result["errors"].append(f"「{part}」后面的值不是数字")
                continue
            cond = {"field": fdef, "op": "==" if op == "=" else op, "value": threshold, "text": part}
        else:
            if op not in _TEXT_OPS:
                result["errors"].append(f"「{fdef['name']}」是文本字段，只能用 = != ~")
                continue
            cond = {"field": fdef, "op": op, "value": norm_text(value_text), "raw": value_text, "text": part}

        result["conds"].append(cond)
        result["is_tag"] = True

    return result


def _hit_one(value_text, cond):
    fdef = cond["field"]
    op = cond["op"]

    if fdef["kind"] == "chapter":
        special = _CHAPTER_PATTERNS.get(norm_key(cond["raw"]))
        if special:
            hit = re.search(special, norm_key(value_text)) is not None
            return (not hit) if op == "!=" else hit
        canon = resolve_chapter(cond["raw"])
        if canon:
            target = norm_key(canon)
            have = norm_key(value_text)
            if target.endswith("-"):        # 「精选集」这种统称
                hit = have.startswith(target)
            else:
                hit = have == target
            if op == "!=":
                return not hit
            if op == "=" or op == "==":
                return hit
        # 别名认不出或者 op 是 ~ ，退回纯文本比对
        probe = norm_text(canon or cond["raw"])
        have = norm_text(value_text)
        if op == "~":
            return probe in have
        hit = probe.lower() == have.lower()
        return (not hit) if op == "!=" else hit

    if op == "~":
        return cond["value"] in norm_text(value_text)
    hit = norm_text(value_text) == cond["value"]
    return (not hit) if op == "!=" else hit


def _hit(song, cond):
    fdef = cond["field"]
    if fdef.get("multi"):
        values = fdef["get"](song) or []
        return any(_hit_single(v, cond) for v in values)
    return _hit_single(fdef["get"](song), cond)


def _hit_single(value, cond):
    fdef = cond["field"]

    if fdef["kind"] == "hasdiff":
        hit = bool(value)
        return (not hit) if cond["op"] == "!=" else hit

    if fdef["kind"] == "num":
        span = _to_span(value)
        if span is None:
            return False
        lo, hi = span
        op, threshold = cond["op"], cond["value"]
        if op in (">", ">="):
            return _OPS[op](hi, threshold)
        if op in ("<", "<="):
            return _OPS[op](lo, threshold)
        inside = lo <= threshold <= hi
        return inside if op == "==" else not inside

    value_text = "" if value is None else str(value)
    if "|" in cond["raw"] and cond["op"] in ("=", "=="):
        for alt in cond["raw"].split("|"):
            alt = alt.strip()
            if alt and _hit_one(value_text, {**cond, "raw": alt, "value": norm_text(alt)}):
                return True
        return False
    return _hit_one(value_text, cond)


def filter_songs(songs, parsed):
    """按解析结果筛曲目：题库限制 + 所有条件都要满足"""
    banks = parsed.get("banks") or []
    conds = parsed.get("conds") or []
    out = []
    for song in songs:
        if banks and song.get("bank") not in banks:
            continue
        if all(_hit(song, c) for c in conds):
            out.append(song)
    return out


def describe_conds(parsed):
    """给回显用的条件说明"""
    bits = list(parsed.get("banks") or [])
    bits.extend(c["text"] for c in parsed.get("conds") or [])
    return " and ".join(bits)
