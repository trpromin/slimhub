"""«Музыка» без GTK: профили, каталог, очередь и команды окна (tests/test_music.py).

music.json (права 600, в нём токены):
    {"version": 1, "active": "<id>", "modules": {"<type>": true | false},
     "profiles": [{"id", "type", "name", …учётные данные сервиса…}]}
modules — какие сервисы подключены (окно «Сервисы»); отключённый сервис исчезает из интерфейса, его профили остаются в файле.
music-queue.json (состояние, не настройки): последняя очередь, чтобы после перезапуска продолжить с того же трека.

Каждый трек в очереди помнит профиль (поле p), поэтому очередь не зависит от переключения профилей и может
собираться из разных сервисов. Адрес трека берётся у сервиса перед самым воспроизведением; для следующего — заранее,
за PREFETCH секунд до конца, чтобы не было паузы.

Команды cmd_* вызываются из окна (app.py) в пуле потоков: {ok: true, …} или ProviderError(code).
События on_event(type, data): state — трек, пауза, повтор, место в очереди; pos — секунды; login — ход входа;
error — трек не играет; auth — сеанс профиля истёк. Вход из нескольких шагов присылает login {state: step, …}.
"""
from __future__ import annotations

import json
import logging
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from slimhub.cinema.service import write_private

from .player import MusicPlayer
from .providers import DEFAULT_TYPE, KINDS, Context, MusicProvider, ProviderError, Registry, Stream, text

log = logging.getLogger(__name__)

REPEAT = ("off", "all", "one")
PREFETCH = 20.0          # с до конца трека: взять адрес следующего
STREAM_TTL = 45.0        # с: заранее взятый адрес старше — берётся заново (у Яндекса он живёт около минуты)
RESTART_AFTER = 5.0      # с: «предыдущий» дальше этого места возвращает к началу трека
HOLD_KEYS = 600.0        # с на паузе: кнопки пульта и виджет в лаунчере ещё за музыкой
IDLE_QUIT = 60.0         # с на паузе: mpv закрывается, место запоминается
MAX_FAILS = 3            # подряд не сыгравших треков — остановиться
RADIO_AHEAD = 2          # осталось треков потока — взять следующую порцию
QUEUE_MAX = 1000
QUERY_MAX = 200
NAME_MAX = 60
TRACK_KEYS = ("id", "title", "artist", "album", "albumId", "dur", "cover", "p")


def clean_track(t, profile: str) -> dict | None:
    """Трек со страницы или из файла: только известные поля нужных типов."""
    if not isinstance(t, dict) or not isinstance(t.get("id"), str) or not t["id"]:
        return None
    out = {k: str(t.get(k) or "")[:500] for k in TRACK_KEYS if k != "dur"}
    out["p"] = out["p"] or profile
    d = t.get("dur")
    out["dur"] = int(d) if isinstance(d, (int, float)) and not isinstance(d, bool) and 0 < d < 10 ** 6 else 0
    return out


CATALOG_KEEP = 300      # экранов каталога в кэше на диске (главная, избранное, плейлисты, альбомы, исполнители)
SAFE_KEY = str.maketrans({c: "_" for c in "/\\:*?\"<>| "})


