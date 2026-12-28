#!/usr/bin/env python3
"""slimhub-vpn — служба состояния и управления AdGuard VPN для Slimhub.

Слушает только loopback (127.0.0.1) и даёт два метода:

    GET  /api/vpn            → {"state", "installed", "logged_in", "connected", "location", "error"}
    POST /api/vpn            ← {"action": "connect" | "disconnect", "location": "Frankfurt"}   (location необязателен)
    GET  /api/vpn/locations  → {"ok", "locations": [{"iso", "country", "city", "ping", "connect"}], "premium_hidden", "error"}
    GET  /api/vpn/login      → {"ok", "state": idle|starting|waiting|success|failed|expired|cancelled, "url", "code", "expires_at", "error"}
    POST /api/vpn/login      ← {"action": "start" | "cancel"}   (ответ — то же, что у GET)
    GET  /api/vpn/exclusions → {"ok", "mode": "general" | "selective", "items": ["example.com", "*.example.org"], "error"}
    POST /api/vpn/exclusions ← {"action": "add" | "remove", "items": [...]} или {"action": "mode", "mode": "general" | "selective"}
                               (ответ — как у GET, уже с изменениями)

Исключения сайтов AdGuard VPN: в режиме general через VPN идёт всё, кроме сайтов списка; в режиме selective — только
сайты списка. У каждого режима свой список; меняется сразу, без переподключения.

Состояние всегда берётся из `adguardvpn-cli status` в момент запроса, без кэша.
adguardvpn-cli для туннеля требует root (сообщение программы: «Insufficient rights, please try running
the command with `sudo -E`»), поэтому служба работает от непривилегированного пользователя slimhub-vpn
и вызывает только обёртку /usr/local/sbin/slimhub-vpn-cli через sudo. Обёртка пропускает ровно пять
действий: status, connect [-l место], disconnect, list-locations, login.

Команды запускаются списком аргументов, без shell, с таймаутом. Пароли через службу не проходят:
вход идёт по коду устройства (ссылка и код для телефона), пароль вводится только на странице AdGuard.
`login` служба держит в фоне под псевдотерминалом, достаёт из вывода ссылку и код и отдаёт их лаунчеру
(QR и цифры на экране); то же самое можно сделать вручную: `sudo slimhub-vpn-cli login`.
Вывод adguardvpn-cli в журнал не пишется — только итоговое состояние.

Только стандартная библиотека Python: файл можно запускать отдельно от лаунчера.
"""
from __future__ import annotations

import argparse
import fcntl
import ipaddress
import json
import logging
import os
import re
import select
import socket
import struct
import subprocess
import sys
import termios
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:  # в репозитории и в составе пакета
    from slimhub import i18n
except ImportError:  # отдельная установка /usr/local/lib/slimhub-vpn (см. install-vpn.sh)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import i18n

log = logging.getLogger("slimhub-vpn")

STATES = ("not_installed", "not_logged_in", "connected", "disconnected", "error")
ACTIONS = ("connect", "disconnect")
# Город, страна или ISO-код (так описан параметр `connect -l` в справке adguardvpn-cli).
LOCATION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .,()'\-]{0,63}$")
ANSI_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Za-z0-9]|\x1b[=>]")
MAX_BODY = 8192
# Исключение: домен (можно «*.» в начале) или IP-адрес. Как SITE_RE / IP_RE в обёртке slimhub-vpn-cli.
EXCL_RE = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$|^([0-9]{1,3}\.){3}[0-9]{1,3}$|^[0-9a-f:]{2,39}$")
EXCL_PER_CALL = 20
EXCL_TIMEOUT = 30.0      # add/remove/mode применяют настройки и переподключают туннель

# Строки вывода adguardvpn-cli 1.8.3. «You are not logged in» и коды возврата 11/14 проверены на программе;
# строки подключённого состояния взяты из самой программы (strings), так как без аккаунта их не увидеть.
RE_CONNECTED = re.compile(r"Connected to (?P<loc>.+?) in (?P<mode>[A-Za-z]+) mode")
NOT_LOGGED_IN = ("You are not logged in", "Your session has expired", "Please log in",
                 "you must log in", "The authorization link has expired")
DISCONNECTED = ("VPN is disconnected", "You are now disconnected", "Process is not running")
# «VPN active, but status unavailable» — туннель работает, место программа не сообщила.
ACTIVE_NO_STATUS = "VPN active, but status unavailable"

# list-locations: таблица по шаблону "{:<5} {:<20} {:<30} {:<10}" с заголовками ISO, COUNTRY, CITY,
# PING ESTIMATE (строки из adguardvpn-cli 1.8.3). Вместо пинга может стоять PREMIUM — место недоступно
# на бесплатном тарифе.
RE_LOC_ROW = re.compile(r"^(?P<iso>[A-Z]{2})\s+(?P<rest>.+?)\s+(?P<ping>\d+|PREMIUM|N/A|-)\s*$")

