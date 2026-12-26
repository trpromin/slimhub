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

from slimhub import actions, config, files, i18n, keymap
from slimhub.cinema.player import Player
from slimhub.cinema.providers import ProviderError, youtube

from . import capture, engine, intent, search, update, ytlogin
from .remote import Remote

log = logging.getLogger(__name__)

SEARCH_S = 20
IMAGES_S = 25
CINEMA_WS = 3
TIMER_UNIT = Path("/etc/systemd/user/slimhub-voice-update.timer")


def installed() -> bool:
    """Голосовой поиск поставлен install.sh (без --no-voice). При запуске из репозитория — есть компоненты."""
    return TIMER_UNIT.exists() or (not config.PKG_DIR.is_relative_to("/opt/slimhub") and (update.root() / "state.json").exists())


def enabled() -> bool:
    return installed() and (config.load_settings() or {}).get("voice") is not False


def hint() -> dict | None:
    """Для «Требует внимания» и настроек (событие stats)."""
    if not installed():
        return None
    s = update.summary()
    return {"ready": s["ready"], "running": s["running"], "errors": s["errors"]}


class VoicePlayer(Player):
    """mpv для YouTube. Свой сокет: плеер окна «Файлы» живёт в том же процессе."""

    def sock_path(self) -> str:
        return super().sock_path().replace(".sock", "-voice.sock")


class Session:
    def __init__(self, mode: str, src: str):
        self.mode, self.src = mode, src
        self.stop, self.finish = threading.Event(), threading.Event()
        self.step = ""
        self.phrase = self.query = self.kind = ""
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
        self.tiles: list[dict] = []

    def start(self):
        self.remote.start()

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
        self.begin("search", src)

    def begin(self, mode: str, src: str = "ui"):
        with self.lock:
            self.cancel()
            s = self.session = Session(mode, src)
            s.step = "listen"
        log.info("сеанс начат: режим %s, источник %s", mode, src)
        threading.Thread(target=self._guard, args=(s, self._listen), daemon=True, name="voice").start()

    def tube(self, query: str = ""):
        """Экран SlimTube (ярлык на главном экране): без запроса — недавно открытые видео, с запросом — поиск на YouTube."""
        with self.lock:
            self.cancel()
            s = self.session = Session("tube", "ui")
            s.kind = "youtube"
        if not query:
            try:
                recent = youtube.YouTubeSource({"id": "youtube"}).recent()
            except Exception:  # noqa: BLE001 — список недавних не должен мешать открыть экран
                log.exception("недавние видео YouTube")
                recent = []
            s.items = [dict(x, source="youtube", sourceName="YouTube") for x in recent]
            self.show(s, "results")
            return
        s.query = s.phrase = query
        threading.Thread(target=self._guard, args=(s, self._search), daemon=True, name="voice").start()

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
                                "items": s.items, "failed": s.failed, **data})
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
        if cur != 1 or self.prev_ws is None:
            self.prev_ws = cur
        if cur != 1:
            actions.goto_workspace(1)

    def _listen(self, s: Session):
        self.wake()
        self._focus_launcher()
        st = update.summary()
        if not st["ready"]:
            if installed() and not st["running"]:
                update.start_background(install=True)
            self.show(s, "setup", installed=installed(), errors=st["errors"])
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
            r = self.engine.recognize(pcm, intent.hotwords(lang, search.titles()), s.stop)
        except engine.EngineError as e:
            return None if e.code == "stopped" else self.error(s, "stt_" + e.code)
        s.phrase = r["text"].strip().rstrip(".!?…")
        log.info("распознано за %s мс", r.get("ms"))       # саму фразу в журнал не пишем
        if s.mode == "check":
            self.show(s, "check", device=(info or {}).get("name") or source, ms=r.get("ms"), peak=meta["peak"],
                      seconds=meta["seconds"], understood=self.describe(s.phrase))
            return
        self._act(s)

    def describe(self, phrase: str) -> dict:
        return intent.parse(phrase, i18n.get_language(), self.tiles)

    def _act(self, s: Session):
        cmd = self.describe(s.phrase)
        if cmd["kind"] == "go":
            self.show(s, "go", target=cmd["target"])
            with self.lock:
                if self.session is s:
                    self.session = None
            self.prev_ws = None
            return
        if not cmd.get("query"):
            return self.error(s, "yt_empty" if cmd["kind"] == "youtube" else "empty")
        s.kind, s.query = cmd["kind"], cmd["query"]
        self._search(s)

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
                    s.items = s.items + [dict(x, source=d["source"], sourceName=d.get("name") or "") for x in d["items"]]
                    self.show(s, "search")
            if s.items:
                self.show(s, "results")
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

    def stop_player(self):
        if self.player and self.player.busy():
            self.player.stop()

    # ---------- команды интерфейса ----------
    def call(self, action: str, d: dict) -> dict:
        s = self.session
        if action not in ("tiles", "status", "loginPoll", "account"):
            log.info("команда экрана: %s (шаг %s)", action, s.step if s else None)
        if action == "start":
            self.begin("check" if d.get("mode") == "check" else "search")
        elif action == "finish":
            if s:
                s.finish.set()
        elif action == "close":
            self.close(bool(d.get("home")))
        elif action == "retry":
            if s and s.query:
                self._again(s, s.kind)
            else:
                self.begin(s.mode if s else "search")
        elif action == "youtube":
            if s and s.query:
                self._again(s, "youtube")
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
            self.tube(" ".join(q.split())[:200] if isinstance(q, str) else "")
        elif action in ("account", "loginStart", "loginPoll", "loginStop", "logout"):
            return ytlogin.call(action)         # аккаунт Google для YouTube (меню шестерёнки на экране результатов)
        elif action == "update":
            if not installed():
                return {"ok": False, "code": "not_installed"}
            if not update.running():
                update.start_background(install=not update.summary()["ready"])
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

    def close(self, home: bool):
        """Окно закрыто. «Назад» возвращает на стол, с которого нажали кнопку; Home — остаётся в лаунчере."""
        self.cancel()
        self.stop_player()
        ws, self.prev_ws = self.prev_ws, None
        if not home and ws and ws != 1:
            actions.goto_workspace(ws)
