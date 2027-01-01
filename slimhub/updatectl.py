#!/usr/bin/env python3
"""Обновление Slimhub из лаунчера.

Один файл служит двум целям, как filesctl.py:

  · лаунчер импортирует его: узнаёт о новом релизе на GitHub и читает ход обновления;
  · копия в /usr/local/lib/slimhub-update/ (root:root) запускается как /usr/local/sbin/slimhub-update:
        install   (sudo, stdin {"version": "0.3.0"})  обновить до этого релиза
        rollback  (sudo)                              вернуть релиз, стоявший до последнего обновления
        run       (только из службы, которую запускают первые два)

Правила безопасности:
  · лаунчер передаёт только номер версии; адрес, файлы и ключ помощник знает сам;
  · ставится только архив с верной подписью релиза; номер версии внутри подписанного архива должен совпасть
    с запрошенным, поэтому старый подписанный архив нельзя выдать за новый;
  · install не понижает версию; назад — только rollback и только на то, что стояло раньше;
  · без ключа, без сохранённых параметров установки и при любой ошибке проверки ничего не меняется.

Только стандартная библиотека Python.
"""
from __future__ import annotations

import fcntl
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = "trpromin/slimhub"
API = "https://api.github.com/repos/" + REPO + "/releases/latest"
DOWNLOAD = "https://github.com/" + REPO + "/releases/download/v{v}/slimhub-{v}.tar.gz"
NAMESPACE, IDENTITY = "slimhub-release", "release@slimhub"
HELPER = "/usr/local/sbin/slimhub-update"
UNIT = "slimhub-update"
MAX_ARCHIVE, MAX_SIG = 100 * 2 ** 20, 16 * 1024
VERSION = re.compile(r"^(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\Z", re.ASCII)

STATE = Path("/var/lib/slimhub-update")             # архивы релизов и status.json (читает лаунчер)
SIGNERS = Path("/usr/local/lib/slimhub-update/allowed_signers")
PREFIX = Path("/opt/slimhub")
OPTIONS = Path("/etc/slimhub/install.args")


