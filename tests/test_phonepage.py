"""Страница для телефона: шифр на странице (JavaScript) и на ТВ (Python) совпадает, ссылка одноразовая, ошибки видны."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import backup, i18n, phonepage as pp, storages  # noqa: E402


class TestPage(unittest.TestCase):
    def setUp(self):
        self.got = []

        def submit(v):
            if v["pass"] == "bad":
                raise pp.PageError("не подошло")
            self.got.append(v)
        self.p = pp.PhonePage("Заголовок <b>", "под", [{"name": "user", "label": "Логин"}, {"name": "pass", "label": "Пароль", "secret": True},
                                                       {"name": "folder", "label": "Папка", "optional": True}],
                              submit, submit="Отправить", done="Готово", steps=["шаг", ("ссылка", "https://example.org/x")], port=0, lang="ru")
        self.p.start()
        self.addCleanup(self.p.stop)
        self.base = f"http://127.0.0.1:{self.p.bound}/pair?t={self.p.token}"

    def post(self, data, key=None, url=None):
        body = pp.b64(pp.seal(key or self.p.key, json.dumps(data).encode())).encode()
        try:
            with urlopen(Request(url or self.base, data=body), timeout=5) as r:
                return r.status, json.loads(r.read())
        except HTTPError as e:
            return e.code, json.loads(e.read())

    def test_key_is_only_in_the_fragment(self):
        page = urlopen(self.base, timeout=5).read().decode()
        self.assertTrue(self.p.url.endswith("#" + pp.b64(self.p.key)))
        self.assertNotIn(pp.b64(self.p.key), page)
        self.assertIn("Заголовок &lt;b&gt;", page)
        self.assertIn('href="https://example.org/x"', page)

    def test_error_then_success_then_closed(self):
        self.assertEqual(self.post({"user": "a", "pass": "bad"}), (200, {"ok": False, "done": False, "msg": "не подошло"}))
        self.assertFalse(self.post({"user": "", "pass": "x"})[1]["ok"])
        self.assertTrue(self.post({"user": " a ", "pass": " x ", "extra": "1"})[1]["done"])
        self.assertEqual(self.got, [{"user": "a", "pass": " x ", "folder": ""}])      # пароль не обрезаем
        self.assertEqual(self.post({"user": "a", "pass": "x"})[0], 410)

    def test_final_screens(self):
        self.assertNotIn("title", self.post({"user": "a", "pass": "bad"})[1])          # ошибку ввода можно исправить
        self.assertEqual(self.post({"user": "a", "pass": "x"}, key=b"0" * 16)[1]["title"], "Нет ключа шифрования")
        r = self.post({"user": "a", "pass": "x"})[1]
        self.assertEqual((r["ok"], r["title"]), (True, "Готово"))
        self.assertEqual(self.post({"user": "a", "pass": "x"})[1]["title"], "Ссылка устарела")
        with self.assertRaises(HTTPError) as e:
            urlopen(self.base, timeout=5)
        page = e.exception.read().decode()
        self.assertIn("<h2>Ссылка устарела</h2>", page)
        self.assertNotIn("<form", page)

    def test_wrong_key_and_link(self):
        self.assertEqual(self.post({"user": "a", "pass": "x"}, key=b"0" * 16)[0], 400)
        self.assertEqual(self.post({"user": "a", "pass": "x"}, url=self.base + "x")[0], 404)
        self.assertEqual(self.got, [])
        for _ in range(pp.TRIES):
            self.post({"user": "a", "pass": "x"}, key=b"0" * 16)
        self.assertEqual(self.post({"user": "a", "pass": "x"})[0], 410)

    @unittest.skipUnless(shutil.which("node"), "нужен node")
    def test_script_makes_what_python_opens(self):
        js = ("const crypto=require('crypto').webcrypto;const window={};const document={querySelector:()=>null,getElementById:()=>null};"
              + pp.SCRIPT + "for(const s of JSON.parse(process.argv[1]))console.log(window.slimSeal('" + pb64(self.p.key) + "',s));")
        texts = ["", "a", "пароль ü €", "x" * 31, "y" * 32, "z" * 1000]
        out = subprocess.run(["node", "-e", js, json.dumps(texts)], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([pp.unseal(self.p.key, pp.unb64(x)).decode() for x in out.stdout.split()], texts)

    @unittest.skipUnless(shutil.which("node"), "нужен node")
    def test_script_opens_what_python_seals(self):
        js = ("const crypto=require('crypto').webcrypto;const window={};const document={querySelector:()=>null,getElementById:()=>null};"
              + pp.SCRIPT + "for(const s of JSON.parse(process.argv[1]))console.log(JSON.stringify(window.slimOpen('" + pb64(self.p.key) + "',s)));")
        texts = ["", "a", "пароль ü €", "x" * 31, "y" * 32, "z" * 1000]
        sealed = [pp.b64(pp.seal(self.p.key, t.encode())) for t in texts]
        out = subprocess.run(["node", "-e", js, json.dumps(sealed)], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([json.loads(x) for x in out.stdout.splitlines()], texts)

    def test_localhost_becomes_reachable(self):
        with mock.patch.object(pp, "local_ip", lambda: "192.168.1.20"):
            self.assertEqual(pp.lan_url("http://localhost:8096/jf"), "http://192.168.1.20:8096/jf")
            self.assertEqual(pp.lan_url("https://jf.example.org"), "https://jf.example.org")


def pb64(b):
    return pp.b64(b)


class TestBackupPhone(unittest.TestCase):
    def test_every_field_has_a_label_and_hint(self):
        for lang in ("ru", "en", "de"):
            for what, kinds in storages.FIELDS.items():
                for spec in kinds.values():
                    for n, f in spec.items():
                        self.assertNotEqual(i18n.tr(lang, "phone.f." + n), "phone.f." + n)
                        if f.get("hint"):
                            self.assertNotEqual(i18n.tr(lang, "phone.h." + f["hint"]), "phone.h." + f["hint"])

    def test_recovery_key_comes_back_normalized(self):
        ph = storages.Phone()
        with mock.patch.object(pp, "PORT", 18420):
            r = ph.start({}, "key", None, "", None, backup.check_key)
        self.assertTrue(r["ok"], r)
        base = f"http://127.0.0.1:{ph.page.bound}/pair?t={ph.page.token}"
        send = lambda t: json.loads(urlopen(Request(base, data=pp.b64(pp.seal(ph.page.key, json.dumps({"key": t}).encode())).encode()), timeout=5).read())  # noqa: E731
        self.assertEqual(ph.poll()["state"], "wait")
        self.assertFalse(send("lake orbit")["ok"])
        self.assertTrue(send("Lake orbit MAPLE violin copper harbor")["ok"])
        self.assertEqual(ph.poll(), {"ok": True, "state": "ok", "result": {"key": "lake-orbit-maple-violin-copper-harbor"}})
        self.assertIsNone(ph.page)

    def keys_round(self, start_answer):
        calls = []

        def call(cfg, action, data=None, timeout=0):
            calls.append((action, data))
            return {"ok": True} if action == "cloud-keys" else start_answer
        ph = storages.Phone()
        with mock.patch.object(pp, "PORT", 18440), mock.patch.object(storages, "sudo", call):
            ph.start({}, "keys", "yandex", "Yandex Disk", "cloud-0123abcd")
            self.addCleanup(ph.stop)
            key = ph.page.key
            base = f"http://127.0.0.1:{ph.page.bound}/pair?t={ph.page.token}"
            body = pp.b64(pp.seal(key, json.dumps({"client_id": "abcdefgh", "client_secret": "s"}).encode())).encode()
            raw = urlopen(Request(base, data=body), timeout=5).read().decode()
            done = ph.poll()
        self.assertEqual(calls[1], ("cloud-start", {"kind": "yandex", "id": "cloud-0123abcd"}))
        return key, raw, done

    def test_keys_then_code_on_the_same_page(self):
        start = {"ok": True, "id": "cloud-0123abcd", "code": "h5nbcr6c", "url": "https://oauth.yandex.ru/device"}
        key, raw, done = self.keys_round(start)
        self.assertNotIn("h5nbcr6c", raw)                    # код идёт на телефон только зашифрованным
        step = json.loads(pp.unseal(key, pp.unb64(json.loads(raw)["next"])))
        self.assertEqual((step["code"], step["url"]), ("h5nbcr6c", "https://oauth.yandex.ru/device"))
        self.assertEqual(done["result"]["login"], {k: start[k] for k in ("id", "code", "url")})

    def test_keys_saved_even_if_code_fails(self):
        _, raw, done = self.keys_round({"ok": False, "error": "нет связи"})
        r = json.loads(raw)
        self.assertTrue(r["done"])
        self.assertNotIn("next", r)
        self.assertEqual(done["result"], {"ok": True})

    def test_cloud_error_is_shown_on_the_phone(self):
        ph = storages.Phone()
        with mock.patch.object(pp, "PORT", 18430), mock.patch.object(storages, "sudo", lambda *a, **k: {"ok": False, "error": "нет связи"}):
            ph.start({}, "form", "webdav", "WebDAV", None)
            base = f"http://127.0.0.1:{ph.page.bound}/pair?t={ph.page.token}"
            body = pp.b64(pp.seal(ph.page.key, json.dumps({"url": "https://x", "user": "u", "pass": "p"}).encode())).encode()
            r = json.loads(urlopen(Request(base, data=body), timeout=5).read())
        self.assertEqual((r["ok"], r["msg"]), (False, "нет связи"))
        ph.stop()


class TestKeyboardMode(unittest.TestCase):
    """Режим keep: телефон — клавиатура для входа в YouTube (voice/ytbrowser.py)."""

    def test_page_stays_open_and_sends_again(self):
        got = []
        p = pp.PhonePage("Клавиатура", "под", [{"name": "text", "label": "Текст", "optional": True},
                                                {"name": "enter", "label": "Далее", "type": "checkbox", "value": "1", "optional": True}],
                         lambda v: got.append(v) or "Введено", submit="Ввести", done="Готово", port=0, lang="ru", keep=True)
        p.start()
        self.addCleanup(p.stop)
        base = f"http://127.0.0.1:{p.bound}/pair?t={p.token}"
        page = urlopen(base, timeout=5).read().decode()
        self.assertIn('type="checkbox" name="enter" checked', page)
        for data in ({"text": "me@example.org", "enter": "1"}, {"text": "pa ss ", "enter": ""}, {"text": "", "enter": "1"}):
            body = pp.b64(pp.seal(p.key, json.dumps(data).encode())).encode()
            with urlopen(Request(base, data=body), timeout=5) as r:
                self.assertEqual(json.loads(r.read()), {"ok": True, "done": False, "msg": "Введено"})
        self.assertFalse(p.done)
        self.assertTrue(p.alive())
        self.assertEqual([g["text"] for g in got], ["me@example.org", "pa ss", ""])
        self.assertEqual([g["enter"] for g in got], ["1", "", "1"])
        poll = lambda: json.loads(urlopen(base + "&poll=1", timeout=5).read())      # noqa: E731
        self.assertEqual(poll(), {"final": False})
        self.assertIn('data-keep="1"', page)
        p.finish(True, "Вход выполнен", "Аккаунт N")
        self.assertEqual(poll(), {"final": True, "ok": True, "title": "Вход выполнен", "msg": "Аккаунт N"})
        body = pp.b64(pp.seal(p.key, json.dumps({"text": "ещё", "enter": ""}).encode())).encode()
        with urlopen(Request(base, data=body), timeout=5) as r:              # после итога ввод не принимается
            self.assertEqual(json.loads(r.read())["title"], "Вход выполнен")
        self.assertEqual(len(got), 3)
        bad = f"http://127.0.0.1:{p.bound}/pair?t=wrong&poll=1"
        with self.assertRaises(HTTPError):
            urlopen(bad, timeout=5)                                           # чужая ссылка итог не узнаёт


if __name__ == "__main__":
    unittest.main()
