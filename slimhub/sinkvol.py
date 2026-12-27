"""Громкость по устройствам: шаг 5 %, память у каждого выхода звука, ограничение при смене устройства.

- Громкость всегда кратна 5 % (кнопки «+» и «−» идут по 5, 10, 15 …, даже если устройство стояло на 47 %).
- У каждого устройства (узел PipeWire, имя node.name) запоминается последняя громкость: файл sink-volumes.json
  в каталоге настроек. Меняете громкость любым способом (кнопки, микшер) — запоминается новое значение.
- Когда звуком по умолчанию становится другое устройство (переключили выходы, подключили Bluetooth-наушники,
  включился HDMI), на нём включается запомненная громкость, но не больше 60 %. Устройство, которое видим впервые, — 25 %.
- Лаунчер при запуске громкость не трогает: он только запоминает текущую у устройства по умолчанию.

Слежение — опрос раз в 1,5 секунды (wpctl): события PipeWire для этого не нужны. Переключение через «Настройки → Изображение и звук»
ставит громкость заранее (prepare), чтобы новое устройство не прозвучало на чужой.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from slimhub import config

log = logging.getLogger(__name__)

STEP = 5            # шаг громкости, %
FIRST = 25          # громкость устройства, которое видим впервые, %
LIMIT = 60          # потолок при смене устройства, %
POLL = 1.5          # секунд между проверками
SINK = "@DEFAULT_AUDIO_SINK@"


def snap(level: int, direction: int) -> int:
    """Следующая громкость, кратная 5 %: direction > 0 — выше, иначе ниже. 47 → 50 / 45, 50 → 55 / 45."""
    if direction > 0:
        return min(100, (level // STEP) * STEP + STEP)
    return max(0, -(-level // STEP) * STEP - STEP)


def round_step(level: int) -> int:
    return max(0, min(100, int(round(level / STEP)) * STEP))


def target_for(saved: int | None) -> int:
    """Какую громкость включить на устройстве при смене: запомненная, не больше LIMIT; нового — FIRST."""
    if saved is None:
        return FIRST
    return round_step(min(int(saved), LIMIT))


def store_path() -> Path:
    return config.config_dir() / "sink-volumes.json"


def load(path: Path | None = None) -> dict[str, int]:
    try:
        raw = json.loads((path or store_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: int(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, (int, float)) and 0 <= v <= 100} if isinstance(raw, dict) else {}


def save(data: dict[str, int], path: Path | None = None) -> None:
    p = path or store_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        os.replace(tmp, p)
    except OSError as e:
        log.warning("громкость устройств не сохранена: %s", e)


# ---- PipeWire ----

def _wpctl(*args: str) -> str | None:
    if not shutil.which("wpctl"):
        return None
    try:
        r = subprocess.run(["wpctl", *args], capture_output=True, text=True, timeout=3, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def default_sink() -> str | None:
    """node.name устройства звука по умолчанию."""
    m = re.search(r'node\.name = "([^"]+)"', _wpctl("inspect", SINK) or "")
    return m.group(1) if m else None


def get_volume(node: str = SINK) -> int | None:
    from slimhub import actions
    v = actions.parse_volume(_wpctl("get-volume", node) or "")
    return v["level"] if v else None


def set_volume(level: int, node: str = SINK) -> bool:
    return _wpctl("set-volume", node, f"{level / 100:.2f}") is not None


class Watcher:
    """Запоминает громкость у каждого устройства и применяет её при смене. Функции работы с PipeWire подставляются в тестах."""

    def __init__(self, path: Path | None = None, sink=default_sink, volume=get_volume, setter=set_volume):
        self.path, self.sink, self.volume, self.setter = path, sink, volume, setter
        self.saved = load(path)
        self.last: str | None = None
        self.lock = threading.Lock()

    def prepare(self, node: str, node_id: str | None = None) -> int:
        """Перед переключением на устройство node: поставить на нём нужную громкость (и запомнить). node_id — id в wpctl."""
        with self.lock:
            self.saved = load(self.path) | {}
            level = target_for(self.saved.get(node))
            self.setter(level, node_id or SINK)
            self.saved[node] = level
            save(self.saved, self.path)
            return level

    def tick(self) -> None:
        with self.lock:
            node = self.sink()
            if not node:
                return
            level = self.volume()
            if level is None:
                return
            if self.last is None:                      # запуск: ничего не меняем, только запоминаем
                self.last = node
                if node not in self.saved:
                    self.saved[node] = level
                    save(self.saved, self.path)
                return
            if node != self.last:                      # звук по умолчанию перешёл на другое устройство
                self.saved = load(self.path) | {}
                want = target_for(self.saved.get(node))
                self.setter(want, SINK)
                self.last = node
                self.saved[node] = want
                save(self.saved, self.path)
                return
            if self.saved.get(node) != level:          # громкость изменили: запоминаем
                self.saved[node] = level
                save(self.saved, self.path)

    def run(self, stop: threading.Event) -> None:
        while not stop.wait(POLL):
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                log.exception("громкость устройств")


WATCHER = Watcher()


def start() -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=WATCHER.run, args=(stop,), daemon=True, name="sinkvol").start()
    return stop
