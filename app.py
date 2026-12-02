#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OpenList 掌机壳（Apple 风格自绘界面）。

结构
- 拉起 openlist 子进程（127.0.0.1:5244），退出时收掉。
- 本地起一个小桥接服务（127.0.0.1:5250），对外只服务三类请求：
    /                → ui 目录里的静态页面
    /api/list?path=  → 代持 token 调 OpenList 的 /api/fs/list，返回精简 JSON
    /api/dl?path=    → 代理 /d 下载流，交给 WebKit 的下载器落盘
- GTK4 + WebKit 载入这个页面；手柄按键翻译成 window.__luInput(act)。
"""
import base64
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
import sys
import threading
import time
import sqlite3
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, Gtk, WebKit  # noqa: E402

HOME = os.path.expanduser("~")
LOG = os.path.join(HOME, ".local/state/openlist-app.log")
ROOT = os.path.dirname(os.path.abspath(__file__))
UI_DIR = os.path.join(ROOT, "ui")
BIN = os.path.join(HOME, ".local/opt/openlist/openlist")
DATA = os.path.join(HOME, ".local/share/openlist")
DL_DIR = os.path.join(HOME, "Downloads")

OL_PORT = 5244
UI_PORT = 5250
USER, PWD = "wann.", "a432108564"

TOKEN = {"v": ""}
APP = {"v": None}
PENDING_LOGIN = {"kind": "", "spec": ""}


def log(*a):
    line = " ".join(str(x) for x in a)
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + line + "\n")
    except Exception:  # noqa: BLE001
        pass


def ol_ready():
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/" % OL_PORT, timeout=2):
            return True
    except Exception:  # noqa: BLE001
        return False


def login():
    body = json.dumps({"username": USER, "password": PWD}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/api/auth/login" % OL_PORT, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            TOKEN["v"] = (json.loads(r.read().decode()).get("data") or {}).get("token", "")
        log("[auth] 登录成功 user=%s" % USER)
    except Exception as exc:  # noqa: BLE001
        log("[auth] 登录失败，按访客进入：", exc)


def _port_open(port):
    import socket
    s = socket.socket()
    s.settimeout(0.6)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def ensure_server():
    if ol_ready():
        login()
        return None
    # 端口占着但不应答：多半是上次被中断留下的僵尸进程，清掉再起
    if _port_open(OL_PORT):
        log("[boot] 5244 被占但不响应，清理残留进程")
        subprocess.run(["pkill", "-x", "openlist"], timeout=5)
        for _ in range(20):
            if not _port_open(OL_PORT):
                break
            time.sleep(0.25)
    proc = subprocess.Popen([BIN, "--data", DATA, "server"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    for i in range(180):      # 最长等 45 秒：库大的机器冷启动会慢
        if ol_ready():
            log("[boot] openlist 已就绪 pid=%d" % proc.pid)
            login()
            return proc
        if i and i % 20 == 0:
            log("[boot] 仍在等待 openlist 就绪… %d 秒" % int(i * 0.25))
        time.sleep(0.25)
    log("[boot] openlist 启动超时")
    return proc


def fs_list(path):
    body = json.dumps({"path": path, "page": 1, "per_page": 0, "refresh": False}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/api/fs/list" % OL_PORT, data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": TOKEN["v"]})
    with urllib.request.urlopen(req, timeout=45) as r:
        data = json.loads(r.read().decode())
    if data.get("code") != 200:
        raise RuntimeError(data.get("message") or "读取失败")
    content = (data.get("data") or {}).get("content") or []
    items = [{
        "name": c.get("name"),
        "isDir": bool(c.get("is_dir")),
        "size": c.get("size") or 0,
        "modified": c.get("modified") or "",
    } for c in content]
    cfg = load_settings()
    if cfg["hideDots"]:
        items = [i for i in items if not i["name"].startswith(".")]
    key = cfg["sort"]
    if key == "时间":
        items.sort(key=lambda x: (not x["isDir"], str(x["modified"]), x["name"].lower()), reverse=False)
        folders = [i for i in items if i["isDir"]]
        files = [i for i in items if not i["isDir"]]
        files.sort(key=lambda x: str(x["modified"]), reverse=True)
        items = folders + files
    elif key == "大小":
        folders = sorted([i for i in items if i["isDir"]], key=lambda x: x["name"].lower())
        files = sorted([i for i in items if not i["isDir"]], key=lambda x: x["size"], reverse=True)
        items = folders + files
    else:
        items.sort(key=lambda x: (not x["isDir"], x["name"].lower()))
    return items



UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}


def _jsonp(txt):
    i, j = txt.find("("), txt.rfind(")")
    return json.loads(txt[i + 1:j])


def baidu_qr_new():
    ts = int(time.time() * 1000)
    url = ("https://passport.baidu.com/v2/api/getqrcode?lp=pc&qrloginfrom=pc"
           "&gid=1&apiver=v3&tt=%d&tpl=netdisk&callback=cb" % ts)
    req = urllib.request.Request(url, headers=UA)
    d = _jsonp(urllib.request.urlopen(req, timeout=12).read().decode())
    img_url = "https://" + d["imgurl"]
    img = urllib.request.urlopen(urllib.request.Request(img_url, headers=UA), timeout=12).read()
    log("[qr] 百度二维码已生成 sign=%s…" % d["sign"][:8])
    return {"sign": d["sign"], "img": "data:image/png;base64," + base64.b64encode(img).decode()}


def baidu_qr_poll(sign):
    ts = int(time.time() * 1000)
    url = ("https://passport.baidu.com/channel/unicast?channel_id=%s&tpl=netdisk"
           "&apiver=v3&tt=%d&callback=cb" % (sign, ts))
    try:
        txt = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=6).read().decode()
    except Exception:  # noqa: BLE001  这个接口是长轮询，超时=还没扫码
        return {"status": "wait"}
    d = _jsonp(txt)
    errno = d.get("errno")
    if errno == 1:
        return {"status": "wait"}
    if errno == 2:
        return {"status": "scanned"}
    if errno == 0:
        bduss = urllib.parse.unquote(d.get("v") or "")
        # 注意：OpenList 的 BaiduNetdisk 驱动走开放平台（client_id/secret/refresh_token），
        # BDUSS 写进去没用（实测报 empty ClientID or ClientSecret），所以只暂存，不宣称成功。
        _save_bduss(bduss)
        log("[qr] 百度扫码拿到 BDUSS（该驱动需要开放平台凭据，暂不能直接用）")
        return {"status": "ok"}
    return {"status": "unknown", "errno": errno}


BDUSS_FILE = os.path.join(HOME, ".local/share/openlist-app/bduss.txt")


def _save_bduss(v):
    os.makedirs(os.path.dirname(BDUSS_FILE), exist_ok=True)
    with open(BDUSS_FILE, "w", encoding="utf-8") as f:
        f.write(v)


def save_cookie(mount, cookie):
    """把 cookie 写回对应存储的 addition，并让 OpenList 重新加载。"""
    db = os.path.join(DATA, "data.db")
    con = sqlite3.connect(db)
    try:
        cur = con.cursor()
        cur.execute("select id, addition from x_storages where mount_path=?", (mount,))
        row = cur.fetchone()
        if not row:
            raise RuntimeError("存储不存在: " + mount)
        add = json.loads(row[1] or "{}")
        add["cookie"] = cookie
        cur.execute("update x_storages set addition=? where id=?",
                    (json.dumps(add, ensure_ascii=False), row[0]))
        con.commit()
    finally:
        con.close()
    # 让服务重新读配置：优先用 admin 接口，失败就重启进程
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:%d/api/admin/storage/reload" % OL_PORT,
            headers={"Authorization": TOKEN["v"]}, method="POST")
        urllib.request.urlopen(req, timeout=8).read()
        login()
        log("[qr] 存储已重载")
    except Exception as exc:  # noqa: BLE001
        log("[qr] 重载接口失败，改为重启服务:", exc)
        subprocess.run(["pkill", "-x", "openlist"], timeout=3)
        time.sleep(0.6)
        ensure_server()



OL_SALT = "https://github.com/alist-org/alist"


def _pwd_hash(pwd, salt):
    import hashlib
    static = hashlib.sha256(("%s-%s" % (pwd, OL_SALT)).encode()).hexdigest()
    return hashlib.sha256(("%s-%s" % (static, salt)).encode()).hexdigest()


def admin_exists():
    db = os.path.join(DATA, "data.db")
    try:
        con = sqlite3.connect(db)
        cur = con.cursor()
        cur.execute("select count(*) from x_users where role=2 and disabled=0")
        n = cur.fetchone()[0]
        con.close()
        return n > 0
    except Exception:  # noqa: BLE001
        return True


def _set_creds(u, p):
    global USER, PWD
    USER, PWD = u, p


def create_admin(username, pwd):
    """首次设置：建管理员（OpenList 的双层 sha256 算法），并确保访客行存在。"""
    import random
    import string
    if not username or len(username) < 2:
        raise RuntimeError("用户名至少 2 个字符")
    if not pwd or len(pwd) < 6:
        raise RuntimeError("密码至少 6 位")
    salt = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(16))
    db = os.path.join(DATA, "data.db")
    con = sqlite3.connect(db)
    try:
        cur = con.cursor()
        cur.execute("select id from x_users where username=?", (username,))
        row = cur.fetchone()
        if row:
            cur.execute("update x_users set pwd_hash=?, salt=?, role=2, disabled=0, permission=-1 where id=?",
                        (_pwd_hash(pwd, salt), salt, row[0]))
        else:
            cur.execute("""insert into x_users
              (username,pwd_hash,pwd_ts,salt,password,base_path,role,disabled,permission,otp_secret,sso_id,authn,allow_ldap)
              values (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (username, _pwd_hash(pwd, salt), int(time.time()), salt, "", "/", 2, 0, -1, "", "", "[]", 1))
        cur.execute("select count(*) from x_users where username='guest'")
        if cur.fetchone()[0] == 0:
            gsalt = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(16))
            cur.execute("""insert into x_users
              (username,pwd_hash,pwd_ts,salt,password,base_path,role,disabled,permission,otp_secret,sso_id,authn,allow_ldap)
              values (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        ("guest", _pwd_hash("guest", gsalt), 0, gsalt, "", "/", 1, 0, -1, "", "", "[]", 1))
        con.commit()
    finally:
        con.close()
    log("[init] 管理员已创建: %s" % username)



SETTINGS_FILE = os.path.join(HOME, ".local/share/openlist-app/settings.json")
DEFAULT_SETTINGS = {"tile": "标准", "sort": "名称", "hideDots": True}


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        d = {}
    out = dict(DEFAULT_SETTINGS)
    out.update({k: v for k, v in d.items() if k in DEFAULT_SETTINGS})
    return out


def save_settings(patch):
    cur = load_settings()
    cur.update({k: v for k, v in patch.items() if k in DEFAULT_SETTINGS})
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False)
    return cur



# ─────────────────────── zip 安装：游戏 / Decky 插件 ───────────────────────
APPS_DIR = os.path.join(HOME, ".local/share/levelup-apps")
PLUGIN_DIR = os.path.join(HOME, "homebrew/plugins")
VDF_GLOB = os.path.join(HOME, ".local/share/Steam/userdata/*/config/shortcuts.vdf")


def _slug(name):
    base = os.path.splitext(os.path.basename(name))[0]
    base = re.sub(r"[^\w\u4e00-\u9fa5.+-]+", "-", base).strip("-")
    return base or "app"


def fs_get(path):
    """拿文件的下载直链。/d 接口用 header 鉴权会 401，必须走 fs/get 拿带 sign 的 raw_url。"""
    body = json.dumps({"path": path}).encode()
    req = urllib.request.Request("http://127.0.0.1:%d/api/fs/get" % OL_PORT, data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": TOKEN["v"]})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.loads(r.read().decode())
    if d.get("code") != 200:
        raise RuntimeError(d.get("message") or "取直链失败")
    return d["data"]


def _open_raw(path):
    if path == BD_MOUNT or path.startswith(BD_MOUNT + "/"):
        inner = path[len(BD_MOUNT):] or "/"
        url = bd_dlink(inner)
        req = urllib.request.Request(url, headers={"Cookie": _bd_cookie(), "User-Agent": BD_UA,
                                                   "Referer": "https://pan.baidu.com/"})
        return urllib.request.urlopen(req, timeout=60), {"size": 0, "name": os.path.basename(path)}
    data = fs_get(path)
    url = data.get("raw_url")
    if not url:
        raise RuntimeError("没有拿到下载直链")
    return urllib.request.urlopen(url, timeout=60), data


def _fetch_to_tmp(path):
    resp, _ = _open_raw(path)
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    with os.fdopen(fd, "wb") as f, resp:
        shutil.copyfileobj(resp, f, 256 * 1024)
    return tmp


def _extract(zip_path, dest):
    """解压；如果压缩包里套了一层同名目录，就把那层扒掉。"""
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        roots = {n.split("/")[0] for n in names if n and not n.startswith("__MACOSX")}
        single = len(roots) == 1 and all("/" in n for n in names if n.strip("/"))
        for m in z.infolist():
            raw = m.filename
            if not raw or raw.startswith("__MACOSX"):
                continue
            target = raw.split("/", 1)[1] if single and "/" in raw else raw
            if not target:
                continue
            out = os.path.join(dest, target)
            if raw.endswith("/"):
                os.makedirs(out, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(m) as src, open(out, "wb") as f:
                shutil.copyfileobj(src, f)
            mode = (m.external_attr >> 16) & 0o777
            os.chmod(out, mode | 0o600)
    return dest


def _find_exe(root):
    """猜主程序：优先可执行位的脚本/AppImage，其次名字像主程序的。"""
    cand = []
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            fp = os.path.join(dirpath, f)
            low = f.lower()
            if low.endswith((".sh", ".appimage", ".x86_64", ".aarch64")) or os.access(fp, os.X_OK):
                cand.append(fp)
    if not cand:
        return ""
    cand.sort(key=lambda p: (p.count("/"), -os.path.getsize(p)))
    return cand[0]


def _vdf_parse(d):
    pos = 0

    def key():
        nonlocal pos
        q = d.index(b"\x00", pos)
        r = d[pos:q].decode("utf-8", "replace")
        pos = q + 1
        return r

    def dic():
        nonlocal pos
        o = {}
        while True:
            t = d[pos]
            if t == 0x08:
                pos += 1
                return o
            pos += 1
            k = key()
            if t == 0x00:
                o[k] = dic()
            elif t == 0x01:
                q = d.index(b"\x00", pos)
                o[k] = d[pos:q].decode("utf-8", "replace")
                pos = q + 1
            elif t == 0x02:
                o[k] = struct.unpack("<i", d[pos:pos + 4])[0]
                pos += 4
    pos = 1
    k = key()
    return {k: dic()}


def _vdf_ser(dct):
    out = bytearray()
    for k, v in dct.items():
        if isinstance(v, dict):
            out += b"\x00" + k.encode() + b"\x00" + _vdf_ser(v) + b"\x08"
        elif isinstance(v, str):
            out += b"\x01" + k.encode() + b"\x00" + v.encode() + b"\x00"
        elif isinstance(v, int):
            out += b"\x02" + k.encode() + b"\x00" + struct.pack("<i", v)
    return bytes(out)


def add_steam_shortcut(name, exe, icon=""):
    """加一个非 Steam 游戏；写入前做"原样序列化必须逐字节相同"的自检。"""
    import glob
    import zlib
    files = glob.glob(VDF_GLOB)
    if not files:
        raise RuntimeError("找不到 shortcuts.vdf（Steam 没登录过？）")
    vdf = files[0]
    data = open(vdf, "rb").read()
    root = _vdf_parse(data)
    sh = root["shortcuts"]
    assert b"\x00shortcuts\x00" + _vdf_ser(sh) + b"\x08\x08" == data, "vdf 写回校验不通过"

    for v in sh.values():
        if isinstance(v, dict) and v.get("Exe") == exe:
            return {"appid": v.get("appid"), "added": False}

    appid = (zlib.crc32((exe + name).encode()) | 0x80000000) & 0xFFFFFFFF
    signed = appid - (1 << 32) if appid >= (1 << 31) else appid
    idx = str(max([int(k) for k in sh] or [-1]) + 1)
    sh[idx] = {
        "appid": signed, "AppName": name, "Exe": exe,
        "StartDir": os.path.dirname(exe) or HOME, "icon": icon,
        "ShortcutPath": "", "LaunchOptions": "",
        "IsHidden": 0, "AllowDesktopConfig": 1, "AllowOverlay": 1,
        "OpenVR": 0, "Devkit": 0, "DevkitGameID": "",
        "LastPlayTime": 0, "FlatpakAppID": "", "tags": "",
    }
    out = b"\x00shortcuts\x00" + _vdf_ser(sh) + b"\x08\x08"
    shutil.copy2(vdf, vdf + ".bak-install-" + time.strftime("%H%M%S"))
    open(vdf, "wb").write(out)
    log("[install] 已写入 Steam 快捷方式 %s（appid %d）" % (name, appid))
    return {"appid": appid, "added": True, "grid": (appid << 32) | 0x02000000}


def _restart_decky():
    """装完插件要让 Decky 重新加载，否则插件列表里看不到。"""
    tries = [["systemctl", "--user", "restart", "plugin_loader"],
             ["sudo", "-n", "systemctl", "restart", "plugin_loader"]]
    for cmd in tries:
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            log("[plugin] Decky 已重载:", " ".join(cmd))
            return True
    log("[plugin] Decky 重载失败（服务名可能不同）")
    return False


PART_RE = re.compile(r"\.(z\d{2}|\d{3})$", re.I)


def _natural(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _storage_cookie(mount):
    db = os.path.join(DATA, "data.db")
    try:
        con = sqlite3.connect(db)
        cur = con.cursor()
        cur.execute("select addition from x_storages where mount_path=?", (mount,))
        row = cur.fetchone()
        con.close()
        return (json.loads(row[0] or "{}").get("cookie") or "") if row else ""
    except Exception:  # noqa: BLE001
        return ""


def set_storage_cookie(mount, cookie, extra=None):
    db = os.path.join(DATA, "data.db")
    con = sqlite3.connect(db)
    try:
        cur = con.cursor()
        cur.execute("select id, addition from x_storages where mount_path=?", (mount,))
        row = cur.fetchone()
        if not row:
            raise RuntimeError("存储不存在: " + mount)
        add = json.loads(row[1] or "{}")
        add["cookie"] = cookie
        if extra:
            add.update(extra)
        cur.execute("update x_storages set addition=? where id=?",
                    (json.dumps(add, ensure_ascii=False), row[0]))
        con.commit()
    finally:
        con.close()


def reload_storages():
    """改完存储必须让 OpenList 重新读配置。
    这个版本的 /api/admin/storage/reload 不存在（返回 SPA 的 HTML，状态还是 200），
    所以直接重启进程最稳——反正只需要几秒。
    """
    log("[stor] 重启 openlist 以应用存储配置")
    subprocess.run(["pkill", "-x", "openlist"], timeout=5)
    for _ in range(40):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/" % OL_PORT, timeout=1)
            time.sleep(0.4)      # 端口还在响应，说明还没退干净
        except Exception:  # noqa: BLE001
            break
    ensure_server()
    log("[stor] 已重载，当前 token 长度 %d" % len(TOKEN["v"] or ""))


def verify_storage(mount):
    """登录后立刻试列目录，别让用户以为成了其实没成。"""
    try:
        items = fs_list(mount)
        return {"ok": True, "count": len(items)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}


def set_storage_fields(mount, fields):
    db = os.path.join(DATA, "data.db")
    con = sqlite3.connect(db)
    try:
        cur = con.cursor()
        cur.execute("select id, addition from x_storages where mount_path=?", (mount,))
        row = cur.fetchone()
        if not row:
            raise RuntimeError("存储不存在: " + mount)
        add = json.loads(row[1] or "{}")
        add.update(fields)
        cur.execute("update x_storages set addition=? where id=?",
                    (json.dumps(add, ensure_ascii=False), row[0]))
        con.commit()
    finally:
        con.close()


def baidu_oauth_url(cid):
    return ("https://openapi.baidu.com/oauth/2.0/authorize?response_type=code&client_id=%s"
            "&redirect_uri=oob&scope=basic,netdisk&display=page" % urllib.parse.quote(cid))


def baidu_exchange(cid, sec, code):
    q = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code,
                                "client_id": cid, "client_secret": sec, "redirect_uri": "oob"})
    with urllib.request.urlopen("https://openapi.baidu.com/oauth/2.0/token?" + q, timeout=20) as r:
        d = json.loads(r.read().decode())
    if not d.get("refresh_token"):
        raise RuntimeError(d.get("error_description") or "换 token 失败")
    set_storage_fields("/百度网盘", {"client_id": cid, "client_secret": sec,
                                     "refresh_token": d["refresh_token"],
                                     "use_online_api": True})
    reload_storages()
    res = verify_storage("/百度网盘")
    return {"ok": True, "verify": res,
            "msg": "百度开放平台授权成功（%s）" % ("可见 %d 项" % res["count"] if res["ok"] else "但列目录失败")}


def login_baidu(spec):
    """spec 形如 client_id,client_secret[,refresh_token]"""
    parts = [x.strip() for x in re.split(r"[,\s]+", spec or "") if x.strip()]
    if len(parts) < 2:
        raise RuntimeError("需要 client_id 和 client_secret（用逗号分隔）")
    fields = {"client_id": parts[0], "client_secret": parts[1]}
    if len(parts) > 2:
        fields["refresh_token"] = parts[2]
    set_storage_fields("/百度网盘", fields)
    reload_storages()
    res = verify_storage("/百度网盘")
    return {"ok": True, "verify": res,
            "msg": "百度网盘凭据已写入（%s）" % ("可见 %d 项" % res["count"] if res["ok"] else "但列目录失败")}


def login_netdisk(kind, cookie):
    if kind == "quark":
        cookie = (cookie or "").strip()
        if "__puus" not in cookie and "__pus" not in cookie:
            raise RuntimeError("cookie 里要包含 __pus 或 __puus")
        old = _storage_cookie("/夸克网盘")
        set_storage_cookie("/夸克网盘", cookie)
        reload_storages()
        res = verify_storage("/夸克网盘")
        if not res["ok"] and old and ("__pus" in old):
            # 新 cookie 不好使就退回旧的，别把能用的登录态弄丢
            log("[login] 新 cookie 验证失败，回滚到旧 cookie")
            set_storage_cookie("/夸克网盘", old)
            reload_storages()
            res2 = verify_storage("/夸克网盘")
            return {"ok": True, "verify": res2, "rolledBack": True,
                    "msg": "新登录不可用，已回滚到之前的登录态（%s）"
                           % ("可见 %d 项" % res2["count"] if res2["ok"] else "旧登录也失效了")}
        return {"ok": True, "verify": res,
                "msg": "夸克网盘已登录（%s）" % ("可见 %d 项" % res["count"] if res["ok"] else "但列目录失败")}
    raise RuntimeError("不支持的网盘: " + kind)


def install_parts(paths, kind):
    """分卷压缩包：把选中的几个分卷下到临时目录，交给 7z 解。"""
    if not paths:
        raise RuntimeError("没有选中文件")
    tmpdir = tempfile.mkdtemp(prefix="ol-parts-")
    local = []
    try:
        for p in paths:
            name = os.path.basename(p)
            dst = os.path.join(tmpdir, name)
            resp, _ = _open_raw(p)
            with resp, open(dst, "wb") as f:
                shutil.copyfileobj(resp, f, 256 * 1024)
            local.append(dst)

        local.sort(key=lambda x: _natural(os.path.basename(x)))

        # 分卷（.z01/.z02… + .zip）先按顺序拼成一个文件，7z 对"纯字节切分"的包有时也认不出来
        if any(re.search(r"\.z\d{2}$", x, re.I) for x in local):
            merged = os.path.join(tmpdir, "merged.zip")
            with open(merged, "wb") as out:
                for f in local:
                    with open(f, "rb") as src:
                        shutil.copyfileobj(src, out, 1024 * 1024)
            entry = merged
            base = re.sub(r"\.(z\d{2}|\d{3}|zip)$", "", os.path.basename(local[0]), flags=re.I)
            log("[install] 分卷合并 → %d 字节（%s）" % (os.path.getsize(merged), base))
        else:
            entry = next((x for x in local if x.lower().endswith((".zip", ".7z", ".rar"))), local[0])

        slug = _slug(base if "base" in dir() else os.path.basename(entry))
        if kind == "plugin":
            dest = os.path.join(PLUGIN_DIR, slug)
            staged = False
            try:
                _extract_any(entry, dest)
            except PermissionError:
                dest = os.path.join(DL_DIR, slug)
                _extract_any(entry, dest)
                staged = True
        else:
            dest = os.path.join(APPS_DIR, slug)
            staged = False
            _extract_any(entry, dest)

        if kind == "plugin":
            has_pkg = os.path.exists(os.path.join(dest, "package.json"))
            if staged:
                return {"ok": True, "kind": "plugin", "dest": dest, "staged": True,
                        "hasPackage": has_pkg, "deckyRefreshed": False, "parts": len(local),
                        "msg": "已解压 %d 个分卷到 %s；执行：sudo cp -r %s ~/homebrew/plugins/"
                               % (len(local), dest, dest)}
            refreshed = _restart_decky()
            return {"ok": True, "kind": "plugin", "dest": dest, "staged": False,
                    "hasPackage": has_pkg, "deckyRefreshed": refreshed, "parts": len(local),
                    "msg": "插件已装到 %s（%d 个分卷）" % (dest, len(local))}

        exe = _find_exe(dest)
        if not exe:
            return {"ok": False, "error": "解压后没找到可执行文件", "dest": dest}
        os.chmod(exe, os.stat(exe).st_mode | 0o111)
        res = add_steam_shortcut(slug, exe)
        return {"ok": True, "kind": "game", "dest": dest, "exe": exe, "parts": len(local),
                "appid": res.get("appid"), "added": res.get("added", True),
                "msg": "已安装 %d 个分卷并写入 Steam 库：%s" % (len(local), slug)}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _hoist(dest):
    """压缩包若只套一层目录，把里面的东西提到 dest 根，别让玩家点两层。"""
    try:
        kids = os.listdir(dest)
    except OSError:
        return
    if len(kids) != 1:
        return
    only = os.path.join(dest, kids[0])
    if not os.path.isdir(only):
        return
    for name in os.listdir(only):
        shutil.move(os.path.join(only, name), os.path.join(dest, name))
    os.rmdir(only)


def _extract_any(entry, dest):
    """优先 7z（原生支持分卷/7z/rar），失败再用 zipfile。"""
    os.makedirs(dest, exist_ok=True)
    if shutil.which("7z"):
        r = subprocess.run(["7z", "x", "-y", "-bso0", "-bsp0", "-o" + dest, entry],
                           capture_output=True, text=True)
        if r.returncode == 0:
            _hoist(dest)
            return dest
        log("[extract] 7z 失败，退回 zipfile:", r.stderr.strip()[:120])
    _extract(entry, dest)
    _hoist(dest)
    return dest


def install_zip(path, kind):
    name = os.path.basename(path)
    slug = _slug(name)
    tmp = _fetch_to_tmp(path)
    staged = False
    try:
        if kind == "plugin":
            dest = os.path.join(PLUGIN_DIR, slug)
            try:
                _extract(tmp, dest)
            except PermissionError:
                # ~/homebrew/plugins 属 root，装不进去就落到下载目录，并给出一步命令
                dest = os.path.join(DL_DIR, slug)
                _extract(tmp, dest)
                staged = True
        else:
            dest = os.path.join(APPS_DIR, slug)
            _extract(tmp, dest)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass

    if kind == "plugin":
        has_pkg = os.path.exists(os.path.join(dest, "package.json"))
        if staged:
            return {"ok": True, "kind": "plugin", "dest": dest, "staged": True,
                    "hasPackage": has_pkg, "deckyRefreshed": False,
                    "msg": "已解压到 %s；Decky 目录属 root，执行：sudo cp -r %s ~/homebrew/plugins/"
                           % (dest, dest)}
        refreshed = _restart_decky()
        return {"ok": True, "kind": "plugin", "dest": dest, "staged": False,
                "hasPackage": has_pkg, "deckyRefreshed": refreshed,
                "msg": "插件已装到 %s" % dest}

    exe = _find_exe(dest)
    if not exe:
        return {"ok": False, "error": "压缩包里没找到可执行文件", "dest": dest}
    os.chmod(exe, os.stat(exe).st_mode | 0o111)
    res = add_steam_shortcut(slug, exe)
    return {"ok": True, "kind": "game", "dest": dest, "exe": exe,
            "appid": res.get("appid"), "added": res.get("added", True),
            "msg": "已安装并写入 Steam 库：%s" % slug}



# ─────────────────── 阅读：txt / docx / pdf / 图片 ───────────────────
CACHE_DIR = os.path.join(HOME, ".cache/openlist-app")
TEXT_EXT = (".txt", ".md", ".markdown", ".log", ".csv", ".json", ".ini", ".conf",
            ".yaml", ".yml", ".xml", ".sh", ".py", ".toml", ".cfg")
IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")


def _local_copy(path):
    """把远端文件（网盘里的）落到本地缓存，返回本地路径。"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    key = re.sub(r"[^0-9a-zA-Z]+", "_", path)[-120:] + str(abs(hash(path)) % 99991)
    dst = os.path.join(CACHE_DIR, key + os.path.splitext(path)[1][:10])
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return dst
    resp, meta = _open_raw(path)
    size = meta.get("size") or 0
    if size and size > 200 * 1024 * 1024:
        raise RuntimeError("文件太大（%d MB），先下载再看" % (size // 1024 // 1024))
    with resp, open(dst, "wb") as f:
        shutil.copyfileobj(resp, f, 512 * 1024)
    return dst


def _read_text_file(fp):
    raw = open(fp, "rb").read(4 * 1024 * 1024)
    for enc in ("utf-8", "utf-8-sig", "gb18030", "big5", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _docx_html(fp):
    """docx 就是个 zip，直接读 word/document.xml，不依赖 python-docx。"""
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(fp) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    out = []
    for p in root.iter(ns + "p"):
        text = "".join(t.text or "" for t in p.iter(ns + "t"))
        style = ""
        ppr = p.find(ns + "pPr")
        if ppr is not None:
            st = ppr.find(ns + "pStyle")
            if st is not None:
                style = (st.get(ns + "val") or "").lower()
        if not text.strip():
            out.append("<p>&nbsp;</p>")
            continue
        esc = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        if style.startswith("heading") or style.startswith("title"):
            lvl = "1" if "1" in style or "title" in style else "2"
            out.append("<h%s>%s</h%s>" % (lvl, esc, lvl))
        else:
            out.append("<p>%s</p>" % esc)
    return "\n".join(out)


def _pdf_pages(fp, limit=8, dpi=110):
    """用 poppler 把前几页转成 PNG（WebKit 自己不会渲染 PDF）。"""
    outdir = tempfile.mkdtemp(prefix="ol-pdf-")
    try:
        total = 0
        try:
            info = subprocess.run(["pdfinfo", fp], capture_output=True, text=True, timeout=20).stdout
            for line in info.splitlines():
                if line.startswith("Pages:"):
                    total = int(line.split(":")[1].strip())
        except Exception:  # noqa: BLE001
            pass
        subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-f", "1", "-l", str(limit),
                        fp, os.path.join(outdir, "p")], capture_output=True, timeout=120)
        imgs = sorted(os.listdir(outdir))
        pages = []
        for name in imgs:
            with open(os.path.join(outdir, name), "rb") as f:
                pages.append("data:image/png;base64," + base64.b64encode(f.read()).decode())
        return pages, total or len(pages)
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


def read_local(fp, name=""):
    low = (name or fp).lower()
    if low.endswith(".docx"):
        return {"ok": True, "kind": "html", "html": _docx_html(fp)}
    if low.endswith(".pdf"):
        pages, total = _pdf_pages(fp)
        return {"ok": True, "kind": "pdf", "pages": pages, "total": total,
                "truncated": total > len(pages)}
    if low.endswith(IMG_EXT):
        with open(fp, "rb") as f:
            return {"ok": True, "kind": "img",
                    "dataUrl": "data:image/%s;base64,%s" %
                               (("jpeg" if low.endswith((".jpg", ".jpeg")) else
                                 low.rsplit(".", 1)[-1]), base64.b64encode(f.read()).decode())}
    txt = _read_text_file(fp)
    cut = len(txt) > 400 * 1024
    return {"ok": True, "kind": "text", "text": txt[:400 * 1024], "truncated": cut}


def read_path(path):
    """读网盘/本机上的一个文件。"""
    fp = _local_copy(path)
    return read_local(fp, path)


# ─────────────────── 压缩包内浏览 ───────────────────
def zip_local(path):
    return _local_copy(path)


def zip_list(path, inner=""):
    fp = zip_local(path)
    prefix = inner.strip("/")
    with zipfile.ZipFile(fp) as z:
        names = z.namelist()
    dirs, files = {}, []
    plen = len(prefix) + 1 if prefix else 0
    for n in names:
        if prefix and not n.startswith(prefix + "/"):
            continue
        rest = n[plen:]
        if not rest:
            continue
        if "/" in rest:
            top = rest.split("/")[0]
            dirs[top] = True
        elif rest:
            files.append((rest, z.getinfo(n).file_size if hasattr(z, "getinfo") else 0))
    items = [{"name": k, "isDir": True, "size": 0} for k in sorted(dirs)]
    items += [{"name": k, "isDir": False, "size": v} for k, v in sorted(files)]
    return {"ok": True, "inner": prefix, "items": items}


def zip_read_entry(path, entry, inner=""):
    fp = zip_local(path)
    target = "/".join(x for x in (inner.strip("/"), entry) if x)
    with zipfile.ZipFile(fp) as z:
        try:
            data = z.read(target)
        except KeyError:
            raise RuntimeError("压缩包里没有这个文件")
    ext = os.path.splitext(entry)[1].lower()
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = os.path.join(CACHE_DIR, "zip-entry" + ext)
    with open(tmp, "wb") as f:
        f.write(data)
    return read_local(tmp, entry)



# ───────────── 百度网盘直连模式（不走 OpenList 驱动） ─────────────
BD_COOKIE_FILE = os.path.join(HOME, ".local/share/openlist-app/baidu_cookies.txt")
BD_UA = "netdisk;P2SP;2.2.60.26"
BD_MOUNT = "/百度网盘"


def _bd_cookie():
    try:
        with open(BD_COOKIE_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        pass
    v = ""
    try:
        with open(BDUSS_FILE, encoding="utf-8") as f:
            v = f.read().strip()
    except OSError:
        return ""
    return ("BDUSS=" + v) if v else ""


def _bd_get(url, cookie=None, ref="https://pan.baidu.com/disk/main", timeout=20):
    ck = cookie or _bd_cookie()
    req = urllib.request.Request(url, headers={
        "Cookie": ck, "User-Agent": BD_UA, "Referer": ref,
        "Accept": "application/json, text/plain, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _bd_token():
    d = _bd_get("https://pan.baidu.com/api/gettemplatevariable?clienttype=0&app_id=250528"
                "&web=1&fields=%5B%22bdstoken%22%5D")
    return ((d.get("result") or {}).get("bdstoken")) or ""


def bd_list(vpath):
    """vpath 形如 /百度网盘/电影/2024 → 百度侧目录 /电影/2024"""
    inner = vpath[len(BD_MOUNT):] or "/"
    if not inner.startswith("/"):
        inner = "/" + inner
    tok = _bd_token()
    q = urllib.parse.urlencode({
        "order": "name", "desc": "0", "showempty": "0", "web": "1",
        "page": "1", "num": "1000", "dir": inner, "t": str(int(time.time() * 1000)),
        "channel": "chunlei", "app_id": "250528", "bdstoken": tok, "clienttype": "0",
    })
    d = _bd_get("https://pan.baidu.com/api/list?" + q)
    if d.get("errno") not in (0, None):
        raise RuntimeError("百度接口 errno=%s（cookie 可能不完整，需要 STOKEN）" % d.get("errno"))
    out = []
    for it in d.get("list") or []:
        out.append({
            "name": it.get("server_filename"),
            "isDir": bool(it.get("isdir")),
            "size": it.get("size") or 0,
            "modified": time.strftime("%Y-%m-%dT%H:%M:%S",
                                      time.localtime(it.get("server_mtime") or 0)),
        })
    out.sort(key=lambda x: (not x["isDir"], x["name"].lower()))
    return out


def bd_dlink(inner_path):
    """取下载直链（fs_id → sign → dlink）。"""
    parent = os.path.dirname(inner_path) or "/"
    name = os.path.basename(inner_path)
    tok = _bd_token()
    q = urllib.parse.urlencode({
        "order": "name", "desc": "0", "showempty": "0", "web": "1",
        "page": "1", "num": "1000", "dir": parent, "t": str(int(time.time() * 1000)),
        "channel": "chunlei", "app_id": "250528", "bdstoken": tok, "clienttype": "0",
    })
    d = _bd_get("https://pan.baidu.com/api/list?" + q)
    fs_id = None
    for it in d.get("list") or []:
        if it.get("server_filename") == name and not it.get("isdir"):
            fs_id = it.get("fs_id")
            break
    if not fs_id:
        raise RuntimeError("百度里找不到这个文件")
    q2 = urllib.parse.urlencode({
        "sign": "", "timestamp": "", "fidlist": "[%s]" % fs_id, "type": "dlink",
        "channel": "chunlei", "web": "1", "app_id": "250528",
        "clienttype": "0", "bdstoken": tok,
    })
    d2 = _bd_get("https://pan.baidu.com/api/download?" + q2)
    url = (d2.get("dlink") or [{}])[0].get("dlink") if isinstance(d2.get("dlink"), list) else d2.get("dlink")
    if not url:
        raise RuntimeError("取直链失败 errno=%s" % d2.get("errno"))
    return url



# ───────────── 下载管理（应用内队列，带进度/暂停/继续/取消） ─────────────
DL_DIR = os.path.join(HOME, "Downloads")
DL = {}
DL_SEQ = [0]
DL_LOCK = threading.Lock()


def _dl_open(path, offset):
    """打开远端文件流；offset>0 时尝试 Range 续传。返回 (resp, total)。"""
    if path == BD_MOUNT or path.startswith(BD_MOUNT + "/"):
        inner = path[len(BD_MOUNT):] or "/"
        url = bd_dlink(inner)
        headers = {"Cookie": _bd_cookie(), "User-Agent": BD_UA, "Referer": "https://pan.baidu.com/"}
        total = 0
    else:
        data = fs_get(path)
        url = data.get("raw_url")
        if not url:
            raise RuntimeError("没有拿到下载直链")
        headers = {}
        total = int(data.get("size") or 0)
    if offset > 0:
        headers["Range"] = "bytes=%d-" % offset
    req = urllib.request.Request(url, headers=headers)
    resp = urllib.request.urlopen(req, timeout=60)
    clen = int(resp.headers.get("Content-Length") or 0)
    if clen:
        total = (offset + clen) if resp.status == 206 else clen
    return resp, total


def _dl_worker(tid):
    t = DL.get(tid)
    if not t:
        return
    tmp = t["tmp"]
    try:
        have = os.path.getsize(tmp) if os.path.exists(tmp) else 0
        resp, total = _dl_open(t["path"], have)
        t["total"] = total or t["total"]
        mode = "ab" if have and resp.status == 206 else "wb"
        if mode == "wb":
            have = 0
            t["done"] = 0
        t0 = time.time()
        base = have
        with open(tmp, mode) as f:
            while True:
                st = t["state"]
                if st == "pause":
                    t["state"] = "paused"
                    return
                if st == "cancel":
                    resp.close()
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                    t["state"] = "canceled"
                    return
                chunk = resp.read(262144)
                if not chunk:
                    break
                f.write(chunk)
                have += len(chunk)
                t["done"] = have
                t["speed"] = (have - base) / max(0.001, time.time() - t0)
        resp.close()
        if t["state"] == "cancel":
            return
        os.replace(tmp, t["target"])
        t["state"] = "done"
        t["speed"] = 0
        t["done"] = t["total"] or have
        log("[dl] 完成 %s (%d 字节)" % (t["name"], have))
    except Exception as exc:  # noqa: BLE001
        t["state"] = "error"
        t["error"] = str(exc)[:160]
        log("[dl] 失败 %s: %s" % (t.get("name"), exc))


def dl_start(path):
    name = os.path.basename(path.rstrip("/")) or "download"
    os.makedirs(DL_DIR, exist_ok=True)
    with DL_LOCK:
        for t in DL.values():
            if t["path"] == path and t["state"] in ("run", "paused", "pause"):
                return t
        DL_SEQ[0] += 1
        tid = str(DL_SEQ[0])
        target = os.path.join(DL_DIR, name)
        base, ext = os.path.splitext(target)
        i = 1
        while os.path.exists(target):
            target = "%s (%d)%s" % (base, i, ext)
            i += 1
        t = {"id": tid, "name": name, "path": path, "target": target,
             "tmp": target + ".part", "done": 0, "total": 0, "speed": 0,
             "state": "run", "error": ""}
        DL[tid] = t
    threading.Thread(target=_dl_worker, args=(tid,), daemon=True).start()
    log("[dl] 开始 %s -> %s" % (name, target))
    return t


def dl_action(tid, do):
    t = DL.get(tid)
    if not t:
        raise RuntimeError("任务不存在")
    if do == "pause" and t["state"] == "run":
        t["state"] = "pause"
    elif do == "resume" and t["state"] in ("paused", "pause", "error"):
        t["state"] = "run"
        threading.Thread(target=_dl_worker, args=(tid,), daemon=True).start()
    elif do == "cancel" and t["state"] != "done":
        t["state"] = "cancel"
    elif do in ("open", "install"):
        target = t["target"] if t["state"] == "done" else os.path.dirname(t["target"])
        subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if do == "install":
            log("[dl] 交给系统打开安装：%s" % target)
    elif do == "delete":
        with DL_LOCK:
            DL.pop(tid, None)
        for f in (t.get("tmp"), t.get("target")):
            try:
                if f and os.path.exists(f):
                    os.remove(f)
            except OSError as exc:
                log("[dl] 删除失败 %s: %s" % (f, exc))
        log("[dl] 已删除 %s" % t.get("name"))
        return t
    elif do == "clear":
        with DL_LOCK:
            DL.pop(tid, None)
    return t


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._file("index.html", "text/html; charset=utf-8")
        if u.path == "/app.css":
            return self._file("app.css", "text/css; charset=utf-8")
        if u.path == "/app.js":
            return self._file("app.js", "application/javascript; charset=utf-8")
        if u.path == "/api/list":
            p = (q.get("path") or ["/"])[0]
            try:
                if p == BD_MOUNT or p.startswith(BD_MOUNT + "/"):
                    self._json({"ok": True, "path": p, "items": bd_list(p)})
                    return
                self._json({"ok": True, "path": p, "items": fs_list(p)})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if u.path == "/api/dl":
            return self._download((q.get("path") or [""])[0])
        if u.path == "/api/read":
            try:
                self._json(read_path((q.get("path") or [""])[0]))
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if u.path == "/api/zip":
            try:
                self._json(zip_list((q.get("path") or [""])[0], (q.get("inner") or [""])[0]))
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if u.path == "/api/zip/read":
            try:
                self._json(zip_read_entry((q.get("path") or [""])[0],
                                          (q.get("entry") or [""])[0],
                                          (q.get("inner") or [""])[0]))
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if u.path == "/api/media":
            p = (q.get("path") or [""])[0]
            local = (q.get("local") or ["0"])[0] == "1"
            return self._serve_media(p, local)
        if u.path == "/api/dl/list":
            with DL_LOCK:
                items = sorted(DL.values(), key=lambda x: int(x["id"]), reverse=True)
            self._json({"ok": True, "items": items})
            return
        if u.path == "/api/dl/start":
            try:
                p = (q.get("path") or [""])[0]
                t = dl_start(p)
                self._json({"ok": True, "task": t})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if u.path == "/api/dl/action":
            try:
                tid = (q.get("id") or [""])[0]
                do = (q.get("do") or [""])[0]
                self._json({"ok": True, "task": dl_action(tid, do)})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if u.path == "/api/baidu/oauth":
            spec = (q.get("spec") or [""])[0]
            parts = [x.strip() for x in re.split(r"[,\s]+", spec) if x.strip()]
            if len(parts) < 2:
                self._json({"ok": False, "error": "先填 client_id,client_secret"}, 400)
                return
            PENDING_LOGIN["kind"] = "baidu_oauth"
            PENDING_LOGIN["spec"] = parts[0] + "," + parts[1]
            self._json({"ok": True, "msg": "已打开授权页"})
            return
        if u.path == "/api/login/open":
            kind = (q.get("kind") or ["quark"])[0]
            if kind not in LOGIN_URLS:
                self._json({"ok": False, "error": "这个网盘不支持内嵌登录"}, 400)
            else:
                PENDING_LOGIN["kind"] = kind   # 由 GTK 主线程的定时器取走，跨线程更稳
                self._json({"ok": True, "msg": "已打开登录窗口"})
            return
        if u.path == "/api/login":
            kind = (q.get("kind") or ["quark"])[0]
            cookie = (q.get("cookie") or [""])[0]
            spec = (q.get("spec") or [""])[0]
            try:
                if kind == "baidu":
                    self._json(login_baidu(spec))
                else:
                    self._json(login_netdisk(kind, cookie))
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 400)
            return
        if u.path == "/api/install":
            paths = q.get("paths") or ([q["path"][0]] if q.get("path") else [])
            kind = (q.get("kind") or ["auto"])[0]
            try:
                if len(paths) > 1:
                    self._json(install_parts(paths, kind))
                else:
                    self._json(install_zip(paths[0], kind))
            except Exception as exc:  # noqa: BLE001
                log("[install] 失败:", exc)
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if u.path == "/api/settings":
            patch = {}
            for k in ("tile", "sort", "hideDots"):
                if k in q:
                    v = q[k][0]
                    patch[k] = (v == "1") if k == "hideDots" else v
            if patch:
                save_settings(patch)
            self._json({"ok": True, "settings": load_settings(), "dlDir": DL_DIR, "user": USER})
            return
        if u.path == "/api/init/status":
            self._json({"ok": True, "initialized": admin_exists()})
            return
        if u.path == "/api/init/create":
            name = (q.get("u") or [""])[0]
            pwd = (q.get("p") or [""])[0]
            try:
                create_admin(name, pwd)
                _set_creds(name, pwd)
                login()
                self._json({"ok": True})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 400)
            return
        if u.path == "/api/qr/baidu/new":
            try:
                self._json({"ok": True, **baidu_qr_new()})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if u.path == "/api/qr/baidu/poll":
            sign = (q.get("sign") or [""])[0]
            try:
                self._json({"ok": True, **baidu_qr_poll(sign)})
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        self.send_error(404)

    def _file(self, name, ctype):
        try:
            raw = open(os.path.join(UI_DIR, name), "rb").read()
        except OSError:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        # 不给缓存：改了 ui 之后重启就能看到，不用清 WebKit 磁盘缓存
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.end_headers()
        self.wfile.write(raw)


    # ── 视频/音频流：支持 Range，方便拖动进度条 ──
    def _serve_media(self, path, local):
        mime = {
            ".mp4": "video/mp4", ".m4v": "video/mp4", ".mkv": "video/x-matroska",
            ".webm": "video/webm", ".mov": "video/quicktime", ".avi": "video/x-msvideo",
            ".ts": "video/mp2t", ".flv": "video/x-flv",
            ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".flac": "audio/flac",
            ".wav": "audio/wav", ".ogg": "audio/ogg",
        }.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
        rng = self.headers.get("Range") or ""
        start, end = 0, None
        if rng.startswith("bytes="):
            try:
                a, _, b = rng[6:].partition("-")
                start = int(a) if a else 0
                end = int(b) if b else None
            except ValueError:
                start, end = 0, None

        if local:
            fp = path if os.path.isabs(path) else os.path.join(DL_DIR, path)
            if not os.path.exists(fp):
                return self.send_error(404)
            total = os.path.getsize(fp)
            if end is None or end >= total:
                end = total - 1
            length = max(0, end - start + 1)
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(length))
            if rng:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
            self.end_headers()
            try:
                with open(fp, "rb") as f:
                    f.seek(start)
                    left = length
                    while left > 0:
                        chunk = f.read(min(256 * 1024, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except Exception:  # noqa: BLE001
                pass
            return

        # 远端：转发 Range 给 OpenList/百度的直链
        try:
            if path == BD_MOUNT or path.startswith(BD_MOUNT + "/"):
                url = bd_dlink(path[len(BD_MOUNT):] or "/")
                hdrs = {"Cookie": _bd_cookie(), "User-Agent": BD_UA, "Referer": "https://pan.baidu.com/"}
                total = 0
            else:
                data = fs_get(path)
                url = data.get("raw_url")
                hdrs = {}
                total = int(data.get("size") or 0)
            if rng:
                hdrs["Range"] = rng
            req = urllib.request.Request(url, headers=hdrs)
            resp = urllib.request.urlopen(req, timeout=60)
        except Exception as exc:  # noqa: BLE001
            log("[media] 取流失败:", exc)
            return self.send_error(502, str(exc))

        status = resp.status
        clen = resp.headers.get("Content-Length")
        self.send_response(206 if status == 206 else 200)
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if clen:
            self.send_header("Content-Length", clen)
        if resp.headers.get("Content-Range"):
            self.send_header("Content-Range", resp.headers["Content-Range"])
        self.end_headers()
        try:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except Exception:  # noqa: BLE001
            pass
        finally:
            try:
                resp.close()
            except Exception:  # noqa: BLE001
                pass

    def _download(self, path):
        name = os.path.basename(path) or "download.bin"
        try:
            resp, _meta = _open_raw(path)
        except Exception as exc:  # noqa: BLE001
            log("[dl] 取直链失败:", exc)
            return self.send_error(502, str(exc))
        size = resp.headers.get("Content-Length")
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition",
                         'attachment; filename="%s"' % urllib.parse.quote(name))
        if size:
            self.send_header("Content-Length", size)
        self.end_headers()
        try:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except Exception as exc:  # noqa: BLE001
            log("[dl] 中断:", exc)


def serve_ui():
    srv = ThreadingHTTPServer(("127.0.0.1", UI_PORT), Handler)
    srv.daemon_threads = True
    srv.serve_forever()


LOGIN_URLS = {
    "quark": ("https://pan.quark.cn/", "quark.cn"),
    "baidu": ("https://pan.baidu.com/", "baidu.com"),
}


def open_baidu_oauth(cid, sec):
    """开放平台授权：打开授权页，用户在页面里登录后拿授权码，自动换 refresh_token。"""
    app = APP.get("v")
    if app is None:
        return False
    log("[oauth] 打开百度授权页 client_id=%s…" % cid[:6])
    win = Gtk.Window(title="百度网盘授权")
    win.set_transient_for(app.window)
    win.set_default_size(1100, 820)
    win.set_modal(True)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    for m in ("top", "bottom", "start", "end"):
        getattr(bar, "set_margin_" + m)(10)
    tip = Gtk.Label(label="登录并同意授权后，页面会显示授权码，程序会自动读取")
    tip.set_hexpand(True); tip.set_xalign(0)
    cancel = Gtk.Button(label="取消")
    bar.append(tip); bar.append(cancel)
    wv = WebKit.WebView(network_session=app.ns) if getattr(app, "ns", None) else WebKit.WebView()
    wv.set_hexpand(True); wv.set_vexpand(True)
    box.append(bar); box.append(wv)
    win.set_child(box); win.present()
    wv.load_uri(baidu_oauth_url(cid))

    state = {"done": False}

    def scan():
        if state["done"]:
            return False

        def got(_wv, res, _d):
            try:
                js = wv.evaluate_javascript_finish(res)
                text = js.to_string() if js else ""
            except Exception:  # noqa: BLE001
                return
            m1 = re.search(r"授权码[:：]?\s*([A-Za-z0-9]{16,})", text or "")
            m2 = re.search(r"[?&]code=([A-Za-z0-9]{16,})", text or "")
            code = (m1 or m2).group(1) if (m1 or m2) else ""
            if not code:
                return
            state["done"] = True
            tip.set_text("拿到授权码，正在换取 refresh_token…")
            try:
                r = baidu_exchange(cid, sec, code)
            except Exception as exc:  # noqa: BLE001
                log("[oauth] 换 token 失败:", exc)
                tip.set_text("换 token 失败：%s" % exc)
                state["done"] = False
                return
            v = r.get("verify") or {}
            log("[oauth] 结果: %s" % json.dumps(v, ensure_ascii=False)[:160])
            win.close()
            if v.get("ok"):
                app.back_to_disk("/百度网盘", "百度网盘 已授权，可见 %d 项" % v["count"])
            else:
                app.back_to_disk("/", "百度已授权，但列目录失败：%s" % (v.get("error") or "")[:60])

        wv.evaluate_javascript("document.body ? document.body.innerText : ''",
                               -1, None, None, None, got, None)
        return True

    GLib.timeout_add(2000, scan)
    cancel.connect("clicked", lambda _b: win.close())
    return False


def open_web_login(kind):
    """内嵌浏览器登录：用户用手机验证码登录，检测到 __pus 就自动收 cookie、写入并验证。"""
    log("[login] 打开登录窗口 kind=%s" % kind)
    app = APP.get("v")
    if app is None:
        return False
    url, domain = LOGIN_URLS[kind]
    win = Gtk.Window(title="登录")
    win.set_transient_for(app.window)
    win.set_default_size(1320, 920)
    win.set_modal(True)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    for m in ("top", "bottom", "start", "end"):
        getattr(bar, "set_margin_" + m)(10)
    tip = Gtk.Label(label="在下面登录（手机号+验证码）。登录成功后会自动返回，不用手动操作。")
    tip.set_hexpand(True)
    tip.set_xalign(0)
    cancel = Gtk.Button(label="取消")
    redo = Gtk.Button(label="重新检测")
    bar.append(tip); bar.append(redo); bar.append(cancel)

    wv = WebKit.WebView()
    wv.set_hexpand(True); wv.set_vexpand(True)
    box.append(bar); box.append(wv)
    win.set_child(box)
    win.present()

    # WebKit 6.0：cookie 管理器挂在 NetworkSession 上，不在 WebContext
    try:
        cm = wv.get_network_session().get_cookie_manager()
    except Exception:  # noqa: BLE001
        cm = WebKit.NetworkSession.get_default().get_cookie_manager()
    state = {"busy": False, "done": False, "timer": 0}

    def stop():
        state["done"] = True
        if state["timer"]:
            GLib.source_remove(state["timer"])
            state["timer"] = 0

    def grab(manual=False):
        if state["busy"] or state["done"]:
            return
        state["busy"] = True
        cm.get_all_cookies(None, on_cookies, manual)

    def on_cookies(_cm, res, manual):
        state["busy"] = False
        try:
            cookies = cm.get_all_cookies_finish(res) or []
        except Exception as exc:  # noqa: BLE001
            if manual:
                tip.set_text("读 cookie 失败: %s" % exc)
            return
        picked = {}
        for c in cookies:
            dom = (c.get_domain() or "").lstrip(".")
            if domain in dom:
                picked[c.get_name()] = c.get_value()
        if kind == "baidu":
            if "BDUSS" in picked:
                _save_bduss(picked["BDUSS"])
                with open(os.path.join(os.path.dirname(BDUSS_FILE), "baidu_cookies.txt"), "w") as f:
                    f.write("; ".join("%s=%s" % (k, v) for k, v in picked.items()))
                log("[login] 百度 cookie 全量已保存（%d 项，含 STOKEN=%s）"
                    % (len(picked), "STOKEN" in picked))
                stop()
                log("[login] 百度 BDUSS 已保存（该驱动不支持 cookie 方式）")
                win.close()
                app.back_to_disk("/", "百度：已拿到登录态，但 OpenList 的百度驱动只认开放平台凭据")
            elif manual:
                tip.set_text("还没登录（没看到 BDUSS），先在页面里完成登录。")
            return

        has = "__pus" in picked or "__puus" in picked
        log("[login] %s cookie 检查: %d 个，__pus=%s" % (kind, len(picked), has))
        if not has:
            if manual:
                tip.set_text("还没登录成功（没看到 __pus）。先在页面里完成登录，再点重新检测。")
            return
        stop()
        tip.set_text("检测到登录，正在写入并重载…（约 5 秒）")
        cookie = "; ".join("%s=%s" % (k, v) for k, v in picked.items())
        log("[login] 写入 %d 个 cookie 并准备重载" % len(picked))
        try:
            res2 = login_netdisk(kind, cookie)
        except Exception as exc:  # noqa: BLE001
            log("[login] 写入失败:", exc)
            tip.set_text("写入失败: %s（可按 B 关闭）" % exc)
            state["done"] = False
            return
        v = res2.get("verify") or {}
        log("[login] 验证结果: %s" % json.dumps(v, ensure_ascii=False)[:200])
        win.close()
        if v.get("ok"):
            app.back_to_disk("/夸克网盘", "夸克网盘 已登录，可见 %d 项" % v["count"])
        else:
            app.back_to_disk("/", "夸克凭据已写入，但打不开：%s" % (v.get("error") or "")[:60])

    wv.load_uri(url)
    state["timer"] = GLib.timeout_add(2000, lambda: (grab(False), True)[1])
    redo.connect("clicked", lambda _b: grab(True))
    cancel.connect("clicked", lambda _b: (stop(), win.close()))
    return False


class Pad(threading.Thread):
    """纯按键操作：D-pad 按住会连续触发（否则长列表得疯狂点）。"""
    BTN = {1: "A", 2: "B", 3: "Y", 4: "X", 5: "LB", 6: "RB",
           7: "SELECT", 8: "START", 12: "UP", 13: "DOWN", 14: "LEFT", 15: "RIGHT"}
    REPEAT_DELAY = 0.36     # 按住多久后开始连发
    REPEAT_EVERY = 0.11     # 连发间隔

    def __init__(self, app):
        super().__init__(daemon=True)
        self.app = app
        self.axis = {0: 0, 1: 0}
        self.held = {}          # act -> (按下时间, 上次触发时间)
        self.btn_held = set()

    def _fire(self, act, now):
        GLib.idle_add(self.app.send, act)
        self.held[act] = (now, now)

    def run(self):
        subprocess.run(["sudo", "-n", "chmod", "666", "/dev/input/js0", "/dev/input/js1"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            fd = open("/dev/input/js0", "rb", buffering=0)
        except OSError as exc:
            log("[pad] 打不开 /dev/input/js0:", exc)
            return
        log("[pad] 已连接 /dev/input/js0（长按连发已启用）")
        import select

        def axis_acts():
            out = []
            v = self.axis.get(0, 0)
            if abs(v) > 14000:
                out.append(("RIGHT" if v > 0 else "LEFT", 0))
            v = self.axis.get(1, 0)
            if abs(v) > 14000:
                out.append(("DOWN" if v > 0 else "UP", 1))
            return out

        while True:
            r, _, _ = select.select([fd], [], [], 0.05)
            now = time.time()
            if r:
                buf = fd.read(8)
                if buf and len(buf) >= 8:
                    _t, val, typ, num = struct.unpack("<IhBB", buf)
                    if not (typ & 0x80):
                        kind = typ & 0x7F
                        if kind == 1:
                            act = self.BTN.get(num)
                            if act:
                                if val:
                                    if act not in self.btn_held:
                                        self.btn_held.add(act)
                                        self._fire(act, now)
                                else:
                                    self.btn_held.discard(act)
                                    self.held.pop(act, None)
                        elif kind == 2:
                            if num in self.axis:
                                prev = self.axis[num]
                                self.axis[num] = val
                                # 方向刚变化时立即触发一次
                                for a, ax in axis_acts():
                                    if ax == num and a not in self.held:
                                        self._fire(a, now)
                                if abs(val) <= 14000:
                                    for a, ax in (("LEFT", 0), ("RIGHT", 0), ("UP", 1), ("DOWN", 1)):
                                        if ax == num:
                                            self.held.pop(a, None)
                                if prev and (prev > 0) != (val > 0):
                                    pass

            # 连发
            for act, ax in axis_acts():
                st = self.held.get(act)
                if not st:
                    self.held[act] = (now, now)
                    continue
                pressed, last = st
                if now - pressed >= self.REPEAT_DELAY and now - last >= self.REPEAT_EVERY:
                    GLib.idle_add(self.app.send, act)
                    self.held[act] = (pressed, now)


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="cn.levelup.openlist")

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self)
        win.set_default_size(1920, 1080)
        win.fullscreen()
        win.set_title("OpenList")

        self.window = win
        APP["v"] = self
        # 持久化 cookie：登录一次，重启后仍是登录态（不用再扫）
        base = os.path.join(HOME, ".local/share/openlist-app/webkit")
        os.makedirs(base, exist_ok=True)
        try:
            self.ns = WebKit.NetworkSession(data_directory=base,
                                            cache_directory=os.path.join(base, "cache"))
            log("[ui] WebKit 会话持久化:", base)
        except Exception as exc:  # noqa: BLE001
            log("[ui] 持久化会话不可用，用默认会话:", exc)
            self.ns = None
        self.wv = WebKit.WebView(network_session=self.ns) if self.ns else WebKit.WebView()
        win.set_child(self.wv)
        win.present()

        os.makedirs(DL_DIR, exist_ok=True)
        self.server = ensure_server()
        threading.Thread(target=serve_ui, daemon=True).start()

        try:
            ctx = self.wv.get_context()
            if hasattr(ctx, "get_download_manager"):
                ctx.get_download_manager().connect("download-started", self.on_download)
        except Exception as exc:  # noqa: BLE001
            log("[dl] 挂下载回调失败:", exc)

        self.wv.load_uri("http://127.0.0.1:%d/" % UI_PORT)
        self.wv.connect("load-changed", self.on_load)
        Pad(self).start()
        GLib.timeout_add(500, self._poll_login)

    def on_download(self, _mgr, download):
        dest = os.path.join(DL_DIR, download.get_destination() or "download.bin")
        download.set_destination(dest)
        download.connect("finished", lambda d: log("[dl] 完成", d.get_destination()))
        log("[dl] 开始下载 →", dest)

    def _poll_login(self):
        kind = PENDING_LOGIN.get("kind")
        if kind:
            PENDING_LOGIN["kind"] = ""
            spec = PENDING_LOGIN.get("spec") or ""
            try:
                if kind == "baidu_oauth":
                    cid, sec = (spec.split(",", 1) + [""])[:2]
                    open_baidu_oauth(cid, sec)
                else:
                    open_web_login(kind)
            except Exception as exc:  # noqa: BLE001
                log("[login] 打开失败:", exc)
        return True

    def back_to_disk(self, mount, msg=""):
        """登录完成：刷新界面 → 进到该网盘 → 提示结果。"""
        self.wv.reload()
        def go():
            self.send_js("window.load && window.load(%s)" % json.dumps(mount, ensure_ascii=False))
            if msg:
                self.send_js("window.toast && window.toast(%s)" % json.dumps(msg, ensure_ascii=False))
            return False
        GLib.timeout_add(1400, go)

    def reload_ui_and_toast(self, msg):
        self.wv.reload()
        GLib.timeout_add(1200, lambda: self.send_js(
            "window.toast && window.toast(%s)" % json.dumps(msg, ensure_ascii=False)) or False)

    def send_js(self, code):
        self.wv.evaluate_javascript(code, -1, None, None, None, None, None)
        return False

    def on_load(self, wv, ev):
        if ev == WebKit.LoadEvent.FINISHED:
            log("[ui] 界面已加载")

    def send(self, act):
        self.wv.evaluate_javascript("window.__luInput && window.__luInput(%s)" % json.dumps(act),
                                    -1, None, None, None, None, None)
        return False


def main():
    app = App()
    try:
        return app.run(sys.argv)
    finally:
        try:
            subprocess.run(["pkill", "-x", "openlist"], timeout=3)
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    sys.exit(main())
