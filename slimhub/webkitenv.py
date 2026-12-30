"""Окружение WebKitGTK для всех программ Slimhub с окном WebKit. Импортировать ДО `import gi`:

    from slimhub import webkitenv
    webkitenv.apply()                  # лаунчер, Фильмотека, Фотографии, киоск
    webkitenv.apply(render=True)       # «Музыка» и «ТВ»: ещё и отрисовка без DMA-BUF и Vulkan

Зачем. В WebKitGTK 2.52.6 процесс окна (тот, что с Python и мостом JS ↔ Python) зависает намертво: главный поток
стоит в JSC::Heap::acquireAccessSlow, поток параллельной сборки мусора («Collector Thread») пытается остановить
остальные потоки (WTF::Thread::suspend), а поток-уборщик аллокатора крутит sched_yield в pas_lock_lock_slow на 100 %
ядра. Так вставали Фильмотека (26.12.2026), «Музыка» (27 и 29.12) и «ТВ» (29.12): пульт молчит, SIGTERM не доходит.
В отдельном JSC-контексте без параллельной сборки мусора (`JSC_useConcurrentGC=0`) потока «Collector Thread» нет.
Но в окне «ТВ» он появляется и с переменной (30.12.2026, три зависания), версия WebKitGTK (2.52.0 и 2.52.6) не влияет:
меру оставляем как безвредную, причина в разборе (docs/06-architecture.md, «Не вылечено»). Проверка: поток называется «ollector Thread» в `/proc/<pid>/task/*/comm`, в журнале сторожка
(`watchdog.log`) он виден среди потоков, а в заголовке записи — значения этих переменных.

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
