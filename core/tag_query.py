# -*- coding: utf-8 -*-
"""标签条件解析与筛选。

写法：
    /查曲 in定数>=16 and bpm>=190 and 章节=c8
    /查曲 phigros 物量>=1000 and 谱师真名=野从
    /查曲 曲师="Rock and Roll"
    /查曲 phigros or rizline

    条件之间用 and / or 连接（不分大小写），and 优先级高于 or，与 Python 一致。
    比较符两边不能有空格。引号内的内容按普通字符串处理，不参与 and/or 分割。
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
    "主线": r"^chapter(?:\d|legacy)",
    "主线曲": r"^chapter(?:\d|legacy)",
    "支线": r"^sidestory",
    "支线曲": r"^sidestory",
    "精选集": r"^chapterex",
    "ex": r"^chapterex",
    "ex精选集": r"^chapterex",
}

_QUOTE_PAIRS = {'"': '"', "'": "'", "“": "”", "‘": "’"}


_QUERY_RANGE_RE = re.compile(
    r"^(-?\d+(?:\.\d+)?)\s*[~～\-－—–至到]\s*(-?\d+(?:\.\d+)?)$"
)


def _parse_query_range(text):
    """解析查询里的区间写法：16.1~16.5 / 16.1-16.5 / 16.1～16.5 等，返回 (lo, hi)"""
    m = _QUERY_RANGE_RE.match(str(text or "").strip())
    if not m:
        return None
    lo, hi = float(m.group(1)), float(m.group(2))
    return (lo, hi) if lo <= hi else (hi, lo)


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


def _tokenize_logic(raw):
    """按引号保护后的 and/or 切分，返回 (tokens, errors)。"""
    tokens = []
    errors = []
    buf = []
    quote = None
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if quote is not None:
            buf.append(ch)
            if ch == "\\" and quote in ('"', "'") and i + 1 < n:
                buf.append(raw[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in _QUOTE_PAIRS:
            close = _QUOTE_PAIRS[ch]
            can_open = True
            if ch == "'":
                can_open = (
                    raw.find("'", i + 1) != -1
                    and (i == 0 or raw[i - 1].isspace() or raw[i - 1] in "=~<>!")
                )
            if can_open:
                quote = close
                buf.append(ch)
                i += 1
                continue
        if ch.isspace():
            j = i
            while j < n and raw[j].isspace():
                j += 1
            k = j
            while k < n and raw[k].isalpha():
                k += 1
            word = raw[j:k].lower()
            if word in ("and", "or") and (k == n or raw[k].isspace()):
                seg = "".join(buf).strip()
                if seg:
                    tokens.append(("seg", seg))
                tokens.append(("op", word))
                buf = []
                i = k
                continue
        buf.append(ch)
        i += 1
    if quote is not None:
        errors.append("引号没有闭合")
    seg = "".join(buf).strip()
    if seg:
        tokens.append(("seg", seg))
    return tokens, errors


def _strip_quotes(text):
    s = (text or "").strip()
    if len(s) >= 2 and s[0] in _QUOTE_PAIRS and s[-1] == _QUOTE_PAIRS[s[0]]:
        inner = s[1:-1]
        if s[0] in ('"', "'"):
            out = []
            i = 0
            while i < len(inner):
                if inner[i] == "\\" and i + 1 < len(inner):
                    out.append(inner[i + 1])
                    i += 2
                else:
                    out.append(inner[i])
                    i += 1
            return "".join(out)
        return inner
    return s


class _QueryParser:
    def __init__(self, tokens, result):
        self.tokens = tokens
        self.pos = 0
        self.result = result

    def _error(self, msg):
        self.result["errors"].append(msg)

    def _peek_op(self, op):
        if self.pos >= len(self.tokens):
            return False
        kind, value = self.tokens[self.pos]
        return kind == "op" and value == op

    def parse(self):
        if not self.tokens:
            return None
        node = self._parse_or()
        if self.pos < len(self.tokens):
            self._error("条件写法有误")
        return node

    def _parse_or(self):
        node = self._parse_and()
        while self._peek_op("or"):
            self.pos += 1
            right = self._parse_and()
            if node is None or right is None:
                node = None
            else:
                node = {"op": "or", "left": node, "right": right}
        return node

    def _parse_and(self):
        node = self._parse_atom()
        while self._peek_op("and"):
            self.pos += 1
            right = self._parse_atom()
            if node is None or right is None:
                node = None
            else:
                node = {"op": "and", "left": node, "right": right}
        return node

    def _parse_atom(self):
        if self.pos >= len(self.tokens):
            self._error("and/or 后缺少条件")
            return None
        kind, value = self.tokens[self.pos]
        if kind != "seg":
            self._error("and/or 后缺少条件")
            self.pos += 1
            return None
        self.pos += 1
        return self._parse_segment(value)

    def _parse_segment(self, part):
        part = part.strip()
        if not part:
            self._error("看不懂「」")
            return None

        bank_nodes = []
        tokens = part.split()
        while len(tokens) > 1 and BANK_KEYWORDS.get(norm_key(tokens[0])):
            bank_nodes.append(self._bank(BANK_KEYWORDS[norm_key(tokens[0])]))
            tokens.pop(0)
        part = " ".join(tokens)

        node = self._parse_leaf(part)
        if node is None:
            return None
        for bank_node in reversed(bank_nodes):
            node = {"op": "and", "left": bank_node, "right": node}
        return node

    def _bank(self, bank):
        if bank not in self.result["banks"]:
            self.result["banks"].append(bank)
        self.result["is_tag"] = True
        return {"kind": "bank", "bank": bank}

    def _parse_leaf(self, part):
        part = part.strip()
        if not part:
            self._error("看不懂「」")
            return None

        bank = BANK_KEYWORDS.get(norm_key(part))
        if bank:
            return self._bank(bank)

        m = _COND_RE.match(part)
        if not m:
            # 裸写的章节别名或统称：c9 / 凌日潮汐 / 主线
            chapter_def = resolve_field("章节")
            chapter_hit = resolve_chapter(part) or _CHAPTER_PATTERNS.get(norm_key(part))
            if chapter_def is not None and chapter_hit:
                cond = {
                    "field": chapter_def,
                    "op": "=",
                    "value": norm_text(part),
                    "raw": part,
                    "text": f"章节={part}",
                }
                self.result["conds"].append(cond)
                self.result["is_tag"] = True
                return {"kind": "cond", "cond": cond}

            # 裸写的难度名：AT / 有AT → 有该难度谱面
            d = _parse_diff_word(part)
            if d:
                cond = {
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
                }
                self.result["conds"].append(cond)
                self.result["is_tag"] = True
                return {"kind": "cond", "cond": cond}

            self._error(f"看不懂「{part}」")
            return None

        raw_field, op, raw_value = m.group(1), m.group(2), m.group(3)
        if raw_field != raw_field.strip() or raw_value != raw_value.strip():
            self._error(f"「{part}」比较符两边不能有空格")
            return None

        fdef = resolve_field(raw_field)
        if fdef is None:
            k = norm_key(raw_field)
            hints = [f["name"] for f in FIELDS if f["name"].endswith(k) and f["name"] != k]
            if hints:
                shown = "、".join(hints[:6])
                self._error(f"没有「{raw_field}」这个字段，要带难度前缀：{shown}…")
            else:
                self._error(f"没有「{raw_field}」这个字段")
            return None

        value_text = _strip_quotes(raw_value)
        if not value_text.strip():
            self._error(f"「{part}」的值不能为空")
            return None

        if fdef["kind"] == "num":
            if op not in _NUM_OPS:
                self._error(f"「{fdef['name']}」是数值字段，只能用 > >= < <= = !=")
                return None
            val = value_text.strip()
            rng = _parse_query_range(val)
            if rng is not None:
                if op not in ("=", "==", "!="):
                    self._error(f"「{part}」区间只能配合 = 或 !=")
                    return None
                cond = {
                    "field": fdef,
                    "op": "==" if op in ("=", "==") else "!=",
                    "value": None,
                    "range": rng,
                    "text": part,
                }
            else:
                try:
                    threshold = float(val)
                except ValueError:
                    self._error(f"「{part}」后面的值不是数字")
                    return None
                int_part = None
                if fdef.get("int_part") and re.fullmatch(r"\d+", val):
                    int_part = int(val)
                cond = {
                    "field": fdef,
                    "op": "==" if op == "=" else op,
                    "value": threshold,
                    "text": part,
                }
                if int_part is not None and cond["op"] in ("==", "!="):
                    cond["int_part"] = int_part
        else:
            if op not in _TEXT_OPS:
                self._error(f"「{fdef['name']}」是文本字段，只能用 = == != ~")
                return None
            cond = {
                "field": fdef,
                "op": op,
                "value": norm_text(value_text),
                "raw": value_text,
                "text": part,
            }

        self.result["conds"].append(cond)
        self.result["is_tag"] = True
        return {"kind": "cond", "cond": cond}


def parse_tag_query(text):
    """把 /查曲 后面的参数解析成条件。

    返回 {"banks": [...], "conds": [...], "errors": [...], "is_tag": bool,
          "expr": 条件树, "display": 原始文本}
    is_tag 为 False 时说明这串东西不像标签条件，调用方按曲名搜索处理。
    """
    raw = (text or "").strip()
    result = {
        "banks": [],
        "conds": [],
        "errors": [],
        "is_tag": False,
        "expr": None,
        "display": raw,
    }
    if not raw:
        return result

    tokens, token_errors = _tokenize_logic(raw)
    result["errors"].extend(token_errors)
    if tokens:
        parser = _QueryParser(tokens, result)
        result["expr"] = parser.parse()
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
            if target.endswith("-"):
                hit = have.startswith(target)
            else:
                hit = have == target
            if op == "!=":
                return not hit
            if op == "=" or op == "==":
                return hit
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
    raw = fdef["get"](song)
    if fdef.get("multi") or isinstance(raw, (list, tuple)):
        values = raw or []
        values = [v for v in values if v is not None and str(v).strip() != ""]
        if not values:
            return False
        if cond["op"] == "!=":
            # 多值字段的 != 按整条算：没有任何一项等于该值才命中
            # （不能直接拿 != 的 cond 再套 not any，_hit_single 里已经反过一次了）
            pos = dict(cond)
            pos["op"] = "=="
            return not any(_hit_single(v, pos) for v in values)
        return any(_hit_single(v, cond) for v in values)
    return _hit_single(raw, cond)


def _hit_single(value, cond):
    fdef = cond["field"]

    if fdef["kind"] == "hasdiff":
        hit = bool(value)
        return (not hit) if cond["op"] == "!=" else hit

    if value is None or str(value).strip() == "":
        return False

    if fdef["kind"] == "num":
        span = _to_span(value)
        if span is None:
            return False
        lo, hi = span
        op = cond["op"]
        rng = cond.get("range")
        if rng is not None:
            qlo, qhi = rng
            inside = lo <= qhi and hi >= qlo
            return inside if op == "==" else not inside
        if cond.get("int_part") is not None:
            # 定数=16 按大数字算：任意难度定数取整后等于 16
            n = cond["int_part"]
            inside = int(lo) <= n <= int(hi)
            return inside if op == "==" else not inside
        threshold = cond["value"]
        if op in (">", ">="):
            return _OPS[op](hi, threshold)
        if op in ("<", "<="):
            return _OPS[op](lo, threshold)
        inside = lo <= threshold <= hi
        return inside if op == "==" else not inside

    value_text = str(value)
    return _hit_one(value_text, cond)


def _eval_expr(song, node):
    if not node:
        return False
    kind = node.get("kind")
    if kind == "cond":
        return _hit(song, node["cond"])
    if kind == "bank":
        return song.get("bank") == node["bank"]
    op = node.get("op")
    if op == "and":
        return _eval_expr(song, node["left"]) and _eval_expr(song, node["right"])
    if op == "or":
        return _eval_expr(song, node["left"]) or _eval_expr(song, node["right"])
    return False


def filter_songs(songs, parsed):
    """按解析结果筛曲目：支持 and/or 条件树。"""
    expr = parsed.get("expr")
    if expr is not None:
        return [song for song in songs if _eval_expr(song, expr)]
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
    display = parsed.get("display")
    if display:
        return display
    bits = list(parsed.get("banks") or [])
    bits.extend(c["text"] for c in parsed.get("conds") or [])
    return " and ".join(bits)
