"""Когда показывать экранную клавиатуру. Без GTK и Wayland — проверяется тестами.

Режимы (настройка osk в settings.json, меняется в лаунчере):
  auto   — показывать, пока не замечена физическая клавиатура;
  always — показывать всегда, физическая клавиатура работает параллельно;
  off    — не показывать и не перехватывать клавиши.

Почему не «есть ли клавиатура в системе»: пульты, аэромыши, USB-приёмники и HDMI-CEC система видит
как клавиатуры, часто с полным набором клавиш. Поэтому смотрим на поведение: нажата буквенная клавиша
в поле ввода — значит, человек печатает на настоящей клавиатуре. После этого клавиатура сама не
появляется, пока не истечёт physical_timeout или не изменится список устройств ввода (клавиатуру
отключили). Цифры и стрелки бывают на пульте, поэтому они не считаются.
"""
from __future__ import annotations

import time

MODES = ("auto", "always", "off")

# Коды evdev (linux/input-event-codes.h)
KEY_ESC, KEY_BACKSPACE, KEY_TAB, KEY_ENTER, KEY_SPACE = 1, 14, 15, 28, 57
KEY_UP, KEY_LEFT, KEY_RIGHT, KEY_DOWN = 103, 105, 106, 108
KEY_KPENTER, KEY_COMPOSE, KEY_MENU, KEY_BACK, KEY_EXIT, KEY_OK, KEY_SELECT = 96, 127, 139, 158, 174, 352, 353

# Буквы и знаки основной части клавиатуры: такого нет на пультах.
TYPING_KEYS = frozenset(
    list(range(16, 28))      # q … ]
    + list(range(30, 42))    # a … `
    + [43]                   # \
    + list(range(44, 54))    # z … /
    + [KEY_SPACE, 86]        # пробел, <> на европейских клавиатурах
)
DIGIT_KEYS = frozenset(range(2, 12))   # 1 … 0: есть и на пультах
ARROWS = {KEY_UP: "up", KEY_DOWN: "down", KEY_LEFT: "left", KEY_RIGHT: "right"}
OK_KEYS = frozenset({KEY_ENTER, KEY_KPENTER, KEY_OK, KEY_SELECT})
BACK_KEYS = frozenset({KEY_ESC, KEY_BACK, KEY_EXIT})
MENU_KEYS = frozenset({KEY_COMPOSE, KEY_MENU})


class Policy:
    def __init__(self, mode: str = "auto", physical_timeout: float = 1800, clock=time.monotonic):
        self.mode = mode if mode in MODES else "auto"
        self.physical_timeout = physical_timeout
        self.clock = clock
        self._physical_at: float | None = None

    def set_mode(self, mode: str) -> None:
        self.mode = mode if mode in MODES else "auto"

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    def physical_typed(self) -> None:
        self._physical_at = self.clock()

    def devices_changed(self) -> None:
        self._physical_at = None

    @property
    def physical_recent(self) -> bool:
        if self._physical_at is None:
            return False
        if self.physical_timeout and self.clock() - self._physical_at > self.physical_timeout:
            self._physical_at = None
            return False
        return True

    def show_on_focus(self) -> bool:
        """Показать клавиатуру, когда фокус пришёл в поле ввода."""
        if self.mode == "always":
            return True
        if self.mode == "off":
            return False
        return not self.physical_recent

    def hide_on_typing(self) -> bool:
        """Прятать ли клавиатуру при наборе на физической."""
        return self.mode == "auto"


class Controller:
    """Состояние экранной клавиатуры и реакция на клавиши, пока поле ввода активно.

    hidden  — не видна; клавиши идут программе (Enter после «Назад» или Menu открывает снова);
    passive — видна, но выделения нет: любая стрелка или OK переводит выделение на клавиатуру;
    active  — выделена клавиша: стрелки ходят по клавиатуре, OK нажимает.
    Прячет клавиатуру только «Назад» (и набор на физической клавиатуре в режиме auto); если стрелка увела
    фокус из полей ввода совсем, клавиатура исчезает сама вместе с полем.

    Методы возвращают действие для окна: (что сделать, клавишу передать программе?).
    """

    def __init__(self, policy: Policy):
        self.policy = policy
        self.state = "hidden"
        self.field_active = False
        self.dismissed = False      # спрятана человеком в этом поле

    # Результат: dict с ключами view (hidden|passive|active|None — не менять), forward (bool), act (str|None)
    @staticmethod
    def _r(view=None, forward=False, act=None, arrow=None):
        return {"view": view, "forward": forward, "act": act, "arrow": arrow}

    def focus_in(self) -> dict:
        self.field_active = True
        self.dismissed = False
        if self.policy.show_on_focus():
            self.state = "passive"
        else:
            self.state = "hidden"
        return self._r(view=self.state)

    def focus_out(self) -> dict:
        self.field_active = False
        self.dismissed = False
        self.state = "hidden"
        return self._r(view="hidden")

    def dismiss(self) -> dict:
        self.dismissed = True
        self.state = "hidden"
        return self._r(view="hidden")

    def open(self, active: bool = True) -> dict:
        self.dismissed = False
        self.state = "active" if active else "passive"
        return self._r(view=self.state)

    def key(self, key: int) -> dict:
        """Нажатие клавиши во время захвата (поле ввода активно)."""
        st = self.state
        if not self.field_active:
            # Поля ввода нет (захват клавиатуры мог остаться от прошлого поля): клавиша — программе,
            # а OK и Menu не должны открывать клавиатуру «на ровном месте».
            return self._r(forward=True)
        if key in TYPING_KEYS:
            # Печать на настоящей клавиатуре: символ уходит в поле, экранная прячется (в auto).
            self.policy.physical_typed()
            if st != "hidden" and self.policy.hide_on_typing():
                self.state = "hidden"
                return self._r(view="hidden", forward=True)
            return self._r(forward=True)
        if key in MENU_KEYS:
            # Menu только показывает клавиатуру; спрятать её можно только кнопкой «Назад»
            return self.open(active=True) if st == "hidden" else self._r(forward=True)
        if st == "hidden":
            if key in OK_KEYS and self.dismissed and self.policy.enabled and not self.policy.physical_recent:
                return self.open(active=True)
            return self._r(forward=True)
        if key in BACK_KEYS:
            return self.dismiss()
        if st == "passive":
            if key in OK_KEYS:
                self.state = "active"
                return self._r(view="active")
            if key in ARROWS:              # стрелки сразу наводятся на буквы, клавиатуру они не прячут
                self.state = "active"
                return self._r(view="active", arrow=ARROWS[key])
            return self._r(forward=True)
        # active
        if key in ARROWS:
            return self._r(arrow=ARROWS[key])
        if key in OK_KEYS:
            return self._r(act="press")
        return self._r(forward=True)
