"""Сторожок Slimhub: зависшая программа закрывается сама, а не стоит с чёрным экраном и грузит процессор.

Зачем. 26.12.2026 Фильмотека «подвисла» на 2,5 часа: главный поток стоял в JSC::Heap::acquireAccessSlow, а соседний
поток WebKitGTK 2.52.6 крутил sched_yield в pas_lock_lock_slow на 100 % ядра. Пульт не отвечал, SIGTERM не доходил
(его обрабатывает тот же главный цикл), systemd о зависании ничего не знал. Здесь — несколько уровней защиты.

Уровни:
  1. Guard — в каждой программе с окном (лаунчер, Фильмотека, Фотографии, киоски, экранная клавиатура) отдельный
     поток-сторож. Главный цикл GLib раз в секунду «отмечается» (tick). Не отмечался дольше STALL секунд — программа
     записывает причину и стеки потоков в watchdog.log и завершается через os._exit (корректное закрытие у зависшего
     цикла невозможно). Лаунчер поднимает systemd (Restart=on-failure), скрытые окна — «Улучшение быстродействия».
  2. Поток, который сам по себе держит ≥ HOT_CPU ядра дольше HOT_TIME секунд (как поток 258272 из случая выше),
     считается зависшим: так ловится вращение внутри WebKit, даже если главный цикл ещё жив.
  3. PageGuard — страница WebKit. Раз в PAGE_EVERY секунд ей отправляется пустой вызов JavaScript; не ответила за
     PAGE_WAIT секунд — процесс страницы перезапускается (приложение перезагружает страницу). Если это повторяется
     слишком часто — перезапускается вся программа.
  4. Supervisor — в лаунчере: следит за «пульсом» остальных программ (файлы в $XDG_RUNTIME_DIR/slimhub-watchdog).
     Пульс остановился (завис весь процесс вместе с потоком-сторожем, например из-за GIL) — процесс убивается SIGKILL.
  5. systemd: лаунчер отправляет WATCHDOG=1, пока цел главный цикл (WatchdogSec= в system/slimhub.service).
     Если встал весь интерпретатор, systemd убьёт и запустит лаунчер заново.

Настройки (переменные окружения): SLIMHUB_WATCHDOG=0 — выключить (программа только «отмечается» для systemd),
SLIMHUB_WATCHDOG_STALL=<секунды> — порог зависания главного цикла (не меньше 10).
Журнал: ~/.local/state/slimhub/watchdog.log (до 1 МБ + предыдущий файл).
"""
from __future__ import annotations

import atexit
import ctypes
import faulthandler
import logging
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

from slimhub import webkitenv

log = logging.getLogger(__name__)

STALL = 45.0          # с: главный цикл не отвечает — зависание (Wayland/диск под нагрузкой дают паузы до десятков секунд)
HOT_CPU = 0.9         # доля ядра: поток, занятый больше, считается «горячим»
HOT_TIME = 300.0      # с: «горячий» поток всё это время подряд — зависание
HOT_STEP = 5.0        # с между замерами процессорного времени потоков
BEAT = 2.0            # с между проверками сторожа
FREEZE = 5.0          # с: сторож проснулся позже на столько — процесс стоял целиком (SIGSTOP, сон), отсчёт заново
SUPERVISE_EVERY = 15.0   # с между проверками «пульса» других программ (лаунчер)
SUPERVISE_STALE = 90.0   # с без изменений пульса — программа убивается снаружи
PAGE_EVERY = 15       # с между проверками страницы WebKit
PAGE_WAIT = 20        # с: страница не ответила — перезапуск её процесса
PAGE_LIMIT = 3        # столько перезапусков страницы за PAGE_PER секунд — перезапускается вся программа
PAGE_PER = 600.0
LOAD_MAX = 180.0      # с: страница грузится дольше — проверяем и её
EXIT_CODE = 70        # код выхода по сторожку (EX_SOFTWARE); у лаунчера != 0, поэтому systemd его перезапустит
LOG_LIMIT = 2 ** 20
KILL = getattr(signal, "SIGKILL", 9)

