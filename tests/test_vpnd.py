"""Служба slimhub-vpn и клиент лаунчера. Запуск: python3 -m unittest discover -s tests

adguardvpn-cli заменён подставной обёрткой, которая печатает строки из adguardvpn-cli 1.8.3.
"""
import http.client
import json
import os
import socket
import stat
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import vpn, vpnd  # noqa: E402

FAKE = r"""#!/bin/sh
S=$(cat "$(dirname "$0")/state")
echo "$*" >> "$(dirname "$0")/calls"
case "$1:$S" in
  status:connected)    printf '\033[32mConnected to FRANKFURT in TUN mode, running on tun0\033[0m\n' ;;
  status:disconnected) echo "VPN is disconnected" ;;
  status:nologin)      echo "You are not logged in"; echo "You can log in by running \`adguardvpn-cli login\`"; exit 11 ;;
  status:error)        echo "Failed to start the VPN service in the background" >&2; exit 3 ;;
  connect:nologin)     echo "Please log in to connect to locations"; exit 11 ;;
  connect:*)           echo connected > "$(dirname "$0")/state"; echo "Successfully Connected to FRANKFURT" ;;
  disconnect:connected) echo disconnected > "$(dirname "$0")/state"; echo "You are now disconnected." ;;
  disconnect:*)        echo "Failed to disconnect. Process is not running"; exit 14 ;;
  login:*)             exec python3 "$(dirname "$0")/fake_login.py" ;;
  list-locations:nologin) echo "Please log in to get the list of available locations"; exit 11 ;;
  list-locations:*)
    printf '%-5s %-20s %-30s %-10s\n' ISO COUNTRY CITY "PING ESTIMATE" DE Germany Frankfurt 24 GB "United Kingdom" London PREMIUM \
      BA "Bosnia and Herzegovina" Sarajevo 61 US "United States" "New York" 98 ;;
  site-exclusions:*)
    D=$(dirname "$0"); M=$(cat "$D/exmode" 2>/dev/null || echo general)
    case "$2" in
      show) printf '\033[1mExclusions for %s mode:\033[0m\n' "$(echo "$M" | tr a-z A-Z)"; cat "$D/ex_$M" 2>/dev/null; echo
            echo "> AdGuard VPN v1.9.4 is now available"; echo "You can update to the latest version by running update" ;;
      mode) if [ -n "$3" ]; then echo "$3" > "$D/exmode"; echo "Exclusion mode set"; else echo "Current exclusion mode is $M"; fi ;;
      add)  shift 2; for x in "$@"; do grep -qx "$x" "$D/ex_$M" 2>/dev/null || echo "$x" >> "$D/ex_$M"; done
            echo "Successfully added $# exclusions"; echo "Applying new settings..." ;;
      remove) shift 2; for x in "$@"; do grep -vx "$x" "$D/ex_$M" > "$D/ex_tmp"; mv "$D/ex_tmp" "$D/ex_$M"; done
            echo "Successfully removed $# exclusions" ;;
    esac ;;
esac
"""

