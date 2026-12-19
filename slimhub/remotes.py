"""Радиопульты (2,4 ГГц) и USB-приёмники: что видит система и как привязать «невидимую» кнопку к клавише.

Приёмник пульта обычно показывает несколько устройств (клавиатура, мышь, «управление мультимедиа»). Кнопка
теряется на одном из трёх уровней: радио (до приёмника не дошла), HID (код есть в /dev/hidraw*, но ядро не знает,
какой клавише он соответствует) или ввод (в /dev/input код есть, но клавиши нет — только MSC_SCAN).
Для второго и третьего случая здесь есть привязка кода к клавише через udev hwdb.

Командная строка (нужен root только для add/remove):
    slimhub-remote scan                        приёмники и их устройства
    slimhub-remote list                        свои привязки
    slimhub-remote add 248a:8266 c0224 back    код c0224 приёмника 248a:8266 → клавиша KEY_BACK
    slimhub-remote remove 248a:8266 c0224
Код (scancode) показывает `evtest`: строка «MSC_SCAN value …».
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

HWDB = Path("/etc/udev/hwdb.d/71-slimhub-remotes-user.hwdb")
INPUT_DEVICES = Path("/proc/bus/input/devices")
HIDRAW = Path("/sys/class/hidraw")
KEY_HEADER = Path("/usr/include/linux/input-event-codes.h")

ID_RE = re.compile(r"^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$")
SCAN_RE = re.compile(r"^[0-9a-fA-F]{1,8}$")
KEY_RE = re.compile(r"^[a-z0-9_]{2,40}$")


def scan() -> list[dict]:
    """USB-устройства ввода: [{id, name, input, keys, hidraw}]. Только то, что есть в /proc и /sys, без прав root."""
    devs: dict[str, dict] = {}

    def entry(vid: str, pid: str, name: str = "") -> dict:
        key = f"{vid}:{pid}".lower()
        d = devs.setdefault(key, {"id": key, "name": "", "input": 0, "keys": False, "hidraw": 0})
        if name and not d["name"]:
            d["name"] = name
        return d

    try:
        text = INPUT_DEVICES.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    for block in text.split("\n\n"):
        m = re.search(r"Bus=(\w+) Vendor=(\w+) Product=(\w+)", block)
        if not m or int(m.group(1), 16) != 3:     # 3 = USB
            continue
        name = re.search(r'N: Name="([^"]*)"', block)
        d = entry(m.group(2), m.group(3), name.group(1) if name else "")
        d["input"] += 1
        # EV=...: бит 1 (0x2) — клавиши; у мыши они тоже есть, поэтому смотрим на наличие обработчика kbd
        if " kbd" in block or "kbd " in block:
            d["keys"] = True
    try:
        for p in HIDRAW.iterdir():
            uev = (p / "device" / "uevent").read_text(encoding="utf-8", errors="replace")
            m = re.search(r"HID_ID=0003:0*([0-9A-Fa-f]{1,8}):0*([0-9A-Fa-f]{1,8})", uev)
            if m:
                name = re.search(r"HID_NAME=(.*)", uev)
                d = entry(m.group(1).rjust(4, "0"), m.group(2).rjust(4, "0"), name.group(1).strip() if name else "")
                d["hidraw"] += 1
    except OSError:
        pass
    return sorted(devs.values(), key=lambda d: d["id"])


# ---------- привязки (udev hwdb) ----------
def _match(usb_id: str) -> str:
    vid, pid = usb_id.split(":")
    return f"evdev:input:b0003v{vid.upper()}p{pid.upper()}*"


def load() -> dict[str, dict[str, str]]:
    """{ 'vid:pid': {scancode: key} } из файла привязок."""
    out: dict[str, dict[str, str]] = {}
    try:
        lines = HWDB.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    cur = None
    for ln in lines:
        m = re.match(r"evdev:input:b0003v([0-9A-F]{4})p([0-9A-F]{4})\*", ln)
        if m:
            cur = out.setdefault(f"{m.group(1)}:{m.group(2)}".lower(), {})
            continue
        m = re.match(r"\s+KEYBOARD_KEY_([0-9a-fA-F]+)=(\S+)", ln)
        if m and cur is not None:
            cur[m.group(1).lower()] = m.group(2)
    return out


def _write(maps: dict[str, dict[str, str]]) -> None:
    lines = ["# Привязки кнопок радиопультов (slimhub-remote). Не правьте вручную: файл пересоздаётся.\n"]
    for usb_id, keys in sorted(maps.items()):
        if not keys:
            continue
        lines.append(_match(usb_id))
        lines += [f" KEYBOARD_KEY_{sc}={k}" for sc, k in sorted(keys.items())]
        lines.append("")
    HWDB.parent.mkdir(parents=True, exist_ok=True)
    HWDB.write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(["systemd-hwdb", "update"], check=False, capture_output=True)
    subprocess.run(["udevadm", "trigger", "--subsystem-match=input", "--action=change"], check=False, capture_output=True)


def key_exists(name: str) -> bool:
    """Есть ли такая клавиша ядра (KEY_<NAME>). Без заголовков ядра проверяем только вид имени."""
    if not KEY_RE.match(name):
        return False
    try:
        return f"KEY_{name.upper()}" in KEY_HEADER.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True


def add(usb_id: str, scancode: str, key: str) -> str | None:
    """Ошибка текстом или None."""
    if not ID_RE.match(usb_id):
        return "Идентификатор приёмника — vid:pid, например 248a:8266 (его показывает lsusb)."
    if not SCAN_RE.match(scancode):
        return "Код кнопки — шестнадцатеричное число (строка MSC_SCAN в evtest)."
    key = key.lower().removeprefix("key_")
    if not key_exists(key):
        return f"Неизвестная клавиша: {key}. Имена — как KEY_* в linux/input-event-codes.h (back, homepage, menu…)."
    maps = load()
    maps.setdefault(usb_id.lower(), {})[scancode.lower()] = key
    _write(maps)
    return None


def remove(usb_id: str, scancode: str) -> bool:
    maps = load()
    if maps.get(usb_id.lower(), {}).pop(scancode.lower(), None) is None:
        return False
    _write(maps)
    return True


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a[0] if a else "scan"
    if cmd == "scan":
        devs = scan()
        if not devs:
            print("USB-устройств ввода не найдено: приёмник не подключён или не распознан (lsusb).")
        for d in devs:
            print(f"{d['id']}  {d['name'] or '?'}  устройств ввода: {d['input']}, hidraw: {d['hidraw']}"
                  + ("" if d["keys"] else "  (клавиш нет)"))
        return 0
    if cmd == "list":
        for usb_id, keys in load().items():
            for sc, k in keys.items():
                print(f"{usb_id}  {sc} → KEY_{k.upper().removeprefix('KEY_')}")
        return 0
    if cmd in ("add", "remove") and os.geteuid() != 0:
        print("Нужен root: sudo slimhub-remote " + " ".join(a), file=sys.stderr)
        return 1
    if cmd == "add" and len(a) == 4:
        err = add(a[1], a[2], a[3])
        print(err or "Готово. Если кнопка не заработала сразу — переподключите приёмник.", file=sys.stderr if err else sys.stdout)
        return 1 if err else 0
    if cmd == "remove" and len(a) == 3:
        ok = remove(a[1], a[2])
        print("Готово." if ok else "Такой привязки нет.")
        return 0 if ok else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