_current: "Guard | None" = None


# ---------------------------------------------------------------- /proc

def parse_stat(text: str) -> tuple[str, str, int, int] | None:
    """Строка /proc/<pid>/task/<tid>/stat → (имя, состояние, процессорное время в тактах, ppid); имя может содержать скобки."""
    i, j = text.find("("), text.rfind(")")
    if i < 0 or j < i:
        return None
    rest = text[j + 2:].split()
    if len(rest) < 13:
        return None
    try:
        return text[i + 1:j], rest[0], int(rest[11]) + int(rest[12]), int(rest[1])
    except ValueError:
        return None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "slimhub-watchdog"


# ---------------------------------------------------------------- systemd

def sd_notify(msg: str, env=None, pid: int | None = None) -> bool:
    """Сообщение службе systemd (NOTIFY_SOCKET) без libsystemd. False — не под systemd или сообщение не для нас."""
    env = os.environ if env is None else env
    addr = env.get("NOTIFY_SOCKET") or ""
    if not addr or addr[0] not in "/@":
        return False
    who = env.get("WATCHDOG_PID")
    if who and who != str(os.getpid() if pid is None else pid):
        return False            # переменные унаследованы от лаунчера: это не наш сторож
    if msg.startswith("WATCHDOG=") and not env.get("WATCHDOG_USEC"):
        return False            # у службы не задан WatchdogSec
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | getattr(socket, "SOCK_CLOEXEC", 0)) as s:
            s.settimeout(1)
            s.sendto(msg.encode(), "\0" + addr[1:] if addr[0] == "@" else addr)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- сторож процесса

