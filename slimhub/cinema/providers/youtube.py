"""Источник «YouTube»: поиск и воспроизведение через yt-dlp и mpv, снаружи — обычный интерфейс Фильмотеки.

yt-dlp ставит и обновляет slimhub/voice/update.py (отдельное окружение Python вместе с Deno). Доступ неофициальный:
YouTube время от времени меняется, и до обновления yt-dlp поиск или видео могут не открываться. Учётная запись не нужна,
видео на диск не сохраняются. Каталога у источника нет: в списке — недавно открытые видео, остальное находит поиск.
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import Context, Provider, ProviderError

log = logging.getLogger(__name__)

ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
TEST_VIDEO = "jNQXAC9IVRw"      # первое видео YouTube: проверка обновления (voice/update.py)
SEARCH_S, RESOLVE_S = 20, 30
# Качество по умолчанию (настройка лаунчера ytQuality, выбор — в правом верхнем углу результатов YouTube). Не выше
# 1080p и без AV1: у встроенной графики Intel до 11-го поколения нет аппаратного декодера AV1.
QUALITIES = (1080, 720, 480, 360)


def video_format(height: int = 1080) -> str:
    h = height if height in QUALITIES else QUALITIES[0]
    return f"bv*[height<={h}][vcodec!^=av01]+ba/b[height<={h}]/bv*[height<={h}]+ba/b"


FORMAT = video_format()
KEEP = 60

ERRORS = [("age", r"confirm your age|age.restricted|inappropriate for some users"),
          ("bot", r"not a bot|\b429\b|too many requests"),
          ("network", r"urlopen error|connect to proxy|timed out|name resolution|network is unreachable|"
                      r"connection (?:refused|reset)|failed to resolve|transporterror|proxyerror"),
          ("private", r"private video|members.only|join this channel"),
          ("region", r"available in your country|blocked it in your country"),
          ("gone", r"video unavailable|has been removed|no longer available|not available")]


def error_code(text: str) -> str:
    low = text.lower()
    return next((code for code, rx in ERRORS if re.search(rx, low)), "youtube")


def tool() -> str:
    from slimhub.voice import update
    exe = update.tools().get("ytdlp")
    if not exe:
        raise ProviderError("not_installed", "yt-dlp")
    return exe


def cookies_path() -> Path:
    """Cookies аккаунта Google (вход — slimhub/voice/ytlogin.py). Нет файла — YouTube без входа."""
    from slimhub import config
    return config.config_dir() / "youtube-cookies.txt"


def run(args: list[str], timeout: float, exe: str | None = None, stop: threading.Event | None = None,
        account: bool = True) -> dict:
    """yt-dlp с ответом JSON. Настройки пользователя yt-dlp не читаются; Deno лежит рядом с программой.
    Есть вход в аккаунт — cookies передаются yt-dlp (он же их и обновляет); account=False — запрос без входа."""
    exe = exe or tool()
    env = dict(os.environ, PATH=os.path.dirname(exe) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"))
    cookies = cookies_path()
    auth = ["--cookies", str(cookies)] if account and cookies.is_file() else []
    argv = [exe, "--ignore-config", "--no-warnings", "--no-cache-dir", "--socket-timeout", "10", "--retries", "1",
            "--extractor-retries", "1", *auth, "-J", *args]
    try:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                             text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        raise ProviderError("not_installed", str(e)) from None
    end = time.monotonic() + timeout
    while True:
        try:
            out, err = p.communicate(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            stopped = stop is not None and stop.is_set()
            if stopped or time.monotonic() > end:
                p.kill()
                p.communicate()
                raise ProviderError("stopped" if stopped else "timeout") from None
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ProviderError(error_code(err), err.strip().splitlines()[-1][:200] if err.strip() else "")
    # Без связи поиск отвечает списком из одного null и кодом 1: это ошибка, а не «ничего не найдено»
    if p.returncode and not any(data.get("entries") or []) and not data.get("formats"):
        raise ProviderError(error_code(err), err.strip()[:200])
    return data


# ---------- что уже смотрели: позиция по id видео, только у нас (историю youtube.com не читаем) ----------
WATCH_DONE = 0.9                # досмотрено: с этой доли длительности видео считается просмотренным
WATCH_MIN = 10                  # короче этого (секунды от начала) позицию не запоминаем
WATCH_BACK = 3                  # продолжаем чуть раньше места остановки
WATCH_KEEP = 500
TICKS = 10_000_000
_watch_lock = threading.Lock()


def _watch_file() -> Path:
    from slimhub import config
    return config.state_dir() / "youtube-watch.json"


def watch_load() -> dict[str, dict]:
    """{id: {pos, dur, ts}} — секунды и время последнего просмотра."""
    try:
        d = json.loads(_watch_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(v, dict) and ID_RE.match(k)} if isinstance(d, dict) else {}


def watch_save(vid: str, pos: float, dur: float) -> None:
    """Запомнить, где остановились. Позиция в первых секундах ничего не меняет; с WATCH_DONE видео считается просмотренным."""
    if not ID_RE.match(str(vid)) or not dur or dur <= 0 or pos < WATCH_MIN:
        return
    pos = dur if pos >= dur * WATCH_DONE else min(pos, dur)
    with _watch_lock:
        d = watch_load()
        d[vid] = {"pos": int(pos), "dur": int(dur), "ts": int(time.time())}
        if len(d) > WATCH_KEEP:
            d = dict(sorted(d.items(), key=lambda kv: kv[1].get("ts", 0), reverse=True)[:WATCH_KEEP])
        try:
            _watch_file().parent.mkdir(parents=True, exist_ok=True)
            tmp = _watch_file().with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, _watch_file())
        except OSError as e:
            log.info("позиции просмотра не записаны: %s", e)


def watch_start(vid: str) -> float:
    """С какой секунды продолжить: 0 — новое или уже просмотренное видео."""
    w = watch_load().get(vid)
    if not w or w.get("pos", 0) < WATCH_MIN or w["pos"] >= (w.get("dur") or 0) * WATCH_DONE:
        return 0.0
    return float(max(0, w["pos"] - WATCH_BACK))


def watch_mark(items: list[dict]) -> list[dict]:
    """Отметки просмотра в карточках: played — досмотрено, progress (1–99) и positionTicks — начато. У эфиров отметок нет."""
    w = watch_load()
    out = []
    for it in items:
        x = w.get(it.get("id"))
        dur = (x or {}).get("dur") or it.get("seconds") or 0
        if not x or it.get("live") or dur <= 0:
            out.append(it)
        elif x["pos"] >= dur * WATCH_DONE:
            out.append(dict(it, played=True, progress=0, positionTicks=0))
        else:
            out.append(dict(it, played=False, progress=min(99, max(1, round(x["pos"] / dur * 100))), positionTicks=int(x["pos"] * TICKS)))
    return out


def entry(e: dict) -> dict | None:
    """Видео из ответа поиска → элемент списка Фильмотеки."""
    vid = e.get("id")
    if not isinstance(vid, str) or not ID_RE.match(vid) or not e.get("title"):
        return None         # каналы и плейлисты
    sec = e.get("duration")
    return {"id": vid, "type": "Movie", "name": str(e["title"])[:300], "sort": str(e["title"])[:300],
            "year": None, "genres": [], "minutes": round(sec / 60) if sec else 0, "seconds": int(sec or 0),
            "age": "", "rating": None, "overview": str(e.get("description") or "")[:2000],
            "tagline": str(e.get("channel") or e.get("uploader") or "")[:120], "people": [], "played": False,
            "progress": 0, "positionTicks": 0, "live": e.get("live_status") == "is_live",
            "poster": f"/vi/{vid}", "backdrop": f"/vi/{vid}", "badge": ""}


def search(query: str, limit: int = 27, exe: str | None = None, lang: str = "", stop=None) -> list[dict]:
    args = ["--flat-playlist"]
    if lang in ("ru", "en", "de"):
        args += ["--extractor-args", f"youtube:lang={lang}"]
    d = run([*args, "--", f"ytsearch{int(limit)}:{' '.join(query.split())[:200]}"], SEARCH_S, exe, stop)
    return [x for x in (entry(e) for e in d.get("entries") or [] if isinstance(e, dict)) if x]


def quality() -> int:
    """Качество из настроек лаунчера (ytQuality): высота кадра из QUALITIES."""
    from slimhub import config
    try:
        h = int((config.load_settings() or {}).get("ytQuality") or 0)
    except (TypeError, ValueError):
        h = 0
    return h if h in QUALITIES else QUALITIES[0]


def recommended(limit: int = 30, exe: str | None = None, stop=None) -> list[dict]:
    """Рекомендации главной страницы YouTube (:ytrec). Личные — только со входом в аккаунт (cookies_path)."""
    d = run(["--flat-playlist", "--playlist-end", str(int(limit)), "--", ":ytrec"], SEARCH_S, exe, stop)
    return [x for x in (entry(e) for e in d.get("entries") or [] if isinstance(e, dict)) if x]


# Быстрый путь (только со входом в аккаунт): один клиент вместо двух, иначе yt-dlp решает JS-задачи YouTube в Deno дважды.
# Страницу видео НЕ пропускать (player_skip=webpage): из неё yt-dlp берёт visitor ID и номер аккаунта. Без них YouTube
# отвечает на запрос как обычно, но сами потоки может не отдать (403), и выигрыша почти нет: вместо страницы yt-dlp
# делает другой запрос (next).
FAST_ARGS = ["--extractor-args", "youtube:player_client=tv_downgraded"]
PROBE_S = 6                     # проверка адреса потока
WAIT_MAX_S = 30                 # дольше YouTube начала видео не ждём
ANON_S = 3600                   # потоки аккаунта не отдаются — столько начинаем с запроса без входа
_anon_until = 0.0


def _streams(d: dict) -> tuple[dict, dict | None]:
    """Ответ yt-dlp → формат видео и отдельный формат звука (или None)."""
    parts = d.get("requested_formats") or [d]
    video = next((f for f in parts if f.get("vcodec") not in (None, "none")), parts[0])
    audio = next((f for f in parts if f is not video and f.get("acodec") not in (None, "none")), None)
    if not str(video.get("url") or "").startswith("https://") or (audio and not str(audio.get("url")).startswith("https://")):
        raise ProviderError("youtube", "no url")
    return video, audio


def _headers(video: dict) -> dict:
    # Файлы cookies и прочее сюда не попадают: только безобидные заголовки, без которых сервер отвечает отказом
    return {k: v for k, v in (video.get("http_headers") or {}).items() if k in ("User-Agent", "Accept-Language", "Referer")}


def probe(url: str, headers: dict) -> int:
    """Код отказа сервера на такой же запрос, какой сделает mpv (Range: bytes=0-). 0 — поток отдаётся или связи нет:
    во втором случае решает плеер."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={**headers, "Range": "bytes=0-"}), timeout=PROBE_S) as r:
            r.read(1)
    except urllib.error.HTTPError as e:
        e.close()
        return e.code
    except (OSError, ValueError, http.client.HTTPException):
        pass
    return 0


