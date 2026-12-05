"""Мультиязычность ядра Slimhub.

Каталоги переводов лежат рядом: ``locales/<язык>.json`` — плоский словарь «ключ → текст».
Английский (``en``) — язык по умолчанию и запасной вариант, если в выбранном каталоге нужного
ключа нет. Русский (``ru``) сохранён как исходный каталог интерфейса.

Выбор языка:
  · явно через ``set_language("en")``;
  · из переменной окружения ``SLIMHUB_LANG`` (``en``, ``ru``, ``de`` или ``auto``);
  · значение ``auto`` — по ``LANG`` / ``LC_ALL`` / ``LC_MESSAGES``;
  · по умолчанию — ``en``.

Модуль не зависит от остального пакета и каталогов настроек: его можно копировать рядом
с отдельной службой (например, slimhub-vpn, см. install-vpn.sh).
"""
from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_LANGUAGE = "en"
LANGUAGES = ("en", "ru", "de")
LANGUAGE_NAMES = {"en": "English", "ru": "Русский", "de": "Deutsch"}
_LOCALES_DIR = Path(__file__).resolve().parent / "locales"
_AUTO = {"auto", "system", "default"}

_current = DEFAULT_LANGUAGE
_missing: set[str] = set()


def normalize(code: Any) -> str | None:
    """``'en_US.UTF-8'`` → ``'en'``; неизвестный язык → ``None``; ``auto`` → ``None``."""
    if code is None:
        return None
    value = str(code).strip().lower().replace("_", "-")
    if not value or value in _AUTO:
        return None
    primary = value.split("-", 1)[0].split(".", 1)[0]
    return primary if primary in LANGUAGES else None


def detect(preferred: Any = None) -> str:
    """Первый распознанный язык: preferred → SLIMHUB_LANG → LC_ALL → LC_MESSAGES → LANG → en."""
    candidates = (
        preferred,
        os.environ.get("SLIMHUB_LANG"),
        os.environ.get("LC_ALL"),
        os.environ.get("LC_MESSAGES"),
        os.environ.get("LANG"),
    )
    for candidate in candidates:
        lang = normalize(candidate)
        if lang:
            return lang
    return DEFAULT_LANGUAGE


def set_language(code: Any) -> str:
    """Сделать язык текущим. ``None`` оставляет как есть; неизвестный код → ``en``."""
    global _current
    if code is None:
        return _current
    if str(code).strip().lower() in _AUTO:
        _current = detect()
        return _current
    _current = normalize(code) or DEFAULT_LANGUAGE
    return _current


def get_language() -> str:
    return _current


def language_name(code: Any = None) -> str:
    """Название языка для интерфейса (по умолчанию — текущего)."""
    return LANGUAGE_NAMES.get(normalize(code) or _current, str(code))


@lru_cache(maxsize=None)
def _load(lang: str) -> dict[str, str]:
    path = _LOCALES_DIR / (lang + ".json")
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        log.error("Не удалось прочитать каталог переводов %s: %s", path, e)
        return {}
    if not isinstance(data, dict):
        log.error("Каталог переводов %s должен быть объектом", path)
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, str)}


def catalog(lang: Any = None) -> dict[str, str]:
    """Копия каталога языка (по умолчанию — текущего)."""
    code = normalize(lang) or _current
    return dict(_load(code))


def _lookup(lang: str, key: str) -> str | None:
    value = _load(lang).get(key)
    return value if value else None


def _translate(lang: str, key: str, params: dict[str, Any]) -> str:
    text = _lookup(lang, key)
    if text is None and lang != DEFAULT_LANGUAGE:
        text = _lookup(DEFAULT_LANGUAGE, key)
    if text is None:
        if key not in _missing:
            _missing.add(key)
            log.warning("Нет перевода для ключа %r", key)
        return key
    return _format(text, key, params)


def _format(text: str, key: str, params: dict[str, Any]) -> str:
    if not params:
        return text
    try:
        return text.format(**params)
    except (KeyError, IndexError, ValueError) as e:
        log.warning("Не удалось подставить значения в перевод %r: %s", key, e)
        return text


def tr(lang: Any, key: str, **params: Any) -> str:
    """Перевод на явно указанный язык (с запасным английским)."""
    return _translate(normalize(lang) or DEFAULT_LANGUAGE, key, params)


def t(key: str, **params: Any) -> str:
    """Перевод на текущий язык; запасные варианты — английский каталог и сам ключ."""
    return _translate(_current, key, params)


def plural_category(n: Any, lang: Any = None) -> str:
    """Категория числа: one | few | many | other (правила ru/en/de)."""
    code = normalize(lang) or _current
    try:
        value = abs(int(n))
    except (TypeError, ValueError):
        value = 0
    if code == "ru":
        if value % 10 == 1 and value % 100 != 11:
            return "one"
        if 2 <= value % 10 <= 4 and not 12 <= value % 100 <= 14:
            return "few"
        return "many"
    return "one" if value == 1 else "other"


def tn(key: str, n: Any, **params: Any) -> str:
    """Перевод с числом: ищет ``key.one`` / ``key.few`` / ``key.many`` / ``key.other``."""
    params.setdefault("n", n)
    category = plural_category(n)
    for suffix in (category, "other"):
        form = _lookup(_current, key + "." + suffix)
        if form is None and _current != DEFAULT_LANGUAGE:
            form = _lookup(DEFAULT_LANGUAGE, key + "." + suffix)
        if form is not None:
            return _format(form, key + "." + suffix, params)
    return t(key, **params)


def decimal_separator(lang: Any = None) -> str:
    """Разделитель дробной части: запятая в ru/de, точка в en."""
    return "." if (normalize(lang) or _current) == "en" else ","
