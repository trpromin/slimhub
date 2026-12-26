"""Окно входа в аккаунт Google для YouTube (запускает лаунчер: ytlogin.Login, меню шестерёнки YouTube).

    python3 -m slimhub.voice.ytbrowser

Слева — страница входа Google в WebKit (как окна-киоски Slimhub: пульт ходит по полям и кнопкам, работает экранная
клавиатура), справа — QR-код: телефон становится клавиатурой (slimhub/phonepage.py, режим keep). Текст с телефона
вставляется в выбранное поле страницы, по желанию — с нажатием «Далее». Шаги входа человек проходит сам, глядя на
экран: Google видит обычный вход в браузере, пароль нигде не сохраняется.

Раз в 2 секунды окно смотрит cookies своего профиля; появилась сессия YouTube — проверяет вход (ytlogin.account_name),
сохраняет cookies YouTube и Google для yt-dlp, пишет итог (ytlogin.result_file) и закрывается. «Назад» — отмена.
"""
from __future__ import annotations

import html
import json
import logging
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from slimhub import APP_ID, i18n, phonepage  # noqa: E402
from slimhub.cinema import themes  # noqa: E402
from slimhub.config import cache_dir, load_settings  # noqa: E402
from slimhub.imfix import prepare_text_input  # noqa: E402
from slimhub.webapp import GDK_TO_WEB, NAV_JS, back_keys  # noqa: E402

from . import ytlogin  # noqa: E402

log = logging.getLogger("slimhub.voice.ytbrowser")

LOGIN_URL = ("https://accounts.google.com/ServiceLogin?service=youtube&uilel=3&passive=true&continue="
             "https%3A%2F%2Fwww.youtube.com%2Fsignin%3Faction_handle_signin%3Dtrue%26app%3Ddesktop%26next%3D"
             "https%253A%252F%252Fwww.youtube.com%252F")
WEB = Path(__file__).resolve().parents[1] / "web"
POLL_S = 2
ZOOM = 1.4
SIDE_W = 470

# Текст с телефона → выбранное поле страницы. insertText даёт настоящие события ввода, как набор с клавиатуры.
# «Далее»: кнопки шагов входа Google, иначе отправка формы.
TYPE_JS = r"""
(function (text, enter) {
  const vis = el => el && el.offsetParent !== null && !el.disabled;
  let el = document.activeElement;
  if (!el || !el.matches('input:not([type=hidden]):not([type=checkbox]):not([type=radio]),textarea,[contenteditable=true]') || !vis(el))
    el = [...document.querySelectorAll('input[type=email],input[type=password],input[type=tel],input[type=text],input:not([type])')].find(vis);
  if (!el) return 'nofield';
  if (text) {
    el.focus();
    if (!document.execCommand('insertText', false, text)) {
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
      set.call(el, (el.value || '') + text);
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }
  }
  if (enter) {
    const next = [...document.querySelectorAll('#identifierNext button,#passwordNext button,#identifierNext,#passwordNext,#totpNext button')].find(vis);
    if (next) next.click();
    else if (el.form && el.form.requestSubmit) el.form.requestSubmit();
    else el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
  }
  return 'ok';
})(%s, %s)
"""


