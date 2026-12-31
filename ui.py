# -*- coding: utf-8 -*-
"""星布谷地小助手 · 渲染层（Pillow 自绘）"""
from __future__ import annotations

import json
import math
import os
import threading
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance

import farm_store
import neighbor_links
from wanxiang import WX_TIER_STANDARD, WX_TIER_ORDER
from store import ALL_PICK, PICK_GROUPS
from creatures import CREATURE_FILTERS
from flowers import FLOWER_FILTERS
from starisles import StarStore, CATEGORY_KEYS

# ---------------------------------------------------------------- 几何 --------
WIN_W, WIN_H = 412, 712            # 展开态窗口（含 16px 阴影留白）
COL_W, COL_H = 68, 68              # 收起态：只剩一个图标
CARD = (16, 16, 396, 696)

COLLAPSE_RECT = (316, 30, 346, 58)
CLOSE_RECT = (350, 30, 378, 58)
# 顶栏功能图标（最小化按钮左边）：米游社 / 设置
TOP_MYS_RECT = (240, 30, 270, 58)       # 顶栏：米游社（星球名片 / 手动签到）
TOP_SET_RECT = (278, 30, 308, 58)       # 顶栏：设置
# 内容页签（只在顶部这一行放内容页；以后加新页继续往右排，超出可横向滚动）
TAB_STRIP_RECT = (32, 80, 380, 110)     # 页签可视区域（宽 348）
TAB_W = 84                              # 页签最大宽（4 个刚好 4*84+3*4=348；5 个均分 66，6 个均分 54）
TAB_SCROLL_W = 46                       # 超过 7 个后每个固定 46，改为横向滚动
TAB_GAP = 4
CONTENT_TABS = [("recipes", "菜谱"), ("creatures", "图鉴"), ("flowers", "鲜花"), ("neighbors", "友邻"),
                ("starisles", "星屿"), ("memo", "备忘"), ("wanxiang", "万象"), ("farm", "农田")]

# DSH 小鲸尾署名（与星布谷地小助手品牌无关的制作者小标志；天蓝色）
DSH_MARK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "whale_tail_mark.png")
DSH_MARK_RGB = (86, 190, 255, 255)


def tab_width(n=None):
    """当前页签宽度：≤8 个时均分整条（4=84 / 5=66 / 6=54 / 7=46 / 8=40），超过 8 个固定 46 并横向滚动。"""
    n = len(CONTENT_TABS) if n is None else n
    if n <= 0:
        return TAB_W
    if n <= 8:
        return int(((TAB_STRIP_RECT[2] - TAB_STRIP_RECT[0]) - (n - 1) * TAB_GAP) // n)
    return TAB_SCROLL_W


def tab_total_width(n=None):
    n = len(CONTENT_TABS) if n is None else n
    return n * tab_width(n) + max(0, n - 1) * TAB_GAP


def max_tab_scroll():
    """页签条横向最多可滚动多少逻辑像素（<=0 表示不需要滚动）。"""
    return max(0, int(round(tab_total_width() - (TAB_STRIP_RECT[2] - TAB_STRIP_RECT[0]))))


def tab_rects(scroll=0.0):
    """返回 [(key, label, (x0,y0,x1,y1)), ...]（已应用横向滚动偏移，可能部分在视口外）。"""
    out = []
    x = float(TAB_STRIP_RECT[0]) - float(scroll)
    w = tab_width()
    for key, label in CONTENT_TABS:
        out.append((key, label, (x, float(TAB_STRIP_RECT[1]), x + w, float(TAB_STRIP_RECT[3]))))
        x += w + TAB_GAP
    return out


def tab_scroll_to_show(key, scroll=0.0):
    """让指定内容页签完整滚入可视区，返回新的滚动偏移。"""
    maxs = max_tab_scroll()
    if maxs <= 0:
        return 0.0
    r = next((rc for k, _l, rc in tab_rects(scroll) if k == key), None)
    s = float(scroll)
    if r is not None:
        vx0, vx1 = TAB_STRIP_RECT[0], TAB_STRIP_RECT[2]
        if r[0] < vx0:
            s += r[0] - vx0
        elif r[2] > vx1:
            s += r[2] - vx1
    return max(0.0, min(s, float(maxs)))

# ---------------------------------------------------------------- 农田页几何 --
FARM_BACK_RECT = (28, 118, 104, 150)
FARM_NEW_RECT = (288, 122, 380, 156)
FARM_LIST_Y0 = 166.0
FARM_LIST_CARD_H = 96.0
FARM_LIST_GAP = 10.0
FARM_LIST_VIEW_BOTTOM = 640.0


def farm_rename_btn_rect(y):
    """田地列表卡片右上「改名」按钮（逻辑坐标）。"""
    return (322.0, y + 12.0, 372.0, y + 34.0)


def farm_del_btn_rect(y):
    """田地列表卡片右侧「删除」按钮（逻辑坐标）。"""
    return (322.0, y + 40.0, 372.0, y + 62.0)


def farm_rename_edit_rect(y):
    """改名时原生 EDIT 覆盖在卡片标题行的矩形（逻辑坐标，按行 y 计算）。"""
    return (120.0, y + 14.0, 310.0, y + 44.0)


FARM_GRID_W = 347.0
FARM_EDIT_GRID_Y = 202.0
FARM_FIELD_GRID_Y = 214.0
FARM_CTRL_Y0, FARM_CTRL_Y1 = 156.0, 190.0


def farm_grid_geom(rows, cols, top_y):
    """按行/列数计算网格几何（最大 20×20 时自动缩小格子）；返回 (x0, y0, cell, gap, step)。"""
    rows = max(1, int(rows))
    cols = max(1, int(cols))
    n = max(rows, cols)
    if n <= 10:
        cell, gap = 32.0, 3.0
    else:
        gap = 2.5
        cell = (FARM_GRID_W - (n - 1) * gap) / float(n)
    step = cell + gap
    gw = cols * step - gap
    x0 = 206.0 - gw / 2.0
    return x0, float(top_y), cell, gap, step
FARM_EDIT_CLEAR_RECT = (44, 604, 180, 638)
FARM_EDIT_DONE_RECT = (204, 604, 368, 638)
FARM_BRUSH_RECT = (32, 158, 252, 196)
FARM_ERASER_RECT = (260, 158, 380, 196)
FARM_SEARCH_RECT = (32, 158, 380, 194)
FARM_SEARCH_EDIT_RECT = (60, 161, 342, 191)
FARM_SEARCH_CLEAR_RECT = (344, 161, 376, 191)
FARM_CAT_Y0, FARM_CAT_Y1 = 206.0, 236.0
FARM_PICK_COLS = 4
FARM_PICK_TOP = 248.0
FARM_PICK_BOTTOM = 652.0
FARM_PICK_X0 = 32.0
FARM_PICK_CARD_W = 81.0
FARM_PICK_CARD_H = 92.0
FARM_PICK_GAP = 8.0
FARM_PICK_ROW_H = 100.0


def farm_list_max_scroll(n):
    """田地列表可滚动的最大偏移（逻辑像素）。"""
    content = n * FARM_LIST_CARD_H + max(0, n - 1) * FARM_LIST_GAP
    return max(0, int(round(content - (FARM_LIST_VIEW_BOTTOM - FARM_LIST_Y0))))


def farm_picker_max_scroll(n):
    """作物选择器的最大滚动偏移（4 列图标墙）。"""
    rows = (n + FARM_PICK_COLS - 1) // FARM_PICK_COLS
    if rows <= 0:
        return 0
    content = rows * FARM_PICK_ROW_H - (FARM_PICK_ROW_H - FARM_PICK_CARD_H)
    return max(0, int(round(content - (FARM_PICK_BOTTOM - FARM_PICK_TOP))))


# ---- 设置 · 识物未收录管理页（buildbar unknown 管理）几何 ----
BBM_OPEN_RECT = (224, 118, 380, 146)     # 设置页右上「识物未收录 ›」入口
BBM_BACK_RECT = (32, 118, 108, 150)      # 管理页左上返回
BBM_LIST_TOP = 196.0
BBM_LIST_BOTTOM = 590.0
BBM_ROW_H = 80.0
BBM_ROW_GAP = 6.0
BBM_EDIT_RECT = (44, 606, 330, 634)      # 命名用原生 EDIT 覆盖区（逻辑坐标）


def bb_mgr_max_scroll(n):
    """识物未收录管理页可滚动的最大偏移（逻辑像素）。"""
    if n <= 0:
        return 0
    content = n * BBM_ROW_H + max(0, n - 1) * BBM_ROW_GAP
    return max(0, int(round(content - (BBM_LIST_BOTTOM - BBM_LIST_TOP))))


SEARCH_BTN_RECT = (350, 118, 388, 156)   # 主界面圆形放大镜按钮（38×38）
SEARCH_PANEL_RECT = (24, 114, 388, 676)  # 点击后沿对角线展开的「搜索与筛选」面板
SP_SEARCH_RECT = (40, 126, 344, 166)     # 面板内搜索框（右侧缩短，给同位置的圆形关闭按钮让位）
SP_CLEAR_Q_RECT = (316, 136, 336, 156)   # 面板内搜索框的清除按钮（缩小后的搜索框内）
SEARCH_EDIT_RECT = (76, 131, 336, 161)   # 原生 EDIT 弹层覆盖的区域（面板内搜索框）
SP_DONE_RECT = (128, 624, 372, 656)      # 面板「完成 · 找到 N 条」
SP_CLEAR_RECT = (44, 624, 116, 656)      # 面板「清空」
SP_OWNED_RECT = (44, 214, 368, 256)      # 菜谱面板：选配料入口
BAR_RECT = (32, 170, 380, 204)
LIST_HEADER_Y = 136
LIST_TOP, LIST_BOTTOM = 154, 500
ROW_H = 56
DETAIL_RECT = (32, 508, 380, 678)
LIST_BOTTOM_FULL = 652          # 未选中条目时：列表可以一直用到接近底部（只留一行彩蛋）
CLIST_BOTTOM_FULL = 652
EGG_Y = 671.5                   # 未弹出详情时，底部一行彩蛋文字的中心 y

# ---------------------------------------------------------------- 星屿页几何 --
ISLE_REGION_RECT = (32, 158, 380, 200)      # 三地区切换（3 栏均分，每栏 116）
ISLE_SUMMARY_Y = 216                        # 当前地区 / 搜索结果摘要行
ISLE_SEARCH_RECT = (32, 226, 380, 262)      # 星屿页搜索框（始终可见）
ISLE_SEARCH_EDIT_RECT = (64, 228, 342, 258) # 原生 EDIT 覆盖区域
ISLE_CLEAR_RECT = (345, 230, 371, 258)      # 搜索框清除按钮
ISLE_LIST_TOP, ISLE_LIST_BOTTOM = 272, 650  # 星屿卡片列表可视区
ISLE_CARD_X0, ISLE_CARD_Y0 = 33, 272
ISLE_CARD_W, ISLE_CARD_H = 166, 88
ISLE_CARD_GX, ISLE_CARD_GY = 14, 8
ISLE_COLS = 2
ISLE_BACK_RECT = (28, 118, 104, 146)        # 星屿详情「返回」按钮


def isle_grid_rects(n):
    """n 座星屿的 2 列卡片位置（未减滚动偏移）。"""
    out = []
    for i in range(n):
        row, col = divmod(i, ISLE_COLS)
        x = ISLE_CARD_X0 + col * (ISLE_CARD_W + ISLE_CARD_GX)
        y = ISLE_CARD_Y0 + row * (ISLE_CARD_H + ISLE_CARD_GY)
        out.append((x, y, x + ISLE_CARD_W, y + ISLE_CARD_H))
    return out


def isle_max_scroll(n):
    rows = (n + ISLE_COLS - 1) // ISLE_COLS
    if rows <= 0:
        return 0
    content_h = rows * ISLE_CARD_H + (rows - 1) * ISLE_CARD_GY
    return max(0, content_h - (ISLE_LIST_BOTTOM - ISLE_LIST_TOP))

# 星屿详情：3 列图标墙（可滚动）
ISLE_DETAIL_TOP, ISLE_DETAIL_BOTTOM = 174, 650
ISLE_DETAIL_BOTTOM_DETAIL = 500          # 底部词条弹出时，图标墙可视区下沿（与 DETAIL_RECT 上方留 8px）
ISLE_TILE_COLS = 3
ISLE_TILE_X0, ISLE_TILE_X1 = 32, 380
ISLE_TILE_GX, ISLE_TILE_GY = 8, 7
ISLE_TILE_H = 74
ISLE_TILE_IMG_H = 44
ISLE_TILE_W = ((ISLE_TILE_X1 - ISLE_TILE_X0) - (ISLE_TILE_COLS - 1) * ISLE_TILE_GX) / ISLE_TILE_COLS
_ISLE_SECTION_ORDER = ("fish", "insects", "coastal", "plants", "minerals", "items")
_ISLE_SECTION_GAP_BOTTOM = 14.0
_ISLE_SECTION_HEAD_H = 28.0  # 分类胶囊 22 + 与图标墙间距 6


def isle_detail_content_height(isle):
    """星屿详情图标墙总内容高度（用于滚动上限）。"""
    y = 0.0
    for k in _ISLE_SECTION_ORDER:
        n = len(isle.get(k) or [])
        if not n:
            continue
        rows = (n + ISLE_TILE_COLS - 1) // ISLE_TILE_COLS
        y += _ISLE_SECTION_HEAD_H + rows * ISLE_TILE_H + max(0, rows - 1) * ISLE_TILE_GY + _ISLE_SECTION_GAP_BOTTOM
    return y


def isle_detail_max_scroll(isle, bottom=None):
    if not isle:
        return 0
    if bottom is None:
        bottom = ISLE_DETAIL_BOTTOM
    return max(0, int(round(isle_detail_content_height(isle) - (bottom - ISLE_DETAIL_TOP))))

# ---------------------------------------------------------------- 备忘录页几何 --
MEMO_TIMER_CARD = (32, 154, 380, 392)
MEMO_TIME_RECT = (128, 250, 284, 278)       # 精确时间输入胶囊（idle 时可点）
MEMO_TIME_EDIT_RECT = (154, 251, 267, 277)  # 原生 EDIT 覆盖精确时间文字
MEMO_SLIDER_X0, MEMO_SLIDER_X1, MEMO_SLIDER_Y = 64.0, 348.0, 309.0
MEMO_SLIDER_RECT = (48, 294, 364, 334)      # 滑块可拖动/点击热区
MEMO_START_RECT = (204, 342, 362, 376)
MEMO_CANCEL_RECT = (50, 342, 194, 376)
MEMO_NOTE_CARD = (32, 404, 380, 650)
MEMO_NOTE_RECT = MEMO_NOTE_CARD            # 点便签卡片编辑
MEMO_NOTE_EDIT_RECT = (48, 456, 364, 632)   # 原生多行 EDIT 覆盖区域
MEMO_SET_CARD = (32, 382, 380, 452)         # 设置页「到点气泡」卡片
MEMO_BUBBLE_RECTS = {"always": (48, 414, 202, 444), "10": (210, 414, 364, 444)}
MEMO_BUBBLE_SIZE = (176, 66)                # 到点气泡（带小尖尖，主文字居中）
MEMO_BUBBLE_TIPS = {"left": (18.0, 3.0), "right": (158.0, 3.0)}  # 气泡尖尖位置（左尖/右尖）

# ---------------------------------------------------------------- 万象页几何 --
WX_KIND_Y0, WX_KIND_Y1 = 158, 190           # 大类 chips 行（菜谱/植物/生物/杂物/服饰/家具）
WX_KIND_X0, WX_KIND_GAP = 32, 6
WX_SUB_Y0 = 198                              # 子分类 chips 起始 y（自动折行）
WX_SUB_H, WX_SUB_GAP_X, WX_SUB_GAP_Y = 30, 6, 6
WX_SEARCH_RECT = (32, 274, 380, 308)         # 万象页搜索框（始终可见）
WX_SEARCH_EDIT_RECT = (66, 276, 340, 306)    # 原生 EDIT 覆盖区域
WX_CLEAR_RECT = (346, 280, 372, 304)         # 搜索框清除按钮
WX_LIST_TOP, WX_LIST_BOTTOM = 204, 650       # 双列卡片列表可视区（搜索/筛选收进放大镜后上移）
WX_CARD_X0, WX_CARD_Y0 = 33, 204
WX_CARD_W, WX_CARD_H = 166, 88
WX_CARD_GX, WX_CARD_GY = 14, 8
WX_COLS = 2
WX_BACK_RECT = (28, 118, 104, 146)           # 万象详情「返回」按钮
WX_SUB_STYLE = {                             # 菜谱子类强调色（文字/小标签）
    "简单菜": (74, 146, 122, 255),
    "招牌菜": (124, 100, 188, 255),
    "宴客菜": (204, 86, 136, 255),
    "秘制菜": (190, 130, 42, 255),
    "奇迹盛宴": (178, 78, 174, 255),
    "神秘菜肴": (102, 114, 148, 255),
}
WX_PLANT_SUB_STYLE = {                       # 植物子类强调色
    "作物": (74, 146, 122, 255),
    "花": (204, 86, 136, 255),
    "环境植物": (66, 136, 146, 255),
    "采摘材料": (184, 128, 46, 255),
}
WX_CREATURE_SUB_STYLE = {                    # 生物子类强调色
    "鱼类": (64, 126, 190, 255),
    "昆虫": (86, 146, 86, 255),
    "海岸生物": (196, 112, 58, 255),
}
WX_MISC_SUB_STYLE = {                        # 杂物子类强调色
    "木材": (166, 120, 72, 255),
    "矿石": (104, 124, 150, 255),
    "海滩拾取物": (70, 146, 150, 255),
    "材料": (150, 112, 170, 255),
}
WX_OUTFIT_SUB_STYLE = {                      # 服饰大类强调色
    "服装": (204, 92, 140, 255),
    "鞋袜": (178, 124, 72, 255),
    "头饰帽饰": (138, 104, 192, 255),
    "饰品手持": (66, 146, 146, 255),
    "妆容发型": (206, 102, 112, 255),
    "工具皮肤": (96, 126, 166, 255),
}
WX_FURNITURE_SUB_STYLE = {                   # 家具大类强调色
    "装饰物": (204, 92, 140, 255),
    "起居": (178, 124, 72, 255),
    "功能家具": (66, 136, 150, 255),
    "硬装": (128, 108, 176, 255),
    "户外布设": (84, 142, 96, 255),
    "绿植": (74, 150, 114, 255),
    "道路": (104, 124, 150, 255),
    "其他": (146, 138, 158, 255),
}
WX_SPECIAL_SUB_STYLE = {                     # 特殊道具（图鉴外：种子 / 肥料）类别强调色
    "种子": (74, 146, 122, 255),
    "肥料": (190, 130, 42, 255),
}


def tier_spec(tier):
    """统一品阶标准（全库唯一来源）：返回 {letter,bg,fg,bg_name}；未知/空按「无」处理。"""
    return WX_TIER_STANDARD.get(str(tier or "").strip(), WX_TIER_STANDARD["无"])


def tier_badge_text(tier):
    t = str(tier or "").strip() or "无"
    return "%s %s" % (tier_spec(t)["letter"], t)


def tier_text_color(tier):
    """白底品阶在浅色卡片上改用浅灰字，其余用标准底色作为强调色。"""
    sp = tier_spec(tier)
    return (150, 144, 164, 255) if sp["bg_name"] == "白色" else sp["bg"]


def wanxiang_grid_pos(n):
    """n 条物品的 2 列卡片位置（未减滚动偏移）：[(x, y, w, h), ...]。"""
    out = []
    for i in range(n):
        c, r = i % WX_COLS, i // WX_COLS
        out.append((WX_CARD_X0 + c * (WX_CARD_W + WX_CARD_GX), WX_CARD_Y0 + r * (WX_CARD_H + WX_CARD_GY),
                    WX_CARD_W, WX_CARD_H))
    return out


def wanxiang_max_scroll(n):
    rows = (max(0, int(n)) + WX_COLS - 1) // WX_COLS
    content = rows * WX_CARD_H + max(0, rows - 1) * WX_CARD_GY
    return max(0, int(content - (WX_LIST_BOTTOM - WX_LIST_TOP)))


CLIST_HEADER_Y = 136
CLIST_TOP, CLIST_BOTTOM = 154, 500
SCAN_RECT = (100, 123, 156, 149)        # 图鉴页「扫描」按钮（新表头行）
RSCAN_RECT = (100, 123, 156, 149)       # 菜谱页「扫描」按钮（新表头行）
SCAN_HELP_RECT = (160, 125, 180, 147)   # 扫描按钮旁的小问号「?」
SCAN_HELP_TEXT = ("扫描功能需要在游戏内手动点开万象收藏对应页面，功能通过识别文字和图片颜色判定有没有解锁，"
                  "所以需要一页页的扫，本身不接触游戏内部资源，纯截图识别匹配")
SCAN_HELP_LINES = (
    "扫描功能需要在游戏内手动点开万象收藏",
    "对应页面，功能通过识别文字和图片颜色",
    "判定有没有解锁，所以需要一页页的扫，",
    "本身不接触游戏内部资源，纯截图识别匹配",
)
SCAN_HELP_IMAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "scan_help_example.jpg")
SCAN_HINT = "万象收藏对应图鉴内点击扫描自动记录"
SCAN_HINT_X = 152
NBR_BACK_RECT = (28, 118, 104, 146)    # 友邻详情页「返回」按钮
SET_UPD_BTN = (48, 190, 148, 218)      # 设置页「检查更新 / 下载并更新 / 重启并安装」小按钮
HK_EDIT_RECTS = {"corner": (336, 298, 376, 322), "toggle": (336, 336, 376, 360)}   # 设置页「改键」按钮

# 米游社页的可点区域
MYS_LOGIN_RECT = (86, 486, 326, 526)          # 未登录：扫码登录
MYS_QR_REFRESH_RECT = (70, 454, 232, 488)     # 二维码页：刷新 / 重新生成
MYS_QR_CANCEL_RECT = (244, 454, 342, 488)     # 二维码页：取消登录
MYS_REFRESH_RECT = (278, 116, 324, 141)       # 已登录：刷新数据
MYS_LOGOUT_RECT = (330, 116, 384, 141)        # 已登录：退出登录（再点一次确认）
MYS_SIGN_RECT = (48, 351, 364, 381)           # 已登录：立即签到

_MYS_THEME = {
    "warm_top": (255, 247, 232), "warm_bot": (255, 236, 210), "warm_line": (255, 222, 184),
    "brown": (104, 64, 38, 255), "brown_soft": (166, 126, 88, 255),
}
CHANGELOG_ITEMS = [
    "新增农田种植记忆板：田地可自定义至20×20，记录178种植物并支持改名",
    "新增识物浮层：Ctrl+Alt+I 开关，置顶只读显示道具名字，不影响操作",
    "识物未收录在设置里管理：可命名、删除，疑似条目可一键确定",
    "识物悬停高亮不再闪烁或全量重识别，只复核真正变化的卡片",
    "新增矮牵牛（第14花系）6色，同步鲜花、万象与农田，全库2544条",
]
ABOUT_ITEMS = [
    "数据真实性不做保证，来源于各大网站攻略对比，取可能性较大的数据",
    "小助手是开源软件，如发现数据错误可以直接尝试自行修改或联系作者好友QQ：1246513492",
    "本软件完全免费开源，如遇收费可联系作者",
    "小助手仅使用纯视觉采集及软件本身数据运行，不依靠《星布谷地》游戏本体任何数据，不采集游戏任何内部数据内存，不违法游戏相关用户协议，无需担心封号问题",
]

# 未弹出详情时底部那一行「彩蛋」文字（app.py 里每 60 秒固定切换一条）
EASTER_EGGS = [
    "震撼！克制...",
    "吓...吓一跳...",
    "像我这样的大人...",
    "前面忘了中间忘了后面忘了，嚯嚯~",
    "嘿飒！",
    "种星人又整活了，明天新闻又有乐子了，哒啦~",
    "是咩是咩~蓬松松~",
    "嗷呜~",
    "我寻思我也妹有口音啊",
    "天老爷~",
]

PICK_TOP = 252
PICK_COLS = 4
PICK_CHIP_W, PICK_CHIP_H = 82, 32
PICK_X0, PICK_DX, PICK_DY = 32, 87, 39
PICKER_DONE_RECT = (312, 208, 378, 238)
PICKER_CLEAR_RECT = (258, 208, 304, 238)

CAT_STYLE = {
    "鱼类": {"bg": (214, 236, 255, 255), "fg": (54, 116, 178, 255), "ch": "鱼"},
    "昆虫": {"bg": (223, 244, 214, 255), "fg": (66, 134, 70, 255), "ch": "虫"},
    "海岸生物": {"bg": (255, 236, 204, 255), "fg": (164, 108, 36, 255), "ch": "海"},
}

def picker_chips():
    out = []
    for i, name in enumerate(ALL_PICK):
        row, col = divmod(i, PICK_COLS)
        x = PICK_X0 + col * PICK_DX
        y = PICK_TOP + row * PICK_DY
        out.append((name, (x, y, x + PICK_CHIP_W, y + PICK_CHIP_H)))
    return out


def cf_rect(i):
    """生物图鉴：第 i 个下拉筛选按钮的矩形。"""
    row, col = divmod(i, 2)
    x = 32 + col * 179
    y = 168 + row * 36
    return (x, y, x + 169, y + 32)


DD_TOP = 116
DD_DONE_RECT = (318, DD_TOP + 9, 372, DD_TOP + 39)
DD_CLEAR_RECT = (256, DD_TOP + 8, 310, DD_TOP + 40)


def dropdown_layout(n_opts):
    """多选下拉面板几何：返回 (panel_rect, [option_rect...])。"""
    top = DD_TOP
    y = top + 52
    rects = [(40, y + i * 32, 372, y + i * 32 + 30) for i in range(n_opts)]
    return (32, top, 380, y + n_opts * 32 + 8), rects


# ---------------------------------------------------------------- 配色 --------
INK = (75, 58, 87, 255)
INK_SOFT = (160, 143, 174, 255)
PINK_TEXT = (226, 87, 142, 255)
DOUBT_COL = (190, 116, 36, 255)      # 「存疑」标记（琥珀色）
LAV = (243, 233, 255, 255)
YELLOW = (255, 213, 107, 255)

_WINDIR = os.environ.get("WINDIR", r"C:\Windows")


def _font_file(*names):
    for n in names:
        p = os.path.join(_WINDIR, "Fonts", n)
        if os.path.exists(p):
            return p
    return None


_FONT_REG = _font_file("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc")
_FONT_BOLD = _font_file("msyhbd.ttc", "msyhbd.ttf", "simhei.ttf") or _FONT_REG


# ---------------------------------------------------------------- 画布工具 ---
_GRAD_CACHE = {}
_SURF_CACHE = {}


def _vgrad(w, h, top, bottom):
    key = (w, h, tuple(top[:3]), tuple(bottom[:3]))
    im = _GRAD_CACHE.get(key)
    if im is not None:
        return im
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    a = np.asarray(top[:3], dtype=np.float32)[None, None, :]
    b = np.asarray(bottom[:3], dtype=np.float32)[None, None, :]
    arr = np.repeat(a * (1 - t) + b * t, w, axis=1).astype(np.uint8)
    im = Image.fromarray(arr, "RGB")
    if len(_GRAD_CACHE) > 60:
        _GRAD_CACHE.clear()
    _GRAD_CACHE[key] = im
    return im


def _round_surface(box, radius, top, bottom, outline=None, ow=1):
    """带缓存的圆角渐变面板，返回 box 大小的 RGBA 小块；用 img.alpha_composite(surf, (box[0], box[1])) 贴上去。"""
    key = (tuple(box), radius, top, bottom, outline, ow)
    im = _SURF_CACHE.get(key)
    if im is not None:
        return im
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=255)
    grad = _vgrad(w, h, top, bottom).convert("RGBA")
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layer.paste(grad, (0, 0), mask)
    if outline is not None:
        ImageDraw.Draw(layer).rounded_rectangle((0, 0, w - 1, h - 1), radius, outline=outline, width=max(1, ow))
    if len(_SURF_CACHE) > 60:
        _SURF_CACHE.clear()
    _SURF_CACHE[key] = layer
    return layer


def _star_points(cx, cy, r_out, r_in, rot_deg=-90.0):
    pts = []
    for i in range(10):
        ang = math.radians(rot_deg + i * 36)
        rr = r_out if i % 2 == 0 else r_in
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    return pts


def _sparkle_points(cx, cy, r):
    return [(cx, cy - r), (cx + r * 0.28, cy - r * 0.28), (cx + r, cy), (cx + r * 0.28, cy + r * 0.28),
            (cx, cy + r), (cx - r * 0.28, cy + r * 0.28), (cx - r, cy), (cx - r * 0.28, cy - r * 0.28)]


