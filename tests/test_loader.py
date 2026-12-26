"""Знак Slimhub на экранах загрузки: один размер и один рисунок в лаунчере, Фильмотеке и Фотографиях."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "slimhub"
PAGES = [WEB / "cinema/web/index.html", WEB / "photos/web/index.html"]


def read(p):
    return p.read_text(encoding="utf-8")


def test_same_size_as_launcher():
    splash, loader = read(WEB / "web/app.css"), read(WEB / "web/loader.css")
    mark = re.search(r"\.sp-mark\{[^}]*width:(\d+)px;height:(\d+)px", splash).groups()
    assert re.search(r"\.cl-mark\{[^}]*width:calc\((\d+) \* var\(--u\)\);height:calc\((\d+) \* var\(--u\)\)", loader).groups() == mark
    word = re.search(r"\.sp-word\{margin-top:(\d+)px;font:800 (\d+)px", splash).groups()
    assert re.search(r"\.cl-word\{margin-top:calc\((\d+) \* var\(--u\)\);font:800 calc\((\d+) \* var\(--u\)\)", loader).groups() == word


def test_apps_use_shared_loader():
    for p in PAGES:
        assert "../../web/loader.css" in read(p)
        assert not re.search(r"^(#cload|\.cl-)", read(p.with_name("app.css")), re.M)


def test_no_dot_in_monitor():
    for p in [WEB / "web/index.html", *PAGES]:
        assert not re.search(r'<circle[^>]*cy="54"', read(p))
