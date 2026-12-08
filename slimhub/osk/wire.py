"""Минимальный клиент протокола Wayland на чистом Python (без pywayland и libwayland).

Экранной клавиатуре нужны три расширения, которых нет в GTK: zwp_input_method_v2 (вставка текста
в поле ввода другой программы), его захват клавиатуры и zwp_virtual_keyboard_v1 (нажатия Enter,
Backspace, стрелок). Сообщений немного, поэтому протокол разобран здесь вручную: сокет Unix,
заголовок «объект, размер << 16 | код», аргументы по 4 байта, дескрипторы файлов через SCM_RIGHTS.

Сигнатуры аргументов (как в XML протоколов):
  i — int, u — uint, f — fixed 24.8, s — строка, o — объект, a — массив,
  h — дескриптор файла, n — новый объект известного типа, N — новый объект с именем
  интерфейса и версией (только wl_registry.bind).
"""
from __future__ import annotations

import array
import errno
import logging
import os
import socket
import struct
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger(__name__)


class WaylandError(Exception):
    """Ошибка протокола от сервера или обрыв соединения."""


@dataclass(frozen=True)
class Interface:
    name: str
    version: int
    requests: tuple = ()   # ((имя, сигнатура, тип нового объекта | None), …) — индекс = код
    events: tuple = ()     # ((имя, сигнатура), …)

    def request(self, name: str) -> tuple[int, str, "Interface | None"]:
        for op, (n, sig, new) in enumerate(self.requests):
            if n == name:
                return op, sig, new
        raise KeyError(f"{self.name}.{name}")


# ---------------------------------------------------------------- базовые интерфейсы
WL_CALLBACK = Interface("wl_callback", 1, events=(("done", "u"),))
WL_REGISTRY = Interface(
    "wl_registry", 1,
    requests=(("bind", "uN", None),),
    events=(("global", "usu"), ("global_remove", "u")),
)
WL_DISPLAY = Interface(
    "wl_display", 1,
    requests=(("sync", "n", WL_CALLBACK), ("get_registry", "n", WL_REGISTRY)),
    events=(("error", "ous"), ("delete_id", "u")),
)
WL_SEAT = Interface(
    "wl_seat", 1,
    requests=(),
    events=(("capabilities", "u"), ("name", "s")),
)


# ---------------------------------------------------------------- кодирование
def _pad(n: int) -> int:
    return (n + 3) & ~3


def encode_args(sig: str, args: tuple) -> tuple[bytes, list[int]]:
    out = bytearray()
    fds: list[int] = []
    if len(sig) != len(args):
        raise TypeError(f"ожидалось {len(sig)} аргументов, получено {len(args)}")
    for code, val in zip(sig, args):
        if code == "i":
            out += struct.pack("=i", int(val))
        elif code in "uon":
            out += struct.pack("=I", int(val) & 0xFFFFFFFF)
        elif code == "f":
            out += struct.pack("=i", int(round(float(val) * 256)))
        elif code == "s":
            if val is None:
                out += struct.pack("=I", 0)
            else:
                b = str(val).encode("utf-8") + b"\0"
                out += struct.pack("=I", len(b)) + b + b"\0" * (_pad(len(b)) - len(b))
        elif code == "a":
            b = bytes(val)
            out += struct.pack("=I", len(b)) + b + b"\0" * (_pad(len(b)) - len(b))
        elif code == "h":
            fds.append(int(val))
        elif code == "N":
            iface_name, version, new_id = val
            b = iface_name.encode("utf-8") + b"\0"
            out += struct.pack("=I", len(b)) + b + b"\0" * (_pad(len(b)) - len(b))
            out += struct.pack("=II", version, new_id)
        else:
            raise ValueError(f"неизвестный тип аргумента {code!r}")
    return bytes(out), fds


