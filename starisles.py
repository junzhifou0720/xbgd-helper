# -*- coding: utf-8 -*-
"""星屿数据：3 个地区 × 12 座可采集星屿，以及每座岛的动物 / 植物 / 矿物 / 其他物品清单。

数据来源：data/star_isles.json（由《星布谷地_星屿动植物图鉴.xlsx》整理，仅 36 座可采集星屿；
9 座邂逅星屿不计入）。本模块只读，不做任何分类筛选。
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "data", "star_isles.json")
IMAGE_DIR = os.path.join(HERE, "data", "star_images")
CATEGORY_KEYS = ("fish", "insects", "coastal", "plants", "minerals", "items")


class StarStore:
    def __init__(self, path=DATA_PATH):
        self.path = path
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        self.meta = d.get("meta") or {}
        self.regions = list(d.get("regions") or [])
        self.isles = list(d.get("isles") or [])
        self.region_by_key = {r["key"]: r for r in self.regions}
        self.by_id = {x["id"]: x for x in self.isles}
        self.by_region = {r["key"]: [] for r in self.regions}
        for x in self.isles:
            self.by_region.setdefault(x["region"], []).append(x)
        # 预先展开每座岛的所有可搜索名字（岛名本身 + 6 类条目名）
        self._all_names = {}
        for x in self.isles:
            names = []
            for k in CATEGORY_KEYS:
                names.extend(x.get(k) or [])
            self._all_names[x["id"]] = names
        # 图片索引：文件名格式 "{id}_{名字}.webp"（202 张：36 岛屿图 + 121 动物 + 40 植物 + 4 矿物 + 1 贝壳）
        self.images = {}
        if os.path.isdir(IMAGE_DIR):
            for root, _dirs, files in os.walk(IMAGE_DIR):
                for fn in sorted(files):
                    if not fn.lower().endswith((".webp", ".png", ".jpg", ".jpeg")):
                        continue
                    stem = os.path.splitext(fn)[0]
                    if "_" in stem:
                        _id, nm = stem.split("_", 1)
                        self.images[nm] = os.path.join(root, fn)

    def names_of(self, isle):
        """一座星屿的全部可搜索名字（不含岛名）。"""
        return list(self._all_names.get(isle.get("id"), []))

    def image_path(self, name):
        """按名字取图片本地绝对路径；找不到返回 None。"""
        return self.images.get(name)

    def query(self, region, text=""):
        """按当前地区过滤星屿；text 匹配 岛名 或 任一可获得的物种/植物/矿物/道具名（子串、不区分大小写）。"""
        items = list(self.by_region.get(region, []))
        q = (text or "").strip().lower()
        if not q:
            return items
        out = []
        for x in items:
            if q in x["name"].lower() or any(q in nm.lower() for nm in self.names_of(x)):
                out.append(x)
        return out

    def island_total(self, isle):
        """(生物数, 植物数, 矿物数, 其他物品数)"""
        return (len(isle.get("fish") or []) + len(isle.get("insects") or []) + len(isle.get("coastal") or []),
                len(isle.get("plants") or []), len(isle.get("minerals") or []), len(isle.get("items") or []))
