import random
import math
import time
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
from pathlib import Path

from .image_renderer import load_font, round_corner
from .paths import safe_mkdir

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

CACHE_DIR = (
    PLUGIN_DATA_DIR
    / "cache"
)

HELP_CACHE_DIR = (
    CACHE_DIR
    / "help"
)

safe_mkdir(FONT_DIR)

safe_mkdir(CACHE_DIR)

safe_mkdir(HELP_CACHE_DIR)

# ============ 特别感谢 ============
# 往下加名字就行，渲染时自动按每行最多 3 个居中排
SPECIAL_THANKS = [
    "咕的岛鸽",
]

THANKS_TITLE = "特别感谢"
THANKS_PER_ROW = 3          # 每行最多几个
THANKS_FONT_SIZE = 20
THANKS_TITLE_FONT_SIZE = 24
THANKS_ROW_GAP = 12         # 行间距
THANKS_COL_GAP = 40         # 同一行里名字之间的最小间隔
THANKS_TOP_GAP = 55         # 正文结束后到标题的距离
THANKS_BOTTOM_PAD = 45      # 底部留白
THANKS_MIN_WIDTH_RATIO = 0.55   # 名字行最多占卡片宽度的多少，超了自动缩字号


def _layout_thanks_rows(names, font, max_width):
    """把名单切成每行最多 THANKS_PER_ROW 个，返回 [[(名字, 宽度), ...], ...]"""
    rows = []
    for i in range(0, len(names), THANKS_PER_ROW):
        chunk = [str(n) for n in names[i:i + THANKS_PER_ROW] if str(n).strip()]
        if not chunk:
            continue
        measured = []
        for name in chunk:
            w = font.getbbox(name)[2]
            measured.append((name, w))
        rows.append(measured)
    return rows


def _thanks_block_height(rows):
    """致谢区总高度：标题一行 + 各名字行 + 间距 + 底部留白"""
    if not rows:
        return 0
    line_h = THANKS_FONT_SIZE + 8
    return (
        THANKS_TOP_GAP
        + THANKS_TITLE_FONT_SIZE + 16
        + len(rows) * line_h
        + (len(rows) - 1) * THANKS_ROW_GAP
        + THANKS_BOTTOM_PAD
    )


FONT_NAME = "NotoSansSChineseMedium.ttf"
CARD_WIDTH = 880
CARD_HEIGHT = 70

LEFT_MARGIN = 40
TOP_MARGIN = 40

CARD_GAP = 12
SECTION_GAP = 35

