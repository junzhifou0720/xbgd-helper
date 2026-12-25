# -*- coding: utf-8 -*-
"""友邻喜恶词条 → 万象 / 特殊道具 的跳转目标（2026-12-24）。

三种目标（都用 WanxiangStore.query 的参数表示）：
    {"kind": "recipe", "uid": "recipe:131"}                       具体道具 → 万象详情
    {"kind": "furniture", "filters": {"subtype": ("农牧装饰",)}}   系列 → 万象筛选
    {"kind": "outfit", "query": "镜"}                              少量只能用搜索词表达
filters 的 key 与 WanxiangStore.filter_groups(kind) 的 key 一致。

颜色词条（绿色/白色/…）按之前的决定本轮不接：等专门的颜色筛选。
「含番茄」「荤菜」「素菜」三个词条是根据菜谱食材派生的筛选（见 wanxiang.py）。
「眼镜」用万象搜索词「镜」——现有服饰子类只覆盖 11 件，搜索「镜」正好命中全部 13 件眼镜/墨镜。
"""

# ---------------------------------------------------------------- 具体道具 --
# 最爱礼物 / 讨厌物品 → 万象 uid（按名称精确匹配；同名「竹子」按图标取 杂物·木材）
ITEM_TARGETS = {
    "苹果": "plant:P197",
    "竹香苹果冰": "recipe:131",
    "竹子": "misc:M008",
    "外婆菜饭": "recipe:105",
    "黄金大兜丸雕像": "furniture:J0064",
    "独角仙": "creature:140",
    "独角仙米面包": "recipe:145",
    "野趣犬屋": "furniture:J0036",
    "卡拉红汁炖肉": "recipe:134",
    "有电充电桩": "furniture:J0108",
    "泊光充能书柜": "furniture:J0498",
    "泊光启航氛围灯": "furniture:J0634",
    "笔记本电脑": "furniture:J0564",
    "冬虫夏草煲": "recipe:135",
    "牧流云制帽箱": "furniture:J0415",
    "轰炸大菇肉": "recipe:130",
    "流金石": "misc:M016",
    "云朵小饼干": "recipe:138",
    "毛绒天空玩偶": "furniture:J0120",
    "眠月睡袍": "outfit:F0142",
    "杂草": "plant:P193",
    "牛油果": "plant:P198",
    "果果乐实验箱": "furniture:J0201",
    "时尚黑猫眼墨镜": "outfit:F0621",
    "百果甜甜圈": "recipe:141",
    "落日原风滚草": "furniture:J0879",
    "拾穗麦草垛": "furniture:J0061",
    "手作虎斑猫玩偶": "furniture:J0080",
    "骄阳橙运动鞋": "outfit:F0439",
    "黄花仙人球盆栽": "furniture:J0888",
    "果蔬沙拉": "recipe:092",
    "桃林侠风梅花桩": "furniture:J0645",
    "桃林侠风木人桩": "furniture:J0644",
    "专业放映机": "furniture:J0687",
    "浅黄循环回收箱": "furniture:J0067",
    "鹤长生书法组": "furniture:J0248",
    "地三鲜": "recipe:140",
    "得闲茶炉": "furniture:J0216",
    "迎客松种子": "special:S079",
}

