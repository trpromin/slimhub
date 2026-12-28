"""Настройки HDMI-CEC для службы slimhub-cec (Настройки → Изображение и звук → HDMI-CEC).

Служба работает от root и settings.json пользователя не читает: лаунчер пишет ей отдельный файл из четырёх строк.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

PATH = Path(os.environ.get("SLIMHUB_CEC_PREFS", "/var/lib/slimhub-cec/prefs"))


def render(settings: dict) -> str:
    on = lambda key: int(settings.get(key) is not False)        # переключатели по умолчанию включены
    power = "menu" if settings.get("cecPower") == "menu" else "none"
    return f"REMOTE={on('cecRemote')}\nCONTROL={on('cecControl')}\nINPUT={on('cecInput')}\nPOWER={power}\n"


def sync(settings: dict) -> dict:
    """Записать файл, если изменился. Нет каталога — CEC не установлен, писать некуда."""
    if not PATH.parent.is_dir():
        return {"ok": True}
    text = render(settings or {})
    try:
        if PATH.is_file() and PATH.read_text(encoding="utf-8") == text:
            return {"ok": True}
        tmp = PATH.with_name(PATH.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.chmod(0o644)
        os.replace(tmp, PATH)
    except (OSError, UnicodeError) as e:
        log.warning("настройки HDMI-CEC не записаны: %s", e)
        return {"ok": False, "error": str(e)}
    return {"ok": True}
