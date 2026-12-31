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

from PIL import Image, ImageDraw, ImageGrab

import ui
from store import RecipeStore, ALL_PICK
from creatures import CreatureStore, CREATURE_FILTERS
from flowers import FlowerStore, FLOWER_FILTERS
from neighbors import NeighborStore
from starisles import StarStore
from memo import MemoStore, fmt_hms, parse_duration, MAX_SECONDS
from wanxiang import WanxiangStore
from ui import Renderer
import updater
import miyoushe
import neighbor_links
import farm_store
import buildbar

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
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1
WM_CAPTURECHANGED = 0x0215
WM_MOUSELEAVE = 0x02A3
WM_HOTKEY = 0x0312
WM_APP = 0x8000
WM_SCAN_CAPTURED = WM_APP + 1     # 扫描线程：截图完成 → 主线程把窗口显示回来
WM_SCAN_DONE = WM_APP + 2         # 扫描线程：OCR/匹配完成 → 主线程落盘
WM_UPDATE = WM_APP + 3            # 更新线程：状态变了 → 主线程重绘
AUTO_UPDATE_INTERVAL = 6 * 3600.0  # 启动后每 6 小时静默重查一次更新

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
WM_MYS = WM_APP + 5                # 米游社后台线程：二维码 / 刷新 / 签到状态变化 → 主线程重绘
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
WS_EX_TRANSPARENT = 0x00000020
WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
ES_AUTOHSCROLL = 0x0080
ES_MULTILINE = 0x0004
ES_AUTOVSCROLL = 0x0040
ES_WANTRETURN = 0x1000
BUBBLE_CLASS = "XingBuGuDiMemoBubble"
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
        self.on_change = None     # 自定义输入回调（默认 = 页面的搜索 on_search_text）
        self.on_close = None      # 关闭时回调（用于精确时间输入提交）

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
                    if self.on_change is not None:
                        self.on_change(self.text())
                    else:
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
        cb = self.on_close
        if cb is not None:
            try:
                cb(self.text())
            except Exception:
                _log_error()


class TimeBox(SearchBox):
    """肥料筒计时：精确时间输入（单行原生 EDIT，提交后解析 HH:MM[:SS]）。"""
    CLASS = "XingBuGuDiTimeEdit"


