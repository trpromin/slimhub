"""Облака Slimhub: виды облаков, вход по коду (OAuth device flow), адрес и пароль, данные входа, запуск rclone.

Общая часть помощников slimhub-storage (storagectl.py, «Хранилища») и slimhub-backup (backupctl.py, «Резервные копии»):
работает от root, только стандартная библиотека, ставится рядом с каждым из них. Входят в облако в «Хранилищах»,
а копии и Фильмотека пользуются готовым входом. Данные входа — /etc/slimhub-storage/clouds (только root): на каждое
облако свой rclone.conf (раздел «cloud»), rclone сам переписывает его, когда обновляет токен, и описание облака (json).
Всё, что пришло от пользователя, проверяется здесь: rclone умеет запускать команды и читать файлы по указанию
из своей настройки, поэтому такие параметры и виды подключений отклоняются.
"""
from __future__ import annotations

import base64
import configparser
import datetime as dt
import fcntl
import http.server
import io
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class StoreError(Exception):
    def __init__(self, code: str, **detail):
        super().__init__(code)
        self.code = code
        self.detail = detail

    def as_dict(self) -> dict:
        return {"ok": False, "error": self.code, **self.detail}


BackupError = StoreError                    # прежнее имя: помощник копий и его тесты

# Переопределяется переменной окружения (тесты); sudo окружение сбрасывает.
ETC = Path(os.environ.get("SLIMHUB_STORAGE_ETC") or "/etc/slimhub-storage")
OLD_ETC = Path("/etc/slimhub-backup")       # здесь входы в облака лежали до появления «Хранилищ»

FOLDER = "Slimhub/slimhub-backup"           # папка копии в облаке со входом по коду
LIST_NAME = "list.json"                     # список хранилищ без секретов: он входит в резервную копию
BACKUP_DIR = "slimhub-backup"               # папка копии на сервере и в хранилищах с адресом и паролем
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
# У этих облаков первая часть пути — корзина (bucket): папки показываются внутри неё
BUCKET_TYPES = ("s3", "b2", "azureblob", "swift", "storj")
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


# ---------------------------------------------------------------- файлы

