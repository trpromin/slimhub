"""Голосовой поиск: разбор фраз, конец речи, поиск, обновление с откатом, порядок шагов. Без сети, микрофона и модели."""
import array
import io
import json
import math
import os
import random
import re
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from slimhub import i18n, quitkey  # noqa: E402
from slimhub.cinema.providers import ProviderError, youtube  # noqa: E402
from slimhub.cinema.player import build_argv  # noqa: E402
from slimhub.voice import capture, engine, intent, key, photosindex, remote, search, service, update, ytlogin  # noqa: E402

TILES = [{"id": "jf", "name": "Кинотеатр", "sub": "Jellyfin"}, {"id": "ff", "name": "Браузер", "sub": "Firefox"},
         {"id": "pf", "name": "Фотографии", "sub": "Immich"}]


class Env(unittest.TestCase):
    """Все каталоги пользователя — во временной папке."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {f"XDG_{k}_HOME": f"{self.tmp.name}/{k.lower()}" for k in ("CONFIG", "DATA", "CACHE", "STATE")}
        env["SWAYSOCK"] = ""
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        i18n.set_language("ru")


class TestIntent(unittest.TestCase):
    def go(self, text, lang="ru"):
        # микрофон нажат в Фильмотеке: названия разбираются и без слова «фильм»
        return intent.parse(text, lang, TILES, context="cinema")

    def test_youtube(self):
        for text, q in (("Покажи на ютубе уральские пельмени.", "уральские пельмени"), ("найди на YouTube видео про котов", "котов"),
                        ("включи музыку на ютюбе", "музыку"), ("ютьюб рецепты борща", "рецепты борща")):
            play = {"play": True} if text.startswith("включи") else {}
            self.assertEqual(self.go(text), {"kind": "youtube", "query": q, **play}, text)
        self.assertEqual(self.go("Suche auf YouTube nach Katzenvideos", "de")["query"], "katzenvideos")
        self.assertEqual(self.go("Show me funny cats on YouTube.", "en")["query"], "funny cats")
        self.assertEqual(self.go("открой ютуб"), {"kind": "youtube", "query": ""})

    def test_cinema(self):
        for text, q in (("Найди Интерстеллар", "интерстеллар"), ("найди фильм Маяк", "маяк"),
                        ("Найди в фильмотеке Любовь и голуби.", "любовь и голуби"), ("открой интерстеллар", "интерстеллар"),
                        ("Колючие джентльмены, удачи.", "джентльмены удачи"), ("Найди все матеки Любовь и колуби", "любовь и колуби"),
                        ("Найди фильматики Маяк", "маяк")):
            self.assertEqual(self.go(text), {"kind": "cinema", "query": q}, text)
        self.assertEqual(self.go("Suche den Film Das Boot", "de")["query"], "das boot")

    def test_settings_and_tiles(self):
        for text, target in (("открой настройки звука", "settings:sound"), ("настройки звука.", "settings:sound"),
                             ("Открой сетевые папки", "settings:shares"), ("включи блютус", "settings:bluetooth"),
                             ("открой браузер", "tile:ff"), ("открой фотографии", "tile:pf"), ("открой фильмотеку", "tile:jf")):
            self.assertEqual(self.go(text), {"kind": "go", "target": target}, text)
        self.assertEqual(self.go("Öffne die Netzwerkordner.", "de")["target"], "settings:shares")
        self.assertEqual(self.go("Open sound settings.", "en")["target"], "settings:sound")

    def test_power_only_opens_window(self):
        """Выключение голосом — только окно «Питание», команды выключения среди целей нет."""
        for text in ("выключи сервер", "перезагрузи сервер"):
            self.assertEqual(self.go(text), {"kind": "go", "target": "settings:power"})

    def test_vpn(self):
        for text, action, place in (("переключи VPN", "next", ""), ("Переключи ВПН.", "next", ""), ("смени страну", "next", ""),
                                    ("включи впн", "on", ""), ("выключи VPN", "off", ""), ("отключи ви пи эн", "off", ""),
                                    ("переключи страну на Германию", "country", "германию"), ("смени страну VPN на Нидерланды", "country", "нидерланды"),
                                    ("VPN Франкфурт", "country", "франкфурт"), ("впн на Голландию", "country", "голландию")):
            self.assertEqual(self.go(text), {"kind": "vpn", "action": action, "place": place}, text)
        self.assertEqual(self.go("switch VPN to France", "en"), {"kind": "vpn", "action": "country", "place": "france"})
        self.assertEqual(self.go("Schalte VPN aus", "de")["action"], "off")
        self.assertEqual(self.go("Land wechseln auf Polen", "de"), {"kind": "vpn", "action": "country", "place": "polen"})
        # окно настроек — не команда
        for text in ("открой впн", "открой настройки VPN"):
            self.assertEqual(self.go(text), {"kind": "go", "target": "settings:vpn"}, text)

    def test_vpn_place(self):
        from slimhub.voice import vpnvoice
        favs = [{"iso": "DE", "city": "Frankfurt", "country": "Germany", "connect": "FRANKFURT"},
                {"iso": "NL", "city": "Amsterdam", "country": "Netherlands", "connect": "AMSTERDAM"}]
        for text, connect in (("Германию", "FRANKFURT"), ("германии", "FRANKFURT"), ("Голландию", "AMSTERDAM"), ("франкфурт", "FRANKFURT"),
                              ("франции", "FR"), ("южную корею", "KR"), ("Америку", "US"), ("Germany", "FRANKFURT")):
            self.assertEqual(vpnvoice.find_place(text, "ru", favs)["connect"], connect, text)
        self.assertIsNone(vpnvoice.find_place("бутерброд", "ru", favs))
        self.assertIsNone(vpnvoice.find_place("франции", "ru", favs, [{"iso": "DE", "country": "Germany", "city": ""}]))     # нет у службы
        self.assertEqual(vpnvoice.find_place("Польшу", "de", favs)["name"], "Polen")
        self.assertEqual(vpnvoice.next_place(favs, "Frankfurt")["iso"], "NL")
        self.assertEqual(vpnvoice.next_place(favs, "AMSTERDAM")["iso"], "DE")
        self.assertEqual(vpnvoice.next_place(favs, "Paris")["iso"], "DE")
        self.assertIsNone(vpnvoice.next_place(favs[:1], "Frankfurt"))
        self.assertIsNone(vpnvoice.next_place([], None))

    def test_loose_command_words(self):
        for text, q in (("ну а покажи мне фильм Маяк пожалуйста", "маяк"), ("хочу глянуть Маяк", "маяк"), ("давай посмотрим Интерстеллар", "интерстеллар"),
                        ("открой мне Интерстеллар", "интерстеллар"), ("покажи в кинотеке Интерстеллар", "интерстеллар"),
                        ("найди в моей кинотеке Любовь и голуби", "любовь и голуби"), ("а зори здесь тихие", "а зори здесь тихие"),
                        ("найди Давай поженимся", "давай поженимся")):
            self.assertEqual(self.go(text), {"kind": "cinema", "query": q}, text)
        for text in ("открой кинотеку", "покажи мне кинотеку", "открой медиатеку"):
            self.assertEqual(self.go(text), {"kind": "go", "target": "tile:jf"}, text)
        self.assertEqual(self.go("can you show me Interstellar please", "en")["query"], "interstellar")

    def test_spoken_digits(self):
        """«Ноль ноль семь» ищется цифрами: 007 (а не буквами, которых нет в названии)."""
        for text, q in (("ноль ноль семь", "007"), ("найди ноль ноль семь", "007"), ("Ноль-ноль-семь.", "007"), ("найди 0 0 7", "007"),
                        ("двойной ноль семь", "007"), ("агент ноль ноль семь", "агент 007"), ("ноль ноль семь координаты скайфолл", "007 координаты скайфолл"),
                        ("найди брат 2", "брат 2"), ("двенадцать стульев", "двенадцать стульев")):
            self.assertEqual(self.go(text), {"kind": "cinema", "query": q}, text)
        self.assertEqual(self.go("double oh seven", "en")["query"], "007")
        self.assertEqual(intent.numbers_to_digits("00 7"), "007")
        self.assertEqual(intent.numbers_to_digits("часть 3 из 5"), "часть 3 из 5")

    def test_topic_is_not_title(self):
        """«Покажи фильм про агентов»: «про» — не часть запроса; «о» отбрасывается только после слова «фильм»."""
        for text, q in (("Покажи фильм про агентов", "агентов"), ("покажи про агентов", "агентов"), ("хочу посмотреть фильм о любви", "любви"),
                        ("найди о счастливчик", "о счастливчик"), ("найди фильм про остров сокровищ", "остров сокровищ"),
                        ("найди фильмы с участием Тома Хэнкса", "тома хэнкса"), ("найди фильм Маяк", "маяк")):
            with mock.patch.object(intent.morph, "nominative", lambda query, prep: query):     # падежи — test_morph.py
                self.assertEqual(self.go(text), {"kind": "cinema", "query": q}, text)
        self.assertEqual(self.go("show me a movie about spies", "en")["query"], "spies")
        self.assertEqual(self.go("zeig mir einen Film über Agenten", "de")["query"], "agenten")

    def test_weather(self):
        """Погода по смыслу: «что там на улице», «нужен ли зонт», день и тема вопроса."""
        for text, day, topic in (("что там на улице", "today", None), ("какая погода завтра", "tomorrow", None), ("нужен ли зонт", "today", "rain"),
                                 ("будет ли дождь в субботу", "wd5", "rain"), ("холодно сегодня?", "today", "cold"), ("что будет на выходных", "weekend", None),
                                 ("погода на неделю", "week", None), ("а что там завтра", "tomorrow", None), ("погода послезавтра", "after", None)):
            self.assertEqual(self.go(text), {"kind": "weather", "day": day, "topic": topic}, text)
        self.assertEqual(self.go("what is the weather tomorrow", "en")["day"], "tomorrow")
        self.assertEqual(self.go("wie wird das Wetter morgen", "de")["day"], "tomorrow")
        # с явным фильмом или песней — не погода
        self.assertEqual(self.go("найди фильм погода на завтра")["kind"], "cinema")
        self.assertEqual(self.go("найди фильм дождь")["kind"], "cinema")

    def test_outputs(self):
        for text, what, word in (("выведи звук на ресивер", "audio", "ресивер"), ("звук на колонку", "audio", "колонку"),
                                 ("переключи звук на телевизор", "audio", "телевизор"), ("выведи изображение на проектор", "picture", "проектор"),
                                 ("картинку на второй экран", "picture", "второй экран"), ("выведи на телевизор", "auto", "телевизор"),
                                 ("включи звук через наушники", "audio", "наушники")):
            self.assertEqual(self.go(text), {"kind": "output", "what": what, "word": word}, text)
        for text, kind in (("включи музыку на ютюбе", "youtube"), ("открой настройки звука", "go"), ("звук", "go"), ("включи музыку", "music")):
            self.assertEqual(self.go(text)["kind"], kind, text)

    def test_bluetooth_and_wifi(self):
        for text, action, typ in (("подключи колонку", "connect", "speaker"), ("подключи наушники", "connect", "headphones"),
                                  ("подключи по блютуз", "connect", None), ("добавь устройство", "scan", None),
                                  ("подключи новое устройство", "scan", None), ("найди новые наушники", "scan", "headphones"),
                                  ("добавь блютуз колонку", "scan", "speaker")):
            r = self.go(text)
            self.assertEqual((r["kind"], r["action"], r["type"]), ("bt", action, typ), text)
        self.assertEqual(self.go("подключи мои наушники sony")["word"], "наушники sony")
        for text in ("добавь сеть", "подключись к вайфаю", "найди сети", "подключи вайфай"):
            self.assertEqual(self.go(text), {"kind": "wifi", "action": "scan"}, text)
        self.assertEqual(self.go("открой вайфай"), {"kind": "go", "target": "settings:wifi"})
        self.assertEqual(self.go("включи блютус"), {"kind": "go", "target": "settings:bluetooth"})

    def test_empty(self):
        for text in ("", "...", "найди"):
            self.assertEqual(self.go(text), {"kind": "none"}, text)

    def test_targets_known_to_interface(self):
        js = (ROOT / "slimhub/web/voice.js").read_text(encoding="utf-8")
        block = js[js.index("const on = {"):js.index("}[id];")]
        for name in intent.SETTINGS:
            self.assertRegex(block, rf"\b{name}: \(\) =>")

    def test_play_or_show(self):
        """«включи/запусти» — запустить найденное, «найди/покажи» — только список."""
        for text in ("включи Алёша Попович", "запусти фильм Алёша Попович", "поставь Алёша Попович"):
            self.assertEqual(self.go(text), {"kind": "cinema", "query": "алёша попович", "play": True}, text)
        for text in ("покажи Алёша Попович", "найди фильм Алёша Попович", "Алёша Попович"):
            self.assertEqual(self.go(text), {"kind": "cinema", "query": "алёша попович"}, text)
        self.assertTrue(self.go("включи на ютубе котиков").get("play"))
        for text in ("покажи на ютубе котиков", "найди на ютубе как включить плиту"):
            self.assertNotIn("play", self.go(text), text)

    def test_photo_album_is_photos(self):
        for text in ("фотоальбом", "покажи фотоальбом", "альбом с фотографиями"):
            self.assertEqual(intent.parse(text, "ru", [], [], [])["kind"], "photos", text)
        albums = [{"id": "a1", "name": "Отпуск"}]
        self.assertEqual(intent.parse("фотоальбом Отпуск", "ru", [], [], albums)["album"]["id"], "a1")

    def test_more_setting_synonyms(self):
        for text, item in (("мелкий шрифт", "av.scale"), ("о сервере", "system.server"), ("расцветка", "home.theme")):
            self.assertEqual(self.go("настройки " + text).get("id"), item, text)

    def test_rank(self):
        lib = [{"name": n} for n in ("Маяк", "Матрица", "Матрица: Перезагрузка", "Любовь и голуби", "Тихая гавань", "Брат", "Брат 2",
                                     "Interstellar", "Кин-дза-дза!")]
        def names(q):
            return [x["name"] for x in intent.rank(q, lib)]
        self.assertEqual(names("любовь и колуби"), ["Любовь и голуби"])
        self.assertEqual(names("интерстеллар"), ["Interstellar"])
        self.assertEqual(names("матрица"), ["Матрица", "Матрица: Перезагрузка"])
        self.assertEqual(names("брат два")[0], "Брат 2")
        self.assertEqual(names("тихую гаван"), ["Тихая гавань"])
        self.assertEqual(names("смешные коты"), [])

    def test_hotwords_follow_language(self):
        self.assertIn("найди :3.0", intent.hotwords("ru"))
        self.assertNotIn("найди :3.0", intent.hotwords("de"))
        self.assertIn("Любовь и голуби :2.5", intent.hotwords("ru", ["Любовь и голуби"]))
        self.assertFalse([h for h in intent.hotwords("ru", ["a/b: c"]) if "/" in h or h.count(":") != 1])


def tone(seconds, db, seed=1):
    """Шум заданной громкости: s16le."""
    r = random.Random(seed)
    amp = 32768 * 10 ** (db / 20) * math.sqrt(3)
    return array.array("h", [int(max(-32767, min(32767, r.uniform(-amp, amp)))) for _ in range(int(seconds * capture.RATE))]).tobytes()


class TestCapture(unittest.TestCase):
    def run_ep(self, *parts):
        ep, data = capture.Endpoint(), b"".join(tone(*p) for p in parts)
        for i in range(0, len(data) - capture.FRAME * 2, capture.FRAME * 2):
            r = ep.feed(capture.level_db(data[i:i + capture.FRAME * 2]))
            if r:
                return r, ep.t, ep
        return None, ep.t, ep

    def test_end_after_silence(self):
        for noise, voice in ((-70, -25), (-50, -28), (-90, -40)):
            r, t, _ = self.run_ep((1, noise), (2, voice), (3, noise))
            self.assertEqual(r, "end", noise)
            self.assertAlmostEqual(t, 3 + capture.END_S, delta=0.25)

    def test_speech_from_first_frame(self):
        """Кнопку нажали уже говоря: шума комнаты в начале нет."""
        r, t, _ = self.run_ep((2, -25), (3, -65))
        self.assertEqual(r, "end")
        self.assertLess(t, 3.5)

    def test_pause_inside_phrase(self):
        r, t, _ = self.run_ep((0.5, -65), (1, -25), (0.6, -65), (1, -25), (2, -65))
        self.assertEqual(r, "end")
        self.assertGreater(t, 3.5)

    def test_silence_and_max(self):
        self.assertEqual(self.run_ep((8, -65))[0], "silence")
        self.assertEqual(self.run_ep((1, -65), (15, -25))[0], "max")

    def rec(self, data, **kw):
        with tempfile.NamedTemporaryFile(suffix=".raw") as f:
            f.write(data)
            f.flush()
            return capture.record("x", kw.get("stop") or threading.Event(), kw.get("finish") or threading.Event(),
                                  argv=["cat", f.name])

    def test_record(self):
        pcm, meta = self.rec(tone(1, -65) + tone(1.5, -25) + tone(2, -65))
        self.assertEqual(meta["reason"], "end")
        self.assertAlmostEqual(len(pcm) / 2 / capture.RATE, 1.5 + capture.PRE_S + capture.END_S, delta=0.3)

    def test_errors(self):
        for data, code in ((b"", "no_mic"), (bytes(capture.RATE * 2), "no_mic"), (tone(1, -65), "silence")):
            with self.assertRaises(capture.CaptureError) as e:
                self.rec(data)
            self.assertEqual(e.exception.code, code)

    def test_stop(self):
        ev = threading.Event()
        ev.set()
        self.assertEqual(self.rec(tone(1, -25), stop=ev), (b"", {"reason": "stop"}))


class TestRemote(unittest.TestCase):
    def test_press_and_release(self):
        log = []
        r = remote.Remote(lambda: log.append("press"), lambda: log.append("release"))
        for s in ("connected", "opening", "streaming", "connected", "opening", "disconnected"):
            r.handle(s)
        self.assertEqual(log, ["press", "release", "press", "release"])

    def test_own_open_is_not_press(self):
        log = []
        r = remote.Remote(lambda: log.append("press"), lambda: log.append("release"))
        r.opened = True
        for s in ("opening", "streaming", "connected"):
            r.handle(s)
        self.assertEqual(log, ["release"])
        r.handle("opening")
        self.assertEqual(log, ["release", "press"])

    def remote_with_device(self):
        log = []
        r = remote.Remote(lambda: log.append("press"), lambda: log.append("release"))
        sent = []
        r._write = lambda dev, data: sent.append(data.hex()) or True
        chars = {remote.TX: "/d/s/tx", remote.RX: "/d/s/rx", remote.CTL: "/d/s/ctl"}
        dev = r.devices["/d"] = remote.Device("/d", "G20S PRO", "9E:02", chars)
        r.handle("connected", "/d")
        return r, dev, log, sent

    def test_adpcm(self):
        a = remote.Adpcm()
        pcm = array.array("h")
        pcm.frombytes(a.decode(bytes([0x77] * 64)))     # все шаги вверх: растёт и упирается в предел
        self.assertEqual(len(pcm), 128)
        self.assertTrue(all(x <= y for x, y in zip(pcm, pcm[1:])))
        self.assertEqual(pcm[-1], 32767)
        a.reset()
        self.assertEqual(array.array("h", a.decode(b"@")).tolist(), [7, 8])      # старший полубайт первым
        self.assertEqual((a.pred, a.index), (8, 1))

    def test_g20s_frames_of_any_size_reach_recording(self):
        """G20S Pro сообщает frame_size 20, а шлёт по 128 байт: звук не должен теряться (как было с ATVVoice)."""
        r, dev, log, _ = self.remote_with_device()
        r.ctl(dev, bytes.fromhex("0b010002010014000000"))
        self.assertEqual(dev.caps["frame_size"], 20)
        s = r.stream()
        r.ctl(dev, bytes.fromhex("04010229"))           # нажали кнопку микрофона
        self.assertEqual(log, ["press"])
        r.audio(dev, bytes(range(128)))
        r.audio(dev, bytes(20))
        self.assertEqual(len(os.read(s.fileno(), 65536)), (128 + 20) * 4)
        s.close()
        self.assertIsNone(r.sink)

    def test_remote_second_press_and_stop(self):
        r, dev, log, sent = self.remote_with_device()
        r.ctl(dev, bytes.fromhex("04010229"))
        r.ctl(dev, bytes.fromhex("0401022a"))           # ещё раз во время записи: новый поток
        self.assertEqual(log, ["press", "press"])
        r.close(r.info())
        self.assertEqual(sent, ["0d2a"])
        r.ctl(dev, bytes.fromhex("0000"))
        self.assertEqual(log, ["press", "press", "release"])
        r.audio(dev, bytes(128))                        # после остановки звук не пишется

    def test_start_search_opens_mic(self):
        r, dev, log, sent = self.remote_with_device()
        r.ctl(dev, bytes([remote.START_SEARCH]))
        self.assertEqual((sent, log), (["0c00"], ["press"]))
        r.ctl(dev, bytes.fromhex("04000201"))
        self.assertEqual(log, ["press"])                # AUDIO_START в ответ на наш MIC_OPEN — не новое нажатие

    def test_own_open_from_screen(self):
        r, dev, log, sent = self.remote_with_device()
        self.assertTrue(r.open(r.info()))
        r.ctl(dev, bytes.fromhex("04000201"))
        self.assertEqual((sent, log), (["0c00"], []))


ROWS = [(".youtube.com", "TRUE", "/", "TRUE", "1900000000", "SAPISID", "abc/def"),
        (".youtube.com", "TRUE", "/", "TRUE", "1900000000", "LOGIN_INFO", "xyz"),
        (".google.com", "TRUE", "/", "TRUE", "1900000000", "SID", "g1"),
        ("accounts.google.com", "FALSE", "/", "TRUE", "0", "LSID", "l1"),
        (".bank.example", "TRUE", "/", "TRUE", "1900000000", "session", "secret")]


class TestYouTubeLogin(unittest.TestCase):
    def test_netscape_keeps_only_youtube_and_google(self):
        out = ytlogin.netscape(ROWS)
        self.assertIn(".youtube.com\tTRUE\t/\tTRUE\t1900000000\tSAPISID\tabc/def\n", out)
        self.assertIn("accounts.google.com\tFALSE", out)
        self.assertNotIn("bank", out)
        self.assertNotIn("evil", ytlogin.netscape([(".youtube.com", "TRUE", "/", "TRUE", "0", "x", "a\tevil")]))

    def test_signed_in(self):
        self.assertTrue(ytlogin.signed_in(ROWS))
        self.assertFalse(ytlogin.signed_in([r for r in ROWS if r[5] != "SAPISID"]))
        self.assertFalse(ytlogin.signed_in([(".google.com", "TRUE", "/", "TRUE", "0", "SAPISID", "x")]))   # нужен youtube.com

    def answer(self, data):
        r = mock.MagicMock()
        r.read.return_value = json.dumps(data).encode()
        r.__enter__.return_value = r
        return r

    def test_account_name(self):
        menu = {"actions": [{"openPopupAction": {"popup": {"multiPageMenuRenderer": {"header": {"activeAccountHeaderRenderer": {
            "accountName": {"simpleText": "Домашний"}, "channelHandle": {"simpleText": "@home"}}}}}}}]}
        with mock.patch("urllib.request.urlopen", return_value=self.answer(menu)) as op:
            self.assertEqual(ytlogin.account_name(ytlogin.netscape(ROWS)), "Домашний")
        req = op.call_args[0][0]
        self.assertTrue(req.get_header("Authorization").startswith("SAPISIDHASH "))
        self.assertIn("SAPISID=abc/def", req.get_header("Cookie"))
        self.assertNotIn("SID=g1", req.get_header("Cookie"))      # cookies Google на youtube.com не уходят
        with mock.patch("urllib.request.urlopen", return_value=self.answer({"actions": [{"signInEndpoint": {}}]})):
            with self.assertRaises(ytlogin.CookieError):
                ytlogin.account_name(ytlogin.netscape(ROWS))

    def test_save_status_logout_and_ytdlp_gets_cookies(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("slimhub.config.config_dir", return_value=Path(d) / "c"), \
                mock.patch("slimhub.config.data_dir", return_value=Path(d) / "d"):
            self.assertFalse(ytlogin.status()["signedIn"])
            ytlogin.profile_dir().mkdir(parents=True)
            ytlogin.save(ytlogin.netscape(ROWS), "Домашний")
            self.assertEqual(ytlogin.status(), {"signedIn": True, "name": "Домашний"})
            self.assertEqual(os.stat(youtube.cookies_path()).st_mode & 0o777, 0o600)
            seen = {}

            def fake_popen(argv, **kw):
                seen["argv"] = argv
                raise OSError("stop")
            with mock.patch("subprocess.Popen", fake_popen), self.assertRaises(ProviderError):
                youtube.run(["x"], 5, exe="/bin/true")
            self.assertIn("--cookies", seen["argv"])
            ytlogin.logout()
            self.assertFalse(ytlogin.status()["signedIn"])
            self.assertFalse(ytlogin.profile_dir().exists())      # профиль окна входа тоже удалён

    def test_login_window_result(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("slimhub.config.state_dir", return_value=Path(d)):
            lg = ytlogin.Login()
            lg.proc = mock.MagicMock()
            lg.proc.poll.return_value = None
            self.assertEqual(lg.poll()["state"], "wait")
            lg.proc.poll.return_value = 0
            ytlogin.write_result("ok", "Домашний")
            self.assertEqual((lg.poll()["state"], ytlogin.Login.poll(lg)["state"]), ("ok", "ok"))
            lg.proc = mock.MagicMock()
            lg.proc.poll.return_value = 0
            ytlogin.result_file().unlink()
            self.assertEqual(lg.poll()["state"], "cancel")          # окно закрылось без итога

    def test_slimtube_recent_and_search(self):
        events = []
        v = service.Voice(lambda kind, d: events.append((kind, d)))
        recent = [{"id": "abcdefghijk", "name": "Видео", "seconds": 60}]
        with mock.patch.object(youtube.YouTubeSource, "recent", return_value=recent), \
                mock.patch.object(service.ytlogin, "status", return_value={"signedIn": False, "name": ""}):
            self.assertEqual(v.call("tube", {"view": "recent"}), {"ok": True})
        d = events[-1][1]
        self.assertEqual((d["step"], d["mode"], d["kind"], d["home"], d["view"]), ("results", "tube", "youtube", True, "recent"))
        self.assertEqual(d["items"][0]["source"], "youtube")
        started = []
        with mock.patch.object(v, "_search", lambda s: started.append((s.mode, s.kind, s.query))):
            self.assertEqual(v.call("tube", {"q": "  котики   смешные "}), {"ok": True})
            time.sleep(0.2)
        self.assertEqual(started, [("tube", "youtube", "котики смешные")])

    def test_slimtube_pages_are_separate(self):
        """«Рекомендации» и «Недавние» — разные страницы: видео одной на другую не попадают."""
        events = []
        v = service.Voice(lambda kind, d: events.append(d))
        with mock.patch.object(youtube.YouTubeSource, "recent", return_value=[{"id": "abcdefghijk", "name": "A"}]), \
                mock.patch.object(service, "rec_cache", return_value={"ts": time.time(), "items": [{"id": "zzzzzzzzzzz", "name": "Z"}]}), \
                mock.patch.object(service.ytlogin, "status", return_value={"signedIn": True, "name": "N"}):
            for args, view, vid in (({}, "recs", "zzzzzzzzzzz"), ({"view": "recent"}, "recent", "abcdefghijk"), ({"view": "?"}, "recs", "zzzzzzzzzzz")):
                v.call("tube", args)
                self.assertEqual((events[-1]["view"], [x["id"] for x in events[-1]["items"]]), (view, [vid]))

    def test_slimtube_recommendations(self):
        events = []
        v = service.Voice(lambda kind, d: events.append((kind, d)))
        recent = [{"id": "abcdefghijk", "name": "Видео", "seconds": 60}]
        recs = [{"id": "zzzzzzzzzzz", "name": "Совет", "seconds": 61}]
        with tempfile.TemporaryDirectory() as d, mock.patch("slimhub.config.state_dir", return_value=Path(d)), \
                mock.patch.object(youtube.YouTubeSource, "recent", return_value=recent), \
                mock.patch.object(service.ytlogin, "status", return_value={"signedIn": True, "name": "N"}), \
                mock.patch.object(service.update, "summary", return_value={"youtube": True, "ready": True}), \
                mock.patch.object(youtube, "recommended", return_value=recs) as rec:
            v.tube()                                    # кэша нет: экран сразу, рекомендации догружаются
            self.assertTrue(events[0][1]["recLoading"])
            for _ in range(50):
                if len(events) > 1:
                    break
                time.sleep(0.05)
            d1 = events[-1][1]
            self.assertEqual(([x["id"] for x in d1["items"]], d1["recLoading"], d1["home"], d1["view"]),
                             (["zzzzzzzzzzz"], False, True, "recs"))
            rec.reset_mock()
            events.clear()
            v.tube()                                    # кэш свежий: без нового запроса к YouTube
            time.sleep(0.2)
            self.assertEqual((len(events), rec.call_count, events[0][1]["recLoading"]), (1, 0, False))
        with mock.patch.object(service.ytlogin, "status", return_value={"signedIn": False, "name": ""}), \
                mock.patch.object(youtube.YouTubeSource, "recent", return_value=[]):
            events.clear()
            v.tube()
            self.assertTrue(events[0][1]["needLogin"])

    def test_service_routes_account_actions(self):
        with mock.patch.object(ytlogin, "status", return_value={"signedIn": False, "name": ""}):
            v = service.Voice(lambda *a: None)
            self.assertEqual(v.call("account", {}), {"signedIn": False, "name": "", "ok": True})


PEOPLE = [{"id": "p1", "name": "Маша"}, {"id": "p2", "name": "Анна Петрова"}, {"id": "p3", "name": "Papa"}]
PH_ALBUMS = [{"id": "a1", "name": "Отпуск в Крыму"}, {"id": "a2", "name": "Новый год"}]
LIB = [{"id": "1", "name": "Пираты Карибского моря", "cast": ["Джонни Депп", "Орландо Блум"],
        "overview": "Капитан Джек Воробей ищет сокровища на острове."},
       {"id": "2", "name": "Челюсти", "cast": ["Рой Шайдер"], "overview": "Гигантская белая акула нападает на пляж курортного городка."},
       {"id": "3", "name": "Форрест Гамп", "cast": ["Том Хэнкс"], "overview": "История простого человека, который бежал через всю Америку."}]


class TestMusicPhotosIntent(unittest.TestCase):
    def p(self, text, context=None, lang="ru"):
        return intent.parse(text, lang, TILES, PEOPLE, PH_ALBUMS, context)

    def test_music(self):
        self.assertEqual(self.p("включи песню группа крови"), {"kind": "music", "query": "группа крови", "play": True})
        self.assertEqual(self.p("найди в музыке земфира"), {"kind": "music", "query": "земфира", "play": False})
        self.assertEqual(self.p("включи музыку"), {"kind": "music", "query": "", "play": True})
        self.assertEqual(self.p("play the song yesterday", lang="en"), {"kind": "music", "query": "yesterday", "play": True})
        self.assertEqual(self.p("spiele das lied 99 luftballons", lang="de")["query"], "99 luftballons")
        self.assertEqual(self.p("альбом the dark side of the moon")["query"], "the dark side of the moon")   # не альбом фото

    def test_photos(self):
        r = self.p("покажи фото с машей за 2021 год")
        self.assertEqual((r["kind"], r["person"]["id"], r["year"], r["album"]), ("photos", "p1", 2021, None))
        self.assertEqual(self.p("покажи фото с анной петровой")["person"]["id"], "p2")       # падежи обоих слов
        self.assertEqual(self.p("фото где анна")["person"]["id"], "p2")                     # только имя
        self.assertEqual(self.p("открой альбом отпуск в крыму")["album"]["id"], "a1")
        self.assertEqual(self.p("альбом новый год")["album"]["id"], "a2")                   # без слова «фото»
        self.assertEqual(self.p("фотографии 2019 года")["year"], 2019)
        self.assertEqual(self.p("zeige fotos mit papa", lang="de")["person"]["id"], "p3")
        r = self.p("фото кота")
        self.assertEqual((r["person"], r["album"], r["year"], r["query"]), (None, None, None, "кота"))

    def test_numbers_said_as_words(self):
        for text, want in (("агент ноль ноль семь", "агент 007"), ("фото две тысячи девятнадцатого года", "фото 2019 года"),
                           ("тысяча девятьсот восемьдесят четыре", "1984"), ("nineteen eighty four", "1984"),
                           ("two thousand nineteen", "2019"), ("один девять восемь четыре", "1984"),
                           ("сто один далматинец", "101 далматинец"), ("двадцать один", "21"), ("без чисел", "без чисел")):
            self.assertEqual(intent.numbers_to_digits(text), want, text)
        lib = [{"id": "1", "name": "007: Координаты «Скайфолл»"}, {"id": "2", "name": "Двенадцать стульев"},
               {"id": "3", "name": "Один дома"}, {"id": "4", "name": "1984"}]
        self.assertEqual([x["id"] for x in intent.rank("ноль ноль семь", lib)], ["1"])
        self.assertEqual([x["id"] for x in intent.rank("двенадцать стульев", lib)], ["2"])     # словами в названии — тоже
        self.assertEqual([x["id"] for x in intent.rank("один дома", lib)], ["3"])
        self.assertEqual(self.p("фото две тысячи двадцать шестого года")["year"], 2026)

    def test_album_by_one_word(self):
        albums = [{"id": "a1", "name": "Отпуск в Швейцарии"}, {"id": "a2", "name": "Мамина мама и бабушка"}]
        for text, aid in (("фото швейцарии", "a1"), ("фотографии из швейцарии", "a1"), ("покажи фото отпуска", "a1"),
                          ("альбом мамина мама", "a2")):
            self.assertEqual(intent.parse(text, "ru", [], [], albums)["album"]["id"], aid, text)
        self.assertIsNone(intent.parse("фото кота", "ru", [], [], albums)["album"])

    def test_context_where_mic_was_pressed(self):
        self.assertEqual(self.p("земфира", context="music")["kind"], "music")
        self.assertEqual(self.p("открой настройки звука", context="music"), {"kind": "go", "target": "settings:sound"})
        self.assertEqual(self.p("маша 2020", context="photos")["person"]["id"], "p1")
        self.assertEqual(self.p("найди маяк")["kind"], "none")                                # без слова «фильм» — не Фильмотека
        self.assertEqual(self.p("найди маяк", context="cinema")["kind"], "cinema")
        self.assertEqual(self.p("покажи на ютубе котов", context="music")["kind"], "youtube")

    def test_cinema_actor_and_plot(self):
        self.assertEqual(intent.rank_actor("с джонни деппом", LIB), ("Джонни Депп", [LIB[0]]))
        self.assertEqual(intent.rank_actor("где играет том хэнкс", LIB)[0], "Том Хэнкс")
        self.assertEqual(intent.rank_actor("маяк", LIB), ("", []))
        self.assertEqual([x["id"] for x in intent.rank_plot("про акулу на пляже", LIB)], ["2"])
        self.assertEqual([x["id"] for x in intent.rank_plot("остров сокровища", LIB)], ["1"])
        self.assertEqual(intent.rank_plot("про", LIB), [])                                   # одни служебные слова

    def test_library_cache_keeps_overview_and_cast(self):
        it = {"id": "1", "type": "Movie", "name": "X", "overview": "о" * 900,
              "people": [{"name": "Актёр", "type": "Actor"}, {"name": "Режиссёр", "type": "Director"}]}
        d = search.slim_lib(it)
        self.assertEqual((len(d["overview"]), d["cast"]), (search.OVERVIEW_MAX, ["Актёр"]))
        self.assertNotIn("cast", search.slim(it))                                            # наружу не отдаются

    def test_search_adds_actor_and_plot_matches(self):
        s = search.Search(mock.MagicMock(), out=lambda d: None)
        s.library = lambda conf, prov: LIB
        prov = mock.MagicMock()
        prov.caps.return_value = {}
        r = s.one({"id": "jf"}, prov, "с джонни деппом")
        self.assertEqual((r[0]["id"], r[0]["why"]), ("1", {"actor": "Джонни Депп"}))
        r = s.one({"id": "jf"}, prov, "челюсти")
        self.assertEqual((r[0]["id"], "why" in r[0]), ("2", False))                         # по названию — без why


class TestMusicPhotosLaunch(unittest.TestCase):
    def setUp(self):
        self.v = service.Voice(lambda *a: None)
        self.spawned = []
        for target, value in ((service.actions, "spawn"), (service.actions, "goto_workspace")):
            m = mock.patch.object(target, value, side_effect=lambda *a, n=value: self.spawned.append((n, a)))
            m.start()
            self.addCleanup(m.stop)
        for m in (mock.patch.object(service.shutil, "which", return_value="/usr/local/bin/x"),
                  mock.patch.object(service.photosindex, "cached", return_value={"people": PEOPLE, "albums": PH_ALBUMS}),
                  mock.patch.object(service.photosindex, "get", return_value={"people": PEOPLE, "albums": PH_ALBUMS}),
                  mock.patch("slimhub.config.load_settings", return_value={"tiles": [{"target": "slimhub-music", "ws": 12}]})):
            m.start()
            self.addCleanup(m.stop)

    def act(self, phrase):
        s = service.Session("search", "remote")
        self.v.session, s.phrase = s, phrase
        events = []
        self.v.push = lambda kind, d: events.append(d)
        self.v._act(s)
        return events

    def test_music_starts_with_query(self):
        self.act("включи песню группа крови")
        self.assertIn(("goto_workspace", (12,)), self.spawned)
        argv = next(a[0] for n, a in self.spawned if n == "spawn")
        self.assertEqual(argv[:2], ["slimhub-music", "--voice"])
        self.assertEqual(json.loads(argv[2]), {"q": "группа крови", "play": True})

    def test_photos_open_filter(self):
        self.act("фото с машей 2019 года")
        argv = next(a[0] for n, a in self.spawned if n == "spawn")
        self.assertEqual(argv[:2], ["slimhub-photos", "--open"])
        self.assertEqual(json.loads(argv[2]), {"person": "p1", "name": "Маша", "year": 2019})
        self.assertIn(("goto_workspace", (4,)), self.spawned)                               # стол по умолчанию

    def test_photos_not_found_and_missing(self):
        ev = self.act("фото кота")
        self.assertEqual((ev[-1]["step"], ev[-1]["code"]), ("error", "photos_nothing"))
        with mock.patch.object(service.shutil, "which", return_value=None):
            ev = self.act("включи песню х")
        self.assertEqual(ev[-1]["code"], "music_missing")
        self.assertFalse([1 for n, a in self.spawned if n == "spawn"])

    def test_device_command_reaches_screen(self):
        """Команда устройства уходит экрану, а не становится «Команда не распознана»; потом — назад, где нажали кнопку."""
        commands = {"tv": [{"id": "k1", "name": "Подсветка", "phrases": [], "two": False}]}
        with mock.patch.object(service.irblaster, "commands", return_value=commands), \
                mock.patch.object(service.devnames, "voice", return_value=[]):
            for phrase, kind in (("выключи подсветку телевизора", "ircmd"), ("включи на телевизоре свет сзади", "ircmd_ask")):
                self.v.prev_ws = 3
                ev = self.act(phrase)
                self.assertEqual((ev[-1]["step"], ev[-1]["cmd"]["kind"]), ("device", kind))
                self.assertEqual(self.v.prev_ws, 3)

    def test_every_kind_is_handled(self):
        """Вид команды, который понимает разбор, должен быть известен и службе."""
        import re
        root = Path(service.__file__).parent
        kinds = {k for f in ("intent", "control", "naming", "devcmd", "tvintent")
                 for k in re.findall(r'"kind": "(\w+)"', (root / (f + ".py")).read_text(encoding="utf-8"))}
        own = {"none", "go", "music", "photos", "tv", "vpn", "volume", "media", "cinema", "youtube"}
        self.assertEqual(kinds - own - set(service.SCREEN_KINDS), set())

    def test_search_buttons_of_unknown_screen(self):
        def press(action, q):
            self.spawned.clear()
            events = []
            self.v.push = lambda kind, d: events.append(d)
            with mock.patch.object(service.threading, "Thread") as th:
                self.assertTrue(self.v.call(action, {"q": q})["ok"])
            th.call_args.kwargs["target"](*th.call_args.kwargs["args"])
            return next((a[0] for n, a in self.spawned if n == "spawn"), None), events
        argv, _ = press("music", "интерстеллар")
        self.assertEqual((argv[0], json.loads(argv[2])), ("slimhub-music", {"q": "интерстеллар", "play": False}))
        argv, _ = press("photos", "Маша 2019")
        self.assertEqual((argv[0], json.loads(argv[2])), ("slimhub-photos", {"person": "p1", "name": "Маша", "year": 2019}))
        argv, ev = press("photos", "интерстеллар")
        self.assertEqual((argv, ev[-1]["code"]), (None, "photos_nothing"))
        self.assertFalse(self.v.call("music", {"q": " "})["ok"])

    def test_context_from_focused_window(self):
        tree = {"nodes": [{"nodes": [{"focused": True, "app_id": "io.github.trpromin.slimhub.music"}]}]}
        with mock.patch.object(service.actions, "swaymsg", return_value=json.dumps(tree)):
            self.assertEqual(self.v._focused_app(), "io.github.trpromin.slimhub.music")


class TestPhotosIndex(unittest.TestCase):
    def test_refresh_cache_and_names(self):
        from slimhub.photos import immich as im
        with tempfile.TemporaryDirectory() as d, mock.patch("slimhub.config.config_dir", return_value=Path(d)), \
                mock.patch("slimhub.config.state_dir", return_value=Path(d)):
            self.assertIsNone(photosindex.refresh())                                         # нет входа
            (Path(d) / "photos.json").write_text(json.dumps({"server": "http://x", "token": "t"}), encoding="utf-8")
            with mock.patch.object(im.Client, "people", return_value=[{"id": "p1", "name": "Маша"}]), \
                    mock.patch.object(im.Client, "albums", return_value=[{"id": "a1", "n": "Дача"}]):
                d1 = photosindex.get()
            self.assertEqual((d1["people"], d1["albums"]), ([{"id": "p1", "name": "Маша"}], [{"id": "a1", "name": "Дача"}]))
            self.assertEqual(photosindex.names(), ["Маша", "Дача"])
            with mock.patch.object(im.Client, "people", side_effect=im.ImmichError("network")):
                self.assertEqual(photosindex.get(max_age=0)["people"], [{"id": "p1", "name": "Маша"}])   # сбой — прежние


class TestKey(Env):
    def test_binding(self):
        self.assertEqual(key.keysyms({}), ["XF86Search"])
        self.assertEqual(key.keysyms({"voice": False}), [])
        self.assertEqual(key.keysyms({"keys": {"voice": ["F9", "v"]}}), ["F9"])      # буква в sway не привязывается
        self.assertEqual(key.keysyms({"keys": {"voice": ["F9", None], "quit": ["F9", None]}}), [])
        self.assertTrue(key.sync({})["ok"])
        text = key.conf_path().read_text(encoding="utf-8")
        self.assertIn("bindsym --no-repeat --no-warn XF86Search exec", text)
        self.assertNotIn('"', text)         # кавычки в привязке теряются (см. outputs/menukey.py)
        self.assertEqual(key.saved(), ["XF86Search"])
        key.sync({"voice": False})
        self.assertEqual(key.saved(), [])
        self.assertIn("include ~/.config/slimhub/sway-voice.conf", (ROOT / "system/sway.conf").read_text(encoding="utf-8"))
        self.assertTrue(quitkey.KEYSYM_RE.match("XF86Search"))


FLAT = {"entries": [{"id": "abcdefghijk", "title": "Видео", "channel": "Канал", "duration": 125.0}, None,
                    {"id": "UCxxxxxxxxxxxxxxxxxxxxxx", "title": "Канал целиком"}]}


class TestYouTube(Env):
    def tool(self, out, code=0, err=""):
        p = Path(self.tmp.name) / "yt-dlp"
        p.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > " + self.tmp.name + "/args\ncat <<'EOF'\n" + out + "\nEOF\necho \"" + err + "\" >&2\nexit " + str(code) + "\n")
        p.chmod(0o755)
        return str(p)

    def test_search(self):
        r = youtube.search("--exec rm; котики", 5, exe=self.tool(json.dumps(FLAT)), lang="ru")
        self.assertEqual([(x["id"], x["name"], x["tagline"], x["seconds"]) for x in r], [("abcdefghijk", "Видео", "Канал", 125)])
        args = Path(self.tmp.name, "args").read_text().splitlines()
        self.assertEqual(args[-2:], ["--", "ytsearch5:--exec rm; котики"])      # запрос не становится параметром
        self.assertIn("--ignore-config", args)

    def test_errors(self):
        for err, code in (("ERROR: Unable to download API page: Unable to connect to proxy", "network"),
                          ("ERROR: Sign in to confirm you're not a bot", "bot"), ("ERROR: Private video", "private"),
                          ("ERROR: Sign in to confirm your age", "age"), ("ERROR: nsig extraction failed", "youtube")):
            with self.assertRaises(ProviderError) as e:
                youtube.search("x", exe=self.tool('{"entries": [null]}', 1, err))
            self.assertEqual(e.exception.code, code, err)

    def test_stop(self):
        p = Path(self.tmp.name) / "slow"
        p.write_text("#!/bin/sh\nexec sleep 30\n")
        p.chmod(0o755)
        ev = threading.Event()
        threading.Timer(0.3, ev.set).start()
        t0 = time.monotonic()
        with self.assertRaises(ProviderError) as e:
            youtube.search("x", exe=str(p), stop=ev)
        self.assertEqual(e.exception.code, "stopped")
        self.assertLess(time.monotonic() - t0, 3)

    def test_resolve(self):
        d = {"id": "abcdefghijk", "title": "Видео", "duration": 60, "requested_formats": [
            {"url": "https://v/1", "vcodec": "avc1", "acodec": "none", "height": 1080, "http_headers": {"User-Agent": "UA", "Cookie": "x"}},
            {"url": "https://a/1", "vcodec": "none", "acodec": "opus"}]}
        with mock.patch.object(youtube, "probe", return_value=0) as pr:
            r = youtube.resolve("abcdefghijk", exe=self.tool(json.dumps(d)))
            self.assertEqual((r["url"], r["audio"], r["headers"], r["badge"]), ("https://v/1", "https://a/1", {"User-Agent": "UA"}, "1080p"))
            self.assertEqual(sorted(c.args for c in pr.call_args_list),        # проверены оба потока, без cookies
                             [("https://a/1", {"User-Agent": "UA"}), ("https://v/1", {"User-Agent": "UA"})])
            d["requested_formats"][0]["url"] = "file:///etc/passwd"
            with self.assertRaises(ProviderError):
                youtube.resolve("abcdefghijk", exe=self.tool(json.dumps(d)))
            with self.assertRaises(ProviderError):
                youtube.resolve("--help", exe="/bin/false")

    def ways(self, *, errors=(), denied=(), cookies=True):
        """Какие пути пробует resolve: errors — yt-dlp отвечает ошибкой, denied — адрес есть, но поток не отдаётся."""
        calls = []

        def fake_run(args, timeout, exe=None, stop=None, account=True):
            way = "fast" if args[:2] == youtube.FAST_ARGS else "plain" if account and youtube.cookies_path().is_file() else "anon"
            calls.append(way)
            if way in errors:
                raise ProviderError("age", way)
            return {"requested_formats": [{"url": f"https://v/{way}", "vcodec": "vp9", "height": 720},
                                          {"url": f"https://a/{way}", "acodec": "opus", "vcodec": "none"}],
                    "id": "abcdefghijk", "title": "T", "duration": 10}
        youtube.cookies_path().parent.mkdir(parents=True, exist_ok=True)
        youtube.cookies_path().unlink(missing_ok=True)
        if cookies:
            youtube.cookies_path().write_text("# cookies", encoding="utf-8")
        with mock.patch.object(youtube, "run", fake_run), \
                mock.patch.object(youtube, "probe", lambda url, h: 403 if url.rsplit("/", 1)[1] in denied else 0):
            try:
                return calls, youtube.resolve("abcdefghijk")["url"].rsplit("/", 1)[1]
            except ProviderError as e:
                return calls, e.code

    def test_resolve_ways(self):
        with mock.patch.object(youtube, "_anon_until", 0.0):
            self.assertEqual(self.ways(cookies=False), (["anon"], "anon"))
            self.assertEqual(self.ways(), (["fast"], "fast"))
            self.assertEqual(self.ways(errors=["fast"]), (["fast", "plain"], "plain"))
            self.assertEqual(self.ways(errors=["fast", "plain"]), (["fast", "plain"], "age"))   # без входа не поможет
            self.assertEqual(self.ways(denied=["fast", "anon"]), (["fast", "anon"], "refused"))
            self.assertEqual(self.ways(denied=["anon"], cookies=False), (["anon"], "refused"))
            # Адрес есть, а поток не отдаётся: раньше видео просто не открывалось. Теперь — без входа, и это запоминается
            self.assertEqual(self.ways(denied=["fast"]), (["fast", "anon"], "anon"))
            self.assertEqual(self.ways(denied=["fast"]), (["anon"], "anon"))
            self.assertEqual(self.ways(errors=["anon"]), (["anon", "fast"], "fast"))            # закрытое видео — со входом

    def test_fast_path_keeps_video_page(self):
        self.assertNotIn("player_skip", " ".join(youtube.FAST_ARGS))        # без страницы нет visitor ID и номера аккаунта

    def test_run_without_account(self):
        youtube.cookies_path().parent.mkdir(parents=True, exist_ok=True)
        youtube.cookies_path().write_text("# cookies", encoding="utf-8")
        for account in (True, False):
            youtube.run(["x"], 5, exe=self.tool("{}"), account=account)
            self.assertEqual("--cookies" in Path(self.tmp.name, "args").read_text().splitlines(), account)

    def server(self, status):
        """Сервер потоков: status(путь) → код ответа. Возвращает адрес и список запросов."""
        seen = []

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("Range"), self.headers.get("User-Agent")))
                self.send_response(status(self.path))
                self.send_header("Content-Length", "4")
                self.end_headers()
                self.wfile.write(b"data")

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}", seen

    def test_playable(self):
        base, seen = self.server(lambda p: 403 if p == "/bad" else 206)
        v, bad = {"url": base + "/v", "http_headers": {"User-Agent": "UA"}}, {"url": base + "/bad"}
        self.assertTrue(youtube.playable(v, {"url": base + "/a"}))
        self.assertEqual(sorted(seen), [("/a", "bytes=0-", "UA"), ("/v", "bytes=0-", "UA")])     # как запрашивает mpv
        self.assertFalse(youtube.playable(v, bad))                          # звук не отдаётся — тоже отказ
        self.assertFalse(youtube.playable(bad, None))
        self.assertTrue(youtube.playable({"url": "http://127.0.0.1:1/v"}, None))      # нет связи — решает плеер

    def test_playable_waits_for_preroll(self):
        ready = time.time() + 1
        base, seen = self.server(lambda p: 206 if time.time() >= ready else 403)
        self.assertTrue(youtube.playable({"url": base + "/v", "available_at": ready}, None))
        self.assertEqual(len(seen), 2)
        ev = threading.Event()
        threading.Timer(0.3, ev.set).start()
        ready, t0 = time.time() + 20, time.monotonic()
        with self.assertRaises(ProviderError) as e:                         # «Назад» во время ожидания
            youtube.playable({"url": base + "/v", "available_at": ready}, None, ev)
        self.assertEqual(e.exception.code, "stopped")
        self.assertLess(time.monotonic() - t0, 3)
        t0 = time.monotonic()
        self.assertFalse(youtube.playable({"url": base + "/v", "available_at": ready + 600}, None))     # слишком долго
        self.assertLess(time.monotonic() - t0, 3)

    def test_player_audio(self):
        self.assertIn("--audio-files-append=https://a,b/1", build_argv("mpv", "https://v", "/s", 0, "", "", "", "ru", audio="https://a,b/1"))

    def test_player_starts_playing_without_tracks_to_choose(self):
        self.assertIn("--pause=yes", build_argv("mpv", "https://v", "/s", 0, "", "", "", "ru"))       # Jellyfin: сначала дорожки
        self.assertIn("--pause=no", build_argv("mpv", "https://v", "/s", 0, "", "", "", "ru", pause=False))

    def test_quality(self):
        self.assertIn("[height<=720]", youtube.video_format(720))
        self.assertEqual(youtube.video_format(999), youtube.FORMAT)          # неизвестное значение — 1080p
        with mock.patch("slimhub.config.load_settings", return_value={"ytQuality": 480}):
            self.assertEqual(youtube.quality(), 480)
        with mock.patch("slimhub.config.load_settings", return_value={"ytQuality": "x"}):
            self.assertEqual(youtube.quality(), 1080)

    def test_recent(self):
        s = youtube.YouTubeSource({"id": "yt"})
        self.assertEqual(s.cmd_items({})["items"], [])
        s.remember({"id": "abcdefghijk", "name": "A"})
        s.remember({"id": "bbbbbbbbbbb", "name": "B"})
        s.remember({"id": "abcdefghijk", "name": "A"})
        self.assertEqual([x["name"] for x in s.cmd_items({})["items"]], ["A", "B"])


class TestSearch(Env):
    def run_search(self, sources, query):
        out = []
        search.Search(sources, out.append).cinema(query)
        return out

    def sources(self, provs):
        class Fake:
            data = {"sources": [{"id": k, "type": getattr(p, "T", "x"), "name": k.upper()} for k, p in provs.items()]}
            instances = provs

            def cmd_search(self, a):
                return {"items": self.instances[a["source"]].found(a["query"])}
        return Fake()

    def prov(self, items=(), caps=None, fail=None, login=False):
        class P:
            def caps(self): return caps or {}
            def needs_login(self): return login
            def image_key(self): return "k"
            def image(self, p, params): return (b"x", "image/jpeg")
            def cmd_views(self, a):
                if fail:
                    raise ProviderError(fail)
                return {"views": [{"id": "v", "kind": "movies"}]}
            def cmd_items(self, a): return {"items": list(items)}
            def found(self, q): return [{"id": "s1", "name": "найдено: " + q}]
        return P()

    def test_mixed_sources(self):
        lib = [{"id": "1", "type": "Movie", "name": "Маяк", "year": 2023, "poster": "/p?tag=1", "secret": "x"}, {"id": "2", "name": "Орбита"}]
        out = self.run_search(self.sources({"a": self.prov(lib), "b": self.prov(caps={"search": True}), "c": self.prov(fail="network"),
                                            "d": self.prov(login=True)}), "маяг")
        by = {d["source"]: d for d in out if "source" in d}
        self.assertEqual([x["name"] for x in by["a"]["items"]], ["Маяк"])
        self.assertNotIn("secret", by["a"]["items"][0])
        self.assertEqual(by["b"]["items"][0]["name"], "найдено: маяг")
        self.assertEqual(by["c"]["error"], "network")
        self.assertNotIn("d", by)
        self.assertIn({"done": True, "sources": 3}, out)
        self.assertEqual([list(d["img"]) for d in out if "img" in d], [["a|1"]])
        self.assertEqual(search.titles(), ["Маяк", "Орбита"])

    def test_cache_survives_outage(self):
        self.run_search(self.sources({"a": self.prov([{"id": "1", "name": "Маяк"}])}), "маяк")
        with mock.patch.object(search, "CACHE_S", 0):
            out = self.run_search(self.sources({"a": self.prov(fail="network")}), "маяк")
        self.assertEqual(out[0]["items"][0]["name"], "Маяк")

    def test_read_only(self):
        """Поиск не пишет cinema.json: файл принадлежит Фильмотеке."""
        p = Path(self.tmp.name) / "cinema.json"
        p.write_text('{"server": "http://x", "token": "t"}')
        search.ReadOnlySources(p)
        self.assertEqual(p.read_text(), '{"server": "http://x", "token": "t"}')


class TestUpdate(Env):
    def setUp(self):
        super().setUp()
        self.said = []

    def up(self):
        return update.Updater(lambda *a: self.said.append(a))

    def mk(self, name, version, py=update.PY):
        d = update.root() / "versions" / f"{name}-{version}"
        d.mkdir(parents=True)
        return {"version": version, "path": str(d), "py": py}

    def patched(self, versions, check=None):
        def install(dest, *a):
            dest.mkdir(parents=True)
        return [mock.patch.object(update, "model_latest", lambda mid: {"version": f"{mid}-{versions['model']}", "tag": "t", "id": mid}),
                mock.patch.object(update, "STT_VERSION", versions["stt"]),
                mock.patch.object(update, "model_install", install), mock.patch.object(update, "make_venv", install),
                mock.patch.object(update, "stt_check", check or (lambda p, m, mid: {})),
                mock.patch.dict(update.NEED_FREE, {k: 0 for k in update.NAMES}),
                mock.patch.dict(update.MODELS, {k: dict(m, need=0) for k, m in update.MODELS.items()}),
                mock.patch("builtins.print")]

    def speech(self, u, versions, check=None, missing=False):
        ps = self.patched(versions, check)
        for p in ps:
            p.start()
        try:
            u.speech(missing)
        finally:
            for p in ps:
                p.stop()
        u.clean()
        u.save()

    def versions(self):
        return {n: c["version"] for n, c in update.state()["components"].items()}

    def switch(self, mid, check=None):
        ps = self.patched({"model": "1", "stt": "1"}, check)
        for p in ps:
            p.start()
        try:
            u = self.up()
            u.switch(mid)
        finally:
            for p in ps:
                p.stop()
        u.clean()
        u.save()

    def test_model_is_not_updated_and_library_is_pinned(self):
        self.speech(self.up(), {"model": "1", "stt": "1"})
        self.assertTrue(update.summary()["ready"])
        self.speech(self.up(), {"model": "2", "stt": "1"})
        self.assertEqual(self.versions(), {"model": "parakeet3-1", "stt": "1"})

        def bad(python, model, mid):        # новая версия библиотеки из Slimhub не проходит проверку
            if "stt-2" in python:
                raise update.UpdateError("check", "bad")
        self.speech(self.up(), {"model": "1", "stt": "2"}, bad)
        self.assertEqual(self.versions()["stt"], "1")
        self.assertEqual(update.state()["errors"]["stt"]["code"], "check")
        self.speech(self.up(), {"model": "1", "stt": "3"}, bad)
        self.assertEqual(self.versions()["stt"], "3")
        self.assertEqual(update.state()["errors"], {})

    def test_switch_models(self):
        self.speech(self.up(), {"model": "1", "stt": "1"})
        self.switch("gigaam3")
        st = update.state()
        self.assertEqual((st["active"], st["components"]["model"]["id"]), ("gigaam3", "gigaam3"))
        self.assertEqual(sorted(st["models"]), ["gigaam3", "parakeet3"])     # прежняя остаётся скачанной
        self.assertTrue(all(Path(m["path"]).is_dir() for m in st["models"].values()))

        def bad(python, model, mid):
            raise update.UpdateError("check", "bad")
        self.switch("parakeet2", bad)       # не прошла проверку: рабочей остаётся прежняя, лишнее удалено
        st = update.state()
        self.assertEqual(st["active"], "gigaam3")
        self.assertEqual(update.summary()["modelError"], {"id": "parakeet2", "code": "check"})
        self.assertNotIn("parakeet2", st["models"])
        self.assertFalse((update.root() / "versions" / "model-parakeet2-1").exists())

        with mock.patch.object(update, "model_install") as again:       # скачанную повторно не качаем
            self.switch("parakeet3")
            again.assert_not_called()
        self.assertEqual(update.state()["active"], "parakeet3")
        self.assertIsNone(update.summary()["modelError"])
        self.assertFalse(update.remove_model("parakeet3"))              # выбранную удалить нельзя
        self.assertTrue(update.remove_model("gigaam3"))
        self.assertEqual(list(update.state()["models"]), ["parakeet3"])

    def test_install_without_model(self):
        u = self.up()
        u.use_default(False)
        self.speech(u, {"model": "1", "stt": "1"})
        s = update.summary()
        self.assertEqual((s["noModel"], s["ready"], list(self.versions())), (True, False, ["stt"]))
        self.assertFalse(any(m["active"] or m["installed"] for m in s["models"]))
        self.speech(self.up(), {"model": "1", "stt": "1"})          # ночной запуск модель не качает
        self.assertEqual(list(self.versions()), ["stt"])

        def bad(python, model, mid):
            raise update.UpdateError("check", "bad")
        self.switch("gigaam3", bad)
        self.assertEqual((update.state()["noModel"], update.state()["active"]), (True, None))
        self.switch("gigaam3")
        self.assertEqual((update.state()["noModel"], update.state()["active"]), (False, "gigaam3"))
        u = self.up()
        u.use_default(False)                    # повторный install.sh --no-voice выбранную не трогает
        self.assertEqual(u.st["active"], "gigaam3")

    def test_default_model_after_no_voice(self):
        u = self.up()
        u.use_default(False)
        u.use_default(True)
        self.speech(u, {"model": "1", "stt": "1"})
        self.assertEqual(update.state()["active"], "parakeet3")
        self.assertTrue(update.summary()["ready"])

    def test_old_state_is_default_model(self):
        u = self.up()
        u.st["components"] = {"model": self.mk("model", "v3-1")}
        u.save()
        st = update.state()
        self.assertEqual((st["active"], st["components"]["model"]["id"]), ("parakeet3", "parakeet3"))
        self.assertIn("parakeet3", st["models"])

    def test_missing_only_and_python_change(self):
        u = self.up()
        u.st["components"] = {"model": self.mk("model", "1"), "stt": self.mk("stt", "1", py="3.0")}
        u.save()
        self.assertFalse(update.summary()["ready"])     # окружение от прежнего Python
        self.speech(self.up(), {"model": "2", "stt": "1"}, missing=True)
        self.assertEqual(self.versions(), {"model": "1", "stt": "1"})
        self.assertTrue(update.summary()["ready"])

    def test_timer_respects_youtube_switch(self):
        for value, only_missing in ((False, True), (True, False)):
            with mock.patch.object(update.config, "load_settings", lambda: {"youtubeUpdate": value}), \
                    mock.patch.object(update, "media_busy", lambda: False), mock.patch.object(update.os, "nice"), \
                    mock.patch.object(update.Updater, "run", return_value=True) as run:
                update.locked_run(False, timer=True)
                run.assert_called_once_with(only_missing)

    def test_offline_is_not_an_error(self):
        u = self.up()
        u.st["components"] = {"model": self.mk("model", "1")}
        def down():
            raise update.UpdateError("network")
        u.prepare("model", down, None, False)
        self.assertEqual(u.st["errors"], {})
        with mock.patch("builtins.print"):
            u.prepare("stt", down, None, False)
        self.assertEqual(u.st["errors"]["stt"]["code"], "network")

    def test_youtube_keeps_old(self):
        u = self.up()
        u.st["components"] = {"youtube": self.mk("youtube", "1")}
        def check(dest):
            if dest.name == "youtube-2":
                raise update.UpdateError("check", "x")
        with mock.patch.object(update, "youtube_latest", lambda: {"version": "2"}), mock.patch.object(update, "youtube_check", check), \
                mock.patch.object(update, "make_venv", lambda d, p: d.mkdir()), mock.patch("builtins.print"):
            u.youtube(False)
        self.assertEqual(self.versions(), {"youtube": "1"})
        self.assertEqual(u.st["bad"]["youtube"]["version"], "2")

    def test_model_archive(self):
        arc = io.BytesIO()
        with tarfile.open(fileobj=arc, mode="w:bz2") as t:
            for n in ("m/tokens.txt", "m/encoder.int8.onnx", "m/encoder.int8.weights", "m/test_wavs/en.wav", "m/run.sh", "m/../../evil.onnx"):
                i = tarfile.TarInfo(n)
                i.size = 1
                t.addfile(i, io.BytesIO(b"x"))
        dest = update.root() / "versions" / "model-x"
        update.root().mkdir(parents=True)
        def fake(url, part, tag, tell):
            part.write_bytes(arc.getvalue())
        with mock.patch.object(update, "download", fake):
            update.model_install(dest, {"tag": "t", "id": "parakeet3"}, lambda *a: None)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["encoder.int8.onnx", "encoder.int8.weights", "evil.onnx", "tokens.txt"])
        self.assertEqual([p.name for p in Path(self.tmp.name).rglob("evil.onnx")], ["evil.onnx"])   # только внутри папки модели

    def test_running_needs_live_process(self):
        update._write(update.root() / "run.json", {"name": "model", "step": "download", "pid": 999999999})
        self.assertIsNone(update.running())

    def test_samples(self):
        for name in update.CHECKS:
            self.assertGreater((update.SAMPLES / name).stat().st_size, 20000)


class TestService(Env):
    def setUp(self):
        super().setUp()
        self.events = []
        self.v = service.Voice(lambda k, d: self.events.append((k, json.loads(json.dumps(d)))))
        self.v.tiles = TILES
        self.v.remote.info = lambda: None
        self.text = "найди маяк"
        self.lines = [{"source": "a", "name": "Дом", "items": [{"id": "1", "type": "Movie", "name": "Маяк"}]}, {"done": True, "sources": 1},
                      {"img": {"a|1": "k"}}]
        for p in (mock.patch.object(service, "installed", lambda: True),
                  mock.patch.object(update, "summary", lambda: {"ready": True, "youtube": True, "running": None, "errors": {}}),
                  mock.patch.object(capture, "default_source", lambda: "mic"),
                  mock.patch.object(capture, "record", self.record),
                  mock.patch.object(self.v.engine, "warm", lambda: None),
                  mock.patch.object(self.v.engine, "recognize", lambda pcm, hot, stop: {"text": self.text, "ms": 5}),
                  mock.patch.object(self.v, "search_argv", self.argv)):
            p.start()
            self.addCleanup(p.stop)
        self.wait_finish = False

    def record(self, source, stop, finish, on_level=None, stream=None):
        if self.wait_finish:
            finish.wait(3)
        return b"\0\0", {"seconds": 1, "peak": -20, "reason": "end"}

    def argv(self, s):
        code = "import sys,time\nfor l in sys.argv[1:]:\n print(l,flush=True)\n"
        return [sys.executable, "-c", code, *[json.dumps(x) for x in self.lines]]

    def steps(self):
        out = []
        for k, d in self.events:
            if k == "voice" and (not out or out[-1] != d["step"]):
                out.append(d["step"])
        return out

    def until(self, step, timeout=6):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            last = [d for k, d in self.events if k == "voice"]
            if last and last[-1]["step"] == step:
                return last[-1]
            time.sleep(0.02)
        self.fail(f"нет шага {step}: {self.steps()}")

    def test_search(self):
        self.text = "покажи на ютубе маяк"
        self.v.press("key")
        d = self.until("results")
        self.assertEqual(self.steps(), ["listen", "recog", "search", "results"])
        self.assertEqual((d["query"], d["items"][0]["sourceName"]), ("маяк", "Дом"))
        time.sleep(0.3)
        self.assertIn(("voiceImg", {"a|1": "k"}), self.events)

    def test_cinema_opens_app(self):
        """«Найди фильм маяк»: запрос передаётся «Фильмотеке»."""
        self.text = "найди фильм маяк"
        with mock.patch.object(service.shutil, "which", lambda x: "/usr/bin/" + x), \
                mock.patch.object(service.actions, "goto_workspace") as ws, mock.patch.object(service.actions, "spawn") as spawn:
            self.v.press("key")
            self.until("opened")
            time.sleep(0.2)
        ws.assert_called_with(service.CINEMA_WS)
        self.assertEqual(spawn.call_args[0][0], ["slimhub-cinema", "--voice", '{"q": "маяк"}'])

    def test_nothing_and_no_source(self):
        self.text = "покажи на ютубе маяк"
        self.lines = [{"source": "a", "name": "Дом", "items": []}, {"done": True, "sources": 1}]
        self.v.press("key")
        self.assertEqual(self.until("error")["code"], "nothing")
        self.lines = [{"done": True, "sources": 0}]
        self.v.call("retry", {})
        time.sleep(0.5)
        self.assertEqual(self.until("error")["code"], "no_source")

    def test_youtube_error(self):
        self.text = "покажи на ютубе котов"
        self.lines = [{"source": "youtube", "name": "YouTube", "error": "bot"}, {"done": True, "sources": 1}]
        self.v.press("key")
        self.assertEqual(self.until("error")["code"], "yt_bot")

    def test_go(self):
        self.text = "открой настройки звука"
        self.v.press("key")
        self.assertEqual(self.until("go")["target"], "settings:sound")
        self.assertIsNone(self.v.session)

    def test_second_press_finishes(self):
        self.text = "покажи на ютубе маяк"
        self.wait_finish = True
        self.v.press("remote")
        self.until("listen")
        self.v.press("remote")
        self.until("results")
        self.assertEqual(self.steps().count("listen"), 1)

    def test_close_stops_everything(self):
        self.wait_finish = True
        self.v.press("remote")
        self.until("listen")
        self.v.call("close", {})
        self.v.on_remote_release()
        n = len(self.events)
        time.sleep(0.4)
        self.assertEqual(len(self.events), n)       # после закрытия экран сам не открывается

    def test_slow_search_times_out(self):
        self.text = "покажи на ютубе маяк"
        self.v.search_argv = lambda s: ["sleep", "30"]
        with mock.patch.object(service, "SEARCH_S", 0.4):
            self.v.press("key")
            self.assertEqual(self.until("error")["code"], "timeout")

    def test_crash_shows_error(self):
        with mock.patch.object(self.v.engine, "recognize", side_effect=RuntimeError("x")), self.assertLogs(level="ERROR"):
            self.v.press("key")
            self.assertEqual(self.until("error")["code"], "internal")

    def test_engine_error(self):
        with mock.patch.object(self.v.engine, "recognize", side_effect=engine.EngineError("timeout")):
            self.v.press("key")
            self.assertEqual(self.until("error")["code"], "stt_timeout")

    def test_check_mode_does_not_search(self):
        self.text = "найди фильм маяк"
        self.v.call("start", {"mode": "check"})
        d = self.until("check")
        self.assertEqual((d["device"], d["understood"]["kind"]), ("mic", "cinema"))
        self.assertNotIn("search", self.steps())

    def test_disabled(self):
        with mock.patch.object(service, "enabled", lambda: False):
            self.v.press("key")
        self.assertEqual(self.events, [])

    def test_every_error_has_text(self):
        js = (ROOT / "slimhub/web/voice.js").read_text(encoding="utf-8")
        block = js[js.index("const ERR = {"):js.index("const SETUP_ERR")]
        src = (ROOT / "slimhub/voice/service.py").read_text(encoding="utf-8")
        codes = set(re.findall(r'self\.error\(s, "(\w+)"', src)) | {"no_mic", "silence", "no_parec", "stt_broken", "stt_timeout", "stt_not_installed"}
        codes |= {"yt_" + c for c, _ in youtube.ERRORS} | {"yt_timeout", "yt_youtube", "yt_not_installed", "yt_empty"}
        for c in {c for c in codes if not c.endswith("_")}:      # «stt_» + код: приставки, а не коды
            self.assertRegex(block, rf"\b{c}: ", c)


if __name__ == "__main__":
    unittest.main()
