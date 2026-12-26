"""Тесты сторожка (slimhub/watchdog.py): зависший главный цикл, «горячий» поток, наблюдатель за пульсом,
проверка страницы, systemd. /proc, часы и выход подменены. Запуск: python3 -m unittest discover -s tests"""
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import watchdog  # noqa: E402
from slimhub.watchdog import Guard, PageGuard, Supervisor, parse_stat  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def stat_line(tid, comm, state="S", ticks=0, ppid=1):
    """Строка /proc/<pid>/stat: поля 4–13 нули, utime — 14-е, stime — 15-е."""
    rest = [state, str(ppid)] + ["0"] * 9 + [str(ticks), "0"] + ["0"] * 30
    return f"{tid} ({comm}) " + " ".join(rest)


class Tmp(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.addCleanup(self._d.cleanup)
        self.tmp = Path(self._d.name)
        self.runtime, self.state, self.proc = self.tmp / "run", self.tmp / "state", self.tmp / "proc"
        self.proc.mkdir()

    def put(self, rel: str, text: str) -> Path:
        p = self.proc / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p


class ParseStat(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(parse_stat(stat_line(5, "python3", "R", 123, 7)), ("python3", "R", 123, 7))

    def test_comm_with_spaces_and_brackets(self):
        self.assertEqual(parse_stat(stat_line(5, "Heap (Coll) x", "S", 9, 2)), ("Heap (Coll) x", "S", 9, 2))

    def test_garbage(self):
        for bad in ("", "no brackets", "1 (a) S 1 2"):
            self.assertIsNone(parse_stat(bad))


class GuardStall(Tmp):
    def make(self, **kw):
        self.clock, self.exits = Clock(), []
        kw.setdefault("stall", 45.0)
        kw.setdefault("hot_time", None)
        g = Guard("cinema", clock=self.clock, exit_fn=self.exits.append, runtime=self.runtime, state=self.state,
                  proc=str(self.proc), **kw)
        return g

    def step(self, g, sec=2.0, tick=True):
        self.clock.t += sec
        if tick:
            g.tick_at = self.clock.t
        g.check()

    def test_healthy_loop_never_trips_and_beats(self):
        g = self.make()
        for _ in range(100):
            self.step(g)
        self.assertEqual(self.exits, [])
        self.assertEqual(g.count, 100)
        self.assertEqual((self.runtime / f"cinema.{g.pid}").read_text(), f"{g.pid} 100\n")

    def test_stalled_loop_exits_with_log(self):
        g = self.make()
        for _ in range(30):
            self.step(g, tick=False)        # 60 с без отметок
        self.assertEqual(self.exits, [watchdog.EXIT_CODE])      # один раз, дальше tripped
        text = (self.state / "watchdog.log").read_text(encoding="utf-8")
        self.assertIn("главный цикл не отвечает", text)
        self.assertIn("Python-потоки", text)
        self.assertFalse((self.runtime / f"cinema.{g.pid}").exists())

    def test_below_threshold_is_fine(self):
        g = self.make()
        for _ in range(21):
            self.step(g, tick=False)        # 42 с < 45
        self.assertEqual(self.exits, [])

    def test_frozen_process_gets_fresh_countdown(self):
        g = self.make()
        self.step(g)
        self.clock.t += 600             # процесс стоял целиком (SIGSTOP, сон): сторож проснулся поздно
        g.check()
        self.assertEqual(self.exits, [])
        for _ in range(20):
            self.step(g, tick=False)    # 40 с после пробуждения
        self.assertEqual(self.exits, [])
        for _ in range(5):
            self.step(g, tick=False)
        self.assertEqual(self.exits, [watchdog.EXIT_CODE])

    def test_overloaded_but_alive_process_keeps_beating(self):
        """RAID пересобирается, памяти мало: сторож каждый раз просыпается поздно, но программа жива — пульс идёт."""
        g = self.make()
        before = g.count
        for _ in range(20):
            self.clock.t += 9
            g.check()
        self.assertEqual((g.count - before, self.exits), (20, []))

    def test_disabled_stall_only_beats(self):
        g = self.make(stall=None)
        for _ in range(100):
            self.step(g, tick=False)
        self.assertEqual(self.exits, [])
        self.assertEqual(g.count, 100)

    def test_systemd_notified_only_while_healthy(self):
        sent = []
        g = self.make(systemd=True, notify=sent.append)
        for _ in range(5):
            self.step(g)
        self.assertEqual(sent, ["WATCHDOG=1"] * 5)
        for _ in range(30):
            self.step(g, tick=False)
        self.assertEqual(self.exits, [watchdog.EXIT_CODE])
        after = len(sent)
        for _ in range(5):
            self.step(g, tick=False)
        self.assertEqual(len(sent), after)      # зависание: отметок systemd больше нет

    def test_log_is_rotated(self):
        self.state.mkdir(parents=True)
        log = self.state / "watchdog.log"
        log.write_text("x" * (watchdog.LOG_LIMIT + 1))
        g = self.make()
        g.trip("проверка")
        self.assertTrue((self.state / "watchdog.log.1").exists())
        self.assertLess(log.stat().st_size, 10000)

    def test_kill_children_only_direct_children(self):
        g = self.make(kill_children=True)
        self.put("200/stat", stat_line(200, "mpv", ppid=g.pid))
        self.put("201/stat", stat_line(201, "bwrap", ppid=g.pid))
        self.put("300/stat", stat_line(300, "other", ppid=1))
        self.put("not-a-pid/stat", "x")
        with mock.patch.object(watchdog.os, "kill") as kill:
            g.trip("проверка")
        self.assertEqual(sorted(c.args[0] for c in kill.call_args_list), [200, 201])
        self.assertEqual(self.exits, [watchdog.EXIT_CODE])

    def test_children_untouched_by_default(self):
        g = self.make()
        self.put("200/stat", stat_line(200, "systemd-run", ppid=g.pid))
        with mock.patch.object(watchdog.os, "kill") as kill:
            g.trip("проверка")
        kill.assert_not_called()


class GuardHot(Tmp):
    """Поток вроде 258272: сам по себе занимает ядро, а главный цикл жив."""

    def setUp(self):
        super().setUp()
        self.clock, self.exits = Clock(), []
        self.g = Guard("cinema", stall=45.0, hot_time=60.0, beat=5.0, clock=self.clock, exit_fn=self.exits.append,
                       runtime=self.runtime, state=self.state, proc=str(self.proc))
        self.g.hz = 100
        self.ticks = {self.g.pid: 0, 4001: 0, 4002: 0}
        self.comm = {self.g.pid: "python3", 4001: "python3", 4002: "cinema-img_0"}

    def advance(self, rates, sec=5.0):
        """rates: tid → доля ядра за шаг."""
        self.clock.t += sec
        self.g.tick_at = self.clock.t
        for tid, r in rates.items():
            self.ticks[tid] += int(r * sec * 100)
        for tid, t in self.ticks.items():
            self.put(f"self/task/{tid}/stat", stat_line(tid, self.comm[tid], "R", t))
        self.g.check()

    def test_busy_thread_trips_after_hot_time(self):
        for _ in range(8):
            self.advance({self.g.pid: 1.0, 4001: 0.99, 4002: 0.05})
        self.assertEqual(self.exits, [])        # 35 с горячего: рано
        for _ in range(8):
            self.advance({self.g.pid: 1.0, 4001: 0.99, 4002: 0.05})
        self.assertEqual(self.exits, [watchdog.EXIT_CODE])
        self.assertIn("поток 4001", (self.state / "watchdog.log").read_text(encoding="utf-8"))

    def test_main_thread_alone_busy_is_not_hot(self):
        for _ in range(40):
            self.advance({self.g.pid: 1.0, 4001: 0.0, 4002: 0.0})
        self.assertEqual(self.exits, [])

    def test_pause_resets_countdown(self):
        for _ in range(8):
            self.advance({4001: 0.99})
        self.advance({4001: 0.1})               # поток отпустил ядро — отсчёт заново
        for _ in range(8):
            self.advance({4001: 0.99})
        self.assertEqual(self.exits, [])

    def test_ignored_names(self):
        self.g.hot_ignore = ("cinema-img",)
        for _ in range(30):
            self.advance({4002: 1.0})
        self.assertEqual(self.exits, [])

    def test_thread_exit_forgets_it(self):
        for _ in range(6):
            self.advance({4001: 0.99})
        self.assertIn(4001, self.g.hot_since)
        (self.proc / "self" / "task" / "4001" / "stat").unlink()
        self.advance({})
        self.assertNotIn(4001, self.g.hot_since)


class SupervisorTests(Tmp):
    def setUp(self):
        super().setUp()
        self.clock, self.killed = Clock(), []
        self.runtime.mkdir()
        self.sup = Supervisor(self.runtime, me=1, stale=90.0, clock=self.clock, proc=str(self.proc), state=self.state,
                              kill=lambda pid, sig: self.killed.append((pid, sig)))

    def alive(self, pid, state="S", cmd="/usr/bin/python3\0-m\0slimhub.cinema\0"):
        self.put(f"{pid}/stat", stat_line(pid, "python3", state))
        self.put(f"{pid}/cmdline", cmd)

    def beat(self, name, pid, n):
        (self.runtime / f"{name}.{pid}").write_text(f"{pid} {n}\n")

    def test_live_beat_is_left_alone(self):
        self.alive(10)
        for n in range(100):
            self.beat("cinema", 10, n)
            self.clock.t += 5
            self.assertEqual(self.sup.scan(), [])
        self.assertEqual(self.killed, [])

    def test_frozen_beat_is_killed_after_stale(self):
        self.alive(10)
        self.beat("cinema", 10, 1)
        self.sup.scan()
        self.clock.t += 60
        self.assertEqual(self.sup.scan(), [])
        self.clock.t += 40
        self.assertEqual(self.sup.scan(), [10])
        self.assertEqual([k[0] for k in self.killed], [10])
        self.assertFalse((self.runtime / "cinema.10").exists())
        self.assertIn("убит снаружи", (self.state / "watchdog.log").read_text(encoding="utf-8"))

    def test_dead_process_file_is_removed(self):
        self.beat("photos", 11, 1)
        self.assertEqual(self.sup.scan(), [])
        self.assertFalse((self.runtime / "photos.11").exists())

    def test_foreign_process_with_reused_pid_is_not_killed(self):
        self.alive(12, cmd="/usr/bin/firefox\0")
        self.beat("photos", 12, 1)
        self.sup.scan()
        self.clock.t += 500
        self.assertEqual(self.sup.scan(), [])
        self.assertEqual(self.killed, [])
        self.assertFalse((self.runtime / "photos.12").exists())

    def test_stopped_process_is_not_killed(self):
        self.alive(13, state="T")           # остановлен сигналом: не зависание
        self.beat("webapp", 13, 1)
        self.sup.scan()
        self.clock.t += 500
        self.assertEqual(self.sup.scan(), [])
        self.assertEqual(self.killed, [])

    def test_zombie_is_forgotten(self):
        self.alive(14, state="Z")
        self.beat("webapp", 14, 1)
        self.sup.scan()
        self.assertFalse((self.runtime / "webapp.14").exists())

    def test_own_file_and_tmp_ignored(self):
        self.alive(1)
        self.beat("launcher", 1, 1)
        (self.runtime / "launcher.1.tmp").write_text("x")
        self.sup.scan()
        self.clock.t += 500
        self.assertEqual(self.sup.scan(), [])
        self.assertEqual(self.killed, [])

    def test_wall_clock_jump_does_not_matter(self):
        """Часы системы переводят вперёд (sysclock.py): mtime файла устаревает, но пульс идёт — трогать нельзя."""
        self.alive(10)
        for n in range(5):
            self.beat("cinema", 10, n)
            os.utime(self.runtime / "cinema.10", (1, 1))        # «mtime» 1970 года
            self.clock.t += 5
            self.assertEqual(self.sup.scan(), [])
        self.assertEqual(self.killed, [])


class PageGuardTests(unittest.TestCase):
    def setUp(self):
        self.clock, self.sent, self.kills, self.giveups = Clock(), [], [], []
        self.loading = self.dialog = False
        self.pg = PageGuard("Кино", self.sent.append, lambda: self.kills.append(self.clock.t),
                            self.giveups.append, wait=20.0, limit=3, per=600.0, busy=lambda: self.loading,
                            asking=lambda: self.dialog, clock=self.clock)

    def tick(self, sec=15.0):
        self.clock.t += sec
        self.pg.tick()

    def test_answering_page_is_never_killed(self):
        for _ in range(50):
            self.tick()
            self.assertEqual(len(self.sent), 1)
            self.sent.pop()()           # страница ответила сразу
        self.assertEqual(self.kills, [])

    def test_silent_page_is_killed_after_wait(self):
        self.tick()                      # отправлено
        self.tick(10)                    # ждём: 10 с < 20
        self.assertEqual(self.kills, [])
        self.tick(15)                    # 25 с без ответа
        self.assertEqual(len(self.kills), 1)
        self.assertEqual(len(self.sent), 1)         # повторный вызов не накапливается

    def test_open_dialog_is_not_a_hang(self):
        """confirm() держит JavaScript страницы, пока человек думает. Закрыл окно, а страница молчит — это уже зависание."""
        self.tick()
        self.dialog = True
        for _ in range(40):
            self.tick()
        self.assertEqual((self.kills, len(self.sent)), ([], 1))
        self.dialog = False
        self.tick(15)
        self.assertEqual(self.kills, [])
        self.tick(15)
        self.assertEqual(len(self.kills), 1)

    def test_loading_page_is_not_pinged_until_load_max(self):
        self.loading = True
        for _ in range(12):
            self.tick()
        self.assertEqual(self.sent, [])
        self.tick()
        self.assertEqual(len(self.sent), 1)         # грузится больше LOAD_MAX (180 с) — проверяем и её

    def test_crash_loop_gives_up_whole_process(self):
        for _ in range(3):
            self.tick()
            self.tick(25)
        self.assertEqual(len(self.kills), 3)
        self.assertEqual(self.giveups, [])
        self.tick()
        self.tick(25)                    # четвёртый раз за 10 минут
        self.assertEqual(len(self.kills), 3)
        self.assertEqual(len(self.giveups), 1)

    def test_old_kills_are_forgotten(self):
        for _ in range(3):
            self.tick()
            self.tick(25)
        self.clock.t += 700
        self.tick()
        self.tick(25)
        self.assertEqual(len(self.kills), 4)
        self.assertEqual(self.giveups, [])


@unittest.skipUnless(hasattr(socket, "AF_UNIX") and sys.platform != "win32", "нужны сокеты AF_UNIX")
class SdNotify(Tmp):
    def listen(self):
        path = self.tmp / "notify.sock"
        s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        s.bind(str(path))
        s.settimeout(2)
        self.addCleanup(s.close)
        return s, str(path)

    def test_sends_watchdog(self):
        s, path = self.listen()
        env = {"NOTIFY_SOCKET": path, "WATCHDOG_USEC": "120000000"}
        self.assertTrue(watchdog.sd_notify("WATCHDOG=1", env))
        self.assertEqual(s.recv(100), b"WATCHDOG=1")

    def test_foreign_watchdog_pid_ignored(self):
        """Переменные унаследованы дочерней программой от лаунчера: она не должна «кормить» его сторожа."""
        s, path = self.listen()
        env = {"NOTIFY_SOCKET": path, "WATCHDOG_USEC": "1", "WATCHDOG_PID": str(os.getpid() + 1)}
        self.assertFalse(watchdog.sd_notify("WATCHDOG=1", env))

    def test_no_watchdog_configured(self):
        s, path = self.listen()
        self.assertFalse(watchdog.sd_notify("WATCHDOG=1", {"NOTIFY_SOCKET": path}))

    def test_not_under_systemd(self):
        self.assertFalse(watchdog.sd_notify("WATCHDOG=1", {}))
        self.assertFalse(watchdog.sd_notify("WATCHDOG=1", {"NOTIFY_SOCKET": "relative"}))


class StartTests(Tmp):
    def setUp(self):
        super().setUp()
        self.started = []
        env = {"XDG_RUNTIME_DIR": str(self.tmp), "XDG_STATE_HOME": str(self.tmp / "st")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(setattr, watchdog, "_current", watchdog._current)
        for patch in (mock.patch.object(Guard, "attach_glib"), mock.patch.object(Guard, "start", lambda self: self)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_enabled(self):
        g = watchdog.start("cinema")
        self.assertEqual(g.stall, watchdog.STALL)
        self.assertEqual(g.hot_time, watchdog.HOT_TIME)
        self.assertIs(watchdog.current(), g)
        g.close()

    def test_disabled_by_argument_keeps_only_pulse(self):
        g = watchdog.start("cinema", enabled=False, systemd=True)
        self.assertIsNone(g.stall)
        self.assertIsNone(g.hot_time)
        self.assertTrue(g.systemd)
        g.close()

    def test_disabled_by_env(self):
        with mock.patch.dict(os.environ, {"SLIMHUB_WATCHDOG": "0"}):
            g = watchdog.start("cinema")
        self.assertIsNone(g.stall)
        g.close()

    def test_stall_from_env_has_floor(self):
        with mock.patch.dict(os.environ, {"SLIMHUB_WATCHDOG_STALL": "3"}):
            self.assertEqual(watchdog.start("a").stall, 10.0)
        with mock.patch.dict(os.environ, {"SLIMHUB_WATCHDOG_STALL": "90"}):
            self.assertEqual(watchdog.start("b").stall, 90.0)
        with mock.patch.dict(os.environ, {"SLIMHUB_WATCHDOG_STALL": "мусор"}):
            self.assertEqual(watchdog.start("c").stall, watchdog.STALL)

    def test_no_glib_turns_checks_off(self):
        with mock.patch.object(Guard, "attach_glib", side_effect=ImportError("нет gi")):
            g = watchdog.start("cinema", systemd=True)
        self.assertIsNone(g.stall)
        self.assertIsNone(g.hot_time)

    def test_page_guard_none_when_off(self):
        watchdog.start("cinema", enabled=False)
        self.assertIsNone(watchdog.page_guard(object(), "Кино"))


if __name__ == "__main__":
    unittest.main()