class Renderer:
    S = 2

    def __init__(self, store, cs=None, fs=None, ns=None, isles=None, wx=None):
        self.store = store
        self.cs = cs
        self.fs = fs
        self.ns = ns
        self.isles = isles if isles is not None else StarStore()
        self.wx = wx                 # 万象统一库（WanxiangStore；不传则万象页暂无数据）
        self._fonts = {}
        self._icons = {}
        self.last_list_rows = []   # [(rid, top, bottom)]
        self.last_card_rows = []   # [(nid, x0, y0, x1, y1)] 友邻卡片
        self.nbr_link_rects = []   # 当前友邻详情页的喜恶热区 [(section, idx, (x0,y0,x1,y1))]
        self.settings_toggle_rects = {}   # 设置页折叠块标题的可点区域
        self.sp_chip_rects = {}    # 搜索面板里筛选 chip 的可点区域 {(kind,key,val): (x0,y0,x1,y1)}
        self.mys_hit_rects = {}    # 米游社页按钮的可点区域 {name: (x0,y0,x1,y1)}
        self.tab_rects = {}        # 当前可见内容页签的可点区域 {key: (x0,y0,x1,y1)}
        self.tab_arrow_rects = {}  # 页签条溢出时左右滚动箭头 {dir: rect}
        self.tab_scroll_clamped = 0.0
        self._top_icon_cache = {}
        self._star_card_cache = {}    # 星屿主页卡片背景（岛屿图压暗）缓存
        self._star_thumb_cache = {}   # 星屿详情图标缩略图缓存
        self.isle_species_rects = []  # 星屿详情可点词条格 [(名字, 可视裁剪后的 rect)]
        self._creature_by_name = {}
        if cs is not None:
            for _c in cs.creatures:
                self._creature_by_name[_c["name_zh"]] = _c["id"]
        self._wx_by_name = {}
        if wx is not None:
            for _it in wx.items:
                self._wx_by_name.setdefault(_it.get("name", ""), []).append(_it)
        self.farm_catalog = farm_store.build_catalog(wx)
        self.farm_hit_rects = []      # 农田页当前可见热区 [((key, ...), rect)]
        self.bbm_hit_rects = []       # 识物未收录管理页热区 [((key, ...), rect)]
        self._line_icon_cache = {}    # 备忘录页/气泡的线条图标缓存
        self._bubble_cache = {}       # 到点气泡（左尖/右尖）
        self._wx_icons = {}           # 万象物品图标缓存
        self.wx_fpanel_max_scroll = 0  # 万象筛选面板最大滚动偏移
        self._scan_help_img_cache = {}
        self._dsh_mark_cache = {}
        self._dsh_mark_frames_cache = {}
        self.wx_kind_rects = {}       # 万象页大类 chip 热区 {kind: rect}
        self.wx_sub_rects = {}        # 万象页子类 chip 热区 {sub: rect}
        self.wx_card_rects = []       # 万象页可见卡片热区 [(uid, rect)]
        self.isle_card_rects = []     # [(isle_id, (x0,y0,x1,y1))] 星屿卡片可点区域
        self.isle_region_rects = {}   # {region_key: rect} 星屿页三地区切换可点区域
        self._shadow_exp = None
        self._dd_shadows = {}
        self._coll_cache = {}
        self._app_cache = {}
        self._base_key = None
        self._base_frame = None
        self._frame_cache = {}
        self._prefetch_gen = 0
        self._last_args = None

    def _app_icon(self, w2, h2):
        """星布谷地游戏图标（圆角方形，w2×h2 为 2x 像素）。"""
        key = (w2, h2)
        if key in self._app_cache:
            return self._app_cache[key]
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "app_icon_store.webp")
        ic = None
        try:
            im = Image.open(p).convert("RGB").resize((w2, h2), Image.Resampling.LANCZOS).convert("RGBA")
            mask = Image.new("L", (w2, h2), 0)
            rr = int(round(w2 * 0.24))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, w2 - 1, h2 - 1), rr, fill=255)
            im.putalpha(mask)
            ic = im
        except Exception:
            ic = None
        self._app_cache[key] = ic
        return ic

    def _top_icon(self, name, col, size):
        """顶栏线稿图标：name = 'mys'（星球 + 星环）或 'settings'（齿轮）。带缓存。"""
        key = (name, col, size)
        if key in self._top_icon_cache:
            return self._top_icon_cache[key]
        ss = 4
        S = max(16, int(size) * ss)
        c = S / 2.0
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        if name == "settings":
            dr = ImageDraw.Draw(im)
            w = max(2, int(round(S * 0.085)))
            rr = S * 0.235
            dr.ellipse((c - rr, c - rr, c + rr, c + rr), outline=col, width=w)
            rdot = S * 0.062
            dr.ellipse((c - rdot, c - rdot, c + rdot, c + rdot), fill=col)
            for i in range(8):
                ang = i * math.pi / 4.0
                x0 = c + math.cos(ang) * (rr + w * 0.15)
                y0 = c + math.sin(ang) * (rr + w * 0.15)
                x1 = c + math.cos(ang) * (rr + w * 1.15)
                y1 = c + math.sin(ang) * (rr + w * 1.15)
                dr.line((x0, y0, x1, y1), fill=col, width=w)
        else:
            # 小星球 + 星环：先画倾斜星环，再清空星球内部画星球轮廓（星环像从背后穿过）
            w = max(2, int(round(S * 0.085)))
            ring = Image.new("RGBA", (S, S), (0, 0, 0, 0))
            rd = ImageDraw.Draw(ring)
            rd.ellipse((S * 0.06, S * 0.335, S * 0.94, S * 0.665), outline=col, width=w)
            ring = ring.rotate(-22, resample=Image.Resampling.BICUBIC, center=(c, c))
            im.alpha_composite(ring)
            dr = ImageDraw.Draw(im)
            pr = S * 0.255
            dr.ellipse((c - pr, c - pr, c + pr, c + pr), fill=(0, 0, 0, 0))
            dr.ellipse((c - pr, c - pr, c + pr, c + pr), outline=col, width=w)
        out = im.resize((int(size), int(size)), Image.Resampling.LANCZOS)
        self._top_icon_cache[key] = out
        return out

    # ------------------------------------------------------------ 基础 ----
    def font(self, size, bold=False):
        key = (round(size, 2), bold)
        f = self._fonts.get(key)
        if f is None:
            path = _FONT_BOLD if bold else _FONT_REG
            f = ImageFont.truetype(path, max(1, int(round(size * self.S))))
            self._fonts[key] = f
        return f

    def _icon(self, rid, size):
        key = (rid, size)
        ic = self._icons.get(key)
        if ic is None:
            im = Image.open(self.store.icon_path(rid)).convert("RGBA")
            ic = im.resize((size * self.S, size * self.S), Image.Resampling.LANCZOS)
            self._icons[key] = ic
        return ic

    def _cicon(self, cid, size):
        """生物图标（缓存；没有图标返回 None → 用类别色块兜底）。"""
        key = ("c", cid, size)
        if key in self._icons:
            return self._icons[key]
        ic = None
        p = self.cs.icon_path(cid) if self.cs is not None else None
        if p and os.path.exists(p):
            im = Image.open(p).convert("RGBA")
            ic = im.resize((size * self.S, size * self.S), Image.Resampling.LANCZOS)
        self._icons[key] = ic
        return ic

    def _ficon(self, fid, size):
        """鲜花图标。"""
        key = ("f", fid, size)
        if key in self._icons:
            return self._icons[key]
        ic = None
        p = self.fs.icon_path(fid) if self.fs is not None else None
        if p and os.path.exists(p):
            im = Image.open(p).convert("RGBA")
            ic = im.resize((size * self.S, size * self.S), Image.Resampling.LANCZOS)
        self._icons[key] = ic
        return ic

    # ---- 友邻图鉴素材 ----
    def _n_avatar(self, nid, size):
        key = ("nav", nid, size)
        if key in self._icons:
            return self._icons[key]
        ic = None
        try:
            if self.ns is not None:
                im = Image.open(self.ns.avatar_path(nid)).convert("RGBA")
                ic = im.resize((int(round(size * self.S)), int(round(size * self.S))), Image.Resampling.LANCZOS)
        except Exception:
            ic = None
        self._icons[key] = ic
        return ic

    def _n_standee(self, nid, w, h):
        """立绘：等比缩进 w×h（逻辑像素）框，返回 (2x图, 宽px, 高px) 或 None。"""
        key = ("nst", nid, w, h)
        if key in self._icons:
            return self._icons[key]
        res = None
        try:
            if self.ns is not None:
                im = Image.open(self.ns.standee_path(nid)).convert("RGBA")
                W2, H2 = int(w * self.S), int(h * self.S)
                r = min(W2 / im.width, H2 / im.height)
                nw, nh = max(1, int(round(im.width * r))), max(1, int(round(im.height * r)))
                res = (im.resize((nw, nh), Image.Resampling.LANCZOS), nw, nh)
        except Exception:
            res = None
        self._icons[key] = res
        return res

    def _n_item(self, key0, size):
        key = ("ni", key0, size)
        if key in self._icons:
            return self._icons[key]
        ic = None
        try:
            if self.ns is not None and key0:
                p = self.ns.item_icon_path(key0)
                if os.path.isfile(p):
                    ic = Image.open(p).convert("RGBA").resize((int(round(size * self.S)), int(round(size * self.S))), Image.Resampling.LANCZOS)
        except Exception:
            ic = None
        self._icons[key] = ic
        return ic

    def _ellipsize(self, font, text, max_w):
        s = self.S
        if font.getlength(text) / s <= max_w:
            return text
        t = text
        while t and font.getlength(t + "…") / s > max_w:
            t = t[:-1]
        return t + "…"

    def _wrap_tokens(self, font, text, max_w, max_lines=2):
        """按 ' + ' 分格换行（中文配方），返回行列表。"""
        s = self.S
        if not text:
            return []
        tokens = text.split(" + ")
        lines, cur = [], ""
        for tok in tokens:
            cand = tok if not cur else cur + " + " + tok
            if font.getlength(cand) / s <= max_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = tok
            if len(lines) >= max_lines:
                break
        if len(lines) < max_lines and cur:
            lines.append(cur)
        # 如果还有没塞下的 token，给最后一行加省略号
        rest = " + ".join(tokens[sum(len(l.split(' + ')) for l in lines):])
        if rest:
            lines = lines[:max_lines]
            lines[-1] = self._ellipsize(font, lines[-1] + " + " + rest, max_w)
        return lines

    def _wrap_names(self, font, names, max_w, max_lines=8, sep="、"):
        """把一组菜名按整名换行（用 sep 连接，不在一个菜名中间断开）；超出 max_lines 时末行加省略号。"""
        s = self.S
        names = [str(x) for x in (names or []) if str(x)]
        if not names:
            return []
        lines, cur = [], ""
        for i, nm in enumerate(names):
            cand = nm if not cur else cur + sep + nm
            if font.getlength(cand) / s <= max_w or not cur:
                cur = cand
                continue
            lines.append(cur)
            cur = nm
            if len(lines) >= max_lines:
                rest = names[i:]
                lines[-1] = self._ellipsize(font, lines[-1] + sep + sep.join(rest), max_w)
                return lines[:max_lines]
        if cur and len(lines) < max_lines:
            lines.append(cur)
        return lines

    def _wrap_text(self, font, text, max_w, max_lines=2):
        """按字符折行（用于获取方式等长文本）；超出 max_lines 时末行加省略号。"""
        s = self.S
        text = str(text or "")
        if not text:
            return []
        lines, cur = [], ""
        for i, ch in enumerate(text):
            cand = cur + ch
            if font.getlength(cand) / s <= max_w or not cur:
                cur = cand
                continue
            lines.append(cur)
            if len(lines) >= max_lines:
                rest = text[i:]
                lines[-1] = self._ellipsize(font, lines[-1] + rest, max_w)
                return lines
            cur = ch
        if cur and len(lines) < max_lines:
            lines.append(cur)
        return lines

    @staticmethod
    def _down(img):
        w, h = img.size
        return img.convert("RGBa").resize((w // Renderer.S, h // Renderer.S),
                                          Image.Resampling.LANCZOS).convert("RGBA")

    def _dsh_mark(self, h, scale=None):
        """天蓝色小鲸尾署名图标（从原图 LA 的 alpha 蒙版着天蓝色；scale 缺省用窗口渲染倍率）。"""
        ps = self.S if scale is None else max(1, int(scale))
        key = (int(h), ps)
        if key in self._dsh_mark_cache:
            return self._dsh_mark_cache[key]
        try:
            mask = Image.open(DSH_MARK_PATH).convert("LA").getchannel("A")
        except Exception:
            self._dsh_mark_cache[key] = None
            return None
        im = Image.new("RGBA", mask.size, DSH_MARK_RGB[:3] + (0,))
        im.putalpha(mask)
        nh = max(1, int(round(h * ps)))
        if im.height != nh:
            nw = max(1, int(round(im.width * nh / float(im.height))))
            im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        self._dsh_mark_cache[key] = im
        return im

    def _dsh_mark_frames(self, h=14, scale=None):
        """小鲸尾摇摆动画帧（24 帧/周期，绕尾根 ±13° 正弦摆动）。"""
        ps = self.S if scale is None else max(1, int(scale))
        key = (int(h), ps)
        if key in self._dsh_mark_frames_cache:
            return self._dsh_mark_frames_cache[key]
        base = self._dsh_mark(int(h), ps)
        frames = []
        if base is not None:
            pad = max(4, int(round(base.height * 0.25)))
            cw, ch = base.width + 2 * pad, base.height + 2 * pad
            canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            canvas.alpha_composite(base, (pad, pad))
            pivot = (cw / 2.0, pad + base.height - max(2.0, base.height * 0.14))
            for i in range(24):
                angle = 13.0 * math.sin(2.0 * math.pi * i / 24.0)
                frames.append(canvas.rotate(angle, resample=Image.Resampling.BICUBIC, center=pivot))
        self._dsh_mark_frames_cache[key] = frames
        return frames

    def draw_dsh_mark(self, img, phase=0.0, scale=None):
        """把当前相位的天蓝色小鲸尾叠到 img 上（坐标按 scale 的像素倍率；缺省为内部渲染倍率）。"""
        ps = self.S if scale is None else max(1, int(scale))
        frames = self._dsh_mark_frames(14, ps)
        if not frames:
            return
        fr = frames[int((float(phase) % 1.0) * len(frames)) % len(frames)]
        cx = int(round(223.0 * ps))
        cy = int(round(49.0 * ps))
        img.alpha_composite(fr, (cx - fr.width // 2, cy - fr.height // 2))

    def _draw_hotkey_hint(self, d, s, B, P, corner_txt="Ctrl + Alt + H", toggle_txt="Ctrl + Alt + S",
                          buildbar_txt="Ctrl + Alt + I"):
        """右下角并排快捷键提示（展开/收起 · 切换位置 · 开启识物）。"""
        pairs = ((corner_txt, "切换位置"), (toggle_txt, "展开/收起"), (buildbar_txt, "开启识物"))
        pair_gap = 8.0
        right = 382.0
        min_left = 24.0
        fs = 8.4
        for _fs in (10.0, 9.6, 9.2, 8.8, 8.4):
            _f = self.font(_fs)
            _fb = self.font(_fs, True)
            _total = 0.0
            for txt, phrase in pairs:
                _total += _fb.getlength(txt) / s + 12 + 6 + _f.getlength(phrase) / s
            if _total + pair_gap * (len(pairs) - 1) <= right - min_left:
                fs = _fs
                break
        f = self.font(fs)
        fb = self.font(fs, True)
        rad = max(1, int(round(4.2 * s)))
        ow = max(1, int(round(1.0 * s)))
        y = 686.5
        x = right
        for txt, phrase in pairs:
            kw = fb.getlength(txt) / s
            pw = f.getlength(phrase) / s
            x -= pw
            d.text(P(x, y), phrase, font=f, fill=(150, 136, 168, 255), anchor="lm")
            x -= 6
            x -= kw + 12
            d.rounded_rectangle(B((x, y - 7.2, x + kw + 12, y + 7.2)), rad,
                                fill=(252, 247, 255, 255), outline=(230, 220, 245, 255), width=ow)
            d.text(P(x + (kw + 12) / 2, y - 0.3), txt, font=fb, fill=(108, 92, 128, 255), anchor="mm")
            x -= pair_gap

    def _draw_easter_line(self, d, s, P, RAD, text):
        """没有选中条目时，底部只留一行彩蛋文字（不画常驻详情面板）。"""
        if not text:
            return
        fy = EGG_Y
        cx, cy = 44, fy - 0.5
        d.polygon([P(cx, cy - 4.5), P(cx + 4.5, cy), P(cx, cy + 4.5), P(cx - 4.5, cy)], fill=(255, 174, 205, 255))
        f = self.font(10.5)
        d.text(P(55, fy), self._ellipsize(f, text, 320), font=f, fill=(154, 138, 172, 255), anchor="lm")

    # ------------------------------------------------------------ 入口 ----
    @staticmethod
    def _items_sig(items):
        sig = []
        for it in items:
            if isinstance(it, tuple):
                sig.append((it[0]["id"], it[1], it[2]))
            elif "uid" in it:
                sig.append(it["uid"])
            else:
                sig.append(it["id"])
        return tuple(sig)

    def _render_full(self, page, view, hover, query, editing, items, explored, owned_map, selected_id, scroll,
                     cfilters, selected_cid, dropdown, ffilters, selected_fid, scanning=False, scan_toast=None,
                     update_state=None, selected_nid=None, mys=None, tab_scroll=0.0, selected_isle=None, isle_region="H83",
                     memo=None, note_editing=False, wx_kind="recipe", wx_sub="all", wx_selected=None, wxfilters=None,
                     wx_fpanel_scroll=0, isle_species=None, show_mark=True, farm=None, bb=None):
        img = self._expanded(page, view, hover, query, editing, items, explored, owned_map, selected_id,
                             scroll, cfilters, selected_cid, dropdown, ffilters, selected_fid,
                             scanning, scan_toast, update_state or {}, selected_nid, mys, tab_scroll,
                             selected_isle, isle_region, memo, note_editing, wx_kind, wx_sub, wx_selected,
                             wxfilters, wx_fpanel_scroll, isle_species, show_mark=show_mark, farm=farm, bb=bb)
        if page in ("recipes", "creatures") and view == "main" and hover == ("scan_help",):
            s = self.S
            B = lambda b: [int(round(v * s)) for v in b]
            P = lambda x, y: (int(round(x * s)), int(round(y * s)))
            RAD = lambda v: max(1, int(round(v * s)))
            self._draw_scan_help_tooltip(img, s, B, P, RAD)
        return self._down(img)

    @staticmethod
    def _mys_sig(mys):
        if not mys:
            return ()
        return tuple((k, v if isinstance(v, (str, int, float, bool, type(None))) else repr(v))
                     for k, v in sorted(mys.items()) if k not in ("qr_img",))

    def render(self, page="recipes", view="main", hover=None, query="", editing=False, items=None,
               explored=frozenset(), owned=None, selected_id=None, scroll=0,
               creature_filters=None, selected_cid=None, dropdown=None,
               flower_filters=None, selected_fid=None, scanning=False, scan_toast=None, update_state=None,
               selected_nid=None, mys=None, tab_scroll=0.0, selected_isle=None, isle_region="H83",
               memo=None, note_editing=False, wx_kind="recipe", wx_sub="all", wx_selected=None, wxfilters=None,
               wx_fpanel_scroll=0, isle_species=None, show_mark=True, farm=None, bb=None):
        items = items or []
        owned_map = dict(owned or {})
        cf = creature_filters or {}
        ff = flower_filters or {}
        farm_key = json.dumps(farm or {}, sort_keys=True, ensure_ascii=False, default=str)
        bb_key = str((bb or {}).get("sig", ""))
        key = (page, view, query, editing, self._items_sig(items), tuple(sorted(explored)),
               tuple(sorted(owned_map.items())), selected_id, scroll,
               tuple(sorted((k, tuple(sorted(v))) for k, v in cf.items())), selected_cid, dropdown,
               tuple(sorted((k, tuple(sorted(v))) for k, v in ff.items())), selected_fid,
               bool(scanning), scan_toast,
               tuple(sorted((k, str(v)) for k, v in (update_state or {}).items())), selected_nid,
               self._mys_sig(mys), round(float(tab_scroll or 0.0), 2), selected_isle, isle_region,
               tuple(sorted((k, str(v)) for k, v in (memo or {}).items())), bool(note_editing),
               wx_kind, wx_sub, wx_selected,
               tuple(sorted((k, tuple(sorted(v))) for k, v in (wxfilters or {}).items())), int(wx_fpanel_scroll or 0),
               isle_species, bool(show_mark), farm_key, bb_key)
        if page == "creatures" and self.cs is not None:
            key += (tuple(sorted(self.cs.obtained)),)
        if self._base_frame is None or key != self._base_key:
            self._prefetch_gen += 1
            self._frame_cache.clear()
            self._base_key = key
            self._base_frame = self._render_full(page, view, None, query, editing, items, explored, owned_map,
                                                 selected_id, scroll, cf, selected_cid, dropdown, ff, selected_fid,
                                                 scanning, scan_toast, update_state, selected_nid, mys, tab_scroll,
                                                 selected_isle, isle_region, memo, note_editing,
                                                 wx_kind, wx_sub, wx_selected, wxfilters, wx_fpanel_scroll,
                                                 isle_species, show_mark=show_mark, farm=farm, bb=bb)
            self._last_args = (page, view, query, editing, items, explored, owned_map, selected_id, scroll,
                               cf, selected_cid, dropdown, ff, selected_fid, scanning, scan_toast, update_state,
                               selected_nid, mys, tab_scroll, selected_isle, isle_region, memo, note_editing,
                               wx_kind, wx_sub, wx_selected, wxfilters, wx_fpanel_scroll, isle_species, show_mark,
                               farm, bb)
            self._start_prefetch()
        if hover is None:
            return self._base_frame
        fk = (key, hover)
        fr = self._frame_cache.get(fk)
        if fr is None:
            fr = self._render_full(page, view, hover, query, editing, items, explored, owned_map,
                                   selected_id, scroll, cf, selected_cid, dropdown, ff, selected_fid,
                                   scanning, scan_toast, update_state, selected_nid, mys, tab_scroll,
                                   selected_isle, isle_region, memo, note_editing, wx_kind, wx_sub, wx_selected,
                                   wxfilters, wx_fpanel_scroll, isle_species, show_mark=show_mark, farm=farm, bb=bb)
            self._frame_cache[fk] = fr
        return fr

    def _start_prefetch(self):
        """后台预渲染可见行的 hover 帧，之后鼠标滑过就是零等待。"""
        if self._last_args and self._last_args[0] in ("starisles", "neighbors", "settings", "miyoushe", "wanxiang", "farm"):
            return
        rows = list(self.last_list_rows)
        if not rows:
            return
        gen = self._prefetch_gen
        args = self._last_args
        hovers = [("row", rid) for rid, _t, _b in rows]

        def work():
            for hv in hovers:
                if gen != self._prefetch_gen:
                    return
                try:
                    fr = self._render_full(args[0], args[1], hv, *args[2:])
                except Exception:
                    return
                if gen == self._prefetch_gen:
                    self._frame_cache[(self._base_key, hv)] = fr

        threading.Thread(target=work, daemon=True).start()

    def render_collapsed(self, hover=False, dot=False):
        key = (bool(hover), bool(dot))
        cached = self._coll_cache.get(key)
        if cached is None:
            cached = self._down(self._collapsed(hover, dot))
            self._coll_cache[key] = cached
        return cached

    # ------------------------------------------------------------ 展开态 ---
    def _expanded(self, page, view, hover, query, editing, items, explored, owned_map, selected_id, scroll,
                  cfilters, selected_cid, dropdown, ffilters, selected_fid, scanning=False, scan_toast=None,
                  update_state=None, selected_nid=None, mys=None, tab_scroll=0.0, selected_isle=None, isle_region="H83",
                  memo=None, note_editing=False, wx_kind="recipe", wx_sub="all", wx_selected=None, wxfilters=None,
                  wx_fpanel_scroll=0, isle_species=None, show_mark=True, farm=None, bb=None):
        s = self.S
        W, H = WIN_W * s, WIN_H * s

        def B(b):
            return [int(round(v * s)) for v in b]

        def P(x, y):
            return (int(round(x * s)), int(round(y * s)))

        def RAD(v):
            return max(1, int(round(v * s)))

        # 阴影 + 卡片
        if self._shadow_exp is None:
            _sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(_sh).rounded_rectangle(B((18, 22, 394, 659)), RAD(27), fill=(186, 112, 152, 62))
            self._shadow_exp = _sh.filter(ImageFilter.GaussianBlur(RAD(8.0)))
        img = self._shadow_exp.copy()

        _cb = B(CARD)
        card = _round_surface(_cb, RAD(26),
                              (255, 253, 251), (255, 243, 249),
                              outline=(255, 219, 234, 255), ow=RAD(1.3))
        img.alpha_composite(card, (_cb[0], _cb[1]))
        d = ImageDraw.Draw(img)
        _us = update_state or {}
        self._cur_egg = _us.get("egg") or ""
        self._draw_hotkey_hint(d, s, B, P, _us.get("hk_corner") or "Ctrl + Alt + H",
                               _us.get("hk_toggle") or "Ctrl + Alt + S",
                               _us.get("hk_buildbar") or "Ctrl + Alt + I")

        # ---- 标题栏
        _ab = B((32, 28, 74, 70))
        _aic = self._app_icon(_ab[2] - _ab[0], _ab[3] - _ab[1])
        if _aic is not None:
            img.alpha_composite(_aic, (_ab[0], _ab[1]))
            d = ImageDraw.Draw(img)
        d.text(P(84, 49), "星布谷地小助手", font=self.font(17, True), fill=INK, anchor="lm")
        # 天蓝色小鲸尾署名：标题与顶栏图标之间；应用实时绘帧时传 show_mark=False，由 app 叠加摇摆帧
        if show_mark:
            self.draw_dsh_mark(img, 0.0, self.S)
            d = ImageDraw.Draw(img)

        if hover == ("collapse",):
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(lay).rounded_rectangle(B(COLLAPSE_RECT), RAD(10), fill=(244, 234, 250, 255))
            img = Image.alpha_composite(img, lay)
            d = ImageDraw.Draw(img)
        if hover == ("close",):
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(lay).rounded_rectangle(B(CLOSE_RECT), RAD(10), fill=(255, 231, 240, 255))
            img = Image.alpha_composite(img, lay)
            d = ImageDraw.Draw(img)
        d.line([P(324.5, 44), P(337.5, 44)],
               fill=(120, 102, 140, 255) if hover == ("collapse",) else (150, 134, 168, 255), width=RAD(1.8))
        xc = (245, 104, 144, 255) if hover == ("close",) else (160, 143, 174, 255)
        d.line([P(359.4, 39.4), P(368.6, 48.6)], fill=xc, width=RAD(1.8))
        d.line([P(368.6, 39.4), P(359.4, 48.6)], fill=xc, width=RAD(1.8))

        # ---- 顶栏功能图标：米游社 / 设置（最小化按钮左边，像最小化/关闭一样的 30×30 图标按钮）
        for _key, _rect in (("miyoushe", TOP_MYS_RECT), ("settings", TOP_SET_RECT)):
            _active = (page == _key)
            _hov = (hover == ("topicon", _key))
            if _active:
                _tb = B(_rect)
                lay = _round_surface(_tb, RAD(11), (255, 149, 187), (255, 110, 158))
                img.alpha_composite(lay, (_tb[0], _tb[1]))
                d = ImageDraw.Draw(img)
                _icol = (255, 255, 255, 255)
            else:
                if _hov:
                    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                    ImageDraw.Draw(lay).rounded_rectangle(B(_rect), RAD(10), fill=(244, 234, 250, 255))
                    img = Image.alpha_composite(img, lay)
                    d = ImageDraw.Draw(img)
                _icol = (120, 102, 140, 255) if _hov else (150, 134, 168, 255)
            _ic = self._top_icon("mys" if _key == "miyoushe" else "settings", _icol, int(round(21 * s)))
            _cx = (_rect[0] + _rect[2]) / 2.0
            _cy = (_rect[1] + _rect[3]) / 2.0
            _px, _py = P(_cx, _cy)
            img.alpha_composite(_ic, (_px - _ic.width // 2, _py - _ic.height // 2))
            d = ImageDraw.Draw(img)
        # hover 提示气泡（图标下方、页签上方）
        if hover and hover[0] == "topicon" and hover[1] in ("miyoushe", "settings"):
            _key = hover[1]
            _rect = TOP_MYS_RECT if _key == "miyoushe" else TOP_SET_RECT
            _tip = "米游社" if _key == "miyoushe" else "设置"
            _tf = self.font(9.0, True)
            _tw = _tf.getlength(_tip) / s + 16
            _tx = (_rect[0] + _rect[2]) / 2.0
            d.rounded_rectangle(B((_tx - _tw / 2, 61, _tx + _tw / 2, 79)), RAD(8), fill=(70, 52, 98, 245))
            d.text(P(_tx, 69.5), _tip, font=_tf, fill=(255, 255, 255, 255), anchor="mm")

        # ---- 内容页签：菜谱 / 图鉴 / 鲜花 / 友邻（超出可横向滚动，为以后新增页面留位置）
        self.tab_rects = {}
        self.tab_arrow_rects = {}
        _maxs = max_tab_scroll()
        _ts = 0.0 if _maxs <= 0 else max(0.0, min(float(tab_scroll or 0.0), float(_maxs)))
        self.tab_scroll_clamped = _ts
        _tl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        _td = ImageDraw.Draw(_tl)
        _tabfs = 12.5 if len(CONTENT_TABS) >= 6 else 13.5
        for _key, _label, _rect in tab_rects(_ts):
            if _rect[2] <= TAB_STRIP_RECT[0] or _rect[0] >= TAB_STRIP_RECT[2]:
                continue
            _cx = (_rect[0] + _rect[2]) / 2.0
            _cy = (_rect[1] + _rect[3]) / 2.0
            if page == _key:
                _tb = B(_rect)
                lay = _round_surface(_tb, RAD(15), (255, 149, 187), (255, 110, 158))
                _tl.alpha_composite(lay, (_tb[0], _tb[1]))
                _td = ImageDraw.Draw(_tl)
                _td.text(P(_cx, _cy), _label, font=self.font(_tabfs, True), fill=(255, 255, 255, 255), anchor="mm")
            else:
                _hov = hover == ("tab", _key)
                _td.rounded_rectangle(B(_rect), RAD(15), fill=(243, 234, 250, 255) if _hov else (248, 243, 253, 255),
                                      outline=(233, 221, 247, 255), width=RAD(1.0))
                _td.text(P(_cx, _cy), _label, font=self.font(_tabfs), fill=(126, 110, 146, 255), anchor="mm")
            _vx0 = max(_rect[0], float(TAB_STRIP_RECT[0]))
            _vx1 = min(_rect[2], float(TAB_STRIP_RECT[2]))
            if _vx1 - _vx0 > 6:
                self.tab_rects[_key] = (_vx0, float(TAB_STRIP_RECT[1]), _vx1, float(TAB_STRIP_RECT[3]))
        if _maxs > 0:
            # 视口裁剪 + 左右渐隐（只在内容页签超过 4 个、需要滚动时出现）
            _mx0, _my0, _mx1, _my1 = B(TAB_STRIP_RECT)
            _mask = np.zeros((H, W), dtype=np.float32)
            _mask[_my0:_my1, _mx0:_mx1] = 1.0
            _fade = max(1, int(round(18 * s)))
            _ramp = np.linspace(0.0, 1.0, _fade, dtype=np.float32)
            _mask[_my0:_my1, _mx0:_mx0 + _fade] *= _ramp[None, :]
            _mask[_my0:_my1, _mx1 - _fade:_mx1] *= _ramp[::-1][None, :]
            _a = np.asarray(_tl.getchannel("A")).astype(np.float32) * _mask
            _tl.putalpha(Image.fromarray(np.clip(_a, 0, 255).astype(np.uint8), "L"))
        img.alpha_composite(_tl)
        d = ImageDraw.Draw(img)
        if _maxs > 0:
            _cy = 95.0
            if _ts > 0.5:
                _cx = 46.0
                lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                _ad = ImageDraw.Draw(lay)
                _ad.ellipse(B((_cx - 13, _cy - 13, _cx + 13, _cy + 13)), fill=(255, 250, 253, 255),
                            outline=(255, 160, 198, 255), width=RAD(1.4))
                _ad.line([P(_cx + 2.4, _cy - 4.4), P(_cx - 2.0, _cy), P(_cx + 2.4, _cy + 4.4)],
                         fill=(150, 112, 152, 255), width=RAD(1.9), joint="curve")
                img.alpha_composite(lay)
                d = ImageDraw.Draw(img)
                self.tab_arrow_rects["left"] = (29.0, 80.0, 62.0, 110.0)
            if _ts < _maxs - 0.5:
                _cx = 366.0
                lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                _ad = ImageDraw.Draw(lay)
                _ad.ellipse(B((_cx - 13, _cy - 13, _cx + 13, _cy + 13)), fill=(255, 250, 253, 255),
                            outline=(255, 160, 198, 255), width=RAD(1.4))
                _ad.line([P(_cx - 2.4, _cy - 4.4), P(_cx + 2.0, _cy), P(_cx - 2.4, _cy + 4.4)],
                         fill=(150, 112, 152, 255), width=RAD(1.9), joint="curve")
                img.alpha_composite(lay)
                d = ImageDraw.Draw(img)
                self.tab_arrow_rects["right"] = (351.0, 80.0, 382.0, 110.0)

        # 顶栏「设置」齿轮上的更新小红点（有可用更新时）
        if update_state and update_state.get("status") in ("available", "ready") and page != "settings":
            _bx, _by = TOP_SET_RECT[2] - 5.0, TOP_SET_RECT[1] + 5.0
            d.ellipse(B((_bx - 6.2, _by - 6.2, _bx + 6.2, _by + 6.2)), fill=(255, 255, 255, 255))
            d.ellipse(B((_bx - 4.7, _by - 4.7, _bx + 4.7, _by + 4.7)), fill=(255, 74, 132, 255))
        # 顶栏「米游社」图标上的今日未签到小红点
        if mys and mys.get("dot") and page != "miyoushe":
            _bx, _by = TOP_MYS_RECT[2] - 5.0, TOP_MYS_RECT[1] + 5.0
            d.ellipse(B((_bx - 6.2, _by - 6.2, _bx + 6.2, _by + 6.2)), fill=(255, 255, 255, 255))
            d.ellipse(B((_bx - 4.7, _by - 4.7, _bx + 4.7, _by + 4.7)), fill=(255, 74, 132, 255))
        if page == "settings":
            if bb and bb.get("view") == "buildbar":
                return self._bb_mgr_page(img, d, s, W, H, B, P, RAD, hover, bb, scroll)
            return self._settings_page(img, d, s, W, H, B, P, RAD, hover, update_state or {})
        if page == "miyoushe":
            return self._mys_page(img, d, s, W, H, B, P, RAD, hover, mys or {})
        if page == "neighbors" and selected_nid is not None:
            return self._neighbor_detail(img, d, s, W, H, B, P, RAD, hover, selected_nid)
        if page == "memo":
            return self._memo_page(img, d, s, W, H, B, P, RAD, hover, memo or {}, note_editing)
        if page == "farm":
            return self._farm_page(img, d, s, W, H, B, P, RAD, hover, query, editing, farm or {}, scroll)
        if page == "starisles":
            if selected_isle is not None:
                return self._star_isle_detail(img, d, s, W, H, B, P, RAD, hover, selected_isle, query, scroll,
                                              isle_species)
            return self._star_isles_main(img, d, s, W, H, B, P, RAD, hover, isle_region, query, editing, items, scroll)
        if page == "wanxiang":
            _wx_it = self.wx.get(wx_selected) if (self.wx is not None and wx_selected is not None) else None
            if _wx_it is not None and _wx_it.get("kind") == wx_kind:
                return self._wanxiang_detail(img, d, s, W, H, B, P, RAD, hover, _wx_it)
            if view == "search":
                return self._wanxiang_filter_panel(img, d, s, W, H, B, P, RAD, hover, query, editing, items,
                                                   wx_kind, wxfilters, wx_fpanel_scroll)
            _badge = (1 if query else 0) + sum(len(v) for v in (wxfilters or {}).values())
            self._draw_search_button(img, d, s, B, P, RAD, hover, _badge)
            return self._wanxiang_page(img, d, s, W, H, B, P, RAD, hover, query, editing, items, scroll,
                                        wx_kind, wx_sub, wx_selected)

        # ---- 「搜索与筛选」面板（放大镜展开后）/ 主界面圆形放大镜按钮
        if view == "search":
            return self._search_panel(img, d, s, W, H, B, P, RAD, hover, page, query, editing, items,
                                      cfilters, ffilters, owned_map)
        if view == "main":
            _badge = self._search_badge(page, query, owned_map, cfilters, ffilters)
            self._draw_search_button(img, d, s, B, P, RAD, hover, _badge)
        if page == "creatures":
            return self._creatures_page(img, d, s, W, H, B, P, RAD, hover, query, items,
                                        cfilters, selected_cid, scroll, dropdown, scanning, scan_toast)
        if page == "flowers":
            return self._flowers_page(img, d, s, W, H, B, P, RAD, hover, query, items,
                                      ffilters, selected_fid, scroll, dropdown)
        if page == "neighbors":
            return self._neighbors_page(img, d, s, W, H, B, P, RAD, hover, query, items)

        # ============================== 选配料面板 ==============================
        if view == "picker":
            d.text(P(34, 222), "选配料", font=self.font(15, True), fill=INK, anchor="lm")
            if owned_map:
                d.text(P(100, 223), f"已选 {len(owned_map)}", font=self.font(10.5), fill=PINK_TEXT, anchor="lm")
                hov = hover == ("picker_clear",)
                d.text(P(281, 222), "清空", font=self.font(11.5, hov),
                       fill=PINK_TEXT if hov else (165, 148, 180, 255), anchor="mm")
            top, bot = ((255, 166, 198), (255, 124, 170)) if hover == ("picker_done",) else ((255, 149, 187), (255, 110, 158))
            _db = B(PICKER_DONE_RECT)
            btn = _round_surface(_db, RAD(15), top, bot)
            img.alpha_composite(btn, (_db[0], _db[1]))
            d = ImageDraw.Draw(img)
            d.text(P(345, 222), "完成", font=self.font(12.5, True), fill=(255, 255, 255, 255), anchor="mm")
            # 品质说明（带彩色示例，让“再点切换品质”一眼可见）
            fy = 241.0
            fh = self.font(10.5)
            fq = self.font(9.5, True)
            sc = (150, 136, 168, 255)
            d.text(P(34, fy), "点食材选中，再点切换：", font=fh, fill=sc, anchor="lm")
            lx = 34 + fh.getlength("点食材选中，再点切换：") / s + 2
            for _lbl, _bg, _fg in (("普通", (255, 138, 178, 255), (255, 255, 255, 255)),
                                   ("紫", (160, 118, 226, 255), (255, 255, 255, 255)),
                                   ("金", (247, 193, 88, 255), (112, 72, 18, 255))):
                _w = fq.getlength(_lbl) / s + 10
                d.rounded_rectangle(B((lx, fy - 8, lx + _w, fy + 8)), RAD(8), fill=_bg)
                d.text(P(lx + _w / 2, fy - 0.5), _lbl, font=fq, fill=_fg, anchor="mm")
                lx += _w + 2
                d.text(P(lx, fy), "→", font=fh, fill=sc, anchor="lm")
                lx += fh.getlength("→") / s + 2
            d.text(P(lx, fy), "取消", font=fh, fill=sc, anchor="lm")

            for name, rect in picker_chips():
                q = owned_map.get(name)
                hov = hover == ("pickchip", name)
                cx = (rect[0] + rect[2]) / 2
                cy = (rect[1] + rect[3]) / 2
                if q == "紫":
                    d.rounded_rectangle(B(rect), RAD(14), fill=(173, 131, 236, 255) if hov else (160, 118, 226, 255))
                    d.text(P(cx, cy), name + " 紫", font=self.font(11.5, True), fill=(255, 255, 255, 255), anchor="mm")
                elif q == "金":
                    d.rounded_rectangle(B(rect), RAD(14), fill=(250, 202, 108, 255) if hov else (247, 193, 88, 255))
                    d.text(P(cx, cy), name + " 金", font=self.font(11.5, True), fill=(112, 72, 18, 255), anchor="mm")
                elif q == "普通":
                    d.rounded_rectangle(B(rect), RAD(14), fill=(255, 158, 190, 255) if hov else (255, 138, 178, 255))
                    d.text(P(cx, cy), name, font=self.font(12, True), fill=(255, 255, 255, 255), anchor="mm")
                else:
                    d.rounded_rectangle(B(rect), RAD(14), fill=(243, 234, 250, 255) if hov else (248, 243, 253, 255),
                                        outline=(233, 221, 247, 255), width=RAD(1))
                    d.text(P(cx, cy), name, font=self.font(12), fill=(110, 94, 128, 255), anchor="mm")
            return img

        # ============================== 菜品列表 ==============================
        ft = self.font(13.5, True)
        d.text(P(34, LIST_HEADER_Y), "菜品", font=ft, fill=INK, anchor="lm")
        d.text(P(34 + ft.getlength("菜品") / s + 8, LIST_HEADER_Y + 1), str(len(items)), font=self.font(11), fill=INK_SOFT, anchor="lm")
        self._draw_scan_button(d, B, P, RAD, hover, scanning, RSCAN_RECT, LIST_HEADER_Y)
        self._draw_scan_help_button(d, B, P, RAD, hover)
        if scan_toast:
            d.text(P(344, LIST_HEADER_Y), self._ellipsize(self.font(10.2, True), scan_toast, 180),
                   font=self.font(10.2, True), fill=PINK_TEXT, anchor="rm")
        else:
            if owned_map:
                rt = "配料命中 · 未探索优先"
                rcol = PINK_TEXT
            elif query:
                rt = f"找到 {len(items)}"
                rcol = PINK_TEXT
            else:
                rt = f"已探索 {len(explored)}/{len(self.store.recipes)}"
                rcol = INK_SOFT
            d.text(P(344, LIST_HEADER_Y), rt, font=self.font(10.2), fill=rcol, anchor="rm")

        sel_r = self.store.by_id.get(selected_id) if selected_id is not None else None
        view_top = LIST_TOP
        view_bottom = LIST_BOTTOM if sel_r is not None else LIST_BOTTOM_FULL
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rows = []
        y = view_top - scroll
        for (r, c, t) in items:
            if y + ROW_H > view_top and y < view_bottom:
                self._draw_row(layer, r, c, t, y, hover, selected_id, explored, bool(owned_map))
                rows.append((r["id"], y, y + ROW_H))
            y += ROW_H
        self.last_list_rows = rows
        img.alpha_composite(layer.crop((0, view_top * s, W, view_bottom * s)), (0, view_top * s))
        d = ImageDraw.Draw(img)
        if not items:
            msg = "没有用到所选配料的菜谱" if owned_map else ("没有找到相关菜品" if query else "暂无菜谱")
            d.text(P(206, 360), msg, font=self.font(12), fill=(176, 162, 192, 255), anchor="mm")

        # 细滚动条指示
        content_h = len(items) * ROW_H
        view_h = view_bottom - view_top
        if content_h > view_h:
            track_top, track_bot = view_top + 4, view_bottom - 4
            th = track_bot - track_top
            d.rounded_rectangle(B((384, track_top, 388, track_bot)), RAD(2), fill=(240, 232, 248, 255))
            if content_h > 0:
                thumb_h = max(26, int(th * view_h / content_h))
                max_scroll = max(1, content_h - view_h)
                ty = track_top + int((th - thumb_h) * max(0, min(scroll, max_scroll)) / max_scroll)
                d.rounded_rectangle(B((384, ty, 388, ty + thumb_h)), RAD(2), fill=(255, 170, 203, 255))

        if sel_r is None:
            self._draw_easter_line(d, s, P, RAD, getattr(self, "_cur_egg", ""))
            return img

        # ============================== 详情面板 ==============================
        _pb = B(DETAIL_RECT)
        panel = _round_surface(_pb, RAD(18),
                               (248, 242, 255), (255, 241, 247),
                               outline=(241, 226, 251, 255), ow=RAD(1.0))
        img.alpha_composite(panel, (_pb[0], _pb[1]))
        d = ImageDraw.Draw(img)

        r = sel_r
        if r.get("category") == "miracle":
            # 奇迹盛宴：不另开页面，就在详情面板里多行放下全部对应菜名（只标菜名）
            _names = r.get("feast_from") or []
            img.alpha_composite(self._icon(r["id"], 30), (46 * s, 514 * s))
            d = ImageDraw.Draw(img)
            d.text(P(84, 525), self._ellipsize(self.font(15.5, True), r["name"], 250),
                   font=self.font(15.5, True), fill=INK, anchor="lm")
            d.text(P(84, 544), "奇迹盛宴 · 可由以下 %d 道菜变成" % len(_names),
                   font=self.font(9.5), fill=INK_SOFT, anchor="lm")
            _fn = self.font(9.5)
            _lines = self._wrap_names(_fn, _names, 318, max_lines=8)
            _ny = 560.0
            for _ln in _lines:
                d.text(P(46, _ny), _ln, font=_fn, fill=(88, 68, 108, 255), anchor="la")
                _ny += 13.2
            return img

        # 普通菜详情：左边是原来信息；新关系字段放右边空位
        _LM = 180
        img.alpha_composite(self._icon(r["id"], 40), (46 * s, 518 * s))
        d = ImageDraw.Draw(img)
        d.text(P(96, 532), self._ellipsize(self.font(16, True), r["name"], 140), font=self.font(16, True), fill=INK, anchor="lm")
        meta = [r.get("category_zh", "")]
        if r.get("cookware") and r["cookware"] != "—":
            meta.append(r["cookware"])
        if r.get("level"):
            meta.append(f"Lv.{r['level']}")
        if r.get("doubt"):
            meta.append("图鉴存疑")
        _mf = self.font(10.5)
        d.text(P(96, 552), self._ellipsize(_mf, " · ".join([m for m in meta if m]), 140), font=_mf, fill=INK_SOFT, anchor="lm")

        # 配方（左栏收窄到 180，给右边关系栏让位）
        recipe_text = r.get("recipe") or "—"
        fl = self.font(12.5, True)
        lines = self._wrap_tokens(fl, recipe_text, _LM, max_lines=2)
        yy = 572
        for ln in lines:
            d.text(P(46, yy), ln, font=fl, fill=(86, 66, 102, 255), anchor="la")
            yy += 18

        # 力气 / 效果
        bottom = []
        if r.get("strength"):
            bottom.append(f"力气 +{r['strength']}")
        eff = r.get("effect") or ""
        if eff and eff != "—":
            bottom.append(eff)
        if bottom:
            _fb = self.font(10.5)
            d.text(P(46, 616), self._ellipsize(_fb, " · ".join(bottom), _LM), font=_fb, fill=PINK_TEXT, anchor="la")

        # 获取方式（最多 2 行）
        acq = r.get("acquire") or r.get("note") or ""
        _doubt = bool(r.get("doubt"))
        if _doubt:
            acq = "图鉴未见（存疑）：" + acq
        if acq:
            fa = self.font(10.5)
            _al = self._wrap_text(fa, acq, _LM, max_lines=2)
            _ay = 633.0
            for _ln in _al:
                d.text(P(46, _ay), _ln, font=fa, fill=DOUBT_COL if _doubt else INK_SOFT, anchor="la")
                _ay += 13.5

        # 右侧关系栏：普通升级 / 升级来源（反向） / 可能变成的奇迹盛宴
        d.line([P(230, 519), P(230, 659)], fill=(236, 224, 246, 255), width=RAD(1.0))
        _rx, _rm = 240, 130
        _lf = self.font(8.6, True)
        _vf = self.font(10.0)
        _ry = 518.0
        _fields = [
            ("普通升级", [r["upgrade_to"]] if r.get("upgrade_to") else []),
            ("升级来源", r.get("upgrade_from") or []),
            ("可能变成", [r["feast"]] if r.get("feast") else []),
        ]
        for _lab, _vals in _fields:
            d.text(P(_rx, _ry), _lab, font=_lf, fill=(150, 134, 168, 255), anchor="la")
            _ry += 12.5
            if _vals:
                _vl = self._wrap_names(_vf, _vals, _rm, max_lines=4)
                for _ln in _vl:
                    d.text(P(_rx, _ry), _ln, font=_vf, fill=(82, 62, 100, 255), anchor="la")
                    _ry += 14.0
            else:
                d.text(P(_rx, _ry), "-", font=_vf, fill=(150, 134, 168, 255), anchor="la")
                _ry += 14.0
            _ry += 7.0
        return img

    # ============================================================ 星屿页 ====
    _ISLE_SECTIONS = [
        ("fish", "鱼类", (230, 241, 255), (68, 110, 176)),
        ("insects", "昆虫", (231, 246, 236), (70, 134, 92)),
        ("coastal", "海岸生物", (255, 240, 227), (182, 112, 66)),
        ("plants", "植物 / 作物", (230, 246, 238), (54, 138, 108)),
        ("minerals", "矿物", (241, 234, 252), (114, 88, 166)),
        ("items", "其他物品", (255, 235, 244), (192, 82, 132)),
    ]

    def _star_card_bg(self, isle, hover=False):
        """星屿主页卡片背景：岛屿图 cover 裁切 + 降饱和 + 深紫蓝渐变压暗，四角圆角。"""
        s = self.S
        key = (isle.get("id"), bool(hover), s)
        if key in self._star_card_cache:
            return self._star_card_cache[key]
        w2 = int(round(ISLE_CARD_W * s))
        h2 = int(round(ISLE_CARD_H * s))
        im = None
        try:
            p = self.isles.image_path(isle.get("name"))
            if p:
                src = Image.open(p)
                src.load()
                im = src.convert("RGB")
                sw, sh = im.size
                target = w2 / float(h2)
                if sw / float(sh) > target:       # 原图更宽 → 裁左右
                    nw = int(round(sh * target))
                    left = (sw - nw) // 2
                    im = im.crop((left, 0, left + nw, sh))
                else:                              # 原图更高 → 裁上下
                    nh = int(round(sw / target))
                    top = (sh - nh) // 2
                    im = im.crop((0, top, sw, top + nh))
                im = im.resize((w2, h2), Image.Resampling.LANCZOS)
                im = ImageEnhance.Color(im).enhance(0.80 if hover else 0.62)
                im = ImageEnhance.Brightness(im).enhance(0.95 if hover else 0.88)
                im = im.convert("RGBA")
        except Exception:
            im = None
        if im is None:
            im = Image.new("RGBA", (w2, h2), (74, 54, 108, 255))
        # 深紫蓝半透明渐变压暗（顶部轻一点让景物透出来，底部更深托住文字）
        a_top, a_bot = (78, 168) if hover else (112, 200)
        grad = np.linspace(a_top, a_bot, h2, dtype=np.float32)[:, None]
        alpha = np.repeat(grad, w2, axis=1).astype(np.uint8)
        ov = Image.new("RGBA", (w2, h2), (30, 22, 56, 255))
        ov.putalpha(Image.fromarray(alpha, "L"))
        im = Image.alpha_composite(im, ov)
        mask = Image.new("L", (w2, h2), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w2 - 1, h2 - 1), radius=int(round(16 * s)), fill=255)
        im.putalpha(mask)
        self._star_card_cache[key] = im
        return im

    def _star_item_thumb(self, name, max_w, max_h):
        """星屿详情图标：按比例缩放到 max_w×max_h（逻辑像素）内，不拉伸；找不到图返回 None。"""
        s = self.S
        key = (name, round(max_w, 1), round(max_h, 1), s)
        if key in self._star_thumb_cache:
            return self._star_thumb_cache[key]
        im = None
        try:
            p = self.isles.image_path(name)
            if p:
                src = Image.open(p)
                src.load()
                im = src.convert("RGBA")
                iw, ih = im.size
                sc = min(max_w * s / float(iw), max_h * s / float(ih))
                nw = max(1, int(round(iw * sc)))
                nh = max(1, int(round(ih * sc)))
                im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        except Exception:
            im = None
        self._star_thumb_cache[key] = im
        return im

    def _star_isles_main(self, img, d, s, W, H, B, P, RAD, hover, region, query, editing, items, scroll):
        self.isle_card_rects = []
        self.isle_region_rects = {}
        self.last_list_rows = []
        qtxt = (query or "").strip()
        reg = self.isles.region_by_key.get(region) or (self.isles.regions[0] if self.isles.regions else {})
        # 标题行
        d.text(P(34, 136), "星屿", font=self.font(14.5, True), fill=INK, anchor="lm")
        _sub = "%d 个地区 · %d 座可采集星屿" % (len(self.isles.regions), len(self.isles.isles))
        d.text(P(34 + self.font(14.5, True).getlength("星屿") / s + 8, 137), _sub,
               font=self.font(9.8), fill=INK_SOFT, anchor="lm")
        # 三地区切换（三栏）
        rr = ISLE_REGION_RECT
        d.rounded_rectangle(B(rr), RAD(16), fill=(245, 237, 251, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
        regions = self.isles.regions[:3]
        seg = (rr[2] - rr[0]) / max(1, len(regions))
        for i, rg in enumerate(regions):
            x0 = rr[0] + i * seg
            r = (x0, float(rr[1]), x0 + seg, float(rr[3]))
            self.isle_region_rects[rg["key"]] = r
            active = (rg["key"] == region)
            hov = (hover == ("isle_region", rg["key"]))
            if active:
                tb = B((r[0] + 3, r[1] + 3, r[2] - 3, r[3] - 3))
                lay = _round_surface(tb, RAD(13), (255, 151, 190), (255, 112, 160))
                img.alpha_composite(lay, (tb[0], tb[1]))
                d = ImageDraw.Draw(img)
                col = (255, 255, 255, 255)
            else:
                if hov:
                    d.rounded_rectangle(B((r[0] + 3, r[1] + 3, r[2] - 3, r[3] - 3)), RAD(13), fill=(250, 243, 254, 255))
                col = (118, 100, 138, 255) if hov else (142, 126, 160, 255)
            d.text(P((r[0] + r[2]) / 2, 178.5), rg.get("tab", rg["key"]), font=self.font(11.5, active), fill=col, anchor="mm")
        # 摘要行
        if qtxt:
            if items:
                st = "%s · 找到 %d 座星屿 · 关键词「%s」" % (reg.get("name", region), len(items), qtxt)
            else:
                st = "%s · 本区没有匹配「%s」的星屿" % (reg.get("name", region), qtxt)
        else:
            st = "%s · %s · %d 座星屿 · 动物 %s 种 · 植物 %s 种" % (
                reg.get("name", region), reg.get("status", ""), len(self.isles.by_region.get(region, [])),
                reg.get("animals", ""), reg.get("plants", ""))
        d.text(P(34, ISLE_SUMMARY_Y), self._ellipsize(self.font(9.4), st, 344), font=self.font(9.4), fill=INK_SOFT, anchor="lm")
        # 搜索框（一直显示；点击后原生 EDIT 覆盖输入区）
        sr = ISLE_SEARCH_RECT
        shov = (hover == ("isle_search",)) or bool(editing)
        d.rounded_rectangle(B(sr), RAD(18), fill=(246, 240, 250, 255),
                            outline=(255, 170, 202, 255) if shov else (233, 221, 247, 255), width=RAD(1.1))
        d.ellipse(B((45, 235, 54, 244)), outline=(150, 136, 168, 255), width=RAD(1.4))
        d.line([P(53, 243), P(57.5, 247.5)], fill=(150, 136, 168, 255), width=RAD(1.4))
        _sf = self.font(11.5)
        if qtxt:
            d.text(P(64, 244), self._ellipsize(_sf, qtxt, 266), font=_sf, fill=INK, anchor="lm")
            chov = (hover == ("isle_clear",))
            d.ellipse(B((350, 235, 368, 253)), fill=(255, 225, 239, 255) if chov else (241, 232, 249, 255))
            _xc = (222, 92, 140, 255) if chov else (160, 132, 168, 255)
            d.line([P(355.5, 240.5), P(362.5, 247.5)], fill=_xc, width=RAD(1.3))
            d.line([P(362.5, 240.5), P(355.5, 247.5)], fill=_xc, width=RAD(1.3))
        else:
            d.text(P(64, 244), "搜索本区星屿名 / 物种 / 道具…", font=_sf, fill=(166, 152, 182, 255), anchor="lm")
        # 卡片列表（2 列，可滚动）
        top, bot = ISLE_LIST_TOP, ISLE_LIST_BOTTOM
        if not items:
            d.text(P(206, 420), "本区没有匹配的星屿" if qtxt else "暂无星屿数据", font=self.font(12),
                   fill=(176, 162, 192, 255), anchor="mm")
            if qtxt:
                d.text(P(206, 444), "换个关键词，或切换上方其他地区", font=self.font(9.8), fill=(176, 162, 192, 255), anchor="mm")
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        qlow = qtxt.lower()
        for isle, (x0, y0, x1, y1) in zip(items, isle_grid_rects(len(items))):
            yy0 = y0 - scroll
            yy1 = y1 - scroll
            if yy1 <= top or yy0 >= bot:
                continue
            hov = (hover == ("isle_card", isle["id"]))
            # 岛屿实景图做卡片背景（已降饱和 + 压暗 + 圆角）
            layer.alpha_composite(self._star_card_bg(isle, hov), (int(round(x0 * s)), int(round(yy0 * s))))
            ld = ImageDraw.Draw(layer)
            ld.rounded_rectangle(B((x0, yy0, x1, yy1)), RAD(16),
                                 outline=(255, 176, 210, 255) if hov else (255, 255, 255, 92),
                                 width=RAD(1.8) if hov else RAD(1.0))
            _tsh = (24, 16, 42, 200)
            ld.text(P(x0 + 12, yy0 + 23), isle["name"], font=self.font(13.5, True), fill=(255, 255, 255, 255),
                    anchor="lm", stroke_width=RAD(0.9), stroke_fill=_tsh)
            ld.text(P(x1 - 12, yy0 + 21), "›", font=self.font(15, True), fill=(255, 240, 248, 255),
                    anchor="rm", stroke_width=RAD(0.6), stroke_fill=_tsh)
            bio, pl, mi, ot = self.isles.island_total(isle)
            parts = []
            if bio:
                parts.append("生物 %d" % bio)
            if pl:
                parts.append("植物 %d" % pl)
            if mi:
                parts.append("矿物 %d" % mi)
            if ot:
                parts.append("其他 %d" % ot)
            _ssh = (22, 14, 40, 175)
            ld.text(P(x0 + 12, yy0 + 46), self._ellipsize(self.font(9.2), " · ".join(parts), 142),
                    font=self.font(9.2), fill=(252, 244, 255, 246), anchor="lm",
                    stroke_width=RAD(0.55), stroke_fill=_ssh)
            if qlow:
                _m = [nm for nm in self.isles.names_of(isle) if qlow in nm.lower()]
                _prev = ("命中：" + "、".join(_m)) if _m else "星屿名匹配"
                _pcol = (255, 200, 228, 255)
            else:
                _sp = (isle.get("plants") or []) + (isle.get("minerals") or []) + (isle.get("items") or [])
                if not _sp:
                    _sp = (isle.get("fish") or []) + (isle.get("insects") or []) + (isle.get("coastal") or [])
                _prev = "特产：" + "、".join(_sp)
                _pcol = (242, 232, 250, 242)
            ld.text(P(x0 + 12, yy0 + 67), self._ellipsize(self.font(9.0), _prev, x1 - x0 - 24),
                    font=self.font(9.0), fill=_pcol, anchor="lm",
                    stroke_width=RAD(0.55), stroke_fill=_ssh)
            self.isle_card_rects.append((isle["id"], (x0, max(yy0, float(top)), x1, min(yy1, float(bot)))))
        img.alpha_composite(layer.crop((0, int(top * s), W, int(bot * s))), (0, int(top * s)))
        d = ImageDraw.Draw(img)
        # 细滚动条
        rows = (len(items) + ISLE_COLS - 1) // ISLE_COLS
        content_h = rows * ISLE_CARD_H + max(0, rows - 1) * ISLE_CARD_GY
        view_h = bot - top
        if content_h > view_h:
            track_top, track_bot = top + 4, bot - 4
            th = track_bot - track_top
            d.rounded_rectangle(B((384, track_top, 388, track_bot)), RAD(2), fill=(240, 232, 248, 255))
            thumb_h = max(26, int(th * view_h / content_h))
            mx = max(1, content_h - view_h)
            ty = track_top + int((th - thumb_h) * max(0, min(scroll, mx)) / mx)
            d.rounded_rectangle(B((384, ty, 388, ty + thumb_h)), RAD(2), fill=(255, 170, 203, 255))
        self._draw_easter_line(d, s, P, RAD, getattr(self, "_cur_egg", ""))
        return img

    def _star_isle_wx_item(self, key, nm):
        """星屿详情格子 → 万象库条目：plants→plant；minerals/items→misc；""→植物或杂物。"""
        if key == "plants":
            kinds = ("plant",)
        elif key in ("minerals", "items"):
            kinds = ("misc",)
        elif key == "":
            kinds = ("plant", "misc")
        else:
            return None
        for _it in self._wx_by_name.get(nm, ()):
            if _it.get("kind") in kinds:
                return _it
        return None

    def _star_isle_detail(self, img, d, s, W, H, B, P, RAD, hover, isle_id, query="", scroll=0, isle_species=None):
        self.isle_card_rects = []
        self.isle_region_rects = {}
        self.last_list_rows = []
        self.isle_species_rects = []
        isle = self.isles.by_id.get(isle_id)
        if isle is None:
            return img
        reg = self.isles.region_by_key.get(isle.get("region"), {})
        # 返回按钮（与友邻详情同款）
        rb = ISLE_BACK_RECT
        hov = (hover == ("isle_back",))
        d.rounded_rectangle(B(rb), RAD(14), fill=(255, 233, 243, 255) if hov else (248, 243, 253, 255),
                            outline=(255, 168, 200, 255) if hov else (233, 221, 247, 255), width=RAD(1.0))
        d.line([P(47, 125), P(40, 132), P(47, 139)], fill=PINK_TEXT, width=RAD(1.8), joint="curve")
        d.text(P(55, 132), "返回", font=self.font(11, True), fill=PINK_TEXT, anchor="lm")
        d.text(P(112, 132), self._ellipsize(self.font(16, True), isle["name"], 170), font=self.font(16, True), fill=INK, anchor="lm")
        _rcol = (216, 86, 140, 255) if reg.get("season") else INK_SOFT
        d.text(P(374, 133), "%s · %s" % (reg.get("tab", isle.get("region", "")), reg.get("status", "")),
               font=self.font(9.4), fill=_rcol, anchor="rm")
        bio, pl, mi, ot = self.isles.island_total(isle)
        _bits = ["可获得 %d 项" % (bio + pl + mi + ot), "生物 %d" % bio, "植物 %d" % pl]
        if mi:
            _bits.append("矿物 %d" % mi)
        if ot:
            _bits.append("其他 %d" % ot)
        d.text(P(34, 158), " · ".join(_bits), font=self.font(9.6), fill=INK_SOFT, anchor="lm")
        # 分类明细：3 列图标墙（只列有内容的类别；内容区 y174..650 可滚动，顶部返回/标题固定）
        top = ISLE_DETAIL_TOP
        bot = ISLE_DETAIL_BOTTOM_DETAIL if isle_species is not None else ISLE_DETAIL_BOTTOM
        qlow = (query or "").strip().lower()
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        f_pill = self.font(9.6, True)
        f_name = self.font(9.2)
        f_name_hit = self.font(9.2, True)
        y = 0.0
        for key, label, bg, fg in self._ISLE_SECTIONS:
            names = isle.get(key) or []
            if not names:
                continue
            txt = "%s · %d" % (label, len(names))
            pw = f_pill.getlength(txt) / s + 20
            py = top + y - scroll
            ld.rounded_rectangle(B((ISLE_TILE_X0, py, ISLE_TILE_X0 + pw, py + 22)), RAD(11), fill=bg)
            ld.text(P(ISLE_TILE_X0 + pw / 2, py + 10.5), txt, font=f_pill, fill=fg, anchor="mm")
            y += _ISLE_SECTION_HEAD_H
            for i, nm in enumerate(names):
                row, col = divmod(i, ISLE_TILE_COLS)
                tx = ISLE_TILE_X0 + col * (ISLE_TILE_W + ISLE_TILE_GX)
                ty = top + y + row * (ISLE_TILE_H + ISLE_TILE_GY) - scroll
                if ty + ISLE_TILE_H < top - 1 or ty > bot + 1:
                    continue
                _is_bio = key in ("fish", "insects", "coastal")
                _cid = self._creature_by_name.get(nm) if _is_bio else None
                _wx_it = self._star_isle_wx_item(key, nm)
                _can_open = _cid is not None or _wx_it is not None
                _match = bool(qlow and qlow in nm.lower())
                _hov = bool(_can_open and hover == ("isle_species", nm))
                if _can_open:
                    _ry0 = max(float(ty), float(top))
                    _ry1 = min(float(ty + ISLE_TILE_H), float(bot))
                    if _ry1 > _ry0:
                        self.isle_species_rects.append((nm, (tx, _ry0, tx + ISLE_TILE_W, _ry1)))
                _hl = _match or _hov
                if _hl:
                    ld.rounded_rectangle(B((tx, ty, tx + ISLE_TILE_W, ty + ISLE_TILE_H)), RAD(14),
                                         fill=(255, 236, 247, 255) if _hov else (255, 240, 248, 255),
                                         outline=(255, 134, 186, 255) if _hov else (255, 154, 196, 255), width=RAD(1.6))
                else:
                    ld.rounded_rectangle(B((tx, ty, tx + ISLE_TILE_W, ty + ISLE_TILE_H)), RAD(14),
                                         fill=(252, 249, 255, 255), outline=(237, 227, 247, 255), width=RAD(1.0))
                th = self._star_item_thumb(nm, ISLE_TILE_W - 14, ISLE_TILE_IMG_H)
                if th is not None:
                    px = int(round((tx + ISLE_TILE_W / 2) * s - th.width / 2))
                    py2 = int(round((ty + 6 + ISLE_TILE_IMG_H / 2) * s - th.height / 2))
                    layer.alpha_composite(th, (px, py2))
                    ld = ImageDraw.Draw(layer)
                fnt = f_name_hit if _hl else f_name
                ld.text(P(tx + ISLE_TILE_W / 2, ty + 61), self._ellipsize(fnt, nm, ISLE_TILE_W - 8),
                        font=fnt, fill=PINK_TEXT if _hl else (86, 66, 106, 255), anchor="mm")
            rows = (len(names) + ISLE_TILE_COLS - 1) // ISLE_TILE_COLS
            y += rows * ISLE_TILE_H + max(0, rows - 1) * ISLE_TILE_GY + _ISLE_SECTION_GAP_BOTTOM
        img.alpha_composite(layer.crop((0, int(top * s), W, int(bot * s))), (0, int(top * s)))
        d = ImageDraw.Draw(img)
        content_h = isle_detail_content_height(isle)
        view_h = bot - top
        if content_h > view_h:
            track_top, track_bot = top + 4, bot - 4
            th = track_bot - track_top
            d.rounded_rectangle(B((384, track_top, 388, track_bot)), RAD(2), fill=(240, 232, 248, 255))
            thumb_h = max(26, int(th * view_h / content_h))
            mx = max(1, content_h - view_h)
            ty = track_top + int((th - thumb_h) * max(0, min(scroll, mx)) / mx)
            d.rounded_rectangle(B((384, ty, 388, ty + thumb_h)), RAD(2), fill=(255, 170, 203, 255))
        if isle_species is not None:
            _cid = self._creature_by_name.get(isle_species)
            _c = self.cs.by_id.get(_cid) if _cid is not None else None
            if _c is not None:
                self._star_isle_creature_detail(img, d, s, W, H, B, P, RAD, _c, isle_species)
            else:
                _wx_it = self._star_isle_wx_item("", isle_species)
                if _wx_it is not None:
                    self._star_isle_wx_detail(img, d, s, W, H, B, P, RAD, _wx_it, isle_species)
        return img

    def _star_isle_creature_detail(self, img, d, s, W, H, B, P, RAD, c, display_name=None):
        """星屿详情·生物词条：与「图鉴」页同款的自下而上滑入底部面板，只显示重要信息。"""
        _pb = B(DETAIL_RECT)
        panel = _round_surface(_pb, RAD(18),
                               (248, 242, 255), (255, 241, 247),
                               outline=(241, 226, 251, 255), ow=RAD(1.0))
        img.alpha_composite(panel, (_pb[0], _pb[1]))
        d = ImageDraw.Draw(img)
        st = CAT_STYLE.get(c.get("category", ""), CAT_STYLE["鱼类"])
        ic = self._cicon(c["id"], 60)
        if ic is not None:
            img.alpha_composite(ic, (42 * s, 511 * s))
            d = ImageDraw.Draw(img)
        d.text(P(108, 532), self._ellipsize(self.font(16, True), display_name or c["name_zh"], 206),
               font=self.font(16, True), fill=INK, anchor="lm")
        d.text(P(368, 533), c.get("category", ""), font=self.font(10.5), fill=st["fg"], anchor="rm")
        d.text(P(108, 553), self._ellipsize(self.font(10.5), c["name_en"], 258), font=self.font(10.5),
               fill=INK_SOFT, anchor="lm")

        def kv(y, segments):
            x = 46.0
            for label, val in segments:
                fl = self.font(10.5)
                fv = self.font(11.5)
                d.text(P(x, y), label, font=fl, fill=INK_SOFT, anchor="lm")
                x += fl.getlength(label) / s + 5
                val = str(val)
                val = self._ellipsize(fv, val, 368 - x - 2)
                d.text(P(x, y), val, font=fv, fill=(86, 66, 102, 255), anchor="lm")
                x += fv.getlength(val) / s + 14

        kv(590, [("地区", c["region"])])
        kv(620, [("栖息地", c["habitat"]), ("季节", c["season"]), ("时段", c["time"])])
        kv(650, [("天气", c["weather"]), ("工具", c["tool"])])
        return img

    def _star_isle_wx_detail(self, img, d, s, W, H, B, P, RAD, it, display_name=None):
        """星屿详情·植物 / 矿物 / 其他物品词条：同款底部面板，只保留主要属性。"""
        _pb = B(DETAIL_RECT)
        panel = _round_surface(_pb, RAD(18),
                               (248, 242, 255), (255, 241, 247),
                               outline=(241, 226, 251, 255), ow=RAD(1.0))
        img.alpha_composite(panel, (_pb[0], _pb[1]))
        d = ImageDraw.Draw(img)
        f = it.get("fields") or {}
        kind = it.get("kind", "")
        sub = str(it.get("subcategory", "") or "")
        if kind == "plant":
            acc = WX_PLANT_SUB_STYLE.get(sub, (120, 110, 150, 255))
        else:
            acc = WX_MISC_SUB_STYLE.get(sub, (120, 110, 150, 255))
        ic = self._wx_icon(it, 60)
        if ic is not None:
            img.alpha_composite(ic, (42 * s, 511 * s))
            d = ImageDraw.Draw(img)
        d.text(P(108, 532), self._ellipsize(self.font(16, True), display_name or it.get("name", ""), 206),
               font=self.font(16, True), fill=INK, anchor="lm")
        d.text(P(368, 533), sub, font=self.font(10.5), fill=acc, anchor="rm")
        d.text(P(108, 553), self._ellipsize(self.font(10.5), it.get("name_en", "") or "", 258),
               font=self.font(10.5), fill=INK_SOFT, anchor="lm")

        def kv(y, segments):
            x = 46.0
            for label, val in segments:
                fl = self.font(10.5)
                fv = self.font(11.5)
                d.text(P(x, y), label, font=fl, fill=INK_SOFT, anchor="lm")
                x += fl.getlength(label) / s + 5
                val = str(val if val not in (None, "") else "—")
                val = self._ellipsize(fv, val, 368 - x - 2)
                d.text(P(x, y), val, font=fv, fill=(86, 66, 102, 255), anchor="lm")
                x += fv.getlength(val) / s + 14

        if kind == "plant":
            _row1 = [("品阶", f.get("tier") or "无"), ("类型", f.get("type"))]
            _color = str(f.get("color", "") or "").strip()
            if not _color or _color == "—":
                _color = "-"
            _row1.append(("颜色", _color))
            kv(586, _row1)
            kv(610, [("原产", f.get("origin"))])
            kv(634, [("获取", f.get("acquire"))])
            kv(658, [("成熟", f.get("maturity"))])
        else:
            kv(590, [("品阶", f.get("tier") or "无")])
            kv(620, [("获取", f.get("acquire"))])
            kv(650, [("说明", f.get("description"))])
        return img

    # ============================================================ 友邻页 ====
    def _neighbors_page(self, img, d, s, W, H, B, P, RAD, hover, query, items):
        ft = self.font(13.5, True)
        d.text(P(34, CLIST_HEADER_Y), "友邻", font=ft, fill=INK, anchor="lm")
        d.text(P(34 + ft.getlength("友邻") / s + 8, CLIST_HEADER_Y + 1), str(len(items)),
               font=self.font(11), fill=INK_SOFT, anchor="lm")
        x0, y0, cw, ch, gx, gy, cols = 33, 156, 166, 94, 14, 8, 2
        self.last_card_rows = []
        for i, n in enumerate(items):
            cx = x0 + (i % cols) * (cw + gx)
            cy = y0 + (i // cols) * (ch + gy)
            self.last_card_rows.append((n["id"], cx, cy, cx + cw, cy + ch))
            hov = hover == ("nrow", n["id"])
            d.rounded_rectangle(B((cx, cy, cx + cw, cy + ch)), RAD(16),
                                fill=(255, 246, 252, 255) if hov else (252, 248, 255, 255),
                                outline=(255, 170, 202, 255) if hov else (238, 228, 248, 255), width=RAD(1.0))
            av = self._n_avatar(n["id"], 58)
            if av is not None:
                img.alpha_composite(av, (int(round((cx + 11) * s)), int(round((cy + 18) * s))))
                d = ImageDraw.Draw(img)
            tx = cx + 77
            d.text(P(tx, cy + 27), n["name_zh"], font=self.font(13, True), fill=INK, anchor="lm")
            d.text(P(tx, cy + 47), self._ellipsize(self.font(9.5), "%s · %s" % (n["title"], n["origin"]), cw - 86),
                   font=self.font(9.5), fill=INK_SOFT, anchor="lm")
            if n.get("limited"):
                d.text(P(tx, cy + 66), "沐雪季限定", font=self.font(9), fill=(226, 87, 142, 255), anchor="lm")
            else:
                d.text(P(tx, cy + 66), "生日 " + n["birthday"], font=self.font(9), fill=(170, 155, 186, 255), anchor="lm")
        if not items:
            d.text(P(206, 360), "没有找到相关友邻", font=self.font(12), fill=(176, 162, 192, 255), anchor="mm")
        self._draw_easter_line(d, s, P, RAD, getattr(self, "_cur_egg", ""))
        return img

    def _chip_flow(self, img, d, s, B, P, RAD, x0, y, x1, texts, bg, fg, f=None, h=22, gap=5,
                   link_section=None, hover=None, hover_bg=None, hover_fg=None, clickable=None):
        """把标签 chips 从左往右排，放不下换行；返回最后一行底部 y。

        link_section 不为空时，clickable[i] 为 True 的 chip 会登记为友邻喜恶热区
        （self.nbr_link_rects），hover == ("nbr_link", link_section, i) 时高亮。
        """
        f = f or self.font(10.5)
        cx = x0
        last = y
        for i, txt in enumerate(texts):
            w = f.getlength(txt) / s + 16
            if cx + w > x1 and cx > x0:
                cx = x0
                y += h + gap
            linked = bool(link_section) and (clickable is None or bool(clickable[i]))
            hov = linked and hover == ("nbr_link", link_section, i)
            if linked:
                self.nbr_link_rects.append((link_section, i, (cx, y, cx + w, y + h)))
            d.rounded_rectangle(B((cx, y, cx + w, y + h)), RAD(h / 2),
                                fill=(hover_bg or bg) if hov else bg)
            if hov:
                d.rounded_rectangle(B((cx, y, cx + w, y + h)), RAD(h / 2),
                                    outline=(255, 143, 190, 255), width=RAD(1.2))
            d.text(P(cx + w / 2, y + h / 2 - 0.5), txt, font=f,
                   fill=(hover_fg or fg) if hov else fg, anchor="mm")
            cx += w + 6
            last = y + h
        return last

    def _neighbor_detail(self, img, d, s, W, H, B, P, RAD, hover, nid):
        n = self.ns.by_id.get(nid) if self.ns is not None else None
        if n is None:
            return img
        self.nbr_link_rects = []
        # 返回按钮
        rb = NBR_BACK_RECT
        hov = hover == ("nback",)
        d.rounded_rectangle(B(rb), RAD(14), fill=(255, 233, 243, 255) if hov else (248, 243, 253, 255),
                            outline=(255, 168, 200, 255) if hov else (233, 221, 247, 255), width=RAD(1.0))
        d.line([P(47, 125), P(40, 132), P(47, 139)], fill=PINK_TEXT, width=RAD(1.8), joint="curve")
        d.text(P(55, 132), "返回", font=self.font(11, True), fill=PINK_TEXT, anchor="lm")
        # 标题
        d.text(P(112, 132), self._ellipsize(self.font(16, True), "%s · %s" % (n["name_zh"], n["name_en"]), 190),
               font=self.font(16, True), fill=INK, anchor="lm")
        ids = [x["id"] for x in self.ns.neighbors]
        order = ids.index(nid) + 1
        d.text(P(374, 133), "%02d / %02d" % (order, len(ids)), font=self.font(9.5),
               fill=(170, 155, 186, 255), anchor="rm")

        # 立绘（左）
        sx, sy, sw, sh = 32, 150, 204, 202
        st = self._n_standee(nid, sw, sh)
        if st is not None:
            simg, nw, nh = st
            px = int(round(sx * s)) + (int(round(sw * s)) - nw) // 2
            py = int(round(sy * s)) + (int(round(sh * s)) - nh) // 2
            img.alpha_composite(simg, (px, py))
            d = ImageDraw.Draw(img)

        # 右列信息
        tx = 246
        d.text(P(tx, 168), n["name_zh"], font=self.font(19, True), fill=INK, anchor="lm")
        d.text(P(tx, 192), n["name_en"], font=self.font(10.5), fill=INK_SOFT, anchor="lm")
        f_t = self.font(10.5, True)
        tw = f_t.getlength(n["title"]) / s + 18
        d.rounded_rectangle(B((tx, 206, tx + tw, 228)), RAD(11), fill=(255, 230, 242, 255))
        d.text(P(tx + tw / 2, 216.5), n["title"], font=f_t, fill=(214, 76, 131, 255), anchor="mm")
        d.text(P(tx, 248), "出身 · " + n["origin"], font=self.font(10.5), fill=(96, 78, 114, 255), anchor="lm")
        d.text(P(tx, 268), "生日 · " + n["birthday"], font=self.font(10.5), fill=(96, 78, 114, 255), anchor="lm")
        if n.get("limited"):
            d.text(P(tx, 290), "沐雪季限定", font=self.font(9.5, True), fill=(214, 76, 131, 255), anchor="lm")

        # 下方：最爱礼物 / 喜欢标签 / 反感标签 / 讨厌物品
        yy = 362
        f_sec = self.font(11.5, True)
        d.text(P(42, yy), "最爱礼物", font=f_sec, fill=PINK_TEXT, anchor="lm")
        d.text(P(108, yy + 1), "%d 件" % len(n["favorites"]), font=self.font(9.5), fill=(180, 160, 196, 255), anchor="lm")
        yy += 22
        f_item = self.font(10.5)
        fav = n.get("favorites", [])
        for i, it in enumerate(fav):
            ix = 42 + (i % 2) * 168
            iy = yy + (i // 2) * 26
            _txt = self._ellipsize(f_item, it["zh"], 140)
            _tw = f_item.getlength(_txt) / s
            _link = neighbor_links.target_for("favorites", it) is not None
            _hov = _link and hover == ("nbr_link", "favorites", i)
            if _link:
                _x1 = ix + 27 + _tw + 10
                self.nbr_link_rects.append(("favorites", i, (ix - 4, iy - 1, _x1, iy + 23)))
                d.rounded_rectangle(B((ix - 4, iy - 1, _x1, iy + 23)), RAD(11),
                                    fill=(255, 228, 242, 255) if _hov else (250, 245, 255, 255),
                                    outline=(255, 150, 193, 255) if _hov else (240, 231, 248, 255),
                                    width=RAD(1.0))
            ic = self._n_item(it.get("icon"), 22)
            if ic is not None:
                img.alpha_composite(ic, (int(round(ix * s)), int(round(iy * s))))
                d = ImageDraw.Draw(img)
            d.text(P(ix + 27, iy + 11), _txt, font=f_item,
                   fill=(200, 80, 135, 255) if _hov else (86, 66, 102, 255), anchor="lm")
        if fav:
            yy += ((len(fav) + 1) // 2) * 26
        else:
            d.text(P(42, yy + 8), "—", font=f_item, fill=INK_SOFT, anchor="lm")
            yy += 20
        yy += 12

        d.text(P(42, yy), "喜欢标签", font=f_sec, fill=PINK_TEXT, anchor="lm")
        yy += 20
        _likes = n.get("likes", [])
        _likes_click = [neighbor_links.target_for("likes", t) is not None for t in _likes]
        yy = self._chip_flow(img, d, s, B, P, RAD, 42, yy, 374,
                             [t["zh"] for t in _likes], (255, 233, 244, 255), (200, 80, 135, 255),
                             link_section="likes", hover=hover, clickable=_likes_click,
                             hover_bg=(255, 214, 236, 255), hover_fg=(183, 55, 115, 255))
        yy += 12
        d.text(P(42, yy), "反感标签", font=f_sec, fill=(126, 114, 150, 255), anchor="lm")
        yy += 20
        _dislikes = n.get("dislikes", [])
        _dislikes_click = [neighbor_links.target_for("dislikes", t) is not None for t in _dislikes]
        yy = self._chip_flow(img, d, s, B, P, RAD, 42, yy, 374,
                             [t["zh"] for t in _dislikes], (236, 232, 244, 255), (116, 100, 138, 255),
                             link_section="dislikes", hover=hover, clickable=_dislikes_click,
                             hover_bg=(227, 219, 240, 255), hover_fg=(96, 80, 118, 255))
        yy += 12
        d.text(P(42, yy), "讨厌物品（会被退回）", font=f_sec, fill=(126, 114, 150, 255), anchor="lm")
        yy += 20
        hates = n.get("hates", [])
        if hates:
            for i, it in enumerate(hates):
                ix = 42 + (i % 2) * 168
                iy = yy + (i // 2) * 26
                _txt = self._ellipsize(f_item, it["zh"], 140)
                _tw = f_item.getlength(_txt) / s
                _link = neighbor_links.target_for("hates", it) is not None
                _hov = _link and hover == ("nbr_link", "hates", i)
                if _link:
                    _x1 = ix + 27 + _tw + 10
                    self.nbr_link_rects.append(("hates", i, (ix - 4, iy - 1, _x1, iy + 23)))
                    d.rounded_rectangle(B((ix - 4, iy - 1, _x1, iy + 23)), RAD(11),
                                        fill=(255, 228, 242, 255) if _hov else (250, 245, 255, 255),
                                        outline=(255, 150, 193, 255) if _hov else (240, 231, 248, 255),
                                        width=RAD(1.0))
                ic = self._n_item(it.get("icon"), 22)
                if ic is not None:
                    img.alpha_composite(ic, (int(round(ix * s)), int(round(iy * s))))
                    d = ImageDraw.Draw(img)
                d.text(P(ix + 27, iy + 11), _txt, font=f_item,
                       fill=(200, 80, 135, 255) if _hov else (86, 66, 102, 255), anchor="lm")
        else:
            d.text(P(42, yy + 8), "无", font=f_item, fill=(176, 162, 192, 255), anchor="lm")
        d.text(P(206, 640), "点击喜恶词条跳转至万象筛选", font=self.font(9.0),
               fill=(170, 158, 184, 255), anchor="mm")
        return img

    # ============================================================ 设置页 ====
    def _wrap_chars(self, font, text, max_w):
        s = self.S
        lines, cur = [], ""
        for ch in str(text):
            if ch == "\n":
                lines.append(cur)
                cur = ""
                continue
            if cur and font.getlength(cur + ch) / s > max_w:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines

    # ------------------------------------------------------------ 米游社页 ---
    @staticmethod
    def _fmt_num(v):
        try:
            return "{:,}".format(int(float(str(v).replace(",", ""))))
        except Exception:
            return str(v)

    def _mys_button(self, img, hover, rect, name, label, primary=True, disabled=False, fsz=None, register=True):
        """米游社页通用按钮：返回新的 ImageDraw；可点区域登记到 self.mys_hit_rects。"""
        s = self.S
        B = lambda b: [int(round(v * s)) for v in b]
        P = lambda x, y: (int(round(x * s)), int(round(y * s)))
        RAD = lambda v: max(1, int(round(v * s)))
        if register and not disabled:
            self.mys_hit_rects[name] = rect
        hov = hover == ("mys", name)
        r = B(rect)
        h = rect[3] - rect[1]
        if disabled:
            top, bot, tcol, ol = (241, 233, 246), (236, 228, 243), (176, 160, 192, 255), (235, 224, 246, 255)
        elif primary:
            top, bot = ((255, 164, 198), (255, 122, 170)) if hov else ((255, 149, 187), (255, 110, 158))
            tcol, ol = (255, 255, 255, 255), (255, 214, 230, 255)
        else:
            top, bot = ((255, 244, 249), (251, 236, 246)) if hov else ((250, 246, 255), (247, 240, 252))
            tcol, ol = ((190, 86, 130, 255) if hov else (126, 110, 146, 255)), (235, 224, 246, 255)
        surf = _round_surface(r, RAD(15 if h >= 30 else 10), top, bot, outline=ol, ow=RAD(1.0))
        img.alpha_composite(surf, (r[0], r[1]))
        dd = ImageDraw.Draw(img)
        fs = fsz if fsz is not None else (13 if h >= 30 else 9.8)
        dd.text(P((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2 - 0.5), label,
                font=self.font(fs, True), fill=tcol, anchor="mm")
        return dd

    def _mys_page(self, img, d, s, W, H, B, P, RAD, hover, st):
        self.mys_hit_rects = {}
        logged = bool(st.get("logged_in"))
        phase = st.get("phase") or ("main" if logged else "login")
        if phase == "qr" and logged:
            phase = "main"
        title = "米游社 · 星布谷地" if (logged and phase == "main") else ("米游社 · 扫码登录" if phase == "qr" else "米游社")
        d.text(P(34, 129), title, font=self.font(16, True), fill=INK, anchor="lm")
        if logged and phase == "main":
            busy_refresh = bool(st.get("busy_refresh"))
            busy_sign = bool(st.get("busy_sign"))
            armed = bool(st.get("logout_armed"))
            label = "刷新中…" if busy_refresh else "刷新"
            d = self._mys_button(img, hover, MYS_REFRESH_RECT, "refresh", label, primary=False,
                                 disabled=(busy_refresh or busy_sign), fsz=9.8)
            d = self._mys_button(img, hover, MYS_LOGOUT_RECT, "logout", "确认退出?" if armed else "退出",
                                 primary=False, disabled=busy_sign, fsz=9.3 if armed else 9.8)
            return self._mys_main_page(img, d, s, W, H, B, P, RAD, hover, st)
        if phase == "qr":
            return self._mys_qr_page(img, d, s, W, H, B, P, RAD, hover, st)
        return self._mys_login_page(img, d, s, W, H, B, P, RAD, hover, st)

    def _mys_login_page(self, img, d, s, W, H, B, P, RAD, hover, st):
        ic = self._app_icon(int(94 * s), int(94 * s))
        if ic is not None:
            img.alpha_composite(ic, P(159, 162))
            d = ImageDraw.Draw(img)
        d.text(P(206, 280), "登录米游社", font=self.font(18, True), fill=INK, anchor="mm")
        d.text(P(206, 304), "查看星球名片 · 手动每日签到", font=self.font(11), fill=INK_SOFT, anchor="mm")
        pb = B((40, 326, 372, 452))
        panel = _round_surface(pb, RAD(18), (250, 246, 255), (255, 247, 251),
                               outline=(238, 226, 250, 255), ow=RAD(1.0))
        img.alpha_composite(panel, (pb[0], pb[1]))
        d = ImageDraw.Draw(img)
        lines = ["扫码登录，不需要输入账号密码",
                 "读取本人星布谷地角色与星球名片",
                 "签到只在你手动点击时执行，不做自动签到"]
        for i, line in enumerate(lines):
            yy = 354 + i * 30
            cx = 58
            d.polygon([P(cx, yy - 4), P(cx + 4, yy), P(cx, yy + 4), P(cx - 4, yy)], fill=(255, 160, 196, 255))
            d.text(P(72, yy), line, font=self.font(11.2), fill=(96, 78, 114, 255), anchor="lm")
        notice = st.get("notice") or {}
        if notice.get("text"):
            col = {"err": (205, 80, 90, 255), "ok": (46, 140, 90, 255)}.get(notice.get("kind"), (196, 112, 50, 255))
            ft = self.font(10.3, True)
            d.text(P(206, 472), self._ellipsize(ft, str(notice.get("text")), 316), font=ft, fill=col, anchor="mm")
        self._mys_button(img, hover, MYS_LOGIN_RECT, "login", "扫码登录", primary=True, fsz=14)
        d = ImageDraw.Draw(img)
        d.text(P(206, 544), "登录凭证仅保存在本机，约 30 天后过期", font=self.font(9.4), fill=(160, 144, 178, 255), anchor="mm")
        d.text(P(206, 561), "过期或失效后重新扫码即可", font=self.font(9.4), fill=(180, 166, 196, 255), anchor="mm")
        return img

    def _mys_qr_page(self, img, d, s, W, H, B, P, RAD, hover, st):
        status = str(st.get("qr_status") or "loading")
        pb = B((58, 146, 354, 436))
        panel = _round_surface(pb, RAD(20), (255, 255, 255), (252, 247, 255),
                               outline=(238, 226, 250, 255), ow=RAD(1.0))
        img.alpha_composite(panel, (pb[0], pb[1]))
        d = ImageDraw.Draw(img)
        qr = st.get("qr_img")
        size = 204
        qx, qy = 206 - size / 2, 162
        if qr is not None:
            try:
                qimg = qr.convert("RGB").resize((int(size * s), int(size * s)), Image.Resampling.LANCZOS).convert("RGBA")
                img.alpha_composite(qimg, P(qx, qy))
                d = ImageDraw.Draw(img)
            except Exception:
                qr = None
        if qr is None:
            txt = "正在生成二维码…" if status == "loading" else ("二维码生成失败" if status == "error" else "二维码未就绪")
            d.text(P(206, qy + size / 2 - 6), txt, font=self.font(12.5, True), fill=INK_SOFT, anchor="mm")
        elif status == "expired":
            ov = Image.new("RGBA", (int(size * s), int(size * s)), (255, 255, 255, 200))
            img.alpha_composite(ov, P(qx, qy))
            d = ImageDraw.Draw(img)
            d.text(P(206, qy + size / 2 - 8), "二维码已过期", font=self.font(14, True), fill=(120, 100, 140, 255), anchor="mm")
            d.text(P(206, qy + size / 2 + 12), "点下方「刷新二维码」", font=self.font(9.8), fill=INK_SOFT, anchor="mm")
        if status == "scanned":
            title, sub, tcol = "已扫码", "请在手机上确认登录", (226, 87, 142, 255)
        elif status in ("confirmed", "adopting"):
            title, sub, tcol = "登录成功", "正在获取星球名片与签到状态…", (66, 150, 110, 255)
        elif status == "expired":
            title, sub, tcol = "二维码已过期", "请点「刷新二维码」重新生成", (200, 110, 60, 255)
        elif status == "error":
            title, sub, tcol = "二维码获取失败", str(st.get("qr_message") or "请稍后重试"), (205, 80, 90, 255)
        elif status == "loading":
            title, sub, tcol = "正在生成二维码…", "请稍候", INK_SOFT
        else:
            title, sub, tcol = "请用米游社 App 扫一扫", str(st.get("qr_message") or "等待扫码…"), INK_SOFT
        d.text(P(206, 388), title, font=self.font(13, True), fill=tcol, anchor="mm")
        d.text(P(206, 410), self._ellipsize(self.font(10.3), sub, 276), font=self.font(10.3), fill=INK_SOFT, anchor="mm")
        self._mys_button(img, hover, MYS_QR_REFRESH_RECT, "refresh_qr", "生成中…" if status == "loading" else "刷新二维码",
                         primary=True, disabled=(status == "loading"), fsz=12)
        self._mys_button(img, hover, MYS_QR_CANCEL_RECT, "cancel", "取消", primary=False, fsz=12)
        d = ImageDraw.Draw(img)
        d.text(P(206, 512), "二维码约 3 分钟内有效，仅在本机生成", font=self.font(9.4), fill=(160, 144, 178, 255), anchor="mm")
        d.text(P(206, 528), "扫码确认后会自动返回此页面", font=self.font(9.4), fill=(180, 166, 196, 255), anchor="mm")
        return img

    def _mys_main_page(self, img, d, s, W, H, B, P, RAD, hover, st):
        prof = st.get("profile") or {}
        notice = st.get("notice") or {}
        if not prof:
            pb = B((40, 196, 372, 332))
            panel = _round_surface(pb, RAD(20), (250, 246, 255), (255, 247, 251),
                                   outline=(238, 226, 250, 255), ow=RAD(1.0))
            img.alpha_composite(panel, (pb[0], pb[1]))
            d = ImageDraw.Draw(img)
            d.text(P(206, 244), "正在获取星球名片…", font=self.font(14, True), fill=INK, anchor="mm")
            d.text(P(206, 270), "第一次读取需要几秒钟", font=self.font(10.3), fill=INK_SOFT, anchor="mm")
            if notice.get("text"):
                col = {"err": (205, 80, 90, 255), "ok": (46, 140, 90, 255)}.get(notice.get("kind"), (196, 112, 50, 255))
                ft = self.font(10.3, True)
                d.text(P(206, 300), self._ellipsize(ft, str(notice.get("text")), 300), font=ft, fill=col, anchor="mm")
            d.text(P(206, 380), "可点右上角「刷新」重试", font=self.font(9.6), fill=(170, 154, 186, 255), anchor="mm")
            return img

        sign = st.get("sign") or {}
        signed_today = bool(st.get("signed_today"))
        busy_sign = bool(st.get("busy_sign"))
        busy_refresh = bool(st.get("busy_refresh"))
        brown = _MYS_THEME["brown"]; brown_soft = _MYS_THEME["brown_soft"]

        # ---------- 星球名片（暖金渐变卡） ----------
        pc = B((32, 144, 380, 270))
        surf = _round_surface(pc, RAD(18), _MYS_THEME["warm_top"], _MYS_THEME["warm_bot"],
                              outline=_MYS_THEME["warm_line"], ow=RAD(1.1))
        img.alpha_composite(surf, (pc[0], pc[1]))
        d = ImageDraw.Draw(img)
        # 头像：粉嫩圆形 + 昵称首字
        nick = str(prof.get("nickname") or "星")
        d.ellipse(B((45, 154, 95, 204)), fill=(255, 226, 236, 255))
        d.ellipse(B((49, 158, 91, 200)), fill=(255, 150, 188, 255))
        d.text(P(70, 179), nick[:1], font=self.font(20, True), fill=(255, 255, 255, 255), anchor="mm")
        d.text(P(104, 170), nick, font=self.font(17, True), fill=brown, anchor="lm")
        d.text(P(104, 192), "UID " + str(prof.get("game_uid") or ""), font=self.font(10), fill=brown_soft, anchor="lm")
        land = str(prof.get("main_land_name") or "")
        if land and not land.endswith("星"):
            land += "星"
        if land:
            d.text(P(104, 208), "星球名 · " + land, font=self.font(9.8), fill=brown_soft, anchor="lm")
        galaxy = str(prof.get("galaxy_name") or "")
        if galaxy:
            pill = galaxy + "星系"
            fp = self.font(9.5, True)
            pw = fp.getlength(pill) / s + 16
            d.rounded_rectangle(B((364 - pw, 158, 364, 178)), RAD(10), fill=(255, 245, 228, 255),
                                outline=(246, 218, 178, 255), width=RAD(1.0))
            d.text(P(364 - pw / 2, 168), pill, font=fp, fill=(154, 100, 44, 255), anchor="mm")
        # 三项数据
        d.line([P(48, 221), P(364, 221)], fill=(252, 228, 198, 255), width=RAD(1.0))
        d.line([P(154, 227), P(154, 258)], fill=(252, 228, 198, 255), width=RAD(1.0))
        d.line([P(258, 227), P(258, 258)], fill=(252, 228, 198, 255), width=RAD(1.0))
        stats = (("已入住", "%d 天" % int(prof.get("cumulative_login_days") or 0)),
                 ("露卡树", "%d 级" % int(prof.get("planet_tree_level") or 0)),
                 ("房屋评分", str(prof.get("house_score") or "—")))
        for i, (lab, val) in enumerate(stats):
            cx = (101, 206, 311)[i]
            d.text(P(cx, 232), lab, font=self.font(9.4), fill=brown_soft, anchor="mm")
            d.text(P(cx, 248), val, font=self.font(16.5, True), fill=brown, anchor="mm")

        # ---------- 每日签到（手动） ----------
        sb = B((32, 278, 380, 390))
        surf = _round_surface(sb, RAD(17), (255, 251, 253), (255, 241, 248),
                              outline=(255, 224, 236, 255), ow=RAD(1.0))
        img.alpha_composite(surf, (sb[0], sb[1]))
        d = ImageDraw.Draw(img)
        d.text(P(48, 300), "每日签到", font=self.font(13.5, True), fill=INK, anchor="lm")
        if signed_today:
            chip_bg, chip_fg, chip_txt = (228, 246, 236, 255), (52, 142, 96, 255), "今日已签到"
        else:
            chip_bg, chip_fg, chip_txt = (255, 238, 230, 255), (208, 96, 72, 255), "今日未签到"
        d.rounded_rectangle(B((300, 289, 364, 311)), RAD(11), fill=chip_bg)
        d.text(P(332, 300), chip_txt, font=self.font(9.8, True), fill=chip_fg, anchor="mm")
        d.text(P(48, 323), "本月已签 %d 天 · 漏签 %d 天" % (int(sign.get("total_sign_day") or 0),
                                                           int(sign.get("sign_cnt_missed") or 0)),
               font=self.font(9.8), fill=(120, 100, 138, 255), anchor="lm")
        today_award = st.get("today_award") or None
        if busy_sign:
            line2, lcol = "正在签到，请稍候…", PINK_TEXT
        elif notice.get("text"):
            line2 = str(notice.get("text"))
            lcol = {"err": (205, 74, 82, 255), "ok": (46, 140, 90, 255)}.get(notice.get("kind"), (186, 120, 40, 255))
        elif signed_today:
            line2, lcol = "今天的签到已完成，明天再来吧", (60, 140, 100, 255)
        elif today_award:
            line2, lcol = "今日奖励：%s ×%d" % (today_award.get("name", ""), int(today_award.get("cnt", 1))), (186, 120, 40, 255)
        else:
            line2, lcol = "点击下方按钮手动签到", INK_SOFT
        f2 = self.font(10.0, True)
        d.text(P(48, 341), self._ellipsize(f2, line2, 316), font=f2, fill=lcol, anchor="lm")
        if signed_today:
            sr = B(MYS_SIGN_RECT)
            d.rounded_rectangle(sr, RAD(15), fill=(231, 247, 238, 255), outline=(180, 226, 202, 255), width=RAD(1.0))
            d.text(P(206, 366), "今日已签到", font=self.font(12.8, True), fill=(48, 140, 94, 255), anchor="mm")
        elif busy_sign:
            d = self._mys_button(img, hover, MYS_SIGN_RECT, "sign", "签到中…", primary=True, disabled=True, fsz=12.8)
        else:
            d = self._mys_button(img, hover, MYS_SIGN_RECT, "sign", "立即签到", primary=True,
                                 disabled=busy_refresh, fsz=12.8)
        d = ImageDraw.Draw(img)

        # ---------- 万象收藏 ----------
        cb = B((32, 398, 380, 556))
        surf = _round_surface(cb, RAD(17), (250, 246, 255), (255, 247, 250),
                              outline=(238, 226, 250, 255), ow=RAD(1.0))
        img.alpha_composite(surf, (cb[0], cb[1]))
        d = ImageDraw.Draw(img)
        d.text(P(48, 419), "万象收藏", font=self.font(13.5, True), fill=INK, anchor="lm")
        cscore = self._fmt_num(prof.get("codex_score") or 0)
        d.text(P(364, 419), "收藏值 " + cscore, font=self.font(10.0, True), fill=(186, 124, 44, 255), anchor="rm")
        pct = float(prof.get("total_percent") or 0)
        d.text(P(48, 444), "%.1f%%" % pct, font=self.font(20, True), fill=(190, 126, 44, 255), anchor="lm")
        pw_main = self.font(20, True).getlength("%.1f%%" % pct) / s
        d.text(P(48 + pw_main + 10, 446), "已收集 %s / %s" % (self._fmt_num(prof.get("total_cur") or 0),
                                                               self._fmt_num(prof.get("total_total") or 0)),
               font=self.font(10.2), fill=(120, 100, 138, 255), anchor="lm")
        # 总进度条
        bx0, bx1, by0, by1 = 48, 364, 458, 465
        d.rounded_rectangle(B((bx0, by0, bx1, by1)), RAD(3.5), fill=(241, 231, 216, 255))
        tot = float(prof.get("total_total") or 0)
        frac = max(0.0, min(1.0, (float(prof.get("total_cur") or 0) / tot) if tot > 0 else 0.0))
        if frac > 0:
            d.rounded_rectangle(B((bx0, by0, bx0 + max(7.0, (bx1 - bx0) * frac), by1)), RAD(3.5), fill=(242, 180, 78, 255))
        # 六类进度（2 列 × 3 行）
        cats = prof.get("categories") or []
        cols = ((48, 198), (212, 364))
        cat_col = {"生物": (72, 178, 162, 255), "植物": (116, 176, 86, 255), "菜肴": (212, 160, 60, 255),
                   "家具": (196, 134, 86, 255), "服饰": (198, 126, 118, 255), "杂物": (128, 146, 214, 255)}
        fc = self.font(9.5); fn = self.font(9.0)
        for i, cat in enumerate(cats[:6]):
            col = i % 2
            row = i // 2
            x0, x1 = cols[col]
            yy = 475 + row * 25
            nm = str(cat.get("name") or "")
            cur, t = int(cat.get("cur") or 0), int(cat.get("total") or 0)
            d.text(P(x0, yy + 6), nm, font=fc, fill=(94, 74, 108, 255), anchor="lm")
            d.text(P(x1, yy + 6), "%d/%d" % (cur, t), font=fn, fill=(132, 114, 150, 255), anchor="rm")
            d.rounded_rectangle(B((x0, yy + 14, x1, yy + 18)), RAD(2), fill=(238, 230, 244, 255))
            if cur > 0 and t > 0:
                fw = (x1 - x0) * min(1.0, cur / float(t))
                d.rounded_rectangle(B((x0, yy + 14, x0 + max(4.0, fw), yy + 18)), RAD(2),
                                    fill=cat_col.get(nm, (160, 140, 200, 255)))
        # ---------- 入住友邻 ----------
        nb = B((32, 562, 380, 634))
        surf = _round_surface(nb, RAD(15), (255, 250, 250), (255, 245, 248),
                              outline=(255, 228, 234, 255), ow=RAD(1.0))
        img.alpha_composite(surf, (nb[0], nb[1]))
        d = ImageDraw.Draw(img)
        nbrs = prof.get("neighbors") or []
        d.text(P(48, 578), "入住友邻", font=self.font(12, True), fill=INK, anchor="lm")
        d.text(P(48 + self.font(12, True).getlength("入住友邻") / s + 6, 579), "%d 位" % len(nbrs),
               font=self.font(9.2), fill=INK_SOFT, anchor="lm")
        chip_f = self.font(9.5)
        for i, nm in enumerate(nbrs[:8]):
            col = i % 4
            row = i // 4
            x0 = 48 + col * 80
            y0 = 590 + row * 22
            d.rounded_rectangle(B((x0, y0, x0 + 74, y0 + 18)), RAD(9), fill=(255, 246, 250, 255),
                                outline=(250, 220, 232, 255), width=RAD(1.0))
            d.text(P(x0 + 37, y0 + 8.5), self._ellipsize(chip_f, str(nm), 66), font=chip_f,
                   fill=(156, 86, 114, 255), anchor="mm")
        d.text(P(206, 648), "数据来自米游社 · 仅本人账号 · 手动签到", font=self.font(9.0),
               fill=(172, 156, 190, 255), anchor="mm")
        return img

    # ============================================================ 备忘录页 ====
    def _line_icon(self, name, col, size):
        """备忘录页 / 气泡用的线条图标：timer（秒表）、note（便签）、pencil（铅笔）。带缓存。"""
        key = (name, col, int(size))
        if key in self._line_icon_cache:
            return self._line_icon_cache[key]
        ss = 4
        S = max(16, int(size) * ss)
        c = S / 2.0
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        w = max(2, int(round(S * 0.075)))
        if name == "timer":
            cx, cy, r = c, c + S * 0.055, S * 0.265
            dr.ellipse((cx - r, cy - r, cx + r, cy + r), outline=col, width=w)
            dr.line((c, c - S * 0.40, c, c - S * 0.24), fill=col, width=w)
            dr.line((c - S * 0.10, c - S * 0.40, c + S * 0.10, c - S * 0.40), fill=col, width=w)
            dr.line((cx + r * 0.72, cy - r * 0.72, cx + r * 1.02, cy - r * 1.02), fill=col, width=w)
            dr.line((cx, cy, cx, cy - r * 0.55), fill=col, width=w)
            dr.line((cx, cy, cx + r * 0.43, cy + r * 0.20), fill=col, width=w)
            dr.ellipse((cx - w * 0.5, cy - w * 0.5, cx + w * 0.5, cy + w * 0.5), fill=col)
        elif name == "note":
            x0, y0, x1, y1 = S * 0.20, S * 0.15, S * 0.80, S * 0.85
            dr.rounded_rectangle((x0, y0, x1, y1), radius=S * 0.08, outline=col, width=w)
            fold = S * 0.18
            dr.line([(x1 - fold, y0), (x1, y0 + fold), (x1 - fold, y0 + fold), (x1 - fold, y0)],
                    fill=col, width=w, joint="curve")
            for i, frac in enumerate((0.43, 0.56, 0.69)):
                ly = S * frac
                dr.line((S * 0.32, ly, S * (0.68 if i < 2 else 0.55), ly), fill=col, width=w)
        elif name == "pencil":
            x0, y0, x1, y1 = S * 0.24, S * 0.76, S * 0.72, S * 0.28
            dr.line((x0, y0, x1, y1), fill=col, width=int(w * 1.15))
            dr.line((x0, y0, x0 + S * 0.02, y0 - S * 0.13), fill=col, width=w)
            dr.line((x0, y0, x0 + S * 0.13, y0 - S * 0.02), fill=col, width=w)
            dr.line((x0 + S * 0.36, y0 - S * 0.36, x0 + S * 0.52, y0 - S * 0.52), fill=col, width=w)
        out = im.resize((int(size), int(size)), Image.Resampling.LANCZOS)
        self._line_icon_cache[key] = out
        return out

    def _wrap_note(self, font, text, max_w, max_lines=8):
        s = self.S
        out = []
        for para in str(text or "").split("\n"):
            if para == "":
                out.append("")
                continue
            cur = ""
            for ch in para:
                if font.getlength(cur + ch) / s <= max_w or not cur:
                    cur += ch
                else:
                    out.append(cur)
                    cur = ch
            if cur:
                out.append(cur)
        if not out:
            return []
        if len(out) > max_lines:
            out = out[:max_lines]
            out[-1] = self._ellipsize(font, out[-1] + "…", max_w)
        return out

    def _farm_page(self, img, d, s, W, H, B, P, RAD, hover, query, editing, farm, scroll=0):
        """农田种植记忆板：田地列表 / 编辑形状 / 种植 / 选择作物 四个视图。

        交互热区写入 self.farm_hit_rects（[(hit_tuple, rect)]，先命中的优先），app._hit 读取。
        """
        f = farm or {}
        view = str(f.get("view") or "list")
        self.farm_hit_rects = []
        hit_list = self.farm_hit_rects

        def add_hit(key, rect):
            hit_list.append((key, tuple(rect)))

        def draw_back():
            hv = hover == ("ff_back",)
            d.rounded_rectangle(B(FARM_BACK_RECT), RAD(14),
                                fill=(255, 240, 248, 255) if hv else (252, 247, 255, 255),
                                outline=(255, 156, 196, 255) if hv else (233, 221, 247, 255),
                                width=RAD(1.2) if hv else RAD(1.0))
            d.text(P(46, 134), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
            d.text(P(64, 134), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")
            add_hit(("ff_back",), FARM_BACK_RECT)

        def draw_vscroll(track_x, y0, y1, mx, sc):
            if mx <= 0:
                return
            d.rounded_rectangle(B((track_x, y0, track_x + 3.2, y1)), RAD(2), fill=(240, 232, 248, 255))
            length = float(y1 - y0)
            th = max(26.0, length * length / (length + float(mx)))
            frac = max(0.0, min(1.0, float(sc) / float(mx)))
            ty = y0 + (length - th) * frac
            d.rounded_rectangle(B((track_x, ty, track_x + 3.2, ty + th)), RAD(2), fill=(255, 154, 196, 255))

        # ==================================================== 田地列表 ====
        if view == "list":
            d.text(P(34, 136), "农田", font=self.font(14.5, True), fill=INK, anchor="lm")
            w1 = self.font(14.5, True).getlength("农田") / s
            d.text(P(34 + w1 + 8, 137), "画布最大 20×20 · 保存在本机", font=self.font(9.5), fill=INK_SOFT, anchor="lm")
            nh = hover == ("ff_new",)
            _rb = B(FARM_NEW_RECT)
            bt = _round_surface(_rb, RAD(14), (255, 166, 198) if nh else (255, 149, 187),
                                (255, 124, 170) if nh else (255, 110, 158))
            img.alpha_composite(bt, (_rb[0], _rb[1]))
            d = ImageDraw.Draw(img)
            d.text(P((FARM_NEW_RECT[0] + FARM_NEW_RECT[2]) / 2, (FARM_NEW_RECT[1] + FARM_NEW_RECT[3]) / 2 - 0.5),
                   "＋ 新建田地", font=self.font(10.5, True), fill=(255, 255, 255, 255), anchor="mm")
            add_hit(("ff_new",), FARM_NEW_RECT)
            boards = f.get("boards") or []
            del_arm = f.get("del_arm")
            if not boards:
                d.rounded_rectangle(B((42, 222, 370, 528)), RAD(22), fill=(252, 248, 255, 255),
                                    outline=(236, 225, 247, 255), width=RAD(1.2))
                d.text(P(206, 286), "还没有田地", font=self.font(16, True), fill=INK, anchor="mm")
                d.text(P(206, 326), "点右上角「＋ 新建田地」开始", font=self.font(10.8), fill=PINK_TEXT, anchor="mm")
                d.text(P(206, 358), "选好画布大小（默认 10×10，最大 20×20）", font=self.font(9.6), fill=INK_SOFT, anchor="mm")
                d.text(P(206, 380), "确定后，点格子选上鲜花 / 水果 / 蔬菜 / 谷物", font=self.font(9.6), fill=INK_SOFT, anchor="mm")
                # 小装饰：示意一块田
                demo = {(0, 0), (0, 1), (0, 2), (0, 3), (0, 4), (0, 5),
                        (1, 0), (1, 2), (1, 4), (1, 5),
                        (2, 0), (2, 1), (2, 2), (2, 4), (3, 2), (3, 3), (3, 4)}
                gx0, gy0, cw = 206 - (6 * 18 - 4) / 2.0, 420.0, 14.0
                for rr in range(4):
                    for cc in range(6):
                        px = gx0 + cc * 18.0
                        py = gy0 + rr * 18.0
                        on = (rr, cc) in demo
                        d.rounded_rectangle(B((px, py, px + cw, py + cw)), RAD(4),
                                            fill=(196, 229, 201, 255) if on else (246, 240, 251, 255),
                                            outline=(128, 178, 136, 255) if on else (236, 228, 244, 255),
                                            width=RAD(1.0))
                d.text(P(206, 500), "田地形状确定后固定，可随时回来看种了什么", font=self.font(8.8), fill=(176, 160, 194, 255), anchor="mm")
                return img
            sc = int(scroll or 0)
            for i, bd in enumerate(boards):
                y = FARM_LIST_Y0 + i * (FARM_LIST_CARD_H + FARM_LIST_GAP) - sc
                if y < FARM_LIST_Y0 - 0.01 or y + FARM_LIST_CARD_H > FARM_LIST_VIEW_BOTTOM + 0.01:
                    continue  # 只画完整可见的卡片，避免半张卡压到标题/页脚
                bid = bd.get("id")
                renaming = f.get("rename_id") == bid
                hcard = (hover == ("ff_board", bid) or hover == ("ff_board_del", bid)
                         or hover == ("ff_board_rename", bid) or renaming)
                d.rounded_rectangle(B((32, y, 380, y + 96)), RAD(18),
                                    fill=(255, 246, 251, 255) if hcard else (255, 253, 255, 255),
                                    outline=(255, 140, 186, 255) if renaming else (
                                        (255, 160, 198, 255) if hcard else (240, 226, 249, 255)),
                                    width=RAD(1.6) if renaming else (RAD(1.3) if hcard else RAD(1.0)))
                # 缩略图（按画布尺寸自适应，最大 64×64 区域）
                tx, ty = 46.0, y + 16.0
                d.rounded_rectangle(B((tx - 4, ty - 4, tx + 68, ty + 68)), RAD(10), fill=(250, 246, 253, 255),
                                    outline=(235, 226, 246, 255), width=RAD(1.0))
                shp = bd.get("shape") or []
                rows_b = len(shp)
                cols_b = len(shp[0]) if rows_b else 0
                if rows_b and cols_b:
                    tc = 64.0 / float(max(rows_b, cols_b))
                    off_x = tx + (64.0 - cols_b * tc) / 2.0
                    off_y = ty + (64.0 - rows_b * tc) / 2.0
                    for rr in range(rows_b):
                        for cc in range(cols_b):
                            px = off_x + cc * tc
                            py = off_y + rr * tc
                            on = shp[rr][cc]
                            if on:
                                if tc >= 4:
                                    d.rounded_rectangle(B((px + 0.4, py + 0.4, px + tc - 0.4, py + tc - 0.4)), RAD(1.4),
                                                        fill=(178, 219, 184, 255))
                                else:
                                    d.rectangle(B((px, py, px + tc - 0.3, py + tc - 0.3)), fill=(178, 219, 184, 255))
                            elif tc >= 4:
                                d.rectangle(B((px + 0.4, py + 0.4, px + tc - 0.4, py + tc - 0.4)), fill=(247, 242, 251, 255))
                nshape = sum(1 for row in shp for v in row if v)
                nplant = len(bd.get("plantings") or [])
                _title = "输入新名字…" if renaming else str(bd.get("name") or "田地")
                d.text(P(126, y + 30), self._ellipsize(self.font(13.5, True), _title, 180),
                       font=self.font(13.5, True), fill=(192, 172, 204, 255) if renaming else INK, anchor="lm")
                _sub = "%d×%d · 点亮 %d 格 · 已种 %d 株" % (rows_b, cols_b, nshape, nplant)
                d.text(P(126, y + 57), self._ellipsize(self.font(9.0), _sub, 184), font=self.font(9.0),
                       fill=INK_SOFT, anchor="lm")
                # 改名按钮
                rn = farm_rename_btn_rect(y)
                hvrn = hover == ("ff_board_rename", bid) or renaming
                d.rounded_rectangle(B(rn), RAD(10),
                                    fill=(255, 236, 245, 255) if hvrn else (252, 246, 252, 255),
                                    outline=(255, 146, 188, 255) if hvrn else (242, 224, 240, 255),
                                    width=RAD(1.2) if hvrn else RAD(1.0))
                d.text(P((rn[0] + rn[2]) / 2, (rn[1] + rn[3]) / 2 - 0.5), "改名",
                       font=self.font(8.6, True), fill=(206, 80, 134, 255) if hvrn else (178, 132, 162, 255),
                       anchor="mm")
                add_hit(("ff_board_rename", bid), rn)
                # 删除按钮（两段式：先变成「确认?」再点一次才删除）
                dr = farm_del_btn_rect(y)
                hvdel = hover == ("ff_board_del", bid)
                armed = del_arm == bid
                d.rounded_rectangle(B(dr), RAD(11),
                                    fill=(255, 231, 242, 255) if (hvdel or armed) else (252, 243, 250, 255),
                                    outline=(255, 150, 190, 255) if (hvdel or armed) else (244, 220, 236, 255),
                                    width=RAD(1.0))
                d.text(P((dr[0] + dr[2]) / 2, (dr[1] + dr[3]) / 2 - 0.5), "确认?" if armed else "删除",
                       font=self.font(8.6, True), fill=(206, 80, 134, 255) if armed else (176, 128, 160, 255), anchor="mm")
                add_hit(("ff_board_del", bid), dr)
                add_hit(("ff_board", bid), (32, y, 380, y + 96))
                if armed:
                    d.text(P(126, y + 76), "再点一次删除这块田（已种内容一起删除）", font=self.font(8.6),
                           fill=(206, 80, 134, 255), anchor="lm")
            draw_vscroll(386.0, FARM_LIST_Y0, FARM_LIST_VIEW_BOTTOM, farm_list_max_scroll(len(boards)), sc)
            return img

        # ==================================================== 编辑田地形状 ====
        if view == "edit":
            draw_back()
            d.text(P(116, 136), "新建田地 · 编辑形状", font=self.font(14.5, True), fill=INK, anchor="lm")
            draft = f.get("draft")
            if not isinstance(draft, list) or not draft or not isinstance(draft[0], list):
                draft = farm_store.empty_shape()
            rows = max(1, min(farm_store.MAX_DIM, len(draft)))
            cols = max(1, min(farm_store.MAX_DIM, len(draft[0])))
            # ---- 画布尺寸控制条：行 − n + / 列 − n + / 快捷 10×10 · 15×15 · 20×20
            def _step_btn(x, y, label, key, enabled, wide=22.0, h=26.0):
                hv = enabled and hover == (key,)
                d.rounded_rectangle(B((x, y, x + wide, y + h)), RAD(8),
                                    fill=(255, 236, 245, 255) if hv else ((250, 246, 255, 255) if enabled else (245, 240, 251, 255)),
                                    outline=(255, 150, 190, 255) if hv else ((228, 214, 243, 255) if enabled else (238, 232, 246, 255)),
                                    width=RAD(1.2) if hv else RAD(1.0))
                d.text(P(x + wide / 2.0, y + h / 2.0 - 0.5), label,
                       font=self.font(12.5, True), fill=(206, 80, 134, 255) if enabled else (198, 186, 212, 255), anchor="mm")
                if enabled:
                    add_hit(key, (x, y, x + wide, y + h))
            cy0 = FARM_CTRL_Y0 + 4.0
            cy1 = FARM_CTRL_Y1 - 4.0
            fs_lbl = self.font(9.2, True)
            d.text(P(33, 173), "行", font=fs_lbl, fill=INK_SOFT, anchor="lm")
            _step_btn(48, cy0, "−", ("ff_rows_dec",), rows > farm_store.MIN_DIM)
            d.text(P(81, 173), str(rows), font=self.font(11.0, True), fill=INK, anchor="mm")
            _step_btn(92, cy0, "＋", ("ff_rows_inc",), rows < farm_store.MAX_DIM)
            d.text(P(124, 173), "列", font=fs_lbl, fill=INK_SOFT, anchor="lm")
            _step_btn(139, cy0, "−", ("ff_cols_dec",), cols > farm_store.MIN_DIM)
            d.text(P(172, 173), str(cols), font=self.font(11.0, True), fill=INK, anchor="mm")
            _step_btn(183, cy0, "＋", ("ff_cols_inc",), cols < farm_store.MAX_DIM)
            px = 214.0
            for npre in (10, 15, 20):
                rect = (px, cy0, px + 44, cy1)
                act = (rows == npre and cols == npre)
                hvp = hover == ("ff_preset", npre)
                if act:
                    _ab = B(rect)
                    bt = _round_surface(_ab, RAD(9), (255, 166, 198) if hvp else (255, 149, 187),
                                        (255, 124, 170) if hvp else (255, 110, 158))
                    img.alpha_composite(bt, (_ab[0], _ab[1]))
                    d = ImageDraw.Draw(img)
                    _tc = (255, 255, 255, 255)
                else:
                    d.rounded_rectangle(B(rect), RAD(9),
                                        fill=(255, 240, 248, 255) if hvp else (250, 246, 255, 255),
                                        outline=(255, 156, 196, 255) if hvp else (229, 216, 244, 255),
                                        width=RAD(1.2) if hvp else RAD(1.0))
                    _tc = (150, 120, 166, 255)
                d.text(P(px + 22, 173), "%d×%d" % (npre, npre), font=self.font(8.4, True), fill=_tc, anchor="mm")
                add_hit(("ff_preset", npre), rect)
                px += 48.0
            # ---- 自适应网格（1..20 行 × 1..20 列）
            gx0, gy0, cell, gap, step = farm_grid_geom(rows, cols, FARM_EDIT_GRID_Y)
            _rd = max(2, min(7, int(round(cell * 0.22))))
            _ow = max(1.0, cell * 0.032)
            n_on = 0
            for r in range(rows):
                for c in range(cols):
                    xx = gx0 + c * step
                    yy = gy0 + r * step
                    rect = (xx, yy, xx + cell, yy + cell)
                    on = bool(draft[r][c]) if r < len(draft) and c < len(draft[r]) else False
                    hv = hover == ("ff_cell", r, c)
                    if on:
                        n_on += 1
                        d.rounded_rectangle(B(rect), RAD(_rd),
                                            fill=(225, 246, 226, 255) if hv else (206, 236, 209, 255),
                                            outline=(255, 140, 186, 255) if hv else (126, 178, 136, 255),
                                            width=RAD(_ow * 1.8) if hv else RAD(_ow))
                    else:
                        d.rounded_rectangle(B(rect), RAD(_rd),
                                            fill=(255, 240, 248, 255) if hv else (251, 247, 254, 255),
                                            outline=(255, 156, 196, 255) if hv else (234, 225, 243, 255),
                                            width=RAD(_ow * 1.5) if hv else RAD(_ow))
                    add_hit(("ff_cell", r, c), rect)
            _ct = ("已点亮 %d 格 · 画布 %d×%d · 确定后固定" % (n_on, rows, cols)) if n_on else ("还没有点亮格子 · 画布 %d×%d" % (rows, cols))
            d.text(P(206, 570), _ct, font=self.font(10.2, True),
                   fill=PINK_TEXT if n_on else INK_SOFT, anchor="mm")
            _ht = "点格子点亮 / 取消 · − ＋ 改画布保留已点亮格子 · 最多 20×20"
            d.text(P(206, 591), self._ellipsize(self.font(8.9), _ht, 340), font=self.font(8.9),
                   fill=INK_SOFT, anchor="mm")
            ch = hover == ("ff_clear",)
            d.rounded_rectangle(B(FARM_EDIT_CLEAR_RECT), RAD(15),
                                fill=(255, 238, 246, 255) if ch else (250, 246, 255, 255),
                                outline=(255, 156, 196, 255) if ch else (229, 216, 244, 255),
                                width=RAD(1.3) if ch else RAD(1.0))
            d.text(P((FARM_EDIT_CLEAR_RECT[0] + FARM_EDIT_CLEAR_RECT[2]) / 2,
                     (FARM_EDIT_CLEAR_RECT[1] + FARM_EDIT_CLEAR_RECT[3]) / 2 - 0.5),
                   "清空", font=self.font(12, True), fill=(206, 80, 134, 255), anchor="mm")
            add_hit(("ff_clear",), FARM_EDIT_CLEAR_RECT)
            if n_on > 0:
                dh = hover == ("ff_done",)
                drb = B(FARM_EDIT_DONE_RECT)
                bt = _round_surface(drb, RAD(15), (255, 166, 198) if dh else (255, 149, 187),
                                    (255, 124, 170) if dh else (255, 110, 158))
                img.alpha_composite(bt, (drb[0], drb[1]))
                d = ImageDraw.Draw(img)
                d.text(P((FARM_EDIT_DONE_RECT[0] + FARM_EDIT_DONE_RECT[2]) / 2,
                         (FARM_EDIT_DONE_RECT[1] + FARM_EDIT_DONE_RECT[3]) / 2 - 0.5),
                       "确定 · 开始种植", font=self.font(12, True), fill=(255, 255, 255, 255), anchor="mm")
                add_hit(("ff_done",), FARM_EDIT_DONE_RECT)
            else:
                d.rounded_rectangle(B(FARM_EDIT_DONE_RECT), RAD(15), fill=(240, 232, 248, 255))
                d.text(P((FARM_EDIT_DONE_RECT[0] + FARM_EDIT_DONE_RECT[2]) / 2,
                         (FARM_EDIT_DONE_RECT[1] + FARM_EDIT_DONE_RECT[3]) / 2 - 0.5),
                       "确定 · 开始种植", font=self.font(12, True), fill=(178, 162, 194, 255), anchor="mm")
            return img

        # ==================================================== 种植界面 ====
        if view == "field":
            draw_back()
            cat = self.farm_catalog
            boards = f.get("boards") or []
            board = None
            for b in boards:
                if b.get("id") == f.get("board_id"):
                    board = b
                    break
            if board is None:
                d.text(P(206, 320), "田地不存在", font=self.font(13, True), fill=INK_SOFT, anchor="mm")
                return img
            name = str(board.get("name") or "田地")
            d.text(P(116, 136), self._ellipsize(self.font(14.5, True), name, 128), font=self.font(14.5, True),
                   fill=INK, anchor="lm")
            shape = board.get("shape") or farm_store.empty_shape()
            rows = len(shape)
            cols = len(shape[0]) if rows else 0
            plantings = [p for p in (board.get("plantings") or []) if p.get("uid") in cat]
            n_cells = sum(1 for row in shape for v in row if v)
            n_occ = sum(cat[p["uid"]]["size"] ** 2 for p in plantings)
            d.text(P(380, 137), "地块 %d 格 · 已种 %d 格" % (n_cells, n_occ), font=self.font(9.0),
                   fill=INK_SOFT, anchor="rm")
            # ---- 当前作物按钮 & 橡皮擦
            brush_uid = f.get("brush")
            brush_info = cat.get(brush_uid) if brush_uid else None
            if brush_info is None:
                brush_uid = None
            eraser = bool(f.get("eraser"))
            bhv = hover == ("ff_brush",)
            br = FARM_BRUSH_RECT
            if brush_info is not None:
                d.rounded_rectangle(B(br), RAD(15),
                                    fill=(255, 243, 250, 255) if bhv else (255, 252, 255, 255),
                                    outline=(255, 138, 180, 255) if bhv else (255, 176, 208, 255),
                                    width=RAD(1.5) if bhv else RAD(1.2))
                ic = self._wx_icon(brush_info, 24)
                if ic is not None:
                    img.alpha_composite(ic, P(br[0] + 8, br[1] + 7))
                    d = ImageDraw.Draw(img)
                nm = self._ellipsize(self.font(10.6, True), brush_info["name"], 116)
                d.text(P(br[0] + 38, (br[1] + br[3]) / 2 - 0.5), nm, font=self.font(10.6, True), fill=INK, anchor="lm")
                if brush_info["size"] == 2:
                    bx = br[2] - 46
                    d.rounded_rectangle(B((bx, br[1] + 11, br[2] - 22, br[1] + 28)), RAD(7),
                                        fill=(255, 235, 209, 255), outline=(212, 160, 86, 255), width=RAD(1.0))
                    d.text(P((bx + br[2] - 22) / 2, br[1] + 19), "2×2", font=self.font(7.8, True),
                           fill=(150, 100, 32, 255), anchor="mm")
                _cyb = (br[1] + br[3]) / 2.0
                d.line([P(br[2] - 16, _cyb - 2.5), P(br[2] - 11, _cyb + 2.5), P(br[2] - 6, _cyb - 2.5)],
                       fill=(200, 130, 164, 255), width=RAD(1.7), joint="curve")
            else:
                _bb = B(br)
                bt = _round_surface(_bb, RAD(15), (255, 166, 198) if bhv else (255, 149, 187),
                                    (255, 124, 170) if bhv else (255, 110, 158))
                img.alpha_composite(bt, (_bb[0], _bb[1]))
                d = ImageDraw.Draw(img)
                d.text(P((br[0] + br[2]) / 2, (br[1] + br[3]) / 2 - 0.5), "＋ 选择作物",
                       font=self.font(11.2, True), fill=(255, 255, 255, 255), anchor="mm")
            add_hit(("ff_brush",), br)
            er = FARM_ERASER_RECT
            ehv = hover == ("ff_eraser",)
            if eraser:
                _eb = B(er)
                bt = _round_surface(_eb, RAD(15), (255, 166, 198) if ehv else (255, 149, 187),
                                    (255, 124, 170) if ehv else (255, 110, 158))
                img.alpha_composite(bt, (_eb[0], _eb[1]))
                d = ImageDraw.Draw(img)
                d.text(P((er[0] + er[2]) / 2, (er[1] + er[3]) / 2 - 0.5), "橡皮擦 · 开",
                       font=self.font(10.4, True), fill=(255, 255, 255, 255), anchor="mm")
            else:
                d.rounded_rectangle(B(er), RAD(15),
                                    fill=(255, 240, 248, 255) if ehv else (248, 243, 253, 255),
                                    outline=(255, 156, 196, 255) if ehv else (233, 221, 247, 255),
                                    width=RAD(1.3) if ehv else RAD(1.0))
                d.text(P((er[0] + er[2]) / 2, (er[1] + er[3]) / 2 - 0.5), "橡皮擦",
                       font=self.font(10.4, True), fill=(126, 110, 146, 255), anchor="mm")
            add_hit(("ff_eraser",), er)
            # ---- 自适应网格（行×列，最大 20×20）
            gx0, gy0, cell, gap, step = farm_grid_geom(rows, cols, FARM_FIELD_GRID_Y)
            _base_rd = max(2, min(7, int(round(cell * 0.22))))
            _ow = max(1.0, cell * 0.032)
            occ = {}
            for p in plantings:
                sz = cat[p["uid"]]["size"]
                for dr in range(sz):
                    for dc in range(sz):
                        occ[(p["r"] + dr, p["c"] + dc)] = p
            for r in range(rows):
                for c in range(cols):
                    xx = gx0 + c * step
                    yy = gy0 + r * step
                    rect = (xx, yy, xx + cell, yy + cell)
                    if not shape[r][c]:
                        d.rounded_rectangle(B(rect), RAD(_base_rd), fill=(251, 248, 254, 255),
                                            outline=(244, 238, 249, 255), width=RAD(_ow))
                        continue
                    hv = hover == ("ff_cell", r, c)
                    if (r, c) not in occ:
                        d.rounded_rectangle(B(rect), RAD(_base_rd),
                                            fill=(255, 240, 248, 255) if hv else (250, 247, 254, 255),
                                            outline=(255, 150, 190, 255) if hv else (233, 222, 244, 255),
                                            width=RAD(_ow * 1.6) if hv else RAD(_ow))
                    else:
                        d.rounded_rectangle(B(rect), RAD(_base_rd), fill=(255, 253, 255, 255),
                                            outline=(243, 235, 250, 255), width=RAD(_ow * 0.8))
                    add_hit(("ff_cell", r, c), rect)
            hov_p = None
            if hover and hover[0] == "ff_cell" and len(hover) >= 3:
                hov_p = occ.get((hover[1], hover[2]))
            # 先画 1×1，再画 2×2 果王（跨四格大图标）
            icon_1 = max(8, int(round(cell * 0.92)))
            for p in plantings:
                info = cat[p["uid"]]
                if info["size"] != 1:
                    continue
                xx = gx0 + p["c"] * step
                yy = gy0 + p["r"] * step
                cx = xx + cell / 2.0
                cy = yy + cell / 2.0
                if hov_p is p:
                    _ov = max(1.2, cell * 0.05)
                    d.rounded_rectangle(B((xx - _ov, yy - _ov, xx + cell + _ov, yy + cell + _ov)),
                                        RAD(_base_rd + 1), outline=(255, 130, 180, 255), width=RAD(max(1.6, _ow * 1.9)))
                ic = self._wx_icon(info, icon_1)
                if ic is not None:
                    img.alpha_composite(ic, (int(round(cx * s - ic.width / 2)), int(round(cy * s - ic.height / 2))))
                    d = ImageDraw.Draw(img)
            big_w = cell * 2 + gap
            icon_2 = max(16, int(round(big_w * 0.92)))
            _rd2 = max(3, min(10, int(round(big_w * 0.15))))
            for p in plantings:
                info = cat[p["uid"]]
                if info["size"] != 2:
                    continue
                xx = gx0 + p["c"] * step
                yy = gy0 + p["r"] * step
                hv_p = hov_p is p
                d.rounded_rectangle(B((xx, yy, xx + big_w, yy + big_w)), RAD(_rd2), fill=(255, 252, 255, 255),
                                    outline=None if hv_p else (224, 184, 112, 255), width=RAD(max(1.0, _ow)))
                ic = self._wx_icon(info, icon_2)
                if ic is not None:
                    img.alpha_composite(ic, (int(round((xx + big_w / 2.0) * s - ic.width / 2)),
                                             int(round((yy + big_w / 2.0) * s - ic.height / 2))))
                    d = ImageDraw.Draw(img)
                if hv_p:
                    _ov = max(1.2, cell * 0.05)
                    d.rounded_rectangle(B((xx - _ov, yy - _ov, xx + big_w + _ov, yy + big_w + _ov)), RAD(_rd2 + 1),
                                        outline=(255, 130, 180, 255), width=RAD(max(1.8, _ow * 2.0)))
            # ---- 状态行 + 悬停说明
            msg = str(f.get("msg") or "")
            fh = self.font(9.6)
            if msg:
                st_txt, st_col = msg, (214, 78, 132, 255)
            elif eraser:
                st_txt, st_col = "橡皮擦：点格子清除整株（果王 2×2 一起清除）", INK_SOFT
            elif brush_info is not None:
                if brush_info["size"] == 2:
                    st_txt, st_col = "果王占 2×2：点左上角空格放置（4 格都要在田地里且为空）", (176, 116, 46, 255)
                else:
                    st_txt, st_col = "点格子种下「%s」，可连续点多个格子" % brush_info["name"], PINK_TEXT
            else:
                st_txt, st_col = "先点「选择作物」，再点格子记录种了什么", INK_SOFT
            d.text(P(206, 584), self._ellipsize(fh, st_txt, 334), font=fh, fill=st_col, anchor="mm")
            fh2 = self.font(9.4)
            if hov_p is not None:
                hi = cat[hov_p["uid"]]
                htxt = "已种：%s · %s%s" % (hi["name"], hi["tier"], " · 占 2×2" if hi["size"] == 2 else "")
                hcol = INK
            elif hover and hover[0] == "ff_cell" and len(hover) >= 3:
                hcol = INK_SOFT
                if eraser:
                    htxt = "空格 · 点一下不会有变化"
                elif brush_info is not None:
                    if brush_info["size"] == 2:
                        htxt = "空格 · 点它作为果王左上角（需 2×2 都为空）"
                    else:
                        htxt = "空格 · 点一下种下「%s」" % brush_info["name"]
                else:
                    htxt = "空格 · 点一下打开选择作物"
            else:
                htxt, hcol = "每一格都会记住你种下的植物 · 自动保存", (176, 160, 194, 255)
            d.text(P(206, 616), self._ellipsize(fh2, htxt, 338), font=fh2, fill=hcol, anchor="mm")
            return img

        # ==================================================== 选择作物 ====
        if view == "picker":
            draw_back()
            d.text(P(116, 136), "选择作物", font=self.font(14.5, True), fill=INK, anchor="lm")
            items = f.get("items") or []
            d.text(P(380, 137), "共 %d 种" % len(items), font=self.font(9.2), fill=INK_SOFT, anchor="rm")
            eh = editing or hover == ("ff_search",)
            d.rounded_rectangle(B(FARM_SEARCH_RECT), RAD(15), fill=(255, 252, 255, 255),
                                outline=(255, 150, 190, 255) if eh else (236, 226, 248, 255),
                                width=RAD(1.5) if eh else RAD(1.0))
            if not editing:
                if query:
                    d.text(P(52, 176), self._ellipsize(self.font(10.5), query, 286), font=self.font(10.5),
                           fill=INK, anchor="lm")
                else:
                    d.text(P(52, 176), "搜索鲜花 / 水果 / 蔬菜 / 谷物…", font=self.font(10.5),
                           fill=(176, 160, 194, 255), anchor="lm")
                if query:
                    clh = hover == ("ff_search_clear",)
                    d.ellipse(B((350, 166, 370, 186)), fill=(255, 234, 243, 255) if clh else (246, 240, 250, 255))
                    d.text(P(360, 175.5), "×", font=self.font(11, True), fill=(190, 110, 146, 255), anchor="mm")
                    add_hit(("ff_search_clear",), FARM_SEARCH_CLEAR_RECT)
            add_hit(("ff_search",), FARM_SEARCH_RECT)
            cat_cur = str(f.get("cat") or "all")
            fcb = self.font(10.2, True)
            x = 32.0
            for key, label in farm_store.FARM_CATS:
                cw = fcb.getlength(label) / s + 22
                rect = (x, FARM_CAT_Y0, x + cw, FARM_CAT_Y1)
                active = (cat_cur == key)
                hvc = hover == ("ff_cat", key)
                if active:
                    _ab = B(rect)
                    bt = _round_surface(_ab, RAD(15), (255, 166, 198) if hvc else (255, 149, 187),
                                        (255, 124, 170) if hvc else (255, 110, 158))
                    img.alpha_composite(bt, (_ab[0], _ab[1]))
                    d = ImageDraw.Draw(img)
                    d.text(P((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2 - 0.5), label, font=fcb,
                           fill=(255, 255, 255, 255), anchor="mm")
                else:
                    d.rounded_rectangle(B(rect), RAD(15),
                                        fill=(255, 240, 248, 255) if hvc else (248, 243, 253, 255),
                                        outline=(255, 156, 196, 255) if hvc else (233, 221, 247, 255),
                                        width=RAD(1.2) if hvc else RAD(1.0))
                    d.text(P((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2 - 0.5), label,
                           font=self.font(10.2), fill=(110, 94, 128, 255), anchor="mm")
                add_hit(("ff_cat", key), rect)
                x += cw + 6
            sc = int(scroll or 0)
            for idx, uid in enumerate(items):
                info = self.farm_catalog.get(uid)
                if info is None:
                    continue
                row, col = divmod(idx, FARM_PICK_COLS)
                cx0 = FARM_PICK_X0 + col * (FARM_PICK_CARD_W + FARM_PICK_GAP)
                cy0 = FARM_PICK_TOP + row * FARM_PICK_ROW_H - sc
                if cy0 < FARM_PICK_TOP - 0.01 or cy0 + FARM_PICK_CARD_H > FARM_PICK_BOTTOM + 0.01:
                    continue  # 只画完整可见的卡片
                rect = (cx0, cy0, cx0 + FARM_PICK_CARD_W, cy0 + FARM_PICK_CARD_H)
                hv = hover == ("ff_pick", uid)
                d.rounded_rectangle(B(rect), RAD(14), fill=(255, 244, 250, 255) if hv else (255, 253, 255, 255),
                                    outline=(255, 150, 192, 255) if hv else (240, 228, 248, 255),
                                    width=RAD(1.6) if hv else RAD(1.0))
                ic = self._wx_icon(info, 54)
                if ic is not None:
                    img.alpha_composite(ic, P(cx0 + (FARM_PICK_CARD_W - 54) / 2, cy0 + 7))
                    d = ImageDraw.Draw(img)
                nm = self._ellipsize(self.font(9.4), info["name"], 74)
                d.text(P(cx0 + FARM_PICK_CARD_W / 2, cy0 + 78), nm, font=self.font(9.4), fill=INK, anchor="mm")
                if info["size"] == 2:
                    bx0 = cx0 + FARM_PICK_CARD_W - 37
                    d.rounded_rectangle(B((bx0, cy0 + 6, cx0 + FARM_PICK_CARD_W - 5, cy0 + 22)), RAD(7),
                                        fill=(255, 236, 211, 255), outline=(216, 164, 90, 255), width=RAD(1.0))
                    d.text(P((bx0 + cx0 + FARM_PICK_CARD_W - 5) / 2, cy0 + 14.2), "2×2",
                           font=self.font(7.6, True), fill=(152, 100, 30, 255), anchor="mm")
                add_hit(("ff_pick", uid), rect)
            draw_vscroll(386.0, FARM_PICK_TOP, FARM_PICK_BOTTOM, farm_picker_max_scroll(len(items)), sc)
            if not items:
                d.text(P(206, 420), "没有找到相关植物", font=self.font(12.5, True), fill=INK_SOFT, anchor="mm")
                d.text(P(206, 448), "换一个分类或关键词试试", font=self.font(9.5), fill=(176, 160, 194, 255), anchor="mm")
            return img

        d.text(P(206, 300), "农田", font=self.font(14.5, True), fill=INK, anchor="mm")
        return img

    def _memo_page(self, img, d, s, W, H, B, P, RAD, hover, memo, note_editing=False):
        from memo import fmt_hms
        m = memo or {}
        st = str(m.get("state", "idle"))
        dur = int(m.get("duration", 0) or 0)
        rem = int(m.get("remaining", 0) or 0)
        prog = max(0.0, min(1.0, float(m.get("progress", 0.0) or 0.0)))
        hint = str(m.get("hint", "") or "")
        note = str(m.get("note", "") or "")
        time_editing = bool(m.get("time_editing", False))
        # 页面标题
        d.text(P(34, 136), "备忘录", font=self.font(14.5, True), fill=INK, anchor="lm")
        _hw = self.font(14.5, True).getlength("备忘录") / s
        d.text(P(34 + _hw + 8, 137), "肥料筒计时 · 便签", font=self.font(9.8), fill=INK_SOFT, anchor="lm")
        # ---------------- 肥料筒计时卡 ----------------
        _tb = B(MEMO_TIMER_CARD)
        card = _round_surface(_tb, RAD(20), (255, 253, 255), (250, 244, 255),
                              outline=(240, 226, 249, 255), ow=RAD(1.0))
        img.alpha_composite(card, (_tb[0], _tb[1]))
        d = ImageDraw.Draw(img)
        ic = self._line_icon("timer", (206, 92, 140, 255), int(24 * s))
        img.alpha_composite(ic, P(48, 168))
        d = ImageDraw.Draw(img)
        d.text(P(80, 180), "肥料筒计时", font=self.font(15, True), fill=INK, anchor="lm")
        stat_lbl = {"idle": "待开始", "running": "计时中", "done": "已完成"}.get(st, "待开始")
        sf = self.font(9.2, True)
        sw = sf.getlength(stat_lbl) / s + 22
        d.rounded_rectangle(B((366 - sw, 168, 366, 191)), RAD(11),
                            fill=(255, 231, 242, 255) if st != "idle" else (244, 237, 252, 255))
        d.text(P(366 - sw / 2, 179.0), stat_lbl, font=sf,
               fill=PINK_TEXT if st != "idle" else (136, 118, 158, 255), anchor="mm")
        # 大号时间 / 到点提示
        if st == "done":
            d.text(P(206, 222), "可以收肥料了", font=self.font(25, True), fill=(224, 78, 138, 255), anchor="mm")
        else:
            big = fmt_hms(rem if st == "running" else dur)
            d.text(P(206, 223), big, font=self.font(33, True),
                   fill=(75, 58, 87, 255) if st == "idle" else (198, 76, 132, 255), anchor="mm")
        # 精确时间胶囊 / 状态信息胶囊
        tr = MEMO_TIME_RECT
        if st == "idle":
            thov = hover == ("memo_time",)
            tediting = bool(m.get("time_editing", False))
            d.rounded_rectangle(B(tr), RAD(14), fill=(246, 240, 250, 255),
                                outline=(255, 160, 198, 255) if (thov or tediting) else (229, 216, 244, 255),
                                width=RAD(1.4) if (thov or tediting) else RAD(1.0))
            pic = self._line_icon("pencil", (176, 142, 190, 255), int(13 * s))
            img.alpha_composite(pic, P(139, 257))
            d = ImageDraw.Draw(img)
            if not time_editing:
                d.text(P(208, 263.5), fmt_hms(dur), font=self.font(10.8, True), fill=(96, 76, 116, 255), anchor="mm")
        elif st == "running":
            d.rounded_rectangle(B(tr), RAD(14), fill=(255, 241, 248, 255), outline=(255, 198, 222, 255), width=RAD(1.0))
            _end = time.strftime("%H:%M", time.localtime(float(m.get("end_at") or 0)))
            d.text(P(206, 263.5), "结束时间 %s" % _end, font=self.font(10.0, True), fill=(186, 86, 132, 255), anchor="mm")
        else:
            d.rounded_rectangle(B(tr), RAD(14), fill=(255, 243, 249, 255), outline=(255, 205, 226, 255), width=RAD(1.0))
            d.text(P(206, 263.5), "本次时长 " + fmt_hms(dur), font=self.font(9.8, True), fill=(186, 86, 132, 255), anchor="mm")
        # 提示行
        if hint:
            _ht, _hc = hint, (206, 92, 138, 255)
        elif st == "idle":
            _ht, _hc = "拖动滑块调时 · 点时间可精确输入（最长 24:00:00）", INK_SOFT
        elif st == "running":
            _ht, _hc = "到点会提醒你 · 只可取消本次计时", INK_SOFT
        else:
            _ht, _hc = "点「取消」清除提醒，或点「开始计时」再来一轮", INK_SOFT
        d.text(P(206, 292), self._ellipsize(self.font(8.8), _ht, 328), font=self.font(8.8), fill=_hc, anchor="mm")
        # 滑块 / 进度条
        x0, x1, y = MEMO_SLIDER_X0, MEMO_SLIDER_X1, MEMO_SLIDER_Y
        d.rounded_rectangle(B((x0, y - 3, x1, y + 3)), RAD(3), fill=(232, 223, 244, 255))
        thx = x0 + (x1 - x0) * prog
        if thx > x0 + 1:
            d.rounded_rectangle(B((x0, y - 3, thx, y + 3)), RAD(3), fill=(255, 150, 190, 255))
        active_slider = (st == "idle") and (hover == ("memo_slider",))
        _tr = 9 if active_slider else 8
        d.ellipse(B((thx - _tr, y - _tr, thx + _tr, y + _tr)), fill=(255, 255, 255, 255),
                  outline=(255, 138, 180, 255), width=RAD(2.2))
        d.ellipse(B((thx - 2.2, y - 2.2, thx + 2.2, y + 2.2)), fill=(255, 138, 180, 255))
        _lf = self.font(8.2)
        for frac, lab in ((0.0, "0h"), (0.25, "6h"), (0.5, "12h"), (0.75, "18h"), (1.0, "24h")):
            d.text(P(x0 + (x1 - x0) * frac, 324), lab, font=_lf, fill=(160, 144, 178, 255), anchor="mm")
        # 按钮：取消 / 开始计时（只有一个筒，不做暂停/多个）
        start_enabled = (st != "running") and dur > 0
        cancel_enabled = st in ("running", "done")
        cr = MEMO_CANCEL_RECT
        chov = cancel_enabled and hover == ("memo_cancel",)
        d.rounded_rectangle(B(cr), RAD(15), fill=(255, 236, 245, 255) if chov else (250, 246, 255, 255),
                            outline=(255, 160, 198, 255) if chov else (229, 216, 244, 255), width=RAD(1.2))
        d.text(P((cr[0] + cr[2]) / 2, (cr[1] + cr[3]) / 2 - 0.5), "取消", font=self.font(12, True),
               fill=(206, 80, 134, 255) if cancel_enabled else (196, 184, 210, 255), anchor="mm")
        sr = MEMO_START_RECT
        shov = start_enabled and hover == ("memo_start",)
        if start_enabled:
            _sb = B(sr)
            bt = _round_surface(_sb, RAD(15), (255, 166, 198) if shov else (255, 149, 187),
                                (255, 124, 170) if shov else (255, 110, 158))
            img.alpha_composite(bt, (_sb[0], _sb[1]))
            d = ImageDraw.Draw(img)
            _tc = (255, 255, 255, 255)
        else:
            d.rounded_rectangle(B(sr), RAD(15), fill=(240, 232, 248, 255))
            _tc = (178, 162, 194, 255)
        d.text(P((sr[0] + sr[2]) / 2, (sr[1] + sr[3]) / 2 - 0.5), "开始计时", font=self.font(12, True), fill=_tc, anchor="mm")
        # ---------------- 便签卡 ----------------
        _nb = B(MEMO_NOTE_CARD)
        ncard = _round_surface(_nb, RAD(20), (255, 252, 244), (255, 247, 235),
                               outline=(248, 224, 205, 255), ow=RAD(1.0))
        img.alpha_composite(ncard, (_nb[0], _nb[1]))
        d = ImageDraw.Draw(img)
        # 顶部小胶带装饰
        _tw, _th = int(72 * s), int(18 * s)
        tape = Image.new("RGBA", (_tw, _th), (0, 0, 0, 0))
        _td = ImageDraw.Draw(tape)
        _td.rounded_rectangle((0, 0, _tw - 1, _th - 1), radius=int(4 * s), fill=(255, 178, 208, 160))
        _td.line([(int(_tw * 0.22), 0), (int(_tw * 0.10), _th)], fill=(255, 255, 255, 110), width=int(3 * s))
        _td.line([(int(_tw * 0.72), 0), (int(_tw * 0.60), _th)], fill=(255, 255, 255, 110), width=int(3 * s))
        tape = tape.rotate(-3, resample=Image.Resampling.BICUBIC, expand=True)
        img.alpha_composite(tape, (int(206 * s - tape.width / 2), int(406 * s - tape.height / 2)))
        d = ImageDraw.Draw(img)
        _ni = self._line_icon("note", (150, 112, 170, 255), int(23 * s))
        img.alpha_composite(_ni, P(48, 420))
        d = ImageDraw.Draw(img)
        d.text(P(80, 432), "便签", font=self.font(14.5, True), fill=INK, anchor="lm")
        if note_editing:
            d.text(P(366, 432), "编辑中…", font=self.font(9.2, True), fill=PINK_TEXT, anchor="rm")
        else:
            _pi = self._line_icon("pencil", (176, 142, 190, 255), int(13 * s))
            img.alpha_composite(_pi, P(324, 425))
            d = ImageDraw.Draw(img)
            d.text(P(366, 432), "点此编辑", font=self.font(9.0), fill=(166, 148, 184, 255), anchor="rm")
        # 横线纸 + 便签内容
        _body_y = 454.0
        for i in range(8):
            ly = _body_y + i * 22 + 18
            d.line([P(50, ly), P(362, ly)], fill=(244, 231, 217, 255), width=RAD(1.0))
        if not note_editing:
            _nf = self.font(10.8)
            if not note.strip():
                d.text(P(50, _body_y + 1), "点这里记点什么……", font=_nf, fill=(186, 170, 180, 255), anchor="la")
            else:
                _nl = self._wrap_note(_nf, note, 310, max_lines=8)
                for i, ln in enumerate(_nl):
                    d.text(P(50, _body_y + i * 22 - 1), ln, font=_nf, fill=(82, 64, 98, 255), anchor="la")
        return img

    def render_memo_bubble(self, tail="left"):
        """最小化时到点气泡：带小尖尖的真实气泡形状，只保留居中主文字（左尖/右尖两版）。"""
        key = ("bubble", tail, self.S)
        if key in self._bubble_cache:
            return self._bubble_cache[key]
        s = 2
        Wb, Hb = MEMO_BUBBLE_SIZE
        Wp, Hp = Wb * s, Hb * s

        def B(b):
            return [int(round(v * s)) for v in b]

        def P(x, y):
            return (int(round(x * s)), int(round(y * s)))

        def RAD(v):
            return max(1, int(round(v * s)))

        # 1) 气泡形状蒙版：圆角主体 + 顶部小尖尖（指向图标）
        mask = Image.new("L", (Wp, Hp), 0)
        md = ImageDraw.Draw(mask)
        md.rounded_rectangle(B((4, 16, Wb - 4, Hb - 5)), RAD(17), fill=255)
        if tail == "right":
            poly = [(158, 3), (126, 20), (152, 20)]
        else:
            poly = [(18, 3), (50, 20), (24, 20)]
        md.polygon([P(x, y) for x, y in poly], fill=255)
        # 2) 柔和阴影
        sh_mask = Image.new("L", (Wp, Hp), 0)
        sh_mask.paste(mask, (int(round(1.5 * s)), int(round(2.5 * s))))
        sh_blur = sh_mask.filter(ImageFilter.GaussianBlur(RAD(3.0)))
        img = Image.new("RGBA", (Wp, Hp), (0, 0, 0, 0))
        shadow = Image.new("RGBA", (Wp, Hp), (110, 64, 104, 255))
        shadow.putalpha(sh_blur.point(lambda v: int(v * 0.34)))
        img.alpha_composite(shadow)
        # 3) 粉色描边（形状膨胀 - 原形状）
        k = max(3, int(round(1.6 * s)) * 2 + 1)
        dil = mask.filter(ImageFilter.MaxFilter(k))
        oa = np.clip(np.asarray(dil).astype(np.int16) - np.asarray(mask).astype(np.int16), 0, 255).astype(np.uint8)
        outline = Image.new("RGBA", (Wp, Hp), (255, 164, 202, 255))
        outline.putalpha(Image.fromarray(oa, "L"))
        img.alpha_composite(outline)
        # 4) 白粉渐变填充
        arr = np.zeros((Hp, Wp, 4), dtype=np.uint8)
        top = np.array([255.0, 253.0, 255.0])
        bot = np.array([255.0, 242.0, 250.0])
        tt = np.linspace(0.0, 1.0, Hp, dtype=np.float32)[:, None, None]
        arr[:, :, :3] = (top[None, None, :] * (1.0 - tt) + bot[None, None, :] * tt).astype(np.uint8)
        arr[:, :, 3] = 255
        fill = Image.fromarray(arr, "RGBA")
        fill.putalpha(mask)
        img.alpha_composite(fill)
        # 5) 只保留主文字，水平垂直居中
        d = ImageDraw.Draw(img)
        d.text(P(Wb / 2.0, (16 + Hb - 5) / 2.0), "可以收肥料了", font=self.font(14.0, True),
               fill=(88, 58, 104, 255), anchor="mm")
        out = self._down(img)
        self._bubble_cache[key] = out
        return out

    # ============================================================ 万象页 ====
    def _wx_icon(self, item, size):
        """万象统一库物品图标（按 uid+size 缓存）。"""
        key = (item.get("uid"), size)
        if key in self._wx_icons:
            return self._wx_icons[key]
        ic = None
        p = self.wx.icon_path(item) if self.wx is not None else ""
        if p and os.path.exists(p):
            try:
                im = Image.open(p).convert("RGBA")
                ic = im.resize((size * self.S, size * self.S), Image.Resampling.LANCZOS)
            except Exception:
                ic = None
        self._wx_icons[key] = ic
        return ic

    def _wanxiang_plant_detail(self, img, d, s, W, H, B, P, RAD, hover, it):
        """万象·植物详情（作物/花/环境植物/采摘材料）。"""
        self.wx_kind_rects = {}
        self.wx_sub_rects = {}
        self.wx_card_rects = []
        self.last_list_rows = []
        rr = WX_BACK_RECT
        d.rounded_rectangle(B(rr), RAD(14), fill=(252, 247, 255, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
        d.text(P(46, 132), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
        d.text(P(64, 132), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")
        ic = self._wx_icon(it, 62)
        if ic is not None:
            img.alpha_composite(ic, P(44, 160))
            d = ImageDraw.Draw(img)
        d.text(P(118, 177), it.get("name", ""), font=self.font(17, True), fill=INK, anchor="lm")
        sub = str(it.get("subcategory", "") or "")
        acc = WX_PLANT_SUB_STYLE.get(sub, (120, 110, 150, 255))
        pf = self.font(9.2, True)
        pw = pf.getlength(sub) / s + 18
        px1, px0 = 372.0, 372.0 - pw
        d.rounded_rectangle(B((px0, 165, px1, 189)), RAD(12), fill=(250, 244, 255, 255),
                            outline=(acc[0], acc[1], acc[2], 150), width=RAD(1.0))
        d.text(P((px0 + px1) / 2, 177), sub, font=pf, fill=acc, anchor="mm")
        enf = self.font(9.0)
        for i, ln in enumerate(self._wrap_chars(enf, it.get("name_en", ""), 244)[:2]):
            d.text(P(118, 200 + i * 12.5), self._ellipsize(enf, ln, 244), font=enf, fill=INK_SOFT, anchor="lm")

        f = it.get("fields") or {}
        sy0 = 244.0
        vals = [("分类", sub or "—"), ("子类", f.get("subtype") or "—"),
                ("品阶", f.get("tier") or "无"), ("类型", f.get("type") or "—")]
        _color = str(f.get("color", "") or "").strip()
        if not _color or _color == "—":
            _color = "-"
        vals.append(("颜色", _color))           # 作物/水果/蔬菜/花统一显示颜色列；无色为 "-"（2026-12-24 定版）
        _rows = (len(vals) + 1) // 2
        _card_h = 66 + max(0, _rows - 2) * 28
        d.rounded_rectangle(B((32, sy0, 380, sy0 + _card_h)), RAD(16), fill=(250, 247, 255, 255),
                            outline=(238, 228, 248, 255), width=RAD(1.0))
        col_x = [(48.0, 196.0), (214.0, 362.0)]
        for idx, (lab, val) in enumerate(vals):
            cx0, cx1 = col_x[idx % 2]
            cy = sy0 + 18 + (idx // 2) * 28
            d.text(P(cx0, cy), lab, font=self.font(9.0), fill=INK_SOFT, anchor="lm")
            vf = self.font(10.5, True)
            d.text(P(cx1, cy), self._ellipsize(vf, str(val), 92), font=vf, fill=INK, anchor="rm")

        def field_card(y, title, value, empty="—"):
            txt = str(value or "").strip() or empty
            vf = self.font(10.0)
            ls = self._wrap_chars(vf, txt, 310)
            if len(ls) > 4:
                ls = ls[:4]
                ls[-1] = self._ellipsize(vf, ls[-1] + "…", 310)
            h = 48 + (len(ls) - 1) * 15
            d.rounded_rectangle(B((32, y, 380, y + h)), RAD(16), fill=(255, 252, 250, 255),
                                outline=(247, 232, 238, 255), width=RAD(1.0))
            d.text(P(48, y + 17), title, font=self.font(9.2, True), fill=(176, 110, 150, 255), anchor="lm")
            for i, ln in enumerate(ls):
                d.text(P(48, y + 36 + i * 15), ln, font=vf, fill=INK, anchor="lm")
            return y + h + 9

        cy = sy0 + _card_h + 10.0
        cy = field_card(cy, "原产 / 地区 / 来源", f.get("origin", ""))
        cy = field_card(cy, "获取方式", f.get("acquire", ""))
        cy = field_card(cy, "成熟 / 周期", f.get("maturity", ""))
        cy = field_card(cy, "详情 / 备注", f.get("note", ""))
        _plant_total = self.wx.total_imported("plant") if self.wx is not None else 0
        d.text(P(40, 638), "资料：万象收藏 · 植物" + (str(_plant_total) if _plant_total else ""),
               font=self.font(8.8), fill=(184, 168, 196, 255), anchor="lm")
        d.text(P(372, 638), "编号 %s" % (it.get("source_id", "") or "—"), font=self.font(8.8),
               fill=(184, 168, 196, 255), anchor="rm")
        return img

    def _wanxiang_creature_detail(self, img, d, s, W, H, B, P, RAD, hover, it):
        """万象·生物详情（鱼类/昆虫/海岸生物）。"""
        self.wx_kind_rects = {}
        self.wx_sub_rects = {}
        self.wx_card_rects = []
        self.last_list_rows = []
        rr = WX_BACK_RECT
        d.rounded_rectangle(B(rr), RAD(14), fill=(252, 247, 255, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
        d.text(P(46, 132), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
        d.text(P(64, 132), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")
        ic = self._wx_icon(it, 62)
        if ic is not None:
            img.alpha_composite(ic, P(44, 160))
            d = ImageDraw.Draw(img)
        d.text(P(118, 177), it.get("name", ""), font=self.font(17, True), fill=INK, anchor="lm")
        sub = str(it.get("subcategory", "") or "")
        acc = WX_CREATURE_SUB_STYLE.get(sub, (120, 110, 150, 255))
        pf = self.font(9.2, True)
        pw = pf.getlength(sub) / s + 18
        px1, px0 = 372.0, 372.0 - pw
        d.rounded_rectangle(B((px0, 165, px1, 189)), RAD(12), fill=(250, 244, 255, 255),
                            outline=(acc[0], acc[1], acc[2], 150), width=RAD(1.0))
        d.text(P((px0 + px1) / 2, 177), sub, font=pf, fill=acc, anchor="mm")
        enf = self.font(9.0)
        for i, ln in enumerate(self._wrap_chars(enf, it.get("name_en", ""), 244)[:2]):
            d.text(P(118, 200 + i * 12.5), self._ellipsize(enf, ln, 244), font=enf, fill=INK_SOFT, anchor="lm")

        f = it.get("fields") or {}
        sy0 = 244.0
        tmw = " · ".join(v for v in (str(f.get("time", "") or ""), str(f.get("weather", "") or "")) if v) or "—"
        vals = [("类型", sub or "—"), ("品阶", f.get("tier") or "无"), ("栖息 / 位置", f.get("habitat") or "—"),
                ("季节", f.get("season") or "—"), ("时间 / 天气", tmw)]
        _sp = str(f.get("special_subtype", "") or "").strip()
        if _sp and _sp != "—":
            vals.append(("特殊子类", _sp))      # 昆虫甲虫字段（2026-12-24 新增）
        _rows = (len(vals) + 1) // 2
        _card_h = 66 + max(0, _rows - 2) * 28
        d.rounded_rectangle(B((32, sy0, 380, sy0 + _card_h)), RAD(16), fill=(250, 247, 255, 255),
                            outline=(238, 228, 248, 255), width=RAD(1.0))
        col_x = [(48.0, 196.0), (214.0, 362.0)]
        for idx, (lab, val) in enumerate(vals):
            cx0, cx1 = col_x[idx % 2]
            cy = sy0 + 18 + (idx // 2) * 28
            d.text(P(cx0, cy), lab, font=self.font(9.0), fill=INK_SOFT, anchor="lm")
            vf = self.font(10.5, True)
            d.text(P(cx1, cy), self._ellipsize(vf, str(val), 92), font=vf, fill=INK, anchor="rm")

        def field_card(y, title, value, empty="—"):
            txt = str(value or "").strip() or empty
            vf = self.font(10.0)
            ls = self._wrap_chars(vf, txt, 310)
            if len(ls) > 3:
                ls = ls[:3]
                ls[-1] = self._ellipsize(vf, ls[-1] + "…", 310)
            h = 48 + (len(ls) - 1) * 15
            d.rounded_rectangle(B((32, y, 380, y + h)), RAD(16), fill=(255, 252, 250, 255),
                                outline=(247, 232, 238, 255), width=RAD(1.0))
            d.text(P(48, y + 17), title, font=self.font(9.2, True), fill=(176, 110, 150, 255), anchor="lm")
            for i, ln in enumerate(ls):
                d.text(P(48, y + 36 + i * 15), ln, font=vf, fill=INK, anchor="lm")
            return y + h + 9

        cy = sy0 + _card_h + 10.0
        cy = field_card(cy, "采集工具", f.get("tool", ""))
        cy = field_card(cy, "原产 / 地区", f.get("origin", ""))
        if str(f.get("note", "") or "").strip():
            cy = field_card(cy, "核验状态 / 备注", f.get("note", ""))
        if str(f.get("wiki", "") or "").strip():
            cy = field_card(cy, "Wiki 编号", f.get("wiki", ""))
        d.text(P(40, 638), "资料：万象收藏 · 生物317", font=self.font(8.8), fill=(184, 168, 196, 255), anchor="lm")
        d.text(P(372, 638), "序号 %s" % (it.get("source_id", "") or "—"), font=self.font(8.8),
               fill=(184, 168, 196, 255), anchor="rm")
        return img

    def _wanxiang_misc_detail(self, img, d, s, W, H, B, P, RAD, hover, it):
        """万象·杂物详情（木材/矿石/海滩拾取物/材料（黏合剂））。"""
        self.wx_kind_rects = {}
        self.wx_sub_rects = {}
        self.wx_card_rects = []
        self.last_list_rows = []
        rr = WX_BACK_RECT
        d.rounded_rectangle(B(rr), RAD(14), fill=(252, 247, 255, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
        d.text(P(46, 132), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
        d.text(P(64, 132), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")
        ic = self._wx_icon(it, 62)
        if ic is not None:
            img.alpha_composite(ic, P(44, 160))
            d = ImageDraw.Draw(img)
        d.text(P(118, 177), it.get("name", ""), font=self.font(17, True), fill=INK, anchor="lm")
        sub = str(it.get("subcategory", "") or "")
        acc = WX_MISC_SUB_STYLE.get(sub, (120, 110, 150, 255))
        pf = self.font(9.2, True)
        pw = pf.getlength(sub) / s + 18
        px1, px0 = 372.0, 372.0 - pw
        d.rounded_rectangle(B((px0, 165, px1, 189)), RAD(12), fill=(250, 244, 255, 255),
                            outline=(acc[0], acc[1], acc[2], 150), width=RAD(1.0))
        d.text(P((px0 + px1) / 2, 177), sub, font=pf, fill=acc, anchor="mm")
        enf = self.font(9.0)
        for i, ln in enumerate(self._wrap_chars(enf, it.get("name_en", ""), 244)[:2]):
            d.text(P(118, 200 + i * 12.5), self._ellipsize(enf, ln, 244), font=enf, fill=INK_SOFT, anchor="lm")

        f = it.get("fields") or {}
        sy0 = 244.0
        d.rounded_rectangle(B((32, sy0, 380, sy0 + 42)), RAD(16), fill=(250, 247, 255, 255),
                            outline=(238, 228, 248, 255), width=RAD(1.0))
        vals = [("类型", sub or "—"), ("品阶", f.get("tier") or "无")]
        col_x = [(48.0, 196.0), (214.0, 362.0)]
        for idx, (lab, val) in enumerate(vals):
            cx0, cx1 = col_x[idx % 2]
            cy = sy0 + 21
            d.text(P(cx0, cy), lab, font=self.font(9.0), fill=INK_SOFT, anchor="lm")
            vf = self.font(10.5, True)
            d.text(P(cx1, cy), self._ellipsize(vf, str(val), 92), font=vf, fill=INK, anchor="rm")

        vf = self.font(10.0)

        def wrap_en(txt):
            lines, cur = [], ""
            for w in txt.split():
                cand = w if not cur else cur + " " + w
                if not cur or vf.getlength(cand) / s <= 310:
                    cur = cand
                else:
                    lines.append(cur)
                    cur = w
                    while len(cur) > 1 and vf.getlength(cur) / s > 310:
                        k = len(cur)
                        while k > 1 and vf.getlength(cur[:k]) / s > 310:
                            k -= 1
                        lines.append(cur[:k])
                        cur = cur[k:]
            if cur:
                lines.append(cur)
            return lines or [""]

        def field_card(y, title, value, empty="—"):
            txt = str(value or "").strip() or empty
            ls = wrap_en(txt) if title.startswith("Wiki 英文") else self._wrap_chars(vf, txt, 310)
            if len(ls) > 5:
                ls = ls[:5]
                ls[-1] = self._ellipsize(vf, ls[-1] + "…", 310)
            h = 48 + (len(ls) - 1) * 15
            d.rounded_rectangle(B((32, y, 380, y + h)), RAD(16), fill=(255, 252, 250, 255),
                                outline=(247, 232, 238, 255), width=RAD(1.0))
            d.text(P(48, y + 17), title, font=self.font(9.2, True), fill=(176, 110, 150, 255), anchor="lm")
            for i, ln in enumerate(ls):
                d.text(P(48, y + 36 + i * 15), ln, font=vf, fill=INK, anchor="lm")
            return y + h + 9

        cy = 296.0
        cy = field_card(cy, "获取方式", f.get("acquire", ""))
        cy = field_card(cy, "中文说明", f.get("description", ""))
        cy = field_card(cy, "Wiki 英文描述", f.get("description_en", ""))
        if str(f.get("wiki_id", "") or "").strip():
            cy = field_card(cy, "Wiki 编号", f.get("wiki_id", ""))
        if str(f.get("evidence", "") or "").strip():
            cy = field_card(cy, "证据来源", f.get("evidence", ""))
        d.text(P(40, 638), "资料：万象收藏 · 杂物16", font=self.font(8.8), fill=(184, 168, 196, 255), anchor="lm")
        d.text(P(372, 638), "编号 %s" % (it.get("source_id", "") or "—"), font=self.font(8.8),
               fill=(184, 168, 196, 255), anchor="rm")
        return img

    def _wanxiang_special_detail(self, img, d, s, W, H, B, P, RAD, hover, it):
        """万象·特殊道具详情（图鉴外道具 83：种子 80 / 肥料 3）。"""
        self.wx_kind_rects = {}
        self.wx_sub_rects = {}
        self.wx_card_rects = []
        self.last_list_rows = []
        rr = WX_BACK_RECT
        d.rounded_rectangle(B(rr), RAD(14), fill=(252, 247, 255, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
        d.text(P(46, 132), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
        d.text(P(64, 132), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")
        ic = self._wx_icon(it, 62)
        if ic is not None:
            img.alpha_composite(ic, P(44, 160))
            d = ImageDraw.Draw(img)
        d.text(P(118, 177), it.get("name", ""), font=self.font(17, True), fill=INK, anchor="lm")
        sub = str(it.get("subcategory", "") or "")
        acc = WX_SPECIAL_SUB_STYLE.get(sub, (120, 110, 150, 255))
        pf = self.font(9.2, True)
        pw = pf.getlength(sub) / s + 18
        px1, px0 = 372.0, 372.0 - pw
        d.rounded_rectangle(B((px0, 165, px1, 189)), RAD(12), fill=(250, 244, 255, 255),
                            outline=(acc[0], acc[1], acc[2], 150), width=RAD(1.0))
        d.text(P((px0 + px1) / 2, 177), sub, font=pf, fill=acc, anchor="mm")
        enf = self.font(9.0)
        for i, ln in enumerate(self._wrap_chars(enf, it.get("name_en", ""), 244)[:2]):
            d.text(P(118, 200 + i * 12.5), self._ellipsize(enf, ln, 244), font=enf, fill=INK_SOFT, anchor="lm")

        f = it.get("fields") or {}
        sy0 = 244.0
        d.rounded_rectangle(B((32, sy0, 380, sy0 + 66)), RAD(16), fill=(250, 247, 255, 255),
                            outline=(238, 228, 248, 255), width=RAD(1.0))
        vals = [("类别", sub or "—"), ("子类", f.get("subtype") or "—"),
                ("道具ID", f.get("item_id") or "—"), ("关联植物", f.get("related_plant") or "—")]
        col_x = [(48.0, 196.0), (214.0, 362.0)]
        for idx, (lab, val) in enumerate(vals):
            cx0, cx1 = col_x[idx % 2]
            cy = sy0 + 18 + (idx // 2) * 28
            d.text(P(cx0, cy), lab, font=self.font(9.0), fill=INK_SOFT, anchor="lm")
            vf = self.font(10.5, True)
            d.text(P(cx1, cy), self._ellipsize(vf, str(val), 92), font=vf, fill=INK, anchor="rm")

        vf = self.font(10.0)

        def field_card(y, title, value, empty="—"):
            txt = str(value or "").strip() or empty
            ls = self._wrap_chars(vf, txt, 310)
            if len(ls) > 3:
                ls = ls[:3]
                ls[-1] = self._ellipsize(vf, ls[-1] + "…", 310)
            h = 48 + (len(ls) - 1) * 15
            d.rounded_rectangle(B((32, y, 380, y + h)), RAD(16), fill=(255, 252, 250, 255),
                                outline=(247, 232, 238, 255), width=RAD(1.0))
            d.text(P(48, y + 17), title, font=self.font(9.2, True), fill=(176, 110, 150, 255), anchor="lm")
            for i, ln in enumerate(ls):
                d.text(P(48, y + 36 + i * 15), ln, font=vf, fill=INK, anchor="lm")
            return y + h + 9

        cy = 320.0
        cy = field_card(cy, "用途 / 效果", f.get("effect", ""))
        cy = field_card(cy, "获取方式", f.get("acquire", ""))
        cy = field_card(cy, "成熟 / 周期", f.get("maturity", ""))
        _note = str(f.get("note", "") or "").strip()
        if _note and _note != "—":
            cy = field_card(cy, "备注", _note)
        d.text(P(40, 638), "资料：图鉴外道具 · 种子 / 肥料 83", font=self.font(8.8),
               fill=(184, 168, 196, 255), anchor="lm")
        d.text(P(372, 638), "编号 %s" % (it.get("source_id", "") or "—"), font=self.font(8.8),
               fill=(184, 168, 196, 255), anchor="rm")
        return img

    def _wanxiang_outfit_detail(self, img, d, s, W, H, B, P, RAD, hover, it):
        """万象·服饰详情：大图展示区（184px）+ 名称/英文名 + 完整属性卡。"""
        self.wx_kind_rects = {}
        self.wx_sub_rects = {}
        self.wx_card_rects = []
        self.last_list_rows = []
        rr = WX_BACK_RECT
        d.rounded_rectangle(B(rr), RAD(14), fill=(252, 247, 255, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
        d.text(P(46, 132), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
        d.text(P(64, 132), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")

        sub = str(it.get("subcategory", "") or "")
        acc = WX_OUTFIT_SUB_STYLE.get(sub, (120, 110, 150, 255))
        f = it.get("fields") or {}
        tier = str(f.get("tier", "") or "无")
        tsp = tier_spec(tier)
        badge = tier_badge_text(tier)

        # 大图展示区（服饰主要看外观）
        _bb = (32, 154, 380, 358)
        card = _round_surface(B(_bb), RAD(20), (255, 248, 253), (243, 235, 252),
                              outline=(240, 226, 244, 255), ow=RAD(1.0))
        img.alpha_composite(card, P(32, 154))
        d = ImageDraw.Draw(img)
        d.ellipse(B((124, 178, 288, 342)), fill=(247, 240, 253, 255))
        ic = self._wx_icon(it, 184)
        if ic is not None:
            img.alpha_composite(ic, P(114, 164))
            d = ImageDraw.Draw(img)
        pf = self.font(8.8, True)
        pw = pf.getlength(sub) / s + 16
        d.rounded_rectangle(B((46, 166, 46 + pw, 188)), RAD(11), fill=(255, 255, 255, 238),
                            outline=(acc[0], acc[1], acc[2], 130), width=RAD(1.0))
        d.text(P(46 + pw / 2, 177.5), sub, font=pf, fill=acc, anchor="mm")
        rw = pf.getlength(badge) / s + 22
        rx1 = 366.0
        rx0 = rx1 - rw
        d.rounded_rectangle(B((rx0, 166, rx1, 188)), RAD(11), fill=tsp["bg"],
                            outline=(196, 186, 210, 255) if tsp["bg_name"] == "白色" else tsp["bg"], width=RAD(1.0))
        d.text(P((rx0 + rx1) / 2, 177.5), badge, font=pf, fill=tsp["fg"], anchor="mm")

        # 名称 + 英文名
        d.text(P(40, 380), it.get("name", ""), font=self.font(17, True), fill=INK, anchor="lm")
        enf = self.font(9.0)
        for i, ln in enumerate(self._wrap_chars(enf, it.get("name_en", ""), 330)[:2]):
            d.text(P(40, 402 + i * 12.5), self._ellipsize(enf, ln, 330), font=enf, fill=INK_SOFT, anchor="lm")

        # 属性卡：2 行整行 + 3 行双列，覆盖全部字段
        iy0, iy1 = 422.0, 572.0
        d.rounded_rectangle(B((32, iy0, 380, iy1)), RAD(16), fill=(250, 247, 255, 255),
                            outline=(238, 228, 248, 255), width=RAD(1.0))
        labf = self.font(9.0)
        valf = self.font(10.0, True)

        def full_row(cy, label, val):
            d.text(P(48, cy), label, font=labf, fill=INK_SOFT, anchor="lm")
            d.text(P(364, cy), self._ellipsize(valf, str(val or "—"), 250), font=valf, fill=INK, anchor="rm")

        def half_row(cy, l1, v1, l2, v2):
            d.text(P(48, cy), l1, font=labf, fill=INK_SOFT, anchor="lm")
            d.text(P(196, cy), self._ellipsize(valf, str(v1 or "—"), 92), font=valf, fill=INK, anchor="rm")
            d.text(P(214, cy), l2, font=labf, fill=INK_SOFT, anchor="lm")
            d.text(P(362, cy), self._ellipsize(valf, str(v2 or "—"), 92), font=valf, fill=INK, anchor="rm")

        full_row(440, "子类 / 类型", f.get("subtype", ""))
        full_row(468, "获取方式", f.get("acquire", ""))
        half_row(496, "套装", f.get("set", ""), "外观类型", f.get("appearance", ""))
        half_row(524, "风格", f.get("style", ""), "颜色", f.get("color", ""))
        half_row(552, "买入价", f.get("price", ""), "编号", it.get("source_id", ""))

        d.text(P(40, 638), "资料：万象收藏 · 服饰773", font=self.font(8.8), fill=(184, 168, 196, 255), anchor="lm")
        return img

    def _wanxiang_furniture_detail(self, img, d, s, W, H, B, P, RAD, hover, it):
        """万象·家具详情：与服饰同款的大图展示区（184px）+ 全部家具字段。"""
        self.wx_kind_rects = {}
        self.wx_sub_rects = {}
        self.wx_card_rects = []
        self.last_list_rows = []
        rr = WX_BACK_RECT
        d.rounded_rectangle(B(rr), RAD(14), fill=(252, 247, 255, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
        d.text(P(46, 132), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
        d.text(P(64, 132), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")

        sub = str(it.get("subcategory", "") or "")
        acc = WX_FURNITURE_SUB_STYLE.get(sub, (120, 110, 150, 255))
        f = it.get("fields") or {}
        _itypes = [str(t) for t in (f.get("item_types") or []) if str(t).strip()]
        _pill = sub + ((" · " + "、".join(_itypes)) if _itypes else "")
        tier = str(f.get("tier", "") or "无")
        tsp = tier_spec(tier)
        badge = tier_badge_text(tier)

        # 大图展示区（与服饰详情同尺寸同布局）
        _bb = (32, 154, 380, 358)
        card = _round_surface(B(_bb), RAD(20), (255, 248, 253), (243, 235, 252),
                              outline=(240, 226, 244, 255), ow=RAD(1.0))
        img.alpha_composite(card, P(32, 154))
        d = ImageDraw.Draw(img)
        d.ellipse(B((124, 178, 288, 342)), fill=(247, 240, 253, 255))
        ic = self._wx_icon(it, 184)
        if ic is not None:
            img.alpha_composite(ic, P(114, 164))
            d = ImageDraw.Draw(img)
        pf = self.font(8.6, True)
        pw = pf.getlength(_pill) / s + 16
        d.rounded_rectangle(B((46, 166, 46 + pw, 188)), RAD(11), fill=(255, 255, 255, 238),
                            outline=(acc[0], acc[1], acc[2], 130), width=RAD(1.0))
        d.text(P(46 + pw / 2, 177.5), _pill, font=pf, fill=acc, anchor="mm")
        qw = pf.getlength(badge) / s + 22
        rx1 = 366.0
        rx0 = rx1 - qw
        d.rounded_rectangle(B((rx0, 166, rx1, 188)), RAD(11), fill=tsp["bg"],
                            outline=(196, 186, 210, 255) if tsp["bg_name"] == "白色" else tsp["bg"], width=RAD(1.0))
        d.text(P((rx0 + rx1) / 2, 177.5), badge, font=pf, fill=tsp["fg"], anchor="mm")

        # 名称（家具表无英文名列）
        d.text(P(40, 379), it.get("name", ""), font=self.font(17, True), fill=INK, anchor="lm")

        # 先排版长字段，再按实际高度绘制整张属性卡
        vf = self.font(9.8)
        acq_txt = str(f.get("acquire", "") or "").strip() or "—"
        desc_txt = str(f.get("description", "") or "").strip() or "—"
        acq_lines = self._wrap_chars(vf, acq_txt, 310)
        if len(acq_lines) > 3:
            acq_lines = acq_lines[:3]
            acq_lines[-1] = self._ellipsize(vf, acq_lines[-1] + "…", 310)
        desc_lines = self._wrap_chars(vf, desc_txt, 310)
        if len(desc_lines) > 5:
            desc_lines = desc_lines[:5]
            desc_lines[-1] = self._ellipsize(vf, desc_lines[-1] + "…", 310)
        iy0 = 398.0
        acq_label_y = iy0 + 91.0
        acq_y0 = acq_label_y + 19.0
        desc_label_y = acq_y0 + len(acq_lines) * 14.5 + 4.0
        desc_y0 = desc_label_y + 19.0
        card_bottom = desc_y0 + (len(desc_lines) - 1) * 14.5 + 12.0
        d.rounded_rectangle(B((32, iy0, 380, card_bottom)), RAD(16), fill=(250, 247, 255, 255),
                            outline=(238, 228, 248, 255), width=RAD(1.0))
        labf = self.font(9.0)
        valf = self.font(10.0, True)
        def yn(v):
            v = str(v or "").strip()
            return "支持" if v == "✓" else (v or "—")
        short_rows = [
            ("子类", f.get("subtype", "") or "—", "系列", f.get("series", "") or "—"),
            ("颜色", f.get("color", "") or "—", "材质", f.get("material", "") or "—"),
            ("可心愿", yn(f.get("wishlist")), "可陈列", yn(f.get("display"))),
        ]
        col_x = [(48.0, 196.0), (214.0, 362.0)]
        for i, (l1, v1, l2, v2) in enumerate(short_rows):
            cy = iy0 + 18 + i * 25
            d.text(P(col_x[0][0], cy), l1, font=labf, fill=INK_SOFT, anchor="lm")
            d.text(P(col_x[0][1], cy), self._ellipsize(valf, str(v1), 92), font=valf, fill=INK, anchor="rm")
            d.text(P(col_x[1][0], cy), l2, font=labf, fill=INK_SOFT, anchor="lm")
            d.text(P(col_x[1][1], cy), self._ellipsize(valf, str(v2), 92), font=valf, fill=INK, anchor="rm")
        d.text(P(48, acq_label_y), "获取方式", font=labf, fill=INK_SOFT, anchor="lm")
        for i, ln in enumerate(acq_lines):
            d.text(P(48, acq_y0 + i * 14.5), ln, font=vf, fill=INK, anchor="lm")
        d.text(P(48, desc_label_y), "描述", font=labf, fill=INK_SOFT, anchor="lm")
        for i, ln in enumerate(desc_lines):
            d.text(P(48, desc_y0 + i * 14.5), ln, font=vf, fill=INK, anchor="lm")

        d.text(P(40, 640), "资料：万象收藏 · 家具983", font=self.font(8.8), fill=(184, 168, 196, 255), anchor="lm")
        d.text(P(372, 640), "编号 %s · 游戏ID %s" % (it.get("source_id", "") or "—", f.get("game_id", "") or "—"),
               font=self.font(8.6), fill=(184, 168, 196, 255), anchor="rm")
        return img

    def _wanxiang_detail(self, img, d, s, W, H, B, P, RAD, hover, it):
        """万象条目详情（当前菜谱：标题/英文名/属性卡/配方/解锁/备注）。"""
        if it.get("kind") == "plant":
            return self._wanxiang_plant_detail(img, d, s, W, H, B, P, RAD, hover, it)
        if it.get("kind") == "creature":
            return self._wanxiang_creature_detail(img, d, s, W, H, B, P, RAD, hover, it)
        if it.get("kind") == "misc":
            return self._wanxiang_misc_detail(img, d, s, W, H, B, P, RAD, hover, it)
        if it.get("kind") == "outfit":
            return self._wanxiang_outfit_detail(img, d, s, W, H, B, P, RAD, hover, it)
        if it.get("kind") == "furniture":
            return self._wanxiang_furniture_detail(img, d, s, W, H, B, P, RAD, hover, it)
        if it.get("kind") == "special":
            return self._wanxiang_special_detail(img, d, s, W, H, B, P, RAD, hover, it)
        self.wx_kind_rects = {}
        self.wx_sub_rects = {}
        self.wx_card_rects = []
        self.last_list_rows = []
        rr = WX_BACK_RECT
        d.rounded_rectangle(B(rr), RAD(14), fill=(252, 247, 255, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
        d.text(P(46, 132), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
        d.text(P(64, 132), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")
        ic = self._wx_icon(it, 62)
        if ic is not None:
            img.alpha_composite(ic, P(44, 160))
            d = ImageDraw.Draw(img)
        d.text(P(118, 177), it.get("name", ""), font=self.font(17, True), fill=INK, anchor="lm")
        sub = str(it.get("subcategory", "") or "")
        acc = WX_SUB_STYLE.get(sub, (150, 112, 170, 255))
        pf = self.font(9.2, True)
        pw = pf.getlength(sub) / s + 18
        px1, px0 = 372.0, 372.0 - pw
        d.rounded_rectangle(B((px0, 165, px1, 189)), RAD(12), fill=(250, 244, 255, 255),
                            outline=(acc[0], acc[1], acc[2], 150), width=RAD(1.0))
        d.text(P((px0 + px1) / 2, 177), sub, font=pf, fill=acc, anchor="mm")
        enf = self.font(9.0)
        en_lines = self._wrap_chars(enf, it.get("name_en", ""), 244)[:2]
        for i, ln in enumerate(en_lines):
            d.text(P(118, 200 + i * 12.5), self._ellipsize(enf, ln, 244), font=enf, fill=INK_SOFT, anchor="lm")

        f = it.get("fields") or {}
        sy0 = 244.0
        d.rounded_rectangle(B((32, sy0, 380, sy0 + 96)), RAD(16), fill=(250, 247, 255, 255),
                            outline=(238, 228, 248, 255), width=RAD(1.0))
        strength = str(f.get("strength", "") or "")
        st_txt = ("+" + strength) if strength.isdigit() else (strength or "—")
        lv = str(f.get("cook_level", "") or "")
        vals = [("厨具", f.get("cookware") or "—"), ("品质门槛", f.get("quality_gate") or "无"),
                ("力气", st_txt), ("效果", f.get("effect") or "—"),
                ("烹饪等级", ("Lv." + lv) if lv else "—"), ("类别", sub or "—"),
                ("品阶", f.get("tier") or "无")]
        _dt = str(f.get("dish_type", "") or "").strip()
        if _dt:
            vals.insert(5, ("菜品分类", _dt))    # 2026-12-24 新增：炖菜/烧烤/甜点/饮品…
        col_x = [(48.0, 196.0), (214.0, 362.0)]
        for idx, (lab, val) in enumerate(vals):
            cx0, cx1 = col_x[idx % 2]
            cy = sy0 + 15 + (idx // 2) * 22
            d.text(P(cx0, cy), lab, font=self.font(9.0), fill=INK_SOFT, anchor="lm")
            vf = self.font(10.5, True)
            d.text(P(cx1, cy), self._ellipsize(vf, str(val), 92), font=vf, fill=INK, anchor="rm")

        def field_card(y, title, value, empty="—"):
            txt = str(value or "").strip() or empty
            vf = self.font(10.2)
            ls = self._wrap_chars(vf, txt, 310)
            if len(ls) > 3:
                ls = ls[:3]
                ls[-1] = self._ellipsize(vf, ls[-1] + "…", 310)
            h = 48 + (len(ls) - 1) * 15
            d.rounded_rectangle(B((32, y, 380, y + h)), RAD(16), fill=(255, 252, 250, 255),
                                outline=(247, 232, 238, 255), width=RAD(1.0))
            d.text(P(48, y + 17), title, font=self.font(9.2, True), fill=(176, 110, 150, 255), anchor="lm")
            for i, ln in enumerate(ls):
                d.text(P(48, y + 36 + i * 15), ln, font=vf, fill=INK, anchor="lm")
            return y + h + 9

        # 食材标记（2026-12-24 新增：含谷物/含水果/含蔬菜/含鱼/含海鲜/含肉/含鲜花/含菌菇；可选=二选一配方可含）
        _tags = [str(t) for t in (f.get("ingredient_tags") or []) if str(t).strip()]
        _opt = set(str(t) for t in (f.get("ingredient_tags_optional") or []))
        _tag_txt = "、".join((t + ("（可选）" if t in _opt else "")) for t in _tags) or "—"
        _tf = self.font(10.0)
        _tag_lines = self._wrap_chars(_tf, _tag_txt, 310)
        _tag_h = 48 + max(0, len(_tag_lines) - 1) * 15
        cy = 349.0
        d.rounded_rectangle(B((32, cy, 380, cy + _tag_h)), RAD(16), fill=(255, 252, 250, 255),
                            outline=(247, 232, 238, 255), width=RAD(1.0))
        d.text(P(48, cy + 17), "食材标记", font=self.font(9.2, True), fill=(176, 110, 150, 255), anchor="lm")
        for i, ln in enumerate(_tag_lines):
            d.text(P(48, cy + 36 + i * 15), ln, font=_tf, fill=INK, anchor="lm")
        cy += _tag_h + 9.0

        cy = field_card(cy, "配方（食材）", f.get("ingredients", ""), empty="—（无独立配方）")
        cy = field_card(cy, "解锁方式", f.get("unlock", ""))
        note_txt = str(f.get("note", "") or "").strip()
        if note_txt:
            cy = field_card(cy, "备注", note_txt)
        d.text(P(40, 638), "资料：万象收藏 · 菜谱164", font=self.font(8.8), fill=(184, 168, 196, 255), anchor="lm")
        d.text(P(372, 638), "序号 %s" % (it.get("source_id", "") or "—"), font=self.font(8.8),
               fill=(184, 168, 196, 255), anchor="rm")
        return img

    def _wanxiang_filter_panel(self, img, d, s, W, H, B, P, RAD, hover, query, editing, items,
                               wx_kind="recipe", wxfilters=None, fscroll=0):
        """万象页放大镜「搜索与筛选」面板：搜索框 + 当前大类的筛选组（可上下滚动）。"""
        self.sp_chip_rects = {}
        self.wx_sub_rects = {}
        self.last_list_rows = []
        wxfilters = wxfilters or {}
        _pr = B(SEARCH_PANEL_RECT)
        _pan = _round_surface(_pr, RAD(20), (255, 252, 250), (255, 244, 250),
                              outline=(246, 220, 235, 255), ow=RAD(1.2))
        img.alpha_composite(_pan, (_pr[0], _pr[1]))
        d = ImageDraw.Draw(img)

        # 搜索框
        _fb = B(SP_SEARCH_RECT)
        field = _round_surface(_fb, RAD(20), (249, 244, 254), (244, 238, 250),
                               outline=(235, 226, 247, 255), ow=RAD(1.0))
        img.alpha_composite(field, (_fb[0], _fb[1]))
        d = ImageDraw.Draw(img)
        icol = (150, 134, 168, 255)
        d.ellipse(B((52.5, 138.5, 63.5, 149.5)), outline=icol, width=RAD(1.7))
        d.line([P(62, 148), P(66, 152)], fill=icol, width=RAD(1.9))
        if not editing:
            if query:
                d.text(P(78, 146), self._ellipsize(self.font(12.5), query, 230),
                       font=self.font(12.5), fill=INK, anchor="lm")
            else:
                d.text(P(78, 146), "搜索万象物品…", font=self.font(12.5), fill=(167, 155, 184, 255), anchor="lm")
        if query and not editing:
            hovq = hover == ("sp_clearq",)
            cx, cy = 326, 146
            d.ellipse(B((cx - 10, cy - 10, cx + 10, cy + 10)),
                      fill=(228, 217, 240, 255) if hovq else (238, 228, 247, 255))
            c2 = (96, 80, 118, 255) if hovq else (128, 112, 150, 255)
            d.line([P(cx - 3.2, cy - 3.2), P(cx + 3.2, cy + 3.2)], fill=c2, width=RAD(1.6))
            d.line([P(cx + 3.2, cy - 3.2), P(cx - 3.2, cy + 3.2)], fill=c2, width=RAD(1.6))

        # 圆形关闭按钮（与主界面放大镜同位置）
        hovx = hover == ("sp_close",)
        cx, cy, r = 369, 137, 19
        d.ellipse(B((cx - r, cy - r, cx + r, cy + r)),
                  fill=(255, 237, 246, 255) if hovx else (250, 243, 255, 255),
                  outline=(255, 160, 198, 255) if hovx else (234, 221, 247, 255), width=RAD(1.4))
        xcol = (214, 76, 131, 255) if hovx else (122, 105, 152, 255)
        d.line([P(cx - 5, cy - 5), P(cx + 5, cy + 5)], fill=xcol, width=RAD(1.9))
        d.line([P(cx + 5, cy - 5), P(cx - 5, cy + 5)], fill=xcol, width=RAD(1.9))

        # 预排筛选内容（布局坐标不随滚动变化）
        fc = self.font(10.5)
        fcb = self.font(10.5, True)
        F_TOP, F_BOTTOM = 178.0, 618.0
        groups = self.wx.filter_groups(wx_kind) if self.wx is not None else []
        layout = []
        layout_y = 180.0
        for grp in groups:
            gkey, glabel, opts = grp["key"], grp["label"], grp["options"]
            sel = set(wxfilters.get(gkey) or [])
            layout.append(("head", glabel, len(sel), layout_y))
            layout_y += 18.0
            x = 44.0
            for opt in opts:
                w = fc.getlength(opt) / s + 16.0
                if x + w > 368 and x > 44.0:
                    x = 44.0
                    layout_y += 27.0
                layout.append(("chip", gkey, opt, (x, layout_y, x + w, layout_y + 23.0)))
                x += w + 5.0
            layout_y += 23.0 + 4.0 + 8.0
        content_end = layout_y
        view_h = F_BOTTOM - F_TOP
        content_h = max(1.0, content_end - 180.0 + 10.0)
        self.wx_fpanel_max_scroll = max(0, int(math.ceil(content_h - view_h)))
        fscroll = max(0, min(int(fscroll or 0), self.wx_fpanel_max_scroll))

        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        for ent in layout:
            if ent[0] == "head":
                _, glabel, nsel, ly = ent
                sy = ly - fscroll
                if sy + 16 < F_TOP or sy > F_BOTTOM:
                    continue
                ld.text(P(44, sy + 8), glabel, font=fcb, fill=PINK_TEXT, anchor="lm")
                if nsel:
                    lw = fcb.getlength(glabel) / s
                    ld.text(P(44 + lw + 8, sy + 8.6), "已选 %d" % nsel,
                            font=self.font(9.3), fill=INK_SOFT, anchor="lm")
            else:
                _, gkey, opt, rr0 = ent
                x, ly0, x1, ly1 = rr0
                sy0, sy1 = ly0 - fscroll, ly1 - fscroll
                if sy1 < F_TOP or sy0 > F_BOTTOM:
                    continue
                rect = (x, sy0, x1, sy1)
                hovc = hover == ("sp_chip", gkey, opt)
                on = opt in set(wxfilters.get(gkey) or [])
                if on:
                    ld.rounded_rectangle(B(rect), RAD(12), fill=(255, 118, 164, 255) if hovc else (255, 138, 180, 255))
                    ld.text(P(x + (x1 - x) / 2, sy0 + 11.5 - 0.5), opt, font=fcb,
                            fill=(255, 255, 255, 255), anchor="mm")
                else:
                    ld.rounded_rectangle(B(rect), RAD(12), fill=(255, 236, 244, 255) if hovc else (248, 243, 253, 255),
                                         outline=(255, 156, 196, 255) if hovc else (233, 221, 247, 255), width=RAD(1.0))
                    ld.text(P(x + (x1 - x) / 2, sy0 + 11.5 - 0.5), opt, font=fc, fill=(110, 94, 128, 255), anchor="mm")
                if sy0 >= F_TOP and sy1 <= F_BOTTOM:
                    self.sp_chip_rects[("sp_chip", gkey, opt)] = rect
        img.alpha_composite(layer.crop((0, int(F_TOP * s), W, int(F_BOTTOM * s))), (0, int(F_TOP * s)))
        d = ImageDraw.Draw(img)

        if not groups:
            d.text(P(206, 400), "当前分类暂无筛选条件", font=self.font(11), fill=(160, 144, 178, 255), anchor="mm")
        # 右侧细滚动条（筛选组超出可视区时才显示）
        if self.wx_fpanel_max_scroll > 0:
            track_top, track_bot = F_TOP + 4, F_BOTTOM - 4
            th = track_bot - track_top
            d.rounded_rectangle(B((377, track_top, 381, track_bot)), RAD(2), fill=(240, 232, 248, 255))
            thumb_h = max(24.0, th * view_h / content_h)
            ty = track_top + (th - thumb_h) * (fscroll / float(max(1, self.wx_fpanel_max_scroll)))
            d.rounded_rectangle(B((377, ty, 381, ty + thumb_h)), RAD(2), fill=(255, 163, 200, 240))

        # 底部按钮
        db = SP_DONE_RECT
        hovd = hover == ("sp_done",)
        top = (255, 160, 195) if hovd else (255, 149, 187)
        bot = (255, 116, 164) if hovd else (255, 110, 158)
        btn = _round_surface(B(db), RAD(16), top, bot)
        img.alpha_composite(btn, (B(db)[0], B(db)[1]))
        d = ImageDraw.Draw(img)
        d.text(P((db[0] + db[2]) / 2, (db[1] + db[3]) / 2 - 0.5), "完成 · 找到 %d 条" % len(items),
               font=self.font(12, True), fill=(255, 255, 255, 255), anchor="mm")
        cb = SP_CLEAR_RECT
        hovc = hover == ("sp_clear",)
        d.rounded_rectangle(B(cb), RAD(16), fill=(255, 236, 244, 255) if hovc else (250, 244, 255, 255),
                            outline=(255, 164, 198, 255) if hovc else (233, 221, 247, 255), width=RAD(1.1))
        d.text(P((cb[0] + cb[2]) / 2, (cb[1] + cb[3]) / 2 - 0.5), "清空", font=self.font(12, hovc),
               fill=PINK_TEXT if hovc else (126, 110, 146, 255), anchor="mm")
        return img

    def _wanxiang_page(self, img, d, s, W, H, B, P, RAD, hover, query, editing, items, scroll,
                       wx_kind="recipe", wx_sub="all", wx_selected=None):
        """万象收藏统一库页：标题 + 大类 chips + 双列卡片（搜索与筛选收进右上角放大镜）。"""
        self.wx_kind_rects = {}
        self.wx_sub_rects = {}
        self.wx_card_rects = []
        self.last_list_rows = []
        qtxt = (query or "").strip()
        kinds = self.wx.kinds_view() if self.wx is not None else []
        cur = next((k for k in kinds if k["key"] == wx_kind), None)
        if cur is None:
            cur = kinds[0] if kinds else {"key": "recipe", "name": "菜谱", "planned": 0, "imported": 0, "subcategories": []}
        wx_kind = cur["key"]
        total_imp = self.wx.total_imported() if self.wx is not None else 0
        total_plan = self.wx.total_planned() if self.wx is not None else 0
        total_special = self.wx.total_imported("special") if self.wx is not None else 0
        total_wanxiang = total_imp - total_special       # 万象收藏 2455（特殊道具 83 为图鉴外，不计入）

        # 标题行
        d.text(P(34, 136), "万象", font=self.font(15, True), fill=INK, anchor="lm")
        _tw = self.font(15, True).getlength("万象") / s
        if wx_kind == "special":
            _sub_txt = "图鉴外道具 %d 件" % total_special
            if len(items) != total_special:
                _sub_txt += " · 当前 %d 件" % len(items)
        else:
            _sub_txt = "共 %d 件" % total_wanxiang
            if len(items) != total_wanxiang:
                _sub_txt += " · 当前 %d 件" % len(items)
        d.text(P(34 + _tw + 8, 137), _sub_txt, font=self.font(9.6), fill=INK_SOFT, anchor="lm")

        # 大类 chips：菜谱 / 植物 / 生物 / 杂物 / 服饰 / 家具 / 特殊道具
        # 7 个大类时自动缩小字号与内边距，保证仍然单行放下（原 6 个用 10.3 / 13 / 3）
        _kl = None
        _pad, _kgap = 20.0, float(WX_KIND_GAP)
        for _fs, _pad, _kgap in ((10.3, 20.0, 6.0), (10.3, 15.0, 4.0), (10.3, 13.0, 3.0),
                                 (9.8, 12.0, 3.0), (9.4, 11.0, 3.0), (9.0, 9.0, 2.0), (8.8, 8.0, 2.0)):
            _try = []
            for k in kinds:
                _on = (k["key"] == wx_kind)
                _imported = int(k["imported"]) > 0
                _label = k["name"] + ((" %d" % k["imported"]) if _imported else "")
                _kf = self.font(_fs, _on)
                _try.append((k, _on, _label, _kf, _kf.getlength(_label) / s))
            _tot = sum(x[4] + _pad for x in _try) + _kgap * max(0, len(_try) - 1)
            _kl = _try
            if _tot <= 344.0:
                break
        _kl = _kl or []
        kx = float(WX_KIND_X0)
        ky = float(WX_KIND_Y0)
        kh = float(WX_KIND_Y1 - WX_KIND_Y0)
        for k, on, label, kf, _tw_ in _kl:
            imported = int(k["imported"]) > 0
            kw = _tw_ + _pad
            rect = (kx, ky, kx + kw, ky + kh)
            hov = hover == ("wx_kind", k["key"])
            if on:
                _kb = B(rect)
                lay = _round_surface(_kb, RAD(16), (255, 149, 187), (255, 110, 158))
                img.alpha_composite(lay, (_kb[0], _kb[1]))
                d = ImageDraw.Draw(img)
                _tc = (255, 255, 255, 255)
            else:
                if hov:
                    _bg, _ol, _tc = (255, 240, 247, 255), (255, 166, 200, 255), (160, 100, 140, 255)
                elif imported:
                    _bg, _ol, _tc = (248, 243, 253, 255), (233, 221, 247, 255), (126, 110, 146, 255)
                else:
                    _bg, _ol, _tc = (250, 247, 253, 255), (241, 234, 247, 255), (176, 164, 190, 255)
                d.rounded_rectangle(B(rect), RAD(16), fill=_bg, outline=_ol, width=RAD(1.0))
            d.text(P(kx + kw / 2, ky + kh / 2 - 0.5), label, font=kf, fill=_tc, anchor="mm")
            self.wx_kind_rects[k["key"]] = rect
            kx += kw + _kgap

        if not kinds:
            d.text(P(206, 380), "万象库还没有数据", font=self.font(11.5), fill=(176, 162, 192, 255), anchor="mm")
            return img

        # 详情视图
        if wx_selected is not None and self.wx is not None:
            it = self.wx.get(wx_selected)
            if it is not None and it.get("kind") == wx_kind:
                rr = WX_BACK_RECT
                d.rounded_rectangle(B(rr), RAD(14), fill=(252, 247, 255, 255), outline=(233, 221, 247, 255), width=RAD(1.0))
                d.text(P(46, 132), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
                d.text(P(64, 132), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")
                ic = self._wx_icon(it, 62)
                if ic is not None:
                    img.alpha_composite(ic, P(44, 160))
                    d = ImageDraw.Draw(img)
                d.text(P(118, 177), it.get("name", ""), font=self.font(17, True), fill=INK, anchor="lm")
                sub = str(it.get("subcategory", "") or "")
                acc = WX_SUB_STYLE.get(sub, (150, 112, 170, 255))
                pf = self.font(9.2, True)
                pw = pf.getlength(sub) / s + 18
                px1, px0 = 372.0, 372.0 - pw
                d.rounded_rectangle(B((px0, 165, px1, 189)), RAD(12), fill=(250, 244, 255, 255),
                                    outline=(acc[0], acc[1], acc[2], 150), width=RAD(1.0))
                d.text(P((px0 + px1) / 2, 177), sub, font=pf, fill=acc, anchor="mm")
                enf = self.font(9.0)
                en_lines = self._wrap_chars(enf, it.get("name_en", ""), 244)[:2]
                for i, ln in enumerate(en_lines):
                    d.text(P(118, 200 + i * 12.5), self._ellipsize(enf, ln, 244), font=enf, fill=INK_SOFT, anchor="lm")

                f = it.get("fields") or {}
                # 属性卡（2 列 × 3 行）
                sy0 = 244.0
                d.rounded_rectangle(B((32, sy0, 380, sy0 + 96)), RAD(16), fill=(250, 247, 255, 255),
                                    outline=(238, 228, 248, 255), width=RAD(1.0))
                strength = str(f.get("strength", "") or "")
                st_txt = ("+" + strength) if strength.isdigit() else (strength or "—")
                lv = str(f.get("cook_level", "") or "")
                vals = [("厨具", f.get("cookware") or "—"), ("品质门槛", f.get("quality_gate") or "无"),
                        ("力气", st_txt), ("效果", f.get("effect") or "—"),
                        ("烹饪等级", ("Lv." + lv) if lv else "—"), ("类别", sub or "—")]
                col_x = [(48.0, 196.0), (214.0, 362.0)]
                for idx, (lab, val) in enumerate(vals):
                    cx0, cx1 = col_x[idx % 2]
                    cy = sy0 + 18 + (idx // 2) * 28
                    d.text(P(cx0, cy), lab, font=self.font(9.0), fill=INK_SOFT, anchor="lm")
                    vf = self.font(10.5, True)
                    d.text(P(cx1, cy), self._ellipsize(vf, str(val), 92), font=vf, fill=INK, anchor="rm")

                # 通用字段卡（自动换行，最多 3 行）
                def field_card(y, title, value, empty="—"):
                    txt = str(value or "").strip() or empty
                    vf = self.font(10.2)
                    ls = self._wrap_chars(vf, txt, 310)
                    if len(ls) > 3:
                        ls = ls[:3]
                        ls[-1] = self._ellipsize(vf, ls[-1] + "…", 310)
                    h = 48 + (len(ls) - 1) * 15
                    d.rounded_rectangle(B((32, y, 380, y + h)), RAD(16), fill=(255, 252, 250, 255),
                                        outline=(247, 232, 238, 255), width=RAD(1.0))
                    d.text(P(48, y + 17), title, font=self.font(9.2, True), fill=(176, 110, 150, 255), anchor="lm")
                    for i, ln in enumerate(ls):
                        d.text(P(48, y + 36 + i * 15), ln, font=vf, fill=INK, anchor="lm")
                    return y + h + 9

                cy = 350.0
                cy = field_card(cy, "配方（食材）", f.get("ingredients", ""), empty="—（无独立配方）")
                cy = field_card(cy, "解锁方式", f.get("unlock", ""))
                note_txt = str(f.get("note", "") or "").strip()
                if note_txt:
                    cy = field_card(cy, "备注", note_txt)
                d.text(P(40, 638), "资料：万象收藏 · 菜谱164", font=self.font(8.8), fill=(184, 168, 196, 255), anchor="lm")
                d.text(P(372, 638), "序号 %s" % (it.get("source_id", "") or "—"), font=self.font(8.8),
                       fill=(184, 168, 196, 255), anchor="rm")
                return img

        # 未入库大类占位（目前还差 生物/杂物/服饰/家具；后续按类别一样样入库）
        if cur["imported"] == 0:
            d.rounded_rectangle(B((32, 214, 380, 600)), RAD(20), fill=(252, 248, 255, 255),
                                outline=(238, 228, 248, 255), width=RAD(1.0))
            d.text(P(206, 300), cur["name"], font=self.font(25, True), fill=INK, anchor="mm")
            pf = self.font(10.5, True)
            pw = pf.getlength("待入库") / s + 26
            d.rounded_rectangle(B((206 - pw / 2, 330, 206 + pw / 2, 358)), RAD(14), fill=(255, 236, 245, 255),
                                outline=(255, 190, 218, 255), width=RAD(1.0))
            d.text(P(206, 343.5), "待入库", font=pf, fill=PINK_TEXT, anchor="mm")
            d.text(P(206, 392), "计划收录 %d 件" % cur["planned"], font=self.font(12), fill=INK_SOFT, anchor="mm")
            # 空进度条
            d.rounded_rectangle(B((66, 420, 346, 428)), RAD(4), fill=(236, 228, 246, 255))
            d.text(P(206, 448), "已入库 0 / %d" % cur["planned"], font=self.font(9.6, True), fill=(150, 132, 172, 255), anchor="mm")
            d.text(P(206, 496), "这一页先把物品一样样入库", font=self.font(10.5), fill=INK_SOFT, anchor="mm")
            d.text(P(206, 520), "全部入完后再与其他页面接上", font=self.font(10.5), fill=INK_SOFT, anchor="mm")
            _done_txt = " · ".join("%s %d" % (k["name"], k["imported"]) for k in kinds if k["imported"] > 0)
            d.text(P(206, 558), self._ellipsize(self.font(9.4), "已入库：" + _done_txt, 310),
                   font=self.font(9.4), fill=INK_SOFT, anchor="mm")
            return img

        # 双列卡片列表（搜索与筛选收进右上角放大镜，列表紧接大类 chips）
        scroll = max(0, min(int(scroll), wanxiang_max_scroll(len(items))))
        positions = wanxiang_grid_pos(len(items))
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        vx0, vy0, vx1, vy1 = 0, int(round(WX_LIST_TOP * s)), W, int(round(WX_LIST_BOTTOM * s))
        for i, it in enumerate(items):
            x, y, w, h = positions[i]
            y -= scroll
            if y + h <= WX_LIST_TOP or y >= WX_LIST_BOTTOM:
                continue
            uid = it["uid"]
            hov = hover == ("wx_card", uid)
            _cb = B((x, y, x + w, y + h))
            card = _round_surface(_cb, RAD(16), (255, 241, 249) if hov else (255, 253, 255),
                                  (255, 232, 244) if hov else (250, 246, 255),
                                  outline=(255, 156, 198, 255) if hov else (237, 226, 248, 255),
                                  ow=RAD(1.5 if hov else 1.0))
            layer.alpha_composite(card, (_cb[0], _cb[1]))
            ic = self._wx_icon(it, 44)
            if ic is not None:
                layer.alpha_composite(ic, P(x + 10, y + 11))
            ld = ImageDraw.Draw(layer)
            ld.text(P(x + 61, y + 22), self._ellipsize(self.font(11.2, True), str(it.get("name", "")), 80),
                    font=self.font(11.2, True), fill=INK, anchor="lm")
            sub = str(it.get("subcategory", "") or "")
            f = it.get("fields") or {}
            # 品阶角标：万象所有卡片统一（与鲜花同标准：字母 + 标准底色），收进卡片右上角内侧
            _tier = str(f.get("tier", "") or "无")
            _tsp = tier_spec(_tier)
            _bx1 = x + w - 4
            _bx0 = _bx1 - 18
            _by0 = y + 8
            _by1 = _by0 + 18
            ld.rounded_rectangle(B((_bx0, _by0, _bx1, _by1)), RAD(8), fill=_tsp["bg"],
                                 outline=(190, 180, 205, 255) if _tsp["bg_name"] == "白色" else _tsp["bg"],
                                 width=RAD(1.0))
            ld.text(P((_bx0 + _bx1) / 2, (_by0 + _by1) / 2 - 0.4), _tsp["letter"],
                    font=self.font(10.5, True), fill=_tsp["fg"], anchor="mm")
            if it.get("kind") == "plant":
                acc = WX_PLANT_SUB_STYLE.get(sub, (120, 110, 150, 255))
                subtype = str(f.get("subtype", "") or "")
                ptype = str(f.get("type", "") or "")
                extra = subtype if subtype and subtype != sub else ptype.replace("作物", "")
                subline = sub + ((" · " + extra) if extra else "")
                ld.text(P(x + 61, y + 39), self._ellipsize(self.font(8.8), subline, 95), font=self.font(8.8), fill=acc, anchor="lm")
                _color = str(f.get("color", "") or "-").strip() or "-"
                ld.text(P(x + 61, y + 61), self._ellipsize(self.font(8.8), "颜色 " + _color, 95),
                        font=self.font(8.8), fill=INK_SOFT, anchor="lm")
            elif it.get("kind") == "creature":
                acc = WX_CREATURE_SUB_STYLE.get(sub, (120, 110, 150, 255))
                habitat = str(f.get("habitat", "") or "")
                _sp = str(f.get("special_subtype", "") or "").strip()
                _parts = [sub] + ([_sp] if _sp and _sp != "—" else [])
                if habitat and habitat not in ("", "—"):
                    _parts.append(habitat)
                subline = " · ".join(_parts)
                ld.text(P(x + 61, y + 39), self._ellipsize(self.font(8.8), subline, 95), font=self.font(8.8), fill=acc, anchor="lm")
                season = str(f.get("season", "") or "")
                tm = str(f.get("time", "") or "")
                line3 = " · ".join(v for v in (season, tm) if v) or "—"
                ld.text(P(x + 61, y + 61), self._ellipsize(self.font(8.8, True), line3, 95), font=self.font(8.8, True), fill=(92, 104, 134, 255), anchor="lm")
            elif it.get("kind") == "misc":
                acc = WX_MISC_SUB_STYLE.get(sub, (120, 110, 150, 255))
                ld.text(P(x + 61, y + 39), self._ellipsize(self.font(8.8), sub, 95), font=self.font(8.8), fill=acc, anchor="lm")
                _acq = str(f.get("acquire", "") or "").strip() or "—"
                ld.text(P(x + 61, y + 61), self._ellipsize(self.font(8.8), "获取 " + _acq, 95),
                        font=self.font(8.8), fill=INK_SOFT, anchor="lm")
            elif it.get("kind") == "outfit":
                acc = WX_OUTFIT_SUB_STYLE.get(sub, (120, 110, 150, 255))
                subtype = str(f.get("subtype", "") or "")
                ld.text(P(x + 61, y + 39), self._ellipsize(self.font(8.8), subtype or sub, 95),
                        font=self.font(8.8), fill=acc, anchor="lm")
                _style = str(f.get("style", "") or "—").strip() or "—"
                ld.text(P(x + 61, y + 61), self._ellipsize(self.font(8.8), "风格 " + _style, 95),
                        font=self.font(8.8), fill=INK_SOFT, anchor="lm")
            elif it.get("kind") == "furniture":
                acc = WX_FURNITURE_SUB_STYLE.get(sub, (120, 110, 150, 255))
                subtype = str(f.get("subtype", "") or "")
                _itypes = [str(t) for t in (f.get("item_types") or []) if str(t).strip()]
                if _itypes:
                    subline = "、".join(_itypes) + " · " + sub
                else:
                    subline = sub + ((" · " + subtype) if subtype else "")
                ld.text(P(x + 61, y + 39), self._ellipsize(self.font(8.8), subline, 95),
                        font=self.font(8.8), fill=acc, anchor="lm")
                _series = str(f.get("series", "") or "—").strip() or "—"
                ld.text(P(x + 61, y + 61), self._ellipsize(self.font(8.8), "系列 " + _series, 95),
                        font=self.font(8.8), fill=INK_SOFT, anchor="lm")
            elif it.get("kind") == "special":
                acc = WX_SPECIAL_SUB_STYLE.get(sub, (120, 110, 150, 255))
                subtype = str(f.get("subtype", "") or "")
                subline = sub if (not subtype or subtype == sub) else (sub + " · " + subtype)
                ld.text(P(x + 61, y + 39), self._ellipsize(self.font(8.8), subline, 95),
                        font=self.font(8.8), fill=acc, anchor="lm")
                _eff = str(f.get("effect", "") or "").strip() or "—"
                ld.text(P(x + 61, y + 61), self._ellipsize(self.font(8.8, True), _eff, 95),
                        font=self.font(8.8, True), fill=(120, 90, 112, 255), anchor="lm")
            else:
                acc = WX_SUB_STYLE.get(sub, (150, 112, 170, 255))
                cw = str(f.get("cookware", "") or "")
                subline = sub + ((" · " + cw) if cw and cw not in ("", "—") else "")
                ld.text(P(x + 61, y + 39), self._ellipsize(self.font(8.8), subline, 95), font=self.font(8.8), fill=acc, anchor="lm")
                strength = str(f.get("strength", "") or "")
                stxt = ("力气 +" + strength) if strength.isdigit() else "力气 —"
                ld.text(P(x + 61, y + 61), stxt, font=self.font(8.8, True), fill=(120, 90, 112, 255), anchor="lm")
                lv = str(f.get("cook_level", "") or "")
                if lv:
                    ld.text(P(x + w - 10, y + 61), "Lv." + lv, font=self.font(8.8), fill=INK_SOFT, anchor="rm")
            self.wx_card_rects.append((uid, (x, y, x + w, y + h)))
        img.alpha_composite(layer.crop((vx0, vy0, vx1, vy1)), (vx0, vy0))
        d = ImageDraw.Draw(img)

        if not items:
            msg = "没有找到相关物品" if qtxt else "这个分类还没有物品"
            d.text(P(206, 430), msg, font=self.font(11.5), fill=(176, 162, 192, 255), anchor="mm")

        # 右侧细滚动条
        content = ((len(items) + WX_COLS - 1) // WX_COLS) * WX_CARD_H + \
                  max(0, ((len(items) + WX_COLS - 1) // WX_COLS) - 1) * WX_CARD_GY
        view_h = WX_LIST_BOTTOM - WX_LIST_TOP
        if content > view_h and items:
            mx = wanxiang_max_scroll(len(items))
            frac = view_h / float(content)
            th = max(24.0, (view_h - 4) * frac)
            ytop = WX_LIST_TOP + 2 + (view_h - 4 - th) * (scroll / float(max(1, mx)))
            d.rounded_rectangle(B((386, WX_LIST_TOP + 2, 390, WX_LIST_BOTTOM - 2)), RAD(2), fill=(240, 232, 248, 255))
            d.rounded_rectangle(B((386, ytop, 390, ytop + th)), RAD(2), fill=(255, 163, 200, 240))
        return img

    def _wx_kind_imported(self, key):
        if self.wx is None:
            return 0
        return self.wx.total_imported(key)

    def _wx_kind_planned(self, key):
        if self.wx is None:
            return 0
        return int(self.wx.kind_meta(key).get("planned", 0) or 0)

    def _bb_mgr_page(self, img, d, s, W, H, B, P, RAD, hover, bb, scroll=0):
        """设置 · 识物未收录管理页：未收录/待确认图标列表，可命名或删除。"""
        self.bbm_hit_rects = []
        hit_list = self.bbm_hit_rects

        def add_hit(key, rect):
            hit_list.append((key, tuple(float(v) for v in rect)))

        # 返回按钮
        hvb = hover == ("bbm_back",)
        d.rounded_rectangle(B(BBM_BACK_RECT), RAD(14),
                            fill=(255, 238, 246, 255) if hvb else (252, 247, 255, 255),
                            outline=(255, 150, 192, 255) if hvb else (233, 221, 247, 255),
                            width=RAD(1.2) if hvb else RAD(1.0))
        d.text(P(46, 134), "‹", font=self.font(15, True), fill=(186, 84, 136, 255), anchor="lm")
        d.text(P(64, 134), "返回", font=self.font(11.2, True), fill=PINK_TEXT, anchor="lm")
        add_hit(("bbm_back",), BBM_BACK_RECT)

        items = list(bb.get("items") or [])
        editing_id = bb.get("editing_id")
        d.text(P(116, 134), "设置 · 识物未收录", font=self.font(13.6, True), fill=INK, anchor="lm")
        d.text(P(384, 135), "共 %d 个" % len(items), font=self.font(9.0), fill=INK_SOFT, anchor="rm")
        d.text(P(38, 168), self._ellipsize(self.font(8.8),
                                           "识别时未收录/不确定的图标会自动记在这里，命名后同样的图标会直接显示该名字。", 344),
               font=self.font(8.8), fill=INK_SOFT, anchor="lm")

        if not items:
            d.rounded_rectangle(B((42, 226, 370, 492)), RAD(20), fill=(252, 248, 255, 255),
                                outline=(236, 225, 247, 255), width=RAD(1.2))
            d.text(P(206, 302), "还没有未收录图标", font=self.font(14.5, True), fill=INK, anchor="mm")
            d.text(P(206, 342), "开启识物后，遇到认不出的图标", font=self.font(9.6), fill=INK_SOFT, anchor="mm")
            d.text(P(206, 364), "会自动记录到这里", font=self.font(9.6), fill=INK_SOFT, anchor="mm")
            d.text(P(206, 408), "给它们起个名字，之后就能直接认出来了", font=self.font(9.2), fill=INK_SOFT, anchor="mm")
        else:
            sc = max(0, int(scroll or 0))
            for idx, it in enumerate(items):
                y = BBM_LIST_TOP + idx * (BBM_ROW_H + BBM_ROW_GAP) - sc
                if y < BBM_LIST_TOP - 0.01 or y + BBM_ROW_H > BBM_LIST_BOTTOM + 0.01:
                    continue
                iid = it.get("id")
                editing = editing_id == iid
                d.rounded_rectangle(B((32, y, 380, y + BBM_ROW_H)), RAD(16),
                                    fill=(255, 247, 252, 255) if editing else (255, 253, 255, 255),
                                    outline=(255, 140, 186, 255) if editing else (240, 226, 249, 255),
                                    width=RAD(1.6) if editing else RAD(1.0))
                # 缩略图（游戏图标原样 72×72 存 PNG）
                thumb = it.get("thumb")
                if thumb is not None:
                    try:
                        tim = thumb.resize((56, 56), Image.Resampling.LANCZOS).convert("RGBA")
                        img.alpha_composite(tim, P(48, y + 12))
                        d = ImageDraw.Draw(img)
                    except Exception:
                        thumb = None
                if thumb is None:
                    d.rounded_rectangle(B((48, y + 16, 104, y + 62)), RAD(12),
                                        fill=(96, 88, 80, 255), outline=(236, 226, 244, 255), width=RAD(1.0))
                    d.text(P(76, y + 39), "?", font=self.font(15, True), fill=(255, 244, 250, 255), anchor="mm")
                topn = str(it.get("top_name") or "")
                lvl = str(it.get("level") or "unknown")
                if lvl == "maybe" and topn:
                    title = "疑似：" + topn
                elif lvl == "maybe":
                    title = "疑似图标 · 待确认"
                else:
                    title = "未收录"
                can_confirm = (lvl == "maybe" and bool(topn))
                d.text(P(120, y + 24), self._ellipsize(self.font(11.6, True), title, 168),
                       font=self.font(11.6, True), fill=INK, anchor="lm")
                if can_confirm:
                    sub = "出现 %d 次 · 点「确定」直接采用疑似名" % int(it.get("count", 1) or 1)
                else:
                    sub = "出现 %d 次 · 点右侧「命名」确认" % int(it.get("count", 1) or 1)
                d.text(P(120, y + 49), self._ellipsize(self.font(8.8), sub, 170),
                       font=self.font(8.8), fill=INK_SOFT, anchor="lm")
                # 疑似条目：顶部并排「确定」「命名」，确定为直接用疑似名；未收录只有「命名」
                if can_confirm:
                    rc = (300, y + 12, 332, y + 36)
                    hvc = hover == ("bbm_confirm", iid)
                    d.rounded_rectangle(B(rc), RAD(10),
                                        fill=(255, 132, 178, 255) if hvc else (255, 154, 192, 255),
                                        outline=(255, 110, 164, 255) if hvc else (255, 132, 178, 255),
                                        width=RAD(1.1))
                    d.text(P((rc[0] + rc[2]) / 2.0, (rc[1] + rc[3]) / 2.0 - 0.5), "确定",
                           font=self.font(8.6, True), fill=(255, 255, 255, 255), anchor="mm")
                    add_hit(("bbm_confirm", iid), rc)
                    rn = (336, y + 12, 368, y + 36)
                    _rn_fs = 8.6
                else:
                    rn = (300, y + 12, 368, y + 36)
                    _rn_fs = 9.4
                # 命名按钮
                hvn = hover == ("bbm_name", iid)
                d.rounded_rectangle(B(rn), RAD(10),
                                    fill=(255, 150, 190, 255) if hvn else (255, 238, 246, 255),
                                    outline=(255, 120, 170, 255) if hvn else (255, 178, 210, 255),
                                    width=RAD(1.1))
                d.text(P((rn[0] + rn[2]) / 2.0, (rn[1] + rn[3]) / 2.0 - 0.5), "命名",
                       font=self.font(_rn_fs, True),
                       fill=(255, 255, 255, 255) if hvn else PINK_TEXT, anchor="mm")
                add_hit(("bbm_name", iid), rn)
                # 删除按钮
                rd = (300, y + 42, 368, y + 66)
                hvd = hover == ("bbm_del", iid)
                d.rounded_rectangle(B(rd), RAD(10),
                                    fill=(255, 236, 244, 255) if hvd else (250, 246, 255, 255),
                                    outline=(255, 150, 190, 255) if hvd else (232, 220, 246, 255),
                                    width=RAD(1.0))
                d.text(P(334, y + 53.5), "删除", font=self.font(9.0, True),
                       fill=(200, 70, 124, 255) if hvd else (154, 130, 170, 255), anchor="mm")
                add_hit(("bbm_del", iid), rd)
            mx = bb_mgr_max_scroll(len(items))
            if mx > 0:
                _sx = 385.6
                _len = BBM_LIST_BOTTOM - BBM_LIST_TOP
                _th = max(28.0, _len * _len / (_len + float(mx)))
                _frac = max(0.0, min(1.0, float(sc) / float(mx)))
                _ty = BBM_LIST_TOP + (_len - _th) * _frac
                d.rounded_rectangle(B((_sx, BBM_LIST_TOP, _sx + 3.2, BBM_LIST_BOTTOM)), RAD(2), fill=(242, 233, 249, 255))
                d.rounded_rectangle(B((_sx, _ty, _sx + 3.2, _ty + _th)), RAD(2), fill=(255, 154, 196, 255))

        # 底部命名占位条（命名时原生 EDIT 覆盖在 BBM_EDIT_RECT 上）
        eh = bool(editing_id)
        d.rounded_rectangle(B((32, 598, 380, 640)), RAD(15),
                            fill=(255, 248, 253, 255) if eh else (251, 247, 255, 255),
                            outline=(255, 148, 190, 255) if eh else (234, 224, 246, 255),
                            width=RAD(1.3) if eh else RAD(1.0))
        if not eh:
            d.text(P(206, 619), "点右侧「命名」，在这里输入名字并回车保存", font=self.font(8.8),
                   fill=(172, 156, 190, 255), anchor="mm")
        else:
            d.text(P(354.5, 619.5), "回车保存", font=self.font(8.4, True), fill=PINK_TEXT, anchor="mm")
        return img

    def _settings_page(self, img, d, s, W, H, B, P, RAD, hover, st):
        d.text(P(34, 133), "设置", font=self.font(16, True), fill=INK, anchor="lm")
        self.settings_toggle_rects = {}

        # 右上入口：设 置 → 识 物 未 收 录（显示待处理数量）
        _bc = int(st.get("bb_unknown_count", 0) or 0)
        _bhov = hover == ("bbm_open",)
        d.rounded_rectangle(B(BBM_OPEN_RECT), RAD(14),
                            fill=(255, 238, 246, 255) if _bhov else (251, 246, 255, 255),
                            outline=(255, 150, 192, 255) if _bhov else (233, 221, 247, 255),
                            width=RAD(1.2) if _bhov else RAD(1.0))
        _btxt = ("识物未收录 %d ›" % _bc) if _bc else "识物未收录 ›"
        d.text(P((BBM_OPEN_RECT[0] + BBM_OPEN_RECT[2]) / 2.0, 132), _btxt, font=self.font(10.0, True),
               fill=PINK_TEXT if (_bc or _bhov) else (150, 120, 166, 255), anchor="mm")

        # ---------- 在线更新（精简：当前版本 / 检查更新 / 状态） ----------
        _pb = B((32, 148, 380, 238))
        panel = _round_surface(_pb, RAD(17), (250, 246, 255), (255, 246, 250),
                               outline=(238, 226, 250, 255), ow=RAD(1.0))
        img.alpha_composite(panel, (_pb[0], _pb[1]))
        d = ImageDraw.Draw(img)
        d.text(P(48, 171), "当前版本", font=self.font(10.5), fill=INK_SOFT, anchor="lm")
        d.text(P(126, 171), "v" + str(st.get("current", "")), font=self.font(12, True), fill=INK, anchor="lm")

        status = str(st.get("status", "idle"))
        btn_label, btn_on = "检查更新", True
        msg, mcol = "", INK_SOFT
        if status == "available":
            msg, mcol = "发现新版本 v%s" % st.get("latest", ""), PINK_TEXT
            btn_label = "下载并更新"
        elif status == "downloading":
            pct = max(0, min(100, int(st.get("progress", 0))))
            msg = "正在下载… %d%%" % pct
            btn_label, btn_on = "下载中…", False
        elif status == "ready":
            msg, mcol = "更新已下载，重启生效", (66, 150, 110, 255)
            btn_label = "重启并安装"
        elif status == "checking":
            msg, mcol = "正在检查更新…", INK_SOFT
            btn_label, btn_on = "检查中…", False
        elif status == "uptodate":
            msg, mcol = "已是最新版本", (66, 150, 110, 255)
        elif status == "error":
            msg, mcol = "检查失败：" + str(st.get("error", "")), (200, 80, 90, 255)
            btn_label = "重新检查"

        br = SET_UPD_BTN
        hov = (hover == ("update_primary",)) and btn_on
        if btn_on:
            top_col, bot_col = ((255, 166, 198), (255, 124, 170)) if hov else ((255, 149, 187), (255, 110, 158))
            tcol = (255, 255, 255, 255)
        else:
            top_col, bot_col = (240, 232, 248), (234, 226, 244)
            tcol = (170, 152, 188, 255)
        bb = B(br)
        btn = _round_surface(bb, RAD(14), top_col, bot_col)
        img.alpha_composite(btn, (bb[0], bb[1]))
        d = ImageDraw.Draw(img)
        d.text(P((br[0] + br[2]) / 2, (br[1] + br[3]) / 2 - 0.5), btn_label, font=self.font(11, True),
               fill=tcol, anchor="mm")
        if msg:
            d.text(P(164, 204), self._ellipsize(self.font(11), msg, 208), font=self.font(11), fill=mcol, anchor="lm")

        # ---------- 快捷键（去掉下方说明行） ----------
        _kb = B((32, 246, 380, 374))
        kpanel = _round_surface(_kb, RAD(17), (250, 246, 255), (255, 246, 250),
                                outline=(238, 226, 250, 255), ow=RAD(1.0))
        img.alpha_composite(kpanel, (_kb[0], _kb[1]))
        d = ImageDraw.Draw(img)
        d.text(P(48, 270), "快捷键", font=self.font(13, True), fill=INK, anchor="lm")
        d.line([P(48, 284), P(364, 284)], fill=(236, 226, 248, 255), width=RAD(1.0))

        cap = str(st.get("hk_capture", "") or "")
        rows = (("corner", "切换位置（右上 / 左上）", st.get("hk_corner") or "Ctrl + Alt + H"),
                ("toggle", "展开 / 收起成图标", st.get("hk_toggle") or "Ctrl + Alt + S"))
        cap_font = self.font(10, True)
        for i, (key, label, txt) in enumerate(rows):
            cy = 310 + i * 38
            d.text(P(48, cy), label, font=self.font(11), fill=(86, 66, 102, 255), anchor="lm")
            shown = "等待按键…" if cap == key else str(txt or "")
            kw = cap_font.getlength(shown) / s + 16
            kx1 = 327
            kx0 = kx1 - kw
            d.rounded_rectangle(B((kx0, cy - 12, kx1, cy + 12)), RAD(8),
                                fill=(255, 240, 247, 255) if cap == key else (247, 240, 252, 255),
                                outline=(255, 168, 200, 255) if cap == key else (226, 215, 244, 255), width=RAD(1.0))
            d.text(P((kx0 + kx1) / 2, cy - 0.5), shown, font=cap_font,
                   fill=(214, 76, 131, 255) if cap == key else (110, 92, 130, 255), anchor="mm")
            rb = HK_EDIT_RECTS[key]
            bh = hover == ("hk_edit", key)
            if cap == key:
                d.rounded_rectangle(B(rb), RAD(10), fill=(255, 226, 239, 255), outline=(255, 150, 190, 255), width=RAD(1.1))
                bt = "取消"
            elif bh:
                d.rounded_rectangle(B(rb), RAD(10), fill=(255, 233, 243, 255), outline=(255, 168, 200, 255), width=RAD(1.1))
                bt = "改键"
            else:
                d.rounded_rectangle(B(rb), RAD(10), fill=(255, 243, 248, 255), outline=(250, 200, 222, 255), width=RAD(1.0))
                bt = "改键"
            d.text(P((rb[0] + rb[2]) / 2, (rb[1] + rb[3]) / 2 - 0.5), bt, font=self.font(10, True),
                   fill=(214, 76, 131, 255), anchor="mm")

        hk_status = str(st.get("hk_status", "") or "")
        if cap:
            tip, tcol2 = "请按新组合键（Esc 取消）", PINK_TEXT
        elif hk_status:
            tip = hk_status
            tcol2 = (110, 92, 130, 255) if "已保存" in hk_status else (200, 80, 90, 255)
        else:
            tip, tcol2 = "", INK_SOFT
        if tip:
            d.text(P(364, 270.5), self._ellipsize(self.font(9.5), tip, 190), font=self.font(9.5), fill=tcol2, anchor="rm")

        # ---------- 到点气泡（肥料筒计时）：一直显示 / 只显示 10 秒 ----------
        _bb = B(MEMO_SET_CARD)
        bpanel = _round_surface(_bb, RAD(17), (250, 246, 255), (255, 246, 250),
                                outline=(238, 226, 250, 255), ow=RAD(1.0))
        img.alpha_composite(bpanel, (_bb[0], _bb[1]))
        d = ImageDraw.Draw(img)
        d.text(P(48, 402), "到点气泡", font=self.font(12.5, True), fill=INK, anchor="lm")
        d.text(P(366, 403), "肥料筒计时到点 · 小助手收起时", font=self.font(8.8), fill=INK_SOFT, anchor="rm")
        cur_bubble = int(st.get("memo_bubble", 0) or 0)
        for _key, _rect in MEMO_BUBBLE_RECTS.items():
            _label = "一直显示" if _key == "always" else "只显示 10 秒"
            _sel = (cur_bubble == 0 and _key == "always") or (cur_bubble == 10 and _key == "10")
            _hov = hover == ("set_bubble", _key)
            if _sel:
                _pb2 = B(_rect)
                lay = _round_surface(_pb2, RAD(13), (255, 149, 187), (255, 110, 158))
                img.alpha_composite(lay, (_pb2[0], _pb2[1]))
                d = ImageDraw.Draw(img)
                _tc2 = (255, 255, 255, 255)
            else:
                d.rounded_rectangle(B(_rect), RAD(13), fill=(255, 243, 249, 255) if _hov else (248, 243, 253, 255),
                                    outline=(255, 168, 200, 255) if _hov else (231, 219, 246, 255), width=RAD(1.0))
                _tc2 = (150, 112, 168, 255) if _hov else (132, 114, 152, 255)
            d.text(P((_rect[0] + _rect[2]) / 2, (_rect[1] + _rect[3]) / 2 - 0.5), _label,
                   font=self.font(11.0, _sel), fill=_tc2, anchor="mm")

        # ---------- 可折叠：作者说明 / 版本更新内容 ----------
        opened = str(st.get("set_open", "") or "")
        acc_y = 460
        ax0, ax1 = 32, 380

        def section(key, title, items):
            nonlocal acc_y
            h = 46
            self.settings_toggle_rects[key] = (ax0, acc_y, ax1, acc_y + h)
            is_open = (opened == key)
            hovh = hover == ("settoggle", key)
            lines = []
            if is_open:
                f_item = self.font(9)
                for i, item in enumerate(items, 1):
                    lines.extend(self._wrap_chars(f_item, "%d. %s" % (i, item), 314))
                h = 46 + 16 + len(lines) * 14.2 + 12
            d.rounded_rectangle(B((ax0, acc_y, ax1, acc_y + h)), RAD(16),
                                fill=(255, 247, 252, 255) if hovh else (250, 246, 255, 255),
                                outline=(255, 170, 202, 255) if hovh else (238, 226, 250, 255), width=RAD(1.0))
            d.text(P(48, acc_y + 23), title, font=self.font(13, True), fill=INK, anchor="lm")
            cx, cy = 356, acc_y + 23
            if is_open:
                d.line([P(cx - 5, cy - 2), P(cx, cy + 4), P(cx + 5, cy - 2)], fill=(160, 140, 185, 255),
                       width=RAD(1.8), joint="curve")
                d.line([P(48, acc_y + 44), P(364, acc_y + 44)], fill=(236, 226, 248, 255), width=RAD(1.0))
                yy = acc_y + 46 + 16
                for ln in lines:
                    d.text(P(48, yy), ln, font=self.font(9), fill=(110, 94, 128, 255), anchor="lm")
                    yy += 14.2
            else:
                d.line([P(cx - 2, cy - 5), P(cx + 4, cy), P(cx - 2, cy + 5)], fill=(160, 140, 185, 255),
                       width=RAD(1.8), joint="curve")
            acc_y += h + 8

        section("about", "作者说明", ABOUT_ITEMS)
        section("updates", "版本更新内容", CHANGELOG_ITEMS)
        return img

    # ============================================================ 搜索与筛选 ====
    @staticmethod
    def _search_badge(page, query, owned_map, cfilters, ffilters):
        """主界面放大镜图标角标：已生效的条件数（关键词算 1 条）。"""
        n = 1 if query else 0
        if page == "recipes":
            n += len(owned_map or {})
        elif page == "creatures":
            n += sum(len(v) for v in (cfilters or {}).values())
        elif page == "flowers":
            n += sum(len(v) for v in (ffilters or {}).values())
        return n

    def _draw_search_button(self, img, d, s, B, P, RAD, hover, badge=0):
        """主界面右上角的圆形放大镜按钮（点击展开搜索与筛选面板）。"""
        cx, cy, r = 369, 137, 19
        hov = hover == ("search_btn",)
        d.ellipse(B((cx - r, cy - r, cx + r, cy + r)),
                  fill=(255, 237, 246, 255) if hov else (250, 243, 255, 255),
                  outline=(255, 160, 198, 255) if hov else (234, 221, 247, 255), width=RAD(1.4))
        col = (214, 76, 131, 255) if hov else (122, 105, 152, 255)
        d.ellipse(B((cx - 7.5, cy - 8.5, cx + 4.5, cy + 3.5)), outline=col, width=RAD(1.8))
        d.line([P(cx + 3.2, cy + 2.2), P(cx + 9, cy + 8)], fill=col, width=RAD(2.0))
        if badge:
            txt = str(badge) if badge < 10 else "9+"
            bw = 16 if len(txt) == 1 else 21
            bx1, by1 = cx + r + 1, cy - r + 7
            bx0, by0 = bx1 - bw, by1 - 16
            d.rounded_rectangle(B((bx0, by0, bx1, by1)), RAD(8), fill=(255, 74, 132, 255),
                                outline=(255, 255, 255, 255), width=RAD(1.4))
            d.text(P((bx0 + bx1) / 2, (by0 + by1) / 2 - 0.5), txt, font=self.font(8.3, True),
                   fill=(255, 255, 255, 255), anchor="mm")

    def _search_panel(self, img, d, s, W, H, B, P, RAD, hover, page, query, editing, items,
                      cfilters, ffilters, owned_map):
        """放大镜展开后的「搜索与筛选」面板（菜谱 / 图鉴 / 鲜花 / 友邻共用）。"""
        self.sp_chip_rects = {}
        self.last_list_rows = []
        _pr = B(SEARCH_PANEL_RECT)
        _pan = _round_surface(_pr, RAD(20), (255, 252, 250), (255, 244, 250),
                              outline=(246, 220, 235, 255), ow=RAD(1.2))
        img.alpha_composite(_pan, (_pr[0], _pr[1]))
        d = ImageDraw.Draw(img)

        # 搜索框
        _fb = B(SP_SEARCH_RECT)
        field = _round_surface(_fb, RAD(20), (249, 244, 254), (244, 238, 250),
                               outline=(235, 226, 247, 255), ow=RAD(1.0))
        img.alpha_composite(field, (_fb[0], _fb[1]))
        d = ImageDraw.Draw(img)
        icol = (150, 134, 168, 255)
        d.ellipse(B((52.5, 138.5, 63.5, 149.5)), outline=icol, width=RAD(1.7))
        d.line([P(62, 148), P(66, 152)], fill=icol, width=RAD(1.9))
        if not editing:
            if query:
                d.text(P(78, 146), self._ellipsize(self.font(12.5), query, 230),
                       font=self.font(12.5), fill=INK, anchor="lm")
            else:
                ph = {"creatures": "搜索生物…", "flowers": "搜索鲜花…", "neighbors": "搜索友邻…"}.get(page, "搜索菜品…")
                d.text(P(78, 146), ph, font=self.font(12.5), fill=(167, 155, 184, 255), anchor="lm")
        if query and not editing:
            hovq = hover == ("sp_clearq",)
            cx, cy = 326, 146
            d.ellipse(B((cx - 10, cy - 10, cx + 10, cy + 10)),
                      fill=(228, 217, 240, 255) if hovq else (238, 228, 247, 255))
            c2 = (96, 80, 118, 255) if hovq else (128, 112, 150, 255)
            d.line([P(cx - 3.2, cy - 3.2), P(cx + 3.2, cy + 3.2)], fill=c2, width=RAD(1.6))
            d.line([P(cx + 3.2, cy - 3.2), P(cx - 3.2, cy + 3.2)], fill=c2, width=RAD(1.6))

        # 圆形关闭按钮：和主界面放大镜在同一个位置，再点一次 = 直接关闭（不改筛选）
        hovx = hover == ("sp_close",)
        cx, cy, r = 369, 137, 19
        d.ellipse(B((cx - r, cy - r, cx + r, cy + r)),
                  fill=(255, 237, 246, 255) if hovx else (250, 243, 255, 255),
                  outline=(255, 160, 198, 255) if hovx else (234, 221, 247, 255), width=RAD(1.4))
        xcol = (214, 76, 131, 255) if hovx else (122, 105, 152, 255)
        d.line([P(cx - 5, cy - 5), P(cx + 5, cy + 5)], fill=xcol, width=RAD(1.9))
        d.line([P(cx + 5, cy - 5), P(cx - 5, cy + 5)], fill=xcol, width=RAD(1.9))

        fc = self.font(10.5)
        fcb = self.font(10.5, True)
        if page in ("creatures", "flowers"):
            spec = CREATURE_FILTERS if page == "creatures" else FLOWER_FILTERS
            store = self.cs if page == "creatures" else self.fs
            selmap = cfilters if page == "creatures" else ffilters
            y = 180
            for key, label in spec:
                opts = store.options.get(key, [])
                sel = selmap.get(key) or set()
                d.text(P(44, y + 8), label, font=fcb, fill=PINK_TEXT, anchor="lm")
                if sel:
                    lw = fcb.getlength(label) / s
                    d.text(P(44 + lw + 8, y + 8.6), "已选 %d" % len(sel), font=self.font(9.3),
                           fill=INK_SOFT, anchor="lm")
                y += 18
                x = 44.0
                row_h = 23
                for opt in opts:
                    w = fc.getlength(opt) / s + 16
                    if x + w > 368 and x > 44:
                        x = 44.0
                        y += row_h + 4
                    hovc = hover == ("sp_chip", key, opt)
                    on = opt in sel
                    if on:
                        d.rounded_rectangle(B((x, y, x + w, y + row_h)), RAD(12),
                                            fill=(255, 118, 164, 255) if hovc else (255, 138, 180, 255))
                        d.text(P(x + w / 2, y + row_h / 2 - 0.5), opt, font=fcb,
                               fill=(255, 255, 255, 255), anchor="mm")
                    else:
                        d.rounded_rectangle(B((x, y, x + w, y + row_h)), RAD(12),
                                            fill=(255, 236, 244, 255) if hovc else (248, 243, 253, 255),
                                            outline=(255, 156, 196, 255) if hovc else (233, 221, 247, 255), width=RAD(1.0))
                        d.text(P(x + w / 2, y + row_h / 2 - 0.5), opt, font=fc,
                               fill=(110, 94, 128, 255), anchor="mm")
                    self.sp_chip_rects[("sp_chip", key, opt)] = (x, y, x + w, y + row_h)
                    x += w + 5
                y += row_h + 4
        elif page == "recipes":
            y = 180
            for gname, names in PICK_GROUPS:
                d.text(P(44, y + 8), gname, font=fcb, fill=PINK_TEXT, anchor="lm")
                lw = fcb.getlength(gname) / s
                _cntg = sum(1 for n in names if owned_map.get(n))
                if gname == "颜色":
                    _hint = (("已选 %d · " % _cntg) if _cntg else "") + "选某色可通配同色蔬菜/水果配方"
                    d.text(P(44 + lw + 8, y + 8.6), _hint, font=self.font(9.0),
                           fill=INK_SOFT, anchor="lm")
                elif _cntg:
                    d.text(P(44 + lw + 8, y + 8.6), "已选 %d" % _cntg, font=self.font(9.3),
                           fill=INK_SOFT, anchor="lm")
                y += 18
                x = 44.0
                row_h = 23
                for name in names:
                    w = fcb.getlength(name) / s + 16
                    if x + w > 368 and x > 44:
                        x = 44.0
                        y += row_h + 4
                    q = owned_map.get(name)
                    hovc = hover == ("sp_pick", name)
                    if q == "紫":
                        d.rounded_rectangle(B((x, y, x + w, y + row_h)), RAD(12),
                                            fill=(173, 131, 236, 255) if hovc else (160, 118, 226, 255))
                        d.text(P(x + w / 2, y + row_h / 2 - 0.5), name, font=fcb, fill=(255, 255, 255, 255), anchor="mm")
                    elif q == "金":
                        d.rounded_rectangle(B((x, y, x + w, y + row_h)), RAD(12),
                                            fill=(250, 202, 108, 255) if hovc else (247, 193, 88, 255))
                        d.text(P(x + w / 2, y + row_h / 2 - 0.5), name, font=fcb, fill=(112, 72, 18, 255), anchor="mm")
                    elif q == "普通":
                        d.rounded_rectangle(B((x, y, x + w, y + row_h)), RAD(12),
                                            fill=(255, 158, 190, 255) if hovc else (255, 138, 178, 255))
                        d.text(P(x + w / 2, y + row_h / 2 - 0.5), name, font=fcb, fill=(255, 255, 255, 255), anchor="mm")
                    else:
                        d.rounded_rectangle(B((x, y, x + w, y + row_h)), RAD(12),
                                            fill=(255, 236, 244, 255) if hovc else (248, 243, 253, 255),
                                            outline=(255, 156, 196, 255) if hovc else (233, 221, 247, 255), width=RAD(1.0))
                        d.text(P(x + w / 2, y + row_h / 2 - 0.5), name, font=fc, fill=(110, 94, 128, 255), anchor="mm")
                    self.sp_chip_rects[("sp_pick", name)] = (x, y, x + w, y + row_h)
                    x += w + 5
                y += row_h + 4

            # 图例：点一下选中（普通），再点切换：普通 → 紫 → 金 → 取消
            ly = 552.0
            lf = self.font(10)
            lfb = self.font(9.2, True)
            lcol = (146, 130, 166, 255)
            d.text(P(44, ly), "点一下选中，再点切换：", font=lf, fill=lcol, anchor="lm")
            lx = 44 + lf.getlength("点一下选中，再点切换：") / s + 3
            for _lbl, _bg, _fg in (("普通", (255, 138, 178, 255), (255, 255, 255, 255)),
                                   ("紫", (160, 118, 226, 255), (255, 255, 255, 255)),
                                   ("金", (247, 193, 88, 255), (112, 72, 18, 255))):
                _w = lfb.getlength(_lbl) / s + 12
                d.rounded_rectangle(B((lx, ly - 8.5, lx + _w, ly + 8.5)), RAD(8), fill=_bg)
                d.text(P(lx + _w / 2, ly - 0.5), _lbl, font=lfb, fill=_fg, anchor="mm")
                lx += _w + 3
                d.text(P(lx, ly), "→", font=lf, fill=lcol, anchor="lm")
                lx += lf.getlength("→") / s + 3
            d.text(P(lx, ly), "取消", font=lf, fill=lcol, anchor="lm")
            d.text(P(44, 577), "单个配料也能筛出对应菜谱；全部满足会标「材料齐」", font=self.font(9.5),
                   fill=(160, 144, 178, 255), anchor="lm")
        else:  # neighbors
            d.text(P(46, 200), "输入关键词搜索友邻，清空后显示全部", font=self.font(10.5), fill=(160, 144, 178, 255), anchor="lm")
            d.text(P(46, 224), "搜索范围：名字、身份、出身、标签、礼物名", font=self.font(9.8), fill=(176, 160, 192, 255), anchor="lm")

        # 底部按钮
        db = SP_DONE_RECT
        hovd = hover == ("sp_done",)
        top = (255, 160, 195) if hovd else (255, 149, 187)
        bot = (255, 116, 164) if hovd else (255, 110, 158)
        btn = _round_surface(B(db), RAD(16), top, bot)
        img.alpha_composite(btn, (B(db)[0], B(db)[1]))
        d = ImageDraw.Draw(img)
        d.text(P((db[0] + db[2]) / 2, (db[1] + db[3]) / 2 - 0.5), "完成 · 找到 %d 条" % len(items),
               font=self.font(12, True), fill=(255, 255, 255, 255), anchor="mm")
        cb = SP_CLEAR_RECT
        hovc = hover == ("sp_clear",)
        d.rounded_rectangle(B(cb), RAD(16), fill=(255, 236, 244, 255) if hovc else (250, 244, 255, 255),
                            outline=(255, 164, 198, 255) if hovc else (233, 221, 247, 255), width=RAD(1.1))
        d.text(P((cb[0] + cb[2]) / 2, (cb[1] + cb[3]) / 2 - 0.5), "清空", font=self.font(12, hovc),
               fill=PINK_TEXT if hovc else (126, 110, 146, 255), anchor="mm")
        return img

    # ---- 扫描按钮 / 提示（菜谱页、图鉴页共用）
    def _draw_scan_help_button(self, d, B, P, RAD, hover):
        """扫描按钮旁的小问号；鼠标移上去时由 _draw_scan_help_tooltip 画介绍浮窗。"""
        hov = hover == ("scan_help",)
        cx, cy, r = 170.0, 136.0, 8.6
        d.ellipse(B((cx - r, cy - r, cx + r, cy + r)),
                  fill=(255, 236, 246, 255) if hov else (248, 243, 253, 255),
                  outline=(255, 150, 194, 255) if hov else (224, 210, 243, 255), width=RAD(1.1))
        d.text(P(cx, cy - 0.5), "?", font=self.font(10.2, True),
               fill=(214, 76, 131, 255) if hov else (126, 110, 146, 255), anchor="mm")

    def _scan_help_thumb(self, w_px, h_px, radius_px):
        """例图缩略图（懒加载 + 圆角蒙版 + 缓存）。"""
        key = (w_px, h_px, radius_px)
        if key in self._scan_help_img_cache:
            return self._scan_help_img_cache[key]
        thumb = None
        try:
            if os.path.isfile(SCAN_HELP_IMAGE_PATH):
                im = Image.open(SCAN_HELP_IMAGE_PATH).convert("RGBA").resize((w_px, h_px), Image.Resampling.LANCZOS)
                mask = Image.new("L", (w_px, h_px), 0)
                ImageDraw.Draw(mask).rounded_rectangle((0, 0, w_px - 1, h_px - 1), radius_px, fill=255)
                im.putalpha(mask)
                thumb = im
        except Exception:
            thumb = None
        self._scan_help_img_cache[key] = thumb
        return thumb

    def _draw_scan_help_tooltip(self, img, s, B, P, RAD):
        """扫描功能说明小浮窗：保持原浮窗大小，左侧缩略例图 + 右侧说明文字。"""
        x0, y0, w = 44.0, 160.0, 304.0
        pad_x = 10.0
        img_w, img_h, gap = 85.0, 48.0, 8.0
        inner_w = w - pad_x * 2 - img_w - gap      # 191
        vf = self.font(9.0)
        lines = list(SCAN_HELP_LINES)
        if "".join(lines) != SCAN_HELP_TEXT or any(vf.getlength(ln) / s > inner_w for ln in lines):
            # 安全兜底：语义换行不一致或宽度超限时自动换行
            lines = []
            for fsz in (9.4, 9.2, 9.0, 8.8, 8.6):
                vf = self.font(fsz)
                lines = self._wrap_chars(vf, SCAN_HELP_TEXT, inner_w)
                if len(lines) <= 4:
                    break
        line_h = 13.6
        pad_top, pad_bottom = 9.0, 8.0
        h = pad_top + len(lines) * line_h + pad_bottom   # 4 行时 71.4，与原浮窗 71.5 基本一致
        x1, y1 = x0 + w, y0 + h
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle(B((x0 + 1.5, y0 + 4.0, x1 + 1.5, y1 + 4.0)), RAD(16),
                                              fill=(120, 90, 130, 34))
        sh = sh.filter(ImageFilter.GaussianBlur(RAD(3.0)))
        img.alpha_composite(sh)
        bub = _round_surface(B((x0, y0, x1, y1)), RAD(15), (255, 253, 250), (255, 246, 251),
                             outline=(246, 214, 231, 255), ow=RAD(1.1))
        bx0, by0 = B((x0, y0))[0], B((x0, y0))[1]
        img.alpha_composite(bub, (bx0, by0))
        d = ImageDraw.Draw(img)
        # 指向问号的小尖角
        d.polygon([P(170, y0 - 5.5), P(163.5, y0 + 1.5), P(176.5, y0 + 1.5)], fill=(255, 252, 250, 255))
        # 左侧缩略例图
        ix0 = x0 + pad_x
        iy0 = y0 + (h - img_h) / 2.0
        thumb = self._scan_help_thumb(int(round(img_w * s)), int(round(img_h * s)), RAD(5))
        if thumb is not None:
            img.alpha_composite(thumb, (int(round(ix0 * s)), int(round(iy0 * s))))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle(B((ix0, iy0, ix0 + img_w, iy0 + img_h)), RAD(5),
                                outline=(236, 214, 230, 255), width=RAD(1.0))
        # 右侧说明文字（行数和原三行版本不同，但浮窗总尺寸保持 304×约72）
        tx = ix0 + img_w + gap
        cy0 = y0 + pad_top + line_h / 2.0
        for i, ln in enumerate(lines):
            d.text(P(tx, cy0 + i * line_h), ln, font=vf, fill=(100, 84, 122, 255), anchor="lm")

    def _draw_scan_button(self, d, B, P, RAD, hover, scanning, rect, cy):
        hov = hover == ("scan",)
        cx = (rect[0] + rect[2]) / 2
        if scanning:
            d.rounded_rectangle(B(rect), RAD(13), fill=(246, 240, 250, 255),
                                outline=(233, 221, 247, 255), width=RAD(1.0))
            d.text(P(cx, cy - 0.5), "扫描中", font=self.font(10, True), fill=(168, 150, 188, 255), anchor="mm")
        else:
            d.rounded_rectangle(B(rect), RAD(13),
                                fill=(255, 226, 239, 255) if hov else (255, 237, 245, 255),
                                outline=(255, 168, 200, 255), width=RAD(1.2))
            d.text(P(cx, cy - 0.5), "扫描", font=self.font(10.5, True), fill=(214, 76, 131, 255), anchor="mm")

    def _draw_scan_hint(self, d, s, P, cy):
        d.text(P(SCAN_HINT_X, cy), SCAN_HINT, font=self.font(9), fill=(176, 160, 192, 255), anchor="lm")

    # ============================================================ 生物图鉴 ===
    def _creatures_page(self, img, d, s, W, H, B, P, RAD, hover, query, items,
                        cfilters, selected_cid, scroll, dropdown, scanning=False, scan_toast=None):
        sel_c = self.cs.by_id.get(selected_cid) if selected_cid is not None else None
        view_bottom = CLIST_BOTTOM if sel_c is not None else CLIST_BOTTOM_FULL
        # ---- 列表头
        ft = self.font(13.5, True)
        d.text(P(34, CLIST_HEADER_Y), "生物", font=ft, fill=INK, anchor="lm")
        d.text(P(34 + ft.getlength("生物") / s + 8, CLIST_HEADER_Y + 1), str(len(items)),
               font=self.font(11), fill=INK_SOFT, anchor="lm")
        # 「扫描」按钮：截图一次 → OCR 名字 → 自动标已获取
        self._draw_scan_button(d, B, P, RAD, hover, scanning, SCAN_RECT, CLIST_HEADER_Y)
        self._draw_scan_help_button(d, B, P, RAD, hover)
        if scan_toast:
            d.text(P(344, CLIST_HEADER_Y), self._ellipsize(self.font(10.2, True), scan_toast, 180),
                   font=self.font(10.2, True), fill=PINK_TEXT, anchor="rm")
        else:
            d.text(P(344, CLIST_HEADER_Y), f"已获取 {len(self.cs.obtained)}/{self.cs.total}",
                   font=self.font(10.2), fill=INK_SOFT, anchor="rm")

        # ---- 列表
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rows = []
        y = CLIST_TOP - scroll
        for c in items:
            if y + ROW_H > CLIST_TOP and y < view_bottom:
                self._draw_creature_row(layer, c, y, hover, selected_cid, self.cs.obtained)
                rows.append((c["id"], y, y + ROW_H))
            y += ROW_H
        self.last_list_rows = rows
        img.alpha_composite(layer.crop((0, CLIST_TOP * s, W, view_bottom * s)), (0, CLIST_TOP * s))
        d = ImageDraw.Draw(img)
        if not items:
            d.text(P(206, 400), "没有符合条件的生物", font=self.font(12), fill=(176, 162, 192, 255), anchor="mm")

        # 细滚动条
        content_h = len(items) * ROW_H
        view_h = view_bottom - CLIST_TOP
        if content_h > view_h:
            track_top, track_bot = CLIST_TOP + 4, view_bottom - 4
            th = track_bot - track_top
            d.rounded_rectangle(B((384, track_top, 388, track_bot)), RAD(2), fill=(240, 232, 248, 255))
            thumb_h = max(26, int(th * view_h / content_h))
            max_scroll = max(1, content_h - view_h)
            ty = track_top + int((th - thumb_h) * max(0, min(scroll, max_scroll)) / max_scroll)
            d.rounded_rectangle(B((384, ty, 388, ty + thumb_h)), RAD(2), fill=(255, 170, 203, 255))

        if sel_c is None:
            self._draw_easter_line(d, s, P, RAD, getattr(self, "_cur_egg", ""))
            return img

        # ---- 详情面板
        _pb = B(DETAIL_RECT)
        panel = _round_surface(_pb, RAD(18),
                               (248, 242, 255), (255, 241, 247),
                               outline=(241, 226, 251, 255), ow=RAD(1.0))
        img.alpha_composite(panel, (_pb[0], _pb[1]))
        d = ImageDraw.Draw(img)
        c = sel_c
        st = CAT_STYLE.get(c.get("category", ""), CAT_STYLE["鱼类"])
        ic = self._cicon(c["id"], 60)
        if ic is not None:
            img.alpha_composite(ic, (42 * s, 511 * s))
            d = ImageDraw.Draw(img)
        d.text(P(108, 532), self._ellipsize(self.font(16, True), c["name_zh"], 206), font=self.font(16, True),
               fill=INK, anchor="lm")
        d.text(P(368, 533), c.get("category", ""), font=self.font(10.5), fill=st["fg"], anchor="rm")
        d.text(P(108, 553), self._ellipsize(self.font(10.5), c["name_en"], 258), font=self.font(10.5),
               fill=INK_SOFT, anchor="lm")

        def kv(y, segments):
            x = 46.0
            for label, val in segments:
                fl = self.font(10.5)
                fv = self.font(11.5)
                d.text(P(x, y), label, font=fl, fill=INK_SOFT, anchor="lm")
                x += fl.getlength(label) / s + 5
                val = str(val)
                val = self._ellipsize(fv, val, 368 - x - 2)
                d.text(P(x, y), val, font=fv, fill=(86, 66, 102, 255), anchor="lm")
                x += fv.getlength(val) / s + 14

        kv(590, [("地区", c["region"])])
        kv(620, [("栖息地", c["habitat"]), ("季节", c["season"]), ("时段", c["time"])])
        kv(650, [("天气", c["weather"]), ("工具", c["tool"])])
        return img

    def _draw_creature_row(self, layer, c, y, hover, selected_cid, obtained):
        s = self.S
        cid = c["id"]

        def B(b):
            return [int(round(v * s)) for v in b]

        def P(x, y):
            return (int(round(x * s)), int(round(y * s)))

        def RAD(v):
            return max(1, int(round(v * s)))

        if selected_cid == cid:
            bg = (255, 239, 246, 255)
        elif hover in (("row", cid), ("ccheck", cid)):
            bg = (250, 243, 253, 255)
        else:
            bg = None
        if bg is not None:
            tmp = Image.new("RGBA", layer.size, (0, 0, 0, 0))
            ImageDraw.Draw(tmp).rounded_rectangle(B((26, y + 2, 381, y + 52)), RAD(14), fill=bg)
            layer.alpha_composite(tmp)

        st = CAT_STYLE.get(c.get("category", ""), CAT_STYLE["鱼类"])
        d = ImageDraw.Draw(layer)
        ic = self._cicon(cid, 44)
        if ic is not None:
            layer.alpha_composite(ic, (34 * s, (y + 6) * s))
            d = ImageDraw.Draw(layer)
        else:
            d.rounded_rectangle(B((36, y + 8, 76, y + 48)), RAD(14), fill=st["bg"])
            d.text(P(56, y + 28), st["ch"], font=self.font(15, True), fill=st["fg"], anchor="mm")
        d.text(P(90, y + 21), self._ellipsize(self.font(14, True), c["name_zh"], 230), font=self.font(14, True),
               fill=INK, anchor="lm")
        d.text(P(90, y + 39), self._ellipsize(self.font(10), c["name_en"], 236), font=self.font(10),
               fill=INK_SOFT, anchor="lm")

        # 已获取 ✓
        cx, cy = 361.5, y + 27
        if cid in obtained:
            d.ellipse(B((cx - 11, cy - 11, cx + 11, cy + 11)), fill=(98, 200, 156, 255))
            d.line([P(cx - 4.8, cy + 0.3), P(cx - 1.4, cy + 3.6), P(cx + 5.0, cy - 3.6)],
                   fill=(255, 255, 255, 255), width=RAD(2.1), joint="curve")
        else:
            d.ellipse(B((cx - 11, cy - 11, cx + 11, cy + 11)),
                      fill=(255, 244, 249, 255) if hover == ("ccheck", cid) else (255, 255, 255, 255),
                      outline=(214, 196, 232, 255), width=RAD(1.7))

    def _draw_dropdown(self, img, d, s, W, H, B, P, RAD, hover, label, opts, cur):
        opts = list(opts)
        panel, rects = dropdown_layout(len(opts))
        px0, py0, px1, py1 = panel
        sh = self._dd_shadows.get(tuple(panel))
        if sh is None:
            _sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(_sh).rounded_rectangle(B((px0 + 2, py0 + 5, px1 + 2, py1 + 5)), RAD(18), fill=(90, 60, 110, 70))
            sh = _sh.filter(ImageFilter.GaussianBlur(RAD(7)))
            self._dd_shadows[tuple(panel)] = sh
        img = Image.alpha_composite(img, sh)
        _pnb = B(panel)
        surf = _round_surface(_pnb, RAD(18), (255, 253, 252), (255, 244, 250),
                              outline=(255, 219, 234, 255), ow=RAD(1.3))
        img.alpha_composite(surf, (_pnb[0], _pnb[1]))
        d = ImageDraw.Draw(img)
        d.text(P(46, py0 + 24), label, font=self.font(13.5, True), fill=INK, anchor="lm")
        cur = cur or set()
        if cur:
            h = hover == ("dd_clear",)
            d.text(P(283, py0 + 24), "清空", font=self.font(11.5, h),
                   fill=PINK_TEXT if h else (188, 164, 194, 255), anchor="mm")
        top, bot = ((255, 166, 198), (255, 124, 170)) if hover == ("dd_done",) else ((255, 149, 187), (255, 110, 158))
        _ddb = B(DD_DONE_RECT)
        btn = _round_surface(_ddb, RAD(15), top, bot)
        img.alpha_composite(btn, (_ddb[0], _ddb[1]))
        d = ImageDraw.Draw(img)
        d.text(P(345, py0 + 24), "完成", font=self.font(12, True), fill=(255, 255, 255, 255), anchor="mm")
        for i, (opt, r) in enumerate(zip(opts, rects)):
            sel = opt in cur
            hov = hover == ("dd", i)
            cy = (r[1] + r[3]) / 2
            if sel:
                d.rounded_rectangle(B(r), RAD(10), fill=(255, 238, 245, 255))
            elif hov:
                d.rounded_rectangle(B(r), RAD(10), fill=(250, 243, 253, 255))
            bx = 53.0
            if sel:
                d.ellipse(B((bx - 9, cy - 9, bx + 9, cy + 9)), fill=(255, 122, 167, 255))
                d.line([P(bx - 3.8, cy + 0.2), P(bx - 1.1, cy + 2.9), P(bx + 4.0, cy - 2.9)],
                       fill=(255, 255, 255, 255), width=RAD(1.8), joint="curve")
            else:
                d.ellipse(B((bx - 9, cy - 9, bx + 9, cy + 9)), fill=(255, 255, 255, 255),
                          outline=(214, 196, 232, 255), width=RAD(1.6))
            d.text(P(72, cy), opt, font=self.font(12, sel),
                   fill=(214, 76, 131, 255) if sel else (86, 70, 102, 255), anchor="lm")
        return img

    # ============================================================ 鲜花杂交 ===
    def _flowers_page(self, img, d, s, W, H, B, P, RAD, hover, query, items,
                      ffilters, selected_fid, scroll, dropdown):
        sel_f = self.fs.by_id.get(selected_fid) if selected_fid is not None else None
        view_bottom = CLIST_BOTTOM if sel_f is not None else CLIST_BOTTOM_FULL
        ft = self.font(13.5, True)
        d.text(P(34, CLIST_HEADER_Y), "鲜花", font=ft, fill=INK, anchor="lm")
        d.text(P(34 + ft.getlength("鲜花") / s + 8, CLIST_HEADER_Y + 1), str(len(items)),
               font=self.font(11), fill=INK_SOFT, anchor="lm")
        _nf = sum(len(v) for v in ffilters.values() if v)
        if _nf:
            d.text(P(344, CLIST_HEADER_Y), "筛选 %d 项" % _nf, font=self.font(10.2), fill=PINK_TEXT, anchor="rm")

        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        rows = []
        y = CLIST_TOP - scroll
        for x in items:
            if y + ROW_H > CLIST_TOP and y < view_bottom:
                self._draw_flower_row(layer, x, y, hover, selected_fid)
                rows.append((x["id"], y, y + ROW_H))
            y += ROW_H
        self.last_list_rows = rows
        img.alpha_composite(layer.crop((0, CLIST_TOP * s, W, view_bottom * s)), (0, CLIST_TOP * s))
        d = ImageDraw.Draw(img)
        if not items:
            d.text(P(206, 400), "没有符合条件的鲜花", font=self.font(12), fill=(176, 162, 192, 255), anchor="mm")

        content_h = len(items) * ROW_H
        view_h = view_bottom - CLIST_TOP
        if content_h > view_h:
            track_top, track_bot = CLIST_TOP + 4, view_bottom - 4
            th = track_bot - track_top
            d.rounded_rectangle(B((384, track_top, 388, track_bot)), RAD(2), fill=(240, 232, 248, 255))
            thumb_h = max(26, int(th * view_h / content_h))
            max_scroll = max(1, content_h - view_h)
            ty = track_top + int((th - thumb_h) * max(0, min(scroll, max_scroll)) / max_scroll)
            d.rounded_rectangle(B((384, ty, 388, ty + thumb_h)), RAD(2), fill=(255, 170, 203, 255))

        if sel_f is None:
            self._draw_easter_line(d, s, P, RAD, getattr(self, "_cur_egg", ""))
            return img

        _pb = B(DETAIL_RECT)
        panel = _round_surface(_pb, RAD(18),
                               (248, 242, 255), (255, 241, 247),
                               outline=(241, 226, 251, 255), ow=RAD(1.0))
        img.alpha_composite(panel, (_pb[0], _pb[1]))
        d = ImageDraw.Draw(img)
        f = sel_f
        ic = self._ficon(f["id"], 44)
        if ic is not None:
            img.alpha_composite(ic, (40 * s, 514 * s))
            d = ImageDraw.Draw(img)
        d.text(P(96, 525), self._ellipsize(self.font(15.5, True), f["name_zh"], 200), font=self.font(15.5, True),
               fill=INK, anchor="lm")
        d.text(P(372, 526), f.get("family", ""), font=self.font(10.5), fill=PINK_TEXT, anchor="rm")
        d.text(P(96, 544), self._ellipsize(self.font(9.8), f["name_en"], 272), font=self.font(9.8),
               fill=INK_SOFT, anchor="lm")
        meta = " · ".join([x for x in ("品阶 " + str(f.get("tier") or "无"), f.get("region", ""),
                                       ("基础色" if f.get("type") == "基础色" else "杂交色")) if x])
        d.text(P(96, 560), self._ellipsize(self.font(9.5), meta, 274), font=self.font(9.5),
               fill=INK_SOFT, anchor="lm")

        # 来源（这朵花本身怎么来的）
        if f.get("type") == "杂交色":
            pa = (f.get("parents_zh") or ["", ""]) + ["", ""]
            src = "%s + %s（%s）" % (pa[0], pa[1], f.get("method", "") or "杂交")
        else:
            src = "基础亲本 · 无需杂交"
        d.text(P(42, 582), "来源", font=self.font(10), fill=INK_SOFT, anchor="lm")
        d.text(P(73, 582), self._ellipsize(self.font(10.8), src, 300), font=self.font(10.8),
               fill=(86, 66, 102, 255), anchor="lm")

        # 可作为亲本繁殖出的配方
        ch = self.fs.children_of(f["id"]) if hasattr(self.fs, "children_of") else []
        hy = 602
        hf = self.font(10.5, True)
        d.text(P(42, hy), "可繁殖的配方", font=hf, fill=PINK_TEXT, anchor="lm")
        if ch:
            d.text(P(42 + hf.getlength("可繁殖的配方") / s + 7, hy + 0.5), "%d 条" % len(ch), font=self.font(9.5),
                   fill=INK_SOFT, anchor="lm")
        yy = hy + 17
        if ch:
            fl = self.font(10.5)
            for c in ch[:4]:
                if c["partner"] is None:
                    txt = "自交 → %s（%s）" % (c["child"], c["method"])
                else:
                    txt = "配 %s → %s（%s）" % (c["partner"], c["child"], c["method"])
                d.text(P(44, yy), self._ellipsize(fl, txt, 320), font=fl, fill=(86, 66, 102, 255), anchor="lm")
                yy += 15.5
        else:
            d.text(P(44, yy), "暂未收录它的繁殖配方", font=self.font(10), fill=(176, 162, 192, 255), anchor="lm")
            yy += 15
        note = f.get("note") or f.get("notes48") or ""
        if note and yy <= 656:
            d.text(P(42, yy), self._ellipsize(self.font(9.2), "备注：" + note, 324), font=self.font(9.2),
                   fill=INK_SOFT, anchor="lm")
        return img


    def _draw_flower_row(self, layer, f, y, hover, selected_fid):
        s = self.S
        fid = f["id"]

        def B(b):
            return [int(round(v * s)) for v in b]

        def P(x, y):
            return (int(round(x * s)), int(round(y * s)))

        def RAD(v):
            return max(1, int(round(v * s)))

        if selected_fid == fid:
            bg = (255, 239, 246, 255)
        elif hover == ("row", fid):
            bg = (250, 243, 253, 255)
        else:
            bg = None
        if bg is not None:
            tmp = Image.new("RGBA", layer.size, (0, 0, 0, 0))
            ImageDraw.Draw(tmp).rounded_rectangle(B((26, y + 2, 381, y + 52)), RAD(14), fill=bg)
            layer.alpha_composite(tmp)

        ic = self._ficon(fid, 44)
        if ic is not None:
            layer.alpha_composite(ic, (34 * s, (y + 6) * s))
        d = ImageDraw.Draw(layer)
        d.text(P(90, y + 21), self._ellipsize(self.font(14, True), f["name_zh"], 228), font=self.font(14, True),
               fill=INK, anchor="lm")
        if f.get("type") == "杂交色":
            sub = f"{f['parents_zh'][0]} + {f['parents_zh'][1]}"
        else:
            sub = "基础色 · 无需杂交"
        d.text(P(90, y + 39), self._ellipsize(self.font(10.5), sub, 240), font=self.font(10.5),
               fill=INK_SOFT, anchor="lm")

        # 品阶徽章（统一标准：底色 + 字母 C/D/B/A/S）
        tier = f.get("tier", "") or "无"
        tsp = tier_spec(tier)
        d.rounded_rectangle(B((347, y + 16, 371, y + 38)), RAD(10), fill=tsp["bg"],
                            outline=(196, 186, 210, 255) if tsp["bg_name"] == "白色" else tsp["bg"], width=RAD(1.0))
        d.text(P(359, y + 27), tsp["letter"], font=self.font(12.5, True), fill=tsp["fg"], anchor="mm")

    # ------------------------------------------------------------ 列表行 ---
    def _draw_row(self, layer, r, c, t, y, hover, selected_id, explored, owned_active):
        s = self.S
        rid = r["id"]

        def B(b):
            return [int(round(v * s)) for v in b]

        def P(x, y):
            return (int(round(x * s)), int(round(y * s)))

        def RAD(v):
            return max(1, int(round(v * s)))

        hov = hover in (("row", rid), ("check", rid))
        if selected_id == rid:
            bg = (255, 239, 246, 255)
        elif hov:
            bg = (250, 243, 253, 255)
        else:
            bg = None
        if bg is not None:
            tmp = Image.new("RGBA", layer.size, (0, 0, 0, 0))
            ImageDraw.Draw(tmp).rounded_rectangle(B((26, y + 2, 381, y + 52)), RAD(14), fill=bg)
            layer.alpha_composite(tmp)

        layer.alpha_composite(self._icon(rid, 40), (36 * s, (y + 8) * s))
        d = ImageDraw.Draw(layer)
        d.text(P(90, y + 21), self._ellipsize(self.font(14, True), r["name"], 190), font=self.font(14, True), fill=INK, anchor="lm")
        _doubt = bool(r.get("doubt"))
        if owned_active:
            if t and c >= t:
                sub, subcol = "材料齐 · 可做", PINK_TEXT
            else:
                sub, subcol = f"已备 {c}/{t} 种", INK_SOFT
        else:
            parts = [r.get("category_zh", "")]
            if r.get("cookware") and r["cookware"] != "—":
                parts.append(r["cookware"])
            sub = " · ".join([p for p in parts if p])
            subcol = INK_SOFT
        if _doubt:
            sub += " · 存疑"
            subcol = DOUBT_COL
        d.text(P(90, y + 39), sub, font=self.font(10.5), fill=subcol, anchor="lm")

        # 复选框
        cx, cy = 361.5, y + 27
        if rid in explored:
            d.ellipse(B((cx - 11, cy - 11, cx + 11, cy + 11)), fill=(255, 122, 167, 255))
            d.line([P(cx - 4.8, cy + 0.3), P(cx - 1.4, cy + 3.6), P(cx + 5.0, cy - 3.6)],
                   fill=(255, 255, 255, 255), width=RAD(2.1), joint="curve")
        else:
            d.ellipse(B((cx - 11, cy - 11, cx + 11, cy + 11)), fill=(255, 255, 255, 255) if hover != ("check", rid) else (255, 244, 249, 255),
                      outline=(214, 196, 232, 255), width=RAD(1.7))

    # ------------------------------------------------------------ 小锅 -----
    def _draw_pot(self, dr, dx, dy, B, P, RAD):
        dr.rounded_rectangle(B((43 + dx, 130 + dy, 111 + dx, 141 + dy)), RAD(5.5), fill=(255, 157, 187, 255))
        dr.rounded_rectangle(B((48 + dx, 138 + dy, 106 + dx, 168 + dy)), RAD(12), fill=(255, 196, 215, 255),
                             outline=(255, 160, 190, 255), width=RAD(1.3))
        dr.ellipse(B((66.6 + dx, 145.2 + dy, 77.2 + dx, 155.8 + dy)), fill=(255, 250, 253, 255))
        dr.ellipse(B((76.4 + dx, 145.2 + dy, 87.0 + dx, 155.8 + dy)), fill=(255, 250, 253, 255))
        dr.polygon([P(67.6 + dx, 151.4 + dy), P(85.8 + dx, 151.4 + dy), P(76.8 + dx, 161.8 + dy)], fill=(255, 250, 253, 255))

    # ------------------------------------------------------------ 收起态 ---
    def _collapsed(self, hover=False, dot=False):
        s = self.S
        W, H = COL_W * s, COL_H * s
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))

        def B(b):
            return [int(round(v * s)) for v in b]

        def RAD(v):
            return max(1, int(round(v * s)))

        # 图标投影
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle(B((15, 16, 59, 60)), RAD(11), fill=(110, 70, 130, 95))
        sh = sh.filter(ImageFilter.GaussianBlur(RAD(4.5)))
        img = Image.alpha_composite(img, sh)

        _cab = B((12, 11, 56, 55))
        _caic = self._app_icon(_cab[2] - _cab[0], _cab[3] - _cab[1])
        if _caic is not None:
            img.alpha_composite(_caic, (_cab[0], _cab[1]))
        if hover:
            d = ImageDraw.Draw(img)
            d.rounded_rectangle(B((10, 9, 58, 57)), RAD(13), outline=(255, 150, 190, 255), width=RAD(2.2))
        if dot:
            d = ImageDraw.Draw(img)
            cx, cy = 52, 15
            d.ellipse(B((cx - 7.5, cy - 7.5, cx + 7.5, cy + 7.5)), fill=(255, 255, 255, 255))
            d.ellipse(B((cx - 5.2, cy - 5.2, cx + 5.2, cy + 5.2)), fill=(255, 74, 132, 255))
        return img
