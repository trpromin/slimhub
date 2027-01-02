"""Клиент WebSocket для местной службы: текстовые сообщения, ответы на ping. Только стандартная библиотека.

Нужен плееру Spotify (soloist.py): его команды идут по ws://127.0.0.1. TLS, сжатия и подпротоколов здесь нет.
"""
from __future__ import annotations

import base64
import hashlib
import os
import select
import socket
import struct
import threading
import time

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_FRAME = 8 * 2 ** 20


class WsClosed(Exception):
    """Соединение закрыто или сорвалось."""


class WebSocket:
    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.buf = b""
        self.parts: list[bytes] = []
        self.wlock = threading.Lock()
        try:
            self.sock = socket.create_connection((host, port), timeout)
        except OSError as e:
            raise WsClosed(str(e)) from e
        try:
            self._handshake(host, port, timeout)
        except (OSError, WsClosed) as e:
            self.sock.close()
            raise WsClosed(str(e)) from e

    def _handshake(self, host: str, port: int, timeout: float):
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        end = time.monotonic() + timeout
        while b"\r\n\r\n" not in self.buf:
            if len(self.buf) > 65536 or time.monotonic() > end:
                raise WsClosed("handshake")
            self._more()
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        headers = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in lines[1:])}
        want = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if " 101" not in lines[0] or headers.get("sec-websocket-accept") != want:
            raise WsClosed("handshake refused")

    def _more(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise WsClosed("closed")
        self.buf += chunk

    # ---------- отправка ----------
    def _send(self, op: int, data: bytes):
        n, mask = len(data), os.urandom(4)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else
                                     b"\xfe" + struct.pack("!H", n) if n < 65536 else b"\xff" + struct.pack("!Q", n))
        body = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        try:
            with self.wlock:
                self.sock.sendall(head + mask + body)
        except OSError as e:
            raise WsClosed(str(e)) from e

    def send(self, text: str):
        self._send(1, text.encode())

    # ---------- приём ----------
    def _frame(self):
        """(fin, op, data) или None, если кадр пришёл не целиком."""
        b = self.buf
        if len(b) < 2:
            return None
        n, at = b[1] & 0x7f, 2
        if n == 126:
            if len(b) < 4:
                return None
            n, at = struct.unpack("!H", b[2:4])[0], 4
        elif n == 127:
            if len(b) < 10:
                return None
            n, at = struct.unpack("!Q", b[2:10])[0], 10
        if n > MAX_FRAME:
            raise WsClosed("frame too big")
        if len(b) < at + n:
            return None
        self.buf = b[at + n:]
        return bool(b[0] & 0x80), b[0] & 15, b[at:at + n]

    def recv(self, timeout: float) -> str | None:
        """Следующее сообщение; None — за timeout секунд ничего не пришло."""
        end = time.monotonic() + timeout
        while True:
            f = self._frame()
            if f is None:
                left = end - time.monotonic()
                try:
                    if left <= 0 or not select.select([self.sock], [], [], left)[0]:
                        return None
                    self._more()
                except (OSError, ValueError) as e:       # ValueError — сокет уже закрыт другим потоком
                    raise WsClosed(str(e)) from e
                continue
            fin, op, data = f
            if op == 8:
                raise WsClosed("closed by server")
            if op == 9:
                self._send(10, data)
            elif op in (0, 1):
                self.parts.append(data)
                if fin:
                    text, self.parts = b"".join(self.parts), []
                    return text.decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
