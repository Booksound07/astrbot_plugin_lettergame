# -*- coding: utf-8 -*-
"""内置题库与插件目录题库的差异检测、合并补全，以及启动同步的确认状态。

- 只补「缺」，不覆盖已有值（fill_missing）
- 取消同步后，记录本次插件版本号，直到下次版本变化前不再询问
"""

import json
import re

from .paths import BANK_DIR, BUNDLED_BANK_DIR, PLUGIN_DATA_DIR, safe_mkdir

STATE_FILE = PLUGIN_DATA_DIR / "bank_sync_state.json"
PENDING_FILE = PLUGIN_DATA_DIR / "bank_sync_pending.json"
META_FILE = __import__("pathlib").Path(__file__).resolve().parent.parent / "metadata.yaml"

_SKIP = ("title", "is_standard")


def _empty(v):
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (dict, list, tuple, set)):
        return len(v) == 0
    return False


def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    try:
        safe_mkdir(path.parent)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def plugin_version():
    try:
        text = META_FILE.read_text(encoding="utf-8")
        m = re.search(r"^version:\s*[\"']?([^\"'\n]+)", text, re.M)
        if m:
            return m.group(1).strip()
    except Exception:
        pass
    return ""


def fill_missing(target: dict, source: dict, skip=_SKIP) -> list:
    """把 source 里有、target 里缺（或空）的字段补进 target，返回补上的字段名"""
    changed = []
    for k, v in source.items():
        if k in skip or _empty(v):
            continue
        cur = target.get(k)
        if isinstance(v, dict) and isinstance(cur, dict):
            sub = fill_missing(cur, v, skip=())
            if sub:
                changed.append(k)
        elif _empty(cur):
            target[k] = v
            changed.append(k)
    return changed


def _title_key(title):
    return re.sub(r"\s+", " ", str(title or "")).strip().lower()


def loose_key(title):
    """宽松标题键：NFKC、小写、去音标、去掉所有空白。

    表里写 "Random [R]"、"-Arkhei-"，库里是 "Random[R]"、"-Arkhēi-"，
    用这个键才对得上。
    """
    import unicodedata
    s = unicodedata.normalize("NFKC", str(title or "")).lower()
    s = "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", "", s)


def merge_songs(existing: list, incoming: list) -> dict:
    """合并：新曲名追加，已存在的曲只补缺失字段；非标准曲目不补。原地改 existing"""
    index = {}
    for s in existing:
        if isinstance(s, dict):
            index.setdefault(loose_key(s.get("title")), s)
    added, filled, filled_fields, skipped_non_standard = 0, 0, 0, 0
    skipped_titles = []
    touched = []
    for inc in incoming:
        if not isinstance(inc, dict):
            continue
        k = loose_key(inc.get("title"))
        if not k:
            continue
        cur = index.get(k)
        if cur is None:
            existing.append(inc)
            index[k] = inc
            added += 1
        else:
            if not cur.get("is_standard", True):
                skipped_non_standard += 1
                skipped_titles.append(cur.get("title"))
                continue
            ch = fill_missing(cur, inc)
            if ch:
                filled += 1
                filled_fields += len(ch)
                touched.append((cur.get("title"), ch))
    return {"added": added, "filled": filled, "filled_fields": filled_fields,
            "skipped_non_standard": skipped_non_standard, "skipped_titles": skipped_titles,
            "touched": touched}


def bank_missing_info(name: str) -> bool:
    """data 题库相比插件目录题库是否缺少信息（只比对两边都有的曲目）"""
    bfile = BUNDLED_BANK_DIR / name / "songs.json"
    dfile = BANK_DIR / name / "songs.json"
    if not bfile.exists():
        return False
    if not dfile.exists():
        return True
    bundled = _read_json(bfile, [])
    data = _read_json(dfile, [])
    if not isinstance(bundled, list) or not isinstance(data, list):
        return False
    by_title = {}
    for s in data:
        if isinstance(s, dict):
            by_title.setdefault(loose_key(s.get("title")), s)
    for bs in bundled:
        if not isinstance(bs, dict):
            continue
        ds = by_title.get(loose_key(bs.get("title")))
        if ds is None or not ds.get("is_standard", True):
            continue
        for k, v in bs.items():
            if k in _SKIP or _empty(v):
                continue
            cur = ds.get(k)
            if isinstance(v, dict) and isinstance(cur, dict):
                if _deep_has_missing(cur, v):
                    return True
            elif _empty(cur):
                return True
    return False


def _deep_has_missing(cur, src):
    for k, v in src.items():
        if _empty(v):
            continue
        c = cur.get(k)
        if isinstance(v, dict) and isinstance(c, dict):
            if _deep_has_missing(c, v):
                return True
        elif _empty(c):
            return True
    return False


def banks_needing_sync():
    out = []
    if not BUNDLED_BANK_DIR.is_dir():
        return out
    for d in sorted(BUNDLED_BANK_DIR.iterdir()):
        if d.is_dir() and (d / "songs.json").is_file() and bank_missing_info(d.name):
            out.append(d.name)
    return out


def is_declined():
    st = _read_json(STATE_FILE, {})
    return st.get("declined_version") == plugin_version()


def decline_for_this_version():
    _write_json(STATE_FILE, {"declined_version": plugin_version()})


def need_sync_banks():
    if is_declined():
        return []
    return banks_needing_sync()


def set_pending(banks):
    _write_json(PENDING_FILE, {"banks": list(banks), "version": plugin_version()})


def get_pending():
    p = _read_json(PENDING_FILE, None)
    if not isinstance(p, dict):
        return None
    if p.get("version") != plugin_version():
        return None
    return p


def has_pending():
    p = get_pending()
    return bool(p and p.get("banks"))


def clear_pending():
    try:
        PENDING_FILE.unlink()
    except OSError:
        pass


def sync_bank(name: str) -> dict:
    bundled = _read_json(BUNDLED_BANK_DIR / name / "songs.json", [])
    dfile = BANK_DIR / name / "songs.json"
    data = _read_json(dfile, [])
    if not isinstance(data, list) or not data:
        safe_mkdir(dfile.parent)
        _write_json(dfile, bundled)
        return {"bank": name, "copied": True, "added": len(bundled), "filled": 0, "filled_fields": 0}
    stats = merge_songs(data, [dict(s) for s in bundled if isinstance(s, dict)])
    _write_json(dfile, data)
    stats["bank"] = name
    return stats


def sync_pending_banks():
    pending = get_pending() or {}
    banks = pending.get("banks") or banks_needing_sync()
    out = []
    for b in banks:
        if bank_missing_info(b):
            out.append(sync_bank(b))
    return out
