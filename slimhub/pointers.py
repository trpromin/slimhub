"""Указатели (мышь, аэромышь пульта, тачпад): отключение выбранных устройств (Настройки → Кнопки → «Аэромышь»).

Аэромышь пульта — обычное устройство-указатель для системы: по названию её не отличить от проводной мыши, поэтому
пользователь сам выбирает в списке, какие указатели отключить. Выбор хранится в settings.json (`pointerOff` — список
идентификаторов sway вида `1234:5678:Имя_устройства`) и применяется командой sway `input <id> events disabled`:
при каждом сохранении настроек и при запуске лаунчера (после перезапуска sway настройки ввода сбрасываются).
Команда действует и на отключённое сейчас устройство — оно будет выключено при подключении.
"""
from __future__ import annotations

import logging
import re

from slimhub.outputs import sway_json, sway_ok, swaymsg

log = logging.getLogger(__name__)

ID_RE = re.compile(r"^[\w.:+\-]{3,120}$")   # идентификатор уходит в команду sway — только безопасные символы
POINTER_TYPES = ("pointer", "touchpad")


def devices() -> list[dict]:
    """Указатели, которые можно отключить: [{id, name}]. Без устройств, у которых тот же идентификатор есть и у клавиатуры
    (приёмник пульта с общим именем): команда sway действует на идентификатор целиком и отключила бы клавиатуру."""
    inputs = sway_json("get_inputs") if sway_ok() else None
    if not isinstance(inputs, list):
        return []
    kbd = {i.get("identifier") for i in inputs if i.get("type") == "keyboard"}
    out, seen = [], set()
    for i in inputs:
        ident = i.get("identifier") or ""
        if i.get("type") not in POINTER_TYPES or ident in kbd or ident in seen or not ID_RE.match(ident):
            continue
        seen.add(ident)
        out.append({"id": ident, "name": str(i.get("name") or ident)[:80]})
    return out


def off_ids(settings: dict | None) -> list[str]:
    raw = (settings or {}).get("pointerOff")
    return [x for x in dict.fromkeys(raw) if isinstance(x, str) and ID_RE.match(x)] if isinstance(raw, list) else []


def sync(settings: dict | None) -> dict:
    """Применить выбор: отключённые — events disabled, остальные из списка — enabled."""
    if not sway_ok():
        return {"ok": True, "applied": 0}
    off = off_ids(settings)
    n = 0
    for d in devices():
        if d["id"] not in off:
            swaymsg(f"input {d['id']} events enabled")
    for ident in off:
        rc, msg = swaymsg(f"input {ident} events disabled")
        if rc != 0:
            log.warning("swaymsg input %s: %s", ident, msg.strip()[:200])
        else:
            n += 1
    return {"ok": True, "applied": n}
