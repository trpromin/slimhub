"""Команды работающей «Музыке» из других программ: пауза, пуск, соседний трек (действия D-Bus).

Фильмотека и «Файлы» прерывают музыку перед фильмом, лаунчер передаёт кнопки пульта «Пуск/пауза» и перемотки, а sway —
те же кнопки из остальных программ (mediakeys.py).
«Музыка» не запущена — ничего не происходит: службы D-Bus у неё нет, gdbus просто завершится с ошибкой.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from slimhub import APP_ID, config

MUSIC_ID = APP_ID + ".music"
# yield — уступить: начался фильм, кнопки пульта — его; keys — перечитать, чьи кнопки (переключатель в «Фотографиях»)
# voice-… — то же, но сказано голосом: сервис может не разрешать такое управление (caps voice)
ACTIONS = ("toggle", "pause", "next", "prev", "yield", "keys", "voice-toggle", "voice-pause", "voice-next", "voice-prev", "voice-yield")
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


def _photos_prefs() -> Path:
    return config.config_dir() / "photos-prefs.json"


def music_over_photos() -> bool:
    """«Фотографии» → Настройки → «Музыка поверх фото»: кнопки пульта и в них достаются музыке."""
    try:
        return json.loads(_photos_prefs().read_text(encoding="utf-8")).get("musicKeys") is True
    except (OSError, ValueError, AttributeError):
        return False


def set_music_over_photos(on: bool) -> None:
    p = _photos_prefs()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"musicKeys": bool(on)}), encoding="utf-8")
    tmp.replace(p)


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
