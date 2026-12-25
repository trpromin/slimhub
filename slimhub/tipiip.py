"""Адрес сервера в настройках Runtipi: помощник slimhub-tipi-ip (root) и сводка для лаунчера.

Runtipi запоминает адрес сервера при установке (state/settings.json: listenIp и internalIp) и при каждом своём
старте пишет его в .env как INTERNAL_IP — берёт из listenIp. По этому адресу работают ссылки «Открыть» на панели
Runtipi и runtipi-cli. Сервер переехал на другой адрес (кабель → Wi-Fi, роутер выдал новый) — адрес устарел, а
пользователь ТВ-приставки не полезет ни в настройки Runtipi, ни в SSH.

Помощник замечает это (таймер раз в минуту и NetworkManager при смене сети) и, если старого адреса нет ни на одном
интерфейсе дольше GRACE (короткий обрыв кабеля не в счёт), ставит адрес интерфейса с маршрутом по умолчанию:
меняет только эти два поля и строку INTERNAL_IP, пересоздаёт только контейнер runtipi (приложения работают дальше)
и проверяет итог — новый адрес в .env и внутри контейнера. Не вышло — состояние failed, лаунчер показывает
«Требует внимания» с кнопкой «Исправить»; сам помощник эту же пару адресов больше не пробует.

    slimhub-tipi-ip check    проверить и при необходимости исправить (таймер, NetworkManager)
    slimhub-tipi-ip fix      исправить сейчас, без ожидания (кнопка «Исправить», через sudo); ответ — JSON
    slimhub-tipi-ip status   последнее состояние
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

TIPI = Path(os.environ.get("SLIMHUB_TIPI", "/opt/runtipi"))
STATE_DIR = Path(os.environ.get("SLIMHUB_TIPI_IP_STATE", "/var/lib/slimhub-tipi-ip"))
STATUS_FILE = STATE_DIR / "status.json"
CONTAINER = "runtipi"
FIELDS = ("listenIp", "internalIp")
GRACE = 180.0                 # столько старого адреса нет ни на одном интерфейсе — тогда меняем
VERIFY = 90.0                 # ждём, пока Runtipi поднимется и пересоберёт .env
ATTN_AFTER = GRACE + 300.0    # устарел, но так и не исправился (например, Runtipi ещё не запущен) — показать
# Интерфейсы, адрес которых Runtipi не нужен: свои сети Docker, VPN, мосты виртуальных машин
VIRTUAL = ("lo", "docker", "br-", "veth", "tun", "tap", "wg", "virbr", "vnet", "tailscale", "zt", "lxc", "cni", "flannel")


class Runner:
    """Внешние команды. В тестах заменяется подделкой."""

    def run(self, cmd: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                                  env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.TimeoutExpired) as e:
            return subprocess.CompletedProcess(cmd, 127, "", str(e))

    def sleep(self, sec: float) -> None:
        time.sleep(sec)

    def now(self) -> float:
        return time.time()


# ---------------------------------------------------------------- сеть

def _virtual(dev: str) -> bool:
    return not dev or dev.startswith(VIRTUAL)


def _json(r: subprocess.CompletedProcess) -> list:
    try:
        v = json.loads(r.stdout or "[]")
    except ValueError:
        return []
    return v if isinstance(v, list) else []


def addresses(runner: Runner) -> dict[str, list[str]]:
    """IPv4 сервера по интерфейсам (без Docker, VPN и мостов): {"wlan0": ["192.168.1.111"]}."""
    out: dict[str, list[str]] = {}
    for link in _json(runner.run(["ip", "-j", "-4", "addr", "show"], timeout=10)):
        dev = str(link.get("ifname") or "")
        if _virtual(dev):
            continue
        for a in link.get("addr_info") or []:
            ip = str(a.get("local") or "")
            if a.get("family", "inet") == "inet" and a.get("scope", "global") == "global" and ip:
                out.setdefault(dev, []).append(ip)
    return out


def default_address(runner: Runner, addrs: dict[str, list[str]]) -> str | None:
    """Адрес интерфейса с маршрутом по умолчанию (меньшая метрика — кабель раньше Wi-Fi); нет сети — None."""
    routes = [r for r in _json(runner.run(["ip", "-j", "-4", "route", "show", "default"], timeout=10))
              if not _virtual(str(r.get("dev") or "")) and addrs.get(str(r.get("dev")))]
    if not routes:
        return None
    best = min(routes, key=lambda r: int(r.get("metric") or 0))
    src = str(best.get("prefsrc") or "")
    ips = addrs[str(best["dev"])]
    return src if src in ips else ips[0]


# ---------------------------------------------------------------- Runtipi

def settings_path() -> Path:
    return TIPI / "state" / "settings.json"


def env_path() -> Path:
    return TIPI / ".env"


def read_settings() -> dict | None:
    try:
        v = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def tipi_address(settings: dict) -> str | None:
    """Адрес, который Runtipi пишет в INTERNAL_IP: listenIp, иначе internalIp."""
    for k in FIELDS:
        v = settings.get(k)
        if isinstance(v, str) and _is_ip(v):
            return v
    return None


def _is_ip(v: str) -> bool:
    try:
        return ipaddress.ip_address(v).version == 4
    except ValueError:
        return False


def env_address() -> str | None:
    try:
        m = re.search(r"(?m)^INTERNAL_IP=(.*)$", env_path().read_text(encoding="utf-8"))
    except OSError:
        return None
    return m.group(1).strip() if m else None


def _write_keep_mode(p: Path, text: str) -> None:
    """Запись через временный файл с прежними правами и владельцем (Runtipi читает эти файлы из контейнера)."""
    st = p.stat()
    tmp = p.with_name(p.name + ".slimhub-tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, st.st_mode & 0o7777)
    if hasattr(os, "chown"):
        os.chown(tmp, st.st_uid, st.st_gid)
    os.replace(tmp, p)


def write_address(new: str) -> None:
    """Только listenIp, internalIp и строка INTERNAL_IP; прежние файлы — рядом с суффиксом .slimhub-prev."""
    sp = settings_path()
    raw = sp.read_text(encoding="utf-8")
    data = json.loads(raw)
    for k in FIELDS:
        if k in data:
            data[k] = new
    (sp.with_name(sp.name + ".slimhub-prev")).write_text(raw, encoding="utf-8")
    _write_keep_mode(sp, json.dumps(data, ensure_ascii=False, indent=2) + ("\n" if raw.endswith("\n") else ""))
    ep = env_path()
    if ep.is_file():
        env = ep.read_text(encoding="utf-8")
        if re.search(r"(?m)^INTERNAL_IP=", env):
            (ep.with_name(ep.name + ".slimhub-prev")).write_text(env, encoding="utf-8")
            _write_keep_mode(ep, re.sub(r"(?m)^INTERNAL_IP=.*$", f"INTERNAL_IP={new}", env))


def container(runner: Runner) -> dict | None:
    """Контейнер runtipi: {running, env: {...}, labels: {...}}; нет — None."""
    r = runner.run(["docker", "inspect", CONTAINER], timeout=20)
    items = _json(r) if r.returncode == 0 else []
    if not items:
        return None
    c = items[0]
    env = dict(x.split("=", 1) for x in (c.get("Config") or {}).get("Env") or [] if "=" in x)
    return {"running": bool((c.get("State") or {}).get("Running")), "env": env,
            "labels": (c.get("Config") or {}).get("Labels") or {}}


def recreate(runner: Runner, c: dict) -> str | None:
    """Пересоздать только контейнер runtipi тем же docker compose, которым его поднял Runtipi. Ошибка — код."""
    lb = c["labels"]
    project, service = lb.get("com.docker.compose.project"), lb.get("com.docker.compose.service") or CONTAINER
    files = [f for f in str(lb.get("com.docker.compose.project.config_files") or "").split(",") if f]
    if not project or not files:
        return "no_compose"
    cmd = ["docker", "compose", "-p", project]
    wd = lb.get("com.docker.compose.project.working_dir")
    if wd:
        cmd += ["--project-directory", wd]
    for f in files:
        cmd += ["-f", f]
    env_file = lb.get("com.docker.compose.project.environment_file") or (str(env_path()) if env_path().is_file() else "")
    for f in [x for x in env_file.split(",") if x]:
        cmd += ["--env-file", f]
    r = runner.run(cmd + ["up", "-d", "--no-deps", "--force-recreate", service], timeout=300)
    return None if r.returncode == 0 else "compose_failed"


def apply(runner: Runner, new: str) -> str | None:
    """Поставить адрес и убедиться, что Runtipi его взял. None — получилось, иначе код ошибки."""
    c = container(runner)
    if c is None:
        return "no_container"
    write_address(new)
    err = recreate(runner, c)
    if err:
        return err
    deadline = runner.now() + VERIFY
    while True:
        c = container(runner)
        if c and c["running"] and c["env"].get("INTERNAL_IP") == new and env_address() in (new, None):
            return None
        if runner.now() >= deadline:
            return "not_applied"
        runner.sleep(3)


# ---------------------------------------------------------------- проверка

def _read_json(p: Path) -> dict:
    try:
        v = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _save(status: dict) -> dict:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATUS_FILE.with_name(STATUS_FILE.name + ".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o644)                                     # лаунчер читает без root
    os.replace(tmp, STATUS_FILE)
    return status


def check(runner: Runner, force: bool = False) -> dict:
    """Состояние: none (Runtipi нет) | ok | nonet (нет маршрута) | stale (ждём GRACE) | failed (не вышло)."""
    now = runner.now()
    prev = _read_json(STATUS_FILE)
    settings = read_settings()
    saved = tipi_address(settings) if settings else None
    if saved is None:
        return _save({"state": "none", "checked": now})
    addrs = addresses(runner)
    mine = {ip for ips in addrs.values() for ip in ips}
    # Оба адреса должны быть на сервере: в настройках (из них Runtipi пересоберёт .env при старте) и в .env (с ним
    # Runtipi работает сейчас) — иначе после неудачной попытки настройки уже новые, а Runtipi всё ещё на старом.
    used = env_address()
    used = used if used and _is_ip(used) else saved
    if saved in mine and used in mine:
        return _save({"state": "ok", "addr": saved, "checked": now, **({"fixed": prev["fixed"]} if prev.get("fixed") else {})})
    old = used if used not in mine else saved
    new = default_address(runner, addrs)
    if new is None:
        return _save({"state": "nonet", "old": old, "checked": now})
    same = prev.get("old") == old and prev.get("new") == new
    since = prev.get("since") if same and prev.get("state") in ("stale", "failed") else now
    st = {"old": old, "new": new, "since": since, "checked": now}
    if not force:
        if prev.get("state") == "failed" and same:         # эту пару уже пробовали: ждём кнопку «Исправить»
            return _save({**prev, "checked": now})
        if now - since < GRACE:
            return _save({"state": "stale", **st})
    err = apply(runner, new)
    if err:
        return _save({"state": "failed", "error": err, **st})
    return _save({"state": "ok", "addr": new, "checked": runner.now(), "fixed": {"old": old, "new": new, "ts": runner.now()}})


def summary(status_file: Path | None = None, now: float | None = None) -> dict | None:
    """Для «Требует внимания»: {state, old, new, error}; всё в порядке или помощник не установлен — None."""
    st = _read_json(status_file or STATUS_FILE)
    now = time.time() if now is None else now
    if st.get("state") == "failed" or (st.get("state") == "stale" and now - float(st.get("since") or now) >= ATTN_AFTER):
        return {"state": st["state"], "old": st.get("old"), "new": st.get("new"), "error": st.get("error")}
    return None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    cmd = args[0] if args else "check"
    if cmd == "status":
        print(json.dumps(_read_json(STATUS_FILE), ensure_ascii=False, indent=1))
        return 0
    if cmd not in ("check", "fix"):
        print("Использование: slimhub-tipi-ip check | fix | status", file=sys.stderr)
        return 2
    import fcntl                                           # только Linux: таймер и кнопка не мешают друг другу
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(STATE_DIR / "lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        st = check(Runner(), force=cmd == "fix")
    print(json.dumps({"ok": st["state"] in ("ok", "none"), **st}, ensure_ascii=False))
    return 0
