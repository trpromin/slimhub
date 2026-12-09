"""Живые данные о системе: процессор, температура, память, системный диск, сеть, интернет.
Читается только /proc и /sys, без внешних зависимостей."""
from __future__ import annotations

import os
import shutil
import socket
from pathlib import Path

PROC = Path("/proc")
SYS = Path("/sys")


class CpuMeter:
    """Загрузка процессора как разница двух чтений /proc/stat."""

    def __init__(self, proc: Path = PROC):
        self.proc = proc
        self.prev = self._read()

    def _read(self):
        try:
            line = (self.proc / "stat").read_text().splitlines()[0]
        except OSError:
            return None
        return parse_cpu_line(line)

    def percent(self) -> int:
        cur = self._read()
        prev, self.prev = self.prev, cur
        if not cur or not prev:
            return 0
        idle = cur[0] - prev[0]
        total = cur[1] - prev[1]
        if total <= 0:
            return 0
        return max(0, min(100, round(100 * (total - idle) / total)))


def parse_cpu_line(line: str):
    """'cpu  user nice system idle iowait irq softirq steal ...' → (idle, total)."""
    parts = line.split()
    if not parts or parts[0] != "cpu":
        return None
    vals = [int(x) for x in parts[1:9]]
    while len(vals) < 8:
        vals.append(0)
    idle = vals[3] + vals[4]
    return idle, sum(vals)


def cpu_temp(sys_root: Path = SYS) -> int | None:
    """Температура пакета CPU: hwmon coretemp/k10temp, затем thermal_zone x86_pkg_temp."""
    hw = sys_root / "class" / "hwmon"
    try:
        for d in sorted(hw.iterdir()):
            try:
                name = (d / "name").read_text().strip()
            except OSError:
                continue
            if name in ("coretemp", "k10temp", "zenpower"):
                best = None
                for f in sorted(d.glob("temp*_input")):
                    label_f = d / f.name.replace("_input", "_label")
                    label = label_f.read_text().strip() if label_f.exists() else ""
                    v = int(f.read_text().strip()) / 1000
                    if label.startswith(("Package", "Tctl", "Tdie")):
                        return round(v)
                    best = v if best is None else max(best, v)
                if best is not None:
                    return round(best)
    except OSError:
        pass
    tz = sys_root / "class" / "thermal"
    try:
        zones = sorted(tz.glob("thermal_zone*"))
        for z in zones:
            if (z / "type").read_text().strip() == "x86_pkg_temp":
                return round(int((z / "temp").read_text()) / 1000)
        for z in zones:
            return round(int((z / "temp").read_text()) / 1000)
    except (OSError, ValueError):
        pass
    return None


def parse_meminfo(text: str) -> dict:
    vals = {}
    for line in text.splitlines():
        k, _, rest = line.partition(":")
        parts = rest.split()
        if parts:
            vals[k] = int(parts[0]) * 1024
    total = vals.get("MemTotal", 0)
    avail = vals.get("MemAvailable", vals.get("MemFree", 0))
    return {"used": max(0, total - avail), "total": total}


def memory(proc: Path = PROC) -> dict:
    try:
        return parse_meminfo((proc / "meminfo").read_text())
    except OSError:
        return {"used": 0, "total": 0}


def disk(path: str = "/") -> dict:
    try:
        u = shutil.disk_usage(path)
        return {"used": u.total - u.free, "total": u.total}
    except OSError:
        return {"used": 0, "total": 0}


def parse_default_iface(route_text: str) -> str | None:
    """Интерфейс маршрута по умолчанию из /proc/net/route."""
    for line in route_text.splitlines()[1:]:
        f = line.split()
        if len(f) >= 4 and f[1] == "00000000" and int(f[3], 16) & 2:
            return f[0]
    return None


VIRTUAL_PREFIXES = ("lo", "docker", "br-", "veth", "virbr", "tun", "tap", "wg", "tailscale", "zt")


def iface_ip(name: str) -> str | None:
    """IPv4-адрес интерфейса (ioctl SIOCGIFADDR); нет адреса или не Linux — None."""
    try:
        import fcntl
        import struct
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            res = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))
        return socket.inet_ntoa(res[20:24])
    except (ImportError, OSError):
        return None


def lan(proc: Path = PROC, sys_root: Path = SYS, ip_of=iface_ip) -> dict:
    """Состояние локальной сети: есть ли физическое подключение, Wi-Fi или кабель, скорость, адрес.
    Адрес — у этого же интерфейса и на каждом опросе: Wi-Fi подключается позже, чем стартует лаунчер."""
    net = sys_root / "class" / "net"
    try:
        default = parse_default_iface((proc / "net" / "route").read_text())
    except OSError:
        default = None
    candidates = []
    try:
        names = sorted(p.name for p in net.iterdir())
    except OSError:
        names = []
    # Маршрут по умолчанию может идти через VPN (tun) — тогда ищем физический интерфейс.
    if default and not default.startswith(VIRTUAL_PREFIXES):
        candidates.append(default)
    candidates += [n for n in names if not n.startswith(VIRTUAL_PREFIXES) and n not in candidates]
    for name in candidates:
        d = net / name
        try:
            oper = (d / "operstate").read_text().strip()
        except OSError:
            continue
        if oper != "up":
            continue
        wireless = (d / "wireless").exists()
        speed = None
        try:
            sp = int((d / "speed").read_text().strip())
            speed = sp if sp > 0 else None
        except (OSError, ValueError):
            pass
        return {"up": True, "iface": name, "wireless": wireless, "speed": speed, "ip": ip_of(name)}
    return {"up": False, "iface": None, "wireless": False, "speed": None, "ip": None}


def internet(hosts: list[str], timeout: float = 3.0) -> bool:
    for h in hosts:
        host, _, port = h.rpartition(":")
        try:
            with socket.create_connection((host, int(port)), timeout=timeout):
                return True
        except (OSError, ValueError):
            continue
    return False


def local_ip() -> str | None:
    """Адрес в локальной сети. UDP-сокет ничего не отправляет, только выбирает маршрут."""
    for target in ("192.168.0.1", "10.0.0.1", "192.0.2.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((target, 9))
                ip = s.getsockname()[0]
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            continue
    return None


def os_name() -> str:
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return os.uname().sysname
