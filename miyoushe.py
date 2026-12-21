# -*- coding: utf-8 -*-
"""星布谷地小助手 · 米游社模块（星布谷地）

功能：
  * 米游社网页通道扫码登录（token_types=4，直接下发 ltoken_v2 / cookie_token_v2）
  * 读取本人账号绑定的星布谷地角色、星球名片（万象收藏 / 露卡树 / 友邻…）
  * 手动每日签到（不包含任何自动签到定时器）
  * 凭证用 Windows DPAPI 加密后保存在本机 mys_state.json，不出现在日志中

本模块只做只读查询与「用户点击后」的一次签到请求，不保存账号密码。
"""
from __future__ import annotations

import base64
import copy
import ctypes
import hashlib
import json
import os
import random
import string
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "mys_state.json")
_VENDOR = os.path.join(HERE, "vendor")
if _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)

APP_VERSION = "2.109.0"
SALT = "d9200c846b10886e8c874fc33c8f308b"
BBS_VERSION = "2.106.2"
UA = ("Mozilla/5.0 (Linux; Android 12; Unspecified Device) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Version/4.0 Chrome/103.0.5060.129 Mobile Safari/604.1 miHoYoBBS/" + APP_VERSION)
UA_QR = ("Mozilla/5.0 (Linux; Android 12; Unspecified Device) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Version/4.0 Chrome/103.0.5060.129 Mobile Safari/604.1 miHoYoBBS/" + APP_VERSION)

PASSPORT_WEB = "https://passport-api.miyoushe.com"
TAKUMI = "https://api-takumi.mihoyo.com"
RECORD_BASE = TAKUMI + "/event/game_record_hyg"
ACT_ID = "e202611241658231"
GAME_BIZ = "hyg_cn"
GAME_ID = 10
GAME_UID_FALLBACK = "101166117"

CRED_NAMES = ["ltoken_v2", "ltoken", "ltuid_v2", "ltuid", "ltmid_v2", "ltmid", "stoken_v2", "stoken", "stuid",
              "mid", "cookie_token_v2", "cookie_token", "account_id_v2", "account_mid_v2", "account_id",
              "login_ticket", "login_uid"]

LOGIN_EXPIRED = {-100, -111, 10001, 10010, -464, -3235, -5300}
CAPTCHA_CODES = {1034, -999}

CATEGORY_NAME = {"动物": "生物", "食物": "菜肴", "材料": "杂物"}
CATEGORY_COLOR = {"生物": (72, 178, 162, 255), "植物": (116, 176, 86, 255), "菜肴": (212, 160, 60, 255),
                  "家具": (196, 134, 86, 255), "服饰": (198, 126, 118, 255), "杂物": (128, 146, 214, 255)}


class MysError(Exception):
    def __init__(self, message, retcode=None):
        super().__init__(message)
        self.message = message
        self.retcode = retcode


# ---------------------------------------------------------------- DPAPI --------
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(raw: bytes, protect: bool) -> bytes:
    """Windows DPAPI 加/解密（仅当前 Windows 用户可解）。"""
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(in_blob), "xbgd-mys", None, None, None, 0,
                                      ctypes.byref(out_blob))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0,
                                        ctypes.byref(out_blob))
    if not ok:
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _encrypt_text(text: str) -> str:
    return base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode("ascii")


def _decrypt_text(token: str) -> str:
    return _dpapi(base64.b64decode(token), False).decode("utf-8")


# ---------------------------------------------------------------- helpers ------
def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _new_device():
    fp = "".join(random.choice("0123456789abcdef") for _ in range(13))
    return {"id": str(__import__("uuid").uuid4()), "fp": fp}


def _ds1():
    t = int(time.time())
    r = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(6))
    h = hashlib.md5(("salt=%s&t=%d&r=%s" % (SALT, t, r)).encode()).hexdigest()
    return "%d,%s,%s" % (t, r, h)


def _parse_set_cookie(lines):
    out = {}
    for line in lines or []:
        if not isinstance(line, str):
            continue
        head = line.split(";", 1)[0]
        if "=" not in head:
            continue
        k, v = head.split("=", 1)
        k = k.strip(); v = v.strip()
        if k and v:
            out[k] = v
    return out


