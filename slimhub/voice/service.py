"""Голосовой поиск в лаунчере: порядок шагов и события для интерфейса (web/voice.js).

  кнопка микрофона → listen → recog → search → results → видео или Фильмотека
                                   ↘ go (окно настроек, ярлык)
Любой шаг прерывает «Назад» (close); новое нажатие кнопки во время записи — «фраза закончена», на других шагах — начать
заново. События: voice {step, …} — состояние целиком, voiceLevel {v} — громкость, voiceImg {…} — картинки результатов.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from slimhub import actions, config, devices as device_list, devnames, files, i18n, irblaster, keymap, vpn, weather
from slimhub.cinema.player import Player
from slimhub.cinema.providers import ProviderError, youtube
from slimhub.music import remote as music_remote
from slimhub.tv import service as tvlist
from slimhub.outputs.volume import Osd

from . import capture, catalog, engine, intent, photosindex, players, search, update, vpnvoice, ytlogin
from .remote import Remote

log = logging.getLogger(__name__)

SEARCH_S = 20
IMAGES_S = 25
REC_FRESH_S = 30 * 60           # рекомендации свежее этого показываются без обновления
REC_EVERY_S = 30 * 60           # заранее (предзагрузка включена) — не чаще; YouTube не любит частые запросы аккаунта
REC_FIRST_S = 90                # первая загрузка после старта лаунчера
SCREEN_KINDS = ("weather", "output", "bt", "wifi", "power", "dim", "help", "set", "setting", "suggest",
                "names", "ircmd", "ircmd_ask", "unknown_device", "unknown")
BACK_KINDS = ("power", "ircmd", "ircmd_ask")       # после команды устройству — туда, где нажали кнопку микрофона
CINEMA_WS = 3
MUSIC_WS, PHOTOS_WS = 11, 4             # столы «Музыки» и «Фотографий», если в ярлыках другого нет
TV_WS = 12                              # и «ТВ»
TV_APP_ID = "io.github.trpromin.slimhub.tv"
APP_CONTEXT = {"io.github.trpromin.slimhub.music": "music", "io.github.trpromin.slimhub.photos": "photos", TV_APP_ID: "tv",
               "io.github.trpromin.slimhub.cinema": "cinema"}
TIMER_UNIT = Path("/etc/systemd/user/slimhub-voice-update.timer")


def installed() -> bool:
    """Голосовой поиск поставлен install.sh. При запуске из репозитория — есть компоненты."""
    return TIMER_UNIT.exists() or (not config.PKG_DIR.is_relative_to("/opt/slimhub") and (update.root() / "state.json").exists())


def enabled() -> bool:
    return installed() and (config.load_settings() or {}).get("voice") is not False


def hint() -> dict | None:
    """Для «Требует внимания» и настроек (событие stats)."""
    if not installed():
        return None
    s = update.summary()
    return {"ready": s["ready"], "running": s["running"], "errors": s["errors"], "noModel": bool(s.get("noModel"))}


class VoicePlayer(Player):
    """mpv для YouTube. Свой сокет: плеер окна «Файлы» живёт в том же процессе."""

    def sock_path(self) -> str:
        return super().sock_path().replace(".sock", "-voice.sock")


def rec_file() -> Path:
    return config.state_dir() / "youtube-rec.json"


def rec_cache() -> dict:
    """Рекомендации SlimTube из кэша: {ts, items}."""
    try:
        d = json.loads(rec_file().read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("items"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"ts": 0, "items": []}


_rec_lock = threading.Lock()


def rec_refresh(stop=None) -> list[dict] | None:
    """Загрузить рекомендации (только со входом в аккаунт) и положить в кэш. None — нет входа или не получилось."""
    if not ytlogin.status()["signedIn"] or not update.summary()["youtube"]:
        return None
    if not _rec_lock.acquire(blocking=False):      # уже грузятся (предзагрузка): дождаться и взять из кэша
        if not _rec_lock.acquire(timeout=SEARCH_S * 2):
            return None
        _rec_lock.release()
        c = rec_cache()
        return c["items"] if time.time() - c.get("ts", 0) < REC_FRESH_S else None
    try:
        items = youtube.recommended(stop=stop)
    except ProviderError as e:
        log.info("рекомендации YouTube: %s", e.code)
        return None
    finally:
        _rec_lock.release()
    try:
        rec_file().parent.mkdir(parents=True, exist_ok=True)
        tmp = rec_file().with_suffix(".tmp")
        tmp.write_text(json.dumps({"ts": int(time.time()), "items": items}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, rec_file())
    except OSError as e:
        log.info("кэш рекомендаций не записан: %s", e)
    log.info("рекомендации YouTube: %d", len(items))
    return items


def tube_items(videos: list[dict]) -> list[dict]:
    """Видео из кэша или списка недавних в виде результатов поиска."""
    return [dict(x, source="youtube", sourceName="YouTube") for x in youtube.watch_mark(videos)]


DICTATE_FIELDS = ("settings", "vpn", "tz", "hw", "tube", "devname", "devinput")     # поля лаунчера, куда диктуют
EXPECT_S = 60                             # сколько ждать ответа на «Скажите имя»


class Session:
    def __init__(self, mode: str, src: str):
        self.mode, self.src = mode, src
        self.extra: dict = {}           # постоянные поля событий сеанса (SlimTube: home, view, recLoading, needLogin)
        self.stop, self.finish = threading.Event(), threading.Event()
        self.step = ""
        self.phrase = self.query = self.kind = ""
        self.play = False               # «включи … на ютубе»: первое найденное видео запускается само
        self.items: list[dict] = []
        self.failed: list[dict] = []


class Lines:
    """Строки JSON от дочернего процесса со сроком и прерыванием."""

    def __init__(self, argv: list[str], env: dict | None = None):
        self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", env=env, start_new_session=True)
        self.q: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True, name="voice-search").start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                self.q.put(json.loads(line))
            except ValueError:
                continue
        self.q.put(None)

    def next(self, deadline: float, stop: threading.Event):
        """Следующая строка; None — процесс закончился. TimeoutError — срок вышел, InterruptedError — прервано."""
        while True:
            if stop.is_set():
                raise InterruptedError
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError
            try:
                return self.q.get(timeout=min(0.15, left))
            except queue.Empty:
                continue

    def close(self):
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, 15)        # вместе с yt-dlp и Deno
            except OSError:
                self.proc.kill()


class Voice:
    def __init__(self, push, wake=None):
        self.push = push                    # push(событие, данные): из любого потока
        self.wake = wake or (lambda: None)  # включить погасший экран
        self.lock = threading.RLock()
        self.engine = engine.Engine()
        self.remote = Remote(self.on_remote_press, self.on_remote_release)
        self.player: VoicePlayer | None = None
        self.session: Session | None = None
        self.prev_ws: int | None = None
        self.context: str | None = None    # где нажали кнопку микрофона: music | photos | tv | cinema | None (intent.parse)
        self.playing: list[str] = []       # плееры Фильмотеки, игравшие до открытия экрана (players.py)
        self.tiles: list[dict] = []
        self.expect = 0.0                   # до какого времени следующая фраза — ответ экрану «Имена устройств»

    def start(self):
        self.remote.start()
        threading.Thread(target=self._rec_loop, daemon=True, name="voice-rec").start()
        threading.Thread(target=photosindex.get, daemon=True, name="voice-photos").start()      # имена для подсказок модели

    def _rec_loop(self):
        """Рекомендации SlimTube заранее: при включённой предзагрузке («Улучшение быстродействия») и входе в аккаунт."""
        time.sleep(REC_FIRST_S)
        while True:
            try:
                level = (config.load_settings() or {}).get("preload", "low")
                if level != "off" and time.time() - rec_cache().get("ts", 0) >= REC_EVERY_S and not update.media_busy():
                    rec_refresh()
            except Exception:  # noqa: BLE001 — фоновая загрузка не должна падать насовсем
                log.exception("предзагрузка рекомендаций")
            time.sleep(5 * 60)

    def shutdown(self):
        self.cancel()
        self.stop_player()
        self.engine.close()

    # ---------- кнопка ----------
    def on_remote_press(self):
        self.press("remote")

    def on_remote_release(self):
        s = self.session
        log.info("отпускание кнопки пульта: шаг %s", s.step if s else None)
        if s and s.step == "listen":
            s.finish.set()

    def press(self, src: str):
        """Нажата кнопка микрофона (не блокирует)."""
        s = self.session
        log.info("нажатие: источник %s, включено %s, шаг %s", src, enabled(), s.step if s else None)
        if not enabled():
            info = self.remote.info() if src == "remote" else None
            if info:                        # пульт открыл микрофон сам, а слушать некому: иначе он останется открытым
                self.remote.close(info)
            return
        if s and s.step == "listen" and not s.stop.is_set():
            log.info("нажатие во время записи (%s, шаг сеанса запущен источником %s): фраза закончена", src, s.src)
            s.finish.set()
            return
        if time.monotonic() < self.expect:     # на экране вопрос об имени: сказанное — ответ, а не команда и не фильм
            self.expect = 0.0
            return self.begin("dictate", src, {"field": "devname"})
        self.begin("search", src)

    def begin(self, mode: str, src: str = "ui", extra: dict | None = None):
        with self.lock:
            self.cancel()
            s = self.session = Session(mode, src)
            s.step = "listen"
            s.extra = dict(extra or {})
        log.info("сеанс начат: режим %s, источник %s", mode, src)
        threading.Thread(target=self._guard, args=(s, self._listen), daemon=True, name="voice").start()

    def tube(self, query: str = "", view: str = "recs"):
        """Экран SlimTube: страница «Рекомендации» (view="recs") или «Недавние» ("recent"), с запросом — поиск на YouTube."""
        with self.lock:
            self.cancel()
            s = self.session = Session("tube", "ui")
            s.kind = "youtube"
        if not query and view == "recent":
            try:
                s.items = tube_items(youtube.YouTubeSource({"id": "youtube"}).recent())
            except Exception:  # noqa: BLE001 — список недавних не должен мешать открыть экран
                log.exception("недавние видео YouTube")
            s.extra = {"home": True, "view": "recent"}
            self.show(s, "results")
            return
        if not query:
            signed = ytlogin.status()["signedIn"]
            cache = rec_cache() if signed else {"ts": 0, "items": []}
            fresh = time.time() - cache.get("ts", 0) < REC_FRESH_S
            s.items = tube_items(cache["items"])
            s.extra = {"home": True, "view": "recs", "needLogin": not signed, "recLoading": signed and not fresh}
            self.show(s, "results")
            if signed and not fresh:
                threading.Thread(target=self._tube_recs, args=(s,), daemon=True, name="voice-rec").start()
            return
        s.query = s.phrase = query
        threading.Thread(target=self._guard, args=(s, self._search), daemon=True, name="voice").start()

    def _tube_recs(self, s: Session):
        """Свежие рекомендации для открытого экрана SlimTube: пришли — список обновляется, если человек ещё на нём."""
        items = rec_refresh(s.stop)
        with self.lock:
            if self.session is not s or s.step != "results":
                return
            s.extra = dict(s.extra, recLoading=False)
            if items is not None:
                s.items = tube_items(items)
        self.show(s, "results")

    def cancel(self):
        with self.lock:
            s, self.session = self.session, None
        if s:
            s.stop.set()

    # ---------- события ----------
    def show(self, s: Session, step: str, **data):
        with self.lock:
            if s.stop.is_set() or self.session is not s:
                return False
            s.step = step
            code = data.get("code") or data.get("openError")
            log.info("шаг %s%s", step, " " + str(code) if code else "")
            self.push("voice", {"step": step, "mode": s.mode, "phrase": s.phrase, "query": s.query, "kind": s.kind,
                                "items": s.items, "failed": s.failed, **s.extra, **data})
        return True

    def error(self, s: Session, code: str, **data):
        self.show(s, "error", code=code, **data)

    def _guard(self, s: Session, fn, *a):
        try:
            fn(s, *a)
        except InterruptedError:
            pass
        except Exception:  # noqa: BLE001 — экран не должен остаться с вечной анимацией
            log.exception("голосовой поиск")
            self.error(s, "internal")

    # ---------- запись и распознавание ----------
    def _focus_launcher(self):
        """Экран голосового поиска — в лаунчере (стол 1). Прежний стол запоминается: «Назад» вернёт туда."""
        self.stop_player()
        if files.PLAY.busy():
            files.PLAY.stop()
        if not actions.sway_available():
            return
        cur = None
        try:
            cur = next((w.get("num") for w in json.loads(actions.swaymsg("-t", "get_workspaces") or "[]") if w.get("focused")), None)
        except ValueError:
            pass
        self.context = APP_CONTEXT.get(self._focused_app()) if cur != 1 else None
        if cur != 1:
            self.playing = players.playing()
        elif self.prev_ws is None:
            self.playing = []
        if cur != 1 or self.prev_ws is None:
            self.prev_ws = cur
        if cur != 1:
            actions.goto_workspace(1)

    @staticmethod
    def _focused_app() -> str:
        """app_id окна в фокусе (дерево sway). Окно эфира — плеер mpv, по заголовку это «ТВ»."""
        def walk(n):
            if n.get("focused"):
                if n.get("app_id") == "mpv" and str(n.get("name") or "").startswith("Slimhub TV"):
                    return TV_APP_ID
                return n.get("app_id") or ""
            for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []):
                r = walk(c)
                if r is not None:
                    return r
            return None
        try:
            return walk(json.loads(actions.swaymsg("-t", "get_tree") or "{}")) or ""
        except ValueError:
            return ""

    def _listen(self, s: Session):
        self.wake()
        self._focus_launcher()
        st = update.summary()
        if not st["ready"]:
            no_model = bool(st.get("noModel"))         # ставили с --no-voice: модель выбирает пользователь
            if installed() and not st["running"] and not (no_model and "stt" in st.get("components", {})):
                update.start_background(install=True)
            self.show(s, "setup", installed=installed(), errors=st["errors"], noModel=no_model)
            return
        self.show(s, "listen")
        threading.Thread(target=self.engine.warm, daemon=True, name="voice-warm").start()
        info = self.remote.info()
        source = info["source"] if info else capture.default_source()
        log.info("запись: пульт %s, источник %s", info and {"state": info["state"], "name": info["name"]}, source)
        if not source:
            return self.error(s, "no_mic")
        stream = self.remote.stream() if info else None       # до открытия: первые кадры не должны потеряться
        if info and info["state"] not in ("opening", "streaming") and s.src != "remote":
            self.remote.open(info)
        sent = [0.0]

        def level(db):
            now = time.monotonic()
            if now - sent[0] >= 0.1 and not s.stop.is_set():
                sent[0] = now
                self.push("voiceLevel", {"v": round(max(0.0, min(1.0, (db + 60) / 45)), 2)})

        try:
            pcm, meta = capture.record(source, s.stop, s.finish, level, stream=stream)
        except capture.CaptureError as e:
            log.info("запись не удалась: %s %s", e.code, e.meta)
            return self.error(s, e.code)
        finally:
            if info:
                self.remote.close(info)
        log.info("запись закончена: %s", {**meta, "bytes": len(pcm)})
        if not pcm:
            return
        self.show(s, "recog")
        lang = i18n.get_language()
        try:
            r = self.engine.recognize(pcm, intent.hotwords(lang, search.titles() + photosindex.names(), channels=tvlist.known_names(),
                                                                   devices=[d["name"] for d in devnames.voice()]
                                                                   + [x for cs in irblaster.commands().values() for c in cs
                                                                      for x in [c["name"], *c["phrases"]]]), s.stop)
        except engine.EngineError as e:
            return None if e.code == "stopped" else self.error(s, "stt_" + e.code)
        s.phrase = r["text"].strip().rstrip(".!?…")
        log.info("распознано за %s мс", r.get("ms"))       # саму фразу в журнал не пишем
        if s.mode == "check":
            self.show(s, "check", device=(info or {}).get("name") or source, ms=r.get("ms"), peak=meta["peak"],
                      seconds=meta["seconds"], understood=self.describe(s.phrase))
            return
        if s.mode == "dictate":
            return self._dictated(s)
        self._act(s)

    def _dictated(self, s: Session):
        """Микрофон рядом с полем поиска (mode="dictate"): сказанное уходит в это поле (s.extra["field"]), команды не разбираются."""
        text = " ".join(s.phrase.split())[:200]
        if not text:
            return self.error(s, "empty")
        if s.extra.get("field") == "tz":        # пояса названы латиницей: «Москва» → Europe/Moscow по названию города
            text = weather.timezone(text) or text
        self.show(s, "dictated", text=text)
        with self.lock:
            if self.session is s:
                self.session = None
        self.prev_ws = None

    def describe(self, phrase: str) -> dict:
        ph = photosindex.get() if self._photos_words(phrase) else photosindex.cached()
        cmd = intent.parse(phrase, i18n.get_language(), self.tiles, ph["people"], ph["albums"], self.context,
                           channels=tvlist.known_names(), devices=devnames.voice(), commands=irblaster.commands(),
                           outputs=device_list.outputs_map())
        # искать нечего («включи», «открой») — тоже не команда: тот же экран с предложениями, а не ошибка
        if cmd["kind"] == "none" or (cmd["kind"] == "cinema" and not cmd.get("query")):
            maybe = intent.guess(phrase, i18n.get_language())
            cmd = dict(maybe, kind="unknown", items=[catalog.public(i) for i in maybe["ids"]])
        # настройки из каталога — с тем, что нужно экрану: названием, местом и значениями
        if cmd["kind"] in ("set", "setting"):
            cmd = dict(cmd, item=catalog.public(cmd["id"]))
        elif cmd["kind"] == "suggest":
            cmd = dict(cmd, items=[catalog.public(i) for i in cmd["ids"]])
        return cmd

    def _photos_words(self, phrase: str) -> bool:
        """Нужны ли свежие имена людей и альбомов (запрос к Immich): фраза про фото или кнопку нажали в «Фотографиях»."""
        low = intent.clean(phrase)
        return self.context == "photos" or any(w in low for code in intent.LANGS for w in intent.PHOTOS[code] + intent.ALBUM[code])

    def _act(self, s: Session):
        cmd = self.describe(s.phrase)
        if cmd["kind"] == "go":
            self.show(s, "go", target=cmd["target"])
            with self.lock:
                if self.session is s:
                    self.session = None
            self.prev_ws = None
            return
        if cmd["kind"] == "music":
            return self._music(s, cmd)
        if cmd["kind"] == "photos":
            return self._photos(s, cmd)
        if cmd["kind"] == "tv":
            return self._tv(s, cmd)
        if cmd["kind"] == "vpn":
            return self._vpn(s, cmd)
        if cmd["kind"] in ("volume", "media"):
            return self._quick(s, cmd)
        if cmd["kind"] in SCREEN_KINDS:
            # Погода, выходы, Bluetooth, Wi-Fi, питание и настройки выполняет экран (web/voice.js) командами лаунчера:
            # им нужны окна и подтверждения интерфейса (пароль сети, код сопряжения, откат картинки)
            log.info("устройства: %s", cmd["kind"])
            self.show(s, "device", cmd=cmd)
            with self.lock:
                if self.session is s:
                    self.session = None
            if cmd["kind"] not in BACK_KINDS:      # туда возвращает сам экран (close)
                self.prev_ws = None
            return
        if cmd["kind"] == "cinema" and cmd.get("query"):
            return self._cinema(s, cmd)
        if not cmd.get("query"):
            return self.error(s, "yt_empty" if cmd["kind"] == "youtube" else "empty")
        s.kind, s.query, s.play = cmd["kind"], cmd["query"], bool(cmd.get("play"))
        self._search(s)

    # ---------- громкость и воспроизведение ----------
    def _quick(self, s: Session, cmd: dict):
        """«Громче», «пауза», «следующий трек»: экран закрывается, человек остаётся там, где был."""
        self.show(s, "opened")
        self.cancel()
        ws, self.prev_ws = self.prev_ws, None
        film, self.playing = self.playing, []
        if ws and ws != 1:
            actions.goto_workspace(ws)
        act = cmd["action"]
        log.info("%s: %s", cmd["kind"], act)
        if cmd["kind"] == "volume":
            if act in ("up", "down"):
                res = {}
                for _ in range(max(1, cmd["step"] // 5)):       # шаг громкости лаунчера — 5 %
                    res = actions.volume(act)
            else:
                res = actions.volume({"mute": "silence", "unmute": "unsilence"}.get(act, act), cmd.get("value"))
            Osd.show(res)
        elif act == "stop":         # «выключи», «выключи музыку / фильм / тв»
            what = cmd.get("what") or "all"
            if what != "music":
                stopped = players.stop(what)
                film = [p for p in film if p not in stopped]
            if what in ("all", "music"):
                music_remote.send("voice-yield")      # «Музыка» замолкает и уходит из «что играет»
        elif act == "pause":
            players.set_pause(film or players.sockets(), True)
            music_remote.send("voice-pause")
            return
        elif act == "play":
            paused = film or (players.sockets() if ws and ws != 1 else [])
            players.set_pause(paused, False) if paused else music_remote.send("voice-toggle")
            return
        else:
            music_remote.send("voice-" + act)
        players.set_pause(film, False)      # фильм шёл до команды — идёт дальше

    # ---------- VPN ----------
    def _vpn(self, s: Session, cmd: dict):
        """«Переключи VPN», «смени страну на Германию», «включи/выключи VPN»: службу slimhub-vpn просит сам лаунчер.
        Пока идёт подключение — экран «Переключаю VPN…»; готово — экран закрывается, лаунчер показывает уведомление."""
        cfg = config.load_config().get("vpn") or {}
        st = vpn.status(cfg)
        if st["state"] in ("not_installed", "not_logged_in"):
            return self.error(s, "vpn_" + st["state"])
        if st["state"] == "error":
            log.info("VPN: %s", st.get("error"))
            return self.error(s, "vpn_fail")
        lang = i18n.get_language()
        favs = vpnvoice.favorites(config.load_settings() or {})
        act, on, place = cmd["action"], cmd["action"] != "off", None
        if act == "next" and st["connected"]:
            nxt = vpnvoice.next_place(favs, st.get("location"))
            if not nxt:
                return self.error(s, "vpn_nofav")
            place = {"connect": nxt["connect"], "name": vpnvoice.country_name(nxt["iso"], lang, nxt["country"]) + (", " + nxt["city"] if nxt["city"] else "")}
        elif act == "country":
            place = vpnvoice.find_place(cmd["place"], lang, favs)
            if not place:
                locs = vpn.locations(cfg)        # редкая страна или город вне избранного: список службы (до 20 с)
                place = vpnvoice.find_place(cmd["place"], lang, favs, locs["locations"]) if locs["ok"] else None
            if not place:
                return self.error(s, "vpn_place")
        name = (place or {}).get("name") or ""
        log.info("VPN: %s%s", act, ", место найдено" if place else "")
        self.show(s, "vpn", vpn={"busy": True, "on": on, "name": name})
        res = vpn.switch(cfg, on, place["connect"] if place else None)
        if not res["ok"]:
            log.info("VPN: не переключился: %s", res.get("error"))
            return self.error(s, "vpn_fail")
        if self.show(s, "vpn", vpn={"busy": False, "on": on, "name": name}):
            with self.lock:
                if self.session is s:
                    self.session = None
            self.prev_ws = None

    # ---------- «Музыка» и «Фотографии» ----------
    def _tile_ws(self, target: str, default: int) -> int:
        tiles = (config.load_settings() or {}).get("tiles") or []
        ws = next((t.get("ws") for t in tiles if isinstance(t, dict) and t.get("target") == target and t.get("ws")), default)
        return int(ws) if isinstance(ws, int) or str(ws).isdigit() else default

    def _launch(self, s: Session, target: str, ws: int, argv: list[str]):
        """Закрыть экран голосового поиска, перейти на стол программы и передать ей команду."""
        self.show(s, "opened")
        self.cancel()
        self.prev_ws = None
        actions.goto_workspace(ws)
        actions.spawn([target, *argv])

    def _music(self, s: Session, cmd: dict):
        """«Включи песню …»: «Музыка» ищет и, если просили включить, играет найденное; пустой запрос — «Моя волна»."""
        if not shutil.which("slimhub-music"):
            return self.error(s, "music_missing")
        s.kind, s.query = "music", cmd["query"]
        log.info("музыка: %s", "включить" if cmd["play"] else "найти")
        self._launch(s, "slimhub-music", self._tile_ws("slimhub-music", MUSIC_WS),
                     ["--voice", json.dumps({"q": cmd["query"], "play": bool(cmd["play"])}, ensure_ascii=False)])

    def _search_app(self, s: Session, app: str):
        """Поиск по словам в выбранной программе: «Музыка» ищет запрос, «Фотографии» — человека, альбом или год."""
        if app == "music":
            return self._music(s, {"query": s.phrase, "play": False})
        ph = photosindex.get()
        self._photos(s, intent.parse_photos(intent.clean(s.phrase), i18n.get_language(), ph["people"], ph["albums"]))

    def _tv(self, s: Session, cmd: dict):
        """«Включи телевидение», «канал …», «добавь в избранное»: команду выполняет само «ТВ»."""
        if not shutil.which("slimhub-tv"):
            return self.error(s, "tv_missing")
        s.kind, s.query = "tv", cmd.get("channel") or ""
        log.info("ТВ: %s", cmd["action"])
        data = {k: cmd[k] for k in ("action", "channel", "digit", "tab", "category", "play") if k in cmd}
        self._launch(s, "slimhub-tv", self._tile_ws("slimhub-tv", TV_WS), ["--voice", json.dumps(data, ensure_ascii=False)])

    def _cinema(self, s: Session, cmd: dict):
        """«Найди фильм …»: Фильмотека открывается сразу, запрос стоит в её строке поиска (как в «Музыке»)."""
        if not shutil.which("slimhub-cinema"):
            return self.error(s, "internal")
        s.kind, s.query = "cinema", cmd["query"]
        log.info("фильмотека: найти")
        self._launch(s, "slimhub-cinema", self._tile_ws("slimhub-cinema", CINEMA_WS),
                     ["--voice", json.dumps({"q": cmd["query"], **({"play": True} if cmd.get("play") else {})}, ensure_ascii=False)])

    def _photos(self, s: Session, cmd: dict):
        """«Фото с Машей 2019 года», «альбом Отпуск»: «Фотографии» открываются с отобранными снимками."""
        if not shutil.which("slimhub-photos"):
            return self.error(s, "photos_missing")
        person, album, year = cmd.get("person"), cmd.get("album"), cmd.get("year")
        if not (person or album or year):
            s.query = cmd.get("query") or ""
            if s.query:
                return self.error(s, "photos_nothing")
            return self._launch(s, "slimhub-photos", self._tile_ws("slimhub-photos", PHOTOS_WS), [])    # «покажи фото»
        log.info("фото: %s", ", ".join(k for k, v in (("человек", person), ("альбом", album), ("год", year)) if v))
        f = {"person": person and person["id"], "name": person and person["name"], "album": album and album["id"],
             "albumName": album and album["name"], "year": year}
        self._launch(s, "slimhub-photos", self._tile_ws("slimhub-photos", PHOTOS_WS),
                     ["--open", json.dumps({k: v for k, v in f.items() if v}, ensure_ascii=False)])

    # ---------- поиск ----------
    def search_argv(self, s: Session) -> list[str]:
        return [sys.executable, "-P", "-m", "slimhub.voice.search", s.kind, "--lang", i18n.get_language(), "--", s.query]

    def _search(self, s: Session):
        s.items, s.failed = [], []
        if s.kind == "youtube" and not update.summary()["youtube"]:
            return self.error(s, "yt_not_installed")
        self.show(s, "search")
        run = Lines(self.search_argv(s))
        done = None
        try:
            end = time.monotonic() + SEARCH_S
            while done is None:
                d = run.next(end, s.stop)
                if d is None:
                    break
                if d.get("done"):
                    done = d
                elif d.get("error"):
                    s.failed.append({"name": d.get("name") or "", "code": d["error"]})
                elif d.get("items"):
                    got = youtube.watch_mark(d["items"]) if d["source"] == "youtube" else d["items"]
                    s.items = s.items + [dict(x, source=d["source"], sourceName=d.get("name") or "") for x in got]
                    self.show(s, "search")
            if s.items:
                self.show(s, "results")
                if s.play and s.kind == "youtube":      # картинки остальных подгружаются, пока видео открывается
                    threading.Thread(target=self._guard, args=(s, self._open, 0), daemon=True, name="voice-open").start()
            elif done is None:
                return self.error(s, "internal")
            elif not done.get("sources"):
                return self.error(s, "no_source")
            elif s.failed:
                return self.error(s, "yt_" + s.failed[0]["code"] if s.kind == "youtube" else "sources_down")
            else:
                return self.error(s, "nothing")
            end = time.monotonic() + IMAGES_S
            while True:
                d = run.next(end, s.stop)
                if d is None:
                    return
                if d.get("img"):
                    self.push("voiceImg", d["img"])
        except TimeoutError:
            if done is not None:
                return
            if s.items:                     # часть источников успела ответить
                self.show(s, "results", late=True)
            else:
                self.error(s, "timeout")
        finally:
            run.close()

    # ---------- открыть найденное ----------
    def _open(self, s: Session, i: int):
        it = s.items[i]
        if it["source"] == "youtube":
            self.show(s, "opening", at=i)
            try:
                res = self._play(it["id"], s.stop)
            except ProviderError as e:
                if e.code != "stopped":
                    self.show(s, "results", at=i, openError="yt_" + e.code)
                return
            self.show(s, "results", at=i, **({} if res.get("ok") else {"openError": res.get("code") or "internal"}))
            return
        if not shutil.which("slimhub-cinema"):
            self.show(s, "results", at=i, openError="internal")
            return
        tiles = (config.load_settings() or {}).get("tiles") or []
        ws = next((t.get("ws") for t in tiles if isinstance(t, dict) and t.get("target") == "slimhub-cinema" and t.get("ws")), CINEMA_WS)
        self.show(s, "opened")
        self.cancel()
        self.prev_ws = None
        actions.goto_workspace(int(ws))
        actions.spawn(["slimhub-cinema", "--open", json.dumps({"source": it["source"], "id": it["id"]})])

    def _play(self, vid: str, stop) -> dict:
        if self.player is None:
            self.player = VoicePlayer(self._played)
        st = config.load_settings() or {}
        self.player.lang, self.player.theme = i18n.get_language(), st.get("theme")
        self.player.keys = keymap.mpv_keys(st, files.PLAYER_KEYS)
        return youtube.YouTubeSource({"id": "youtube"}).play(self.player, vid, False, stop=stop)

    def _played(self, _kind: str, data: dict):
        self.push("voicePlayed", {"failed": bool(data.get("failed"))})
        # видео закрыли: отметки в открытом списке обновляются, выбор остаётся на нём
        s = self.session
        if s and s.step == "results" and s.items:
            with self.lock:
                s.items = [m if x.get("source") == "youtube" else x for x, m in zip(s.items, youtube.watch_mark(s.items))]
            at = next((i for i, x in enumerate(s.items) if x.get("id") == data.get("id")), None)
            self.show(s, "results", **({"at": at} if at is not None else {}))

    def stop_player(self):
        if self.player and self.player.busy():
            self.player.stop()

    # ---------- команды интерфейса ----------
    def call(self, action: str, d: dict) -> dict:
        s = self.session
        if action not in ("tiles", "status", "loginPoll", "account"):
            log.info("команда экрана: %s (шаг %s)", action, s.step if s else None)
        if action == "expect":              # экран спросил имя: следующая фраза с любой кнопки микрофона уйдёт ему
            self.expect = time.monotonic() + EXPECT_S if d.get("on") else 0.0
        elif action == "start":
            self.expect = 0.0
            mode = d.get("mode")
            if mode == "dictate":
                if d.get("field") not in DICTATE_FIELDS:
                    return {"ok": False, "code": "bad_args"}
                self.begin("dictate", extra={"field": d["field"]})
            else:
                self.begin("check" if mode == "check" else "search")
        elif action == "finish":
            if s:
                s.finish.set()
        elif action == "close":
            self.expect = 0.0
            self.close(bool(d.get("home")), bool(d.get("resume")))
        elif action == "retry":
            if s and s.query and s.kind in ("youtube", "cinema"):
                self._again(s, s.kind)
            else:
                self.begin(s.mode if s else "search", extra=s.extra if s and s.mode == "dictate" else None)
        elif action == "youtube":
            q = d.get("q")
            if isinstance(q, str) and q.strip():
                # строка «Искать на YouTube» на экране похожих настроек: фраза — запрос, прежнего поиска нет
                with self.lock:
                    self.cancel()
                    n = self.session = Session("search", "ui")
                n.phrase = n.query = " ".join(q.split())[:200]
                n.kind = "youtube"
                threading.Thread(target=self._guard, args=(n, self._search), daemon=True, name="voice").start()
            elif s and s.query:
                self._again(s, "youtube")
        elif action == "say":
            # «Возможно, вы имели в виду»: выбранная команда выполняется так же, как сказанная
            q = d.get("q")
            if not isinstance(q, str) or not q.strip():
                return {"ok": False, "code": "bad_args"}
            with self.lock:
                self.cancel()
                n = self.session = Session("search", "ui")
            n.phrase = " ".join(q.split())[:200]
            threading.Thread(target=self._guard, args=(n, self._act), daemon=True, name="voice-say").start()
        elif action == "cinema":
            # строка «Искать в Фильмотеке» на экране похожих настроек: фраза могла быть названием фильма
            q = d.get("q")
            if not isinstance(q, str) or not q.strip():
                return {"ok": False, "code": "bad_args"}
            with self.lock:
                self.cancel()
                n = self.session = Session("search", "ui")
            threading.Thread(target=self._guard, args=(n, self._cinema, {"query": " ".join(q.split())[:200]}),
                             daemon=True, name="voice-cinema").start()
        elif action in ("music", "photos"):
            # «Искать в «Музыке»» и «Искать в «Фотографиях»» на экране нераспознанной фразы
            q = d.get("q")
            if not isinstance(q, str) or not q.strip():
                return {"ok": False, "code": "bad_args"}
            with self.lock:
                self.cancel()
                n = self.session = Session("search", "ui")
            n.phrase = " ".join(q.split())[:200]
            threading.Thread(target=self._guard, args=(n, self._search_app, action), daemon=True, name="voice-app").start()
        elif action == "open":
            i = d.get("i")
            if not s or s.step != "results" or not isinstance(i, int) or not 0 <= i < len(s.items):
                return {"ok": False, "code": "bad_args"}
            threading.Thread(target=self._guard, args=(s, self._open, i), daemon=True, name="voice-open").start()
        elif action == "stopOpening":
            # «Назад», пока открывается видео: к результатам, сам поиск не повторяем
            if s and s.step == "opening":
                n = Session(s.mode, s.src)
                n.phrase, n.query, n.kind, n.items, n.failed = s.phrase, s.query, s.kind, s.items, s.failed
                n.extra = s.extra
                with self.lock:
                    s.stop.set()
                    self.session = n
                self.show(n, "results", at=d.get("at") or 0)
        elif action == "tiles":
            self.tiles = [{"id": str(t.get("id")), "name": str(t.get("name") or ""), "sub": str(t.get("sub") or "")}
                          for t in d.get("tiles") or [] if isinstance(t, dict)]
        elif action == "status":
            r = self.remote.info()
            return dict(update.summary(), ok=True, installed=installed(), device=r["name"] if r else None)
        elif action == "tube":
            q = d.get("q")
            self.tube(" ".join(q.split())[:200] if isinstance(q, str) else "", "recent" if d.get("view") == "recent" else "recs")
        elif action in ("account", "loginStart", "loginPoll", "loginStop", "logout"):
            return ytlogin.call(action)         # аккаунт Google для YouTube (меню шестерёнки на экране результатов)
        elif action == "update":
            if not installed():
                return {"ok": False, "code": "not_installed"}
            if not update.running():
                update.start_background()
        elif action in ("model", "modelRemove"):
            if not installed():
                return {"ok": False, "code": "not_installed"}
            mid = d.get("id")
            if mid not in update.MODELS:
                return {"ok": False, "code": "bad_args"}
            if update.running():
                return {"ok": False, "code": "busy"}
            if action == "model":
                update.start_background(model=mid)
            elif not update.remove_model(mid):
                return {"ok": False, "code": "busy"}
        else:
            return {"ok": False, "code": "bad_args"}
        return {"ok": True}

    def _again(self, old: Session, kind: str):
        n = Session(old.mode, old.src)
        n.phrase, n.query, n.kind = old.phrase, old.query, kind
        with self.lock:
            old.stop.set()
            self.session = n
        threading.Thread(target=self._guard, args=(n, self._search), daemon=True, name="voice").start()

    def close(self, home: bool, resume: bool = False):
        """Окно закрыто. «Назад» возвращает на стол, с которого нажали кнопку; Home — остаётся в лаунчере.
        resume — после «включи телевизор / ресивер» фильм, игравший до команды, идёт дальше."""
        self.cancel()
        self.stop_player()
        ws, self.prev_ws = self.prev_ws, None
        film, self.playing = self.playing, []
        if not home and ws and ws != 1:
            actions.goto_workspace(ws)
            if resume:
                players.set_pause(film, False)
