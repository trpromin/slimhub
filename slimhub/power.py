"""Энергопотребление сервера: ватты сейчас, накопленные кВт·ч, история по часам и дням.

Модель усреднённая, не привязана к конкретному ПК; погрешность около ±15 %. Мощность «от розетки»:
  процессор    — счётчик энергии RAPL (/sys/class/powercap/intel-rapl:N/energy_uj): это измерение пакета CPU.
                  Нет доступа к RAPL (файл читает только root, а udev-правило из install.sh не стоит) — оценка по
                  загрузке: cpu_idle_w + (максимум − cpu_idle_w) × загрузка. Максимум — предел PL1 из RAPL
                  (constraint_0_power_limit_uw читается без прав), иначе cpu_max_w.
  диски        — каждый установленный диск определяется сам: SSD, NVMe или HDD 2,5"/3,5" (по /sys/block и по
                  названию модели). Мощность — по типу и активности (/proc/diskstats): работает, простой, сон.
                  Тип не определился (HDD неизвестного форм-фактора) — среднее между 2,5" и 3,5".
  плата, память — platform_w + ram_w_per_gb × объём памяти (/proc/meminfo).
  блок питания — сумма делится на psu_efficiency (средний КПД адаптера или БП). Потери отдельно не выводятся,
                  а раскладываются по частям: каждая часть показана с её долей потерь.
Итог можно подогнать под розеточный ваттметр: watts × scale + offset_w (config.json → energy).

Накопление: энергия интегрируется по времени и хранится в ~/.local/state/slimhub/energy.json
(часы за двое суток и дни за 400 дней). Стоимость считает интерфейс: цена кВт·ч — в настройках лаунчера.
Читается только /proc и /sys, без внешних зависимостей.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

PROC = Path("/proc")
SYS = Path("/sys")

# Средние значения для домашнего сервера. Диски — Вт: [простой, работа, сон]. Для SSD сон равен простою.
# Свои цифры — в config.json → energy (вложенные словари дополняются, а не заменяются).
DEFAULTS = {
    "enabled": True,
    "platform_w": 3.5,            # плата, чипсет, сеть, вентиляторы
    "ram_w_per_gb": 0.15,         # память, Вт на ГБ
    "base_w": None,               # число — задать плату и память целиком (platform_w и ram_w_per_gb не учитываются)
    "cpu_idle_w": 2.5,
    "cpu_max_w": None,            # None — предел PL1 из RAPL, а если его нет, 45 Вт
    "disk_w": {
        "hdd25": [0.6, 1.7, 0.2],
        "hdd35": [4.5, 7.0, 0.8],
        "ssd": [0.3, 2.0, 0.3],
        "nvme": [0.5, 3.5, 0.5],
    },
    "standby_after_min": 0,       # 0 — диски не засыпают (или неизвестно)
    "disks": "auto",              # auto — все установленные диски; иначе список имён: ["sda", "sdb"]
    "disk_kinds": {},             # подсказка, если тип определился неверно: {"sda": "hdd25"} (hdd25, hdd35, ssd, nvme)
    "psu_efficiency": 0.85,       # средний КПД адаптера или блока питания
    "scale": 1.0,
    "offset_w": 0.0,
}
CPU_MAX_FALLBACK_W = 45.0
KINDS = ("hdd25", "hdd35", "hdd", "ssd", "nvme")   # hdd — форм-фактор неизвестен

MAX_GAP_S = 120          # дольше без замера (сон, выключение) — промежуток не считаем
SAVE_EVERY_S = 60
RESCAN_S = 30
KEEP_HOURS = 48
KEEP_DAYS = 400


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


# ---------- RAPL ----------
def rapl_zones(sys_root: Path = SYS) -> list[Path]:
    """Пакеты CPU в powercap: intel-rapl:0, intel-rapl:1 … (вложенные :0:0 — ядра, не берём)."""
    base = sys_root / "class" / "powercap"
    out = []
    try:
        for d in sorted(base.iterdir()):
            parts = d.name.split(":")
            if len(parts) != 2 or not parts[0].endswith("rapl"):
                continue
            try:
                if (d / "name").read_text().strip().startswith("package"):
                    out.append(d)
            except OSError:
                continue
    except OSError:
        pass
    return out


class RaplMeter:
    """Мощность пакета CPU как разница двух чтений energy_uj. None — нет доступа или первый замер."""

    def __init__(self, sys_root: Path = SYS):
        self.zones = rapl_zones(sys_root)
        self.prev: tuple[float, list[int]] | None = None
        self.readable = bool(self.zones) and self._read() is not None

    def _read(self) -> list[int] | None:
        vals = []
        for z in self.zones:
            try:
                vals.append(int((z / "energy_uj").read_text().strip()))
            except (OSError, ValueError):
                return None
        return vals

    def _range(self, z: Path) -> int:
        try:
            return int((z / "max_energy_range_uj").read_text().strip())
        except (OSError, ValueError):
            return 2 ** 32

    def watts(self, now: float | None = None) -> float | None:
        if not self.zones:
            return None
        now = time.monotonic() if now is None else now
        cur = self._read()
        if cur is None:
            self.readable = False
            return None
        self.readable = True
        prev, self.prev = self.prev, (now, cur)
        if not prev or now - prev[0] <= 0:
            return None
        uj = 0
        for z, a, b in zip(self.zones, prev[1], cur):
            d = b - a
            if d < 0:                       # счётчик переполнился
                d += self._range(z)
            uj += d
        return uj / 1e6 / (now - prev[0])


# ---------- диски ----------
def parse_diskstats(text: str) -> dict[str, int]:
    """/proc/diskstats → {имя: число завершённых чтений + записей}."""
    out = {}
    for line in text.splitlines():
        f = line.split()
        if len(f) >= 8:
            try:
                out[f[2]] = int(f[3]) + int(f[7])
            except ValueError:
                continue
    return out


# Форм-фактор HDD по названию модели (в ядре его нет). Правила узкие и только для частых серий;
# не подошло ни одно — форм-фактор неизвестен, берётся среднее. Ошибся — disk_kinds в config.json.
_FORM_RULES = [
    (re.compile(r"^(TOSHIBA\s+)?(MQ\d|MK\d|HDWL)"), "hdd25"),
    (re.compile(r"^(TOSHIBA\s+)?(DT\d|MD\d|MG\d|HDW[DEN]|HDWQ)"), "hdd35"),
    (re.compile(r"^(HGST\s+)?(HTS|HTE|HTL)"), "hdd25"),
    (re.compile(r"^(HGST\s+)?(HDS|HDN|HUA|HDE)"), "hdd35"),
    (re.compile(r"^WDC?\s*WD\d+(LP|SP|JP|BP|BE|LE|KS|UT|TP|PV|NP)"), "hdd25"),
    (re.compile(r"^WDC?\s*WD\d+(EZ|EA|EF|FZ|FA|FY|FR|EU|PU|EV|DZ|AZ|FF|FB|PUR)"), "hdd35"),
    (re.compile(r"^(SEAGATE\s+)?ST9"), "hdd25"),
    (re.compile(r"^(SEAGATE\s+)?ST\d+(LM|LT|LX|LD)"), "hdd25"),
    (re.compile(r"^(SEAGATE\s+)?ST3|^(SEAGATE\s+)?ST\d+(DM|DX|NM|NE|VN|VX|VM|NC)"), "hdd35"),
    (re.compile(r"^SAMSUNG\s+HM\d"), "hdd25"),
    (re.compile(r"^SAMSUNG\s+HD\d"), "hdd35"),
]


def form_from_model(model: str) -> str | None:
    m = " ".join(model.upper().split())
    for rx, kind in _FORM_RULES:
        if rx.search(m):
            return kind
    return None


def _read(p: Path) -> str:
    try:
        return p.read_text().strip()
    except OSError:
        return ""


def disk_info(sys_root: Path = SYS, overrides: dict | None = None) -> list[dict]:
    """Установленные диски: [{name, kind, model, size_gb}]. Без loop, zram, md, dm, CD и съёмных (флешки)."""
    out = []
    try:
        names = sorted(d.name for d in (sys_root / "block").iterdir())
    except OSError:
        return out
    for n in names:
        if n.startswith(("loop", "zram", "ram", "md", "dm-", "sr", "nbd", "fd")):
            continue
        d = sys_root / "block" / n
        if _read(d / "removable") == "1":
            continue
        model = _read(d / "device" / "model")
        try:
            size_gb = int(_read(d / "size") or 0) * 512 / 1e9
        except ValueError:
            size_gb = 0.0
        if n.startswith("nvme"):
            kind = "nvme"
        elif _read(d / "queue" / "rotational") == "1":
            kind = form_from_model(model) or "hdd"
        else:
            kind = "ssd"
        ov = (overrides or {}).get(n)
        if ov in KINDS:
            kind = ov
        out.append({"name": n, "kind": kind, "model": model, "size_gb": round(size_gb)})
    return out


def disk_watts(cfg: dict, kind: str, state: str) -> float:
    """Мощность одного диска по типу и состоянию (active | idle | standby). Неизвестный HDD — среднее 2,5" и 3,5"."""
    table = cfg["disk_w"]
    i = {"idle": 0, "active": 1, "standby": 2}.get(state, 0)
    if kind == "hdd":
        return (table["hdd25"][i] + table["hdd35"][i]) / 2
    return table.get(kind, table["ssd"])[i]


class DiskActivity:
    """Состояние каждого HDD между замерами: active | idle | standby."""

    def __init__(self, names: list[str], standby_after_s: float, proc: Path = PROC):
        self.names, self.standby_after_s, self.proc = names, standby_after_s, proc
        self.prev: dict[str, int] = {}
        self.last_io: dict[str, float] = {}

    def states(self, now: float | None = None) -> list[str]:
        now = time.monotonic() if now is None else now
        try:
            cur = parse_diskstats((self.proc / "diskstats").read_text())
        except OSError:
            cur = {}
        out = []
        for n in self.names:
            c = cur.get(n)
            p = self.prev.get(n)
            if c is not None:
                self.prev[n] = c
            self.last_io.setdefault(n, now)
            if c is not None and p is not None and c != p:
                self.last_io[n] = now
                out.append("active")
            elif self.standby_after_s > 0 and now - self.last_io[n] >= self.standby_after_s:
                out.append("standby")
            else:
                out.append("idle")
        return out


# ---------- модель ----------
def ram_gb(proc: Path = PROC) -> float:
    try:
        for line in (proc / "meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) / 1024 / 1024
    except (OSError, ValueError, IndexError):
        pass
    return 8.0


def base_watts(cfg: dict, ram: float) -> float:
    if cfg.get("base_w") is not None:
        return float(cfg["base_w"])
    return float(cfg["platform_w"]) + float(cfg["ram_w_per_gb"]) * ram


def cpu_max_watts(cfg: dict, zones: list[Path]) -> float:
    if cfg.get("cpu_max_w") is not None:
        return float(cfg["cpu_max_w"])
    for z in zones:                      # предел PL1 читается без прав, в отличие от energy_uj
        try:
            w = int((z / "constraint_0_power_limit_uw").read_text().strip()) / 1e6
        except (OSError, ValueError):
            continue
        if 5 <= w <= 400:
            return w
    return CPU_MAX_FALLBACK_W


def model_watts(cfg: dict, cpu_w: float, disk_w: float, base_w: float) -> dict:
    """Мощность от розетки и её части в ваттах. Потери блока питания входят в части пропорционально."""
    eff = min(1.0, max(0.5, float(cfg["psu_efficiency"])))
    wall = (cpu_w + disk_w + base_w) / eff
    total = max(0.0, wall * float(cfg.get("scale", 1.0)) + float(cfg.get("offset_w", 0.0)))
    f = total / (cpu_w + disk_w + base_w) if (cpu_w + disk_w + base_w) > 0 else 1.0
    return {"total": total, "cpu": cpu_w * f, "disks": disk_w * f, "base": base_w * f}


def cpu_model_watts(cfg: dict, load_percent: float, max_w: float) -> float:
    lo = float(cfg["cpu_idle_w"])
    x = max(0.0, min(1.0, load_percent / 100))
    return lo + (max_w - lo) * x ** 1.1


# ---------- накопление ----------
def _day_key(t: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(t))


def _hour_key(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H", time.localtime(t))


class EnergyLog:
    """Энергия по часам (Вт·ч и секунды замера) и по дням (Вт·ч). Время — местное."""

    def __init__(self, data: dict | None = None):
        data = data if isinstance(data, dict) else {}
        self.hours: dict[str, list[float]] = {k: list(v) for k, v in (data.get("hours") or {}).items()
                                              if isinstance(v, list) and len(v) == 2}
        self.days: dict[str, float] = {k: float(v) for k, v in (data.get("days") or {}).items()
                                       if isinstance(v, (int, float))}
        self.since: str | None = data.get("since") if isinstance(data.get("since"), str) else None

    def to_json(self) -> dict:
        return {"v": 1, "since": self.since, "hours": self.hours, "days": self.days}

    def add(self, t0: float, t1: float, watts: float) -> None:
        """Добавить промежуток [t0, t1] с постоянной мощностью, разрезая на границах часов."""
        if t1 <= t0:
            return
        if self.since is None:
            self.since = _day_key(t0)
        t = t0
        while t < t1:
            lt = time.localtime(t)
            nxt = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, lt.tm_hour, 0, 0, 0, 0, -1)) + 3600
            end = min(t1, max(nxt, t + 1e-6))
            sec = end - t
            wh = watts * sec / 3600
            h = self.hours.setdefault(_hour_key(t), [0.0, 0.0])
            h[0] += wh
            h[1] += sec
            dk = _day_key(t)
            self.days[dk] = self.days.get(dk, 0.0) + wh
            t = end
        self.trim(t1)

    def trim(self, now: float) -> None:
        old_h = _hour_key(now - KEEP_HOURS * 3600)
        for k in [k for k in self.hours if k < old_h]:
            del self.hours[k]
        old_d = _day_key(now - KEEP_DAYS * 86400)
        for k in [k for k in self.days if k < old_d]:
            del self.days[k]

    def last_hours(self, now: float, n: int = 24) -> list[float | None]:
        """Средняя мощность за каждый из последних n часов (последний — текущий). None — нет замеров."""
        out = []
        for i in range(n - 1, -1, -1):
            h = self.hours.get(_hour_key(now - i * 3600))
            out.append(round(h[0] / (h[1] / 3600), 2) if h and h[1] > 0 else None)
        return out

    def avg_watts(self, now: float, hours: int = 24) -> float | None:
        wh = sec = 0.0
        for i in range(hours):
            h = self.hours.get(_hour_key(now - i * 3600))
            if h:
                wh += h[0]
                sec += h[1]
        return wh / (sec / 3600) if sec >= 600 else None

    def month_wh(self, now: float) -> float:
        prefix = time.strftime("%Y-%m-", time.localtime(now))
        return sum(v for k, v in self.days.items() if k.startswith(prefix))

    def prev_month_wh(self, now: float) -> float:
        lt = time.localtime(now)
        y, m = (lt.tm_year, lt.tm_mon - 1) if lt.tm_mon > 1 else (lt.tm_year - 1, 12)
        prefix = f"{y:04d}-{m:02d}-"
        return sum(v for k, v in self.days.items() if k.startswith(prefix))


class EnergyMeter:
    """Замер раз в интервал сборщика: мощность сейчас, разбивка и накопленная энергия."""

    def __init__(self, cfg: dict | None, path: Path, sys_root: Path = SYS, proc: Path = PROC):
        self.cfg = _merge(DEFAULTS, cfg or {})
        self.path, self.proc = path, proc
        self.lock = threading.Lock()
        self.rapl = RaplMeter(sys_root)
        self.cpu_max = cpu_max_watts(self.cfg, self.rapl.zones)
        self.ram = ram_gb(proc)
        info = disk_info(sys_root, self.cfg["disk_kinds"])
        want = self.cfg["disks"]
        self.sys_root = sys_root
        self.info = info if want in ("auto", None, "") else [d for d in info if d["name"] in want]
        self.activity = DiskActivity([d["name"] for d in self.info], float(self.cfg["standby_after_min"]) * 60, proc)
        self.scanned_at = time.monotonic()
        self.log = EnergyLog(self._load())
        self.last_t: float | None = None
        self.last_w: float | None = None
        self.saved_at = time.monotonic()

    def rescan_disks(self, mono: float) -> None:
        """Раз в RESCAN_S секунд ищем диски заново: замену в RAID и новые диски не нужно ждать до перезапуска."""
        if mono - self.scanned_at < RESCAN_S:
            return
        self.scanned_at = mono
        info = disk_info(self.sys_root, self.cfg["disk_kinds"])
        want = self.cfg["disks"]
        self.info = info if want in ("auto", None, "") else [d for d in info if d["name"] in want]
        self.activity.names = [d["name"] for d in self.info]

    def _load(self) -> dict | None:
        try:
            with self.path.open(encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            log.warning("Не удалось прочитать %s: %s", self.path, e)
            return None

    def save(self) -> None:
        with self.lock:
            data = self.log.to_json()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(data, f, separators=(",", ":"))
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("Не удалось сохранить %s: %s", self.path, e)
        self.saved_at = time.monotonic()

    def sample(self, cpu_percent: float, now: float | None = None, mono: float | None = None) -> dict:
        now = time.time() if now is None else now
        mono = time.monotonic() if mono is None else mono
        rapl_w = self.rapl.watts(mono)
        measured = rapl_w is not None
        cpu_w = rapl_w if measured else cpu_model_watts(self.cfg, cpu_percent, self.cpu_max)
        self.rescan_disks(mono)
        states = self.activity.states(mono)
        watts = [disk_watts(self.cfg, d["kind"], st) for d, st in zip(self.info, states)]
        disks_w = sum(watts)
        parts = model_watts(self.cfg, cpu_w, disks_w, base_watts(self.cfg, self.ram))
        w = parts["total"]
        with self.lock:
            # трапеция между прошлым и нынешним замером; большой разрыв (сон, выключение) не считаем
            if self.cfg["enabled"] and self.last_t is not None and 0 < now - self.last_t <= MAX_GAP_S:
                self.log.add(self.last_t, now, (w + self.last_w) / 2)
            self.last_t, self.last_w = now, w
            hours = self.log.last_hours(now)
            avg = self.log.avg_watts(now)
            out = {
                "ok": True,
                "watts": round(w, 1),
                "source": "rapl" if measured else "model",
                "raplAvailable": bool(self.rapl.zones),
                "parts": {k: round(v, 2) for k, v in parts.items() if k != "total"},
                "disks": len(states),
                # накопители для раздела «Накопители»: тип, модель, размер, состояние, мощность (по модели)
                "drives": [{"name": d["name"], "kind": d["kind"], "model": d["model"], "sizeGb": d["size_gb"],
                            "state": st, "watts": round(w * 1.0, 2)} for d, st, w in zip(self.info, states, watts)],
                "hours": hours,
                "avg24": round(avg, 2) if avg is not None else None,
                "todayKwh": round(self.log.days.get(_day_key(now), 0.0) / 1000, 6),
                "monthKwh": round(self.log.month_wh(now) / 1000, 6),
                "prevMonthKwh": round(self.log.prev_month_wh(now) / 1000, 3),
                "since": self.log.since,
            }
        if self.cfg["enabled"] and mono - self.saved_at >= SAVE_EVERY_S:
            self.save()
        return out