def decode_args(sig: str, data: bytes, fds: list[int]) -> list:
    """Разбор аргументов события. Дескрипторы забираются из начала списка fds."""
    out = []
    pos = 0
    for code in sig:
        if code == "i":
            out.append(struct.unpack_from("=i", data, pos)[0]); pos += 4
        elif code in "uon":
            out.append(struct.unpack_from("=I", data, pos)[0]); pos += 4
        elif code == "f":
            out.append(struct.unpack_from("=i", data, pos)[0] / 256.0); pos += 4
        elif code in "sa":
            n = struct.unpack_from("=I", data, pos)[0]; pos += 4
            raw = data[pos:pos + n]; pos += _pad(n)
            if code == "s":
                out.append(None if n == 0 else raw[:-1].decode("utf-8", "replace"))
            else:
                out.append(bytes(raw))
        elif code == "h":
            if not fds:
                raise WaylandError("сервер не передал дескриптор файла")
            out.append(fds.pop(0))
        else:
            raise ValueError(f"неизвестный тип аргумента {code!r}")
    return out


def encode_message(obj_id: int, opcode: int, payload: bytes) -> bytes:
    return struct.pack("=II", obj_id, ((8 + len(payload)) << 16) | opcode) + payload


# ---------------------------------------------------------------- объекты и соединение
@dataclass(eq=False)
class Proxy:
    conn: "Connection"
    id: int
    iface: Interface
    version: int = 1
    handlers: dict = field(default_factory=dict)
    alive: bool = True

    def on(self, event: str, fn: Callable) -> "Proxy":
        self.handlers[event] = fn
        return self

    def __call__(self, request: str, *args, version: int | None = None):
        """Отправить запрос. Для аргумента «n» передаётся None — объект создаётся здесь и возвращается."""
        return self.conn.request(self, request, *args, version=version)

    def __repr__(self):
        return f"<{self.iface.name}@{self.id}>"


def socket_path() -> str:
    name = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
    if name.startswith("/"):
        return name
    rt = os.environ.get("XDG_RUNTIME_DIR")
    if not rt:
        raise WaylandError("XDG_RUNTIME_DIR не задан")
    return os.path.join(rt, name)


