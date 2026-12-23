# -*- coding: utf-8 -*-
"""在线更新：GitHub Releases + version.json 清单（按文件 sha256 增量下载）。

配置在 update_config.json（与 app.py 同目录）：
    {"repo": "用户名/仓库名"}
    可选备用源（Gitee 镜像仓，公开仓库）：{"gitee_repo": "Gitee用户名/仓库名"}
可选覆盖（本地测试 / 镜像）：
    "check_urls": ["https://.../version.json", ...]
    "file_urls":  ["https://.../{repo}/{tag}/{path}", ...]

流程：check_update() 读清单 → download_update() 只下 sha256 变了的文件到 _update_pending/
     → updater.py --apply（app 退出后由独立进程跑）覆盖程序目录、旧文件备份到 _backup/update_<from>/。
绝不会动 state.json / screenshots / _backup 等个人数据——只覆盖清单里列出的文件。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "update_config.json")
STAGE_DIR = os.path.join(HERE, "_update_pending")
BACKUP_ROOT = os.path.join(HERE, "_backup")

try:
    from version import VERSION
except Exception:  # pragma: no cover
    VERSION = "0.0.0"


class UpdateError(Exception):
    pass


# ---------------------------------------------------------------- 配置 ------
def _config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except Exception:
        return {}


def repo():
    return str(_config().get("repo", "")).strip()


def gitee_repo():
    """Gitee 备用源的仓库（owner/repo）；未配置则只用原更新源。"""
    return str(_config().get("gitee_repo", "")).strip()


def check_urls():
    c = _config()
    us = c.get("check_urls")
    if us:
        return list(us)
    rp = repo()
    if not rp:
        return []
    urls = [
        "https://github.com/%s/releases/latest/download/version.json" % rp,
        "https://raw.githubusercontent.com/%s/main/version.json" % rp,
    ]
    gr = gitee_repo()
    if gr:
        urls.append("https://gitee.com/%s/raw/main/version.json" % gr)
    urls.append("https://cdn.jsdelivr.net/gh/%s@main/version.json" % rp)
    return urls


def file_url_templates():
    c = _config()
    us = c.get("file_urls")
    if us:
        return list(us)
    urls = ["https://raw.githubusercontent.com/{repo}/{tag}/{path}"]
    if gitee_repo():
        urls.append("https://gitee.com/{gitee_repo}/raw/{tag}/{path}")
    urls.append("https://cdn.jsdelivr.net/gh/{repo}@{tag}/{path}")
    return urls


# ---------------------------------------------------------------- 工具 ------
def _get(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "xbgd-helper-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_version(s):
    out = []
    for part in str(s).strip().lstrip("vV").split("."):
        digits = ""
        for ch in part:
            if ch.isdigit():
                digits += ch
            else:
                break
        out.append(int(digits) if digits else 0)
    return tuple(out)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_rel(p):
    p = str(p).replace("\\", "/").strip("/")
    parts = p.split("/")
    if not p or ".." in parts or p.startswith("/") or ":" in p or not parts[-1]:
        raise UpdateError("清单里的文件路径不合法：%r" % (p,))
    return p


# ---------------------------------------------------------------- 检查 ------
def check_update(timeout=8):
    """读最新 version.json；返回 manifest（多一个 newer=True/False）。失败抛 UpdateError。"""
    urls = check_urls()
    if not urls:
        raise UpdateError("还没配置更新仓库（update_config.json 的 repo 为空）")
    errs = []
    for u in urls:
        try:
            data = json.loads(_get(u, timeout).decode("utf-8"))
            if not isinstance(data, dict) or "version" not in data or "files" not in data:
                raise ValueError("清单格式不对")
            data["newer"] = parse_version(data["version"]) > parse_version(VERSION)
            data["checked_url"] = u
            return data
        except Exception as ex:
            host = u.split("/")[2] if "://" in u else u
            errs.append("%s(%s)" % (host, str(ex)[:24]))
    raise UpdateError("连不上更新源：" + "；".join(errs[-2:]))


# ---------------------------------------------------------------- 下载 ------
def pending_changed_files(manifest):
    out = []
    for f in manifest.get("files", []):
        rel = _safe_rel(f["path"])
        local = os.path.join(HERE, *rel.split("/"))
        cur = sha256_file(local) if os.path.isfile(local) else None
        if cur != f.get("sha256"):
            out.append((rel, f))
    return out


def download_update(manifest, progress=None, timeout=20):
    """只下载有变化的文件到 _update_pending/ 并校验 sha256；成功写 manifest。
       返回 (changed_count, bytes)；progress(0..1) 回调。失败清掉暂存并抛 UpdateError。"""
    tag = str(manifest.get("tag", "")).strip()
    rp = str(manifest.get("repo") or repo()).strip()
    todo = pending_changed_files(manifest)
    if os.path.exists(STAGE_DIR):
        shutil.rmtree(STAGE_DIR)
    os.makedirs(os.path.join(STAGE_DIR, "files"))
    try:
        total = len(todo)
        nbytes = 0
        for i, (rel, f) in enumerate(todo):
            got = None
            errs = []
            for tpl in file_url_templates():
                url = tpl.format(repo=rp, gitee_repo=gitee_repo(), tag=tag, path=rel)
                try:
                    data = _get(url, timeout)
                    if hashlib.sha256(data).hexdigest() != f.get("sha256"):
                        errs.append("sha256 不符")
                        continue
                    got = data
                    break
                except Exception as ex:
                    errs.append(str(ex)[:24])
            if got is None:
                raise UpdateError("下载 %s 失败（%s）" % (rel, errs[-1] if errs else "?"))
            dst = os.path.join(STAGE_DIR, "files", *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as g:
                g.write(got)
            nbytes += len(got)
            if progress:
                progress((i + 1) / total if total else 1.0)
        meta = {"version": manifest.get("version"), "tag": tag, "repo": rp, "from": VERSION,
                "files": [{"path": rel, "sha256": f["sha256"]} for rel, f in todo]}
        with open(os.path.join(STAGE_DIR, "manifest.json"), "w", encoding="utf-8") as g:
            json.dump(meta, g, ensure_ascii=False)
        return total, nbytes
    except Exception:
        shutil.rmtree(STAGE_DIR, ignore_errors=True)
        raise


def has_pending():
    return os.path.isfile(os.path.join(STAGE_DIR, "manifest.json"))


def pending_info():
    try:
        with open(os.path.join(STAGE_DIR, "manifest.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------- 应用 ------
def apply_pending():
    """把 _update_pending/files 覆盖到程序目录；被覆盖的旧文件先备份到 _backup/update_<from>/。
       任一文件失败 → 回滚已覆盖的，抛 UpdateError。返回 from 版本号。"""
    mp = os.path.join(STAGE_DIR, "manifest.json")
    if not os.path.isfile(mp):
        raise UpdateError("没有待安装的更新")
    with open(mp, encoding="utf-8") as f:
        meta = json.load(f)
    from_ver = str(meta.get("from") or VERSION)
    bak_root = os.path.join(BACKUP_ROOT, "update_" + from_ver)
    copied = []
    try:
        for f in meta.get("files", []):
            rel = _safe_rel(f["path"])
            src = os.path.join(STAGE_DIR, "files", *rel.split("/"))
            if not os.path.isfile(src):
                raise UpdateError("待安装文件缺失：" + rel)
            if sha256_file(src) != f["sha256"]:
                raise UpdateError("待安装文件校验失败：" + rel)
            dst = os.path.join(HERE, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            b = None
            if os.path.isfile(dst):
                b = os.path.join(bak_root, *rel.split("/"))
                os.makedirs(os.path.dirname(b), exist_ok=True)
                shutil.copy2(dst, b)
            shutil.copy2(src, dst)
            copied.append((dst, b))
        shutil.rmtree(STAGE_DIR, ignore_errors=True)
        return from_ver
    except Exception:
        for dst, b in reversed(copied):
            try:
                if b:
                    shutil.copy2(b, dst)
            except Exception:
                pass
        raise


# ---------------------------------------------------------------- CLI -------
def _wait_pid(pid, sec=10.0):
    t = time.time()
    while time.time() - t < sec:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        except Exception:
            return True
        time.sleep(0.15)
    return False


def _cli():
    import subprocess
    args = sys.argv[1:]
    if "--apply" not in args:
        return
    if "--wait-pid" in args:
        try:
            _wait_pid(int(args[args.index("--wait-pid") + 1]))
        except Exception:
            pass
    time.sleep(0.25)
    try:
        apply_pending()
    except Exception as ex:
        try:
            with open(os.path.join(HERE, "_update_error.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%F %T ") + "apply failed: %s\n" % ex)
        except Exception:
            pass
    if "--restart" in args:
        try:
            subprocess.Popen([sys.executable, os.path.join(HERE, "app.py")], cwd=HERE, close_fds=True)
        except Exception:
            pass


if __name__ == "__main__":
    _cli()
