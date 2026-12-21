# -*- coding: utf-8 -*-
"""星布谷地小助手 · 渲染层（Pillow 自绘）"""
from __future__ import annotations

import math
import os
import threading

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from store import ALL_PICK, PICK_GROUPS
from creatures import CREATURE_FILTERS
from flowers import FLOWER_FILTERS

# ---------------------------------------------------------------- 几何 --------
WIN_W, WIN_H = 412, 712            # 展开态窗口（含 16px 阴影留白）
COL_W, COL_H = 68, 68              # 收起态：只剩一个图标
CARD = (16, 16, 396, 696)

COLLAPSE_RECT = (316, 30, 346, 58)
CLOSE_RECT = (350, 30, 378, 58)
TAB_REC = (32, 80, 87, 110)            # 6 个页签均分（每个 55 宽，间隔 3）
TAB_CRE = (90, 80, 145, 110)
TAB_FLW = (148, 80, 203, 110)
TAB_NBR = (206, 80, 261, 110)          # 第 4 个页签：友邻
TAB_MYS = (264, 80, 319, 110)          # 第 5 个页签：米游社（星球名片 / 手动签到）
TAB_SET = (322, 80, 377, 110)          # 第 6 个页签：设置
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

CLIST_HEADER_Y = 136
CLIST_TOP, CLIST_BOTTOM = 154, 500
SCAN_RECT = (100, 123, 156, 149)        # 图鉴页「扫描」按钮（新表头行）
RSCAN_RECT = (100, 123, 156, 149)       # 菜谱页「扫描」按钮（新表头行）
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
    "增加部分页面红点提示，检查更新等",
    "增加米游社登录界面，登录后可查看绑定角色信息及星布谷地签到",
    "优化界面显示内容，筛选机制搜索机制等",
    "优化界面特效",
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

