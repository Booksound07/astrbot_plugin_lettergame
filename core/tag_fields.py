# -*- coding: utf-8 -*-
"""标签字段注册表：字段名、别名、类型、作用域都集中在这里，改字段只动这个文件。

三种类型：
    text    文本，支持 = != ~（包含）
    num     数值，支持 > >= < <= == !=；越空值直接不算命中
    chapter 章节，文本，另外走章节别名表，c8 / 凌日潮汐 / Transit Tide 都认

作用域 scope：
    common   各游戏题库通用（目前只有曲师、BPM）
    phigros  Phigros 私有：谱师、定数、物量、键型数、判定线、噪域、画师、章节、版本、日期、时长、关系、参赛
"""

import re
import unicodedata

DIFF_ORDER = ["EZ", "HD", "IN", "AT", "LY", "SP"]

# 题库关键词：输入这些词就是限定查哪个题库
BANK_KEYWORDS = {
    "phigros": "phigros",
    "phi": "phigros",
    "肥鸽肉丝": "phigros",
    "菲格罗斯": "phigros",
    "rizline": "rizline",
    "riz": "rizline",
    "milthm": "milthm",
    "雨丝": "milthm",
    "orzmic": "orzmic",
}


def norm_key(text) -> str:
    """字段名比对用的归一化：全角转半角、小写、去空格"""
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"\s+", "", s)


def norm_text(text) -> str:
    """值比对用：全角转半角、小写、合并空白"""
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"\s+", " ", s).strip()


def _diff(song, d):
    node = song.get("diff")
    if isinstance(node, dict):
        sub = node.get(d)
        if isinstance(sub, dict):
            return sub
    return {}


def _charter(song, d):
    node = song.get("charter")
    if isinstance(node, dict):
        return node.get(d) or ""
    if isinstance(node, str):
        return node if d == "IN" else ""
    return ""


def _charter_values(song, d):
    """单个难度的谱师：名义 + 真名都算"""
    out = []
    for v in (_charter(song, d), _diff(song, d).get("charter_real")):
        if v is not None and str(v).strip():
            out.append(str(v))
    return out


def has_diff(song, d):
    """某难度有没有谱面：有谱师名义，或者该难度下有任一字段就算有"""
    if str(_charter(song, d) or "").strip():
        return True
    sub = _diff(song, d)
    for v in sub.values():
        if v is not None and str(v).strip() != "":
            return True
    return False


def _extra(song, key):
    node = song.get("extra")
    if isinstance(node, dict):
        return node.get(key) or ""
    return song.get(key) or ""


# ============ 章节别名表：别名 -> songs.json 里的章节全名 ============
# 注意 Phigros 的 c1~c4 曲目都归在 Chapter Legacy 过去的章节 里，
# 不是收集品插件里的「主线第一章 冰封世界」，那边是剧情章节，这里是曲目归属。

_MAIN_NAMES = ["冰封世界", "废土之下", "幽蓝边界", "管道迷宫", "霓虹灯牌", "方舟蜃景", "时钟链接", "凌日潮汐", "穹顶孤舟"]
_MAIN_EN = ["Glaciaxion", "Beneath The Trash", "Mazarine's End", "Sewer Maze", "NEON LED", "Ark Mirage", "Chronnection", "Transit Tide", "Solivault"]
_CN_NUM = ["一", "二", "三", "四", "五", "六", "七", "八", "九"]

_SIDE_NAMES = ["忘忧宫", "弭刻日", "盗乐行", "无相乡"]
_SIDE_EN = ["Lotos", "Eschaton", "Operthief", "Animitta-Sabha"]

_EX_NAMES = [
    "CHUNITHM", "CYTUS II", "EGTS", "GOOD", "HyuN", "Immaculée Sekai", "KALPA", "Lanota",
    "Liminality", "Muse Dash", "OverRapid", "Paradigm：Reboot", "Rising Sun Traxx", "Rizline",
    "Rotaeno", "SHINOBI SLASH", "TAKUMI³", "WAVEAT", "maimai", "vivid/stasis", "オンゲキ",
    "姜米條", "节奏大师", "茶鸣拾贰律",
]


def _build_chapter_aliases():
    table = {}

    def add(alias, canon):
        k = norm_key(alias)
        if k and k not in table:
            table[k] = canon

    for i, name in enumerate(_MAIN_NAMES, 1):
        canon = "Chapter Legacy 过去的章节" if i <= 4 else f"Chapter {i} {name}"
        cn = _CN_NUM[i - 1]
        for a in (name, f"c{i}", f"ch{i}", f"第{i}章", f"主线{i}", f"主线{cn}", f"主线第{i}章",
                  f"主线第{cn}章", f"主线{cn}章", _MAIN_EN[i - 1]):
            add(a, canon)
        add(canon, canon)

    for i, name in enumerate(_SIDE_NAMES, 1):
        canon = f"Side Story {i} {name}"
        cn = _CN_NUM[i - 1]
        for a in (name, f"s{i}", f"支线{i}", f"支线{cn}", f"支线第{i}章", f"支线第{cn}章", f"支线{cn}章",
                  _SIDE_EN[i - 1]):
            add(a, canon)

    for a in ("极星卫", "es", "外传", "外传极星卫", "BassAreUs", "Chapter ES-极星卫"):
        add(a, "Chapter ES-极星卫")

    for a in ("legacy", "旧章", "过去的章节", "老章", "旧章节", "Chapter Legacy 过去的章节"):
        add(a, "Chapter Legacy 过去的章节")

    for a in ("单曲", "单曲集", "单曲精选集", "single", "Single Collection 单曲 精选集"):
        add(a, "Single Collection 单曲 精选集")

    for a in ("教程", "新手教程", "tutorial", "Tutorial 新手教程"):
        add(a, "Tutorial 新手教程")

    for a in ("测测你的pHi人格", "测测你的phi人格", "phi人格", "人格"):
        add(a, "测测你的pHi人格")

    for name in _EX_NAMES:
        canon = f"Chapter EX-{name} 精选集"
        for a in (name, f"ex{name}", f"ex-{name}", canon):
            add(a, canon)

    for a in ("精选集", "ex", "ex精选集", "额外章节"):
        add(a, "Chapter EX-")
    return table


