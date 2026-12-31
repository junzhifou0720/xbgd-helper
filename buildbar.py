# -*- coding: utf-8 -*-
"""星布谷地小助手 · 底栏道具识物浮层（识物）

纯屏幕识别：只截取屏幕底部道具栏区域 → 按卡片底色动态找卡片（不依赖固定格子坐标）→
裁出图标主体（去掉卡片底色与右下角数量数字）→ 与万象 2538 张图标匹配或查本地指纹缓存
→ 用置顶、点击穿透、不抢焦点的分层浮窗在卡片上方显示名字。不读取游戏内存、不自动操作游戏。

浮层完全是只读显示：置顶、点击穿透、不抢焦点、无任何游戏内弹窗或输入；不会影响游戏操作。
热键（在 app.py 注册）：Ctrl+Alt+I 开关识物。未收录/不确定的图标会自动记录到本地，
在小助手「设置 → 识物未收录」里命名/管理（命名后自动进入本地指纹库）。
本地缓存文件 buildbar_cache.json 属个人数据，不进 Git、不进发布包。
"""
from __future__ import annotations

import base64
import ctypes
import io
import json
import os
import threading
import time
import traceback
from ctypes import wintypes

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageGrab

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(HERE, "buildbar_cache.json")
LOG_PATH = os.path.join(HERE, "buildbar_error.log")

NORM_W, NORM_H = 2560, 1440          # 识别用的参考画布（视频/截图实测分辨率）
STRIP_TOP = 1180                      # 底栏条带顶部（参考坐标）
STRIP_H = 260                         # 底栏条带高度
CARD_TOP_NORM = 1218                  # 卡片顶部（参考坐标）
PITCH_NORM = 174.0                    # 卡片节距（参考像素）
CARD_W_CANON = 159                    # 完整卡片的规范宽度（归一化像素）
CARD_MIN_RUN = 6                      # 小于此宽度的 taupe 列段视为噪点（悬停白边抗锯齿）
CARD_CHANGE_THRESHOLD = 7.0           # 同布局单卡核对阈值（24×18 灰度平均差）
CW = 24                               # 图标匹配特征尺寸
CACHE_HIT_SCALED = 210.0              # 缓存命中阈值（0..65025 的 MSE 尺度）
CACHE_MAX = 500

HK_TOGGLE_ID = 0x6201                 # Ctrl+Alt+I：开关识物

WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
WS_POPUP = 0x80000000
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 2
DIB_RGB_COLORS = 0
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1

BG_TAUPE = np.array([91.0, 82.0, 73.0], dtype=np.float32) / 255.0

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


LRESULT = ctypes.c_longlong
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.RegisterClassW.restype = wintypes.ATOM
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                       ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
                                       ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                       ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
user32.PeekMessageW.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [ctypes.c_void_p]
user32.DispatchMessageW.restype = LRESULT
user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
user32.MsgWaitForMultipleObjects.restype = wintypes.DWORD
user32.MsgWaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.c_void_p, wintypes.BOOL,
                                              wintypes.DWORD, wintypes.DWORD]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

OVERLAY_CLASS = "XingBuGuDiBuildbarLabel"
_overlay_proc_ref = None
MSG = wintypes.MSG


def _log_error(msg=""):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%F %T ") + (msg or traceback.format_exc()) + "\n")
    except Exception:
        pass


def _overlay_proc(hwnd, msg, wparam, lparam):
    try:
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT
    except Exception:
        pass
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def _font_file(*names):
    w = os.environ.get("WINDIR", r"C:\Windows")
    for nm in names:
        p = os.path.join(w, "Fonts", nm)
        if os.path.isfile(p):
            return p
    return None


_FONT_BOLD = _font_file("msyhbd.ttc", "msyhbd.ttf", "simhei.ttf", "msyh.ttc")
_FONT_REG = _font_file("msyh.ttc", "msyh.ttf", "simhei.ttf")


def _present_layered(hwnd, img, x, y):
    """把 RGBA 图（完全透明背景）写到一个置顶点击穿透的分层窗口。"""
    w, h = img.size
    prem = img.convert("RGBa")
    bgra = prem.tobytes("raw", "BGRa")
    hdc_screen = user32.GetDC(None)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0
    bmi.biSizeImage = w * h * 4
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    old = gdi32.SelectObject(hdc_mem, hbmp)
    ctypes.memmove(bits, bgra, w * h * 4)
    pt_dst = wintypes.POINT(int(x), int(y))
    size = wintypes.SIZE(w, h)
    pt_src = wintypes.POINT(0, 0)
    blend = BLENDFUNCTION(0, 0, 255, 1)
    user32.UpdateLayeredWindow(hwnd, hdc_screen, ctypes.byref(pt_dst), ctypes.byref(size),
                               hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)
    gdi32.SelectObject(hdc_mem, old)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(None, hdc_screen)