def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def write_secret(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new")          # mkstemp создаёт файл с правами 0600
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- команды системы

class Runner:
    """Запуск внешних программ. В тестах заменяется подделкой."""

    def run(self, cmd: list[str], check: bool = True, timeout: float | None = 600, input: str | None = None,
            env: dict | None = None) -> subprocess.CompletedProcess:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input,
                               stdin=subprocess.DEVNULL if input is None else None,
                               env={**os.environ, "LC_ALL": "C", **(env or {})})
        except subprocess.TimeoutExpired:
            raise StoreError("command_timeout", command=cmd[0])
        except OSError as e:
            raise StoreError("command_missing", command=cmd[0], strerror=e.strerror)
        if check and r.returncode != 0:
            raise StoreError("command_failed", command=cmd[0], rc=r.returncode,
                             output=(r.stderr or r.stdout or "").strip()[-400:])
        return r

    def watch(self, cmd: list[str], tick=None, line=None, timeout: float | None = None,
              env: dict | None = None, err_line=None) -> subprocess.CompletedProcess:
        """Долгая команда с наблюдением: line(строка) — на каждую строку вывода, err_line — на строку журнала (stderr),
        tick(pid) — раз в секунду."""
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True,
                                 env={**os.environ, "LC_ALL": "C", **(env or {})})
        except OSError as e:
            raise StoreError("command_missing", command=cmd[0], strerror=e.strerror)
        out: list[str] = []
        err: list[str] = []

        def pump(stream, buf, cb):
            for s in stream:
                buf.append(s)
                if cb:
                    try:
                        cb(s)
                    except Exception:  # noqa: BLE001 — сбой разбора хода не должен прерывать работу
                        pass

        readers = [threading.Thread(target=pump, args=(p.stdout, out, line), daemon=True),
                   threading.Thread(target=pump, args=(p.stderr, err, err_line), daemon=True)]
        for t in readers:
            t.start()
        start = time.monotonic()
        while True:
            try:
                p.wait(timeout=1)
                break
            except subprocess.TimeoutExpired:
                if timeout and time.monotonic() - start > timeout:
                    p.kill()
                    p.wait()
                    raise StoreError("command_timeout", command=cmd[0])
                if tick:
                    try:
                        tick(p.pid)
                    except Exception:  # noqa: BLE001
                        pass
        for t in readers:
            t.join(5)
        p.stdout.close()
        p.stderr.close()
        return subprocess.CompletedProcess(cmd, p.returncode, "".join(out), "".join(err))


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
        raise StoreError("cloud_offline")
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
        raise StoreError("cloud_keys_wrong", output=str(r.get("error_description") or r.get("error") or status)[:200])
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
            raise StoreError("cloud_login_failed", output="refresh_token")
        return token_json(r)
    err = str(r.get("error") or status)
    if err in ("authorization_pending", "slow_down"):
        return None
    if err in ("access_denied", "authorization_declined"):
        raise StoreError("cloud_denied")
    if err in ("expired_token", "invalid_grant", "bad_verification_code", "code_expired"):
        raise StoreError("cloud_expired")
    if err in ("invalid_client", "unauthorized_client"):
        raise StoreError("cloud_keys_wrong", output=str(r.get("error_description") or err)[:200])
    raise StoreError("cloud_login_failed", output=str(r.get("error_description") or err)[:200])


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
            raise StoreError("cloud_login_failed", output=str((d.get("error") or {}).get("message") or status)[:200])
        s.update(drive_id=str(d["id"]), drive_type=str(d.get("driveType") or "personal"), disable_site_permission="true")
    s["token"] = json.dumps(token)
    return s


# ---------------------------------------------------------------- адрес и пароль

def clean(value, limit: int = 512) -> str:
    """Одна строка без управляющих символов: перевод строки добавил бы в rclone.conf свои параметры."""
    s = str(value if value is not None else "").strip()
    if len(s) > limit or re.search(r"[\x00-\x1f\x7f]", s):
        raise StoreError("cloud_field")
    return s


def folder_of(value, default: str) -> str:
    parts = [p for p in clean(value).replace("\\", "/").split("/") if p not in ("", ".")]
    if ".." in parts:
        raise StoreError("cloud_field", field="folder")
    return "/".join(parts) or default


def form_section(kind: str, fields: dict, obscure) -> tuple[dict, str, str]:
    """(раздел rclone.conf, папка копии, подпись). obscure — функция «пароль → вид, который хранит rclone»."""
    f = {k: clean(v) for k, v in fields.items() if k != "config"}
    for k in KINDS[kind]["need"]:
        if not f.get(k):
            raise StoreError("cloud_field", field=k)
    if kind == "webdav":
        u = urllib.parse.urlsplit(f["url"] if "://" in f["url"] else "https://" + f["url"])
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            raise StoreError("cloud_field", field="url")
        vendor = "nextcloud" if "/remote.php/" in u.path else "other"
        return ({"type": "webdav", "url": urllib.parse.urlunsplit(u), "vendor": vendor, "user": f["user"],
                 "pass": obscure(f["pass"])}, folder_of(f.get("folder"), BACKUP_DIR), u.hostname)
    if kind == "sftp":
        port = f.get("port") or "22"
        if not HOST_RE.match(f["host"]):
            raise StoreError("cloud_field", field="host")
        if not port.isdigit() or not 0 < int(port) < 65536:
            raise StoreError("cloud_field", field="port")
        return ({"type": "sftp", "host": f["host"], "port": port, "user": f["user"], "pass": obscure(f["pass"]),
                 "shell_type": "none", "md5sum_command": "none", "sha1sum_command": "none"},
                folder_of(f.get("folder"), BACKUP_DIR), f["host"])
    if kind in ("s3", "b2"):
        if not BUCKET_RE.match(f["bucket"]):
            raise StoreError("cloud_field", field="bucket")
        path = f["bucket"] + "/" + folder_of(f.get("folder"), BACKUP_DIR)
        if kind == "b2":
            return {"type": "b2", "account": f["key_id"], "key": f["key_secret"], "hard_delete": "true"}, path, f["bucket"]
        ep = f["endpoint"].removeprefix("https://").rstrip("/")
        if not re.match(r"^(http://)?[A-Za-z0-9.-]+(:\d{1,5})?$", ep):
            raise StoreError("cloud_field", field="endpoint")
        s = {"type": "s3", "provider": "AWS" if ep.endswith("amazonaws.com") else "Other", "endpoint": ep,
             "access_key_id": f["key_id"], "secret_access_key": f["key_secret"], "no_check_bucket": "true"}
        if f.get("region"):
            s["region"] = f["region"]
        return s, path, f["bucket"]
    if kind == "mega":
        return {"type": "mega", "user": f["user"], "pass": obscure(f["pass"]), "hard_delete": "true"}, FOLDER, f["user"]
    raise StoreError("bad_request")


