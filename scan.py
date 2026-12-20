# -*- coding: utf-8 -*-
"""图鉴自动识别：「扫描」= 截一次屏 → Windows 内置 OCR（winocr.ps1）→ 对照生物名录模糊匹配。

流程：
  1. 全屏 OCR 一遍：拿到名字候选 + 识别出网格的「行」位置（适应滚动）。
  2. 按 6 列 × 行 的卡片位置逐格裁剪，取暗色文字包围盒、统一放大到 96px 高再做 OCR（提高小字识别率）。
  3. 全部结果做「去空格 → 精确匹配 → 编辑距离模糊匹配（需明显高于第二名才认）」。
  4. 返回 matched: {creature_id: score}，只用来「新增已获取」，从不会取消已获取。

只依赖 Pillow / numpy / Windows PowerShell（Windows.Media.Ocr，系统自带，需有 zh-Hans-CN 语言）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
WINOCR_PS1 = os.path.join(HERE, "winocr.ps1")
CREATE_NO_WINDOW = 0x08000000

# 参考分辨率 2560×1440 下的网格位置（列中心 x、行中心 y），其他分辨率按比例换算
REF_W, REF_H = 2560, 1440
COL_XS = (334.5, 703.0, 1071.5, 1440.0, 1809.0, 2177.5)
ROW_YS = (502.0, 891.0, 1280.0)

_SPACE_RE = re.compile(r"\s+")
_EDGE_PUNCT = "·•・.,，。:：;；!！?？'\"“”‘’()（）[]【】《》<>「」『』|_-—~～"
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_FIXUPS = {"魚歲": "鱥", "鱼岁": "鱥"}     # OCR 偶尔把罕用鱼字拆成偏旁两截


def normalize_text(s):
    if not s:
        return ""
    s = _SPACE_RE.sub("", str(s))
    for k, v in _FIXUPS.items():
        s = s.replace(k, v)
    return s.strip(_EDGE_PUNCT)


def _lev(a, b):
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * lb
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[lb]


def similarity(a, b):
    if not a or not b:
        return 0.0
    return 1.0 - _lev(a, b) / max(len(a), len(b))


def make_name_index(creatures):
    """creatures: [{"id":..,"name_zh":..}] → (names, name_to_id)。占位名「—」不参与。"""
    names, name_to_id = [], {}
    for c in creatures:
        n = normalize_text(c.get("name_zh", ""))
        if len(n) < 2 or n == "—":
            continue
        if n not in name_to_id:
            name_to_id[n] = c["id"]
            names.append(n)
    return names, name_to_id


def match_text(text, names, name_to_id):
    """返回 (id, score) 或 None。宁缺毋滥：模糊命中要求与第二名拉开差距。"""
    t = normalize_text(text)
    if len(t) < 2 or len(t) > 14:
        return None
    if t in name_to_id:
        return (name_to_id[t], 1.0)
    scored = []
    for n in names:
        if abs(len(n) - len(t)) > 2:
            continue
        scored.append((similarity(t, n), n))
    if not scored:
        return None
    scored.sort(reverse=True)
    best, bn = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    if best >= 0.62 and (best - second) >= 0.10:
        return (name_to_id[bn], round(best, 3))
    return None


# ------------------------------------------------------------------ OCR -----
def _run_ocr(path, timeout=60):
    """对一张图片跑 Windows OCR，返回 lines 列表（每项 text + words[{text,x,y,w,h}]）。"""
    out = path + ".ocr.json"
    if os.path.exists(out):
        os.remove(out)
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", WINOCR_PS1,
             "-ImagePath", path, "-OutFile", out],
            capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return []
    try:
        with open(out, encoding="utf-8") as f:
            data = json.load(f)
        res = data.get("results") or []
        if not res:
            return []
        return res[0].get("lines") or []
    except Exception:
        return []


def _line_center(ln):
    ws = ln.get("words") or []
    if not ws:
        return None
    ys = [w["y"] + w["h"] / 2 for w in ws]
    return sum(ys) / len(ys)


def _row_centers(lines, w, h):
    """从全屏 OCR 的文本行里聚类出「名字行」的 y 中心（自动适应滚动后的位置）。"""
    cand = []
    for ln in lines:
        txt = ln.get("text", "")
        if not _CJK_RE.search(txt):
            continue
        ws = ln.get("words") or []
        if not ws:
            continue
        cy = _line_center(ln)
        if cy is None or not (0.27 * h <= cy <= 0.96 * h):
            continue
        hh = max(wd["h"] for wd in ws)
        if not (15 * h / REF_H <= hh <= 70 * h / REF_H):
            continue
        # 特别宽的行（如底部横排说明）不当作行锚点
        x0 = min(wd["x"] for wd in ws)
        x1 = max(wd["x"] + wd["w"] for wd in ws)
        if (x1 - x0) > 0.30 * w:
            continue
        cand.append(cy)
    cand.sort()
    clusters = []
    for cy in cand:
        if clusters and abs(cy - clusters[-1][0] / clusters[-1][1]) < 30 * h / REF_H:
            clusters[-1][0] += cy
            clusters[-1][1] += 1
        else:
            clusters.append([cy, 1])
    return [s / n for s, n in clusters]


def _prep_cell(cell, target_h=96, pad=40):
    """裁出格子里的暗色文字块，等比放到 96px 高 + 留白；没有暗色像素返回 None（多半是 ??? 未获得）。"""
    g = np.asarray(cell.convert("L")).astype(np.int16)
    ys, xs = np.where(g < 120)
    if xs.size < 12:
        return None
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    tight = cell.crop((x0, y0, x1, y1))
    sc = target_h / max(1, tight.height)
    tw = max(1, int(round(tight.width * sc)))
    if tw > 820:               # 太宽就截到上限，避免 OCR 尺寸超限
        tw = 820
    t = tight.resize((tw, target_h), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (tw + 2 * pad, target_h + 2 * pad), (250, 250, 240))
    canvas.paste(t, (pad, pad))
    return canvas


def scan_screen(img, names, name_to_id, workdir=None, max_workers=16, keep_dir=False):
    """输入全屏截图（PIL Image），返回 dict：
       matched {id: score}、where {id: 来源}、rows [y...]、ocr_calls、workdir
    """
    w, h = img.size
    own = workdir is None
    if own:
        workdir = tempfile.mkdtemp(prefix="xbgd_scan_")
    os.makedirs(workdir, exist_ok=True)
    matched, where = {}, {}
    ocr_calls = 0

    # 1) 全屏
    fullp = os.path.join(workdir, "full.png")
    img.save(fullp)
    lines = _run_ocr(fullp)
    ocr_calls += 1
    for ln in lines:
        m = match_text(ln.get("text", ""), names, name_to_id)
        if m:
            matched.setdefault(m[0], m[1])
            where.setdefault(m[0], "full")

    # 2) 行的位置
    rows = _row_centers(lines, w, h)
    # 相距太近的行（页脚文字形成的伪行）并掉
    _dedup = []
    for ry in rows:
        if not _dedup or ry - _dedup[-1] > 80 * h / REF_H:
            _dedup.append(ry)
    rows = _dedup
    if not rows:
        rows = [y * h / REF_H for y in ROW_YS]

    # 3) 逐格
    jobs = []
    for ri, ry in enumerate(rows):
        for ci, cxr in enumerate(COL_XS):
            cx = cxr * w / REF_W
            hw = 195 * w / REF_W
            hh = 42 * h / REF_H
            box = (int(round(cx - hw)), int(round(ry - hh)), int(round(cx + hw)), int(round(ry + hh)))
            if box[0] < 0 or box[1] < 0 or box[2] > w or box[3] > h:
                continue
            prep = _prep_cell(img.crop(box))
            if prep is None:
                continue
            p = os.path.join(workdir, "c_%d_%d.png" % (ri, ci))
            prep.save(p)
            jobs.append((ri, ci, p))

    def work(j):
        ri, ci, p = j
        return ri, ci, _run_ocr(p)

    cell_info = {}
    if jobs:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(jobs))) as ex:
            for ri, ci, ls in ex.map(work, jobs):
                ocr_calls += 1
                texts = [ln.get("text", "") for ln in ls]
                hit = False
                for ln in ls:
                    m = match_text(ln.get("text", ""), names, name_to_id)
                    if m:
                        matched.setdefault(m[0], m[1])
                        where.setdefault(m[0], "cell%d-%d" % (ri + 1, ci + 1))
                        hit = True
                cell_info[(ri, ci)] = {"texts": texts, "hit": hit}

    # 4) 兜底：首轮没认出名字、且读到的文字很短（空/残缺）的格子 → 换两种裁剪再试
    fb_jobs = []
    for (ri, ci), info in cell_info.items():
        if info["hit"]:
            continue
        if len("".join(normalize_text(t) for t in info["texts"])) > 4:
            continue
        cy0 = rows[ri]
        cx = COL_XS[ci] * w / REF_W
        cw = 390 * w / REF_W
        chh = 84 * h / REF_H
        for tag, dy in (("a", -3), ("b", -4)):
            box = (int(round(cx - cw / 2)), int(round(cy0 + dy - chh / 2)),
                   int(round(cx + cw / 2)), int(round(cy0 + dy + chh / 2)))
            if box[0] < 0 or box[1] < 0 or box[2] > w or box[3] > h:
                continue
            cell = img.crop(box).resize((int(round(cw * 2.5)), int(round(chh * 2.5))), Image.Resampling.LANCZOS)
            p = os.path.join(workdir, "f_%d_%d_%s.png" % (ri, ci, tag))
            cell.save(p)
            fb_jobs.append((ri, ci, tag, p))

    def work2(j):
        ri, ci, tag, p = j
        return ri, ci, tag, _run_ocr(p)

    if fb_jobs:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(fb_jobs))) as ex:
            for ri, ci, tag, ls in ex.map(work2, fb_jobs):
                ocr_calls += 1
                for ln in ls:
                    m = match_text(ln.get("text", ""), names, name_to_id)
                    if m:
                        matched.setdefault(m[0], m[1])
                        where.setdefault(m[0], "cell%d-%d-%s" % (ri + 1, ci + 1, tag))
    return {"matched": matched, "where": where, "rows": rows, "ocr_calls": ocr_calls,
            "workdir": workdir}


# ============================================================ 菜肴（菜品） ====
# 游戏「菜肴」收藏界面的三种状态：
#   · 已探索        → 彩色成品图 + 品质(简单/宴客/招牌…) + 菜名（正常深色）
#   · 已解锁未探索  → 灰色剪影 + 问号水印 + 品质 + 菜名（名字仍显示！）
#   · 未解锁        → 灰色剪影 + ???（没有名字，匹配不到）
# 所以「能 OCR 到菜名」≠「已探索」，还要看菜名上方图标是不是彩色的。
DISH_COLOR_RATIO = 0.02      # 图标区域里 chroma>60 的像素占比 ≥2% → 彩色(已探索)；灰色=0%


def make_recipe_index(recipes):
    names, name_to_id = [], {}
    for r in recipes:
        n = normalize_text(r.get("name", ""))
        if len(n) < 2 or n == "—":
            continue
        if n not in name_to_id:
            name_to_id[n] = r["id"]
            names.append(n)
    return names, name_to_id


def _dish_color_ratio(arr, box, w, h):
    """菜名 bbox 上方图标区域的彩色像素占比。arr 为 int16 的 (H,W,3) 数组。"""
    x0, y0, x1, y1 = box
    sx = w / REF_W
    sy = h / REF_H
    cx = (x0 + x1) / 2.0
    bx0 = int(max(0, cx - 150 * sx))
    bx1 = int(min(w, cx + 150 * sx))
    by0 = int(max(0, y0 - 190 * sy))
    by1 = int(min(h, y0 - 30 * sy))
    if bx1 - bx0 < 8 or by1 - by0 < 8:
        return 0.0
    region = arr[by0:by1, bx0:bx1]
    chroma = region.max(axis=2) - region.min(axis=2)
    return float((chroma > 60).mean())


def scan_recipes_screen(img, recipes, workdir=None):
    """菜肴图鉴截图 → 已探索的菜谱集合（只把彩色成品图算进去）。
       返回 matched{id:score}（彩色、已探索）、grey{id:ratio}（灰色剪影+?，已解锁未探索，不标）。"""
    w, h = img.size
    if workdir is None:
        workdir = tempfile.mkdtemp(prefix="xbgd_scan_")
    os.makedirs(workdir, exist_ok=True)
    names, name_to_id = make_recipe_index(recipes)
    arr = np.asarray(img.convert("RGB")).astype(np.int16)
    fullp = os.path.join(workdir, "dishes_full.png")
    img.save(fullp)
    lines = _run_ocr(fullp)
    matched, where, grey = {}, {}, {}
    for ln in lines:
        m = match_text(ln.get("text", ""), names, name_to_id)
        if not m:
            continue
        rid, score = m
        ws = ln.get("words") or []
        if not ws:
            continue
        x0 = min(wd["x"] for wd in ws)
        x1 = max(wd["x"] + wd["w"] for wd in ws)
        y0 = min(wd["y"] for wd in ws)
        y1 = max(wd["y"] + wd["h"] for wd in ws)
        ratio = _dish_color_ratio(arr, (x0, y0, x1, y1), w, h)
        if ratio >= DISH_COLOR_RATIO:
            matched.setdefault(rid, score)
            where.setdefault(rid, "full")
        else:
            grey.setdefault(rid, round(ratio, 4))
    return {"matched": matched, "where": where, "grey": grey, "ocr_calls": 1, "rows": [],
            "workdir": workdir}
