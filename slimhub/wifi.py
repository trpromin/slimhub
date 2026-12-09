"""Wi-Fi для лаунчера: NetworkManager через nmcli.

install.sh ставит NetworkManager только для Wi-Fi (90-slimhub-wifi-only.conf): проводная сеть остаётся
у systemd-networkd, лаунчер её не трогает. Права на поиск сетей, подключение и сохранение профилей
(они общие для системы, в /etc/NetworkManager/system-connections) даёт правило polkit 50-slimhub.rules.

  state()                 — кратко для события stats: есть ли адаптер, подключён ли, к какой сети
  scan(rescan)            — список сетей рядом (окно «Wi-Fi»)
  connect(ssid, password) — подключиться; пароль не нужен для открытой и сохранённой сети
  cancel()                — прервать идущее подключение (кнопка «Отмена»)
  forget(ssid)            — удалить сохранённые профили сети
  set_radio(on)           — включить или выключить радио Wi-Fi

nmcli запускается с LC_ALL=C: ошибки разбираются по английскому тексту и переводятся в i18n.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
from pathlib import Path

from slimhub import i18n

log = logging.getLogger(__name__)

NMCLI = "nmcli"
SYS_NET = Path("/sys/class/net")
WAIT = 20   # nmcli --wait при подключении, с; вместе с подготовкой меньше 30 с — тайм-аута моста в bridge.js
WIFI_TYPES = ("802-11-wireless", "wifi")


class NmcliMissing(Exception):
    """nmcli не установлен (нет NetworkManager)."""


def _env() -> dict:
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env.pop("LANGUAGE", None)
    return env


def _run(args: list[str], timeout: float = 10) -> tuple[int, str, str]:
    """Запуск nmcli. Нет программы — NmcliMissing; тайм-аут — код 124, как у timeout(1)."""
    try:
        p = subprocess.run([NMCLI, *args], capture_output=True, text=True, timeout=timeout, env=_env(),
                           stdin=subprocess.DEVNULL)
    except FileNotFoundError as e:
        raise NmcliMissing() from e
    except subprocess.TimeoutExpired:
        return 124, "", "Timeout expired"
    return p.returncode, p.stdout, p.stderr


# ---------- разбор вывода nmcli ----------
def split_terse(line: str) -> list[str]:
    """Строка `nmcli -t`: поля через «:», внутри полей «\\:» и «\\\\»."""
    out, cur, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur.append(line[i + 1])
            i += 2
            continue
        if ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    return out


def band(freq: str) -> str | None:
    """Диапазон по частоте «5180 MHz»: 2.4, 5 или 6 (ГГц)."""
    m = re.match(r"\s*(\d+)", freq or "")
    if not m:
        return None
    mhz = int(m.group(1))
    if mhz < 3000:
        return "2.4"
    if mhz < 5925:
        return "5"
    return "6"


def security(text: str) -> tuple[str, str]:
    """Поле SECURITY → (подпись, вид). Вид: open — без пароля, psk — пароль WPA, wep, enterprise — логин 802.1X."""
    tokens = [t for t in (text or "").split() if t != "--"]
    if "802.1X" in tokens:
        top = "WPA3" if "WPA3" in tokens else ("WPA2" if "WPA2" in tokens else "WPA")
        return top + " Enterprise", "enterprise"
    for t, label in (("WPA3", "WPA3"), ("WPA2", "WPA2"), ("WPA1", "WPA")):
        if t in tokens:
            return label, "psk"
    if "WEP" in tokens:
        return "WEP", "wep"
    if "OWE" in tokens:
        return "OWE", "open"   # Enhanced Open: шифрование без пароля
    return "", "open"


SCAN_FIELDS = "IN-USE,SSID,SIGNAL,SECURITY,FREQ"


def parse_scan(text: str) -> list[dict]:
    """`nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY,FREQ device wifi list` → сети без повторов.
    Одна сеть на нескольких точках доступа — одна строка с лучшим сигналом; скрытые сети (без имени) пропускаются."""
    nets: dict[str, dict] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        f = split_terse(line)
        if len(f) < 5:
            continue
        in_use, ssid, sig, sec, freq = f[0].strip() == "*", f[1], f[2], f[3], f[4]
        if not ssid:
            continue
        try:
            signal = max(0, min(100, int(sig)))
        except ValueError:
            signal = 0
        label, kind = security(sec)
        cur = nets.get(ssid)
        if cur is None or (in_use and not cur["in_use"]) or (signal > cur["signal"] and not cur["in_use"]):
            nets[ssid] = {"ssid": ssid, "signal": signal, "security": label, "kind": kind, "band": band(freq),
                          "in_use": in_use or bool(cur and cur["in_use"])}
        elif in_use:
            cur["in_use"] = True
    return sorted(nets.values(), key=lambda n: (not n["in_use"], -n["signal"], n["ssid"].lower()))


def parse_devices(text: str) -> list[dict]:
    """`nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status` → устройства Wi-Fi."""
    out = []
    for line in text.splitlines():
        f = split_terse(line)
        if len(f) >= 4 and f[1] == "wifi":
            out.append({"iface": f[0], "state": f[2], "connection": f[3] or None})
    return out


# ---------- состояние ----------
def adapters(sys_net: Path = SYS_NET) -> list[str]:
    """Интерфейсы Wi-Fi по /sys (без NetworkManager): есть ли вообще адаптер."""
    try:
        return sorted(p.name for p in sys_net.iterdir() if (p / "wireless").exists() or (p / "phy80211").exists())
    except OSError:
        return []


def _device() -> tuple[dict | None, str | None]:
    """Устройство Wi-Fi под управлением NetworkManager → (устройство, причина, если его нет)."""
    rc, out, err = _run(["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"], timeout=8)
    if rc != 0:
        return None, "nm_down" if "not running" in err else "nm_error"
    devs = parse_devices(out)
    managed = [d for d in devs if d["state"] != "unmanaged"]
    if managed:
        return managed[0], None
    return None, "unmanaged" if devs else "no_device"


def radio_enabled() -> bool:
    rc, out, _ = _run(["radio", "wifi"], timeout=5)
    return rc != 0 or out.strip() != "disabled"


def _empty(reason: str | None, **kw) -> dict:
    d = {"available": reason is None, "reason": reason, "iface": None, "radio": True, "connected": False,
         "ssid": None, "signal": None, "security": None, "band": None}
    d.update(kw)
    return d


def unknown_state() -> dict:
    """До первого опроса: строка Wi-Fi в настройках ещё не показывается."""
    return _empty("pending")


def state(sys_net: Path = SYS_NET) -> dict:
    """Для события stats (раз в 10 с). reason: no_adapter, no_nm, nm_down, unmanaged, no_device, nm_error."""
    if not adapters(sys_net):
        return _empty("no_adapter")
    try:
        dev, why = _device()
        if dev is None:
            return _empty(why)
        if not radio_enabled():
            return _empty(None, iface=dev["iface"], radio=False)
        res = _empty(None, iface=dev["iface"])
        if dev["state"] != "connected":
            return res
        rc, out, _ = _run(["-t", "-f", SCAN_FIELDS, "device", "wifi", "list", "ifname", dev["iface"], "--rescan", "no"], timeout=8)
        cur = next((n for n in parse_scan(out) if n["in_use"]), None) if rc == 0 else None
        if cur:
            res.update(connected=True, ssid=cur["ssid"], signal=cur["signal"], security=cur["security"], band=cur["band"])
        else:   # подключено, но точки нет в списке (только что сменилась) — имя профиля вместо SSID
            res.update(connected=True, ssid=dev["connection"])
        return res
    except NmcliMissing:
        return _empty("no_nm")


# ---------- сохранённые сети ----------
def _unescape(v: str) -> str:
    return re.sub(r"\\(.)", r"\1", v)


def saved_profiles() -> dict[str, list[str]]:
    """SSID → UUID сохранённых профилей Wi-Fi."""
    rc, out, _ = _run(["-t", "-f", "UUID,TYPE", "connection", "show"], timeout=8)
    if rc != 0:
        return {}
    res: dict[str, list[str]] = {}
    for line in out.splitlines():
        f = split_terse(line)
        if len(f) < 2 or f[1] not in WIFI_TYPES:
            continue
        rc, ssid, _ = _run(["-g", "802-11-wireless.ssid", "connection", "show", "uuid", f[0]], timeout=5)
        ssid = _unescape(ssid.rstrip("\n"))
        if rc == 0 and ssid:
            res.setdefault(ssid, []).append(f[0])
    return res


def _delete(uuids) -> None:
    for u in uuids:
        rc, _, err = _run(["connection", "delete", "uuid", u], timeout=10)
        if rc != 0:
            log.warning("Wi-Fi: не удалось удалить профиль %s: %s", u, err.strip())


# ---------- ошибки ----------
ERRORS = (   # (код, признак в тексте nmcli)
    ("bad_password", re.compile(r"psk: property is invalid|key-mgmt.*invalid|wep-key.*invalid", re.I)),
    ("auth", re.compile(r"secrets were required|no secrets|802-1x|authentication|supplicant", re.I)),
    ("not_found", re.compile(r"no network with ssid|not found", re.I)),
    ("denied", re.compile(r"not authorized|insufficient privileges|permission denied", re.I)),
    ("dhcp", re.compile(r"ip configuration could not be reserved|dhcp", re.I)),
    ("timeout", re.compile(r"timeout|timed out", re.I)),
    ("nm_down", re.compile(r"networkmanager is not running", re.I)),
)


def classify(err: str) -> str:
    for code, rx in ERRORS:
        if rx.search(err or ""):
            return code
    return "failed"


def _fail(code: str, raw: str = "") -> dict:
    text = (raw or "").strip().splitlines()
    detail = re.sub(r"^Error:\s*", "", text[-1]) if text else ""
    msg = i18n.t("wifi.err_" + code) if code != "failed" else i18n.t("wifi.err_failed", reason=detail[:160] or "?")
    return {"ok": False, "code": code, "error": msg}


# ---------- окно «Wi-Fi» ----------
def scan(rescan: bool = False) -> dict:
    """Сети рядом. rescan — заново искать (несколько секунд), иначе последний результат NetworkManager."""
    try:
        dev, why = _device()
        if dev is None:
            return _fail(why or "no_device")
        if not radio_enabled():
            return {"ok": True, "iface": dev["iface"], "radio": False, "networks": [], "current": None}
        base = ["-t", "-f", SCAN_FIELDS, "device", "wifi", "list", "ifname", dev["iface"]]
        rc, out, err = _run(base + ["--rescan", "yes" if rescan else "auto"], timeout=25 if rescan else 12)
        if rc != 0 and rescan:   # «Scanning not allowed immediately following previous scan» — берём то, что есть
            rc, out, err = _run(base + ["--rescan", "no"], timeout=8)
        if rc != 0:
            return _fail(classify(err), err)
        saved = saved_profiles()
        nets = parse_scan(out)
        for n in nets:
            n["saved"] = n["ssid"] in saved
        cur = next((n["ssid"] for n in nets if n["in_use"]), None)
        return {"ok": True, "iface": dev["iface"], "radio": True, "networks": nets, "current": cur}
    except NmcliMissing:
        return _fail("no_nm")


class _Attempt:
    """Идущее подключение: один процесс nmcli, который можно прервать."""

    def __init__(self):
        self.lock = threading.Lock()        # одно подключение за раз
        self.guard = threading.Lock()       # proc и cancelled
        self.proc: subprocess.Popen | None = None
        self.cancelled = False


_attempt = _Attempt()


def _run_cancellable(args: list[str], timeout: float) -> tuple[int, str, str]:
    a = _attempt
    with a.guard:
        if a.cancelled:
            return 130, "", "cancelled"
        try:
            a.proc = subprocess.Popen([NMCLI, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      env=_env(), stdin=subprocess.DEVNULL)
        except FileNotFoundError as e:
            raise NmcliMissing() from e
    try:
        out, err = a.proc.communicate(timeout=timeout)
        rc = a.proc.returncode
    except subprocess.TimeoutExpired:
        a.proc.kill()
        out, err = a.proc.communicate()
        rc, err = 124, "Timeout expired"
    finally:
        with a.guard:
            a.proc = None
    return rc, out, err


def valid_password(pw: str) -> bool:
    return 1 <= len(pw) <= 64 and all(ch.isprintable() for ch in pw)


def connect(ssid: str, password: str | None = None) -> dict:
    """Подключиться к сети. Без пароля — открытая сеть или сохранённый профиль; с паролем — новый профиль
    (прежние профили этой сети заменяются). Не удалось или отменено — созданный сейчас профиль удаляется."""
    if not isinstance(ssid, str) or not ssid or len(ssid.encode()) > 32:
        return _fail("bad_args")
    if password is not None and (not isinstance(password, str) or not valid_password(password)):
        return _fail("bad_password")
    a = _attempt
    if not a.lock.acquire(blocking=False):
        return _fail("busy")
    try:
        with a.guard:
            a.cancelled = False
        dev, why = _device()
        if dev is None:
            return _fail(why or "no_device")
        iface = dev["iface"]
        before = saved_profiles().get(ssid, [])
        if password is not None and before:
            _delete(before)   # прежний пароль не подошёл или сменился — профиль создаётся заново
            before = []
        if password is None and before:
            args = ["--wait", str(WAIT), "connection", "up", "uuid", before[0], "ifname", iface]
        else:
            args = ["--wait", str(WAIT), "device", "wifi", "connect", ssid, "ifname", iface]
            if password is not None:
                args += ["password", password]
        rc, out, err = _run_cancellable(args, timeout=WAIT + 4)
        with a.guard:
            cancelled = a.cancelled
        if rc == 0 and not cancelled:
            log.info("Wi-Fi: подключено к %s", ssid)
            return {"ok": True, "ssid": ssid}
        created = [u for u in saved_profiles().get(ssid, []) if u not in before]
        _delete(created)
        if cancelled:
            if before:   # сохранённый профиль: подключение прерываем, сам профиль остаётся
                _run(["connection", "down", "uuid", before[0]], timeout=10)
            return {"ok": False, "code": "cancelled", "error": i18n.t("wifi.err_cancelled")}
        log.warning("Wi-Fi: не удалось подключиться к %s: %s", ssid, (err or out).strip())
        return _fail(classify(err or out), err or out)
    except NmcliMissing:
        return _fail("no_nm")
    finally:
        a.lock.release()


def cancel() -> dict:
    a = _attempt
    with a.guard:
        a.cancelled = True
        if a.proc is not None and a.proc.poll() is None:
            a.proc.terminate()
    return {"ok": True}


def forget(ssid: str) -> dict:
    if not isinstance(ssid, str) or not ssid:
        return _fail("bad_args")
    try:
        uuids = saved_profiles().get(ssid, [])
        if not uuids:
            return {"ok": True, "removed": 0}
        for u in uuids:
            rc, _, err = _run(["connection", "delete", "uuid", u], timeout=10)
            if rc != 0:
                return _fail(classify(err), err)
        return {"ok": True, "removed": len(uuids)}
    except NmcliMissing:
        return _fail("no_nm")


def set_radio(on: bool) -> dict:
    try:
        rc, _, err = _run(["radio", "wifi", "on" if on else "off"], timeout=10)
    except NmcliMissing:
        return _fail("no_nm")
    return {"ok": True} if rc == 0 else _fail(classify(err), err)
