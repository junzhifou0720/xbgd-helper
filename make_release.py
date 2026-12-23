# -*- coding: utf-8 -*-
"""发布工具：生成 dist/version.json（更新清单）+ 干净的发布 zip（绝不含个人数据）。

用法：
    python make_release.py                       # 用 version.py 里当前的 VERSION 出包
    python make_release.py --bump 0.18.0         # 先把 VERSION 改成 0.18.0 再出包
    python make_release.py --notes "更新说明…"   # 填本次更新日志

产出（dist/）：
    星布谷地小助手_v<ver>.zip   —— 给新用户下载的完整包（不含 state.json / screenshots / _backup / 日志 / 缓存）
    version.json                —— 更新清单（客户端在线更新用）

之后：git add/commit/tag v<ver> && git push --tags；在 GitHub 新建 Release（tag 选 v<ver>），
     把 dist/version.json 和 dist/星布谷地小助手_v<ver>.zip 作为附件上传。
"""
import hashlib
import json
import os
import re
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(HERE, "dist")
TOP = "星布谷地小助手"

FILES = ["app.py", "ui.py", "store.py", "creatures.py", "flowers.py", "neighbors.py", "scan.py", "winocr.ps1",
         "updater.py", "miyoushe.py", "starisles.py", "memo.py", "wanxiang.py", "version.py", "update_config.json",
         "README.md", "LICENSE"]
DATA_FILES = ["recipes.json", "creatures.json", "flowers.json", "neighbors.json", "star_isles.json",
              "app_icon_store.png", "color_confirm.json", "scan_help_example.jpg"]
DATA_DIRS = ["icons", "creature_icons", "flower_icons", "neighbor_avatars", "neighbor_standees", "neighbor_items"]


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_version():
    with open(os.path.join(HERE, "version.py"), encoding="utf-8") as f:
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', f.read())
    if not m:
        raise SystemExit("version.py 里找不到 VERSION")
    return m.group(1)


def main():
    args = sys.argv[1:]
    if "--bump" in args:
        ver = args[args.index("--bump") + 1]
        p = os.path.join(HERE, "version.py")
        txt = open(p, encoding="utf-8").read()
        txt = re.sub(r'VERSION\s*=\s*"[^"]+"', 'VERSION = "%s"' % ver, txt)
        open(p, "w", encoding="utf-8").write(txt)
    version = _read_version()
    notes = ""
    if "--notes" in args:
        notes = args[args.index("--notes") + 1]
    # EXE 启动器 + 内嵌精简 Python 运行时（build_exe/，不进 version.json 的文件清单）
    import build_exe
    build_exe.ensure_all()
    os.makedirs(DIST, exist_ok=True)
    out_zip = os.path.join(DIST, "星布谷地小助手_v%s.zip" % version)
    if os.path.exists(out_zip):
        os.remove(out_zip)

    rel_files = list(FILES) + ["data/" + x for x in DATA_FILES]
    # 内嵌的纯 Python 二维码库（vendor/qrcode，生成扫码登录二维码用）
    for root, dirs, files in os.walk(os.path.join(HERE, "vendor")):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in sorted(files):
            if fn.endswith((".py", ".md", "LICENSE")):
                rel_files.append(os.path.relpath(os.path.join(root, fn), HERE).replace("\\", "/"))
    for d in DATA_DIRS:
        dd = os.path.join(HERE, "data", d)
        for fn in sorted(os.listdir(dd)):
            if fn.lower().endswith(".png"):
                rel_files.append("data/%s/%s" % (d, fn))
    # 星屿图片包：36 岛屿图 + 121 动物 + 40 植物 + 4 矿物 + 1 贝壳（webp，202 张）
    _img_root = os.path.join(HERE, "data", "star_images")
    if os.path.isdir(_img_root):
        for _root, _dirs, _files in os.walk(_img_root):
            _dirs[:] = sorted(d for d in _dirs if d != "__pycache__")
            for _fn in sorted(_files):
                if _fn.lower().endswith((".webp", ".png", ".jpg", ".jpeg")):
                    rel_files.append(os.path.relpath(os.path.join(_root, _fn), HERE).replace("\\", "/"))
    # 万象统一库：items.json + 已入库各类别图标（按类别子目录，如 data/wanxiang/recipe/001.png）
    _wx_root = os.path.join(HERE, "data", "wanxiang")
    if os.path.isdir(_wx_root):
        for _root, _dirs, _files in os.walk(_wx_root):
            _dirs[:] = sorted(d for d in _dirs if d != "__pycache__")
            for _fn in sorted(_files):
                if _fn.lower().endswith((".json", ".png", ".webp", ".jpg", ".jpeg")):
                    rel_files.append(os.path.relpath(os.path.join(_root, _fn), HERE).replace("\\", "/"))

    manifest_files = []
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in rel_files:
            src = os.path.join(HERE, *rel.split("/"))
            if not os.path.isfile(src):
                raise SystemExit("缺少文件：" + rel)
            z.write(src, TOP + "/" + rel)
            manifest_files.append({"path": rel, "sha256": _sha(src), "size": os.path.getsize(src)})
        # EXE 启动器与内嵌运行时：只随完整 zip 分发，不进 version.json 增量清单
        # （在线更新沿用旧版按文件覆盖，不重下 80MB 运行时；用户双击 星布谷地小助手.exe 启动）
        z.write(build_exe.LAUNCHER, TOP + "/星布谷地小助手.exe")
        extra_n = 1
        for root, dirs, files in os.walk(build_exe.RUNTIME):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for fn in sorted(files):
                if fn.endswith((".pyc", ".pyo")):
                    continue
                src = os.path.join(root, fn)
                arc = TOP + "/_runtime/" + os.path.relpath(src, build_exe.RUNTIME).replace("\\", "/")
                z.write(src, arc)
                extra_n += 1

    manifest = {"version": version, "tag": "v" + version, "date": time.strftime("%Y-%m-%d"),
                "notes": notes, "launcher": "星布谷地小助手.exe", "files": manifest_files}
    with open(os.path.join(DIST, "version.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print("version:", version, "| manifest files:", len(manifest_files), "| zip entries:", len(manifest_files) + extra_n,
          "| zip:", round(os.path.getsize(out_zip) / 1e6, 1), "MB")
    print("->", out_zip)
    print("->", os.path.join(DIST, "version.json"))


if __name__ == "__main__":
    main()