# ---------------------------------------------------------------- 喜欢/反感标签 --
TAG_TARGETS = {
    # —— 家具：子类 / 材质 / 道具类型 ——
    "农牧装饰": {"kind": "furniture", "filters": {"subtype": ("农牧装饰",)}},
    "街道装饰": {"kind": "furniture", "filters": {"subtype": ("街道装饰",)}},
    "水景": {"kind": "furniture", "filters": {"subtype": ("水景",)}},
    "竹制": {"kind": "furniture", "filters": {"material": ("竹制",)}},
    "木制": {"kind": "furniture", "filters": {"material": ("木制",)}},
    "藤草": {"kind": "furniture", "filters": {"material": ("藤草",)}},
    "石制": {"kind": "furniture", "filters": {"material": ("石制",)}},
    "金属": {"kind": "furniture", "filters": {"material": ("金属",)}},
    "玻璃": {"kind": "furniture", "filters": {"material": ("玻璃",)}},
    "塑料": {"kind": "furniture", "filters": {"material": ("塑料",)}},
    "毛线": {"kind": "furniture", "filters": {"material": ("毛线",)}},
    "浴缸": {"kind": "furniture", "filters": {"item_type": ("浴缸",)}},
    "冰箱": {"kind": "furniture", "filters": {"item_type": ("冰箱",)}},
    "玩偶": {"kind": "furniture", "filters": {"item_type": ("玩偶",)}},
    "学术用品": {"kind": "furniture", "filters": {"item_type": ("学术用品",)}},
    # —— 服饰：风格 / 子类 ——
    "运动": {"kind": "outfit", "filters": {"style": ("运动",)}},
    "浪漫": {"kind": "outfit", "filters": {"style": ("浪漫",)}},
    "古典": {"kind": "outfit", "filters": {"style": ("古典",)}},
    "头部饰品": {"kind": "outfit", "filters": {"subtype": ("头戴物 / 头部饰品",)}},
    "连衣裙": {"kind": "outfit", "filters": {"subtype": ("连体装 / 连衣裙",)}},
    "拖鞋": {"kind": "outfit", "filters": {"subtype": ("鞋子 / 拖鞋",)}},
    "眼镜": {"kind": "outfit", "query": "镜"},
    # —— 生物 ——
    "甲虫": {"kind": "creature", "filters": {"special_subtype": ("甲虫",)}},
    "海岸生物": {"kind": "creature", "filters": {"category": ("海岸生物",)}},
    "水生生物（含鱼类）": {"kind": "creature", "filters": {"category": ("鱼类", "海岸生物")}},
    # —— 植物 ——
    "鲜花": {"kind": "plant", "filters": {"category": ("花",)}},
    "树生水果": {"kind": "plant", "filters": {"type": ("树果",)}},
    "辣椒（种类）": {"kind": "plant", "query": "辣椒"},
    # —— 菜谱 ——
    "神秘料理": {"kind": "recipe", "filters": {"dish_type": ("神秘菜肴",)}},
    "炖菜": {"kind": "recipe", "filters": {"dish_type": ("炖菜",)}},
    "烧烤": {"kind": "recipe", "filters": {"dish_type": ("烧烤",)}},
    "甜点": {"kind": "recipe", "filters": {"dish_type": ("甜点",)}},
    "饮品": {"kind": "recipe", "filters": {"dish_type": ("饮品",)}},
    "含海鲜": {"kind": "recipe", "filters": {"ingredient_tags": ("含海鲜",)}},
    "含鱼": {"kind": "recipe", "filters": {"ingredient_tags": ("含鱼",)}},
    "含水果": {"kind": "recipe", "filters": {"ingredient_tags": ("含水果",)}},
    "含番茄": {"kind": "recipe", "filters": {"ingredient_tags": ("含番茄",)}},
    "荤菜": {"kind": "recipe", "filters": {"food_kind": ("荤菜",)}},
    "素菜": {"kind": "recipe", "filters": {"food_kind": ("素菜",)}},
    # —— 特殊道具（图鉴外）——
    "肥料": {"kind": "special", "filters": {"category": ("肥料",)}},
}

# 颜色词条：本轮不接（等专门的颜色筛选）；保留清单供校验/后续使用
DEFERRED_TAGS = frozenset({"绿色", "红色", "黑色", "黄色", "橙色", "蓝色", "白色", "青色", "棕色", "彩色"})


def target_for(section, entry):
    """section: favorites | likes | dislikes | hates；entry: neighbors.json 的一条喜恶。

    返回目标 dict；颜色类/未知词条返回 None（前端不登记热区、不响应点击）。
    """
    if not isinstance(entry, dict):
        return None
    zh = str(entry.get("zh", "")).strip()
    if section in ("favorites", "hates"):
        uid = ITEM_TARGETS.get(zh)
        if not uid:
            return None
        return {"kind": uid.split(":", 1)[0], "uid": uid}
    return TAG_TARGETS.get(zh)
