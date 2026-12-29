"""Загрузка и подгрузка: один знак, одна дуга и один кружок в лаунчере, Фильмотеке, Музыке и Фотографиях."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "slimhub"
PAGES = [WEB / f"{a}/web/index.html" for a in ("cinema", "music", "photos")]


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


def test_one_spinner_everywhere():
    assert 'href="loader.css"' in read(WEB / "web/index.html")
    assert re.search(r'class="cl-spin"><svg[^>]*><circle class="sp-arc"', read(WEB / "web/index.html"))
    css = [p for p in WEB.glob("**/web/*.css") if p.name != "loader.css"]
    for p in css:
        assert not re.search(r"^\.(v)?spin\{", read(p), re.M), p
    for p in [*WEB.glob("web/*.js"), *WEB.glob("web/app/*.js")]:
        assert not re.search(r"vspin|animation: spin", read(p)), p