# login: программа печатает ссылку вида https://auth.adguard.io/device_code?user_code=XXXX-XXXX и меню
# «b - Open link in browser / s - Speed up check / x - Cancel», затем ждёт подтверждения на странице AdGuard.
LOGIN_STATES = ("idle", "starting", "waiting", "success", "failed", "expired", "cancelled")
LOGIN_TTL = 25 * 60        # ссылка действует около 25 минут; дольше процесс не держим
LOGIN_LINK_WAIT = 30.0     # столько ждём, пока программа напечатает ссылку
RE_URL = re.compile(r"https://[^\s<>\"'\x00-\x1f\x7f]+")
RE_USER_CODE = re.compile(r"[?&]user_code=([A-Za-z0-9-]{4,32})")
RE_CODE_PLAIN = re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b")


# Проверка, что туннель реально передаёт данные: «connected» от adguardvpn-cli этого не гарантирует
# (бывает: tun0 поднят, но RX 0 байт, весь внешний трафик по правилу маршрутизации уходит в никуда).
PROBE_HOSTS = (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443))
PROBE_TIMEOUT = 2.5
TUNNEL_DEAD_AFTER = 2      # столько проверок подряд без связи — туннель считаем мёртвым и переподключаем
RECONNECT_SETTLE = 4.0     # пауза после переподключения перед повторной проверкой
ERROR_RECOVER_AFTER = 3    # столько статусов `error` подряд (таймаут status или сбой программы) — туннель завис, чиним


def tunnel_alive(hosts=PROBE_HOSTS, timeout: float = PROBE_TIMEOUT) -> bool:
    """TCP-соединение хотя бы с одним из адресов по основному маршруту (при включённом VPN — через туннель)."""
    for host, port in hosts:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def state(name: str, *, logged_in=None, location=None, error=None, mode=None) -> dict:
    assert name in STATES
    return {
        "state": name,
        "installed": name != "not_installed",
        "logged_in": {"not_installed": False, "not_logged_in": False, "connected": True,
                      "disconnected": True}.get(name, logged_in),
        "connected": name == "connected",
        "location": location,
        "mode": mode,
        "error": error,
    }


def clean(text: str) -> str:
    return ANSI_RE.sub("", text or "").replace("\r", "").strip()


def first_line(text: str, limit: int = 200) -> str:
    for line in clean(text).splitlines():
        line = line.strip()
        if line:
            return line[:limit]
    return ""


def parse_status(rc: int, out: str) -> dict:
    """Разбор вывода `adguardvpn-cli status` (stdout и stderr вместе)."""
    text = clean(out)
    if any(s in text for s in NOT_LOGGED_IN):
        return state("not_logged_in")
    m = RE_CONNECTED.search(text)
    if m:
        return state("connected", location=m.group("loc").strip(), mode=m.group("mode").upper())
    if ACTIVE_NO_STATUS in text:
        return state("connected")
    if any(s in text for s in DISCONNECTED):
        return state("disconnected")
    if rc == 127 or "не установлен" in text:
        return state("not_installed")
    return state("error", error=first_line(text) or i18n.t("vpn.cli_status_code", code=rc))


def parse_locations(out: str) -> tuple[list[dict], int]:
    """Разбор `adguardvpn-cli list-locations`. Возвращает доступные места (порядок программы — по пингу)
    и число скрытых мест PREMIUM.

    Строки печатаются по шаблону "{:<5} {:<20} {:<30} {:<10}": ISO в 0–4, страна с 6, город с 27.
    Если название страны длиннее 20 символов, город сдвигается; тогда граница — первый пробел после позиции 26,
    а подключаться безопаснее по ISO-коду (поле connect).
    """
    rows, premium = [], 0
    for line in clean(out).splitlines():
        line = line.rstrip()
        m = RE_LOC_ROW.match(line)
        if not m or line.startswith("ISO"):
            continue
        ping = m.group("ping")
        if ping == "PREMIUM":
            premium += 1
            continue
        body = line[: m.start("ping")].rstrip()
        exact = len(body) > 27 and line[5] == " " and line[26] == " "
        if exact:
            country, city = line[6:26].strip(), body[27:].strip()
        else:
            cut = body.find(" ", 26)
            country, city = (body[6:cut].strip(), body[cut:].strip()) if cut > 0 else (body[6:].strip(), "")
        iso = m.group("iso")
        rows.append({"iso": iso, "country": country, "city": city,
                     "ping": int(ping) if ping.isdigit() else None,
                     "connect": city if exact and city and LOCATION_RE.match(city) else iso})
    return rows, premium


def parse_exclusions(out: str) -> tuple[str | None, list[str]]:
    """Вывод `site-exclusions show`: заголовок «Exclusions for GENERAL mode:», дальше по сайту в строке.
    Объявление о новой версии и прочие строки после списка не берём."""
    mode, items, inside = None, [], False
    for line in clean(out).splitlines():
        m = re.match(r"^\s*Exclusions for (GENERAL|SELECTIVE) mode:\s*$", line)
        if m:
            mode, inside = m.group(1).lower(), True
            continue
        if inside:
            t = line.strip().lower()
            if not t:
                continue
            if EXCL_RE.match(t):
                items.append(t)
            else:
                inside = False
    return mode, items


