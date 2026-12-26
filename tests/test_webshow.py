"""Проверка отрисовки после показа окна (slimhub/webshow.py) — без GTK: gi, часы и таймеры поддельные."""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "slimhub" / "webshow.py"


class GError(Exception):
    message = "оборвано"


class Loop:
    def __init__(self):
        self.now, self.timers = 0.0, []

    def timeout_add(self, ms, fn):
        self.timers.append((self.now + ms / 1000, fn))

    def run(self, until):
        while True:
            due = [t for t in self.timers if t[0] <= until]
            if not due:
                break
            t = min(due, key=lambda x: x[0])
            self.timers.remove(t)
            self.now = max(self.now, t[0])
            if t[1]():
                raise AssertionError("таймер должен быть однократным")
        self.now = until


class View:
    def __init__(self):
        self.loading, self.killed, self.calls, self.mode = True, 0, [], "ok"

    def connect(self, _sig, fn):
        self.on_load = fn

    def is_loading(self):
        return self.loading

    def queue_draw(self):
        pass

    def get_is_web_process_responsive(self):
        return True

    def terminate_web_process(self):
        self.killed += 1

    def call_async_javascript_function(self, *a):
        self.calls.append(a[-2])
        if self.mode != "silent":
            a[-2](self, None)

    def call_async_javascript_function_finish(self, _res):
        if self.mode == "error":
            raise GError()


@pytest.fixture
def env(monkeypatch):
    loop = Loop()
    repo = types.ModuleType("gi.repository")
    repo.Gdk = repo.Gtk = types.SimpleNamespace()
    repo.GLib = types.SimpleNamespace(timeout_add=loop.timeout_add, Error=GError)
    repo.WebKit = types.SimpleNamespace(LoadEvent=types.SimpleNamespace(STARTED="started", FINISHED="finished"))
    gi = types.ModuleType("gi")
    gi.repository = repo
    monkeypatch.setitem(sys.modules, "gi", gi)
    monkeypatch.setitem(sys.modules, "gi.repository", repo)
    spec = importlib.util.spec_from_file_location("webshow_under_test", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.time = types.SimpleNamespace(monotonic=lambda: loop.now + 100)
    view, win = View(), types.SimpleNamespace(is_active=lambda: True)
    return loop, view, win, mod.ShowWatch(view, win, "Тест")


def test_first_start_is_not_restarted(env):
    """Окно показано, пока страница грузится: проверка ждёт загрузки, исправная страница не перезапускается."""
    loop, view, _win, w = env
    w.shown()
    loop.run(3)
    assert not view.calls
    view.loading = False
    loop.run(30)
    assert len(view.calls) == 1 and view.killed == 0


def test_dead_page_is_restarted(env):
    loop, view, _win, w = env
    view.loading, view.mode = False, "silent"
    w.shown()
    loop.run(5.9)
    assert view.killed == 0
    loop.run(6.1)
    assert view.killed == 1


def test_aborted_calls_do_not_extend_the_wait(env):
    loop, view, _win, w = env
    view.loading, view.mode = False, "error"
    w.shown()
    loop.run(7)
    assert view.killed == 1


def test_reload_during_check_starts_over(env):
    """Страница перезагрузилась во время проверки (сменили язык): ответа от прежней не будет — это не зависание."""
    loop, view, _win, w = env
    view.loading, view.mode = False, "silent"
    w.shown()
    loop.run(3)
    view.on_load(view, "started")
    view.mode = "ok"
    loop.run(30)
    assert view.killed == 0


def test_hidden_window_is_left_alone(env):
    loop, view, win, w = env
    view.loading, view.mode = False, "silent"
    w.shown()
    win.is_active = lambda: False
    loop.run(30)
    assert view.killed == 0