def side_html(url: str, address: str, t) -> str:
    """Панель справа: подпись, шаги, карточка с QR (вид — общий экран «данные с телефона», web/qrlogin.css)."""
    e = html.escape
    read = lambda p: (WEB / p).read_text(encoding="utf-8")      # noqa: E731
    steps = "".join(f"<li><span>{e(s)}</span></li>" for s in (t("ytlogin.step1"), t("ytlogin.step2"), t("ytlogin.step3")))
    keys = (f'<span><kbd>OK</kbd>{e(t("ytlogin.key_ok"))}</span><span><kbd>Back</kbd>{e(t("ytlogin.key_back"))}</span>')
    return f"""<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="fonts/fonts.css"><style>{read("qrlogin.css")}
html,body{{margin:0;height:100%;background:#0A0B0F;color:#E6EDF3;font:16px Inter,system-ui,sans-serif;overflow:hidden}}
body{{display:flex;flex-direction:column;box-sizing:border-box;border-left:1px solid rgba(255,255,255,.08)}}
.side{{flex:1;min-height:0;display:flex;flex-direction:column;gap:16px;padding:34px 32px 0}}
.side .qrl-t{{font-size:30px}} .side .qrl-steps li{{font-size:15px}} .side .qrl-c{{width:100%;align-self:center;padding:16px}}
.side .qrl-pic,.side .qrl-box{{width:190px;height:190px}} .qrw-foot{{flex:none}}
.qrw-foot{{padding:0 32px}}</style></head><body>
<div class="side"><span class="qrl-cap">YouTube</span><span class="qrl-t">{e(t("ytlogin.title"))}</span>
<ol class="qrl-steps">{steps}</ol>
<div class="qrl-c"><div class="qrl-pic" id="pic"></div><span class="qrl-addr">{e(address)}</span>
<span class="qrl-st" role="status"><span class="qrl-spin" id="spin" aria-hidden="true"></span><span id="st">{e(t("ytlogin.wait") if url else t("ytlogin.noqr"))}</span></span></div>
<span class="qrl-note">{e(t("ytlogin.note"))}</span></div>
<div class="qrw-foot">{keys}</div>
<script>{read("vendor/qrcode.js")}</script><script>{read("qrlogin.js")}</script>
<script>
const url = {json.dumps(url)};
if (url) document.getElementById('pic').innerHTML = '<div class="qrl-box">' + window.SlimhubQr.svg(url, 'QR') + '</div>';
window.setStatus = (text, done) => {{ document.getElementById('st').textContent = text; document.getElementById('spin').hidden = !!done; }};
</script></body></html>"""