def parse_login(out: str) -> tuple[str | None, str | None]:
    """Ссылка и код устройства из вывода `adguardvpn-cli login`. Нет ссылки — (None, None); нет кода — (ссылка, None)."""
    text = clean(out)
    urls = [m.group(0).rstrip(".,;)") for m in RE_URL.finditer(text)]
    for url in urls:
        c = RE_USER_CODE.search(url)
        if c:
            return url, c.group(1).upper()
    if urls:
        c = RE_CODE_PLAIN.search(text)
        return urls[0], c.group(1) if c else None
    return None, None


class Runner:
    """Запуск обёртки: sudo -n <wrapper> <аргументы>. Один вызов за раз."""

    def __init__(self, wrapper: str, cli: str, use_sudo: bool, sudo: str = "/usr/bin/sudo",
                 status_timeout: float = 8.0, action_timeout: float = 10.0):
        self.wrapper, self.cli, self.use_sudo, self.sudo = wrapper, cli, use_sudo, sudo
        self.status_timeout, self.action_timeout = status_timeout, action_timeout
        self.lock = threading.Lock()

    def installed(self) -> bool:
        return os.path.isfile(self.cli) and os.access(self.cli, os.X_OK)

    def run(self, args: list[str], timeout: float) -> tuple[int, str]:
        argv = ([self.sudo, "-n"] if self.use_sudo else []) + [self.wrapper, *args]
        env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "NO_COLOR": "1"}
        with self.lock:
            try:
                r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=timeout, env=env, close_fds=True)
            except subprocess.TimeoutExpired:
                return -1, i18n.t("vpn.cli_timeout", timeout=f"{timeout:g}")
            except OSError as e:
                return -2, i18n.t("vpn.cli_spawn_failed", program=argv[0], error=e.strerror)
        out = (r.stdout or "") + "\n" + (r.stderr or "")
        if self.use_sudo and r.returncode == 1 and "sudo:" in out and "password" in out:
            return -3, i18n.t("vpn.sudo_denied")
        return r.returncode, out

    def spawn_login(self) -> tuple[subprocess.Popen, int]:
        """Запустить `login` под псевдотерминалом (программа рисует меню и ждёт клавиш). Возвращает (процесс, master fd).
        Терминал делаем широким, чтобы длинная ссылка не переносилась по строкам."""
        master, slave = os.openpty()
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 500, 0, 0))
            argv = ([self.sudo, "-n"] if self.use_sudo else []) + [self.wrapper, "login"]
            env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "NO_COLOR": "1", "TERM": "dumb"}
            proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env,
                                    close_fds=True, start_new_session=True)
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        return proc, master

    def status(self) -> dict:
        if not self.installed():
            return state("not_installed")
        rc, out = self.run(["status"], self.status_timeout)
        if rc < 0:
            return state("error", error=out)
        return parse_status(rc, out)

    def kill_stale(self) -> None:
        """Завершить зависший процесс туннеля (`adguardvpn-cli connect --no-fork`): обёртка делает это от root."""
        self.run(["kill-stale"], self.action_timeout)

    def locations(self) -> tuple[HTTPStatus, dict]:
        if not self.installed():
            return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": i18n.t("vpn.cli_not_installed"), "locations": []}
        rc, out = self.run(["list-locations"], self.action_timeout)
        if rc == -1:
            return HTTPStatus.GATEWAY_TIMEOUT, {"ok": False, "error": out, "locations": []}
        if rc < 0:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": out, "locations": []}
        text = clean(out)
        if any(s in text for s in NOT_LOGGED_IN):
            return HTTPStatus.CONFLICT, {"ok": False, "error": i18n.t("vpn.not_logged_in"), "locations": []}
        rows, premium = parse_locations(text)
        if rc != 0 or not rows:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": first_line(text) or i18n.t("vpn.cli_status_code", code=rc), "locations": []}
        return HTTPStatus.OK, {"ok": True, "locations": rows, "premium_hidden": premium, "error": None}

    def action(self, action: str, location: str | None) -> tuple[HTTPStatus, dict]:
        if not self.installed():
            return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": i18n.t("vpn.cli_not_installed")}
        args = [action]
        if action == "connect" and location:
            args += ["-l", location]
        rc, out = self.run(args, self.action_timeout)
        if rc == -1:
            # connect может продолжаться в фоне: итог покажет следующее состояние.
            return HTTPStatus.GATEWAY_TIMEOUT, {"ok": False, "error": out}
        if rc < 0:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": out}
        text = clean(out)
        if any(s in text for s in NOT_LOGGED_IN):
            return HTTPStatus.CONFLICT, {"ok": False, "error": i18n.t("vpn.not_logged_in")}
        if action == "disconnect" and "Process is not running" in text:
            return HTTPStatus.OK, {"ok": True, "note": i18n.t("vpn.already_disconnected")}
        if rc != 0:
            return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": first_line(text) or i18n.t("vpn.cli_status_code", code=rc)}
        return HTTPStatus.OK, {"ok": True}


