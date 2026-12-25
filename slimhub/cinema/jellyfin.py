"""Клиент Jellyfin для «Фильмотеки»: вход через Quick Connect, медиатеки, карточки, отчёты о просмотре.

Совместимость: Jellyfin 10.8 … 12.x.
  · Токен передаётся только заголовком «Authorization: MediaBrowser …». Устаревшие способы (X-Emby-Token,
    X-Emby-Authorization, ?api_key=) в Jellyfin 12 по умолчанию выключены.
  · userId — параметром запроса (10.9+). Для старых серверов при 404 повторяем по пути /Users/{id}/….
  · Quick Connect: POST /QuickConnect/Initiate (GET убран в 12.0; на 10.8 только GET — запасной вариант).
Только стандартная библиотека (urllib), без зависимостей.
"""
from __future__ import annotations

import json
import logging
import socket
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from .providers import ProviderError

log = logging.getLogger(__name__)

CLIENT = "Slimhub"
TICKS = 10_000_000          # тиков Jellyfin в секунде

# Поля для списков: People нужен для поиска по актёрам и строки «В ролях».
LIST_FIELDS = "Overview,Genres,People,Taglines,OfficialRating,CommunityRating,ProductionYear,RunTimeTicks," \
              "UserData,ChildCount,RecursiveItemCount,PremiereDate,DateCreated,MediaSourceCount,Width,Height"
DETAIL_FIELDS = LIST_FIELDS + ",MediaSources,MediaStreams,Path,Studios"


class JellyfinError(ProviderError):
    """code: network | auth (токен не принят) | forbidden (вход есть, прав не хватает) | not_found | qc_disabled | server | bad_url"""


def normalize_server(url: str) -> str:
    """«192.168.1.20:8096» → «http://192.168.1.20:8096»; без завершающего «/»."""
    url = (url or "").strip()
    if not url:
        raise JellyfinError("bad_url", "empty")
    if "://" not in url:
        url = "http://" + url
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise JellyfinError("bad_url", url)
    return url.rstrip("/")


def _quote(v: str) -> str:
    return str(v).replace("\\", "").replace('"', "'")


