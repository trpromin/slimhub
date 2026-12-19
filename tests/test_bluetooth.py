"""Bluetooth из лаунчера (slimhub/bluetooth.py). Запуск: python3 -m unittest discover -s tests

bluetoothctl заменён подставным BlueZ в памяти: однократные команды (show, devices, info, power…) отвечают
строками как у bluetoothctl 5.7x, интерактивный сеанс сопряжения — подставной _Session с теми же сообщениями агента.
"""
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import bluetooth, i18n  # noqa: E402

KB = "AA:BB:CC:00:00:01"      # сопряжённая клавиатура, подключена
HP = "AA:BB:CC:00:00:02"      # сопряжённые наушники, не подключены
K2 = "AA:BB:CC:00:00:03"      # новая клавиатура: просит код
PH = "AA:BB:CC:00:00:04"      # новый телефон: не отвечает
TAG = "AA:BB:CC:00:00:05"     # безымянная метка рядом — в списке не нужна

SHOW_ON = ("Controller 00:1A:7D:DA:71:13 (public)\n\tName: server\n\tAlias: server\n\tPowered: yes\n"
           "\tPowerState: on\n\tDiscoverable: no\n\tPairable: yes\n")


class FakeBlueZ:
    def __init__(self):
        self.powered = True
        self.blocked = False
        self.running = True
        self.connected_cmd = True   # bluetoothctl знает «devices Connected» (BlueZ 5.65+)
        self.devs = {
            KB: {"Name": "Logitech K380", "Icon": "input-keyboard", "Paired": "yes", "Connected": "yes", "Battery": 78, "RSSI": None},
            HP: {"Name": "Sony WH-1000XM4", "Icon": "audio-headset", "Paired": "yes", "Connected": "no", "Battery": None, "RSSI": None},
            K2: {"Name": "Keychron K2", "Icon": "input-keyboard", "Paired": "no", "Connected": "no", "Battery": None, "RSSI": -48},
            PH: {"Name": "Galaxy S23", "Icon": "phone", "Paired": "no", "Connected": "no", "Battery": None, "RSSI": -70},
            TAG: {"Name": None, "Icon": None, "Paired": "no", "Connected": "no", "Battery": None, "RSSI": -80},
        }
        self.calls = []

    def info_text(self, mac):
        d = self.devs[mac]
        lines = [f"Device {mac} (public)"]
        if d["Name"]:
            lines += [f"\tName: {d['Name']}"]
        lines += [f"\tAlias: {d['Name'] or mac.replace(':', '-')}"]
        if d["Icon"]:
            lines += [f"\tIcon: {d['Icon']}"]
        lines += [f"\tPaired: {d['Paired']}", f"\tBonded: {d['Paired']}", "\tTrusted: no", "\tBlocked: no",
                  f"\tConnected: {d['Connected']}", "\tUUID: Human Interface Device... (00001124-0000-1000-8000-00805f9b34fb)"]
        if d["RSSI"] is not None:
            lines += [f"\tRSSI: 0x{d['RSSI'] & 0xffffffff:08x} ({d['RSSI']})"]
        if d["Battery"] is not None:
            lines += [f"\tBattery Percentage: 0x{d['Battery']:02x} ({d['Battery']})"]
        return "\n".join(lines) + "\n"

    def run(self, args, timeout=8):
        self.calls.append(list(args))
        a = list(args)
        if not self.running:
            return 124, "", "Timeout expired"
        if a == ["show"]:
            if not self.powered:
                return 0, SHOW_ON.replace("Powered: yes", "Powered: no").replace(
                    "PowerState: on", "PowerState: off-blocked" if self.blocked else "PowerState: off"), ""
            return 0, SHOW_ON, ""
        if a[:2] == ["--timeout", str(bluetooth.SCAN_SECONDS)]:
            return 0, "Discovery started\n[CHG] Controller 00:1A:7D:DA:71:13 Discovering: yes\n", ""
        if a == ["devices", "Connected"]:
            if not self.connected_cmd:
                return 0, "Invalid command in menu main: devices Connected\n", ""
            return 0, "".join(f"Device {m} {d['Name']}\n" for m, d in self.devs.items() if d["Connected"] == "yes"), ""
        if a == ["devices"]:
            return 0, "".join(f"Device {m} {d['Name'] or m.replace(':', '-')}\n" for m, d in self.devs.items()), ""
        if a[:1] == ["info"]:
            if a[1] not in self.devs:
                return 1, f"Device {a[1]} not available\n", ""
            return 0, self.info_text(a[1]), ""
        if a[:1] == ["power"]:
            if self.blocked and a[1] == "on":
                return 1, "Failed to set power on: org.bluez.Error.Blocked\n", ""
            self.powered = a[1] == "on"
            return 0, f"Changing power {a[1]} succeeded\n", ""
        if a[:1] == ["disconnect"]:
            self.devs[a[1]]["Connected"] = "no"
            return 0, "Attempting to disconnect from " + a[1] + "\nSuccessful disconnected\n", ""
        if a[:1] == ["remove"]:
            if a[1] not in self.devs:
                return 1, f"Device {a[1]} not available\n", ""
            del self.devs[a[1]]
            return 0, "Device has been removed\n", ""
        return 2, "", "unexpected " + " ".join(a)


