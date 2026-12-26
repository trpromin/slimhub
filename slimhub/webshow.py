"""Окно WebKit, вернувшееся из фона («Фильмотека», «Фотографии»): без белого экрана и без зависшей страницы.

Почему бывает белый экран. Пока окно скрыто (скрытый старт «Улучшения быстродействия») или стоит на другом рабочем
столе (sway ставит ему состояние suspended), WebKitGTK считает страницу невидимой и не рисует её. При показе окна
страница должна заново отрисовать кадр; пока его нет, виден фон самого окна GTK — в светлой теме Adwaita он белый.
Если отрисовка после долгого фона так и не возобновилась, белый экран остаётся до перезапуска приложения.

Что здесь сделано:
  dark_background() — фон окон GTK тёмный, как у страниц: короткая пауза до первого кадра не мигает белым;
  ShowWatch.shown()  — после каждого показа окна страница должна отрисовать кадр (requestAnimationFrame) за WAIT
                       секунд после загрузки. Не отрисовала, а окно всё ещё на экране, — процесс WebKit перезапускается, приложение
                       перезагружает страницу (обработчик web-process-terminated).
"""
from __future__ import annotations

import logging
import time

from gi.repository import Gdk, GLib, Gtk, WebKit

log = logging.getLogger(__name__)

BG = "#0B0F14"
WAIT = 6.0          # с: столько ждём кадра после показа окна
SLOW = 1.0          # с: кадр позже — пишем в журнал (для разбора жалоб на долгое открытие)
RETRY = 250         # мс: страница ещё грузится — проверяем снова
GIVE_UP = 60.0      # с: дольше не ждём загрузки, дальше за страницей следит PageGuard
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
    """Проверка отрисовки страницы после показа окна. Страница не ответила — перезапуск процесса WebKit, дальше
    срабатывает web-process-terminated приложения.

    Отсчёт WAIT идёт только для загруженной страницы. Проверка, отправленная во время загрузки, попадает в прежний
    документ и пропадает вместе с ним; раньше это принималось за зависание, и при каждом первом запуске исправная
    страница через 6 с перезагружалась — экран загрузки появлялся второй раз. Вставшую загрузку ловит PageGuard."""

    def __init__(self, view, window, name: str, wait: float = WAIT):
        self.view, self.window, self.name, self.wait = view, window, name, wait
        self.gen = 0
        self.loads = 0          # загрузок страницы: сменилась во время проверки — проверка недействительна
        self.last = 0.0
        view.connect("load-changed", self._on_load)

    def _on_load(self, _view, event) -> None:
        if event == WebKit.LoadEvent.STARTED:
            self.loads += 1

    def shown(self) -> None:
        if self.view is None:
            return
        now = time.monotonic()
        if now - self.last < 1.0:       # activate и notify::is-active приходят вместе — проверяем один раз
            return
        self.last = now
        self.gen += 1
        self.view.queue_draw()
        self._probe(self.gen, now + GIVE_UP)

    def _dead(self) -> None:
        log.warning("%s: страница не отрисовалась за %.0f с после показа окна (процесс WebKit %s) — перезапуск",
                    self.name, self.wait, "отвечает" if self.view.get_is_web_process_responsive() else "завис")
        self.view.terminate_web_process()

    def _again(self, gen: int, until: float, start=None) -> None:
        """Повторить проверку чуть позже: страница ещё грузится или перезагружается."""
        if gen == self.gen and time.monotonic() < until:
            GLib.timeout_add(RETRY, lambda: (self._probe(gen, until, start), False)[1])

    def _probe(self, gen: int, until: float, start=None) -> None:
        """start — (номер загрузки, начало отсчёта) прерванной проверки: WebKit может сам оборвать вызов, на который страница
        не отвечает (сборка мусора JavaScript); повтор продолжает тот же отсчёт WAIT, если страница не перезагружалась."""
        if gen != self.gen or not self.window.is_active():
            return              # окно ушло с экрана: проверим при следующем показе
        if self.view.is_loading():
            return self._again(gen, until)
        loads, state = self.loads, {"done": False}
        t0 = start[1] if start and start[0] == loads else time.monotonic()

        def done(view, res, _data=None):
            late = state["done"]
            state["done"] = True
            try:
                view.call_async_javascript_function_finish(res)
            except GLib.Error as e:
                log.debug("%s: проверка отрисовки: %s", self.name, e.message)
                if late:
                    return
                if loads == self.loads and time.monotonic() - t0 >= self.wait and gen == self.gen and self.window.is_active():
                    self._dead()
                else:
                    self._again(gen, until, (loads, t0))    # вызов оборван, страница перезагружается или процесс упал
                return
            dt = time.monotonic() - t0
            if dt > SLOW:
                log.info("%s: первый кадр после показа окна через %.1f с", self.name, dt)

        def check():
            if state["done"] or gen != self.gen or not self.window.is_active():
                return False
            state["done"] = True
            if loads != self.loads or self.view.is_loading():
                self._again(gen, until)         # за это время началась новая загрузка: ответа от прежней страницы не будет
                return False
            self._dead()
            return False

        try:
            self.view.call_async_javascript_function(PING, -1, None, None, None, None, done, None)
        except (TypeError, AttributeError) as e:   # старый WebKit без этого вызова: только тёмный фон
            log.debug("%s: проверка отрисовки недоступна: %s", self.name, e)
            return
        GLib.timeout_add(max(1, int((self.wait - (time.monotonic() - t0)) * 1000)), check)