TIER_STYLE = {
    "C": ((232, 229, 240, 255), (120, 110, 140, 255)),
    "B": ((222, 236, 255, 255), (62, 110, 190, 255)),
    "A": ((235, 225, 255, 255), (120, 80, 200, 255)),
    "S": ((255, 240, 190, 255), (170, 110, 10, 255)),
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

    def __init__(self, store, cs=None, fs=None, ns=None):
        self.store = store
        self.cs = cs
        self.fs = fs
        self.ns = ns
        self._fonts = {}
        self._icons = {}
        self.last_list_rows = []   # [(rid, top, bottom)]
        self.last_card_rows = []   # [(nid, x0, y0, x1, y1)] 友邻卡片
        self.settings_toggle_rects = {}   # 设置页折叠块标题的可点区域
        self.sp_chip_rects = {}    # 搜索面板里筛选 chip 的可点区域 {(kind,key,val): (x0,y0,x1,y1)}
        self.mys_hit_rects = {}    # 米游社页按钮的可点区域 {name: (x0,y0,x1,y1)}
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
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "app_icon_store.png")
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

    @staticmethod
    def _down(img):
        w, h = img.size
        return img.convert("RGBa").resize((w // Renderer.S, h // Renderer.S),
                                          Image.Resampling.LANCZOS).convert("RGBA")

    def _draw_hotkey_hint(self, d, s, B, P, corner_txt="Ctrl + Alt + H", toggle_txt="Ctrl + Alt + S"):
        """右下角：快捷键提示（Ctrl+Alt+S 展开/收起 · Ctrl+Alt+H 切换位置）。"""
        f = self.font(10)
        fb = self.font(10, True)
        rad = max(1, int(round(4.5 * s)))
        ow = max(1, int(round(1.0 * s)))
        y = 686.5
        x = 380.0
        for txt, phrase in ((corner_txt, "切换位置"), (toggle_txt, "展开/收起")):
            kw = fb.getlength(txt) / s
            pw = f.getlength(phrase) / s
            x -= pw
            d.text(P(x, y), phrase, font=f, fill=(150, 136, 168, 255), anchor="lm")
            x -= 6
            x -= kw + 12
            d.rounded_rectangle(B((x, y - 7.5, x + kw + 12, y + 7.5)), rad,
                                fill=(252, 247, 255, 255), outline=(230, 220, 245, 255), width=ow)
            d.text(P(x + (kw + 12) / 2, y - 0.3), txt, font=fb, fill=(108, 92, 128, 255), anchor="mm")
            x -= 10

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
            else:
                sig.append(it["id"])
        return tuple(sig)

    def _render_full(self, page, view, hover, query, editing, items, explored, owned_map, selected_id, scroll,
                     cfilters, selected_cid, dropdown, ffilters, selected_fid, scanning=False, scan_toast=None,
                     update_state=None, selected_nid=None, mys=None):
        return self._down(self._expanded(page, view, hover, query, editing, items, explored, owned_map, selected_id,
                                         scroll, cfilters, selected_cid, dropdown, ffilters, selected_fid,
                                         scanning, scan_toast, update_state or {}, selected_nid, mys))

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
               selected_nid=None, mys=None):
        items = items or []
        owned_map = dict(owned or {})
        cf = creature_filters or {}
        ff = flower_filters or {}
        key = (page, view, query, editing, self._items_sig(items), tuple(sorted(explored)),
               tuple(sorted(owned_map.items())), selected_id, scroll,
               tuple(sorted((k, tuple(sorted(v))) for k, v in cf.items())), selected_cid, dropdown,
               tuple(sorted((k, tuple(sorted(v))) for k, v in ff.items())), selected_fid,
               bool(scanning), scan_toast,
               tuple(sorted((k, str(v)) for k, v in (update_state or {}).items())), selected_nid,
               self._mys_sig(mys))
        if page == "creatures" and self.cs is not None:
            key += (tuple(sorted(self.cs.obtained)),)
        if self._base_frame is None or key != self._base_key:
            self._prefetch_gen += 1
            self._frame_cache.clear()
            self._base_key = key
            self._base_frame = self._render_full(page, view, None, query, editing, items, explored, owned_map,
                                                 selected_id, scroll, cf, selected_cid, dropdown, ff, selected_fid,
                                                 scanning, scan_toast, update_state, selected_nid, mys)
            self._last_args = (page, view, query, editing, items, explored, owned_map, selected_id, scroll,
                               cf, selected_cid, dropdown, ff, selected_fid, scanning, scan_toast, update_state,
                               selected_nid, mys)
            self._start_prefetch()
        if hover is None:
            return self._base_frame
        fk = (key, hover)
        fr = self._frame_cache.get(fk)
        if fr is None:
            fr = self._render_full(page, view, hover, query, editing, items, explored, owned_map,
                                   selected_id, scroll, cf, selected_cid, dropdown, ff, selected_fid,
                                   scanning, scan_toast, update_state, selected_nid, mys)
            self._frame_cache[fk] = fr
        return fr

    def _start_prefetch(self):
        """后台预渲染可见行的 hover 帧，之后鼠标滑过就是零等待。"""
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
                  update_state=None, selected_nid=None, mys=None):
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
                               _us.get("hk_toggle") or "Ctrl + Alt + S")

        # ---- 标题栏
        _ab = B((32, 28, 74, 70))
        _aic = self._app_icon(_ab[2] - _ab[0], _ab[3] - _ab[1])
        if _aic is not None:
            img.alpha_composite(_aic, (_ab[0], _ab[1]))
            d = ImageDraw.Draw(img)
        d.text(P(84, 49), "星布谷地小助手", font=self.font(17, True), fill=INK, anchor="lm")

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

        # ---- 页签：菜谱 / 图鉴 / 鲜花 / 友邻 / 米游社 / 设置
        for _key, _rect, _label in (("recipes", TAB_REC, "菜谱"), ("creatures", TAB_CRE, "图鉴"), ("flowers", TAB_FLW, "鲜花"), ("neighbors", TAB_NBR, "友邻"), ("miyoushe", TAB_MYS, "米游社"), ("settings", TAB_SET, "设置")):
            _cx = (_rect[0] + _rect[2]) / 2
            _cy = (_rect[1] + _rect[3]) / 2
            if page == _key:
                _tb = B(_rect)
                lay = _round_surface(_tb, RAD(15), (255, 149, 187), (255, 110, 158))
                img.alpha_composite(lay, (_tb[0], _tb[1]))
                d = ImageDraw.Draw(img)
                d.text(P(_cx, _cy), _label, font=self.font(12.5, True), fill=(255, 255, 255, 255), anchor="mm")
            else:
                _hov = hover == ("tab", _key)
                d.rounded_rectangle(B(_rect), RAD(15), fill=(243, 234, 250, 255) if _hov else (248, 243, 253, 255),
                                    outline=(233, 221, 247, 255), width=RAD(1.0))
                d.text(P(_cx, _cy), _label, font=self.font(12.5), fill=(126, 110, 146, 255), anchor="mm")

        # 「设置」页签上的更新小红点（有可用更新时）
        if update_state and update_state.get("status") in ("available", "ready") and page != "settings":
            _bx, _by = TAB_SET[2] - 12, TAB_SET[1] + 8
            d.ellipse(B((_bx - 6, _by - 6, _bx + 6, _by + 6)), fill=(255, 255, 255, 255))
            d.ellipse(B((_bx - 4.5, _by - 4.5, _bx + 4.5, _by + 4.5)), fill=(255, 74, 132, 255))
        # 「米游社」页签上的今日未签到小红点
        if mys and mys.get("dot") and page != "miyoushe":
            _bx, _by = TAB_MYS[2] - 8, TAB_MYS[1] + 6
            d.ellipse(B((_bx - 6, _by - 6, _bx + 6, _by + 6)), fill=(255, 255, 255, 255))
            d.ellipse(B((_bx - 4.5, _by - 4.5, _bx + 4.5, _by + 4.5)), fill=(255, 74, 132, 255))
        if page == "settings":
            return self._settings_page(img, d, s, W, H, B, P, RAD, hover, update_state or {})
        if page == "miyoushe":
            return self._mys_page(img, d, s, W, H, B, P, RAD, hover, mys or {})
        if page == "neighbors" and selected_nid is not None:
            return self._neighbor_detail(img, d, s, W, H, B, P, RAD, hover, selected_nid)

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
        if scan_toast:
            d.text(P(344, LIST_HEADER_Y), self._ellipsize(self.font(10.2, True), scan_toast, 180),
                   font=self.font(10.2, True), fill=PINK_TEXT, anchor="rm")
        else:
            if owned_map:
                rt = "可做 · 未探索优先"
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
            msg = "没有可做的未探索菜谱" if owned_map else ("没有找到相关菜品" if query else "暂无菜谱")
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
        # 图标
        img.alpha_composite(self._icon(r["id"], 40), (46 * s, 518 * s))
        d = ImageDraw.Draw(img)
        d.text(P(96, 532), self._ellipsize(self.font(16, True), r["name"], 268), font=self.font(16, True), fill=INK, anchor="lm")
        meta = [r.get("category_zh", "")]
        if r.get("cookware") and r["cookware"] != "—":
            meta.append(r["cookware"])
        if r.get("level"):
            meta.append(f"Lv.{r['level']}")
        if r.get("doubt"):
            meta.append("图鉴存疑")
        d.text(P(96, 552), " · ".join([m for m in meta if m]), font=self.font(10.5), fill=INK_SOFT, anchor="lm")

        # 配方
        recipe_text = r.get("recipe") or "—"
        fl = self.font(12.5, True)
        lines = self._wrap_tokens(fl, recipe_text, 318, max_lines=2)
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
            d.text(P(46, 616), " · ".join(bottom), font=self.font(10.5), fill=PINK_TEXT, anchor="la")

        # 获取方式
        acq = r.get("acquire") or r.get("note") or ""
        _doubt = bool(r.get("doubt"))
        if _doubt:
            acq = "图鉴未见（存疑）：" + acq
        if acq:
            fa = self.font(10.5)
            d.text(P(46, 633), self._ellipsize(fa, acq, 318), font=fa, fill=DOUBT_COL if _doubt else INK_SOFT, anchor="la")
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

    def _chip_flow(self, img, d, s, B, P, RAD, x0, y, x1, texts, bg, fg, f=None, h=22, gap=5):
        """把标签 chips 从左往右排，放不下换行；返回最后一行底部 y。"""
        f = f or self.font(10.5)
        cx = x0
        last = y
        for txt in texts:
            w = f.getlength(txt) / s + 16
            if cx + w > x1 and cx > x0:
                cx = x0
                y += h + gap
            d.rounded_rectangle(B((cx, y, cx + w, y + h)), RAD(h / 2), fill=bg)
            d.text(P(cx + w / 2, y + h / 2 - 0.5), txt, font=f, fill=fg, anchor="mm")
            cx += w + 6
            last = y + h
        return last

    def _neighbor_detail(self, img, d, s, W, H, B, P, RAD, hover, nid):
        n = self.ns.by_id.get(nid) if self.ns is not None else None
        if n is None:
            return img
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
            ic = self._n_item(it.get("icon"), 22)
            if ic is not None:
                img.alpha_composite(ic, (int(round(ix * s)), int(round(iy * s))))
                d = ImageDraw.Draw(img)
            d.text(P(ix + 27, iy + 11), self._ellipsize(f_item, it["zh"], 140), font=f_item, fill=(86, 66, 102, 255), anchor="lm")
        if fav:
            yy += ((len(fav) + 1) // 2) * 26
        else:
            d.text(P(42, yy + 8), "—", font=f_item, fill=INK_SOFT, anchor="lm")
            yy += 20
        yy += 12

        d.text(P(42, yy), "喜欢标签", font=f_sec, fill=PINK_TEXT, anchor="lm")
        yy += 20
        yy = self._chip_flow(img, d, s, B, P, RAD, 42, yy, 374,
                             [t["zh"] for t in n.get("likes", [])], (255, 233, 244, 255), (200, 80, 135, 255))
        yy += 12
        d.text(P(42, yy), "反感标签", font=f_sec, fill=(126, 114, 150, 255), anchor="lm")
        yy += 20
        yy = self._chip_flow(img, d, s, B, P, RAD, 42, yy, 374,
                             [t["zh"] for t in n.get("dislikes", [])], (236, 232, 244, 255), (116, 100, 138, 255))
        yy += 12
        d.text(P(42, yy), "讨厌物品（会被退回）", font=f_sec, fill=(126, 114, 150, 255), anchor="lm")
        yy += 20
        hates = n.get("hates", [])
        if hates:
            for i, it in enumerate(hates):
                ix = 42 + (i % 2) * 168
                iy = yy + (i // 2) * 26
                ic = self._n_item(it.get("icon"), 22)
                if ic is not None:
                    img.alpha_composite(ic, (int(round(ix * s)), int(round(iy * s))))
                    d = ImageDraw.Draw(img)
                d.text(P(ix + 27, iy + 11), self._ellipsize(f_item, it["zh"], 140), font=f_item, fill=(86, 66, 102, 255), anchor="lm")
        else:
            d.text(P(42, yy + 8), "无", font=f_item, fill=(176, 162, 192, 255), anchor="lm")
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

    def _settings_page(self, img, d, s, W, H, B, P, RAD, hover, st):
        d.text(P(34, 133), "设置", font=self.font(16, True), fill=INK, anchor="lm")
        self.settings_toggle_rects = {}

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

        # ---------- 可折叠：作者说明 / 版本更新内容 ----------
        opened = str(st.get("set_open", "") or "")
        acc_y = 382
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
                _disabled = (gname == "颜色")
                d.text(P(44, y + 8), gname, font=fcb, fill=(178, 160, 194, 255) if _disabled else PINK_TEXT, anchor="lm")
                lw = fcb.getlength(gname) / s
                if _disabled:
                    d.text(P(44 + lw + 8, y + 8.6), "目前存疑中 · 暂不好用", font=self.font(9.3),
                           fill=(190, 118, 104, 255), anchor="lm")
                else:
                    _cntg = sum(1 for n in names if owned_map.get(n))
                    if _cntg:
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
                    if _disabled:
                        d.rounded_rectangle(B((x, y, x + w, y + row_h)), RAD(12),
                                            fill=(247, 244, 251, 255), outline=(233, 227, 241, 255), width=RAD(1.0))
                        d.text(P(x + w / 2, y + row_h / 2 - 0.5), name, font=fc, fill=(184, 172, 200, 255), anchor="mm")
                        x += w + 5
                        continue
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
            d.text(P(44, 577), "已探索的菜谱也会显示；可做菜谱里未探索的排在前面", font=self.font(9.5),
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
        meta = " · ".join([x for x in (f.get("tier_label") or f.get("tier", ""), f.get("region", ""),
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

        # 档位徽章
        tier = f.get("tier", "")
        tb, tf = TIER_STYLE.get(tier, TIER_STYLE["C"])
        d.rounded_rectangle(B((347, y + 16, 371, y + 38)), RAD(10), fill=tb)
        d.text(P(359, y + 27), tier, font=self.font(12.5, True), fill=tf, anchor="mm")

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
                sub, subcol = "配料齐 · 可做", PINK_TEXT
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
