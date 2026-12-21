"""Раскладки экранной клавиатуры и навигация по ним стрелками. Без GTK — проверяется тестами.

Ряды и подписи повторяют экранную клавиатуру артефакта «ТВ-лаунчер медиасервера»: цифры и «⌫»,
два ряда букв, «⇧» с третьим рядом, нижний ряд со сменой слоя и языка, пробелом и «Готово».
Отличие: своей строки ввода и заголовка нет, каждая клавиша сразу печатает в поле программы, поэтому
в нижнем ряду есть «←» и «→» для курсора, а крайняя левая клавиша нижнего ряда скрывает клавиатуру.
"""
from __future__ import annotations

from dataclasses import dataclass

ABC = {
    "ru": ("йцукенгшщзхъ", "фывапролджэ", "ячсмитьбюё"),
    "en": ("qwertyuiop", "asdfghjkl", "zxcvbnm"),
    "de": ("qwertzuiopü", "asdfghjklöä", "yxcvbnmß"),
}
SYM = ("@#$%&*-+=/", "()[]{}<>\\|", "!?,:;'\"_~^")
LANGS = tuple(ABC)

NUMERIC = ("digits", "number", "phone", "pin")


@dataclass(frozen=True)
class Key:
    label: str
    action: str            # text | back | enter | done | shift | layer | lang | left | right | space | close
    value: str = ""        # для text — что вставить
    width: float = 1.0
    kind: str = ""         # "" | fn (служебная) | go (главная) | on (включённый «⇧»)
    aria: str = ""


def _txt(c: str, width: float = 1.0) -> Key:
    return Key(c, "text", c, width)


def enabled(value, default) -> list[str]:
    """Включённые раскладки: список из настроек лаунчера (kbLayouts) в порядке LANGS; неверное или пустое
    значение — default (config.json → osk.layouts), а если и он пуст — все языки."""
    def clean(v):
        return [l for l in LANGS if isinstance(v, (list, tuple)) and l in v]
    return clean(value) or clean(default) or list(LANGS)


def build(lang: str, layer: str = "abc", shift: str = "off", purpose: str = "normal",
          multiline: bool = False, labels: dict | None = None, multilang: bool = True) -> list[list[Key]]:
    """Ряды клавиш. shift: off | once | lock. labels — подписи на языке интерфейса.
    multilang=False (включена одна раскладка) — кнопки смены языка нет."""
    lb = {"space": "space", "done": "Done", "enter": "⏎", "abc": "ABC", "sym": "123"}
    lb.update(labels or {})
    back = Key("⌫", "back", width=1.6, kind="fn", aria="backspace")
    go = Key(lb["enter"], "enter", width=2, kind="go", aria="enter") if multiline else \
        Key(lb["done"], "done", width=2, kind="go", aria="done")
    left = Key("←", "left", kind="fn", aria="left")
    right = Key("→", "right", kind="fn", aria="right")
    close = Key("⌄", "close", kind="fn", aria="hide")      # скрыть клавиатуру (как «Назад»)

    if purpose in NUMERIC:
        extra = {"number": ("-", "."), "phone": ("+", "#")}.get(purpose, ("", ""))
        if extra[0]:
            last = [close, _txt(extra[0]), _txt("0"), _txt(extra[1]), Key(go.label, go.action, width=1, kind="go", aria=go.aria)]
        else:
            last = [close, _txt("0"), Key(go.label, go.action, width=2, kind="go", aria=go.aria)]
        return [
            [_txt("1"), _txt("2"), _txt("3"), Key("⌫", "back", kind="fn", aria="backspace")],
            [_txt("4"), _txt("5"), _txt("6"), left],
            [_txt("7"), _txt("8"), _txt("9"), right],
            last,
        ]

    sym = layer == "sym"
    up = shift != "off" and not sym
    src = SYM if sym else ABC.get(lang, ABC["en"])

    def ch(c: str) -> Key:
        t = c.upper() if up and c != "ß" else c
        return _txt(t)

    r0 = [_txt(c) for c in "1234567890"] + [back]
    r1 = [ch(c) for c in src[0]]
    r2 = [ch(c) for c in src[1]]
    if sym:
        r3 = [Key("€", "text", "€", 1.5, "fn")] + [ch(c) for c in src[2]]
    else:
        r3 = [Key("⇪" if shift == "lock" else "⇧", "shift", width=1.5, kind="fn on" if shift != "off" else "fn",
                  aria="shift-lock" if shift == "lock" else "shift")] + [ch(c) for c in src[2]]
    # Знак у пробела — только где он нужен часто: «/» в адресе, «@» в почте (остальные — в слое «123»)
    mid = {"url": [_txt("/")], "email": [_txt("@")]}.get(purpose, [])
    r4 = [
        close,
        Key(lb["abc"] if sym else lb["sym"], "layer", width=1.4, kind="fn"),
        *([Key(lang.upper(), "lang", width=1.2, kind="fn", aria="lang")] if multilang else []),
        *mid,
        Key(lb["space"], "space", " ", 4.4 - len(mid), "fn", "space"),
        _txt("."),
        left, right,
        go,
    ]
    return [r0, r1, r2, r3, r4]


# ---------------------------------------------------------------- навигация
def centers(rows: list[list[Key]]) -> list[list[float]]:
    """Середины клавиш по горизонтали в долях ширины ряда (ряды растянуты на всю ширину)."""
    out = []
    for row in rows:
        total = sum(k.width for k in row) or 1
        x, cs = 0.0, []
        for k in row:
            cs.append((x + k.width / 2) / total)
            x += k.width
        out.append(cs)
    return out


def move(rows: list[list[Key]], pos: tuple[int, int], direction: str) -> tuple[int, int]:
    """Следующая клавиша по стрелке. На краю остаётся на месте (как в артефакте)."""
    r, c = pos
    if not rows:
        return pos
    r = max(0, min(r, len(rows) - 1))
    c = max(0, min(c, len(rows[r]) - 1))
    if direction == "left":
        return (r, c - 1) if c > 0 else (r, c)
    if direction == "right":
        return (r, c + 1) if c < len(rows[r]) - 1 else (r, c)
    nr = r - 1 if direction == "up" else r + 1
    if nr < 0 or nr >= len(rows):
        return (r, c)
    cs = centers(rows)
    x = cs[r][c]
    # Клавиша соседнего ряда, под которой середина текущей (широкие клавиши — пробел, «Готово»),
    # иначе ближайшая по середине.
    total = sum(k.width for k in rows[nr]) or 1
    left = 0.0
    for i, k in enumerate(rows[nr]):
        right = left + k.width / total
        if left <= x < right:
            return (nr, i)
        left = right
    best = min(range(len(rows[nr])), key=lambda i: (abs(cs[nr][i] - x), i))
    return (nr, best)


def clamp(rows: list[list[Key]], pos: tuple[int, int]) -> tuple[int, int]:
    """Та же позиция после смены раскладки (у рядов разная длина) — ближайшая по горизонтали."""
    r, c = pos
    r = max(0, min(r, len(rows) - 1))
    return (r, max(0, min(c, len(rows[r]) - 1)))


def find(rows: list[list[Key]], action: str) -> tuple[int, int] | None:
    for r, row in enumerate(rows):
        for c, k in enumerate(row):
            if k.action == action:
                return (r, c)
    return None


def next_lang(current: str, langs: list[str] | tuple[str, ...]) -> str:
    langs = [l for l in langs if l in ABC] or list(LANGS)
    if current not in langs:
        return langs[0]
    return langs[(langs.index(current) + 1) % len(langs)]
