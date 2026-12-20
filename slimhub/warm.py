"""Прогрев без окон для «Улучшения быстродействия» (уровень «Низкое» и выше, запускает slimhub/preload.py).

    python3 -m slimhub.warm [--cinema] [--photos] [адрес …]

Почти бесплатно по памяти: короткий процесс с низким приоритетом, после работы завершается.
  адреса    — первый запрос к веб-ярлыкам: сервер приложения (контейнер Runtipi) просыпается и читает свои файлы
              с диска, имя узла попадает в кэш DNS;
  --cinema  — постеры медиатек Фильмотеки (первые на каждой полке) и заставка первого фильма — в дисковый кэш;
  --photos  — плитки «Все фото» и обложки альбомов Фотографий — в дисковый кэш.
Картинки сохраняются с теми же ключами, что просит окно приложения, поэтому при открытии они берутся с диска.
"""
from __future__ import annotations

import argparse
import ipaddress
import logging
import os
import ssl
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

log = logging.getLogger("slimhub.warm")

POSTERS = 40        # постеров на медиатеку: столько видно на первых экранах полки
PHOTOS = 60         # плиток «Все фото»
WORKERS = 3         # параллельных загрузок: сервер медиатеки не должен заметить прогрев


def is_local_host(host: str) -> bool:
    host = (host or "").strip("[]").lower()
    if host == "localhost" or host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa")):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


def warm_url(url: str, timeout: float = 8.0) -> bool:
    """Один GET стартовой страницы (до 256 КБ). Самоподписанный сертификат — только для домашней сети, как в киоске."""
    ctx = None
    if url.startswith("https://") and is_local_host(urlparse(url).hostname or ""):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={"User-Agent": "slimhub-warm"})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            r.read(256 * 1024)
        return True
    except Exception as e:  # noqa: BLE001 — недоступный сервер не ошибка прогрева
        log.debug("%s: %s", url, e)
        return False


def warm_cinema(posters: int = POSTERS) -> int:
    """Постеры медиатек Фильмотеки в кэш ~/.cache/slimhub/cinema/img. Возвращает число загруженных или найденных."""
    from slimhub import __version__, config
    from slimhub.cinema import jellyfin as jf
    from slimhub.cinema.service import BACKDROP_SIZE, POSTER_SIZE, Library, cached_image, image_path
    from slimhub.imgcache import ImageCache

    cfg = config.load_config()
    lib = Library(config.config_dir() / "cinema.json", __version__,
                  docker=(cfg.get("docker") or {}).get("socket"), runtipi=cfg.get("runtipi"))
    if lib.client is None:
        return 0      # вход ещё не выполнен
    cache = ImageCache(config.cache_dir() / "cinema" / "img")
    paths: list[str] = []
    try:
        for v in lib.cmd_views({}).get("views") or []:
            items = lib.cmd_items({"kind": v["kind"], "parent": v["id"]}).get("items") or []
            if items and items[0].get("backdrop"):
                paths.append(image_path(items[0]["backdrop"], BACKDROP_SIZE))
            paths += [image_path(it["poster"], POSTER_SIZE) for it in items[:posters] if it.get("poster")]
    except jf.JellyfinError as e:
        log.info("Фильмотека: %s", e)
        return 0

    def one(path):
        try:
            return bool(cached_image(lib.client, cache, path, load=False))
        except jf.JellyfinError:
            return False

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        return sum(ex.map(one, paths))


def warm_photos(count: int = PHOTOS) -> int:
    """Плитки «Все фото» и обложки альбомов в кэш ~/.cache/slimhub/photos/img."""
    from slimhub import config
    from slimhub.imgcache import ImageCache
    from slimhub.photos import immich as im
    from slimhub.photos.service import Library, cached_thumb

    cfg = config.load_config()
    lib = Library(config.config_dir() / "photos.json", docker=(cfg.get("docker") or {}).get("socket"),
                  runtipi=cfg.get("runtipi"))
    if lib.client is None:
        return 0
    cache = ImageCache(config.cache_dir() / "photos" / "img", limit_mb=600)
    try:
        lib_data = lib.cmd_library({})
    except im.ImmichError as e:
        log.info("Фотографии: %s", e)
        return 0
    ids = [p["id"] for p in (lib_data.get("photos") or [])[:count] if p.get("id")]
    ids += [a["cover"] for a in lib_data.get("albums") or [] if a.get("cover") and not a.get("hidden")]

    def one(asset_id):
        try:
            return bool(cached_thumb(lib.client, cache, asset_id, "thumb", load=False))
        except im.ImmichError:
            return False

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        return sum(ex.map(one, list(dict.fromkeys(ids))))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-warm", description="Прогрев Slimhub без окон (Улучшение быстродействия)")
    p.add_argument("--cinema", action="store_true", help="постеры Фильмотеки")
    p.add_argument("--photos", action="store_true", help="снимки Фотографий")
    p.add_argument("--debug", action="store_true")
    p.add_argument("urls", nargs="*")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        os.nice(10)      # фоновая работа: лаунчер и открытые приложения важнее
    except OSError:
        pass
    urls = [u for u in a.urls if u.startswith(("http://", "https://"))]
    if urls:
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            ok = sum(ex.map(warm_url, urls))
        log.info("веб-ярлыки: %d из %d отвечают", ok, len(urls))
    for flag, fn, name in ((a.cinema, warm_cinema, "Фильмотека"), (a.photos, warm_photos, "Фотографии")):
        if flag:
            try:
                log.info("%s: картинок в кэше %d", name, fn())
            except Exception:  # noqa: BLE001
                log.exception("%s: прогрев не удался", name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
