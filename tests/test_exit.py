"""Тесты экрана завершения: поиск окон программ и метка перезапуска. Запуск: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slimhub import APP_ID, actions  # noqa: E402


def win(i, app_id, name="окно", pid=100, floating=False):
    return {"id": i, "type": "floating_con" if floating else "con", "pid": pid, "app_id": app_id, "name": name, "nodes": [], "floating_nodes": []}


TREE = {
    "type": "root", "nodes": [{
        "type": "output", "name": "Virtual-1", "nodes": [
            {"type": "workspace", "num": 1, "nodes": [win(10, APP_ID, "Slimhub")], "floating_nodes": []},
            {"type": "workspace", "num": 2, "nodes": [
                {"type": "con", "id": 20, "nodes": [win(21, "firefox_firefox", "Firefox"), win(22, "foot", "терминал")], "floating_nodes": []}],
             "floating_nodes": [win(23, "org.jellyfin.JellyfinDesktop", "Jellyfin", floating=True)]},
            {"type": "workspace", "num": 3, "nodes": [], "floating_nodes": []},
        ], "floating_nodes": []}],
    "floating_nodes": [],
}


class AppWindowsTest(unittest.TestCase):
    def test_all_windows_except_launcher(self):
        found = actions.app_windows(TREE, (APP_ID,))
        self.assertEqual([w["id"] for w in found], [21, 22, 23])
        self.assertEqual(found[0]["app_id"], "firefox_firefox")

    def test_container_is_not_a_window(self):
        # контейнер-разделитель (id 20) без pid в список не попадает
        self.assertNotIn(20, [w["id"] for w in actions.app_windows(TREE)])

    def test_without_skip_launcher_is_included(self):
        self.assertIn(10, [w["id"] for w in actions.app_windows(TREE)])

    def test_empty_tree(self):
        self.assertEqual(actions.app_windows({"type": "root", "nodes": []}), [])

    def test_xwayland_window_class(self):
        tree = {"type": "root", "nodes": [{"type": "con", "id": 5, "pid": 9, "app_id": None,
                                           "window_properties": {"class": "Steam"}, "nodes": []}]}
        self.assertEqual(actions.app_windows(tree)[0]["app_id"], "Steam")


class RestartMarkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = self.tmp.name

    def tearDown(self):
        if self.old is None:
            os.environ.pop("XDG_RUNTIME_DIR", None)
        else:
            os.environ["XDG_RUNTIME_DIR"] = self.old
        self.tmp.cleanup()

    def test_no_mark(self):
        self.assertFalse(actions.consume_restart())

    def test_mark_is_consumed_once(self):
        actions.mark_restart()
        self.assertTrue(actions.consume_restart())
        self.assertFalse(actions.consume_restart())

    def test_old_mark_is_ignored_and_removed(self):
        actions.mark_restart()
        old = time.time() - 600
        os.utime(actions.restart_mark_path(), (old, old))
        self.assertFalse(actions.consume_restart())
        self.assertFalse(os.path.exists(actions.restart_mark_path()))


if __name__ == "__main__":
    unittest.main()