class FakeSession(bluetooth._Session):
    """Интерактивный bluetoothctl: на команды отвечает кусками текста, как агент BlueZ.
    Сообщение «Pairing successful» для K2 приходит, только когда тест «набрал код» (typed)."""

    def __init__(self, bz: FakeBlueZ):
        self.bz = bz
        self.buf = ""
        self.eof = False
        self.q: queue.Queue = queue.Queue()
        self.q.put("Waiting to connect to bluetoothd...[bluetoothctl]> Agent registered\n")   # --agent при запуске
        self.sent = []
        self.typed = threading.Event()

    def send(self, line):
        self.sent.append(line)
        cmd, _, mac = line.partition(" ")
        bz = self.bz
        if line == "default-agent":
            self.q.put("Default agent request successful\n")
        elif line == "pairable on":
            self.q.put("Changing pairable on succeeded\n")
        elif cmd == "pair":
            if mac == K2:
                self.q.put("Attempting to pair with " + mac + "\n[CHG] Device " + mac + " Connected: yes\n[agent] Passkey: 482913\n")
                threading.Thread(target=self._after_typing, args=(mac,), daemon=True).start()
            elif mac == PH:
                self.q.put("Attempting to pair with " + mac + "\nFailed to pair: org.bluez.Error.AuthenticationFailed\n")
        elif cmd == "trust":
            self.q.put(f"[CHG] Device {mac} Trusted: yes\nChanging {mac} trust succeeded\n")
        elif cmd == "connect":
            bz.devs[mac]["Connected"] = "yes"
            self.q.put("Attempting to connect to " + mac + "\n[CHG] Device " + mac + " Connected: yes\nConnection successful\n")
        elif cmd == "quit":
            self.eof = True

    def _after_typing(self, mac):
        if self.typed.wait(5):
            self.bz.devs[mac]["Paired"] = "yes"
            self.q.put("[CHG] Device " + mac + " Paired: yes\nPairing successful\n")

    def _read(self, timeout):
        try:
            self.buf += bluetooth._clean(self.q.get(timeout=timeout))
        except queue.Empty:
            pass

    def close(self):
        self.eof = True


class BtCase(unittest.TestCase):
    def setUp(self):
        i18n.set_language("ru")
        self.bz = FakeBlueZ()
        self.orig = (bluetooth._run, bluetooth._open_session)
        bluetooth._run = self.bz.run
        self.sessions = []

        def open_session():
            s = FakeSession(self.bz)
            self.sessions.append(s)
            return s
        bluetooth._open_session = open_session
        bluetooth._job.reset()
        bluetooth._job.state = "idle"
        self.tmp = tempfile.TemporaryDirectory()
        self.sys_bt = Path(self.tmp.name)
        (self.sys_bt / "hci0").mkdir()

    def tearDown(self):
        bluetooth.connect_cancel()
        bluetooth._run, bluetooth._open_session = self.orig
        self.tmp.cleanup()

    def wait_state(self, *states, timeout=5):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            st = bluetooth.connect_status()
            if st["state"] in states:
                return st
            time.sleep(0.02)
        self.fail(f"нет состояния {states}: {bluetooth.connect_status()}")