def _store_token(cookies, t):
    if not isinstance(t, dict):
        return
    tok = t.get("token")
    if not isinstance(tok, str) or not tok:
        return
    by_name = {"stoken": 1, "ltoken": 2, "cookie_token": 4}
    typ = t.get("token_type") if isinstance(t.get("token_type"), int) else by_name.get(t.get("name"))
    if typ not in (1, 2, 4):
        return
    name = {1: "stoken", 2: "ltoken", 4: "cookie_token"}[typ]
    v2 = tok.startswith("v2_")
    cookies[(name + "_v2") if v2 else name] = tok


def _request_json(url, headers, data=None, method=None, timeout=20):
    """返回 (json, set_cookie_lines)。失败抛 MysError（只含简短中文信息，不带凭据）。"""
    body = data.encode("utf-8") if isinstance(data, str) else data
    req = urllib.request.Request(url, data=body, headers=headers,
                                 method=method or ("POST" if body is not None else "GET"))
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        txt = resp.read().decode("utf-8", "replace")
        setc = resp.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", "replace")
        setc = (e.headers.get_all("Set-Cookie") or []) if e.headers else []
    except Exception as e:
        raise MysError("网络异常，请稍后重试")
    try:
        j = json.loads(txt)
    except Exception:
        raise MysError("接口返回异常（非 JSON）")
    if not isinstance(j, dict):
        raise MysError("接口返回异常")
    return j, setc


