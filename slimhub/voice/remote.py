"""Микрофон пульта Bluetooth (G20S Pro и другие пульты с протоколом ATVV, «Android TV Voice over BLE»).

Slimhub сам говорит с пультом через BlueZ (D-Bus системы): три характеристики службы ATVV — TX (команды пульту),
CTL (сообщения пульта) и RX (звук, IMA ADPCM). Звук декодируется здесь и идёт прямо в запись (capture.record, stream),
без PipeWire и внешних программ.

Раньше это делал демон ATVVoice, но он принимает только кадры длиной frame_size из CAPS_RESP, а G20S Pro сообщает 20
и шлёт кадры по 128 байт — весь звук отбрасывался. Здесь кадр любой длины: в v1.0 кадры без заголовка.

  Нажатие кнопки микрофона на пульте → AUDIO_START (или START_SEARCH, тогда микрофон открываем сами) → on_press().
  Повторное нажатие во время записи → новый AUDIO_START или START_SEARCH → снова on_press(): «фраза закончена».
  Микрофон закрыт (AUDIO_STOP) → on_release().
"""
from __future__ import annotations

import array
import logging
import os
import sys
import threading

log = logging.getLogger(__name__)

SERVICE = "ab5e0001-5a21-4f05-bc7d-af01f617b664"
TX = "ab5e0002-5a21-4f05-bc7d-af01f617b664"     # хост → пульт
RX = "ab5e0003-5a21-4f05-bc7d-af01f617b664"     # звук
CTL = "ab5e0004-5a21-4f05-bc7d-af01f617b664"    # сообщения пульта
BLUEZ = "org.bluez"
DEV_IFACE = "org.bluez.Device1"
CHAR_IFACE = "org.bluez.GattCharacteristic1"

GET_CAPS = bytes([0x0A, 0x01, 0x00, 0x00, 0x03, 0x03])     # v1.0, ADPCM 8 и 16 кГц, «нажал — говори» и «держи — говори»
MIC_OPEN = bytes([0x0C, 0x00])
AUDIO_STOP, AUDIO_START, START_SEARCH, AUDIO_SYNC, CAPS_RESP, MIC_OPEN_ERROR = 0x00, 0x04, 0x08, 0x0A, 0x0B, 0x0C
LIVE = ("opening", "streaming")

INDEX = (-1, -1, -1, -1, 2, 4, 6, 8)
STEP = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107,
        118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
        1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
        6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794,
        32767)


class Adpcm:
    """IMA ADPCM, старший полубайт первым. Состояние переходит из кадра в кадр; AUDIO_SYNC задаёт его заново."""

    def __init__(self):
        self.pred, self.index = 0, 0

    def reset(self, pred: int = 0, index: int = 0):
        self.pred, self.index = pred, max(0, min(88, index))

    def decode(self, data: bytes) -> bytes:
        out = array.array("h")
        pred, index = self.pred, self.index
        for b in data:
            for n in (b >> 4, b & 15):
                step = STEP[index]
                diff = step >> 3
                if n & 1:
                    diff += step >> 2
                if n & 2:
                    diff += step >> 1
                if n & 4:
                    diff += step
                pred = max(-32768, min(32767, pred - diff if n & 8 else pred + diff))
                index = max(0, min(88, index + INDEX[n & 7]))
                out.append(pred)
        self.pred, self.index = pred, index
        if sys.byteorder == "big":
            out.byteswap()
        return out.tobytes()


class Stream:
    """Звук пульта для capture.record: fileno() отдаёт PCM 16 кГц, моно, 16 бит."""

    def __init__(self, remote: "Remote"):
        self.remote = remote
        self.r, self.w = os.pipe()
        os.set_blocking(self.w, False)

    def fileno(self) -> int:
        return self.r

    def close(self):
        self.remote._detach(self)
        for fd in (self.r, self.w):
            try:
                os.close(fd)
            except OSError:
                pass


class Device:
    def __init__(self, path: str, name: str, address: str, chars: dict):
        self.path, self.name, self.address = path, name, address
        self.tx, self.rx, self.ctl = chars[TX], chars[RX], chars[CTL]
        self.state = "connected"
        self.sid = 0xFF
        self.caps = None
        self.adpcm = Adpcm()


