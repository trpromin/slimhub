"""Настройки «ТВ»: ~/.config/slimhub/tv.json (права 600: в адресе своей ссылки бывает личный ключ).

Списки каналов: builtin — iptv-org включён, off — выключенные страны, links — свои ссылки [{id, url, on}],
files — файлы из папки «Загрузки → tv-playlist» {имя: {on, seen}}: новый файл выключен, пока его не включат."""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from . import countries

log = logging.getLogger(__name__)

DIGITS = "123456789"
MAX_LINKS = 30
EVERY = ("6h", "day", "week", "backup")     # когда проверять потоки


def _links(raw) -> list[dict]:
    out, seen = [], set()
    for v in raw if isinstance(raw, list) else []:
        if isinstance(v, dict) and isinstance(v.get("id"), str) and v["id"] and isinstance(v.get("url"), str) and v["url"]                 and v["id"] not in seen and len(out) < MAX_LINKS:
            seen.add(v["id"])
            out.append({"id": v["id"], "url": v["url"], "on": v.get("on") is not False})
    return out


def _files(raw) -> dict:
    out = {}
    for name, v in (raw if isinstance(raw, dict) else {}).items():
        if isinstance(name, str) and name and isinstance(v, dict):
            out[name] = {"on": v.get("on") is True, "seen": v.get("seen") is True}
    return out


def _channel(v) -> dict | None:
    if isinstance(v, dict) and all(isinstance(v.get(k), str) and v[k] for k in ("id", "cc", "name")):
        return {"id": v["id"], "cc": v["cc"], "name": v["name"]}
    return None


def _check(raw) -> dict:
    """Проверка потоков по расписанию: включена ли и когда (check.py)."""
    raw = raw if isinstance(raw, dict) else {}
    return {"auto": raw.get("auto") is not False, "every": raw.get("every") if raw.get("every") in EVERY else "day"}


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.data = self.read()

    def read(self) -> dict:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        cc = raw.get("country")
        fav = raw.get("favorites") if isinstance(raw.get("favorites"), dict) else {}
        picks = raw.get("picks") if isinstance(raw.get("picks"), dict) else {}
        links = _links(raw.get("links"))
        old = raw.get("url")            # прежняя единственная «своя ссылка» становится первой в списке
        if "links" not in raw and isinstance(old, str) and old.strip():
            links = [{"id": "1", "url": old.strip(), "on": True}]
        off = raw.get("off") if isinstance(raw.get("off"), list) else []
        return {"country": cc if cc in countries.CODES or cc == countries.OTHER else countries.DEFAULT,
                "auto": raw.get("auto") is True,
                "check": _check(raw.get("check")),
                "builtin": raw.get("builtin") is not False,
                "off": sorted({c for c in off if c in countries.CODES}),
                "links": links, "files": _files(raw.get("files")),
                "favorites": {d: c for d, v in fav.items() if d in DIGITS and len(d) == 1 and (c := _channel(v))},
                "picks": {k: v for k, v in picks.items() if isinstance(v, str)},
                "last": _channel(raw.get("last"))}

    def save(self):
        with self.lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self.data, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
            except OSError as e:
                log.warning("Настройки «ТВ» не сохранились: %s", e)

    def set(self, key: str, value):
        with self.lock:
            self.data[key] = value
            self.save()

    # ---------- избранное: только каналы на цифрах 1–9 ----------
    def digit_of(self, cid: str, cc: str) -> str:
        return next((d for d, c in self.data["favorites"].items() if c["id"] == cid and c["cc"] == cc), "")

    def put_favorite(self, digit: str, channel: dict) -> dict | None:
        """Канал на цифру (с прежней своей цифры он уходит). Возвращает, кто стоял на этой цифре раньше."""
        with self.lock:
            fav = self.data["favorites"]
            old = self.digit_of(channel["id"], channel["cc"])
            if old:
                fav.pop(old)
            was = fav.get(digit)
            fav[digit] = {k: channel[k] for k in ("id", "cc", "name")}
            self.save()
            return was

    def drop_favorite(self, cid: str, cc: str) -> str:
        with self.lock:
            d = self.digit_of(cid, cc)
            if d:
                self.data["favorites"].pop(d)
                self.save()
            return d

    def free_digit(self) -> str:
        return next((d for d in DIGITS if d not in self.data["favorites"]), "")
