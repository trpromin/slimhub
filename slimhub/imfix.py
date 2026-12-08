"""Экранная клавиатура в окнах GTK4 + WebKit (лаунчер, встроенное окно киоска).

sway сообщает программе «фокус клавиатуры у тебя» (text-input-v3 enter) только при смене фокуса.
WebKitGTK создаёт объект text-input лениво — при первом фокусе в поле ввода, когда окно уже давно
в фокусе. Такой объект enter не получает, и экранная клавиатура (slimhub-osk) не узнаёт о поле,
пока окно не потеряет и не получит фокус снова (проверено на sway 1.9; в sway master так же).

Обход: создать text-input заранее, при realize окна, до того как sway даст ему фокус. Для этого
временный контекст метода ввода получает focus_in, затем ждём ответа сервера (Display.sync —
GTK создаёт text-input по событию реестра) и снимаем фокус. Без sync focus_out ничего не сбрасывает,
и GTK включил бы ввод сразу при входе фокуса — клавиатура появилась бы на главном экране.
"""
from __future__ import annotations

import logging

from gi.repository import Gtk

log = logging.getLogger(__name__)


def prepare_text_input(win: Gtk.Window) -> None:
    def on_realize(w):
        try:
            im = Gtk.IMMulticontext()
            im.set_client_widget(w)
            im.focus_in()
            w.get_display().sync()
            im.focus_out()
            im.set_client_widget(None)
        except Exception as e:  # не критично: без этого клавиатура появится после первой смены фокуса
            log.debug("text-input заранее не создан: %s", e)

    win.connect_after("realize", on_realize)
