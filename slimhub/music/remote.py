"""Команды работающей «Музыке» из других программ Slimhub: пауза, пуск, соседний трек (действия D-Bus).

Фильмотека и «Файлы» ставят музыку на паузу перед фильмом, лаунчер передаёт кнопки пульта «Пуск/пауза» и перемотки.
«Музыка» не запущена — ничего не происходит: службы D-Bus у неё нет, gdbus просто завершится с ошибкой.
"""
from __future__ import annotations

import shutil
import subprocess

from slimhub import APP_ID

MUSIC_ID = APP_ID + ".music"
ACTIONS = ("toggle", "pause", "next", "prev")
# Имя клавиши GDK (GTK 4 называет её без приставки XF86) → действие. Перемотка — как в самой «Музыке»: соседний трек.
MEDIA = {"AudioPlay": "toggle", "AudioPause": "toggle", "AudioStop": "pause", "AudioNext": "next", "AudioPrev": "prev",
         "AudioForward": "next", "AudioRewind": "prev"}
MEDIA.update({"XF86" + k: v for k, v in list(MEDIA.items())})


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
