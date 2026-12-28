"""Окно «Звук» по долгому нажатию «Меню»: выбор выхода звука поверх любой программы.

GTK3 + gtk-layer-shell (как экранная клавиатура): слой overlay по центру экрана, клавиатура — только этому окну, пока
оно открыто. ↑ ↓ — выбор, OK — включить звук на выходе. Кнопки закрытия нет: «Назад» и Esc окно не закрывают, как и любая
другая кнопка, они только продлевают показ. Без нажатий окно закрывается само через 5 с, после выбора — сразу.
Запуск: python3 -m slimhub.outputs picker (его делает лаунчер, slimhub.outputs.menukey.Picker).
"""
from __future__ import annotations

import ctypes
import ctypes.util
import logging
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("GdkPixbuf", "2.0")
gi.require_foreign("cairo")      # пакет python3-gi-cairo: сигнал draw отдаёт cairo.Context
import cairo  # noqa: E402
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell  # noqa: E402

from slimhub import config, i18n, outputs  # noqa: E402

log = logging.getLogger(__name__)

TIMEOUT_S = 5
SHOW_DONE_MS = 1500   # после выбора окно остаётся ещё на столько миллисекунд
# Темы лаунчера (web/app/common.js → THEMES), как у экранной клавиатуры
THEMES = {
    "red": {"acc": "#C91D28", "accText": "#FF6B73", "onBg": "#3A1D1D", "onBd": "#8A3333", "onInk": "#FFFFFF"},
    "teal": {"acc": "#5EEAD4", "accText": "#5EEAD4", "onBg": "#123A35", "onBd": "#2E8F80", "onInk": "#FFFFFF"},
    "blue": {"acc": "#2F6FEB", "accText": "#7DB0FF", "onBg": "#16254A", "onBd": "#3462B8", "onInk": "#FFFFFF"},
}
_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="{c}" ' \
       'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round">{p}</svg>'
ICONS = {
    "sound": '<path d="M11 5L6 9H3v6h3l5 4V5z"/><path d="M15.5 8.5a5 5 0 010 7M18.5 6a9 9 0 010 12"/>',
    "hdmi": '<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 21h8M12 17v4"/>',
    "dp": '<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 21h8M12 17v4"/>',
    "bt": '<path d="M4 14v-2a8 8 0 0116 0v2"/><path d="M4 14h3v6H5a1 1 0 01-1-1v-5zM20 14h-3v6h2a1 1 0 001-1v-5z"/>',
    "spdif": '<path d="M9 3v5M15 3v5M7 8h10v4a5 5 0 01-10 0V8zM12 17v4"/>',
    "other": '<rect x="3" y="7" width="18" height="10" rx="2"/><circle cx="8" cy="12" r="1.6"/><path d="M13 10h5M13 14h5"/>',
}
# Тип выхода звука → ключ подписи (outputs.kind.*); у прочих выходов подписи нет
KIND_LABEL = {"spdif": "optical", "analog": "analog", "hdmi": "digital", "dp": "digital", "panel": "digital", "bt": "bt"}


def _icon(name: str, color: str, size: int, width: float = 1.8) -> Gtk.Widget:
    svg = _SVG.format(s=size, c=color, w=width, p=ICONS.get(name, ICONS["other"]))
    try:
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.write(svg.encode())
        loader.close()
        return Gtk.Image.new_from_pixbuf(loader.get_pixbuf())
    except GLib.Error:          # нет загрузчика SVG (librsvg): без значка
        return Gtk.Box()


def _add_app_fonts() -> None:
    lib = ctypes.util.find_library("fontconfig")
    if not lib:
        return
    try:
        fc = ctypes.CDLL(lib)
        fc.FcConfigAppFontAddDir.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        fc.FcConfigAppFontAddDir(None, str(config.WEB_DIR / "fonts").encode())
    except (OSError, AttributeError):
        pass


# Окна поверх экрана темнее окон лаунчера (#262932): иначе на тёмном фоне они сливаются с ним
CARD_BG, ROW_BG, ROW_FOCUS_BG = "#0F1115", "#1B1E25", "#272B35"


