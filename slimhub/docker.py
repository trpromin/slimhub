"""Список контейнеров Docker через UNIX-сокет (без docker CLI и сторонних библиотек)."""
from __future__ import annotations

import http.client
import json
import os
import re
import socket

from slimhub import i18n

_TIME_UNITS = {"second": "time.unit.second", "minute": "time.unit.minute", "hour": "time.unit.hour",
               "day": "time.unit.day", "week": "time.unit.week", "month": "time.unit.month",
               "year": "time.unit.year"}


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float = 3.0):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._path)
        self.sock = s


def _uptime(status: str) -> str:
    """'Up 3 days (healthy)' → '3 дн'; 'Up 5 hours' → '5 ч'; 'Up About a minute' → '1 мин'."""
    m = re.match(r"Up\s+(?:About\s+)?(an?|\d+)\s+(second|minute|hour|day|week|month|year)s?", status or "")
    if not m:
        return ""
    n = 1 if m.group(1) in ("a", "an") else int(m.group(1))
    if m.group(2) == "second":
        return i18n.t("time.less_than_minute")
    return f"{n} {i18n.t(_TIME_UNITS[m.group(2)])}"


def _uptime_ru(status: str) -> str:
    """Прежнее имя; текст зависит от текущего языка (по умолчанию русский)."""
    return _uptime(status)


def _app_name(c: dict) -> str:
    """Имя приложения: проект docker compose (у приложений Runtipi он совпадает с именем приложения)."""
    labels = c.get("Labels") or {}
    v = labels.get("com.docker.compose.project") or ""
    v = re.sub(r"[_-]?(migrated|default)$", "", v)
    return v[:1].upper() + v[1:] if v else ""


def parse_containers(items: list[dict]) -> list[dict]:
    out = []
    for c in items:
        name = (c.get("Names") or ["?"])[0].lstrip("/")
        state = (c.get("State") or "").lower()
        status = c.get("Status") or ""
        if state == "running" and "unhealthy" not in status:
            st = "up"
        elif state == "restarting" or "unhealthy" in status or state == "created":
            st = "restart"
        else:
            st = "down"
        out.append({"name": name, "app": _app_name(c), "state": st, "uptime": _uptime(status) if st == "up" else ""})
    order = {"down": 0, "restart": 1, "up": 2}
    out.sort(key=lambda x: (x["app"].lower(), order[x["state"]], x["name"]))
    return out


