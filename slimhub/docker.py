"""Список контейнеров Docker через UNIX-сокет (без docker CLI и сторонних библиотек)."""
from __future__ import annotations

import http.client
import json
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


def containers(sock_path: str) -> dict:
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
        return {"ok": True, "list": parse_containers(json.loads(body))}
    except ValueError:
        return {"ok": False, "error": "Непонятный ответ Docker"}
