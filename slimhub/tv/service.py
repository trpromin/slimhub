"""Ядро «ТВ» без окна: каналы для экрана, выбор потока, избранное на цифрах и разбор голосовой команды."""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from slimhub import config

from . import check, countries, match, names
from .catalog import Catalog, safe_url
from .store import DIGITS, MAX_LINKS, Store

PLAYLIST_DIR = "tv-playlist"          # в «Загрузках» (сетевая папка «Загрузки»)
PLAYLIST_EXT = (".m3u", ".m3u8")
LINK_RE = re.compile(r"\.m3u8?(\?\S*)?$", re.I)


def paths() -> tuple[Path, Path]:
    return config.config_dir() / "tv.json", config.cache_dir() / "tv"


def playlist_dir() -> Path | None:
    """Папка «Загрузки → tv-playlist» на сервере; None — не удалось определить (не сервер)."""
    env = os.environ.get("SLIMHUB_TV_PLAYLISTS")
    if env:
        return Path(env)
    try:
        from slimhub import filesctl
        return filesctl.downloads_dir() / PLAYLIST_DIR
    except Exception:  # noqa: BLE001 — нет fcntl и т. п.: папки нет, остальное работает
        return None


def link_name(url: str) -> str:
    try:
        return (urlsplit(url).hostname or url).removeprefix("www.")[:60]
    except ValueError:
        return url[:60]