def _app_meta(repos: str, store: str, app_id: str) -> dict:
    """config.json приложения из каталога магазина Runtipi. Нет файла — пустой словарь."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", store or "") or not re.fullmatch(r"[A-Za-z0-9._-]+", app_id or ""):
        return {}
    base = os.path.join(repos, store, "apps", app_id)
    meta: dict = {}
    try:
        with open(os.path.join(base, "config.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        meta = {}
    return meta


# Внутренние порты служб, которые не открываются в браузере: DNS (AdGuard Home, Pi-hole), почта, базы данных.
# Такой порт нельзя выбирать адресом ярлыка, даже если Docker перечислил его первым (порядок в списке не определён).
NON_WEB_PORTS = {22, 25, 53, 67, 68, 110, 123, 143, 389, 465, 587, 636, 853, 993, 995,
                 1883, 3306, 5353, 5432, 6379, 8883, 27017}
WEB_PORT_RANK = {80: 0, 8080: 1, 443: 2, 3000: 3}


def _published_port(c: dict) -> int | None:
    """Опубликованный на хосте TCP-порт веб-интерфейса контейнера.

    Порты служб без веб-интерфейса (DNS, почта, базы данных) пропускаются. Из остальных выбирается порт на всех
    адресах, затем по внутреннему порту (80, 8080, 443, 3000), затем меньший. Только DNS-порты — порта нет (None).
    """
    best = None
    for p in c.get("Ports") or []:
        if p.get("Type") != "tcp" or not p.get("PublicPort") or p.get("PrivatePort") in NON_WEB_PORTS:
            continue
        key = (p.get("IP") not in ("0.0.0.0", "::", "", None),
               WEB_PORT_RANK.get(p.get("PrivatePort"), 9), int(p["PublicPort"]))
        if best is None or key < best[0]:
            best = (key, int(p["PublicPort"]))
    return best[1] if best else None


def parse_runtipi(items: list[dict], repos: str, host: str = "localhost") -> list[dict]:
    """Приложения Runtipi: контейнеры с метками runtipi.managed=true и runtipi.appurn=<приложение>:<магазин>.

    Главный контейнер — служба compose с именем приложения (так устроены приложения магазина), иначе любой
    контейнер приложения с опубликованным портом. Приложения без веб-интерфейса (no_gui) и без порта не попадают.
    """
    groups: dict[str, list[dict]] = {}
    for c in items:
        labels = c.get("Labels") or {}
        if labels.get("runtipi.managed") != "true" or not labels.get("runtipi.appurn"):
            continue
        groups.setdefault(labels["runtipi.appurn"], []).append(c)
    out = []
    for urn, cs in groups.items():
        app_id, _, store = urn.partition(":")
        main = next((c for c in cs if (c.get("Labels") or {}).get("com.docker.compose.service") == app_id), None)
        port = _published_port(main) if main else None
        if port is None:
            for c in cs:
                port = _published_port(c)
                if port:
                    main = c
                    break
        meta = _app_meta(repos, store, app_id)
        running = any((c.get("State") or "").lower() == "running" for c in cs)
        # Без веб-интерфейса — только если главная служба работает, а порта нет. Главная служба остановлена,
        # перезапускается или падает (например, Immich без базы) — порта тоже нет, но ярлык должен остаться.
        main_up = (main.get("State") or "").lower() == "running" if main else running
        if meta.get("no_gui") or (port is None and main_up):
            continue
        url = None     # не работает: Docker не показывает порт — лаунчер оставит ярлык как есть
        if port is not None:
            scheme = "https" if meta.get("https") else "http"
            suffix = meta.get("url_suffix") or ""
            if suffix and not suffix.startswith("/"):
                suffix = "/" + suffix
            url = f"{scheme}://{host}:{port}{suffix}"
        out.append({
            "urn": urn,
            "id": app_id,
            "name": str(meta.get("name") or app_id)[:40],
            "sub": str(meta.get("short_desc") or "Runtipi")[:80],
            "url": url,
            "running": running,
            # категории магазина (media, music, photography…): по ним лаунчер подбирает свой значок
            "categories": [str(c) for c in (meta.get("categories") or []) if isinstance(c, str)][:8],
        })
    out.sort(key=lambda a: a["name"].lower())
    return out


def runtipi_down(items: list[dict] | None, installed: bool) -> bool:
    """Runtipi установлен, но не работает: нет его контейнеров, один из них остановлен или Docker не отвечает (None).

    Контейнеры самого Runtipi — проект compose «runtipi» (runtipi, runtipi-db, runtipi-reverse-proxy, runtipi-queue);
    контейнеры приложений (метка runtipi.managed) сюда не входят.
    """
    if not installed:
        return False
    core = [c for c in items or [] if (c.get("Labels") or {}).get("runtipi.managed") != "true"
            and (c.get("Labels") or {}).get("com.docker.compose.project") == "runtipi"]
    return not core or any((c.get("State") or "").lower() not in ("running", "restarting", "created") for c in core)


def containers(sock_path: str, runtipi: dict | None = None) -> dict:
    """Контейнеры, приложения Runtipi и runtipiDown — установлен, но не работает (лаунчер советует перезагрузку)."""
    repos = (runtipi or {}).get("repos", "/opt/runtipi/repos")
    down = runtipi_down(None, os.path.isdir(repos))      # Docker не отвечает
    conn = _UnixConnection(sock_path)
    try:
        conn.request("GET", "/containers/json?all=1")
        r = conn.getresponse()
        body = r.read()
    except PermissionError:
        return {"ok": False, "error": i18n.t("docker.socket_permission")}
    except FileNotFoundError:
        return {"ok": False, "error": i18n.t("docker.not_found", path=sock_path), "runtipiDown": down}
    except OSError as e:
        return {"ok": False, "error": i18n.t("docker.unavailable", error=str(e)), "runtipiDown": down}
    finally:
        conn.close()
    if r.status != 200:
        return {"ok": False, "error": i18n.t("docker.bad_status", status=r.status)}
    try:
        items = json.loads(body)
    except ValueError:
        return {"ok": False, "error": i18n.t("docker.bad_response")}
    out = {"ok": True, "list": parse_containers(items), "runtipiDown": runtipi_down(items, os.path.isdir(repos))}
    if runtipi and runtipi.get("tiles", True):
        out["runtipi"] = parse_runtipi(items, repos, runtipi.get("host", "localhost"))
    return out
