"""Поиск по распознанной фразе — отдельным процессом: модули источников не грузятся в лаунчер, зависший источник
не мешает остальным, а «Назад» просто завершает процесс.

    python -m slimhub.voice.search cinema|youtube --lang ru -- <запрос>

Ответ — строки JSON по мере готовности:
  {"source", "name", "items": […]}   найдено в источнике (элементы: id, type, name, year, minutes, sub, img)
  {"source", "name", "error": код}   источник не ответил
  {"img": {"<источник>|<id>": "<ключ кэша>"}}   картинка скачана (кэш Фильмотеки, схема slimhub://voice/<ключ>)
  {"done": true, "sources": n}

Источник с возможностью search ищет сам; у остальных (Jellyfin) загружается список и сравнивается нечётко, поэтому
ошибки распознавания в отдельных буквах не мешают. Список хранится CACHE_S, названия из него — подсказки модели.
Кроме названия ищутся актёры («фильмы с Томом Хэнксом») и слова описания («фильм про акулу»); у таких находок поле
why: {"actor": имя} или {"plot": true} — карточка показывает, почему фильм найден. Сначала совпадения по названию.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from slimhub import config, i18n
from slimhub.cinema.providers import ProviderError
from slimhub.cinema.sources import Sources

from . import intent

log = logging.getLogger(__name__)

CACHE_S = 600
IMAGES = 27
IMG_PARAMS = "maxWidth=480&quality=85"
KEEP = ("id", "type", "name", "originalName", "year", "minutes", "seconds", "tagline", "live", "poster", "backdrop")
LIB_VERSION = 2          # формат кэша: 2 — с описанием и актёрами (старый перечитывается)
OVERVIEW_MAX = 700      # описание в кэше списка: для поиска по словам хватает начала
CAST_MAX = 12


class ReadOnlySources(Sources):
    """Источники из cinema.json без записи: файл принадлежит Фильмотеке, в нём её токены."""

    def save(self):
        pass


def cache_path() -> Path:
    return config.cache_dir() / "voice-library.json"


def load_cache() -> dict:
    try:
        d = json.loads(cache_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def titles() -> list[str]:
    """Названия и актёры из последней загруженной медиатеки: подсказки модели распознавания. Сначала названия."""
    items = [x for s in load_cache().values() if isinstance(s, dict) for x in s.get("items") or [] if isinstance(x, dict)]
    out = [x.get("name") for x in items] + [n for x in items for n in x.get("cast") or []]
    return list(dict.fromkeys(t for t in out if isinstance(t, str) and t))


def slim(it: dict) -> dict:
    return {k: it[k] for k in KEEP if it.get(k) not in (None, "")}


def slim_lib(it: dict) -> dict:
    """Элемент списка для кэша: как slim, плюс начало описания и актёры (для поиска, наружу не отдаются)."""
    d = slim(it)
    if it.get("overview"):
        d["overview"] = str(it["overview"])[:OVERVIEW_MAX]
    cast = [p.get("name") for p in it.get("people") or [] if isinstance(p, dict) and p.get("name")
            and p.get("type") in ("Actor", "GuestStar", "")]
    if cast:
        d["cast"] = cast[:CAST_MAX]
    return d


class Search:
    def __init__(self, sources: Sources, out=None, lang: str = "ru"):
        self.sources, self.lang = sources, lang
        self.lock = threading.Lock()
        self.out = out or (lambda d: print(json.dumps(d, ensure_ascii=False), flush=True))
        self.cache = load_cache()

    def emit(self, d: dict):
        with self.lock:
            self.out(d)

    # ---------- один источник ----------
    def library(self, conf: dict, prov) -> list[dict]:
        """Все фильмы, сериалы и коллекции источника; свежий список — из кэша, при сбое — прежний."""
        old = self.cache.get(conf["id"]) or {}
        fresh = old.get("key") == prov.image_key() and time.time() - old.get("ts", 0) < CACHE_S
        if fresh and old.get("v") == LIB_VERSION:
            return old["items"]
        items, seen = [], set()
        try:
            for v in prov.cmd_views({}).get("views") or []:
                for it in prov.cmd_items({"kind": v["kind"], "parent": v["id"]}).get("items") or []:
                    if isinstance(it, dict) and it.get("id") and it["id"] not in seen:
                        seen.add(it["id"])
                        items.append(slim_lib(it))
        except ProviderError:
            if old.get("key") == prov.image_key() and old.get("items"):
                return old["items"]
            raise
        with self.lock:
            self.cache[conf["id"]] = {"ts": time.time(), "key": prov.image_key(), "items": items, "v": LIB_VERSION}
        return items

    def one(self, conf: dict, prov, query: str) -> list[dict]:
        if prov.caps().get("search"):
            res = self.sources.cmd_search({"source": conf["id"], "query": query, "kind": "movies"})
            return [slim(x) for x in res["items"]]
        lib = self.library(conf, prov)
        out = [slim(x) for x in intent.rank(query, lib)]
        seen = {x["id"] for x in out}
        actor, with_actor = intent.rank_actor(query, lib)
        for x in with_actor:
            if x["id"] not in seen:
                seen.add(x["id"])
                out.append(dict(slim(x), why={"actor": actor}))
        for x in intent.rank_plot(query, lib):
            if x["id"] not in seen:
                seen.add(x["id"])
                out.append(dict(slim(x), why={"plot": True}))
        return out[:60]

    # ---------- всё вместе ----------
    def usable(self) -> list[tuple[dict, object]]:
        out = []
        for conf in self.sources.data["sources"]:
            p = self.sources.instances.get(conf["id"])
            if p is not None and conf.get("type") != "youtube" and not p.needs_login():
                out.append((conf, p))
        return out

    def cinema(self, query: str):
        todo = self.usable()
        found = []

        def work(conf, prov):
            head = {"source": conf["id"], "name": conf.get("name") or ""}
            try:
                return dict(head, items=self.one(conf, prov, query))
            except ProviderError as e:
                return dict(head, error=e.code)
            except Exception as e:  # noqa: BLE001 — ошибка модуля источника
                log.exception("поиск в %s", conf.get("name"))
                return dict(head, error="internal", detail=str(e)[:200])

        with ThreadPoolExecutor(max_workers=6) as ex:
            for f in as_completed([ex.submit(work, c, p) for c, p in todo]):
                r = f.result()
                self.emit(r)
                found += [(r["source"], x) for x in r.get("items") or []]
        self.emit({"done": True, "sources": len(todo)})
        self.store()
        self.images(found[:IMAGES])

    def youtube(self, query: str):
        from slimhub.cinema.providers import youtube
        head = {"source": "youtube", "name": "YouTube"}
        try:
            self.emit(dict(head, items=[slim(x) for x in youtube.search(query, lang=self.lang)]))
        except ProviderError as e:
            self.emit(dict(head, error=e.code, detail=str(e)[:200]))
        self.emit({"done": True, "sources": 1})

    def store(self):
        """Кэш списков: содержит только названия и адреса картинок, без токенов."""
        ids = {c["id"] for c in self.sources.data["sources"]}
        data = {k: v for k, v in self.cache.items() if k in ids}
        p = cache_path()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f"{p.name}.{os.getpid()}")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
        except OSError as e:
            log.info("кэш списка не записан: %s", e)

    def images(self, found: list[tuple[str, dict]]):
        from slimhub.imgcache import ImageCache
        cache = ImageCache(config.cache_dir() / "cinema" / "img")

        def load(sid, it):
            prov = self.sources.instances.get(sid)
            path = it.get("backdrop") or it.get("poster")
            if prov is None or not path:
                return None
            full = path + ("&" if "?" in path else "?") + IMG_PARAMS
            k = cache.key(prov.image_key(), full)
            if not cache.has(k):
                p, _, q = full.partition("?")
                got = prov.image(p, dict(x.split("=", 1) for x in q.split("&") if "=" in x))
                if not got or not got[0] or not str(got[1]).startswith("image/"):
                    return None
                cache.put(k, *got)
            return {f"{sid}|{it['id']}": k}

        with ThreadPoolExecutor(max_workers=6) as ex:
            for f in as_completed([ex.submit(load, s, x) for s, x in found]):
                try:
                    r = f.result()
                except Exception as e:  # noqa: BLE001 — без картинки остаётся название
                    log.debug("картинка: %s", e)
                    continue
                if r:
                    self.emit({"img": r})


def make_sources(lang: str) -> Sources:
    cfg = config.load_config()
    return ReadOnlySources(config.config_dir() / "cinema.json", lang=lang, docker=(cfg.get("docker") or {}).get("socket"),
                           runtipi=cfg.get("runtipi"))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub.voice.search")
    p.add_argument("where", choices=["cinema", "youtube"])
    p.add_argument("--lang", default="ru")
    p.add_argument("query")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    # Модуль источника может печатать в stdout: ответы идут по своему дескриптору
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    def send(d):
        out.write(json.dumps(d, ensure_ascii=False) + "\n")
        out.flush()

    i18n.set_language(a.lang)
    s = Search(make_sources(a.lang) if a.where == "cinema" else None, send, a.lang)
    getattr(s, a.where)(a.query)
    out.flush()
    os._exit(0)     # потоки модулей источников не задерживают выход


if __name__ == "__main__":
    sys.exit(main())
