"""Метод ввода для sway: zwp_input_method_v2 + захват клавиатуры + zwp_virtual_keyboard_v1.

Как это работает:
  · программа с фокусом в поле ввода (GTK, Firefox, Chromium с --enable-wayland-ime, Qt) сообщает
    композитору об этом через text-input-v3; композитор пересылает нам activate/deactivate, тип поля
    (пароль, адрес, число) и текст вокруг курсора;
  · текст экранной клавиатуры уходит в поле запросом commit_string — любые символы (кириллица,
    умлауты) независимо от раскладки xkb;
  · служебные клавиши (Backspace, Enter, стрелки) — нажатия виртуальной клавиатуры;
  · пока активно поле, клавиатура захвачена (grab_keyboard): клавиши пульта и физической клавиатуры
    приходят сначала сюда. Что не нужно экранной клавиатуре, сразу пересылается программе через
    виртуальную клавиатуру с той же раскладкой. Привязки sway (Home, Win) композитор обрабатывает
    раньше захвата, они работают как обычно.

Описания протоколов: input-method-unstable-v2 и virtual-keyboard-unstable-v1 из wlroots/sway.
"""
from __future__ import annotations

import logging
import os
import tempfile
import time
from dataclasses import dataclass

from .wire import WL_SEAT, Connection, Interface, WaylandError, bind, get_globals

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- интерфейсы
ZWP_INPUT_METHOD_KEYBOARD_GRAB_V2 = Interface(
    "zwp_input_method_keyboard_grab_v2", 1,
    requests=(("release", "", None),),
    events=(("keymap", "uhu"), ("key", "uuuu"), ("modifiers", "uuuuu"), ("repeat_info", "ii")),
)
ZWP_INPUT_POPUP_SURFACE_V2 = Interface(
    "zwp_input_popup_surface_v2", 1,
    requests=(("destroy", "", None),),
    events=(("text_input_rectangle", "iiii"),),
)
ZWP_INPUT_METHOD_V2 = Interface(
    "zwp_input_method_v2", 1,
    requests=(
        ("commit_string", "s", None),
        ("set_preedit_string", "sii", None),
        ("delete_surrounding_text", "uu", None),
        ("commit", "u", None),
        ("get_input_popup_surface", "no", ZWP_INPUT_POPUP_SURFACE_V2),
        ("grab_keyboard", "n", ZWP_INPUT_METHOD_KEYBOARD_GRAB_V2),
        ("destroy", "", None),
    ),
    events=(
        ("activate", ""),
        ("deactivate", ""),
        ("surrounding_text", "suu"),
        ("text_change_cause", "u"),
        ("content_type", "uu"),
        ("done", ""),
        ("unavailable", ""),
    ),
)
ZWP_INPUT_METHOD_MANAGER_V2 = Interface(
    "zwp_input_method_manager_v2", 1,
    requests=(("get_input_method", "on", ZWP_INPUT_METHOD_V2), ("destroy", "", None)),
)
ZWP_VIRTUAL_KEYBOARD_V1 = Interface(
    "zwp_virtual_keyboard_v1", 1,
    requests=(("keymap", "uhu", None), ("key", "uuu", None), ("modifiers", "uuuu", None), ("destroy", "", None)),
)
ZWP_VIRTUAL_KEYBOARD_MANAGER_V1 = Interface(
    "zwp_virtual_keyboard_manager_v1", 1,
    requests=(("create_virtual_keyboard", "on", ZWP_VIRTUAL_KEYBOARD_V1),),
)

KEYMAP_FORMAT_XKB_V1 = 1
STALE_KEY_S = 3.0      # дольше клавишу без отпускания не ждём при снятии захвата

# Назначение поля (text-input-v3, content_purpose)
PURPOSE = {
    0: "normal", 1: "alpha", 2: "digits", 3: "number", 4: "phone", 5: "url", 6: "email", 7: "name",
    8: "password", 9: "pin", 10: "date", 11: "time", 12: "datetime", 13: "terminal",
}
HINT_UPPERCASE = 0x10
HINT_HIDDEN_TEXT = 0x40
HINT_SENSITIVE = 0x80
HINT_MULTILINE = 0x200

# Раскладка для виртуальной клавиатуры, пока сервер не прислал раскладку настоящей (нужна только для
# служебных клавиш: Backspace, Enter, Tab, стрелки — их коды одинаковы во всех раскладках).
FALLBACK_KEYMAP = """xkb_keymap {
  xkb_keycodes { include "evdev+aliases(qwerty)" };
  xkb_types { include "complete" };
  xkb_compat { include "complete" };
  xkb_symbols { include "pc+us+inet(evdev)" };
};
"""