class Music:
    def __init__(self, path: Path, state_path: Path, version: str = "0.1.0", lang: str = "ru",
                 registry: Registry | None = None, player=None, cache_dir: Path | None = None):
        self.path, self.state_path = Path(path), Path(state_path)
        # Кэш экранов каталога: при открытии сразу показывается сохранённое, свежее приходит следом (app.js, load)
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.version, self.lang = version, lang
        self.registry = registry or Registry()
        self.on_event = lambda kind, data: None
        self.lock = threading.RLock()
        self.data = self._load()
        self.providers: dict[str, MusicProvider | None] = {}
        for p in self.data["profiles"]:
            self.providers[p["id"]] = self._make(p)
        self.login = None                       # вход, который сейчас идёт: {conf, provider, stop}
        # очередь
        self.queue: list[dict] = []
        self.idx = -1
        self.station: dict | None = None        # {id, p, title}: играет бесконечный поток
        self.repeat = "off"
        self.order: list[int] = []      # очередь перемешана: прежнее место каждой песни; пусто — по порядку
        self.playing = self.loading = False
        self.pos, self.dur = 0.0, 0.0
        self.gen = 0                            # номер запуска: ответы для прежнего трека отбрасываются
        self.fails = 0
        self.next_stream: tuple[str, float, Stream] | None = None
        self.prefetching = False
        self.extending = False
        self.idle_timer: threading.Timer | None = None
        self.held = False                       # кнопки пульта и виджет лаунчера — за музыкой (mediakeys.py, now.py)
        self.hold_timer: threading.Timer | None = None
        self.player = self.mpv = player or MusicPlayer(self._on_player)     # player — тот, что играет сейчас
        self.players: dict[str, object] = {}    # свои плееры сервисов: профиль → плеер
        if player is not None:
            player.on_event = self._on_player
        self.play_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="music-play")
        self.bg_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="music-bg")
        self._restore()

    # ---------- профили ----------
    def _load(self) -> dict:
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        ps = [p for p in raw.get("profiles") or [] if isinstance(p, dict) and p.get("id") and p.get("type")]
        mods = raw.get("modules") if isinstance(raw.get("modules"), dict) else {}
        self.data = {"version": 1, "active": raw.get("active"), "profiles": ps,
                     "modules": {k: v for k, v in mods.items() if isinstance(v, bool)}}
        self._pick_active()
        return self.data

    def save(self):
        with self.lock:
            write_private(self.path, self.data)

    def _context(self) -> Context:
        return Context(version=self.version, lang=self.lang, save=self.save, reload=self._saved_conf)

    def _saved_conf(self, pid: str) -> dict | None:
        try:
            return next((p for p in json.loads(self.path.read_text())["profiles"] if p.get("id") == pid), None)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def _make(self, conf: dict) -> MusicProvider | None:
        cls = self.registry.get(conf.get("type"))
        if cls is None:
            log.warning("Профиль %s: сервис %s не установлен", conf.get("name"), conf.get("type"))
            return None
        try:
            return cls(conf, self._context())
        except Exception:  # noqa: BLE001 — сломанный модуль не мешает остальным профилям
            log.exception("Профиль %s не запустился", conf.get("name"))
            return None

    def set_language(self, lang: str):
        self.lang = lang
        for p in self.providers.values():
            if p is not None:
                p.ctx.lang = lang

    def _conf(self, pid) -> dict | None:
        return next((p for p in self.data["profiles"] if p["id"] == pid), None)

    # ---------- подключённые сервисы ----------
    def enabled(self, t: str) -> bool:
        """Решение человека; пока его нет — заводское, а сервис, в который уже вошли, подключён."""
        v = self.data["modules"].get(t)
        if isinstance(v, bool):
            return v
        cls = self.registry.get(t)
        return bool(cls and cls.DEFAULT_ON) or any(p["type"] == t for p in self.data["profiles"])

    def _visible(self) -> list[dict]:
        return [p for p in self.data["profiles"] if self.enabled(p["type"])]

    def _pick_active(self):
        ids = [p["id"] for p in self._visible()]
        if self.data["active"] not in ids:
            self.data["active"] = ids[0] if ids else ""

    def cmd_modules(self, a) -> dict:
        out = []
        for t, cls in self.registry.types.items():
            out.append({"type": t, "title": text(cls.TITLE, self.lang) or t, "about": text(cls.ABOUT, self.lang),
                        "on": self.enabled(t), "profiles": sum(p["type"] == t for p in self.data["profiles"])})
        return {"ok": True, "modules": out}

    def cmd_moduleSet(self, a) -> dict:
        """{type, on}: подключить или отключить сервис. Отключённый замолкает; входы в него не теряются."""
        t, on = a.get("type"), a.get("on")
        if self.registry.get(t) is None or not isinstance(on, bool):
            return {"ok": False, "code": "bad_args"}
        with self.lock:
            self.data["modules"][t] = on
            self._pick_active()
            self.save()
            ids = {p["id"] for p in self.data["profiles"] if p["type"] == t}
            touched = not on and any(q["p"] in ids for q in self.queue)
        if touched:
            self.clear()
        if not on:
            if self.login and self.login["conf"]["type"] == t:
                self.cancel_login()
            for pid in ids:
                self._drop_player(pid)
        return dict(self.summary(), ok=True, modules=self.cmd_modules({})["modules"])

    # ---------- плееры ----------
    def _player_of(self, pid: str):
        """Плеер сервиса или общий mpv. Событиям плеера, который сейчас не играет, веры нет."""
        pl = self.players.get(pid)
        if pl is None:
            box: list = []
            pl = self.provider(pid).player(lambda k, d: self._on_player(k, d) if box and self.player is box[0] else None)
            if pl is None:
                return self.mpv
            box.append(pl)
            self.players[pid] = pl
        return pl

    def _drop_player(self, pid: str):
        pl = self.players.pop(pid, None)
        if pl is not None:
            if self.player is pl:
                self.player = self.mpv
            pl.close()

    def own_pids(self) -> set[int]:
        """Процессы своих плееров: их звук — не чужой (others.py)."""
        return {i for p in list(self.players.values()) if (i := p.pid())}

    def voice_allowed(self) -> bool:
        """Можно ли голосом управлять тем, что играет (caps voice)."""
        t = self.current()
        p = self.providers.get(t["p"] if t else self.data["active"])
        return p is None or bool(p.caps().get("voice"))

    def provider(self, pid: str | None = None) -> MusicProvider:
        pid = pid or self.data["active"]
        if not pid or pid not in self.providers:
            raise ProviderError("auth", "no profile")
        p = self.providers[pid]
        if p is None:
            raise ProviderError("no_module", "service type is not installed")
        return p

    def summary(self) -> dict:
        out = []
        for c in self._visible():
            p = self.providers.get(c["id"])
            out.append({"id": c["id"], "type": c["type"], "name": c.get("name") or "", "service": text(p.TITLE, self.lang) if p else "", "active": c["id"] == self.data["active"],
                        "loggedIn": bool(p and p.logged_in()), "caps": p.caps() if p else {}})
        return {"profiles": out, "active": self.data["active"]}

    def cmd_profiles(self, a) -> dict:
        return dict(self.summary(), ok=True)

    def cmd_profileSwitch(self, a) -> dict:
        with self.lock:
            if a.get("id") not in [p["id"] for p in self._visible()]:
                return {"ok": False, "code": "bad_args"}
            self.data["active"] = a["id"]
            self.save()
        return dict(self.summary(), ok=True)

    def cmd_profileRemove(self, a) -> dict:
        """Выйти: токен забывается, треки этого профиля уходят из очереди."""
        pid = a.get("id")
        with self.lock:
            conf = self._conf(pid)
            if conf is None:
                return {"ok": False, "code": "bad_args"}
            p = self.providers.pop(pid, None)
            if p is not None:
                p.logout()
            self.data["profiles"].remove(conf)
            self._pick_active()
            self.save()
            touched = any(t["p"] == pid for t in self.queue)
        if touched:
            self.clear()
        self._drop_player(pid)
        if p is not None:
            p.forget()
        return dict(self.summary(), ok=True)

    # ---------- вход ----------
    def cmd_loginStart(self, a) -> dict:
        """Новый профиль ({}) или повторный вход в существующий ({id}). type — сервис."""
        self.cancel_login()
        old = self._conf(a.get("id"))
        t = old["type"] if old else (a.get("type") or DEFAULT_TYPE)
        cls = self.registry.get(t)
        if cls is None:
            return {"ok": False, "code": "no_module"}
        conf = dict(old) if old else {"id": "mp-" + uuid.uuid4().hex[:10], "type": t, "name": ""}
        p = cls(conf, self._context())
        if not cls.LOGIN:                       # вход не нужен: профиль готов сразу
            conf["uid"] = t
            with self.lock:
                self._login_done({"conf": conf, "provider": p}, text(cls.TITLE, self.lang) or t)
            return dict(self.summary(), ok=True, done=True)
        info = p.login_start()
        login = {"conf": conf, "provider": p, "stop": threading.Event()}
        self.login = login
        threading.Thread(target=self._login_wait, args=(login, info), daemon=True, name="music-login").start()
        return {"ok": True, "title": text(cls.TITLE, self.lang), "url": info.get("url") or "", "code": info.get("code") or "",
                **(p.login_info() or {})}

    def _login_wait(self, login: dict, info: dict):
        deadline, delay = time.monotonic() + info["expires"], info["interval"]
        p = login["provider"]
        shown = p.login_info()
        while not login["stop"].wait(delay):
            if time.monotonic() > deadline:
                state = {"state": "expired"}
                break
            try:
                name = login["provider"].login_poll()
            except ProviderError as e:
                if e.code == "network":        # сеть моргнула — код ещё действует
                    continue
                log.warning("вход: %s", e)
                state = {"state": "expired"} if e.code == "expired" else {"state": "error", "code": e.code}
                break
            except Exception:  # noqa: BLE001
                log.exception("вход")
                state = {"state": "error", "code": "internal"}
                break
            if name is None:
                step = p.login_info()
                if step != shown and self.login is login:
                    shown = step
                    self.on_event("login", dict(step or {}, state="step"))
                continue
            with self.lock:
                if login["stop"].is_set():
                    return
                self._login_done(login, name)
            state = dict(self.summary(), state="ok")
            break
        else:
            return                              # отменён
        if state["state"] != "ok":
            p.login_cancel()
        if self.login is login:
            self.login = None
            self.on_event("login", state)

    def _login_done(self, login: dict, name: str):
        """Вход выполнен. Тот же человек вошёл второй раз — обновляется его профиль, а не появляется двойник."""
        conf = login["conf"]
        conf["name"] = name[:NAME_MAX]
        same = next((p for p in self.data["profiles"] if p["id"] == conf["id"] or
                     (p["type"] == conf["type"] and conf.get("uid") and p.get("uid") == conf["uid"])), None)
        if same is not None:
            self._drop_player(same["id"])       # прежний плеер держит прежний вход
            conf["id"] = same["id"]
            self.data["profiles"][self.data["profiles"].index(same)] = conf
        else:
            self.data["profiles"].append(conf)
        self.providers[conf["id"]] = login["provider"]
        self.data["modules"][conf["type"]] = True
        self.data["active"] = conf["id"]
        self.save()

    def cancel_login(self):
        login, self.login = self.login, None
        if login:
            login["stop"].set()
            login["provider"].login_cancel()

    def cmd_loginCancel(self, a) -> dict:
        self.cancel_login()
        return {"ok": True}

    def session_expired(self, pid: str):
        with self.lock:
            p = self.providers.get(pid)
            if p is None or not p.logged_in():
                return
            p.logout()
            self.save()
        self.on_event("auth", dict(self.summary(), id=pid))

    # ---------- каталог ----------
    def _capable(self, cap: str) -> MusicProvider:
        p = self.provider()
        if not p.caps().get(cap):
            raise ProviderError("not_supported", cap)
        return p

    def _guard(self, pid: str, fn, *args):
        """Вызов сервиса: отозванный вход забывается сразу, интерфейс узнаёт об этом событием auth."""
        try:
            return fn(*args)
        except ProviderError as e:
            if e.code == "auth":
                self.session_expired(pid)
            raise

    def _mark(self, tracks: list[dict], p: MusicProvider, pid: str) -> list[dict]:
        """Профиль и отметка «Нравится». Избранное не прочиталось — список всё равно показывается."""
        liked: set[str] = set()
        if p.caps().get("like"):
            try:
                liked = p.liked_of([t["id"] for t in tracks])
            except ProviderError as e:
                log.warning("избранное: %s", e)
        return [dict(t, p=pid, liked=p.like_key(t["id"]) in liked) for t in tracks]

    # ---------- кэш экранов каталога ----------
    def _cache_file(self, what: str, kind: str = "", iid: str = "") -> Path | None:
        if self.cache_dir is None or not self.data.get("active"):
            return None
        name = "-".join(x for x in (self.data["active"], self.lang, what, kind, iid) if x).translate(SAFE_KEY)[:180]
        return self.cache_dir / (name + ".json")

    def _remember(self, res: dict, what: str, kind: str = "", iid: str = "") -> dict:
        f = self._cache_file(what, kind, iid)
        if f is not None and res.get("ok"):
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_name(f.name + ".tmp")
                tmp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
                tmp.replace(f)
                files = sorted(self.cache_dir.glob("*.json"), key=lambda x: x.stat().st_mtime)
                for old in files[:-CATALOG_KEEP]:
                    old.unlink(missing_ok=True)
            except OSError as e:
                log.debug("кэш каталога: %s", e)
        return res

    def cmd_cached(self, a) -> dict:
        """Сохранённый экран: {what: home | library | open, kind, id}. Только с диска, без запросов к сервису."""
        what = a.get("what")
        if what not in ("home", "library", "open"):
            return {"ok": False, "code": "bad_args"}
        f = self._cache_file(what, str(a.get("kind") or "") if what == "open" else "", str(a.get("id") or "") if what == "open" else "")
        try:
            res = json.loads(f.read_text(encoding="utf-8")) if f else None
        except (OSError, ValueError):
            res = None
        return dict(res, cached=True) if isinstance(res, dict) and res.get("ok") else {"ok": False, "code": "no_cache"}

    def cmd_home(self, a) -> dict:
        p, pid = self._capable("home"), self.data["active"]
        return self._remember({"ok": True, "sections": self._guard(pid, p.home)}, "home")

    def cmd_library(self, a) -> dict:
        p, pid = self._capable("library"), self.data["active"]
        return self._remember({"ok": True, "sections": self._guard(pid, p.library)}, "library")

    def warm(self):
        """После старта, в фоне: избранное и соединение с сервисом готовы до первого нажатия."""
        try:
            pid = self.data.get("active")
            p = self.providers.get(pid) if pid else None
            if p is not None and p.logged_in() and p.caps().get("like"):
                p.liked()
        except Exception as e:  # noqa: BLE001 — не вышло заранее — сделается по запросу
            log.debug("прогрев: %s", e)

    def cmd_search(self, a) -> dict:
        p, pid = self._capable("search"), self.data["active"]
        q = " ".join(str(a.get("query") or "").split())[:QUERY_MAX]
        if not q:
            return {"ok": True, "query": q, "sections": [], "tracks": []}
        r = self._guard(pid, p.search, q)
        return {"ok": True, "query": q, "sections": r.get("sections") or [],
                "tracks": self._mark(r.get("tracks") or [], p, pid)}

    def cmd_open(self, a) -> dict:
        kind, iid = a.get("kind"), a.get("id")
        if kind not in KINDS or not isinstance(iid, str) or not iid:
            return {"ok": False, "code": "bad_args"}
        p, pid = self.provider(), self.data["active"]
        r = self._guard(pid, p.open, kind, iid)
        out = {"ok": True, "kind": kind, "id": iid, "title": r.get("title") or "", "sub": r.get("sub") or "",
               "cover": r.get("cover") or ""}
        if "sections" in r:
            return self._remember(dict(out, sections=r["sections"]), "open", kind, iid)
        return self._remember(dict(out, tracks=self._mark(r.get("tracks") or [], p, pid)), "open", kind, iid)

    def cmd_like(self, a) -> dict:
        """{track, on}: отметка ставится в профиле, из которого трек, — им может быть не текущий."""
        t = clean_track(a.get("track"), self.data["active"])
        if t is None:
            return {"ok": False, "code": "bad_args"}
        p, on = self.provider(t["p"]), bool(a.get("on"))
        if not p.caps().get("like"):
            raise ProviderError("not_supported", "like")
        self._guard(t["p"], p.like, t["id"], on)
        with self.lock:
            key = p.like_key(t["id"])
            for q in self.queue:
                if q["p"] == t["p"] and p.like_key(q["id"]) == key:
                    q["liked"] = on
        self._push_state()
        return {"ok": True, "liked": on}

    def image(self, pid: str, cover: str, size: int):
        return self.provider(pid).image(cover, size)

    # ---------- очередь: команды ----------
    def cmd_state(self, a) -> dict:
        return dict(self.state(), ok=True)

    def cmd_queue(self, a) -> dict:
        with self.lock:
            return {"ok": True, "tracks": list(self.queue), "title": (self.station or {}).get("title") or ""}

    def cmd_play(self, a) -> dict:
        """{tracks, index, shuffle}: новая очередь. При перемешивании index не задан — начать со случайного."""
        tracks = []
        for t in (a.get("tracks") if isinstance(a.get("tracks"), list) else [])[:QUEUE_MAX]:
            c = clean_track(t, self.data["active"])
            if c:
                tracks.append(dict(c, liked=bool(t.get("liked"))))
        if not tracks:
            return {"ok": False, "code": "empty"}
        i = a.get("index")
        i = i if isinstance(i, int) and 0 <= i < len(tracks) else 0
        order = []
        if a.get("shuffle"):
            order = random.sample(range(len(tracks)), len(tracks))
            tracks, i = [tracks[k] for k in order], 0
        self._report_leave()
        with self.lock:
            self.queue, self.order, self.station, self.fails = tracks, order, None, 0
        self._go(i)
        return {"ok": True}

    def cmd_radio(self, a) -> dict:
        """{id, title}: бесконечный поток."""
        p, pid = self._capable("radio"), self.data["active"]
        sid = a.get("id")
        if not isinstance(sid, str) or not sid:
            return {"ok": False, "code": "bad_args"}
        tracks = self._mark(self._guard(pid, p.radio, sid, None), p, pid)
        if not tracks:
            return {"ok": False, "code": "empty"}
        self._report_leave()
        with self.lock:
            self.queue, self.order, self.fails = tracks, [], 0
            self.station = {"id": sid, "p": pid, "title": str(a.get("title") or "")[:200]}
        self._go(0)
        return {"ok": True}

    def cmd_jump(self, a) -> dict:
        """Строка экрана «Очередь»."""
        i = a.get("index")
        if not isinstance(i, int) or not 0 <= i < len(self.queue):
            return {"ok": False, "code": "bad_args"}
        self._report_leave()
        self.fails = 0
        self._go(i)
        return {"ok": True}

    def cmd_toggle(self, a) -> dict:
        with self.lock:                        # команды идут из пула потоков: две подряд не должны перемешаться
            self.pause() if self.playing else self.resume()
        return {"ok": True}

    def cmd_next(self, a) -> dict:
        self.fails = 0
        self._report_leave()
        self._advance(1, auto=False)
        return {"ok": True}

    def cmd_prev(self, a) -> dict:
        self.fails = 0
        if self.pos > RESTART_AFTER or self.idx <= 0:
            self.cmd_seek({"pos": 0})
            return {"ok": True}
        self._report_leave()
        self._go(self.idx - 1)
        return {"ok": True}

    def cmd_seek(self, a) -> dict:
        sec = a.get("pos")
        if not isinstance(sec, (int, float)) or isinstance(sec, bool) or self.idx < 0:
            return {"ok": False, "code": "bad_args"}
        self.pos = max(0.0, min(float(sec), max(0.0, self.dur - 1) if self.dur else float(sec)))
        if self.player.running():
            self.player.seek(self.pos)
        self._push_state()                         # время в лаунчере считается от этого места
        return {"ok": True}

    def cmd_repeat(self, a) -> dict:
        v = a.get("value")
        self.repeat = v if v in REPEAT else REPEAT[(REPEAT.index(self.repeat) + 1) % len(REPEAT)]
        self._store()
        self._push_state()
        return {"ok": True, "repeat": self.repeat}

    def cmd_shuffle(self, a) -> dict:
        """Перемешать очередь или вернуть прежний порядок. Песня, которая играет, не прерывается."""
        with self.lock:
            if self.station or self.current() is None:          # поток бесконечный: порядок выбирает сервис
                return {"ok": False, "code": "bad_args"}
            on = a.get("value") if isinstance(a.get("value"), bool) else not self.order
            if on and not self.order:
                rest = [k for k in range(len(self.queue)) if k != self.idx]
                random.shuffle(rest)
                self.order = [self.idx, *rest]
                self.queue, self.idx = [self.queue[k] for k in self.order], 0
            elif not on and self.order:
                back = sorted(range(len(self.queue)), key=self.order.__getitem__)
                self.queue, self.idx, self.order = [self.queue[k] for k in back], back.index(self.idx), []
        self._store()
        self._push_state()
        return {"ok": True, "shuffle": on}

    # ---------- очередь: ход ----------
    def current(self) -> dict | None:
        return self.queue[self.idx] if 0 <= self.idx < len(self.queue) else None

    def state(self) -> dict:
        with self.lock:
            return {"track": self.current(), "idx": self.idx, "len": len(self.queue), "playing": self.playing,
                    "loading": self.loading, "held": self.held, "pos": self.pos, "dur": self.dur, "repeat": self.repeat,
                    "shuffle": bool(self.order),
                    "radio": (self.station or {}).get("id") or ""}

    def _push_state(self):
        self.on_event("state", self.state())

    def _go(self, i: int, start: float = 0.0):
        """Играть i-й трек: адрес берётся в отдельном потоке; пока он в пути, можно выбрать другой."""
        with self.lock:
            if not 0 <= i < len(self.queue):
                return
            self._idle_cancel()
            self.gen += 1
            gen, self.idx = self.gen, i
            self.pos, self.dur = start, float(self.queue[i]["dur"] or 0)
            self.playing = self.loading = True
            self._hold(True)
        self._store()
        self._push_state()
        self.play_pool.submit(self._start, gen, start)

    def _start(self, gen: int, start: float):
        with self.lock:
            if gen != self.gen:
                return
            t = self.current()
        self.player.stop()                     # прежний трек не доигрывает, пока адрес нового в пути
        try:
            pl = self._player_of(t["p"])
            if pl is not self.player:          # трек другого сервиса: прежний плеер замолкает
                old, self.player = self.player, pl
                old.quit()
            st = self._stream(t)
        except ProviderError as e:
            if gen == self.gen:
                self._failed(e.code)
            return
        except Exception:  # noqa: BLE001 — ошибка модуля
            log.exception("адрес трека")
            if gen == self.gen:
                self._failed("internal")
            return
        with self.lock:
            if gen != self.gen:
                return
            ok = self.player.load(st.url, st.headers, start)
            if ok and not self.playing:        # паузу нажали, пока адрес был в пути
                self.player.pause(True)
        if not ok:
            self._stop("no_mpv")
            return
        if st.preview:
            self.on_event("error", {"code": "preview", "title": t["title"]})
        self._report("start", t, 0)
        self._extend(gen)

    def _stream(self, t: dict) -> Stream:
        key, ready = t["p"] + "|" + t["id"], self.next_stream
        self.next_stream = None
        if ready and ready[0] == key and time.monotonic() - ready[1] < STREAM_TTL:
            return ready[2]
        return self._guard(t["p"], self.provider(t["p"]).stream, t["id"])

    def _next_index(self, auto: bool) -> int | None:
        if auto and self.repeat == "one":
            return self.idx
        if self.idx + 1 < len(self.queue):
            return self.idx + 1
        return 0 if self.repeat == "all" and self.queue and not self.station else None

    def _advance(self, step: int, auto: bool):
        i = self._next_index(auto)
        if i is None:
            if auto:
                self._stop()
            return
        self._go(i)

    STOP_CODES = ("network", "auth", "no_module", "no_mpv", "pair", "soloist", "expired_build", "limit")

    def _failed(self, code: str):
        """Трек не играет. Нет сети или входа — остановиться; недоступен сам трек — дальше, но не больше MAX_FAILS подряд."""
        t = self.current() or {}
        self.fails += 1
        self.on_event("error", {"code": code, "title": t.get("title") or ""})
        if code in self.STOP_CODES or self.fails >= MAX_FAILS or self.repeat == "one" \
                or self._next_index(False) is None:
            self._stop()
        else:
            self._advance(1, auto=False)

    def _stop(self, code: str | None = None):
        """Музыка кончилась: трек остаётся в строке плеера, mpv закрывается."""
        with self.lock:
            self.gen += 1
            self.playing = self.loading = False
            self.pos = 0.0
            self._hold(False)
        self.player.quit()
        if code:
            self.on_event("error", {"code": code, "title": ""})
        self._store()
        self._push_state()

    def clear(self):
        with self.lock:
            self.queue, self.order, self.idx, self.station = [], [], -1, None
        self._stop()

    def pause(self):
        with self.lock:
            if not self.playing:
                return
            self._paused()
            self.player.pause(True)
        self._store()
        self._push_state()

    def _paused(self):
        self.playing = False
        self._idle_cancel()
        self.idle_timer = threading.Timer(IDLE_QUIT, self._idle_quit)
        self.idle_timer.daemon = True
        self.idle_timer.start()
        self._hold(True, HOLD_KEYS)

    def resume(self):
        with self.lock:
            if self.playing or self.current() is None:
                return
            self._idle_cancel()
            live = self.player.running() and not self.loading
            if live or self.loading:
                self.playing = True
                self.player.pause(False)
                self._hold(True)
        if self.playing:
            self._push_state()
        else:
            self._go(self.idx, self.pos)       # mpv закрыт (долгая пауза, перезапуск): с того же места

    def yield_(self):
        """Звучать начала другая программа: музыка на паузе, кнопки пульта достаются ей. Сама музыка потом не продолжится."""
        with self.lock:
            self.pause()
            changed = self.held
            self._hold(False)
        if changed:
            self._push_state()

    def _hold(self, on: bool, seconds: float | None = None):
        if self.hold_timer:
            self.hold_timer.cancel()
            self.hold_timer = None
        self.held = on
        if on and seconds:
            t = threading.Timer(seconds, self._hold_over)
            t.args = (t,)
            self.hold_timer, t.daemon = t, True
            t.start()

    def _hold_over(self, timer):
        with self.lock:
            if self.hold_timer is not timer:       # за это время музыку включили снова
                return
            self._hold(False)
        self._push_state()

    def _idle_cancel(self):
        if self.idle_timer:
            self.idle_timer.cancel()
            self.idle_timer = None

    def _idle_quit(self):
        with self.lock:
            if self.playing:
                return
            self.gen += 1
            self.loading = False
        self.player.quit()

    # ---------- события mpv ----------
    def _on_player(self, kind: str, d: dict):
        if kind == "pos":
            self._on_pos(d["pos"])
        elif kind == "dur":
            shift = abs(self.dur - d["dur"]) > 1
            self.dur = d["dur"]
            if shift:
                self._push_state()
        elif kind == "loaded":
            with self.lock:
                self.loading, self.fails = False, 0
            self._push_state()
        elif kind == "end":
            if d["reason"] == "eof":
                t = self.current()
                if t:
                    self._report("finish", t, self.dur or self.pos)
                self._advance(1, auto=True)
            else:
                self._failed(d.get("code") or "play")
        elif kind == "remote":                 # пуск или пауза в приложении сервиса: плеер это уже сделал
            with self.lock:
                if self.loading or d["playing"] == self.playing:
                    return
                if d["playing"]:
                    self._idle_cancel()
                    self.playing = True
                    self._hold(True)
                else:
                    self._paused()
            self._store()
            self._push_state()
        elif kind == "quit":
            with self.lock:
                self.playing = self.loading = False
                self._hold(False)
            self._push_state()

    def _on_pos(self, pos: float):
        if self.loading:
            return
        whole = int(pos) != int(self.pos)
        self.pos = pos
        if not whole:
            return
        self.on_event("pos", {"pos": pos, "dur": self.dur})
        if self.dur and self.dur - pos < PREFETCH and not self.prefetching and self.next_stream is None:
            i = self._next_index(True)
            if i is not None:
                self.prefetching = True
                self.bg_pool.submit(self._prefetch, dict(self.queue[i]))

    def _prefetch(self, t: dict):
        try:
            st = self.provider(t["p"]).stream(t["id"])
            self.next_stream = (t["p"] + "|" + t["id"], time.monotonic(), st)
        except Exception as e:  # noqa: BLE001 — не вышло заранее, возьмём при переходе
            log.debug("адрес заранее: %s", e)
            self.next_stream = ("", 0.0, Stream(""))      # второй раз для этого трека не пробуем
        finally:
            self.prefetching = False

    def _extend(self, gen: int):
        """Поток подходит к концу — следующая порция. Повторы Яндекс присылает часто, их пропускаем."""
        with self.lock:
            st = self.station
            if not st or self.extending or len(self.queue) - self.idx - 1 >= RADIO_AHEAD:
                return
            self.extending, after = True, self.current()["id"]

        def run():
            try:
                p = self.provider(st["p"])
                got = self._mark(p.radio(st["id"], after), p, st["p"])
                with self.lock:
                    if self.station is st:
                        have = {t["id"] for t in self.queue[-50:]}
                        self.queue += [t for t in got if t["id"] not in have]
                        drop = max(0, self.idx - 50)          # сыгранное не копится бесконечно
                        self.queue, self.idx = self.queue[drop:], self.idx - drop
                self._push_state()
            except Exception as e:  # noqa: BLE001
                log.warning("продолжение потока: %s", e)
            finally:
                self.extending = False
        self.bg_pool.submit(run)

    # ---------- отчёты сервису ----------
    def _report(self, what: str, t: dict, sec: float):
        p = self.providers.get(t["p"])
        if p is None:
            return
        station = self.station["id"] if self.station else None

        def run():
            try:
                p.report(what, t, sec, station)
            except Exception as e:  # noqa: BLE001 — отчёт не должен мешать музыке
                log.debug("отчёт %s: %s", what, e)
        try:
            self.bg_pool.submit(run)
        except RuntimeError:
            pass                                  # «Музыка» закрывается

    def _report_leave(self):
        """Трек сменили вручную."""
        t = self.current()
        if t and not self.loading and self.pos >= 1:
            self._report("skip", t, self.pos)

    # ---------- последняя очередь ----------
    def _store(self):
        with self.lock:
            lo = max(0, self.idx - 50)
            data = {"idx": self.idx - lo if self.idx >= 0 else -1, "queue": self.queue[lo:lo + 300], "station": self.station,
                    "order": self.order[lo:lo + 300], "repeat": self.repeat, "pos": round(self.pos)}
            try:
                write_private(self.state_path, data)
            except OSError as e:
                log.warning("очередь не сохранена: %s", e)

    def _restore(self):
        try:
            d = json.loads(self.state_path.read_text())
            q = [dict(c, liked=bool(t.get("liked"))) for t in d["queue"] if (c := clean_track(t, "")) and c["p"] in self.providers]
            if not q or len(q) != len(d["queue"]) or not 0 <= int(d["idx"]) < len(q):
                return
            self.queue, self.idx = q, int(d["idx"])
            order = d.get("order")
            if isinstance(order, list) and len(order) == len(q) and all(type(k) is int for k in order):
                self.order = order
            self.repeat = d.get("repeat") if d.get("repeat") in REPEAT else "off"
            self.pos, self.dur = float(d.get("pos") or 0), float(q[self.idx]["dur"])
            st = d.get("station")
            if isinstance(st, dict) and st.get("id") and st.get("p") in self.providers:
                self.station = {"id": str(st["id"]), "p": st["p"], "title": str(st.get("title") or "")}
        except (OSError, ValueError, KeyError, TypeError):
            return

    def close(self):
        self.cancel_login()
        with self.lock:
            self._idle_cancel()
            self._hold(False)
            self.gen += 1
        self._store()
        self.mpv.quit()
        for pid in list(self.players):
            self._drop_player(pid)
        for p in self.providers.values():
            if p is not None:
                p.close()
        self.play_pool.shutdown(wait=False, cancel_futures=True)
        self.bg_pool.shutdown(wait=False, cancel_futures=True)
