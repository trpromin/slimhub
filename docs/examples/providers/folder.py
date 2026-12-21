"""Пример модуля источника для «Фильмотеки»: видеофайлы из папки на этом компьютере.

Установка:
    mkdir -p ~/.config/slimhub/providers
    cp folder.py ~/.config/slimhub/providers/
После перезапуска Фильмотеки в «Добавить источник» появится тип «Папка с видео».

Модуль показывает, как устроен источник (см. docs/11-cinema.md, «Модули источников»):
  · PROVIDER — подкласс Provider с описанием типа (TYPE, TITLE, FIELDS, CAPS);
  · cmd_views / cmd_items / cmd_detail — каталог в том же формате, что у Jellyfin;
  · test() — проверка для кнопки «Проверить подключение»;
  · play() — запуск mpv через player.play_url и сохранение позиции через report.
Каждый файл — фильм; название и год берутся из имени файла: «Маяк (2023).mkv».
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from slimhub.cinema.providers import Provider, ProviderError

VIDEO = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".webm", ".ts", ".m2ts", ".wmv", ".mpg", ".mpeg"}
MAX_FILES = 5000
MAX_DEPTH = 3


def title_year(stem: str) -> tuple[str, int | None]:
    m = re.match(r"^(.*?)[\s._\-]*[(\[]?((?:19|20)\d{2})[)\]]?(?:[\s._\-].*)?$", stem)
    if m and m.group(1).strip():
        return m.group(1).replace(".", " ").replace("_", " ").strip(), int(m.group(2))
    return stem.replace(".", " ").replace("_", " ").strip(), None


class FolderSource(Provider):
    TYPE = "folder"
    TITLE = {"ru": "Папка с видео", "en": "Video folder", "de": "Videoordner"}
    DESCRIPTION = {"ru": "Видеофайлы из папки на этом устройстве или на подключённом диске.",
                   "en": "Video files from a folder on this device or a mounted drive.",
                   "de": "Videodateien aus einem Ordner auf diesem Gerät oder einem eingebundenen Laufwerk."}
    REQUIRES = {"ru": "Требуется: путь к папке. Учётная запись не нужна.",
                "en": "Requires: a folder path. No account is needed.",
                "de": "Erforderlich: ein Ordnerpfad. Kein Konto nötig."}
    ICON = "folder"
    FIELDS = [{"key": "path", "label": {"ru": "Путь к папке", "en": "Folder path", "de": "Ordnerpfad"},
               "placeholder": "/opt/runtipi/media/movies", "kind": "path", "required": True}]
    CAPS = {"progress": True, "fileInfo": True}

    # ---------- файлы ----------
    def root(self) -> Path:
        p = Path(os.path.expanduser(self.conf.get("path") or ""))
        if not str(p) or not p.is_dir():
            raise ProviderError("not_found", "folder not found")
        return p

    def files(self) -> dict[str, Path]:
        root, out = self.root(), {}
        for dirpath, dirs, names in os.walk(root):
            depth = len(Path(dirpath).relative_to(root).parts)
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")) if depth < MAX_DEPTH else []
            for n in sorted(names):
                p = Path(dirpath) / n
                if p.suffix.lower() in VIDEO and not n.startswith("."):
                    out[hashlib.sha1(str(p.relative_to(root)).encode()).hexdigest()[:16]] = p
                    if len(out) >= MAX_FILES:
                        return out
        return out

    def item(self, iid: str, p: Path) -> dict:
        name, year = title_year(p.stem)
        saved = (self.conf.get("positions") or {}).get(iid) or {}
        pos, dur = float(saved.get("pos") or 0), float(saved.get("dur") or 0)
        return {"id": iid, "type": "Movie", "name": name, "sort": name.lower(), "year": year, "genres": [],
                "minutes": round(dur / 60), "age": "", "rating": None, "overview": "", "tagline": "", "people": [],
                "played": iid in (self.conf.get("played") or []),
                "progress": max(1, min(99, round(pos * 100 / dur))) if pos and dur else 0,
                "positionTicks": int(pos * 10_000_000), "poster": None, "backdrop": None, "badge": ""}

    # ---------- описание источника ----------
    def address(self) -> str:
        return self.conf.get("path") or ""

    def test(self) -> dict:
        n = len(self.files())
        return {"state": "online", "detail": f"{n} файлов" if self.ctx.lang == "ru" else f"{n} files"}

    # ---------- каталог ----------
    def cmd_views(self, a) -> dict:
        self.root()
        return {"ok": True, "views": [{"id": "all", "name": self.conf.get("name") or "Видео", "kind": "movies"}]}

    def cmd_items(self, a) -> dict:
        return {"ok": True, "items": sorted((self.item(i, p) for i, p in self.files().items()), key=lambda x: x["sort"])}

    def cmd_detail(self, a) -> dict:
        p = self.files().get(a.get("id"))
        if p is None:
            raise ProviderError("not_found")
        it = self.item(a["id"], p)
        st = p.stat()
        it["media"] = {"video": "", "audio": "", "subs": "", "container": p.suffix[1:].upper(), "size": st.st_size,
                       "bitrate": 0, "file": p.name}
        return {"ok": True, "item": it}

    # ---------- воспроизведение ----------
    def play(self, player, item_id: str, from_start: bool) -> dict:
        p = self.files().get(item_id)
        if p is None:
            raise ProviderError("not_found")
        it = self.item(item_id, p)
        start = 0 if from_start else it["positionTicks"] / 10_000_000

        def report(what, pos, paused, extra):
            if what != "stopped":
                return
            positions = self.conf.setdefault("positions", {})
            played = self.conf.setdefault("played", [])
            if extra.get("ended"):
                positions.pop(item_id, None)
                if item_id not in played:
                    played.append(item_id)
            elif pos > 1:
                positions[item_id] = {"pos": round(pos, 1), "dur": round(extra.get("duration") or 0, 1)}
            self.save()

        return player.play_url({"id": item_id, "name": it["name"], "meta": str(it["year"] or "")}, str(p),
                               start_sec=start, report=report)


PROVIDER = FolderSource
