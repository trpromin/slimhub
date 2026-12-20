"""Окно WebKit, вернувшееся из фона («Фильмотека», «Фотографии»): без белого экрана и без зависшей страницы.

Почему бывает белый экран. Пока окно скрыто (скрытый старт «Улучшения быстродействия») или стоит на другом рабочем
столе (sway ставит ему состояние suspended), WebKitGTK считает страницу невидимой и не рисует её. При показе окна
страница должна заново отрисовать кадр; пока его нет, виден фон самого окна GTK — в светлой теме Adwaita он белый.
Если отрисовка после долгого фона так и не возобновилась, белый экран остаётся до перезапуска приложения.

Что здесь сделано:
  dark_background() — фон окон GTK тёмный, как у страниц: короткая пауза до первого кадра не мигает белым;
  ShowWatch.shown()  — после каждого показа окна страница должна отрисовать кадр (requestAnimationFrame) за WAIT
                       секунд. Не отрисовала, а окно всё ещё на экране, — процесс WebKit перезапускается, приложение
                       перезагружает страницу (обработчик web-process-terminated).
"""
from __future__ import annotations

import logging
import time

from gi.repository import Gdk, GLib, Gtk

log = logging.getLogger(__name__)

BG = "#0B0F14"
WAIT = 6.0          # с: столько ждём кадра после показа окна
SLOW = 1.0          # с: кадр позже — пишем в журнал (для разбора жалоб на долгое открытие)
PING = "return await new Promise(r => requestAnimationFrame(() => r(1)));"

_css = None


def dark_background(color: str = BG) -> None:
    """Тёмный фон всех окон GTK приложения (вызывать после старта GTK, в do_activate/do_startup)."""
    global _css
    disp = Gdk.Display.get_default()
    if _css is not None or disp is None:
        return
    data = f"window, window.background {{ background-color: {color}; }}"
    css = Gtk.CssProvider()
    try:
        css.load_from_string(data)          # GTK 4.12+
    except AttributeError:
        css.load_from_data(data, -1)
    Gtk.StyleContext.add_provider_for_display(disp, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _css = css


class ShowWatch:
    """Проверка отрисовки страницы после показа окна. on_dead() — когда страница не ответила (по умолчанию —
    перезапуск процесса WebKit, дальше срабатывает web-process-terminated приложения)."""

    def __init__(self, view, window, name: str, wait: float = WAIT):
        self.view, self.window, self.name, self.wait = view, window, name, wait
        self.gen = 0
        self.last = 0.0

    def shown(self) -> None:
        if self.view is None:
            return
        now = time.monotonic()
        if now - self.last < 1.0:       # activate и notify::is-active приходят вместе — проверяем один раз
            return
        self.last = now
        self.gen += 1
        gen, t0, state = self.gen, now, {"ok": False}
        self.view.queue_draw()

        def done(view, res, _data=None):
            try:
                view.call_async_javascript_function_finish(res)
            except GLib.Error as e:
                log.debug("%s: проверка отрисовки: %s", self.name, e.message)
                return      # страница перезагружается или процесс упал — этим займётся web-process-terminated
            state["ok"] = True
            dt = time.monotonic() - t0
            if dt > SLOW:
                log.info("%s: первый кадр после показа окна через %.1f с", self.name, dt)

        def check():
            if state["ok"] or gen != self.gen:
                return False
            if not self.window.is_active():
                return False        # окно уже ушло с экрана: проверим при следующем показе
            log.warning("%s: страница не отрисовалась за %.0f с после показа окна (процесс WebKit %s) — перезапуск",
                        self.name, self.wait, "отвечает" if self.view.get_is_web_process_responsive() else "завис")
            self.view.terminate_web_process()
            return False

        try:
            self.view.call_async_javascript_function(PING, -1, None, None, None, None, done, None)
        except (TypeError, AttributeError) as e:   # старый WebKit без этого вызова: только тёмный фон
            log.debug("%s: проверка отрисовки недоступна: %s", self.name, e)
            return
        GLib.timeout_add(int(self.wait * 1000), check)