class TestParsers(unittest.TestCase):
    def test_parse_show(self):
        self.assertEqual(bluetooth.parse_show(SHOW_ON), {"powered": True, "blocked": False, "alias": "server"})
        off = SHOW_ON.replace("Powered: yes", "Powered: no").replace("PowerState: on", "PowerState: off-blocked")
        self.assertEqual(bluetooth.parse_show(off), {"powered": False, "blocked": True, "alias": "server"})
        self.assertIsNone(bluetooth.parse_show("No default controller available\n"))
        self.assertIsNone(bluetooth.parse_show(""))

    def test_parse_devices_skips_events_and_colors(self):
        text = ("\x1b[0;94m[NEW]\x1b[0m Device AA:BB:CC:00:00:09 Phone\n"
                "Device aa:bb:cc:00:00:01 Logitech K380\nDevice AA:BB:CC:00:00:02\n")
        self.assertEqual(bluetooth.parse_devices(text), [("AA:BB:CC:00:00:01", "Logitech K380"), ("AA:BB:CC:00:00:02", "")])

    def test_parse_info(self):
        bz = FakeBlueZ()
        kb = bluetooth.parse_info(bz.info_text(KB))
        self.assertEqual((kb["name"], kb["kind"], kb["paired"], kb["connected"], kb["battery"]), ("Logitech K380", "kbd", True, True, 78))
        hp = bluetooth.parse_info(bz.info_text(HP))
        self.assertEqual((hp["kind"], hp["connected"], hp["battery"]), ("headphones", False, None))
        k2 = bluetooth.parse_info(bz.info_text(K2))
        self.assertEqual((k2["paired"], k2["rssi"]), (False, -48))
        tag = bluetooth.parse_info(bz.info_text(TAG))
        self.assertEqual((tag["named"], tag["kind"]), (False, "other"))
        self.assertIsNone(bluetooth.parse_info("Device AA:BB:CC:00:00:07 not available\n"))

    def test_valid_mac(self):
        self.assertEqual(bluetooth.valid_mac(" aa:bb:cc:00:00:01 "), "AA:BB:CC:00:00:01")
        for bad in (None, "", "AA:BB:CC:00:00", "AA:BB:CC:00:00:0G", "AA:BB:CC:00:00:01; rm -rf /"):
            self.assertIsNone(bluetooth.valid_mac(bad))

    def test_classify(self):
        self.assertEqual(bluetooth.classify("Failed to pair: org.bluez.Error.AuthenticationFailed"), "auth")
        self.assertEqual(bluetooth.classify("Failed to connect: org.bluez.Error.Failed br-connection-page-timeout"), "unreachable")
        self.assertEqual(bluetooth.classify("Failed to connect: org.bluez.Error.Failed br-connection-profile-unavailable"), "profile")
        self.assertEqual(bluetooth.classify("Failed to set power on: org.bluez.Error.Blocked"), "blocked")
        self.assertEqual(bluetooth.classify("Device AA:BB:CC:00:00:01 not available"), "not_found")
        self.assertEqual(bluetooth.classify("org.bluez.Error.InProgress"), "busy")
        self.assertEqual(bluetooth.classify("что-то другое"), "failed")


