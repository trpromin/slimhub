"""Раскладки физической клавиатуры (Настройки → Пульт и ввод → «Физическая клавиатура»): XKB в sway.

Список раскладок — все, что есть в Ubuntu: файл правил xkb-data (/usr/share/X11/xkb/rules/evdev.lst), раскладки
и их варианты. Названия переводятся каталогом xkeyboard-config (языковые пакеты Ubuntu), без него — по-английски.

Выбор применяется сразу (swaymsg input type:keyboard …) и сохраняется:
  ~/.config/slimhub/keyboard.json          — выбор лаунчера (раскладки по порядку и сочетания переключения: до двух,
                                             по умолчанию Alt+Shift и Win+Пробел; старый файл с одной строкой читается)
  ~/.config/slimhub/sway-keyboard.conf     — то же для sway; его подключает /etc/slimhub/sway.conf (include),
                                             поэтому раскладки действуют и после перезагрузки, ещё до лаунчера.
Строки input … xkb_layout в ~/.config/sway/config идут после include и перекрывают выбор лаунчера.

Экранная клавиатура (slimhub-osk) от этого не зависит: у неё свои раскладки (kbLayouts в settings.json).

  catalog(lang)          — раскладки с вариантами и сочетания переключения
  state()                — выбранные раскладки, сочетание, раскладки, действующие в sway сейчас
  apply(layouts, switch) — проверить, применить и сохранить
"""
from __future__ import annotations

import gettext
import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from slimhub import config, i18n

log = logging.getLogger(__name__)

RULES_DIR = Path("/usr/share/X11/xkb/rules")
RULES_FILES = ("evdev.lst", "base.lst")
MAX_LAYOUTS = 4            # XKB: не больше четырёх групп
CODE_RE = re.compile(r"^[A-Za-z0-9_\-()]{1,48}$")
# Сочетания переключения раскладок, которые предлагает лаунчер (в таком порядке, если есть в xkb-data)
SWITCH_OPTIONS = ("grp:alt_shift_toggle", "grp:win_space_toggle", "grp:ctrl_shift_toggle", "grp:alt_space_toggle",
                  "grp:caps_toggle", "grp:ctrl_space_toggle", "grp:menu_toggle", "grp:shifts_toggle")
MAX_SWITCH = 2             # одновременно можно включить до двух сочетаний
DEFAULT_SWITCH = ("grp:alt_shift_toggle", "grp:win_space_toggle")   # по умолчанию включены оба
# Раскладки без латиницы (по умолчанию). Варианты с «latin» в имени — латинские. Только для предупреждения.
NON_LATIN = {"ru", "ua", "by", "bg", "mk", "rs", "gr", "il", "ara", "ir", "af", "iq", "sy", "th", "ge", "am", "kz",
             "kg", "mn", "tj", "in", "bd", "lk", "np", "bt", "mm", "la", "kh", "et", "pk", "mv", "jp(kana)", "eg",
             "ma", "dz", "uz(cyrillic)", "tm(cyrillic)", "cn(tib)", "cn(ug)"}

FILE_HEADER = ("# Создано лаунчером Slimhub (Настройки → Пульт и ввод → «Физическая клавиатура»).\n"
               "# Не правьте вручную: файл перезаписывается при смене раскладок в лаунчере.\n")


def keyboard_json() -> Path:
    return config.config_dir() / "keyboard.json"


def sway_conf() -> Path:
    return config.config_dir() / "sway-keyboard.conf"


# ---------- файл правил ----------
def parse_lst(text: str) -> dict:
    """evdev.lst → {layouts: {код: описание}, variants: {раскладка: [(код, описание)]}, options: {код: описание}}."""
    layouts: dict[str, str] = {}
    variants: dict[str, list[tuple[str, str]]] = {}
    options: dict[str, str] = {}
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("!"):
            section = line[1:].strip()
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        code, desc = parts[0], parts[1].strip()
        if section == "layout":
            layouts[code] = desc
        elif section == "variant":
            lay, sep, d = desc.partition(":")
            if sep:
                variants.setdefault(lay.strip(), []).append((code, d.strip()))
        elif section == "option":
            options[code] = desc
    return {"layouts": layouts, "variants": variants, "options": options}


_rules_cache: dict | None = None


