"""Фейковые plex.tv и Plex Media Server для тестов модуля plugins/cinema/plex.py (одним HTTP-сервером)."""
from __future__ import annotations

import json
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

ACCOUNT, SERVER_TOKEN, MACHINE = "acc-token", "srv-token", "machine-1"


def png() -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x20\x40\x60")) + chunk(b"IEND", b""))


def movie(key, title, year, offset=0, seen=0, **extra):
    d = {"ratingKey": key, "type": "movie", "title": title, "year": year, "duration": 6000000, "viewOffset": offset,
         "viewCount": seen, "summary": "Описание " + title, "contentRating": "de/16", "audienceRating": 7.46,
         "thumb": f"/library/metadata/{key}/thumb/170", "art": f"/library/metadata/{key}/art/170", "updatedAt": 1,
         "Genre": [{"tag": "Драма"}], "Director": [{"tag": "Режиссёр"}],
         "Role": [{"id": 5, "tag": "Анна", "role": "Вера",
                   "thumb": "https://metadata-static.plex.tv/a/people/abcdef0123456789.jpg"}],
         "Media": [{"videoResolution": "4k", "videoCodec": "hevc", "container": "mkv", "bitrate": 17000,
                    "Part": [{"key": f"/library/parts/{key}/1/file.mkv", "file": f"/media/{title}.mkv",
                              "size": 1000, "exists": True, "Stream": [
                                  {"streamType": 1, "colorTrc": "smpte2084"},
                                  {"streamType": 2, "languageCode": "rus", "channels": 6},
                                  {"streamType": 3, "languageCode": "eng", "displayTitle": "English",
                                   "key": "/library/streams/9"}]}]}]}
    d.update(extra)
    return d


def episode(key, season, index, seen=0, offset=0):
    return movie(key, f"Серия {season}x{index}", 2022, offset, seen, type="episode", grandparentRatingKey="20",
                 grandparentTitle="Гавань", parentRatingKey=str(20 + season), parentIndex=season, index=index,
                 grandparentThumb="/library/metadata/20/thumb/1")


class State:
    def __init__(self):
        self.movies = [movie("11", "Маяк", 2023, offset=1500000), movie("12", "Ёлка", 2020, seen=2)]
        self.show = {"ratingKey": "20", "type": "show", "title": "Гавань", "leafCount": 4, "viewedLeafCount": 2,
                     "childCount": 2, "updatedAt": 1, "thumb": "/library/metadata/20/thumb/1"}
        self.episodes = [episode("31", 0, 1), episode("32", 1, 1, seen=1), episode("33", 1, 2, seen=1),
                         episode("34", 2, 1), episode("35", 2, 2)]
        self.seasons = [{"ratingKey": str(20 + n), "type": "season", "title": f"Сезон {n}", "index": n,
                         "leafCount": 2, "viewedLeafCount": 2 if n == 1 else 0} for n in (0, 2, 1)]
        self.collections = [{"ratingKey": "40", "type": "collection", "title": "Север", "childCount": "2",
                             "thumb": "/library/collections/40/composite/1"}]
        self.claimed = False       # код на plex.tv/link подтверждён
        self.expired = False
        self.revoked = False       # сервер отвергает токен
        self.page = None           # сервер отдаёт меньше, чем просят
        self.log = []              # (метод, путь, параметры, заголовки)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, code=200, ctype="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def container(self, items, key="Metadata"):
        st = self.server.state
        start = int(self.headers.get("X-Plex-Container-Start") or 0)
        size = int(self.headers.get("X-Plex-Container-Size") or len(items))
        page = items[start:start + min(size, st.page or size)]
        self.send({"MediaContainer": {"size": len(page), "totalSize": len(items), key: page}})

    def handle_any(self):
        st = self.server.state
        u = urlsplit(self.path)
        p, q = u.path, {k: v[0] for k, v in parse_qs(u.query).items()}
        st.log.append((self.command, p, q, dict(self.headers)))
        tok = self.headers.get("X-Plex-Token")
        # ---- plex.tv ----
        if p == "/api/v2/ping":
            return self.send({"pong": "ok"})
        if p == "/api/v2/pins" and self.command == "POST":
            return self.send({"id": 77, "code": "K7QD", "expiresIn": 900, "authToken": None}, 201)
        if p == "/api/v2/pins/77":
            if st.expired:
                return self.send({}, 404)
            return self.send({"id": 77, "authToken": ACCOUNT if st.claimed else None})
        if p in ("/api/v2/user", "/api/v2/resources"):
            if tok != ACCOUNT:
                return self.send({}, 401)
            if p == "/api/v2/user":
                return self.send({"username": "anna", "title": "Анна"})
            port = self.server.server_address[1]
            return self.send([
                {"name": "Плеер", "provides": "player", "clientIdentifier": "x"},
                {"name": "Дом", "provides": "server", "owned": True, "presence": True, "clientIdentifier": MACHINE,
                 "accessToken": SERVER_TOKEN, "connections": [
                     {"uri": "https://127.0.0.1:1", "local": True, "address": "127.0.0.1", "port": port},
                     {"uri": "http://127.0.0.1:1", "local": False, "address": "127.0.0.1", "port": 1}]}])
        # ---- сервер ----
        if p == "/identity":
            return self.send({"MediaContainer": {"machineIdentifier": MACHINE}})
        if tok != SERVER_TOKEN or st.revoked:
            return self.send({}, 401)
        items = st.movies + st.episodes + [st.show] + st.seasons + st.collections
        if p == "/library/sections":
            return self.send({"MediaContainer": {"Directory": [
                {"key": "1", "type": "movie", "title": "Фильмы"}, {"key": "2", "type": "show", "title": "Сериалы"},
                {"key": "3", "type": "artist", "title": "Музыка"}]}})
        if p == "/library/sections/1/all":
            return self.container(st.movies)
        if p == "/library/sections/2/all":
            return self.container(st.episodes if q.get("type") == "4" else [st.show])
        if p == "/library/sections/1/collections":
            return self.container(st.collections)
        if p == "/library/sections/2/collections":
            return self.container([])
        if p == "/library/collections/40/children":
            return self.container(st.movies)
        if p == "/library/metadata/20/children":
            return self.container(st.seasons)
        if p == "/library/metadata/20/allLeaves":
            return self.container(list(reversed(st.episodes)))
        if p == "/hubs/search":
            found = [x for x in st.movies if q.get("query", "").lower() in x["title"].lower()]
            return self.send({"MediaContainer": {"Hub": [{"type": "movie", "Metadata": found},
                                                         {"type": "show", "Metadata": []}]}})
        if p.startswith("/library/metadata/") and p.count("/") == 3:
            found = [x for x in items if x["ratingKey"] == p.rsplit("/", 1)[1]]
            return self.container(found) if found else self.send({}, 404)
        if p == "/photo/:/transcode":
            return self.send(png(), ctype="image/png")
        if p in ("/:/timeline", "/:/scrobble"):
            return self.send(b"", ctype="text/plain")
        return self.send({}, 404)

    do_GET = do_POST = do_PUT = handle_any


def start(state: State | None = None) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.state = state or State()
    srv.url = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
