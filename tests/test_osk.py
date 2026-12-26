"""Экранная клавиатура: протокол Wayland, раскладки, логика показа. Запуск: python3 -m unittest discover -s tests

Окно GTK3 здесь не создаётся. Проверка в настоящем sway без экрана: tests/integration/osk-sway.sh.
"""
import os
import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub.osk import icons, layouts, policy, wire  # noqa: E402
from slimhub.osk.im import FieldState, InputMethod, Listener  # noqa: E402


class TestWire(unittest.TestCase):
    def test_encode_decode_roundtrip(self):
        data, fds = wire.encode_args("iusfa", (-5, 7, "привет", 1.5, b"\x01\x02\x03"))
        self.assertEqual(fds, [])
        self.assertEqual(len(data) % 4, 0)
        self.assertEqual(wire.decode_args("iusfa", data, []), [-5, 7, "привет", 1.5, b"\x01\x02\x03"])

    def test_string_padding_and_null(self):
        data, _ = wire.encode_args("s", ("abc",))   # 3 байта + NUL = 4, без добивки
        self.assertEqual(data, struct.pack("=I", 4) + b"abc\0")
        data, _ = wire.encode_args("s", (None,))
        self.assertEqual(wire.decode_args("s", data, []), [None])

    def test_bind_new_id(self):
        data, _ = wire.encode_args("uN", (3, ("wl_seat", 1, 5)))
        name, = struct.unpack_from("=I", data, 0)
        self.assertEqual(name, 3)
        self.assertEqual(data[-8:], struct.pack("=II", 1, 5))

    def test_message_header(self):
        msg = wire.encode_message(4, 2, b"\0" * 8)
        self.assertEqual(struct.unpack_from("=II", msg), (4, (16 << 16) | 2))

    def test_fd_and_events_over_socket(self):
        """Событие с дескриптором файла (как keymap) приходит обработчику, дескриптор читается."""
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        conn = wire.Connection(sock=a)
        iface = wire.Interface("t", 1, events=(("keymap", "uhu"),))
        obj = wire.Proxy(conn, 7, iface)
        conn.objects[7] = obj
        got = []

        def on_keymap(fmt, fd, size):
            os.lseek(fd, 0, 0)
            got.append((fmt, os.read(fd, size)))
            os.close(fd)
        obj.on("keymap", on_keymap)
        with tempfile.TemporaryFile() as f:
            f.write(b"xkb!")
            f.flush()
            import array
            payload, _ = wire.encode_args("uu", (1, 4))
            b.sendmsg([wire.encode_message(7, 0, payload)],
                      [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [f.fileno()]))])
        conn.dispatch(block=True)
        self.assertEqual(got, [(1, b"xkb!")])
        conn.close()
        b.close()

    def test_requests_written(self):
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        conn = wire.Connection(sock=a)
        reg = conn.display("get_registry", None)
        self.assertEqual(reg.id, 2)
        raw = b.recv(64)
        self.assertEqual(struct.unpack("=III", raw), (1, (12 << 16) | 1, 2))
        conn.close()
        b.close()


