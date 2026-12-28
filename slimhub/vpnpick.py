"""Быстрое меню VPN по долгому «Меню» в киоске и плеере Фильмотеки: избранные места поверх любой программы.

Как окно «Звук» (outputs/picker.py): GTK3 + gtk-layer-shell, слой overlay по центру, клавиатура — только этому окну.
↑ ↓ — выбор, OK — подключиться к месту (или «Выключить VPN»). Кнопки закрытия нет: без нажатий окно закрывается само
через 5 с, после удачного выбора — сразу. Пока VPN подключается, отсчёт стоит.

Места — избранные из окна «Страна VPN» лаунчера (settings.json → vpnFav, с названием на языке интерфейса).
Подключение — через службу slimhub-vpn (vpn.switch), как переключатель в настройках; лаунчер увидит новое место при
следующем опросе и покажет его везде (web/app/vpn.js, vpnSync).
Запуск: python3 -m slimhub.vpnpick (его делает лаунчер по действию D-Bus vpnPicker, outputs/menukey.VpnPicker).
"""
from __future__ import annotations

import logging
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell  # noqa: E402

from slimhub import config, i18n, vpn  # noqa: E402
from slimhub.outputs import picker  # noqa: E402

log = logging.getLogger(__name__)

TIMEOUT_S = 5
picker.ICONS.setdefault("vpn", '<path d="M12 3l7 3v6c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V6l7-3z"/><path d="M9 12l2 2 4-4"/>')
picker.ICONS.setdefault("off", '<circle cx="12" cy="12" r="8"/><path d="M8 8l8 8"/>')


def favorites(settings: dict) -> list[dict]:
    """Избранные места из настроек лаунчера: только с адресом подключения, без повторов."""
    out, seen = [], set()
    for f in settings.get("vpnFav") or []:
        if not isinstance(f, dict):
            continue
        conn = f.get("connect") or f.get("city") or f.get("iso")
        key = (f.get("iso") or "", f.get("city") or "")
        if not isinstance(conn, str) or not conn or key in seen:
            continue
        seen.add(key)
        label = f.get("label") or ", ".join(x for x in (f.get("country"), f.get("city")) if x) or conn
        out.append({"iso": f.get("iso") or "", "city": f.get("city") or "", "country": f.get("country") or "",
                    "connect": conn, "label": str(label)})
    return out


def is_current(fav: dict, location: str | None) -> bool:
    """Служба называет место словом из «Connected to FRANKFURT…»: город, иногда страна или код."""
    n = (location or "").strip().casefold()
    return bool(n) and any(n == str(fav.get(k) or "").casefold() for k in ("city", "connect", "country", "iso"))


def rows_for(favs: list[dict], st: dict) -> list[dict]:
    """Строки меню: избранные места и «Выключить VPN», если он подключён."""
    on = bool(st.get("connected"))
    rows = [{**f, "kind": "vpn", "on": on and is_current(f, st.get("location"))} for f in favs]
    if on:
        rows.append({"kind": "off", "label": None, "on": False})
    return rows


def first_choice(rows: list[dict]) -> int:
    """Сразу на следующем месте после текущего: OK — и VPN переключён (как выходы звука)."""
    cur = next((i for i, r in enumerate(rows) if r["on"]), -1)
    places = [i for i, r in enumerate(rows) if r["kind"] == "vpn"]
    if not places:
        return 0
    after = [i for i in places if i > cur]
    return after[0] if after and cur >= 0 else places[0]


