# -*- coding: utf-8 -*-
"""菜谱数据、配料/品质匹配与状态持久化（不依赖 GUI）。"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")
RECIPES_PATH = os.path.join(DATA_DIR, "recipes.json")
ICON_DIR = os.path.join(DATA_DIR, "icons")
STATE_PATH = os.path.join(HERE, "state.json")

# ---------------------------------------------------------------- 品质 --------
QUALITY_ORDER = ("普通", "紫", "金")
QUALITY_RANK = {"普通": 0, "无": 0, "紫": 1, "金": 2}

# ---------------------------------------------------------------- 可选配料（按组排列，显示顺序即此顺序）
PICK_GROUPS = [
    ("谷物", ["稻米", "小麦", "玉米"]),
    ("水果", ["苹果", "牛油果", "蓝莓", "仙人掌果", "火龙果", "芒果", "甜瓜", "百香果", "菠萝", "李子", "草莓"]),
    ("蔬菜", ["竹笋", "卷心菜", "胡萝卜", "黄瓜", "茄子", "大蒜", "辣椒", "土豆", "番茄"]),
    ("蘑菇", ["金针菇", "杏鲍菇", "平菇", "香菇"]),
    ("鲜花", ["鲜花"]),
    ("肉蛋奶", ["肉", "蛋", "奶"]),
    ("水产", ["淡水鱼", "海鱼", "虾", "龙虾", "蟹", "贝类", "海胆", "海星"]),
]
ALL_PICK = [n for _, names in PICK_GROUPS for n in names]

_FRUITS = ["苹果", "牛油果", "蓝莓", "仙人掌果", "火龙果", "芒果", "甜瓜", "百香果", "菠萝", "李子", "草莓"]
_VEG = ["竹笋", "卷心菜", "胡萝卜", "黄瓜", "茄子", "大蒜", "辣椒", "土豆", "番茄"]
_MUSH = ["金针菇", "杏鲍菇", "平菇", "香菇"]
_GRAINS = ["稻米", "小麦", "玉米"]
_SEAFOOD = ["虾", "龙虾", "蟹", "贝类", "海胆", "海星"]

_PLANT = set(_GRAINS) | set(_FRUITS) | set(_VEG) | set(_MUSH) | {"鲜花"}
_ANIMAL = set(_SEAFOOD) | {"肉", "淡水鱼", "海鱼"}

# 配方里的“类别/泛称”都可由哪些可选配料满足
REQ_MEMBERS = {
    "谷物": set(_GRAINS),
    "水果": set(_FRUITS),
    "绿色水果": {"甜瓜"},
    "黄色水果": {"菠萝", "芒果"},
    "红色水果": {"苹果", "草莓", "火龙果", "李子"},
    "蓝色水果": {"蓝莓"},
    "树生水果": {"牛油果", "苹果", "仙人掌果", "芒果", "李子"},
    "蔬菜": set(_VEG) | set(_MUSH),
    "蘑菇": set(_MUSH),
    "绿色蔬菜": {"卷心菜", "黄瓜", "竹笋"},
    "红色蔬菜": {"辣椒", "番茄"},
    "黄色蔬菜": {"胡萝卜", "大蒜", "土豆"},
    "鱼": {"淡水鱼", "海鱼"},
    "海鲜": set(_SEAFOOD),
    "淡水鱼": {"淡水鱼"},
    "海鱼": {"海鱼"},
    "虾": {"虾"},
    "龙虾": {"龙虾"},
    "蟹": {"蟹"},
    "贝类": {"贝类"},
    "海胆": {"海胆"},
}

# ---------------------------------------------------------------- 搜索用的归类/别名 ----
# 配方里写的是泛称时，具体食材也能匹配；反过来搜泛指也应找到具体作物的菜。
_CATEGORY_MEMBERS = dict(REQ_MEMBERS)
_CATEGORY_MEMBERS.update({
    "素菜/荤菜": set(_PLANT) | set(_ANIMAL),
    "荤菜": set(_ANIMAL),
    "水果/鲜花": set(_FRUITS) | {"鲜花"},
})
_ITEM_CATEGORIES = {}
for _cat, _members in _CATEGORY_MEMBERS.items():
    for _m in _members:
        _ITEM_CATEGORIES.setdefault(_m, set()).add(_cat)

# 口语/别名 → 数据里用的名字（互查）
_ALIAS_GROUPS = [
    {"谷物", "谷类"},
    {"树生水果", "树果"},
    {"稻米", "水稻"},
    {"蘑菇", "菇类", "菌类"},
    {"土豆", "马铃薯"},
    {"番茄", "西红柿"},
    {"卷心菜", "包菜", "圆白菜"},
]
_ALIAS_MAP = {}
for _grp in _ALIAS_GROUPS:
    for _w in _grp:
        _ALIAS_MAP.setdefault(_w, set()).update(_grp)


class RecipeStore:
    def __init__(self, path=RECIPES_PATH):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.recipes = data["recipes"]
        self.by_id = {r["id"]: r for r in self.recipes}
        self.explored = set()
        self.owned = {}          # {食材名: "普通"|"紫"|"金"}
        self._blob = {}
        for r in self.recipes:
            parts = [r.get("name", ""), r.get("name_en", ""), r.get("category_zh", ""),
                     r.get("recipe", ""), r.get("effect", ""), r.get("cookware", ""),
                     r.get("acquire", ""), f"{r['id']:03d}",
                     " ".join(i.get("name", "") for i in (r.get("ingredients") or []))]
            # 搜索时把配料归类展开：具体作物 ⇄ 它能填的类别（如 小麦 → 谷物、素菜/荤菜）
            terms = set()
            for ing in (r.get("ingredients") or []):
                nm = ing.get("name", "")
                if not nm:
                    continue
                terms.add(nm)
                terms |= _CATEGORY_MEMBERS.get(nm, set())
                terms |= _ITEM_CATEGORIES.get(nm, set())
            extra = set(terms)
            for t in terms:
                extra |= _ALIAS_MAP.get(t, set())
            parts.append(" ".join(sorted(extra)))
            self._blob[r["id"]] = " ".join(parts).lower()
        self.load_state()

    # ------------------------------------------------------------ 状态 ----
    def load_state(self):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                st = json.load(f)
            ex = {int(x) for x in st.get("explored", [])}
            self.explored = {x for x in ex if x in self.by_id}
            own = st.get("owned", {})
            d = {}
            if isinstance(own, dict):                    # 新格式 {name: quality}
                for k, v in own.items():
                    if k in ALL_PICK and v in QUALITY_ORDER:
                        d[k] = v
            elif isinstance(own, (list, tuple)):         # 兼容 v2 旧格式 [name, ...] → 普通
                for k in own:
                    if k in ALL_PICK:
                        d[k] = "普通"
            self.owned = d
        except Exception:
            self.explored = set()
            self.owned = {}

    def save_state(self):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                st = json.load(f)
            if not isinstance(st, dict):
                st = {}
        except Exception:
            st = {}
        st["explored"] = sorted(self.explored)
        st["owned"] = self.owned
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)

    # ------------------------------------------------------------ 匹配 ----
    @staticmethod
    def _name_ok(req, owned_name):
        if req == owned_name:
            return True
        if req == "素菜/荤菜":
            return owned_name in _PLANT or owned_name in _ANIMAL
        if req == "荤菜":
            return owned_name in _ANIMAL
        if req == "水果/鲜花":
            return owned_name in _FRUITS or owned_name == "鲜花"
        mem = REQ_MEMBERS.get(req)
        return bool(mem) and owned_name in mem

    def _satisfied(self, ing, owned):
        """一格配方是否被满足：名称可对应（含类别）且 已有品质 >= 配方要求。
        owned: {name: quality}。quality "普通"=无门槛。"""
        req_q = ing.get("quality") or "无"
        need = QUALITY_RANK.get(req_q, 0)
        req = ing.get("name", "")
        for name, q in owned.items():
            if QUALITY_RANK.get(q, 0) < need:
                continue
            if self._name_ok(req, name):
                return True
        return False

    def match_counts(self, recipe, owned):
        reqs = recipe.get("ingredients") or []
        if not reqs:
            return 0, 0
        covered = sum(1 for ing in reqs if self._satisfied(ing, owned))
        return covered, len(reqs)

    def query_recipes(self, text, owned, explored):
        """返回 [(recipe, covered, total), ...]。

        - 未选配料：显示全部，按编号；text 仅作搜索过滤。
        - 选了配料：只显示「未探索」且**每一格都被满足（可做）**的菜谱，按编号排序。
        """
        owned = owned if isinstance(owned, dict) else {n: "普通" for n in (owned or [])}
        q = (text or "").strip().lower()
        out = []
        for r in self.recipes:
            if owned:
                if r["id"] in explored:
                    continue
                c, t = self.match_counts(r, owned)
                if not (t > 0 and c >= t):
                    continue
            else:
                c = t = 0
            if q:
                terms = q.split()
                blob = self._blob[r["id"]]
                if not all(t in blob for t in terms):
                    continue
            out.append((r, c, t))
        if owned:
            out.sort(key=lambda x: x[0]["id"])
        return out

    # ------------------------------------------------------------ 图标 ----
    def icon_path(self, rid):
        return os.path.join(ICON_DIR, f"{rid:03d}.png")