def rules() -> dict | None:
    """Разобранный файл правил (кэшируется). Нет xkb-data — None."""
    global _rules_cache
    if _rules_cache is not None:
        return _rules_cache
    for name in RULES_FILES:
        p = RULES_DIR / name
        try:
            data = parse_lst(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if data["layouts"]:
            _rules_cache = data
            return data
    return None


def _translator(lang: str):
    """Перевод названий из каталога xkeyboard-config; для английского и без каталога — как есть."""
    if lang == "en":
        return lambda s: s
    try:
        tr = gettext.translation("xkeyboard-config", languages=[lang], fallback=True)
    except Exception:  # noqa: BLE001
        return lambda s: s
    return tr.gettext


def is_latin(layout: str, variant: str = "") -> bool:
    if variant and "latin" in variant.lower():
        return True
    full = f"{layout}({variant})" if variant else layout
    return full not in NON_LATIN and layout not in NON_LATIN


def catalog(lang: str | None = None) -> dict:
    """Все раскладки для окна выбора: [{id, name, en, latin, variants: [{id, name, en, latin}]}], сочетания [{id, name}]."""
    r = rules()
    if r is None:
        return {"ok": False, "code": "no_xkb", "error": i18n.t("kb.err_no_xkb")}
    tr = _translator(lang or i18n.get_language())
    out = []
    for code, desc in r["layouts"].items():
        vs = [{"id": v, "name": tr(d), "en": d, "latin": is_latin(code, v)} for v, d in r["variants"].get(code, [])]
        out.append({"id": code, "name": tr(desc), "en": desc, "latin": is_latin(code), "variants": vs})
    out.sort(key=lambda x: x["name"].casefold())
    sw = [{"id": o, "name": tr(r["options"][o])} for o in SWITCH_OPTIONS if o in r["options"]]
    return {"ok": True, "layouts": out, "switch": sw, "max": MAX_LAYOUTS}


def describe(layout: str, variant: str = "") -> str | None:
    """Английское описание раскладки, как его показывает sway (xkb_layout_names)."""
    r = rules()
    if r is None:
        return None
    if variant:
        for v, d in r["variants"].get(layout, []):
            if v == variant:
                return d
        return None
    return r["layouts"].get(layout)


# ---------- проверка выбора ----------
def default_switch(r: dict | None = None) -> list[str]:
    """Сочетания по умолчанию, какие есть в xkb-data (без xkb-data — оба)."""
    r = r or rules()
    return [o for o in DEFAULT_SWITCH if r is None or o in r["options"]]


def clean_switch(switch, r: dict) -> list[str] | None:
    """Сочетания переключения: список из одного-двух (строка — старый формат), только из SWITCH_OPTIONS, без повторов."""
    if switch in (None, "", []):
        items = default_switch(r)
    elif isinstance(switch, str):
        items = [switch]
    elif isinstance(switch, list):
        items = switch
    else:
        return None
    if not 1 <= len(items) <= MAX_SWITCH or len(set(items)) != len(items):
        return None
    for o in items:
        if not isinstance(o, str) or o not in SWITCH_OPTIONS or o not in r["options"]:
            return None
    return list(items)


def clean(layouts, switch) -> tuple[list[dict], list[str]] | None:
    """Выбор из интерфейса → ([{layout, variant}], [сочетания]). Неизвестная раскладка, повтор или больше четырёх — None."""
    r = rules()
    if r is None or not isinstance(layouts, list) or not 1 <= len(layouts) <= MAX_LAYOUTS:
        return None
    out: list[dict] = []
    seen = set()
    for item in layouts:
        if not isinstance(item, dict):
            return None
        lay, var = item.get("layout"), item.get("variant") or ""
        if not isinstance(lay, str) or not isinstance(var, str) or not CODE_RE.match(lay) or (var and not CODE_RE.match(var)):
            return None
        if lay not in r["layouts"] or (var and var not in {v for v, _ in r["variants"].get(lay, [])}):
            return None
        if (lay, var) in seen:
            return None
        seen.add((lay, var))
        out.append({"layout": lay, "variant": var})
    sw = clean_switch(switch, r)
    if sw is None:
        return None
    return out, sw


def xkb_values(layouts: list[dict], switch: list[str]) -> tuple[str, str, str]:
    """(xkb_layout, xkb_variant, xkb_options) для sway. Одна раскладка — без сочетаний переключения."""
    lay = ",".join(x["layout"] for x in layouts)
    var = ",".join(x["variant"] for x in layouts) if any(x["variant"] for x in layouts) else ""
    opt = ",".join(switch) if len(layouts) > 1 else ""
    return lay, var, opt


def sway_text(layouts: list[dict], switch: list[str]) -> str:
    lay, var, opt = xkb_values(layouts, switch)
    lines = [FILE_HEADER, "input type:keyboard {", f'    xkb_layout "{lay}"', f'    xkb_variant "{var}"',
             f'    xkb_options "{opt}"', "}", ""]
    return "\n".join(lines)


def sway_commands(layouts: list[dict], switch: list[str]) -> str:
    """Команды для swaymsg. Сначала вариант сбрасывается: старые варианты с новыми раскладками не собрались бы."""
    lay, var, opt = xkb_values(layouts, switch)
    pre = "input type:keyboard "
    return "; ".join([pre + 'xkb_variant ""', pre + f'xkb_layout "{lay}"', pre + f'xkb_variant "{var}"',
                      pre + f'xkb_options "{opt}"'])


# ---------- sway ----------
def _sway_ok() -> bool:
    return bool(os.environ.get("SWAYSOCK")) and shutil.which("swaymsg") is not None


def _swaymsg(args: list[str], timeout: float = 5) -> tuple[int, str, str]:
    try:
        p = subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)
    return p.returncode, p.stdout, p.stderr


