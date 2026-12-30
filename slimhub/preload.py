"""«Улучшение быстродействия» (Настройки → Система → Быстродействие): приложения готовятся заранее, до нажатия на ярлык.

Уровни (ключ preload в settings.json):
  off     — отключено;
  low     — почти бесплатно по памяти: прогрев без окон (slimhub.warm) — первые запросы к веб-ярлыкам
            и кэш постеров Фильмотеки и снимков Фотографий на диске;
  medium  — low + 3 приложения, которыми пользовались последними, загружаются в скрытых окнах;
  high    — low + 5 таких приложений;
  max     — low + все подходящие ярлыки главного экрана.

В скрытом окне готовятся только киоски (веб-ярлык «Отдельное окно») и родные приложения Slimhub — Фильмотека,
Фотографии и Музыка (музыка при этом не играет): их код умеет стартовать скрыто. Сторонние программы так не умеют (окно появилось бы на экране
и забрало фокус), поэтому заранее не запускаются.

Скрытый старт: программа получает --preload <ключ>, создаёт окно, грузит страницу, но окно не показывает (в sway
его нет, на экране ничего не мелькает), звук страницы выключен. Пока окно скрыто, программа держит pid-файл
$XDG_RUNTIME_DIR/slimhub-preload/<ключ>.pid. Нажатие на ярлык: лаунчер переключает рабочий стол и шлёт SIGUSR2 —
окно появляется на этом столе сразу, уже загруженным. Pid-файл исчезает: дальше это обычное окно, лаунчер его
не трогает. Закрываются (SIGTERM) только скрытые окна — те, которых пользователь ещё не видел.

Порядок «последних» — по частоте и давности запусков (вес запуска уменьшается вдвое за 3 дня),
~/.local/state/slimhub/usage.json. Пока истории нет — по порядку ярлыков на главном экране.

Защита: первые окна — через 20 с после старта лаунчера, дальше по одному с паузой; новое окно не запускается,
если свободной памяти меньше 1,5 ГБ, а при нехватке (меньше 1 ГБ) скрытые окна закрываются по одному.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
import shutil
import signal
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

# Сигнал «показать окно». Только не SIGUSR1: им JavaScriptCore приостанавливает потоки на время сборки мусора, и чужой
# обработчик вешает окно навсегда (docs/06-architecture.md, «Сторожок»). На Windows сигнала нет — там только тесты.
SHOW_SIGNAL = getattr(signal, "SIGUSR2", None)

LEVELS = ("off", "low", "medium", "high", "max")
# Сколько приложений держать в скрытых окнах; None — все подходящие ярлыки.
WINDOWS = {"off": 0, "low": 0, "medium": 3, "high": 5, "max": None}
# Родные приложения Slimhub, которые умеют скрытый старт: команда ярлыка → вид.
NATIVE = {"slimhub-cinema": "cinema", "slimhub-photos": "photos", "slimhub-music": "music", "slimhub-tv": "tv"}

GiB = 2 ** 30
START_DELAY = 20.0       # с после старта лаунчера: сначала главный экран
GAP = 4.0                # с между запусками скрытых окон: без пика нагрузки на процессор и сеть
CHECK = 60.0             # с между проверками: память, закрытые окна, новый порядок «последних»
MIN_FREE = 1.5 * GiB     # меньше — новое скрытое окно не запускается
LOW_FREE = 1.0 * GiB     # меньше — скрытые окна закрываются по одному
RELAUNCH = 600.0         # с: скрытое окно, которое закрылось или упало, запускается снова не раньше
STALE = 1800.0           # с: скрытая страница киоска старше — при показе перезагружается (данные свежие)
HALF_LIFE = 3 * 86400.0  # с: за это время вес запуска ярлыка уменьшается вдвое


def normalize_level(level) -> str:
    return level if level in LEVELS else "off"


def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "slimhub-preload"


def tile_key(tile_id) -> str:
    """Ключ скрытого окна по id ярлыка: безопасное имя файла (id ярлыков Runtipi содержат «:»)."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(tile_id or ""))[:64] or "tile"


