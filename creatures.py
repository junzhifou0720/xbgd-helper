# -*- coding: utf-8 -*-
"""生物图鉴数据与筛选（317 种：鱼类 / 昆虫 / 海岸生物）。

- 6 个筛选维度均可多选：同一维度内是「或」，不同维度之间是「与」。
- obtained（已获取）集合持久化在 state.json 的 "obtained" 字段。
- v62 起生物记录与图标均从万象统一库（WanxiangStore）的 creature 条目投影，旧 data/creatures.json 不再读取。
"""
from __future__ import annotations

import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "state.json")

# (字段, 下拉栏标题) —— 顺序即界面上的排布顺序
CREATURE_FILTERS = [
    ("category", "类别"),
    ("region", "地区"),
    ("habitat", "栖息地"),
    ("season", "季节"),
    ("time", "时段"),
    ("weather", "天气"),
]


class CreatureStore:
    def __init__(self, wx=None):
        if wx is None:
            from wanxiang import WanxiangStore
            wx = WanxiangStore()
        self.wx = wx
        self.creatures = [self._from_wx(it) for it in wx.query("creature")]
        self.creatures.sort(key=lambda c: c["id"])
        self.by_id = {c["id"]: c for c in self.creatures}
        keys = {k for k, _ in CREATURE_FILTERS}
        self.options = {g["key"]: list(g["options"]) for g in wx.filter_groups("creature")
                        if g["key"] in keys}
        self.total = len(self.creatures)
        self.obtained = set()
        self._icon_paths = {}
        for it in wx.query("creature"):
            p = wx.icon_path(it)
            if p and os.path.isfile(p):
                self._icon_paths[int(it["order"])] = p
        self._blob = {}
        for c in self.creatures:
            parts = [c.get("name_zh", ""), c.get("name_en", ""), c.get("category", ""),
                     c.get("region", ""), c.get("habitat", ""), c.get("season", ""),
                     c.get("time", ""), c.get("weather", ""), c.get("tool", ""), c.get("verify", "")]
            self._blob[c["id"]] = " ".join(parts).lower()
        self.load_state()

    @staticmethod
    def _from_wx(it):
        """万象 creature 条目 → 旧图鉴页使用的记录形状（显示/筛选字段不变）。"""
        f = it.get("fields") or {}
        legacy = it.get("legacy") or {}
        # 万象 origin 带括号补充（如「所有地区（任意星球）」）；旧页地区只取主值
        region = re.sub(r"[（(].*?[）)]", "", str(f.get("origin", "") or "")).strip()
        c = {
            "id": int(it["order"]),
            "category": it.get("subcategory", ""),
            "name_en": it.get("name_en", ""),
            "name_zh": it["name"],
            "conf": legacy.get("conf", ""),
            "region": region,
            "habitat": f.get("habitat", ""),
            "season": f.get("season", ""),
            "time": f.get("time", ""),
            "weather": f.get("weather", ""),
            "tool": f.get("tool", ""),
            "verify": legacy.get("verify", ""),
        }
        if legacy.get("zh_note"):
            c["zh_note"] = legacy["zh_note"]
        return c

    # ------------------------------------------------------------ 状态 ----
    @staticmethod
    def blank_filters():
        return {k: set() for k, _ in CREATURE_FILTERS}

    def load_state(self):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                st = json.load(f)
            self.obtained = {int(x) for x in st.get("obtained", []) if int(x) in self.by_id}
        except Exception:
            self.obtained = set()

    def save_state(self):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                st = json.load(f)
            if not isinstance(st, dict):
                st = {}
        except Exception:
            st = {}
        st["obtained"] = sorted(self.obtained)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)

    # ------------------------------------------------------------ 图标 ----
    def icon_path(self, cid):
        return self._icon_paths.get(cid)

    # ------------------------------------------------------------ 查询 ----
    @staticmethod
    def _season_ok(val, sel):
        """选 春/夏/秋/冬 → 该季节 + 全年；选 全年 → 只显示全年。支持同维多选（OR）。"""
        tokens = set(str(val or "").split("、"))
        for s in sel:
            if s == "全年":
                if "全年" in tokens:
                    return True
            else:
                if "全年" in tokens or s in tokens:
                    return True
        return False

    @staticmethod
    def _time_ok(val, sel):
        """选 白天/夜晚 → 该时段 + 全天；选 全天 → 只显示全天。"""
        for s in sel:
            if s == "全天":
                if val == "全天":
                    return True
            else:
                if val == s or val == "全天":
                    return True
        return False

    @staticmethod
    def _weather_ok(val, sel):
        """选 雨天/雪天 → 该天气 + 任意天气；选 任意天气 → 只显示任意天气。"""
        for s in sel:
            if s == "任意天气":
                if val == "任意天气":
                    return True
            else:
                if val == s or val == "任意天气":
                    return True
        return False

    def query(self, text, filters, obtained=None):
        """多选筛选：各维度内 OR，维度间 AND；未获取的排前面，已获取的排后面。
        季节 / 时段 / 天气按「玩家当前所处条件」匹配：选具体值时包含对应的全年/全天/任意天气，
        选 全年/全天/任意天气 时只显示该值本身。"""
        q = (text or "").strip().lower()
        filters = filters or {}
        obtained = obtained or set()
        out = []
        for c in self.creatures:
            ok = True
            for k, _ in CREATURE_FILTERS:
                sel = filters.get(k)
                if sel:
                    val = c.get(k, "")
                    if k == "season":
                        good = self._season_ok(val, sel)
                    elif k == "time":
                        good = self._time_ok(val, sel)
                    elif k == "weather":
                        good = self._weather_ok(val, sel)
                    else:
                        good = val in sel
                    if not good:
                        ok = False
                        break
            if not ok:
                continue
            if q and q not in self._blob[c["id"]]:
                continue
            out.append(c)
        out.sort(key=lambda c: (1 if c["id"] in obtained else 0, c["id"]))
        return out
