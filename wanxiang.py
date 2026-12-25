# -*- coding: utf-8 -*-
"""万象收藏 · 统一物品库（第一阶段：入库菜谱 164 条）。

数据文件：data/wanxiang/items.json（后端可继续按类别追加 items）；图标：data/wanxiang/<kind>/...
说明：
- 每条物品有跨类别唯一的稳定 uid（如 recipe:001），kind 表示大类（recipe/plant/creature/misc/outfit/furniture），
  subcategory 是各库自己的子类（菜谱为 简单菜/招牌菜/宴客菜/秘制菜/奇迹盛宴/神秘菜肴），fields 是大类专有字段。
- 这一层只负责统一库自己的读写/查询，不依赖旧菜谱/图鉴/鲜花等页面；v62 起这三页的 Store 改为通过本库投影读取。
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
WANXIANG_DIR = os.path.join(HERE, "data", "wanxiang")
ITEMS_PATH = os.path.join(WANXIANG_DIR, "items.json")

# ---------------------------------------------------------------- 统一品阶标准（2026-12-24 定版） ----
# 全库唯一标准：每条 item 的 fields.tier 必为这 5 个值之一；后续新增/导入/改数据都必须遵守。
# 普通=C/灰底、无=D/白底、优良=B/蓝底、珍稀=A/紫底、特级=S/金底（角标字母+底色）。
# 菜谱的 fields.quality_gate 是配方「品质门槛」（如 紫×1），不是道具品阶，不参与 tier。
WX_TIER_STANDARD = {
    "普通": {"letter": "C", "bg": (150, 144, 164, 255), "fg": (255, 255, 255, 255), "bg_name": "灰色"},
    "无": {"letter": "D", "bg": (255, 255, 255, 255), "fg": (120, 110, 140, 255), "bg_name": "白色"},
    "优良": {"letter": "B", "bg": (72, 128, 192, 255), "fg": (255, 255, 255, 255), "bg_name": "蓝色"},
    "珍稀": {"letter": "A", "bg": (140, 104, 180, 255), "fg": (255, 255, 255, 255), "bg_name": "紫色"},
    "特级": {"letter": "S", "bg": (196, 132, 36, 255), "fg": (255, 255, 255, 255), "bg_name": "金色"},
}
WX_TIER_ORDER = ["普通", "优良", "珍稀", "特级", "无"]

# 菜谱详情字段的显示顺序与中文标签（fields 里的 key -> 标签）
RECIPE_FIELD_LABELS = [
    ("cookware", "厨具"),
    ("ingredients", "配方（食材）"),
    ("quality_gate", "品质门槛"),
    ("strength", "力气"),
    ("effect", "效果"),
    ("cook_level", "烹饪等级"),
    ("unlock", "解锁方式"),
    ("note", "备注"),
]

# 放大镜「搜索与筛选」面板的大类分组（顺序即面板显示顺序）
WX_FILTER_GROUPS = {
    "recipe": [("category", "类别"), ("tier", "品阶"), ("dish_type", "菜品分类"), ("cookware", "厨具"), ("effect", "效果"),
               ("cook_level", "烹饪等级"), ("ingredient_tags", "食材标记"), ("food_kind", "荤素")],
    "plant": [("category", "分类"), ("type", "类型"), ("tier", "品阶"), ("color", "颜色")],
    "creature": [("category", "类别"), ("tier", "品阶"), ("region", "地区"), ("habitat", "栖息地"),
                 ("season", "季节"), ("time", "时段"), ("weather", "天气"), ("special_subtype", "特殊子类")],
    "misc": [("type", "类型"), ("tier", "品阶")],
    "outfit": [("category", "大类"), ("subtype", "子类"), ("appearance", "外观类型"),
               ("tier", "品阶"), ("style", "风格"), ("color", "颜色")],
    "furniture": [("category", "大类"), ("subtype", "子类"), ("item_type", "道具类型"), ("series", "系列"),
                  ("tier", "品阶"), ("color", "颜色"), ("material", "材质")],
    "special": [("category", "类别"), ("subtype", "子类")],
}

# 选项的固定优先顺序（不在这里的动态字段按出现次数从多到少；特殊空值放最后）
_WX_OPTION_ORDER = {
    ("recipe", "category"): ["简单菜", "招牌菜", "宴客菜", "秘制菜", "奇迹盛宴", "神秘菜肴"],
    ("recipe", "cookware"): ["煮锅", "烤箱", "榨汁机", "无厨具"],
    ("recipe", "effect"): ["大力播撒", "快速翻土", "钓鱼之力", "轻盈潜行", "大力敲伐", "快乐传递", "无效果"],
    ("recipe", "cook_level"): ["Lv.%d" % i for i in range(1, 10)] + ["无等级"],
    ("recipe", "dish_type"): ["主食", "甜点", "饮品", "烧烤", "汤羹", "炖菜", "炒菜", "炸物", "神秘菜肴"],
    ("recipe", "ingredient_tags"): ["含谷物", "含水果", "含蔬菜", "含鱼", "含海鲜", "含肉", "含鲜花", "含菌菇",
                                    "含番茄"],
    ("recipe", "food_kind"): ["荤菜", "素菜"],
    ("plant", "category"): ["作物", "花", "环境植物", "采摘材料"],
    ("plant", "color"): ["白色", "蓝色", "黑色", "黄色", "棕色", "粉色", "绿色", "红色", "灰色",
                         "橙色", "紫色", "金色", "青色", "银色", "彩色", "未标注"],
    ("creature", "category"): ["鱼类", "昆虫", "海岸生物"],
    ("creature", "region"): ["所有地区", "沐雪季星屿特产", "仅禾夏", "仅塔法",
                             "塔法 T31 区星屿特产", "禾夏 H83 区星屿特产", "星海小岛"],
    ("creature", "habitat"): ["潮间带", "近海", "河流", "空中", "树干", "草地", "山地湖", "花丛",
                              "低地湖", "矿区", "瀑布下游", "灌木丛", "作物旁", "悬崖旁"],
    ("creature", "season"): ["春", "夏", "秋", "冬", "全年"],
    ("creature", "time"): ["全天", "白天", "夜晚"],
    ("creature", "weather"): ["任意天气", "雨天", "雪天"],
    ("creature", "special_subtype"): ["甲虫"],
    ("misc", "type"): ["木材", "矿石", "海滩拾取物", "材料"],
    ("plant", "tier"): ["普通", "优良", "珍稀", "特级", "无"],
    ("recipe", "tier"): ["普通", "优良", "珍稀", "特级", "无"],
    ("creature", "tier"): ["普通", "优良", "珍稀", "特级", "无"],
    ("misc", "tier"): ["普通", "优良", "珍稀", "特级", "无"],
    ("outfit", "category"): ["服装", "鞋袜", "头饰帽饰", "饰品手持", "妆容发型", "工具皮肤"],
    ("outfit", "appearance"): ["常规外观", "套装单品"],
    ("outfit", "tier"): ["普通", "优良", "珍稀", "特级", "无"],
    ("outfit", "style"): ["青春", "浪漫", "运动", "帅气", "趣味", "古典", "职业", "艺术", "未标注"],
    ("furniture", "category"): ["装饰物", "起居", "功能家具", "硬装", "户外布设", "绿植", "道路", "其他"],
    ("furniture", "tier"): ["普通", "优良", "珍稀", "特级", "无"],
    ("furniture", "item_type"): ["浴缸", "冰箱", "玩偶", "学术用品"],
    ("special", "subtype"): ["作物种子", "花种子", "植物种子", "肥料"],
}
_WX_SPECIAL_OPTIONS = ("未标注", "无系列", "无效果", "无等级", "无厨具")


def _wx_effect_base(value):
    """效果只保留效果名（去掉「一阶/二阶/三阶/1阶…」等阶级后缀），用于筛选。"""
    v = str(value or "").strip()
    if v in ("", "—"):
        return "—"
    v = re.sub(r"\s*[一二三四五六七八九十0-9]+\s*阶\s*$", "", v).strip()
    return v or "—"


def _wx_region_label(value):
    """生物地区去掉括号补充（与图鉴选项一致，如 所有地区（任意星球）→所有地区）。"""
    v = str(value or "").strip()
    v = re.sub(r"[（(].*?[）)]", "", v).strip()
    return v


def _wx_split_multi(value):
    """服饰/家具的风格、颜色、材质：按『、』拆成基础值；空值→未标注。"""
    v = str(value or "").strip()
    if v in ("", "—"):
        return {"未标注"}
    return {part.strip() for part in v.split("、") if part.strip()} or {"未标注"}


class WanxiangStore:
    def __init__(self, path=ITEMS_PATH):
        self.path = path
        self.schema = 1
        self.updated_at = ""
        self.source = ""
        self.kinds = []          # [{key, name, planned, subcategories?}]
        self.items = []          # [{uid, kind, order, name, name_en, subcategory, icon, aliases, tags, fields}]
        self.by_uid = {}
        self._blob = {}
        self._ftokens = {}
        self._filter_groups_cache = {}
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            d = {}
        self.schema = int(d.get("schema", 1) or 1)
        self.updated_at = str(d.get("updated_at", "") or "")
        self.source = str(d.get("source", "") or "")
        self.kinds = [k for k in (d.get("kinds") or []) if isinstance(k, dict) and k.get("key")]
        raw = [x for x in (d.get("items") or []) if isinstance(x, dict) and x.get("uid")]
        raw.sort(key=lambda x: (self._kind_index(x.get("kind", "")), int(x.get("order", 0) or 0), x.get("uid", "")))
        self.items = raw
        self.by_uid = {x["uid"]: x for x in raw}
        self._blob = {}
        self._ftokens = {}
        self._filter_groups_cache = {}
        kind_names = {k["key"]: k.get("name", "") for k in self.kinds}
        for it in raw:
            parts = [str(it.get("name", "")), str(it.get("name_en", "")), str(it.get("subcategory", "")),
                     str(kind_names.get(it.get("kind", ""), "")), str(it.get("uid", ""))]
            parts += [str(a) for a in (it.get("aliases") or [])]
            parts += [str(t) for t in (it.get("tags") or [])]
            f = it.get("fields") or {}
            parts += [str(v) for v in f.values()]
            self._blob[it["uid"]] = " ".join(parts).lower()
            self._ftokens[it["uid"]] = {
                key: self._filter_tokens(it, key)
                for key, _label in WX_FILTER_GROUPS.get(it.get("kind", ""), [])
            }

    def _kind_index(self, key):
        for i, k in enumerate(self.kinds):
            if k.get("key") == key:
                return i
        return 999

    def kind_meta(self, key):
        for k in self.kinds:
            if k.get("key") == key:
                return k
        return {}

    def kinds_view(self):
        """供页面渲染：每个大类 + 实际入库数量 + 子类（含数量）。"""
        out = []
        for k in self.kinds:
            key = k["key"]
            all_items = [x for x in self.items if x.get("kind") == key]
            subs = []
            for name in (k.get("subcategories") or []):
                subs.append({"name": name, "count": sum(1 for x in all_items if x.get("subcategory") == name)})
            out.append({"key": key, "name": k.get("name", key), "planned": int(k.get("planned", 0) or 0),
                        "imported": len(all_items), "subcategories": subs})
        return out

    def total_imported(self, kind=None):
        if kind is not None:
            return sum(1 for x in self.items if x.get("kind") == kind)
        return len(self.items)

    def total_planned(self):
        return sum(int(k.get("planned", 0) or 0) for k in self.kinds)

    def sub_counts(self, kind="recipe"):
        counts = {}
        for x in self.items:
            if x.get("kind") == kind:
                counts[x.get("subcategory", "")] = counts.get(x.get("subcategory", ""), 0) + 1
        return counts

    def _filter_tokens(self, item, key):
        """一条物品在某个筛选维度下命中的选项文字集合（用于同组 OR / 跨组 AND）。"""
        kind = item.get("kind", "")
        f = item.get("fields") or {}
        sub = str(item.get("subcategory", "") or "")
        if key == "category":
            return {sub} if sub else set()
        if kind == "recipe":
            if key == "dish_type":
                v = str(f.get("dish_type", "") or "").strip()
                return {v} if v else set()
            if key == "ingredient_tags":
                toks = {str(t) for t in (f.get("ingredient_tags") or []) if str(t).strip()}
                # 派生：配方原文里含「番茄」= 含番茄（xlsx 没有单列这一项，但友邻词条有）
                if "番茄" in str(f.get("ingredients", "") or ""):
                    toks.add("含番茄")
                return toks
            if key == "food_kind":
                # 派生：含肉/含鱼/含海鲜任一 = 荤菜；有食材且完全不含这三类 = 素菜
                # （无食材的奇迹盛宴/神秘菜肴不参与荤素；带「可选」的什锦类按荤菜算）
                toks = {str(t) for t in (f.get("ingredient_tags") or []) if str(t).strip()}
                if not toks:
                    return set()
                return {"荤菜"} if (toks & {"含肉", "含鱼", "含海鲜"}) else {"素菜"}
            if key == "cookware":
                v = str(f.get("cookware", "") or "").strip()
                return {"无厨具"} if v in ("", "—") else {v}
            if key == "effect":
                v = str(f.get("effect", "") or "").strip()
                return {"无效果"} if v in ("", "—") else {_wx_effect_base(v)}
            if key == "cook_level":
                v = str(f.get("cook_level", "") or "").strip()
                return {"无等级"} if v in ("", "—") else {"Lv." + v}
        elif kind == "plant":
            if key == "type":
                v = str(f.get("type", "") or "").strip()
                return {v} if v else set()
            if key == "color":
                v = str(f.get("color", "") or "").strip()
                if v in ("", "—", "-"):
                    return set()
                return {part.strip() for part in v.split("、") if part.strip()}
        elif kind == "creature":
            if key == "special_subtype":
                v = str(f.get("special_subtype", "") or "").strip()
                return set() if v in ("", "—") else {v}
            if key == "region":
                v = _wx_region_label(f.get("origin", ""))
                return {v} if v else set()
            if key == "habitat":
                v = str(f.get("habitat", "") or "").strip()
                return set() if v in ("", "—") else {v}
            if key == "season":
                v = str(f.get("season", "") or "").strip()
                if v in ("", "—"):
                    return set()
                if "全年" in v:
                    return {"全年", "春", "夏", "秋", "冬"}
                return {p.strip() for p in v.split("、") if p.strip()}
            if key == "time":
                v = str(f.get("time", "") or "").strip()
                if v in ("", "—"):
                    return set()
                return {"全天", "白天", "夜晚"} if v == "全天" else {v}
            if key == "weather":
                v = str(f.get("weather", "") or "").strip()
                if v in ("", "—"):
                    return set()
                return {"任意天气", "雨天", "雪天"} if v == "任意天气" else {v}
        elif kind == "misc":
            if key == "type":
                return {sub} if sub else set()
        elif kind == "outfit":
            if key in ("style", "color"):
                return _wx_split_multi(f.get(key, ""))
            if key in ("subtype", "appearance"):
                v = str(f.get(key, "") or "").strip()
                return {v} if v else set()
        elif kind == "furniture":
            if key == "item_type":
                return {str(t) for t in (f.get("item_types") or []) if str(t).strip()}
            if key in ("color", "material"):
                return _wx_split_multi(f.get(key, ""))
            if key == "series":
                v = str(f.get("series", "") or "").strip()
                return {"无系列"} if v in ("", "—") else {v}
            if key == "subtype":
                v = str(f.get(key, "") or "").strip()
                return {v} if v else set()
        v = str(f.get(key, "") or "").strip()
        return {v} if v else set()

    def filter_groups(self, kind="recipe"):
        """返回某大类的筛选分组：[{key,label,options:[...]}]；option 即界面显示/传入筛选的文字。"""
        if kind in self._filter_groups_cache:
            return self._filter_groups_cache[kind]
        kind_items = [x for x in self.items if x.get("kind") == kind]
        out = []
        for key, label in WX_FILTER_GROUPS.get(kind, []):
            counts = Counter()
            for it in kind_items:
                counts.update(self._ftokens.get(it["uid"], {}).get(key, set()))
            order = list(_WX_OPTION_ORDER.get((kind, key), []))
            if key == "category":
                meta_order = list(self.kind_meta(kind).get("subcategories") or [])
                if meta_order:
                    order = meta_order
            opts = []
            for v in order:
                if counts.get(v, 0) > 0 and v not in opts:
                    opts.append(v)
            rest = [v for v in counts if v not in opts]
            rest.sort(key=lambda v: (-counts[v], v))
            special = [v for v in _WX_SPECIAL_OPTIONS if v in rest]
            rest = [v for v in rest if v not in special] + special
            out.append({"key": key, "label": label, "options": opts + rest})
        self._filter_groups_cache[kind] = out
        return out

    def query(self, kind="recipe", sub="all", text="", filters=None):
        """按大类 + 文本 + 筛选条件查询；文本 AND；同组多选 OR，不同组 AND。"""
        items = [x for x in self.items if x.get("kind") == kind]
        if sub and sub != "all":
            items = [x for x in items if x.get("subcategory") == sub]
        if filters:
            valid_keys = {k for k, _l in WX_FILTER_GROUPS.get(kind, [])}
            for key, vals in filters.items():
                if key not in valid_keys or not vals:
                    continue
                if isinstance(vals, str):
                    vals = {vals}
                sel = set(vals)
                if sel:
                    items = [x for x in items
                             if self._ftokens.get(x["uid"], {}).get(key, set()) & sel]
        q = (text or "").strip().lower()
        if q:
            terms = q.split()
            items = [x for x in items if all(term in self._blob.get(x["uid"], "") for term in terms)]
        return items

    def get(self, uid):
        return self.by_uid.get(uid)

    def icon_path(self, item):
        if not item:
            return ""
        rel = str(item.get("icon", "") or "")
        if not rel:
            return ""
        return os.path.join(WANXIANG_DIR, rel.replace("/", os.sep))

    def find_by_name(self, name):
        name = (name or "").strip().lower()
        if not name:
            return []
        out = []
        for x in self.items:
            names = [str(x.get("name", "")).lower(), str(x.get("name_en", "")).lower()]
            names += [str(a).lower() for a in (x.get("aliases") or [])]
            if name in names:
                out.append(x)
        return out