def import_section(text, folder) -> tuple[dict, str, str]:
    """Раздел из чужого rclone.conf («rclone config show имя»). Берём первый и только разрешённые параметры."""
    text = str(text or "")
    if len(text) > 16384 or "\x00" in text:
        raise StoreError("cloud_import", output="size")
    cp = _parser()
    try:
        cp.read_string(text if re.search(r"^\s*\[", text, re.M) else "[cloud]\n" + text)
    except configparser.Error:
        raise StoreError("cloud_import", output="ini")
    if len(cp.sections()) != 1:
        raise StoreError("cloud_import", output="sections")
    s = {k: v.strip() for k, v in cp.items(cp.sections()[0])}
    if s.get("type") not in IMPORT_TYPES:
        raise StoreError("cloud_import", output="type = " + clean(s.get("type"))[:40])
    for k, v in s.items():
        if not OPTION_RE.match(k) or BAD_OPTION.search(k) or re.search(r"[\x00-\x1f\x7f]", v):
            raise StoreError("cloud_import", output=re.sub(r"[^A-Za-z0-9_.-]", "?", k)[:40])
    if s["type"] == "sftp":
        s.update(shell_type="none", md5sum_command="none", sha1sum_command="none")
    default = BACKUP_DIR if s["type"] in BUCKET_TYPES else FOLDER
    path = folder_of(folder, default)
    if s["type"] in BUCKET_TYPES and "/" not in path:
        path += "/" + BACKUP_DIR if path != BACKUP_DIR else ""
    return s, path, s["type"]


def root_of(rtype: str, path: str) -> str:
    """С чего начинаются папки облака: корзина у S3 и подобных, иначе корень."""
    return path.split("/", 1)[0] if rtype in BUCKET_TYPES and path else ""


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
                raise StoreError("cloud_field")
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


# ---------------------------------------------------------------- данные входа

def is_cloud(cid) -> bool:
    return isinstance(cid, str) and bool(ID_RE.match(cid))


def cloud_file(cid: str, ext: str) -> Path:
    if not is_cloud(cid):
        raise StoreError("bad_request")
    return ETC / "clouds" / f"{cid}.{ext}"


def list_clouds(lost: bool = False) -> list[dict]:
    """Облака, в которые выполнен вход. path — папка резервной копии, root — откуда начинаются папки облака.
    lost — вместе с восстановленными из копии: описание есть, а входа нет (поле lost)."""
    out = []
    for p in sorted((ETC / "clouds").glob("cloud-*.json")):
        d = read_json(p)
        if isinstance(d, dict) and is_cloud(p.stem) and d.get("kind") in KINDS:
            gone = not cloud_file(p.stem, "conf").is_file()
            if gone and not lost:
                continue
            out.append({"id": p.stem, "lost": gone, "kind": d["kind"], "name": d.get("name") or d["kind"], "cloud": True, "mount": None,
                        "path": d.get("path"), "root": d.get("root") or "", "free": d.get("free"),
                        "has_repo": bool(d.get("has_repo")), "ts": d.get("ts", 0), "login_ts": d.get("login_ts", 0)})
    return out