def refused(urls: list[str], headers: dict, stop: threading.Event | None = None) -> int:
    """Код отказа, если хоть один поток не отдаётся; 0 — всё в порядке. Видео и звук проверяются одновременно."""
    codes = [0] * len(urls)

    def check(i: int) -> None:
        codes[i] = probe(urls[i], headers)
    threads = [threading.Thread(target=check, args=(i,), daemon=True, name="youtube-probe") for i in range(len(urls))]
    for t in threads:
        t.start()
    end = time.monotonic() + PROBE_S * 2
    while any(t.is_alive() for t in threads) and not any(codes) and time.monotonic() < end:
        if stop is not None and stop.is_set():
            raise ProviderError("stopped")
        threads[0].join(0.05)
        time.sleep(0.01)
    return next((c for c in codes if c), 0)


def playable(video: dict, audio: dict | None, stop: threading.Event | None = None) -> bool:
    """Отдаёт ли YouTube потоки. Перед видео с рекламой он не отдаёт их, пока реклама не кончилась бы
    (yt-dlp сообщает это время в available_at): тогда ждём его и проверяем ещё раз."""
    urls, headers = [f["url"] for f in (video, audio) if f], _headers(video)
    code = refused(urls, headers, stop)
    if not code:
        return True
    wait = max(f.get("available_at") or 0 for f in (video, audio) if f) - time.time()
    if 0 < wait <= WAIT_MAX_S:
        log.info("YouTube: поток будет доступен через %.0f с, ждём", wait)
        if (stop or threading.Event()).wait(wait + 0.5):
            raise ProviderError("stopped")
        code = refused(urls, headers, stop)
    if code:
        log.warning("YouTube: поток не отдаётся (HTTP %s)", code)
    return not code


