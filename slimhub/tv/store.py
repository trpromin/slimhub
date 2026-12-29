"""Настройки «ТВ»: ~/.config/slimhub/tv.json (права 600: в адресе своей ссылки бывает личный ключ)."""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from . import countries

log = logging.getLogger(__name__)

DIGITS = "123456789"


def _channel(v) -> dict | None:
    if isinstance(v, dict) and all(isinstance(v.get(k), str) and v[k] for k in ("id", "cc", "name")):
        return {"id": v["id"], "cc": v["cc"], "name": v["name"]}
    return None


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
        url = raw.get("url")
        return {"country": cc if cc in countries.CODES or cc == countries.OTHER else countries.DEFAULT,
                "auto": raw.get("auto") is True,
                "url": url if isinstance(url, str) else "",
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