class Library:
    def __init__(self, store: Store | None = None, catalog: Catalog | None = None, folder=playlist_dir):
        settings, cache = paths()
        self.store = store or Store(settings)
        self.folder = folder
        self.catalog = catalog or Catalog(cache, own=self.own_sources, builtin=self.builtin_state)
        self.bad: set[str] = set()       # потоки, не ответившие с запуска приложения
        self._sig = None                 # что лежало в включённых файлах при последней проверке
        self.check_path = self.store.path.with_name("tv-check.json")     # итог проверки потоков (check.py)
        self.dead: frozenset = frozenset()
        self._checked = None
        self.reload_check()

    @property
    def cc(self) -> str:
        return self.store.data["country"]

    def reload_check(self):
        """Перечитать итог проверки потоков, если его переписали."""
        try:
            mtime = self.check_path.stat().st_mtime_ns
        except OSError:
            mtime = 0
        if mtime != self._checked:
            self._checked = mtime
            self.dead = frozenset(check.read_json(self.check_path).get("dead") or [])

    def view(self, ch: dict) -> dict:
        """Канал без убранных проверкой потоков. Убраны все — канал скрыт (hidden), потоки остаются для выбора."""
        if not self.dead:
            return ch
        live = [s for s in ch["streams"] if s["url"] not in self.dead]
        if len(live) == len(ch["streams"]):
            return ch
        return {**ch, "streams": live} if live else {**ch, "hidden": True}

    def get(self, cc: str, cid: str) -> dict | None:
        ch = next((c for c in self.catalog.channels(cc) if c["id"] == cid), None)
        return None if ch is None else self.view(ch)

    # ---------- свои списки: ссылки и файлы из папки ----------
    def builtin_state(self) -> tuple[bool, frozenset]:
        d = self.store.data
        return d["builtin"], frozenset(d["off"])

    def _dir(self) -> Path | None:
        try:
            d = self.folder()
            return d if d is not None and d.is_dir() else None
        except OSError:
            return None

    def _file_path(self, name: str) -> Path | None:
        d = self._dir()
        return d / name if d is not None and name and Path(name).name == name else None

    def own_sources(self) -> list[dict]:
        """Включённые свои списки в порядке показа: сначала ссылки, затем файлы."""
        d = self.store.data
        out = [{"kind": "link", "url": link["url"]} for link in d["links"] if link["on"]]
        for name, f in sorted(d["files"].items(), key=lambda kv: kv[0].lower()):
            p = self._file_path(name) if f["on"] else None
            if p is not None:
                out.append({"kind": "file", "path": str(p)})
        return out

    def _listing(self) -> list[str] | None:
        """Файлы .m3u и .m3u8 в папке, один уровень; None — папки нет."""
        d = self._dir()
        if d is None:
            return None
        try:
            return sorted((p.name for p in d.iterdir() if p.suffix.lower() in PLAYLIST_EXT and len(p.name) <= 120
                           and not p.is_symlink() and p.is_file() and not re.search(r"[\x00-\x1f]", p.name)), key=str.lower)
        except OSError:
            return None

    def scan(self) -> tuple[list[str], list[str]]:
        """Сверить папку с сохранённым: новые файлы — выключенными, исчезнувшие убрать. (новые, убранные)."""
        found = self._listing()
        if found is None:         # папка недоступна (диск не подключён): ничего не забываем
            return [], []
        with self.store.lock:
            files = self.store.data["files"]
            added = [n for n in found if n not in files]
            gone = [n for n in files if n not in found]
            for n in added:
                files[n] = {"on": False, "seen": False}
            for n in gone:
                del files[n]
            if added or gone:
                self.store.save()
        if added or gone:
            self.catalog.forget()
        return added, gone

    def refresh_own(self):
        """Перед показом каналов: папку просмотреть, а изменённые включённые файлы прочитать заново."""
        self.scan()
        sig = []
        for s in self.own_sources():
            if s["kind"] == "file":
                try:
                    st = os.stat(s["path"])
                    sig.append((s["path"], st.st_mtime_ns, st.st_size))
                except OSError:
                    sig.append((s["path"], 0, 0))
        if sig != self._sig:
            first = self._sig is None
            self._sig = sig
            if not first:
                self.catalog.forget()
        self.ensure_country()

    def country_list(self, lang: str) -> list[dict]:
        ok = self.catalog.available()
        return [c for c in countries.listing(lang, True) if c["code"] in ok]

    def ensure_country(self):
        """Выбранная страна без каналов (всё выключили) — переходим на первую, где они есть."""
        ok = self.catalog.available()
        if ok and self.cc not in ok:
            self.store.set("country", countries.DEFAULT if countries.DEFAULT in ok else
                           next(c for c in (*countries.CODES, countries.OTHER) if c in ok))

    def changed(self):
        self.catalog.forget()
        self.ensure_country()

    def lists(self, lang: str, refresh: bool = False) -> dict:
        """Всё для окна «Списки каналов». refresh — заново скачать ссылки (после добавления)."""
        d = self.store.data
        size = lambda src: self.catalog.source_size(src, refresh=refresh and src["kind"] == "link")  # noqa: E731
        listing = self._listing()
        files = []
        for name, f in sorted(d["files"].items(), key=lambda kv: kv[0].lower()):
            p = self._file_path(name)
            files.append({"name": name, "on": f["on"], "new": not f["seen"],
                          "n": size({"kind": "file", "path": str(p)}) if p is not None else -1})
        return {"builtin": d["builtin"],
                "countries": [{"code": c["code"], "name": c["name"], "on": c["code"] not in d["off"]}
                              for c in countries.listing(lang) if c["code"] != countries.OTHER],
                "links": [{"id": x["id"], "name": link_name(x["url"]), "url": x["url"], "on": x["on"],
                           "n": size({"kind": "link", "url": x["url"]})} for x in d["links"]],
                "files": files, "folder": {"name": PLAYLIST_DIR, "found": listing is not None}}

    def brief(self) -> dict:
        """Для плитки настроек: сколько списков включено из скольких."""
        d = self.store.data
        return {"on": int(d["builtin"]) + sum(x["on"] for x in d["links"]) + sum(f["on"] for f in d["files"].values()),
                "total": 1 + len(d["links"]) + len(d["files"])}

    def set_builtin(self, on: bool):
        self.store.set("builtin", bool(on))
        self.changed()

    def set_country(self, cc: str, on: bool) -> bool:
        if cc not in countries.CODES:
            return False
        with self.store.lock:
            off = set(self.store.data["off"])
            (off.discard if on else off.add)(cc)
            self.store.set("off", sorted(off))
        self.changed()
        return True

    def _link_error(self, url: str, skip: str = "") -> str:
        if not safe_url(url, ("http", "https")) or not LINK_RE.search(url):
            return "bad_url"
        if any(x["url"] == url and x["id"] != skip for x in self.store.data["links"]):
            return "dup"
        return ""

    def add_link(self, url: str) -> tuple[str, str]:
        """(код ошибки или пусто, id новой ссылки)."""
        url = url.strip()
        with self.store.lock:
            err = self._link_error(url) or ("limit" if len(self.store.data["links"]) >= MAX_LINKS else "")
            if err:
                return err, ""
            cid = secrets.token_hex(3)
            self.store.data["links"].append({"id": cid, "url": url, "on": True})
            self.store.save()
        self.changed()
        return "", cid

    def edit_link(self, cid: str, url: str) -> str:
        url = url.strip()
        with self.store.lock:
            link = next((x for x in self.store.data["links"] if x["id"] == cid), None)
            err = "missing" if link is None else self._link_error(url, cid)
            if err:
                return err
            link["url"] = url
            self.store.save()
        self.changed()
        return ""

    def del_link(self, cid: str) -> bool:
        with self.store.lock:
            links = self.store.data["links"]
            keep = [x for x in links if x["id"] != cid]
            if len(keep) == len(links):
                return False
            self.store.data["links"] = keep
            self.store.save()
        self.changed()
        return True

    def set_link(self, cid: str, on: bool) -> bool:
        with self.store.lock:
            link = next((x for x in self.store.data["links"] if x["id"] == cid), None)
            if link is None:
                return False
            link["on"] = bool(on)
            self.store.save()
        self.changed()
        return True

    def set_file(self, name: str, on: bool) -> bool:
        with self.store.lock:
            f = self.store.data["files"].get(name)
            if f is None:
                return False
            f["on"], f["seen"] = bool(on), True
            self.store.save()
        self.changed()
        return True

    def mark_seen(self):
        with self.store.lock:
            changed = False
            for f in self.store.data["files"].values():
                if not f["seen"]:
                    f["seen"], changed = True, True
            if changed:
                self.store.save()

    # ---------- выбор потока ----------
    def pick_index(self, ch: dict) -> int | None:
        """Поток, выбранный в прошлый раз; None — не выбирали или его больше нет в списке."""
        url = self.store.data["picks"].get(ch["id"])
        return next((i for i, s in enumerate(ch["streams"]) if s["url"] == url), None)

    def remember(self, cc: str, ch: dict, index: int | None = None):
        with self.store.lock:
            if index is not None:
                self.store.data["picks"][ch["id"]] = ch["streams"][index]["url"]
            self.store.data["last"] = {"id": ch["id"], "cc": cc, "name": ch["name"]}
            self.store.save()

    def order(self, ch: dict) -> list[int]:
        """Порядок автовыбора: выбранный в прошлый раз, затем по списку; не отвечавшие — в конце."""
        idx = list(range(len(ch["streams"])))
        pick = self.pick_index(ch)
        if pick is not None:
            idx.remove(pick)
            idx.insert(0, pick)
        return sorted(idx, key=lambda i: ch["streams"][i]["url"] in self.bad)

    # ---------- для экрана (без адресов: странице они не нужны) ----------
    def card(self, cc: str, ch: dict) -> dict:
        pick = self.pick_index(ch)
        return {"id": ch["id"], "cc": cc, "name": ch["name"], "cats": ch["cats"], "logo": bool(ch["logo"]),
                "digit": self.store.digit_of(ch["id"], cc), "pick": -1 if pick is None else pick,
                "hidden": bool(ch.get("hidden")),
                "streams": [{"src": s["src"], "q": s["q"], "geo": s["geo"], "partial": s["partial"], "own": s["own"],
                             "bad": s["url"] in self.bad or s["url"] in self.dead} for s in ch["streams"]]}

    def channels(self, cc: str, force: bool = False) -> list[dict]:
        return [self.card(cc, self.view(c)) for c in self.catalog.channels(cc, force)]

    def favorites(self) -> list[dict]:
        out = []
        for d in DIGITS:
            f = self.store.data["favorites"].get(d)
            if not f:
                continue
            ch = self.get(f["cc"], f["id"])
            out.append(self.card(f["cc"], ch) if ch else
                       {"id": f["id"], "cc": f["cc"], "name": f["name"], "cats": [], "logo": False, "digit": d,
                        "pick": -1, "hidden": False, "streams": []})       # канал пропал из списка: на цифре он остаётся
        return out

    # ---------- избранное ----------
    def put_favorite(self, cc: str, cid: str, digit: str) -> tuple[str, dict | None]:
        """(что вышло: added | removed | missing, кто стоял на цифре раньше)."""
        ch = self.get(cc, cid)
        if not ch or digit not in DIGITS or len(digit) != 1:
            return "missing", None
        if self.store.digit_of(cid, cc) == digit:       # та же цифра повторно — убрать
            self.store.drop_favorite(cid, cc)
            return "removed", None
        return "added", self.store.put_favorite(digit, {"id": cid, "cc": cc, "name": ch["name"]})

    # ---------- поиск по названию ----------
    def find(self, query: str) -> tuple[str, dict] | None:
        """Сначала в выбранной стране, затем в избранном и в уже скачанных списках других стран."""
        ch = match.find(query, self.catalog.channels(self.cc))
        if ch:
            return self.cc, ch
        fav = [f for f in self.store.data["favorites"].values() if f["cc"] != self.cc]
        hit = match.find(query, fav)
        if hit and (ch := self.get(hit["cc"], hit["id"])):
            return hit["cc"], ch
        for cc in countries.CODES:
            if cc != self.cc and (ch := match.find(query, self.catalog.cached(cc), need=0.92)):
                return cc, ch
        return None

    def voice(self, cmd: dict, current: tuple[str, str] | None = None) -> dict:
        """Команда голосового помощника (voice/intent.py, kind tv) → что сделать окну:
        {"do": "play", cc, id} · {"do": "open"} · {"do": "show", tab, cat, q} · {"do": "step", "by": ±1} ·
        {"do": "stop"}; "toast": (ключ перевода, подстановки) — что сказать на экране."""
        act = cmd.get("action")
        name = str(cmd.get("channel") or "").strip()
        digit = str(cmd.get("digit") or "")
        fav = self.store.data["favorites"]
        if act in ("next", "prev"):
            return {"do": "step", "by": 1 if act == "next" else -1}
        if act == "stop":
            return {"do": "stop"}
        if act == "show":
            return {"do": "show", "tab": cmd.get("tab") or "all", "cat": cmd.get("category") or "", "q": ""}
        if act in ("fav", "unfav"):
            return self._voice_fav(act, name, digit, current)
        if name:
            hit = self.find(name)
            if hit is None and not name.endswith("канал"):
                hit = self.find(name + " канал")
            if hit:
                return {"do": "play", "cc": hit[0], "id": hit[1]["id"]}
            number = match.numbers_to_digits(name)
            if number in DIGITS and len(number) == 1:       # «канал три» — канал на цифре 3
                digit = number
            else:
                return {"do": "show", "tab": "all", "cat": "", "q": name, "toast": ("tv.voice.not_found", {"name": name})}
        if digit:
            f = fav.get(digit)
            if not f:
                return {"do": "show", "tab": "fav", "cat": "", "q": "", "toast": ("tv.digit_free", {"digit": digit})}
            return {"do": "play", "cc": f["cc"], "id": f["id"], "favorites": True}
        if cmd.get("play"):       # «включи телевидение» — то, что смотрели в прошлый раз, или канал на первой цифре
            c = self.store.data["last"] or next((fav[d] for d in DIGITS if d in fav), None)
            if c:
                return {"do": "play", "cc": c["cc"], "id": c["id"]}
        return {"do": "open"}

    def _voice_fav(self, act: str, name: str, digit: str, current) -> dict:
        if name:
            hit = self.find(name)
            if hit is None:
                return {"do": "show", "tab": "all", "cat": "", "q": name, "toast": ("tv.voice.not_found", {"name": name})}
            cc, ch = hit
        elif digit and act == "unfav" and digit in self.store.data["favorites"]:
            f = self.store.data["favorites"][digit]
            cc, ch = f["cc"], {"id": f["id"], "name": f["name"]}
        else:        # «добавь этот канал в избранное»: тот, что идёт или шёл последним
            last = self.store.data["last"]
            cur = current or (last and (last["cc"], last["id"]))
            ch = self.get(*cur) if cur else None
            if not ch:
                return {"do": "open", "toast": ("tv.voice.which", {})}
            cc = cur[0]
        have = self.store.digit_of(ch["id"], cc)
        if act == "unfav":
            if not have:
                return {"do": "none", "toast": ("tv.voice.not_favorite", {"name": ch["name"]})}
            self.store.drop_favorite(ch["id"], cc)
            return {"do": "none", "changed": True, "toast": ("tv.fav_removed", {"name": ch["name"]})}
        if have and (not digit or digit == have):
            return {"do": "none", "toast": ("tv.voice.already", {"name": ch["name"], "digit": have})}
        digit = digit or self.store.free_digit()
        if not digit or digit not in DIGITS:
            return {"do": "none", "toast": ("tv.voice.full", {})}
        was = self.store.put_favorite(digit, {"id": ch["id"], "cc": cc, "name": ch["name"]})
        key = "tv.fav_moved" if was else "tv.fav_added"
        return {"do": "none", "changed": True,
                "toast": (key, {"digit": digit, "name": ch["name"], "was": was["name"] if was else ""})}


def known_names(limit: int = 250) -> list[str]:
    """Названия каналов из сохранённого списка выбранной страны и избранного — без сети, для голосового поиска."""
    lib = Library()
    store = lib.store
    out = [c["name"] for c in store.data["favorites"].values()]
    found = lib.catalog.cached(store.data["country"])
    out += [n for c in found for n in (c["name"], *names.aliases(c["id"]))]
    return list(dict.fromkeys(out))[:limit]
