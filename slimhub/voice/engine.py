"""Распознавание: процесс worker.py с моделью в памяти (около 800 МБ).

Процесс запускается по нажатию кнопки, пока пользователь говорит, и живёт IDLE_S после последней фразы: следующая
распознаётся без загрузки модели, а в остальное время память свободна.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

from . import update

log = logging.getLogger(__name__)

WORKER = Path(__file__).resolve().parent / "worker.py"
IDLE_S = 600
LOAD_S = 60         # первая загрузка с медленного диска
RUN_S = 15
NICE = 10            # приоритет процесса распознавания: ниже окон лаунчера и «Музыки»


class EngineError(Exception):
    """code: not_installed | broken | timeout"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


class Worker:
    def __init__(self, python: str, model: str, threads: int | None = None):
        argv = [python, "-I", str(WORKER), model] + ([str(threads)] if threads else [])
        self.python, self.model = python, model
        # Пониженный приоритет: распознавание уступает процессор интерфейсу (иначе окна WebKit подвисают на время фразы)
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", preexec_fn=lambda: os.nice(NICE))
        self.q: queue.Queue = queue.Queue()
        self.n = 0
        self.ready: dict | None = None
        threading.Thread(target=self._read, daemon=True, name="voice-worker").start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                self.q.put(json.loads(line))
            except ValueError:
                continue
        self.q.put(None)

    def _next(self, timeout: float, stop=None) -> dict:
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if stop is not None and stop.is_set():
                raise EngineError("stopped")
            if left <= 0:
                raise EngineError("timeout")
            try:
                r = self.q.get(timeout=min(0.2, left))
            except queue.Empty:
                continue
            if r is None:
                raise EngineError("broken", f"exit {self.proc.poll()}")
            return r

    def wait_ready(self, stop=None) -> dict:
        if self.ready is None:
            r = self._next(LOAD_S, stop)
            if r.get("error"):
                raise EngineError("broken", r["error"])
            self.ready = r
        return self.ready

    def recognize(self, pcm: bytes, hotwords: list[str] | None = None, stop=None) -> dict:
        self.wait_ready(stop)
        self.n += 1
        try:
            self.proc.stdin.write(json.dumps({"id": self.n, "pcm": base64.b64encode(pcm).decode(),
                                              "hotwords": hotwords or []}) + "\n")
            self.proc.stdin.flush()
        except OSError as e:
            raise EngineError("broken", str(e)) from None
        end = time.monotonic() + RUN_S
        while True:
            r = self._next(end - time.monotonic(), stop)
            if r.get("id") == self.n:       # ответ на прерванный прежний запрос пропускаем
                if r.get("error"):
                    raise EngineError("broken", r["error"])
                return r

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


class Engine:
    """Один процесс распознавания на лаунчер."""

    def __init__(self):
        self.lock = threading.Lock()
        self.worker: Worker | None = None
        self.used = 0.0

    def _get(self) -> Worker:
        with self.lock:
            tools = update.tools()
            if not tools.get("python") or not tools.get("model"):
                raise EngineError("not_installed")
            w = self.worker
            if w and w.proc.poll() is None and (w.python, w.model) == (tools["python"], tools["model"]):
                self.used = time.monotonic()
                return w
            if w:
                w.close()
            try:
                self.worker = Worker(tools["python"], tools["model"])
            except OSError as e:
                raise EngineError("broken", str(e)) from None
            self.used = time.monotonic()
            threading.Thread(target=self._idle, args=(self.worker,), daemon=True, name="voice-idle").start()
            return self.worker

    def _idle(self, w: Worker):
        while w.proc.poll() is None:
            time.sleep(15)
            with self.lock:
                if self.worker is w and time.monotonic() - self.used > IDLE_S:
                    self.worker = None
                    w.close()

    def warm(self):
        """Начать загрузку модели заранее (пользователь ещё говорит)."""
        try:
            self._get()
        except EngineError as e:
            log.info("распознавание: %s", e)

    def recognize(self, pcm: bytes, hotwords: list[str] | None = None, stop=None) -> dict:
        w = self._get()
        try:
            r = w.recognize(pcm, hotwords, stop)
        except EngineError as e:
            if e.code != "stopped":         # завис или упал: следующая попытка начнётся с нового процесса
                log.warning("распознавание: %s %s", e.code, e)
                with self.lock:
                    if self.worker is w:
                        self.worker = None
                w.close()
            raise
        self.used = time.monotonic()
        return r

    def close(self):
        with self.lock:
            w, self.worker = self.worker, None
        if w:
            w.close()