def exclusions(runner: "Runner") -> tuple[HTTPStatus, dict]:
    if not runner.installed():
        return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": i18n.t("vpn.cli_not_installed"), "mode": None, "items": []}
    rc, out = runner.run(["site-exclusions", "show"], runner.action_timeout)
    if rc < 0:
        return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": out, "mode": None, "items": []}
    mode, items = parse_exclusions(out)
    if rc != 0 or mode is None:
        return HTTPStatus.BAD_GATEWAY, {"ok": False, "error": first_line(clean(out)) or i18n.t("vpn.cli_status_code", code=rc),
                                        "mode": None, "items": []}
    return HTTPStatus.OK, {"ok": True, "mode": mode, "items": items, "error": None}


def change_exclusions(runner: "Runner", action: str, items: list[str] | None = None, mode: str | None = None) -> tuple[HTTPStatus, dict]:
    """add / remove сайтов или смена режима; ответ — список после изменения."""
    if not runner.installed():
        return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "error": i18n.t("vpn.cli_not_installed"), "mode": None, "items": []}
    args = ["site-exclusions", "mode", mode] if action == "mode" else ["site-exclusions", action, *(items or [])]
    rc, out = runner.run(args, EXCL_TIMEOUT)
    if rc < 0 or rc != 0:
        err = out if rc < 0 else first_line(clean(out)) or i18n.t("vpn.cli_status_code", code=rc)
        code, res = exclusions(runner)
        return HTTPStatus.BAD_GATEWAY, dict(res, ok=False, error=err)
    return exclusions(runner)