# ---------------------------------------------------------------- service -----
class MiYouSheService:
    def __init__(self, state_path=STATE_PATH):
        self.state_path = state_path
        self._lock = threading.RLock()
        self.state = self._load()

    # ---- persistence
    def _default_state(self):
        return {"v": 1, "cookies": {}, "account": {}, "device": {}, "role": {}, "profile": {}, "sign": {},
                "awards": [], "last_reward": None, "updated_at": 0, "last_error": ""}

    def _load(self):
        st = self._default_state()
        try:
            with open(self.state_path, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            return st
        if not isinstance(raw, dict):
            return st
        for k in ("account", "device", "role", "profile", "sign"):
            if isinstance(raw.get(k), dict):
                st[k] = raw[k]
        if isinstance(raw.get("awards"), list):
            st["awards"] = raw["awards"]
        st["last_reward"] = raw.get("last_reward")
        st["updated_at"] = raw.get("updated_at") or 0
        st["last_error"] = raw.get("last_error") or ""
        enc = raw.get("cookies_enc") or ""
        if enc:
            try:
                cookies = json.loads(_decrypt_text(enc))
                if isinstance(cookies, dict):
                    st["cookies"] = {k: v for k, v in cookies.items() if k in CRED_NAMES and isinstance(v, str)}
            except Exception:
                st["cookies"] = {}
        return st

    def save(self):
        with self._lock:
            raw = {k: v for k, v in self.state.items() if k != "cookies"}
            try:
                raw["cookies_enc"] = _encrypt_text(json.dumps(self.state.get("cookies") or {}))
            except Exception:
                raw["cookies_enc"] = ""
            tmp = self.state_path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(raw, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.state_path)
            except Exception:
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except Exception:
                    pass

    # ---- basic state
    def logged_in(self):
        c = self.state.get("cookies") or {}
        return bool(c.get("ltoken_v2") or c.get("ltoken") or c.get("cookie_token_v2") or c.get("cookie_token"))

    def ensure_device(self):
        if not self.state.get("device") or not self.state["device"].get("id"):
            self.state["device"] = _new_device()
            self.save()
        return self.state["device"]

    def _cookie_header(self):
        c = dict(self.state.get("cookies") or {})
        acc = self.state.get("account") or {}
        aid = str(acc.get("aid") or c.get("account_id_v2") or c.get("account_id") or c.get("ltuid_v2") or "")
        mid = str(acc.get("mid") or c.get("account_mid_v2") or c.get("ltmid_v2") or "")
        if aid:
            for n in ("ltuid", "ltuid_v2", "account_id", "account_id_v2", "stuid", "login_uid"):
                c.setdefault(n, aid)
        if mid:
            for n in ("mid", "ltmid_v2", "account_mid_v2"):
                c.setdefault(n, mid)
        return "; ".join("%s=%s" % (k, v) for k, v in c.items() if v)

    def _api_headers(self):
        dev = self.state.get("device") or {}
        return {
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "DS": _ds1(),
            "x-rpc-app_version": APP_VERSION,
            "x-rpc-client_type": "5",
            "x-rpc-device_id": dev.get("id", ""),
            "x-rpc-device_fp": dev.get("fp", ""),
            "x-rpc-device_name": "Xiaomi MI 6",
            "x-rpc-device_model": "Mi 6",
            "x-rpc-sys_version": "12",
            "x-rpc-channel": "miyousheluodi",
            "x-rpc-platform": "android",
            "x-rpc-signgame": "hyg",
            "Origin": "https://act.mihoyo.com",
            "Referer": "https://act.mihoyo.com/",
            "X-Requested-With": "com.mihoyo.hyperion",
            "Cookie": self._cookie_header(),
        }

    def _record_headers(self):
        dev = self.state.get("device") or {}
        h = {
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "x-rpc-app_version": APP_VERSION,
            "x-rpc-client_type": "5",
            "x-rpc-device_id": dev.get("id", ""),
            "x-rpc-device_fp": dev.get("fp", ""),
            "x-rpc-device_name": "Xiaomi MI 6",
            "x-rpc-device_model": "Mi 6",
            "x-rpc-sys_version": "12",
            "x-rpc-channel": "miyousheluodi",
            "x-rpc-platform": "android",
            "x-rpc-game_biz": GAME_BIZ,
            "x-rpc-page": "v1.0.6_/app/hyg-game-record/index.html",
            "x-rpc-lang": "zh-cn",
            "x-rpc-language": "zh-cn",
            "Origin": "https://act.mihoyo.com",
            "Referer": "https://act.mihoyo.com/",
            "Cookie": self._cookie_header(),
        }
        return h

    def _qr_headers(self):
        dev = self.ensure_device()
        return {
            "User-Agent": UA_QR,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Content-Type": "application/json",
            "x-rpc-app_id": "bll8iq97cem8",
            "x-rpc-client_type": "4",
            "x-rpc-device_id": dev["id"],
            "x-rpc-app_version": APP_VERSION,
            "x-rpc-channel": "miyousheluodi",
            "x-rpc-sys_version": "12",
        }

    # ---- QR login
    def create_qr(self):
        try:
            j, _ = _request_json(PASSPORT_WEB + "/account/ma-cn-passport/web/createQRLogin",
                                 self._qr_headers(), "{}", "POST")
        except MysError as e:
            return {"ok": False, "message": e.message}
        if j.get("retcode") != 0:
            return {"ok": False, "message": str(j.get("message") or "生成二维码失败")}
        data = j.get("data") or {}
        url, ticket = data.get("url"), data.get("ticket")
        if not url or not ticket:
            return {"ok": False, "message": "二维码接口没有返回链接"}
        return {"ok": True, "url": url, "ticket": ticket}

    def poll_qr(self, ticket):
        """返回 {status: created/scanned/confirmed/expired/error, cookies, user_info, message}。"""
        q = "ticket=" + urllib.parse.quote(ticket)
        body = json.dumps({"ticket": ticket}, separators=(",", ":"))
        try:
            j, setc = _request_json(PASSPORT_WEB + "/account/ma-cn-passport/web/queryQRLoginStatus?" + q,
                                    self._qr_headers(), body, "POST")
        except MysError as e:
            return {"status": "error", "message": e.message}
        d = j.get("data") or {}
        raw = str(d.get("status") or "").lower()
        retcode = j.get("retcode")
        cookies = {k: v for k, v in _parse_set_cookie(setc).items() if k in CRED_NAMES}
        for t in d.get("tokens") or []:
            _store_token(cookies, t)
        inv = d.get("cookies")
        if isinstance(inv, list):
            for line in inv:
                if isinstance(line, str):
                    cookies.update({k: v for k, v in _parse_set_cookie([line]).items() if k in CRED_NAMES})
                elif isinstance(line, dict):
                    _store_token(cookies, line)
        if isinstance(d.get("token"), dict):
            _store_token(cookies, d["token"])
        if raw == "expired" or retcode in (-3501, -3505):
            return {"status": "expired", "message": "二维码已过期", "cookies": cookies}
        if raw in ("scanned", "scannedwaitingconfirmation"):
            return {"status": "scanned", "message": "已扫码，请在手机上确认登录", "cookies": cookies}
        if raw == "confirmed":
            ui = d.get("user_info") or {}
            info = {k: ui.get(k) for k in ("aid", "mid", "account_name") if k in ui}
            return {"status": "confirmed", "message": "登录成功", "cookies": cookies, "user_info": info}
        if retcode != 0:
            return {"status": "error", "message": str(j.get("message") or "登录失败"), "cookies": cookies}
        return {"status": "created", "message": "等待扫码…", "cookies": cookies}

    def adopt_qr_login(self, result):
        """保存扫码确认得到的 cookies 与账号信息（不保存任何密码）。"""
        cookies = {k: v for k, v in (result.get("cookies") or {}).items() if k in CRED_NAMES and v}
        ui = result.get("user_info") or {}
        with self._lock:
            self.state["cookies"] = cookies
            self.state["account"] = {"aid": str(ui.get("aid") or ""), "mid": str(ui.get("mid") or ""),
                                     "account_name": str(ui.get("account_name") or "")}
            self.state["role"] = {}
            self.state["profile"] = {}
            self.state["sign"] = {}
            self.state["awards"] = []
            self.state["last_reward"] = None
            self.state["last_error"] = ""
            self.state["updated_at"] = 0
            self.save()
        return self.logged_in()

    def make_qr_image(self, url):
        """用内嵌 python-qrcode 生成本地二维码 PIL 图（不经过任何第三方服务）。"""
        import qrcode
        qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=4, border=2)
        qr.add_data(url)
        qr.make(fit=True)
        im = qr.make_image(fill_color="black", back_color="white")
        return im.get_image().convert("RGB")

    # ---- logout / expired
    def clear_session(self, reason=""):
        with self._lock:
            self.state["cookies"] = {}
            self.state["account"] = {}
            self.state["role"] = {}
            self.state["profile"] = {}
            self.state["sign"] = {}
            self.state["awards"] = []
            self.state["last_reward"] = None
            self.state["updated_at"] = 0
            self.state["last_error"] = reason or ""
            self.save()

    def logout(self):
        self.clear_session("")

    # ---- data fetch
    def _get_api(self, url):
        j, _ = _request_json(url, self._api_headers())
        return j

    def _get_record(self, path, role):
        q = urllib.parse.urlencode({"uid": role.get("game_uid", ""), "region": role.get("region", ""),
                                    "game_id": GAME_ID})
        j, _ = _request_json(RECORD_BASE + path + "?" + q, self._record_headers())
        return j

    def _check_ret(self, j, what="请求"):
        rc = j.get("retcode")
        if rc != 0:
            msg = str(j.get("message") or ("retcode %s" % rc))
            if rc in LOGIN_EXPIRED:
                raise MysError("登录已失效，请重新扫码登录", rc)
            raise MysError(msg, rc)
        return j.get("data") or {}

    def refresh_all(self):
        """重新读取角色列表、签到状态、星球名片（只读，不签到）。"""
        if not self.logged_in():
            return {"ok": False, "need_login": True, "message": "请先扫码登录"}
        try:
            # 1) 绑定角色
            j = self._get_api(TAKUMI + "/binding/api/getUserGameRolesByCookie?game_biz=" + GAME_BIZ)
            data = self._check_ret(j)
            roles = data.get("list") or []
            hyg_roles = [r for r in roles if r.get("game_biz") == GAME_BIZ] or roles
            if not hyg_roles:
                with self._lock:
                    self.state["role"] = {}
                    self.state["profile"] = {}
                    self.state["sign"] = {}
                    self.state["updated_at"] = time.time()
                    self.save()
                return {"ok": False, "need_login": False, "message": "这个米游社账号还没有绑定星布谷地角色"}
            r0 = next((r for r in hyg_roles if r.get("is_chosen")), hyg_roles[0])
            role = {"game_uid": str(r0.get("game_uid") or ""), "region": str(r0.get("region") or ""),
                    "nickname": str(r0.get("nickname") or ""), "region_name": str(r0.get("region_name") or ""),
                    "level": r0.get("level") or 0}

            # 2) 签到活动数据（本月奖励列表）
            home = self._check_ret(self._get_api(
                TAKUMI + "/event/luna/hyg/home?act_id=%s&lang=zh-cn" % ACT_ID))
            awards = [{"name": str(a.get("name") or ""), "cnt": int(a.get("cnt") or 1)}
                      for a in (home.get("awards") or [])]

            # 3) 今日签到状态
            info = self._check_ret(self._get_api(
                TAKUMI + "/event/luna/hyg/info?act_id=%s&lang=zh-cn&region=%s&uid=%s" % (
                    ACT_ID, urllib.parse.quote(role["region"]), urllib.parse.quote(role["game_uid"]))))
            sign = {"is_sign": bool(info.get("is_sign")), "today": str(info.get("today") or _today()),
                    "total_sign_day": int(info.get("total_sign_day") or 0),
                    "sign_cnt_missed": int(info.get("sign_cnt_missed") or 0),
                    "month": int(home.get("month") or time.localtime().tm_mon)}

            # 4) 星球名片：基础信息 + 万象收藏/友邻
            basic = self._check_ret(self._get_record("/api/hyg/role/basicInfo", role))
            idx = self._check_ret(self._get_record("/api/hyg/index", role))
            codex = idx.get("codex") or {}
            tp = codex.get("total_progress") or {}
            cats = []
            for c in codex.get("list") or []:
                nm = str(c.get("name") or "")
                nm = CATEGORY_NAME.get(nm, nm)
                cats.append({"name": nm, "cur": int(c.get("cur") or 0), "total": int(c.get("total") or 0),
                             "id": c.get("id") or 0, "type": c.get("codex_type") or 0})
            neighbors = [str(n.get("name_mi18n") or "") for n in (idx.get("npc_list") or []) if n.get("name_mi18n")]
            profile = {
                "nickname": str(basic.get("nickname") or role["nickname"]),
                "game_uid": role["game_uid"], "region": role["region"], "region_name": role["region_name"],
                "galaxy_name": str(basic.get("galaxy_name") or ""),
                "galaxy_type": basic.get("galaxy_type"),
                "main_land_name": str(basic.get("main_land_name") or ""),
                "cumulative_login_days": int(basic.get("cumulative_login_days") or 0),
                "planet_tree_level": int(basic.get("planet_tree_level") or 0),
                "house_score": str(codex.get("most_recent_score") or (idx.get("achievement") or {}).get("most_recent_score") or ""),
                "codex_score": str(codex.get("codex_score") or ""),
                "total_cur": int(tp.get("cur") or 0), "total_total": int(tp.get("total") or 0),
                "total_percent": float(tp.get("percent") or 0),
                "categories": cats, "neighbors": neighbors,
                "avatar_url": str(basic.get("avatar") or ""),
                "is_online": bool(basic.get("is_online")),
            }
            with self._lock:
                self.state["role"] = role
                self.state["profile"] = profile
                self.state["sign"] = sign
                self.state["awards"] = awards
                self.state["updated_at"] = time.time()
                self.state["last_error"] = ""
                self.save()
            return {"ok": True, "message": "已更新"}
        except MysError as e:
            if e.retcode in LOGIN_EXPIRED:
                self.clear_session("登录已失效，请重新扫码登录")
                return {"ok": False, "need_login": True, "message": "登录已失效，请重新扫码登录"}
            return {"ok": False, "need_login": False, "message": e.message}

    def sign_today(self):
        """手动签到：只在用户点击时调用一次；不重试、不自动、不批量。"""
        if not self.logged_in():
            return {"ok": False, "need_login": True, "message": "请先扫码登录"}
        sign = self.state.get("sign") or {}
        if sign.get("today") == _today() and sign.get("is_sign"):
            return {"ok": True, "already": True, "message": "今天已经签过啦"}
        role = self.state.get("role") or {}
        if not role.get("game_uid"):
            return {"ok": False, "message": "还没有角色数据，请先点刷新"}
        body = json.dumps({"act_id": ACT_ID, "region": role["region"], "uid": role["game_uid"]},
                          separators=(",", ":"))
        headers = self._api_headers()
        headers["Content-Type"] = "application/json"
        try:
            j, _ = _request_json(TAKUMI + "/event/luna/hyg/sign?act_id=%s&lang=zh-cn" % ACT_ID, headers, body, "POST")
        except MysError as e:
            return {"ok": False, "message": e.message}
        rc = j.get("retcode")
        if rc == 0:
            old = int(sign.get("total_sign_day") or 0)
            awards = self.state.get("awards") or []
            award = awards[old] if 0 <= old < len(awards) else None
            with self._lock:
                s = dict(sign)
                s.update({"is_sign": True, "today": _today(), "total_sign_day": old + 1})
                self.state["sign"] = s
                self.state["last_reward"] = award
                self.save()
            # 只重新读取一次签到状态校准（只读，不重签）
            try:
                self.refresh_sign_only()
            except Exception:
                pass
            txt = "签到成功"
            if award:
                txt += "：%s ×%d" % (award.get("name", ""), int(award.get("cnt", 1)))
            return {"ok": True, "already": False, "reward": award, "message": txt}
        if rc == -5003:
            with self._lock:
                s = dict(sign)
                s.update({"is_sign": True, "today": _today()})
                self.state["sign"] = s
                self.save()
            try:
                self.refresh_sign_only()
            except Exception:
                pass
            return {"ok": True, "already": True, "message": "今天已经签过啦"}
        if rc in LOGIN_EXPIRED:
            self.clear_session("登录已失效，请重新扫码登录")
            return {"ok": False, "need_login": True, "message": "登录已失效，请重新扫码登录"}
        if rc in CAPTCHA_CODES:
            return {"ok": False, "retcode": rc,
                    "message": "米游社要求人机验证，请打开米游社 App 手动签到"}
        return {"ok": False, "retcode": rc, "message": str(j.get("message") or "签到失败，请稍后再试")}

    def refresh_sign_only(self):
        """只刷新签到状态与奖励表（用于签到成功后的校准 / 手动刷新时顺带）。"""
        role = self.state.get("role") or {}
        if not (self.logged_in() and role.get("game_uid")):
            return {"ok": False}
        try:
            home = self._check_ret(self._get_api(
                TAKUMI + "/event/luna/hyg/home?act_id=%s&lang=zh-cn" % ACT_ID))
            info = self._check_ret(self._get_api(
                TAKUMI + "/event/luna/hyg/info?act_id=%s&lang=zh-cn&region=%s&uid=%s" % (
                    ACT_ID, urllib.parse.quote(role["region"]), urllib.parse.quote(role["game_uid"]))))
        except MysError as e:
            if e.retcode in LOGIN_EXPIRED:
                self.clear_session("登录已失效，请重新扫码登录")
                return {"ok": False, "need_login": True, "message": "登录已失效，请重新扫码登录"}
            return {"ok": False, "message": e.message}
        awards = [{"name": str(a.get("name") or ""), "cnt": int(a.get("cnt") or 1)}
                  for a in (home.get("awards") or [])]
        sign = {"is_sign": bool(info.get("is_sign")), "today": str(info.get("today") or _today()),
                "total_sign_day": int(info.get("total_sign_day") or 0),
                "sign_cnt_missed": int(info.get("sign_cnt_missed") or 0),
                "month": int(home.get("month") or time.localtime().tm_mon)}
        with self._lock:
            self.state["sign"] = sign
            self.state["awards"] = awards
            self.state["updated_at"] = time.time()
            self.save()
        return {"ok": True}

    # ---- view model for UI（不含 cookies）
    def view(self):
        with self._lock:
            st = self.state
            sign = copy.deepcopy(st.get("sign") or {})
            prof = copy.deepcopy(st.get("profile") or {})
            awards = copy.deepcopy(st.get("awards") or [])
            today_award = None
            if not sign.get("is_sign") and awards:
                i = int(sign.get("total_sign_day") or 0)
                if 0 <= i < len(awards):
                    today_award = awards[i]
            return {"logged_in": self.logged_in(), "profile": prof, "sign": sign,
                    "today_award": today_award, "role": copy.deepcopy(st.get("role") or {}),
                    "account": {k: (st.get("account") or {}).get(k) for k in ("aid", "mid")},
                    "last_reward": copy.deepcopy(st.get("last_reward")),
                    "updated_at": st.get("updated_at") or 0,
                    "last_error": st.get("last_error") or ""}
