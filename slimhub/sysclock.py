"""Дата, время и часовой пояс сервера (Настройки → Система → «Дата и время»): systemd-timedated через timedatectl.

Права на смену пояса, времени и синхронизации даёт правило polkit 50-slimhub.rules (org.freedesktop.timedate1.*):
лаунчер работает службой systemd --user вне активной сессии, и разрешения «для пользователя у консоли» к нему
не относятся.

  current_tz()     — часовой пояс по ссылке /etc/localtime, без запуска программ (для события stats)
  state()          — пояс, синхронизация по сети, есть ли служба синхронизации, синхронизировано ли время
  zones()          — все часовые пояса со смещением от UTC
  set_timezone(tz) — сменить часовой пояс
  set_ntp(on)      — включить или выключить синхронизацию времени по сети
  set_time(value)  — выставить дату и время вручную («ГГГГ-ММ-ДД ЧЧ:ММ:СС», местное время); только без синхронизации

timedatectl запускается с LC_ALL=C: ошибки разбираются по английскому тексту и переводятся в i18n.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from slimhub import i18n

log = logging.getLogger(__name__)

TIMEDATECTL = "timedatectl"
LOCALTIME = Path("/etc/localtime")
ZONEINFO = Path("/usr/share/zoneinfo")
# Ручное время: разумные границы, чтобы опечатка в годе не увела часы на век вперёд (сертификаты, VPN, кэш).
YEAR_MIN, YEAR_MAX = 2024, 2099
TZ_RE = re.compile(r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*$")


class TimedatectlMissing(Exception):
    """timedatectl не установлен (нет systemd-timedated)."""


def _env() -> dict:
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env.pop("LANGUAGE", None)
    return env


def _run(args: list[str], timeout: float = 10) -> tuple[int, str, str]:
    """Запуск timedatectl. Нет программы — TimedatectlMissing; тайм-аут — код 124, как у timeout(1)."""
    try:
        p = subprocess.run([TIMEDATECTL, *args], capture_output=True, text=True, timeout=timeout, env=_env(),
                           stdin=subprocess.DEVNULL)
    except FileNotFoundError as e:
        raise TimedatectlMissing() from e
    except subprocess.TimeoutExpired:
        return 124, "", "Timeout expired"
    return p.returncode, p.stdout, p.stderr


# ---------- разбор ----------
def parse_show(text: str) -> dict[str, str]:
    """`timedatectl show` → словарь «свойство → значение»."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep and k.strip():
            out[k.strip()] = v.strip()
    return out


def tz_from_link(target: str) -> str | None:
    """Цель ссылки /etc/localtime → имя пояса: «../usr/share/zoneinfo/Europe/Berlin» → «Europe/Berlin»."""
    if "zoneinfo/" not in target:
        return None
    name = target.split("zoneinfo/", 1)[1]
    for prefix in ("posix/", "right/"):
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name if TZ_RE.match(name) else None


