"""Энергопотребление сервера: ватты сейчас, накопленные кВт·ч, история по часам и дням.

Как считается мощность «от розетки»:
  процессор   — счётчик энергии RAPL (/sys/class/powercap/intel-rapl:N/energy_uj): это измерение пакета CPU.
                 Нет доступа к RAPL (файл читает только root, а udev-правило из install.sh не стоит) —
                 оценка по загрузке: cpu_idle_w + (cpu_max_w − cpu_idle_w) × загрузка.
  диски       — по активности в /proc/diskstats: был ввод-вывод за интервал — «работает», нет — «простой»,
                 нет дольше standby_after_min (если диски усыпляются через hdparm -S) — «сон».
  остальное   — base_w: плата, память, SSD, вентиляторы (постоянная из config.json).
  блок питания — всё делится на psu_efficiency (КПД): разница — потери.
Итог можно подогнать под розеточный ваттметр: watts × scale + offset_w (config.json → energy).

Накопление: энергия интегрируется по времени и хранится в ~/.local/state/slimhub/energy.json
(часы за двое суток и дни за 400 дней). Стоимость считает интерфейс: цена кВт·ч — в настройках лаунчера.
Читается только /proc и /sys, без внешних зависимостей.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

PROC = Path("/proc")
SYS = Path("/sys")

# Значения по умолчанию подобраны под эталонный сервер Slimhub: Intel i3-9100 с лимитом 35 Вт,
# 2 × 2,5" HDD (Toshiba MQ01ABD100: 0,55 Вт простой, 1,5 Вт чтение/запись, 0,18 Вт сон), M.2 SSD, 2 × 8 ГБ DDR4,
# внешний блок питания 90 Вт. Свой сервер — правьте config.json → energy.
DEFAULTS = {
    "enabled": True,
    "base_w": 6.5,
    "cpu_idle_w": 2.5,
    "cpu_max_w": 35.0,
    "hdd_idle_w": 0.55,
    "hdd_active_w": 1.5,
    "hdd_standby_w": 0.18,
    "standby_after_min": 0,       # 0 — диски не засыпают (или неизвестно)
    "disks": "auto",              # auto — все вращающиеся диски; иначе список имён: ["sda", "sdb"]
    "psu_efficiency": 0.87,
    "scale": 1.0,
    "offset_w": 0.0,
}

MAX_GAP_S = 120          # дольше без замера (сон, выключение) — промежуток не считаем
SAVE_EVERY_S = 60
KEEP_HOURS = 48
KEEP_DAYS = 400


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


def rotational_disks(sys_root: Path = SYS) -> list[str]:
    """Вращающиеся диски (HDD) из /sys/block, без loop, zram, md, dm."""
    out = []
    try:
        for d in sorted((sys_root / "block").iterdir()):
            if d.name.startswith(("loop", "zram", "ram", "md", "dm-", "sr", "nbd")):
                continue
            try:
                if (d / "queue" / "rotational").read_text().strip() == "1":
                    out.append(d.name)
            except OSError:
                continue
    except OSError:
        pass
    return out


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
def model_watts(cfg: dict, cpu_w: float, disk_states: list[str]) -> dict:
    """Части мощности и итог от розетки. Все значения в ваттах."""
    per = {"active": cfg["hdd_active_w"], "idle": cfg["hdd_idle_w"], "standby": cfg["hdd_standby_w"]}
    disks = sum(per.get(s, cfg["hdd_idle_w"]) for s in disk_states)
    base = float(cfg["base_w"])
    eff = min(1.0, max(0.5, float(cfg["psu_efficiency"])))
    dc = cpu_w + disks + base
    wall = dc / eff
    k = float(cfg.get("scale", 1.0))
    off = float(cfg.get("offset_w", 0.0))
    total = max(0.0, wall * k + off)
    # поправка (scale, offset) раскладывается по частям пропорционально, чтобы сумма совпадала с итогом
    f = total / wall if wall > 0 else 1.0
    return {"total": total, "cpu": cpu_w * f, "disks": disks * f, "base": base * f, "loss": (wall - dc) * f}


def cpu_model_watts(cfg: dict, load_percent: float) -> float:
    lo, hi = float(cfg["cpu_idle_w"]), float(cfg["cpu_max_w"])
    x = max(0.0, min(1.0, load_percent / 100))
    return lo + (hi - lo) * x ** 1.1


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
        self.cfg = {**DEFAULTS, **(cfg or {})}
        self.path = path
        self.lock = threading.Lock()
        self.rapl = RaplMeter(sys_root)
        disks = self.cfg["disks"]
        names = rotational_disks(sys_root) if disks in ("auto", None, "") else [str(x) for x in disks]
        self.disks = DiskActivity(names, float(self.cfg["standby_after_min"]) * 60, proc)
        self.log = EnergyLog(self._load())
        self.last_t: float | None = None
        self.last_w: float | None = None
        self.saved_at = time.monotonic()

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
        cpu_w = rapl_w if measured else cpu_model_watts(self.cfg, cpu_percent)
        states = self.disks.states(mono)
        parts = model_watts(self.cfg, cpu_w, states)
        w = parts["total"]
        with self.lock:
            # трапеция между прошлым и нынешним замером; большой разрыв (сон, выключение) не считаем
            if self.last_t is not None and 0 < now - self.last_t <= MAX_GAP_S:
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
                "diskStates": states,
                "hours": hours,
                "avg24": round(avg, 2) if avg is not None else None,
                "todayKwh": round(self.log.days.get(_day_key(now), 0.0) / 1000, 6),
                "monthKwh": round(self.log.month_wh(now) / 1000, 6),
                "prevMonthKwh": round(self.log.prev_month_wh(now) / 1000, 3),
                "since": self.log.since,
            }
        if mono - self.saved_at >= SAVE_EVERY_S:
            self.save()
        return out