class Connection:
    MAX_FDS = 28

    def __init__(self, path: str | None = None, sock: socket.socket | None = None):
        if sock is None:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
            try:
                sock.connect(path or socket_path())
            except OSError as e:
                sock.close()
                raise WaylandError(f"нет соединения с Wayland: {e}") from e
        self.sock = sock
        self.objects: dict[int, Proxy] = {}
        self._next_id = 2
        self._free_ids: list[int] = []
        self._buf = b""
        self._fds: list[int] = []
        self._out: list[tuple[bytes, list[int]]] = []
        self.display = Proxy(self, 1, WL_DISPLAY)
        self.objects[1] = self.display
        self.display.on("error", self._on_error)
        self.display.on("delete_id", self._on_delete_id)
        self.closed = False

    # -- идентификаторы
    def _alloc(self, iface: Interface, version: int) -> Proxy:
        oid = self._free_ids.pop(0) if self._free_ids else self._next_id
        if oid == self._next_id:
            self._next_id += 1
        p = Proxy(self, oid, iface, version)
        self.objects[oid] = p
        return p

    def _on_error(self, obj_id, code, message):
        obj = self.objects.get(obj_id)
        raise WaylandError(f"ошибка протокола: {obj or obj_id} код {code}: {message}")

    def _on_delete_id(self, oid):
        p = self.objects.pop(oid, None)
        if p is not None:
            p.alive = False
        self._free_ids.append(oid)

    def forget(self, proxy: Proxy) -> None:
        """Объект уничтожен запросом-деструктором: события для него больше не ждём."""
        proxy.alive = False

    # -- запросы
    def request(self, proxy: Proxy, name: str, *args, version: int | None = None):
        op, sig, new_iface = proxy.iface.request(name)
        args = list(args)
        created = None
        for i, code in enumerate(sig):
            if code == "n":
                created = self._alloc(new_iface, version or proxy.version)
                args[i] = created.id
            elif code == "N":
                iface, ver = args[i]
                created = self._alloc(iface, ver)
                args[i] = (iface.name, ver, created.id)
            elif code == "o":
                args[i] = 0 if args[i] is None else args[i].id
        payload, fds = encode_args(sig, tuple(args))
        self._out.append((encode_message(proxy.id, op, payload), fds))
        self.flush()
        return created

    def flush(self) -> None:
        while self._out:
            data, fds = self._out[0]
            anc = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))] if fds else []
            try:
                sent = self.sock.sendmsg([data], anc)
            except BlockingIOError:
                return
            except OSError as e:
                self.closed = True
                raise WaylandError(f"соединение с Wayland потеряно: {e}") from e
            if sent < len(data):
                # Дескрипторы ушли с первой частью сообщения.
                self._out[0] = (data[sent:], [])
            else:
                self._out.pop(0)

    # -- события
    def fileno(self) -> int:
        return self.sock.fileno()

    def read(self, block: bool = True) -> bool:
        """Прочитать доступные данные. False — соединение закрыто."""
        fds = array.array("i")
        try:
            self.sock.setblocking(block)
            data, anc, _flags, _addr = self.sock.recvmsg(
                65536, socket.CMSG_SPACE(self.MAX_FDS * fds.itemsize))
        except BlockingIOError:
            return True
        except OSError as e:
            if e.errno == errno.EINTR:
                return True
            self.closed = True
            return False
        finally:
            try:
                self.sock.setblocking(True)
            except OSError:
                pass
        for level, typ, payload in anc:
            if level == socket.SOL_SOCKET and typ == socket.SCM_RIGHTS:
                fds.frombytes(payload[: len(payload) - (len(payload) % fds.itemsize)])
        self._fds.extend(fds)
        if not data:
            self.closed = True
            return False
        self._buf += data
        return True

    def dispatch_pending(self) -> int:
        n = 0
        while len(self._buf) >= 8:
            obj_id, word = struct.unpack_from("=II", self._buf, 0)
            size, opcode = word >> 16, word & 0xFFFF
            if size < 8:
                raise WaylandError(f"неверный размер сообщения {size}")
            if len(self._buf) < size:
                break
            body = self._buf[8:size]
            self._buf = self._buf[size:]
            n += 1
            obj = self.objects.get(obj_id)
            if obj is None:
                # Событие для уже уничтоженного объекта. Дескрипторы в нём не разобрать без
                # сигнатуры — у наших интерфейсов такое бывает только у keymap, его закрываем ниже.
                log.debug("событие для неизвестного объекта %s", obj_id)
                continue
            if opcode >= len(obj.iface.events):
                log.debug("неизвестное событие %s.%s", obj.iface.name, opcode)
                continue
            name, sig = obj.iface.events[opcode]
            args = decode_args(sig, body, self._fds)
            fn = obj.handlers.get(name)
            if fn is None or not obj.alive:
                for code, a in zip(sig, args):
                    if code == "h":
                        os.close(a)
                continue
            fn(*args)
        return n

    def dispatch(self, block: bool = True) -> bool:
        ok = self.read(block)
        self.dispatch_pending()
        return ok

    def roundtrip(self) -> None:
        done = []
        cb = self.display("sync", None)
        cb.on("done", lambda _d: done.append(True))
        while not done:
            if not self.dispatch(block=True):
                raise WaylandError("сервер Wayland закрыл соединение")

    def close(self) -> None:
        for fd in self._fds:
            try:
                os.close(fd)
            except OSError:
                pass
        self._fds.clear()
        try:
            self.sock.close()
        finally:
            self.closed = True


def get_globals(conn: Connection) -> tuple[Proxy, dict[str, tuple[int, int]]]:
    """Список глобальных объектов сервера: имя интерфейса → (номер, версия)."""
    globs: dict[str, tuple[int, int]] = {}
    reg = conn.display("get_registry", None)
    reg.on("global", lambda name, iface, ver: globs.setdefault(iface, (name, ver)))
    reg.on("global_remove", lambda name: None)
    conn.roundtrip()
    return reg, globs


def bind(conn: Connection, reg: Proxy, globs: dict, iface: Interface, version: int | None = None) -> Proxy:
    if iface.name not in globs:
        raise WaylandError(f"композитор не поддерживает {iface.name}")
    name, server_ver = globs[iface.name]
    ver = min(version or iface.version, server_ver)
    return reg("bind", name, (iface, ver))
