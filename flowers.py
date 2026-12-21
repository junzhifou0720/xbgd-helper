# -*- coding: utf-8 -*-
"""鲜花繁殖谱（13 花系 · 87 花色 · 48 条已核验杂交配方）。

只做查询/筛选/搜索，不做已获取标记（按用户要求）。
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "data", "flowers.json")
ICON_DIR = os.path.join(HERE, "data", "flower_icons")

# (字段, 下拉栏标题) —— 顺序即界面上的排布顺序
FLOWER_FILTERS = [
    ("family", "花系"),
    ("type", "类型"),
    ("tier", "档位"),
    ("region", "参考区域"),
    ("method", "繁殖方式"),
]


class FlowerStore:
    def __init__(self, path=DATA_PATH):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.flowers = data["flowers"]
        self.by_id = {x["id"]: x for x in self.flowers}
        self.options = data["options"]
        self.total = len(self.flowers)
        self._icon_paths = {}
        try:
            for fn in os.listdir(ICON_DIR):
                if fn.lower().endswith(".png") and fn[:3].isdigit():
                    self._icon_paths[int(fn[:3])] = os.path.join(ICON_DIR, fn)
        except Exception:
            pass
        self._blob = {}
        for x in self.flowers:
            parts = [x.get("name_zh", ""), x.get("name_en", ""), x.get("family", ""), x.get("type", ""),
                     x.get("tier", ""), x.get("region", ""), x.get("method", ""), x.get("recipe", ""),
                     " ".join(x.get("parents_zh", []) or []), " ".join(x.get("parents_en", []) or []),
                     x.get("note", "")]
            self._blob[x["id"]] = " ".join(parts).lower()

    # ------------------------------------------------------------ 筛选 ----
    @staticmethod
    def blank_filters():
        return {k: set() for k, _ in FLOWER_FILTERS}

    # ------------------------------------------------------------ 图标 ----
    def icon_path(self, fid):
        return self._icon_paths.get(fid)

    # ------------------------------------------------------------ 查询 ----
    def query(self, text, filters):
        """多选筛选：维度内 OR，维度间 AND；结果按编号排序。"""
        q = (text or "").strip().lower()
        filters = filters or {}
        out = []
        for x in self.flowers:
            ok = True
            for k, _ in FLOWER_FILTERS:
                sel = filters.get(k)
                if sel and x.get(k) not in sel:
                    ok = False
                    break
            if not ok:
                continue
            if q and q not in self._blob[x["id"]]:
                continue
            out.append(x)
        out.sort(key=lambda x: x["id"])
        return out

    def children_of(self, fid):
        """这朵花作为亲本，可以繁殖出哪些花（已核验配方）。返回 [{child, partner, method, id}]。
        partner 为 None 表示同色自交（亲本是它自己）。"""
        out = []
        for x in self.flowers:
            pids = x.get("parent_ids") or []
            if fid not in pids:
                continue
            if len(pids) >= 2 and pids[0] == pids[1]:
                partner = None
            else:
                other = None
                for p in pids:
                    if p != fid:
                        other = p
                        break
                partner = self.by_id[other]["name_zh"] if other in self.by_id else None
            out.append({"id": x["id"], "child": x["name_zh"], "partner": partner,
                        "method": x.get("method", ""), "type": x.get("type", "")})
        out.sort(key=lambda c: c["id"])
        return out
