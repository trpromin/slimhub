"""Окружение WebKitGTK для всех программ Slimhub с окном WebKit. Импортировать ДО `import gi`:

    from slimhub import webkitenv
    webkitenv.apply()                  # лаунчер, Фильмотека, Фотографии, киоск
    webkitenv.apply(render=True)       # «Музыка» и «ТВ»: ещё и отрисовка без DMA-BUF и Vulkan

Зачем. Мера от зависаний окна, введённая до того, как нашли их причину: JavaScriptCore останавливает потоки сигналом
SIGUSR1, а скрытый старт (preload.py) его занимал. Исправлено там (30.12.2026, docs/06-architecture.md, «Сторожок»).
JSC_useConcurrentGC=0 в окне «ТВ» поток «Collector Thread» не убирал и зависание не лечил; оставлено как безвредное.

Своё значение в окружении (для проверки) имеет приоритет.
"""
from __future__ import annotations

import os

JSC = {"JSC_useConcurrentGC": "0"}
# Встроенная графика Intel под Wayland: окно время от времени замерзало с DMA-BUF и Vulkan (2a8a40f)
RENDER = {"WEBKIT_DISABLE_DMABUF_RENDERER": "1", "GSK_RENDERER": "ngl"}


def apply(render: bool = False) -> dict[str, str]:
    """Задаёт переменные, которых ещё нет в окружении; возвращает то, что действует."""
    names = {**JSC, **(RENDER if render else {})}
    for key, value in names.items():
        os.environ.setdefault(key, value)
    return {key: os.environ[key] for key in names}


def report() -> str:
    """Для журнала сторожка: что действовало в процессе, который завис."""
    keys = [*JSC, *RENDER]
    return " ".join(f"{k}={os.environ.get(k, '-')}" for k in keys)