class TestLayouts(unittest.TestCase):
    def test_rows_and_shift(self):
        rows = layouts.build("ru")
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1][0].value, "й")
        self.assertIn("ё", [k.value for k in rows[3]])
        up = layouts.build("de", shift="once")
        self.assertEqual(up[1][0].value, "Q")
        self.assertIn("ß", [k.value for k in up[3]])   # у ß заглавной нет
        lock = layouts.build("en", shift="lock")
        self.assertEqual(lock[3][0].label, "⇪")

    def test_symbols_and_purpose(self):
        sym = layouts.build("en", layer="sym")
        letters = "".join(k.value for r in sym[1:4] for k in r)
        self.assertIn("-", letters)
        self.assertIn(",", letters)
        url = layouts.build("en", purpose="url")
        self.assertIn("/", [k.value for k in url[4]])
        num = layouts.build("en", purpose="number")
        self.assertEqual(len(num), 4)
        self.assertEqual([k.value for k in num[3]][1:4], ["-", "0", "."])
        self.assertEqual(num[3][0].action, "close")
        # нижний ряд: слева «скрыть», «@» только в поле почты
        self.assertEqual(layouts.build("en")[4][0].action, "close")
        self.assertNotIn("@", [k.value for k in layouts.build("en")[4]])
        self.assertIn("@", [k.value for k in layouts.build("en", purpose="email")[4]])
        multi = layouts.build("en", multiline=True)
        self.assertEqual(multi[4][-1].action, "enter")
        self.assertEqual(layouts.build("en")[4][-1].action, "done")

    def test_navigation(self):
        rows = layouts.build("en")
        self.assertEqual(layouts.move(rows, (1, 0), "left"), (1, 0))       # край
        self.assertEqual(layouts.move(rows, (1, 0), "right"), (1, 1))
        self.assertEqual(layouts.move(rows, (0, 0), "up"), (0, 0))
        r, c = layouts.move(rows, (0, 10), "down")                         # ⌫ → вниз к «p»
        self.assertEqual(rows[r][c].value, "p")
        r, c = layouts.move(rows, (3, 3), "down")                          # «c» → пробел
        self.assertEqual(rows[r][c].action, "space")
        self.assertEqual(layouts.clamp(layouts.build("en", layer="sym"), (1, 11)), (1, 9))

    def test_enabled_layouts(self):
        # настройка лаунчера kbLayouts: порядок всегда как в LANGS, неверное значение — из config.json, затем все языки
        self.assertEqual(layouts.enabled(["en", "ru"], ["de"]), ["ru", "en"])
        self.assertEqual(layouts.enabled(["xx"], ["de"]), ["de"])
        self.assertEqual(layouts.enabled(None, ["en", "de"]), ["en", "de"])
        self.assertEqual(layouts.enabled("ru", []), list(layouts.LANGS))
        self.assertEqual(layouts.enabled([], None), list(layouts.LANGS))

    def test_no_lang_key_for_single_layout(self):
        def actions(rows):
            return [k.action for row in rows for k in row]
        self.assertIn("lang", actions(layouts.build("ru")))
        self.assertNotIn("lang", actions(layouts.build("ru", multilang=False)))
        # остальные клавиши нижнего ряда на месте
        self.assertEqual(layouts.build("en", multilang=False)[4][-1].action, "done")

    def test_next_lang(self):
        self.assertEqual(layouts.next_lang("ru", ["ru", "en"]), "en")
        self.assertEqual(layouts.next_lang("en", ["ru", "en"]), "ru")
        self.assertEqual(layouts.next_lang("xx", ["de"]), "de")
        self.assertEqual(layouts.next_lang("ru", ["zz"]), "en")


class TestShiftIcon(unittest.TestCase):
    def test_fits_key_and_wider_than_tall(self):
        for w, h in ((150, 44), (60, 44), (300, 88), (20, 10)):
            for mode in ("off", "once", "lock"):
                x, y, aw, ah = icons.shift_box(w, h, mode)
                bottom = y + ah + (ah * 0.24 if mode == "lock" else 0)
                self.assertTrue(x >= 0 and y >= 0 and x + aw <= w and bottom <= h + 1e-9, (w, h, mode))
                self.assertGreater(aw, ah)          # стрелка шире, чем выше: ради этого её и рисуем


