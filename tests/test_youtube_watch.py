"""Отметки просмотра YouTube (SlimTube): позиция по id, «начато» и «просмотрено» в карточках, продолжение с места остановки.
Запуск: python3 -m unittest tests.test_youtube_watch -v"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from slimhub.cinema.providers import youtube  # noqa: E402

A, B, C, D = "aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc", "ddddddddddd"


class FakePlayer:
    def __init__(self):
        self.kw = None

    def play_url(self, item, url, **kw):
        self.kw = kw
        return {"ok": True}


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(youtube, "_watch_file", return_value=Path(self.tmp.name) / "youtube-watch.json")
        p.start()
        self.addCleanup(p.stop)

    def mark(self, vid, seconds=600, **extra):
        return youtube.watch_mark([dict({"id": vid, "seconds": seconds, "played": False, "progress": 0}, **extra)])[0]

    def test_started_and_watched(self):
        youtube.watch_save(A, 150, 600)
        youtube.watch_save(B, 580, 600)
        a, b, c = self.mark(A), self.mark(B), self.mark(C)
        self.assertEqual((a["played"], a["progress"]), (False, 25))
        self.assertEqual(a["positionTicks"], 150 * youtube.TICKS)
        self.assertEqual((b["played"], b["progress"]), (True, 0))
        self.assertEqual((c["played"], c["progress"]), (False, 0))

    def test_first_seconds_and_unknown_length_are_ignored(self):
        youtube.watch_save(A, 4, 600)
        youtube.watch_save(B, 100, 0)
        self.assertEqual(youtube.watch_load(), {})

    def test_progress_stays_inside_1_99(self):
        youtube.watch_save(A, 10, 100000)
        self.assertEqual(self.mark(A, 100000)["progress"], 1)
        youtube.watch_save(B, 539, 600)             # 89,8%: ещё не просмотрено
        self.assertEqual(self.mark(B)["progress"], 90)
        self.assertFalse(self.mark(B)["played"])

    def test_live_has_no_marks(self):
        youtube.watch_save(A, 150, 600)
        self.assertFalse(self.mark(A, live=True)["played"])
        self.assertEqual(self.mark(A, live=True)["progress"], 0)

    def test_resume_position(self):
        youtube.watch_save(A, 150, 600)
        youtube.watch_save(B, 590, 600)
        self.assertEqual(youtube.watch_start(A), 150 - youtube.WATCH_BACK)
        self.assertEqual(youtube.watch_start(B), 0)         # просмотренное — с начала
        self.assertEqual(youtube.watch_start(C), 0)

    def test_keeps_newest(self):
        with mock.patch.object(youtube, "WATCH_KEEP", 2), mock.patch.object(youtube.time, "time", side_effect=[1, 2, 3]):
            for v in (A, B, C):
                youtube.watch_save(v, 100, 600)
        self.assertEqual(set(youtube.watch_load()), {B, C})

    def test_play_resumes_and_saves(self):
        src = youtube.YouTubeSource({"id": "youtube"})
        youtube.watch_save(A, 200, 600)
        res = {"item": {"name": "t", "tagline": "k"}, "badge": "", "url": "u", "headers": {}, "duration": 600, "audio": None}
        pl = FakePlayer()
        with mock.patch.object(youtube, "resolve", return_value=res), mock.patch.object(src, "remember"):
            src.play(pl, A, False)
            self.assertEqual(pl.kw["start_sec"], 200 - youtube.WATCH_BACK)
            src.play(pl, A, True)
            self.assertEqual(pl.kw["start_sec"], 0)
        pl.kw["report"]("stopped", 300.0, False, {"duration": 600})
        self.assertEqual(youtube.watch_load()[A]["pos"], 300)
        pl.kw["report"]("progress", 450.0, False, {"EventName": "Pause"})        # паузы не пишем
        self.assertEqual(youtube.watch_load()[A]["pos"], 300)
        pl.kw["report"]("progress", 450.0, False, {"EventName": "TimeUpdate"})
        self.assertEqual(youtube.watch_load()[A]["pos"], 450)

    def test_recent_is_marked_but_stored_clean(self):
        src = youtube.YouTubeSource({"id": "youtube"})
        with mock.patch.object(youtube.YouTubeSource, "_file", return_value=Path(self.tmp.name) / "recent.json"):
            src.remember({"id": A, "name": "x", "seconds": 600, "played": False, "progress": 0})
            youtube.watch_save(A, 300, 600)
            self.assertEqual(src.recent()[0]["progress"], 50)
            src.remember({"id": D, "name": "y", "seconds": 100})
            self.assertEqual(src._recent()[1]["progress"], 0)       # отметка в файл недавних не попала


if __name__ == "__main__":
    unittest.main()
