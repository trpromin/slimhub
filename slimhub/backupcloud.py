"""Облака для резервных копий: виды облаков, вход по коду (OAuth device flow), настройка rclone.

Часть помощника slimhub-backup (работает от root, только стандартная библиотека), ставится рядом с backupctl.py.
restic обращается к облаку через «rclone serve restic»; данные входа лежат в rclone.conf помощника (только root).
Всё, что пришло от пользователя, проверяется здесь: rclone умеет запускать команды и читать файлы по указанию
из своей настройки, поэтому такие параметры и виды подключений отклоняются.
"""
from __future__ import annotations

import base64
import configparser
import datetime as dt
import http.server
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request


class BackupError(Exception):
    def __init__(self, code: str, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"ok": False, "error": self.code, **self.detail}


FOLDER = "Slimhub/slimhub-backup"           # папка копии в облаке со входом по коду
# login: device — код на телефоне (нужны свои ключи приложения), form — адрес и пароль, import — раздел rclone.conf
KINDS = {
    "google": {"type": "drive", "login": "device", "name": "Google Drive", "secret": True},
    "onedrive": {"type": "onedrive", "login": "device", "name": "OneDrive", "secret": False},
    "yandex": {"type": "yandex", "login": "device", "name": "Yandex Disk", "secret": True},
    "webdav": {"type": "webdav", "login": "form", "name": "WebDAV", "need": ("url", "user", "pass")},
    "sftp": {"type": "sftp", "login": "form", "name": "SFTP", "need": ("host", "user", "pass")},
    "s3": {"type": "s3", "login": "form", "name": "S3", "need": ("endpoint", "bucket", "key_id", "key_secret")},
    "b2": {"type": "b2", "login": "form", "name": "Backblaze B2", "need": ("bucket", "key_id", "key_secret")},
    "mega": {"type": "mega", "login": "form", "name": "MEGA", "need": ("user", "pass")},
    "other": {"type": None, "login": "import", "name": "rclone", "need": ("config",)},
}
# Импорт настройки rclone: только сами облака. Без local, alias, crypt, union и прочих обёрток — они открыли бы
# помощнику (root) файлы сервера.
IMPORT_TYPES = {"drive", "onedrive", "yandex", "dropbox", "box", "pcloud", "webdav", "sftp", "s3", "b2", "mega", "koofr",
                "jottacloud", "mailru", "hidrive", "zoho", "opendrive", "putio", "premiumizeme", "sharefile", "azureblob",
                "swift", "ftp", "seafile", "protondrive", "storj", "pikpak"}
# Параметры rclone, которые запускают команды или читают файлы сервера
BAD_OPTION = re.compile(r"command|^ssh$|_file$|_path$|socket|env_auth|agent|cache_dir|^config_|^remote$|^upstreams$")
OPTION_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")           # без точки: «global.x» и «override.x» меняют сам rclone
ID_RE = re.compile(r"^cloud-[0-9a-f]{8}$")
HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
BUCKET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,62}$")

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
OAUTH = {
    "google": {"device": "https://oauth2.googleapis.com/device/code", "token": "https://oauth2.googleapis.com/token",
               "scope": "https://www.googleapis.com/auth/drive.file"},      # только файлы, созданные самим приложением
    "onedrive": {"device": "https://login.microsoftonline.com/common/oauth2/v2.0/devicecode",
                 "token": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                 "scope": "Files.ReadWrite offline_access"},
    "yandex": {"device": "https://oauth.yandex.ru/device/code", "token": "https://oauth.yandex.ru/token", "scope": ""},
}
GRAPH_DRIVE = "https://graph.microsoft.com/v1.0/me/drive"


# ---------------------------------------------------------------- HTTP

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # ответы OAuth не перенаправляются; ключи на другой адрес не уходят
        return None