def active_names() -> list[str] | None:
    """Раскладки, действующие в sway сейчас (английские описания). Нет sway — None."""
    if not _sway_ok():
        return None
    rc, out, _ = _swaymsg(["-t", "get_inputs", "-r"])
    if rc != 0:
        return None
    try:
        inputs = json.loads(out)
    except ValueError:
        return None
    best: list[str] = []
    for dev in inputs if isinstance(inputs, list) else []:
        if dev.get("type") == "keyboard" and isinstance(dev.get("xkb_layout_names"), list):
            names = [str(x) for x in dev["xkb_layout_names"]]
            if len(names) > len(best):
                best = names
    return best


def from_names(names: list[str]) -> list[dict]:
    """Описания из sway → [{layout, variant}] (обратный поиск по файлу правил); нераспознанные пропускаются."""
    r = rules()
    if r is None:
        return []
    index: dict[str, tuple[str, str]] = {}
    for code, desc in r["layouts"].items():
        index.setdefault(desc, (code, ""))
    for lay, vs in r["variants"].items():
        for v, d in vs:
            index.setdefault(d, (lay, v))
    out = []
    for n in names:
        if n in index:
            lay, var = index[n]
            out.append({"layout": lay, "variant": var})
    return out[:MAX_LAYOUTS]


def load_saved() -> dict | None:
    try:
        data = json.loads(keyboard_json().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    ok = clean(data.get("layouts"), data.get("switch"))
    return {"layouts": ok[0], "switch": ok[1]} if ok else None


def state() -> dict:
    """Выбор для окна: сохранённый, без него — то, что действует в sway, иначе us."""
    if rules() is None:
        return {"ok": False, "code": "no_xkb", "error": i18n.t("kb.err_no_xkb")}
    names = active_names()
    saved = load_saved()
    if saved:
        layouts, switch = saved["layouts"], saved["switch"]
    else:
        layouts = from_names(names or []) or [{"layout": "us", "variant": ""}]
        switch = default_switch()
    return {"ok": True, "layouts": layouts, "switch": switch, "active": names, "live": names is not None,
            "noLatin": not any(is_latin(x["layout"], x["variant"]) for x in layouts), "max": MAX_LAYOUTS}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def apply(layouts, switch) -> dict:
    """Применить в sway и сохранить. Если sway собрать раскладку не смог — ничего не сохраняется."""
    if rules() is None:
        return {"ok": False, "code": "no_xkb", "error": i18n.t("kb.err_no_xkb")}
    ok = clean(layouts, switch)
    if ok is None:
        return {"ok": False, "code": "bad_args", "error": i18n.t("kb.err_bad_args")}
    lay, sw = ok
    if _sway_ok():
        rc, out, err = _swaymsg([sway_commands(lay, sw)])
        if rc != 0:
            log.warning("swaymsg xkb: %s", (err or out).strip())
            return {"ok": False, "code": "sway", "error": i18n.t("kb.err_sway", reason=(err or out).strip()[:160] or "?")}
        names = active_names()
        if names is not None and len(names) != len(lay):
            # sway не собрал раскладку и вернулся к стандартной: откатываем на сохранённую
            prev = load_saved()
            if prev:
                _swaymsg([sway_commands(prev["layouts"], prev["switch"])])
            return {"ok": False, "code": "sway", "error": i18n.t("kb.err_sway", reason=", ".join(names) or "?")}
    try:
        _write(keyboard_json(), json.dumps({"layouts": lay, "switch": sw}, ensure_ascii=False, indent=2) + "\n")
        _write(sway_conf(), sway_text(lay, sw))
    except OSError as e:
        return {"ok": False, "code": "save", "error": i18n.t("kb.err_save", reason=str(e)[:160])}
    return state()
