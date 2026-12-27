"""Плашка громкости сверху по центру экрана поверх любой программы (Кино, Фото, браузер, лаунчер).

GTK3 + gtk-layer-shell, как окно выбора звука: слой overlay у верхнего края, без фокуса клавиатуры. Процесс живёт,
пока его держит лаунчер (slimhub.outputs.volume.Osd): каждая строка JSON на stdin — {"level": 45, "muted": false}
или {"error": "…"} — показывает плашку на 1,6 с. Конец stdin (лаунчер закрылся) — выход.
Запуск: python3 -m slimhub.outputs osd.
"""
from __future__ import annotations

import json
import logging
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

from slimhub import config, i18n  # noqa: E402
from slimhub.outputs import picker  # noqa: E402

log = logging.getLogger(__name__)

SHOW_MS = 1600
ICONS = {
    "vol": '<path d="M11 5L6 9H3v6h3l5 4V5z"/><path d="M15.5 8.5a5 5 0 010 7M18.5 6a9 9 0 010 12"/>',
    "low": '<path d="M11 5L6 9H3v6h3l5 4V5z"/><path d="M15.5 8.5a5 5 0 010 7"/>',
    "mute": '<path d="M11 5L6 9H3v6h3l5 4V5z"/><path d="M16 9l5 6M21 9l-5 6"/>',
}


class OsdWindow:
    def __init__(self):
        self.theme = None
        self.lang = "en"
        self.hide_t = 0
        self.unit = self._unit()
        picker._add_app_fonts()
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._settings()
        self._build()

    def _unit(self) -> float:
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        h = mon.get_geometry().height if mon else 720
        return max(h, 360) / 720.0

    def px(self, v: float) -> int:
        return max(1, round(v * self.unit))

    def _settings(self):
        """Тема и язык лаунчера: перечитываются перед каждым показом (меняются в настройках)."""
        st = config.load_settings() or {}
        self.lang = i18n.detect(st.get("language") or config.load_config().get("language"))
        theme = st.get("theme") if st.get("theme") in picker.THEMES else "red"
        if theme == self.theme:
            return
        self.theme = theme
        t, p = picker.THEMES[theme], self.px
        self.th = t
        self.css.load_from_data(f"""
        window, window.background, decoration {{ background: transparent; box-shadow: none; border: none; }}
        .card {{ background: {picker.CARD_BG}; border: none; border-radius: {p(16)}px;
                 padding: {p(14)}px {p(22)}px; }}
        label {{ color: #E6EDF3; font-family: Inter, sans-serif; font-weight: 600; font-size: {p(17)}px; }}
        .err {{ color: #FCA5A5; font-weight: 500; font-size: {p(15)}px; }}
        progressbar trough {{ min-height: {p(10)}px; background: {picker.ROW_BG}; border-radius: {p(5)}px; border: none; }}
        progressbar progress {{ min-height: {p(10)}px; background: {t['acc']}; border-radius: {p(5)}px; border: none; }}
        progressbar.muted progress {{ background: #8B98A7; }}
        """.encode())

    def _build(self):
        w = Gtk.Window()
        w.set_title("Slimhub")
        GtkLayerShell.init_for_window(w)
        GtkLayerShell.set_namespace(w, "slimhub-osd")
        GtkLayerShell.set_layer(w, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_anchor(w, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_margin(w, GtkLayerShell.Edge.TOP, self.px(112))   # ниже верхних кнопок (до 96 px), выше сетки ярлыков (184 px)
        if hasattr(GtkLayerShell, "set_keyboard_mode"):
            GtkLayerShell.set_keyboard_mode(w, GtkLayerShell.KeyboardMode.NONE)
        else:
            GtkLayerShell.set_keyboard_interactivity(w, False)
        picker.make_transparent(w)
        vis = w.get_screen().get_rgba_visual()
        if vis is not None:
            w.set_visual(vis)

        card = Gtk.Box(spacing=self.px(16))
        card.get_style_context().add_class("card")
        self.icon_box = Gtk.Box()
        self.icon_box.set_valign(Gtk.Align.CENTER)
        card.pack_start(self.icon_box, False, False, 0)
        self.bar = Gtk.ProgressBar()
        self.bar.set_valign(Gtk.Align.CENTER)
        self.bar.set_size_request(self.px(180), -1)
        card.pack_start(self.bar, False, False, 0)
        self.label = Gtk.Label(xalign=1)
        self.label.set_width_chars(5)
        self.label.set_max_width_chars(5)
        card.pack_start(self.label, False, False, 0)
        self.err = Gtk.Label(xalign=0)
        self.err.get_style_context().add_class("err")
        self.err.set_no_show_all(True)
        card.pack_start(self.err, False, False, 0)
        w.add(card)
        self.win = w

    def _icon(self, name: str):
        for c in self.icon_box.get_children():
            self.icon_box.remove(c)
            c.destroy()
        self.icon_box.pack_start(_svg(ICONS[name], self.th["accText"], self.px(26)), False, False, 0)

    def show(self, msg: dict):
        self._settings()
        if msg.get("error"):
            self._icon("mute")
            self.bar.hide()
            self.label.hide()
            self.err.set_text(str(msg["error"])[:120])
            self.err.show()
        else:
            level = max(0, min(100, int(msg.get("level") or 0)))
            muted = bool(msg.get("muted"))
            self._icon("mute" if muted or level == 0 else "low" if level < 50 else "vol")
            self.err.hide()
            self.bar.set_fraction(level / 100)
            ctx = self.bar.get_style_context()
            (ctx.add_class if muted else ctx.remove_class)("muted")
            self.label.set_text(f"{level} %")   # без слова «Без звука»: подпись одной ширины, плашка не растягивается
            self.bar.show()
            self.label.show()
        self.win.show_all()
        if msg.get("error"):
            self.bar.hide()
            self.label.hide()
        if self.hide_t:
            GLib.source_remove(self.hide_t)
        self.hide_t = GLib.timeout_add(SHOW_MS, self._hide)

    def _hide(self):
        self.hide_t = 0
        self.win.hide()
        return False


def _svg(path: str, color: str, size: int):
    svg = picker._SVG.format(s=size, c=color, w=1.8, p=path)
    try:
        loader = picker.GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.write(svg.encode())
        loader.close()
        return Gtk.Image.new_from_pixbuf(loader.get_pixbuf())
    except GLib.Error:
        return Gtk.Box()


def main() -> int:
    if not Gtk.init_check()[0]:
        log.error("нет экрана Wayland")
        return 1
    osd = OsdWindow()
    fd = sys.stdin.fileno()
    buf = bytearray()

    def on_input(_fd, cond):
        data = os.read(fd, 4096) if cond & GLib.IO_IN else b""
        if not data:                      # лаунчер закрылся
            Gtk.main_quit()
            return False
        buf.extend(data)
        last = None
        while b"\n" in buf:
            line, _, rest = bytes(buf).partition(b"\n")
            buf[:] = rest
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict):
                last = msg
        if last:                          # из пачки нажатий показываем последнее
            osd.show(last)
        return True

    GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, on_input)
    Gtk.main()
    return 0
