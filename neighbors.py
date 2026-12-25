# -*- coding: utf-8 -*-
"""友邻图鉴数据：10 位公测友邻的立绘、身份、最爱礼物、喜欢/反感标签、讨厌物品。"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


class NeighborStore:
    def __init__(self):
        with open(os.path.join(HERE, "data", "neighbors.json"), encoding="utf-8") as f:
            data = json.load(f)
        self.meta = data.get("meta", {})
        self.neighbors = data.get("neighbors", [])
        self.by_id = {n["id"]: n for n in self.neighbors}

    def avatar_path(self, nid):
        return os.path.join(HERE, "data", self.by_id[nid]["avatar"])

    def standee_path(self, nid):
        return os.path.join(HERE, "data", self.by_id[nid]["standee"])

    def item_icon_path(self, key):
        return os.path.join(HERE, "data", "neighbor_items", str(key) + ".webp")

    def query(self, text=""):
        """按名字/身份/出身/标签/礼物名搜索。"""
        q = (text or "").strip().lower()
        if not q:
            return list(self.neighbors)
        out = []
        for n in self.neighbors:
            hay = [n.get("name_zh", ""), n.get("name_en", ""), n.get("title", ""), n.get("origin", ""), n.get("birthday", "")]
            for k in ("favorites", "likes", "dislikes", "hates"):
                for it in n.get(k, []):
                    hay += [it.get("zh", ""), it.get("en", ""), it.get("name_zh", ""), it.get("name_en", "")]
            if any(q in str(h).lower() for h in hay if h):
                out.append(n)
        return out
