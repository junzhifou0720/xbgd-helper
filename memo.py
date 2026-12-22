# -*- coding: utf-8 -*-
"""备忘录：单个「肥料筒计时」（最长 24 小时）+ 一条便签 + 到点气泡时长设置。

状态持久化在项目目录 memo.json（个人数据，不进发布包）：
  state: idle | running | done
  duration: 设定时长（秒，0..86400），默认 3600
  end_at: 运行时的结束时间戳（time.time()）
  note: 便签文本（最多 300 字）
  bubble_secs: 0 = 一直显示到点气泡；10 = 只显示 10 秒
"""
from __future__ import annotations

import json
import math
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MEMO_PATH = os.path.join(HERE, "memo.json")
MAX_SECONDS = 24 * 3600            # 24 小时
DEFAULT_DURATION = 3600            # 默认 1 小时
MAX_NOTE_CHARS = 300
STATES = ("idle", "running", "done")


def clamp_seconds(sec):
    try:
        sec = int(round(float(sec)))
    except Exception:
        sec = 0
    return max(0, min(MAX_SECONDS, sec))


def fmt_hms(sec):
    sec = max(0, int(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return "%02d:%02d:%02d" % (h, m, s)


def parse_duration(text):
    """解析用户输入的精确时间：接受 'HH:MM'、'HH:MM:SS'（也接受中文冒号），或纯数字小时。
    返回 (秒数, ok)。格式/范围不合法返回 (None, False)；超过 24:00:00 也判不合法。"""
    s = (text or "").strip().replace("：", ":").replace(" ", "")
    if not s:
        return None, False
    if ":" not in s:
        if not s.isdigit():
            return None, False
        hours = int(s)
        if hours > 24:
            return None, False
        return hours * 3600, True
    parts = s.split(":")
    if len(parts) not in (2, 3) or any((not p.isdigit()) for p in parts):
        return None, False
    nums = [int(p) for p in parts]
    h, m = nums[0], nums[1]
    sec = nums[2] if len(parts) == 3 else 0
    if len(parts) == 2 and len(parts[1]) > 2:
        return None, False
    if m >= 60 or sec >= 60 or h > 24:
        return None, False
    total = h * 3600 + m * 60 + sec
    if total > MAX_SECONDS:
        return None, False
    return total, True


class MemoStore:
    def __init__(self, path=MEMO_PATH):
        self.path = path
        self.state = "idle"
        self.duration = DEFAULT_DURATION
        self.end_at = None
        self.note = ""
        self.bubble_secs = 0
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            if not isinstance(d, dict):
                return
        except Exception:
            return
        st = str(d.get("state", "idle"))
        if st not in STATES:
            st = "idle"
        dur = clamp_seconds(d.get("duration", DEFAULT_DURATION))
        end_at = d.get("end_at")
        try:
            end_at = float(end_at) if end_at is not None else None
        except Exception:
            end_at = None
        if st == "running" and not end_at:
            st = "idle"
        if st == "idle":
            end_at = None
        note = str(d.get("note", "") or "")[:MAX_NOTE_CHARS]
        bubble = 0 if int(d.get("bubble_secs", 0) or 0) == 0 else 10
        self.state, self.duration, self.end_at, self.note, self.bubble_secs = st, dur, end_at, note, bubble

    def save(self):
        d = {"state": self.state, "duration": self.duration, "end_at": self.end_at,
             "note": self.note, "bubble_secs": self.bubble_secs}
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
                f.write("\n")
            os.replace(tmp, self.path)
        except Exception:
            pass

    # ------------------------------------------------------------- 查询 ----
    def remaining(self, now=None):
        if self.state == "running" and self.end_at is not None:
            now = time.time() if now is None else now
            return max(0, int(math.ceil(self.end_at - now)))
        if self.state == "done":
            return 0
        return int(self.duration)

    def progress(self, now=None):
        """0..1：idle 为设定时长占 24h 的比例；running 为已流逝比例；done 为 1。"""
        if self.state == "done":
            return 1.0
        if self.state == "running" and self.end_at is not None:
            now = time.time() if now is None else now
            total = max(1, int(self.duration))
            rem = max(0.0, self.end_at - now)
            return max(0.0, min(1.0, 1.0 - rem / total))
        return max(0.0, min(1.0, float(self.duration) / MAX_SECONDS))

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        return {"state": self.state, "duration": int(self.duration), "remaining": self.remaining(now),
                "end_at": self.end_at, "progress": self.progress(now), "note": self.note,
                "bubble_secs": self.bubble_secs}

    # ------------------------------------------------------------- 修改 ----
    def set_duration(self, sec):
        """只在 idle 时可改设定时长。"""
        if self.state != "idle":
            return False
        self.duration = clamp_seconds(sec)
        self.save()
        return True

    def start(self, now=None):
        if self.state == "running":
            return False
        if self.duration <= 0:
            return False
        now = time.time() if now is None else now
        self.state = "running"
        self.end_at = now + self.duration
        self.save()
        return True

    def cancel(self):
        if self.state == "idle":
            return False
        self.state = "idle"
        self.end_at = None
        self.save()
        return True

    def tick(self, now=None):
        """到点返回 True（状态 running→done），并立即落盘。"""
        if self.state == "running" and self.end_at is not None:
            now = time.time() if now is None else now
            if now >= self.end_at:
                self.state = "done"
                self.save()
                return True
        return False

    def set_note(self, text):
        self.note = str(text or "").replace("\r\n", "\n").replace("\r", "\n")[:MAX_NOTE_CHARS]
        self.save()
        return self.note

    def set_bubble_secs(self, secs):
        self.bubble_secs = 0 if int(secs or 0) == 0 else 10
        self.save()
        return self.bubble_secs