CHAPTER_ALIASES = _build_chapter_aliases()


def resolve_chapter(text):
    """把用户写的章节名/别名换成 songs.json 里的章节全名，认不出返回 None"""
    k = norm_key(text)
    if not k:
        return None
    return CHAPTER_ALIASES.get(k)


# ============ 字段定义 ============
# 名 -> (中文别名列表, 类型, 作用域, 取值函数)

_BASE_DEFS = [
    ("artist", ["曲师", "曲师名义", "artist", "composer"], "text", "common",
     lambda s: s.get("artist")),
    ("bpm", ["bpm", "速度"], "num", "common",
     lambda s: s.get("bpm")),
    ("illustrator", ["画师", "画师名义", "曲绘画师", "illustrator"], "text", "phigros",
     lambda s: s.get("illustrator")),
    ("illustrator_real", ["画师真名", "真实画师", "illustratorreal"], "text", "phigros",
     lambda s: s.get("illustrator_real")),
    ("chapter", ["章节", "chapter", "曲包"], "chapter", "phigros",
     lambda s: s.get("chapter")),
    ("version", ["版本", "添加版本", "version"], "text", "phigros",
     lambda s: s.get("version")),
    ("date", ["日期", "更新日期", "date"], "text", "phigros",
     lambda s: s.get("date")),
    ("duration", ["时长", "duration"], "num", "phigros",
     lambda s: s.get("duration")),
    ("relation", ["关系", "曲目关系", "relation"], "text", "phigros",
     lambda s: _extra(s, "relation")),
    ("competition", ["参赛", "参赛情况", "competition"], "text", "phigros",
     lambda s: _extra(s, "competition")),
]

# 每难度都有的一组成员：(中文后缀, 英文别名, 类型, 取值函数(song, 难度))
_DIFF_DEFS = [
    ("谱师", ["谱师名义", "charter"], "text", _charter_values),
    ("谱师真名", ["真实谱师", "谱师real", "charterreal"], "text", lambda s, d: _diff(s, d).get("charter_real")),
    ("定数", ["lvl", "难度"], "num", lambda s, d: _diff(s, d).get("lvl")),
    ("物量", ["notes", "note"], "num", lambda s, d: _diff(s, d).get("notes")),
    ("蓝键", ["tap", "蓝键数"], "num", lambda s, d: _diff(s, d).get("tap")),
    ("黄键", ["drag", "黄键数"], "num", lambda s, d: _diff(s, d).get("drag")),
    ("长条", ["hold", "长条数"], "num", lambda s, d: _diff(s, d).get("hold")),
    ("红键", ["flick", "红键数"], "num", lambda s, d: _diff(s, d).get("flick")),
    ("判定线", ["line", "判定线数"], "num", lambda s, d: _diff(s, d).get("line")),
    ("噪域", ["noise", "噪域数量", "噪域数"], "num", lambda s, d: _diff(s, d).get("noise")),
]


def _build_fields():
    fields = []
    index = {}

    def register(fdef):
        fields.append(fdef)
        for name in fdef["names"]:
            k = norm_key(name)
            if k:
                index.setdefault(k, fdef)

    for name, aliases, kind, scope, getter in _BASE_DEFS:
        register({"name": name, "names": [name] + list(aliases), "kind": kind, "scope": scope,
                  "get": lambda s, g=getter: g(s)})

    for d in DIFF_ORDER:
        dlow = d.lower()
        for suffix, en_aliases, kind, getter in _DIFF_DEFS:
            names = [f"{d}{suffix}", f"{dlow}{suffix}"] + [f"{dlow}{a}" for a in en_aliases]
            extra = {"int_part": True} if suffix == "定数" else {}
            register({"name": f"{dlow}{suffix}", "names": names, "kind": kind, "scope": "phigros",
                      "diff": d, "get": lambda s, d=d, g=getter: g(s, d), **extra})

    # 不带难度前缀的版本：任一难度满足就算命中（定数>=16 = 有任一难度定数>=16）
    for suffix, en_aliases, kind, getter in _DIFF_DEFS:
        def _any_values(s, g=getter):
            vals = []
            for d in DIFF_ORDER:
                v = g(s, d)
                if isinstance(v, (list, tuple)):
                    vals.extend(x for x in v if x is not None and str(x).strip() != "")
                elif v is not None and str(v).strip() != "":
                    vals.append(v)
            return vals
        extra = {"int_part": True} if suffix == "定数" else {}
        register({"name": en_aliases[0], "names": [suffix] + list(en_aliases), "kind": kind,
                  "scope": "phigros", "multi": True, "get": _any_values, **extra})
    return fields, index


FIELDS, _INDEX = _build_fields()


def resolve_field(text):
    """把用户写的字段名解析成字段定义，认不出返回 None"""
    return _INDEX.get(norm_key(text))


def field_names(kind=None):
    return [f["name"] for f in FIELDS if kind is None or f["kind"] == kind]
