"""slimhub-osk — системная экранная клавиатура для sway (запуск: python3 -m slimhub.osk).

Окно — GTK3 с gtk-layer-shell (в Ubuntu 24.04 нет gtk4-layer-shell): слой overlay у нижнего края
экрана, без фокуса клавиатуры, поэтому программа с полем ввода фокус не теряет. Связь с полем —
im.py (input-method-v2), решение «показывать или нет» — policy.py, ряды клавиш — layouts.py.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import hashlib
import html
import json
import logging
import os
import signal
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, Gio, GLib, Gtk, GtkLayerShell  # noqa: E402

try:
    gi.require_foreign("cairo")   # пакет python3-gi-cairo: рисованный значок Shift
    _HAS_CAIRO = True
except ImportError:
    _HAS_CAIRO = False

from .. import APP_ID, config, i18n  # noqa: E402
from . import icons, layouts  # noqa: E402
from .im import FieldState, InputMethod, Listener  # noqa: E402
from .mirror import Mirror  # noqa: E402
from .policy import MODES, Controller, Policy  # noqa: E402
from .wire import WaylandError  # noqa: E402

log = logging.getLogger("slimhub.osk")

KEY_BACKSPACE, KEY_ENTER, KEY_LEFT, KEY_RIGHT = 14, 28, 105, 106

# Темы лаунчера (web/app.js → THEMES): акцент и «включённая» клавиша.
THEMES = {
    "red": {"acc": "#C91D28", "accText": "#FF6B73", "onBg": "#3A1D1D", "onBd": "#8A3333", "onInk": "#FFFFFF"},
    "teal": {"acc": "#5EEAD4", "accText": "#5EEAD4", "onBg": "#123A35", "onBd": "#2E8F80", "onInk": "#FFFFFF"},
    "blue": {"acc": "#2F6FEB", "accText": "#7DB0FF", "onBg": "#16254A", "onBd": "#3462B8", "onInk": "#FFFFFF"},
}


def _add_app_fonts() -> None:
    """Шрифты Inter/Manrope из лаунчера (woff2) — для fontconfig этого процесса."""
    lib = ctypes.util.find_library("fontconfig")
    if not lib:
        return
    try:
        fc = ctypes.CDLL(lib)
        fc.FcConfigAppFontAddDir.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        fc.FcConfigAppFontAddDir(None, str(config.WEB_DIR / "fonts").encode())
    except (OSError, AttributeError) as e:
        log.debug("шрифты не добавлены: %s", e)


def _input_devices_signature() -> str:
    try:
        with open("/proc/bus/input/devices", encoding="utf-8", errors="replace") as f:
            lines = [ln for ln in f if ln.startswith(("N:", "P:", "H:"))]
    except OSError:
        return ""
    return hashlib.sha1("".join(lines).encode()).hexdigest()


def _state_path() -> Path:
    return config.state_dir() / "osk.json"


class OskApp(Listener):
    def __init__(self, args):
        self.args = args
        self.cfg = dict(config.DEFAULT_CONFIG["osk"])
        self.cfg.update(config.load_config().get("osk") or {})
        self.cfg["layouts"] = layouts.enabled(None, self.cfg.get("layouts"))
        self.cfg_layouts = list(self.cfg["layouts"])   # из config.json; настройка лаунчера kbLayouts главнее
        self.settings: dict = {}
        self.lang_ui = "en"
        self.policy = Policy(physical_timeout=float(self.cfg.get("physical_timeout_min") or 0) * 60)
        self.ctl = Controller(self.policy)
        self.field = FieldState()
        self.text = Mirror()
        self.layer = "abc"
        self.shift = "off"
        self.kb_lang = self._load_state().get("lang")
        self.sel: tuple[int, int] | None = None
        self.rows: list[list[layouts.Key]] = []
        self.buttons: dict[tuple[int, int], Gtk.Button] = {}
        self.visible = False
        self._hide_t = 0
        self._rep_t = 0
        self._rep_key = None
        self.repeat = (25, 400)    # знаков в секунду, задержка мс
        self._dev_sig = _input_devices_signature()

        self._load_settings()
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._build_window()
        self._apply_css()
        self.im = InputMethod(self)
        GLib.io_add_watch(self.im.fileno(), GLib.PRIORITY_DEFAULT,
                          GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self._on_wayland)
        GLib.timeout_add_seconds(3, self._check_devices)
        self._watch_settings()
        log.info("экранная клавиатура запущена, режим %s", self.policy.mode)

    # ---------------------------------------------------------------- настройки
    def _load_settings(self):
        s = config.load_settings() or {}
        self.settings = s
        self.policy.set_mode(s.get("osk") if s.get("osk") in MODES else "auto")
        self.lang_ui = i18n.detect(s.get("language") or config.load_config().get("language"))
        self.cfg["layouts"] = layouts.enabled(s.get("kbLayouts"), self.cfg_layouts)
        if self.kb_lang not in self.cfg["layouts"]:
            self.kb_lang = self.lang_ui if self.lang_ui in self.cfg["layouts"] else self.cfg["layouts"][0]

    def _watch_settings(self):
        d = Gio.File.new_for_path(str(config.config_dir()))
        try:
            self._mon = d.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self._mon.connect("changed", self._on_settings_changed)
        except GLib.Error as e:
            log.warning("не слежу за настройками: %s", e.message)

    def _on_settings_changed(self, _mon, f, other, _event):
        names = {f.get_basename() if f else "", other.get_basename() if other else ""}
        if "settings.json" not in names:
            return
        was = self.policy.mode
        self._load_settings()
        self._apply_css()
        self._rebuild()
        if self.policy.mode != was:
            log.info("режим экранной клавиатуры: %s", self.policy.mode)
            if self.policy.mode == "off":
                self._apply(self.ctl.focus_out())
                self.im.release_keyboard()
            elif self.field.active:
                self.im.grab_keyboard()

    def _load_state(self) -> dict:
        try:
            return json.loads(_state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_state(self):
        try:
            p = _state_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"lang": self.kb_lang}), encoding="utf-8")
        except OSError:
            pass

    def t(self, key: str, **kw) -> str:
        return i18n.tr(self.lang_ui, "osk." + key, **kw)

    # ---------------------------------------------------------------- окно
    def _unit(self) -> float:
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        h = mon.get_geometry().height if mon else 720
        try:
            k = min(2.0, max(0.5, float(self.cfg.get("scale") or 1)))
        except (TypeError, ValueError):
            k = 1.0
        return max(h, 360) / 720.0 * k

    def _build_window(self):
        w = Gtk.Window()
        w.set_title("Slimhub OSK")
        GtkLayerShell.init_for_window(w)
        GtkLayerShell.set_namespace(w, "slimhub-osk")
        GtkLayerShell.set_layer(w, GtkLayerShell.Layer.OVERLAY)
        for edge in (GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(w, edge, True)
        if hasattr(GtkLayerShell, "set_keyboard_mode"):
            GtkLayerShell.set_keyboard_mode(w, GtkLayerShell.KeyboardMode.NONE)
        else:
            GtkLayerShell.set_keyboard_interactivity(w, False)
        w.get_style_context().add_class("osk-win")
        w.set_app_paintable(True)
        screen = w.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None:
            w.set_visual(visual)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        panel.get_style_context().add_class("panel")
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        head.get_style_context().add_class("head")
        self.title = Gtk.Label(xalign=0)
        self.title.get_style_context().add_class("title")
        self.mirror = Gtk.Label(xalign=0)
        self.mirror.set_ellipsize(3)  # Pango.EllipsizeMode.END
        self.mirror.set_hexpand(True)
        self.mirror.get_style_context().add_class("mirror")
        close = Gtk.Button(label="✕")
        close.get_style_context().add_class("kk")
        close.get_style_context().add_class("fn")
        close.get_style_context().add_class("close")
        close.set_can_focus(False)
        close.connect("clicked", lambda _b: self._apply(self.ctl.dismiss()))
        head.pack_start(self.title, False, False, 0)
        head.pack_start(self.mirror, True, True, 0)
        head.pack_end(close, False, False, 0)
        self.keys_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.keys_box.get_style_context().add_class("keys")
        self.hint = Gtk.Label()
        self.hint.get_style_context().add_class("hint")
        panel.pack_start(head, False, False, 0)
        panel.pack_start(self.keys_box, True, True, 0)
        panel.pack_start(self.hint, False, False, 0)
        w.add(panel)
        self.win = w
        w.connect("size-allocate", lambda _w, a: self._tell_launcher(a.height) if self.visible else None)

    def _tell_launcher(self, px: int) -> None:
        """Высота клавиатуры → лаунчер (действие D-Bus «osk», доля высоты экрана; 0 — скрыта): окна лаунчера с полем
        ввода поднимаются над клавиатурой и опускаются обратно. Нет лаунчера или D-Bus — ничего не происходит."""
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0) if disp else None
        mh = mon.get_geometry().height if mon else 0
        frac = round(px / mh, 3) if px > 0 and mh > 0 else 0.0
        if frac == getattr(self, "_told", None):
            return
        self._told = frac
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            group = Gio.DBusActionGroup.get(bus, APP_ID, "/" + APP_ID.replace(".", "/").replace("-", "_"))
            group.activate_action("osk", GLib.Variant("d", frac))
        except GLib.Error as e:
            log.debug("лаунчер не оповещён о клавиатуре: %s", e.message)

    def _apply_css(self):
        u = self._unit()
        th = THEMES.get(self.settings.get("theme"), THEMES["red"])
        px = lambda v: f"{max(1, round(v * u))}px"  # noqa: E731
        css = f"""
        .osk-win {{ background: transparent; }}
        .panel {{ background: #000; border-top: 1px solid rgba(255,255,255,.14);
                  border-radius: 0; padding: {px(14)} {px(40)} {px(10)}; }}
        .head {{ margin-bottom: {px(10)}; }}
        .title {{ color: #B4C0CC; font: 500 {px(14)} Inter, sans-serif; margin-right: {px(16)}; min-width: {px(150)}; }}
        .mirror {{ color: #E6EDF3; font: 500 {px(22)} Inter, sans-serif; min-height: {px(44)};
                   padding: 0 {px(16)}; border: 1px solid {th['acc']}; border-radius: {px(12)};
                   background: rgba(255,255,255,.05); margin-right: {px(12)}; }}
        .mirror.empty {{ color: #8B98A7; font-size: {px(16)}; border-color: rgba(255,255,255,.14); }}
        .keys {{ }}
        .row {{ margin-bottom: {px(7)}; }}
        .kk {{ min-height: {px(44)}; min-width: 0; padding: 0; border-radius: {px(12)};
               border: 1px solid rgba(255,255,255,.14); background: #0B0B0B; background-image: none;
               color: #E6EDF3; font: 500 {px(20)} Inter, sans-serif; box-shadow: none; text-shadow: none;
               transition: background 150ms, border-color 150ms; }}
        .kk label {{ color: inherit; }}
        .kk:hover, .kk.sel {{ background: #1C1C1C; border-color: {th['acc']}; }}
        .kk.sel {{ box-shadow: inset 0 0 0 {px(2)} {th['acc']}; }}
        .kk.fn {{ background: #050505; color: #B4C0CC; font-size: {px(16)}; }}
        .kk.fn:hover, .kk.fn.sel {{ background: #1C1C1C; }}
        .kk.on {{ background: {th['onBg']}; border-color: {th['onBd']}; color: {th['onInk']}; }}
        .kk.go {{ background: {th['onBg']}; border-color: {th['onBd']}; color: {th['onInk']}; font-weight: 600; }}
        .kk.go:hover, .kk.go.sel {{ border-color: {th['acc']}; background: {th['onBd']}; }}
        .close {{ min-width: {px(44)}; min-height: {px(44)}; }}
        .hint {{ color: #8B98A7; font: 400 {px(12)} Inter, sans-serif; margin-top: {px(4)}; }}
        .caret {{ color: {th['accText']}; }}
        """
        self.css.load_from_data(css.encode())
        self._u = u

    def _labels(self) -> dict:
        return {"space": self.t("space"), "done": self.t("done"), "enter": "⏎",
                "abc": "АБВ" if self.kb_lang == "ru" else "ABC", "sym": "123"}

    def _rebuild(self):
        rows = layouts.build(self.kb_lang, self.layer, self.shift, self.field.purpose,
                             self.field.multiline, self._labels(), len(self.cfg["layouts"]) > 1)
        self.rows = rows
        for child in self.keys_box.get_children():
            self.keys_box.remove(child)
            child.destroy()
        self.buttons.clear()
        gap = max(1, round(7 * self._u))
        for r, row in enumerate(rows):
            g = Gtk.Grid(column_homogeneous=True, column_spacing=gap)
            g.get_style_context().add_class("row")
            col = 0
            for c, k in enumerate(row):
                b = self._shift_button() if k.action == "shift" else Gtk.Button(label=k.label)
                b.set_can_focus(False)
                b.set_hexpand(True)
                sc = b.get_style_context()
                sc.add_class("kk")
                for cls in k.kind.split():
                    sc.add_class(cls)
                b.connect("clicked", lambda _b, key=k: self._press(key))
                span = max(1, round(k.width * 10))
                g.attach(b, col, 0, span, 1)
                col += span
                self.buttons[(r, c)] = b
            self.keys_box.pack_start(g, False, False, 0)
        self.keys_box.show_all()
        if self.sel is not None:
            self.sel = layouts.clamp(rows, self.sel)
        self._mark_sel()
        self._update_texts()

    def _shift_button(self) -> Gtk.Button:
        """Shift — нарисованная стрелка (icons.py): символ «⇧» в шрифте слишком узкий.
        Без python3-gi-cairo GTK не отдаёт Python контекст рисования — тогда прежний символ."""
        if not _HAS_CAIRO:
            return Gtk.Button(label="⇪" if self.shift == "lock" else "⇧")
        b = Gtk.Button()
        area = Gtk.DrawingArea()
        area.set_size_request(-1, max(1, round(24 * self._u)))

        def draw(widget, cr):
            # Цвет подписи кнопки: у включённого Shift он другой (.kk.on), меняется и при выделении.
            col = widget.get_style_context().get_color(widget.get_state_flags())
            cr.set_source_rgba(col.red, col.green, col.blue, col.alpha)
            icons.draw_shift(cr, widget.get_allocated_width(), widget.get_allocated_height(), self.shift)
            return False

        area.connect("draw", draw)
        b.add(area)
        return b

    def _mark_sel(self):
        for pos, b in self.buttons.items():
            sc = b.get_style_context()
            if pos == self.sel and self.ctl.state == "active":
                sc.add_class("sel")
            else:
                sc.remove_class("sel")

    def _update_texts(self):
        f = self.field
        purpose = f.purpose if f.purpose in ("password", "pin", "url", "email") else (
            "number" if f.purpose in layouts.NUMERIC else "text")
        if f.secret:
            purpose = "password"
        self.title.set_text(self.t("purpose." + purpose))
        sc = self.mirror.get_style_context()
        shown = self.text.show(f.text, f.cursor)
        if shown is None:
            self.mirror.set_text(self.t("direct"))
            sc.add_class("empty")
        else:
            sc.remove_class("empty")
            text, cur = shown
            before, after = text[:cur], text[cur:]
            if f.secret:
                before, after = "•" * len(before), "•" * len(after)
            before = before.split("\n")[-1][-60:]
            after = after.split("\n")[0][:20]
            self.mirror.set_markup(html.escape(before) + '<span foreground="{}">▏</span>'.format(
                THEMES.get(self.settings.get("theme"), THEMES["red"])["accText"]) + html.escape(after))
        self.hint.set_text(self.t("hint.active" if self.ctl.state == "active" else "hint.passive"))

    def _show(self, show: bool):
        if show and not self.visible:
            self._rebuild()
            self.win.show_all()
            self.visible = True
        elif not show and self.visible:
            self.win.hide()
            self.visible = False
            self._tell_launcher(0)

    # ---------------------------------------------------------------- состояние
    def _apply(self, r: dict) -> bool:
        """Выполнить решение контроллера. Возвращает True, если клавишу надо оставить себе."""
        view = r.get("view")
        if view == "hidden":
            self._stop_repeat()
            self._show(False)
        elif view in ("passive", "active"):
            if view == "active" and self.sel is None:
                self.sel = (1, 0) if len(self.rows) > 1 else (0, 0)
            self._show(True)
            self._mark_sel()
            self._update_texts()
        if r.get("arrow"):
            self._move(r["arrow"])
        if r.get("act") == "press" and self.sel is not None:
            r_, c_ = self.sel
            if r_ < len(self.rows) and c_ < len(self.rows[r_]):
                self._press(self.rows[r_][c_])
        return not r.get("forward")

    def _move(self, direction: str):
        if not self.rows:
            return
        self.sel = layouts.move(self.rows, self.sel or (1, 0), direction)
        self._mark_sel()

    def _press(self, k: layouts.Key):
        a = k.action
        f = self.field
        edit = {"text": ("insert", k.value), "space": ("insert", k.value), "back": ("back", ""),
                "left": ("left", ""), "right": ("right", "")}.get(a)
        if edit and f.active:
            self.text.edit(f.text, f.cursor, *edit)
            self._update_texts()
        if a in ("text", "space"):
            self.im.commit_text(k.value)
            if self.shift == "once" and a == "text":
                self.shift = "off"
                self._rebuild()
        elif a == "back":
            self.im.tap(KEY_BACKSPACE)
        elif a == "enter":
            self.im.tap(KEY_ENTER)
        elif a == "done":
            self.im.tap(KEY_ENTER)
            self._apply(self.ctl.dismiss())
        elif a == "left":
            self.im.tap(KEY_LEFT)
        elif a == "right":
            self.im.tap(KEY_RIGHT)
        elif a == "shift":
            self.shift = {"off": "once", "once": "lock", "lock": "off"}[self.shift]
            self._rebuild()
        elif a == "layer":
            self.layer = "abc" if self.layer == "sym" else "sym"
            self.shift = "off"
            self._rebuild()
        elif a == "lang":
            self.kb_lang = layouts.next_lang(self.kb_lang, self.cfg.get("layouts") or layouts.LANGS)
            self.layer, self.shift = "abc", "off"
            self._save_state()
            self._rebuild()

    # ---------------------------------------------------------------- события метода ввода
    def on_field(self, field: FieldState) -> None:
        prev = self.field
        self.field = field
        log.debug("поле: active=%s fresh=%s purpose=%s text=%s", field.active, field.fresh, field.purpose,
                  "есть" if field.text is not None else "нет")
        if not field.active:
            # Фокус переходит между полями как deactivate + activate: прячем с небольшой задержкой.
            if not self._hide_t:
                self._hide_t = GLib.timeout_add(150, self._deferred_hide)
            return
        # Поле снова активно сразу после deactivate (до скрытия): программа «переоткрыла» то же поле —
        # WebKit так делает при смене раскладки, — либо фокус перешёл в соседнее поле. Если клавиатура
        # видна, оставляем её как есть (с выделенной клавишей), иначе решаем заново.
        refocus = bool(self._hide_t) and self.ctl.state != "hidden"
        if self._hide_t:
            GLib.source_remove(self._hide_t)
            self._hide_t = 0
        if not self.policy.enabled:
            return
        self.im.grab_keyboard()
        if field.purpose != prev.purpose:
            self.layer, self.shift = "abc", "off"
            self.sel = None
        if refocus:
            self.ctl.field_active = True
        elif field.fresh or not prev.active:
            self.text.reset()
            self._apply(self.ctl.focus_in())
        if self.visible:
            if field.purpose != prev.purpose or field.multiline != prev.multiline:
                self._rebuild()
            else:
                self._update_texts()

    def _deferred_hide(self):
        self._hide_t = 0
        if not self.field.active:
            self._apply(self.ctl.focus_out())
            self.im.release_keyboard()
            self.sel = None
        return False

    def on_key(self, key: int, pressed: bool) -> bool:
        if not pressed:
            if key == self._rep_key:
                self._stop_repeat()
            return True
        r = self.ctl.key(key)
        log.debug("клавиша %s в состоянии %s → %s", key, self.ctl.state, r)
        keep = self._apply(r)
        if r.get("arrow"):
            self._start_repeat(key, r["arrow"])
        return keep

    def on_repeat_info(self, rate: int, delay: int) -> None:
        if rate > 0:
            self.repeat = (rate, delay)

    def on_unavailable(self) -> None:
        log.warning("в сеансе уже работает другой метод ввода — экранная клавиатура Slimhub выключается")
        Gtk.main_quit()

    # ---------------------------------------------------------------- автоповтор стрелок
    def _start_repeat(self, key, direction):
        self._stop_repeat()
        rate, delay = self.repeat
        self._rep_key = key

        def tick():
            if self._rep_key != key or self.ctl.state != "active":
                return False
            self._move(direction)
            return True

        def first():
            if self._rep_key != key:
                return False
            self._rep_t = GLib.timeout_add(max(20, int(1000 / rate)), tick)
            return False

        self._rep_t = GLib.timeout_add(max(100, delay), first)

    def _stop_repeat(self):
        if self._rep_t:
            GLib.source_remove(self._rep_t)
        self._rep_t = 0
        self._rep_key = None

    # ---------------------------------------------------------------- цикл
    def _on_wayland(self, _fd, cond):
        if cond & (GLib.IO_HUP | GLib.IO_ERR):
            log.error("соединение с sway закрыто")
            Gtk.main_quit()
            return False
        try:
            if not self.im.dispatch():
                log.error("соединение с sway закрыто")
                Gtk.main_quit()
                return False
        except WaylandError as e:
            log.error("%s", e)
            Gtk.main_quit()
            return False
        return True

    def _check_devices(self):
        sig = _input_devices_signature()
        if sig != self._dev_sig:
            self._dev_sig = sig
            self.policy.devices_changed()
            log.info("список устройств ввода изменился — экранная клавиатура снова появляется сама")
        return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="slimhub-osk", description="Экранная клавиатура Slimhub для sway")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    if not os.environ.get("WAYLAND_DISPLAY"):
        log.error("нет WAYLAND_DISPLAY: запускайте внутри sway")
        return 1
    if not GtkLayerShell.is_supported():
        log.error("композитор не поддерживает wlr-layer-shell")
        return 1
    _add_app_fonts()
    try:
        app = OskApp(args)
    except WaylandError as e:
        log.error("%s", e)
        return 1
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, Gtk.main_quit)
    Gtk.main()
    del app
    return 0


if __name__ == "__main__":
    sys.exit(main())