def utc_offset(tz: str, now: datetime | None = None) -> str:
    """Смещение пояса от UTC сейчас: «+01:00», «-03:30», «+00:00». Неизвестный пояс — пустая строка."""
    try:
        from zoneinfo import ZoneInfo
        off = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz)).utcoffset()
    except Exception:  # noqa: BLE001 — нет tzdata или пояса: смещение просто не показывается
        return ""
    if off is None:
        return ""
    mins = int(off.total_seconds() // 60)
    sign = "+" if mins >= 0 else "-"
    mins = abs(mins)
    return f"{sign}{mins // 60:02d}:{mins % 60:02d}"


ERRORS = (   # (код, признак в тексте timedatectl)
    ("denied", "access denied"),
    ("denied", "interactive authentication required"),
    ("denied", "not authorized"),
    ("ntp_on", "automatic time synchronization is enabled"),
    ("no_ntp", "ntp not supported"),
    ("bad_tz", "invalid or not installed time zone"),
    ("bad_tz", "invalid time zone"),
    ("no_timedated", "failed to connect to bus"),
    ("no_timedated", "could not activate remote peer"),
    ("timeout", "timeout"),
)


def classify(text: str) -> str:
    low = (text or "").lower()
    for code, needle in ERRORS:
        if needle in low:
            return code
    return "failed"


def _err(code: str, raw: str = "") -> dict:
    reason = (raw or "").strip().splitlines()[-1][:160] if (raw or "").strip() else ""
    if reason.lower().startswith("failed to "):
        reason = reason.split(":", 1)[-1].strip() or reason
    return {"ok": False, "code": code, "error": i18n.t("clock.err_" + code, reason=reason or "?")}


# ---------- чтение ----------
def current_tz() -> str | None:
    """Часовой пояс по ссылке /etc/localtime. Не ссылка (пояс скопирован файлом) — None."""
    try:
        return tz_from_link(os.readlink(LOCALTIME))
    except OSError:
        return None


def state() -> dict:
    """Состояние часов сервера для окна «Дата и время».

    tz — пояс, ntp — синхронизация включена, canNtp — служба синхронизации есть, synced — время уже
    сверено с сервером точного времени, now — текущее время сервера (секунды Unix).
    """
    try:
        rc, out, err = _run(["show"])
    except TimedatectlMissing:
        tz = current_tz()
        return {"ok": False, "code": "no_timedated", "error": i18n.t("clock.err_no_timedated", reason=""),
                "tz": tz, "offset": utc_offset(tz) if tz else "", "ntp": False, "canNtp": False, "synced": False,
                "now": datetime.now(timezone.utc).timestamp()}
    if rc != 0:
        tz = current_tz()
        res = _err(classify(err or out), err or out)
        res.update({"tz": tz, "offset": utc_offset(tz) if tz else "", "ntp": False, "canNtp": False, "synced": False,
                    "now": datetime.now(timezone.utc).timestamp()})
        return res
    p = parse_show(out)
    tz = p.get("Timezone") or current_tz() or "UTC"
    yes = lambda k: p.get(k, "").lower() == "yes"   # noqa: E731
    return {"ok": True, "tz": tz, "offset": utc_offset(tz), "ntp": yes("NTP"), "canNtp": yes("CanNTP"),
            "synced": yes("NTPSynchronized"), "rtcLocal": yes("LocalRTC"),
            "now": datetime.now(timezone.utc).timestamp()}


def _zone_names() -> list[str]:
    """Имена поясов: `timedatectl list-timezones`, без него — каталог zoneinfo."""
    try:
        rc, out, _ = _run(["list-timezones"], timeout=15)
        if rc == 0:
            names = [x.strip() for x in out.splitlines() if TZ_RE.match(x.strip())]
            if names:
                return names
    except TimedatectlMissing:
        pass
    try:
        from zoneinfo import available_timezones
        return sorted(z for z in available_timezones() if "/" in z or z == "UTC")
    except Exception:  # noqa: BLE001
        return []


def zones() -> dict:
    """Все пояса: [{id: 'Europe/Berlin', offset: '+01:00'}], отсортированы по имени."""
    now = datetime.now(timezone.utc)
    names = _zone_names()
    if not names:
        return _err("no_zones")
    return {"ok": True, "zones": [{"id": z, "offset": utc_offset(z, now)} for z in names]}


# ---------- изменение ----------
def _do(args: list[str], timeout: float = 15) -> dict | None:
    """Команда изменения. None — успех, иначе ответ с ошибкой."""
    try:
        rc, out, err = _run(args, timeout=timeout)
    except TimedatectlMissing:
        return _err("no_timedated")
    if rc == 124:
        return _err("timeout")
    if rc != 0:
        log.warning("timedatectl %s: %s", args[0], (err or out).strip())
        return _err(classify(err or out), err or out)
    return None


def set_timezone(tz) -> dict:
    if not isinstance(tz, str) or not TZ_RE.match(tz) or len(tz) > 64:
        return _err("bad_tz")
    names = _zone_names()
    if names and tz not in names:
        return _err("bad_tz")
    res = _do(["set-timezone", tz])
    return res or state()


def set_ntp(on: bool) -> dict:
    res = _do(["set-ntp", "true" if on else "false"])
    return res or state()


def parse_manual(value) -> datetime | None:
    """«ГГГГ-ММ-ДД ЧЧ:ММ[:СС]» → datetime; неверная дата или год вне YEAR_MIN…YEAR_MAX — None."""
    if not isinstance(value, str):
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.strptime(value.strip(), fmt)
        except ValueError:
            continue
        return dt if YEAR_MIN <= dt.year <= YEAR_MAX else None
    return None


def set_time(value) -> dict:
    """Ручное время (местное, в поясе сервера). При включённой синхронизации timedated откажет — проверяем сами."""
    dt = parse_manual(value)
    if dt is None:
        return _err("bad_time")
    cur = state()
    if cur.get("ntp"):
        return _err("ntp_on")
    res = _do(["set-time", dt.strftime("%Y-%m-%d %H:%M:%S")])
    return res or state()
