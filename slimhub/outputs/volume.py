"""Громкость с плашкой поверх любой программы.

Кнопки громкости пульта и клавиатуры (XF86AudioRaiseVolume и др.) держит sway (system/sway.conf): привязка сообщает
о нажатии лаунчеру действием D-Bus volume ('up' | 'down' | 'mute'), лаунчер меняет громкость (actions.volume, wpctl)
и показывает плашку (osd.py). Лаунчер не запущен — привязка меняет громкость сама (wpctl), без плашки.
Кнопки громкости из Настроек → Кнопки, которые доходят до лаунчера (+, −, m), показывают ту же плашку.

Без GTK: процесс плашки отдельный (GTK3 + gtk-layer-shell), лаунчер на GTK4 и держит его открытым, пишет в stdin.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading

log = logging.getLogger(__name__)


class Osd:
    """Процесс плашки громкости: запускается при первом нажатии и живёт вместе с лаунчером."""
    proc: subprocess.Popen | None = None
    lock = threading.Lock()

    @classmethod
    def show(cls, res: dict) -> None:
        msg = {"error": res.get("error") or "?"} if not res.get("ok") else \
            {"level": res.get("level", 0), "muted": bool(res.get("muted"))}
        line = (json.dumps(msg, ensure_ascii=False) + "\n").encode()
        with cls.lock:
            for _ in range(2):
                if cls.proc is None or cls.proc.poll() is not None:
                    try:
                        cls.proc = subprocess.Popen([sys.executable, "-P", "-m", "slimhub.outputs", "osd"],
                                                    env=os.environ.copy(), stdin=subprocess.PIPE)
                    except OSError as e:
                        log.warning("плашка громкости: %s", e)
                        cls.proc = None
                        return
                try:
                    cls.proc.stdin.write(line)
                    cls.proc.stdin.flush()
                    return
                except (BrokenPipeError, OSError, ValueError):
                    cls.proc = None


def change(action: str) -> dict:
    """Изменить громкость и показать плашку. Вызывается не из главного цикла (wpctl может думать)."""
    from slimhub import actions
    res = actions.volume(action)
    Osd.show(res)
    return res


def change_async(action: str) -> None:
    threading.Thread(target=change, args=(action,), daemon=True).start()
