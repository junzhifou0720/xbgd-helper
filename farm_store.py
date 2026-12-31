# -*- coding: utf-8 -*-
"""星布谷地小助手 · 农田种植记忆板（数据模型 + 本地持久化）

- 每块田：rows × cols 画布（默认 10×10；1≤行/列≤20，可非正方形），
  shape 为 rows 行 cols 列的 0/1 列表（1=可种，0=不可种），
  plantings 为 [{uid, r, c}] 列表。
- 可种植范围：鲜花（基础花/杂交花）、水果（水果作物，不含树果）、
  蔬菜（蔬菜作物，不含蘑菇/竹笋）、谷物（谷物作物），共 178 条（含矮牵牛 6 色）。
- 梦幻果王（17 条）占 2×2 四格：记录在左上角 (r, c)，渲染时跨四格。
- 所有改动自动原子保存到本地 farm.json（个人数据，不进 Git、不进发布包）。
- 旧版 10×10 的 farm.json（没有 rows/cols 字段）自动按 shape 尺寸读取。
"""
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FARM_PATH = os.path.join(HERE, "farm.json")
GRID = 10               # 旧默认尺寸（保留兼容）
DEFAULT_DIM = 10        # 新建田地默认画布 10×10
MIN_DIM = 1             # 行 / 列最小
MAX_DIM = 20            # 行 / 列最大（最大 20×20）
NAME_MAX = 20           # 田地名字最大长度（保存时按此截断）

# 图鉴 type → 可种植大类（口径：鲜花 / 水果 / 蔬菜 / 谷物）
FARM_TYPES = {
    "基础花": "鲜花",
    "杂交花": "鲜花",
    "水果作物": "水果",
    "蔬菜作物": "蔬菜",
    "谷物作物": "谷物",
}
FARM_CATS = [("all", "全部"), ("鲜花", "鲜花"), ("水果", "水果"), ("蔬菜", "蔬菜"), ("谷物", "谷物")]
KING_MARK = "梦幻果王"


def build_catalog(wx):
    """从万象图鉴构建可种植目录：有序 dict uid -> info（含 group / size / icon）。"""
    cat = {}
    if wx is None:
        return cat
    for it in wx.items:
        if it.get("kind") != "plant":
            continue
        f = it.get("fields") or {}
        group = FARM_TYPES.get(f.get("type"))
        if not group:
            continue
        name = it.get("name", "")
        cat[it["uid"]] = {
            "uid": it["uid"],
            "name": name,
            "name_en": it.get("name_en", ""),
            "type": f.get("type"),
            "tier": f.get("tier") or "无",
            "group": group,
            "size": 2 if KING_MARK in name else 1,
            "icon": it.get("icon", ""),
        }
    return cat


def filter_catalog(cat, query="", category="all"):
    """按分类 / 关键词过滤目录，返回 uid 列表（保持图鉴顺序）。"""
    q = (query or "").strip().lower()
    out = []
    for uid, info in cat.items():
        if category != "all" and info.get("group") != category:
            continue
        if q and q not in info.get("name", "").lower() and q not in info.get("name_en", "").lower():
            continue
        out.append(uid)
    return out


def empty_shape(rows=DEFAULT_DIM, cols=DEFAULT_DIM):
    """生成 rows×cols 的全 0 形状（行列限制在 1..20）。"""
    rows = max(MIN_DIM, min(MAX_DIM, int(rows)))
    cols = max(MIN_DIM, min(MAX_DIM, int(cols)))
    return [[0] * cols for _ in range(rows)]


def clean_board_name(name):
    """整理田地名字：合并空白/换行成单个空格，去掉首尾空白并截断到 NAME_MAX。"""
    txt = " ".join(str(name or "").replace("\r", " ").replace("\n", " ").split())
    return txt[:NAME_MAX].strip()


def _norm_shape(raw):
    """校验矩形形状：1..20 行 × 1..20 列、每行等长；返回 0/1 列表或 None。"""
    if not isinstance(raw, (list, tuple)):
        return None
    rows = len(raw)
    if not (MIN_DIM <= rows <= MAX_DIM):
        return None
    out = []
    cols = None
    for row in raw:
        if not isinstance(row, (list, tuple)):
            return None
        if cols is None:
            cols = len(row)
            if not (MIN_DIM <= cols <= MAX_DIM):
                return None
        elif len(row) != cols:
            return None
        out.append([1 if x else 0 for x in row])
    return out


