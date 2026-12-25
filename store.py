# -*- coding: utf-8 -*-
"""菜谱数据、配料/品质匹配与状态持久化（不依赖 GUI）。

v62 起菜谱记录从万象统一库（WanxiangStore）的 recipe 条目投影而来，旧 data/recipes.json 不再读取。
"""
from __future__ import annotations

import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")
STATE_PATH = os.path.join(HERE, "state.json")

# ---------------------------------------------------------------- 品质 --------
QUALITY_ORDER = ("普通", "紫", "金")
QUALITY_RANK = {"普通": 0, "无": 0, "紫": 1, "金": 2}

# ---------------------------------------------------------------- 可选配料（按组排列，显示顺序即此顺序）
PICK_GROUPS = [
    ("谷物", ["稻米", "小麦", "玉米"]),
    ("水果", ["蓝莓", "火龙果", "甜瓜", "百香果", "菠萝", "草莓"]),
    ("树生水果", ["苹果", "牛油果", "仙人掌果", "芒果", "李子"]),
    ("蔬菜", ["竹笋", "卷心菜", "菌菇", "胡萝卜", "黄瓜", "茄子", "大蒜", "辣椒", "土豆", "番茄"]),
    ("生物", ["淡水鱼", "海鱼", "虾", "龙虾", "蟹", "贝类", "海胆", "海星"]),
    ("特殊", ["肉", "蛋", "奶", "鲜花"]),
    ("颜色", ["红色", "绿色", "黄色", "蓝色"]),
]
ALL_PICK = [n for _, names in PICK_GROUPS for n in names]

_TREE_FRUITS = ["苹果", "牛油果", "仙人掌果", "芒果", "李子"]
_FRUITS = ["蓝莓", "火龙果", "甜瓜", "百香果", "菠萝", "草莓"] + _TREE_FRUITS
_VEG = ["竹笋", "卷心菜", "胡萝卜", "黄瓜", "茄子", "大蒜", "辣椒", "土豆", "番茄"]
_MUSH = ["菌菇"]
_OLD_MUSH = ("金针菇", "杏鲍菇", "平菇", "香菇")     # 旧版本 state 里的四种菇 → 迁移为 菌菇
_GRAINS = ["稻米", "小麦", "玉米"]
_SEAFOOD = ["虾", "龙虾", "蟹", "贝类", "海胆", "海星"]
_COLOR_TAGS = ("红色", "绿色", "黄色", "蓝色")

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
    "树生水果": set(_TREE_FRUITS),
    "蔬菜": set(_VEG) | set(_MUSH),
    "菌菇": set(_MUSH),
    "蘑菇": set(_MUSH),
    # 蔬菜/水果颜色定版（2026-12-24）：所有页面与筛选统一使用这一份归类；黄瓜同时属于黄色蔬菜与绿色蔬菜
    "绿色蔬菜": {"竹笋", "卷心菜", "黄瓜"},
    "红色蔬菜": {"番茄", "辣椒", "胡萝卜"},
    "黄色蔬菜": {"土豆", "黄瓜"},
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
    {"蘑菇", "菌菇", "菇类", "菌类"},
    {"土豆", "马铃薯"},
    {"番茄", "西红柿"},
    {"卷心菜", "包菜", "圆白菜"},
]
_ALIAS_MAP = {}
for _grp in _ALIAS_GROUPS:
    for _w in _grp:
        _ALIAS_MAP.setdefault(_w, set()).update(_grp)

_RECIPE_CATEGORY_CODE = {
    "简单菜": "simple", "招牌菜": "signature", "宴客菜": "banquet",
    "秘制菜": "secret", "奇迹盛宴": "miracle", "神秘菜肴": "mysterious",
}


def _parse_ingredient_text(text):
    """万象的配方字符串（「水果×2」「海鱼（金） + 菌菇」）→ 旧页的配料格子。"""
    out = []
    s = str(text or "")
    if not s.strip():
        return out
    for token in s.split(" + "):
        qty = 1
        m = re.search(r"×(\d+)$", token)
        if m:
            qty = int(m.group(1))
            token = token[:m.start()]
        quality = "无"
        m = re.match(r"^(.*?)（(紫|金|无)）$", token)
        if m:
            token, quality = m.group(1), m.group(2)
        out.append({"name": token, "quality": quality, "qty": qty})
    return out