def pid_path(key: str) -> Path:
    return runtime_dir() / (tile_key(key) + ".pid")


def tile_kind(tile: dict) -> str | None:
    """kiosk | cinema | photos | music | tv — ярлык можно готовить в скрытом окне; None — нельзя."""
    if not isinstance(tile, dict) or tile.get("visible") is False or not tile.get("id"):
        return None
    target = (tile.get("target") or "").strip()
    if tile.get("kind") == "url":
        if tile.get("mode") == "app" and target.startswith(("http://", "https://")):
            return "kiosk"
        return None
    if tile.get("kind") == "app":
        try:
            argv = shlex.split(target)
        except ValueError:
            return None
        if argv:
            return NATIVE.get(os.path.basename(argv[0]))
    return None


# ---------------- в программе, запущенной скрыто ----------------

class HiddenStart:
    """Для программы с --preload: pid-файл, пока окно скрыто; SHOW_SIGNAL → показать окно (on_show в главном потоке GTK)."""

    def __init__(self, key: str, on_show):
        self.key = tile_key(key)
        self.on_show = on_show
        self.active = False
        self.started = time.monotonic()

    def arm(self) -> None:
        import atexit
        from gi.repository import GLib

        self.active = True
        try:
            runtime_dir().mkdir(parents=True, exist_ok=True)
            tmp = pid_path(self.key).with_suffix(".tmp")
            tmp.write_text(f"{os.getpid()}\n")
            os.replace(tmp, pid_path(self.key))
        except OSError as e:
            log.warning("скрытый старт: pid-файл не записан: %s", e)
        atexit.register(self.done)

        def on_signal():
            if self.active:
                self.on_show()
            return True

        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, SHOW_SIGNAL, on_signal)

    def stale(self) -> bool:
        return time.monotonic() - self.started > STALE

    def done(self) -> None:
        """Окно показано (или программа завершается): pid-файл больше не нужен."""
        if not self.active:
            return
        self.active = False
        p = pid_path(self.key)
        try:
            if read_pid(self.key) == os.getpid():
                p.unlink()
        except OSError:
            pass


# ---------------- в лаунчере ----------------

def read_pid(key: str) -> int | None:
    try:
        pid = int(pid_path(key).read_text().strip())
        return pid if pid > 0 else None
    except (OSError, ValueError):
        return None


def _is_hidden_process(pid: int, key: str) -> bool:
    """Процесс жив и это наша скрытая программа с этим ключом (pid мог достаться другому процессу)."""
    try:
        os.kill(pid, 0)
    except OSError:     # нет процесса или чужой (PermissionError)
        return False
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return True     # без /proc (не Linux) верим pid-файлу
    return b"--preload" in cmd and tile_key(key).encode() in cmd


def hidden_pid(key: str) -> int | None:
    """pid скрытого окна с этим ключом или None (устаревший pid-файл удаляется)."""
    pid = read_pid(key)
    if pid is None:
        return None
    if _is_hidden_process(pid, key):
        return pid
    try:
        pid_path(key).unlink()
    except OSError:
        pass
    return None


def hidden_keys() -> list[str]:
    try:
        names = [p.stem for p in runtime_dir().glob("*.pid")]
    except OSError:
        return []
    return [k for k in names if hidden_pid(k)]


def reveal(tile: dict) -> bool:
    """Показать скрытое окно ярлыка (рабочий стол уже переключён). False — скрытого окна нет, запускать как обычно."""
    if not tile_kind(tile):
        return False
    key = tile_key(tile.get("id"))
    pid = hidden_pid(key)
    if pid is None:
        return False
    try:
        os.kill(pid, SHOW_SIGNAL)
    except OSError:
        return False
    log.info("быстрый старт: показано готовое окно «%s»", tile.get("name") or key)
    return True


def stop_hidden(key: str) -> bool:
    pid = hidden_pid(key)
    if pid is None:
        return False
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except OSError:
        return False


def mem_available() -> int:
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 1 << 62    # не знаем — не мешаем