class TestState(BtCase):
    def test_no_adapter(self):
        self.assertEqual(bluetooth.state(self.sys_bt / "nope")["reason"], "no_adapter")

    def test_connected_list(self):
        st = bluetooth.state(self.sys_bt)
        self.assertTrue(st["available"])
        self.assertTrue(st["powered"])
        self.assertEqual(st["connected"], [{"mac": KB, "name": "Logitech K380"}])

    def test_connected_fallback_for_old_bluez(self):
        self.bz.connected_cmd = False
        self.assertEqual(bluetooth.state(self.sys_bt)["connected"], [{"mac": KB, "name": "Logitech K380"}])

    def test_powered_off_and_blocked(self):
        self.bz.powered, self.bz.blocked = False, True
        st = bluetooth.state(self.sys_bt)
        self.assertEqual((st["available"], st["powered"], st["blocked"], st["connected"]), (True, False, True, []))

    def test_bluez_down_and_missing(self):
        self.bz.running = False
        self.assertEqual(bluetooth.state(self.sys_bt)["reason"], "bluez_down")

        def missing(args, timeout=8):
            raise bluetooth.BtctlMissing()
        bluetooth._run = missing
        self.assertEqual(bluetooth.state(self.sys_bt)["reason"], "no_bluez")


class TestDevices(BtCase):
    def test_list_order_and_filter(self):
        r = bluetooth.devices(scan=True)
        self.assertTrue(r["ok"])
        self.assertEqual([d["mac"] for d in r["devices"]], [KB, HP, K2, PH])   # подключённые, сопряжённые, рядом по сигналу; без метки
        self.assertIn(["--timeout", str(bluetooth.SCAN_SECONDS), "scan", "on"], self.bz.calls)

    def test_no_scan_without_flag(self):
        bluetooth.devices(scan=False)
        self.assertFalse(any(c[:1] == ["--timeout"] for c in self.bz.calls))

    def test_powered_off(self):
        self.bz.powered = False
        self.assertEqual(bluetooth.devices(scan=True), {"ok": True, "powered": False, "blocked": False, "alias": "server", "devices": []})

    def test_disconnect_forget_power(self):
        self.assertTrue(bluetooth.disconnect(KB)["ok"])
        self.assertEqual(self.bz.devs[KB]["Connected"], "no")
        self.assertTrue(bluetooth.forget(HP)["ok"])
        self.assertNotIn(HP, self.bz.devs)
        self.assertEqual(bluetooth.forget(HP)["code"], "not_found")
        self.assertTrue(bluetooth.set_power(False)["ok"])
        self.assertFalse(self.bz.powered)
        self.bz.blocked = True
        r = bluetooth.set_power(True)
        self.assertEqual(r["code"], "blocked")
        self.assertIn("rfkill", r["error"])

    def test_bad_mac(self):
        self.assertEqual(bluetooth.disconnect("x; reboot")["code"], "bad_args")
        self.assertEqual(bluetooth.connect_start("nope")["code"], "bad_args")


