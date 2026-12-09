"""Wi-Fi из лаунчера (slimhub/wifi.py). Запуск: python3 -m unittest discover -s tests

nmcli заменён подставным NetworkManager в памяти: он понимает те же аргументы, что передаёт wifi.py,
и отвечает строками в формате `nmcli -t` (с экранированием «\\:»).
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import i18n, wifi  # noqa: E402

SCAN = (
    " :FRITZ!Box 7590 NK:64:WPA2 WPA3:5180 MHz\n"
    "*:Home\\:Net:82:WPA2:5500 MHz\n"
    " :Home\\:Net:40:WPA2:2437 MHz\n"
    " :Gast:41:--:2412 MHz\n"
    " ::30:WPA2:2462 MHz\n"
    " :Firma:55:WPA2 802.1X:5240 MHz\n"
    " :Neu6:70:WPA3:5975 MHz\n"
)


class FakeNM:
    """NetworkManager в памяти: сети, профили (uuid → ssid, пароль), устройство wlan0."""

    def __init__(self):
        self.running = True
        self.radio = True
        self.dev_state = "connected"
        self.active = "Home:Net"
        self.nets = {"Home:Net": ("WPA2", "secret-home"), "Gast": ("--", None), "Nachbar": ("WPA2", "nachbar-pw")}
        self.profiles = {"u-home": ("Home:Net", "secret-home")}
        self.calls = []
        self.n = 0

    def _new_uuid(self):
        self.n += 1
        return f"u-new{self.n}"

    def run(self, args, timeout=10):
        self.calls.append(list(args))
        a = list(args)
        if not self.running:
            return 8, "", "Error: NetworkManager is not running.\n"
        if a[:1] == ["--wait"]:
            a = a[2:]
        if a == ["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"]:
            conn = self.active if self.dev_state == "connected" else ""
            return 0, f"eth0:ethernet:unmanaged:\nwlan0:wifi:{self.dev_state}:{conn.replace(':', chr(92) + ':')}\nlo:loopback:unmanaged:\n", ""
        if a == ["radio", "wifi"]:
            return 0, ("enabled" if self.radio else "disabled") + "\n", ""
        if a[:2] == ["radio", "wifi"]:
            self.radio = a[2] == "on"
            return 0, "", ""
        if a[:5] == ["-t", "-f", wifi.SCAN_FIELDS, "device", "wifi"]:
            lines = []
            for ssid, (sec, _) in self.nets.items():
                lines.append(f"{'*' if ssid == self.active else ' '}:{ssid.replace(':', chr(92) + ':')}:60:{sec}:2412 MHz")
            return 0, "\n".join(lines) + "\n", ""
        if a == ["-t", "-f", "UUID,TYPE", "connection", "show"]:
            return 0, "".join(f"{u}:802-11-wireless\n" for u in self.profiles) + "w-1:ethernet\n", ""
        if a[:2] == ["-g", "802-11-wireless.ssid"]:
            return 0, self.profiles[a[-1]][0].replace(":", "\\:") + "\n", ""
        if a[:3] == ["connection", "delete", "uuid"]:
            self.profiles.pop(a[3], None)
            if self.active and not any(s == self.active for s, _ in self.profiles.values()):
                self.active, self.dev_state = "", "disconnected"
            return 0, "", ""
        if a[:3] == ["connection", "down", "uuid"]:
            self.active, self.dev_state = "", "disconnected"
            return 0, "", ""
        if a[:3] == ["connection", "up", "uuid"]:
            ssid, pw = self.profiles[a[3]]
            return self._activate(ssid, pw)
        if a[:3] == ["device", "wifi", "connect"]:
            ssid = a[3]
            pw = a[a.index("password") + 1] if "password" in a else None
            if ssid not in self.nets:
                return 10, "", f"Error: No network with SSID '{ssid}' found.\n"
            self.profiles[self._new_uuid()] = (ssid, pw)
            return self._activate(ssid, pw)
        return 2, "", "Error: unexpected " + " ".join(a)

    def _activate(self, ssid, pw):
        need = self.nets[ssid][1]
        if need is not None and pw != need:
            return 4, "", "Error: Connection activation failed: (7) Secrets were required, but not provided.\n"
        self.active, self.dev_state = ssid, "connected"
        return 0, f"Device 'wlan0' successfully activated with '{ssid}'.\n", ""


class WifiCase(unittest.TestCase):
    def setUp(self):
        i18n.set_language("ru")
        self.nm = FakeNM()
        self.orig = (wifi._run, wifi._run_cancellable)
        wifi._run = self.nm.run
        wifi._run_cancellable = self.nm.run
        self.tmp = tempfile.TemporaryDirectory()
        self.sys_net = Path(self.tmp.name)
        (self.sys_net / "wlan0" / "wireless").mkdir(parents=True)
        (self.sys_net / "eth0").mkdir()

    def tearDown(self):
        wifi._run, wifi._run_cancellable = self.orig
        self.tmp.cleanup()


class TestParsers(unittest.TestCase):
    def test_split_terse(self):
        self.assertEqual(wifi.split_terse("*:Home\\:Net:82"), ["*", "Home:Net", "82"])
        self.assertEqual(wifi.split_terse("a\\\\b:c"), ["a\\b", "c"])
        self.assertEqual(wifi.split_terse("x::y"), ["x", "", "y"])

    def test_band(self):
        self.assertEqual(wifi.band("2437 MHz"), "2.4")
        self.assertEqual(wifi.band("5500 MHz"), "5")
        self.assertEqual(wifi.band("5975 MHz"), "6")
        self.assertIsNone(wifi.band(""))

    def test_security(self):
        self.assertEqual(wifi.security("--"), ("", "open"))
        self.assertEqual(wifi.security(""), ("", "open"))
        self.assertEqual(wifi.security("WPA1 WPA2"), ("WPA2", "psk"))
        self.assertEqual(wifi.security("WPA2 WPA3"), ("WPA3", "psk"))
        self.assertEqual(wifi.security("WEP"), ("WEP", "wep"))
        self.assertEqual(wifi.security("OWE"), ("OWE", "open"))
        self.assertEqual(wifi.security("WPA2 802.1X"), ("WPA2 Enterprise", "enterprise"))

    def test_parse_scan_dedup_and_order(self):
        nets = wifi.parse_scan(SCAN)
        self.assertEqual([n["ssid"] for n in nets], ["Home:Net", "Neu6", "FRITZ!Box 7590 NK", "Firma", "Gast"])
        home = nets[0]
        self.assertTrue(home["in_use"])
        self.assertEqual((home["signal"], home["band"], home["kind"]), (82, "5", "psk"))
        self.assertEqual(nets[-1]["kind"], "open")

    def test_parse_devices(self):
        devs = wifi.parse_devices("eth0:ethernet:unmanaged:\nwlx00:wifi:disconnected:\n")
        self.assertEqual(devs, [{"iface": "wlx00", "state": "disconnected", "connection": None}])

    def test_classify(self):
        self.assertEqual(wifi.classify("Error: Connection activation failed: (7) Secrets were required, but not provided."), "auth")
        self.assertEqual(wifi.classify("Error: No network with SSID 'x' found."), "not_found")
        self.assertEqual(wifi.classify("Error: Not authorized to control networking."), "denied")
        self.assertEqual(wifi.classify("Error: 802-11-wireless-security.psk: property is invalid."), "bad_password")
        self.assertEqual(wifi.classify("Error: Timeout expired (20 seconds)"), "timeout")
        self.assertEqual(wifi.classify("IP configuration could not be reserved"), "dhcp")
        self.assertEqual(wifi.classify("something odd"), "failed")


class TestState(WifiCase):
    def test_no_adapter(self):
        (self.sys_net / "wlan0" / "wireless").rmdir()
        self.assertEqual(wifi.state(self.sys_net)["reason"], "no_adapter")
        self.assertEqual(self.nm.calls, [])   # без адаптера nmcli не вызывается

    def test_connected(self):
        st = wifi.state(self.sys_net)
        self.assertTrue(st["available"] and st["connected"])
        self.assertEqual((st["iface"], st["ssid"], st["security"]), ("wlan0", "Home:Net", "WPA2"))

    def test_radio_off(self):
        self.nm.radio = False
        st = wifi.state(self.sys_net)
        self.assertTrue(st["available"])
        self.assertFalse(st["radio"] or st["connected"])

    def test_nm_down(self):
        self.nm.running = False
        self.assertEqual(wifi.state(self.sys_net)["reason"], "nm_down")

    def test_no_nmcli(self):
        def missing(*a, **k):
            raise wifi.NmcliMissing()
        wifi._run = missing
        self.assertEqual(wifi.state(self.sys_net)["reason"], "no_nm")


class TestScan(WifiCase):
    def test_scan_marks_saved_and_current(self):
        r = wifi.scan()
        self.assertTrue(r["ok"])
        self.assertEqual(r["current"], "Home:Net")
        by = {n["ssid"]: n for n in r["networks"]}
        self.assertTrue(by["Home:Net"]["saved"] and by["Home:Net"]["in_use"])
        self.assertFalse(by["Nachbar"]["saved"])
        self.assertIn(["-t", "-f", wifi.SCAN_FIELDS, "device", "wifi", "list", "ifname", "wlan0", "--rescan", "auto"], self.nm.calls)

    def test_rescan(self):
        wifi.scan(rescan=True)
        self.assertEqual(self.nm.calls[2][-1], "yes")

    def test_radio_off(self):
        self.nm.radio = False
        r = wifi.scan()
        self.assertEqual((r["ok"], r["radio"], r["networks"]), (True, False, []))


class TestConnect(WifiCase):
    def test_new_network_with_password(self):
        r = wifi.connect("Nachbar", "nachbar-pw")
        self.assertTrue(r["ok"])
        self.assertEqual(self.nm.active, "Nachbar")
        self.assertIn("Nachbar", [s for s, _ in self.nm.profiles.values()])
        call = next(c for c in self.nm.calls if "connect" in c)
        self.assertEqual(call[:2], ["--wait", str(wifi.WAIT)])
        self.assertEqual(call[-2:], ["password", "nachbar-pw"])

    def test_wrong_password_removes_new_profile(self):
        r = wifi.connect("Nachbar", "falsch-123")
        self.assertFalse(r["ok"])
        self.assertEqual(r["code"], "auth")
        self.assertEqual(r["error"], i18n.t("wifi.err_auth"))
        self.assertNotIn("Nachbar", [s for s, _ in self.nm.profiles.values()])

    def test_saved_network_uses_profile(self):
        self.nm.active, self.nm.dev_state = "", "disconnected"
        r = wifi.connect("Home:Net")
        self.assertTrue(r["ok"])
        self.assertIn(["--wait", str(wifi.WAIT), "connection", "up", "uuid", "u-home", "ifname", "wlan0"], self.nm.calls)

    def test_saved_profile_with_wrong_password_is_kept(self):
        self.nm.profiles["u-home"] = ("Home:Net", "old")
        self.nm.active, self.nm.dev_state = "", "disconnected"
        r = wifi.connect("Home:Net")
        self.assertEqual(r["code"], "auth")
        self.assertIn("u-home", self.nm.profiles)   # «Ввести пароль заново» заменит его

    def test_new_password_replaces_saved_profile(self):
        self.nm.profiles["u-home"] = ("Home:Net", "old")
        r = wifi.connect("Home:Net", "secret-home")
        self.assertTrue(r["ok"])
        self.assertNotIn("u-home", self.nm.profiles)
        self.assertEqual([s for s, _ in self.nm.profiles.values()], ["Home:Net"])

    def test_open_network(self):
        r = wifi.connect("Gast")
        self.assertTrue(r["ok"])
        self.assertNotIn("password", next(c for c in self.nm.calls if "connect" in c))

    def test_not_found(self):
        r = wifi.connect("Weg")
        self.assertEqual(r["code"], "not_found")

    def test_bad_args(self):
        self.assertEqual(wifi.connect("")["code"], "bad_args")
        self.assertEqual(wifi.connect("x" * 33)["code"], "bad_args")
        self.assertEqual(wifi.connect("Nachbar", "a\nb")["code"], "bad_password")
        self.assertEqual(wifi.connect("Nachbar", "x" * 65)["code"], "bad_password")
        self.assertEqual(self.nm.calls, [])

    def test_cancel_during_connect(self):
        # «Отмена» приходит, пока nmcli подключается: созданный профиль удаляется, сеть не остаётся подключённой
        orig = self.nm.run

        def run(args, timeout=10):
            if "connect" in args:
                wifi.cancel()
            return orig(args, timeout)
        wifi._run_cancellable = run
        r = wifi.connect("Nachbar", "nachbar-pw")
        self.assertEqual(r["code"], "cancelled")
        self.assertNotIn("Nachbar", [s for s, _ in self.nm.profiles.values()])

    def test_busy(self):
        wifi._attempt.lock.acquire()
        try:
            self.assertEqual(wifi.connect("Gast")["code"], "busy")
        finally:
            wifi._attempt.lock.release()


class TestForgetAndRadio(WifiCase):
    def test_forget(self):
        r = wifi.forget("Home:Net")
        self.assertEqual(r, {"ok": True, "removed": 1})
        self.assertEqual(self.nm.profiles, {})
        self.assertEqual(wifi.forget("Home:Net"), {"ok": True, "removed": 0})

    def test_radio(self):
        self.assertTrue(wifi.set_radio(False)["ok"])
        self.assertFalse(self.nm.radio)
        wifi.set_radio(True)
        self.assertTrue(self.nm.radio)


class TestMessages(unittest.TestCase):
    def test_every_error_code_has_message(self):
        codes = {c for c, _ in wifi.ERRORS} | {"no_nm", "nm_error", "unmanaged", "no_device", "bad_args", "busy", "cancelled"}
        for lang in i18n.LANGUAGES:
            i18n.set_language(lang)
            for c in codes:
                self.assertNotEqual(i18n.t("wifi.err_" + c), "wifi.err_" + c, f"{lang}: нет wifi.err_{c}")
            self.assertIn("xyz", i18n.t("wifi.err_failed", reason="xyz"))
        i18n.set_language("ru")


if __name__ == "__main__":
    unittest.main()