class Usage:
    """Частота и давность запусков ярлыков: вес каждого запуска уменьшается вдвое за HALF_LIFE."""

    def __init__(self, path: Path, clock=time.time):
        self.path = Path(path)
        self.clock = clock
        self.lock = threading.Lock()
        self.data = self._load()

    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(d, dict):
            return {}
        return {k: v for k, v in d.items() if isinstance(v, dict)
                and isinstance(v.get("s"), (int, float)) and isinstance(v.get("t"), (int, float))}

    @staticmethod
    def _decay(dt: float) -> float:
        return 0.5 ** (max(0.0, dt) / HALF_LIFE)

    def score(self, tile_id, now: float | None = None) -> float:
        e = self.data.get(str(tile_id))
        if not e:
            return 0.0
        return e["s"] * self._decay((self.clock() if now is None else now) - e["t"])

    def record(self, tile_id) -> None:
        if not tile_id:
            return
        now = self.clock()
        with self.lock:
            self.data[str(tile_id)] = {"s": self.score(tile_id, now) + 1.0, "t": now}
            # совсем забытые ярлыки (вес < 0,01 — месяц без запусков) не храним
            self.data = {k: v for k, v in self.data.items() if v["s"] * self._decay(now - v["t"]) >= 0.01}
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.data), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError as e:
                log.warning("не удалось записать %s: %s", self.path, e)


def pick(level: str, tiles: list, usage: Usage, now: float | None = None) -> list[tuple[dict, str]]:
    """Какие ярлыки держать в скрытых окнах, по убыванию важности: [(ярлык, вид)]."""
    limit = WINDOWS.get(normalize_level(level), 0)
    if limit == 0:
        return []
    cands = []
    for i, t in enumerate(tiles or []):
        kind = tile_kind(t)
        if not kind:
            continue
        sc = usage.score(t["id"], now)
        if t.get("ph") and sc <= 0:
            continue    # пример-заготовка (страница магазина Runtipi): только если ей правда пользуются
        cands.append((-sc, i, t, kind))
    cands.sort(key=lambda x: (x[0], x[1]))
    out = [(t, kind) for _, _, t, kind in cands]
    return out if limit is None else out[:limit]


def warm_argv(tiles: list) -> list[str] | None:
    """Команда прогрева без окон (slimhub.warm) для уровня «Низкое» и выше; None — греть нечего."""
    kinds = [(t, tile_kind(t)) for t in tiles or []]
    urls = list(dict.fromkeys(t["target"].strip() for t, k in kinds if k == "kiosk" and not t.get("ph")))
    flags = [f for f, k in (("--cinema", "cinema"), ("--photos", "photos")) if any(x == k for _, x in kinds)]
    if not urls and not flags:
        return None
    return [sys.executable, "-P", "-m", "slimhub.warm", *flags, *urls]


def window_argv(tile: dict, kind: str) -> list[str] | None:
    key = tile_key(tile["id"])
    if kind == "kiosk":
        from slimhub.actions import kiosk_argv
        return [*kiosk_argv(tile, tile["target"].strip()), "--preload", key]
    try:
        argv = shlex.split(tile.get("target") or "")
    except ValueError:
        return None
    if not argv or not shutil.which(argv[0]):
        return None
    return [*argv, "--preload", key]


