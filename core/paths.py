from pathlib import Path
import shutil

PLUGIN_DIR = Path(__file__).resolve().parent.parent

PLUGIN_DATA_DIR = (
    Path.home()
    / ".astrbot"
    / "data"
    / "plugin_data"
    / "astrbot_plugin_lettergame"
)

# 运行期题库目录：所有读写都走这里
BANK_DIR = PLUGIN_DATA_DIR / "banks"

# 插件自带的只读题库模板，只在首次初始化时被复制
BUNDLED_BANK_DIR = PLUGIN_DIR / "banks"

ALIAS_DIR = PLUGIN_DATA_DIR / "aliases"

# shutil.rmtree 之外，任何落盘路径都必须落在 PLUGIN_DATA_DIR 里
PLUGIN_DATA_ROOT = PLUGIN_DATA_DIR.resolve()

def _warn(msg: str) -> None:
    try:
        from astrbot.api import logger
        logger.warning(msg)
    except Exception:
        import logging
        logging.getLogger("astrbot_plugin_lettergame").warning(msg)


def find_blocking_file(path) -> "Path | None":
    """从 path 往上找，第一个「存在但不是目录」的节点。Errno 20 的真凶通常是它"""
    p = Path(path)
    nodes = [p]
    nodes.extend(p.parents)
    for node in nodes:
        try:
            if node.exists() and not node.is_dir():
                return node
        except OSError:
            continue
    return None


def safe_mkdir(path) -> bool:
    """建目录，失败只告警不抛。

    放在模块顶层 mkdir 的位置用它，这样路径被文件占住时插件仍能加载，
    日志里会直接点出是谁占的，而不是一句 Not a directory 就把 import 搞崩。
    """
    p = Path(path)
    try:
        p.mkdir(parents=True, exist_ok=True)
        return True
    except OSError as e:
        blocker = find_blocking_file(p)
        hint = f"（被文件占住：{blocker}）" if blocker else ""
        _warn(f"[开字母] 创建目录失败：{p} -> {e}{hint}")
        return False



def iter_bundled_banks():
    """遍历插件自带的内置题库目录（只读）"""
    if not BUNDLED_BANK_DIR.is_dir():
        return
    for d in sorted(BUNDLED_BANK_DIR.iterdir()):
        if d.is_dir() and (d / "songs.json").is_file():
            yield d


def ensure_banks(force: bool = False) -> list:
    """首次启动时把内置题库复制到 plugin_data。

    只要运行期题库目录已存在且非空，就不再读插件目录，
    避免插件升级覆盖用户改过的数据。
    """
    if not force:
        try:
            if BANK_DIR.is_dir() and any(BANK_DIR.iterdir()):
                return []
        except OSError:
            return []

    if not safe_mkdir(BANK_DIR):
        return []
    copied = []
    for src in iter_bundled_banks():
        dst_dir = BANK_DIR / src.name
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / "songs.json", dst_dir / "songs.json")
        copied.append(src.name)
    return copied


# 模块导入即保证题库就位，之后任何 load() 都不会再碰插件目录
try:
    _BOOT_COPIED = ensure_banks()
except Exception:
    _BOOT_COPIED = []
