"""Постоянный агент BlueZ в лаунчере: сопряжение, которое начинает само устройство.

Телефон (например, приложение «Bluetooth Keyboard & Mouse», в котором телефон работает пультом) или клавиатура
сами просят сопряжения — BlueZ спрашивает агента, а лаунчер показывает поверх любого экрана окно
«… хочет подключиться — Разрешить / Отклонить» (с кодом, если он есть). Без агента BlueZ такие запросы
отклоняет, и телефон пишет «неверный PIN-код».

Агент — объект org.bluez.Agent1 на системной шине (Gio, в главном цикле GLib лаунчера), он же агент
по умолчанию. Сопряжение из окна «Bluetooth» (bluetooth.py) идёт через свой агент bluetoothctl; после него
лаунчер снова делает этот агент агентом по умолчанию (reclaim). Пока окно «Bluetooth» открыто, адаптер
виден другим устройствам (set_visible), чтобы телефон мог его найти.

Запрос для интерфейса: {id, mac, name, kind, type, passkey}
  type confirm — сравнение кодов (телефон): код на обоих экранах, «Разрешить» подтверждает
       auth    — сопряжение без кода: только «Разрешить» или «Отклонить»
       service — несопряжённое или недоверенное устройство просит подключить службу
       display — показать код, который набирают на самом устройстве (клавиатура); ответа не нужно
"""
from __future__ import annotations

import logging
import secrets

from gi.repository import Gio, GLib

from slimhub import bluetooth

log = logging.getLogger(__name__)

PATH = "/io/github/trpromin/slimhub/agent"
CAPABILITY = "KeyboardDisplay"
ASK_TIMEOUT = 60          # с: без ответа запрос отклоняется (BlueZ сам ждёт не дольше)
VISIBLE_TIMEOUT = 600     # с: адаптер перестанет быть видимым сам, даже если окно не закрыли (сбой лаунчера)
REJECTED = "org.bluez.Error.Rejected"

XML = """<node>
  <interface name="org.bluez.Agent1">
    <method name="Release"/>
    <method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
    <method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
    <method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
    <method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
    <method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
    <method name="RequestAuthorization"><arg type="o" direction="in"/></method>
    <method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
    <method name="Cancel"/>
  </interface>
</node>"""