class LoginSession:
    """Вход в AdGuard VPN по коду устройства, в фоне.

    `adguardvpn-cli login` печатает ссылку с кодом и ждёт, пока пользователь подтвердит вход на странице AdGuard
    (телефон, компьютер). Служба держит эту программу под псевдотерминалом, достаёт из вывода ссылку и код
    и отдаёт их лаунчеру: он рисует QR-код и показывает цифры. Клавишу `b` (открыть браузер) служба не нажимает.
    Пароль через службу не проходит: его вводят только на странице AdGuard.

    Состояния: idle → starting (процесс запущен, ссылки ещё нет) → waiting (ссылка и код есть, ждём подтверждения)
    → success | failed | expired | cancelled. Одновременно идёт не больше одного входа; новый `start` после
    завершённого начинает заново. Выведенный программой текст наружу не отдаётся и в журнал не пишется,
    наружу уходят только ссылка, код и короткое сообщение об ошибке.
    """

    ACTIVE = ("starting", "waiting")

    def __init__(self, runner: "Runner", ttl: float = LOGIN_TTL, link_wait: float = LOGIN_LINK_WAIT, on_success=None):
        self.runner, self.ttl, self.link_wait = runner, ttl, link_wait
        self.on_success = on_success       # вызывается один раз после успешного входа (в потоке чтения программы)
        self.lock = threading.Lock()
        self.gen = 0
        self.state, self.url, self.code, self.error, self.expires_at = "idle", None, None, None, None
        self.proc: subprocess.Popen | None = None
        self.master: int | None = None

    # --- состояние ---
    def snapshot(self) -> dict:
        with self.lock:
            return self._snap()

    def _snap(self) -> dict:
        return {"ok": self.state != "failed", "state": self.state, "url": self.url, "code": self.code,
                "expires_at": self.expires_at, "error": self.error}

    def _finish(self, gen: int, st: str, error: str | None = None):
        """Перевести активный вход в конечное состояние (если его не заменил новый запуск)."""
        done = None
        with self.lock:
            if self.gen == gen and self.state in self.ACTIVE:
                self.state, self.error = st, error
                if st != "success":
                    log.info("вход в AdGuard VPN: %s", st)
                else:
                    log.info("вход в AdGuard VPN: выполнен")
                    done = self.on_success
        if done is not None:      # вне замка: подключение может идти несколько секунд
            try:
                done()
            except Exception:  # noqa: BLE001 — сбой подключения не должен ломать ответ о входе
                log.exception("после входа: подключить не удалось")

    # --- запуск и отмена ---
    def start(self) -> tuple[HTTPStatus, dict]:
        with self.lock:
            if self.state in self.ACTIVE:
                return HTTPStatus.OK, self._snap()
        st = self.runner.status()        # не держим замок: status может идти до нескольких секунд
        if st["state"] == "not_installed":
            return HTTPStatus.SERVICE_UNAVAILABLE, {"ok": False, "state": "failed", "url": None, "code": None,
                                                   "expires_at": None, "error": i18n.t("vpn.cli_not_installed")}
        with self.lock:
            if self.state in self.ACTIVE:
                return HTTPStatus.OK, self._snap()
            if st["logged_in"]:
                self.gen += 1
                self.state, self.url, self.code, self.error, self.expires_at = "success", None, None, None, None
                return HTTPStatus.OK, self._snap()
            try:
                proc, master = self.runner.spawn_login()
            except OSError as e:
                self.state, self.error = "failed", i18n.t("vpn.cli_spawn_failed", program="slimhub-vpn-cli login", error=e.strerror)
                self.url = self.code = self.expires_at = None
                return HTTPStatus.BAD_GATEWAY, self._snap()
            self.gen += 1
            self.state, self.url, self.code, self.error = "starting", None, None, None
            self.expires_at = time.time() + self.ttl
            self.proc, self.master = proc, master
            gen = self.gen
        log.info("вход в AdGuard VPN: запущен")
        threading.Thread(target=self._pump, args=(gen, proc, master), daemon=True).start()
        return HTTPStatus.OK, self.snapshot()

    def cancel(self) -> tuple[HTTPStatus, dict]:
        with self.lock:
            if self.state not in self.ACTIVE:
                return HTTPStatus.OK, self._snap()
            self.state, self.error, self.url, self.code = "cancelled", None, None, None
            proc = self.proc
            snap = self._snap()
            # «x - Cancel» в меню программы. Под замком: _pump закрывает терминал тоже под ним.
            try:
                if self.master is not None:
                    os.write(self.master, b"x")
            except OSError:
                pass
        # Не отреагировала — останавливаем процесс (sudo передаёт сигнал дальше).
        if proc is not None:
            t = threading.Timer(3.0, lambda: proc.poll() is None and proc.terminate())
            t.daemon = True
            t.start()
        log.info("вход в AdGuard VPN: отменён")
        return HTTPStatus.OK, snap

    # --- чтение вывода ---
    def _pump(self, gen: int, proc: subprocess.Popen, master: int):
        started = time.monotonic()
        buf = ""
        try:
            while True:
                with self.lock:
                    if self.gen != gen:
                        break                      # вход заменён новым запуском
                    active = self.state in self.ACTIVE
                if not active and proc.poll() is not None:
                    break
                now = time.monotonic()
                if active and now - started > self.ttl:
                    self._finish(gen, "expired", i18n.t("vpn.login_expired"))
                    break
                if active and not self.url and now - started > self.link_wait:
                    self._finish(gen, "failed", i18n.t("vpn.login_no_link", timeout=f"{self.link_wait:g}"))
                    break
                ready, _, _ = select.select([master], [], [], 0.5)
                if ready:
                    try:
                        data = os.read(master, 4096)
                    except OSError:                # EIO: процесс закончился и закрыл терминал
                        data = b""
                    if not data:
                        break
                    buf = (buf + data.decode("utf-8", "replace"))[-16384:]
                    if active:
                        url, code = parse_login(buf)
                        if url:
                            with self.lock:
                                if self.gen == gen and self.state in self.ACTIVE:
                                    self.url, self.code = url, code
                                    self.state = "waiting"
                elif proc.poll() is not None:
                    break
            self._conclude(gen, proc, buf)
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            with self.lock:
                if self.gen == gen:
                    self.proc = self.master = None
                try:
                    os.close(master)
                except OSError:
                    pass

    def _conclude(self, gen: int, proc: subprocess.Popen, text: str):
        """Программа закончила: вход удался, если теперь `status` его видит."""
        with self.lock:
            if self.gen != gen or self.state not in self.ACTIVE:
                return
        try:
            rc = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            rc = -1
        if rc == 0 and self.runner.status()["logged_in"]:
            return self._finish(gen, "success")
        out = clean(text)
        if "sudo:" in out and "password" in out:
            return self._finish(gen, "failed", i18n.t("vpn.sudo_denied"))
        if "expired" in out.lower():
            return self._finish(gen, "expired", i18n.t("vpn.login_expired"))
        reason = ""
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line and not RE_URL.search(line) and not line.startswith(("b -", "s -", "x -")):
                reason = line[:200]
                break
        self._finish(gen, "failed", i18n.t("vpn.login_failed", reason=reason or i18n.t("vpn.cli_status_code", code=rc)))


