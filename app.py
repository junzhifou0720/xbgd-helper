# -*- coding: utf-8 -*-
"""星布谷地小助手 · 主程序（窗口 / 交互）

纯 ctypes Win32 分层窗口 + Pillow 自绘，无第三方 GUI 依赖。
窗口：WS_EX_TOPMOST | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from ctypes import wintypes

import numpy as np
from PIL import Image, ImageDraw, ImageGrab

import ui
from store import RecipeStore, ALL_PICK
from creatures import CreatureStore, CREATURE_FILTERS
from flowers import FlowerStore, FLOWER_FILTERS
from neighbors import NeighborStore
from ui import Renderer
import updater

APP_NAME = "星布谷地小助手"
APP_CLASS = "XingBuGuDiHelperWindow"
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- Win32 ------
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_longlong
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.ShowWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UpdateWindow.argtypes = [wintypes.HWND]
user32.SetWindowPos.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.restype = ctypes.c_int
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.LoadCursorW.restype = wintypes.HANDLE
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.TrackMouseEvent.restype = wintypes.BOOL
user32.TrackMouseEvent.argtypes = [ctypes.c_void_p]
user32.PeekMessageW.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.TranslateMessage.argtypes = [ctypes.c_void_p]
user32.DispatchMessageW.restype = LRESULT
user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.RegisterClassW.restype = wintypes.ATOM
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetCapture.restype = wintypes.HWND
user32.SetCapture.argtypes = [wintypes.HWND]
user32.ReleaseCapture.restype = wintypes.BOOL
user32.ReleaseCapture.argtypes = []
user32.GetWindowLongPtrW.restype = ctypes.c_longlong
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
user32.CallWindowProcW.restype = LRESULT
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.SetWindowTextW.restype = ctypes.c_int
user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
user32.SetFocus.restype = wintypes.HWND
user32.SetFocus.argtypes = [wintypes.HWND]
user32.GetFocus.restype = wintypes.HWND
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.MoveWindow.restype = wintypes.BOOL
user32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL]
user32.UpdateLayeredWindow.restype = wintypes.BOOL

gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
gdi32.CreateSolidBrush.argtypes = [wintypes.DWORD]
gdi32.CreateFontW.restype = wintypes.HANDLE
gdi32.CreateFontW.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                              wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR]
gdi32.SetTextColor.restype = wintypes.DWORD
gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.DWORD]
gdi32.SetBkColor.restype = wintypes.DWORD
gdi32.SetBkColor.argtypes = [wintypes.HDC, wintypes.DWORD]

kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

WM_DESTROY = 0x0002
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEWHEEL = 0x020A
WM_RBUTTONDOWN = 0x0204
WM_CAPTURECHANGED = 0x0215
WM_MOUSELEAVE = 0x02A3
WM_HOTKEY = 0x0312
WM_APP = 0x8000
WM_SCAN_CAPTURED = WM_APP + 1     # 扫描线程：截图完成 → 主线程把窗口显示回来
WM_SCAN_DONE = WM_APP + 2         # 扫描线程：OCR/匹配完成 → 主线程落盘
WM_UPDATE = WM_APP + 3            # 更新线程：状态变了 → 主线程重绘

# 全局热键：Ctrl+Alt+H → 在右上角 / 左上角之间切换；Ctrl+Alt+S → 展开 / 收起成小图标
HOTKEY_ID = 1
HOTKEY_ID2 = 2
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
HOTKEY_VK = ord("H")
HOTKEY_VK2 = ord("S")
HOTKEY_MODS = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
HOTKEY_IDS = {"corner": HOTKEY_ID, "toggle": HOTKEY_ID2}
DEFAULT_HOTKEYS = {"corner": {"mods": MOD_CONTROL | MOD_ALT, "vk": ord("H")},
                   "toggle": {"mods": MOD_CONTROL | MOD_ALT, "vk": ord("S")}}
SETTINGS_PATH = os.path.join(HERE, "settings.json")
WM_HK_RESULT = WM_APP + 4
WH_KEYBOARD_LL = 13
_VK_NAMES = {0x20: "Space", 0x09: "Tab", 0x0D: "Enter", 0x08: "Backspace", 0x24: "Home", 0x23: "End",
             0x21: "PgUp", 0x22: "PgDn", 0x2D: "Ins", 0x2E: "Del"}
_HK_MOD_VKS = {0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl", 0x12: "alt", 0xA4: "alt", 0xA5: "alt",
               0x10: "shift", 0xA0: "shift", 0xA1: "shift", 0x5B: "win", 0x5C: "win"}

SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

TME_LEAVE = 0x00000002
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
ES_AUTOHSCROLL = 0x0080
ULW_ALPHA = 2
DIB_RGB_COLORS = 0

EN_CHANGE = 0x0300
WM_COMMAND = 0x0111
WM_CTLCOLOREDIT = 0x0133
WM_KEYDOWN = 0x0100
WM_CHAR = 0x0102
WM_SETFONT = 0x0030
EM_SETLIMITTEXT = 0x00C5
EM_SETSEL = 0x00B1
EM_SETMARGINS = 0x00D3
EM_SETCUEBANNER = 0x1501
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
GWL_WNDPROC = -4


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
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


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("hwndTrack", wintypes.HWND), ("dwHoverTime", wintypes.DWORD)]


user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                       ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
                                       ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                       ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]


def _log_error():
    try:
        with open(os.path.join(HERE, "app_error.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%F %T ") + traceback.format_exc() + "\n")
    except Exception:
        pass


# ================================================================ 搜索框 ====
class SearchBox:
    """原生 EDIT 弹层：单独的小窗口，支持中文输入法；点搜索框时出现在同一位置。"""

    CLASS = "XingBuGuDiSearchEdit"

    def __init__(self, app):
        self.app = app
        self.hwnd = None
        self.edit = None
        self.open = False
        self.prev_fg = None
        self._hinst = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._popup_proc)
        self._edit_proc = WNDPROC(self._edit_subproc)
        self._old_edit_proc = None
        self._font = None
        self._brush = None
        self._ignore = False

    def _register(self):
        self._brush = gdi32.CreateSolidBrush(0x00FAF0F6)  # BGR(246,240,250)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = self._hinst
        wc.hbrBackground = self._brush
        wc.lpszClassName = self.CLASS
        user32.RegisterClassW(ctypes.byref(wc))

    def _create(self):
        if self.hwnd:
            return
        self._register()
        self.hwnd = user32.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW, self.CLASS, "",
                                           WS_POPUP, 0, 0, 310, 30, None, None, self._hinst, None)
        self.edit = user32.CreateWindowExW(0, "EDIT", "", WS_CHILD | WS_VISIBLE | ES_AUTOHSCROLL,
                                           0, 0, 310, 30, self.hwnd, ctypes.c_void_p(101), self._hinst, None)
        # 与自绘搜索文字对齐：自绘是 msyh 12.5 号（2 倍画布缩小），原生 EDIT 用 -13px 微软雅黑
        self._font = gdi32.CreateFontW(-13, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Microsoft YaHei")
        user32.SendMessageW(self.edit, WM_SETFONT, self._font, 1)
        user32.SendMessageW(self.edit, EM_SETLIMITTEXT, 50, 0)
        cue_buf = ctypes.create_unicode_buffer("搜索菜品…")
        user32.SendMessageW(self.edit, EM_SETCUEBANNER, 1, ctypes.cast(cue_buf, ctypes.c_void_p).value)
        user32.SendMessageW(self.edit, EM_SETMARGINS, 3, 0)
        self._old_edit_proc = user32.SetWindowLongPtrW(
            self.edit, GWL_WNDPROC, ctypes.cast(self._edit_proc, ctypes.c_void_p).value)

    def _popup_proc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_COMMAND:
                cid = wparam & 0xFFFF
                code = (wparam >> 16) & 0xFFFF
                if cid == 101 and code == EN_CHANGE and not self._ignore:
                    self.app.on_search_text(self.text())
                return 0
            if msg == WM_CTLCOLOREDIT:
                hdc = wparam
                gdi32.SetTextColor(hdc, 0x00573A4B)   # COLORREF of INK (RGB 75,58,87)
                gdi32.SetBkColor(hdc, 0x00FAF0F6)
                return self._brush or 0
        except Exception:
            _log_error()
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _edit_subproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_KEYDOWN and wparam in (VK_ESCAPE, VK_RETURN):
                self.close()
                return 0
            if msg == WM_CHAR and wparam in (VK_ESCAPE, VK_RETURN):
                return 0
        except Exception:
            _log_error()
        return user32.CallWindowProcW(self._old_edit_proc, hwnd, msg, wparam, lparam)

    def text(self):
        n = user32.GetWindowTextLengthW(self.edit)
        buf = ctypes.create_unicode_buffer(n + 2)
        user32.GetWindowTextW(self.edit, buf, n + 2)
        return buf.value

    def set_cue(self, text):
        if not self.edit:
            return
        buf = ctypes.create_unicode_buffer(text)
        user32.SendMessageW(self.edit, EM_SETCUEBANNER, 1, ctypes.cast(buf, ctypes.c_void_p).value)

    def open_with(self, initial, screen_rect):
        self._create()
        x, y, w, h = screen_rect
        user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        user32.MoveWindow(self.edit, 0, 0, w, h, True)
        self._ignore = True
        user32.SetWindowTextW(self.edit, initial or "")
        n = len(initial or "")
        user32.SendMessageW(self.edit, EM_SETSEL, n, n)
        self._ignore = False
        if not self.open:
            self.prev_fg = user32.GetForegroundWindow()
        self.open = True
        user32.ShowWindow(self.hwnd, 4)
        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None)
        cur = kernel32.GetCurrentThreadId()
        user32.AttachThreadInput(cur, fg_tid, True)
        user32.BringWindowToTop(self.hwnd)
        user32.SetForegroundWindow(self.hwnd)
        user32.SetFocus(self.edit)
        user32.AttachThreadInput(cur, fg_tid, False)
        self.app._refresh()

    def close(self):
        if not self.open:
            return
        self.open = False
        if self.hwnd:
            user32.ShowWindow(self.hwnd, 0)
        prev = self.prev_fg
        self.prev_fg = None
        self.app._refresh()
        if prev and user32.IsWindow(prev):
            user32.SetForegroundWindow(prev)


# ================================================================ 主窗口 ====
class OverlayApp:
    def __init__(self):
        self.store = RecipeStore()
        self.cs = CreatureStore()
        self.fs = FlowerStore()
        self.ns = NeighborStore()
        self.r = Renderer(self.store, self.cs, self.fs, self.ns)
        self.view = "main"          # main | picker
        self.page = "recipes"       # recipes | creatures | flowers
        self.state = "expanded"     # expanded | collapsed
        self.hover = None
        self.press = None
        self.drag = None
        self.query = ""
        self.selected_id = None
        self.selected_cid = None
        self.cfilters = self.cs.blank_filters()
        self.selected_fid = None
        self.ffilters = self.fs.blank_filters()
        self.selected_nid = None
        self.dropdown = None        # 当前打开的下拉筛选 key
        self.corner = "tr"          # 窗口位置：tr 右上角 / tl 左上角（热键切换）
        self.scroll = 0
        self.items = []
        self.hwnd = None
        self.running = True
        self.scanning = False
        self.scan_toast = None
        self.scan_toast_until = 0.0
        self._scan_result = None
        self.upd_status = "idle"
        self.upd_info = None
        self.upd_error = ""
        self.upd_progress = 0.0
        _pi = updater.pending_info()
        if _pi:
            self.upd_status = "ready"
            self.upd_info = {"version": _pi.get("version", ""), "notes": ""}
        self.hotkeys = self._load_hotkeys()
        self.hk_capture = None
        self.hk_status = ""
        self.set_open = None
        self._hk_pending = None
        self._hk_hook = None
        self._hk_proc = None
        self._hk_mods_down = set()
        self.search = SearchBox(self)
        self._last_top = 0.0
        self._proc = WNDPROC(self._wndproc)
        self._reload_items()

    # ---- 数据刷新
    def _reload_items(self, reset_scroll=True):
        if self.page == "creatures":
            self.items = self.cs.query(self.query, self.cfilters, self.cs.obtained)
        elif self.page == "flowers":
            self.items = self.fs.query(self.query, self.ffilters)
        elif self.page == "settings":
            self.items = []
        elif self.page == "neighbors":
            self.items = self.ns.query(self.query)
        else:
            self.items = self.store.query_recipes(self.query, self.store.owned, self.store.explored)
        if reset_scroll:
            self.scroll = 0
        self.scroll = max(0, min(self.scroll, self._max_scroll()))
        # 选中的条目如果不在当前结果里，收起详情面板
        if self.page == "creatures":
            if self.selected_cid is not None and not any(c["id"] == self.selected_cid for c in self.items):
                self.selected_cid = None
        elif self.page == "flowers":
            if self.selected_fid is not None and not any(x["id"] == self.selected_fid for x in self.items):
                self.selected_fid = None
        elif self.page == "neighbors":
            pass
        else:
            if self.selected_id is not None and not any(r["id"] == self.selected_id for r, _c, _t in self.items):
                self.selected_id = None

    def _max_scroll(self):
        if self.page in ("settings", "neighbors"):
            return 0
        view_h = (ui.CLIST_BOTTOM - ui.CLIST_TOP) if self.page in ("creatures", "flowers") else (ui.LIST_BOTTOM - ui.LIST_TOP)
        return max(0, len(self.items) * ui.ROW_H - view_h)

    # ---- 绘制
    def _refresh(self):
        if self.state == "collapsed":
            img = self.r.render_collapsed(self.hover == ("expand",))
        else:
            img = self.r.render(page=self.page, view=self.view, hover=self.hover, query=self.query,
                                editing=self.search.open, items=self.items,
                                explored=self.store.explored, owned=self.store.owned,
                                selected_id=self.selected_id, scroll=self.scroll,
                                creature_filters=self.cfilters, selected_cid=self.selected_cid,
                                dropdown=self.dropdown,
                                flower_filters=self.ffilters, selected_fid=self.selected_fid,
                                scanning=self.scanning, scan_toast=self.scan_toast,
                                update_state=self._update_state(), selected_nid=self.selected_nid)
        self._update_layered(img)

    def _update_layered(self, img):
        w, h = img.size
        prem = img.convert("RGBa")          # PIL 内置预乘，比 numpy 逐通道算快很多
        arr = np.asarray(prem)
        bgra = np.ascontiguousarray(arr[..., [2, 1, 0, 3]])

        x, y, _, _ = self._frame_rect()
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
        ctypes.memmove(bits, bgra.tobytes(), w * h * 4)
        pt_dst = wintypes.POINT(x, y)
        size = wintypes.SIZE(w, h)
        pt_src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        user32.UpdateLayeredWindow(self.hwnd, hdc_screen, ctypes.byref(pt_dst), ctypes.byref(size),
                                   hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)

    # ---- 几何
    def _size(self):
        return (ui.COL_W, ui.COL_H) if self.state == "collapsed" else (ui.WIN_W, ui.WIN_H)

    def _frame_rect(self):
        sw = user32.GetSystemMetrics(0)
        w, h = self._size()
        x = 8 if self.corner == "tl" else sw - w - 8
        return (x, 8, w, h)

    @staticmethod
    def _in(x, y, rect):
        return rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]

    def _hit(self, x, y):
        if self.state == "collapsed":
            return ("expand",) if (0 <= x <= ui.COL_W and 0 <= y <= ui.COL_H) else None
        if self.dropdown:
            if self.page == "flowers":
                opts_all, fsel = self.fs.options, self.ffilters
            else:
                opts_all, fsel = self.cs.options, self.cfilters
            n = len(opts_all.get(self.dropdown, []))
            _panel, rects = ui.dropdown_layout(n)
            for i, r in enumerate(rects):
                if self._in(x, y, r):
                    return ("dd", i)
            if self._in(x, y, ui.DD_DONE_RECT):
                return ("dd_done",)
            if fsel.get(self.dropdown) and self._in(x, y, ui.DD_CLEAR_RECT):
                return ("dd_clear",)
            return ("dd_close",)
        if self._in(x, y, ui.COLLAPSE_RECT):
            return ("collapse",)
        if self._in(x, y, ui.CLOSE_RECT):
            return ("close",)
        if self._in(x, y, ui.TAB_REC):
            return ("tab", "recipes")
        if self._in(x, y, ui.TAB_CRE):
            return ("tab", "creatures")
        if self._in(x, y, ui.TAB_FLW):
            return ("tab", "flowers")
        if self._in(x, y, ui.TAB_NBR):
            return ("tab", "neighbors")
        if self._in(x, y, ui.TAB_SET):
            return ("tab", "settings")
        if self.page == "settings":
            if self._in(x, y, ui.SET_UPD_BTN):
                return ("update_primary",)
            for _which in ("corner", "toggle"):
                if self._in(x, y, ui.HK_EDIT_RECTS[_which]):
                    return ("hk_edit", _which)
            for _k, _r in self.r.settings_toggle_rects.items():
                if self._in(x, y, _r):
                    return ("set_toggle", _k)
            return None
        if self.page == "neighbors" and self.selected_nid is not None:
            if self._in(x, y, ui.NBR_BACK_RECT):
                return ("nback",)
            return None
        if self._in(x, y, ui.SEARCH_RECT):
            if self.query and not self.search.open and self._in(x, y, ui.SEARCH_CLEAR_RECT):
                return ("search_clear",)
            return ("search",)
        if self.page == "creatures":
            if not self.scanning and self._in(x, y, ui.SCAN_RECT):
                return ("scan",)
            for i, (key, _label) in enumerate(CREATURE_FILTERS):
                if self._in(x, y, ui.cf_rect(i)):
                    return ("cfilter", key)
            if any(self.cfilters.values()) and self._in(x, y, (300, 274, 388, 302)):
                return ("clear_cfilters",)
            if ui.CLIST_TOP <= y < ui.CLIST_BOTTOM:
                for cid, top, bottom in self.r.last_list_rows:
                    if top <= y < bottom:
                        if 346 <= x <= 378 and top + 10 <= y <= top + 44:
                            return ("ccheck", cid)
                        if 26 <= x <= 381:
                            return ("row", cid)
            return None
        if self.page == "flowers":
            for i, (key, _label) in enumerate(FLOWER_FILTERS):
                if self._in(x, y, ui.cf_rect(i)):
                    return ("ffilter", key)
            if any(self.ffilters.values()) and self._in(x, y, (300, 274, 388, 302)):
                return ("clear_ffilters",)
            if ui.CLIST_TOP <= y < ui.CLIST_BOTTOM:
                for fid, top, bottom in self.r.last_list_rows:
                    if top <= y < bottom:
                        if 26 <= x <= 381:
                            return ("row", fid)
            return None
        if self.page == "neighbors":
            for nid, x0, y0, x1, y1 in self.r.last_card_rows:
                if x0 <= x <= x1 and y0 <= y <= y1:
                    return ("nrow", nid)
            return None
        if self.view == "picker":
            if self._in(x, y, ui.PICKER_DONE_RECT):
                return ("picker_done",)
            if self.store.owned and self._in(x, y, ui.PICKER_CLEAR_RECT):
                return ("picker_clear",)
            for name, rect in ui.picker_chips():
                if self._in(x, y, rect):
                    return ("pickchip", name)
            return None
        # main view
        if not self.scanning and self._in(x, y, ui.RSCAN_RECT):
            return ("scan",)
        if self._in(x, y, ui.BAR_RECT):
            return ("bar",)
        if ui.LIST_TOP <= y < ui.LIST_BOTTOM:
            for rid, top, bottom in self.r.last_list_rows:
                if top <= y < bottom:
                    if 346 <= x <= 378 and top + 10 <= y <= top + 44:
                        return ("check", rid)
                    if 26 <= x <= 381:
                        return ("row", rid)
                    return None
        return None

    # ---- 动作
    def _activate(self, hit):
        kind = hit[0]
        if kind == "close":
            self.running = False
            return
        if kind == "collapse":
            if self.search.open:
                self.search.close()
            self.state = "collapsed"
            self.hover = None
            self.drag = None
            self._apply_state()
            return
        if kind == "expand":
            self.state = "expanded"
            self.hover = None
            self._apply_state()
            return
        if kind == "tab":
            if hit[1] != self.page:
                if self.search.open:
                    self.search.close()
                self.page = hit[1]
                self.view = "main"
                self.dropdown = None
                self.query = ""
                self.selected_id = None
                self.selected_cid = None
                self.selected_fid = None
                self.selected_nid = None
                self.hover = None
                self._reload_items(reset_scroll=True)
                self._refresh()
            return
        if kind == "scan":
            self._start_scan()
            return
        if kind == "update_primary":
            self._update_primary_action()
            return
        if kind == "set_toggle":
            _k = hit[1]
            self.set_open = None if self.set_open == _k else _k
            self.hover = None
            self._refresh()
            return
        if kind == "nrow":
            self.selected_nid = hit[1]
            self.hover = None
            self.query = ""
            self._refresh()
            return
        if kind == "nback":
            self.selected_nid = None
            self.hover = None
            self._reload_items(reset_scroll=False)
            self._refresh()
            return
        if kind == "hk_edit":
            which = hit[1]
            if self.hk_capture:
                if self.hk_capture == which:
                    self._end_hk_capture("已取消")
            else:
                self._start_hk_capture(which)
            return
        if kind == "cfilter":
            key = hit[1]
            self.dropdown = None if self.dropdown == key else key
            self.hover = None
            self._refresh()
            return
        if kind == "ffilter":
            key = hit[1]
            self.dropdown = None if self.dropdown == key else key
            self.hover = None
            self._refresh()
            return
        if kind == "dd":
            if self.dropdown:
                idx = hit[1]
                key = self.dropdown
                if self.page == "flowers":
                    opts = self.fs.options.get(key, [])
                    store_filters = self.ffilters
                else:
                    opts = self.cs.options.get(key, [])
                    store_filters = self.cfilters
                if 0 <= idx < len(opts):
                    val = opts[idx]
                    sel = store_filters.get(key)
                    if sel is None:
                        sel = set()
                        store_filters[key] = sel
                    if val in sel:
                        sel.discard(val)
                    else:
                        sel.add(val)
                self._reload_items(reset_scroll=True)
                self._refresh()
            return
        if kind == "dd_done":
            self.dropdown = None
            self.hover = None
            self._refresh()
            return
        if kind == "dd_clear":
            if self.dropdown:
                if self.page == "flowers":
                    self.ffilters[self.dropdown] = set()
                else:
                    self.cfilters[self.dropdown] = set()
                self._reload_items(reset_scroll=True)
                self.hover = None
                self._refresh()
            return
        if kind == "dd_close":
            self.dropdown = None
            self.hover = None
            self._refresh()
            return
        if kind == "clear_cfilters":
            self.cfilters = self.cs.blank_filters()
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "clear_ffilters":
            self.ffilters = self.fs.blank_filters()
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "search":
            self._open_search()
            return
        if kind == "search_clear":
            self.query = ""
            self._reload_items()
            self._refresh()
            return
        if kind == "bar":
            self.view = "picker"
            self.hover = None
            self._refresh()
            return
        if kind == "picker_done":
            self.view = "main"
            self.hover = None
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "picker_clear":
            self.store.owned = {}
            self.store.save_state()
            self._reload_items()
            self._refresh()
            return
        if kind == "pickchip":
            name = hit[1]
            owned = self.store.owned          # {食材名: 品质}
            cur = owned.get(name)
            if cur is None:
                owned[name] = "普通"
            elif cur == "普通":
                owned[name] = "紫"
            elif cur == "紫":
                owned[name] = "金"
            else:
                owned.pop(name, None)
            self.store.save_state()
            self._reload_items()
            self._refresh()
            return
        if kind == "check":
            rid = hit[1]
            if rid in self.store.explored:
                self.store.explored.discard(rid)
            else:
                self.store.explored.add(rid)
            self.store.save_state()
            self._reload_items(reset_scroll=False)
            self._refresh()
            return
        if kind == "ccheck":
            cid = hit[1]
            if cid in self.cs.obtained:
                self.cs.obtained.discard(cid)
            else:
                self.cs.obtained.add(cid)
            self.cs.save_state()
            self._reload_items(reset_scroll=False)
            self._refresh()
            return
        if kind == "row":
            rid = hit[1]
            if self.page == "creatures":
                self.selected_cid = None if self.selected_cid == rid else rid
            elif self.page == "flowers":
                self.selected_fid = None if self.selected_fid == rid else rid
            else:
                self.selected_id = None if self.selected_id == rid else rid
            self._refresh()
            return

    def _apply_state(self):
        x, y, w, h = self._frame_rect()
        user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        self._refresh()

    def _toggle_corner(self):
        """热键：右上角 ⇄ 左上角。"""
        if self.search.open:
            self.search.close()
        self.corner = "tl" if self.corner == "tr" else "tr"
        x, y, w, h = self._frame_rect()
        user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), x, y, w, h, SWP_NOACTIVATE)
        self._last_top = time.time()
        self._refresh()

    def _toggle_minimize(self):
        """热键：展开主界面 ⇄ 收起成一个小图标。"""
        self._activate(("collapse",) if self.state == "expanded" else ("expand",))

    # ---- 图鉴扫描：截图 → OCR → 对照名录 → 标为已获取
    def _start_scan(self):
        if self.scanning:
            return
        self.scanning = True
        self.scan_mode = "recipes" if self.page == "recipes" else "creatures"
        self.scan_toast = "正在识别屏幕文字…"
        self.scan_toast_until = time.time() + 180.0
        self.hover = None
        self.dropdown = None
        if self.search.open:
            self.search.close()
        user32.ShowWindow(self.hwnd, 0)     # SW_HIDE：截图时别把自己截进去
        threading.Thread(target=self._scan_worker, daemon=True).start()

    def _scan_worker(self):
        tmpdir = None
        try:
            time.sleep(0.22)
            shot = ImageGrab.grab()
            tmpdir = tempfile.mkdtemp(prefix="xbgd_scan_")
            shot.save(os.path.join(tmpdir, "screen.png"))
        except Exception as ex:
            self._scan_result = {"error": "截图失败：%s" % ex}
            try:
                user32.PostMessageW(self.hwnd, WM_SCAN_CAPTURED, 0, 0)
                user32.PostMessageW(self.hwnd, WM_SCAN_DONE, 0, 0)
            except Exception:
                pass
            return
        try:
            user32.PostMessageW(self.hwnd, WM_SCAN_CAPTURED, 0, 0)   # 主线程把窗口显示回来
            import scan as scan_mod
            names, name_to_id = scan_mod.make_name_index(list(self.cs.by_id.values()))
            t0 = time.time()
            if self.scan_mode == "recipes":
                res = scan_mod.scan_recipes_screen(shot, list(self.store.recipes), workdir=tmpdir)
            else:
                res = scan_mod.scan_screen(shot, names, name_to_id, workdir=tmpdir)
            res["elapsed"] = round(time.time() - t0, 1)
            self._scan_result = res
        except Exception as ex:
            self._scan_result = {"error": "%s: %s" % (type(ex).__name__, ex)}
        try:
            import shutil
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)      # 扫描完删掉临时截图
        except Exception:
            pass
        try:
            user32.PostMessageW(self.hwnd, WM_SCAN_DONE, 0, 0)
        except Exception:
            pass

    def _finish_scan(self):
        self.scanning = False
        res = self._scan_result or {}
        self._scan_result = None
        if res.get("error"):
            self.scan_toast = "扫描失败：" + str(res.get("error", ""))[:24]
            self.scan_toast_until = time.time() + 4.0
        elif getattr(self, "scan_mode", "creatures") == "recipes":
            matched = res.get("matched") or {}
            new_ids = [rid for rid in matched if rid not in self.store.explored]
            for rid in new_ids:
                self.store.explored.add(rid)
            if new_ids:
                self.store.save_state()
            n_grey = len(res.get("grey") or {})
            if matched:
                msg = "扫描完成：已探索 %d 道，新增 %d 道" % (len(matched), len(new_ids))
            elif n_grey:
                msg = "扫描完成：只看到 %d 道灰色未探索" % n_grey
            else:
                msg = "扫描完成：没认出菜名"
            if n_grey:
                msg += "，灰 %d 未标" % n_grey
            self.scan_toast = msg
            self.scan_toast_until = time.time() + 4.5
        else:
            matched = res.get("matched") or {}
            new_ids = [cid for cid in matched if cid not in self.cs.obtained]
            for cid in new_ids:
                self.cs.obtained.add(cid)
            if new_ids:
                self.cs.save_state()
            if matched:
                self.scan_toast = "扫描完成：识别 %d 种，新增 %d 种" % (len(matched), len(new_ids))
            else:
                self.scan_toast = "扫描完成：没认出名字"
            self.scan_toast_until = time.time() + 4.5
        self._reload_items(reset_scroll=False)
        self._refresh()

    # ---- 在线更新
    def _update_state(self):
        info = self.upd_info or {}
        return {
            "status": self.upd_status,
            "current": updater.VERSION,
            "latest": str(info.get("version", "") or ""),
            "notes": str(info.get("notes", "") or ""),
            "repo": updater.repo(),
            "progress": int(round(self.upd_progress * 100)),
            "error": self.upd_error,
            "hk_corner": self._hotkey_label("corner"),
            "hk_toggle": self._hotkey_label("toggle"),
            "hk_capture": self.hk_capture or "",
            "hk_status": self.hk_status,
            "set_open": self.set_open or "",
        }

    def _post_update(self):
        try:
            user32.PostMessageW(self.hwnd, WM_UPDATE, 0, 0)
        except Exception:
            pass

    def _start_update_check(self, auto=False):
        if self.upd_status in ("checking", "downloading"):
            return
        self.upd_status = "checking"
        self.upd_error = ""
        if not auto:
            self._refresh()
        threading.Thread(target=self._update_check_worker, args=(auto,), daemon=True).start()

    def _update_check_worker(self, auto=False):
        try:
            m = updater.check_update()
            self.upd_info = m
            self.upd_status = "available" if m.get("newer") else "uptodate"
            self.upd_error = ""
        except Exception as ex:
            if auto:
                self.upd_status = "idle"
                self.upd_error = ""
            else:
                self.upd_status = "error"
                self.upd_error = str(ex)
        self._post_update()

    def _start_update_download(self):
        if self.upd_status != "available" or not self.upd_info:
            return
        self.upd_status = "downloading"
        self.upd_progress = 0.0
        self.upd_error = ""
        self._refresh()
        threading.Thread(target=self._update_download_worker, daemon=True).start()

    def _update_download_worker(self):
        last = [-1.0]

        def cb(p):
            self.upd_progress = max(0.0, min(1.0, float(p)))
            if self.upd_progress - last[0] >= 0.1 or self.upd_progress >= 1.0:
                last[0] = self.upd_progress
                self._post_update()

        try:
            updater.download_update(self.upd_info, progress=cb)
            self.upd_status = "ready"
            self.upd_progress = 1.0
        except Exception as ex:
            self.upd_status = "error"
            self.upd_error = str(ex)
        self._post_update()

    def _update_primary_action(self):
        st = self.upd_status
        if st in ("idle", "uptodate", "error"):
            self._start_update_check()
        elif st == "available":
            self._start_update_download()
        elif st == "ready":
            self._apply_update_now()

    def _apply_update_now(self):
        try:
            subprocess.Popen([sys.executable, os.path.join(HERE, "updater.py"), "--apply",
                              "--wait-pid", str(os.getpid()), "--restart"], cwd=HERE,
                             creationflags=0x08000000, close_fds=True)
        except Exception as ex:
            self.upd_status = "error"
            self.upd_error = str(ex)
            self._refresh()
            return
        self.running = False

    # ---- 快捷键设置（settings.json）
    def _load_hotkeys(self):
        hk = {k: dict(v) for k, v in DEFAULT_HOTKEYS.items()}
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                st = json.load(f)
            for k in ("corner", "toggle"):
                v = st.get("hotkeys", {}).get(k) if isinstance(st, dict) else None
                if isinstance(v, dict) and isinstance(v.get("vk"), int) and isinstance(v.get("mods"), int):
                    hk[k] = {"mods": v["mods"], "vk": v["vk"]}
        except Exception:
            pass
        return hk

    def _save_hotkeys(self):
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                st = json.load(f)
            if not isinstance(st, dict):
                st = {}
        except Exception:
            st = {}
        st["hotkeys"] = {k: dict(v) for k, v in self.hotkeys.items()}
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, SETTINGS_PATH)

    @staticmethod
    def _vk_label(vk):
        if 0x41 <= vk <= 0x5A:
            return chr(vk)
        if 0x30 <= vk <= 0x39:
            return chr(vk)
        if 0x70 <= vk <= 0x7B:
            return "F%d" % (vk - 0x6F)
        return _VK_NAMES.get(vk, "0x%02X" % vk)

    def _hotkey_label(self, which):
        hk = self.hotkeys.get(which, DEFAULT_HOTKEYS[which])
        mods = hk["mods"]
        parts = []
        if mods & MOD_CONTROL:
            parts.append("Ctrl")
        if mods & MOD_ALT:
            parts.append("Alt")
        if mods & MOD_SHIFT:
            parts.append("Shift")
        if mods & MOD_WIN:
            parts.append("Win")
        parts.append(self._vk_label(hk["vk"]))
        return " + ".join(parts)

    def _start_hk_capture(self, which):
        self.hk_capture = which
        self.hk_status = ""
        self._hk_pending = None
        self._hk_mods_down = set()
        try:
            self._hk_proc = HOOKPROC(self._hk_keyboard_proc)
            self._hk_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hk_proc, None, 0)
        except Exception:
            self._hk_hook = None
        if not self._hk_hook:
            self.hk_capture = None
            self.hk_status = "没法开始录键（键盘钩子失败）"
        self._refresh()

    def _end_hk_capture(self, msg=None):
        self.hk_capture = None
        if msg is not None:
            self.hk_status = msg
        if self._hk_hook:
            try:
                user32.UnhookWindowsHookEx(self._hk_hook)
            except Exception:
                pass
            self._hk_hook = None
        self._hk_pending = None
        self._refresh()

    def _hk_keyboard_proc(self, nCode, wParam, lParam):
        try:
            if nCode == 0 and self.hk_capture is not None:
                kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(kb.vkCode)
                down = wParam in (0x100, 0x104)
                up = wParam in (0x101, 0x105)
                role = _HK_MOD_VKS.get(vk)
                if role:
                    if down:
                        self._hk_mods_down.add(role)
                    elif up:
                        self._hk_mods_down.discard(role)
                    return 1  # 吞掉修饰键，只记录状态
                if down:
                    if vk == 0x1B:
                        self._hk_pending = ("cancel",)
                        user32.PostMessageW(self.hwnd, WM_HK_RESULT, 0, 0)
                    else:
                        ms = self._hk_mods_down
                        mods = ((MOD_CONTROL if "ctrl" in ms else 0) | (MOD_ALT if "alt" in ms else 0) |
                                (MOD_SHIFT if "shift" in ms else 0) | (MOD_WIN if "win" in ms else 0))
                        if not (mods & (MOD_CONTROL | MOD_ALT)):
                            self._hk_pending = ("invalid", "快捷键需要带 Ctrl 或 Alt（Esc 取消）")
                        else:
                            self._hk_pending = ("set", mods, vk)
                        user32.PostMessageW(self.hwnd, WM_HK_RESULT, 0, 0)
                return 1  # 录制期间吞掉按键
        except Exception:
            pass
        return user32.CallNextHookEx(self._hk_hook, nCode, wParam, lParam)

    def _hk_deliver(self):
        pend = self._hk_pending
        self._hk_pending = None
        which = self.hk_capture
        if which is None or pend is None:
            return
        if pend[0] == "cancel":
            self._end_hk_capture("已取消")
            return
        if pend[0] == "invalid":
            self.hk_status = pend[1]
            self._refresh()
            return
        mods, vk = pend[1], pend[2]
        other = "toggle" if which == "corner" else "corner"
        o = self.hotkeys[other]
        if (o["mods"] & 0x0F) == (mods & 0x0F) and o["vk"] == vk:
            self._hk_pending = None
            self.hk_status = "和另一个快捷键重复了，换一个"
            self._refresh()
            return
        old = self.hotkeys[which]
        hid = HOTKEY_IDS[which]
        user32.UnregisterHotKey(self.hwnd, hid)
        if user32.RegisterHotKey(self.hwnd, hid, mods | MOD_NOREPEAT, vk):
            self.hotkeys[which] = {"mods": mods, "vk": vk}
            self._save_hotkeys()
            self._end_hk_capture("已保存：" + self._hotkey_label(which))
        else:
            user32.RegisterHotKey(self.hwnd, hid, old["mods"] | MOD_NOREPEAT, old["vk"])
            self.hk_status = "这个组合已被系统或别的程序占用，换一个"
            self._refresh()

    # ---- 搜索框
    def _open_search(self):
        if self.search.open:
            return
        x, y, _, _ = self._frame_rect()
        l, t, r, b = ui.SEARCH_EDIT_RECT
        self.search.open_with(self.query, (x + l, y + t, r - l, b - t))
        cue = {"creatures": "搜索生物…", "flowers": "搜索鲜花…"}.get(self.page, "搜索菜品…")
        self.search.set_cue(cue)

    def on_search_text(self, text):
        if text == self.query:
            return
        self.query = text
        self._reload_items(reset_scroll=True)
        self._refresh()

    # ---- 窗口消息
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_HOTKEY and wparam == HOTKEY_ID:
                self._toggle_corner()
                return 0
            if msg == WM_HOTKEY and wparam == HOTKEY_ID2:
                self._toggle_minimize()
                return 0
            if msg == WM_SCAN_CAPTURED:
                self._apply_state()
                return 0
            if msg == WM_SCAN_DONE:
                self._finish_scan()
                return 0
            if msg == WM_UPDATE:
                self._refresh()
                return 0
            if msg == WM_HK_RESULT:
                self._hk_deliver()
                return 0
            if msg == WM_MOUSEMOVE:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if self.drag is not None:
                    dy = y - self.drag["y"]
                    if not self.drag["moved"] and abs(dy) > 5:
                        self.drag["moved"] = True
                    if self.drag["moved"]:
                        ns = self.drag["scroll0"] - dy
                        ns = max(0, min(int(ns), self._max_scroll()))
                        if ns != self.scroll:
                            self.scroll = ns
                            self._refresh()
                    return 0
                h = self._hit(x, y)
                if h != self.hover:
                    self.hover = h
                    self._refresh()
                tme = TRACKMOUSEEVENT()
                tme.cbSize = ctypes.sizeof(TRACKMOUSEEVENT)
                tme.dwFlags = TME_LEAVE
                tme.hwndTrack = hwnd
                user32.TrackMouseEvent(ctypes.byref(tme))
                return 0
            if msg == WM_MOUSELEAVE:
                if self.hover is not None:
                    self.hover = None
                    self._refresh()
                return 0
            if msg == WM_MOUSEWHEEL:
                if self.state == "expanded" and self.view == "main":
                    delta = ctypes.c_short((wparam >> 16) & 0xFFFF).value
                    ns = self.scroll - (delta / 120.0) * ui.ROW_H
                    ns = max(0, min(int(round(ns)), self._max_scroll()))
                    if ns != self.scroll:
                        self.scroll = ns
                        self._refresh()
                return 0
            if msg == WM_LBUTTONDOWN:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if self.search.open:
                    self.search.close()
                hit = self._hit(x, y)
                if hit:
                    if hit[0] in ("row", "check"):
                        self.drag = {"hit": hit, "x": x, "y": y, "scroll0": self.scroll, "moved": False}
                        user32.SetCapture(hwnd)
                    else:
                        self.press = hit
                return 0
            if msg == WM_LBUTTONUP:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if self.drag is not None:
                    d = self.drag
                    self.drag = None
                    user32.ReleaseCapture()
                    if not d["moved"]:
                        hit = self._hit(x, y)
                        if hit == d["hit"]:
                            self._activate(hit)
                    return 0
                if self.press is not None:
                    p = self.press
                    self.press = None
                    hit = self._hit(x, y)
                    if hit == p:
                        self._activate(hit)
                return 0
            if msg == WM_CAPTURECHANGED:
                if self.drag is not None:
                    self.drag = None
                return 0
            if msg == WM_RBUTTONDOWN:
                self.running = False
                return 0
            if msg == WM_DESTROY:
                self.running = False
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            _log_error()
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ---- 主循环
    def run(self):
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = APP_CLASS
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))
        user32.RegisterClassW(ctypes.byref(wc))

        ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE
        x, y, w, h = self._frame_rect()
        self.hwnd = user32.CreateWindowExW(ex, APP_CLASS, APP_NAME, WS_POPUP, x, y, w, h,
                                           None, None, hinst, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._refresh()
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        user32.UpdateWindow(self.hwnd)
        for _which, _id in HOTKEY_IDS.items():
            _hk = self.hotkeys[_which]
            if not user32.RegisterHotKey(self.hwnd, _id, _hk["mods"] | MOD_NOREPEAT, _hk["vk"]):
                try:
                    with open(os.path.join(HERE, "app_error.log"), "a", encoding="utf-8") as f:
                        f.write(time.strftime("%F %T ") + "RegisterHotKey(%s) failed: %s\n" % (_which, ctypes.get_last_error()))
                except Exception:
                    pass

        threading.Thread(target=self._update_check_worker, args=(True,), daemon=True).start()   # 启动后后台静默检查更新
        msg = wintypes.MSG()
        while self.running:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            now = time.time()
            if self.search.open and user32.GetForegroundWindow() != self.search.hwnd:
                self.search.close()
            if self.scan_toast is not None and not self.scanning and now > self.scan_toast_until:
                self.scan_toast = None
                self._refresh()
            if now - self._last_top > 2.0 and not self.search.open:
                user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0,
                                    SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
                self._last_top = now
            time.sleep(0.012)
        for _id in HOTKEY_IDS.values():
            user32.UnregisterHotKey(self.hwnd, _id)
        user32.DestroyWindow(self.hwnd)


# ---------------------------------------------------------------- 预览 -------
def _preview():
    store = RecipeStore()
    cs = CreatureStore()
    fs = FlowerStore()
    ns = NeighborStore()
    store.explored = {5, 12}
    store.owned = {"番茄": "紫", "小麦": "普通", "蛋": "金"}
    r = Renderer(store, cs, fs, ns)

    def save(img, name):
        bg = ui._vgrad(900, 860, (120, 172, 228), (172, 212, 244)).convert("RGBA")
        bg.alpha_composite(img, (24, 20))
        bg.convert("RGB").save(os.path.join(HERE, name))

    all_items = store.query_recipes("", [], set())
    save(r.render(page="recipes", view="main", items=all_items, explored=set(), owned={}, selected_id=1),
         "preview_main.png")
    items = store.query_recipes("", store.owned, store.explored)
    save(r.render(page="recipes", view="main", items=items, explored=store.explored, owned=store.owned,
                  selected_id=items[0][0]["id"] if items else None), "preview_match.png")
    save(r.render(page="recipes", view="picker", items=items, explored=store.explored, owned=store.owned),
         "preview_picker.png")

    cs.obtained = {2, 3, 141, 302}
    allc = cs.query("", {}, cs.obtained)
    save(r.render(page="creatures", items=allc, creature_filters={}), "preview_creatures.png")
    f = {"category": {"鱼类"}, "habitat": {"河流"}, "time": {"夜晚"}}
    cf = cs.query("", f, cs.obtained)
    save(r.render(page="creatures", items=cf, creature_filters=f, selected_cid=cf[0]["id"] if cf else None),
         "preview_creatures_filtered.png")
    fd = {"category": {"鱼类", "昆虫"}, "habitat": {"河流", "低地湖"}}
    cfd = cs.query("", fd, cs.obtained)
    save(r.render(page="creatures", items=cfd, creature_filters=fd, selected_cid=cfd[0]["id"] if cfd else None),
         "preview_creatures_multi.png")
    save(r.render(page="creatures", items=allc, creature_filters={"season": {"冬", "冬、春"}}, dropdown="season"),
         "preview_creatures_dropdown.png")

    allf = fs.query("", {})
    save(r.render(page="flowers", items=allf, flower_filters={}), "preview_flowers.png")
    ff = {"family": {"百合", "雏菊"}, "type": {"杂交色"}}
    flf = fs.query("", ff)
    save(r.render(page="flowers", items=flf, flower_filters=ff, selected_fid=flf[0]["id"] if flf else None),
         "preview_flowers_filtered.png")
    save(r.render(page="flowers", items=allf, flower_filters={"family": {"百合", "雏菊"}, "tier": {"S"}},
                  dropdown="family"), "preview_flowers_dropdown.png")
    save(r.render(page="settings", update_state={"status": "idle", "current": updater.VERSION, "repo": "owner/xbgd-helper"}),
         "preview_settings.png")
    save(r.render(page="settings", update_state={"status": "available", "current": updater.VERSION, "latest": "0.18.0",
                                                 "notes": "新增设置页与在线更新；菜肴扫描更准；修复若干小问题。",
                                                 "repo": "owner/xbgd-helper"}),
         "preview_settings_update.png")
    alln = ns.query("")
    save(r.render(page="neighbors", items=alln), "preview_neighbors.png")
    save(r.render(page="neighbors", items=alln, selected_nid=1), "preview_neighbor_1.png")
    save(r.render(page="neighbors", items=alln, selected_nid=8), "preview_neighbor_8.png")
    print("saved previews")


def main():
    if "--preview" in sys.argv:
        _preview()
        return
    mtx = kernel32.CreateMutexW(None, False, "Local\\XingBuGuDiHelper_SingleInstance")
    if ctypes.get_last_error() == 183:
        return
    app = OverlayApp()
    app.run()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _log_error()