def http_json(url: str, form: dict | None = None, bearer: str | None = None, timeout: float = 15) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            status, body = r.status, r.read(1 << 20)
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read(1 << 20)
    except (OSError, ValueError):
        raise BackupError("cloud_offline")
    try:
        out = json.loads(body or b"{}")
    except ValueError:
        out = {}
    return status, out if isinstance(out, dict) else {}


# ---------------------------------------------------------------- вход по коду

def device_start(kind: str, keys: dict) -> dict:
    o = OAUTH[kind]
    form = {"client_id": keys["client_id"]}
    if o["scope"]:
        form["scope"] = o["scope"]
    status, r = http_json(o["device"], form)
    url = r.get("verification_url") or r.get("verification_uri")
    if status != 200 or not r.get("device_code") or not r.get("user_code") or not str(url or "").startswith("https://"):
        raise BackupError("cloud_keys_wrong", output=str(r.get("error_description") or r.get("error") or status)[:200])
    return {"device_code": str(r["device_code"]), "user_code": str(r["user_code"]), "url": str(url),
            "interval": max(5, int(r.get("interval") or 5)), "expires": time.time() + int(r.get("expires_in") or 600)}


def device_poll(kind: str, keys: dict, device_code: str) -> dict | None:
    """Токен для rclone или None, если на телефоне ещё не подтвердили."""
    o = OAUTH[kind]
    form = {"client_id": keys["client_id"]}
    if kind == "yandex":
        form.update(grant_type="device_code", code=device_code)
    else:
        form.update(grant_type=DEVICE_GRANT, device_code=device_code)
    if keys.get("client_secret"):
        form["client_secret"] = keys["client_secret"]
    status, r = http_json(o["token"], form)
    if status == 200 and r.get("access_token"):
        if not r.get("refresh_token"):
            raise BackupError("cloud_login_failed", output="refresh_token")
        return token_json(r)
    err = str(r.get("error") or status)
    if err in ("authorization_pending", "slow_down"):
        return None
    if err in ("access_denied", "authorization_declined"):
        raise BackupError("cloud_denied")
    if err in ("expired_token", "invalid_grant", "bad_verification_code", "code_expired"):
        raise BackupError("cloud_expired")
    if err in ("invalid_client", "unauthorized_client"):
        raise BackupError("cloud_keys_wrong", output=str(r.get("error_description") or err)[:200])
    raise BackupError("cloud_login_failed", output=str(r.get("error_description") or err)[:200])


def token_json(r: dict) -> dict:
    life = min(int(r.get("expires_in") or 3600), 10 * 365 * 86400)
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=life)
    return {"access_token": r["access_token"], "token_type": "Bearer", "refresh_token": r["refresh_token"],
            "expiry": exp.strftime("%Y-%m-%dT%H:%M:%SZ")}


def device_section(kind: str, keys: dict, token: dict) -> dict:
    s = {"type": KINDS[kind]["type"], "client_id": keys["client_id"]}
    if keys.get("client_secret"):
        s["client_secret"] = keys["client_secret"]
    if kind == "google":
        s.update(scope="drive.file", use_trash="false")          # старые версии копии не занимают место в корзине
    elif kind == "yandex":
        s["hard_delete"] = "true"
    elif kind == "onedrive":
        status, d = http_json(GRAPH_DRIVE, bearer=token["access_token"])
        if status != 200 or not d.get("id"):
            raise BackupError("cloud_login_failed", output=str((d.get("error") or {}).get("message") or status)[:200])
        s.update(drive_id=str(d["id"]), drive_type=str(d.get("driveType") or "personal"), disable_site_permission="true")
    s["token"] = json.dumps(token)
    return s


# ---------------------------------------------------------------- адрес и пароль

def clean(value, limit: int = 512) -> str:
    """Одна строка без управляющих символов: перевод строки добавил бы в rclone.conf свои параметры."""
    s = str(value if value is not None else "").strip()
    if len(s) > limit or re.search(r"[\x00-\x1f\x7f]", s):
        raise BackupError("cloud_field")
    return s