class VpnPickerWindow:
    def __init__(self):
        st = config.load_settings() or {}
        self.cfg = config.load_config().get("vpn") or {}
        self.lang = i18n.detect(st.get("language") or config.load_config().get("language"))
        self.th = picker.THEMES.get(st.get("theme"), picker.THEMES["red"])
        self.favs = favorites(st)
        self.status = {}
        self.rows = rows_for(self.favs, self.status)
        self.sel = first_choice(self.rows)
        self.left = TIMEOUT_S * 10
        self.busy = True                      # пока не пришло состояние службы, выбор не принимаем
        self.unit = self._unit()
        picker._add_app_fonts()
        self._css()
        self._build()
        GLib.timeout_add(100, self._tick)
        threading.Thread(target=self._load, daemon=True).start()

    def t(self, key: str, **kw) -> str:
        return i18n.tr(self.lang, "vpnpick." + key, **kw)

    def _unit(self) -> float:
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        h = mon.get_geometry().height if mon else 720
        return max(h, 360) / 720.0

    def px(self, v: float) -> int:
        return max(1, round(v * self.unit))

    def _css(self):
        # те же классы и цвета, что у окна «Звук»: оба окна — одно семейство
        picker.PickerWindow._css(self)

    def _build(self):
        w = Gtk.Window()
        w.set_title("Slimhub")
        GtkLayerShell.init_for_window(w)
        GtkLayerShell.set_namespace(w, "slimhub-vpn")
        GtkLayerShell.set_layer(w, GtkLayerShell.Layer.OVERLAY)
        if hasattr(GtkLayerShell, "set_keyboard_mode"):
            GtkLayerShell.set_keyboard_mode(w, GtkLayerShell.KeyboardMode.EXCLUSIVE)
        else:
            GtkLayerShell.set_keyboard_interactivity(w, True)
        picker.make_transparent(w)
        vis = w.get_screen().get_rgba_visual()
        if vis is not None:
            w.set_visual(vis)
        w.connect("key-press-event", self._on_key)
        w.connect("destroy", lambda *_: Gtk.main_quit())

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(14))
        card.get_style_context().add_class("card")
        card.set_size_request(self.px(620), -1)
        head = Gtk.Box(spacing=self.px(10))
        head.pack_start(picker._icon("vpn", self.th["accText"], self.px(26)), False, False, 0)
        title = Gtk.Label(label=self.t("title"), xalign=0)
        title.get_style_context().add_class("title")
        head.pack_start(title, False, False, 0)
        self.now = Gtk.Label(label="…", xalign=1)
        self.now.get_style_context().add_class("muted")
        self.now.set_ellipsize(3)
        head.pack_end(self.now, True, True, 0)
        card.pack_start(head, False, False, 0)

        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.px(8))
        card.pack_start(self.list, False, False, 0)

        foot = Gtk.Box(spacing=self.px(18))
        for cap, text in (("↑ ↓", i18n.tr(self.lang, "outputs.hint_pick")), ("OK", self.t("hint_ok"))):
            h = Gtk.Box(spacing=self.px(8))
            c = Gtk.Label(label=cap)
            c.get_style_context().add_class("cap")
            lb = Gtk.Label(label=text)
            lb.get_style_context().add_class("hint")
            h.pack_start(c, False, False, 0)
            h.pack_start(lb, False, False, 0)
            foot.pack_start(h, False, False, 0)
        self.left_lbl = Gtk.Label(xalign=1)
        self.left_lbl.get_style_context().add_class("hint")
        foot.pack_end(self.left_lbl, False, False, 0)
        card.pack_start(foot, False, False, 0)
        self.err = Gtk.Label(xalign=0)
        self.err.get_style_context().add_class("err")
        self.err.set_line_wrap(True)
        self.err.set_no_show_all(True)
        card.pack_start(self.err, False, False, 0)
        self.bar = Gtk.ProgressBar()
        card.pack_start(self.bar, False, False, 0)
        w.add(card)
        self.win = w
        self._fill()
        w.show_all()

    def _fill(self):
        for ch in self.list.get_children():
            self.list.remove(ch)
        self.row_boxes = []
        if not self.favs:
            empty = Gtk.Label(label=self.t("none"), xalign=0)
            empty.set_line_wrap(True)
            empty.get_style_context().add_class("muted")
            self.list.pack_start(empty, False, False, 0)
        for r in self.rows:
            b = Gtk.Box(spacing=self.px(14))
            b.get_style_context().add_class("row")
            b.pack_start(picker._icon(r["kind"], self.th["accText"], self.px(24)), False, False, 0)
            name = Gtk.Label(label=r["label"] or self.t("turn_off"), xalign=0)
            name.get_style_context().add_class("name")
            name.set_ellipsize(3)
            b.pack_start(name, True, True, 0)
            if r["kind"] == "vpn":           # кружок с точкой у места, куда VPN подключён сейчас (как у выхода со звуком)
                mark = Gtk.Box()
                mark.get_style_context().add_class("mark")
                mark.set_valign(Gtk.Align.CENTER)
                if r["on"]:
                    dot = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
                    dot.get_style_context().add_class("dot")
                    mark.set_center_widget(dot)
                    b.get_style_context().add_class("on")
                b.pack_end(mark, False, False, 0)
            self.list.pack_start(b, False, False, 0)
            self.row_boxes.append(b)
        self.list.show_all()
        self._paint()

    def _paint(self):
        for i, b in enumerate(self.row_boxes):
            ctx = b.get_style_context()
            (ctx.add_class if i == self.sel else ctx.remove_class)("focus")
        self.left_lbl.set_text(i18n.tr(self.lang, "outputs.closes_in", n=(self.left + 9) // 10))
        self.bar.set_fraction(self.left / (TIMEOUT_S * 10))

    def _load(self):
        try:
            st = vpn.status(self.cfg)
        except Exception as e:  # noqa: BLE001 — окно закрывается само: без ответа оно осталось бы на экране
            log.exception("состояние VPN")
            st = {"state": "error", "error": str(e)}
        GLib.idle_add(self._loaded, st)

    def _loaded(self, st: dict):
        self.status, self.busy = st, False
        state = st.get("state")
        cur = next((f for f in self.favs if is_current(f, st.get("location"))), None)
        if st.get("connected"):
            self.now.set_text(self.t("now", name=cur["label"] if cur else (st.get("location") or "").title()))
        elif state in ("disconnected",):
            self.now.set_text(self.t("off"))
        else:
            self.now.set_text("")
        if state in ("not_logged_in", "not_installed", "error"):
            self._error(self.t(state) if state != "error" else (st.get("error") or "?"))
        self.rows = rows_for(self.favs, st)
        self.sel = first_choice(self.rows)
        self._fill()
        return False

    def _error(self, text: str):
        self.err.set_text(text)
        self.err.show()

    def _tick(self):
        if self.busy and self.status:          # идёт подключение: отсчёт стоит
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
        if row["kind"] == "vpn" and row["on"]:
            self.win.destroy()                # уже здесь: просто закрыть
            return
        self.busy = True
        self.err.hide()
        self.now.set_text(self.t("connecting", name=row["label"]) if row["kind"] == "vpn" else self.t("disconnecting"))

        def run():
            try:
                res = vpn.switch(self.cfg, row["kind"] == "vpn", row.get("connect"))
            except Exception as e:      # noqa: BLE001
                log.exception("переключение VPN")
                res = {"ok": False, "error": str(e)}
            GLib.idle_add(self._done, res)
        threading.Thread(target=run, daemon=True).start()

    def _done(self, res: dict):
        if res.get("ok"):
            self.win.destroy()
            return False
        self.busy = False
        self.left = TIMEOUT_S * 10
        self._error(self.t("failed", reason=res.get("error") or "?"))
        if res.get("vpn"):
            self._loaded(res["vpn"])
        return False


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    if not Gtk.init_check()[0]:
        log.error("нет экрана Wayland")
        return 1
    VpnPickerWindow()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
