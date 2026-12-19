"""Bluetooth для лаунчера: BlueZ через bluetoothctl.

Окно «Bluetooth» (Настройки → Система → «Сеть и VPN»): пульты, клавиатуры, мыши, геймпады, наушники и колонки.
install.sh ставит bluez (и модуль Bluetooth для PipeWire, чтобы звук шёл на наушники) и добавляет пользователя
в группу bluetooth: лаунчер работает службой systemd --user вне активной сессии, и без группы служба bluetoothd
может не пустить его на системную шину.

  state()            — кратко для события stats: есть ли адаптер, включён ли, что подключено
  devices(scan)      — «Мои устройства» (сопряжённые) и найденные рядом; scan — искать заново (~8 с)
  connect_start(mac) — подключить в фоне: сопряжение (с кодом для клавиатуры), доверие, подключение
  connect_status()   — ход подключения: working | passkey | done | failed | cancelled
  connect_cancel()   — прервать подключение
  disconnect(mac)    — отключить
  forget(mac)        — удалить сопряжение
  set_power(on)      — включить или выключить адаптер

Сопряжение идёт в одном интерактивном bluetoothctl со своим агентом KeyboardDisplay: клавиатура получает
код (Passkey), который лаунчер показывает крупно, — его набирают на самой клавиатуре и нажимают Enter.
Телефону и прочим устройствам с экраном код подтверждается сам. bluetoothctl запускается с LC_ALL=C:
ошибки разбираются по тексту org.bluez.Error.* и переводятся в i18n.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import select
import subprocess
import threading
import time
from pathlib import Path

from slimhub import i18n

log = logging.getLogger(__name__)

BTCTL = "bluetoothctl"
SYS_BT = Path("/sys/class/bluetooth")
SCAN_SECONDS = 8      # поиск устройств; вместе со сбором сведений меньше 30 с — тайм-аута моста в bridge.js
PAIR_WAIT = 60        # ждём, пока на клавиатуре наберут код
CONNECT_WAIT = 20
FIND_WAIT = 15        # устройство пропало из памяти BlueZ — ищем его снова перед сопряжением
MAX_NEW = 25          # найденных рядом (не сопряжённых) в списке не больше
MAX_INFO = 50         # запросов info за один список

MAC_RX = re.compile(r"^[0-9A-F]{2}(?::[0-9A-F]{2}){5}$")
ANSI_RX = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x01\x02\r]")

# Значок устройства (поле Icon у BlueZ) → вид для лаунчера: своя картинка и подпись.
KIND_BY_ICON = {
    "input-keyboard": "kbd", "input-mouse": "mouse", "input-tablet": "mouse", "input-gaming": "pad",
    "audio-headset": "headphones", "audio-headphones": "headphones", "audio-card": "speaker",
    "multimedia-player": "speaker", "phone": "phone", "computer": "computer", "video-display": "tv",
}
AUDIO_KINDS = ("headphones", "speaker")


class BtctlMissing(Exception):
    """bluetoothctl не установлен (нет пакета bluez)."""


def _env() -> dict:
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env.pop("LANGUAGE", None)
    return env


def _clean(text: str) -> str:
    return ANSI_RX.sub("", text or "")


def _run(args: list[str], timeout: float = 8) -> tuple[int, str, str]:
    """Однократный bluetoothctl. Нет программы — BtctlMissing; тайм-аут — код 124, как у timeout(1).
    Когда bluetoothd не запущен, bluetoothctl ждёт его бесконечно («Waiting to connect…»): тайм-аут это и ловит."""
    try:
        p = subprocess.run([BTCTL, *args], capture_output=True, text=True, timeout=timeout, env=_env(),
                           stdin=subprocess.DEVNULL)
    except FileNotFoundError as e:
        raise BtctlMissing() from e
    except subprocess.TimeoutExpired:
        return 124, "", "Timeout expired"
    return p.returncode, _clean(p.stdout), _clean(p.stderr)


def valid_mac(mac) -> str | None:
    if not isinstance(mac, str):
        return None
    m = mac.strip().upper()
    return m if MAC_RX.match(m) else None


# ---------- разбор вывода bluetoothctl ----------
def parse_show(text: str) -> dict | None:
    """`bluetoothctl show` → {powered, blocked}; нет адаптера — None."""
    text = _clean(text)
    if "No default controller" in text:
        return None
    m = re.search(r"^\s*Powered:\s*(yes|no)\b", text, re.M)
    if not m:
        return None
    ps = re.search(r"^\s*PowerState:\s*(\S+)", text, re.M)   # BlueZ 5.66+: on | off | off-blocked | …
    al = re.search(r"^\s*Alias:\s*(.+)$", text, re.M)        # имя, под которым сервер видят другие устройства
    return {"powered": m.group(1) == "yes", "blocked": bool(ps and "blocked" in ps.group(1)),
            "alias": al.group(1).strip() if al else None}


def parse_devices(text: str) -> list[tuple[str, str]]:
    """`bluetoothctl devices` → [(адрес, имя)]. Строки событий ([NEW], [CHG]) пропускаются."""
    out = []
    for line in _clean(text).splitlines():
        m = re.match(r"^Device ([0-9A-Fa-f:]{17})(?: (.*))?$", line.strip())
        if m:
            out.append((m.group(1).upper(), (m.group(2) or "").strip()))
    return out


def _num(v: str | None) -> int | None:
    """«0x4e (78)» или «78» → 78; «0xffffffc4 (-60)» → -60."""
    if not v:
        return None
    m = re.search(r"\((-?\d+)\)", v) or re.match(r"\s*(-?\d+)\s*$", v)
    return int(m.group(1)) if m else None


def parse_info(text: str) -> dict | None:
    """`bluetoothctl info АДРЕС` → сведения об устройстве; устройство неизвестно BlueZ — None."""
    text = _clean(text)
    if "not available" in text or not re.search(r"^Device [0-9A-Fa-f:]{17}", text, re.M):
        return None
    f: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\s+([A-Za-z][A-Za-z ]*):\s?(.*)$", line)
        if m and m.group(1) not in f:   # UUID повторяется — берём первые значения
            f[m.group(1)] = m.group(2).strip()
    yes = lambda k: f.get(k, "").lower() == "yes"  # noqa: E731
    icon = f.get("Icon") or None
    battery = _num(f.get("Battery Percentage"))
    return {
        "name": f.get("Alias") or f.get("Name") or "",
        "named": bool(f.get("Name")),
        "icon": icon,
        "kind": KIND_BY_ICON.get(icon or "", "other"),
        "paired": yes("Paired") or yes("Bonded"),
        # Bonded (BlueZ 5.66+) — ключ сохранён; Paired без Bonded — временное сопряжение, пропадёт при отключении
        "bonded": yes("Bonded") if "Bonded" in f else yes("Paired"),
        "trusted": yes("Trusted"),
        "connected": yes("Connected"),
        "battery": battery if battery is not None and 0 <= battery <= 100 else None,
        "rssi": _num(f.get("RSSI")),
    }


# ---------- ошибки ----------
ERRORS = (   # (код, признак в тексте bluetoothctl)
    ("auth", re.compile(r"Authentication(Failed|Rejected|Canceled|Timeout)", re.I)),
    ("unreachable", re.compile(r"ConnectionAttemptFailed|page-timeout|Host is down|le-connection-abort|connection refused", re.I)),
    ("profile", re.compile(r"profile-unavailable|NotSupported|NotAvailable", re.I)),
    ("not_found", re.compile(r"not available|DoesNotExist", re.I)),
    ("blocked", re.compile(r"Blocked|rfkill", re.I)),
    ("off", re.compile(r"NotReady|not powered", re.I)),
    ("busy", re.compile(r"InProgress", re.I)),
    ("denied", re.compile(r"Access ?denied|not authorized|NotPermitted|NotAuthorized", re.I)),
    ("timeout", re.compile(r"timeout|timed out", re.I)),
)


def classify(err: str) -> str:
    for code, rx in ERRORS:
        if rx.search(err or ""):
            return code
    return "failed"


def _fail(code: str, raw: str = "") -> dict:
    lines = [ln for ln in _clean(raw).strip().splitlines() if ln.strip()]
    detail = lines[-1].strip() if lines else ""
    msg = i18n.t("bt.err_" + code) if code != "failed" else i18n.t("bt.err_failed", reason=detail[:160] or "?")
    return {"ok": False, "code": code, "error": msg}


def _bad(out: str, err: str) -> bool:
    """Однократная команда не удалась: bluetoothctl не всегда возвращает ненулевой код."""
    return bool(re.search(r"Failed|not available|Error\.", out + err))


# ---------- состояние ----------
def adapters(sys_bt: Path = SYS_BT) -> list[str]:
    """Адаптеры по /sys (без bluetoothd): есть ли вообще Bluetooth."""
    try:
        return sorted(p.name for p in sys_bt.iterdir() if p.name.startswith("hci") and ":" not in p.name)
    except OSError:
        return []


def _controller() -> tuple[dict | None, str | None]:
    """Адаптер у bluetoothd → (сведения, причина, если его нет)."""
    rc, out, err = _run(["show"], timeout=5)
    if rc == 124:
        return None, "bluez_down"
    info = parse_show(out)
    if info is not None:
        return info, None
    if "No default controller" in out + err:
        return None, "no_controller"
    return None, "denied" if classify(err) == "denied" else "bluez_error"


def _empty(reason: str | None, **kw) -> dict:
    d = {"available": reason is None, "reason": reason, "powered": True, "blocked": False, "connected": []}
    d.update(kw)
    return d


def unknown_state() -> dict:
    """До первого опроса: строка Bluetooth в настройках ещё не показывается."""
    return _empty("pending")


def _connected() -> list[dict]:
    """Подключённые устройства: `devices Connected` (BlueZ 5.65+), иначе по info каждого известного."""
    rc, out, err = _run(["devices", "Connected"], timeout=5)
    if rc == 0 and not re.search(r"Invalid|Unknown|Too many", out + err):
        return [{"mac": m, "name": n or m} for m, n in parse_devices(out)]
    rc, out, _ = _run(["devices"], timeout=5)
    res = []
    for mac, name in parse_devices(out)[:MAX_INFO] if rc == 0 else []:
        irc, iout, _ = _run(["info", mac], timeout=5)
        d = parse_info(iout) if irc == 0 else None
        if d and d["connected"]:
            res.append({"mac": mac, "name": d["name"] or name or mac})
    return res


def state(sys_bt: Path = SYS_BT) -> dict:
    """Для события stats (раз в 10 с). reason: no_adapter, no_bluez, bluez_down, no_controller, denied, bluez_error."""
    if not adapters(sys_bt):
        return _empty("no_adapter")
    try:
        ctl, why = _controller()
        if ctl is None:
            return _empty(why)
        if not ctl["powered"]:
            return _empty(None, powered=False, blocked=ctl["blocked"])
        return _empty(None, connected=_connected())
    except BtctlMissing:
        return _empty("no_bluez")


# ---------- окно «Bluetooth» ----------
def devices(scan: bool = False) -> dict:
    """Сопряжённые устройства и найденные рядом. Безымянные несопряжённые (метки, чужие датчики) не показываются."""
    try:
        ctl, why = _controller()
        if ctl is None:
            return _fail(why or "no_controller")
        if not ctl["powered"]:
            return {"ok": True, "powered": False, "blocked": ctl["blocked"], "alias": ctl["alias"], "devices": []}
        if scan:
            _run(["--timeout", str(SCAN_SECONDS), "scan", "on"], timeout=SCAN_SECONDS + 6)
        rc, out, err = _run(["devices"], timeout=8)
        if rc != 0:
            return _fail(classify(err), err)
        found = []
        for mac, name in parse_devices(out)[:MAX_INFO]:
            irc, iout, _ = _run(["info", mac], timeout=5)
            d = parse_info(iout) if irc == 0 else None
            if not d or (not d["paired"] and not d["named"]):
                continue
            d["mac"] = mac
            d["name"] = d["name"] or name or mac
            found.append(d)
        mine = sorted((d for d in found if d["paired"]), key=lambda d: (not d["connected"], d["name"].lower()))
        near = sorted((d for d in found if not d["paired"]),
                      key=lambda d: (-(d["rssi"] if d["rssi"] is not None else -999), d["name"].lower()))[:MAX_NEW]
        return {"ok": True, "powered": True, "blocked": False, "alias": ctl["alias"], "devices": mine + near}
    except BtctlMissing:
        return _fail("no_bluez")


def disconnect(mac) -> dict:
    mac = valid_mac(mac)
    if not mac:
        return _fail("bad_args")
    try:
        rc, out, err = _run(["disconnect", mac], timeout=12)
    except BtctlMissing:
        return _fail("no_bluez")
    if rc != 0 or _bad(out, err):
        return _fail(classify(out + err), out + err)
    return {"ok": True}


def forget(mac) -> dict:
    mac = valid_mac(mac)
    if not mac:
        return _fail("bad_args")
    try:
        rc, out, err = _run(["remove", mac], timeout=12)
    except BtctlMissing:
        return _fail("no_bluez")
    if rc != 0 or _bad(out, err):
        return _fail(classify(out + err), out + err)
    return {"ok": True}


def set_power(on: bool) -> dict:
    try:
        rc, out, err = _run(["power", "on" if on else "off"], timeout=10)
    except BtctlMissing:
        return _fail("no_bluez")
    if rc != 0 or _bad(out, err):
        return _fail(classify(out + err), out + err)
    return {"ok": True}


# ---------- подключение и сопряжение (в фоне) ----------
class _Session:
    """Интерактивный bluetoothctl: команды в stdin, ответы и вопросы агента читаются из stdout.
    Вопросы агента («Confirm passkey … (yes/no):») приходят без перевода строки, поэтому чтение — кусками."""

    def __init__(self):
        try:
            # Агент регистрируется сам при запуске (--agent): команды «agent off / agent …» выполнялись бы
            # без ожидания друг друга, и снятие старого агента приходило после «уже зарегистрирован» — агента не оставалось.
            self.p = subprocess.Popen([BTCTL, "--agent", "KeyboardDisplay"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, env=_env(), bufsize=0)
        except FileNotFoundError as e:
            raise BtctlMissing() from e
        self.buf = ""
        self.eof = False
        self.log: list[str] = []   # весь диалог (команды и ответы) — в журнал при неудаче

    def transcript(self) -> str:
        """Диалог для журнала: без строк поиска (UUID, RSSI, данные рекламы) и пустых приглашений."""
        text = "".join(self.log).replace("[bluetoothctl]>", "\n")
        keep = [ln.strip() for ln in text.splitlines()
                if ln.strip() and not re.search(r"UUIDs?:|RSSI|ManufacturerData|ServiceData|TxPower|AdvertisingFlags|^\s*[0-9a-f]{2}( [0-9a-f]{2})+", ln)]
        return "\n".join(keep)[-4000:]

    def send(self, line: str) -> None:
        self.log.append("> " + line + "\n")
        try:
            self.p.stdin.write((line + "\n").encode())
            self.p.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            self.eof = True

    def _read(self, timeout: float) -> None:
        try:
            r, _, _ = select.select([self.p.stdout], [], [], timeout)
            if not r:
                return
            chunk = os.read(self.p.stdout.fileno(), 4096)
        except (OSError, ValueError):
            chunk = b""
        if not chunk:
            self.eof = True
            return
        text = _clean(chunk.decode("utf-8", "replace"))
        self.log.append(text)
        self.buf = (self.buf + text)[-16384:]

    def expect(self, patterns: list[re.Pattern], timeout: float, stop=None) -> tuple[int, re.Match] | None:
        """Ждать первое по тексту совпадение с одним из шаблонов; прочитанное до него отбрасывается."""
        deadline = time.monotonic() + timeout
        while True:
            best = None
            for i, rx in enumerate(patterns):
                m = rx.search(self.buf)
                if m and (best is None or m.start() < best[1].start()):
                    best = (i, m)
            if best:
                self.buf = self.buf[best[1].end():]
                return best
            left = deadline - time.monotonic()
            if self.eof or left <= 0 or (stop and stop()):
                return None
            self._read(min(left, 0.5))

    def close(self) -> None:
        self.send("quit")
        try:
            self.p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def _open_session() -> _Session:
    return _Session()


AGENT_OK_RX = re.compile(r"Agent registered|Agent is already registered")
DEFAULT_OK_RX = re.compile(r"Default agent request successful")
DEFAULT_FAIL_RX = re.compile(r"Failed to request default agent:?\s*(.*)")
PAIRABLE_RX = re.compile(r"Changing pairable on succeeded|Pairable: yes|Failed to set pairable")
PASSKEY_RX = re.compile(r"Passkey:\s*(\d{1,6})")                   # клавиатура: набрать этот код
CONFIRM_RX = re.compile(r"Confirm passkey\s+(\d{1,6})")            # телефон: код на обоих экранах
PIN_RX = re.compile(r"Enter PIN code:")                            # старая клавиатура (Bluetooth 2.0): PIN придумываем сами
ENTER_RX = re.compile(r"Enter passkey")                            # устройство показывает код и просит ввести его здесь
AUTH_RX = re.compile(r"Authorize service|Request authorization|Accept pairing")
PAIRED_RX = re.compile(r"Pairing successful")
PAIR_FAIL_RX = re.compile(r"Failed to pair:?\s*(.*)")
NA_RX = re.compile(r"Device [0-9A-F:]{17} not available")
CONN_OK_RX = re.compile(r"Connection successful")
CONN_FAIL_RX = re.compile(r"Failed to connect:?\s*(.*)")


class _Job:
    """Одно подключение за раз. gen — номер запуска: поток прерванного подключения, ещё не успевший
    завершиться, ничего не меняет в состоянии следующего."""

    def __init__(self):
        self.lock = threading.Lock()
        self.session: _Session | None = None
        self.gen = 0
        self.reset()

    def reset(self, mac: str | None = None):
        self.state, self.step, self.mac, self.name, self.kind = "idle", None, mac, None, None
        self.passkey, self.confirm, self.code, self.error = None, False, None, None
        self.cancelled = False

    def set(self, gen: int, **kw) -> None:
        with self.lock:
            if gen != self.gen:
                return
            for k, v in kw.items():
                setattr(self, k, v)

    def stopped(self, gen: int) -> bool:
        with self.lock:
            return self.cancelled or gen != self.gen


_job = _Job()


def connect_status() -> dict:
    j = _job
    with j.lock:
        return {"ok": j.state != "failed", "state": j.state, "step": j.step, "mac": j.mac, "name": j.name, "kind": j.kind,
                "passkey": j.passkey, "confirm": j.confirm, "code": j.code, "error": j.error}


def connect_start(mac) -> dict:
    mac = valid_mac(mac)
    if not mac:
        return _fail("bad_args")
    j = _job
    with j.lock:
        if j.state in ("working", "passkey"):
            return _fail("busy")
        j.reset(mac)
        j.gen += 1
        j.state = "working"
        gen = j.gen
    threading.Thread(target=_work, args=(mac, gen), daemon=True, name="slimhub-bt").start()
    return connect_status()


def connect_cancel() -> dict:
    j = _job
    with j.lock:
        if j.state not in ("working", "passkey"):
            return {"ok": True, "state": j.state}
        j.cancelled = True
        j.state, j.passkey = "cancelled", None
        s = j.session
    if s is not None:
        if j.step == "pair" and j.mac:
            s.send("cancel-pairing " + j.mac)
        s.send("quit")
    return {"ok": True, "state": "cancelled"}


def _info(mac: str) -> dict | None:
    rc, out, _ = _run(["info", mac], timeout=5)
    return parse_info(out) if rc == 0 else None


def _work(mac: str, gen: int) -> None:
    j = _job
    s = None
    try:
        s = _open_session()
        j.set(gen, session=s)
        code, raw = _pair_and_connect(s, mac, gen)
    except BtctlMissing:
        code, raw = "no_bluez", ""
    except Exception as e:  # noqa: BLE001 — поток не должен падать молча
        log.exception("Bluetooth: подключение %s", mac)
        code, raw = "failed", str(e)
    finally:
        if s is not None:
            s.close()
            if hasattr(s, "log"):
                (log.info if code in (None, "cancelled") else log.warning)(
                    "Bluetooth: диалог bluetoothctl с %s (%s):\n%s", mac, code or "ok", s.transcript())
        j.set(gen, session=None)
    with j.lock:
        if gen != j.gen:
            return
        if j.cancelled:
            j.state = "cancelled"
            return
        if code is None:
            j.state, j.passkey = "done", None
            log.info("Bluetooth: подключено %s (%s)", j.name, mac)
            return
        f = _fail(code, raw)
        j.state, j.passkey, j.code, j.error = "failed", None, f["code"], f["error"]
    log.warning("Bluetooth: не удалось подключить %s: %s %s", mac, code, raw.strip()[:200])


def _pair_and_connect(s: _Session, mac: str, gen: int) -> tuple[str | None, str]:
    """→ (код ошибки или None, текст для подробностей)."""
    j = _job
    stop = lambda: j.stopped(gen)  # noqa: E731
    upd = lambda **kw: j.set(gen, **kw)  # noqa: E731
    # Агент — по шагам, дожидаясь ответа на каждый: без агента BlueZ не может подтвердить код,
    # и телефон пишет «неверный PIN-код».
    if not s.expect([AGENT_OK_RX], 8, stop):
        return ("cancelled" if stop() else "agent"), ""
    s.send("default-agent")
    m = s.expect([DEFAULT_OK_RX, DEFAULT_FAIL_RX], 5, stop)
    if not m or m[0] != 0:
        return ("cancelled" if stop() else "agent"), (m[1].group(0) if m else "")
    # По умолчанию у адаптера Pairable: no (AlwaysPairable=false): BlueZ тогда не сохраняет сопряжение,
    # а телефон пишет «устройство не разрешает подключение». Включаем на время этого сеанса.
    s.send("pairable on")
    s.expect([PAIRABLE_RX], 5, stop)
    d = _info(mac)
    if d is None:   # BlueZ уже забыл найденное устройство (через ~30 с после поиска) — ищем снова
        upd(step="find")
        s.send("scan on")
        found = s.expect([re.compile(r"\[(?:NEW|CHG)\] Device " + re.escape(mac))], FIND_WAIT, stop)
        s.send("scan off")
        d = _info(mac) if found else None
        if d is None:
            return ("cancelled" if stop() else "not_found"), ""
    upd(name=d["name"] or mac, kind=d["kind"])
    if d["connected"] and d["paired"]:
        return None, ""

    if not d["paired"]:
        upd(step="pair")
        s.send("pair " + mac)
        deadline = time.monotonic() + PAIR_WAIT
        while True:
            m = s.expect([PASSKEY_RX, CONFIRM_RX, PIN_RX, ENTER_RX, AUTH_RX, PAIRED_RX, PAIR_FAIL_RX, NA_RX],
                         max(0.0, deadline - time.monotonic()), stop)
            if stop():
                return "cancelled", ""
            if m is None:
                return "timeout", ""
            i, mt = m
            if i == 0:
                upd(state="passkey", passkey=mt.group(1).zfill(6), confirm=False)
            elif i == 1:
                upd(state="passkey", passkey=mt.group(1).zfill(6), confirm=True)
                s.send("yes")
            elif i == 2:
                pin = f"{secrets.randbelow(10 ** 6):06d}"
                upd(state="passkey", passkey=pin, confirm=False)
                s.send(pin)
            elif i == 3:
                s.send("cancel-pairing " + mac)
                return "unsupported", ""
            elif i == 4:
                s.send("yes")
            elif i == 5:
                break
            elif i == 6:
                return classify(mt.group(0)), mt.group(0)
            else:
                return "not_found", mt.group(0)
        upd(state="working", passkey=None, confirm=False)
        # «Pairing successful», но ключ не сохранён (сопряжение без связки) — ошибка. Ключ пишется чуть позже сообщения.
        for _ in range(6):
            paired = _info(mac)
            if paired and paired["bonded"]:
                break
            time.sleep(0.5)
        else:
            return "not_bonded", ""
        s.send("trust " + mac)
        s.expect([re.compile(r"trust succeeded"), re.compile(r"Failed to set trust")], 5, stop)

    upd(step="connect", state="working")
    s.send("connect " + mac)
    m = s.expect([CONN_OK_RX, CONN_FAIL_RX, NA_RX], CONNECT_WAIT, stop)
    if stop():
        return "cancelled", ""
    if m and m[0] == 0:
        return None, ""
    raw = m[1].group(0) if m else ""
    if re.search(r"AlreadyConnected", raw):
        return None, ""
    # Клавиатура после сопряжения подключается сама, и «connect» отвечает InProgress — это успех, если она подключена.
    # Прочие ошибки — неудача, даже если канал на миг поднялся (Connected: yes): у телефона, например, не поднялся
    # ни один профиль, и пользоваться им нельзя.
    if re.search(r"InProgress", raw):
        time.sleep(2)
        after = _info(mac)
        if after and after["connected"]:
            return None, ""
    return (classify(raw) if m else "timeout"), raw