class TestPolicy(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.p = policy.Policy("auto", physical_timeout=60, clock=lambda: self.now[0])
        self.c = policy.Controller(self.p)

    def test_arrows_navigate_keys_and_do_not_hide(self):
        self.assertEqual(self.c.focus_in()["view"], "passive")
        for view, k, d in (("active", policy.KEY_DOWN, "down"), (None, policy.KEY_UP, "up")):
            r = self.c.key(k)
            self.assertEqual((r["view"], r["arrow"], r["forward"]), (view, d, False))
            self.assertEqual(self.c.state, "active")
            self.assertFalse(self.c.dismissed)

    def test_only_back_hides(self):
        self.c.focus_in()
        r = self.c.key(policy.KEY_BACK)
        self.assertEqual((r["view"], self.c.dismissed), ("hidden", True))
        r = self.c.key(policy.KEY_ENTER)                # OK в том же поле — снова видна, с выделением
        self.assertEqual((r["view"], r["forward"]), ("active", False))

    def test_active_keys(self):
        self.c.focus_in()
        self.assertEqual(self.c.key(policy.KEY_ENTER)["view"], "active")
        self.assertEqual(self.c.key(policy.KEY_LEFT)["arrow"], "left")
        self.assertEqual(self.c.key(policy.KEY_OK)["act"], "press")
        self.assertTrue(self.c.key(3)["forward"])       # цифра с пульта — в поле
        self.assertEqual(self.c.state, "active")
        self.assertEqual(self.c.key(policy.KEY_BACK)["view"], "hidden")

    def test_physical_keyboard_hides_and_expires(self):
        self.c.focus_in()
        r = self.c.key(30)                              # «a» на настоящей клавиатуре
        self.assertEqual((r["view"], r["forward"]), ("hidden", True))
        self.c.focus_out()
        self.assertEqual(self.c.focus_in()["view"], "hidden")
        self.assertTrue(self.c.key(policy.KEY_ENTER)["forward"])  # Enter не открывает: печатают на клавиатуре
        self.now[0] += 61
        self.assertEqual(self.c.focus_in()["view"], "passive")
        self.p.physical_typed()
        self.p.devices_changed()                        # клавиатуру отключили
        self.assertEqual(self.c.focus_in()["view"], "passive")

    def test_menu_toggles(self):
        self.p.physical_typed()
        self.c.focus_in()
        self.assertEqual(self.c.key(policy.KEY_COMPOSE)["view"], "active")
        r = self.c.key(policy.KEY_COMPOSE)              # Menu клавиатуру не прячет, прячет только «Назад»
        self.assertEqual((r["view"], r["forward"], self.c.state), (None, True, "active"))

    def test_no_field_no_keyboard(self):
        # захват остался, а поля ввода нет: ни Menu, ни OK (даже после «Назад») клавиатуру не открывают
        for k in (policy.KEY_COMPOSE, policy.KEY_MENU, policy.KEY_ENTER, policy.KEY_OK):
            r = self.c.key(k)
            self.assertEqual((r["view"], r["forward"], self.c.state), (None, True, "hidden"))
        self.c.focus_in()
        self.c.key(policy.KEY_BACK)
        self.c.focus_out()
        r = self.c.key(policy.KEY_ENTER)
        self.assertEqual((r["view"], r["forward"]), (None, True))

    def test_modes(self):
        self.p.set_mode("always")
        self.p.physical_typed()
        self.c.focus_in()
        self.assertEqual(self.c.state, "passive")
        r = self.c.key(30)
        self.assertEqual((r["view"], r["forward"]), (None, True))   # видна дальше
        self.p.set_mode("off")
        self.assertEqual(self.c.focus_in()["view"], "hidden")
        self.p.set_mode("nonsense")
        self.assertEqual(self.p.mode, "auto")

    def test_backspace_always_goes_to_field(self):
        # Backspace стирает символ в поле в любом состоянии и не прячет клавиатуру («Назад» — Esc и пульт).
        self.c.focus_in()
        for setup in (lambda: None, lambda: self.c.key(policy.KEY_ENTER), lambda: self.c.key(policy.KEY_ESC)):
            setup()
            st = self.c.state
            r = self.c.key(policy.KEY_BACKSPACE)
            self.assertEqual((r["view"], r["forward"]), (None, True), st)
            self.assertEqual(self.c.state, st)
        self.assertNotIn(policy.KEY_BACKSPACE, policy.BACK_KEYS)

    def test_digits_are_not_physical(self):
        self.c.focus_in()
        self.c.key(2)
        self.assertFalse(self.p.physical_recent)


class FakeConn:
    """Подмена соединения для InputMethod: записывает запросы, события подаются вручную."""

    def __init__(self):
        self.sent = []
        self.objects = {}
        self._id = 10

    def make(self, name):
        self._id += 1
        p = wire.Proxy(self, self._id, wire.Interface(name, 1))
        self.objects[p.id] = p
        return p

    def request(self, proxy, name, *args, version=None):
        self.sent.append((proxy.iface.name, name, args))
        if name == "grab_keyboard":
            return self.make("grab")
        return None

    def forget(self, proxy):
        proxy.alive = False


class Rec(Listener):
    def __init__(self, consume=()):
        self.fields, self.keys, self.consume = [], [], set(consume)

    def on_field(self, field):
        self.fields.append(field)

    def on_key(self, key, pressed):
        self.keys.append((key, pressed))
        return key in self.consume


def make_im(listener):
    im = InputMethod.__new__(InputMethod)
    conn = FakeConn()
    im.listener, im.conn = listener, conn
    im.im, im.vk = conn.make("im"), conn.make("vk")
    im.field, im._pending = FieldState(), FieldState()
    im.serial, im.available = 0, True
    im.grab, im._release_pending = None, False
    im._consumed, im._consumed_t, im._forwarded = set(), {}, set()
    im._vk_keymap, im._mods = True, (0, 0, 0, 0)
    return im, conn


class TestInputMethod(unittest.TestCase):
    def test_field_state_and_commit_serial(self):
        rec = Rec()
        im, conn = make_im(rec)
        im._on_activate()
        im._on_content_type(0x80, 8)
        im._on_surrounding("ab", 2, 2)
        im._on_done()
        f = rec.fields[-1]
        self.assertTrue(f.active and f.fresh and f.secret)
        im._on_surrounding("abc", 3, 3)
        im._on_done()
        self.assertFalse(rec.fields[-1].fresh)
        self.assertEqual(rec.fields[-1].purpose, "password")   # тип поля сохраняется между done
        im.commit_text("ж")
        self.assertEqual(conn.sent[-2:], [("im", "commit_string", ("ж",)), ("im", "commit", (2,))])

    def test_grab_forwarding_and_release(self):
        rec = Rec(consume={103})
        im, conn = make_im(rec)
        im._pending.active = True
        im.field = FieldState(active=True)
        im.grab_keyboard()
        im._on_key(1, 5, 28, 0)            # отпускание Enter, нажатого до захвата → программе
        self.assertEqual(conn.sent[-1], ("vk", "key", (5, 28, 0)))
        im._on_key(2, 6, 103, 1)           # ↑ — наша
        im.release_keyboard()              # ↑ ещё держится: захват отпустится после неё
        self.assertIsNotNone(im.grab)
        im._on_key(3, 7, 103, 0)
        self.assertIsNone(im.grab)
        self.assertIn(("grab", "release", ()), conn.sent)
        self.assertNotIn(("vk", "key", (6, 103, 1)), conn.sent)

    def test_stale_consumed_key_does_not_hold_grab(self):
        rec = Rec(consume={28})
        im, conn = make_im(rec)
        im.grab_keyboard()
        im._on_key(1, 5, 28, 1)            # OK наша, а отпускание так и не пришло
        im.release_keyboard()
        self.assertIsNotNone(im.grab)      # свежая клавиша: ждём отпускания
        im._consumed_t[28] -= 10           # прошло много времени
        im.release_keyboard()
        self.assertIsNone(im.grab)
        self.assertFalse(im._consumed)

    def test_tap_resets_modifiers(self):
        im, conn = make_im(Rec())
        im._mods = (1, 0, 2, 0)            # держат Shift, включён Caps Lock
        im.tap(14)
        names = [(n, a[0] if n == "modifiers" else a[1:]) for _i, n, a in conn.sent]
        self.assertEqual(names[0], ("modifiers", 0))
        self.assertEqual(names[1:3], [("key", (14, 1)), ("key", (14, 0))])
        self.assertEqual(conn.sent[-1], ("vk", "modifiers", (1, 0, 2, 0)))


if __name__ == "__main__":
    unittest.main()
