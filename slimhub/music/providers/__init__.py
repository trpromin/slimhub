"""Музыкальные сервисы: общий интерфейс и поиск модулей (по образцу источников Фильмотеки).

Сервис — то, откуда «Музыка» берёт каталог и адреса треков. Встроенные типы — Яндекс Музыка (yandex.py) и Spotify
(spotify.py), дополнительные — модули в ~/.config/slimhub/music-providers/*.py: каждый задаёт PROVIDER — подкласс MusicProvider.
Очередь, поиск и экраны от сервиса не зависят: им нужен только формат ниже. Сервисы подключают и отключают в «Музыке»:
шестерёнка → «Сервисы» (service.py, cmd_modules); проверка без окна — `slimhub-music --check --type …`.

Тип (класс) и профиль (запись в music.json) — разные вещи: у одного сервиса может быть несколько профилей (члены семьи).

Формат данных (все id — непрозрачные строки сервиса):
    трек      {id, title, artist, album, albumId, dur, cover}      dur — секунды; albumId — для «К альбому», может быть ""
    карточка  {kind, id, title, sub, cover}                         kind: album | playlist | artist | likes | radio | tag
    раздел    {title, items: [карточка]}
cover — строка, которую понимает image() этого же сервиса, или "" (интерфейс нарисует заливку).

Методы вызываются в пуле потоков и бросают ProviderError(code): auth | network | not_found | forbidden | not_supported |
no_module | server | limit (слишком много запросов). Только стандартная библиотека, без GTK. Тесты — tests/test_music.py.
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from slimhub.cinema.providers import ProviderError, text  # один класс ошибки и одни правила строк на весь проект

__all__ = ["BUILTIN", "CAPS_DEFAULT", "Context", "DEFAULT_TYPE", "KINDS", "MusicProvider", "ProviderError", "Registry",
           "Stream", "text", "user_dir"]

log = logging.getLogger(__name__)

# Встроенные типы: модуль и класс. Встроенный тип нельзя заменить модулем с тем же TYPE.
BUILTIN = {"yandex": ("slimhub.music.providers.yandex", "YandexMusic"),
           "spotify": ("slimhub.music.providers.spotify", "Spotify")}
DEFAULT_TYPE = "yandex"

KINDS = ("album", "playlist", "artist", "likes", "radio", "tag")

# Что умеет сервис. Интерфейс показывает только объявленное.
CAPS_DEFAULT = {
    "home": False,      # home(): подборки для главного экрана
    "library": False,   # library(): избранное, плейлисты и альбомы пользователя
    "search": False,    # search()
    "like": False,      # like() и liked(): отметка «Нравится» у трека
    "radio": False,     # radio(): бесконечный поток
    "credit": False,    # рядом с песней всегда подписан сервис (этого требуют правила некоторых)
    "voice": True,      # можно управлять голосом (правила некоторых сервисов это запрещают)
}


@dataclass
class Context:
    """Что сервис получает от «Музыки»."""
    version: str = "0.1.0"
    lang: str = "ru"
    save: Callable[[], None] = field(default=lambda: None)   # сохранить conf (music.json)
    reload: Callable[[str], dict | None] = field(default=lambda pid: None)   # запись профиля из файла: её мог обновить --check


@dataclass
class Stream:
    """Адрес трека для mpv. Адреса обычно живут недолго, поэтому берутся прямо перед воспроизведением."""
    url: str
    headers: dict = field(default_factory=dict)
    preview: bool = False       # доступен только отрывок (нет подписки)


class MusicProvider:
    """Базовый класс сервиса. conf — запись профиля в music.json (словарь, сохраняется целиком)."""

    TYPE = ""            # латиница, цифры, «-», «_»
    TITLE = ""           # строка или {ru, en, de}
    ABOUT = ""           # строка или {ru, en, de}: что нужно для работы; видна в окне «Сервисы»
    LOGIN = ""           # "" — вход не нужен; "device" — код на экране: login_start() / login_poll(); "steps" — ещё login_info()
    CAPS: dict = {}
    DEFAULT_ON = False   # подключён ли сервис, пока человек не решил сам

    def __init__(self, conf: dict, ctx: Context | None = None):
        self.conf = conf
        self.ctx = ctx or Context()

    @classmethod
    def caps(cls) -> dict:
        return dict(CAPS_DEFAULT, **(cls.CAPS or {}))

    def save(self):
        self.ctx.save()

    # ---------- вход ----------
    def logged_in(self) -> bool:
        return not self.LOGIN

    def login_start(self) -> dict:
        """{url, code, expires, interval}: адрес для QR-кода, код для ввода, срок и пауза между опросами (секунды)."""
        raise ProviderError("not_supported")

    def login_poll(self) -> str | None:
        """None — ещё не подтверждено; строка — имя пользователя: вход выполнен, учётные данные уже в conf."""
        raise ProviderError("not_supported")

    def login_info(self) -> dict | None:
        """Вход из нескольких шагов (LOGIN = "steps"): что показать сейчас — {step, head, steps, note, status, url, address}.
        Тексты уже на языке интерфейса; url — что в QR-коде, без него на экране только ожидание."""
        return None

    def login_cancel(self):
        """Вход отменён или не удался: закрыть страницы для телефона и программы."""

    def logout(self):
        """Забыть учётные данные в conf."""

    def forget(self):
        """Профиль удаляют совсем: то же и всё, что сервис хранит вне conf."""
        self.logout()

    def close(self):
        """«Музыка» закрывается или профиль больше не нужен: завершить свои программы."""

    # ---------- каталог ----------
    def home(self) -> list[dict]:
        raise ProviderError("not_supported")

    def library(self) -> list[dict]:
        raise ProviderError("not_supported")

    def search(self, query: str) -> dict:
        """{sections: [раздел], tracks: [трек]}"""
        raise ProviderError("not_supported")

    def open(self, kind: str, item_id: str) -> dict:
        """album, playlist, artist, likes → {title, sub, cover, tracks}; tag → {title, sub, cover, sections}."""
        raise ProviderError("not_supported")

    def image(self, cover: str, size: int) -> tuple[bytes, str] | None:
        """Обложка примерно size×size точек: (данные, тип) или None. cover приходит со страницы — проверяйте его."""
        return None

    # ---------- избранное ----------
    def liked(self) -> set[str]:
        """Ключи избранных треков (см. like_key)."""
        return set()

    def liked_of(self, ids: list[str]) -> set[str]:
        """Какие из этих треков отмечены (ключи like_key). Сервис без полного списка спрашивает только о них."""
        return self.liked()

    def like_key(self, track_id: str) -> str:
        """Ключ, по которому трек ищется в liked(): у одного трека id в разных альбомах может отличаться."""
        return track_id

    def like(self, track_id: str, on: bool):
        raise ProviderError("not_supported")

    # ---------- воспроизведение ----------
    def player(self, on_event):
        """Свой плеер вместо mpv — объект с командами MusicPlayer (player.py) и close(), pid() — или None."""
        return None

    def stream(self, track_id: str) -> Stream:
        raise ProviderError("not_supported")

    def radio(self, station: str, after: str | None = None) -> list[dict]:
        """Следующая порция бесконечного потока; after — id трека, который играет сейчас (None — начало)."""
        raise ProviderError("not_supported")

    def report(self, what: str, track: dict, seconds: float, station: str | None):
        """Что происходит с треком: what — start | finish | skip. Необязательно (история и рекомендации сервиса)."""


# ---------- поиск типов ----------

def user_dir() -> Path:
    from slimhub import config
    return config.config_dir() / "music-providers"


def _valid_type(t) -> bool:
    return isinstance(t, str) and 0 < len(t) <= 40 and t.isascii() and all(c.isalnum() or c in "-_" for c in t)


class Registry:
    """Типы сервисов: встроенные и модули из папок. errors — модули, которые не загрузились."""

    def __init__(self, dirs: list[Path] | None = None, builtin: bool = True):
        self.types: dict[str, type[MusicProvider]] = {}
        self.errors: list[dict] = []
        if builtin:
            for t, (mod, cls) in BUILTIN.items():
                self.types[t] = getattr(importlib.import_module(mod), cls)
        for d in dirs if dirs is not None else [user_dir()]:
            self.load_dir(Path(d))

    def load_dir(self, d: Path):
        try:
            files = sorted(p for p in d.glob("*.py") if p.is_file() and not p.name.startswith(("_", ".")))
        except OSError:
            return
        for p in files:
            self.load_file(p)

    def load_file(self, p: Path):
        name = "slimhub_music_provider_" + "".join(c if c.isalnum() else "_" for c in p.stem)
        try:
            spec = importlib.util.spec_from_file_location(name, p)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
            cls = getattr(mod, "PROVIDER", None)
            if not (isinstance(cls, type) and issubclass(cls, MusicProvider)):
                raise ValueError("нет PROVIDER — подкласса MusicProvider")
            if not _valid_type(cls.TYPE):
                raise ValueError(f"недопустимый TYPE {cls.TYPE!r}")
            if cls.TYPE in self.types:
                raise ValueError(f"тип {cls.TYPE!r} уже есть")
            self.types[cls.TYPE] = cls
            log.info("Музыкальный сервис %s: тип %s", p, cls.TYPE)
        except Exception as e:  # noqa: BLE001 — сломанный модуль не мешает остальным
            log.warning("Музыкальный сервис %s не загружен: %s", p, e)
            self.errors.append({"file": str(p), "error": str(e)[:200]})

    def get(self, t) -> type[MusicProvider] | None:
        return self.types.get(t)
