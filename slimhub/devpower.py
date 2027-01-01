"""Включение и выключение телевизора, монитора и ресивера (усилителя): голосом и из Настроек → «Изображение и звук».

Способы (method):
  cec      HDMI-CEC (cec-ctl, адаптер Pulse-Eight — служба slimhub-cec): телевизор и ресивер
  ddc      DDC/CI (ddcutil): монитор переходит в режим ожидания и просыпается командой
  dpms     sway гасит выход видеокарты: подходит любому монитору; телевизор по этому сигналу только погаснет
  denon    Denon и Marantz по сети (порт 23)
  yamaha   Yamaha MusicCast по сети (HTTP)
  onkyo    Onkyo, Pioneer, Integra по сети (eISCP, порт 60128)
  broadlink  кнопки пульта, записанные через Broadlink RM4 mini (irblaster.py); там же свои устройства пользователя
  command  свои команды из config.json: "devPower": {"tv": {"on": ["…"], "off": ["…"]}} — ИК-передатчик,
           умная розетка, Home Assistant
  none     не управлять
Выбор хранится в settings.json: "devPower": {"receiver": {"method": "denon", "host": "192.168.1.40"},
"tv": {"output": "HDMI-A-1"}}. «auto» (по умолчанию): свои команды, затем CEC (телевизор, ресивер) или DDC/CI
(монитор), затем гашение выхода (телевизор, монитор). Сервер этими командами не выключается.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import re
import shutil
import socket
import struct
import subprocess
import time
import urllib.request

from slimhub import config, devices as device_list, irblaster, outputs

log = logging.getLogger(__name__)

DEVICES = ("tv", "monitor", "receiver")
CONTROLLED = ("tv", "receiver")     # на них действует «Сервер управляет устройствами»
METHODS = {"tv": ("auto", "cec", "dpms", "broadlink", "command", "none"),
           "monitor": ("auto", "ddc", "dpms", "broadlink", "command", "none"),
           "receiver": ("auto", "cec", "denon", "yamaha", "onkyo", "broadlink", "command", "none")}
NETWORK = ("denon", "yamaha", "onkyo")
HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.\-]{0,252}[A-Za-z0-9])?$")
OUTPUT_RE = re.compile(r"^[A-Za-z0-9\-]+$")
CEC_TV, CEC_AUDIO = "0", "5"        # логические адреса CEC
TIMEOUT = 8
BEFORE_PAUSE = 1.0      # от команды «перед выключением» до самого выключения, с


class Failed(Exception):
    """code — что показать на экране (web/voice.js, POWER_ERR)."""

    def __init__(self, code: str, detail: str = "", **extra):
        super().__init__(detail or code)
        self.code, self.extra = code, extra


# ---------------- настройки ----------------
def settings() -> dict:
    d = (config.load_settings() or {}).get("devPower")
    return d if isinstance(d, dict) else {}


def server_control() -> bool:
    """«Сервер управляет устройствами»: выключено — телевизор и ресивер сервер не трогает."""
    return (config.load_settings() or {}).get("cecControl") is not False


def tv_input() -> bool:
    """«Переключать ТВ на сервер»."""
    return (config.load_settings() or {}).get("cecInput") is not False


def device_settings(device: str) -> dict:
    d = settings().get(device)
    return d if isinstance(d, dict) else {}


def commands(device: str) -> dict:
    """Свои команды из config.json: {"on": [argv], "off": [argv]}; неполные и неверные не считаются."""
    d = (config.load_config().get("devPower") or {}).get(device)
    if not isinstance(d, dict):
        return {}
    ok = lambda a: isinstance(a, list) and a and all(isinstance(x, str) and x for x in a)
    return {"on": d["on"], "off": d["off"]} if ok(d.get("on")) and ok(d.get("off")) else {}


# ---------------- что есть на сервере ----------------
def cec_device() -> str:
    for path in sorted(glob.glob("/dev/cec*")):
        if shutil.which("cec-ctl") and os.access(path, os.R_OK | os.W_OK):
            return path
    return ""


def ddc_available() -> bool:
    return bool(shutil.which("ddcutil")) and any(os.access(p, os.R_OK | os.W_OK) for p in glob.glob("/dev/i2c-*"))


def method(device: str) -> str:
    """Каким способом управлять сейчас; «none» — нечем."""
    chosen = device_settings(device).get("method") or "auto"
    if chosen != "auto" and chosen in METHODS[device]:
        return chosen
    if commands(device):
        return "command"
    if device in ("tv", "receiver") and cec_device():
        return "cec"
    if device == "monitor" and ddc_available():
        return "ddc"
    if device in ("tv", "monitor") and outputs.sway_ok():
        return "dpms"
    return "none"


# ---------------- выходы ----------------
def _videos() -> list[dict]:
    return [v for v in outputs.video_outputs() if OUTPUT_RE.match(v["name"])]


def _brief(v: dict) -> dict:
    return {"name": v["name"], "label": " · ".join(x for x in (v["label"], v.get("model")) if x)}


def pick_output(device: str) -> dict:
    """Выход видеокарты, к которому подключено устройство: выбранный в настройках, иначе единственный (с картинкой)."""
    videos = _videos()
    if not videos:
        raise Failed("no_output")
    chosen = device_settings(device).get("output")
    for v in videos:
        if v["name"] == chosen:
            return v
    if len(videos) > 1:
        picture = outputs.effective_picture(videos, outputs.load_picture())
        with_picture = [v for v in videos if v["name"] in picture]
        if len(with_picture) != 1:
            raise Failed("which_output", outputs=[_brief(v) for v in videos])
        return with_picture[0]
    return videos[0]


# ---------------- способы ----------------
def _run(argv: list[str], timeout: float = TIMEOUT) -> str:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Failed("failed", str(e)) from e
    if p.returncode != 0:
        raise Failed("failed", (p.stderr or p.stdout).strip()[-200:])
    return p.stdout


def _cec_send(dev: str, to: str, *args: str) -> None:
    out = _run(["cec-ctl", "-d", dev, "-s", "-t", to, *args])
    if "Not Acknowledged" in out:       # cec-ctl и тогда завершается успешно
        raise Failed("no_answer")


def _cec_address(dev: str) -> str:
    m = re.search(r"Physical Address\s*:\s*([0-9a-f]\.[0-9a-f]\.[0-9a-f]\.[0-9a-f])", _run(["cec-ctl", "-d", dev]))
    return m.group(1) if m and m.group(1) != "f.f.f.f" else ""


def _extra(fn, *a) -> None:
    """Дополнительная команда: устройство уже выполнило главную, отказ не портит результат."""
    try:
        fn(*a)
    except Failed as e:
        log.info("питание: дополнительная команда CEC не прошла (%s)", e.code)


def cec(device: str, on: bool) -> None:
    dev = cec_device()
    if not dev:
        raise Failed("no_cec")
    to = CEC_TV if device == "tv" else CEC_AUDIO
    if not on:
        return _cec_send(dev, to, "--standby")
    if device == "tv":
        _cec_send(dev, to, "--image-view-on")
    else:
        _cec_send(dev, to, "--user-control-pressed", "ui-cmd=power-on-function")
        _extra(_cec_send, dev, to, "--user-control-released")
    pa = _cec_address(dev)
    if pa and device == "tv":       # телевизор переключается на вход сервера
        if tv_input():
            _extra(_cec_send, dev, to, "--active-source", "phys-addr=" + pa)
    elif pa:                        # ресивер берёт на себя звук
        _extra(_cec_send, dev, to, "--system-audio-mode-request", "phys-addr=" + pa)


def parse_ddc(text: str) -> list[dict]:
    """`ddcutil detect --brief` → [{bus, connector, model}] (только мониторы, отвечающие по DDC/CI)."""
    out = []
    for block in re.split(r"\n(?=\S)", text):
        bus = re.search(r"I2C bus:\s*/dev/i2c-(\d+)", block)
        if not block.startswith("Display") or not bus:
            continue
        con = re.search(r"DRM connector:\s*card\d+-(\S+)", block)
        mon = re.search(r"Monitor:\s*[^:\n]*:([^:\n]*)", block)
        out.append({"bus": bus.group(1), "connector": con.group(1) if con else "", "model": mon.group(1).strip() if mon else ""})
    return out


def ddc_bus(output: dict) -> str:
    shown = parse_ddc(_run(["ddcutil", "detect", "--brief"], 20))
    for test in (lambda d: d["connector"] == output["name"], lambda d: output.get("model") and d["model"] == output["model"]):
        hit = [d for d in shown if test(d)]
        if len(hit) == 1:
            return hit[0]["bus"]
    if len(shown) == 1:
        return shown[0]["bus"]
    raise Failed("no_ddc")


def wake_argv(output: str, bus: str = "") -> list[str]:
    """swayidle на один раз: первое нажатие любой кнопки снова включает погашенный экран и завершает себя."""
    on = (f"ddcutil --noverify --bus {int(bus)} setvcp d6 01; " if bus else "") + f"swaymsg 'output {output} power on'; kill $PPID"
    return ["swayidle", "-w", "timeout", "1", "true", "resume", on]


def arm_wake(output: str, bus: str = "") -> None:
    if not shutil.which("swayidle"):
        raise Failed("failed", "swayidle не установлен")
    try:
        subprocess.Popen(wake_argv(output, bus), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        raise Failed("failed", str(e)) from e


def _sway_power(name: str, on: bool) -> None:
    rc, out = outputs.swaymsg(f"output {outputs.quote(name)} power {'on' if on else 'off'}")
    if rc != 0:
        raise Failed("failed", out.strip()[-200:])


def dpms(device: str, on: bool) -> None:
    v = pick_output(device)
    if not on:
        arm_wake(v["name"])     # сначала пробуждение: погасить экран, который нечем включить, нельзя
    _sway_power(v["name"], on)


def ddc(device: str, on: bool) -> None:
    v = pick_output(device)
    bus = ddc_bus(v)
    if not on:
        arm_wake(v["name"], bus)
    else:
        _sway_power(v["name"], True)
    # --noverify: спящий монитор не отвечает на чтение, проверка записи падала («Verification failed for feature d6») при удавшейся команде
    _run(["ddcutil", "--noverify", "--bus", bus, "setvcp", "d6", "01" if on else "04"], 20)    # D6: 1 — включён, 4 — сон


def _host(device: str) -> str:
    host = str(device_settings(device).get("host") or "").strip()
    if not HOST_RE.match(host):
        raise Failed("no_host")
    return host


def _tcp(host: str, port: int, data: bytes) -> None:
    try:
        with socket.create_connection((host, port), timeout=4) as s:
            s.sendall(data)
    except OSError as e:
        raise Failed("no_answer", str(e)) from e


def eiscp(command: str) -> bytes:
    """Пакет eISCP: заголовок «ISCP», длина заголовка и данных, версия 1; команда — «!1PWR01»."""
    data = b"!1" + command.encode("ascii") + b"\r"
    return b"ISCP" + struct.pack(">II", 16, len(data)) + b"\x01\x00\x00\x00" + data


def network(device: str, how: str, on: bool) -> None:
    host = _host(device)
    if how == "denon":
        return _tcp(host, 23, b"PWON\r" if on else b"PWSTANDBY\r")
    if how == "onkyo":
        return _tcp(host, 60128, eiscp("PWR01" if on else "PWR00"))
    url = f"http://{host}/YamahaExtendedControl/v1/main/setPower?power={'on' if on else 'standby'}"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # устройство в своей сети
        with opener.open(url, timeout=4) as r:
            code = json.loads(r.read(4096) or b"{}").get("response_code")
    except (OSError, ValueError, AttributeError) as e:
        raise Failed("no_answer", str(e)) from e
    if code != 0:
        raise Failed("failed", f"response_code {code}")


def switch(device: str, on: bool, named: bool = False) -> dict:
    """Включить или выключить. «screen» — все экраны сразу (гашение), остальное — из DEVICES.
    named — устройство названо по имени (не «всё»): сигнал ИК уходит, даже если по памяти оно уже так и стоит."""
    on = bool(on)
    if device == "screen":
        return screens(on)
    if irblaster.is_custom(device):
        return own(device, on, named)
    if device not in DEVICES:
        return {"ok": False, "code": "bad_args", "device": device}
    how = method(device)
    res = {"ok": False, "device": device, "method": how, "on": on}
    if device in CONTROLLED and not server_control():
        return dict(res, code="disabled")
    if not on and how != "none":
        before_off(device)
    try:
        if how == "ddc" and (device_settings(device).get("method") or "auto") == "auto":
            try:
                ddc(device, on)
                log.info("питание %s: %s (ddc)", device, "вкл" if on else "выкл")
                return dict(res, ok=True)
            except Failed as e:
                if e.code != "no_ddc" or not outputs.sway_ok():
                    raise
                how = res["method"] = "dpms"     # монитор без DDC/CI — гасим выход
        if how == "none":
            raise Failed("none")
        if how == "cec":
            cec(device, on)
        elif how == "dpms":
            dpms(device, on)
        elif how == "ddc":
            ddc(device, on)
        elif how == "broadlink":
            irblaster.power(device, on, named)
        elif how in NETWORK:
            network(device, how, on)
        else:
            argv = commands(device).get("on" if on else "off")
            if not argv:
                raise Failed("no_command")
            _run(argv, 20)
    except (Failed, irblaster.Error) as e:
        log.info("питание %s (%s): %s %s", device, how, e.code, e)
        return dict(res, code=e.code, **getattr(e, "extra", {}))
    _last[device] = on
    log.info("питание %s: %s (%s)", device, "вкл" if on else "выкл", how)
    return dict(res, ok=True)


def own(device: str, on: bool, named: bool = False) -> dict:
    """Своё устройство пользователя: только записанные кнопки пульта."""
    res = {"ok": False, "device": device, "name": irblaster.name_of(device), "method": "broadlink", "on": on}
    if not on and irblaster.ready(device):
        before_off(device)
    try:
        irblaster.power(device, on, named)
    except irblaster.Error as e:
        log.info("питание %s: %s %s", device, e.code, e)
        return dict(res, code=e.code)
    _last[device] = on
    return dict(res, ok=True)


# ---------------- кнопка питания: только выбранные устройства ----------------
_last: dict[str, bool] = {}     # что с устройством делали в последний раз — для тех, что сами не отвечают


def believed(device: str) -> bool | None:
    """Включено ли: ответ самого устройства, иначе запомненное по ИК-кнопкам или последнее действие."""
    # погашенный по DDC монитор будит то же нажатие (arm_wake): его ответ «включён» тут же погасил бы экран снова
    if _last.get(device) is False and method(device) == "ddc":
        return False
    known = state(device)
    if known is None and (irblaster.is_custom(device) or method(device) == "broadlink"):
        known = irblaster.last_on(device)
    return _last.get(device) if known is None else known


def toggle(devices: list[str]) -> list[dict]:
    """Все выбранные переключаются в одну сторону: хоть одно включено или о нём ничего не известно — выключаются все,
    иначе включаются. Удалённые устройства пропускаются."""
    listed = device_list.listed()
    names = [d for d in dict.fromkeys(devices) if (d in DEVICES and d in listed) or irblaster.is_custom(d)]
    on = all(believed(d) is False for d in names)
    return [switch(d, on) for d in names]


# ---------------- перед выключением и статус ----------------
def before_off(device: str) -> None:
    """Команды пульта с отметкой «Перед выключением». Их отказ выключению не мешает; устройство, о котором известно,
    что оно уже выключено, не трогаем: единственная кнопка переключает и включила бы обратно."""
    marked = [c for c in irblaster.commands().get(device, []) if c["before"]]
    if not marked or state(device) is False:
        return
    sent = False
    for c in marked:
        try:
            irblaster.command_send(device, c["id"], False)
            sent = True
        except irblaster.Error as e:
            log.info("перед выключением %s: %s %s", device, e.code, e)
    if sent:
        time.sleep(BEFORE_PAUSE)


def state_source(device: str) -> str:
    """Откуда виден статус устройства: cec | ddc | net; пусто — обратной связи нет (ИК, своя команда, гашение выхода)."""
    if device not in DEVICES:
        return ""
    how = method(device)
    if how in ("cec", "ddc"):
        return how if (cec_device() if how == "cec" else ddc_available()) else ""
    return "net" if how in NETWORK and HOST_RE.match(str(device_settings(device).get("host") or "").strip()) else ""


def state(device: str) -> bool | None:
    """Включено ли устройство; None — неизвестно (нечем спросить или не ответило)."""
    source = state_source(device)
    try:
        if source == "cec":
            to = CEC_TV if device == "tv" else CEC_AUDIO
            out = _run(["cec-ctl", "-d", cec_device(), "-s", "-t", to, "--give-device-power-status"])
            m = re.search(r"pwr-state:\s*(on|standby|to-on|to-standby)", out)
            return m.group(1) in ("on", "to-on") if m else None
        if source == "ddc":
            out = _run(["ddcutil", "--bus", ddc_bus(pick_output(device)), "getvcp", "d6"], 20)
            m = re.search(r"sl=0x([0-9a-fA-F]{2})", out)
            return int(m.group(1), 16) == 1 if m else None
        if source == "net":
            return _network_state(device, method(device))
    except (Failed, OSError, ValueError, AttributeError) as e:
        log.info("статус %s (%s): %s", device, source, e)
    return None


def _network_state(device: str, how: str) -> bool | None:
    host = _host(device)
    if how == "yamaha":
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{host}/YamahaExtendedControl/v1/main/getStatus", timeout=4) as r:
            power = json.loads(r.read(16384) or b"{}").get("power")
        return {"on": True, "standby": False}.get(power)
    port, query, yes, no = ((23, b"PW?\r", b"PWON", b"PWSTANDBY") if how == "denon"
                            else (60128, eiscp("PWRQSTN"), b"PWR01", b"PWR00"))
    with socket.create_connection((host, port), timeout=4) as s:
        s.sendall(query)
        got, until = b"", time.monotonic() + 3
        while time.monotonic() < until and len(got) < 4096:     # ресивер может прислать и другие сообщения
            chunk = s.recv(512)
            if not chunk:
                break
            got += chunk
            if yes in got or no in got:
                return yes in got
    return None


def screens(on: bool) -> dict:
    res = {"ok": False, "device": "screen", "method": "dpms", "on": bool(on)}
    try:
        videos = _videos()
        if not videos:
            raise Failed("no_output")
        for v in videos:
            if not on:
                arm_wake(v["name"])
            _sway_power(v["name"], on)
    except Failed as e:
        log.info("питание экранов: %s %s", e.code, e)
        return dict(res, code=e.code)
    return dict(res, ok=True)


def targets(devices: list[str]) -> list[str]:
    """«Выключи всё»: всё, чем есть как управлять. Монитор, который гасится так же, как телевизор, второй раз не считается."""
    if "all" not in devices:
        return list(dict.fromkeys(devices))
    how = {d: method(d) for d in DEVICES}
    listed = device_list.listed()
    out = [d for d in ("tv", "monitor", "receiver") if how[d] != "none" and d in listed]
    if "tv" in out and "monitor" in out and how["tv"] == "dpms" and how["monitor"] == "dpms" and not device_settings("monitor").get("output"):
        out.remove("monitor")
    mine = irblaster.ready_custom()     # свои устройства — только те, у которых записаны кнопки
    if not server_control():        # «выключи всё» — без телевизора и ресивера; нет ничего другого — объяснить почему
        out = [d for d in out if d not in CONTROLLED] or ([] if mine else out[:1])
    return out + mine


def status() -> dict:
    """Для настроек: выбранные и действующие способы, что найдено на сервере, выходы."""
    return {"ok": True, "cec": bool(cec_device()), "ddc": ddc_available(), "outputs": [_brief(v) for v in _videos()],
            "devices": {d: {"resolved": method(d), "methods": list(METHODS[d]), "command": bool(commands(d)),
                            "state": state_source(d)} for d in DEVICES},
            "broadlink": irblaster.status()}