def make_transparent(w) -> None:
    """Окно layer-shell целиком прозрачное под карточкой: углы со скруглением не должны быть закрашены.
    Фон окна GTK иначе рисует тему, а тень за краем окна обрезается и даёт тёмные уголки."""
    def clear(_w, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        return False
    w.set_app_paintable(True)
    w.connect("draw", clear)


class PickerWindow:
    def __init__(self):
        st = config.load_settings() or {}
        self.lang = i18n.detect(st.get("language") or config.load_config().get("language"))
        self.th = THEMES.get(st.get("theme"), THEMES["red"])
        snap = outputs.snapshot()
        self.rows = outputs.cycle_rows(snap["rows"], st.get("outCycle"))
        self.main = snap.get("main") or ""
        cur = next((i for i, r in enumerate(self.rows) if r["audio"]), -1)
        self.sel = (cur + 1) % len(self.rows) if self.rows else 0   # сразу на следующем выходе: OK — и звук переключён
        self.left = TIMEOUT_S * 10
        self.busy = False
        self.unit = self._unit()
        _add_app_fonts()
        self._css()
        self._build()
        GLib.timeout_add(100, self._tick)

    def t(self, key: str, **kw) -> str:
        return i18n.tr(self.lang, "outputs." + key, **kw)

    def _unit(self) -> float:
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        h = mon.get_geometry().height if mon else 720
        return max(h, 360) / 720.0

    def px(self, v: float) -> int:
        return max(1, round(v * self.unit))

    def _css(self):
        t, p = self.th, self.px
        css = f"""
        window, window.background, decoration {{ background: transparent; box-shadow: none; border: none; }}
        .card {{ background: {CARD_BG}; border: none; border-radius: {p(20)}px; padding: {p(22)}px; }}
        label {{ color: #E6EDF3; font-family: Inter, sans-serif; }}
        .title {{ font-family: Manrope, sans-serif; font-weight: 700; font-size: {p(22)}px; }}
        .muted {{ color: #8B98A7; font-size: {p(13)}px; }}
        .row {{ min-height: {p(56)}px; padding: 0 {p(16)}px; border-radius: {p(16)}px; border: 1px solid transparent; background: {ROW_BG}; }}
        .row label.name {{ font-weight: 600; font-size: {p(16)}px; color: #C9D4DF; }}
        .row.on label.name {{ color: #FFFFFF; }}
        .row.focus {{ background: {ROW_FOCUS_BG}; border-color: {t['acc']}; box-shadow: inset 0 0 0 2px {t['acc']}; }}
        .row.focus label.name {{ color: #FFFFFF; }}
        .mark {{ min-width: {p(20)}px; min-height: {p(20)}px; border-radius: 50%; border: 2px solid rgba(255,255,255,.4); }}
        .row.on .mark {{ border-color: #4ADE80; }}
        .dot {{ min-width: {p(12)}px; min-height: {p(12)}px; border-radius: 50%; background: #4ADE80; }}
        .kind {{ color: #8B98A7; font-size: {p(14)}px; }}
        .row.on .kind {{ color: #C9D4DF; }}
        .cap {{ border: 1px solid rgba(255,255,255,.2); border-radius: 6px; padding: 2px 7px; color: #C9D4DF; font-size: {p(14)}px; }}
        .hint {{ color: #8B98A7; font-size: {p(13)}px; }}
        .err {{ color: #FCA5A5; font-size: {p(13)}px; }}
        progressbar trough {{ min-height: {p(4)}px; background: {ROW_BG}; border-radius: 2px; border: none; }}
        progressbar progress {{ min-height: {p(4)}px; background: {t['acc']}; border-radius: 2px; border: none; }}
        """
        prov = Gtk.CssProvider()
        prov.load_from_data(css.encode())
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _build(self):
        w = Gtk.Window()
        w.set_title("Slimhub")
        GtkLayerShell.init_for_window(w)
        GtkLayerShell.set_namespace(w, "slimhub-outputs")
        GtkLayerShell.set_layer(w, GtkLayerShell.Layer.OVERLAY)
        # Без привязки к краям layer-shell ставит окно по центру экрана
        if hasattr(GtkLayerShell, "set_keyboard_mode"):
            GtkLayerShell.set_keyboard_mode(w, GtkLayerShell.KeyboardMode.EXCLUSIVE)
        else:
            GtkLayerShell.set_keyboard_interactivity(w, True)
        make_transparent(w)
        vis = w.get_screen().get_rgba_visual()
        if vis is not None:
            w.set_visual(vis)
        w.connect("key-press-event", self._on_key)
        w.connect("destroy", lambda *_: Gtk.main_quit())

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(14))
        card.get_style_context().add_class("card")
        card.set_size_request(self.px(620), -1)

        head = Gtk.Box(spacing=self.px(10))
        head.pack_start(_icon("sound", self.th["accText"], self.px(26)), False, False, 0)
        title = Gtk.Label(label=self.t("sound"), xalign=0)
        title.get_style_context().add_class("title")
        head.pack_start(title, False, False, 0)
        if self.main:
            pic = Gtk.Label(label=self.t("picture_on", name=self.main), xalign=1)
            pic.get_style_context().add_class("muted")
            head.pack_end(pic, False, False, 0)
        card.pack_start(head, False, False, 0)

        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(8))
        card.pack_start(self.list, False, False, 0)
        self.row_boxes = []
        self.marks = []
        if not self.rows:
            empty = Gtk.Label(label=self.t("none"), xalign=0)
            empty.get_style_context().add_class("muted")
            self.list.pack_start(empty, False, False, 0)
        for r in self.rows:
            b = Gtk.Box(spacing=self.px(14))
            b.get_style_context().add_class("row")
            b.pack_start(_icon(r["kind"], self.th["accText"], self.px(24)), False, False, 0)
            # Название и сразу за ним тип выхода (оптический, аналоговый, цифровой · HDMI, Bluetooth)
            text = Gtk.Box(spacing=self.px(12))
            name = Gtk.Label(label=r["label"], xalign=0)
            name.get_style_context().add_class("name")
            name.set_ellipsize(3)
            text.pack_start(name, False, False, 0)
            kind = KIND_LABEL.get(r["kind"])
            if kind:
                tl = Gtk.Label(label=self.t("kind." + kind), xalign=0)
                tl.get_style_context().add_class("kind")
                text.pack_start(tl, False, False, 0)
            b.pack_start(text, True, True, 0)
            # Справа, как в окнах лаунчера: у выхода со звуком — кружок с точкой, у остальных — пустой.
            # Кружки всех строк стоят друг над другом, поэтому активный выход виден сразу.
            mark = Gtk.Box()
            mark.get_style_context().add_class("mark")
            mark.set_valign(Gtk.Align.CENTER)
            if r["audio"]:
                dot = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
                dot.get_style_context().add_class("dot")
                mark.set_center_widget(dot)
                b.get_style_context().add_class("on")
            b.pack_end(mark, False, False, 0)
            self.list.pack_start(b, False, False, 0)
            self.row_boxes.append(b)
            self.marks.append(mark)

        foot = Gtk.Box(spacing=self.px(18))
        for cap, text in (("↑ ↓", self.t("hint_pick")), ("OK", self.t("hint_ok"))):
            h = Gtk.Box(spacing=self.px(8))
            c = Gtk.Label(label=cap)
            c.get_style_context().add_class("cap")
            l = Gtk.Label(label=text)
            l.get_style_context().add_class("hint")
            h.pack_start(c, False, False, 0)
            h.pack_start(l, False, False, 0)
            foot.pack_start(h, False, False, 0)
        self.left_lbl = Gtk.Label(xalign=1)
        self.left_lbl.get_style_context().add_class("hint")
        foot.pack_end(self.left_lbl, False, False, 0)
        card.pack_start(foot, False, False, 0)
        self.err = Gtk.Label(xalign=0)
        self.err.get_style_context().add_class("err")
        self.err.set_no_show_all(True)
        card.pack_start(self.err, False, False, 0)
        self.bar = Gtk.ProgressBar()
        card.pack_start(self.bar, False, False, 0)

        w.add(card)
        self.win = w
        self._paint()
        w.show_all()

    def _paint(self):
        for i, b in enumerate(self.row_boxes):
            ctx = b.get_style_context()
            (ctx.add_class if i == self.sel else ctx.remove_class)("focus")
        self.left_lbl.set_text(self.t("closes_in", n=(self.left + 9) // 10))
        self.bar.set_fraction(self.left / (TIMEOUT_S * 10))

    def _tick(self):
        if self.busy:
            return True
        self.left -= 1
        if self.left <= 0:
            self.win.destroy()
            return False
        self._paint()
        return True

    def _on_key(self, _w, ev):
        k = Gdk.keyval_name(ev.keyval) or ""
        if self.busy:
            return True
        self.left = TIMEOUT_S * 10          # любая кнопка, и «Назад» тоже, только продлевает показ
        if k in ("Up", "KP_Up") and self.rows:
            self.sel = (self.sel - 1) % len(self.rows)
        elif k in ("Down", "KP_Down") and self.rows:
            self.sel = (self.sel + 1) % len(self.rows)
        elif k in ("Return", "KP_Enter", "space") and self.rows:
            self._choose(self.rows[self.sel])
        self._paint()
        return True

    def _choose(self, row: dict):
        self.busy = True

        def run():
            try:
                res = outputs.set_audio(row["id"])
            except Exception as e:      # noqa: BLE001 — окно закрывается только само: без ответа оно осталось бы на экране
                log.exception("выбор выхода звука")
                res = {"ok": False, "error": str(e)}
            GLib.idle_add(self._done, res)
        threading.Thread(target=run, daemon=True).start()

    def _mark_on(self, i: int):
        """Точка у выбранного выхода (и только у него): пользователь видит, что звук переключился."""
        for j, (b, mark) in enumerate(zip(self.row_boxes, self.marks)):
            ctx = b.get_style_context()
            old = mark.get_center_widget()
            if j == i:
                ctx.add_class("on")
                if old is None:
                    dot = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
                    dot.get_style_context().add_class("dot")
                    mark.set_center_widget(dot)
                    dot.show()
            else:
                ctx.remove_class("on")
                if old is not None:
                    mark.remove(old)

    def _done(self, res: dict):
        if res.get("ok"):
            # Окно не закрывается сразу: 1,5 с видно, что выход переключён (точка переехала на выбранную строку)
            self._mark_on(self.sel)
            self.left_lbl.set_text(self.t("switched"))
            self.bar.set_fraction(1.0)
            GLib.timeout_add(SHOW_DONE_MS, lambda: (self.win.destroy(), False)[1])
            return False
        self.busy = False
        self.err.set_text(self.t("failed", reason=res.get("error", "?")))
        self.err.show()
        return False


def main() -> int:
    if not Gtk.init_check()[0]:
        log.error("нет экрана Wayland")
        return 1
    PickerWindow()
    Gtk.main()
    return 0
