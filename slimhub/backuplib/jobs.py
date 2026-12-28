"""slimhub-backup: ход операции для интерфейса и блокировка."""
from __future__ import annotations

import fcntl
import os
import time

from . import core


# ---------------------------------------------------------------- ход операции

class Job:
    """Ход операции для окна (job.json). steps — первая часть: пока она идёт, программы могут быть остановлены
    и окно не закрывается. bg — фоновая часть (большие файлы, фото, фильмы, музыка): state уже done, bgActive.

    У этапа: est — прикидка в секундах; unit "s" (только время) или "B" (байты: done из total). Остаток времени окно
    считает само по настоящей скорости; started — когда этап начался."""
    SAVE_EVERY = 2.0

    def __init__(self, kind: str, steps: list, bg: list | None = None, limit: dict | None = None):
        self.data = {"kind": kind, "state": "running", "steps": [self._item(s) for s in steps],
                     "bg": [self._item(s) for s in bg or []], "bgActive": False, "limit": core.norm_limit(limit),
                     "started": time.time(), "finished": None, "error": None, "result": None, "pid": os.getpid()}
        self.saved = 0.0
        self.save()

    @staticmethod
    def _item(s) -> dict:
        x = {"id": s, "status": "wait"} if isinstance(s, str) else {"status": "wait", **s}
        x.setdefault("unit", "s")
        x.setdefault("est", core.STEP_EST.get(x["id"].split(":")[0], 60))
        x["est"] = max(1, int(x["est"]))
        x.setdefault("done", 0)
        x.setdefault("total", x["est"] if x["unit"] == "s" else 0)
        return x

    def save(self):
        self.saved = time.monotonic()
        # ограничение могли изменить на ходу (команда limit правит и job.json): не затираем его своим снимком
        self.data["limit"] = core.current_limit(self.data.get("limit"))
        core.write_json(core.RUN / "job.json", self.data, 0o644)

    def _list(self, sid: str) -> list:
        return self.data["steps"] if any(s["id"] == sid for s in self.data["steps"]) else self.data["bg"]

    def find(self, sid: str) -> dict | None:
        return next((s for s in self.data["steps"] + self.data["bg"] if s["id"] == sid), None)

    def step(self, sid: str, status: str = "run"):
        for s in self._list(sid):
            if status == "run" and s["status"] == "run":
                s["status"] = "ok"
            if s["id"] == sid:
                s["status"] = status
                if status == "run":
                    s["started"] = time.time()
        self.save()

    def plan(self, sid: str, **kw):
        """Уточнить этап: сколько байт, прикидка времени, облако."""
        x = self.find(sid)
        if x:
            x.update(kw)
            if x["unit"] == "s" and "est" in kw:
                x["total"] = x["est"]
            self.save()

    def set_bg(self, items: list):
        self.data["bg"] = [self._item(s) for s in items]
        self.save()

    def progress(self, sid: str, done: int, total: int | None = None):
        x = self.find(sid)
        if not x:
            return
        x["done"] = int(done)
        if total:
            x["total"] = int(total)
        if x["total"] < x["done"]:
            x["total"] = x["done"]
        if time.monotonic() - self.saved >= self.SAVE_EVERY:
            self.save()

    def drop(self, *ids: str):
        """Этапы, которые не понадобились."""
        for k in ("steps", "bg"):
            self.data[k] = [s for s in self.data[k] if s["id"] not in ids]
        self.save()

    def background(self, result: dict | None = None):
        """Первая часть позади: программы работают, окно можно закрыть, дальше — фон."""
        for s in self.data["steps"]:
            if s["status"] in ("run", "wait"):
                s["status"] = "ok"
        self.data.update(state="done", bgActive=any(s["status"] == "wait" for s in self.data["bg"]))
        if result is not None:
            self.data["result"] = result
        self.save()

    def finish(self, result: dict | None = None):
        for s in self.data["steps"] + self.data["bg"]:
            if s["status"] in ("run", "wait"):
                s["status"] = "ok"
        self.data.update(state="done", bgActive=False, finished=time.time(), result=result)
        self.save()

    def fail(self, err: core.BackupError, result: dict | None = None):
        for s in self.data["steps"] + self.data["bg"]:
            if s["status"] == "run":
                s["status"] = "error"
        self.data.update(state="error", bgActive=False, finished=time.time(), error=err.as_dict(), result=result)
        self.save()


class Meter:
    """Ход этапа из нескольких команд restic: сделанное прошлыми командами плюс текущая."""

    def __init__(self, job: Job, sid: str, total: int = 0, seen=None):
        self.job, self.sid, self.base, self.total, self.seen = job, sid, 0, total, seen

    def part(self, planned: int):
        """Обратный вызов для одной команды (planned — её объём) и функция «команда закончилась»."""
        start, seen = self.base, [max(0, int(planned or 0))]

        def cb(done: int, total: int | None = None):
            if total:
                seen[0] = total
            self.job.progress(self.sid, start + min(done, seen[0] or done), max(self.total, start + seen[0]))
            if self.seen:
                self.seen(self.job.find(self.sid)["done"])

        def end():
            self.base = start + seen[0]
            self.job.progress(self.sid, self.base, max(self.total, self.base))
        return cb, end


class Lock:
    """Одновременно идёт одна операция."""

    def __init__(self):
        self.f = open(core.ensure_run() / "lock", "w")

    def acquire(self, wait: int = 0):
        for left in range(wait, -1, -1):
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError:
                if not left:
                    raise core.BackupError("busy")
                time.sleep(1)

    def release(self):
        fcntl.flock(self.f, fcntl.LOCK_UN)
