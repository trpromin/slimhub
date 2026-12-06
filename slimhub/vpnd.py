#!/usr/bin/env python3
"""slimhub-vpn — служба состояния и управления AdGuard VPN для Slimhub.

Слушает только loopback (127.0.0.1) и даёт два метода:

    GET  /api/vpn            → {"state", "installed", "logged_in", "connected", "location", "error"}
    POST /api/vpn            ← {"action": "connect" | "disconnect", "location": "Frankfurt"}   (location необязателен)
    GET  /api/vpn/locations  → {"ok", "locations": [{"iso", "country", "city", "ping", "connect"}], "premium_hidden", "error"}

Состояние всегда берётся из `adguardvpn-cli status` в момент запроса, без кэша.
adguardvpn-cli для туннеля требует root (сообщение программы: «Insufficient rights, please try running
the command with `sudo -E`»), поэтому служба работает от непривилегированного пользователя slimhub-vpn
и вызывает только обёртку /usr/local/sbin/slimhub-vpn-cli через sudo. Обёртка пропускает ровно три
действия: status, connect [-l место], disconnect.

Команды запускаются списком аргументов, без shell, с таймаутом. Пароли через службу не проходят:
вход выполняется вручную в терминале (`sudo slimhub-vpn-cli login`). Вывод adguardvpn-cli в журнал
не пишется — только итоговое состояние.

Только стандартная библиотека Python: файл можно запускать отдельно от лаунчера.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
MAX_BODY = 2048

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

    def status(self) -> dict:
        if not self.installed():
            return state("not_installed")
        rc, out = self.run(["status"], self.status_timeout)
        if rc < 0:
            return state("error", error=out)
        return parse_status(rc, out)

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


class Keeper:
    """Держит VPN подключённым: запускает `connect`, когда он выключился сам (обрыв сети, перезагрузка,
    туннель остановился), а не по просьбе пользователя.

    Раз в `interval` секунд смотрит статус. Только `disconnected` — повод подключаться: при `error`
    (например, нет сети и программа не отвечает) ждём, чтобы не перебить работающий туннель.
    Не настроен (нет программы или входа) — ничего не делаем, но проверяем дальше: вход могут выполнить позже.
    После неудачного подключения пауза растёт вдвое (до `max_backoff`) и сбрасывается при успехе.
    Выключение через POST /api/vpn (`disconnect`) снимает `wanted`: пока пользователь снова не нажмёт
    «подключить», служба VPN не включает. После перезапуска службы или загрузки системы `wanted` снова True.
    """

    def __init__(self, runner: "Runner", location: str | None, interval: float = 15.0,
                 max_backoff: float = 120.0, sleep=time.sleep):
        self.runner, self.location = runner, location
        self.interval, self.max_backoff, self.sleep = interval, max_backoff, sleep
        self.wanted = True
        self.fails = 0
        self._last = None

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
        if state in ("not_installed", "not_logged_in"):
            self._note("поддержание VPN: пропуск, AdGuard VPN не настроен (%s)", state)
            self.fails = 0
        elif state == "connected":
            if self._last is not None:
                self._note("поддержание VPN: подключён")
            self.fails = 0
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
        return state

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
        if path != "/api/vpn":
            return self.send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": i18n.t("vpnd.not_found")})
        st = self.runner.status()
        log.info("status: %s", st["state"])
        self.send_json(HTTPStatus.OK, st)

    def do_POST(self):
        if not self.guard():
            return
        if self.path.split("?", 1)[0] != "/api/vpn":
            return self.send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": i18n.t("vpnd.not_found")})
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.content_type_json")})
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = -1
        if length <= 0 or length > MAX_BODY:
            return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.bad_body_length")})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self.send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": i18n.t("vpnd.body_not_json")})
        if not isinstance(data, dict) or set(data) - {"action", "location"}:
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
        log.info("%s%s: %s → %s", action, " (место задано)" if location else "", "ok" if res.get("ok") else "ошибка", res["vpn"]["state"])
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
    srv = ThreadingHTTPServer((a.listen, a.port), Handler)
    srv.daemon_threads = True
    if not a.no_autoconnect:
        Handler.keeper = Keeper(Handler.runner, a.location)
        threading.Thread(target=Handler.keeper.run, daemon=True).start()
    log.info("слушаю http://%s:%d/api/vpn (пользователь %s)", a.listen, a.port, os.environ.get("USER") or os.getuid())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
