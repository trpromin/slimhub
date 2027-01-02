"""Яндекс Музыка через неофициальную библиотеку yandex-music (LGPL-3.0, https://github.com/MarshalX/yandex-music-api).

Библиотеку ставит install.sh в /opt/slimhub-music (pip install --target): системный Python не меняется, обновляется она
при каждом запуске install.sh. Своего клиента здесь нет намеренно: API неофициальный, и его изменения первой подхватывает
библиотека. Нет библиотеки — ProviderError(no_module), остальной Slimhub работает.

Вход — код устройства: ya.ru/device на телефоне, пароль вводится только у Яндекса. В music.json хранятся токен и uid.
Треки только проигрываются (адрес берётся перед самым воспроизведением), на диск не сохраняются.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from urllib.parse import urlsplit

from . import MusicProvider, ProviderError, Stream

log = logging.getLogger(__name__)

LIB_DIR = os.environ.get("SLIMHUB_MUSIC_LIB") or "/opt/slimhub-music"
WAVE = "user:onyourwave"      # «Моя волна»
LIST_MAX = 1000               # треков в одном списке
CHUNK = 250                   # треков в одном запросе подробностей
CARDS = 24                    # карточек в одном разделе
FROM = "slimhub"              # название клиента в отчётах о прослушивании
IMG_HOSTS = (".yandex.net", ".yandex.ru")

# На уровне DEBUG библиотека пишет в журнал ответы целиком, в том числе токен при входе, а urllib3 — адреса треков
for _name in ("yandex_music", "urllib3"):
    logging.getLogger(_name).setLevel(logging.WARNING)

L = {
    "wave": {"ru": "Моя волна", "en": "My Wave", "de": "Meine Welle"},
    "wave_sub": {"ru": "под ваш вкус", "en": "made for you", "de": "nach Ihrem Geschmack"},
    "likes": {"ru": "Мне нравится", "en": "Favourites", "de": "Favoriten"},
    "likes_sub": {"ru": "избранные треки", "en": "liked tracks", "de": "gemerkte Titel"},
    "for_you": {"ru": "Для вас", "en": "For you", "de": "Für Sie"},
    "playlists": {"ru": "Плейлисты", "en": "Playlists", "de": "Playlists"},
    "albums": {"ru": "Альбомы", "en": "Albums", "de": "Alben"},
    "artists": {"ru": "Исполнители", "en": "Artists", "de": "Künstler"},
    "subtags": {"ru": "Направления", "en": "Styles", "de": "Richtungen"},
    "tag": {"ru": "подборка", "en": "collection", "de": "Auswahl"},
    "album": {"ru": "альбом", "en": "album", "de": "Album"},
    "playlist": {"ru": "плейлист", "en": "playlist", "de": "Playlist"},
    "artist": {"ru": "исполнитель", "en": "artist", "de": "Künstler"},
    "endless": {"ru": "Слушать без остановки", "en": "Play non-stop", "de": "Endlos hören"},
    "stream": {"ru": "бесконечный поток", "en": "endless stream", "de": "endloser Stream"},
}


def library():
    """Модуль yandex_music: из системы или из LIB_DIR."""
    try:
        import yandex_music
        return yandex_music
    except ImportError:
        pass
    if LIB_DIR not in sys.path:
        sys.path.append(LIB_DIR)          # в конец: стандартная библиотека и пакеты Ubuntu важнее
    try:
        import yandex_music
        return yandex_music
    except ImportError as e:
        raise ProviderError("no_module", str(e)) from e


# ---------- постоянное соединение ----------
# Библиотека делает каждый запрос через requests.request — новое соединение: заново DNS, TCP и TLS. На сервере с
# медленным DNS это секунды на каждый запрос, а старт песни — это три запроса подряд (адрес, ссылка, поток).
# SessionRequest — тот же Request библиотеки, но через одну requests.Session: соединения с api.music.yandex.net и
# avatars.yandex.net переиспользуются, повторный запрос — десятые доли секунды.
_http = None
_http_lock = threading.Lock()


def http():
    """Общая requests.Session «Музыки» (пул соединений на несколько потоков)."""
    global _http
    with _http_lock:
        if _http is None:
            import requests
            s = requests.Session()
            adapter = requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=16)
            s.mount("https://", adapter)
            s.mount("http://", adapter)
            _http = s
        return _http


def session_request():
    """Request библиотеки yandex_music, у которого запросы идут через http(). None — у библиотеки другое устройство."""
    library()
    try:
        from yandex_music.utils import request as rq
    except ImportError:
        return None
    if not hasattr(rq.Request, "_request_wrapper") or not hasattr(rq.Request, "_prepare_kwargs"):
        return None

    class SessionRequest(rq.Request):
        def _request_wrapper(self, *args, **kwargs):
            import requests
            if hasattr(rq, "set_current_endpoint"):
                rq.set_current_endpoint(*args[:2])
            kwargs = self._prepare_kwargs(kwargs)
            try:
                resp = http().request(*args, **kwargs)
            except requests.Timeout as e:
                raise rq.TimedOutError from e
            except requests.RequestException as e:
                raise rq.NetworkError(e) from e
            if not 200 <= resp.status_code < 300:
                self._handle_error_response(resp.status_code, resp.content)
            return rq.NoContent() if resp.status_code == 204 else resp.content

    return SessionRequest()


def final_url(url: str) -> str:
    """Прямая ссылка ведёт на api.music.yandex.net, а тот перенаправляет на сервер потока (strm.yandex.net). Пройти
    перенаправление здесь — по уже открытому соединению; mpv получает конечный адрес и ищет на одно имя меньше."""
    import requests
    if (urlsplit(url).hostname or "") != "api.music.yandex.net":
        return url
    try:
        r = http().head(url, allow_redirects=False, timeout=8)
    except requests.RequestException:
        return url
    loc = r.headers.get("Location") or ""
    return loc if r.is_redirect and loc.startswith("https://") else url


def call(fn, *args, **kw):
    """Вызов библиотеки: её исключения → ProviderError."""
    exc = library().exceptions
    try:
        return fn(*args, **kw)
    except exc.UnauthorizedError as e:
        raise ProviderError("auth", str(e)) from e
    except exc.NotFoundError as e:
        raise ProviderError("not_found", str(e)) from e
    except exc.BadRequestError as e:
        raise ProviderError("server", str(e)) from e
    except (exc.TimedOutError, exc.NetworkError) as e:
        raise ProviderError("network", str(e)) from e
    except exc.YandexMusicError as e:
        raise ProviderError("server", str(e)) from e


def _titled(o) -> str:
    """Название с версией: «Песня (Live)»."""
    t = o.title or ""
    return f"{t} ({o.version})" if getattr(o, "version", None) else t


def _artists(o) -> str:
    return ", ".join(a.name for a in (o.artists or []) if a.name)


def _cover(o) -> str:
    """Шаблон адреса обложки Яндекса («avatars.yandex.net/…/%%») из трека, альбома, плейлиста или исполнителя."""
    if o is None:
        return ""
    for v in (getattr(o, "cover_uri", None), getattr(getattr(o, "cover", None), "uri", None),
              (getattr(getattr(o, "cover", None), "items_uri", None) or [None])[0], getattr(o, "og_image", None),
              getattr(o, "op_image", None)):
        if v:
            return v
    return ""


class YandexMusic(MusicProvider):
    TYPE = "yandex"
    TITLE = {"ru": "Яндекс Музыка", "en": "Yandex Music", "de": "Yandex Music"}
    ABOUT = {"ru": "Нужна подписка · неофициальный доступ", "en": "Subscription required · unofficial access",
             "de": "Abo erforderlich · inoffizieller Zugriff"}
    LOGIN = "device"
    DEFAULT_ON = True
    CAPS = {"home": True, "library": True, "search": True, "like": True, "radio": True}
    BASE_URL = None               # тесты подставляют поддельный сервер

    def __init__(self, conf, ctx=None):
        super().__init__(conf, ctx)
        self._client = None
        self._device = None       # код входа, пока его подтверждают
        self._liked: set[str] | None = None
        self._batch: dict[str, str] = {}      # станция → партия треков (нужна отчётам)
        self._lock = threading.RLock()

    def _t(self, key: str) -> str:
        return L[key].get(self.ctx.lang) or L[key]["ru"]

    # ---------- клиент и вход ----------
    def _new_client(self, token: str | None = None):
        lang = self.ctx.lang if self.ctx.lang in ("ru", "en") else "en"
        req = session_request()
        if req is None:
            return library().Client(token, base_url=self.BASE_URL, language=lang)
        return library().Client(token, base_url=self.BASE_URL, language=lang, request=req)

    @property
    def client(self):
        with self._lock:
            if self._client is None:
                if not self.conf.get("token"):
                    raise ProviderError("auth", "not logged in")
                c = self._new_client(self.conf["token"])
                c.account_uid = self.conf.get("uid")
                self._client = c
            return self._client

    def _do(self, fn, *args, **kw):
        """call() от имени пользователя. Отказ в доступе к одному треку или списку (403) — ещё не конец сеанса:
        библиотека не различает 401 и 403, поэтому сеанс проверяется отдельно."""
        try:
            return call(fn, *args, **kw)
        except ProviderError as e:
            if e.code != "auth":
                raise
            st = call(self.client.account_status)       # токен отозван — auth уйдёт отсюда
            if st is None or st.account is None or not st.account.uid:
                raise
            raise ProviderError("forbidden", str(e)) from e

    def logged_in(self) -> bool:
        return bool(self.conf.get("token"))

    def login_start(self) -> dict:
        c = self._new_client()
        code = call(c.request_device_code, device_name="Slimhub")
        self._device = (c, code)
        return {"url": code.verification_url, "code": code.user_code, "expires": code.expires_in or 300,
                "interval": max(1, code.interval or 5)}

    def login_poll(self) -> str | None:
        if self._device is None:
            raise ProviderError("bad_args", "login is not started")
        c, code = self._device
        token = call(c.poll_device_token, code.device_code)
        if token is None:
            return None
        self._device = None
        c = self._new_client(token.access_token)
        acc = call(c.account_status).account
        if acc is None or not acc.uid:
            raise ProviderError("server", "no account")
        c.account_uid = acc.uid
        self.conf.update(token=token.access_token, uid=acc.uid)
        with self._lock:
            self._client, self._liked = c, None
        return acc.first_name or acc.display_name or acc.full_name or acc.login or str(acc.uid)

    def logout(self):
        with self._lock:
            self._client = self._liked = None
        for k in ("token", "uid"):
            self.conf.pop(k, None)

    # ---------- приведение к общему виду ----------
    def _track(self, t) -> dict | None:
        if t is None or t.available is False or not t.id:
            return None
        al = t.albums[0] if t.albums else None
        return {"id": t.track_id, "title": _titled(t), "artist": _artists(t), "album": (al.title or "") if al else "",
                "albumId": str(al.id) if al and al.id else "", "dur": round((t.duration_ms or 0) / 1000),
                "cover": _cover(t) or _cover(al)}

    def _tracks(self, items) -> list[dict]:
        return [x for x in (self._track(t) for t in items or []) if x]

    def _album(self, a) -> dict:
        sub = " · ".join(x for x in (_artists(a), str(a.year or "")) if x)
        return {"kind": "album", "id": str(a.id), "title": _titled(a), "sub": sub or self._t("album"), "cover": _cover(a)}

    def _playlist(self, p) -> dict | None:
        uid = p.uid or getattr(p.owner, "uid", None)
        if not uid or p.kind is None:
            return None
        return {"kind": "playlist", "id": f"{uid}:{p.kind}", "title": p.title or "", "sub": self._t("playlist"),
                "cover": _cover(p)}

    def _artist(self, a) -> dict:
        return {"kind": "artist", "id": str(a.id), "title": a.name or "", "sub": self._t("artist"), "cover": _cover(a)}

    def _wave(self) -> dict:
        return {"kind": "radio", "id": WAVE, "title": self._t("wave"), "sub": self._t("wave_sub"), "cover": ""}

    def _likes_card(self) -> dict:
        return {"kind": "likes", "id": "likes", "title": self._t("likes"), "sub": self._t("likes_sub"), "cover": ""}

    @staticmethod
    def _section(title: str, items) -> dict:
        return {"title": title, "items": [x for x in items if x][:CARDS]}

    def _full(self, shorts) -> list:
        """Краткие записи (id без названий) → полные треки, порциями и в том же порядке."""
        shorts = list(shorts or [])[:LIST_MAX]
        ids = [s.track_id for s in shorts if s.track is None]
        got = {}
        for i in range(0, len(ids), CHUNK):
            for t in self._do(self.client.tracks, ids[i:i + CHUNK]):
                got[str(t.id)] = t
        return [s.track or got.get(str(s.id)) for s in shorts]

    # ---------- каталог ----------
    def home(self) -> list[dict]:
        """«Моя волна» и избранное есть всегда; подборки — что ответило. Не ответило ничего — ошибка."""
        out = [self._section("", [self._wave(), self._likes_card()])]
        err = None
        for part in (self._personal, self._tags):
            try:
                out += part()
            except ProviderError as e:
                if e.code == "auth":
                    raise
                log.warning("Главный экран, %s: %s", part.__name__, e)
                err = e
        if len(out) == 1 and err is not None:
            raise err
        return [s for s in out if s["items"]]

    def _personal(self) -> list[dict]:
        """«Плейлист дня», «Дежавю» и другие личные плейлисты."""
        land = self._do(self.client.landing, "personalplaylists")
        cards = []
        for b in (land.blocks if land else None) or []:
            for e in b.entities or []:
                p = getattr(e.data, "data", None)
                if p is not None and hasattr(p, "kind"):
                    cards.append(self._playlist(p))
        return [self._section(self._t("for_you"), cards)]

    def _tag_card(self, leaf) -> dict:
        return {"kind": "tag", "id": leaf.tag, "title": leaf.title or leaf.tag, "sub": self._t("tag"), "cover": ""}

    def _tags(self) -> list[dict]:
        """Жанры, настроения, занятия, эпохи — дерево подборок Яндекса. Вложенные («Русский рок» внутри «Рока») идут
        сразу за своим разделом, а русские направления — первыми: на русском интерфейсе их ищут чаще всего."""
        tree = self._do(self.client.metatags)
        out = []
        for t in (tree.trees if tree else None) or []:
            leaves = []
            for leaf in t.leaves or []:
                leaves += [leaf, *(leaf.leaves or [])]
            cards = [self._tag_card(x) for x in leaves if x.tag]
            if self.ctx.lang == "ru":
                cards.sort(key=lambda c: not c["title"].lower().startswith(("русск", "отечеств")))
            out.append(self._section(t.title or "", cards))
        return out

    def library(self) -> list[dict]:
        c = self.client
        own = [self._playlist(p) for p in self._do(c.users_playlists_list) or []]
        liked = [self._playlist(x.playlist) for x in self._do(c.users_likes_playlists) or [] if x.playlist]
        albums = [self._album(x.album) for x in self._do(c.users_likes_albums) or [] if x.album]
        artists = [self._artist(x.artist) for x in self._do(c.users_likes_artists) or [] if x.artist]
        seen, playlists = set(), [self._likes_card()]
        for p in own + liked:
            if p and p["id"] not in seen:
                seen.add(p["id"])
                playlists.append(p)
        # избранное человек собирал сам — показываем целиком, без ограничения CARDS
        secs = [{"title": self._t("playlists"), "items": playlists}, {"title": self._t("albums"), "items": albums},
                {"title": self._t("artists"), "items": artists}]
        return [s for s in secs if s["items"]]

    def search(self, query: str) -> dict:
        r = self._do(self.client.search, query)
        res = lambda x: (x.results if x else None) or []  # noqa: E731
        secs = [self._section(self._t("artists"), [self._artist(a) for a in res(r.artists)[:6]]),
                self._section(self._t("albums"), [self._album(a) for a in res(r.albums)[:12]]),
                self._section(self._t("playlists"), [self._playlist(p) for p in res(r.playlists)[:12]])] if r else []
        return {"sections": [s for s in secs if s["items"]], "tracks": self._tracks(res(r.tracks)) if r else []}

    def open(self, kind: str, item_id: str) -> dict:
        c = self.client
        if kind == "likes":
            lst = self._do(c.users_likes_tracks)
            return {"title": self._t("likes"), "sub": "", "cover": "",
                    "tracks": self._tracks(self._full(lst.tracks if lst else []))}
        if kind == "album":
            a = self._do(c.albums_with_tracks, item_id)
            if a is None:
                raise ProviderError("not_found")
            tracks = self._tracks(t for v in a.volumes or [] for t in v)
            return {"title": _titled(a), "sub": self._album(a)["sub"], "cover": _cover(a), "tracks": tracks[:LIST_MAX]}
        if kind == "playlist":
            uid, _, num = item_id.partition(":")
            if not num:
                raise ProviderError("bad_args")
            p = self._do(c.users_playlists, num, uid)
            if p is None:
                raise ProviderError("not_found")
            return {"title": p.title or "", "sub": getattr(p.owner, "name", None) or "", "cover": _cover(p),
                    "tracks": self._tracks(self._full(p.tracks))}
        if kind == "artist":
            info = self._do(c.artists_brief_info, item_id)
            page = self._do(c.artists_tracks, item_id, page_size=100)
            a = info.artist if info else None
            if a is None:
                raise ProviderError("not_found")
            return {"title": a.name or "", "sub": self._t("artist"), "cover": _cover(a),
                    "tracks": self._tracks(page.tracks if page else [])}
        if kind == "tag":
            return self._open_tag(item_id)
        raise ProviderError("not_supported", kind)

    def _open_tag(self, tag: str) -> dict:
        c = self.client
        m = self._do(c.metatag, tag)
        if m is None:
            raise ProviderError("not_found")
        title = (m.title.full_title or m.title.title) if m.title else tag
        pl = self._do(c.metatag_playlists, tag, limit=CARDS)
        first = []
        if m.station_id:
            first.append({"kind": "radio", "id": m.station_id, "title": self._t("endless"), "sub": self._t("stream"),
                          "cover": m.cover_uri or ""})
        first += [self._playlist(p) for p in ((pl.playlists if pl else None) or m.playlists or [])]
        secs = [self._section(self._t("playlists"), first),
                self._section(self._t("albums"), [self._album(a) for a in m.albums or []]),
                self._section(self._t("artists"), [self._artist(a) for a in m.artists or []])]
        return {"title": title or tag, "sub": self._t("tag"), "cover": m.cover_uri or "",
                "sections": [s for s in secs if s["items"]]}

    def image(self, cover: str, size: int):
        url = "https://" + cover.split("://", 1)[-1].lstrip("/")
        host = urlsplit(url).hostname or ""
        if not host.endswith(IMG_HOSTS):
            raise ProviderError("bad_url", host)
        px = 400 if size > 200 else 200
        import requests
        try:      # через общую сессию: обложки идут десятками, соединение с avatars.yandex.net переиспользуется
            r = http().get(url.replace("%%", f"{px}x{px}"), headers={"User-Agent": "Slimhub"}, timeout=15)
            data, ctype = r.content[:8 * 2 ** 20], (r.headers.get("Content-Type") or "").split(";")[0]
        except requests.RequestException as e:
            raise ProviderError("network", str(e)) from e
        return (data, ctype) if r.ok and ctype.startswith("image/") else None

    # ---------- избранное ----------
    def like_key(self, track_id: str) -> str:
        return track_id.partition(":")[0]

    def liked(self) -> set[str]:
        with self._lock:
            if self._liked is None:
                lst = self._do(self.client.users_likes_tracks)
                self._liked = {str(s.id) for s in (lst.tracks if lst else [])}
            return self._liked

    def like(self, track_id: str, on: bool):
        c = self.client
        self._do(c.users_likes_tracks_add if on else c.users_likes_tracks_remove, track_id)
        with self._lock:
            if self._liked is not None:
                (self._liked.add if on else self._liked.discard)(self.like_key(track_id))

    # ---------- воспроизведение ----------
    def stream(self, track_id: str) -> Stream:
        infos = [i for i in self._do(self.client.tracks_download_info, track_id) or [] if i.download_info_url]
        if not infos:
            raise ProviderError("forbidden", "no download info")
        best = max(infos, key=lambda i: (not i.preview, i.bitrate_in_kbps or 0))
        return Stream(final_url(self._do(best.get_direct_link)), preview=bool(best.preview))

    def radio(self, station: str, after: str | None = None) -> list[dict]:
        r = self._do(self.client.rotor_station_tracks, station, queue=after)
        if r is None:
            return []
        self._batch[station] = r.batch_id
        if after is None:
            self._quiet(self.client.rotor_station_feedback_radio_started, station, FROM, r.batch_id)
        return self._tracks(s.track for s in r.sequence or [])

    def _quiet(self, fn, *args, **kw):
        try:
            self._do(fn, *args, **kw)
        except ProviderError as e:
            log.debug("отчёт не ушёл: %s", e)

    def report(self, what: str, track: dict, seconds: float, station: str | None):
        c, tid, sec = self.client, track["id"], round(seconds, 1)
        if station:
            batch = self._batch.get(station)
            if what == "start":
                self._quiet(c.rotor_station_feedback_track_started, station, tid, batch)
            else:
                fn = c.rotor_station_feedback_track_finished if what == "finish" else c.rotor_station_feedback_skip
                self._quiet(fn, station, tid, sec, batch)
        if what != "start" and seconds >= 1:
            self._quiet(c.play_audio, tid.partition(":")[0], FROM, track.get("albumId") or "",
                        play_id=f"slimhub-{int(time.time())}", track_length_seconds=int(track.get("dur") or 0),
                        total_played_seconds=sec, end_position_seconds=sec)
