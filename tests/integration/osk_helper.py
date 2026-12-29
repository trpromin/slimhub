"""Помощник для osk-sway.sh: окно с полями ввода, «пульт» и проверка снимка экрана.

  osk_helper.py entry [password]     окно GTK4 с двумя полями, текст поля 1 печатается в stdout
  osk_helper.py webkit               окно WebKitGTK как у лаунчера (imfix.py), поле ввода по Tab
  osk_helper.py gate                 то же с web/inputgate.js: поле заперто, пока не нажат OK
  osk_helper.py keys enter right …   нажать клавиши с кодами evdev, как пульт или клавиатура
  osk_helper.py visible shot.png     0 — клавиатура видна (тёмная полоса внизу экрана), 1 — нет
"""
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

KEYS = {"esc": 1, "bs": 14, "tab": 15, "enter": 28, "up": 103, "down": 108, "left": 105, "right": 106,
        "back": 158, "menu": 127, "a": 30, "b": 48, "q": 16, "1": 2, "space": 57}


def entry(purpose):
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk
    app = Gtk.Application(application_id="io.github.trpromin.slimhub.osktest")

    def act(a):
        w = Gtk.ApplicationWindow(application=a)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        e1, e2 = Gtk.Entry(), Gtk.Entry()
        if purpose == "password":
            e1.set_input_purpose(Gtk.InputPurpose.PASSWORD)
            e1.set_visibility(False)
        e1.connect("changed", lambda x: print("TEXT", x.get_text(), flush=True))
        e1.connect("activate", lambda x: print("ACTIVATE", flush=True))
        box.append(e1)
        box.append(e2)
        w.set_child(box)
        w.present()
        e1.grab_focus()
    app.connect("activate", act)
    app.run([])


def webkit(gate=False):
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gtk, WebKit
    from slimhub.imfix import prepare_text_input
    app = Gtk.Application(application_id="io.github.trpromin.slimhub.osktestwk")

    def act(a):
        w = Gtk.ApplicationWindow(application=a)
        prepare_text_input(w)
        v = WebKit.WebView()
        ucm = v.get_user_content_manager()
        ucm.register_script_message_handler("log", None)
        ucm.connect("script-message-received::log", lambda m, val: print("TEXT", val.to_string(), flush=True))
        script = f"<script>{(REPO / 'slimhub/web/inputgate.js').read_text(encoding='utf-8')}</script>" if gate else ""
        value = " value='ab'" if gate else ""
        v.load_html(f"{script}<body style='background:#123'><input id=i{value} "
                    "oninput=\"webkit.messageHandlers.log.postMessage(this.value)\"></body>", None)
        w.set_child(v)
        w.present()
    app.connect("activate", act)
    app.run([])


def keys(names):
    from slimhub.osk.im import FALLBACK_KEYMAP, ZWP_VIRTUAL_KEYBOARD_MANAGER_V1
    from slimhub.osk.wire import WL_SEAT, Connection, bind, get_globals
    c = Connection()
    reg, g = get_globals(c)
    seat = bind(c, reg, g, WL_SEAT, 1)
    vk = bind(c, reg, g, ZWP_VIRTUAL_KEYBOARD_MANAGER_V1)("create_virtual_keyboard", seat, None)
    data = FALLBACK_KEYMAP.encode() + b"\0"
    with tempfile.TemporaryFile() as f:
        f.write(data)
        f.flush()
        vk("keymap", 1, f.fileno(), len(data))
    c.roundtrip()
    t = 0
    for name in names:
        if name.startswith("sleep"):
            time.sleep(float(name[5:]))
            continue
        k = KEYS[name]
        for state in (1, 0):
            t += 10
            vk("key", t, k, state)
            c.roundtrip()
            time.sleep(0.06 if state else 0.12)
    c.close()


def visible(path):
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    p = GdkPixbuf.Pixbuf.new_from_file(path)
    px, rs, n = p.get_pixels(), p.get_rowstride(), p.get_n_channels()
    y = p.get_height() - p.get_height() // 20
    dark = sum(1 for x in range(0, p.get_width(), 37) if max(px[y * rs + x * n:y * rs + x * n + 3]) < 12)
    return 0 if dark > (p.get_width() // 37) * 0.8 else 1


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "entry":
        entry(sys.argv[2] if len(sys.argv) > 2 else "")
    elif cmd == "webkit":
        webkit()
    elif cmd == "gate":
        webkit(gate=True)
    elif cmd == "keys":
        keys(sys.argv[2:])
    elif cmd == "visible":
        sys.exit(visible(sys.argv[2]))
