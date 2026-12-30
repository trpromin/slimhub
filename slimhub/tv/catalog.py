"""Списки каналов: плейлисты iptv-org по странам, база названий, категорий и логотипов, свои списки пользователя
(ссылки m3u и файлы из папки «Загрузки → tv-playlist»; каждый включается и выключается отдельно).

Всё скачанное и прочитанное — чужие данные: адреса потоков берутся только сетевые (http, https, rtmp, rtsp), чтобы из списка нельзя
было заставить плеер открыть файл на сервере; заголовки без переводов строк; взрослые каналы пропускаются.
Скачанное лежит в ~/.cache/slimhub/tv и служит, пока сеть не отвечает.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from slimhub import __version__

from . import countries, names

log = logging.getLogger(__name__)

# Готовые списки стран; второй адрес — исходники того же проекта на случай, если первый не отвечает
PLAYLISTS = ("https://iptv-org.github.io/iptv/countries/{cc}.m3u",
             "https://raw.githubusercontent.com/iptv-org/iptv/master/streams/{cc}.m3u")
DATABASE = "https://raw.githubusercontent.com/iptv-org/database/master/data/{name}.csv"
STREAM_SCHEMES = ("http", "https", "rtmp", "rtmps", "rtsp")
LIST_TTL = 24 * 3600          # список страны обновляется раз в сутки
DB_TTL = 7 * 24 * 3600        # база названий и логотипов — раз в неделю
RETRY = 600                   # сеть не ответила — следующая попытка не раньше
LIMIT = 16 * 2 ** 20          # больше такого списка не бывает

CATEGORIES = ("general", "news", "edu", "kids", "sport", "music")
CAT_MAP = {"general": "general", "entertainment": "general", "family": "general", "news": "news",
           "weather": "news", "business": "news", "legislative": "news", "education": "edu", "documentary": "edu",
           "culture": "edu", "science": "edu", "travel": "edu", "kids": "kids", "animation": "kids",
           "sports": "sport", "music": "music"}
ADULT = "xxx"

ATTR = re.compile(r'([\w-]+)="([^"]*)"')
QUALITY = re.compile(r"\s*\((\d{3,4})[pi]\)")
FLAGS = re.compile(r"\s*\[([^\]]*)\]")


def fetch(url: str, timeout: float = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Slimhub/" + __version__})
    with urllib.request.urlopen(req, timeout=timeout) as r:     # noqa: S310 — схема проверена вызывающим
        data = r.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("слишком большой файл")
    return data


def safe_url(url: str, schemes=STREAM_SCHEMES) -> str:
    url = (url or "").strip()
    if len(url) > 2000 or any(c in url for c in "\r\n\0 "):
        return ""
    try:
        p = urlsplit(url)
    except ValueError:
        return ""
    return url if p.scheme.lower() in schemes and p.netloc else ""


def header(value: str) -> str:
    return re.sub(r"[\r\n\0]", " ", value or "").strip()[:400]


def parse_m3u(text: str) -> list[dict]:
    """Записи списка: {id, name, url, q, geo, partial, logo, group, country, ref, ua}."""
    out, cur = [], None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            body = line.partition(":")[2]
            attrs = {k.lower(): v for k, v in ATTR.findall(body)}
            title = ATTR.sub("", body).partition(",")[2].strip()
            q = QUALITY.search(title)
            flags = " ".join(FLAGS.findall(title)).lower()
            title = FLAGS.sub("", QUALITY.sub("", title)).strip()
            cur = {"id": (attrs.get("tvg-id") or "").split("@")[0].strip(),
                   "name": title or attrs.get("tvg-name", ""), "q": int(q.group(1)) if q else 0,
                   "geo": "geo" in flags, "partial": "24/7" in flags, "logo": attrs.get("tvg-logo", ""),
                   "group": attrs.get("group-title", ""), "country": attrs.get("tvg-country", ""),
                   "ref": attrs.get("http-referrer", ""), "ua": attrs.get("http-user-agent", "")}
        elif line.startswith("#EXTVLCOPT:") and cur is not None:
            k, _, v = line[11:].partition("=")
            if k == "http-referrer":
                cur["ref"] = v
            elif k == "http-user-agent":
                cur["ua"] = v
        elif line and not line.startswith("#") and cur is not None:
            url = safe_url(line)
            if url and cur["name"]:
                cur.update(url=url, ref=header(cur["ref"]), ua=header(cur["ua"]), name=cur["name"][:120])
                out.append(cur)
            cur = None
    return out


def build_database(channels_csv: str, logos_csv: str) -> dict:
    """{"ch": {id: [название, страна, категории, взрослый, другие названия]}, "logo": {id: адрес}}."""
    ch, logo, weak = {}, {}, {}
    for r in csv.DictReader(io.StringIO(channels_csv)):
        cats = [c for c in (r.get("categories") or "").split(";") if c]
        ch[r["id"]] = [r.get("name") or "", (r.get("country") or "").lower(), cats,
                       r.get("is_nsfw") == "TRUE", r.get("alt_names") or ""]
    for r in csv.DictReader(io.StringIO(logos_csv)):
        cid, url = r.get("channel") or "", safe_url(r.get("url") or "", ("http", "https"))
        if not cid or not url:
            continue
        if r.get("in_use") == "TRUE" and not r.get("feed"):
            logo.setdefault(cid, url)
        else:
            weak.setdefault(cid, url)
    for cid, url in weak.items():
        logo.setdefault(cid, url)
    return {"ch": ch, "logo": logo}


def country_of(entry: dict, db: dict) -> str:
    """Страна записи своей ссылки: по базе, по tvg-country или по окончанию id («…​.ru»)."""
    info = db.get("ch", {}).get(entry["id"])
    for code in ((info[1] if info else ""), entry.get("country", "").split(";")[0].lower(),
                 entry["id"].rpartition(".")[2].lower() if "." in entry["id"] else ""):
        code = "uk" if code == "gb" else code
        if code in countries.CODES:
            return code
    return countries.OTHER


def categories(cid: str, group: str, db: dict) -> list[str]:
    info = db.get("ch", {}).get(cid)
    raw = list(info[2]) if info else []
    raw += [g.strip().lower() for g in group.split(";") if g.strip() and g.strip().lower() != "undefined"]
    got = list(dict.fromkeys(CAT_MAP[c] for c in raw if c in CAT_MAP))
    return got or ([] if raw else ["general"])


def adult(entry: dict, db: dict) -> bool:
    info = db.get("ch", {}).get(entry["id"])
    if info and (info[3] or ADULT in info[2]):
        return True
    return ADULT in entry.get("group", "").lower()


def build(entries: list[dict], db: dict, own: list[dict] | None = None) -> list[dict]:
    """Записи → каналы страны: {id, name, names, cats, logo, streams:[{url, src, q, geo, partial, ref, ua, own}]}.
    own — записи своей ссылки той же страны: их потоки стоят первыми."""
    chans: dict[str, dict] = {}
    for is_own, items in ((True, own or []), (False, entries)):
        for e in items:
            if adult(e, db):
                continue
            cid = e["id"] or "n:" + re.sub(r"\W+", "", e["name"].lower())
            info = db.get("ch", {}).get(e["id"])
            c = chans.get(cid)
            if c is None:
                base = (info[0] if info else "") or e["name"]
                alt = [a for a in (info[4].split(";") if info else []) if a]
                c = chans[cid] = {
                    "id": cid, "name": names.title(e["id"], base),
                    "names": list(dict.fromkeys([names.title(e["id"], base), base, e["name"], *alt,
                                                 *names.aliases(e["id"])])),
                    "cats": categories(e["id"], e.get("group", ""), db),
                    "logo": safe_url(e.get("logo", ""), ("http", "https")) or db.get("logo", {}).get(e["id"], ""),
                    "streams": []}
            if any(s["url"] == e["url"] for s in c["streams"]):
                continue
            host = urlsplit(e["url"]).hostname or ""
            c["streams"].append({"url": e["url"], "src": host.removeprefix("www."), "q": e["q"], "geo": e["geo"],
                                 "partial": e["partial"], "ref": e["ref"], "ua": e["ua"], "own": is_own})
    for c in chans.values():
        # свои — первыми, затем без ограничений по странам и круглосуточные, затем по качеству
        c["streams"].sort(key=lambda s: (not s["own"], s["geo"] or s["partial"], -s["q"]))
    return sorted(chans.values(), key=lambda c: (names.ORDER.get(c["id"], len(names.ORDER)), c["name"].lower()))


def _write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class Catalog:
    """Кэш списков на диске и готовые каналы в памяти. Методы с сетью вызывать не из главного потока."""

    def __init__(self, root: Path, get=fetch, own=lambda: [], builtin=lambda: (True, frozenset())):
        """own() — включённые свои списки: [{"kind": "link", "url"} | {"kind": "file", "path"}];
        builtin() — (iptv-org включён, коды выключенных стран)."""
        self.root, self.get, self.own, self.builtin = Path(root), get, own, builtin
        self.lock = threading.RLock()
        self.cache: dict[str, list[dict]] = {}
        self.failed: dict[str, float] = {}
        self.parsed: dict[tuple, list[dict]] = {}     # разобранные файлы: (путь, mtime, размер) → записи
        self._db: dict | None = None

    # ---------- файлы ----------
    def _age(self, path: Path) -> float:
        try:
            return time.time() - path.stat().st_mtime
        except OSError:
            return float("inf")

    def _download(self, path: Path, urls, check=None) -> bool:
        for url in urls:
            try:
                data = self.get(url)
                if check and not check(data):
                    raise ValueError("в ответе не то, что ожидали")
                _write(path, data)
                return True
            except (OSError, ValueError) as e:
                log.warning("Не скачалось %s: %s", urlsplit(url).netloc, e)
        return False

    def _text(self, path: Path, urls, ttl: float, force: bool, check=None) -> str:
        if force or self._age(path) > ttl:
            if force or time.monotonic() - self.failed.get(path.name, -RETRY) >= RETRY:
                if self._download(path, urls, check):
                    self.failed.pop(path.name, None)
                else:
                    self.failed[path.name] = time.monotonic()
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    # ---------- база ----------
    def database(self, force: bool = False) -> dict:
        with self.lock:
            index = self.root / "database.json"
            if self._db is None:
                try:
                    self._db = json.loads(index.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    self._db = None
            if force or self._db is None or self._age(index) > DB_TTL:
                if force or time.monotonic() - self.failed.get("database", -RETRY) >= RETRY:
                    try:
                        csvs = [self.get(DATABASE.format(name=n)).decode("utf-8", "replace") for n in ("channels", "logos")]
                        db = build_database(*csvs)
                        if not db["ch"]:
                            raise ValueError("база пуста")
                        _write(index, json.dumps(db, ensure_ascii=False).encode())
                        self._db = db
                        self.failed.pop("database", None)
                    except (OSError, ValueError, KeyError, csv.Error) as e:
                        log.warning("База каналов не скачалась: %s", e)
                        self.failed["database"] = time.monotonic()
            return self._db or {"ch": {}, "logo": {}}

    # ---------- списки ----------
    def _parse_file(self, path: Path) -> list[dict]:
        """Записи списка с диска; разбор запоминается, пока файл не изменился."""
        try:
            st = path.stat()
            if st.st_size > LIMIT:
                return []
            key = (str(path), st.st_mtime_ns, st.st_size)
            hit = self.parsed.get(key)
            if hit is None:
                hit = parse_m3u(path.read_text(encoding="utf-8-sig", errors="replace"))
                for old in [k for k in self.parsed if k[0] == key[0]]:
                    del self.parsed[old]
                self.parsed[key] = hit
            return hit
        except OSError:
            return []

    def _own_path(self, src: dict) -> Path | None:
        if src.get("kind") == "file":
            return Path(src["path"])
        url = safe_url(src.get("url", ""), ("http", "https"))
        return self.root / ("own-" + hashlib.sha1(url.encode()).hexdigest()[:16] + ".m3u") if url else None

    def source_entries(self, src: dict, force: bool = False, net: bool = True) -> list[dict]:
        """Записи одного своего списка. Ссылка скачивается (раз в сутки), файл читается с диска; net=False — только
        то, что уже лежит на диске."""
        path = self._own_path(src)
        if path is None:
            return []
        if src.get("kind") != "file" and net:
            self._text(path, [src["url"]], LIST_TTL, force, lambda d: b"#EXTINF" in d)
        return self._parse_file(path)

    def source_size(self, src: dict, refresh: bool = False) -> int:
        """Сколько записей в списке; -1 — ссылку ещё не скачали или список недоступен."""
        with self.lock:
            path = self._own_path(src)
            if path is None:
                return -1
            entries = self.source_entries(src, force=refresh, net=refresh)
            return len(entries) if path.exists() else -1

    def _own_entries(self, force: bool = False, net: bool = True) -> list[dict]:
        out = []
        for src in self.own():
            out += self.source_entries(src, force, net)
        return out

    def _builtin_for(self, cc: str) -> bool:
        on, off = self.builtin()
        return bool(on) and cc != countries.OTHER and cc not in off

    def own_countries(self) -> set[str]:
        """Страны, к которым относятся каналы включённых своих списков."""
        with self.lock:
            own = self._own_entries(False)
            if not own:
                return set()
            db = self.database()
            return {country_of(e, db) for e in own}

    def available(self) -> set[str]:
        """Страны, у которых есть что показать: встроенный список включён или есть свои каналы."""
        with self.lock:
            got = {c for c in countries.CODES if self._builtin_for(c)}
            return got | self.own_countries()

    def channels(self, cc: str, force: bool = False) -> list[dict]:
        """Каналы страны. Пустой список — ни сети, ни сохранённого списка."""
        with self.lock:
            path = self.root / f"{cc}.m3u"
            use = self._builtin_for(cc)
            stale = use and self._age(path) > LIST_TTL
            if not force and not stale and cc in self.cache:
                return self.cache[cc]
            db = self.database()
            entries = []
            if use:
                text = self._text(path, [u.format(cc=cc) for u in PLAYLISTS], LIST_TTL, force, lambda d: b"#EXTINF" in d)
                entries = parse_m3u(text)
            own = [e for e in self._own_entries(force) if country_of(e, db) == cc]
            res = build(entries, db, own)
            if res:
                self.cache[cc] = res
            else:
                self.cache.pop(cc, None)
            return res

    def cached(self, cc: str) -> list[dict]:
        """Только то, что уже на диске или в памяти, без сети (голосовые подсказки, избранное из других стран)."""
        with self.lock:
            if cc in self.cache:
                return self.cache[cc]
            entries = []
            if self._builtin_for(cc):
                try:
                    entries = parse_m3u((self.root / f"{cc}.m3u").read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    pass
            try:
                db = self._db or json.loads((self.root / "database.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                db = {"ch": {}, "logo": {}}
            own = [e for e in self._own_entries(False, net=False) if country_of(e, db) == cc]
            return build(entries, db, own)

    def has_other(self) -> bool:
        return countries.OTHER in self.own_countries()

    def forget(self):
        """Сменились свои списки или настройки встроенных: каналы в памяти собираются заново."""
        with self.lock:
            self.cache.clear()
            self.failed.clear()
