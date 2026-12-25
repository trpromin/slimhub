"""Совпадающие файлы: при копировании на сервере нашёлся файл с тем же именем, но другой. Решает пользователь.

Общая часть помощников slimhub-files (filesctl.py) и slimhub-storage (storagectl.py), лежит рядом с каждым из них.
Копирование такие файлы не трогает и записывает их сюда; окно «Совпадающие файлы» (web/conflicts.js) показывает обе
стороны и передаёт решение: keep — не заменять, replace — заменить, both — оставить оба (новый получит имя «… (2)»).
Нерешённое хранится на диске, переживает перезагрузку и видно в блоке «Требует внимания».

Запись (batch): {id, ts, …откуда и куда — поля помощника, items: [{n, rel, new: {size, mtime}, old: {size, mtime} | {dir}}]}.
Только стандартная библиотека.
"""
from __future__ import annotations

import fcntl
import json
import os
import secrets
import stat
import time
from pathlib import Path

CHOICES = ("keep", "replace", "both")
MTIME_SLACK = 2.0            # FAT хранит время с точностью до 2 секунд


def look(path) -> dict | None:
    """Что лежит по этому пути: {size, mtime}, для папки — ещё dir. Нет ничего — None. Ссылка не раскрывается."""
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    out = {"size": st.st_size, "mtime": st.st_mtime}
    if stat.S_ISDIR(st.st_mode):
        out.update(dir=True, size=0)
    elif not stat.S_ISREG(st.st_mode):
        out["mtime"] = 0                                    # ссылка или устройство: с файлом не совпадает
    return out


def same(new: dict, old: dict) -> bool:
    """Тот же файл, скопированный раньше: размер и время изменения совпадают. Спрашивать не о чем."""
    return not old.get("dir") and new["size"] == old["size"] and abs(new["mtime"] - old["mtime"]) <= MTIME_SLACK


def free_name(path: Path) -> Path:
    """Свободное имя рядом: «Фильм (2).mkv», «Фильм (3).mkv»…"""
    n = 2
    while True:
        p = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not os.path.lexists(p):
            return p
        n += 1


class Store:
    """Список нерешённых совпадений в одном файле JSON."""

    def __init__(self, path: Path, mode: int = 0o600):
        self.path, self.mode = Path(path), mode
        self._seen: tuple | None = None
        self._count = 0

    def _lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        f = open(self.path.with_suffix(".lock"), "w")
        fcntl.flock(f, fcntl.LOCK_EX)
        return f

    def batches(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [b for b in data if isinstance(b, dict) and b.get("id") and isinstance(b.get("items"), list)] \
            if isinstance(data, list) else []

    def _write(self, data: list[dict]) -> None:
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump([b for b in data if b["items"]], f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, self.mode)
        os.replace(tmp, self.path)

    def count(self) -> int:
        """Сколько файлов ждут решения. Файл перечитывается, только если изменился: лаунчер спрашивает раз в 3 с."""
        try:
            st = os.stat(self.path)
        except OSError:
            return 0
        key = (st.st_mtime_ns, st.st_size, st.st_ino)
        if key != self._seen:
            self._seen, self._count = key, sum(len(b["items"]) for b in self.batches())
        return self._count

    def get(self, bid) -> dict | None:
        return next((b for b in self.batches() if b["id"] == bid), None)

    def add(self, where: dict, items: list[dict]) -> dict:
        """where — откуда и куда (одинаковое where — то же копирование ещё раз: новые сведения заменяют прежние)."""
        batch = {"id": secrets.token_hex(6), "ts": time.time(), **where,
                 "items": [{"n": n, **x} for n, x in enumerate(items)]}
        rels = {x["rel"] for x in items}
        with self._lock():
            data = self.batches()
            for b in data:
                if all(b.get(k) == v for k, v in where.items()):
                    b["items"] = [x for x in b["items"] if x["rel"] not in rels]
            self._write([*data, batch])
        return batch

    def settle(self, bid: str, numbers) -> None:
        """Эти файлы решены: из списка они уходят."""
        done = set(numbers)
        with self._lock():
            data = self.batches()
            for b in data:
                if b["id"] == bid:
                    b["items"] = [x for x in b["items"] if x["n"] not in done]
            self._write(data)


def picked(store: Store, picks) -> list[tuple[dict, list[tuple[dict, str]]]]:
    """Решения пользователя [{id, all?, choices?: {n: решение}}] → [(запись, [(файл, решение)])]. ValueError — неверный запрос.
    Файл, о котором ничего не сказано, остаётся в списке. Папку файлом не заменяем: такой файл тоже остаётся."""
    if not isinstance(picks, list) or not picks:
        raise ValueError("picks")
    out = []
    for p in picks:
        if not isinstance(p, dict):
            raise ValueError("picks")
        every, some = p.get("all"), p.get("choices") or {}
        if not isinstance(some, dict) or any(c not in CHOICES for c in [*some.values(), *([every] if every else [])]):
            raise ValueError("choice")
        batch = store.get(p.get("id"))
        if not batch:
            continue                                        # уже решено в другом окне
        rows = [(x, some.get(str(x["n"]), every)) for x in batch["items"]]
        rows = [(x, c) for x, c in rows if c and not (c == "replace" and x["old"].get("dir"))]
        if rows:
            out.append((batch, rows))
    return out
