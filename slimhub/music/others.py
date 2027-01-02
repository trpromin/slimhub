"""Чужой звук: музыка замолкает, когда звучать начинает другая программа (видео в браузере, киоск, плеер, приставка).

Слушаем PipeWire: `pw-dump -m` присылает узлы, у которых что-то изменилось. Интересны потоки воспроизведения
(Stream/Output/Audio): running — звучит, idle/suspended — на паузе. Свой mpv узнаём по имени клиента (player.CLIENT),
плееры сервисов (Soloist) — ещё и по номеру процесса.
Потоки, которые звучали уже до начала слежения, не считаются: музыку включили поверх них намеренно. Короткие звуки
(уведомление, щелчок) — тоже: поток должен звучать дольше DELAY. Без звука (muted) — не звучит.

Процесс работает, только пока музыка держит кнопки пульта (service.held): в остальное время слушать незачем.
Нет pw-dump — ничего не происходит: фильмы Slimhub ставят музыку на паузу сами (remote.py, действие yield).
"""
from __future__ import annotations

import json
import logging
import os
import select
import shutil
import subprocess
import threading
import time
from typing import Callable

from .player import CLIENT

log = logging.getLogger(__name__)

DELAY = 1.2          # с: дольше — это воспроизведение, а не короткий звук


class Streams:
    """Кто сейчас звучит. Без процессов и потоков: проверяется отдельно."""

    def __init__(self, delay: float = DELAY, own: Callable[[], set[int]] = set):
        self.delay, self.own = delay, own
        self.pids: dict[int, int] = {}          # клиент PipeWire → его процесс
        self.known: set[int] = set()            # звучат, но музыку не прерывают: были раньше или уже сработали
        self.since: dict[int, tuple[float, str]] = {}   # начали звучать: когда и кто
        self.first = True

    def feed(self, objs, now: float):
        for o in objs if isinstance(objs, list) else []:
            if not isinstance(o, dict) or not isinstance(o.get("id"), int):
                continue
            i, info = o["id"], o.get("info")
            p = (info or {}).get("props") or {}
            if str(o.get("type") or "").endswith(":Client"):
                self.pids[i] = self._pid(p)
            if not info or p.get("media.class") != "Stream/Output/Audio":
                self._quiet(i)                   # узел исчез, или его номер достался другому объекту
                continue
            names = (p.get("application.name"), p.get("node.name"))
            muted = any(x.get("mute") for x in (info.get("params") or {}).get("Props") or [] if isinstance(x, dict))
            mine = CLIENT in names or bool({self._pid(p), self.pids.get(p.get("client.id"), 0)} & self.own())
            if mine or info.get("state") != "running" or muted:
                self._quiet(i)
            elif self.first:
                self.known.add(i)
            elif i not in self.known and i not in self.since:
                self.since[i] = (now, str(names[0] or names[1] or "?"))
        self.first = False

    @staticmethod
    def _pid(p: dict) -> int:
        try:
            return int(p.get("pipewire.sec.pid") or p.get("application.process.id") or 0)
        except (TypeError, ValueError):
            return 0

    def _quiet(self, i: int):
        self.known.discard(i)
        self.since.pop(i, None)

    def due(self, now: float) -> str | None:
        """Имя программы, которая звучит дольше DELAY (один раз за каждый запуск звука), или None."""
        for i, (t, name) in list(self.since.items()):
            if now - t >= self.delay:
                del self.since[i]
                self.known.add(i)
                return name
        return None

    def wait(self, now: float) -> float | None:
        return max(0.0, min(t for t, _ in self.since.values()) + self.delay - now) if self.since else None


class OtherAudio:
    def __init__(self, on_other: Callable[[str], None], argv: list[str] | None = None, delay: float = DELAY,
                 own: Callable[[], set[int]] = set):
        self.on_other, self.delay, self.own = on_other, delay, own
        self.argv = argv or ["pw-dump", "-m", "-N"]
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def watch(self, on: bool):
        with self.lock:
            if on == (self.proc is not None and self.proc.poll() is None):
                return
            if not on:
                p, self.proc = self.proc, None
                p.terminate()
                return
            if not shutil.which(self.argv[0]):
                return
            try:
                self.proc = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError as e:
                log.warning("слежение за звуком: %s", e)
                return
            threading.Thread(target=self._read, args=(self.proc,), daemon=True, name="music-others").start()

    def _read(self, proc: subprocess.Popen):
        st, dec, buf, fd = Streams(self.delay, self.own), json.JSONDecoder(), "", proc.stdout.fileno()
        raw = b""
        while True:
            ready, _, _ = select.select([fd], [], [], st.wait(time.monotonic()))
            if ready:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                raw += chunk
                try:
                    buf, raw = buf + raw.decode(), b""
                except UnicodeDecodeError:
                    continue                      # буква разорвана между порциями — ждём остаток
                while (buf := buf.lstrip()):
                    try:
                        objs, end = dec.raw_decode(buf)
                    except ValueError:
                        break                     # список пришёл не целиком
                    st.feed(objs, time.monotonic())
                    buf = buf[end:]
            name = st.due(time.monotonic())
            if name and self.proc is proc:
                log.info("звучит другая программа (%s): музыка на паузе", name)
                try:
                    self.on_other(name)
                except Exception:  # noqa: BLE001
                    log.exception("другой звук")
        proc.stdout.close()
        proc.wait()