def resolve(vid: str, exe: str | None = None, stop=None, height: int | None = None) -> dict:
    """Адреса потоков видео: {url, audio, headers, item, duration}. Адреса действуют несколько часов и проверены:
    yt-dlp может ответить без ошибки адресом, который YouTube потом не отдаёт.
    height — предел качества; по умолчанию из настроек (quality()).

    Со входом в аккаунт: быстрый путь; ошибка — обычный; потоки не отдаются — без входа (обычный путь дал бы потоки
    того же клиента)."""
    global _anon_until
    if not ID_RE.match(vid or ""):
        raise ProviderError("bad_args")
    args = ["--no-playlist", "-f", video_format(height or quality()), "--", "https://www.youtube.com/watch?v=" + vid]
    fast, plain, anon = ("быстрый", FAST_ARGS, True), ("обычный", [], True), ("без входа", [], False)
    if not cookies_path().is_file():
        ways = [anon]
    elif time.monotonic() < _anon_until:
        ways = [anon, fast, plain]
    else:
        ways = [fast, plain, anon]
    error, denied = None, set()                 # denied: не отдались потоки аккаунта (True), без входа (False)
    for way in ways:
        name, extra, account = way
        if way is plain and True in denied:
            continue
        if way is anon and way is not ways[0] and True not in denied:
            continue
        t0 = time.monotonic()
        try:
            d = run(extra + args, RESOLVE_S, exe, stop, account=account)
            video, audio = _streams(d)
        except ProviderError as e:
            if e.code in ("stopped", "not_installed"):
                raise
            log.info("YouTube: путь «%s» не сработал (%s)", name, e.code)
            error = e
            continue
        t1 = time.monotonic()
        if not playable(video, audio, stop):
            denied.add(account)
            continue
        log.info("YouTube: адрес получен, путь «%s», %.1f с, проверка %.1f с", name, t1 - t0, time.monotonic() - t1)
        if way is anon and True in denied:
            _anon_until = time.monotonic() + ANON_S
        break
    else:
        raise ProviderError("refused") if denied or error is None else error
    item = entry(d) or {"id": vid, "name": vid}
    height = video.get("height")
    return {"url": video["url"], "audio": audio["url"] if audio else None, "headers": _headers(video), "item": item,
            "duration": float(d["duration"]) if d.get("duration") else None, "badge": f"{height}p" if height else ""}


