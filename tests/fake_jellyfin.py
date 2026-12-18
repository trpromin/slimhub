"""Поддельный сервер Jellyfin для тестов «Фильмотеки» и для разработки интерфейса без настоящего сервера.

    python3 tests/fake_jellyfin.py [порт] [видеофайл]   # http://localhost:8099, код Quick Connect подтверждается сам через 5 с

Ведёт себя как Jellyfin 12: токен принимается только в заголовке Authorization (X-Emby-Token и ?api_key= отвергаются),
GET /QuickConnect/Initiate убран (405), пути /Users/{id}/… не поддерживаются. С legacy=True — как 10.8:
/UserViews и /Items?userId нет (404), есть /Users/{id}/Views и /Users/{id}/Items, Quick Connect только GET.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

TOKEN = "tok-123"
USER = "u1"
T = 10_000_000


def movie(i, name, year, genres, minutes, overview, people, pos=0, played=False):
    return {"Id": f"m{i}", "Name": name, "SortName": name, "Type": "Movie", "ProductionYear": year, "Genres": genres,
            "RunTimeTicks": minutes * 60 * T, "OfficialRating": "16+", "CommunityRating": 7.6, "Overview": overview,
            "People": [{"Id": f"p{i}{k}", "Name": n, "Role": r, "Type": "Actor"} for k, (n, r) in enumerate(people)],
            "ImageTags": {"Primary": "t1"}, "BackdropImageTags": ["b1"], "Width": 3840, "Height": 2160,
            "UserData": {"PlaybackPositionTicks": pos, "Played": played,
                         "PlayedPercentage": (pos * 100 / (minutes * 60 * T)) if pos else None}}


MOVIES = [
    movie(1, "Маяк", 2023, ["Драма", "Триллер"], 114, "Молодая инженер Вера приезжает на северный остров.",
          [("Анна Левкова", "Вера"), ("Пётр Гордин", "Аркадий")], pos=48 * 60 * T),
    movie(2, "Орбита", 2025, ["Фантастика"], 138, "За сутки до смены экипаж станции теряет связь с Землёй.",
          [("Ксения Март", "Командир Лис")]),
    movie(3, "Северный ветер", 2024, ["Драма"], 101, "Два брата возвращаются в родную деревню.",
          [("Олег Ташин", "Иван")], played=True),
]
SERIES = [{"Id": "s1", "Name": "Тихая гавань", "SortName": "Тихая гавань", "Type": "Series", "ProductionYear": 2022,
           "Genres": ["Детектив"], "Overview": "Маленький порт и большие тайны.", "People": [],
           "ImageTags": {"Primary": "t"}, "UserData": {"UnplayedItemCount": 3, "Played": False}, "ChildCount": 2}]
SEASONS = [{"Id": f"se{n}", "Name": f"Сезон {n}", "Type": "Season", "IndexNumber": n, "SeriesId": "s1",
            "SeriesName": "Тихая гавань", "UserData": {}} for n in (1, 2)]
EPISODES = [{"Id": f"e{s}{e}", "Name": f"Серия {e}", "Type": "Episode", "IndexNumber": e, "ParentIndexNumber": s,
             "SeasonId": f"se{s}", "SeriesId": "s1", "SeriesName": "Тихая гавань", "RunTimeTicks": 45 * 60 * T,
             "Overview": f"Эпизод {e} сезона {s}.", "UserData": {"Played": s == 1 and e == 1}, "ImageTags": {"Primary": "t"}}
            for s in (1, 2) for e in (1, 2, 3)]
BOXSETS = [{"Id": "c1", "Name": "Северная трилогия", "SortName": "Северная трилогия", "Type": "BoxSet",
            "ChildCount": 2, "UserData": {}, "ImageTags": {"Primary": "t"}}]
VIEWS = [{"Id": "v-movies", "Name": "Фильмы", "CollectionType": "movies"},
         {"Id": "v-tv", "Name": "Сериалы", "CollectionType": "tvshows"},
         {"Id": "v-box", "Name": "Коллекции", "CollectionType": "boxsets"},
         {"Id": "v-music", "Name": "Музыка", "CollectionType": "music"}]


class State:
    def __init__(self, video: str | None = None, legacy: bool = False, qc_enabled: bool = True, auto_approve: float = 0):
        self.video, self.legacy, self.qc_enabled, self.auto_approve = video, legacy, qc_enabled, auto_approve
        self.approved = False
        self.initiated_at = None
        self.reports: list[tuple[str, dict]] = []
        self.stream_auth: list[str] = []
        self.requests: list[str] = []
        self.lock = threading.Lock()

    def approve(self):
        self.approved = True


def png(w, h, rgb):
    """Однотонная картинка PNG (для проверки загрузки картинок через окно Фильмотеки)."""
    import struct
    import zlib
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def all_items():
    return MOVIES + SERIES + SEASONS + EPISODES + BOXSETS


def detail(item):
    d = dict(item)
    if item["Type"] in ("Movie", "Episode"):
        d["MediaSources"] = [{"Id": "ms-" + item["Id"], "Container": "mkv", "Size": 14_300_000_000, "Path": "/media/" + item["Name"] + ".mkv",
                              "Protocol": "File", "RunTimeTicks": item.get("RunTimeTicks"), "ETag": "e1",
                              "DefaultAudioStreamIndex": 1, "DefaultSubtitleStreamIndex": -1,
                              "MediaStreams": [
                                  {"Type": "Video", "Index": 0, "Codec": "hevc", "Width": 3840, "Height": 2160, "VideoRangeType": "HDR10"},
                                  {"Type": "Audio", "Index": 1, "Codec": "ac3", "Language": "rus", "Channels": 6},
                                  {"Type": "Audio", "Index": 2, "Codec": "dts", "Language": "eng", "Channels": 6},
                                  {"Type": "Subtitle", "Index": 3, "Codec": "subrip", "Language": "rus"},
                                  {"Type": "Subtitle", "Index": 4, "Codec": "subrip", "Language": "eng", "IsExternal": True,
                                   "DeliveryUrl": f"/Videos/{item['Id']}/ms-{item['Id']}/Subtitles/4/0/Stream.srt"}]}]
    return d


def make_handler(st: State):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def authed(self) -> bool:
            auth = self.headers.get("Authorization") or ""
            return f'Token="{TOKEN}"' in auth

        def send_json(self, data, status=200):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def send_status(self, status):
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def body(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            try:
                return json.loads(raw) if raw else {}
            except ValueError:
                return {}

        def do_HEAD(self):
            self.do_GET(head=True)

        def do_GET(self, head=False):
            u = urlparse(self.path)
            q = {k.lower(): v[0] for k, v in parse_qs(u.query).items()}
            p = u.path
            st.requests.append("GET " + self.path)
            if "api_key" in q:          # Jellyfin 12: устаревший способ передать токен
                return self.send_status(401)
            if p == "/System/Info/Public":
                return self.send_json({"Id": "srv1", "ServerName": "Домашний", "Version": "12.0.0"})
            if p == "/QuickConnect/Enabled":
                return self.send_json(st.qc_enabled)
            if p == "/QuickConnect/Initiate":
                if not st.legacy:
                    return self.send_status(405)
                st.initiated_at = time.monotonic()
                return self.send_json({"Code": "123456", "Secret": "sec1"})
            if p == "/QuickConnect/Connect":
                if q.get("secret") != "sec1":
                    return self.send_status(404)
                if st.auto_approve and st.initiated_at and time.monotonic() - st.initiated_at > st.auto_approve:
                    st.approved = True
                return self.send_json({"Authenticated": st.approved, "Code": "123456"})
            if p.startswith("/Items/") and "/Images/" in p:
                if not self.authed():
                    return self.send_status(401)
                h = sum(map(ord, p.split("/")[2])) * 47 % 255
                data = png(8, 12, (h, 90, 255 - h)) if "Backdrop" not in p else png(16, 9, (40, h // 3, 90))
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            if p.startswith("/Videos/") and p.endswith("/stream"):
                st.stream_auth.append(self.headers.get("Authorization") or "")
                if not self.authed() or not st.video:
                    return self.send_status(401)
                return self.send_file(st.video, head)
            if "/Subtitles/" in p:
                if not self.authed():
                    return self.send_status(401)
                data = b"1\n00:00:00,000 --> 00:00:05,000\nEnglish\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            if not self.authed():
                return self.send_status(401)
            if p == "/Users/Me":
                return self.send_json({"Id": USER, "Name": "Тимур", "Configuration": {"AudioLanguagePreference": "rus"}})
            m = re.fullmatch(r"/Users/([^/]+)/(Views|Items)(?:/([^/]+))?", p)
            if m:
                if not st.legacy:
                    return self.send_status(404)
                return self.items_or_views(m.group(2), m.group(3), q)
            if p == "/UserViews" or p == "/Items" or (p.startswith("/Items/") and p.count("/") == 2):
                if st.legacy:
                    return self.send_status(404)
                if p == "/UserViews":
                    return self.items_or_views("Views", None, q)
                return self.items_or_views("Items", p.split("/")[2] if p.count("/") == 2 else None, q)
            m = re.fullmatch(r"/Shows/([^/]+)/(Seasons|Episodes)", p)
            if m:
                if m.group(2) == "Seasons":
                    return self.send_json({"Items": SEASONS, "TotalRecordCount": len(SEASONS)})
                eps = [e for e in EPISODES if not q.get("seasonid") or e["SeasonId"] == q["seasonid"]]
                return self.send_json({"Items": eps, "TotalRecordCount": len(eps)})
            if p == "/Shows/NextUp":
                return self.send_json({"Items": [EPISODES[1]], "TotalRecordCount": 1})
            return self.send_status(404)

        def items_or_views(self, what, item_id, q):
            if what == "Views":
                return self.send_json({"Items": VIEWS, "TotalRecordCount": len(VIEWS)})
            if item_id:
                it = next((x for x in all_items() if x["Id"] == item_id), None)
                return self.send_json(detail(it)) if it else self.send_status(404)
            parent, types = q.get("parentid"), (q.get("includeitemtypes") or "")
            if parent == "c1":
                items = MOVIES[:2]
            elif "Movie" in types:
                items = MOVIES
            elif "Series" in types:
                items = SERIES
            elif "BoxSet" in types:
                items = BOXSETS
            else:
                items = []
            start, limit = int(q.get("startindex") or 0), int(q.get("limit") or 1000)
            return self.send_json({"Items": items[start:start + limit], "TotalRecordCount": len(items)})

        def send_file(self, path, head):
            import os
            size = os.path.getsize(path)
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            if rng and rng.startswith("bytes="):
                a, _, b = rng[6:].partition("-")
                start = int(a or 0)
                end = int(b) if b else size - 1
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", "video/x-matroska")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            if head:
                return
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                try:
                    while left > 0:
                        chunk = f.read(min(65536, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def do_POST(self):
            u = urlparse(self.path)
            p = u.path
            body = self.body()
            st.requests.append("POST " + self.path)
            if p == "/QuickConnect/Initiate":
                if st.legacy:
                    return self.send_status(405)
                if not st.qc_enabled:
                    return self.send_status(401)
                st.initiated_at = time.monotonic()
                return self.send_json({"Code": "123456", "Secret": "sec1"})
            if p == "/Users/AuthenticateWithQuickConnect":
                if body.get("Secret") != "sec1" or not st.approved:
                    return self.send_status(401)
                return self.send_json({"AccessToken": TOKEN, "ServerId": "srv1", "User": {"Id": USER, "Name": "Тимур"}})
            if not self.authed():
                return self.send_status(401)
            if p == "/Sessions/Logout":
                return self.send_status(204)
            m = re.fullmatch(r"/Items/([^/]+)/PlaybackInfo", p)
            if m:
                it = next((x for x in all_items() if x["Id"] == m.group(1)), None)
                if not it:
                    return self.send_status(404)
                return self.send_json({"MediaSources": detail(it)["MediaSources"], "PlaySessionId": "ps1"})
            if p.startswith("/Sessions/Playing"):
                kind = {"/Sessions/Playing": "start", "/Sessions/Playing/Progress": "progress",
                        "/Sessions/Playing/Stopped": "stopped"}.get(p)
                with st.lock:
                    st.reports.append((kind, body))
                return self.send_status(204)
            return self.send_status(404)

    return H


def serve(state: State, port: int = 0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
    video = sys.argv[2] if len(sys.argv) > 2 else None     # любой видеофайл: его отдаёт /Videos/{id}/stream
    srv, url = serve(State(video=video, auto_approve=5), port)
    print("Поддельный Jellyfin:", url, "— код Quick Connect подтверждается сам через 5 с. Ctrl+C — выход.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
