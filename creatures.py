# -*- coding: utf-8 -*-
"""生物图鉴数据与筛选（317 种：鱼类 / 昆虫 / 海岸生物）。

- 6 个筛选维度均可多选：同一维度内是「或」，不同维度之间是「与」。
- obtained（已获取）集合持久化在 state.json 的 "obtained" 字段。
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "data", "creatures.json")
ICON_DIR = os.path.join(HERE, "data", "creature_icons")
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
    def __init__(self, path=DATA_PATH):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.creatures = data["creatures"]
        self.by_id = {c["id"]: c for c in self.creatures}
        self.options = data["options"]
        self.total = len(self.creatures)
        self.obtained = set()
        self._icon_paths = {}
        try:
            for fn in os.listdir(ICON_DIR):
                if fn.lower().endswith(".png") and fn[:3].isdigit():
                    self._icon_paths[int(fn[:3])] = os.path.join(ICON_DIR, fn)
        except Exception:
            pass
        self._blob = {}
        for c in self.creatures:
            parts = [c.get("name_zh", ""), c.get("name_en", ""), c.get("category", ""),
                     c.get("region", ""), c.get("habitat", ""), c.get("season", ""),
                     c.get("time", ""), c.get("weather", ""), c.get("tool", ""), c.get("verify", "")]
            self._blob[c["id"]] = " ".join(parts).lower()
        self.load_state()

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
    def query(self, text, filters, obtained=None):
        """多选筛选：各维度内 OR，维度间 AND；未获取的排前面，已获取的排后面。"""
        q = (text or "").strip().lower()
        filters = filters or {}
        obtained = obtained or set()
        out = []
        for c in self.creatures:
            ok = True
            for k, _ in CREATURE_FILTERS:
                sel = filters.get(k)
                if sel and c.get(k) not in sel:
                    ok = False
                    break
            if not ok:
                continue
            if q and q not in self._blob[c["id"]]:
                continue
            out.append(c)
        out.sort(key=lambda c: (1 if c["id"] in obtained else 0, c["id"]))
        return out
