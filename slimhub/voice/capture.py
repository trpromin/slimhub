"""Запись фразы с микрофона и определение её конца по тишине.

Звук читает parec (pulseaudio-utils, работает через PipeWire) сразу в память: 16 кГц, моно, 16 бит; файлов нет.
Конец фразы — END_S тишины после речи. Порог подстраивается под шум комнаты и громкость голоса.
"""
from __future__ import annotations

import array
import math
import os
import select
import shutil
import subprocess
import sys
import time

RATE = 16000
FRAME = 480                 # отсчётов в одном шаге: 30 мс
FRAME_S = FRAME / RATE
END_S = 1.1                 # столько тишины после речи — конец фразы
MAX_S = 12.0                # фраза не длиннее
WAIT_SPEECH_S = 6.0         # за это время нужно начать говорить
WAIT_DATA_S = 4.0           # микрофон не дал ни одного отсчёта
PRE_S = 0.4                 # столько звука до начала речи остаётся в записи


class CaptureError(Exception):
    """code: no_mic — микрофона нет или он молчит; silence — речи не было; no_parec — нет программы записи."""

    def __init__(self, code: str, **meta):
        super().__init__(code)
        self.code, self.meta = code, meta      # meta — для журнала: громкость, длительность


def level_db(frame: bytes) -> float:
    """Громкость кадра, дБ относительно полной шкалы (−96 — цифровая тишина)."""
    a = array.array("h")
    a.frombytes(frame[:len(frame) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    if not a:
        return -96.0
    mean = sum(a) / len(a)
    rms = math.sqrt(sum((x - mean) ** 2 for x in a) / len(a))
    return max(-96.0, 20 * math.log10(rms / 32768)) if rms > 0 else -96.0


class Endpoint:
    """Конец фразы. feed(громкость кадра) → None, пока слушаем, затем "end", "silence" или "max"."""

    def __init__(self):
        self.floor = None       # шум комнаты
        self.peak = -96.0
        self.run = 0            # сколько кадров речи подряд
        self.speech = False
        self.quiet = 0.0
        self.t = 0.0
        self.start = None       # с какой секунды началась речь

    def feed(self, db: float) -> str | None:
        self.t += FRAME_S
        # Шум: сразу вниз, вверх — медленно (около 1,5 дБ/с), чтобы голос не приняли за шум
        self.floor = db if self.floor is None else min(db, self.floor + 0.045)
        base = max(self.floor + 8, -52)
        if not self.speech:
            # −35 дБ — уже голос, даже если фраза началась раньше записи и шума комнаты мы не слышали
            self.run = self.run + 1 if db > base or db > -35 else 0
            if self.run >= 4:
                self.speech, self.start = True, max(0.0, self.t - 4 * FRAME_S)
                self.peak = db
            elif self.t >= WAIT_SPEECH_S:
                return "silence"
            return None
        self.peak = max(self.peak, db)
        limit = min(base, self.peak - 14) if self.peak - 14 > -70 else base
        limit = max(limit, self.peak - 26)
        self.quiet = 0.0 if db > limit else self.quiet + FRAME_S
        if self.quiet >= END_S:
            return "end"
        return "max" if self.t >= MAX_S else None


def default_source() -> str | None:
    """Микрофон по умолчанию или None. Монитор выхода (звук телевизора) микрофоном не считается."""
    try:
        r = subprocess.run(["pactl", "get-default-source"], capture_output=True, text=True, timeout=4,
                           env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.TimeoutExpired):
        return None
    name = r.stdout.strip()
    return name if r.returncode == 0 and name and not name.endswith(".monitor") and name != "@DEFAULT_SOURCE@" else None


def parec_argv(source: str) -> list[str]:
    return ["parec", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1", "--latency-msec=60",
            "--client-name=Slimhub", f"--device={source}"]


def record(source: str, stop, finish, on_level=None, argv: list[str] | None = None, stream=None) -> tuple[bytes, dict]:
    """Записать фразу. stop — прервать без результата, finish — фраза закончена (кнопку нажали ещё раз или отпустили).
    stream — готовый источник PCM с fileno() и close() (микрофон пульта, remote.Stream) вместо parec.
    Возвращает (pcm, {seconds, peak, reason}); прервано — (b"", {"reason": "stop"})."""
    p = None
    if stream is None:
        argv = argv or parec_argv(source)
        if not shutil.which(argv[0]):
            raise CaptureError("no_parec")
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    ep, data, rest = Endpoint(), bytearray(), b""
    began, last, reason, finish_at, peak = time.monotonic(), time.monotonic(), None, None, -96.0
    fd = stream.fileno() if p is None else p.stdout.fileno()
    try:
        while reason is None:
            if stop.is_set():
                return b"", {"reason": "stop"}
            now = time.monotonic()
            if finish.is_set() and finish_at is None:
                finish_at = now + 0.25          # хвост, который ещё в буфере
            if finish_at and now >= finish_at:
                reason = "finish"
                break
            ready, _, _ = select.select([fd], [], [], 0.1)
            chunk = os.read(fd, 65536) if ready else None
            if chunk == b"":                    # запись закончилась: пульт отключился, источник пропал
                reason = "eof"
                break
            if not chunk:
                if now - last > (WAIT_DATA_S if not data else 1.5):
                    reason = "eof"
                continue
            last = now
            rest += chunk
            while len(rest) >= FRAME * 2 and reason is None:
                frame, rest = rest[:FRAME * 2], rest[FRAME * 2:]
                data += frame
                db = level_db(frame)
                peak = max(peak, db)
                if on_level:
                    on_level(db)
                reason = ep.feed(db)
    finally:
        if p is None:
            stream.close()
        else:
            p.terminate()
            try:
                p.wait(1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            p.stdout.close()
    if not data:
        raise CaptureError("no_mic", reason=reason)
    if not ep.speech:
        raise CaptureError("no_mic" if peak <= -90 else "silence", peak=round(peak, 1), floor=ep.floor and round(ep.floor, 1),
                           seconds=round(len(data) / 2 / RATE, 2))
    cut = max(0, int((ep.start - PRE_S) / FRAME_S)) * FRAME * 2
    pcm = bytes(data[cut:])
    return pcm, {"seconds": round(len(pcm) / 2 / RATE, 2), "peak": round(peak, 1), "reason": reason,
                 "wall": round(time.monotonic() - began, 2)}