class Agent:
    def __init__(self, on_change):
        """on_change(запрос | None) — вызывается в главном цикле GLib, когда запрос появился или закрыт."""
        self.on_change = on_change
        self.bus: Gio.DBusConnection | None = None
        self.reg_id = 0
        self.registered = False
        self.req: dict | None = None
        self.inv: Gio.DBusMethodInvocation | None = None
        self.timer = 0
        self.seq = 0

    # ---------- запуск и регистрация ----------
    def start(self) -> bool:
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            node = Gio.DBusNodeInfo.new_for_xml(XML)
            self.reg_id = self.bus.register_object(PATH, node.interfaces[0], self._call, None, None)
        except GLib.Error as e:
            log.warning("Bluetooth: агент не запущен: %s", e.message)
            return False
        # bluetoothd запускается позже лаунчера или перезапускается — регистрируемся каждый раз, как он появляется
        Gio.bus_watch_name_on_connection(self.bus, "org.bluez", Gio.BusNameWatcherFlags.NONE,
                                         lambda *a: self._register(), lambda *a: self._lost())
        self.bus.signal_subscribe("org.bluez", "org.freedesktop.DBus.Properties", "PropertiesChanged", None,
                                  "org.bluez.Device1", Gio.DBusSignalFlags.NONE, self._props_changed)
        return True

    def _bluez(self, path: str, iface: str, method: str, args: GLib.Variant | None):
        return self.bus.call_sync("org.bluez", path, iface, method, args, None, Gio.DBusCallFlags.NONE, 5000, None)

    def _register(self):
        try:
            try:
                self._bluez("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", GLib.Variant("(os)", (PATH, CAPABILITY)))
            except GLib.Error as e:
                if "AlreadyExists" not in e.message:
                    raise
            self._bluez("/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", GLib.Variant("(o)", (PATH,)))
            self.registered = True
            log.info("Bluetooth: агент лаунчера зарегистрирован")
        except GLib.Error as e:
            log.warning("Bluetooth: агент не зарегистрирован: %s", e.message)

    def _lost(self):
        self.registered = False
        self._close()

    def reclaim(self) -> bool:
        """Снова агент по умолчанию — после сопряжения из окна через bluetoothctl со своим агентом."""
        if self.bus is not None:
            if not self.registered:
                self._register()
            else:
                try:
                    self._bluez("/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", GLib.Variant("(o)", (PATH,)))
                except GLib.Error as e:
                    if "DoesNotExist" in e.message:   # bluetoothd забыл агента — регистрируемся заново
                        self.registered = False
                        self._register()
        return False   # для GLib.idle_add

    # ---------- видимость адаптера (пока открыто окно «Bluetooth») ----------
    def _adapter(self) -> str | None:
        objs = self._bluez("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None).unpack()[0]
        return next((p for p, ifs in sorted(objs.items()) if "org.bluez.Adapter1" in ifs), None)

    def set_visible(self, on: bool) -> dict:
        if self.bus is None:
            return {"ok": False, "error": "no agent"}
        try:
            path = self._adapter()
            if path is None:
                return {"ok": False, "error": "no adapter"}
            props = [("DiscoverableTimeout", GLib.Variant("u", VISIBLE_TIMEOUT)), ("Pairable", GLib.Variant("b", on)),
                     ("Discoverable", GLib.Variant("b", on))]
            if not on:
                props = props[2:] + props[1:2]   # сначала невидимость, потом запрет сопряжения
            for name, val in props:
                self._bluez(path, "org.freedesktop.DBus.Properties", "Set", GLib.Variant("(ssv)", ("org.bluez.Adapter1", name, val)))
            alias = self._bluez(path, "org.freedesktop.DBus.Properties", "Get",
                                GLib.Variant("(ss)", ("org.bluez.Adapter1", "Alias"))).unpack()[0]
            return {"ok": True, "visible": on, "alias": alias}
        except GLib.Error as e:
            return {"ok": False, "error": e.message}

    # ---------- запросы BlueZ ----------
    def _device(self, path: str) -> dict:
        try:
            return self._bluez(path, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", ("org.bluez.Device1",))).unpack()[0]
        except GLib.Error:
            return {}

    def _call(self, conn, sender, path, iface, method, params, inv):
        args = params.unpack()
        if method == "Release":
            self.registered = False
            self._close()
            inv.return_value(None)
        elif method == "Cancel":
            self._close()
            inv.return_value(None)
        elif method == "RequestConfirmation":
            self._open(args[0], "confirm", f"{args[1]:06d}", inv)
        elif method == "RequestAuthorization":
            self._open(args[0], "auth", None, inv)
        elif method == "AuthorizeService":
            if self._device(args[0]).get("Trusted"):
                inv.return_value(None)
            else:
                self._open(args[0], "service", None, inv)
        elif method == "RequestPinCode":   # старая клавиатура: PIN придумываем, показываем — его набирают на ней
            pin = f"{secrets.randbelow(10 ** 6):06d}"
            inv.return_value(GLib.Variant("(s)", (pin,)))
            self._open(args[0], "display", pin, None)
        elif method == "DisplayPinCode":
            inv.return_value(None)
            self._open(args[0], "display", args[1], None)
        elif method == "DisplayPasskey":
            inv.return_value(None)
            if not self.req or self.req.get("passkey") != f"{args[1]:06d}":   # повторяется с каждой нажатой клавишей
                self._open(args[0], "display", f"{args[1]:06d}", None)
        else:   # RequestPasskey: устройство показывает код и просит ввести его здесь — с пульта не поддерживаем
            inv.return_dbus_error(REJECTED, "Passkey entry is not supported")

    def _open(self, dev_path: str, kind: str, passkey: str | None, inv):
        self._close()
        d = self._device(dev_path)
        self.seq += 1
        mac = d.get("Address") or dev_path.rsplit("dev_", 1)[-1].replace("_", ":")
        self.req = {"id": self.seq, "path": dev_path, "mac": mac, "name": d.get("Alias") or d.get("Name") or mac,
                    "kind": bluetooth.KIND_BY_ICON.get(d.get("Icon") or "", "other"), "type": kind, "passkey": passkey}
        self.inv = inv
        self.timer = GLib.timeout_add_seconds(ASK_TIMEOUT, self._timeout, self.seq)
        log.info("Bluetooth: запрос %s от %s (%s)", kind, self.req["name"], mac)
        self.on_change(self.public())

    def public(self) -> dict | None:
        return {k: v for k, v in self.req.items() if k != "path"} if self.req else None

    def _close(self, reply: bool | None = None):
        """Закрыть запрос: reply True — разрешить, False — отклонить, None — ответ не нужен (уже отменён)."""
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        inv, self.inv = self.inv, None
        if inv is not None:
            if reply:
                inv.return_value(None)
            else:
                inv.return_dbus_error(REJECTED, "Rejected by user" if reply is False else "Cancelled")
        if self.req is not None:
            self.req = None
            self.on_change(None)

    def _timeout(self, seq: int):
        if self.req and self.req["id"] == seq:
            log.info("Bluetooth: запрос от %s без ответа — отклонён", self.req["name"])
            self.timer = 0
            self._close(False)
        return False

    def answer(self, req_id, accept: bool) -> bool:
        """Ответ из окна лаунчера. Разрешённое устройство становится доверенным: потом подключается само."""
        if not self.req or self.req["id"] != req_id:
            return False
        path, need = self.req["path"], self.inv is not None
        if accept and need:
            try:
                self._bluez(path, "org.freedesktop.DBus.Properties", "Set",
                            GLib.Variant("(ssv)", ("org.bluez.Device1", "Trusted", GLib.Variant("b", True))))
            except GLib.Error as e:
                log.warning("Bluetooth: не удалось сделать доверенным %s: %s", path, e.message)
        log.info("Bluetooth: запрос от %s %s", self.req["name"], "разрешён" if accept else "отклонён")
        self._close(bool(accept))
        return False

    def _props_changed(self, conn, sender, path, iface, signal, params):
        """Сопряжение завершилось (Paired: yes) — окно с кодом больше не нужно."""
        if self.req and path == self.req["path"] and self.inv is None:
            changed = params.unpack()[1]
            if changed.get("Paired") or changed.get("Bonded"):
                self._close()