HELP_DATA = [
    {
        "title": "开始游戏",
        "items": [
            ("/letter [可选数量]", "开始一局开字母，可指定题目数量，若不指定则默认在所有已启用题库中随机15题\n题库范围是你已启用的内置题库 + 自己上传的已启用自定义题库，首次使用请务必设置好题库范围！开始开字母后的可开字母数仅开启人可设置"),
            ("/daily [可选题库]", "开始每日开字母，共15题，可指定题库范围，若不指定则默认在所有内置题库中随机选取\n每日挑战凌晨4点重置，在超时后的下一次对bot使用开字母插件指令时会自动结束"),
            ("/letterload [编号]", "载入预设开字母，默认只有作者可开启\n作者可使用 /我的预设 进行开启人与可开启群聊权限设定")
        ]
    },

    {
        "title": "出题",
        "items": [
            ("/上传预设", "上传自己的开字母题，仅私聊可用"),
            ("/我的预设", "查看并编辑自己上传的题目")
        ]
    },

    {
        "title": "游戏中",
        "items": [
            ("/开 [字母]或/open [字母]", "揭开对应字母，注意命令和参数间需要加空格"),
            ("/猜 [题号] [答案]或/guess [题号] [答案]", "猜题，注意命令与每个参数之间都必须加空格，支持别名、字符相似度与大模型三次判定\n支持直接在群内或私聊发送 数字+空格+答案 的形式作答，无需命令开头"),
            ("/tip", "随机揭开一个未开且题目里包含的字母"),
            ("/end", "结束开字母，所有人可用")
        ]
    },

    {
        "title": "别名系统",
        "items": [
            ("/查曲 [曲名或别名]或[标筛] and [标签]……", "查询曲目信息，支持别名匹配与标签筛选"),
            ("/加别名 [别名]", "添加曲目别名，需要先/查曲以指定曲目\n管理可直接添加，其他人需要审核"),
            ("/删别名 [别名]", "删除曲目别名，需要先/查曲以指定曲目\n仅管理可用"),
            ("/通过 [编号]", "通过第[编号]条别名申请，可批量通过\n仅管理可用"),
            ("/全部通过", "通过全部待审别名，仅管理可用"),
            ("/拒绝 [编号]", "拒绝第[编号]条别名申请，可批量拒绝\n仅管理可用"),
            ("/全部拒绝", "拒绝全部待审别名，仅管理可用"),
            ("/待审", "查看待审核别名列表，仅管理可用"),
            ("/别名日志", "查看别名库最近 10 次改动记录，仅管理员可用"),
            ("/回退别名更改 [次数]", "把上 N 次通过的别名退回待审状态，无参数默认 1 次，仅管理员可用"),
            ("/导入别名 [题库名]或[自定义题库ID]", "仅私聊可用，导入别名，支持Excel和纯文本形式，仅管理可上传内置题库的别名"),
            ("/导出别名 [题库名]或[自定义题库ID]", "生成Excel表格，导出任意内置题库或自己上传的题库的别名，所有人可用")
        ]
    },
    
    {
        "title": "曲目管理",
        "items": [
            ("/立即获取曲目", "仅Phigros和Rizline，立即从B站官方最新20条动态内获取新增曲目，每周五21点自动进行一次\n仅管理可用"),
            ("/曲目待审", "查看曲目待审清单，按题库分组\n仅管理可用"),
            ("/通过曲目 [编号]", "将第[编号]条曲目写入题库，可批量通过\n仅管理可用"),
            ("/全部通过曲目", "通过全部待审曲目，仅管理可用"),
            ("/拒绝曲目 [编号]", "拒绝第[编号]条待审曲目\n仅管理可用"),
            ("/全部拒绝曲目", "拒绝全部待审曲目，仅管理可用"),
            ("/曲目日志", "查看曲库最近 10 次改动记录，仅管理员可用"),
            ("/回退曲目更改 [次数]", "把上 N 次通过的曲目撤出题库并退回待审状态，无参数默认 1 次，仅管理员可用")
        ]
    },
    
    {
        "title": "题库管理",
        "items": [
            ("/题库", "查看所有题库及个人启用/禁用状态"),
            ("/启用 [题库名]或[自定义题库ID]", "启用指定题库，不影响查曲和每日挑战"),
            ("/全部启用", "启用全部题库"),
            ("/禁用 [题库名]或[自定义题库ID]", "禁用指定题库，不影响查曲和每日挑战"),
            ("/全部禁用", "禁用全部题库"),
            ("/导入题库 [内置题库名]", "发送 Excel 创建或合并表内容与已有题库，表头需含曲名、是否是标准曲名，可选别名列，可以使用 /导入题库 查看注意事项/\n仅管理可用"),
            ("/导出题库 [内置题库名]", "导出题库为表格，内容包含基础三列：曲名、是否是标准曲名、别名，文件格式为 CSV，可以使用 /导出题库 查看注意事项\n仅管理可用"),
            ("/上传题库", "仅私聊可用，上传自定义题库，支持Excel和纯文本形式，上传的自定义题库仅自己可用"),
            ("/删除题库 [自定义题库ID]", "删除自定义题库，只能删除自己的题库"),
            ("/我的题库", "查看自定义题库列表，可进入编辑界面查看各级权限与进一步编辑的相应指令"),
            ("/题库信息 [自定义题库ID]", "查看自定义题库信息"),
            ("/改名 [自定义题库ID] [新名称]", "修改自定义题库名字，仅题库创建者可改名"),
            ("/共享题库 [用户QQ号] [自定义题库ID]", "仅创建者可用，将自定义题库共享给指定用户\n被共享者可 /查曲 自定义题库内容，可启用与禁用对应题库，可加与删别名"),
            ("/取消共享 [用户QQ号] [自定义题库ID]", "仅创建者可用，取消对指定用户的题库共享"),
            ("/共享列表 [自定义题库ID]", "仅创建者和共享者可用，查看当前题库的共享范围")
        ]
    },
    
    {
        "title": "其他",
        "items": [
            ("/查询 [题目]或[格式码]", "在已启用的所有题库范围内查找符合要求的曲目，支持自定义题库,支持批量查询\n批量查询规则：除 /查询 单独一行外，每行一个，需对查询的项标注序号，行内数据格式与单项查询规则一致，支持题目与格式码两种查询方法"),
            ("/切换查询模式 [0]或[1]或[2]或[3]", "切换查询模式，可以以不同规则查找符合要求的曲目，可选模式请使用“/切换查询模式”查看"),
            ("/比赛模式 [1]或[2]或[3]", "开启或关闭比赛模式，支持在预设题目下使用，存在计分机制，开启与关闭方法请使用“/比赛模式”查看"),
            ("/查看排行榜 [预设编号]", "查看预设题目排行榜")
        ]
    },
    
    {
        "title": "帮助",
        "items": [
            ("/letterhelp", "显示本帮助")
        ]
    }
]