# ============================================================ 图标识别引擎 ====
def detect_cards(strip_rgb):
    """在归一化底栏条带（2560×260）上按卡片底色找卡片区间；返回 [(x0, x1)]。"""
    arr = strip_rgb
    if arr.shape[0] != STRIP_H or arr.shape[1] != NORM_W:
        return []
    band = arr[48:184, :, :]
    R = band[..., 0].astype(np.float32)
    G = band[..., 1].astype(np.float32)
    B = band[..., 2].astype(np.float32)
    taupe = (np.abs(R - 91) < 20) & (np.abs(G - 82) < 20) & (np.abs(B - 73) < 20)
    col = taupe.mean(axis=0)
    mask = col > 0.115
    runs = []
    st = None
    for x, v in enumerate(mask):
        if v and st is None:
            st = x
        elif (not v) and st is not None:
            runs.append([st, x - 1])
            st = None
    if st is not None:
        runs.append([st, len(mask) - 1])
    # 悬停白边的抗锯齿隔离处可能冒出 1~几像素宽的 taupe 假列；
    # 若把它并进相邻卡片会把边界拉宽几像素（误判为布局变化 → 浮窗闪烁），先丢掉这种孤立小段。
    runs = [r for r in runs if r[1] - r[0] + 1 >= CARD_MIN_RUN]
    merged = []
    for r in runs:
        if merged and r[0] - merged[-1][1] - 1 <= 13:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    cards = [(r[0], r[1]) for r in merged if 95 <= r[1] - r[0] + 1 <= 200]
    # 高亮/选中卡可能改变底色：用节距补齐夹在两卡之间的缺失卡
    filled = list(cards)
    for a, b in zip(cards, cards[1:]):
        gap = b[0] - a[0]
        k = int(round(gap / PITCH_NORM))
        if k >= 2 and abs(gap - k * PITCH_NORM) < 8:
            for j in range(1, k):
                xs = int(round(a[0] + j * PITCH_NORM))
                if not any(abs(xs - c[0]) < 30 for c in filled):
                    filled.append((xs, xs + 158))
    # 悬停高亮卡整体提亮+粗白边，taupe 可能整张消失（只在两张被检出的卡之间才能靠节距补回；
    # 若悬停的是最左/最右完整卡，就要靠悬停白边的两条竖白带定位它的中心）。
    for cx in _detect_hover_centers(strip_rgb):
        if not any(abs(cx - (a + b) / 2.0) < 60 for a, b in filled):
            x0 = int(round(cx - (CARD_W_CANON - 1) / 2.0))
            if 0 <= x0 <= NORM_W - CARD_W_CANON:
                filled.append((x0, x0 + CARD_W_CANON - 1))
    filled.sort()
    return filled


def _detect_hover_centers(strip_rgb):
    """悬停白边的两条高亮竖带 ≈ 对称分布在卡片左右；返回成对白边的中点 x。"""
    band = strip_rgb[48:184].astype(np.int32)
    R, G, B = band[..., 0], band[..., 1], band[..., 2]
    white = (R > 225) & (G > 220) & (B > 195)
    col = white.mean(axis=0)
    runs = []
    st = None
    for x, v in enumerate(col > 0.35):
        if v and st is None:
            st = x
        elif (not v) and st is not None:
            if 5 <= x - st <= 30 and float(col[st:x].mean()) > 0.5:
                runs.append((st, x - 1))
            st = None
    if st is not None and 5 <= len(col) - st <= 30 and float(col[st:].mean()) > 0.5:
        runs.append((st, len(col) - 1))
    centers = []
    for i, (a0, _b0) in enumerate(runs):
        for a1, b1 in runs[i + 1:]:
            if 150 <= a1 - a0 <= 185:
                centers.append((a0 + b1 + 1) / 2.0)
    return centers