def folder_of(value, default: str) -> str:
    parts = [p for p in clean(value).replace("\\", "/").split("/") if p not in ("", ".")]
    if ".." in parts:
        raise BackupError("cloud_field", field="folder")
    return "/".join(parts) or default


def form_section(kind: str, fields: dict, obscure) -> tuple[dict, str, str]:
    """(раздел rclone.conf, папка копии, подпись). obscure — функция «пароль → вид, который хранит rclone»."""
    f = {k: clean(v) for k, v in fields.items() if k != "config"}
    for k in KINDS[kind]["need"]:
        if not f.get(k):
            raise BackupError("cloud_field", field=k)
    if kind == "webdav":
        u = urllib.parse.urlsplit(f["url"] if "://" in f["url"] else "https://" + f["url"])
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            raise BackupError("cloud_field", field="url")
        vendor = "nextcloud" if "/remote.php/" in u.path else "other"
        return ({"type": "webdav", "url": urllib.parse.urlunsplit(u), "vendor": vendor, "user": f["user"],
                 "pass": obscure(f["pass"])}, folder_of(f.get("folder"), "slimhub-backup"), u.hostname)
    if kind == "sftp":
        port = f.get("port") or "22"
        if not HOST_RE.match(f["host"]):
            raise BackupError("cloud_field", field="host")
        if not port.isdigit() or not 0 < int(port) < 65536:
            raise BackupError("cloud_field", field="port")
        return ({"type": "sftp", "host": f["host"], "port": port, "user": f["user"], "pass": obscure(f["pass"]),
                 "shell_type": "none", "md5sum_command": "none", "sha1sum_command": "none"},
                folder_of(f.get("folder"), "slimhub-backup"), f["host"])
    if kind in ("s3", "b2"):
        if not BUCKET_RE.match(f["bucket"]):
            raise BackupError("cloud_field", field="bucket")
        path = f["bucket"] + "/" + folder_of(f.get("folder"), "slimhub-backup")
        if kind == "b2":
            return {"type": "b2", "account": f["key_id"], "key": f["key_secret"], "hard_delete": "true"}, path, f["bucket"]
        ep = f["endpoint"].removeprefix("https://").rstrip("/")
        if not re.match(r"^(http://)?[A-Za-z0-9.-]+(:\d{1,5})?$", ep):
            raise BackupError("cloud_field", field="endpoint")
        s = {"type": "s3", "provider": "AWS" if ep.endswith("amazonaws.com") else "Other", "endpoint": ep,
             "access_key_id": f["key_id"], "secret_access_key": f["key_secret"], "no_check_bucket": "true"}
        if f.get("region"):
            s["region"] = f["region"]
        return s, path, f["bucket"]
    if kind == "mega":
        return {"type": "mega", "user": f["user"], "pass": obscure(f["pass"]), "hard_delete": "true"}, FOLDER, f["user"]
    raise BackupError("bad_request")


def import_section(text, folder) -> tuple[dict, str, str]:
    """Раздел из чужого rclone.conf («rclone config show имя»). Берём первый и только разрешённые параметры."""
    text = str(text or "")
    if len(text) > 16384 or "\x00" in text:
        raise BackupError("cloud_import", output="size")
    cp = _parser()
    try:
        cp.read_string(text if re.search(r"^\s*\[", text, re.M) else "[cloud]\n" + text)
    except configparser.Error:
        raise BackupError("cloud_import", output="ini")
    if len(cp.sections()) != 1:
        raise BackupError("cloud_import", output="sections")
    s = {k: v.strip() for k, v in cp.items(cp.sections()[0])}
    if s.get("type") not in IMPORT_TYPES:
        raise BackupError("cloud_import", output="type = " + clean(s.get("type"))[:40])
    for k, v in s.items():
        if not OPTION_RE.match(k) or BAD_OPTION.search(k) or re.search(r"[\x00-\x1f\x7f]", v):
            raise BackupError("cloud_import", output=re.sub(r"[^A-Za-z0-9_.-]", "?", k)[:40])
    if s["type"] == "sftp":
        s.update(shell_type="none", md5sum_command="none", sha1sum_command="none")
    default = "slimhub-backup" if s["type"] in ("s3", "b2", "azureblob", "swift", "storj") else FOLDER
    path = folder_of(folder, default)
    if s["type"] in ("s3", "b2", "azureblob", "swift", "storj") and "/" not in path:
        path += "/slimhub-backup" if path != "slimhub-backup" else ""
    return s, path, s["type"]


