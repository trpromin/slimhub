"""Что происходит во время просмотра: выбор потока, переход на другой канал (← →, список по ↑, цифры), меню. Плеер и окно — снаружи."""
from __future__ import annotations

import logging
import threading
import time

from slimhub import i18n
from slimhub.tv import countries

log = logging.getLogger(__name__)

CATS = ("general", "news", "edu", "kids", "sport", "music")      # ключи tv.cat.* в locales
STEADY = 30.0      # поток, проработавший дольше, после обрыва пробуем ещё раз: это сеть, а не мёртвый адрес


class Playback:
    """player — MpvPlayer (play, stop, banner); emit(тип, данные) — событие странице; state: off | loading | playing |
    dead | menu."""

    def __init__(self, lib, player, emit, clock=time.monotonic):
        self.lib, self.player, self.emit, self.clock = lib, player, emit, clock
        self.lock = threading.RLock()
        self.state = "off"
        self.cc = self.cid = ""
        self.index = 0
        self.ids: list[tuple[str, str]] = []      # по чему ходят ← →: список, открытый при запуске
        self.listed: list[tuple[str, str]] = []   # что показано в боковом списке (↑): номер строки → канал
        self.tried: set[int] = set()
        self.fallback = False
        self.since = 0.0
        self.retried = False
        self.note = ""

    @property
    def current(self) -> tuple[str, str] | None:
        return (self.cc, self.cid) if self.cid else None

    def channel(self) -> dict | None:
        return self.lib.get(self.cc, self.cid) if self.cid else None

    def info(self) -> dict:
        ch = self.channel()
        return {"state": self.state, "channel": self.lib.card(self.cc, ch) if ch else None, "stream": self.index}

    def _emit(self):
        self.emit("player", self.info())

    def toast(self, text: str):
        """Сообщение там, где его видно: поверх видео — в плеере, иначе на странице."""
        if self.state in ("loading", "playing"):
            self.note = text
            self._banner()
        else:
            self.emit("toast", {"text": text})

    def _sub(self, ch: dict) -> str:
        s = ch["streams"][self.index]
        parts = [s["src"], f"{s['q']}p" if s["q"] else "",
                 i18n.t("tv.stream_of", i=self.index + 1, n=len(ch["streams"]))]
        if self.state == "loading":
            parts.append(i18n.t("tv.loading"))
        return " · ".join(p for p in parts if p)

    def _lines(self, ch: dict) -> str:
        """Вторая строка плашки: страна · категории · «прямой эфир»."""
        cats = ", ".join(i18n.t("tv.cat." + c) for c in ch.get("cats", []) if c in CATS)
        return " · ".join(p for p in (countries.name(self.cc, i18n.get_language() or "ru"), cats, i18n.t("tv.live")) if p)

    def _banner(self):
        ch = self.channel()
        if not ch:
            return
        digit = self.lib.store.digit_of(self.cid, self.cc)
        title = (digit + " · " if digit else "") + ch["name"]
        # Play меняет подпись на «Продолжить» в самом плеере (на паузе): здесь — подпись для эфира
        hints = [["← →", i18n.t("tv.hint.channel")], ["↑", i18n.t("tv.hint.list")], ["↓", i18n.t("tv.hint.info")],
                 ["Play", i18n.t("tv.hint.pause")], ["◀◀ ▶▶", i18n.t("tv.hint.seek")], [i18n.t("tv.hint.ok_hold"), i18n.t("tv.hint.streams")],
                 ["Back", i18n.t("tv.hint.back")], ["Home", i18n.t("tv.hint.home")]]
        self.player.banner({"title": title, "l1": self._lines(ch), "l2": self.note or self._sub(ch), "hints": hints,
                            "L": self._osd_labels()})

    @staticmethod
    def _osd_labels() -> dict:
        keys = ("resume", "pause", "no_rec", "now", "live", "to_live", "rec_from", "rec_of", "overwrite", "rec_title",
                "rec_text", "cancel", "switch")
        return {k: i18n.t("tv.osd." + k) for k in keys}

    def channel_list(self):
        """↑ в плеере: список каналов, по которому ходят ← →, боковой панелью поверх видео."""
        with self.lock:
            items, self.listed, at = [], [], 1
            for cc, cid in self.ids:
                ch = self.lib.get(cc, cid)
                if not ch or not ch["streams"] or ch.get("hidden") and (cc, cid) != (self.cc, self.cid):
                    continue
                if (cc, cid) == (self.cc, self.cid):
                    at = len(items) + 1
                cats = ", ".join(i18n.t("tv.cat." + c) for c in ch.get("cats", []) if c in CATS)
                best = max((s["q"] for s in ch["streams"] if s["q"]), default=0)
                n = len(ch["streams"])
                sub = " · ".join(p for p in (cats, f"{best}p" if best else "", i18n.t("tv.streams_n", n=n)) if p)
                items.append({"n": ch["name"], "sub": sub, "fav": self.lib.store.digit_of(cid, cc) or "",
                              "cur": (cc, cid) == (self.cc, self.cid)})
                self.listed.append((cc, cid))
            if items:
                self.player.channels({"items": items, "at": at, "L": {
                    "title": i18n.t("tv.panel.title"), "select": i18n.t("tv.panel.select"),
                    "play": i18n.t("tv.panel.play"), "close": i18n.t("tv.panel.close")}})

    def pick(self, index: str):
        with self.lock:
            try:
                at = int(index)
            except ValueError:
                return
            if not 0 <= at < len(self.listed):
                return
            cc, cid = self.listed[at]
            if (cc, cid) != (self.cc, self.cid):
                self.start(cc, cid, ask=False)

    def _load(self, ch: dict):
        s = ch["streams"][self.index]
        self.tried.add(self.index)
        self.state = "loading"
        self.note = ""
        self.player.play(s["url"], s["ref"], s["ua"], ch["name"])
        self._banner()
        self._emit()

    def start(self, cc: str, cid: str, stream: int | None = None, ids: list | None = None, ask: bool = True) -> dict:
        """Включить канал. ask — без автовыбора и без прошлого выбора спросить поток ({"choose": true})."""
        with self.lock:
            ch = self.lib.get(cc, cid)
            if not ch or not ch["streams"]:
                self.toast(i18n.t("tv.no_streams"))
                return {"ok": False, "code": "no_streams"}
            auto = self.lib.store.data["auto"]
            chosen = stream is not None and 0 <= stream < len(ch["streams"])
            if not chosen:
                pick = self.lib.pick_index(ch)
                if auto:
                    stream = self.lib.order(ch)[0]
                elif pick is None and len(ch["streams"]) > 1 and ask:
                    return {"ok": True, "choose": True, "channel": self.lib.card(cc, ch)}
                else:
                    stream = pick or 0
            self.cc, self.cid, self.index = cc, cid, stream
            if ids:
                self.ids = [(str(c), str(i)) for c, i in ids]
            elif (cc, cid) not in self.ids:
                self.ids = [(cc, c["id"]) for c in self.lib.catalog.channels(cc)]
            self.tried, self.fallback, self.retried = set(), False, False
            self.lib.remember(cc, ch, stream if chosen else None)
            self._load(ch)
            return {"ok": True}

    def resume(self):
        """Из меню потоков без выбора: вернуть то, что шло."""
        with self.lock:
            if self.state == "menu" and (ch := self.channel()) and self.index < len(ch["streams"]):
                self.tried, self.retried = set(), False
                self._load(ch)

    def stop(self):
        with self.lock:
            if self.state == "off":
                return
            self.player.stop()
            self.state = "off"
            self._emit()

    def step(self, by: int):
        with self.lock:
            if not self.ids:
                return
            at = self.ids.index((self.cc, self.cid)) if (self.cc, self.cid) in self.ids else 0
            for n in range(1, len(self.ids) + 1):
                cc, cid = self.ids[(at + by * n) % len(self.ids)]
                ch = self.lib.get(cc, cid)
                if ch and ch["streams"] and not ch.get("hidden"):
                    self.start(cc, cid, ask=False)
                    return

    def voice_step(self, by: int):
        """«Следующий канал» голосом: ничего не идёт — от того, что смотрели последним."""
        with self.lock:
            last = self.lib.store.data["last"]
            if not self.cid and last:
                self.cc, self.cid = last["cc"], last["id"]
                self.ids = [(last["cc"], c["id"]) for c in self.lib.catalog.channels(last["cc"])]
            self.step(by)

    def tune(self, digit: str):
        with self.lock:
            f = self.lib.store.data["favorites"].get(digit)
            if not f:
                self.toast(i18n.t("tv.digit_free", digit=digit))
                return
            ids = [(c["cc"], c["id"]) for _d, c in sorted(self.lib.store.data["favorites"].items())]
            self.start(f["cc"], f["id"], ids=ids, ask=False)

    # ---------- события плеера ----------
    def on_player(self, event: str, arg: str = ""):
        with self.lock:
            log.info("плеер: %s %s (состояние %s, канал %s)", event, arg, self.state, self.cid or "-")
            if event == "playing":
                self._playing()
            elif event == "dead":
                self._dead()
            elif event == "closed":
                if self.state in ("loading", "playing"):
                    self.state = "off"
                    self._emit()
            elif self.state not in ("loading", "playing"):
                return
            elif event in ("next", "prev"):
                self.step(1 if event == "next" else -1)
            elif event == "digit":
                self.tune(arg)
            elif event == "back":
                self.stop()
            elif event == "menu":
                self.player.stop()
                self.state = "menu"
                self._emit()
            elif event == "channels":
                self.channel_list()
            elif event == "pick":
                self.pick(arg)
            elif event == "info":
                self._banner()
            elif event == "reload" and (ch := self.channel()):
                self._load(ch)

    def _playing(self):
        ch = self.channel()
        if not ch or self.state != "loading":
            return
        self.state, self.since = "playing", self.clock()
        self.lib.bad.discard(ch["streams"][self.index]["url"])
        if self.fallback:
            s = ch["streams"][self.index]
            self.note = i18n.t("tv.switched_stream", src=s["src"])
        self._banner()
        self._emit()

    def _dead(self):
        ch = self.channel()
        if not ch or self.state not in ("loading", "playing") or self.index >= len(ch["streams"]):
            return
        if self.state == "playing" and self.clock() - self.since >= STEADY and not self.retried:
            self.retried = True
            self._load(ch)
            return
        log.info("поток не отвечает: %s (%d из %d)", ch["name"], self.index + 1, len(ch["streams"]))
        self.lib.bad.add(ch["streams"][self.index]["url"])
        if self.lib.store.data["auto"]:
            left = [i for i in self.lib.order(ch) if i not in self.tried]
            if left:
                self.index, self.fallback, self.retried = left[0], True, False
                self._load(ch)
                return
        self.player.stop()
        self.state = "dead"
        self._emit()