def cloud_info(cid: str) -> dict | None:
    return next((c for c in list_clouds() if c["id"] == cid), None)


def save_cloud(cid: str, section: dict, info: dict) -> None:
    write_secret(cloud_file(cid, "conf"), dump_sections({"cloud": section}))
    os.chmod(cloud_file(cid, "conf").parent, 0o700)
    write_json(cloud_file(cid, "json"), {**info, "ts": time.time()})


def update_cloud(cid: str, **fields) -> dict:
    info = read_json(cloud_file(cid, "json")) or {}
    info.update(fields)
    write_json(cloud_file(cid, "json"), info)
    return info


def drop_cloud(cid: str) -> None:
    for ext in ("conf", "json", "hosts"):
        cloud_file(cid, ext).unlink(missing_ok=True)


def migrate(old: Path | None = None) -> None:
    """Входы в облака из прежних версий (у помощника копий, /etc/slimhub-backup) — один раз в общее место."""
    old = old or OLD_ETC
    src = old / "clouds"
    files = sorted(src.glob("cloud-*.*")) if src.is_dir() else []
    loose = [n for n in ("cloud-keys.json", "cloud-pending.json") if (old / n).is_file()]
    if not files and not loose:
        return
    ETC.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(ETC / ".migrate.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        (ETC / "clouds").mkdir(mode=0o700, exist_ok=True)
        for f in files:
            if not f.is_file():
                continue                                    # перенёс второй помощник, пока ждали замок
            dst = ETC / "clouds" / f.name
            if not dst.exists():
                data = f.read_text(encoding="utf-8")
                if f.suffix == ".conf":                     # ключ сервера SFTP лежит рядом: путь к нему меняется
                    data = data.replace(str(src / (f.stem + ".hosts")), str(ETC / "clouds" / (f.stem + ".hosts")))
                write_secret(dst, data.rstrip("\n"))
            f.unlink(missing_ok=True)
        for n in loose:
            if not (ETC / n).exists() and (old / n).is_file():
                write_secret(ETC / n, (old / n).read_text(encoding="utf-8").rstrip("\n"))
            (old / n).unlink(missing_ok=True)


# ---------------------------------------------------------------- rclone для облака

def rclone_backends(runner: Runner) -> set[str]:
    r = runner.run(["rclone", "help", "backends"], check=False, timeout=20)
    return {line.split()[0] for line in r.stdout.splitlines() if line.startswith("  ") and line.split()}


def have_rclone() -> bool:
    import shutil
    return shutil.which("rclone") is not None


def cloud_state(runner: Runner) -> dict:
    """Какие облака можно выбрать (MEGA, например, есть не в каждой сборке rclone) и для каких уже есть ключи."""
    if not have_rclone():
        return {"rclone": False, "kinds": [], "keys": []}
    have = rclone_backends(runner)
    keys = read_json(ETC / "cloud-keys.json") or {}
    return {"rclone": True, "kinds": [k for k, v in KINDS.items() if v["type"] is None or v["type"] in have],
            "keys": [k for k in keys if k in OAUTH]}


def needs_relay(section: dict) -> bool:
    return section.get("type") == "onedrive" and bool(section.get("client_id")) and not section.get("client_secret")


class Remote:
    """Облако для rclone: свой rclone.conf (раздел «cloud») и, для OneDrive без секрета, посредник токена."""

    def __init__(self, cid: str):
        self.id = cid
        self.info = cloud_info(cid)
        if not self.info:
            raise StoreError("cloud_login")
        self.relay: TokenRelay | None = None
        self.env: dict = {}

    def __enter__(self) -> "Remote":
        conf = cloud_file(self.id, "conf")
        self.env = {"RCLONE_CONFIG": str(conf)}
        if needs_relay(read_sections(conf.read_text(encoding="utf-8")).get("cloud") or {}):
            self.relay = TokenRelay().__enter__()
            self.env["RCLONE_ONEDRIVE_TOKEN_URL"] = self.relay.url
        return self

    def __exit__(self, *a):
        if self.relay:
            self.relay.__exit__()
            self.relay = None

    def rclone(self, runner: Runner, *args: str, timeout: float = 25) -> subprocess.CompletedProcess:
        r = runner.run(["rclone", "--contimeout", "10s", "--timeout", "20s", "--retries", "1", "--low-level-retries", "2",
                        *args], check=False, timeout=timeout, env=self.env)
        if r.returncode not in (0, 3):                     # 3 — папки нет
            text = (r.stderr or "") + (r.stdout or "")
            raise StoreError(classify(text) or "cloud_failed", output=text.strip()[-300:])
        return r

    def free(self, runner: Runner) -> int | None:
        """Свободное место; None — облако его не сообщает."""
        try:
            d = json.loads(self.rclone(runner, "about", "--json", "cloud:").stdout or "{}")
        except (StoreError, ValueError):
            return None
        n = d.get("free")
        if n is None and d.get("total"):
            n = d["total"] - (d.get("used") or 0) - (d.get("trashed") or 0)
        return max(0, int(n)) if n is not None else None

    def has_repo(self, runner: Runner) -> bool:
        r = self.rclone(runner, "lsf", "--files-only", "cloud:" + (self.info.get("path") or FOLDER))
        return r.returncode == 0 and "config" in r.stdout.split("\n")

    def check(self, runner: Runner) -> None:
        """Вход действует: облако отвечает на список папок в корне."""
        self.rclone(runner, "lsf", "--dirs-only", "--max-depth", "1", "cloud:" + (self.info.get("root") or ""))

    def refresh(self, runner: Runner) -> dict:
        """Проверяет вход и запоминает место и наличие копии — экраны показывают их без обращения к облаку."""
        self.check(runner)
        return update_cloud(self.id, has_repo=self.has_repo(runner), free=self.free(runner), ts=time.time())


# ---------------------------------------------------------------- вход в облако (команды помощника)

def _kind(req: dict, login: str) -> str:
    kind = req.get("kind")
    if kind not in KINDS or KINDS[kind]["login"] not in (login, "import" if login == "form" else login):
        raise StoreError("bad_request")
    if not have_rclone():
        raise StoreError("rclone_missing")
    return kind


def _new_or_same(req: dict) -> str:
    """Новое облако или повторный вход в уже подключённое."""
    if req.get("id") is None:
        return "cloud-" + secrets.token_hex(4)
    if not is_cloud(req["id"]):
        raise StoreError("bad_request")
    return req["id"]


def cmd_cloud_keys(req: dict, runner: Runner) -> dict:
    """Свои ключи приложения (один раз на вид облака). Пустой запрос — забыть."""
    kind = _kind(req, "device")
    keys = read_json(ETC / "cloud-keys.json") or {}
    if req.get("forget"):
        keys.pop(kind, None)
    else:
        cid, secret = clean(req.get("client_id")), clean(req.get("client_secret"))
        if not re.match(r"^[A-Za-z0-9._-]{8,200}$", cid):
            raise StoreError("cloud_field", field="client_id")
        if KINDS[kind]["secret"] and not secret:
            raise StoreError("cloud_field", field="client_secret")
        entry = {"client_id": cid, **({"client_secret": secret} if KINDS[kind]["secret"] else {})}
        device_start(kind, entry)                     # сразу проверяем: облако должно выдать код
        keys[kind] = entry
    write_json(ETC / "cloud-keys.json", keys)
    return {"ok": True}


def cmd_cloud_start(req: dict, runner: Runner) -> dict:
    kind = _kind(req, "device")
    keys = (read_json(ETC / "cloud-keys.json") or {}).get(kind)
    if not keys:
        raise StoreError("cloud_no_keys")
    cid = _new_or_same(req)
    d = device_start(kind, keys)
    write_json(ETC / "cloud-pending.json", {"id": cid, "kind": kind, **d})
    return {"ok": True, "id": cid, "code": d["user_code"], "url": d["url"], "interval": d["interval"], "expires": d["expires"]}


def cmd_cloud_poll(req: dict, runner: Runner) -> dict:
    p = read_json(ETC / "cloud-pending.json")
    if not p or p["id"] != req.get("id"):
        raise StoreError("cloud_expired")
    keys = (read_json(ETC / "cloud-keys.json") or {}).get(p["kind"])
    if not keys or time.time() > p["expires"]:
        raise StoreError("cloud_expired")
    if time.time() - p.get("asked", 0) < p["interval"]:
        return {"ok": True, "state": "pending"}
    write_json(ETC / "cloud-pending.json", {**p, "asked": time.time()})
    token = device_poll(p["kind"], keys, p["device_code"])
    if not token:
        return {"ok": True, "state": "pending"}
    (ETC / "cloud-pending.json").unlink(missing_ok=True)
    return connect(p["id"], p["kind"], device_section(p["kind"], keys, token), FOLDER, KINDS[p["kind"]]["name"], runner)


def cmd_cloud_form(req: dict, runner: Runner) -> dict:
    kind = _kind(req, "form")
    fields = req.get("fields")
    if not isinstance(fields, dict):
        raise StoreError("bad_request")
    if kind == "other":
        section, path, name = import_section(fields.get("config"), fields.get("folder"))
    else:
        section, path, name = form_section(
            kind, fields, lambda pw: runner.run(["rclone", "obscure", "-"], input=pw, timeout=20).stdout.strip())
    if section["type"] not in rclone_backends(runner):
        raise StoreError("cloud_unsupported", output=section["type"])
    return connect(_new_or_same(req), kind, section, path, name, runner)


def connect(cid: str, kind: str, section: dict, path: str, name: str, runner: Runner) -> dict:
    """Сохраняет вход и проверяет его списком папок. Не вышло — прежний вход остаётся как был.
    Повторный вход в подключённое облако сохраняет его название и папку копии."""
    old = [(cloud_file(cid, x), cloud_file(cid, x).read_bytes() if cloud_file(cid, x).is_file() else None)
           for x in ("conf", "json", "hosts")]
    prev = read_json(cloud_file(cid, "json")) or {}
    if section["type"] == "sftp" and kind == "sftp":
        # ключ сервера запоминаем при входе: подменённому серверу пароль потом не отправится
        r = runner.run(["ssh-keyscan", "-T", "8", "-p", section["port"], section["host"]], check=False, timeout=20)
        hosts = "\n".join(x for x in r.stdout.splitlines() if x and not x.startswith("#"))
        if not hosts:
            raise StoreError("cloud_offline")
        write_secret(cloud_file(cid, "hosts"), hosts)
        section = {**section, "known_hosts_file": str(cloud_file(cid, "hosts"))}
    path = prev.get("path") or path
    info = {"kind": kind, "name": prev.get("label") or name, "path": path, "root": root_of(section["type"], path),
            "login_ts": time.time(), **({"label": prev["label"]} if prev.get("label") else {})}
    try:
        save_cloud(cid, section, info)
        with Remote(cid) as remote:
            info = remote.refresh(runner)
    except StoreError:
        for f, data in old:
            if data is None:
                f.unlink(missing_ok=True)
            else:
                f.write_bytes(data)
        raise
    return {"ok": True, "state": "ok", "id": cid, "kind": kind, "name": info.get("name") or name, "free": info.get("free"),
            "has_repo": info.get("has_repo")}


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
                except StoreError:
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
