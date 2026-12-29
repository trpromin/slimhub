"""Плеер Фильмотеки для голосовых команд: пауза и продолжение через сокет IPC mpv.

Пока идёт запись фразы, открыт лаунчер, и служба slimhub-autopause ставит фильм на паузу. Команда «громче» или
«выключи ресивер» не должна его останавливать: что играло — запоминается до записи и после команды продолжается.
"""
from __future__ import annotations

import glob
import json
import os
import socket

TIMEOUT = 1.0


def sockets() -> list[str]:
    return sorted(glob.glob(os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "slimhub-cinema-mpv-*.sock")))


def _send(path: str, command: list) -> dict | None:
    """Команда mpv и ответ на неё; None — плеер не отвечает."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(TIMEOUT)
            s.connect(path)
            s.sendall(json.dumps({"command": command, "request_id": 1}).encode() + b"\n")
            with s.makefile("rb") as f:
                for _ in range(100):        # до ответа mpv присылает события
                    line = f.readline()
                    if not line:
                        return None
                    msg = json.loads(line)
                    if msg.get("request_id") == 1:
                        return msg
    except (OSError, ValueError):
        return None
    return None


def playing() -> list[str]:
    """Сокеты плееров, в которых фильм сейчас идёт (не на паузе)."""
    return [p for p in sockets() if (r := _send(p, ["get_property", "pause"])) and r.get("data") is False]


def stop(what: str = "all") -> list[str]:
    """Закончить просмотр: mpv выходит сам, место в фильме запоминается. what "tv" — только эфир «ТВ»."""
    found = [p for p in sockets() if what != "tv" or os.path.basename(p).startswith("slimhub-cinema-mpv-tv-")]
    for p in found:
        _send(p, ["quit"])
    return found


def set_pause(paths: list[str], pause: bool) -> None:
    for p in paths:
        _send(p, ["set_property", "pause", pause])
