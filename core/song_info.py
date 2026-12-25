from .alias_manager import get_aliases
from .custom_bank_manager import get_all_custom_aliases_for_song

async def show_song_info(event, song, user_id: str = None):
    info = []
    info.append(f"曲名：{song.get('title','')}")
    info.append(f"格式码：{song.get('format_code','')}")

    # 元数据信息
    if song.get("duration"):
        try:
            sec = float(song["duration"])
            mm, ss = divmod(int(round(sec)), 60)
            info.append(f"时长：{mm}:{ss:02d}（{sec:g} 秒）")
        except (TypeError, ValueError):
            info.append(f"时长：{song['duration']}")
    if song.get("bpm"):
        info.append(f"BPM：{song['bpm']}")
    if song.get("artist"):
        info.append(f"曲师：{song['artist']}")
    illustrator = song.get("illustrator")
    if illustrator:
        real = song.get("illustrator_real")
        tail = f"（{real}）" if real and real != illustrator else ""
        info.append(f"画师：{illustrator}{tail}")
    if song.get("chapter"):
        info.append(f"章节：{song['chapter']}")
    if song.get("version"):
        info.append(f"添加版本：{song['version']}")
    if song.get("date"):
        info.append(f"更新日期：{song['date']}")
    if song.get("package"):
        info.append(f"曲包：{song['package']}")

    # 谱师：按难度展开，带上真名、定数、物量
    charter = song.get("charter")
    diff = song.get("diff") if isinstance(song.get("diff"), dict) else {}
    if isinstance(charter, dict) and charter:
        lines = []
        for d in ("EZ", "HD", "IN", "AT", "LY", "SP"):
            name = charter.get(d)
            if not name:
                continue
            sub = diff.get(d) or {}
            head = name
            real = sub.get("charter_real")
            if real and real != name:
                head += f"（真名 {real}）"
            tail = []
            if sub.get("lvl") is not None:
                tail.append(f"定数 {sub['lvl']:g}")
            if sub.get("notes") is not None:
                tail.append(f"{sub['notes']} 物量")
            line = f"  {d} {head}"
            if tail:
                line += " · " + " / ".join(tail)
            lines.append(line)
        if lines:
            info.append("谱师：")
            info.extend(lines)
    elif charter:
        info.append(f"谱师：{charter}")

    extra = song.get("extra")
    if isinstance(extra, dict):
        if extra.get("relation"):
            info.append(f"曲目关系：{extra['relation']}")
        if extra.get("competition"):
            info.append(f"参赛情况：{extra['competition']}")

    bank = song.get("bank", "")

    # 判断是否为自定义题库
    if bank.startswith("custom_"):
        # 自定义题库：只显示自定义别名
        custom_aliases = []
        if user_id:
            custom_aliases = get_all_custom_aliases_for_song(user_id, song["title"])
            custom_aliases = list(dict.fromkeys(custom_aliases))
        if custom_aliases:
            info.append("自定义题库已有别名：")
            for i, alias in enumerate(custom_aliases, 1):
                info.append(f"  {i}. {alias}")
        else:
            info.append("自定义题库已有别名：无")
    else:
        # 默认题库：显示默认别名
        default_aliases = get_aliases(bank, song["title"])
        default_aliases = list(dict.fromkeys(default_aliases))
        if default_aliases:
            info.append("已有别名：")
            for i, alias in enumerate(default_aliases, 1):
                info.append(f"  {i}. {alias}")
        else:
            info.append("已有别名：无")

        # 如果用户有自定义别名，也显示（针对默认题库中的同名曲）
        if user_id:
            custom_aliases = get_all_custom_aliases_for_song(user_id, song["title"])
            custom_aliases = list(dict.fromkeys(custom_aliases))
            if custom_aliases:
                info.append("自定义题库已有别名：")
                for i, alias in enumerate(custom_aliases, 1):
                    info.append(f"  {i}. {alias}")

    await event.send(event.plain_result("\n".join(info)))