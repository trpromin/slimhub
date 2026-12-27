"""Указатели (мышь, аэромышь пульта, тачпад): отключение выбранных устройств (Настройки → Пульт и ввод → «Аэромышь»).

Аэромышь пульта — обычное устройство-указатель для системы: по названию её не отличить от проводной мыши, поэтому
пользователь сам выбирает в списке, какие указатели отключить. Выбор хранится в settings.json (`pointerOff` — список
идентификаторов sway вида `1234:5678:Имя_устройства`) и применяется командой sway `input <id> events disabled`:
при каждом сохранении настроек и при запуске лаунчера (после перезапуска sway настройки ввода сбрасываются).
Команда действует и на отключённое сейчас устройство — оно будет выключено при подключении.

Исключение — указатель пульта (у устройства есть «брат»-клавиатура с тем же vid:pid, как у G20S): в режиме аэромыши пульт
отправляет кнопку OK как левую кнопку мыши, а «Назад» как правую, и при `events disabled` они пропадали. Такой указатель
не выключается, а его кнопки привязываются в sway к клавишам: левая — Return, правая — Escape (`bindsym --whole-window
--input-device=… BTN_LEFT exec wtype -k Return`). Курсор при этом может мелькнуть, но кнопки пульта работают как обычно.
"""
from __future__ import annotations

import logging
import re

from slimhub.outputs import sway_json, sway_ok, swaymsg

log = logging.getLogger(__name__)

ID_RE = re.compile(r"^[\w.:+\-]{3,120}$")   # идентификатор уходит в команду sway — только безопасные символы
POINTER_TYPES = ("pointer", "touchpad")
REMOTE_CLICKS = (("BTN_LEFT", "Return"), ("BTN_RIGHT", "Escape"))   # кнопка мыши пульта → клавиша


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


def _vidpid(ident: str) -> str:
    return ":".join(str(ident).split(":")[:2])


def remote_ids(inputs: list | None) -> set[str]:
    """Указатели пульта: у устройства есть клавиатура с тем же vid:pid (приёмник или Bluetooth-пульт с несколькими узлами)."""
    inputs = inputs or []
    kbd = {_vidpid(i.get("identifier") or "") for i in inputs if i.get("type") == "keyboard"}
    return {i["identifier"] for i in inputs
            if i.get("type") in POINTER_TYPES and i.get("identifier") and _vidpid(i["identifier"]) in kbd}


def click_cmds(ident: str, bind: bool) -> list[str]:
    flags = f"--whole-window --input-device={ident}"
    return [f"bindsym {flags} {btn} exec wtype -k {key}" if bind else f"unbindsym {flags} {btn}" for btn, key in REMOTE_CLICKS]


def sync(settings: dict | None) -> dict:
    """Применить выбор: отключённые — events disabled (указатель пульта — events enabled и кнопки → клавиши),
    остальные из списка — enabled."""
    if not sway_ok():
        return {"ok": True, "applied": 0}
    off = off_ids(settings)
    inputs = sway_json("get_inputs")
    remote = remote_ids(inputs if isinstance(inputs, list) else None)
    n = 0
    for d in devices():
        if d["id"] not in off:
            swaymsg(f"input {d['id']} events enabled")
        if d["id"] in remote and d["id"] not in off:
            for c in click_cmds(d["id"], False):
                swaymsg(c)
    for ident in off:
        if ident in remote:
            swaymsg(f"input {ident} events enabled")
            for c in click_cmds(ident, False):
                swaymsg(c)   # прежняя привязка (её может не быть)
            cmds = click_cmds(ident, True)
        else:
            cmds = [f"input {ident} events disabled"]
        ok = True
        for c in cmds:
            rc, msg = swaymsg(c)
            if rc != 0:
                ok = False
                log.warning("swaymsg %s: %s", c, msg.strip()[:200])
        n += ok
    return {"ok": True, "applied": n}