@dataclass
class FieldState:
    active: bool = False
    purpose: str = "normal"
    hints: int = 0
    text: str | None = None     # текст вокруг курсора, если программа его сообщает
    cursor: int = 0             # позиция курсора в байтах UTF-8 внутри text
    fresh: bool = False         # в этой пачке был activate: фокус только что пришёл в поле

    @property
    def locked(self) -> bool:
        """Поле slimhub, на котором ещё не нажали OK (метка web/inputgate.js): клавиатура его не замечает."""
        return self.hints & ~(HINT_HIDDEN_TEXT | HINT_SENSITIVE) == HINT_UPPERCASE

    @property
    def secret(self) -> bool:
        return self.purpose in ("password", "pin") or bool(self.hints & HINT_HIDDEN_TEXT)

    @property
    def multiline(self) -> bool:
        return bool(self.hints & HINT_MULTILINE)


class Listener:
    """Обратные вызовы движка. Всё вызывается из основного цикла."""

    def on_field(self, field: FieldState) -> None: ...
    def on_key(self, key: int, pressed: bool) -> bool:  # True — клавиша обработана, программе не отдавать
        return False
    def on_unavailable(self) -> None: ...
    def on_repeat_info(self, rate: int, delay: int) -> None: ...


def _now_ms() -> int:
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