class RecipeStore:
    def __init__(self, wx=None):
        if wx is None:
            from wanxiang import WanxiangStore
            wx = WanxiangStore()
        self.wx = wx
        self.recipes = [self._from_wx(it) for it in wx.query("recipe")]
        self.recipes.sort(key=lambda r: r["id"])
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

    @staticmethod
    def _from_wx(it):
        """万象 recipe 条目 → 旧菜谱页使用的记录形状（界面/筛选/匹配逻辑不变）。

        只做口径归一：xlsx 的「蘑菇」沿用旧页的「菌菇」；freestyle 的说明前缀
        从 note 中移出并还原为旧 subcategory。旧页专属关系在 legacy 中。
        """
        f = it.get("fields") or {}
        legacy = it.get("legacy") or {}
        text = str(f.get("ingredients", "") or "").replace("蘑菇", "菌菇")
        raw_note = str(f.get("note", "") or "")
        note = raw_note
        subcategory = legacy.get("subcategory", "")
        if raw_note.startswith("freestyle；"):
            note = raw_note[len("freestyle；"):]
            subcategory = subcategory or "freestyle"
        level_s = str(f.get("cook_level", "") or "").strip()
        r = {
            "id": int(it["order"]),
            "name": it["name"],
            "name_en": it.get("name_en", ""),
            "category": _RECIPE_CATEGORY_CODE.get(it.get("subcategory", ""), it.get("subcategory", "")),
            "category_zh": it.get("subcategory", ""),
            "cookware": f.get("cookware", ""),
            "ingredients": _parse_ingredient_text(text),
            "recipe": text,
            "quality": f.get("quality_gate", "无"),   # 配方品质门槛（v67 起字段名改为 quality_gate；不是道具品阶）
            "strength": int(f.get("strength", 0) or 0),
            "effect": f.get("effect", "—"),
            "effect_en": legacy.get("effect_en", ""),
            "level": int(level_s) if level_s else None,
            "acquire": f.get("unlock", ""),
            "note": note,
            "subcategory": subcategory,
        }
        for k in ("feast", "upgrade_to", "upgrade_from", "feast_from", "doubt", "doubt_note"):
            if legacy.get(k):
                r[k] = legacy[k]
        return r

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
                # 旧版四种菇（金针菇/杏鲍菇/平菇/香菇）统一迁移成 菌菇（取最高品质）
                for k in _OLD_MUSH:
                    v = own.get(k)
                    if v in QUALITY_ORDER and (d.get("菌菇") is None
                                               or QUALITY_RANK[v] > QUALITY_RANK.get(d["菌菇"], 0)):
                        d["菌菇"] = v
            elif isinstance(own, (list, tuple)):         # 兼容 v2 旧格式 [name, ...] → 普通
                for k in own:
                    if k in ALL_PICK:
                        d[k] = "普通"
            # 颜色栏已启用（2026-12-24 v70）：红/绿/黄/蓝颜色标签与食材一样可选中并持久化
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
        # 颜色通配（v70，按 v66 颜色定版）：选某颜色即视为拥有该颜色的蔬菜/水果，
        # 可满足配方里的「红色蔬菜 / 红色水果」等同色类别；不影响其它颜色或泛称蔬菜/水果。
        if owned_name in _COLOR_TAGS and req in (owned_name + "蔬菜", owned_name + "水果"):
            return req in REQ_MEMBERS
        if req == "素菜/荤菜":
            return owned_name in _PLANT or owned_name in _ANIMAL
        if req == "荤菜":
            return owned_name in _ANIMAL
        if req == "水果/鲜花":
            return owned_name in _FRUITS or owned_name == "鲜花"
        mem = REQ_MEMBERS.get(req)
        return bool(mem) and owned_name in mem

    def _satisfied(self, ing, owned):
        """一格配方是否被满足：名称可对应（含类别）且品质匹配。

        owned: {name: quality}。品质规则（v44）：
          - 配方未写品质（无/普通）：**只接受普通品质**的所选配料；
            紫、金作物不能顶“无要求”的格子（例如紫稻米不命中“谷物”）。
          - 配方要求“紫”：紫或金品质都能满足。
          - 配方要求“金”：只有金品质能满足。
        """
        req_q = ing.get("quality") or "无"
        need = QUALITY_RANK.get(req_q, 0)
        req = ing.get("name", "")
        for name, q in owned.items():
            have = QUALITY_RANK.get(q, 0)
            if need == 0:
                if have != 0:
                    continue
            elif have < need:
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

        - text 只作搜索过滤，已探索的菜谱同样搜得到。
        - 选了配料：只要配方里至少有一格能被所选配料满足，就会显示；
          单个配料也能筛出用到它的菜谱，部分命中时 covered < total。
          全部格都满足（covered == total）表示材料齐、可做。
          （已探索的菜谱也会显示。）
        - 排序与图鉴一致：未探索的排前面，已探索的排后面（同组按编号）。
        """
        owned = owned if isinstance(owned, dict) else {n: "普通" for n in (owned or [])}
        q = (text or "").strip().lower()
        out = []
        for r in self.recipes:
            if owned:
                c, t = self.match_counts(r, owned)
                # 不再要求全部配料都凑齐：至少命中一格就显示（材料齐与否由 covered/total 标示）
                if not (t > 0 and c > 0):
                    continue
            else:
                c = t = 0
            if q:
                terms = q.split()
                blob = self._blob[r["id"]]
                if not all(t in blob for t in terms):
                    continue
            out.append((r, c, t))
        out.sort(key=lambda x: (1 if x[0]["id"] in explored else 0, x[0]["id"]))
        return out

    # ------------------------------------------------------------ 图标 ----
    def icon_path(self, rid):
        it = self.wx.get("recipe:%03d" % int(rid)) if self.wx is not None else None
        return self.wx.icon_path(it) if it is not None else ""