class Remote:
    """on_press() — нажата кнопка микрофона; on_release() — микрофон закрыт. Вызываются в главном цикле GLib."""

    def __init__(self, on_press=lambda: None, on_release=lambda: None):
        self.on_press, self.on_release = on_press, on_release
        self.bus = None
        self.lock = threading.Lock()
        self.devices: dict[str, Device] = {}    # путь устройства в BlueZ → пульт с ATVV
        self.state: dict[str, str] = {}         # путь → состояние микрофона (для handle)
        self.opened = False                     # микрофон открыли мы сами (кнопка на экране), это не нажатие на пульте
        self.sink: Stream | None = None
        self.frames = 0

    # ---------- BlueZ ----------
    def start(self) -> bool:
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as e:
            log.info("микрофон пульта: нет D-Bus системы (%s)", e.message)
            return False
        self.bus.signal_subscribe(BLUEZ, "org.freedesktop.DBus.Properties", "PropertiesChanged", None, None,
                                  Gio.DBusSignalFlags.NONE, self._props)
        self.bus.signal_subscribe(BLUEZ, "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved", "/", None,
                                  Gio.DBusSignalFlags.NONE, self._removed)
        self.scan()
        return True

    def _objects(self) -> dict:
        try:
            return self.bus.call_sync(BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None, None,
                                      self.Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
        except self.GLib.Error as e:
            log.info("микрофон пульта: BlueZ недоступен (%s)", e.message)
            return {}

    def scan(self):
        """Найти подключённые пульты с ATVV и подписаться на их сообщения."""
        objs = self._objects()
        found: dict[str, dict] = {}
        for path, ifs in objs.items():
            c = ifs.get(CHAR_IFACE)
            if c and c.get("UUID") in (TX, RX, CTL):
                found.setdefault(path.rsplit("/", 2)[0], {})[c["UUID"]] = path
        for dpath, chars in found.items():
            d = objs.get(dpath, {}).get(DEV_IFACE) or {}
            if len(chars) < 3 or not d.get("Connected") or not d.get("ServicesResolved"):
                continue
            with self.lock:
                if dpath in self.devices:
                    continue
                dev = self.devices[dpath] = Device(dpath, str(d.get("Alias") or d.get("Name") or "Bluetooth"),
                                                   str(d.get("Address") or ""), chars)
            self.handle("connected", dpath)
            self._attach(dev)

    def _attach(self, dev: Device):
        for ch in (dev.ctl, dev.rx):
            try:
                self.bus.call_sync(BLUEZ, ch, CHAR_IFACE, "StartNotify", None, None, self.Gio.DBusCallFlags.NONE, 5000, None)
            except self.GLib.Error as e:
                if "In Progress" not in e.message and "Already" not in e.message:
                    log.warning("микрофон пульта %s: уведомления не включились: %s", dev.name, e.message)
        log.info("микрофон пульта %s (%s): подключён, запрос возможностей", dev.name, dev.address)
        self._write(dev, GET_CAPS)

    def _forget(self, dpath: str):
        with self.lock:
            dev = self.devices.pop(dpath, None)
        if dev:
            log.info("микрофон пульта %s: отключён", dev.name)
            self.handle("disconnected", dpath)

    def _removed(self, _bus, _sender, _path, _iface, _sig, params):
        path, ifaces = params.unpack()
        if DEV_IFACE in ifaces:
            self._forget(path)

    def _props(self, _bus, _sender, path, _iface, _sig, params):
        iface, changed, _inv = params.unpack()
        if iface == CHAR_IFACE and "Value" in changed:
            dev = self.devices.get(path.rsplit("/", 2)[0])
            if dev is None:
                return
            data = bytes(changed["Value"])
            if path == dev.rx:
                self.audio(dev, data)
            elif path == dev.ctl:
                self.ctl(dev, data)
        elif iface == DEV_IFACE and ("Connected" in changed or "ServicesResolved" in changed):
            if changed.get("Connected") is False or changed.get("ServicesResolved") is False:
                self._forget(path)
            else:
                self.scan()

    def _write(self, dev: Device, data: bytes) -> bool:
        try:
            self.bus.call_sync(BLUEZ, dev.tx, CHAR_IFACE, "WriteValue",
                               self.GLib.Variant("(aya{sv})", (data, {})), None, self.Gio.DBusCallFlags.NONE, 3000, None)
            return True
        except self.GLib.Error as e:
            log.warning("микрофон пульта %s: команда %s не отправлена: %s", dev.name, data.hex(), e.message)
            return False

    # ---------- протокол ----------
    def ctl(self, dev: Device, data: bytes):
        if not data:
            return
        op = data[0]
        if op == CAPS_RESP and len(data) >= 7:
            dev.caps = {"version": data[1:3].hex(), "codecs": data[3], "model": data[4],
                        "frame_size": int.from_bytes(data[5:7], "big")}
            log.info("микрофон пульта %s: возможности %s", dev.name, dev.caps)
        elif op == AUDIO_START:
            again = dev.state == "streaming" and len(data) >= 4 and data[3] != dev.sid
            dev.sid = data[3] if len(data) >= 4 else 0xFF
            dev.adpcm.reset()
            self.frames = 0
            log.info("микрофон пульта %s: AUDIO_START %s", dev.name, data.hex())
            if again:               # нажали ещё раз во время записи: пульт начал новый поток
                self.on_press()
            self.handle("streaming", dev.path)
        elif op == START_SEARCH:
            log.info("микрофон пульта %s: START_SEARCH (состояние %s)", dev.name, dev.state)
            if dev.state in LIVE:
                self.on_press()     # повторное нажатие: «фраза закончена», микрофон закроет запись
            elif self._write(dev, MIC_OPEN):
                self.handle("opening", dev.path)
        elif op == AUDIO_SYNC and len(data) >= 7:
            dev.adpcm.reset(int.from_bytes(data[4:6], "big", signed=True), data[6])
        elif op == AUDIO_STOP:
            log.info("микрофон пульта %s: AUDIO_STOP %s, кадров %d", dev.name, data.hex(), self.frames)
            self.handle("connected", dev.path)
        elif op == MIC_OPEN_ERROR:
            log.warning("микрофон пульта %s: ошибка открытия %s", dev.name, data.hex())
            self.handle("connected", dev.path)
        else:
            log.info("микрофон пульта %s: сообщение %s", dev.name, data.hex())

    def audio(self, dev: Device, data: bytes):
        if dev.state not in LIVE:
            return
        self.frames += 1
        pcm = dev.adpcm.decode(data)
        with self.lock:
            sink = self.sink
            if sink is not None:
                try:
                    os.write(sink.w, pcm)
                except OSError:
                    pass            # запись не успевает или уже закрыта — кадр теряется, ждать нельзя

    def handle(self, state: str, dpath: str = ""):
        """Новое состояние микрофона → нажатие или отпускание."""
        with self.lock:
            was = self.state.get(dpath, "")
            self.state[dpath] = state
            if dpath in self.devices:
                self.devices[dpath].state = "connected" if state == "disconnected" else state
            own = self.opened
            if state not in LIVE:
                self.opened = False
        if state in LIVE and was not in LIVE and not own:
            self.on_press()
        elif state not in LIVE and was in LIVE:
            self.on_release()

    # ---------- запросы (из рабочего потока) ----------
    def info(self) -> dict | None:
        """Подключённый пульт: {bus, source, name, state, address} или None."""
        with self.lock:
            dev = next(iter(self.devices.values()), None)
            if dev is None:
                return None
            return {"bus": dev.path, "source": "atvv:" + dev.path, "state": dev.state, "address": dev.address,
                    "name": dev.name.upper()}

    def stream(self) -> Stream:
        """Звук пульта для записи; прежний поток закрывается."""
        s = Stream(self)
        with self.lock:
            old, self.sink = self.sink, s
        if old:
            old.close()
        return s

    def _detach(self, s: Stream):
        with self.lock:
            if self.sink is s:
                self.sink = None

    def open(self, info: dict) -> bool:
        dev = self.devices.get(info["bus"])
        if dev is None:
            return False
        with self.lock:
            self.opened = True
        if self._write(dev, MIC_OPEN):
            self.handle("opening", dev.path)
            return True
        with self.lock:
            self.opened = False
        return False

    def close(self, info: dict) -> None:
        """Закрыть микрофон: пульт перестаёт передавать звук и бережёт батарею."""
        dev = self.devices.get(info["bus"])
        if dev is not None and dev.state in LIVE:
            self._write(dev, bytes([0x0D, dev.sid]))
