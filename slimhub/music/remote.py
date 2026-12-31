"""Команды работающей «Музыке» из других программ: пауза, пуск, соседний трек (действия D-Bus).

Фильмотека и «Файлы» прерывают музыку перед фильмом, лаунчер передаёт кнопки пульта «Пуск/пауза» и перемотки, а sway —
те же кнопки из остальных программ (mediakeys.py).
«Музыка» не запущена — ничего не происходит: службы D-Bus у неё нет, gdbus просто завершится с ошибкой.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from slimhub import APP_ID

MUSIC_ID = APP_ID + ".music"
ACTIONS = ("toggle", "pause", "next", "prev", "yield")      # yield — уступить: начался фильм, кнопки пульта — его
# Имя клавиши GDK (GTK 4 называет её без приставки XF86) → действие. Перемотка — как в самой «Музыке»: соседний трек.
MEDIA = {"AudioPlay": "toggle", "AudioPause": "toggle", "AudioStop": "toggle", "AudioNext": "next", "AudioPrev": "prev",
         "AudioForward": "next", "AudioRewind": "prev"}
MEDIA.update({"XF86" + k: v for k, v in list(MEDIA.items())})


# Отметка «нажата кнопка музыки»: по ней погашенный экран не включается (outputs.idle_on_wake)
STAMP = "slimhub-mediakey"


def stamp_path() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / STAMP


def mark_key() -> None:
    try:
        stamp_path().touch()
    except OSError:
        pass


def key_at() -> float:
    """Когда нажали кнопку музыки в последний раз (0 — ни разу)."""
    try:
        return stamp_path().stat().st_mtime
    except OSError:
        return 0.0


def argv(action: str) -> list[str]:
    return ["gdbus", "call", "--session", "--timeout", "2", "--dest", MUSIC_ID, "--object-path", "/" + MUSIC_ID.replace(".", "/"),
            "--method", "org.freedesktop.Application.ActivateAction", action, "[]", "{}"]


def send(action: str) -> bool:
    """Не ждёт ответа. False — действие неизвестно или нет gdbus."""
    if action not in ACTIONS or not shutil.which("gdbus"):
        return False
    try:
        subprocess.Popen(argv(action), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        return False
    return True
