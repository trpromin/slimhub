"""Проверка музыкального сервиса в терминале: slimhub-music --check [--type yandex].

Проходит весь путь без окна и без звука: библиотека, вход, подборки, избранное, поиск, адрес трека, ответ сервера по нему.
Работает с профилем «Музыки», если вход уже выполнен; иначе показывает код и входит на время проверки, ничего не сохраняя.
Токены и адреса треков не печатаются.
"""
from __future__ import annotations

import json
import time
from urllib.request import Request, urlopen

from slimhub import __version__, config, i18n

from .providers import Context, ProviderError, Registry


def _login(p) -> None:
    info = p.login_start()
    print(f"   Откройте {info['url']} и введите код: {info['code']}", flush=True)
    end = time.monotonic() + info["expires"]
    while time.monotonic() < end:
        time.sleep(info["interval"])
        name = p.login_poll()
        if name:
            print(f"   Вход выполнен: {name}")
            return
    raise ProviderError("expired", "код не подтверждён")


def _profile(ptype: str) -> dict:
    try:
        data = json.loads((config.config_dir() / "music.json").read_text())
        ps = [p for p in data["profiles"] if p.get("type") == ptype]
        return next((p for p in ps if p["id"] == data.get("active")), ps[0] if ps else {})
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def run(ptype: str, registry: Registry | None = None) -> int:
    failed: list[str] = []
    found: dict = {}

    def step(title: str, fn):
        try:
            print(f"OK {title}: {fn()}", flush=True)
        except ProviderError as e:
            print(f"!! {title}: {e.code} {e}", flush=True)
            failed.append(title)
        except Exception as e:  # noqa: BLE001 — проверка идёт дальше
            print(f"!! {title}: {type(e).__name__}: {e}", flush=True)
            failed.append(title)

    reg = registry or Registry()
    cls = reg.get(ptype)
    if cls is None:
        print(f"!! сервис {ptype} не найден; есть: {', '.join(reg.types)}; не загрузились: {reg.errors}")
        return 1
    p = cls(dict(_profile(ptype), id="check"), Context(version=__version__, lang=i18n.get_language()))
    if not p.logged_in():
        try:
            _login(p)
        except ProviderError as e:
            print(f"!! Вход: {e.code} {e}")
            return 1

    def sections(secs):
        return "; ".join(f"{s['title'] or 'верхний ряд'} ({len(s['items'])})" for s in secs)

    def home():
        secs = p.home()
        cards = [x for s in secs for x in s["items"]]
        found["tag"] = next((x for x in cards if x["kind"] == "tag"), None)
        found["radio"] = next((x for x in cards if x["kind"] == "radio"), None)
        return sections(secs)

    def tag():
        r = p.open("tag", found["tag"]["id"])
        return f"{r['title']}: {sections(r['sections'])}"

    def likes():
        n = len(p.liked())
        tracks = p.open("likes", "likes")["tracks"]
        found["track"] = tracks[0] if tracks else None
        return f"отмечено {n}, в списке {len(tracks)}"

    def search():
        r = p.search("рок")
        found["track"] = found.get("track") or (r["tracks"] or [None])[0]
        return f"треков {len(r['tracks'])}, разделов {len(r['sections'])}"

    def stream():
        s = p.stream(found["track"]["id"])
        with urlopen(Request(s.url, headers=dict(s.headers, Range="bytes=0-1023")), timeout=20) as r:
            return f"сервер отвечает ({r.status}, {r.headers.get('Content-Type')})" + (", доступен только отрывок" if s.preview else "")

    caps = p.caps()
    if caps["home"]:
        step("Главная", home)
        if found.get("tag"):
            step("Подборка", tag)
    if caps["library"]:
        step("Избранное", lambda: sections(p.library()))
    if caps["like"]:
        step("Мне нравится", likes)
    if caps["search"]:
        step("Поиск", search)
    if caps["radio"] and found.get("radio"):
        step("Поток", lambda: f"{len(p.radio(found['radio']['id']))} треков")
    if found.get("track"):
        step("Адрес трека", stream)
    print("Проверка пройдена" if not failed else "Не прошло: " + ", ".join(failed))
    return 1 if failed else 0