def stabilize_full_cards(cards):
    """把宽度≥150 的完整卡片对齐到固定 174px 节距（首张完整卡中心为锚点）。

    卡片的原始检测边界可能因悬停高亮/抗锯齿有 ±几像素抖动；对齐后正常帧与悬停帧
    得到完全相同的卡片矩形，识别 key 不变，就不会触发隐藏/重识别/闪烁。
    """
    full = [(int(a), int(b)) for a, b in cards if int(b) - int(a) + 1 >= 150]
    if not full:
        return []
    widths = sorted(b - a + 1 for a, b in full)
    w = max(150, min(170, widths[len(widths) // 2]))
    c0 = (full[0][0] + full[0][1]) / 2.0
    out = []
    used = set()
    for a, b in full:
        c = (a + b) / 2.0
        idx = int(round((c - c0) / PITCH_NORM))
        if idx in used:
            continue
        used.add(idx)
        cc = c0 + idx * PITCH_NORM
        x0 = int(round(cc - (w - 1) / 2.0))
        x1 = x0 + w - 1
        out.append((x0, x1))
    return out


def card_patch(strip_rgb, x0, x1):
    """用于同布局内容变化的单卡灰度缩略图（避开卡片外圈白边）。"""
    xa = max(0, int(x0) + 4)
    xb = min(NORM_W, int(x1) - 3)
    if xb - xa < 8:
        return None
    crop = strip_rgb[44:188, xa:xb]
    if crop.size == 0:
        return None
    im = Image.fromarray(crop).convert('L').resize((24, 18), Image.Resampling.BILINEAR)
    return np.asarray(im, dtype=np.float32)


def card_patch_diff(old_strip, new_strip, x0, x1):
    """两帧同一卡片区域的灰度平均差（越小越可能是同一内容/只是悬停样式）。"""
    pa = card_patch(old_strip, x0, x1)
    pb = card_patch(new_strip, x0, x1)
    if pa is None or pb is None:
        return 999.0
    return float(np.abs(pa - pb).mean())


def extract_slot(strip_rgb, x0, x1):
    """裁出一张完整卡片的图标主体并归一化到 CW×CW。返回 dict 或 None。"""
    arr = strip_rgb.astype(np.float32) / 255.0
    cx0 = max(0, x0 + 6)
    cx1 = min(arr.shape[1], x1 - 5)
    cy0, cy1 = 44, 184
    crop = arr[cy0:cy1, cx0:cx1].copy()
    h, w = crop.shape[:2]
    if h < 80 or w < 80:
        return None
    valid = np.ones((h, w), dtype=bool)
    cs = 30
    valid[:cs, :cs] = False
    valid[:cs, -cs:] = False
    valid[-cs:, :cs] = False
    valid[-cs:, -cs:] = False
    digit = np.zeros((h, w), dtype=bool)
    digit[int(h * 0.67):, int(w * 0.60):] = True
    valid &= ~digit
    flat = crop[valid].reshape(-1, 3)
    if len(flat) == 0:
        return None
    q = (flat * 255 // 8).astype(np.int32)
    vals, cnts = np.unique(q, axis=0, return_counts=True)
    mode = vals[cnts.argmax()]
    bg = flat[(q == mode).all(axis=1)].mean(axis=0)
    fg = (np.abs(crop - bg).max(axis=2) > 26 / 255.0) & valid
    rs = fg.sum(axis=1)
    csx = fg.sum(axis=0)
    ys = np.where(rs >= 3)[0]
    xs = np.where(csx >= 3)[0]
    if len(xs) == 0 or len(ys) == 0:
        return None
    bx0, bx1, by0, by1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    if (bx1 - bx0) < 12 or (by1 - by0) < 12:
        return None
    cage = crop.copy()
    cage[~valid] = bg
    icon = Image.fromarray(np.clip(cage[by0:by1, bx0:bx1] * 255, 0, 255).astype(np.uint8)).resize(
        (CW, CW), Image.Resampling.LANCZOS)
    S = np.asarray(icon).astype(np.float32) / 255.0
    val_small = np.asarray(Image.fromarray((valid[by0:by1, bx0:bx1] * 255).astype(np.uint8)).resize(
        (CW, CW), Image.Resampling.NEAREST)) > 127
    Sfg = (np.abs(S - bg).max(axis=2) > 26 / 255.0) & val_small
    return {"S": S, "val": val_small, "Sfg": Sfg, "bg": bg}


class BuildbarMatcher:
    """把万象全部图标做成紧凑特征索引（24×24 紧裁 + taupe 底合成），支持全库 top-k 匹配。"""

    def __init__(self, wx):
        self.wx = wx
        self.ready = False
        self.meta = []
        self.CCOMP = None
        self.CFG = None

    def build(self):
        comp_list = []
        a_list = []
        meta = []
        for it in self.wx.items:
            try:
                ic = Image.open(self.wx.icon_path(it)).convert("RGBA")
            except Exception:
                continue
            al = np.asarray(ic.getchannel("A"))
            ys, xs = np.where(al > 24)
            if len(xs) == 0:
                continue
            box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
            ic2 = ic.crop(box).resize((CW, CW), Image.Resampling.LANCZOS)
            arr = np.asarray(ic2).astype(np.float32) / 255.0
            rgb = arr[..., :3]
            a = arr[..., 3:4]
            comp = rgb * a + BG_TAUPE[None, None, :] * (1 - a)
            comp_list.append(comp)
            a_list.append(a[..., 0])
            meta.append((it["uid"], it.get("name", ""), it.get("kind", "")))
        self.CCOMP = np.stack(comp_list).reshape(len(comp_list), -1).astype(np.float32)
        self.CFG = np.stack(a_list) > 0.15
        self.meta = meta
        self.ready = True
        return self

    def match(self, desc, topk=3):
        flat_idx = np.where(desc["val"].reshape(-1))[0]
        col_idx = (flat_idx[:, None] * 3 + np.arange(3)[None, :]).reshape(-1)
        Ssel = desc["S"].reshape(-1)[col_idx]
        Csel = self.CCOMP[:, col_idx]
        diff = Csel - Ssel[None, :]
        mse = (diff * diff).mean(axis=1)
        S_cov = float(desc["Sfg"].sum()) / max(1, int(desc["val"].sum()))
        C_cov = self.CFG.reshape(len(self.meta), -1)[:, flat_idx].mean(axis=1)
        cov = np.abs(S_cov - C_cov)
        score = mse + cov * 300 / 65025.0
        idx = np.argsort(score)[:topk * 3]
        out = []
        seen = set()
        for k in idx:
            nm = self.meta[k][1]
            if nm in seen:
                continue
            seen.add(nm)
            out.append({"score": round(float(score[k] * 65025), 1),
                        "mse": round(float(mse[k] * 65025), 1),
                        "name": nm, "uid": self.meta[k][0], "kind": self.meta[k][2]})
            if len(out) >= topk:
                break
        return out


class BuildbarCache:
    """本地图标指纹缓存（个人数据）：已命名指纹 entries + 未收录/待确认 unknowns。"""

    def __init__(self, path=None):
        self.path = path or CACHE_PATH
        self.entries = []
        self.vecs = None
        self.unknowns = []
        self._lk = threading.RLock()
        self.load()

    def _rebuild(self):
        if self.entries:
            self.vecs = np.stack([e["sig"] for e in self.entries]).astype(np.float32)
        else:
            self.vecs = None

    @staticmethod
    def _enc_sig(sig):
        return base64.b64encode(np.asarray(sig, dtype=np.float16).tobytes()).decode("ascii")

    @staticmethod
    def _dec_sig(txt):
        raw = base64.b64decode(txt)
        sig = np.frombuffer(raw, dtype=np.float16).astype(np.float32).reshape(-1)
        if sig.size != CW * CW * 3:
            return None
        return sig

    @staticmethod
    def _enc_thumb(im):
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")

    @staticmethod
    def _dec_thumb(txt):
        try:
            return Image.open(io.BytesIO(base64.b64decode(txt))).convert("RGBA")
        except Exception:
            return Image.new("RGBA", (72, 72), (110, 100, 95, 255))

    def load(self):
        with self._lk:
            self.entries = []
            self.unknowns = []
            doc = None
            try:
                with open(self.path, encoding="utf-8") as f:
                    doc = json.load(f)
            except Exception:
                doc = None
            if isinstance(doc, dict):
                for e in doc.get("entries") or []:
                    try:
                        sig = self._dec_sig(e.get("sig", ""))
                        if sig is None:
                            continue
                        name = str(e.get("name", "")).strip()
                        if not name:
                            continue
                        self.entries.append({"name": name, "uid": str(e.get("uid", "")),
                                             "kind": str(e.get("kind", "")),
                                             "source": str(e.get("source", "auto")), "sig": sig})
                    except Exception:
                        continue
                seen = set()
                for k, u in enumerate(doc.get("unknowns") or []):
                    try:
                        sig = self._dec_sig(u.get("sig", ""))
                        if sig is None:
                            continue
                        uid = str(u.get("id") or ("u%d_%d" % (int(time.time() * 1000), k)))
                        if uid in seen:
                            uid = uid + "_%d" % k
                        seen.add(uid)
                        self.unknowns.append({
                            "id": uid, "count": max(1, int(u.get("count", 1) or 1)),
                            "level": str(u.get("level", "unknown")),
                            "top_name": str(u.get("top_name", "")),
                            "top_uid": str(u.get("top_uid", "")),
                            "sig": sig, "thumb_img": self._dec_thumb(u.get("thumb", ""))})
                    except Exception:
                        continue
            self._rebuild()
            return self

    def save(self):
        with self._lk:
            doc = {"version": 1, "entries": [], "unknowns": []}
            for e in self.entries:
                doc["entries"].append({"name": e["name"], "uid": e.get("uid", ""), "kind": e.get("kind", ""),
                                       "source": e.get("source", "auto"), "sig": self._enc_sig(e["sig"])})
            for u in self.unknowns:
                try:
                    thumb_b64 = self._enc_thumb(u["thumb_img"])
                except Exception:
                    thumb_b64 = ""
                doc["unknowns"].append({
                    "id": u["id"], "count": int(u.get("count", 1)), "level": u.get("level", "unknown"),
                    "top_name": u.get("top_name", ""), "top_uid": u.get("top_uid", ""),
                    "sig": self._enc_sig(u["sig"]), "thumb": thumb_b64})
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False)
            os.replace(tmp, self.path)

    def best(self, S):
        with self._lk:
            if self.vecs is None or not self.entries:
                return None, 1e9
            v = S.reshape(-1).astype(np.float32)
            diff = self.vecs - v[None, :]
            mse = (diff * diff).mean(axis=1) * 65025.0
            k = int(np.argmin(mse))
            return self.entries[k], float(mse[k])

    def add(self, S, name, uid="", kind="", source="auto"):
        name = (name or "").strip()
        if not name:
            return False
        with self._lk:
            v = S.reshape(-1).astype(np.float32)
            self.entries.append({"name": name, "uid": uid, "kind": kind, "source": source, "sig": v})
            if len(self.entries) > CACHE_MAX:
                for i, e in enumerate(self.entries):
                    if e.get("source") == "auto":
                        del self.entries[i]
                        break
                else:
                    del self.entries[0]
            self._rebuild()
            self.save()
            return True

    def add_unknown(self, S, level, top_name="", top_uid=""):
        """记录未收录/不确定图标（按特征去重计数）；返回记录 id。"""
        with self._lk:
            v = S.reshape(-1).astype(np.float32)
            level = "maybe" if level == "maybe" else "unknown"
            for u in self.unknowns:
                dd = u["sig"] - v
                mse = float((dd * dd).mean() * 65025.0)
                if mse <= 230.0:
                    u["count"] = int(u.get("count", 1)) + 1
                    u["level"] = level
                    u["top_name"] = top_name or ""
                    u["top_uid"] = top_uid or ""
                    self.save()
                    return u["id"]
            try:
                tim = Image.fromarray(np.clip(S * 255.0, 0, 255).astype(np.uint8)).resize(
                    (72, 72), Image.Resampling.LANCZOS).convert("RGBA")
            except Exception:
                tim = Image.new("RGBA", (72, 72), (110, 100, 95, 255))
            nid = "u%d_%d" % (int(time.time() * 1000), len(self.unknowns))
            self.unknowns.append({"id": nid, "count": 1, "level": level,
                                  "top_name": top_name or "", "top_uid": top_uid or "",
                                  "sig": v, "thumb_img": tim})
            if len(self.unknowns) > 80:
                self.unknowns.sort(key=lambda u: int(u.get("count", 1)), reverse=True)
                self.unknowns = self.unknowns[:80]
            self.save()
            return nid

    def name_unknown(self, uid, name):
        """把未收录记录改名为手动缓存条目，供后续识别直接命中。"""
        name = (name or "").strip()[:24]
        if not name:
            return False
        with self._lk:
            rec = None
            for u in self.unknowns:
                if u.get("id") == uid:
                    rec = u
                    break
            if rec is None:
                return False
            self.unknowns.remove(rec)
            self.add(rec["sig"], name, kind="manual", source="manual")
            self.save()
            return True

    def confirm_unknown(self, uid):
        """把带疑似名字的 maybe 记录直接确认为该名字（转入手动缓存）；未知/无候选名返回 False。"""
        with self._lk:
            rec = None
            for u in self.unknowns:
                if u.get("id") == uid:
                    rec = u
                    break
            if rec is None or str(rec.get("level") or "") != "maybe":
                return False
            name = str(rec.get("top_name") or "").strip()[:24]
            if not name:
                return False
            return self.name_unknown(uid, name)

    def remove_unknown(self, uid):
        with self._lk:
            n = len(self.unknowns)
            self.unknowns = [u for u in self.unknowns if u.get("id") != uid]
            if len(self.unknowns) != n:
                self.save()
                return True
            return False


def decide_label(match_res):
    """根据 top 候选决定标签展示样式：ok / maybe（≈疑似）/ unknown（未收录）。"""
    if not match_res:
        return {"level": "unknown", "text": "未收录", "name": "", "uid": "", "kind": "", "score": 0.0}
    top = match_res[0]
    score = float(top["score"])
    margin = 99.0
    if len(match_res) > 1 and top["score"] > 0:
        margin = float(match_res[1]["score"]) / max(1.0, score)
    if score <= 300 and margin >= 1.5:
        return {"level": "ok", "text": top["name"], "name": top["name"], "uid": top["uid"],
                "kind": top["kind"], "score": score}
    if score <= 1700 and margin >= 1.2:
        return {"level": "maybe", "text": "≈" + top["name"], "name": top["name"], "uid": top["uid"],
                "kind": top["kind"], "score": score}
    return {"level": "unknown", "text": "未收录", "name": "", "uid": "", "kind": "", "score": score}


# ============================================================ 浮层窗口 ====
class BuildbarOverlay:
    def __init__(self, wx, cache_path=None, start_worker=False):
        self.wx = wx
        self.cache = BuildbarCache(cache_path)
        self.matcher = None
        self._ready = threading.Event()
        self._load_err = ""
        self.enabled = False
        self.running = True
        self._worker = None
        self._load_thread = None
        self._hwnd = None
        self._label_h = 44
        self._sw = 0
        self._sh = 0
        self._visible_win = False
        self._lock = threading.RLock()
        self._prev_gray = None
        self._prev_cards = None
        self._stable_since = None
        self._recognized_key = None
        self._force_recog = False
        self._content_dirty = False
        self._hint_text = ""
        self._hint_until = 0.0
        self._showing_toast = False
        self._last_full_cards = []
        self._last_matches = {}
        self._last_strip = None
        self._last_screen = (0, 0)
        self._last_strip_top = 0
        self._last_results_time = 0.0
        self._font_cache = {}
        self._last_status = ""
        self._last_labels_sig = None
        self._last_labels_screen = (0, 0)
        if start_worker:
            self.prepare()
            self.start()

    # ---- 热键入口（主线程调用） ----
    def prepare(self):
        if self.matcher is not None or self._load_thread is not None:
            return
        def _load():
            try:
                m = BuildbarMatcher(self.wx)
                m.build()
                self.matcher = m
                self._ready.set()
            except Exception:
                self._load_err = traceback.format_exc()
                _log_error()
        self._load_thread = threading.Thread(target=_load, daemon=True)
        self._load_thread.start()

    def start(self):
        if self._worker is None:
            self._worker = threading.Thread(target=self._run, daemon=True)
            self._worker.start()

    def stop(self):
        self.running = False

    def toggle(self):
        self.enabled = not self.enabled
        if self.enabled:
            self._hint_text = "识物已开启 · Ctrl+Alt+I 关闭 · 未收录图标可在小助手「设置」中命名"
            self._hint_until = time.time() + 2.5
            if self._hwnd is None:
                # 必须由 worker 线程创建窗口
                pass
        else:
            self._hint_text = ""
            self._hint_until = 0.0
        with self._lock:
            self._prev_gray = None
            self._prev_cards = None
            self._stable_since = None
            self._recognized_key = None
            self._force_recog = False
            self._content_dirty = False
            self._last_full_cards = []
            self._last_matches = {}
            self._last_strip = None
            self._last_labels_sig = None

    # ---- 识别决策 ----
    def recognize_slot(self, strip, x0, x1):
        desc = extract_slot(strip, x0, x1)
        if desc is None:
            return {"display": "未收录", "name": "", "uid": "", "kind": "", "level": "unknown",
                    "cached": False, "score": 0.0}
        # 1) 查本地缓存
        ent, cmse = self.cache.best(desc["S"])
        if ent is not None and cmse <= CACHE_HIT_SCALED:
            return {"display": ent["name"], "name": ent["name"], "uid": ent.get("uid", ""),
                    "kind": ent.get("kind", ""), "level": "ok", "cached": True, "score": round(cmse, 1)}
        # 2) 全库匹配
        if self.matcher is None or not self.matcher.ready:
            return {"display": "…", "name": "", "uid": "", "kind": "", "level": "unknown",
                    "cached": False, "score": 0.0}
        try:
            res = self.matcher.match(desc, 3)
        except Exception:
            _log_error()
            res = []
        lab = decide_label(res)
        lab["display"] = lab.pop("text")
        lab["cached"] = False
        # 悬停高亮会把卡片底色整体提亮（taupe 90,83,75 → 约 112,103,94）；
        # 这种帧可以显示结果，但不拿它写入自动缓存（避免把提亮后的特征存成标准指纹）。
        bg = desc.get("bg")
        hover_style = bool(bg is not None and float(np.mean(bg)) > 0.365)
        lab["hover_style"] = hover_style
        if lab.get("level") in ("maybe", "unknown"):
            try:
                self.cache.add_unknown(desc["S"], lab.get("level"), lab.get("name", ""), lab.get("uid", ""))
            except Exception:
                _log_error()
        if lab["level"] == "ok" and lab.get("name") and not hover_style:
            # 自动缓存高置信结果，下次直接命中
            self.cache.add(desc["S"], lab["name"], uid=lab.get("uid", ""), kind=lab.get("kind", ""), source="auto")
        return lab

    # ---- 窗口和渲染 ----
    def _ensure_window(self):
        if self._hwnd:
            return True
        global _overlay_proc_ref
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        if _overlay_proc_ref is None:
            _overlay_proc_ref = WNDPROC(_overlay_proc)
        wc.lpfnWndProc = ctypes.cast(_overlay_proc_ref, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = OVERLAY_CLASS
        try:
            user32.RegisterClassW(ctypes.byref(wc))
        except Exception:
            pass
        ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        self._hwnd = user32.CreateWindowExW(ex, OVERLAY_CLASS, "星布谷地识物浮层", WS_POPUP,
                                            0, 0, 10, 10, None, None, hinst, None)
        if not self._hwnd:
            _log_error("CreateWindowExW buildbar failed: %s" % ctypes.get_last_error())
            return False
        return True

    def _hide(self):
        if self._hwnd and self._visible_win:
            user32.ShowWindow(self._hwnd, SW_HIDE)
        self._visible_win = False
        self._last_labels_sig = None

    def _present_image(self, img, x, y):
        if not self._ensure_window():
            return
        _present_layered(self._hwnd, img, x, y)
        if not self._visible_win:
            user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
            self._visible_win = True

    def _font(self, size, bold=True):
        key = (int(size), bool(bold))
        if key not in self._font_cache:
            path = _FONT_BOLD if bold else _FONT_REG
            try:
                self._font_cache[key] = ImageFont.truetype(path, int(size))
            except Exception:
                self._font_cache[key] = ImageFont.load_default()
        return self._font_cache[key]

    @staticmethod
    def _ellipsize_draw(draw, text, font, max_w):
        if draw.textlength(text, font=font) <= max_w:
            return text
        s = text
        while len(s) > 1 and draw.textlength(s + "…", font=font) > max_w:
            s = s[:-1]
        return s + "…"

    def _label_bar_rect(self, sw, sh):
        scale = sw / float(NORM_W)
        h = max(30, int(round(44 * scale)))
        top = int(round(CARD_TOP_NORM * sh / float(NORM_H) - h))
        return 0, top, sw, h

    def _render_labels(self, labels, sw, sh, hint=None):
        """labels: [(x0_norm, x1_norm, result_dict)]，绘制在卡片正上方的窄条里。"""
        x_off, y_top, wbar, hbar = self._label_bar_rect(sw, sh)
        img = Image.new("RGBA", (wbar, hbar), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        scale = sw / float(NORM_W)
        fs = max(12, int(round(19 * scale)))
        font = self._font(fs, True)
        if hint is not None:
            tw = draw.textlength(hint, font=font)
            cw = int(min(wbar - 20, tw + 44))
            cx = (wbar - cw) // 2
            cy = (hbar - (fs + 12)) // 2
            draw.rounded_rectangle((cx, cy, cx + cw, cy + fs + 12), radius=10,
                                   fill=(28, 24, 40, 230), outline=(255, 160, 200, 235), width=2)
            draw.text((cx + 22, cy + 4), self._ellipsize_draw(draw, hint, font, cw - 44), font=font,
                      fill=(255, 255, 255, 255))
            return img, x_off, y_top
        for (x0, x1, r) in labels:
            cx_n = (x0 + x1) / 2.0
            cw_n = (x1 - x0)
            cx = int(round(cx_n * sw / float(NORM_W)))
            cw = max(40, int(round((cw_n - 4) * sw / float(NORM_W))))
            text = r.get("display", "未收录")
            level = r.get("level", "ok")
            if level == "ok":
                outline = (255, 150, 200, 240)
                fill = (30, 24, 44, 232)
                fg = (255, 255, 255, 255)
            elif level == "maybe":
                outline = (255, 196, 110, 245)
                fill = (46, 32, 22, 235)
                fg = (255, 230, 190, 255)
            else:
                outline = (160, 150, 175, 220)
                fill = (32, 30, 40, 225)
                fg = (210, 200, 220, 255)
            tw = draw.textlength(text, font=font)
            tw_s = self._ellipsize_draw(draw, text, font, cw - 12)
            tw = draw.textlength(tw_s, font=font)
            chip_w = int(min(cw, tw + 20))
            x = max(2, min(wbar - chip_w - 2, cx - chip_w // 2))
            chip_h = fs + 12
            y = hbar - chip_h - 1
            draw.rounded_rectangle((x, y, x + chip_w, y + chip_h), radius=9, fill=fill, outline=outline, width=2)
            draw.text((x + (chip_w - tw) / 2.0, y + 4), tw_s, font=font, fill=fg)
        return img, x_off, y_top

    def _show_labels(self, labels, sw, sh, hint=None):
        sig = (hint, (sw, sh), tuple(
            (int(x0), int(x1), r.get("display"), r.get("level")) for x0, x1, r in (labels or [])))
        if sig == self._last_labels_sig and self._visible_win and self._last_labels_screen == (sw, sh):
            return
        img, x, y = self._render_labels(labels, sw, sh, hint=hint)
        self._present_image(img, x, y)
        self._last_labels_sig = sig
        self._last_labels_screen = (sw, sh)

    # ---- 后台线程 ----
    def _run(self):
        try:
            self._ensure_window()
        except Exception:
            _log_error()
        while self.running:
            try:
                if not self.enabled:
                    self._hide()
                    self._pump(0.12)
                    continue
                sw = user32.GetSystemMetrics(0)
                sh = user32.GetSystemMetrics(1)
                if not sd_ok(sw, sh):
                    self._pump(0.2)
                    continue
                if not self._ready.is_set() or self.matcher is None:
                    if self._load_err:
                        txt = '识物加载失败：' + str(self._load_err).splitlines()[-1][:40]
                        self._show_labels([], sw, sh, hint=txt)
                    else:
                        self._show_labels([], sw, sh, hint='识物：正在加载图标库…')
                    self._pump(0.15)
                    continue
                # 只截取屏幕底部条带（归一化到 2560×260 识别坐标系）
                y0 = max(0, sh - int(round(STRIP_H * sh / float(NORM_H))))
                shot = ImageGrab.grab(bbox=(0, y0, sw, sh)).convert('RGB')
                if shot.size != (NORM_W, STRIP_H):
                    shot = shot.resize((NORM_W, STRIP_H), Image.Resampling.BILINEAR)
                strip = np.asarray(shot)
                cards = detect_cards(strip)
                full = stabilize_full_cards(cards)
                gray = np.asarray(Image.fromarray(strip[48:184]).convert('L').resize((160, 32), Image.Resampling.BILINEAR)).astype(np.float32)
                now = time.time()
                toast_now = bool(now < self._hint_until and self._hint_text)
                with self._lock:
                    prev_gray = self._prev_gray
                    prev_cards = self._prev_cards
                    diff = float(np.abs(gray - prev_gray).mean()) if prev_gray is not None else 999.0
                    same_shape = self._same_cards(prev_cards, full)
                    layout_changed = (not same_shape) or (not full)
                    content_changed = same_shape and bool(full) and diff > 6.0
                    self._prev_gray = gray
                    self._prev_cards = full
                    if layout_changed:
                        self._stable_since = now
                        self._recognized_key = None
                        self._content_dirty = False
                    elif content_changed:
                        # 同一组卡片但画面有明显内容变化：不隐藏浮层，等停稳后只复核变化的卡片
                        self._stable_since = now
                        self._content_dirty = True
                    elif self._stable_since is None:
                        self._stable_since = now
                if layout_changed:
                    if not full:
                        with self._lock:
                            self._last_full_cards = []
                            self._last_matches = {}
                            self._last_strip = None
                    if toast_now:
                        self._show_labels([], sw, sh, hint=self._hint_text)
                        self._showing_toast = True
                    else:
                        self._hide()
                        self._showing_toast = False
                    self._pump(0.05)
                    continue
                stable = now - (self._stable_since or now)
                if stable < 0.28:
                    if toast_now:
                        self._show_labels([], sw, sh, hint=self._hint_text)
                        self._showing_toast = True
                    elif self._showing_toast:
                        self._hide()
                    self._pump(0.05)
                    continue
                key = tuple(full)
                with self._lock:
                    need = (self._recognized_key != key) or self._force_recog or self._content_dirty
                if not need and toast_now:
                    self._show_labels([], sw, sh, hint=self._hint_text)
                    self._showing_toast = True
                    self._pump(0.05)
                    continue
                if self._showing_toast:
                    self._showing_toast = False
                    self._recognized_key = None
                    self._hint_text = ''
                    self._hint_until = 0.0
                    need = True
                if need:
                    with self._lock:
                        force = self._force_recog
                        self._force_recog = False
                        dirty = self._content_dirty
                        self._content_dirty = False
                        prev_key = self._recognized_key
                        old_strip = self._last_strip
                        old_matches = dict(self._last_matches) if self._last_matches else {}
                    changed_slots = None
                    if dirty and not force and prev_key == key and old_strip is not None and old_matches:
                        changed_slots = [slot for slot in full
                                         if card_patch_diff(old_strip, strip, slot[0], slot[1]) > CARD_CHANGE_THRESHOLD]
                        if not all(slot in old_matches for slot in full):
                            changed_slots = None
                        if changed_slots is not None and not changed_slots:
                            # 只是全局灰度抖了一下、没有任何一张卡真的变了：不重识别、不重绘
                            with self._lock:
                                self._last_strip = strip
                                self._last_strip_top = y0
                                self._last_results_time = time.time()
                                self._recognized_key = key
                            self._hint_text = ''
                            self._hint_until = 0.0
                            self._pump(0.06)
                            continue
                    results = {}
                    if changed_slots is not None:
                        results = dict(old_matches)
                        if not all(slot in results for slot in full):
                            for slot in full:
                                results[slot] = self.recognize_slot(strip, slot[0], slot[1])
                        else:
                            for slot in changed_slots:
                                results[slot] = self.recognize_slot(strip, slot[0], slot[1])
                    else:
                        for slot in full:
                            results[slot] = self.recognize_slot(strip, slot[0], slot[1])
                    with self._lock:
                        self._last_full_cards = list(full)
                        self._last_matches = results
                        self._last_screen = (sw, sh)
                        self._last_strip = strip
                        self._last_strip_top = y0
                        self._last_results_time = time.time()
                        self._recognized_key = key
                    self._hint_text = ''
                    self._hint_until = 0.0
                    labels = [(x0, x1, results[(x0, x1)]) for (x0, x1) in full]
                    self._show_labels(labels, sw, sh)
                self._pump(0.06)
            except Exception:
                _log_error()
                self._pump(0.25)
        try:
            if self._hwnd:
                user32.DestroyWindow(self._hwnd)
                self._hwnd = None
        except Exception:
            pass

    @staticmethod
    def _same_cards(a, b):
        if a is None or b is None:
            return False
        if len(a) != len(b):
            return False
        for (a0, a1), (b0, b1) in zip(a, b):
            if abs(a0 - b0) > 2 or abs(a1 - b1) > 2:
                return False
        return True

    def _pump(self, wait_sec):
        try:
            msg = MSG()
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            pass
        time.sleep(wait_sec)


def sd_ok(sw, sh):
    return sw > 0 and sh > 0