class Preloader(threading.Thread):
    """Фоновая работа лаунчера: прогрев и скрытые окна по выбранному уровню."""

    def __init__(self, usage: Usage, *, spawn=None, has_windows=None, mem=mem_available,
                 start_delay: float = START_DELAY, gap: float = GAP, check: float = CHECK):
        super().__init__(daemon=True, name="slimhub-preload")
        if spawn is None or has_windows is None:
            from slimhub import actions
            spawn = spawn or actions.spawn
            has_windows = has_windows or actions.has_windows
        self.usage, self.spawn, self.has_windows, self.mem = usage, spawn, has_windows, mem
        self.start_delay, self.gap, self.check = start_delay, gap, check
        self.level = "off"
        self.tiles: list = []
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stop_ev = threading.Event()
        self.paused = False
        self.configured = False
        self.warmed = False
        self.launched: dict[str, float] = {}    # ключ → когда запускали (повтор не раньше RELAUNCH)
        self.born = time.monotonic()

    # --- из команд лаунчера ---
    def configure(self, level, tiles) -> dict:
        level = normalize_level(level)
        tiles = [t for t in tiles if isinstance(t, dict)] if isinstance(tiles, list) else []
        with self.lock:
            if self.level == "off" and level != "off":
                self.warmed = False     # включили снова — прогреть ещё раз
            self.level, self.tiles, self.configured = level, tiles, True
            # команды идут из пула потоков: запуск под замком, чтобы поток не стартовал дважды
            if self.ident is None and not self.stop_ev.is_set():
                self.start()
        self.wake.set()
        return {"ok": True, "level": level, "windows": [t["id"] for t, _ in pick(level, tiles, self.usage)]}

    def opened(self, tile: dict) -> None:
        self.usage.record((tile or {}).get("id"))

    def pause(self) -> None:
        """Экран завершения: скрытые окна закрываются (данных в них нет), новые не запускаются."""
        self.paused = True
        for k in hidden_keys():
            stop_hidden(k)

    def resume(self) -> None:
        self.paused = False
        self.wake.set()

    def stop(self) -> None:
        self.stop_ev.set()
        self.wake.set()

    # --- поток ---
    def _sleep(self, sec: float) -> bool:
        """Ждать sec секунд или изменения настроек; False — поток останавливается."""
        self.wake.wait(max(0.0, sec))
        self.wake.clear()
        return not self.stop_ev.is_set()

    def run(self) -> None:
        while not self.stop_ev.is_set():
            wait = self.born + self.start_delay - time.monotonic()
            if wait <= 0:
                break
            if not self._sleep(wait):
                return
        while not self.stop_ev.is_set():
            if not self.paused and self.configured:
                try:
                    self.step()
                except Exception:  # noqa: BLE001 — быстродействие не должно ронять лаунчер
                    log.exception("быстрый старт")
            if not self._sleep(self.check):
                return

    def step(self) -> None:
        with self.lock:
            level, tiles = self.level, list(self.tiles)
        hidden = set(hidden_keys())
        if level == "off":
            for k in hidden:
                stop_hidden(k)
            return
        if not self.warmed:
            argv = warm_argv(tiles)
            if argv:
                self.spawn(argv)
            self.warmed = True
        picks = pick(level, tiles, self.usage)
        keep = [tile_key(t["id"]) for t, _ in picks]
        # Лишние скрытые окна: ярлык убран, уровень снижен или порядок «последних» сменился
        for k in hidden - set(keep):
            stop_hidden(k)
        # Мало памяти: закрыть самое неважное скрытое окно (по одному за проверку)
        if self.mem() < LOW_FREE:
            for k in reversed(keep):
                if k in hidden:
                    log.info("быстрый старт: мало памяти, скрытое окно %s закрыто", k)
                    stop_hidden(k)
                    break
            return
        now = time.monotonic()
        for t, kind in picks:
            if self.paused or self.stop_ev.is_set() or self.wake.is_set():
                return      # настройки сменились — начнём заново со свежим списком
            k = tile_key(t["id"])
            ws = int(t.get("ws") or 0)
            visible = bool(ws) and self.has_windows(ws)
            if k in hidden:
                if visible:     # пользователь успел открыть приложение обычным запуском — скрытый дубль не нужен
                    stop_hidden(k)
                continue
            if visible or now - self.launched.get(k, -RELAUNCH) < RELAUNCH:
                continue
            if self.mem() < MIN_FREE:
                log.info("быстрый старт: свободной памяти меньше %.1f ГБ, новые окна не запускаются", MIN_FREE / GiB)
                return
            argv = window_argv(t, kind)
            if not argv:
                continue
            log.info("быстрый старт: готовлю «%s» в скрытом окне", t.get("name") or k)
            self.launched[k] = now
            self.spawn(argv)
            # пауза между окнами; сменились настройки — выходим, не сбрасывая сигнал: run() сразу начнёт заново
            self.wake.wait(self.gap)
            if self.wake.is_set() or self.stop_ev.is_set():
                return