class Keeper:
    """Держит VPN подключённым: запускает `connect`, когда он выключился сам (обрыв сети, перезагрузка,
    туннель остановился), а не по просьбе пользователя.

    Раз в `interval` секунд смотрит статус. Только `disconnected` — повод подключаться: при `error`
    (например, нет сети и программа не отвечает) ждём, чтобы не перебить работающий туннель.
    Не настроен (нет программы или входа) — ничего не делаем, но проверяем дальше: вход могут выполнить позже.
    После неудачного подключения пауза растёт вдвое (до `max_backoff`) и сбрасывается при успехе.
    Выключение через POST /api/vpn (`disconnect`) снимает `wanted`: пока пользователь снова не нажмёт
    «подключить», служба VPN не включает. После перезапуска службы или загрузки системы `wanted` снова True.

    Место переподключения — то, к которому пользователь подключился последним (POST connect с location): оно
    запоминается в `state_file` и переживает перезапуск службы. Без этого после обрыва VPN уходил к месту по
    умолчанию (`--location` или выбор программы), а лаунчер продолжал показывать выбранную страну.
    """

    def __init__(self, runner: "Runner", location: str | None, interval: float = 15.0,
                 max_backoff: float = 120.0, sleep=time.sleep, probe=tunnel_alive, state_file: Path | None = None):
        self.runner, self.state_file = runner, state_file
        self.location = self._saved() or location
        self.interval, self.max_backoff, self.sleep, self.probe = interval, max_backoff, sleep, probe
        self.wanted = True
        self.fails = 0
        self.dead = 0               # проверок подряд, когда «connected», но данные не идут
        self.errors = 0             # проверок подряд, когда статус не удалось получить (`error`)
        self.tunnel_dead = False    # туннель мёртв и переподключение не помогло: GET /api/vpn отдаёт ошибку
        self._last = None

    def _saved(self) -> str | None:
        if self.state_file is None:
            return None
        try:
            loc = json.loads(self.state_file.read_text(encoding="utf-8")).get("location")
        except (OSError, ValueError, AttributeError):
            return None
        return loc if isinstance(loc, str) and LOCATION_RE.match(loc) else None

    def remember(self, location: str) -> None:
        """Пользователь подключился к месту: туда же и переподключаться (и после перезапуска службы)."""
        self.location = location
        if self.state_file is None:
            return
        try:
            tmp = self.state_file.with_name(self.state_file.name + ".tmp")
            tmp.write_text(json.dumps({"location": location}), encoding="utf-8")
            os.replace(tmp, self.state_file)
        except OSError as e:
            log.warning("место VPN не сохранено: %s", e)

    def _note(self, msg: str, *args, level=logging.INFO):
        """В журнал — только когда что-то изменилось, иначе строка каждые 15 с."""
        key = msg % args
        if key != self._last:
            self._last = key
            log.log(level, "%s", key)

    def step(self) -> str:
        """Одна проверка; возвращает состояние после неё."""
        st = self.runner.status()
        state = st["state"]
        if state != "error":
            self.errors = 0
        if state in ("not_installed", "not_logged_in"):
            self._note("поддержание VPN: пропуск, AdGuard VPN не настроен (%s)", state)
            self.fails = 0
        elif state == "connected":
            if self.wanted and not self.probe():
                self.dead += 1
                self._note("поддержание VPN: подключён, но данные не идут (проверка %d)", self.dead, level=logging.WARNING)
                if self.dead >= TUNNEL_DEAD_AFTER:
                    state = self._recover()
            else:
                if self.dead or self.tunnel_dead:
                    log.info("поддержание VPN: связь через туннель восстановилась")
                self.dead, self.tunnel_dead, self.fails = 0, False, 0
                if self._last is not None:
                    self._note("поддержание VPN: подключён")
        elif state == "disconnected" and self.wanted:
            code, res = self.runner.action("connect", self.location)
            state = self.runner.status()["state"]
            if state == "connected":
                self.fails = 0
                self._last = None
                log.info("поддержание VPN: подключён заново")
            else:
                self.fails += 1
                self._note("поддержание VPN: подключить не удалось (%s), попытка %d", "ok" if res.get("ok") else "ошибка",
                           self.fails, level=logging.WARNING)
        elif state == "error" and self.wanted:
            self.errors += 1
            self._note("поддержание VPN: статус не получен: %s", st.get("error") or "без текста", level=logging.WARNING)
            if self.errors >= ERROR_RECOVER_AFTER:
                self.errors = 0
                state = self._recover_hung(st.get("error"))
        return state

    def _recover_hung(self, error: str | None) -> str:
        """`status` подряд не отвечает или падает — туннель завис (обрыв сети, «Waiting recovery» без конца).
        Переподключаем; не помогло — завершаем зависший процесс туннеля и подключаем заново."""
        log.warning("поддержание VPN: статус недоступен %d раз подряд (%s), переподключаю", ERROR_RECOVER_AFTER,
                    error or "без текста")
        self.runner.action("disconnect", None)
        self.runner.action("connect", self.location)
        self.sleep(RECONNECT_SETTLE)
        if self.runner.status()["state"] == "connected" and self.probe():
            return self._recovered()
        log.warning("поддержание VPN: переподключение не помогло, завершаю зависший процесс туннеля")
        self.runner.kill_stale()
        self.sleep(1.0)
        self.runner.action("connect", self.location)
        self.sleep(RECONNECT_SETTLE)
        state = self.runner.status()["state"]
        if state == "connected" and self.probe():
            return self._recovered()
        self.fails += 1
        self._note("поддержание VPN: туннель не восстановился (%s), попытка %d", state, self.fails, level=logging.ERROR)
        return state

    def _recovered(self) -> str:
        log.info("поддержание VPN: туннель восстановлен")
        self.dead, self.tunnel_dead, self.fails, self._last = 0, False, 0, None
        return "connected"

    def _recover(self) -> str:
        """Туннель «подключён», но молчит: переподключаем. Не помогло — помечаем мёртвым (лаунчер скажет об этом
        пользователю), следующая попытка через увеличенную паузу."""
        log.warning("поддержание VPN: туннель не передаёт данные, переподключаю")
        self.runner.action("disconnect", None)
        self.runner.action("connect", self.location)
        self.sleep(RECONNECT_SETTLE)
        if self.probe():
            log.info("поддержание VPN: переподключение помогло")
            self.dead, self.tunnel_dead, self.fails = 0, False, 0
            self._last = None
            return "connected"
        self.tunnel_dead = True
        self.fails += 1
        self._note("поддержание VPN: после переподключения данные по-прежнему не идут, попытка %d", self.fails,
                   level=logging.ERROR)
        return "error"

    def delay(self) -> float:
        return min(self.interval * (2 ** self.fails), self.max_backoff) if self.fails else self.interval

    def run(self):
        while True:
            try:
                self.step()
            except Exception:  # noqa: BLE001 — цикл не должен умирать из-за одной ошибки
                log.exception("поддержание VPN: сбой проверки")
            self.sleep(self.delay())