class Guard:
    """Поток-сторож процесса. Все внешние зависимости (часы, выход, /proc) подменяются в тестах."""

    def __init__(self, name: str, *, stall: float | None = STALL, hot_cpu: float = HOT_CPU, hot_time: float | None = HOT_TIME,
                 hot_ignore: tuple[str, ...] = (), beat: float = BEAT, systemd: bool = False, supervise: bool = False,
                 kill_children: bool = False, runtime: Path | None = None, state: Path | None = None,
                 clock=time.monotonic, exit_fn=os._exit, proc: str = "/proc", notify=sd_notify):
        self.name, self.stall, self.hot_cpu, self.hot_time = name, stall, hot_cpu, hot_time
        self.hot_ignore, self.beat, self.systemd = hot_ignore, beat, systemd
        self.kill_children = kill_children
        self.runtime = runtime if runtime is not None else runtime_dir()
        self.state = state
        self.clock, self.exit_fn, self.proc, self.notify = clock, exit_fn, Path(proc), notify
        self.pid = os.getpid()
        try:
            self.hz = os.sysconf("SC_CLK_TCK")
        except (AttributeError, ValueError, OSError):    # Windows: тесты
            self.hz = 100
        self.tick_at = clock()
        self.checked = self.tick_at
        self.count = 0
        self.tripped = False
        self.cpu_t: float | None = None
        self.cpu_prev: dict[int, int] = {}
        self.hot_since: dict[int, float] = {}
        self.stop_ev = threading.Event()
        self.thread: threading.Thread | None = None
        self.supervisor = Supervisor(self.runtime, me=self.pid, proc=proc, state=state) if supervise else None
        self.supervised_at = 0.0
        self.beat_file = self.runtime / f"{name}.{self.pid}"

    # --- запуск ---
    def attach_glib(self) -> None:
        """Главный цикл отмечается раз в секунду (вызывать в потоке GTK, до app.run)."""
        from gi.repository import GLib
        GLib.timeout_add_seconds(1, self._on_tick)

    def _on_tick(self) -> bool:
        self.tick_at = self.clock()
        return True

    def start(self) -> "Guard":
        self.thread = threading.Thread(target=self._run, name="slimhub-watchdog", daemon=True)
        self.thread.start()
        return self

    def close(self) -> None:
        self.stop_ev.set()
        try:
            self.beat_file.unlink()
        except OSError:
            pass

    def _run(self) -> None:
        while not self.stop_ev.wait(self.beat):
            try:
                self.check()
            except Exception:  # noqa: BLE001 — сторож не должен падать из-за своей ошибки
                log.exception("сторожок")

    # --- проверка ---
    def check(self) -> None:
        now = self.clock()
        late = now - self.checked - self.beat
        self.checked = now
        if late > FREEZE:
            # Процесс стоял целиком (SIGSTOP, сон системы, перегрузка): главному циклу нужно время, чтобы отметиться
            log.info("%s: сторож проснулся на %.0f с позже срока — отсчёт зависания заново", self.name, late)
            self.tick_at = now
            self.cpu_t, self.hot_since = None, {}
            self.pulse()            # перегрузка (RAID пересобирается, не хватает памяти), но программа жива: иначе её убьют снаружи
            return
        age = now - self.tick_at
        if self.stall is not None and age >= self.stall:
            self.trip("главный цикл не отвечает %.0f с" % age)
            return
        hot = self.hot_thread(now) if self.hot_time is not None else None
        if hot:
            tid, comm, frac = hot
            self.trip("поток %d «%s» занимает %.0f %% ядра больше %.0f с подряд" % (tid, comm, frac * 100, self.hot_time))
            return
        self.pulse()
        if self.supervisor and now - self.supervised_at >= SUPERVISE_EVERY:
            self.supervised_at = now
            self.supervisor.scan()

    def pulse(self) -> None:
        """Программа жива: пульс для лаунчера и для systemd."""
        self.count += 1
        try:
            self.runtime.mkdir(parents=True, exist_ok=True)
            tmp = self.beat_file.with_suffix(".tmp")
            tmp.write_text(f"{self.pid} {self.count}\n")
            os.replace(tmp, self.beat_file)
        except OSError:
            pass
        if self.systemd:
            self.notify("WATCHDOG=1")

    def threads(self) -> dict[int, tuple[str, str, int]]:
        """tid → (имя, состояние, такты процессора)."""
        out: dict[int, tuple[str, str, int]] = {}
        try:
            tids = os.listdir(self.proc / "self" / "task")
        except OSError:
            return out
        for t in tids:
            if not t.isdigit():
                continue
            st = parse_stat(_read(self.proc / "self" / "task" / t / "stat"))
            if st:
                out[int(t)] = (st[0], st[1], st[2])
        return out

    def hot_thread(self, now: float) -> tuple[int, str, float] | None:
        """Поток (кроме главного), который долго занимает ядро целиком."""
        if self.cpu_t is not None and now - self.cpu_t < HOT_STEP:
            return None
        cur = self.threads()
        found = None
        if self.cpu_t is not None:
            dt = now - self.cpu_t
            for tid, (comm, _state, ticks) in cur.items():
                prev = self.cpu_prev.get(tid)
                if tid == self.pid or prev is None or comm.startswith(self.hot_ignore):
                    self.hot_since.pop(tid, None)
                    continue
                frac = (ticks - prev) / self.hz / dt
                if frac < self.hot_cpu:
                    self.hot_since.pop(tid, None)
                    continue
                since = self.hot_since.setdefault(tid, now)
                if found is None and now - since >= (self.hot_time or 0):
                    found = (tid, comm, frac)
            for tid in set(self.hot_since) - set(cur):
                del self.hot_since[tid]
        self.cpu_t, self.cpu_prev = now, {tid: v[2] for tid, v in cur.items()}
        return found

    # --- зависание ---
    def trip(self, why: str) -> None:
        if self.tripped:
            return
        self.tripped = True
        msg = f"{self.name} (pid {self.pid}): {why} — завершаю программу"
        log.critical(msg)
        try:
            self.dump(msg)
        except Exception:  # noqa: BLE001
            log.exception("сторожок: журнал")
        if self.kill_children:
            self.reap_children()
        try:
            self.beat_file.unlink()
        except OSError:
            pass
        self.exit_fn(EXIT_CODE)

    def dump(self, msg: str) -> None:
        path = (self.state or _state_dir()) / "watchdog.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        rotate(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            f.write("--- окружение WebKit: " + webkitenv.report() + "\n")
            f.write("--- потоки процесса (tid имя состояние такты)\n")
            for tid, (comm, st, ticks) in sorted(self.threads().items()):
                f.write(f"{tid} {comm} {st} {ticks}\n")
            f.write("--- Python-потоки\n")
            f.flush()
            faulthandler.dump_traceback(file=f, all_threads=True)
            f.write("--- /proc/loadavg: " + _read(self.proc / "loadavg").strip() + "\n")
            f.flush()
            if self.exit_fn is os._exit:        # в тестах gdb не запускаем
                native_stacks(self.pid, f)

    def reap_children(self) -> None:
        """Дочерние процессы (mpv Фильмотеки) не должны остаться без хозяина."""
        try:
            names = os.listdir(self.proc)
        except OSError:
            return
        for n in names:
            if not n.isdigit() or int(n) == self.pid:
                continue
            st = parse_stat(_read(self.proc / n / "stat"))
            if st and st[3] == self.pid:
                try:
                    os.kill(int(n), KILL)
                except OSError:
                    pass


