"""Микрофон пульта Bluetooth (G20S Pro и другие пульты с протоколом ATVV, «Android TV Voice over BLE»).

Звук отдаёт демон ATVVoice (github.com/b0o/ATVVoice, MIT; служба slimhub-voice-remote): в PipeWire появляется
микрофон atvvoice-<пульт>, а состояние и команды — в D-Bus сеанса, org.atvvoice.<пульт>. Нажатие кнопки микрофона
приходит сюда сигналом MicStateChanged("opening"), поэтому привязка клавиши для такого пульта не нужна.
Повторное нажатие или отпускание (зависит от пульта) — состояние снова "connected": фраза закончена.
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)

PREFIX = "org.atvvoice."
PATH = "/org/atvvoice/Daemon"
IFACE = "org.atvvoice.Daemon"
LIVE = ("opening", "streaming")


class Remote:
    """on_press() — нажата кнопка микрофона; on_release() — микрофон закрыт. Вызываются в главном цикле GLib."""

    def __init__(self, on_press=lambda: None, on_release=lambda: None):
        self.on_press, self.on_release = on_press, on_release
        self.bus = None
        self.state: dict[str, str] = {}     # имя на шине → состояние
        self.lock = threading.Lock()
        self.opened = False                 # микрофон открыли мы сами (кнопка на экране), это не нажатие на пульте

    def start(self) -> bool:
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as e:
            log.info("микрофон пульта: нет D-Bus (%s)", e.message)
            return False
        self.bus.signal_subscribe(None, IFACE, "MicStateChanged", PATH, None, Gio.DBusSignalFlags.NONE, self._changed)
        self.bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                  "/org/freedesktop/DBus", None, Gio.DBusSignalFlags.NONE, self._owner)
        return True

    def _owner(self, _bus, _sender, _path, _iface, _sig, params):
        name, _old, new = params.unpack()
        if name.startswith(PREFIX) and not new:
            self.handle("disconnected")

    def _changed(self, _bus, _sender, _path, _iface, _sig, params):
        self.handle(params.unpack()[0])

    def handle(self, state: str):
        """Новое состояние микрофона → нажатие или отпускание."""
        with self.lock:
            was = self.state.get("mic", "")
            self.state["mic"] = state
            own = self.opened
            log.info("пульт: состояние микрофона %r → %r (открыл сам: %s)", was, state, own)
            if state not in LIVE:
                self.opened = False
        if state in LIVE and was not in LIVE and not own:
            self.on_press()
        elif state not in LIVE and was in LIVE:
            self.on_release()

    # ---------- запросы (из рабочего потока) ----------
    def _call(self, name: str, path: str, iface: str, method: str, args=None, timeout: int = 2000):
        return self.bus.call_sync(name, path, iface, method, args, None, self.Gio.DBusCallFlags.NONE, timeout, None)

    def info(self) -> dict | None:
        """Подключённый пульт: {bus, source, name, state} или None."""
        if self.bus is None:
            return None
        try:
            names = self._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames").unpack()[0]
        except self.GLib.Error:
            return None
        for n in names:
            if not n.startswith(PREFIX):
                continue
            try:
                props = self._call(n, PATH, "org.freedesktop.DBus.Properties", "GetAll",
                                   self.GLib.Variant("(s)", (IFACE,))).unpack()[0]
            except self.GLib.Error as e:
                log.info("микрофон пульта %s: %s", n, e.message)
                continue
            if props.get("State") == "disconnected" or not props.get("NodeName"):
                continue
            return {"bus": n, "source": props["NodeName"], "state": props.get("State") or "",
                    "address": props.get("DeviceAddress") or "",
                    "name": n[len(PREFIX):].replace("-", " ").upper()}
        return None

    def open(self, info: dict) -> bool:
        with self.lock:
            self.opened = True
        try:
            self._call(info["bus"], PATH, IFACE, "MicOpen")
            return True
        except self.GLib.Error as e:
            log.warning("микрофон пульта не открылся: %s", e.message)
            with self.lock:
                self.opened = False
            return False

    def close(self, info: dict) -> None:
        """Закрыть микрофон: пульт перестаёт передавать звук и бережёт батарею."""
        try:
            self._call(info["bus"], PATH, IFACE, "MicClose")
        except self.GLib.Error as e:
            log.info("микрофон пульта не закрылся: %s", e.message)