class UpdateError(Exception):
    """code — то, что интерфейс переводит в понятную фразу (web/update.js)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


def parse(version: str) -> tuple:
    if not isinstance(version, str) or not VERSION.match(version):
        raise UpdateError("bad_version")
    return tuple(int(x) for x in version.split("."))


def version_in(root: Path) -> str:
    """Номер версии в дереве Slimhub. Читается текстом: код из архива не выполняется."""
    try:
        text = (root / "slimhub" / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r'^__version__ = "([^"]+)"', text, re.M)
    return m.group(1) if m else ""


def installed_version() -> str:
    return version_in(PREFIX) or version_in(Path(__file__).resolve().parents[1])


def commit_suffix() -> str:
    try:
        from slimhub._commit import COMMIT
    except ImportError:
        return ""
    return f" ({COMMIT})" if re.fullmatch(r"[0-9a-f]{4,40}", COMMIT) else ""


def read_status() -> dict:
    try:
        st = json.loads((STATE / "status.json").read_text(encoding="utf-8"))
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def has_key() -> bool:
    try:
        return any(x.strip() and not x.lstrip().startswith("#") for x in SIGNERS.read_text(encoding="utf-8").splitlines())
    except OSError:
        return False


# ---------- сторона лаунчера ----------
def latest_release(opener=urllib.request.urlopen) -> dict | None:
    req = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json", "User-Agent": "Slimhub"})
    try:
        with opener(req, timeout=15) as r:
            data = json.loads(r.read(2 ** 20))
    except urllib.error.HTTPError as e:
        if e.code == 404:                                   # релизов ещё нет
            return None
        raise UpdateError("network", str(e))
    except (OSError, ValueError) as e:
        raise UpdateError("network", str(e))
    tag = str(data.get("tag_name") or "")
    version = tag[1:] if tag.startswith("v") else ""
    parse(version)
    return {"version": version, "notes": str(data.get("body") or "")[:4000]}


def status() -> dict:
    st = read_status()
    if st.get("state") == "running" and subprocess.run(
            ["systemctl", "is-active", "--quiet", UNIT + ".service"]).returncode != 0:
        st = dict(st, state="failed", code="interrupted")    # пропало питание или службу остановили
    return {"ok": True, "current": installed_version(), "available": os.path.exists(HELPER), **{"run": st},
            "canRollback": (STATE / "previous.tar.gz").exists()}


def call(action, data: dict) -> dict:
    try:
        if action == "status":
            return status()
        if action == "check":
            rel = latest_release()
            newer = bool(rel) and parse(rel["version"]) > parse(installed_version())
            return {**status(), "latest": rel, "newer": newer}
        if action in ("install", "rollback"):
            if not os.path.exists(HELPER):
                return {"ok": False, "code": "no_helper"}
            payload = {}
            if action == "install":
                parse(data.get("version"))
                payload = {"version": data["version"]}
            p = subprocess.run(["sudo", "-n", HELPER, action], input=json.dumps(payload), capture_output=True,
                               text=True, timeout=60)
            res = json.loads(p.stdout or "{}")
            return res if "ok" in res else {"ok": False, "code": "failed"}
        return {"ok": False, "code": "bad_request"}
    except UpdateError as e:
        return {"ok": False, "code": e.code}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"ok": False, "code": "failed"}


# ---------- сторона root ----------
def write_status(**st) -> None:
    STATE.mkdir(mode=0o755, parents=True, exist_ok=True)
    tmp = STATE / "status.json.new"
    tmp.write_text(json.dumps(dict(st, time=int(time.time()))), encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, STATE / "status.json")


def fetch(url: str, dest: Path, limit: int, opener=urllib.request.urlopen) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "Slimhub"})
    try:
        with opener(req, timeout=60) as r, dest.open("wb") as f:
            size = 0
            while chunk := r.read(2 ** 16):
                size += len(chunk)
                if size > limit:
                    raise UpdateError("too_big")
                f.write(chunk)
    except (OSError, ValueError) as e:
        raise UpdateError("network", str(e))


def verify(archive: Path, sig: Path) -> None:
    if not has_key():
        raise UpdateError("no_key")
    with archive.open("rb") as f:
        p = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(SIGNERS), "-I", IDENTITY, "-n", NAMESPACE,
                            "-s", str(sig)], stdin=f, capture_output=True)
    if p.returncode != 0:
        raise UpdateError("signature", p.stderr.decode(errors="replace"))


def unpack(archive: Path, dest: Path, version: str) -> Path:
    """Распаковывает только обычные файлы и каталоги внутри slimhub-<версия>/."""
    top = f"slimhub-{version}"
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(mode=0o700, parents=True)
    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = tar.getmembers()
            for m in members:
                parts = Path(m.name).parts
                if not (m.isfile() or m.isdir()) or not parts or parts[0] != top or ".." in parts or m.name.startswith("/"):
                    raise UpdateError("bad_archive", m.name)
                m.uid = m.gid = 0
                m.uname = m.gname = "root"
                m.mode = 0o755 if m.isdir() or m.mode & 0o111 else 0o644
            for m in members:
                tar.extract(m, dest, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
    except (tarfile.TarError, OSError) as e:
        raise UpdateError("bad_archive", str(e))
    root = dest / top
    if version_in(root) != version:
        raise UpdateError("version_mismatch")
    return root


def download(version: str, name: str) -> Path:
    """Скачивает и проверяет релиз; возвращает STATE/<name>.tar.gz (подпись рядом)."""
    archive, sig = STATE / f"{name}.tar.gz", STATE / f"{name}.tar.gz.sig"
    url = DOWNLOAD.format(v=version)
    fetch(url, archive, MAX_ARCHIVE)
    fetch(url + ".sig", sig, MAX_SIG)
    verify(archive, sig)
    unpack(archive, STATE / "work", version)
    return archive


def run_installer(root: Path, log: Path) -> bool:
    env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root",
           "LANG": "C.UTF-8", "DEBIAN_FRONTEND": "noninteractive"}
    with log.open("ab") as out:
        return subprocess.run(["/bin/bash", str(root / "install.sh")], cwd=str(root), env=env,
                              stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT).returncode == 0


def tv_user() -> str:
    try:
        lines = OPTIONS.read_text(encoding="utf-8").splitlines()
        name = lines[lines.index("--user") + 1]
        pwd.getpwnam(name)
        return name
    except (OSError, ValueError, IndexError, KeyError):
        raise UpdateError("no_options")


def user_systemctl(user: str, *args: str) -> str:
    p = subprocess.run(["systemctl", "--user", "-M", user + "@", *args], capture_output=True, text=True, timeout=120)
    return p.stdout.strip()


def restart_launcher(user: str, wait: float = 60) -> str:
    """«restarted», «later» (идёт воспроизведение или лаунчер не запущен) или «broken» (не держится после запуска)."""
    if subprocess.run(["pgrep", "-x", "mpv"], capture_output=True).returncode == 0:
        return "later"
    if user_systemctl(user, "is-active", "slimhub.service") != "active":
        return "later"
    user_systemctl(user, "restart", "slimhub.service")
    before = user_systemctl(user, "show", "-p", "NRestarts", "--value", "slimhub.service")
    time.sleep(wait)
    active = user_systemctl(user, "is-active", "slimhub.service") == "active"
    after = user_systemctl(user, "show", "-p", "NRestarts", "--value", "slimhub.service")
    return "restarted" if active and before == after else "broken"


def apply(version: str, back: bool) -> None:
    """Обновление (back=False) или возврат прежнего релиза (back=True). Вызывается из службы."""
    STATE.mkdir(mode=0o755, parents=True, exist_ok=True)
    log = STATE / "update.log"
    log.write_bytes(b"")
    current = installed_version()
    target = version
    write_status(state="running", step="download", target=target)
    user = tv_user()
    fallback = None
    if back:
        new = STATE / "previous.tar.gz"
        verify(new, STATE / "previous.tar.gz.sig")
    else:
        if parse(version) <= parse(current):
            raise UpdateError("not_newer")
        new = download(version, "next")
    try:                                       # запас на случай неудачи: релиз, который стоит сейчас
        fallback = download(current, "fallback")
    except UpdateError:
        fallback = None                        # установка из клона: такого релиза нет
    root = unpack(new, STATE / "work", target)
    write_status(state="running", step="install", target=target)
    ok = run_installer(root, log)
    if ok:
        write_status(state="running", step="restart", target=target)
        launcher = restart_launcher(user)
        ok = launcher != "broken"
    if not ok:
        restored = False
        if fallback:
            write_status(state="running", step="restore", target=target)
            restored = run_installer(unpack(fallback, STATE / "work", current), log)
            restored = restored and restart_launcher(user) != "broken"
        write_status(state="failed", code="restored" if restored else "install", target=target)
        return
    if back:
        for name in ("previous.tar.gz", "previous.tar.gz.sig"):
            (STATE / name).unlink(missing_ok=True)
    elif fallback:
        os.replace(fallback, STATE / "previous.tar.gz")
        os.replace(STATE / "fallback.tar.gz.sig", STATE / "previous.tar.gz.sig")
    else:
        for name in ("previous.tar.gz", "previous.tar.gz.sig"):
            (STATE / name).unlink(missing_ok=True)
    write_status(state="done", target=target, restart=launcher == "later")


def previous_version() -> str:
    try:
        with tarfile.open(STATE / "previous.tar.gz", "r:gz") as tar:
            for m in tar:
                found = re.match(r"slimhub-([0-9.]+)(/|$)", m.name)
                if found:
                    parse(found.group(1))
                    return found.group(1)
    except (OSError, tarfile.TarError):
        pass
    raise UpdateError("no_previous")


def start(version: str, back: bool) -> None:
    """Запускает службу: обновление переживает перезапуск лаунчера, второе одновременно не начнётся."""
    if not has_key():
        raise UpdateError("no_key")
    tv_user()                                   # без сохранённых параметров install.sh не знает, что ставить
    parse(version)
    if not back and parse(version) <= parse(installed_version()):
        raise UpdateError("not_newer")
    if subprocess.run(["systemctl", "is-active", "--quiet", UNIT + ".service"]).returncode == 0:
        raise UpdateError("busy")
    write_status(state="running", step="download", target=version)
    p = subprocess.run(["systemd-run", "--unit=" + UNIT, "--collect", "--quiet",
                        "systemd-inhibit", "--what=shutdown:sleep", "--who=Slimhub", "--why=Обновление Slimhub",
                        HELPER, "run", version, "back" if back else "up"], capture_output=True)
    if p.returncode != 0:
        write_status(state="failed", code="failed", target=version)
        raise UpdateError("failed")


def main(argv: list[str]) -> int:
    if os.geteuid() != 0:
        print(json.dumps({"ok": False, "code": "not_root"}))
        return 1
    os.umask(0o022)
    try:
        if argv == ["install"]:
            data = json.loads(sys.stdin.read(4096) or "{}")
            start(data.get("version") if isinstance(data, dict) else None, back=False)
        elif argv == ["rollback"]:
            start(previous_version(), back=True)
        elif len(argv) == 3 and argv[0] == "run" and argv[2] in ("up", "back"):
            STATE.mkdir(mode=0o755, parents=True, exist_ok=True)
            with open(STATE / "lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    parse(argv[1])
                    apply(argv[1], back=argv[2] == "back")
                except Exception as e:  # noqa: BLE001 — интерфейс должен увидеть исход
                    write_status(state="failed", code=getattr(e, "code", "failed"), target=argv[1])
                    raise
        else:
            raise UpdateError("bad_request")
    except UpdateError as e:
        print(json.dumps({"ok": False, "code": e.code}))
        return 1
    except ValueError:
        print(json.dumps({"ok": False, "code": "bad_request"}))
        return 1
    print(json.dumps({"ok": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