# Подставной `adguardvpn-cli login`: печатает ссылку и меню, потом ждёт подтверждения (файл approve) или клавишу x.
FAKE_LOGIN = r"""
import os, select, sys, time
d = os.path.dirname(os.path.abspath(__file__))
mode = open(os.path.join(d, "login_mode")).read().strip()
if mode == "nolink":
    time.sleep(30)
if mode == "sudo":
    print("sudo: a password is required"); sys.exit(1)
if mode == "expired":
    print("The authorization link has expired"); sys.exit(1)
print("Open the following link in your browser to log in:")
print("\033[4mhttps://auth.adguard.io/device_code?user_code=AB12-CD34\033[0m")
print("b - Open link in browser"); print("s - Speed up check"); print("x - Cancel"); sys.stdout.flush()
while True:
    if os.path.exists(os.path.join(d, "approve")):
        open(os.path.join(d, "state"), "w").write("disconnected\n")
        print("Successfully logged in"); sys.exit(0)
    r, _, _ = select.select([sys.stdin], [], [], 0.1)
    if r and sys.stdin.read(1) == "x":
        print("Login cancelled"); sys.exit(1)
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestParse(unittest.TestCase):
    def test_states(self):
        self.assertEqual(vpnd.parse_status(11, "You are not logged in\nYou can log in by running `x login`")["state"], "not_logged_in")
        st = vpnd.parse_status(0, "\x1b[32mConnected to FRANKFURT in TUN mode, running on tun0\x1b[0m")
        self.assertEqual((st["state"], st["location"], st["mode"], st["connected"], st["logged_in"]), ("connected", "FRANKFURT", "TUN", True, True))
        self.assertEqual(vpnd.parse_status(0, "VPN is disconnected")["state"], "disconnected")
        self.assertEqual(vpnd.parse_status(0, "VPN active, but status unavailable")["state"], "connected")
        self.assertEqual(vpnd.parse_status(0, "Your session has expired. Please log in again")["state"], "not_logged_in")
        err = vpnd.parse_status(3, "something odd")
        self.assertEqual((err["state"], err["error"], err["logged_in"]), ("error", "something odd", None))

    def test_location_re(self):
        for ok in ("Frankfurt", "DE", "New York", "Sao Paulo", "Frankfurt, Germany"):
            self.assertTrue(vpnd.LOCATION_RE.match(ok), ok)
        for bad in ("", "-l", "--pid-file", "a;b", "x$(id)", "a" * 65, "Мюнхен", "a\nb"):
            self.assertFalse(vpnd.LOCATION_RE.match(bad), bad)


class TestParseLogin(unittest.TestCase):
    MENU = "b - Open link in browser\ns - Speed up check\nx - Cancel\n"

    def test_link_and_code(self):
        out = "Open the link to log in:\r\nhttps://auth.adguard.io/device_code?user_code=AB12-CD34\r\n" + self.MENU
        self.assertEqual(vpnd.parse_login(out), ("https://auth.adguard.io/device_code?user_code=AB12-CD34", "AB12-CD34"))

    def test_ansi_and_lowercase_code(self):
        out = "\x1b[1mLink:\x1b[0m \x1b[4mhttps://auth.adguard.io/device_code?user_code=ab12-cd34\x1b[0m\n" + self.MENU
        self.assertEqual(vpnd.parse_login(out), ("https://auth.adguard.io/device_code?user_code=ab12-cd34", "AB12-CD34"))

    def test_code_outside_link(self):
        out = "Go to https://auth.adguard.io/device_code and enter WXYZ-5678.\n" + self.MENU
        self.assertEqual(vpnd.parse_login(out), ("https://auth.adguard.io/device_code", "WXYZ-5678"))

    def test_terminal_hyperlink(self):
        # ссылка как гиперссылка терминала (OSC 8): управляющие символы не должны попасть в QR-код
        link = "https://auth.adguard.io/device_code?user_code=AB12-CD34"
        out = "Log in: \x1b]8;;" + link + "\x1b\\" + link + "\x1b]8;;\x1b\\\n" + self.MENU
        self.assertEqual(vpnd.parse_login(out), (link, "AB12-CD34"))

    def test_no_link_yet(self):
        self.assertEqual(vpnd.parse_login("Starting login...\n"), (None, None))
        self.assertEqual(vpnd.parse_login("http://insecure.example/?user_code=AAAA-BBBB"), (None, None))


class TestService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        cls.wrapper = d / "wrapper"
        cls.wrapper.write_text(FAKE)
        cls.wrapper.chmod(cls.wrapper.stat().st_mode | stat.S_IEXEC)
        (d / "fake_login.py").write_text(FAKE_LOGIN)
        cls.cli = d / "adguardvpn-cli"
        cls.cli.write_text("#!/bin/sh\n")
        cls.cli.chmod(0o755)
        cls.port = free_port()
        handler = type("H", (vpnd.Handler,), {})
        handler.runner = vpnd.Runner(str(cls.wrapper), str(cls.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        handler.allowed_hosts = {f"127.0.0.1:{cls.port}", f"localhost:{cls.port}"}
        cls.handler = handler
        cls.srv = ThreadingHTTPServer(("127.0.0.1", cls.port), handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.cfg = {"api": f"http://127.0.0.1:{cls.port}"}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def set_state(self, s):
        (self.wrapper.parent / "state").write_text(s + "\n")

    def req(self, method, body=None, headers=None, raw=None, path="/api/vpn"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Content-Type": "application/json"} if body is not None else {}
        h.update(headers or {})
        data = raw if raw is not None else (json.dumps(body) if body is not None else None)
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = (r.status, json.loads(r.read()))
        c.close()
        return out

    def test_get_states(self):
        for s, want in (("nologin", "not_logged_in"), ("disconnected", "disconnected"), ("connected", "connected"), ("error", "error")):
            self.set_state(s)
            code, st = self.req("GET")
            self.assertEqual((code, st["state"]), (200, want))
            self.assertEqual(set(st) >= {"installed", "logged_in", "connected", "location", "error"}, True)

    def test_connect_disconnect(self):
        self.set_state("disconnected")
        code, r = self.req("POST", {"action": "connect", "location": "Frankfurt"})
        self.assertEqual((code, r["ok"], r["vpn"]["state"], r["vpn"]["location"]), (200, True, "connected", "FRANKFURT"))
        self.assertIn("connect -l Frankfurt", (self.wrapper.parent / "calls").read_text())
        code, r = self.req("POST", {"action": "disconnect"})
        self.assertEqual((code, r["ok"], r["vpn"]["state"]), (200, True, "disconnected"))
        code, r = self.req("POST", {"action": "disconnect"})  # уже отключён
        self.assertEqual((code, r["ok"]), (200, True))

    def test_not_logged_in(self):
        self.set_state("nologin")
        code, r = self.req("POST", {"action": "connect"})
        self.assertEqual((code, r["ok"], r["vpn"]["state"]), (409, False, "not_logged_in"))

    def test_bad_requests(self):
        self.set_state("disconnected")
        for body in ({"action": "logout"}, {"action": "connect", "x": 1}, {"action": "connect", "location": "a;b"},
                     {"action": "disconnect", "location": "DE"}, {}, ["connect"]):
            self.assertEqual(self.req("POST", body)[0], 400, body)
        self.assertEqual(self.req("POST", raw="action=connect", headers={"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.req("POST", raw="{not json", headers={"Content-Type": "application/json"})[0], 400)
        self.assertEqual(self.req("GET", headers={"Origin": "http://evil"})[0], 403)
        self.assertEqual(self.req("GET", headers={"Host": "evil:1"})[0], 403)
        self.assertEqual(self.req("PUT")[0], 405)

    def get_locations(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", "/api/vpn/locations")
        r = c.getresponse()
        out = (r.status, json.loads(r.read()))
        c.close()
        return out

    def test_locations(self):
        self.set_state("disconnected")
        code, r = self.get_locations()
        self.assertEqual((code, r["ok"], r["premium_hidden"]), (200, True, 1))
        self.assertEqual([(l["iso"], l["city"], l["ping"], l["connect"]) for l in r["locations"]],
                         [("DE", "Frankfurt", 24, "Frankfurt"), ("BA", "Sarajevo", 61, "BA"), ("US", "New York", 98, "New York")])
        self.set_state("nologin")
        self.assertEqual(self.get_locations()[0], 409)
        self.set_state("disconnected")
        self.assertEqual(len(vpn.locations(self.cfg)["locations"]), 3)

    def test_not_installed(self):
        runner = vpnd.Runner(str(self.wrapper), "/nonexistent/adguardvpn-cli", use_sudo=False)
        self.assertEqual(runner.status()["state"], "not_installed")
        code, r = runner.action("connect", None)
        self.assertEqual((int(code), r["ok"]), (503, False))

    def test_keeper(self):
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        k = vpnd.Keeper(runner, None, interval=10, max_backoff=40, sleep=lambda s: None, probe=lambda: True)
        self.set_state("nologin")
        self.assertEqual(k.step(), "not_logged_in")
        self.assertEqual((self.wrapper.parent / "state").read_text().strip(), "nologin")
        # обрыв: VPN выключился сам — подключаем, повторно не трогаем
        self.set_state("disconnected")
        self.assertEqual(k.step(), "connected")
        self.assertEqual(k.step(), "connected")
        # статус «error» (нет сети) — не подключаемся, ждём
        self.set_state("error")
        self.assertEqual(k.step(), "error")
        self.assertNotIn("connect", (self.wrapper.parent / "calls").read_text().split()[-1:])
        # пользователь выключил — не включаем
        self.set_state("disconnected")
        k.wanted = False
        self.assertEqual(k.step(), "disconnected")
        k.wanted = True
        self.assertEqual(k.step(), "connected")
        runner = vpnd.Runner(str(self.wrapper), "/nonexistent/adguardvpn-cli", use_sudo=False)
        self.assertEqual(vpnd.Keeper(runner, None, probe=lambda: True).step(), "not_installed")

    def test_keeper_backoff(self):
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        runner.status = lambda: {"state": "disconnected"}
        runner.action = lambda a, l: (500, {"ok": False})
        k = vpnd.Keeper(runner, None, interval=10, max_backoff=40, sleep=lambda s: None, probe=lambda: True)
        self.assertEqual(k.delay(), 10)
        delays = []
        for _ in range(4):
            k.step()
            delays.append(k.delay())
        self.assertEqual(delays, [20, 40, 40, 40])

    def test_keeper_hung_status_recovers(self):
        """`status` подряд даёт error (зависший туннель): после ERROR_RECOVER_AFTER проверок переподключаем."""
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        k = vpnd.Keeper(runner, None, sleep=lambda s: None, probe=lambda: True)
        before = len((self.wrapper.parent / "calls").read_text().split())
        calls = lambda: (self.wrapper.parent / "calls").read_text().split()[before:]
        self.set_state("error")
        for _ in range(vpnd.ERROR_RECOVER_AFTER - 1):
            self.assertEqual(k.step(), "error")
        self.assertNotIn("connect", calls())
        self.assertEqual(k.step(), "connected")          # фейковый connect ставит состояние connected
        self.assertIn("connect", calls())
        self.assertNotIn("kill-stale", calls())
        self.assertEqual((k.errors, k.fails), (0, 0))
        # пользователь выключил VPN — error не повод его включать
        k.wanted = False
        self.set_state("error")
        for _ in range(vpnd.ERROR_RECOVER_AFTER + 1):
            self.assertEqual(k.step(), "error")
        self.assertEqual((self.wrapper.parent / "state").read_text().strip(), "error")

    def test_keeper_hung_status_kills_stale_process(self):
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        results = iter([False, True])                     # после переподключения связи нет, после kill-stale есть
        k = vpnd.Keeper(runner, None, sleep=lambda s: None, probe=lambda: next(results))
        before = len((self.wrapper.parent / "calls").read_text().split())
        self.set_state("error")
        for _ in range(vpnd.ERROR_RECOVER_AFTER):
            state = k.step()
        self.assertEqual(state, "connected")
        self.assertIn("kill-stale", (self.wrapper.parent / "calls").read_text().split()[before:])
        self.assertEqual(k.fails, 0)

    def test_keeper_hung_status_gives_up_with_backoff(self):
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        k = vpnd.Keeper(runner, None, interval=10, max_backoff=40, sleep=lambda s: None, probe=lambda: False)
        self.set_state("error")
        for _ in range(vpnd.ERROR_RECOVER_AFTER):
            k.step()
        self.assertEqual(k.fails, 1)
        self.assertEqual(k.delay(), 20)

    def test_keeper_dead_tunnel(self):
        """«connected», но данные не идут: переподключение, а если не помогло — состояние error и сообщение."""
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        alive = [False]
        k = vpnd.Keeper(runner, None, interval=10, max_backoff=40, sleep=lambda s: None, probe=lambda: alive[0])
        self.set_state("connected")
        self.assertEqual(k.step(), "connected")          # первая неудача — ещё не повод
        self.assertFalse(k.tunnel_dead)
        calls = lambda: (self.wrapper.parent / "calls").read_text().split()
        self.assertEqual(k.step(), "error")              # вторая — переподключаем, не помогло
        self.assertTrue(k.tunnel_dead)
        self.assertIn("disconnect", calls())
        self.assertEqual(k.delay(), 20)
        self.srv.RequestHandlerClass.keeper = k
        try:
            code, st = self.req("GET")
            self.assertEqual((st["state"], st["tunnel"], st["connected"]), ("error", "dead", True))
            self.assertIn("VPN", st["error"])
            alive[0] = True                              # связь вернулась
            self.assertEqual(k.step(), "connected")
            self.assertFalse(k.tunnel_dead)
            self.assertEqual(self.req("GET")[1]["state"], "connected")
        finally:
            self.srv.RequestHandlerClass.keeper = None

    def test_keeper_reconnect_fixes_tunnel(self):
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        results = iter([False, False, True])             # две неудачи, после переподключения — связь есть
        k = vpnd.Keeper(runner, None, sleep=lambda s: None, probe=lambda: next(results))
        self.set_state("connected")
        k.step()
        self.assertEqual(k.step(), "connected")
        self.assertFalse(k.tunnel_dead)
        self.assertEqual(k.fails, 0)

    def test_keeper_user_off_skips_probe(self):
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        k = vpnd.Keeper(runner, None, sleep=lambda s: None, probe=lambda: self.fail("probe"))
        k.wanted = False
        self.set_state("connected")
        self.assertEqual(k.step(), "connected")

    def test_post_sets_keeper_intent(self):
        k = vpnd.Keeper(vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False), None, probe=lambda: True)
        self.srv.RequestHandlerClass.keeper = k
        try:
            self.set_state("connected")
            self.req("POST", {"action": "disconnect"})
            self.assertFalse(k.wanted)
            self.req("POST", {"action": "connect"})
            self.assertTrue(k.wanted)
        finally:
            self.srv.RequestHandlerClass.keeper = None

    def test_keeper_remembers_users_location(self):
        """Подключились к месту из лаунчера — переподключение после обрыва идёт туда же, и после перезапуска службы."""
        runner = vpnd.Runner(str(self.wrapper), str(self.cli), use_sudo=False, status_timeout=3, action_timeout=3)
        state = Path(self.tmp.name) / "location.json"
        k = vpnd.Keeper(runner, None, sleep=lambda s: None, probe=lambda: True, state_file=state)
        self.srv.RequestHandlerClass.keeper = k
        try:
            self.set_state("disconnected")
            self.req("POST", {"action": "connect", "location": "Zurich"})
            self.assertEqual(k.location, "Zurich")
            self.set_state("disconnected")                   # обрыв
            k.step()
            self.assertEqual((self.wrapper.parent / "calls").read_text().splitlines()[-2], "connect -l Zurich")
        finally:
            self.srv.RequestHandlerClass.keeper = None
        k2 = vpnd.Keeper(runner, "Frankfurt", probe=lambda: True, state_file=state)   # служба перезапущена
        self.assertEqual(k2.location, "Zurich")
        state.write_text('{"location": "a;b"}')               # испорченный файл — место по умолчанию
        self.assertEqual(vpnd.Keeper(runner, "Frankfurt", probe=lambda: True, state_file=state).location, "Frankfurt")

    # ---------- исключения сайтов ----------
    def test_exclusions_flow(self):
        d = self.wrapper.parent
        for f in ("exmode", "ex_general", "ex_selective"):
            (d / f).unlink(missing_ok=True)
        code, r = self.req("GET", path="/api/vpn/exclusions")
        self.assertEqual((code, r["ok"], r["mode"], r["items"]), (200, True, "general", []))
        code, r = self.req("POST", {"action": "add", "items": ["YouTube.com", "*.googlevideo.com", "youtube.com"]}, path="/api/vpn/exclusions")
        self.assertEqual((code, r["ok"], r["items"]), (200, True, ["youtube.com", "*.googlevideo.com"]))     # без повторов, строчные
        code, r = self.req("POST", {"action": "remove", "items": ["youtube.com"]}, path="/api/vpn/exclusions")
        self.assertEqual(r["items"], ["*.googlevideo.com"])
        code, r = self.req("POST", {"action": "mode", "mode": "selective"}, path="/api/vpn/exclusions")
        self.assertEqual((r["mode"], r["items"]), ("selective", []))                                       # у режима свой список
        self.assertIn("site-exclusions add youtube.com *.googlevideo.com", (d / "calls").read_text())
        st = vpn.exclusions(self.cfg)
        self.assertEqual((st["ok"], st["mode"]), (True, "selective"))
        r = vpn.change_exclusions(self.cfg, "mode", mode="general")
        self.assertEqual((r["ok"], r["mode"], r["items"]), (True, "general", ["*.googlevideo.com"]))

    def test_exclusions_bad_requests(self):
        for body in ({"action": "add", "items": ["bad domain"]}, {"action": "add", "items": ["a;b.com"]}, {"action": "add", "items": []},
                     {"action": "add", "items": ["x.com"] * 21}, {"action": "add", "items": "x.com"}, {"action": "mode", "mode": "all"},
                     {"action": "clear"}, {"action": "add", "items": ["x.com"], "mode": "general"}, {"action": "add", "items": ["-x.com"]}):
            self.assertEqual(self.req("POST", body, path="/api/vpn/exclusions")[0], 400, body)

    def test_parse_exclusions(self):
        out = ("\x1b[1mExclusions for SELECTIVE mode:\x1b[0m\nexample.com\n*.ytimg.com\n10.0.0.1\n\n"
               "> AdGuard VPN v1.9.4 is now available\nYou can update to the latest version by running `x update`\n")
        self.assertEqual(vpnd.parse_exclusions(out), ("selective", ["example.com", "*.ytimg.com", "10.0.0.1"]))
        self.assertEqual(vpnd.parse_exclusions("Exclusions for GENERAL mode:\n\n"), ("general", []))
        self.assertEqual(vpnd.parse_exclusions("You are not logged in"), (None, []))

    def test_site_from_user_text(self):
        for text, want in (("https://www.YouTube.com/watch?v=1", "youtube.com"), ("*.googlevideo.com", "*.googlevideo.com"),
                           ("http://user@host.example.org:8080/x", "host.example.org"), ("192.168.1.10", "192.168.1.10"),
                           ("bad domain", None), ("localhost", None), ("", None), ("a;b.com", None)):
            self.assertEqual(vpn.site(text), want, text)

    def test_wrapper_checks_sites(self):
        """Обёртка для службы: каждый сайт проверяется отдельно (adguardvpn-cli сам делит строку по пробелам)."""
        import re
        src = (Path(__file__).resolve().parents[1] / "system" / "vpn" / "slimhub-vpn-cli").read_text(encoding="utf-8")
        site = re.search(r"^SITE_RE='(.*)'$", src, re.M).group(1)
        ip = re.search(r"^IP_RE='(.*)'$", src, re.M).group(1)
        ok = lambda x: bool(re.fullmatch(site, x) or re.fullmatch(ip, x))      # noqa: E731
        self.assertTrue(all(ok(x) for x in ("youtube.com", "*.googlevideo.com", "a-b.example.co.uk", "10.0.0.1", "fe80::1")))
        self.assertFalse(any(ok(x) for x in ("bad domain", "a;b.com", "-x.com", "*.*.x.com", "x", "$(id).com")))

    def test_sudoers_allows_wrapper_actions(self):
        """Правило sudo и обёртка не расходятся: каждое действие службы разрешено (иначе «I'm sorry slimhub-vpn»)."""
        src = (Path(__file__).resolve().parents[1] / "system" / "vpn" / "sudoers").read_text(encoding="utf-8")
        for args in ("status", "connect -l *", "site-exclusions show", "site-exclusions mode general",
                     "site-exclusions mode selective", "site-exclusions add *", "site-exclusions remove *"):
            self.assertIn("/usr/local/sbin/slimhub-vpn-cli " + args, src)

    def test_launcher_client(self):
        self.set_state("connected")
        st = vpn.status(self.cfg)
        self.assertEqual((st["state"], st["connected"], st["location"]), ("connected", True, "FRANKFURT"))
        self.set_state("disconnected")
        r = vpn.switch(self.cfg, True, "DE")
        self.assertTrue(r["ok"])
        self.assertEqual(r["vpn"]["state"], "connected")

    def test_launcher_client_service_down(self):
        st = vpn.status({"api": f"http://127.0.0.1:{free_port()}"})
        self.assertIn(st["state"], ("not_installed", "error"))
        self.assertFalse(vpn.switch({"api": f"http://127.0.0.1:{free_port()}"}, True)["ok"])

    # ---- вход по коду устройства (QR и цифры в лаунчере) ----
    def login_setup(self, mode="ok", link_wait=5.0, ttl=60.0):
        d = self.wrapper.parent
        (d / "login_mode").write_text(mode + "\n")
        (d / "approve").unlink(missing_ok=True)
        (d / "calls").write_text("")
        self.set_state("nologin")
        self.srv.RequestHandlerClass.login = vpnd.LoginSession(self.srv.RequestHandlerClass.runner, ttl=ttl, link_wait=link_wait)
        self.addCleanup(self.login_cleanup)

    def login_cleanup(self):
        sess = self.srv.RequestHandlerClass.login
        sess.cancel()
        (self.wrapper.parent / "approve").write_text("x")      # подставная программа завершится сама
        self.wait_login(lambda r: r["state"] != "starting" and sess.proc is None, timeout=8, quiet=True)

    def wait_login(self, cond, timeout=6.0, quiet=False):
        import time
        end = time.time() + timeout
        r = None
        while time.time() < end:
            code, r = self.req("GET", path="/api/vpn/login")
            if code == 200 and cond(r):
                return r
            time.sleep(0.1)
        if not quiet:
            self.fail(f"состояние входа не наступило, последнее: {r}")
        return r

    def test_login_flow(self):
        self.login_setup("ok")
        self.assertEqual(self.req("GET", path="/api/vpn/login")[1]["state"], "idle")
        code, r = self.req("POST", {"action": "start"}, path="/api/vpn/login")
        self.assertEqual(code, 200)
        self.assertIn(r["state"], ("starting", "waiting"))
        r = self.wait_login(lambda r: r["state"] == "waiting")
        self.assertEqual((r["url"], r["code"]), ("https://auth.adguard.io/device_code?user_code=AB12-CD34", "AB12-CD34"))
        self.assertGreater(r["expires_at"], 0)
        self.assertNotIn("output", r)
        # второй start во время входа не запускает вторую программу
        code, r2 = self.req("POST", {"action": "start"}, path="/api/vpn/login")
        self.assertEqual((code, r2["code"]), (200, "AB12-CD34"))
        self.assertEqual((self.wrapper.parent / "calls").read_text().split().count("login"), 1)
        (self.wrapper.parent / "approve").write_text("x")
        r = self.wait_login(lambda r: r["state"] == "success")
        self.assertTrue(r["ok"])
        self.assertEqual(self.req("GET")[1]["state"], "disconnected")      # вход виден в обычном статусе

    def test_login_success_calls_on_success_once(self):
        self.login_setup("ok")
        hits = []
        self.srv.RequestHandlerClass.login.on_success = lambda: hits.append(1)
        self.req("POST", {"action": "start"}, path="/api/vpn/login")
        self.wait_login(lambda r: r["state"] == "waiting")
        self.assertEqual(hits, [])                                          # пока вход не завершён, подключения нет
        (self.wrapper.parent / "approve").write_text("x")
        self.wait_login(lambda r: r["state"] == "success")
        self.assertEqual(hits, [1])

    def test_login_failure_does_not_call_on_success(self):
        sess = vpnd.LoginSession(self.srv.RequestHandlerClass.runner, on_success=lambda: self.fail("не должно вызываться"))
        sess.gen, sess.state = 1, "waiting"
        sess._finish(1, "failed", "x")
        self.assertEqual(sess.state, "failed")

    def test_login_cancel_and_restart(self):
        self.login_setup("ok")
        self.req("POST", {"action": "start"}, path="/api/vpn/login")
        self.wait_login(lambda r: r["state"] == "waiting")
        code, r = self.req("POST", {"action": "cancel"}, path="/api/vpn/login")
        self.assertEqual((code, r["state"], r["url"], r["code"]), (200, "cancelled", None, None))
        sess = self.srv.RequestHandlerClass.login
        end = __import__("time").time() + 6
        while sess.proc is not None and __import__("time").time() < end:
            __import__("time").sleep(0.1)
        self.assertIsNone(sess.proc)                                        # программа завершилась по клавише x
        self.assertEqual(self.req("GET", path="/api/vpn/login")[1]["state"], "cancelled")
        self.req("POST", {"action": "start"}, path="/api/vpn/login")        # после отмены можно начать заново
        r = self.wait_login(lambda r: r["state"] == "waiting")
        self.assertEqual(r["code"], "AB12-CD34")

    def test_login_already_logged_in(self):
        self.login_setup("ok")
        self.set_state("disconnected")
        code, r = self.req("POST", {"action": "start"}, path="/api/vpn/login")
        self.assertEqual((code, r["state"]), (200, "success"))
        self.assertNotIn("login", (self.wrapper.parent / "calls").read_text().split())

    def test_login_no_link(self):
        self.login_setup("nolink", link_wait=1.0)
        self.req("POST", {"action": "start"}, path="/api/vpn/login")
        r = self.wait_login(lambda r: r["state"] == "failed", timeout=8)
        self.assertFalse(r["ok"])
        self.assertTrue(r["error"])

    def test_login_link_expired(self):
        self.login_setup("expired")
        self.req("POST", {"action": "start"}, path="/api/vpn/login")
        r = self.wait_login(lambda r: r["state"] == "expired")
        self.assertTrue(r["error"])

    def test_login_sudo_denied(self):
        self.login_setup("sudo")
        self.req("POST", {"action": "start"}, path="/api/vpn/login")
        r = self.wait_login(lambda r: r["state"] == "failed")
        self.assertIn("sudoers", r["error"])

    def test_login_not_installed(self):
        self.login_setup("ok")
        runner = self.srv.RequestHandlerClass.runner
        old = runner.cli
        runner.cli = "/nonexistent/adguardvpn-cli"
        try:
            code, r = self.req("POST", {"action": "start"}, path="/api/vpn/login")
        finally:
            runner.cli = old
        self.assertEqual((code, r["state"]), (503, "failed"))

    def test_login_bad_requests(self):
        self.login_setup("ok")
        for body in ({"action": "logout"}, {"action": "start", "x": 1}, {}, ["start"], {"action": "connect"}):
            self.assertEqual(self.req("POST", body, path="/api/vpn/login")[0], 400, body)
        self.assertEqual(self.req("POST", raw="start", headers={"Content-Type": "text/plain"}, path="/api/vpn/login")[0], 400)
        self.assertEqual(self.req("GET", headers={"Origin": "http://evil"}, path="/api/vpn/login")[0], 403)
        self.assertEqual(self.req("POST", {"action": "start"}, headers={"Host": "evil:1"}, path="/api/vpn/login")[0], 403)
        self.assertEqual(self.req("GET", path="/api/vpn/loginx")[0], 404)

    def test_login_launcher_client(self):
        self.login_setup("ok")
        r = vpn.login(self.cfg, "start")
        self.assertIn(r["state"], ("starting", "waiting"))
        self.wait_login(lambda r: r["state"] == "waiting")
        r = vpn.login(self.cfg, "status")
        self.assertEqual((r["state"], r["code"]), ("waiting", "AB12-CD34"))
        self.assertEqual(vpn.login(self.cfg, "cancel")["state"], "cancelled")
        self.assertEqual(vpn.login(self.cfg, "explode")["ok"], False)

    def test_login_client_service_down(self):
        r = vpn.login({"api": f"http://127.0.0.1:{free_port()}"}, "start")
        self.assertEqual((r["ok"], r["state"]), (False, "failed"))
        self.assertTrue(r["error"])


if __name__ == "__main__":
    unittest.main()