# ---------------------------------------------------------------- rclone.conf

def _parser() -> configparser.RawConfigParser:
    cp = configparser.RawConfigParser(strict=True, delimiters=("=",), comment_prefixes=("#", ";"), default_section="\0")
    cp.optionxform = str
    return cp


def read_sections(text: str) -> dict[str, dict]:
    cp = _parser()
    try:
        cp.read_string(text)
    except configparser.Error:
        return {}
    return {n: dict(cp.items(n)) for n in cp.sections()}


def dump_sections(sections: dict[str, dict]) -> str:
    out = io.StringIO()
    for name, s in sections.items():
        out.write(f"[{name}]\n")
        for k, v in s.items():
            if re.search(r"[\r\n\x00]", f"{k}{v}"):
                raise BackupError("cloud_field")
            out.write(f"{k} = {v}\n")
        out.write("\n")
    return out.getvalue()


def classify(text: str) -> str | None:
    """Код ошибки по сообщению rclone: место, вход, связь."""
    t = text.lower()
    if re.search(r"storagequotaexceeded|quotalimitreached|insufficient ?storage|over quota|overquota|quota exceeded|notenoughspace|"
                 r"diskfull|storage_cap_exceeded|\b507\b", t):
        return "no_space"
    if "key mismatch" in t:
        return "cloud_hostkey"
    if re.search(r"invalid_grant|invalid_client|couldn't fetch token|token (has been )?expired|empty token|unauthorized|"
                 r"unable to authenticate|invalidaccesskeyid|signaturedoesnotmatch|bad_auth_token|couldn't login|"
                 r"\b401\b|accessdenied|access denied", t):
        return "cloud_login"
    if re.search(r"no such host|network is unreachable|connection refused|connection reset|i/o timeout|timeout awaiting|"
                 r"deadline exceeded|no route to host|temporary failure in name resolution|dial tcp|tls handshake", t):
        return "cloud_offline"
    return None


# ---------------------------------------------------------------- OneDrive: обновление токена без секрета

class TokenRelay:
    """rclone до версии 1.6x с чужим client_id и пустым секретом отправляет Microsoft свой встроенный секрет, и публичному
    приложению отказывают («Client is public so neither client_assertion nor client_secret should be presented»):
    вход работал бы только первый час. Пока работает rclone, запросы токена идут через этот адрес на 127.0.0.1,
    который убирает секрет и передаёт их Microsoft."""

    def __init__(self, target: str | None = None):
        target = target or OAUTH["onedrive"]["token"]

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                try:
                    n = min(int(self.headers.get("Content-Length") or 0), 65536)
                    form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode("utf-8", "replace")))
                    auth = self.headers.get("Authorization") or ""
                    if auth.startswith("Basic ") and "client_id" not in form:
                        user = base64.b64decode(auth[6:]).decode("utf-8", "replace").split(":", 1)[0]
                        form["client_id"] = urllib.parse.unquote_plus(user)
                    form.pop("client_secret", None)
                    if form.get("grant_type") != "refresh_token":
                        raise ValueError
                    status, out = http_json(target, form, timeout=30)
                except (ValueError, OSError):
                    status, out = 400, {"error": "invalid_request"}
                except BackupError:
                    status, out = 503, {"error": "temporarily_unavailable"}
                body = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/token"

    def __enter__(self) -> "TokenRelay":
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.httpd.shutdown()
        self.httpd.server_close()