class Handler(BaseHTTPRequestHandler):
    server_version = "slimhub-vpn"
    sys_version = ""
    runner: Runner
    allowed_hosts: set[str]
    keeper: "Keeper | None" = None
    login: "LoginSession | None" = None

    # Журнал: только метод, путь и код ответа.
    def log_message(self, fmt, *args):
        log.info("%s %s", self.address_string(), fmt % args)

    def send_json(self, code: HTTPStatus, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # клиент не дождался ответа (долгий status при пропавшей сети) — не ошибка службы

    def guard(self) -> bool:
        """Защита от запросов из браузера: подмена Host (DNS rebinding) и чужие страницы (Origin)."""
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.allowed_hosts:
            self.send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": i18n.t("vpnd.bad_host")})
            return False
        if self.headers.get("Origin") is not None:
            self.send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": i18n.t("vpnd.browser_forbidden")})
            return False
        return True

    def do_GET(self):
        if not self.guard():
            return
        path = self.path.split("?", 1)[0]
        if path == "/api/vpn/locations":
            code, res = self.runner.locations()
            log.info("locations: %s (%d)", "ok" if res["ok"] else "ошибка", len(res["locations"]))
            return self.send_json(code, res)
        if path == "/api/vpn/login" and self.login is not None:
            return self.send_json(HTTPStatus.OK, self.login.snapshot())     # без записи в журнал: лаунчер опрашивает раз в 2 с
        if path == "/api/vpn/exclusions":
            code, res = exclusions(self.runner)
            log.info("exclusions: %s (%s, %d)", "ok" if res["ok"] else "ошибка", res.get("mode"), len(res["items"]))
            return self.send_json(code, res)
        if path != "/api/vpn":
            return self.send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": i18n.t("vpnd.not_found")})
        st = self.runner.status()
        if st["state"] == "connected" and self.keeper is not None and self.keeper.tunnel_dead:
            # connected оставляем True: нажатие в лаунчере тогда выключает VPN — быстрый способ вернуть интернет
            st = {**st, "state": "error", "tunnel": "dead", "error": i18n.t("vpn.tunnel_dead")}
        log.info("status: %s%s", st["state"], " (туннель не передаёт данные)" if st.get("tunnel") else "")
        self.send_json(HTTPStatus.OK, st)

    def read_json(self) -> dict | None:
        """Тело POST как объект JSON; при ошибке ответ уже отправлен и возвращается None."""
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.content_type_json")})
            return None
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = -1
        if length <= 0 or length > MAX_BODY:
            self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.bad_body_length")})
            return None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.body_not_json")})
            return None
        if not isinstance(data, dict):
            self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.only_fields")})
            return None
        return data

    def do_POST(self):
        if not self.guard():
            return
        path = self.path.split("?", 1)[0]
        if path not in ("/api/vpn", "/api/vpn/login", "/api/vpn/exclusions") or (path == "/api/vpn/login" and self.login is None):
            return self.send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": i18n.t("vpnd.not_found")})
        data = self.read_json()
        if data is None:
            return
        if path == "/api/vpn/login":
            return self.post_login(data)
        if path == "/api/vpn/exclusions":
            return self.post_exclusions(data)
        if set(data) - {"action", "location"}:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.only_fields")})
        action = data.get("action")
        if action not in ACTIONS:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.action_only")})
        location = data.get("location")
        if location is not None and action != "connect":
            return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.location_only_connect")})
        if location is not None:
            if not isinstance(location, str) or not LOCATION_RE.match(location.strip()):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.location_invalid")})
            location = location.strip()
        # Намерение запоминаем до команды: пока она идёт, Keeper не должен «чинить» то, что просит пользователь.
        if self.keeper is not None:
            self.keeper.wanted = action == "connect"
        code, res = self.runner.action(action, location)
        res["action"] = action
        res["vpn"] = self.runner.status()
        if self.keeper is not None and location and res.get("ok") and res["vpn"].get("state") == "connected":
            self.keeper.remember(location)
        log.info("%s%s: %s → %s", action, " (место задано)" if location else "", "ok" if res.get("ok") else "ошибка", res["vpn"]["state"])
        self.send_json(code, res)

    def post_exclusions(self, data: dict):
        action = data.get("action")
        if action == "mode":
            if set(data) - {"action", "mode"} or data.get("mode") not in ("general", "selective"):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.exclusions_invalid")})
            code, res = change_exclusions(self.runner, "mode", mode=data["mode"])
        elif action in ("add", "remove"):
            items = data.get("items")
            if set(data) - {"action", "items"} or not isinstance(items, list) or not 0 < len(items) <= EXCL_PER_CALL \
                    or not all(isinstance(x, str) and len(x) <= 253 and EXCL_RE.match(x.strip().lower()) for x in items):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.exclusions_invalid")})
            items = list(dict.fromkeys(x.strip().lower() for x in items))
            code, res = change_exclusions(self.runner, action, items=items)
        else:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.exclusions_invalid")})
        log.info("exclusions %s: %s (%s, %d)", action, "ok" if res.get("ok") else "ошибка", res.get("mode"), len(res.get("items") or []))
        self.send_json(code, res)

    def post_login(self, data: dict):
        if set(data) - {"action"} or data.get("action") not in ("start", "cancel"):
            return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.login_action_only")})
        code, res = self.login.start() if data["action"] == "start" else self.login.cancel()
        log.info("login %s: %s", data["action"], res["state"])
        self.send_json(code, res)

    def do_PUT(self):
        self.method_not_allowed()

    do_DELETE = do_PATCH = do_PUT

    def method_not_allowed(self):
        self.send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"ok": False, "error": i18n.t("vpnd.method_not_allowed")})