class Client:
    def __init__(self, server: str, device_id: str, token: str | None = None, user_id: str | None = None,
                 version: str = "0.1.0", device: str | None = None, timeout: float = 15.0):
        self.server = normalize_server(server)
        self.device_id = device_id
        self.token = token
        self.user_id = user_id
        self.version = version
        self.device = device or socket.gethostname() or "Slimhub"
        self.timeout = timeout

    # ---------- HTTP ----------
    def auth_header(self) -> str:
        parts = [f'Client="{CLIENT}"', f'Device="{_quote(self.device)}"', f'DeviceId="{_quote(self.device_id)}"',
                 f'Version="{_quote(self.version)}"']
        if self.token:
            parts.append(f'Token="{_quote(self.token)}"')
        return "MediaBrowser " + ", ".join(parts)

    def url(self, path: str, params: dict | None = None) -> str:
        q = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        return self.server + path + ("?" + urlencode(q, doseq=True) if q else "")

    def raw(self, method: str, path: str, params: dict | None = None, body=None, timeout: float | None = None):
        """Ответ (status, bytes, content_type). Ошибки сети и HTTP → JellyfinError."""
        data = None
        headers = {"Authorization": self.auth_header(), "Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = Request(self.url(path, params), data=data, method=method, headers=headers)
        try:
            with urlopen(req, timeout=timeout or self.timeout) as r:
                return r.status, r.read(), r.headers.get("Content-Type") or ""
        except HTTPError as e:
            status = e.code
            try:
                e.read()
                e.close()
            except OSError:
                pass
            if status == 401:
                raise JellyfinError("auth", f"HTTP {status}", status) from None
            if status == 403:              # не повод выходить из учётной записи: просто не администратор
                raise JellyfinError("forbidden", f"HTTP {status}", status) from None
            if status == 404 or status == 405:
                raise JellyfinError("not_found", f"HTTP {status}", status) from None
            raise JellyfinError("server", f"HTTP {status}", status) from None
        except (URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise JellyfinError("network", str(reason)) from None

    def call(self, method: str, path: str, params: dict | None = None, body=None, timeout: float | None = None):
        status, data, ctype = self.raw(method, path, params, body, timeout)
        if not data or status == 204:
            return None
        if "json" not in ctype and not data[:1] in (b"{", b"["):
            return data.decode("utf-8", "replace")
        try:
            return json.loads(data)
        except ValueError:
            raise JellyfinError("server", "bad json") from None

    def get(self, path, params=None, **kw):
        return self.call("GET", path, params, **kw)

    def post(self, path, body=None, params=None, **kw):
        return self.call("POST", path, params, body if body is not None else {}, **kw)

    def _user_get(self, new_path: str, old_path: str, params: dict | None = None):
        """GET с userId параметром (10.9+), при 404 — старый путь /Users/{id}/… (10.8)."""
        try:
            return self.get(new_path, dict(params or {}, userId=self.user_id))
        except JellyfinError as e:
            if e.code != "not_found":
                raise
            return self.get(old_path.format(uid=self.user_id), params)

    # ---------- сервер и вход ----------
    def public_info(self) -> dict:
        info = self.get("/System/Info/Public", timeout=5)
        if not isinstance(info, dict) or not info.get("Id"):
            raise JellyfinError("server", "not a Jellyfin server")
        return info

    def quick_connect_enabled(self) -> bool:
        res = self.get("/QuickConnect/Enabled")
        return res is True or str(res).strip().lower() == "true"

    def quick_connect_initiate(self) -> dict:
        try:
            res = self.post("/QuickConnect/Initiate")
        except JellyfinError as e:
            if e.code in ("auth", "forbidden"):
                raise JellyfinError("qc_disabled", "Quick Connect is disabled") from None
            if e.code != "not_found":
                raise
            res = self.get("/QuickConnect/Initiate")      # Jellyfin 10.8
        if not isinstance(res, dict) or not res.get("Secret") or not res.get("Code"):
            raise JellyfinError("server", "bad Quick Connect answer")
        return {"code": str(res["Code"]), "secret": str(res["Secret"])}

    def quick_connect_state(self, secret: str) -> bool:
        """True — пользователь подтвердил код. Устаревший секрет → JellyfinError(not_found)."""
        res = self.get("/QuickConnect/Connect", {"secret": secret})
        return bool(isinstance(res, dict) and res.get("Authenticated"))

    def quick_connect_login(self, secret: str) -> dict:
        res = self.post("/Users/AuthenticateWithQuickConnect", {"Secret": secret})
        if not isinstance(res, dict) or not res.get("AccessToken"):
            raise JellyfinError("auth", "no token")
        user = res.get("User") or {}
        self.token, self.user_id = res["AccessToken"], user.get("Id")
        return {"token": self.token, "userId": self.user_id, "userName": user.get("Name") or "",
                "serverId": res.get("ServerId") or user.get("ServerId") or ""}

    def me(self) -> dict:
        return self.get("/Users/Me")

    def logout(self) -> None:
        try:
            self.post("/Sessions/Logout", timeout=5)
        except JellyfinError:
            pass

    # ---------- медиатеки ----------
    def views(self) -> list[dict]:
        res = self._user_get("/UserViews", "/Users/{uid}/Views")
        return (res or {}).get("Items") or []

    def items(self, params: dict, page: int = 500) -> list[dict]:
        """Все элементы (постранично). params — как у GET /Items."""
        out, start = [], 0
        while True:
            q = dict(params, StartIndex=start, Limit=page)
            res = self._user_get("/Items", "/Users/{uid}/Items", q) or {}
            batch = res.get("Items") or []
            out += batch
            total = res.get("TotalRecordCount")
            start += len(batch)
            if not batch or len(batch) < page or (total is not None and start >= total):
                return out

    def item(self, item_id: str) -> dict:
        return self._user_get("/Items/" + item_id, "/Users/{uid}/Items/" + item_id, {"Fields": DETAIL_FIELDS})

    def seasons(self, series_id: str) -> list[dict]:
        res = self.get(f"/Shows/{series_id}/Seasons", {"userId": self.user_id, "Fields": "Overview,UserData,ChildCount"})
        return (res or {}).get("Items") or []

    def episodes(self, series_id: str, season_id: str | None = None) -> list[dict]:
        res = self.get(f"/Shows/{series_id}/Episodes", {"userId": self.user_id, "seasonId": season_id,
                                                       "Fields": LIST_FIELDS})
        return (res or {}).get("Items") or []

    def all_episodes(self, series_id: str) -> list[dict]:
        """Все серии сериала по порядку, без отсутствующих на диске (Jellyfin может показывать и их)."""
        res = self.get(f"/Shows/{series_id}/Episodes", {"userId": self.user_id, "isMissing": "false",
                                                       "Fields": "Overview", "EnableImageTypes": "Primary,Backdrop,Thumb",
                                                       "ImageTypeLimit": 1})
        return [e for e in (res or {}).get("Items") or [] if e.get("LocationType") != "Virtual"]

    def next_up(self, series_id: str) -> dict | None:
        res = self.get("/Shows/NextUp", {"userId": self.user_id, "seriesId": series_id, "Fields": LIST_FIELDS,
                                         "Limit": 1, "EnableResumable": "true", "DisableFirstEpisode": "false"})
        items = (res or {}).get("Items") or []
        return items[0] if items else None

    def image(self, path: str, params: dict | None = None) -> tuple[bytes, str]:
        status, data, ctype = self.raw("GET", path, params, timeout=20)
        return data, ctype or "image/jpeg"

    # ---------- воспроизведение ----------
    def playback_info(self, item_id: str, start_ticks: int = 0) -> dict:
        """Источник для прямого воспроизведения: mpv играет файл как есть, сервер не перекодирует."""
        profile = {
            "Name": "Slimhub mpv",
            "MaxStreamingBitrate": 1_000_000_000,
            "MaxStaticBitrate": 1_000_000_000,
            "DirectPlayProfiles": [{"Type": "Video"}, {"Type": "Audio"}],
            "TranscodingProfiles": [],
            "SubtitleProfiles": [{"Format": f, "Method": m} for f in
                                 ("srt", "subrip", "ass", "ssa", "vtt", "webvtt", "pgs", "pgssub", "dvdsub", "dvbsub", "sub")
                                 for m in ("Embed", "External")],
        }
        body = {"UserId": self.user_id, "StartTimeTicks": start_ticks, "EnableDirectPlay": True,
                "EnableDirectStream": True, "EnableTranscoding": False, "AllowVideoStreamCopy": True,
                "AllowAudioStreamCopy": True, "AutoOpenLiveStream": True, "DeviceProfile": profile}
        return self.post(f"/Items/{item_id}/PlaybackInfo", body, {"userId": self.user_id}) or {}

    def stream_url(self, item_id: str, source: dict, play_session: str | None) -> str:
        return self.url(f"/Videos/{item_id}/stream", {"static": "true", "mediaSourceId": source.get("Id"),
                                                      "playSessionId": play_session,
                                                      "deviceId": self.device_id, "Tag": source.get("ETag")})

    def report(self, what: str, body: dict) -> None:
        """what: start | progress | stopped."""
        path = {"start": "/Sessions/Playing", "progress": "/Sessions/Playing/Progress",
                "stopped": "/Sessions/Playing/Stopped"}[what]
        self.post(path, body, timeout=8)


# ---------- приведение ответов Jellyfin к виду для интерфейса ----------

def _ticks_min(t) -> int:
    return int(round((t or 0) / TICKS / 60))


def _img(item: dict, kind: str) -> str | None:
    tags = item.get("ImageTags") or {}
    if tags.get(kind):
        return f"/Items/{item['Id']}/Images/{kind}?tag={tags[kind]}"
    return None


def _backdrop(item: dict) -> str | None:
    if item.get("BackdropImageTags"):
        return f"/Items/{item['Id']}/Images/Backdrop/0?tag={item['BackdropImageTags'][0]}"
    if item.get("ParentBackdropItemId") and item.get("ParentBackdropImageTags"):
        return f"/Items/{item['ParentBackdropItemId']}/Images/Backdrop/0?tag={item['ParentBackdropImageTags'][0]}"
    tags = item.get("ImageTags") or {}
    if tags.get("Thumb"):
        return f"/Items/{item['Id']}/Images/Thumb?tag={tags['Thumb']}"
    return None


def _poster(item: dict) -> str | None:
    p = _img(item, "Primary")
    if p:
        return p
    if item.get("SeriesId") and item.get("SeriesPrimaryImageTag"):
        return f"/Items/{item['SeriesId']}/Images/Primary?tag={item['SeriesPrimaryImageTag']}"
    return None


def _people(item: dict, limit: int = 14) -> list[dict]:
    out = []
    for p in item.get("People") or []:
        if len(out) >= limit and p.get("Type") == "Actor":
            continue
        tag = p.get("PrimaryImageTag")
        out.append({"id": p.get("Id"), "name": p.get("Name") or "", "role": p.get("Role") or "",
                    "type": p.get("Type") or "", "img": f"/Items/{p['Id']}/Images/Primary?tag={tag}" if tag and p.get("Id") else None})
    return out


def _badge(item: dict) -> str:
    w, h = item.get("Width") or 0, item.get("Height") or 0
    if w >= 3200 or h >= 2000:
        res = "4K"
    elif w >= 1800 or h >= 1000:
        res = "HD"
    else:
        res = ""
    hdr = ""
    streams = item.get("MediaStreams") or ((item.get("MediaSources") or [{}])[0].get("MediaStreams")) or []
    for ms in streams:
        if ms.get("Type") == "Video":
            rng = (ms.get("VideoRangeType") or ms.get("VideoRange") or "").upper()
            if "DOVI" in rng:
                hdr = "Dolby Vision"
            elif "HDR" in rng or "HLG" in rng:
                hdr = "HDR"
            break
    return " ".join(x for x in (res, hdr) if x)


def item_summary(it: dict) -> dict:
    """Элемент списка: фильм, сериал, коллекция, сезон или серия."""
    ud = it.get("UserData") or {}
    kind = it.get("Type") or ""
    pct = ud.get("PlayedPercentage")
    pos = ud.get("PlaybackPositionTicks") or 0
    if pct is None and pos and it.get("RunTimeTicks"):
        pct = pos * 100 / it["RunTimeTicks"]
    return {
        "id": it.get("Id"),
        "type": kind,
        "name": it.get("Name") or "",
        "sort": it.get("SortName") or it.get("Name") or "",
        "year": it.get("ProductionYear"),
        "genres": (it.get("Genres") or [])[:3],
        "genresAll": it.get("Genres") or [],        # для фильтра: в карточке только первые три
        "minutes": _ticks_min(it.get("RunTimeTicks")),
        "age": it.get("OfficialRating") or "",
        "rating": round(it["CommunityRating"], 1) if isinstance(it.get("CommunityRating"), (int, float)) else None,
        "overview": it.get("Overview") or "",
        "tagline": (it.get("Taglines") or [""])[0],
        "people": _people(it),
        "played": bool(ud.get("Played")),
        "progress": round(pct) if pct and not ud.get("Played") and pos else 0,
        "positionTicks": pos if not ud.get("Played") else 0,
        "unplayed": ud.get("UnplayedItemCount"),
        "children": it.get("ChildCount") or it.get("RecursiveItemCount"),
        "added": it.get("DateCreated") or "",
        "poster": _poster(it),
        "backdrop": _backdrop(it),
        "badge": _badge(it),
        # серии и сезоны
        "seriesId": it.get("SeriesId"),
        "seriesName": it.get("SeriesName"),
        "seasonId": (it.get("SeasonId") or it.get("ParentId")) if kind == "Episode" else None,
        "season": it.get("ParentIndexNumber"),
        "episode": it.get("IndexNumber"),
    }


def _channels(n) -> str:
    return {1: "1.0", 2: "2.0", 6: "5.1", 7: "6.1", 8: "7.1"}.get(n or 0, f"{n} ch" if n else "")


def media_info(item: dict) -> dict | None:
    """Данные файла для «Инфо о файле»."""
    sources = item.get("MediaSources") or []
    if not sources:
        return None
    src = sources[0]
    streams = src.get("MediaStreams") or item.get("MediaStreams") or []
    video = next((s for s in streams if s.get("Type") == "Video"), None)
    audios = [s for s in streams if s.get("Type") == "Audio"]
    subs = [s for s in streams if s.get("Type") == "Subtitle"]
    vtxt = ""
    if video:
        h = video.get("Height") or 0
        w = video.get("Width") or 0
        res = "2160p" if w >= 3200 or h >= 2000 else "1080p" if w >= 1800 or h >= 1000 else "720p" if h >= 700 else (f"{h}p" if h else "")
        rng = video.get("VideoRangeType") or video.get("VideoRange") or ""
        rng = "" if rng.upper() in ("SDR", "UNKNOWN") else rng
        vtxt = " · ".join(x for x in (res, (video.get("Codec") or "").upper(), rng) if x)

    def lang(s):
        return s.get("DisplayTitle") or " ".join(x for x in (s.get("Language") or "", s.get("Codec") or "") if x)

    atxt = " · ".join(dict.fromkeys(
        " ".join(x for x in ((s.get("Language") or "").upper() or None, _channels(s.get("Channels"))) if x) or lang(s)
        for s in audios[:3]))
    stxt = ", ".join(dict.fromkeys((s.get("Language") or s.get("DisplayTitle") or "?").upper() for s in subs[:6]))
    size = src.get("Size") or 0
    return {
        "video": vtxt,
        "audio": atxt + (f" +{len(audios) - 3}" if len(audios) > 3 else ""),
        "subs": stxt + (f" +{len(subs) - 6}" if len(subs) > 6 else ""),
        "container": (src.get("Container") or "").upper(),
        "size": size,
        "channels": " · ".join(dict.fromkeys(c for c in (_channels(s.get("Channels")) for s in audios[:3]) if c)),
        "bitrate": src.get("Bitrate") or 0,
        "file": Path(src.get("Path") or item.get("Path") or "").name,
    }


def item_detail(it: dict) -> dict:
    d = item_summary(it)
    d["people"] = _people(it, limit=40)
    d["studios"] = [s.get("Name") for s in it.get("Studios") or [] if s.get("Name")][:3]
    d["media"] = media_info(it)
    return d


def view_summary(v: dict) -> dict | None:
    kind = (v.get("CollectionType") or "").lower()
    if kind not in ("movies", "tvshows", "boxsets"):
        return None
    return {"id": v.get("Id"), "name": v.get("Name") or "", "kind": kind}


def new_device_id() -> str:
    return "slimhub-" + uuid.uuid4().hex
