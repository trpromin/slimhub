"""Дисковый кэш картинок Фильмотеки и Фотографий (без GTK: им пользуется и прогрев, slimhub.warm)."""
from __future__ import annotations

import hashlib
import threading


class ImageCache:
    """Картинки на диске: ключ — сервер + путь с тегом (тег меняется вместе с картинкой)."""

    def __init__(self, root, limit_mb: int = 400):
        self.root = root
        self.limit = limit_mb * 2 ** 20
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.writes = 0

    def key(self, server: str, path: str) -> str:
        return hashlib.sha1((server + path).encode()).hexdigest()

    def has(self, k: str) -> bool:
        return (self.root / k).is_file() and (self.root / (k + ".t")).is_file()

    def get(self, k: str):
        p = self.root / k
        try:
            data = p.read_bytes()
            ctype = (self.root / (k + ".t")).read_text()
            return data, ctype
        except OSError:
            return None

    def put(self, k: str, data: bytes, ctype: str):
        try:
            (self.root / (k + ".t")).write_text(ctype)
            (self.root / k).write_bytes(data)
        except OSError:
            return
        with self.lock:
            self.writes += 1
            if self.writes % 200 == 0:
                threading.Thread(target=self.trim, daemon=True).start()

    def trim(self):
        files = sorted((f for f in self.root.iterdir() if not f.name.endswith(".t")), key=lambda f: f.stat().st_atime)
        total = sum(f.stat().st_size for f in files)
        for f in files:
            if total <= self.limit * 0.8:
                break
            total -= f.stat().st_size
            for x in (f, self.root / (f.name + ".t")):
                try:
                    x.unlink()
                except OSError:
                    pass