NATIVE_S = 40.0       # с на нативные стеки: дольше пульс молчит слишком долго, и лаунчер убьёт процесс снаружи
DEBUGINFOD = "https://debuginfod.ubuntu.com"


def native_stacks(pid: int, f) -> None:
    """Стеки C-кода всех потоков (gdb): зависания WebKit/GTK стоят в нативном коде, стек Python их не показывает.
    Символы — из debuginfod Ubuntu (кэш ~/.cache/debuginfod_client). Процесс разрешает gdb подключиться к себе
    (prctl PR_SET_PTRACER: при kernel.yama.ptrace_scope=1 иначе нельзя). Нет gdb — пропуск."""
    gdb = shutil.which("gdb")
    if not gdb:
        return
    try:
        ctypes.CDLL(None, use_errno=True).prctl(0x59616D61, ctypes.c_ulong(0xFFFFFFFFFFFFFFFF), 0, 0, 0)   # PR_SET_PTRACER_ANY
    except (OSError, AttributeError):
        pass
    f.write("--- нативные стеки (gdb)\n")
    f.flush()
    env = dict(os.environ, DEBUGINFOD_URLS=os.environ.get("DEBUGINFOD_URLS") or DEBUGINFOD)
    skip = ("[New LWP", "[Thread debugging", "Using host libthread")
    try:
        r = subprocess.run([gdb, "-batch", "-nx", "-p", str(pid), "-ex", "set debuginfod enabled on", "-ex", "set pagination off",
                            "-ex", "thread apply all bt 30"], capture_output=True, text=True, timeout=NATIVE_S, env=env,
                           stdin=subprocess.DEVNULL)
        out = r.stdout
    except subprocess.TimeoutExpired as e:
        out = (e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else e.stdout or "") + f"\n(gdb не успел за {NATIVE_S:.0f} с)"
    except OSError as e:
        out = f"(gdb: {e})"
    f.write("\n".join(x for x in out.splitlines() if not x.startswith(skip))[-400_000:] + "\n")


def _state_dir() -> Path:
    from slimhub import config
    return config.state_dir()


def rotate(path: Path, limit: int = LOG_LIMIT) -> None:
    try:
        if path.stat().st_size > limit:
            os.replace(path, path.with_name(path.name + ".1"))
    except OSError:
        pass


