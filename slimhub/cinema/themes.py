"""Темы оформления Фильмотеки — те же, что в лаунчере (web/app/common.js → THEMES; настройка «theme» в config.json)."""
from __future__ import annotations

DEFAULT = "red"

# acc — акцент; text — светлый акцент для текста и значков; ink — цвет надписей на акцентной заливке;
# on/onBd/onInk — фон, рамка и текст «включённой» кнопки (как в настройках лаунчера), soft — фон плитки значка.
# Значения те же, что в web/app.js и osk/app.py.
THEMES = {
    "red": {"acc": "#C91D28", "text": "#FF6B73", "ink": "#FFFFFF", "on": "#3A1D1D", "onBd": "#8A3333", "onInk": "#FFFFFF",
            "soft": "rgba(201,29,40,.28)"},
    "teal": {"acc": "#5EEAD4", "text": "#5EEAD4", "ink": "#06201C", "on": "#123A35", "onBd": "#2E8F80", "onInk": "#FFFFFF",
             "soft": "rgba(94,234,212,.16)"},
    "blue": {"acc": "#2F6FEB", "text": "#7DB0FF", "ink": "#FFFFFF", "on": "#16254A", "onBd": "#3462B8", "onInk": "#FFFFFF",
             "soft": "rgba(47,111,235,.26)"},
}


def get(name: str | None) -> dict:
    return THEMES.get(name or "", THEMES[DEFAULT])


def rgb(color: str) -> str:
    """'#C91D28' → '201,29,40' (для rgba(var(--acc-rgb), .16) в CSS)."""
    c = color.lstrip("#")
    return ",".join(str(int(c[i:i + 2], 16)) for i in (0, 2, 4))


def css_vars(name: str | None) -> dict:
    """Переменные CSS для окна Фильмотеки."""
    t = get(name)
    return {"--acc": t["acc"], "--acc2": t["text"], "--acc-ink": t["ink"], "--acc-on": t["on"],
            "--acc-on-bd": t["onBd"], "--acc-on-ink": t["onInk"], "--acc-soft": t["soft"], "--acc-rgb": rgb(t["acc"])}
