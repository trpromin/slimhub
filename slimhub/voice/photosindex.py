"""Имена людей и альбомов Immich для голосового поиска «Фотографий» (intent.parse_photos, подсказки модели).

Вход в Immich делает окно «Фотографии» (~/.config/slimhub/photos.json: адрес и токен сеанса); лаунчер только читает его
и спрашивает у сервера списки. Кэш — ~/.local/state/slimhub/photos-index.json: свежее INDEX_TTL берётся без запроса,
сервер не ответил — остаётся прежний список. Нет входа — пустые списки.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time

from slimhub import config

log = logging.getLogger(__name__)

INDEX_TTL = 30 * 60
_lock = threading.Lock()


def index_file():
    return config.state_dir() / "photos-index.json"


def _account() -> dict:
    try:
        d = json.loads((config.config_dir() / "photos.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def cached() -> dict:
    try:
        d = json.loads(index_file().read_text(encoding="utf-8"))
        if isinstance(d, dict):
            return {"ts": d.get("ts") or 0, "people": d.get("people") or [], "albums": d.get("albums") or []}
    except (OSError, ValueError):
        pass
    return {"ts": 0, "people": [], "albums": []}


def refresh() -> dict | None:
    """Спросить списки у Immich и положить в кэш. None — нет входа или сервер не ответил."""
    acc = _account()
    if not acc.get("server") or not acc.get("token"):
        return None
    from slimhub.photos import immich as im
    c = im.Client(acc["server"], acc["token"], timeout=10)
    try:
        people = c.people()
        albums = [{"id": a["id"], "name": a["n"]} for a in c.albums() if a.get("n")]
    except im.ImmichError as e:
        log.info("список людей и альбомов Immich: %s", e.code)
        return None
    d = {"ts": int(time.time()), "people": people, "albums": albums}
    try:
        index_file().parent.mkdir(parents=True, exist_ok=True)
        tmp = index_file().with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, index_file())
    except OSError as e:
        log.info("кэш людей и альбомов не записан: %s", e)
    return d


def get(max_age: float = INDEX_TTL) -> dict:
    """Списки {people, albums}: из кэша, а устаревшие — обновляются (не дольше пары секунд)."""
    d = cached()
    if time.time() - d["ts"] < max_age:
        return d
    with _lock:
        d2 = cached()
        if time.time() - d2["ts"] < max_age:
            return d2
        return refresh() or d


def names() -> list[str]:
    """Имена и названия для подсказок модели: только из кэша, без запросов."""
    d = cached()
    return [x["name"] for x in d["people"] + d["albums"] if x.get("name")]