def thumbnail(vid: str, size: str = "mqdefault") -> tuple[bytes, str] | None:
    if not ID_RE.match(vid or ""):
        return None
    try:
        with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/{size}.jpg", timeout=10) as r:
            return r.read(4 << 20), r.headers.get("Content-Type") or "image/jpeg"
    except OSError:
        return None


class YouTubeSource(Provider):
    TYPE = "youtube"
    TITLE = "YouTube"
    DESCRIPTION = {"ru": "Поиск и просмотр видео YouTube без учётной записи.",
                   "en": "Search and watch YouTube videos without an account.",
                   "de": "YouTube-Videos ohne Konto suchen und ansehen."}
    REQUIRES = {"ru": "Требуется: интернет. Доступ неофициальный: после изменений на стороне YouTube возможны перерывы до обновления.",
                "en": "Requires: internet. Access is unofficial: changes on YouTube's side may cause outages until the next update.",
                "de": "Erforderlich: Internet. Der Zugriff ist inoffiziell: Änderungen bei YouTube können bis zum nächsten Update Ausfälle verursachen."}
    ICON = "globe"
    CAPS = {"search": True, "progress": True}
    VIEW = {"ru": "Недавно открытые", "en": "Recently opened", "de": "Zuletzt geöffnet"}

    def __init__(self, conf: dict, ctx: Context | None = None):
        super().__init__(conf, ctx)
        self.lock = threading.Lock()
        self.known: dict[str, dict] = {}

    # ---------- недавние видео ----------
    @staticmethod
    def _file() -> Path:
        from slimhub import config
        return config.state_dir() / "youtube-recent.json"

    def _recent(self) -> list[dict]:
        try:
            d = json.loads(self._file().read_text(encoding="utf-8"))
            return [x for x in d if isinstance(x, dict) and ID_RE.match(str(x.get("id")))]
        except (OSError, ValueError, TypeError):
            return []

    def recent(self) -> list[dict]:
        return watch_mark(self._recent())

    def remember(self, item: dict) -> None:
        with self.lock:
            items = [item] + [x for x in self._recent() if x.get("id") != item.get("id")]
            try:
                self._file().parent.mkdir(parents=True, exist_ok=True)
                tmp = self._file().with_suffix(".tmp")
                tmp.write_text(json.dumps(items[:KEEP], ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self._file())
            except OSError:
                pass

    # ---------- интерфейс источника ----------
    def address(self) -> str:
        return "youtube.com"

    def test(self) -> dict:
        search("music", 1)
        return {"state": "online", "detail": "youtube.com"}

    def image(self, path: str, params: dict):
        return thumbnail(path.rsplit("/", 1)[-1], "hqdefault" if "maxWidth" in params else "mqdefault") if path.startswith("/vi/") else None

    def cmd_views(self, a) -> dict:
        return {"ok": True, "views": [{"id": "recent", "name": self.VIEW.get(self.ctx.lang, self.VIEW["en"]), "kind": "movies"}]}

    def cmd_items(self, a) -> dict:
        return {"ok": True, "items": self.recent()}

    def cmd_search(self, a) -> dict:
        items = watch_mark(search(a.get("query") or "", lang=self.ctx.lang))
        self.known.update({x["id"]: x for x in items})
        return {"ok": True, "items": items}

    def cmd_detail(self, a) -> dict:
        vid = a.get("id")
        item = self.known.get(vid) or next((x for x in self.recent() if x["id"] == vid), None)
        if item is None:
            raise ProviderError("not_found")
        return {"ok": True, "item": watch_mark([item])[0]}

    def play(self, player, item_id: str, from_start: bool, option: dict | None = None, stop=None) -> dict:
        r = resolve(item_id, stop=stop)
        item = r["item"]

        def report(what: str, seconds: float, paused: bool, extra: dict) -> None:
            # раз в 10 с и при остановке; у прямых эфиров длительности нет — ничего не пишем
            if what == "stopped" or (what == "progress" and extra.get("EventName") == "TimeUpdate"):
                if not item.get("live"):
                    watch_save(item_id, seconds, extra.get("duration") or r["duration"] or 0)

        res = player.play_url({"id": item_id, "name": item["name"], "meta": item.get("tagline") or "", "badge": r["badge"]},
                              r["url"], start_sec=0 if from_start else watch_start(item_id), headers=r["headers"], report=report,
                              duration=r["duration"], audio=r["audio"])
        if res.get("ok"):
            self.remember({k: v for k, v in item.items() if k != "overview"})
        return res


PROVIDER = YouTubeSource