class LoginWindow(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID + ".ytlogin", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.page: phonepage.PhonePage | None = None
        self.busy = False
        self.finished = False

    def t(self, key: str, **kw) -> str:
        return i18n.t(key, **kw)

    def do_activate(self):
        prof = ytlogin.profile_dir()
        prof.mkdir(parents=True, exist_ok=True)
        session = WebKit.NetworkSession.new(str(prof), str(cache_dir() / "youtube-login"))
        self.cookies = session.get_cookie_manager()
        self.cookies.set_persistent_storage(str(prof / "cookies.sqlite"), WebKit.CookiePersistentStorage.SQLITE)
        self.cookies.set_accept_policy(WebKit.CookieAcceptPolicy.ALWAYS)
        view = WebKit.WebView(network_session=session)
        view.set_zoom_level(ZOOM)
        settings = load_settings() or {}
        ucm = view.get_user_content_manager()
        ucm.register_script_message_handler("slimhub", None)      # kiosknav.js шлёт сюда удержание OK — здесь не нужно
        ucm.add_script(WebKit.UserScript.new(NAV_JS.read_text(encoding="utf-8"), WebKit.UserContentInjectedFrames.TOP_FRAME,
                                             WebKit.UserScriptInjectionTime.END, None, None))
        acc = themes.get(settings.get("theme"))["acc"]
        ucm.add_style_sheet(WebKit.UserStyleSheet.new(
            f"a:focus,button:focus,input:focus,select:focus,textarea:focus,[tabindex]:focus,[role=button]:focus"
            f"{{outline:3px solid {acc}!important;outline-offset:2px!important}}",
            WebKit.UserContentInjectedFrames.ALL_FRAMES, WebKit.UserStyleLevel.USER, None, None))
        view.set_hexpand(True)
        self.view = view

        url, address = "", ""
        try:
            self.page = phonepage.PhonePage(
                self.t("phone.yt.title"), self.t("phone.yt.sub"),
                [{"name": "text", "label": self.t("phone.f.text"), "hint": self.t("phone.h.text"), "optional": True},
                 {"name": "enter", "label": self.t("phone.f.enter"), "type": "checkbox", "value": "1", "optional": True}],
                self.on_phone, submit=self.t("phone.yt.send"), done=self.t("phone.yt.sent"), note=self.t("phone.yt.note"),
                ttl=60 * 60, keep=True)
            url, address = self.page.start(), self.page.address
        except OSError as e:
            log.warning("страница для телефона не открылась: %s", e)
            self.page = None
        side = WebKit.WebView()
        side.set_size_request(SIDE_W, -1)
        rgba = Gdk.RGBA()
        rgba.parse("#0A0B0F")
        side.set_background_color(rgba)
        side.load_html(side_html(url, address, self.t), WEB.as_uri() + "/")     # шрифты проекта: web/fonts
        side.set_can_focus(False)
        self.side = side

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        box.append(view)
        box.append(side)
        win = Gtk.ApplicationWindow(application=self, title=self.t("ytlogin.title"))
        prepare_text_input(win)     # экранная клавиатура slimhub-osk
        win.set_default_size(1280, 720)
        win.set_child(box)
        self.back = back_keys(settings)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        win.add_controller(keys)
        win.connect("close-request", lambda *_: self.cancel() or False)
        win.fullscreen()
        self.win = win
        view.load_uri(LOGIN_URL)
        win.present()
        view.grab_focus()
        GLib.timeout_add_seconds(POLL_S, self.check)

    # ---------- телефон ----------
    def on_phone(self, values: dict) -> str:
        """Поток страницы телефона: текст → поле на экране (в главном цикле)."""
        GLib.idle_add(self.type_text, values.get("text") or "", values.get("enter") == "1")
        return self.t("phone.yt.sent")

    def type_text(self, text: str, enter: bool):
        self.view.evaluate_javascript(TYPE_JS % (json.dumps(text), json.dumps(enter)), -1, None, None, None, None, None)
        return False

    # ---------- клавиши ----------
    def on_key(self, _ctrl, keyval, _keycode, _state):
        name = Gdk.keyval_name(keyval) or ""
        if GDK_TO_WEB.get(name, name) in self.back:
            self.cancel()
            return True
        return False

    # ---------- вход ----------
    def check(self):
        if self.finished:
            return False
        if not self.busy:
            self.cookies.get_all_cookies(None, self.on_cookies)
        return True

    def on_cookies(self, cm, res):
        try:
            got = cm.get_all_cookies_finish(res)
        except GLib.Error as e:
            log.info("cookies не прочитаны: %s", e.message)
            return
        rows = []
        for c in got or []:
            dom = c.get_domain() or ""
            exp = c.get_expires()
            rows.append((dom, "TRUE" if dom.startswith(".") else "FALSE", c.get_path() or "/",
                         "TRUE" if c.get_secure() else "FALSE", str(int(exp.to_unix())) if exp else "0",
                         c.get_name() or "", c.get_value() or ""))
        if self.busy or self.finished or not ytlogin.signed_in(rows):
            return
        self.busy = True
        cookies = ytlogin.netscape(rows)
        threading.Thread(target=self.verify, args=(cookies,), daemon=True, name="yt-verify").start()

    def verify(self, cookies: str):
        try:
            name = ytlogin.account_name(cookies)
        except ytlogin.CookieError:
            GLib.idle_add(self.not_yet)         # cookies есть, но вход ещё не завершён — смотрим дальше
            return
        except OSError as e:
            log.info("меню аккаунта недоступно (%s): cookies сохраняю без имени", e)
            name = ""
        GLib.idle_add(self.done, cookies, name)

    def not_yet(self):
        self.busy = False
        return False

    def done(self, cookies: str, name: str):
        ytlogin.save(cookies, name)
        ytlogin.write_result("ok", name)
        log.info("вход в YouTube выполнен")
        self.finished = True
        msg = self.t("ytlogin.ok", name=name) if name else self.t("ytlogin.ok_noname")
        self.side.evaluate_javascript(f"window.setStatus({json.dumps(msg)}, true)", -1, None, None, None, None, None)
        if self.page:               # телефон-клавиатура покажет итог (опрос раз в 1,5 с) — окно ждёт чуть дольше
            self.page.finish(True, self.t("phone.yt.ok_title"), self.t("phone.yt.ok", name=name) if name else self.t("phone.yt.ok_noname"))
        GLib.timeout_add(4000 if self.page else 1500, self.close)
        return False

    def cancel(self):
        if not self.finished:
            self.finished = True
            ytlogin.write_result("cancel")
        self.close()

    def close(self):
        if self.page:
            self.page.stop()
            self.page = None
        self.quit()
        return False


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    GLib.set_prgname(APP_ID + ".ytlogin")
    return LoginWindow().run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