# ---------------------------------------------------------------- наблюдатель в лаунчере

class Supervisor:
    """Следит за «пульсом» программ Slimhub. Файл <имя>.<pid> в runtime меняется при каждой проверке сторожа;
    не менялся SUPERVISE_STALE секунд (по монотонным часам: перевод времени системы не мешает) — SIGKILL."""

    def __init__(self, runtime: Path, *, me: int | None = None, stale: float = SUPERVISE_STALE, clock=time.monotonic,
                 kill=os.kill, proc: str = "/proc", state: Path | None = None):
        self.runtime, self.me, self.stale, self.clock, self.kill = runtime, me, stale, clock, kill
        self.proc, self.state = Path(proc), state
        self.seen: dict[str, tuple[str, float]] = {}

    def scan(self) -> list[int]:
        killed: list[int] = []
        try:
            files = [f for f in self.runtime.iterdir() if f.suffix != ".tmp"]
        except OSError:
            return killed
        now = self.clock()
        names = set()
        for f in files:
            _name, _, tail = f.name.rpartition(".")
            if not tail.isdigit():
                continue
            pid = int(tail)
            names.add(f.name)
            if pid == self.me:
                continue
            st = parse_stat(_read(self.proc / str(pid) / "stat"))
            cmd = _read(self.proc / str(pid) / "cmdline")
            if st is None or st[1] in ("Z", "X") or "slimhub" not in cmd:
                self._forget(f)             # программа закрылась (или pid достался чужому процессу)
                continue
            content = _read(f)
            prev = self.seen.get(f.name)
            if prev is None or prev[0] != content or st[1] in ("T", "t"):
                self.seen[f.name] = (content, now)      # пульс идёт; остановленную сигналом (SIGSTOP) не трогаем
                continue
            if now - prev[1] >= self.stale:
                self._kill(pid, f, now - prev[1])
                killed.append(pid)
        for n in set(self.seen) - names:
            del self.seen[n]
        return killed

    def _forget(self, f: Path) -> None:
        self.seen.pop(f.name, None)
        try:
            f.unlink()
        except OSError:
            pass

    def _kill(self, pid: int, f: Path, silent: float) -> None:
        msg = f"{f.name}: пульс не менялся {silent:.0f} с, процесс завис целиком — убит снаружи (SIGKILL)"
        log.critical(msg)
        try:
            path = (self.state or _state_dir()) / "watchdog.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            rotate(path)
            with open(path, "a", encoding="utf-8") as lf:
                lf.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
        except OSError:
            pass
        try:
            self.kill(pid, KILL)
        except OSError:
            pass
        self._forget(f)


# ---------------------------------------------------------------- страница WebKit

class PageGuard:
    """Проверка страницы: пустой вызов JavaScript раз в PAGE_EVERY секунд. Состояние отделено от GTK (send, kill, giveup)."""

    def __init__(self, name: str, send, kill, giveup, *, wait: float = PAGE_WAIT, limit: int = PAGE_LIMIT,
                 per: float = PAGE_PER, busy=lambda: False, asking=lambda: False, clock=time.monotonic):
        self.name, self.send, self.kill, self.giveup = name, send, kill, giveup
        self.wait, self.limit, self.per, self.busy, self.asking, self.clock = wait, limit, per, busy, asking, clock
        self.sent: float | None = None
        self.busy_since: float | None = None
        self.kills: list[float] = []

    def tick(self) -> None:
        now = self.clock()
        if self.sent is not None:
            if self.asking():
                self.sent = now     # открыто окно страницы «Да / Нет»: её JavaScript ждёт человека, это не зависание
                return
            if now - self.sent < self.wait:
                return
            self.sent = None
            self.dead(now)
            return
        if self.busy():
            # страница грузится: ответ придёт позже, это не зависание — но не дольше LOAD_MAX (загрузка могла встать)
            self.busy_since = self.busy_since if self.busy_since is not None else now
            if now - self.busy_since < LOAD_MAX:
                return
        else:
            self.busy_since = None
        self.sent = now
        self.send(self.answered)

    def answered(self) -> None:
        self.sent = None

    def dead(self, now: float) -> None:
        self.kills = [t for t in self.kills if now - t < self.per] + [now]
        log.error("%s: страница не отвечает %.0f с — перезапуск процесса WebKit (%d за %.0f мин)",
                  self.name, self.wait, len(self.kills), self.per / 60)
        if len(self.kills) > self.limit:
            self.giveup("страница зависала %d раз за %.0f мин" % (len(self.kills), self.per / 60))
            return
        self.kill()