class FarmStore:
    def __init__(self, catalog=None, path=None):
        self.catalog = catalog or {}
        self.path = path or FARM_PATH
        self.boards = []
        self.revision = 0
        self.load()

    # ------------------------------------------------------------ 读写 ----
    def load(self):
        self.boards = []
        doc = None
        try:
            with open(self.path, encoding="utf-8") as f:
                doc = json.load(f)
        except Exception:
            doc = None
        if isinstance(doc, dict) and isinstance(doc.get("boards"), list):
            seen_ids = set()
            for b in doc["boards"]:
                if not isinstance(b, dict):
                    continue
                bid = b.get("id")
                if not isinstance(bid, int) or isinstance(bid, bool) or bid in seen_ids:
                    continue
                shp = _norm_shape(b.get("shape"))
                if shp is None:
                    continue
                rows = len(shp)
                cols = len(shp[0])
                board = {
                    "id": bid,
                    "name": str(b.get("name") or ("田地 %d" % bid)),
                    "rows": rows,
                    "cols": cols,
                    "shape": shp,
                    "plantings": [],
                }
                occ = set()
                for p in (b.get("plantings") or []):
                    if not isinstance(p, dict):
                        continue
                    uid = p.get("uid")
                    r, c = p.get("r"), p.get("c")
                    if uid not in self.catalog:
                        continue
                    if not isinstance(r, int) or not isinstance(c, int) or isinstance(r, bool) or isinstance(c, bool):
                        continue
                    size = self.catalog[uid]["size"]
                    cells = [(r + dr, c + dc) for dr in range(size) for dc in range(size)]
                    ok = True
                    for rr, cc in cells:
                        if not (0 <= rr < rows and 0 <= cc < cols) or not shp[rr][cc] or (rr, cc) in occ:
                            ok = False
                            break
                    if not ok:
                        continue
                    occ.update(cells)
                    board["plantings"].append({"uid": uid, "r": r, "c": c})
                seen_ids.add(bid)
                self.boards.append(board)
        self.revision += 1
        return self

    def save(self):
        doc = {"version": 1, "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "boards": self.boards}
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        self.revision += 1

    # ------------------------------------------------------------ 查询 ----
    def get(self, bid):
        for b in self.boards:
            if b["id"] == bid:
                return b
        return None

    def next_id(self):
        return max([b["id"] for b in self.boards], default=0) + 1

    def next_name(self):
        names = {b["name"] for b in self.boards}
        n = len(self.boards) + 1
        while ("田地 %d" % n) in names:
            n += 1
        return "田地 %d" % n

    def shape_count(self, board):
        if not board:
            return 0
        return sum(1 for row in board["shape"] for v in row if v)

    def planting_count(self, board):
        if not board:
            return 0
        return len(board.get("plantings") or [])

    def occupied_cells(self, board):
        if not board:
            return 0
        n = 0
        for p in board.get("plantings") or []:
            info = self.catalog.get(p.get("uid"))
            if info:
                n += info["size"] * info["size"]
        return n

    def planting_at(self, board, r, c):
        """返回覆盖 (r,c) 的种植记录（果王 4 格都返回同一条）。"""
        if not board:
            return None
        for p in board.get("plantings") or []:
            info = self.catalog.get(p.get("uid"))
            size = info["size"] if info else 1
            if p["r"] <= r < p["r"] + size and p["c"] <= c < p["c"] + size:
                return p
        return None

    # ------------------------------------------------------------ 修改 ----
    def add_board(self, shape, name=None):
        """用给定矩形 shape 新建固定田地；画布尺寸 = 行×列（1..20）。"""
        shp = _norm_shape(shape)
        if shp is None or not any(any(row) for row in shp):
            return None
        rows = len(shp)
        cols = len(shp[0])
        bid = self.next_id()
        board = {"id": bid, "name": name or self.next_name(), "rows": rows, "cols": cols,
                 "shape": shp, "plantings": []}
        self.boards.append(board)
        self.save()
        return board

    def remove_board(self, bid):
        for i, b in enumerate(self.boards):
            if b["id"] == bid:
                del self.boards[i]
                self.save()
                return True
        return False

    def rename_board(self, bid, name):
        """修改田地名字（去空白/限长，空名字拒绝）；成功返回 True 并原子保存。"""
        board = self.get(bid)
        if board is None:
            return False
        clean = clean_board_name(name)
        if not clean:
            return False
        if board.get("name") != clean:
            board["name"] = clean
            self.save()
        return True

    def place(self, bid, uid, r, c):
        """在 (r,c) 种下 uid；果王要求以 (r,c) 为左上角的完整 2×2 空格。返回 (ok, msg)。"""
        board = self.get(bid)
        if board is None:
            return False, "田地不存在"
        info = self.catalog.get(uid)
        if info is None:
            return False, "该植物不可种植"
        rows = board.get("rows", len(board.get("shape") or []))
        cols = board.get("cols", len(board["shape"][0]) if board.get("shape") else 0)
        size = info["size"]
        cells = [(r + dr, c + dc) for dr in range(size) for dc in range(size)]
        for rr, cc in cells:
            if not (0 <= rr < rows and 0 <= cc < cols) or not board["shape"][rr][cc]:
                if size == 2:
                    return False, "果王需要完整 2×2 空格（且都在田地里）"
                return False, "这一格不在田地里"
        existing = set()
        for rr, cc in cells:
            ex = self.planting_at(board, rr, cc)
            if ex is not None:
                existing.add((ex["uid"], ex["r"], ex["c"]))
        if size == 2:
            if existing:
                return False, "果王需要完整 2×2 空格"
        else:
            # 1×1 可覆盖旧的 1×1；不能覆盖果王的一部分
            for (_eu, _er, _ec) in existing:
                ex_info = self.catalog.get(_eu)
                if ex_info is None or ex_info["size"] != 1:
                    return False, "这里是果王，先清除后再种"
        for p in list(board.get("plantings") or []):
            if (p["uid"], p["r"], p["c"]) in existing:
                board["plantings"].remove(p)
        board["plantings"].append({"uid": uid, "r": r, "c": c})
        self.save()
        return True, ""

    def clear(self, bid, r, c):
        """清除覆盖 (r,c) 的整株（果王 2×2 整株清除）。返回是否清掉了东西。"""
        board = self.get(bid)
        if board is None:
            return False
        p = self.planting_at(board, r, c)
        if p is None:
            return False
        board["plantings"].remove(p)
        self.save()
        return True
