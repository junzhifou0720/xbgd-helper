# -*- coding: utf-8 -*-
"""鲜花繁殖谱（14 花系 · 93 花色 · 51 条杂交配方：48 条已核验 + 3 条矮牵牛社区资料待实证）。

只做查询/筛选/搜索，不做已获取标记（按用户要求）。

v62 起鲜花记录从万象统一库（WanxiangStore）的 plant/花 条目派生，旧 data/flowers.json 不再读取；
v63 起鲜花图标也改用万象 plant 图标（旧 data/flower_icons 不再读取）。
"""
from __future__ import annotations

import os
import re

# (字段, 下拉栏标题) —— 顺序即界面上的排布顺序
FLOWER_FILTERS = [
    ("family", "花系"),
    ("type", "类型"),
    ("tier", "品阶"),
    ("region", "参考区域"),
    ("method", "繁殖方式"),
]

_FLOWER_OPTION_ORDER = {
    "family": ["百合", "雏菊", "月季", "向日葵", "帝王花", "朱顶红", "风铃草", "小丽花",
               "紫罗兰", "美人蕉", "大花马齿苋", "百子莲", "冰凌花", "矮牵牛"],
    "type": ["基础色", "杂交色"],
    "tier": ["普通", "优良", "珍稀", "特级"],
    "region": ["禾夏H83区星屿特产", "塔法T31区星屿特产", "禾夏", "塔法", "沐雪季星屿特产",
               "格连商店（缇卡任务后）", "杂交获得"],
    "method": ["异色杂交", "同色自交"],
}


class FlowerStore:
    def __init__(self, wx=None):
        if wx is None:
            from wanxiang import WanxiangStore
            wx = WanxiangStore()
        self.wx = wx
        raw = [x for x in wx.query("plant") if x.get("subcategory") == "花"]
        by_name = {x["name"]: x for x in raw}
        self.flowers = [self._from_wx(x, by_name) for x in raw]
        self.flowers.sort(key=lambda x: x["id"])
        self.by_id = {x["id"]: x for x in self.flowers}
        self.options = {k: list(_FLOWER_OPTION_ORDER.get(k, [])) for k, _ in FLOWER_FILTERS}
        self.total = len(self.flowers)
        self._icon_paths = {}
        for it in raw:
            p = wx.icon_path(it)
            if p and os.path.isfile(p):
                self._icon_paths[int((it.get("legacy") or {})["id"])] = p
        self._blob = {}
        for x in self.flowers:
            parts = [x.get("name_zh", ""), x.get("name_en", ""), x.get("family", ""), x.get("type", ""),
                     x.get("tier", ""), x.get("region", ""), x.get("method", ""), x.get("recipe", ""),
                     " ".join(x.get("parents_zh", []) or []), " ".join(x.get("parents_en", []) or []),
                     x.get("note", "")]
            self._blob[x["id"]] = " ".join(parts).lower()

    @staticmethod
    def _from_wx(it, by_name):
        """万象 plant(花) 条目 → 旧鲜花页使用的记录形状（杂交谱/筛选字段不变）。"""
        f = it.get("fields") or {}
        legacy = it.get("legacy") or {}
        name = it["name"]
        note = str(f.get("note", "") or "")
        m = re.search(r"花系：([^；]+)", note)
        family = m.group(1) if m else ""
        tier = str(f.get("tier", "") or "无")   # v67 起直接用统一品阶名（普通/无/优良/珍稀/特级）
        wx_type = str(f.get("type", "") or "")
        typ = {"基础花": "基础色", "杂交花": "杂交色"}.get(wx_type, wx_type)
        if typ == "杂交色":
            status = "社区资料（待实证）" if ("社区资料" in note or "待实证" in note) else "已核验"
        else:
            status = "无需杂交（基础亲本）"
        row = {
            "id": int(legacy["id"]),
            "family": family,
            "name_zh": name,
            "name_en": it.get("name_en", ""),
            "type": typ,
            "status": status,
            "tier": tier,
            "region": f.get("origin", ""),
            "note": legacy.get("note", ""),
            "method": "",
        }
        if typ == "杂交色":
            m = re.search(r"杂交配方：(.+?) \+ (.+?)（([^；]+)；档位.+?）", note)
            parents = [m.group(1), m.group(2)] if m else []
            method = m.group(3) if m else ""
            row["parents_zh"] = parents
            row["parents_en"] = [by_name[p].get("name_en", "") for p in parents]
            row["recipe"] = "%s + %s → %s" % (parents[0], parents[1], name) if parents else ""
            row["notes48"] = legacy.get("notes48", "")
            row["parent_ids"] = [int((by_name[p].get("legacy") or {}).get("id", 0)) for p in parents]
            row["method"] = method
        return row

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
