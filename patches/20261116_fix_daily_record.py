"""
修复：每日挑战记录不落盘，导致同一个群同一天能反复开 /daily

根因
----
main.py 用 `from .core.daily_manager import daily_record` 拿到的是模块最初那个
空 dict 的引用；load_daily_record() 里做了 `global daily_record` 并重新绑定成
从文件读出来的新对象。于是 main.py 读写的永远是那个旧 dict，而
save_daily_record() 落盘的是模块里的新 dict —— 两边彻底脱节：
  1. 判断"今天开过没有"永远查不到记录
  2. 写进去的记录永远不落盘，插件一重载就全丢
表现就是 daily_record.json 长期停在某条旧数据、文件时间却在变。

修法
----
daily_manager 提供 get_daily_record / set_daily_record（内部按需读模块全局，
不受重绑定影响），main.py 不再直接持有 daily_record 这个 dict。

用法
----
    python 20261116_fix_daily_record.py [插件根目录]
不给参数时按默认路径处理 E 盘源目录，并同步到 AstrBot 的 data/plugins。
重复执行安全（幂等），已修过会直接跳过。
"""

import re
import sys
import shutil
from pathlib import Path

DEFAULT_SRC = Path(r"E:\astrbot插件\开字母插件\astrbot_plugin_lettergame")
DEPLOYED = Path.home() / ".astrbot" / "data" / "plugins" / "astrbot_plugin_lettergame"

OLD_IMPORT = "from .core.daily_manager import daily_record, save_daily_record, load_daily_record"
NEW_IMPORT = (
    "from .core.daily_manager import (\n"
    "    save_daily_record,\n"
    "    load_daily_record,\n"
    "    get_daily_record,\n"
    "    set_daily_record,\n"
    ")"
)

OLD_CHECK = (
    "        daily_key = f\"{group_id_str}_{target_bank}\"\n"
    "        if daily_record.get(daily_key) == today_str:"
)
NEW_CHECK = (
    "        if get_daily_record(group_id_str, target_bank) == today_str:"
)

OLD_WRITE = "        daily_record[daily_key] = today_str"
NEW_WRITE = "        set_daily_record(group_id_str, target_bank, today_str)"


def patch_main(path: Path) -> str:
    src = path.read_text(encoding="utf-8")

    if "get_daily_record" in src and OLD_IMPORT not in src and OLD_CHECK not in src:
        return "已是最新，跳过"

    changed = []

    if OLD_IMPORT in src:
        src = src.replace(OLD_IMPORT, NEW_IMPORT, 1)
        changed.append("import")

    if OLD_CHECK in src:
        src = src.replace(OLD_CHECK, NEW_CHECK, 1)
        changed.append("daily 判定")

    if OLD_WRITE in src:
        src = src.replace(OLD_WRITE, NEW_WRITE, 1)
        changed.append("daily 写入")

    # 兜底：万一换行风格不同，按单行再试一次
    if "daily_record.get(daily_key) == today_str" in src:
        src = src.replace(
            "daily_record.get(daily_key) == today_str",
            "get_daily_record(group_id_str, target_bank) == today_str"
        )
        changed.append("daily 判定(行内)")

    if "daily_record[daily_key] = today_str" in src:
        src = src.replace(
            "daily_record[daily_key] = today_str",
            "set_daily_record(group_id_str, target_bank, today_str)"
        )
        changed.append("daily 写入(行内)")

    # 还有没有裸的 daily_record 引用（save_/load_/get_/set_ 这些函数名不算）
    leftover = re.search(r"(?<![A-Za-z_])daily_record(?!\w)", src)
    if leftover:
        return "警告：main.py 里仍然直接引用了 daily_record，请人工检查"

    path.write_text(src, encoding="utf-8")
    return "已修改：" + "、".join(changed)


def main():
    src_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SRC

    print(f"源目录：{src_dir}")
    print("main.py ->", patch_main(src_dir / "main.py"))

    if src_dir != DEPLOYED:
        for rel in ("main.py", Path("core") / "daily_manager.py"):
            s = src_dir / rel
            d = DEPLOYED / rel
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d)
            print(f"同步到部署目录：{rel}")
        print("部署目录 main.py ->", patch_main(DEPLOYED / "main.py"))


if __name__ == "__main__":
    main()