def render_help_image() -> str:
    # 渲染前顺手清一次缓存（内部有时间闸门，绝大多数调用会直接返回）
    from .cache_cleaner import cleanup_render_cache
    cleanup_render_cache()

    width = CARD_WIDTH + LEFT_MARGIN * 2

    height = 250

    for section in HELP_DATA:
        height += 45
        height += len(section["items"]) * (CARD_HEIGHT + CARD_GAP)
        height += SECTION_GAP

    # 底部特别感谢区占的高度
    thanks_font = load_font(THANKS_FONT_SIZE)
    thanks_rows = _layout_thanks_rows(SPECIAL_THANKS, thanks_font, width)
    height += _thanks_block_height(thanks_rows)

    # 创建底图
    img = Image.new("RGBA", (width, height), (20, 20, 35))

    USE_BACKGROUND = False
    # ========= 背景：与 B22 完全一致 =========
    if USE_BACKGROUND:
        
        all_covers = list(ILLUSTRATION_DIR.glob("*.webp"))
        
        if all_covers:
            bg_path = random.choice(all_covers)
            bg_cover = Image.open(bg_path).convert("RGB")

            # 去色 + 高斯模糊
            bg_cover = bg_cover.resize((width, height))
            bg_cover = ImageEnhance.Color(bg_cover).enhance(0)
            bg_cover = bg_cover.filter(ImageFilter.GaussianBlur(radius=10))

            # 半透明黑色叠加层
            overlay = Image.new("RGBA", (width, height), (0, 0, 0, 90))
            bg_cover = bg_cover.convert("RGBA")
            bg_cover.alpha_composite(overlay)

            img.paste(bg_cover, (0, 0))

            # 渐变层（从上到下透明度 0→180）
            gradient = Image.new("L", (width, height))
            for y in range(height):
                alpha = int(y / height * 180)
                gradient.putpixel((0, y), alpha)
            gradient = gradient.resize((width, height))
            fade = Image.new("RGBA", (width, height), (0, 0, 0, 255))
            fade.putalpha(gradient)
            img.alpha_composite(fade)
        else:
            # 无曲绘时纯色后备
            draw = ImageDraw.Draw(img)
            draw.rectangle((0, 0, width, height), fill=(20, 20, 35))
    else:
        draw = ImageDraw.Draw(img)
        draw.rectangle(
            (0,0,width,height),
            fill=(20,20,35)
        )

    # ========= 绘制帮助卡片 =========
    draw = ImageDraw.Draw(img)

    title_font = load_font(40)
    section_font = load_font(26)
    cmd_font = load_font(20)

    # ===== 主标题 =====
    if PLUGIN_NAME:
        draw.text(
            (LEFT_MARGIN, 40),
            PLUGIN_NAME,
            fill="white",
            font=title_font
        )

        y = 120
    else:
        y = 50

    # ===== 分类 =====
    for section in HELP_DATA:

        # 左侧白色竖线
        draw.rounded_rectangle(
            (
                LEFT_MARGIN,
                y - 3,
                LEFT_MARGIN + 5,
                y + 29
            ),
            radius=2,
            fill=(255, 255, 255)
        )

        # 分类标题
        draw.text(
            (LEFT_MARGIN + 18, y),
            section["title"],
            fill=(255, 255, 255),
            font=section_font
        )

        y += 45

        for cmd, desc in section["items"]:

            card = Image.new(
                "RGBA",
                (CARD_WIDTH, CARD_HEIGHT),
                (40, 40, 70, 180)
            )

            card = round_corner(card, radius=16)

            draw_card = ImageDraw.Draw(card)

            draw_card.text(
                (20, 10),
                cmd,
                fill="white",
                font=cmd_font
            )
            
            for size in [16, 15, 14, 13, 12]:
                desc_font = load_font(size)

                bbox = draw_card.multiline_textbbox(
                    (0, 0),
                    desc,
                    font=desc_font,
                    spacing=2
                )

                text_height = bbox[3] - bbox[1]

                if text_height <= 24:
                    break

            draw_card.text(
                (20, 38),
                desc,
                fill=(220,220,220),
                font=desc_font
            )

            img.alpha_composite(
                card,
                (LEFT_MARGIN, y)
            )

            y += CARD_HEIGHT + CARD_GAP

        y += SECTION_GAP

    # ======================= 特别感谢 =======================
    if thanks_rows:
        thanks_font = load_font(THANKS_FONT_SIZE)
        thanks_title_font = load_font(THANKS_TITLE_FONT_SIZE)

        # 名字行太长就缩字号
        max_row_w = int(width * THANKS_MIN_WIDTH_RATIO)
        cur_size = THANKS_FONT_SIZE
        while cur_size > 10:
            rows = _layout_thanks_rows(SPECIAL_THANKS, thanks_font, width)
            widest = max((sum(w for _, w in r) + THANKS_COL_GAP * (len(r) - 1) for r in rows), default=0)
            if widest <= max_row_w:
                break
            cur_size -= 1
            thanks_font = load_font(cur_size)
            thanks_rows = _layout_thanks_rows(SPECIAL_THANKS, thanks_font, width)

        y += THANKS_TOP_GAP

        # 标题单独一行，居中
        tw = thanks_title_font.getbbox(THANKS_TITLE)[2]
        draw.text(
            ((width - tw) // 2, y),
            THANKS_TITLE,
            fill=(255, 255, 255),
            font=thanks_title_font,
        )
        y += THANKS_TITLE_FONT_SIZE + 16

        line_h = cur_size + 8
        for row in thanks_rows:
            total_w = sum(w for _, w in row) + THANKS_COL_GAP * (len(row) - 1)
            x = (width - total_w) // 2
            for name, w in row:
                draw.text((x, y), name, fill=(220, 220, 230), font=thanks_font)
                x += w + THANKS_COL_GAP
            y += line_h + THANKS_ROW_GAP

    output_path = HELP_CACHE_DIR / f"help_{int(time.time())}.png"
    img.save(output_path)
    return str(output_path)