class TestConnect(BtCase):
    def test_paired_device_connects(self):
        r = bluetooth.connect_start(HP)
        self.assertIn(r["state"], ("working", "done"))   # поток мог успеть до ответа
        st = self.wait_state("done", "failed")
        self.assertEqual((st["state"], st["name"], st["kind"]), ("done", "Sony WH-1000XM4", "headphones"))
        self.assertNotIn("pair " + HP, self.sessions[0].sent)
        self.assertIn("connect " + HP, self.sessions[0].sent)

    def test_keyboard_pairing_with_passkey(self):
        bluetooth.connect_start(K2)
        st = self.wait_state("passkey")
        self.assertEqual((st["passkey"], st["confirm"], st["step"]), ("482913", False, "pair"))
        self.assertEqual(bluetooth.connect_start(HP)["code"], "busy")   # одно подключение за раз
        self.sessions[0].typed.set()
        st = self.wait_state("done", "failed")
        self.assertEqual(st["state"], "done")
        self.assertIsNone(st["passkey"])
        s = self.sessions[0].sent
        self.assertNotIn("agent off", s)   # агент не снимается: его регистрирует --agent при запуске
        self.assertLess(s.index("default-agent"), s.index("pair " + K2))
        self.assertLess(s.index("pairable on"), s.index("pair " + K2))
        self.assertLess(s.index("trust " + K2), s.index("connect " + K2))

    def test_no_agent_is_error(self):
        """Агент не зарегистрировался — сопряжение не начинается (иначе телефон пишет «неверный PIN»)."""
        bz = self.bz

        class NoAgent(FakeSession):
            def send(s, line):
                if line == "default-agent":
                    s.sent.append(line)
                    s.q.put("Failed to request default agent: org.bluez.Error.DoesNotExist\n")
                else:
                    super().send(line)
        bluetooth._open_session = lambda: NoAgent(bz)
        bluetooth.connect_start(K2)
        st = self.wait_state("failed", "done")
        self.assertEqual(st["code"], "agent")

    def test_pairing_failure(self):
        bluetooth.connect_start(PH)
        st = self.wait_state("failed", "done")
        self.assertEqual((st["state"], st["code"]), ("failed", "auth"))
        self.assertFalse(st["ok"])
        self.assertTrue(st["error"])

    def test_phone_pairing_not_bonded(self):
        """Адаптер не сохранил связку (Pairable: no): «Pairing successful», но Paired: no — это ошибка, а не «подключено»."""
        bz = self.bz

        class NoBond(FakeSession):
            def send(s, line):
                if line == "pair " + PH:
                    s.sent.append(line)
                    s.q.put("[agent] Confirm passkey 123456 (yes/no): ")
                elif line == "yes":
                    s.sent.append(line)
                    bz.devs[PH]["Connected"] = "yes"
                    s.q.put("\nPairing successful\n")
                else:
                    super().send(line)
        bluetooth._open_session = lambda: NoBond(bz)
        bluetooth.connect_start(PH)
        st = self.wait_state("failed", "done")
        self.assertEqual(st["code"], "not_bonded")

    def test_connect_failure_with_link_up_is_failure(self):
        """Канал поднялся (Connected: yes), но профиль нет — не «подключено»."""
        bz = self.bz

        class NoProfile(FakeSession):
            def send(s, line):
                if line.startswith("connect "):
                    s.sent.append(line)
                    bz.devs[HP]["Connected"] = "yes"
                    s.q.put("Failed to connect: org.bluez.Error.Failed br-connection-profile-unavailable\n")
                    return
                super().send(line)
        bluetooth._open_session = lambda: NoProfile(bz)
        bluetooth.connect_start(HP)
        st = self.wait_state("failed", "done")
        self.assertEqual((st["state"], st["code"]), ("failed", "profile"))

    def test_cancel_and_restart(self):
        bluetooth.connect_start(K2)
        self.wait_state("passkey")
        self.assertEqual(bluetooth.connect_cancel()["state"], "cancelled")
        self.assertIn("cancel-pairing " + K2, self.sessions[0].sent)
        self.assertEqual(bluetooth.connect_status()["state"], "cancelled")
        self.sessions[0].typed.set()   # прерванный поток доходит до конца, но новое подключение не трогает
        bluetooth.connect_start(HP)
        st = self.wait_state("done", "failed")
        self.assertEqual((st["state"], st["mac"]), ("done", HP))

    def test_forgotten_device_is_searched_again(self):
        mac = "AA:BB:CC:00:00:08"
        bz = self.bz

        class FindSession(FakeSession):
            def send(s, line):
                super().send(line)
                if line == "scan on":
                    bz.devs[mac] = {"Name": "8BitDo", "Icon": "input-gaming", "Paired": "yes", "Connected": "no", "Battery": None, "RSSI": -50}
                    s.q.put(f"[NEW] Device {mac} 8BitDo\n")
        bluetooth._open_session = lambda: FindSession(bz)
        bluetooth.connect_start(mac)
        st = self.wait_state("done", "failed")
        self.assertEqual((st["state"], st["kind"]), ("done", "pad"))

    def test_not_found(self):
        orig, bluetooth.FIND_WAIT = bluetooth.FIND_WAIT, 0.3
        try:
            bluetooth.connect_start("AA:BB:CC:00:00:0F")
            st = self.wait_state("failed", "done")
        finally:
            bluetooth.FIND_WAIT = orig
        self.assertEqual(st["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
