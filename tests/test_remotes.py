"""Привязки кнопок радиопультов (slimhub.remotes): разбор, запись и проверка ввода."""
from slimhub import remotes


def _tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(remotes, "HWDB", tmp_path / "71.hwdb")
    monkeypatch.setattr(remotes, "KEY_HEADER", tmp_path / "none.h")      # заголовков нет: проверяется только вид имени
    monkeypatch.setattr(remotes.subprocess, "run", lambda *a, **k: None)  # без systemd-hwdb и udevadm


def test_add_list_remove(monkeypatch, tmp_path):
    _tmp(monkeypatch, tmp_path)
    assert remotes.add("248A:8266", "C0224", "KEY_BACK") is None
    assert remotes.load() == {"248a:8266": {"c0224": "back"}}
    assert "evdev:input:b0003v248Ap8266*" in (tmp_path / "71.hwdb").read_text(encoding="utf-8")
    assert remotes.add("248a:8266", "c0223", "homepage") is None
    assert remotes.load()["248a:8266"] == {"c0224": "back", "c0223": "homepage"}
    assert remotes.remove("248a:8266", "c0224") and not remotes.remove("248a:8266", "c0224")
    assert remotes.load() == {"248a:8266": {"c0223": "homepage"}}


def test_bad_input(monkeypatch, tmp_path):
    _tmp(monkeypatch, tmp_path)
    assert remotes.add("248a", "c0224", "back")
    assert remotes.add("248a:8266", "zz", "back")
    assert remotes.add("248a:8266", "c0224", "bad key!")
    assert not (tmp_path / "71.hwdb").exists()


def test_scan_without_proc(monkeypatch, tmp_path):
    monkeypatch.setattr(remotes, "INPUT_DEVICES", tmp_path / "no")
    monkeypatch.setattr(remotes, "HIDRAW", tmp_path / "no")
    assert remotes.scan() == []


def test_scan_groups_by_usb_id(monkeypatch, tmp_path):
    f = tmp_path / "devices"
    f.write_text('I: Bus=0003 Vendor=248a Product=8266 Version=0110\nN: Name="Remote Keyboard"\nH: Handlers=sysrq kbd event3\n\n'
                 'I: Bus=0003 Vendor=248a Product=8266 Version=0110\nN: Name="Remote Mouse"\nH: Handlers=mouse0 event4\n\n'
                 'I: Bus=0019 Vendor=0000 Product=0001 Version=0000\nN: Name="Power Button"\nH: Handlers=kbd event0\n',
                 encoding="utf-8")
    monkeypatch.setattr(remotes, "INPUT_DEVICES", f)
    monkeypatch.setattr(remotes, "HIDRAW", tmp_path / "no")
    d = remotes.scan()
    assert len(d) == 1 and d[0]["id"] == "248a:8266" and d[0]["input"] == 2 and d[0]["keys"] and d[0]["name"] == "Remote Keyboard"