def dialog_open(view) -> bool:
    """Показывает ли страница окно alert, confirm или prompt. Сигнала о закрытии у WebKitGTK нет, поэтому ищем само окно:
    это дочерний виджет WebKitScriptDialogImpl."""
    w = view.get_first_child()
    while w is not None:
        if "ScriptDialog" in w.__gtype__.name:
            return True
        w = w.get_next_sibling()
    return False


def page_guard(view, name: str, *, reload_on_crash: bool = False) -> PageGuard | None:
    """Подключить проверку страницы к WebView (после создания окна). None — сторожок выключен."""
    g = _current
    if g is None or g.stall is None:
        return None
    from gi.repository import GLib

    if reload_on_crash:         # у приложения нет своего обработчика web-process-terminated
        view.connect("web-process-terminated", lambda v, _r: GLib.timeout_add_seconds(1, lambda: (v.reload(), False)[1]))

    def send(done) -> None:
        def finished(v, res, _data=None):
            try:
                v.call_async_javascript_function_finish(res)
            except GLib.Error:
                pass                # процесс страницы перезапускается: ответ не нужен, следующая проверка через PAGE_EVERY
            done()

        try:
            view.call_async_javascript_function("return 1;", -1, None, None, None, None, finished, None)
        except (TypeError, AttributeError) as e:
            log.debug("%s: проверка страницы недоступна: %s", name, e)
            done()

    pg = PageGuard(name, send, view.terminate_web_process, g.trip, wait=PAGE_WAIT, limit=PAGE_LIMIT, per=PAGE_PER,
                   busy=view.is_loading, asking=lambda: dialog_open(view))
    GLib.timeout_add_seconds(PAGE_EVERY, lambda: (pg.tick(), True)[1])
    return pg


# ---------------------------------------------------------------- запуск

def start(name: str, *, enabled: bool = True, systemd: bool = False, supervise: bool = False,
          kill_children: bool = False, hot_ignore: tuple[str, ...] = ()) -> Guard:
    """Запустить сторожок процесса (вызывать в main() до app.run). Выключен (enabled=False или SLIMHUB_WATCHDOG=0) —
    без остановок программы: только пульс для systemd, чтобы WatchdogSec не убил лаунчер."""
    global _current
    if os.environ.get("SLIMHUB_WATCHDOG") == "0":
        enabled = False
    stall = STALL
    try:
        stall = max(10.0, float(os.environ.get("SLIMHUB_WATCHDOG_STALL") or STALL))
    except ValueError:
        pass
    g = Guard(name, stall=stall if enabled else None, hot_time=HOT_TIME if enabled else None, systemd=systemd,
              supervise=supervise and enabled, kill_children=kill_children, hot_ignore=hot_ignore)
    try:
        g.attach_glib()
    except Exception as e:  # noqa: BLE001 — без GLib главный цикл проверить нечем
        log.warning("сторожок: главный цикл GLib недоступен (%s), проверка отключена", e)
        g.stall, g.hot_time = None, None
    g.start()
    atexit.register(g.close)
    _current = g
    return g


def current() -> Guard | None:
    return _current
