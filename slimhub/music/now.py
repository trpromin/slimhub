"""Что играет — для лаунчера: виджет рядом с погодой и строка на затемнённом экране.

«Музыка» пишет файл $XDG_RUNTIME_DIR/slimhub-music.json при каждой смене песни, паузе и перемотке (не каждую секунду:
время лаунчер досчитывает сам от at). Файла нет — показывать нечего: музыка не играет, кончилась или давно на паузе.
Обложка — имя файла в кэше обложек (~/.cache/slimhub/music/img), лаунчер отдаёт её странице как slimhub://music/<имя>.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

COVER_RE = re.compile(r"^[0-9a-f]{40}$")


def path() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "slimhub-music.json"


def write(state: dict, cover: str = "") -> None:
    """state — service.Music.state(). Кнопки не держит (закончилась, прервана, давно на паузе) — файл убирается."""
    t = state.get("track")
    if not t or not state.get("held"):
        clear()
        return
    data = {"pid": os.getpid(), "title": t["title"], "artist": t["artist"], "cover": cover, "playing": bool(state["playing"]),
            "pos": state["pos"], "dur": state["dur"], "at": time.time()}
    tmp = path().with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path())


def clear() -> None:
    path().unlink(missing_ok=True)


def read() -> dict | None:
    """Для лаунчера: проверенные поля или None. Файл умершей «Музыки» не считается."""
    try:
        d = json.loads(path().read_text())
        if not Path(f"/proc/{int(d['pid'])}").exists():
            return None
        num = lambda k: max(0.0, float(d.get(k) or 0))  # noqa: E731
        cover = d.get("cover")
        return {"title": str(d["title"])[:300], "artist": str(d.get("artist") or "")[:300], "playing": d.get("playing") is True,
                "cover": cover if isinstance(cover, str) and COVER_RE.match(cover) else "",
                "pos": num("pos"), "dur": num("dur"), "at": num("at")}
    except (OSError, ValueError, KeyError, TypeError):
        return None