class NoteBox(SearchBox):
    """便签多行输入（原生 EDIT，中文输入法可用；ESC / 点外面自动保存）。"""
    CLASS = "XingBuGuDiNoteEdit"

    def _register(self):
        self._brush = gdi32.CreateSolidBrush(0x00F0FAFF)  # BGR(240,250,255) = RGB(255,250,240) 便签底色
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
                                           WS_POPUP, 0, 0, 310, 180, None, None, self._hinst, None)
        style = WS_CHILD | WS_VISIBLE | ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN
        self.edit = user32.CreateWindowExW(0, "EDIT", "", style,
                                           0, 0, 310, 180, self.hwnd, ctypes.c_void_p(101), self._hinst, None)
        self._font = gdi32.CreateFontW(-14, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Microsoft YaHei")
        user32.SendMessageW(self.edit, WM_SETFONT, self._font, 1)
        user32.SendMessageW(self.edit, EM_SETLIMITTEXT, 300, 0)
        user32.SendMessageW(self.edit, EM_SETMARGINS, 3, 0)
        self._old_edit_proc = user32.SetWindowLongPtrW(
            self.edit, GWL_WNDPROC, ctypes.cast(self._edit_proc, ctypes.c_void_p).value)

    def _popup_proc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_COMMAND:
                return 0
            if msg == WM_CTLCOLOREDIT:
                hdc = wparam
                gdi32.SetTextColor(hdc, 0x00624452)    # BGR of RGB(82,68,98)
                gdi32.SetBkColor(hdc, 0x00F0FAFF)      # RGB(255,250,240)
                return self._brush or 0
        except Exception:
            _log_error()
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _edit_subproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_KEYDOWN and wparam == VK_ESCAPE:
                self.close()
                return 0
            if msg == WM_CHAR and wparam == VK_ESCAPE:
                return 0
        except Exception:
            _log_error()
        return user32.CallWindowProcW(self._old_edit_proc, hwnd, msg, wparam, lparam)


class BuildbarNameBox(SearchBox):
    """识物未收录命名输入（单行原生 EDIT；回车/失焦提交，Esc 取消）。"""
    CLASS = "XingBuGuDiBuildbarNameEdit"


class FarmNameBox(SearchBox):
    """农田改名输入（单行原生 EDIT；回车/失焦提交，Esc 取消且不保存改过的文字）。"""
    CLASS = "XingBuGuDiFarmNameEdit"

    def __init__(self, app):
        super().__init__(app)
        self._cancel = False

    def _edit_subproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_KEYDOWN and wparam in (VK_ESCAPE, VK_RETURN):
                self._cancel = (wparam == VK_ESCAPE)
                self.close()
                return 0
            if msg == WM_CHAR and wparam in (VK_ESCAPE, VK_RETURN):
                return 0
        except Exception:
            _log_error()
        return user32.CallWindowProcW(self._old_edit_proc, hwnd, msg, wparam, lparam)

    def close(self):
        cancel = self._cancel
        self._cancel = False
        if cancel and self.open and self.edit:
            # Esc 取消：清空文字再走通用关闭回调，这样 on_close("") 不会把编辑中的内容保存
            self._ignore = True
            try:
                user32.SetWindowTextW(self.edit, "")
            finally:
                self._ignore = False
        return super().close()

    def select_all(self):
        if self.edit:
            user32.SendMessageW(self.edit, EM_SETSEL, 0, -1)


# ================================================================ 主窗口 ====
class OverlayApp:
    def __init__(self):
        self.wx = WanxiangStore()
        self.store = RecipeStore(self.wx)
        self.cs = CreatureStore(self.wx)
        self.fs = FlowerStore(self.wx)
        self.ns = NeighborStore()
        self.isles = StarStore()
        self.memo = MemoStore()
        self.memo.tick(time.time())
        self.farm_catalog = farm_store.build_catalog(self.wx)
        self.farm = farm_store.FarmStore(self.farm_catalog)
        self.farm_view = "list"       # list | edit | field | picker
        self.farm_board_id = None
        self.farm_draft = None        # 新建田地时的画布草稿（默认 10×10，最大 20×20）
        self.farm_brush = None        # 当前选中的作物 uid
        self.farm_eraser = False      # 橡皮擦模式
        self.farm_msg = ""            # 种植界面临时提示（如果王放不下）
        self.farm_cat = "all"         # 选择作物分类
        self.farm_items = []          # 选择作物当前结果（uid 列表）
        self.farm_del_arm = None      # 列表删除二次确认的田地 id
        self.farm_rename_id = None    # 列表中正在改名的田地 id
        self.r = Renderer(self.store, self.cs, self.fs, self.ns, self.isles, self.wx)
        self.buildbar = buildbar.BuildbarOverlay(self.wx)
        self.settings_view = "main"   # main | buildbar（设置·识物未收录管理）
        self.bb_edit_id = None        # 正在命名的未收录记录 id
        self.view = "main"          # main | picker
        self.page = "memo" if self.memo.state == "done" else "recipes"  # recipes | ... | memo
        self.state = "expanded"     # expanded | collapsed
        self.hover = None
        self.press = None
        self.drag = None
        self.query = ""
        self.isle_region = "H83"    # 星屿页当前地区（H83 禾夏 / H84 沐雪季 / T31 塔法）
        self.selected_isle = None   # 星屿详情页当前星屿 id（None = 星屿列表）
        self.selected_isle_species = None   # 星屿详情页当前弹出的生物词条（生物名 / None）
        self._isle_list_scroll = 0  # 从列表进详情前的滚动位置，返回时还原
        self.wx_kind = "recipe"     # 万象页当前大类（recipe/plant/creature/misc/outfit/furniture）
        self.wx_sub = "all"         # 万象页当前子类（recipe: all/简单菜/招牌菜/…）
        self.wx_selected = None     # 万象详情页当前 uid
        self._wx_detail_from_neighbor = None   # 友邻词条直达万象详情时，返回按钮回友邻详情
        self._wx_list_scroll = 0    # 万象列表进详情前的滚动位置
        self.wxfilters = {}         # 万象放大镜筛选条件 {group_key: set(option_label)}
        self.wx_filter_scroll = 0   # 万象筛选面板内部滚动偏移
        self.selected_id = None
        self.selected_cid = None
        self.cfilters = self.cs.blank_filters()
        self.selected_fid = None
        self.ffilters = self.fs.blank_filters()
        self.selected_nid = None
        self._neighbor_resume_nid = None   # 离开友邻详情时记住它，点「友邻」页签回来时恢复
        self.dropdown = None        # 当前打开的下拉筛选 key
        self.corner = "tr"          # 窗口位置：tr 右上角 / tl 左上角（热键切换）
        self.scroll = 0
        self.tab_scroll = 0.0       # 内容页签条横向滚动偏移（超过 4 个内容页时才有用）
        self.tab_drag = None        # 按住页签条左右拖动
        self.memo_hint = ""         # 备忘录页临时提示（如精确时间格式错误）
        self.memo_drag = None       # 拖动肥料筒计时滑块
        self._memo_last_rem = self.memo.remaining()
        self.bubble_hwnd = None
        self._bubble_proc_ref = WNDPROC(self._bubble_wndproc)
        self._bubble_visible = False
        self._bubble_episode_done = False
        self._bubble_deadline = None
        self._bubble_pos = None
        self._bubble_corner = None
        self.items = []
        self.hwnd = None
        self.running = True
        self.scanning = False
        self.scan_toast = None
        self.scan_toast_until = 0.0
        self._scan_result = None
        self.upd_status = "idle"
        self._upd_prev_status = "idle"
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
        self.egg_idx = 0              # 底部彩蛋文字：每 60 秒固定切换一条
        self._egg_next = time.time() + 60.0
        self._cur_frame = None        # 最近一次真正显示在窗口上的 412×712 帧
        self.detail_anim = None       # 底部详情滑入/滑出动画 {kind,start,dur,frame,panel,dist}
        self._mark_next = 0.0         # 小鲸尾摇摆下一帧的单调时钟截止
        self._detail_mask_cache = {}  # _panel_overlay 的圆角蒙版缓存（大小固定，预生成一次）
        self._detail_mask(ui.WIN_W, ui.WIN_H)
        self._hk_pending = None
        self._hk_hook = None
        self._hk_proc = None
        self._hk_mods_down = set()
        self.search = SearchBox(self)
        self.time_box = TimeBox(self)
        self.time_box.on_change = lambda _text: None
        self.time_box.on_close = self._on_time_edit_done
        self.note_box = NoteBox(self)
        self.note_box.on_close = self._on_note_done
        self.bb_name_box = BuildbarNameBox(self)
        self.bb_name_box.on_change = lambda _text: None
        self.bb_name_box.on_close = self._on_bb_name_done
        self.farm_name_box = FarmNameBox(self)
        self.farm_name_box.on_change = lambda _text: None
        self.farm_name_box.on_close = self._on_farm_name_done
        self._last_top = 0.0
        # ---- 米游社（星球名片 / 手动签到）
        self.mys = miyoushe.MiYouSheService()
        self.mys_qr_status = None       # None | loading / waiting / scanned / confirmed / expired / error
        self.mys_qr_message = ""
        self.mys_qr_img = None          # PIL 图（本机生成）
        self.mys_qr_ticket = None
        self.mys_qr_gen = 0
        self.mys_busy_refresh = False
        self.mys_busy_sign = False
        self.mys_notice = None          # {"kind": "ok|err|info", "text": "…"}
        self.mys_logout_arm_until = 0.0
        self._proc = WNDPROC(self._wndproc)
        self._reload_items()

    # ---- 数据刷新
    def _reload_items(self, reset_scroll=True):
        if self.page == "creatures":
            self.items = self.cs.query(self.query, self.cfilters, self.cs.obtained)
        elif self.page == "flowers":
            self.items = self.fs.query(self.query, self.ffilters)
        elif self.page in ("settings", "miyoushe", "memo"):
            self.items = []
        elif self.page == "neighbors":
            self.items = self.ns.query(self.query)
        elif self.page == "starisles":
            self.items = self.isles.query(self.isle_region, self.query)
        elif self.page == "wanxiang":
            self.items = self.wx.query(self.wx_kind, "all", self.query, self.wxfilters)
        elif self.page == "farm":
            self.items = []
            self.farm_items = farm_store.filter_catalog(self.farm_catalog, self.query, self.farm_cat)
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
        elif self.page == "starisles":
            self.selected_isle_species = None
            if self.selected_isle is not None:
                self.selected_isle = None
        elif self.page == "wanxiang":
            if self.wx_selected is not None and not any(x.get("uid") == self.wx_selected for x in self.items):
                self.wx_selected = None
        else:
            if self.selected_id is not None and not any(r["id"] == self.selected_id for r, _c, _t in self.items):
                self.selected_id = None

    def _max_scroll(self):
        if self.page == "farm":
            if self.farm_view == "picker":
                return ui.farm_picker_max_scroll(len(self.farm_items))
            if self.farm_view == "list":
                return ui.farm_list_max_scroll(len(self.farm.boards))
            return 0
        if self.page == "settings":
            if self.settings_view == "buildbar":
                return ui.bb_mgr_max_scroll(len(self.buildbar.cache.unknowns))
            return 0
        if self.page in ("settings", "neighbors", "miyoushe", "memo"):
            return 0
        if self.page == "starisles":
            if self.selected_isle is not None:
                _bottom = (ui.ISLE_DETAIL_BOTTOM_DETAIL if self.selected_isle_species is not None
                           else ui.ISLE_DETAIL_BOTTOM)
                return ui.isle_detail_max_scroll(self.isles.by_id.get(self.selected_isle), _bottom)
            return ui.isle_max_scroll(len(self.items))
        if self.page == "wanxiang":
            if self.wx_selected is not None:
                return 0
            return ui.wanxiang_max_scroll(len(self.items))
        if self.page == "creatures":
            bottom = ui.CLIST_BOTTOM if self.selected_cid is not None else ui.CLIST_BOTTOM_FULL
            view_h = bottom - ui.CLIST_TOP
        elif self.page == "flowers":
            bottom = ui.CLIST_BOTTOM if self.selected_fid is not None else ui.CLIST_BOTTOM_FULL
            view_h = bottom - ui.CLIST_TOP
        else:
            bottom = ui.LIST_BOTTOM if self.selected_id is not None else ui.LIST_BOTTOM_FULL
            view_h = bottom - ui.LIST_TOP
        return max(0, len(self.items) * ui.ROW_H - view_h)

    # ---- 绘制
    def _memo_snapshot(self):
        d = self.memo.snapshot()
        d["hint"] = self.memo_hint
        d["time_editing"] = bool(self.time_box.open)
        return d

    def _farm_snapshot(self):
        if self.farm_view == "list":
            return {"view": "list", "boards": self.farm.boards, "del_arm": self.farm_del_arm,
                    "rename_id": self.farm_rename_id}
        if self.farm_view == "edit":
            return {"view": "edit", "draft": self.farm_draft}
        if self.farm_view == "picker":
            return {"view": "picker", "items": self.farm_items, "cat": self.farm_cat}
        b = self.farm.get(self.farm_board_id)
        return {"view": "field", "boards": [b] if b else [], "board_id": self.farm_board_id,
                "brush": self.farm_brush, "eraser": bool(self.farm_eraser), "msg": self.farm_msg}

    def _bb_snapshot(self):
        items = []
        for u in self.buildbar.cache.unknowns:
            items.append({"id": u.get("id"), "count": u.get("count", 1), "level": u.get("level", "unknown"),
                          "top_name": u.get("top_name", ""), "top_uid": u.get("top_uid", ""),
                          "thumb": u.get("thumb_img")})
        sig = json.dumps([(x["id"], x["count"], x["level"], x["top_name"]) for x in items], ensure_ascii=False)
        sig += "|" + str(self.settings_view) + "|" + str(self.bb_edit_id or "")
        return {"view": self.settings_view, "editing_id": self.bb_edit_id, "items": items, "sig": sig}

    def _on_bb_name_done(self, text):
        eid = self.bb_edit_id
        self.bb_edit_id = None
        name = (text or "").strip()[:24]
        if eid and name:
            try:
                self.buildbar.cache.name_unknown(eid, name)
            except Exception:
                _log_error()
        self.hover = None
        try:
            self._refresh()
        except Exception:
            pass

    def _on_farm_name_done(self, text):
        bid = self.farm_rename_id
        self.farm_rename_id = None
        name = farm_store.clean_board_name(text)
        if bid is not None and name:
            try:
                self.farm.rename_board(bid, name)
            except Exception:
                _log_error()
        self.hover = None
        try:
            self._refresh()
        except Exception:
            pass

    def _compose_frame(self):
        mys_state = self._mys_view()
        if self.state == "collapsed":
            return self.r.render_collapsed(self.hover == ("expand",), bool(mys_state.get("dot")))
        return self.r.render(page=self.page, view=self.view, hover=self.hover, query=self.query,
                             editing=self.search.open, items=self.items,
                             explored=self.store.explored, owned=self.store.owned,
                             selected_id=self.selected_id, scroll=self.scroll,
                             creature_filters=self.cfilters, selected_cid=self.selected_cid,
                             dropdown=self.dropdown,
                             flower_filters=self.ffilters, selected_fid=self.selected_fid,
                             scanning=self.scanning, scan_toast=self.scan_toast,
                             update_state=self._update_state(), selected_nid=self.selected_nid,
                             mys=mys_state, tab_scroll=self.tab_scroll,
                             selected_isle=self.selected_isle, isle_region=self.isle_region,
                             memo=self._memo_snapshot(), note_editing=self.note_box.open,
                             wx_kind=self.wx_kind, wx_sub=self.wx_sub, wx_selected=self.wx_selected,
                             wxfilters=self.wxfilters, wx_fpanel_scroll=self.wx_filter_scroll,
                             isle_species=self.selected_isle_species, show_mark=False,
                             farm=self._farm_snapshot(), bb=self._bb_snapshot())

    def _refresh(self):
        self.detail_anim = None
        img = self._compose_frame()
        self._cur_frame = img
        self._update_layered(img)

    def _update_layered(self, img):
        if self.state == "expanded" and img is not None:
            img = img.copy()
            self.r.draw_dsh_mark(img, (time.perf_counter() % self.MARK_WAG_SEC) / self.MARK_WAG_SEC, 1)
        x, y, _, _ = self._frame_rect()
        self._set_layered_window(self.hwnd, img, x, y)

    def _set_layered_window(self, hwnd, img, x, y):
        w, h = img.size
        # PIL 内置预乘 + raw BGRa 打包（原像素；比 numpy 花式索引重排快约 5 倍）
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
        pt_dst = wintypes.POINT(x, y)
        size = wintypes.SIZE(w, h)
        pt_src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        user32.UpdateLayeredWindow(hwnd, hdc_screen, ctypes.byref(pt_dst), ctypes.byref(size),
                                   hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)

    # ---- 底部详情：从下往上滑出 / 向下滑回收起 ----
    _DETAIL_ATTRS = {"recipes": "selected_id", "creatures": "selected_cid", "flowers": "selected_fid",
                     "starisles": "selected_isle_species"}
    DETAIL_ANIM_DIST = 188
    ANIM_FRAME_SEC = 1.0 / 60.0          # 动画目标帧间隔（60fps，按单调时钟排帧）
    MARK_FRAME_SEC = 1.0 / 24.0          # 小鲸尾摇摆动画帧间隔（24fps）
    MARK_WAG_SEC = 1.15                  # 小鲸尾摇摆一个周期（秒）

    def _detail_value(self, page=None):
        attr = self._DETAIL_ATTRS.get(page or self.page)
        return getattr(self, attr) if attr else None

    def _set_detail_value(self, value, page=None):
        attr = self._DETAIL_ATTRS.get(page or self.page)
        if attr:
            setattr(self, attr, value)

    def _clamp_scroll(self):
        self.scroll = max(0, min(self.scroll, self._max_scroll()))

    def _detail_mask(self, W, H):
        """详情面板的圆角蒙版；大小/位置固定，缓存一次即重复使用。"""
        key = (W, H)
        mask = self._detail_mask_cache.get(key)
        if mask is not None:
            return mask
        x0, y0, x1, y1 = ui.DETAIL_RECT
        m = Image.new("L", (W * 2, H * 2), 0)
        ImageDraw.Draw(m).rounded_rectangle((x0 * 2, y0 * 2, x1 * 2, y1 * 2), 18 * 2, fill=255)
        m = m.resize((W, H), Image.Resampling.LANCZOS)
        mask = m.crop((x0, y0, x1, y1))
        self._detail_mask_cache[key] = mask
        return mask

    def _panel_overlay(self, frame):
        """从含详情面板的整帧里抠出带圆角的详情面板图层（RGBA，348×170）。"""
        x0, y0, x1, y1 = ui.DETAIL_RECT
        mask = self._detail_mask(*frame.size)
        ov = frame.crop((x0, y0, x1, y1)).convert("RGBA")
        ov.putalpha(mask)
        return ov

    def _begin_detail_open(self, value):
        """选中条目：从下往上滑出详情（已展开时则直接切换内容）。"""
        cur = self._detail_value()
        if cur is not None:
            self.detail_anim = None
            self._set_detail_value(value)
            self._clamp_scroll()
            self._refresh()
            return
        if self.detail_anim is not None and self.detail_anim.get("kind") == "close":
            bg = self.detail_anim["frame"].copy()          # 关闭动画中的完整列表帧
        else:
            bg = self._cur_frame.copy() if self._cur_frame is not None else None
        self.detail_anim = None
        self._set_detail_value(value)
        self._clamp_scroll()
        full = self._compose_frame()
        if bg is None or bg.size != full.size:
            self._cur_frame = full
            self._update_layered(full)
            return
        ov = self._panel_overlay(full)
        _t0 = time.perf_counter()
        self.detail_anim = {"kind": "open", "start": _t0, "dur": 0.22,
                            "frame": bg, "panel": ov, "dist": self.DETAIL_ANIM_DIST,
                            "next": _t0 + self.ANIM_FRAME_SEC}
        self._step_detail_anim()

    def _begin_detail_close(self):
        """点击其他区域 / 再点同一行：详情向下滑回收起。"""
        if self._detail_value() is None:
            return
        if self.detail_anim is not None:      # 动画中途被打断：直接落到收起态
            self.detail_anim = None
            self._set_detail_value(None)
            self._clamp_scroll()
            self._refresh()
            return
        prev = self._cur_frame.copy() if self._cur_frame is not None else None
        self._set_detail_value(None)
        bg = self._compose_frame()
        if prev is None or prev.size != bg.size:
            self._cur_frame = bg
            self._update_layered(bg)
            return
        ov = self._panel_overlay(prev)
        _t0 = time.perf_counter()
        self.detail_anim = {"kind": "close", "start": _t0, "dur": 0.16,
                            "frame": bg, "panel": ov, "dist": self.DETAIL_ANIM_DIST,
                            "next": _t0 + self.ANIM_FRAME_SEC}
        self._step_detail_anim()

    # ---- 搜索与筛选面板：从放大镜图标位置沿对角线展开 / 收回 ----
    def _begin_panel_open(self):
        if self.view == "search":
            return
        if self.search.open:
            self.search.close()
        bg = self._cur_frame.copy() if self._cur_frame is not None else None
        self.detail_anim = None
        self.view = "search"
        self.hover = None
        self.dropdown = None
        full = self._compose_frame()
        if bg is None or bg.size != full.size:
            self._cur_frame = full
            self._update_layered(full)
            return
        _t0 = time.perf_counter()
        self.detail_anim = {"kind": "panel_open", "start": _t0, "dur": 0.26,
                            "frame": bg, "panel": full, "from": ui.SEARCH_BTN_RECT, "to": ui.SEARCH_PANEL_RECT,
                            "next": _t0 + self.ANIM_FRAME_SEC}
        self._step_detail_anim()

    def _begin_panel_close(self):
        if self.view != "search":
            return
        prev = self._cur_frame.copy() if self._cur_frame is not None else None
        if self.search.open:
            self.search.close()      # 会触发 _refresh（此时 view 仍为 search）
            prev = self._cur_frame.copy() if self._cur_frame is not None else prev
        self.detail_anim = None
        self.view = "main"
        self.hover = None
        bg = self._compose_frame()
        if prev is None or prev.size != bg.size:
            self._cur_frame = bg
            self._update_layered(bg)
            return
        _t0 = time.perf_counter()
        self.detail_anim = {"kind": "panel_close", "start": _t0, "dur": 0.20,
                            "frame": bg, "panel": prev, "from": ui.SEARCH_PANEL_RECT, "to": ui.SEARCH_BTN_RECT,
                            "next": _t0 + self.ANIM_FRAME_SEC}
        self._step_detail_anim()

    def _step_detail_anim(self, now=None):
        a = self.detail_anim
        if not a:
            return
        if now is None:
            now = time.perf_counter()
        p = (now - a["start"]) / a["dur"]
        if p >= 1.0:
            self.detail_anim = None
            self._refresh()
            return
        if p < 0.0:
            p = 0.0
        _k = a["kind"]
        if _k in ("panel_open", "panel_close"):
            if _k == "panel_open":
                e = 1.0 - (1.0 - p) ** 3
            else:
                e = p * p
            fr, to = a["from"], a["to"]
            rx0 = int(round(fr[0] + (to[0] - fr[0]) * e))
            ry0 = int(round(fr[1] + (to[1] - fr[1]) * e))
            rx1 = int(round(fr[2] + (to[2] - fr[2]) * e))
            ry1 = int(round(fr[3] + (to[3] - fr[3]) * e))
            rx1 = max(rx0 + 2, rx1)
            ry1 = max(ry0 + 2, ry1)
            img = a["frame"].copy()
            sub = a["panel"].crop((rx0, ry0, rx1, ry1))
            img.alpha_composite(sub, (rx0, ry0))
            self._update_layered(img)
            return
        if a["kind"] == "open":
            e = 1.0 - (1.0 - p) ** 3
            dy = int(round((1.0 - e) * a["dist"]))
        else:
            e = p * p
            dy = int(round(e * a["dist"]))
        img = a["frame"].copy()
        x0, y0, _x1, _y1 = ui.DETAIL_RECT
        draw_y = y0 + dy
        vis_h = min(a["panel"].height, ui.CARD[3] - draw_y)   # 只在卡片范围内可见
        if vis_h > 0:
            img.alpha_composite(a["panel"].crop((0, 0, a["panel"].width, vis_h)), (x0, draw_y))
        self._update_layered(img)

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
        # 顶栏功能图标：米游社 / 设置（最小化按钮左边）
        if self._in(x, y, ui.TOP_MYS_RECT):
            return ("topicon", "miyoushe")
        if self._in(x, y, ui.TOP_SET_RECT):
            return ("topicon", "settings")
        # 内容页签条（可横向滚动；溢出时先命中左右滚动箭头）
        for _dir, _rect in self.r.tab_arrow_rects.items():
            if self._in(x, y, _rect):
                return ("tabscroll", _dir)
        for _key, _rect in self.r.tab_rects.items():
            if self._in(x, y, _rect):
                return ("tab", _key)
        if self._in(x, y, ui.TAB_STRIP_RECT):
            return ("tabstrip",)
        if self.page == "settings":
            if self.settings_view == "buildbar":
                for _hk, _hr in self.r.bbm_hit_rects:
                    if self._in(x, y, _hr):
                        return _hk
                return None
            if self._in(x, y, ui.BBM_OPEN_RECT):
                return ("bbm_open",)
            if self._in(x, y, ui.SET_UPD_BTN):
                return ("update_primary",)
            for _bk, _br in ui.MEMO_BUBBLE_RECTS.items():
                if self._in(x, y, _br):
                    return ("set_bubble", _bk)
            for _which in ("corner", "toggle"):
                if self._in(x, y, ui.HK_EDIT_RECTS[_which]):
                    return ("hk_edit", _which)
            for _k, _r in self.r.settings_toggle_rects.items():
                if self._in(x, y, _r):
                    return ("set_toggle", _k)
            return None
        if self.page == "miyoushe":
            for _name, _rect in self.r.mys_hit_rects.items():
                if self._in(x, y, _rect):
                    return ("mys", _name)
            return None
        if self.page == "neighbors" and self.selected_nid is not None:
            if self._in(x, y, ui.NBR_BACK_RECT):
                return ("nback",)
            for _sec, _idx, _rect in self.r.nbr_link_rects:
                if self._in(x, y, _rect):
                    return ("nbr_link", _sec, _idx)
            return None
        if self.page == "memo":
            if self._in(x, y, ui.MEMO_SLIDER_RECT) and self.memo.state == "idle":
                return ("memo_slider",)
            if self._in(x, y, ui.MEMO_TIME_RECT) and self.memo.state == "idle":
                return ("memo_time",)
            if self._in(x, y, ui.MEMO_START_RECT) and self.memo.state != "running" and self.memo.duration > 0:
                return ("memo_start",)
            if self._in(x, y, ui.MEMO_CANCEL_RECT) and self.memo.state in ("running", "done"):
                return ("memo_cancel",)
            if self._in(x, y, ui.MEMO_NOTE_RECT):
                return ("memo_note",)
            return None
        if self.page == "farm":
            for _hk, _hr in self.r.farm_hit_rects:
                if self._in(x, y, _hr):
                    return _hk
            return None
        if self.page == "starisles":
            if self.selected_isle is not None:
                if self._in(x, y, ui.ISLE_BACK_RECT):
                    return ("isle_back",)
                for _nm, _rr in self.r.isle_species_rects:
                    if self._in(x, y, _rr):
                        return ("isle_species", _nm)
                return None
            for _rk, _rr in self.r.isle_region_rects.items():
                if self._in(x, y, _rr):
                    return ("isle_region", _rk)
            if self._in(x, y, ui.ISLE_SEARCH_RECT):
                if self.query and not self.search.open and self._in(x, y, ui.ISLE_CLEAR_RECT):
                    return ("isle_clear",)
                return ("isle_search",)
            for _iid, _rect in self.r.isle_card_rects:
                if self._in(x, y, _rect):
                    return ("isle_card", _iid)
            return None
        if self.page == "wanxiang" and self.view != "search":
            if self.wx_selected is not None:
                if self._in(x, y, ui.WX_BACK_RECT):
                    return ("wx_back",)
                return None
            for _wk, _wr in self.r.wx_kind_rects.items():
                if self._in(x, y, _wr):
                    return ("wx_kind", _wk)
            if self._in(x, y, ui.SEARCH_BTN_RECT):
                return ("search_btn",)
            if self.wx.total_imported(self.wx_kind) > 0:
                for _wuid, _wrect in self.r.wx_card_rects:
                    if self._in(x, y, _wrect):
                        return ("wx_card", _wuid)
            return None
        if self.view == "search":
            for _hk, _hr in self.r.sp_chip_rects.items():
                if self._in(x, y, _hr):
                    return _hk
            if self._in(x, y, ui.SP_DONE_RECT):
                return ("sp_done",)
            if self._in(x, y, ui.SP_CLEAR_RECT):
                return ("sp_clear",)
            if self._in(x, y, ui.SEARCH_BTN_RECT):
                return ("sp_close",)
            if self._in(x, y, ui.SP_SEARCH_RECT):
                if self.query and not self.search.open and self._in(x, y, ui.SP_CLEAR_Q_RECT):
                    return ("sp_clearq",)
                return ("sp_search",)
            return None
        if self.view == "main" and self._in(x, y, ui.SEARCH_BTN_RECT):
            return ("search_btn",)
        if self.page == "creatures":
            if self._in(x, y, ui.SCAN_HELP_RECT):
                return ("scan_help",)
            if not self.scanning and self._in(x, y, ui.SCAN_RECT):
                return ("scan",)
            for cid, top, bottom in self.r.last_list_rows:
                if top <= y < bottom and 26 <= x <= 381:
                    if 346 <= x <= 378 and top + 10 <= y <= top + 44:
                        return ("ccheck", cid)
                    return ("row", cid)
            return None
        if self.page == "flowers":
            for fid, top, bottom in self.r.last_list_rows:
                if 26 <= x <= 381 and top <= y < bottom:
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
        if self._in(x, y, ui.SCAN_HELP_RECT):
            return ("scan_help",)
        if not self.scanning and self._in(x, y, ui.RSCAN_RECT):
            return ("scan",)
        for rid, top, bottom in self.r.last_list_rows:
            if top <= y < bottom and 26 <= x <= 381:
                if 346 <= x <= 378 and top + 10 <= y <= top + 44:
                    return ("check", rid)
                return ("row", rid)
        return None

    # ---- 农田记忆板动作
    def _farm_resize_draft(self, rows, cols):
        """调整新建田地的画布大小（1..20 行/列），保留左上对齐的已点亮格子，超出部分裁掉。"""
        rows = max(farm_store.MIN_DIM, min(farm_store.MAX_DIM, int(rows)))
        cols = max(farm_store.MIN_DIM, min(farm_store.MAX_DIM, int(cols)))
        old = self.farm_draft if isinstance(self.farm_draft, list) else []
        new = [[0] * cols for _ in range(rows)]
        for r in range(min(rows, len(old))):
            row = old[r]
            if isinstance(row, list):
                for c in range(min(cols, len(row))):
                    if row[c]:
                        new[r][c] = 1
        self.farm_draft = new

    def _farm_activate(self, hit):
        kind = hit[0]
        if kind != "ff_board_rename" and self.farm_name_box.open:
            self.farm_name_box.close()
        if kind == "ff_new":
            self.farm_view = "edit"
            self.farm_draft = farm_store.empty_shape()
            self.farm_board_id = None
            self.farm_msg = ""
            self.farm_del_arm = None
            self.farm_rename_id = None
            self.hover = None
            self._refresh()
            return
        if kind == "ff_back":
            if self.search.open:
                self.search.close()
            if self.farm_view == "picker":
                self.farm_view = "field"
                self.query = ""
                self.scroll = 0
            else:
                # 从编辑/种植返回列表；未确定的新田地草稿丢弃，已确定的田地在 FarmStore 里已保存
                self.farm_view = "list"
                self.farm_board_id = None
                self.farm_draft = None
                self.farm_msg = ""
                self.farm_rename_id = None
                self.query = ""
                self.scroll = 0
            self.hover = None
            self._refresh()
            return
        if kind == "ff_board":
            bid = hit[1]
            if self.farm.get(bid) is None:
                return
            self.farm_view = "field"
            self.farm_board_id = bid
            self.farm_brush = None
            self.farm_eraser = False
            self.farm_msg = ""
            self.farm_del_arm = None
            self.farm_rename_id = None
            self.scroll = 0
            self.hover = None
            self._refresh()
            return
        if kind == "ff_board_rename":
            bid = hit[1]
            if self.farm_view != "list":
                return
            idx = None
            for i, b in enumerate(self.farm.boards):
                if b.get("id") == bid:
                    idx = i
                    break
            if idx is None:
                return
            if self.farm_name_box.open:
                self.farm_name_box.close()
            self.farm_rename_id = bid
            self.farm_del_arm = None
            self.hover = None
            self._refresh()
            y = ui.FARM_LIST_Y0 + idx * (ui.FARM_LIST_CARD_H + ui.FARM_LIST_GAP) - self.scroll
            l, t, r, b = ui.farm_rename_edit_rect(y)
            fx, fy, _, _ = self._frame_rect()
            self.farm_name_box.open_with(str(self.farm.boards[idx].get("name") or ""),
                                         (int(round(fx + l)), int(round(fy + t)),
                                          int(round(r - l)), int(round(b - t))))
            if self.farm_name_box.edit:
                user32.SendMessageW(self.farm_name_box.edit, EM_SETLIMITTEXT, farm_store.NAME_MAX, 0)
            self.farm_name_box.select_all()
            self.farm_name_box.set_cue("输入田地名字，回车保存")
            return
        if kind == "ff_board_del":
            bid = hit[1]
            if self.farm_del_arm == bid:
                self.farm.remove_board(bid)
                self.farm_del_arm = None
            else:
                self.farm_del_arm = bid
            self.hover = None
            self._refresh()
            return
        if kind == "ff_clear":
            if self.farm_view == "edit":
                if isinstance(self.farm_draft, list) and self.farm_draft and isinstance(self.farm_draft[0], list):
                    _r = len(self.farm_draft)
                    _c = len(self.farm_draft[0])
                else:
                    _r = _c = farm_store.DEFAULT_DIM
                self.farm_draft = [[0] * _c for _ in range(_r)]
                self.farm_msg = ""
                self.hover = None
                self._refresh()
            return
        if kind in ("ff_rows_dec", "ff_rows_inc", "ff_cols_dec", "ff_cols_inc"):
            if self.farm_view != "edit" or not isinstance(self.farm_draft, list) or not self.farm_draft:
                return
            rows = len(self.farm_draft)
            cols = len(self.farm_draft[0]) if isinstance(self.farm_draft[0], list) else 0
            if kind == "ff_rows_dec":
                rows -= 1
            elif kind == "ff_rows_inc":
                rows += 1
            elif kind == "ff_cols_dec":
                cols -= 1
            else:
                cols += 1
            self._farm_resize_draft(rows, cols)
            self.farm_msg = ""
            self.hover = None
            self._refresh()
            return
        if kind == "ff_preset":
            if self.farm_view != "edit":
                return
            n = int(hit[1])
            self._farm_resize_draft(n, n)
            self.farm_msg = ""
            self.hover = None
            self._refresh()
            return
        if kind == "ff_done":
            if self.farm_view != "edit" or not self.farm_draft:
                return
            if not any(any(row) for row in self.farm_draft):
                return
            b = self.farm.add_board(self.farm_draft)
            if b is None:
                return
            self.farm_view = "field"
            self.farm_board_id = b["id"]
            self.farm_draft = None
            self.farm_brush = None
            self.farm_eraser = False
            self.farm_msg = ""
            self.farm_del_arm = None
            self.farm_rename_id = None
            self.scroll = 0
            self.hover = None
            self._refresh()
            return
        if kind == "ff_brush":
            self.farm_view = "picker"
            self.farm_cat = "all"
            self.query = ""
            self.scroll = 0
            self.farm_del_arm = None
            self._reload_items(reset_scroll=True)
            self.hover = None
            self._refresh()
            return
        if kind == "ff_eraser":
            self.farm_eraser = not self.farm_eraser
            self.farm_msg = ""
            self.hover = None
            self._refresh()
            return
        if kind == "ff_cat":
            if self.search.open:
                self.search.close()
            self.farm_cat = str(hit[1] or "all")
            self.query = ""
            self._reload_items(reset_scroll=True)
            self.hover = None
            self._refresh()
            return
        if kind == "ff_search":
            self._open_search()
            return
        if kind == "ff_search_clear":
            if self.search.open:
                self.search.close()
            self.query = ""
            self._reload_items(reset_scroll=True)
            self.hover = None
            self._refresh()
            return
        if kind == "ff_pick":
            uid = hit[1]
            if uid not in self.farm_catalog:
                return
            if self.search.open:
                self.search.close()
            self.farm_brush = uid
            self.farm_eraser = False
            self.farm_msg = ""
            self.farm_view = "field"
            self.query = ""
            self.farm_cat = "all"
            self.scroll = 0
            self.hover = None
            self._refresh()
            return
        if kind == "ff_cell":
            r, c = hit[1], hit[2]
            if self.farm_view == "edit":
                if (isinstance(self.farm_draft, list) and 0 <= r < len(self.farm_draft)
                        and 0 <= c < len(self.farm_draft[r])):
                    self.farm_draft[r][c] = 0 if self.farm_draft[r][c] else 1
                    self.farm_msg = ""
                    self.hover = None
                    self._refresh()
                return
            if self.farm_view != "field" or self.farm_board_id is None:
                return
            board = self.farm.get(self.farm_board_id)
            if board is None:
                return
            if not board["shape"][r][c]:
                return
            if self.farm_eraser:
                if self.farm.clear(self.farm_board_id, r, c):
                    self.farm_msg = ""
                else:
                    self.farm_msg = "这一格是空的"
            elif self.farm_brush:
                ok, msg = self.farm.place(self.farm_board_id, self.farm_brush, r, c)
                self.farm_msg = "" if ok else msg
            else:
                # 还没选作物就点田里格子：直接打开选择器
                self.farm_view = "picker"
                self.farm_cat = "all"
                self.query = ""
                self.scroll = 0
                self._reload_items(reset_scroll=True)
            self.hover = None
            self._refresh()
            return

    def _switch_page(self, target):
        """切换到指定页面（内容页签 / 顶栏米游社、设置图标共用）。返回是否真的切了页。"""
        if target == self.page:
            return False
        if self.page == "neighbors":
            self._neighbor_resume_nid = self.selected_nid
        if self.search.open:
            self.search.close()
        if self.time_box.open:
            self.time_box.close()
        if self.note_box.open:
            self.note_box.close()
        if self.bb_name_box.open:
            self.bb_name_box.close()
        if self.farm_name_box.open:
            self.farm_name_box.close()
        self.page = target
        self.view = "main"
        self.dropdown = None
        self.query = ""
        self.selected_id = None
        self.selected_cid = None
        self.selected_fid = None
        self.selected_nid = None
        self.selected_isle = None
        self.selected_isle_species = None
        self.wx_selected = None
        self._wx_detail_from_neighbor = None
        self.wxfilters = {}
        self.wx_filter_scroll = 0
        self.farm_view = "list"
        self.farm_board_id = None
        self.farm_draft = None
        self.farm_brush = None
        self.farm_eraser = False
        self.farm_msg = ""
        self.farm_cat = "all"
        self.farm_del_arm = None
        self.farm_rename_id = None
        self.settings_view = "main"
        self.bb_edit_id = None
        self.hover = None
        self._reload_items(reset_scroll=True)
        if target == "neighbors" and self._neighbor_resume_nid in self.ns.by_id:
            self.selected_nid = self._neighbor_resume_nid
        if any(k == target for k, _l in ui.CONTENT_TABS):
            self.tab_scroll = ui.tab_scroll_to_show(target, self.tab_scroll)
        else:
            self.tab_scroll = max(0.0, min(float(self.tab_scroll), float(ui.max_tab_scroll())))
        if target == "miyoushe" and self.mys.logged_in() and not self.mys_busy_refresh and not self.mys_busy_sign:
            self._mys_refresh_worker()
        return True

    def _open_neighbor_link(self, section, idx):
        """点击友邻喜恶词条：具体道具 → 万象详情；系列 → 万象筛选 / 搜索。"""
        if self.page != "neighbors" or self.selected_nid is None:
            return
        n = self.ns.by_id.get(self.selected_nid)
        if n is None:
            return
        entries = n.get(section) or []
        if not (0 <= idx < len(entries)):
            return
        target = neighbor_links.target_for(section, entries[idx])
        if not target:
            return
        nid = self.selected_nid
        self._switch_page("wanxiang")       # 离开友邻详情时会记住 _neighbor_resume_nid
        self.wx_kind = target["kind"]
        self.wx_sub = "all"
        self.query = str(target.get("query", "") or "")
        self.wxfilters = {k: set(v) for k, v in (target.get("filters") or {}).items()}
        self.wx_filter_scroll = 0
        self.wx_selected = target.get("uid")
        self._wx_list_scroll = 0
        self.scroll = 0
        self._wx_detail_from_neighbor = nid if self.wx_selected else None
        self.hover = None
        self._reload_items(reset_scroll=True)
        self._refresh()

    # ---- 动作
    def _activate(self, hit):
        kind = hit[0]
        if kind == "close":
            self.running = False
            return
        if kind == "collapse":
            if self.search.open:
                self.search.close()
            if self.time_box.open:
                self.time_box.close()
            if self.note_box.open:
                self.note_box.close()
            if self.bb_name_box.open:
                self.bb_name_box.close()
            if self.farm_name_box.open:
                self.farm_name_box.close()
            self.state = "collapsed"
            self.hover = None
            self.drag = None
            self._apply_state()
            self._update_bubble(time.time())
            return
        if kind == "expand":
            self.state = "expanded"
            self.hover = None
            if self.memo.state == "done" and self.page != "memo":
                self._switch_page("memo")
            self._apply_state()
            self._update_bubble(time.time())
            return
        # 点击详情以外的任何控件/按钮：先收起已展开的详情
        if kind not in ("row", "check", "ccheck", "isle_species") and self._detail_value() is not None:
            self.detail_anim = None
            self._set_detail_value(None)
            self._clamp_scroll()
            self._refresh()
        if kind in ("tab", "topicon"):
            target = hit[1]
            if target != self.page:
                self._switch_page(target)
                self._refresh()
            elif kind == "tab" and self.view == "search":
                self.hover = None
                self._begin_panel_close()
            return
        if kind == "tabscroll":
            step = ui.tab_width() + ui.TAB_GAP
            mx = float(ui.max_tab_scroll())
            self.tab_scroll = max(0.0, min(mx, self.tab_scroll + (step if hit[1] == "right" else -step)))
            self.hover = None
            self._refresh()
            return
        if isinstance(kind, str) and kind.startswith("ff_"):
            self._farm_activate(hit)
            return
        if kind == "bbm_open":
            if self.page != "settings":
                return
            self.settings_view = "buildbar"
            self.bb_edit_id = None
            self.scroll = 0
            self.hover = None
            self._refresh()
            return
        if kind == "bbm_back":
            if self.bb_name_box.open:
                self.bb_name_box.close()
            self.bb_edit_id = None
            self.settings_view = "main"
            self.scroll = 0
            self.hover = None
            self._refresh()
            return
        if kind == "bbm_name":
            uid = hit[1]
            if not any(u.get("id") == uid for u in self.buildbar.cache.unknowns):
                return
            self.bb_edit_id = uid
            self.hover = None
            self._refresh()
            x, y, _, _ = self._frame_rect()
            l, t, r, b = ui.BBM_EDIT_RECT
            self.bb_name_box.open_with("", (x + l, y + t, r - l, b - t))
            self.bb_name_box.set_cue("输入图标名字，回车保存")
            return
        if kind == "bbm_confirm":
            uid = hit[1]
            if self.bb_name_box.open:
                self.bb_name_box.close()
            try:
                self.buildbar.cache.confirm_unknown(uid)
            except Exception:
                _log_error()
            if self.bb_edit_id == uid:
                self.bb_edit_id = None
            self.hover = None
            self.scroll = min(self.scroll, self._max_scroll())
            self._refresh()
            return
        if kind == "bbm_del":
            uid = hit[1]
            try:
                self.buildbar.cache.remove_unknown(uid)
            except Exception:
                _log_error()
            if self.bb_edit_id == uid:
                self.bb_edit_id = None
            self.hover = None
            self.scroll = min(self.scroll, self._max_scroll())
            self._refresh()
            return
        if kind == "isle_region":
            if self.search.open:
                self.search.close()
            self.isle_region = hit[1]
            self.selected_isle = None
            self.selected_isle_species = None
            self.hover = None
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "isle_search":
            self._open_search()
            return
        if kind == "isle_clear":
            if self.search.open:
                self.search.close()
            self.query = ""
            self.hover = None
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "isle_card":
            self._isle_list_scroll = self.scroll
            self.selected_isle = hit[1]
            self.selected_isle_species = None
            self.scroll = 0
            if self.search.open:
                self.search.close()
            self.hover = None
            self._refresh()
            return
        if kind == "isle_back":
            self.selected_isle = None
            self.selected_isle_species = None
            self.hover = None
            self.scroll = max(0, min(self._isle_list_scroll, self._max_scroll()))
            self._refresh()
            return
        if kind == "isle_species":
            _nm = hit[1]
            if self._detail_value() == _nm:
                self._begin_detail_close()       # 再点同一个 → 向下滑回收起
            else:
                self._begin_detail_open(_nm)     # 首次 → 滑入；已展开 → 直接换词条
            return
        if kind == "wx_kind":
            if self.search.open:
                self.search.close()
            self.wx_kind = hit[1]
            self.wx_sub = "all"
            self.wx_selected = None
            self.query = ""
            self.wxfilters = {}
            self.wx_filter_scroll = 0
            self.hover = None
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "wx_sub":
            if self.search.open:
                self.search.close()
            self.wx_sub = hit[1]
            self.wx_selected = None
            self.hover = None
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "wx_search":
            self._open_search()
            return
        if kind == "wx_clear":
            if self.search.open:
                self.search.close()
            self.query = ""
            self.hover = None
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "wx_card":
            if self.wx.total_imported(self.wx_kind) <= 0:
                return
            self._wx_list_scroll = self.scroll
            if self.search.open:
                self.search.close()
            self.wx_selected = hit[1]
            self.scroll = 0
            self.hover = None
            self._refresh()
            return
        if kind == "wx_back":
            if self._wx_detail_from_neighbor is not None:
                # 从友邻词条直达的万象详情：返回友邻详情（而不是万象列表）
                _nid = self._wx_detail_from_neighbor
                self._wx_detail_from_neighbor = None
                self._neighbor_resume_nid = _nid
                self._switch_page("neighbors")
                self.hover = None
                self._refresh()
                return
            self.wx_selected = None
            self.hover = None
            self.scroll = max(0, min(self._wx_list_scroll, self._max_scroll()))
            self._refresh()
            return
        if kind == "memo_start":
            if self.memo.state != "running" and self.memo.start(time.time()):
                self.memo_hint = ""
                self._memo_last_rem = self.memo.remaining()
                self.hover = None
                self._refresh()
            return
        if kind == "memo_cancel":
            if self.memo.state in ("running", "done") and self.memo.cancel():
                self.memo_hint = ""
                self.hover = None
                self._update_bubble(time.time())
                self._refresh()
            return
        if kind == "memo_time":
            self._open_time_edit()
            return
        if kind == "memo_note":
            self._open_note_edit()
            return
        if kind == "mys":
            self._mys_action(hit[1])
            return
        if kind == "search_btn":
            if self.page == "wanxiang":
                self.wx_filter_scroll = 0
            self._begin_panel_open()
            return
        if kind in ("sp_done", "sp_close"):
            if self.search.open:
                self.search.close()
            self._begin_panel_close()
            return
        if kind == "sp_search":
            self._open_search()
            return
        if kind == "sp_clearq":
            self.query = ""
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "sp_clear":
            if self.page == "creatures":
                self.cfilters = self.cs.blank_filters()
            elif self.page == "flowers":
                self.ffilters = self.fs.blank_filters()
            elif self.page == "wanxiang":
                self.wxfilters = {}
                self.wx_filter_scroll = 0
            elif self.page == "recipes":
                self.store.owned = {}
                self.store.save_state()
            self.query = ""
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "sp_chip":
            _key, _val = hit[1], hit[2]
            if self.page == "flowers":
                _sel = self.ffilters.setdefault(_key, set())
            elif self.page == "creatures":
                _sel = self.cfilters.setdefault(_key, set())
            elif self.page == "wanxiang":
                _sel = self.wxfilters.setdefault(_key, set())
            else:
                return
            if _val in _sel:
                _sel.discard(_val)
            else:
                _sel.add(_val)
            self._reload_items(reset_scroll=True)
            self._refresh()
            return
        if kind == "sp_pick":
            name = hit[1]
            owned = self.store.owned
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
            self._reload_items(reset_scroll=False)
            self._refresh()
            return
        if kind == "sp_owned":
            if self.page == "recipes":
                if self.search.open:
                    self.search.close()
                self.view = "picker"
                self.hover = None
                self._refresh()
            return
        if kind == "scan":
            self._start_scan()
            return
        if kind == "scan_help":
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
        if kind == "set_bubble":
            self.memo.set_bubble_secs(10 if hit[1] == "10" else 0)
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
        if kind == "nbr_link":
            self._open_neighbor_link(hit[1], hit[2])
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
            if self._detail_value() == rid:
                self._begin_detail_close()      # 再点同一行 → 收起
            else:
                self._begin_detail_open(rid)    # 首次 → 滑出；已展开 → 直接换内容
            return

    # ---- 米游社（星球名片 / 手动签到） -------------------------------------
    @staticmethod
    def _mys_today():
        return time.strftime("%Y-%m-%d")

    def _mys_dot(self):
        """小红点：已登录、且今天还没有签到（含今天尚未核对过）。"""
        if not self.mys.logged_in():
            return False
        sign = self.mys.state.get("sign") or {}
        return not (sign.get("today") == self._mys_today() and sign.get("is_sign"))

    def _mys_view(self):
        v = self.mys.view()
        signed_today = bool(v["sign"].get("is_sign")) and v["sign"].get("today") == self._mys_today()
        if v["logged_in"]:
            phase = "main"
        elif self.mys_qr_status:
            phase = "qr"
        else:
            phase = "login"
        return {
            "logged_in": v["logged_in"], "phase": phase,
            "profile": v["profile"], "sign": v["sign"], "today_award": v["today_award"],
            "signed_today": signed_today,
            "busy_refresh": self.mys_busy_refresh, "busy_sign": self.mys_busy_sign,
            "notice": self.mys_notice or {}, "logout_armed": time.time() < self.mys_logout_arm_until,
            "qr_status": self.mys_qr_status or "", "qr_message": self.mys_qr_message,
            "qr_img": self.mys_qr_img, "qr_ticket": self.mys_qr_ticket or "",
            "dot": self._mys_dot(),
        }

    def _mys_post(self):
        try:
            if self.hwnd:
                user32.PostMessageW(self.hwnd, WM_MYS, 0, 0)
        except Exception:
            pass

    def _mys_action(self, name):
        if name == "login" or name == "refresh_qr":
            self._mys_begin_login()
        elif name == "cancel":
            self._mys_cancel_login()
        elif name == "refresh":
            if self.mys_busy_refresh or self.mys_busy_sign:
                return
            self.mys_notice = None
            self._mys_refresh_worker(manual=True)
            self._refresh()
        elif name == "sign":
            self._mys_sign_async()
        elif name == "logout":
            self._mys_logout_click()

    def _mys_begin_login(self):
        if self.mys_busy_sign or self.mys_busy_refresh:
            return
        self.mys_qr_gen += 1
        gen = self.mys_qr_gen
        self.mys_qr_status = "loading"
        self.mys_qr_message = "正在生成二维码…"
        self.mys_qr_img = None
        self.mys_qr_ticket = None
        self.mys_notice = None
        self.mys_logout_arm_until = 0.0
        self.hover = None
        self._refresh()

        def work():
            res = self.mys.create_qr()
            if gen != self.mys_qr_gen:
                return
            if not res.get("ok"):
                self.mys_qr_status = "error"
                self.mys_qr_message = res.get("message") or "生成二维码失败"
                self._mys_post()
                return
            try:
                qimg = self.mys.make_qr_image(res["url"])
            except Exception:
                qimg = None
            self.mys_qr_img = qimg
            self.mys_qr_ticket = res["ticket"]
            self.mys_qr_status = "waiting"
            self.mys_qr_message = "等待扫码…"
            self._mys_post()
            ticket = res["ticket"]
            t0 = time.time()
            last = None
            while time.time() - t0 < 170:
                if gen != self.mys_qr_gen:
                    return
                r = self.mys.poll_qr(ticket)
                if gen != self.mys_qr_gen:
                    return
                st = r.get("status")
                if st == "confirmed":
                    self.mys_qr_status = "confirmed"
                    self.mys_qr_message = r.get("message") or "登录成功"
                    self._mys_post()
                    ok = self.mys.adopt_qr_login(r)
                    if not ok:
                        self.mys_qr_status = "error"
                        self.mys_qr_message = "登录信息不完整，请重新扫码"
                        self._mys_post()
                        return
                    self.mys_notice = None
                    self._mys_refresh_worker()
                    self._mys_post()
                    return
                if st == "scanned":
                    if last != "scanned":
                        self.mys_qr_status = "scanned"
                        self.mys_qr_message = r.get("message") or "已扫码，请在手机上确认登录"
                        last = "scanned"
                        self._mys_post()
                elif st == "expired":
                    self.mys_qr_status = "expired"
                    self.mys_qr_message = "二维码已过期，请刷新"
                    self._mys_post()
                    return
                elif st == "error":
                    self.mys_qr_status = "error"
                    self.mys_qr_message = r.get("message") or "网络异常，请稍后重试"
                    self._mys_post()
                    return
                else:
                    if last != "waiting":
                        self.mys_qr_status = "waiting"
                        self.mys_qr_message = r.get("message") or "等待扫码…"
                        last = "waiting"
                        self._mys_post()
                time.sleep(1.5)
            if gen == self.mys_qr_gen and self.mys_qr_status in ("waiting", "scanned"):
                self.mys_qr_status = "expired"
                self.mys_qr_message = "二维码已过期，请刷新"
                self._mys_post()

        threading.Thread(target=work, daemon=True, name="mys-qr").start()

    def _mys_cancel_login(self):
        self.mys_qr_gen += 1
        self.mys_qr_status = None
        self.mys_qr_message = ""
        self.mys_qr_img = None
        self.mys_qr_ticket = None
        self.hover = None
        self._refresh()

    def _mys_logout_click(self):
        now = time.time()
        if now < self.mys_logout_arm_until:
            self.mys_logout_arm_until = 0.0
            self.mys.logout()
            self.mys_qr_gen += 1
            self.mys_qr_status = None
            self.mys_qr_message = ""
            self.mys_qr_img = None
            self.mys_qr_ticket = None
            self.mys_notice = {"kind": "info", "text": "已退出米游社账号"}
            self.hover = None
            self._refresh()
        else:
            self.mys_logout_arm_until = now + 3.0
            self._refresh()

    def _mys_refresh_worker(self, manual=False):
        if self.mys_busy_refresh:
            return
        self.mys_busy_refresh = True
        if manual:
            self.mys_notice = None

        def work():
            res = self.mys.refresh_all()
            self.mys_busy_refresh = False
            if res.get("ok"):
                if manual or not self.mys_notice:
                    self.mys_notice = None
            else:
                msg = res.get("message") or "刷新失败，请稍后重试"
                self.mys_notice = {"kind": "err", "text": msg}
                if res.get("need_login") or not self.mys.logged_in():
                    self.mys_qr_gen += 1
                    self.mys_qr_status = None
                    self.mys_qr_message = ""
                    self.mys_qr_img = None
                    self.mys_qr_ticket = None
            self._mys_post()

        threading.Thread(target=work, daemon=True, name="mys-refresh").start()

    def _mys_sign_async(self):
        if self.mys_busy_sign or self.mys_busy_refresh:
            return
        if not self.mys.logged_in():
            return
        v = self.mys.view()
        sign = v.get("sign") or {}
        if sign.get("today") == self._mys_today() and sign.get("is_sign"):
            return
        self.mys_busy_sign = True
        self.mys_notice = None
        self.hover = None
        self._refresh()

        def work():
            res = self.mys.sign_today()
            self.mys_busy_sign = False
            if res.get("ok"):
                self.mys_notice = {"kind": "ok", "text": res.get("message") or "签到成功"}
            elif res.get("need_login"):
                self.mys_notice = {"kind": "err", "text": res.get("message") or "登录已失效，请重新扫码登录"}
                self.mys_qr_gen += 1
                self.mys_qr_status = None
                self.mys_qr_img = None
                self.mys_qr_ticket = None
            else:
                self.mys_notice = {"kind": "err", "text": res.get("message") or "签到失败，请稍后再试"}
            self._mys_post()

        threading.Thread(target=work, daemon=True, name="mys-sign").start()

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
        self._update_bubble(time.time())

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

    # ---- 底部彩蛋：固定每 60 秒切换一条（不随详情收起/点按而变）
    def _tick_egg(self, now):
        if now < self._egg_next:
            return False
        steps = int((now - self._egg_next) // 60.0) + 1
        self.egg_idx = (self.egg_idx + steps) % max(1, len(ui.EASTER_EGGS))
        self._egg_next += steps * 60.0
        return True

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
            "hk_buildbar": "Ctrl + Alt + I",   # 识物热键固定，只显示不可改键
            "hk_capture": self.hk_capture or "",
            "hk_status": self.hk_status,
            "set_open": self.set_open or "",
            "memo_bubble": self.memo.bubble_secs,
            "egg": ui.EASTER_EGGS[self.egg_idx % max(1, len(ui.EASTER_EGGS))],
            "bb_unknown_count": len(self.buildbar.cache.unknowns),
        }

    def _post_update(self):
        try:
            user32.PostMessageW(self.hwnd, WM_UPDATE, 0, 0)
        except Exception:
            pass

    def _start_update_check(self, auto=False):
        if self.upd_status in ("checking", "downloading"):
            return
        self._upd_prev_status = self.upd_status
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
                # 静默重查失败时保留上次的显示状态（不在界面上凭空变成空白）
                self.upd_status = self._upd_prev_status if self._upd_prev_status in ("idle", "uptodate") else "idle"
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
        if self.page == "farm" and self.farm_view == "picker":
            l, t, r, b = ui.FARM_SEARCH_EDIT_RECT
            cue = "搜索鲜花 / 水果 / 蔬菜 / 谷物…"
        elif self.page == "starisles":
            l, t, r, b = ui.ISLE_SEARCH_EDIT_RECT
            cue = "搜索本区星屿 / 物种 / 道具…"
        elif self.page == "wanxiang":
            l, t, r, b = ui.SEARCH_EDIT_RECT
            cue = "搜索万象物品…"
        else:
            l, t, r, b = ui.SEARCH_EDIT_RECT
            cue = {"creatures": "搜索生物…", "flowers": "搜索鲜花…", "neighbors": "搜索友邻…"}.get(self.page, "搜索菜品…")
        self.search.open_with(self.query, (x + l, y + t, r - l, b - t))
        self.search.set_cue(cue)

    def on_search_text(self, text):
        if text == self.query:
            return
        self.query = text
        self._reload_items(reset_scroll=True)
        self._refresh()

    # ---- 备忘录：肥料筒计时 / 便签 / 到点气泡
    def _open_time_edit(self):
        if self.memo.state != "idle" or self.time_box.open:
            return
        x, y, _, _ = self._frame_rect()
        l, t, r, b = ui.MEMO_TIME_EDIT_RECT
        self.time_box.open_with(fmt_hms(self.memo.duration), (x + l, y + t, r - l, b - t))
        self.time_box.set_cue("HH:MM:SS")

    def _on_time_edit_done(self, text):
        secs, ok = parse_duration(text)
        if ok:
            self.memo.set_duration(secs)
            self.memo_hint = ""
        else:
            self.memo_hint = "格式：HH:MM 或 HH:MM:SS（最长 24:00:00）"
        self._memo_last_rem = self.memo.remaining()
        try:
            self._refresh()
        except Exception:
            _log_error()

    def _memo_slider_set(self, x):
        if self.memo.state != "idle":
            return
        x0, x1 = ui.MEMO_SLIDER_X0, ui.MEMO_SLIDER_X1
        frac = max(0.0, min(1.0, (x - x0) / float(x1 - x0)))
        secs = int(round(frac * MAX_SECONDS / 300.0)) * 300
        secs = max(0, min(MAX_SECONDS, secs))
        changed = (secs != self.memo.duration)
        if changed:
            self.memo.set_duration(secs)
        if changed or self.memo_hint:
            self.memo_hint = ""
            self._refresh()

    def _open_note_edit(self):
        if self.note_box.open:
            return
        x, y, _, _ = self._frame_rect()
        l, t, r, b = ui.MEMO_NOTE_EDIT_RECT
        self.note_box.open_with(self.memo.note, (x + l, y + t, r - l, b - t))

    def _on_note_done(self, text):
        self.memo.set_note(str(text or "").strip("\n"))
        try:
            self._refresh()
        except Exception:
            _log_error()

    def _memo_tick(self, now):
        became_done = self.memo.tick(now)
        if became_done:
            self.memo_hint = ""
            if self.state == "expanded":
                if self.page != "memo":
                    self._switch_page("memo")
                self.hover = None
                self._refresh()
        if self.memo.state == "running":
            rem = self.memo.remaining(now)
            if rem != self._memo_last_rem:
                self._memo_last_rem = rem
                if self.state == "expanded" and self.page == "memo" and not self.note_box.open and not self.time_box.open:
                    self._refresh()
        self._update_bubble(now)

    def _ensure_bubble_window(self):
        if self.bubble_hwnd:
            return
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._bubble_proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = BUBBLE_CLASS
        user32.RegisterClassW(ctypes.byref(wc))
        ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        self.bubble_hwnd = user32.CreateWindowExW(ex, BUBBLE_CLASS, "肥料筒计时提醒", WS_POPUP,
                                                  0, 0, 10, 10, None, None, hinst, None)

    def _bubble_wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_NCHITTEST:
                return HTTRANSPARENT
            if msg == WM_DESTROY:
                return 0
        except Exception:
            _log_error()
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _bubble_screen_pos(self, bw, bh, tail=None):
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        ix = 8 if self.corner == "tl" else sw - ui.COL_W - 8
        iy = 8
        tail = tail or ("left" if self.corner == "tl" else "right")
        tip_x, tip_y = ui.MEMO_BUBBLE_TIPS[tail]
        # 小尖尖指向图标底角下面一点：左尖对应左上角小助手，右尖对应右上角小助手
        if self.corner == "tl":
            target_x, target_y = ix + ui.COL_W, iy + ui.COL_H + 4
        else:
            target_x, target_y = ix, iy + ui.COL_H + 4
        bx, by = target_x - tip_x, target_y - tip_y
        bx = max(4, min(bx, max(4, sw - bw - 4)))
        by = max(4, min(by, max(4, sh - bh - 4)))
        return int(round(bx)), int(round(by))

    def _hide_bubble(self):
        if self.bubble_hwnd and self._bubble_visible:
            user32.ShowWindow(self.bubble_hwnd, 0)
        self._bubble_visible = False
        self._bubble_pos = None

    def _show_bubble(self, now):
        self._ensure_bubble_window()
        if not self.bubble_hwnd:
            return
        tail = "left" if self.corner == "tl" else "right"
        img = self.r.render_memo_bubble(tail)
        pos = self._bubble_screen_pos(img.width, img.height, tail)
        self._set_layered_window(self.bubble_hwnd, img, pos[0], pos[1])
        user32.ShowWindow(self.bubble_hwnd, SW_SHOWNOACTIVATE)
        self._bubble_visible = True
        self._bubble_pos = pos
        self._bubble_corner = self.corner

    def _update_bubble(self, now):
        if not self.bubble_hwnd:
            return
        cond = (self.memo.state == "done" and self.state == "collapsed")
        if not cond:
            if self._bubble_visible:
                self._hide_bubble()
            self._bubble_episode_done = False
            self._bubble_deadline = None
            return
        if self._bubble_visible:
            if self._bubble_deadline is not None and now >= self._bubble_deadline:
                self._hide_bubble()
                self._bubble_episode_done = True
                self._bubble_deadline = None
                return
            # 角位置切换时气泡跟着移到新的角，并换成对应方向的尖尖
            if self._bubble_corner != self.corner:
                self._show_bubble(now)
            return
        if self._bubble_episode_done:
            return
        self._bubble_deadline = (now + 10.0) if self.memo.bubble_secs == 10 else None
        self._show_bubble(now)

    # ---- 窗口消息
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_HOTKEY and wparam == HOTKEY_ID:
                self._toggle_corner()
                return 0
            if msg == WM_HOTKEY and wparam == HOTKEY_ID2:
                self._toggle_minimize()
                return 0
            if msg == WM_HOTKEY and wparam == buildbar.HK_TOGGLE_ID:
                try:
                    self.buildbar.toggle()
                except Exception:
                    _log_error()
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
            if msg == WM_MYS:
                self._refresh()
                return 0
            if msg == WM_MOUSEMOVE:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if self.memo_drag is not None:
                    self._memo_slider_set(x)
                    return 0
                if self.tab_drag is not None:
                    dx = x - self.tab_drag["x"]
                    if not self.tab_drag["moved"] and abs(dx) > 5:
                        self.tab_drag["moved"] = True
                    if self.tab_drag["moved"]:
                        mx = float(ui.max_tab_scroll())
                        ns = max(0.0, min(float(self.tab_drag["scroll0"]) - dx, mx))
                        if abs(ns - self.tab_scroll) > 0.01:
                            self.tab_scroll = ns
                            self._refresh()
                    return 0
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
                    if self.detail_anim is None:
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
                    if self.detail_anim is None:
                        self._refresh()
                return 0
            if msg == WM_MOUSEWHEEL:
                if self.state == "expanded" and (self.view == "main" or (self.page == "wanxiang" and self.view == "search")):
                    if self.farm_name_box.open:
                        self.farm_name_box.close()
                    delta = ctypes.c_short((wparam >> 16) & 0xFFFF).value
                    if self.page == "wanxiang" and self.view == "search":
                        mx = max(0, int(getattr(self.r, "wx_fpanel_max_scroll", 0) or 0))
                        ns = max(0, min(mx, int(round(self.wx_filter_scroll - (delta / 120.0) * 42.0))))
                        if ns != self.wx_filter_scroll:
                            self.wx_filter_scroll = ns
                            self._refresh()
                        return 0
                    if self.hover and self.hover[0] in ("tab", "tabstrip") and ui.max_tab_scroll() > 0:
                        mx = float(ui.max_tab_scroll())
                        ns = max(0.0, min(mx, self.tab_scroll - (delta / 120.0) * (ui.tab_width() + ui.TAB_GAP)))
                        if abs(ns - self.tab_scroll) > 0.01:
                            self.tab_scroll = ns
                            self._refresh()
                        return 0
                    if self.page == "starisles":
                        _step = (ui.ISLE_TILE_H + ui.ISLE_TILE_GY) if self.selected_isle is not None else (ui.ISLE_CARD_H + ui.ISLE_CARD_GY)
                    elif self.page == "wanxiang":
                        _step = ui.WX_CARD_H + ui.WX_CARD_GY
                    elif self.page == "farm":
                        _step = 100.0
                    elif self.page == "settings" and self.settings_view == "buildbar":
                        _step = ui.BBM_ROW_H + ui.BBM_ROW_GAP
                    else:
                        _step = ui.ROW_H
                    ns = self.scroll - (delta / 120.0) * _step
                    ns = max(0, min(int(round(ns)), self._max_scroll()))
                    if ns != self.scroll:
                        self.scroll = ns
                        self._refresh()
                return 0
            if msg == WM_LBUTTONDOWN:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if self.detail_anim is not None and self.detail_anim.get("kind") in ("panel_open", "panel_close"):
                    return 0
                if self.search.open:
                    self.search.close()
                if self.time_box.open:
                    self.time_box.close()
                if self.note_box.open:
                    self.note_box.close()
                if self.bb_name_box.open:
                    self.bb_name_box.close()
                if self.farm_name_box.open:
                    self.farm_name_box.close()
                hit = self._hit(x, y)
                if hit:
                    if hit[0] == "memo_slider":
                        self.memo_drag = {"x": x}
                        self._memo_slider_set(x)
                        user32.SetCapture(hwnd)
                    elif hit[0] in ("tab", "tabstrip") and ui.max_tab_scroll() > 0:
                        self.tab_drag = {"x": x, "scroll0": self.tab_scroll, "moved": False, "hit": hit}
                        user32.SetCapture(hwnd)
                    elif hit[0] in ("row", "check", "ff_pick"):
                        self.drag = {"hit": hit, "x": x, "y": y, "scroll0": self.scroll, "moved": False}
                        user32.SetCapture(hwnd)
                    elif hit[0] == "tabstrip":
                        pass
                    else:
                        self.press = hit
                elif self._detail_value() is not None and not self._in(x, y, ui.DETAIL_RECT):
                    # 点击了其他空白区域（不在详情面板内）→ 自动回收详情
                    self._begin_detail_close()
                return 0
            if msg == WM_LBUTTONUP:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if self.memo_drag is not None:
                    self.memo_drag = None
                    user32.ReleaseCapture()
                    return 0
                if self.tab_drag is not None:
                    td = self.tab_drag
                    self.tab_drag = None
                    user32.ReleaseCapture()
                    if not td["moved"]:
                        hit = self._hit(x, y)
                        if hit == td["hit"]:
                            self._activate(hit)
                    return 0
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
                if self.tab_drag is not None:
                    self.tab_drag = None
                if self.memo_drag is not None:
                    self.memo_drag = None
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
        self._ensure_bubble_window()
        if self.mys.logged_in():
            self._mys_refresh_worker()       # 启动时只读刷新一次（用于小白点/名片；不会签到）
        for _which, _id in HOTKEY_IDS.items():
            _hk = self.hotkeys[_which]
            if not user32.RegisterHotKey(self.hwnd, _id, _hk["mods"] | MOD_NOREPEAT, _hk["vk"]):
                try:
                    with open(os.path.join(HERE, "app_error.log"), "a", encoding="utf-8") as f:
                        f.write(time.strftime("%F %T ") + "RegisterHotKey(%s) failed: %s\n" % (_which, ctypes.get_last_error()))
                except Exception:
                    pass
        self._buildbar_hotkeys = []
        for _bid, _mods, _vk, _label in (
                (buildbar.HK_TOGGLE_ID, MOD_CONTROL | MOD_ALT, ord("I"), "buildbar toggle Ctrl+Alt+I"),):
            if user32.RegisterHotKey(self.hwnd, _bid, _mods | MOD_NOREPEAT, _vk):
                self._buildbar_hotkeys.append(_bid)
            else:
                try:
                    with open(os.path.join(HERE, "app_error.log"), "a", encoding="utf-8") as f:
                        f.write(time.strftime("%F %T ") + "RegisterHotKey(%s) failed: %s\n" % (_label, ctypes.get_last_error()))
                except Exception:
                    pass
        try:
            self.buildbar.prepare()
            self.buildbar.start()
        except Exception:
            _log_error()

        threading.Thread(target=self._update_check_worker, args=(True,), daemon=True).start()   # 启动后后台静默检查更新
        next_auto_update = time.time() + AUTO_UPDATE_INTERVAL
        msg = wintypes.MSG()
        while self.running:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            now = time.time()
            mono_now = time.perf_counter()
            if now >= next_auto_update:
                next_auto_update = now + AUTO_UPDATE_INTERVAL
                if self.upd_status in ("idle", "uptodate"):
                    self._start_update_check(auto=True)
            if self.detail_anim is not None and mono_now >= self.detail_anim.get("next", 0.0):
                _anim = self.detail_anim
                self._step_detail_anim(mono_now)
                if self.detail_anim is _anim:
                    _anim["next"] = mono_now + self.ANIM_FRAME_SEC
            if self.search.open and user32.GetForegroundWindow() != self.search.hwnd:
                self.search.close()
            if self.time_box.open and user32.GetForegroundWindow() != self.time_box.hwnd:
                self.time_box.close()
            if self.note_box.open and user32.GetForegroundWindow() != self.note_box.hwnd:
                self.note_box.close()
            if self.bb_name_box.open and user32.GetForegroundWindow() != self.bb_name_box.hwnd:
                self.bb_name_box.close()
            if self.farm_name_box.open and user32.GetForegroundWindow() != self.farm_name_box.hwnd:
                self.farm_name_box.close()
            if self.scan_toast is not None and not self.scanning and now > self.scan_toast_until:
                self.scan_toast = None
                self._refresh()
            if self._tick_egg(now) and self.state == "expanded":
                self._refresh()
            if (self.state == "expanded" and self.detail_anim is None and self._cur_frame is not None
                    and not self.search.open and not self.time_box.open and not self.note_box.open
                    and not self.bb_name_box.open and not self.farm_name_box.open
                    and mono_now >= self._mark_next):
                self._mark_next = mono_now + self.MARK_FRAME_SEC
                self._update_layered(self._cur_frame)
            try:
                self._memo_tick(now)
            except Exception:
                _log_error()
            if self.mys_logout_arm_until and now >= self.mys_logout_arm_until:
                self.mys_logout_arm_until = 0.0
                if self.page == "miyoushe":
                    self._refresh()
            if (now - self._last_top > 2.0 and not self.search.open and not self.time_box.open
                    and not self.note_box.open and not self.bb_name_box.open and not self.farm_name_box.open):
                user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0,
                                    SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
                self._last_top = now
            _anim = self.detail_anim
            if _anim is not None:
                _due = float(_anim.get("next", mono_now + self.ANIM_FRAME_SEC))
                while True:
                    _left = _due - time.perf_counter()
                    if _left <= 0:
                        break
                    if _left > 0.0015:
                        time.sleep(_left - 0.001)      # sleep 粗等，最后约 1ms 精等
                    else:
                        time.sleep(0)                  # 让出时间片，避免睡过头
            else:
                time.sleep(0.012)
        for _id in HOTKEY_IDS.values():
            user32.UnregisterHotKey(self.hwnd, _id)
        for _bid in getattr(self, "_buildbar_hotkeys", []):
            user32.UnregisterHotKey(self.hwnd, _bid)
        try:
            self.buildbar.stop()
        except Exception:
            pass
        if self.bubble_hwnd:
            user32.DestroyWindow(self.bubble_hwnd)
            self.bubble_hwnd = None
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
    save(r.render(page="flowers", items=allf, flower_filters={"family": {"百合", "雏菊"}, "tier": {"特级"}},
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
