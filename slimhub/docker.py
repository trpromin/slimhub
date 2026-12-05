"""Список контейнеров Docker через UNIX-сокет (без docker CLI и сторонних библиотек)."""
from __future__ import annotations

import base64
import http.client
import json
import mimetypes
import os
import re
import socket


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float = 3.0):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._path)
        self.sock = s


def _uptime_ru(status: str) -> str:
    """'Up 3 days (healthy)' → '3 дн'; 'Up 5 hours' → '5 ч'; 'Up About a minute' → '1 мин'."""
    m = re.match(r"Up\s+(?:About\s+)?(an?|\d+)\s+(second|minute|hour|day|week|month|year)s?", status or "")
    if not m:
        return ""
    n = 1 if m.group(1) in ("a", "an") else int(m.group(1))
    unit = {"second": "с", "minute": "мин", "hour": "ч", "day": "дн", "week": "нед", "month": "мес", "year": "г"}[m.group(2)]
    if unit == "с":
        return "<1 мин"
    return f"{n} {unit}"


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
        out.append({"name": name, "app": _app_name(c), "state": st, "uptime": _uptime_ru(status) if st == "up" else ""})
    order = {"down": 0, "restart": 1, "up": 2}
    out.sort(key=lambda x: (x["app"].lower(), order[x["state"]], x["name"]))
    return out


_logo_cache: dict[str, tuple[float, str | None]] = {}


def _logo_data_uri(path: str) -> str | None:
    """Значок приложения как data: URI (кэш по времени изменения файла). Больше 512 КБ — не берём."""
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return None
    hit = _logo_cache.get(path)
    if hit and hit[0] == mt:
        return hit[1]
    uri = None
    try:
        if os.path.getsize(path) <= 512 * 1024:
            mime = mimetypes.guess_type(path)[0] or "image/jpeg"
            with open(path, "rb") as f:
                uri = f"data:{mime};base64," + base64.b64encode(f.read()).decode("ascii")
    except OSError:
        uri = None
    _logo_cache[path] = (mt, uri)
    return uri


def _app_meta(repos: str, store: str, app_id: str) -> dict:
    """config.json и значок приложения из каталога магазина Runtipi. Нет файла — пустой словарь."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", store or "") or not re.fullmatch(r"[A-Za-z0-9._-]+", app_id or ""):
        return {}
    base = os.path.join(repos, store, "apps", app_id)
    meta: dict = {}
    try:
        with open(os.path.join(base, "config.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        meta = {}
    for name in ("logo.jpg", "logo.png", "logo.svg", "logo.webp"):
        uri = _logo_data_uri(os.path.join(base, "metadata", name))
        if uri:
            meta["_logo"] = uri
            break
    return meta


def _published_port(c: dict) -> int | None:
    """Опубликованный на хосте TCP-порт контейнера (первый, предпочтительно на всех адресах)."""
    best = None
    for p in c.get("Ports") or []:
        if p.get("Type") != "tcp" or not p.get("PublicPort"):
            continue
        if p.get("IP") in ("0.0.0.0", "::", "", None):
            return int(p["PublicPort"])
        best = best or int(p["PublicPort"])
    return best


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
        if meta.get("no_gui") or (port is None and running):
            continue   # нет веб-интерфейса
        url = None     # остановлено: Docker не показывает порт — лаунчер оставит ярлык как есть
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
            "logo": meta.get("_logo"),
        })
    out.sort(key=lambda a: a["name"].lower())
    return out


def containers(sock_path: str, runtipi: dict | None = None) -> dict:
    conn = _UnixConnection(sock_path)
    try:
        conn.request("GET", "/containers/json?all=1")
        r = conn.getresponse()
        body = r.read()
    except PermissionError:
        return {"ok": False, "error": "Нет доступа к сокету Docker: добавьте пользователя в группу docker"}
    except FileNotFoundError:
        return {"ok": False, "error": "Docker не найден (" + sock_path + ")"}
    except OSError as e:
        return {"ok": False, "error": "Docker недоступен: " + str(e)}
    finally:
        conn.close()
    if r.status != 200:
        return {"ok": False, "error": f"Docker ответил {r.status}"}
    try:
        items = json.loads(body)
    except ValueError:
        return {"ok": False, "error": "Непонятный ответ Docker"}
    out = {"ok": True, "list": parse_containers(items)}
    if runtipi and runtipi.get("tiles", True):
        out["runtipi"] = parse_runtipi(items, runtipi.get("repos", "/opt/runtipi/repos"), runtipi.get("host", "localhost"))
    return out