def main(argv=None) -> int:
    i18n.set_language(os.environ.get("SLIMHUB_LANG"))
    p = argparse.ArgumentParser(prog="slimhub-vpn", description="Состояние и управление AdGuard VPN (только 127.0.0.1)")
    p.add_argument("--listen", default="127.0.0.1", help="адрес loopback (по умолчанию 127.0.0.1)")
    p.add_argument("--port", type=int, default=7381)
    p.add_argument("--wrapper", default="/usr/local/sbin/slimhub-vpn-cli")
    p.add_argument("--cli", default="/opt/adguardvpn_cli/adguardvpn-cli", help="путь к adguardvpn-cli (проверка установки)")
    p.add_argument("--no-sudo", action="store_true", help="вызывать обёртку напрямую (служба уже от root или проверка)")
    p.add_argument("--no-autoconnect", action="store_true",
                   help="не подключать VPN сам (по умолчанию служба подключает и переподключает его, если вход выполнен)")
    p.add_argument("--location", help="место для автоподключения (город, страна или ISO-код); по умолчанию — выбор программы")
    p.add_argument("--status-timeout", type=float, default=8.0)
    p.add_argument("--action-timeout", type=float, default=10.0)
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if not ipaddress.ip_address(a.listen).is_loopback:
        p.error(i18n.t("vpnd.loopback_only"))
    for t in (a.status_timeout, a.action_timeout):
        if not 1 <= t <= 30:
            p.error(i18n.t("vpnd.timeout_range"))
    Handler.runner = Runner(a.wrapper, a.cli, not a.no_sudo, status_timeout=a.status_timeout, action_timeout=a.action_timeout)
    Handler.allowed_hosts = {f"127.0.0.1:{a.port}", f"localhost:{a.port}", f"[::1]:{a.port}", f"{a.listen}:{a.port}"}
    if a.location is not None:
        a.location = a.location.strip()
        if not LOCATION_RE.match(a.location):
            p.error(i18n.t("vpnd.location_invalid"))
    Handler.login = LoginSession(Handler.runner)
    srv = ThreadingHTTPServer((a.listen, a.port), Handler)
    srv.daemon_threads = True
    if not a.no_autoconnect:
        # StateDirectory службы (/var/lib/slimhub-vpn-state); нет его — место помнится до перезапуска службы
        state_dir = os.environ.get("STATE_DIRECTORY", "").split(":")[0]
        Handler.keeper = Keeper(Handler.runner, a.location, state_file=Path(state_dir) / "location.json" if state_dir else None)
        threading.Thread(target=Handler.keeper.run, daemon=True).start()

        def connect_after_login():      # после входа VPN подключается сам, не дожидаясь очередной проверки Keeper
            Handler.keeper.wanted = True
            Handler.runner.action("connect", Handler.keeper.location)
        Handler.login.on_success = connect_after_login
    log.info("слушаю http://%s:%d/api/vpn (пользователь %s)", a.listen, a.port, os.environ.get("USER") or os.getuid())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
