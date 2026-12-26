"""Источники «Фильмотеки»: общий интерфейс и поиск модулей.

Источник — то, откуда Фильмотека берёт каталог и видео. Интерфейс один, «под капотом» разные службы:
встроенный тип — Jellyfin (slimhub/cinema/service.py), дополнительные типы — модули в
~/.config/slimhub/providers/*.py. Каждый модуль задаёт PROVIDER — подкласс Provider.

Тип (класс) и экземпляр (запись в cinema.json) — разные вещи: один тип можно подключить несколько раз,
например два сервера Jellyfin. Экземпляр получает свою запись conf (словарь, сохраняется целиком) и Context.

Команды cmd_* вызываются из окна в пуле потоков и возвращают {ok: true, …} или бросают ProviderError(code).
Формат элементов — как у Jellyfin (см. docs/06-architecture.md, «Мост Фильмотеки»): интерфейс не знает,
какой источник его наполняет. Чего источник не умеет, он не объявляет в CAPS, и интерфейс это скрывает.
Только стандартная библиотека, без GTK: тесты — tests/test_cinema_sources.py.
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

# Встроенные типы: модуль и класс. Встроенный тип нельзя заменить модулем с тем же TYPE.
BUILTIN = {"jellyfin": ("slimhub.cinema.service", "JellyfinSource"),
           "youtube": ("slimhub.cinema.providers.youtube", "YouTubeSource")}

# Что может уметь источник. Интерфейс показывает только объявленное.
CAPS_DEFAULT = {
    "collections": False,   # медиатеки-коллекции (BoxSet)
    "seasons": False,       # сериалы с сезонами и сериями
    "fileInfo": False,      # «Инфо о файле» в меню фильма
    "progress": False,      # «Продолжить» с сохранённой позиции
    "logout": False,        # «Выйти» в меню учётной записи
    "search": False,        # поиск — запрос к источнику (cmd_search), а не фильтр загруженного списка
    "streamOptions": False, # «Воспроизведение» в меню фильма: варианты потока от источника (cmd_streamOptions)
}

# Сколько элементов интерфейс принимает из одного ответа поиска
SEARCH_MAX = 200


class ProviderError(Exception):
    """code: network | auth | not_found | server | bad_url | bad_args | not_supported | …"""

    def __init__(self, code: str, message: str = "", status: int | None = None):
        super().__init__(message or code)
        self.code, self.status = code, status


@dataclass
class Context:
    """Что источник получает от Фильмотеки."""
    version: str = "0.1.0"
    lang: str = "ru"
    save: Callable[[], None] = field(default=lambda: None)   # сохранить conf (cinema.json)
    docker: str | None = None                                  # сокет Docker (поиск Jellyfin в Runtipi)
    runtipi: dict | None = None


def text(value, lang: str = "ru") -> str:
    """Строка модуля: обычная строка или словарь {ru, en, de}."""
    if isinstance(value, dict):
        return str(value.get(lang) or value.get("ru") or value.get("en") or next(iter(value.values()), ""))
    return str(value or "")


def clean_choice(value) -> dict | None:
    """Выбор из «Воспроизведение», пришедший со страницы: {строка: строка}, не больше 8 групп, или None."""
    if not isinstance(value, dict):
        return None
    out = {k[:64]: v[:512] for k, v in value.items() if isinstance(k, str) and isinstance(v, str) and k}
    return dict(list(out.items())[:8]) or None


def next_episode(episodes: list[dict], current_id: str) -> dict | None:
    """Серия после текущей: episodes — все серии сериала по порядку (формат элемента списка).
    Спецвыпуски (сезон 0) в обычный просмотр не вклиниваются; после спецвыпуска — следующий спецвыпуск."""
    i = next((k for k, e in enumerate(episodes) if e.get("id") == current_id), None)
    if i is None:
        return None
    special = episodes[i].get("season") == 0
    return next((e for e in episodes[i + 1:] if (e.get("season") == 0) == special), None)


class Provider:
    """Базовый класс источника. Подкласс задаёт описание типа и команды каталога."""

    TYPE = ""            # уникальный идентификатор: латиница, цифры, «-», «_»
    TITLE = ""           # название типа в списке «Добавить источник» (строка или {ru, en, de})
    DESCRIPTION = ""     # что это за источник
    REQUIRES = ""        # что нужно для подключения
    LOGIN = ""           # "" — входа нет; "quick_connect" — вход через Quick Connect (Jellyfin)
    ICON = "server"      # server | globe | folder
    # Поля формы подключения: {key, label, placeholder, kind: url|text|path, required, default}.
    # Название источника есть всегда и сюда не входит.
    FIELDS: list[dict] = []
    CAPS: dict = {}

    def __init__(self, conf: dict, ctx: Context | None = None):
        self.conf = conf
        self.ctx = ctx or Context()
        self.on_event: Callable[[str, dict], None] = lambda kind, data: None

    # ---------- описание ----------
    @classmethod
    def caps(cls) -> dict:
        return dict(CAPS_DEFAULT, **(cls.CAPS or {}))

    @classmethod
    def manifest(cls, lang: str = "ru") -> dict:
        return {"type": cls.TYPE, "title": text(cls.TITLE, lang), "description": text(cls.DESCRIPTION, lang),
                "requires": text(cls.REQUIRES, lang), "login": cls.LOGIN, "icon": cls.ICON,
                "builtin": cls.TYPE in BUILTIN, "caps": cls.caps(),
                "fields": [{"key": f["key"], "label": text(f.get("label"), lang),
                            "placeholder": text(f.get("placeholder"), lang), "kind": f.get("kind") or "text",
                            "required": bool(f.get("required")), "default": f.get("default") or ""}
                           for f in cls.FIELDS]}

    def save(self):
        self.ctx.save()

    def address(self) -> str:
        """Строка под названием в списке источников (обычно адрес)."""
        for f in self.FIELDS:
            if self.conf.get(f["key"]):
                return str(self.conf[f["key"]])
        return ""

    def account_public(self) -> dict:
        """Что знает интерфейс об учётной записи. loggedIn: false — нужен вход (см. LOGIN)."""
        return {"loggedIn": True}

    def needs_login(self) -> bool:
        return not self.account_public().get("loggedIn")

    def test(self) -> dict:
        """Проверка подключения: {state: online|auth, detail}. Нет связи — ProviderError(network)."""
        self.cmd_views({})
        return {"state": "online", "detail": ""}

    def session_expired(self):
        """Источник отверг учётные данные (ProviderError auth)."""

    def close(self):
        """Источник удалён или Фильмотека закрывается: остановить фоновые задачи."""

    # ---------- картинки ----------
    def image_key(self) -> str:
        """Часть ключа кэша картинок: картинки разных серверов не смешиваются."""
        return self.TYPE + ":" + str(self.conf.get("id") or "")

    def image(self, path: str, params: dict) -> tuple[bytes, str] | None:
        """Картинка по пути из poster/backdrop/img элемента: (данные, тип) или None."""
        return None

    # ---------- каталог ----------
    def cmd_views(self, a) -> dict:
        """{views: [{id, name, kind: movies|tvshows|boxsets}]}"""
        raise ProviderError("not_supported")

    def cmd_items(self, a) -> dict:
        """{kind, parent} → {items: […]}"""
        raise ProviderError("not_supported")

    def cmd_detail(self, a) -> dict:
        """{id} → {item}"""
        raise ProviderError("not_supported")

    def cmd_seasons(self, a) -> dict:
        raise ProviderError("not_supported")

    def cmd_episodes(self, a) -> dict:
        raise ProviderError("not_supported")

    def cmd_nextUp(self, a) -> dict:
        raise ProviderError("not_supported")

    def cmd_search(self, a) -> dict:
        """CAPS search. {query, kind, parent} → {items: […]} в формате списка, по убыванию соответствия.
        kind/parent — медиатека, в которой ищут (источник может искать и шире). Пустой ответ — {items: []}."""
        raise ProviderError("not_supported")

    def cmd_streamOptions(self, a) -> dict:
        """CAPS streamOptions. {id, choice} → {groups: [{id, label, value, options: [{id, label, sub}]}], message}.
        choice — уже сделанный выбор {id группы: id варианта}; от него могут зависеть следующие группы
        (например, качество зависит от озвучки), поэтому интерфейс спрашивает заново после каждого изменения.
        value — вариант, выбранный сейчас (из choice или по умолчанию источника). Нет вариантов — groups: [] и
        message с понятной причиной. Выбор уходит в play(…, option=choice)."""
        raise ProviderError("not_supported")

    def cmd_nextEpisode(self, a) -> dict:
        """{id, seriesId} → {item} — серия после указанной (или None): для автозапуска.
        Работает через cmd_episodes без seasonId (все серии по порядку); источник может ответить быстрее сам."""
        if not isinstance(a.get("id"), str) or not isinstance(a.get("seriesId"), str):
            raise ProviderError("bad_args")
        eps = self.cmd_episodes({"seriesId": a["seriesId"]}).get("episodes") or []
        return {"ok": True, "item": next_episode(eps, a["id"])}

    # ---------- воспроизведение ----------
    def play(self, player, item_id: str, from_start: bool, option: dict | None = None) -> dict:
        """Запустить mpv через player (cinema/player.py): player.play_url(…) для обычного адреса или файла.
        option — выбор из «Воспроизведение» (CAPS streamOptions) или None: тогда вариант по умолчанию.
        Источник без streamOptions может объявить play без option — Фильмотека его не передаёт."""
        raise ProviderError("not_supported")


# ---------- поиск типов ----------

def user_dir() -> Path:
    from slimhub import config
    return config.config_dir() / "providers"


def _valid_type(t) -> bool:
    return isinstance(t, str) and 0 < len(t) <= 40 and all(c.isalnum() or c in "-_" for c in t) and t.isascii()


class Registry:
    """Типы источников: встроенные и модули из папок. errors — модули, которые не загрузились."""

    def __init__(self, dirs: list[Path] | None = None, builtin: bool = True):
        self.types: dict[str, type[Provider]] = {}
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
        name = "slimhub_provider_" + "".join(c if c.isalnum() else "_" for c in p.stem)
        try:
            spec = importlib.util.spec_from_file_location(name, p)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
            cls = getattr(mod, "PROVIDER", None)
            if not (isinstance(cls, type) and issubclass(cls, Provider)):
                raise ValueError("нет PROVIDER — подкласса Provider")
            if not _valid_type(cls.TYPE):
                raise ValueError(f"недопустимый TYPE {cls.TYPE!r}")
            if cls.TYPE in self.types:
                raise ValueError(f"тип {cls.TYPE!r} уже есть")
            self.types[cls.TYPE] = cls
            log.info("Модуль источника %s: тип %s", p, cls.TYPE)
        except Exception as e:  # noqa: BLE001 — сломанный модуль не мешает остальным
            log.warning("Модуль источника %s не загружен: %s", p, e)
            self.errors.append({"file": str(p), "error": str(e)[:200]})

    def get(self, t: str) -> type[Provider] | None:
        return self.types.get(t)

    def manifests(self, lang: str = "ru") -> list[dict]:
        out = [cls.manifest(lang) for cls in self.types.values()]
        return sorted(out, key=lambda m: (not m["builtin"], m["title"].lower()))