class InputMethod:
    def __init__(self, listener: Listener, conn: Connection | None = None):
        self.listener = listener
        self.conn = conn or Connection()
        reg, globs = get_globals(self.conn)
        missing = [i.name for i in (ZWP_INPUT_METHOD_MANAGER_V2, ZWP_VIRTUAL_KEYBOARD_MANAGER_V1, WL_SEAT)
                   if i.name not in globs]
        if missing:
            raise WaylandError("композитор не поддерживает: " + ", ".join(missing))
        self.seat = bind(self.conn, reg, globs, WL_SEAT, 1)
        self.seat.on("capabilities", lambda caps: None).on("name", lambda name: None)
        self.im_manager = bind(self.conn, reg, globs, ZWP_INPUT_METHOD_MANAGER_V2)
        self.vk_manager = bind(self.conn, reg, globs, ZWP_VIRTUAL_KEYBOARD_MANAGER_V1)
        self.im = self.im_manager("get_input_method", self.seat, None)
        self.vk = self.vk_manager("create_virtual_keyboard", self.seat, None)

        self.field = FieldState()
        self._pending = FieldState()
        self.serial = 0
        self.available = True

        self.grab = None
        self._release_pending = False
        self._consumed: set[int] = set()      # нажаты и обработаны нами: отпускание тоже не пересылаем
        self._consumed_t: dict[int, float] = {}   # когда нажата (для залипших записей)
        self._forwarded: set[int] = set()     # нажаты и переданы программе
        self._vk_keymap = False
        self._mods = (0, 0, 0, 0)             # depressed, latched, locked, group

        self.im.on("activate", self._on_activate)
        self.im.on("deactivate", self._on_deactivate)
        self.im.on("surrounding_text", self._on_surrounding)
        self.im.on("text_change_cause", lambda cause: None)
        self.im.on("content_type", self._on_content_type)
        self.im.on("done", self._on_done)
        self.im.on("unavailable", self._on_unavailable)
        self.conn.roundtrip()

    # ---------------------------------------------------------------- события метода ввода
    def _on_activate(self):
        # activate сбрасывает состояние поля (протокол): тип и текст придут заново
        self._pending = FieldState(active=True, fresh=True)

    def _on_deactivate(self):
        self._pending = FieldState(active=False)

    def _on_surrounding(self, text, cursor, anchor):
        self._pending.text = text
        self._pending.cursor = cursor

    def _on_content_type(self, hint, purpose):
        self._pending.hints = hint
        self._pending.purpose = PURPOSE.get(purpose, "normal")

    def _on_done(self):
        self.serial += 1
        p = self._pending
        self.field = FieldState(p.active, p.purpose, p.hints, p.text, p.cursor, p.fresh)
        p.fresh = False
        self.listener.on_field(self.field)

    def _on_unavailable(self):
        # Уже работает другой метод ввода (например, fcitx). Объект больше не пригоден.
        self.available = False
        log.warning("метод ввода недоступен: в сеансе уже работает другой")
        self.listener.on_unavailable()

    # ---------------------------------------------------------------- захват клавиатуры
    @property
    def grabbed(self) -> bool:
        return self.grab is not None and not self._release_pending

    def grab_keyboard(self) -> None:
        if not self.available:
            return
        if self.grab is not None:
            self._release_pending = False
            return
        g = self.im("grab_keyboard", None)
        g.on("keymap", self._on_keymap)
        g.on("key", self._on_key)
        g.on("modifiers", self._on_modifiers)
        g.on("repeat_info", lambda rate, delay: self.listener.on_repeat_info(rate, delay))
        self.grab = g
        self._release_pending = False

    def release_keyboard(self) -> None:
        """Отпустить захват. Если сейчас держится обработанная нами клавиша — после её отпускания,
        иначе программа получила бы «отпускание» без нажатия."""
        if self.grab is None:
            return
        # Отпускание «нашей» клавиши могло не прийти (фокус ушёл, привязка sway забрала клавишу): такая запись
        # залипает навсегда, а захват с ней не снимается — клавиатура потом появляется без поля ввода.
        now = time.monotonic()
        for key in [k for k in self._consumed if now - self._consumed_t.get(k, 0) > STALE_KEY_S]:
            self._consumed.discard(key)
            self._consumed_t.pop(key, None)
        if self._consumed:
            self._release_pending = True
            return
        self._do_release()

    def _do_release(self):
        g, self.grab = self.grab, None
        self._release_pending = False
        if g is not None and g.alive:
            g("release")
            self.conn.forget(g)
        # Отпустить у программы всё, что ещё числится нажатым через виртуальную клавиатуру.
        for key in list(self._forwarded):
            self.vk("key", _now_ms(), key, 0)
        self._forwarded.clear()

    def _on_keymap(self, fmt, fd, size):
        try:
            self.vk("keymap", fmt, fd, size)
            self._vk_keymap = True
        finally:
            os.close(fd)

    def _on_modifiers(self, serial, depressed, latched, locked, group):
        self._mods = (depressed, latched, locked, group)
        if self._vk_keymap:
            self.vk("modifiers", depressed, latched, locked, group)

    def _on_key(self, serial, t, key, state):
        pressed = state == 1
        if pressed:
            if key in self._forwarded or key in self._consumed:
                return  # повтор от сервера (не должен приходить) — игнорируем
            if self.listener.on_key(key, True):
                self._consumed.add(key)
                self._consumed_t[key] = time.monotonic()
            else:
                self._forward(t, key, 1)
                self._forwarded.add(key)
        else:
            if key in self._consumed:
                self._consumed.discard(key)
                self._consumed_t.pop(key, None)
                self.listener.on_key(key, False)
            else:
                # В том числе клавиши, нажатые до захвата: программа должна получить отпускание,
                # иначе у неё «залипнет» клавиша и пойдёт автоповтор.
                self._forward(t, key, 0)
                self._forwarded.discard(key)
            if self._release_pending and not self._consumed:
                self._do_release()

    def _forward(self, t, key, state):
        if not self._vk_keymap:
            self._ensure_keymap()
        self.vk("key", t, key, state)

    # ---------------------------------------------------------------- вывод
    def _ensure_keymap(self):
        if self._vk_keymap:
            return
        data = FALLBACK_KEYMAP.encode() + b"\0"
        with tempfile.TemporaryFile() as f:
            f.write(data)
            f.flush()
            self.vk("keymap", KEYMAP_FORMAT_XKB_V1, f.fileno(), len(data))
        self._vk_keymap = True

    def commit_text(self, text: str) -> None:
        if not text or not self.field.active or not self.available:
            return
        self.im("commit_string", text)
        self.im("commit", self.serial)

    def tap(self, key: int) -> None:
        """Нажать и отпустить служебную клавишу (коды evdev) — без модификаторов."""
        if not self.available:
            return
        self._ensure_keymap()
        dep, lat, lock, grp = self._mods
        self.vk("modifiers", 0, 0, lock, grp)
        self.vk("key", _now_ms(), key, 1)
        self.vk("key", _now_ms(), key, 0)
        if dep or lat:
            self.vk("modifiers", dep, lat, lock, grp)

    # ---------------------------------------------------------------- цикл
    def fileno(self) -> int:
        return self.conn.fileno()

    def dispatch(self) -> bool:
        ok = self.conn.dispatch(block=False)
        self.conn.flush()
        return ok
