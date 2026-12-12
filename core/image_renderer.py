from astrbot.api import logger
from pathlib import Path
import random
import shutil
import time
from datetime import datetime

from PIL import (
    Image,
    ImageDraw,
    ImageFont,
    ImageOps,
    ImageFilter,
    ImageEnhance
)

PLUGIN_NAME = "astrbot_plugin_lettergame"

PLUGIN_DATA_DIR = (
    Path.home()
    / ".astrbot"
    / "data"
    / "plugin_data"
    / PLUGIN_NAME
)

FONT_DIR = (
    PLUGIN_DATA_DIR
    / "fonts"
)

FONT_DIR.mkdir(
    parents=True,
    exist_ok=True
)

FONT_NAME = "NotoSansSChineseMedium.ttf"

# 插件包内自带的字体目录（随插件一起分发）
BUNDLED_FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"

# 系统字体兜底候选
SYSTEM_FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/msyhbd.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
    Path("/System/Library/Fonts/PingFang.ttc"),
]

_font_path_cache = None


def _ensure_font_file():
    """确保运行数据目录下有字体：没有就从插件包内复制一份。"""
    target = FONT_DIR / FONT_NAME
    try:
        if target.exists() and target.stat().st_size > 0:
            return target
    except OSError:
        pass

    bundled = BUNDLED_FONT_DIR / FONT_NAME
    try:
        if bundled.exists() and bundled.stat().st_size > 0:
            FONT_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(bundled), str(target))
            logger.info(f"[开字母] 已从插件包释放字体到 {target}")
            return target
    except Exception as e:
        logger.warning(f"[开字母] 释放内置字体失败: {e}")

    logger.warning(
        f"[开字母] 未找到字体 {FONT_NAME}（运行目录与插件包内均无），将尝试系统字体"
    )
    return None


def _resolve_font_path():
    global _font_path_cache
    if _font_path_cache is None:
        _font_path_cache = _ensure_font_file()
    return _font_path_cache


def load_font(size):
    path = _resolve_font_path()
    if path is not None:
        try:
            return ImageFont.truetype(str(path), size)
        except Exception as e:
            logger.warning(f"[开字母] 加载字体失败({path}): {e}")

    for cand in SYSTEM_FONT_CANDIDATES:
        try:
            if cand.exists():
                return ImageFont.truetype(str(cand), size)
        except Exception:
            continue

    logger.warning("[开字母] 全部字体候选不可用，回退 PIL 默认字体（中文可能显示为方块）")
    return ImageFont.load_default()

def round_corner(
    image,
    radius=16
):
    mask = Image.new(
        "L",
        image.size,
        0
    )

    mask_draw = ImageDraw.Draw(mask)

    mask_draw.rounded_rectangle(
        (
            0,
            0,
            image.width,
            image.height
        ),
        radius=radius,
        fill=255
    )

    image = image.convert("RGBA")
    image.putalpha(mask)

    return image