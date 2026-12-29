"""Ядро «ТВ» без окна: каналы для экрана, выбор потока, избранное на цифрах и разбор голосовой команды."""
from __future__ import annotations

from pathlib import Path

from slimhub import config

from . import countries, match, names
from .catalog import Catalog
from .store import DIGITS, Store


def paths() -> tuple[Path, Path]:
    return config.config_dir() / "tv.json", config.cache_dir() / "tv"


class Library:
    def __init__(self, store: Store | None = None, catalog: Catalog | None = None):
        settings, cache = paths()
        self.store = store or Store(settings)
        self.catalog = catalog or Catalog(cache, own_url=lambda: self.store.data["url"])
        self.bad: set[str] = set()       # потоки, не ответившие с запуска приложения

    @property
    def cc(self) -> str:
        return self.store.data["country"]

    def get(self, cc: str, cid: str) -> dict | None:
        return next((c for c in self.catalog.channels(cc) if c["id"] == cid), None)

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
                "streams": [{"src": s["src"], "q": s["q"], "geo": s["geo"], "partial": s["partial"], "own": s["own"],
                             "bad": s["url"] in self.bad} for s in ch["streams"]]}

    def channels(self, cc: str, force: bool = False) -> list[dict]:
        return [self.card(cc, c) for c in self.catalog.channels(cc, force)]

    def favorites(self) -> list[dict]:
        out = []
        for d in DIGITS:
            f = self.store.data["favorites"].get(d)
            if not f:
                continue
            ch = self.get(f["cc"], f["id"])
            out.append(self.card(f["cc"], ch) if ch else
                       {"id": f["id"], "cc": f["cc"], "name": f["name"], "cats": [], "logo": False, "digit": d,
                        "pick": -1, "streams": []})       # канал пропал из списка: на цифре он остаётся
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
    settings, cache = paths()
    store = Store(settings)
    out = [c["name"] for c in store.data["favorites"].values()]
    found = Catalog(cache).cached(store.data["country"])
    out += [n for c in found for n in (c["name"], *names.aliases(c["id"]))]
    return list(dict.fromkeys(out))[:limit]
