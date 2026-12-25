"""Контроль здоровья дисков: SMART системного диска, дисков RAID и остальных, плюс деградация массивов.

Проверяет служба slimhub-smart (таймер, root, каждые 15 минут) и пишет результат в status.json, который
лаунчер читает без прав root. О новой проблеме служба сообщает в журнал и, если задан адрес, по HTTP
(ntfy или совместимый сервис) — тогда уведомление придёт на телефон и при выключенном телевизоре.

Файл самодостаточен (только стандартная библиотека): install.sh копирует его в каталог root.

    slimhub-smart check         проверить диски, записать status.json, отправить новые уведомления
    slimhub-smart status        показать последний результат
    slimhub-smart test-notify   отправить пробное уведомление

Диски только читаются; уснувший диск не будится.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

STATE_DIR = Path("/var/lib/slimhub-smart")
STATUS_FILE = STATE_DIR / "status.json"
CONFIG_FILE = Path("/etc/slimhub/smart.json")
MDSTAT = Path("/proc/mdstat")
MEDIA = "/opt/runtipi/media"

DEFAULTS = {
    "notify_url": "",        # например https://ntfy.sh/<своя-тема>; пусто — только экран телевизора и журнал
    "language": "en",        # язык уведомлений: en | ru | de
    "temp_hdd": 55,          # °C, порог предупреждения; на 10 °C выше — опасно
    "temp_ssd": 70,
    "temp_nvme": 75,
    "wear_percent": 90,      # износ SSD/NVMe, %
}
TEMP_HYSTERESIS = 3          # предупреждение о температуре снимается на 3 °C ниже порога
CRC_KEEP = 7 * 86400         # рост ошибок кабеля показывается неделю
STALE_AFTER = 3600           # результат старше часа считается устаревшим
RANK = {"unknown": 0, "ok": 1, "warn": 2, "crit": 3}
CRIT = {"health_failed", "attr_failing", "pending", "uncorrectable", "nvme_warning", "spare_low", "temp_high", "degraded"}
COUNTED = {"reallocated", "pending", "uncorrectable", "reported", "media_errors"}   # рост числа — новое уведомление
WEAR_ATTRS = ("SSD_Life_Left", "Wear_Leveling_Count", "Percent_Lifetime_Remain", "Media_Wearout_Indicator")

TEXT = {
    "en": {
        "health_failed": "SMART self-assessment failed", "attr_failing": "an attribute is below its threshold",
        "pending": "unreadable sectors: {n}", "uncorrectable": "uncorrectable sectors: {n}",
        "reallocated": "reallocated sectors: {n}", "reported": "uncorrectable read errors: {n}",
        "crc": "transfer errors are growing (check the cable)", "nvme_warning": "NVMe critical warning",
        "spare_low": "spare blocks are running out", "media_errors": "media errors: {n}",
        "wear": "wear: {n}%", "temp": "temperature {n} °C", "temp_high": "overheating: {n} °C",
        "degraded": "RAID array {name} is degraded: data is not protected",
        "stopped": "RAID array {name} is not running: its files are unavailable. Start it in Slimhub: Settings, System, Disks & RAID",
        "extra": "RAID array {name} is not mounted: its files are unavailable. Check the drives in Slimhub: Settings, System, Disks & RAID",
        "media": "Media library is not mounted: photos and videos are unavailable. Check the drives in Slimhub: Settings, System, Disks & RAID",
        "system": "system disk", "raid": "RAID disk", "other": "disk",
        "advice": "Back up important data and plan a replacement.", "test": "Test notification from Slimhub.",
    },
    "ru": {
        "health_failed": "самопроверка SMART не пройдена", "attr_failing": "атрибут ниже порога",
        "pending": "нечитаемые секторы: {n}", "uncorrectable": "неисправимые секторы: {n}",
        "reallocated": "переназначенные секторы: {n}", "reported": "неисправленные ошибки чтения: {n}",
        "crc": "растут ошибки передачи (проверьте кабель)", "nvme_warning": "критическое предупреждение NVMe",
        "spare_low": "заканчиваются резервные блоки", "media_errors": "ошибки носителя: {n}",
        "wear": "износ: {n} %", "temp": "температура {n} °C", "temp_high": "перегрев: {n} °C",
        "degraded": "Массив RAID {name} деградирован: данные без защиты",
        "stopped": "Массив RAID {name} не запущен: файлы на нём недоступны. Запустите его в Slimhub: Настройки, Система, Диски и RAID",
        "extra": "Массив {name} не подключён: файлы на нём недоступны. Проверьте диски в Slimhub: Настройки, Система, Диски и RAID",
        "media": "Медиатека не подключена: фото и фильмы недоступны. Проверьте диски в Slimhub: Настройки, Система, Диски и RAID",
        "system": "системный диск", "raid": "диск RAID", "other": "диск",
        "advice": "Сделайте копию важных данных и запланируйте замену.", "test": "Пробное уведомление Slimhub.",
    },
    "de": {
        "health_failed": "SMART-Selbstbewertung nicht bestanden", "attr_failing": "ein Attribut liegt unter dem Grenzwert",
        "pending": "nicht lesbare Sektoren: {n}", "uncorrectable": "nicht korrigierbare Sektoren: {n}",
        "reallocated": "neu zugewiesene Sektoren: {n}", "reported": "nicht korrigierbare Lesefehler: {n}",
        "crc": "Übertragungsfehler nehmen zu (Kabel prüfen)", "nvme_warning": "kritische NVMe-Warnung",
        "spare_low": "Reserveblöcke gehen zur Neige", "media_errors": "Medienfehler: {n}",
        "wear": "Verschleiß: {n} %", "temp": "Temperatur {n} °C", "temp_high": "Überhitzung: {n} °C",
        "degraded": "RAID-Verbund {name} ist degradiert: Daten sind ungeschützt",
        "stopped": "RAID-Verbund {name} läuft nicht: Seine Dateien sind nicht verfügbar. In Slimhub starten: Einstellungen, System, Laufwerke & RAID",
        "extra": "Verbund {name} ist nicht eingehängt: Seine Dateien sind nicht verfügbar. Laufwerke in Slimhub prüfen: Einstellungen, System, Laufwerke & RAID",
        "media": "Mediathek nicht eingehängt: Fotos und Filme sind nicht verfügbar. Laufwerke in Slimhub prüfen: Einstellungen, System, Laufwerke & RAID",
        "system": "Systemlaufwerk", "raid": "RAID-Laufwerk", "other": "Laufwerk",
        "advice": "Wichtige Daten sichern und Austausch einplanen.", "test": "Testnachricht von Slimhub.",
    },
}


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o644)        # читает лаунчер
    os.replace(tmp, path)


def load_config(path: Path = CONFIG_FILE) -> dict:
    cfg = {**DEFAULTS, **_read_json(path)}
    if cfg["language"] not in TEXT:
        cfg["language"] = "en"
    return cfg


# ---------- какие диски есть ----------
def _walk(node: dict):
    yield node
    for c in node.get("children") or []:
        yield from _walk(c)


def parse_disks(tree: list[dict]) -> list[dict]:
    """Физические диски из `lsblk -J` с ролью: system (на нём /), raid (участник md) или other."""
    out = []
    for n in tree:
        name = n.get("name") or ""
        if n.get("type") != "disk" or re.match(r"^(loop|ram|zram|sr|fd|md)\d", name):
            continue
        nodes = list(_walk(n))
        mounts = [m for x in nodes for m in (x.get("mountpoints") or []) if m]
        raid = any(str(x.get("type") or "").startswith("raid") or x.get("fstype") == "linux_raid_member" for x in nodes)
        rota = n.get("rota") in (True, 1, "1")
        out.append({
            "name": name, "path": n.get("path") or "/dev/" + name,
            "model": (n.get("model") or "").strip() or name, "serial": (n.get("serial") or "").strip(),
            "size": _int(n.get("size")),
            "kind": "nvme" if name.startswith("nvme") else "hdd" if rota else "ssd",
            "role": "system" if "/" in mounts else "raid" if raid else "other",
        })
    return out


def list_disks() -> list[dict]:
    r = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,ROTA,FSTYPE,MOUNTPOINTS"],
                       capture_output=True, text=True, timeout=30, check=True)
    return parse_disks(json.loads(r.stdout).get("blockdevices") or [])


def degraded_arrays(text: str) -> list[str]:
    """Имена массивов md, работающих не на всех дисках (/proc/mdstat: [2/1])."""
    out, name = [], None
    for line in text.splitlines():
        m = re.match(r"^(md\S+)\s*:", line)
        if m:
            name = m.group(1)
            continue
        c = re.search(r"\[(\d+)/(\d+)\]", line)
        if name and c:
            if int(c.group(2)) < int(c.group(1)):
                out.append(name)
            name = None
    return out


def stopped_arrays(text: str, known: set[str], uuid_of) -> list[str]:
    """Массивы сервера (UUID есть в mdadm.conf), которые ядро не запустило: «md0 : inactive …». Контейнеры IMSM и DDF
    (super external) неактивны всегда; массив с чужого диска — не авария."""
    out, lines = [], text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(md\S+)\s*:\s*inactive\b", line)
        if m and "external:" not in (lines[i + 1] if i + 1 < len(lines) else ""):
            uuid = uuid_of(m.group(1))
            if not uuid or uuid in known:
                out.append(m.group(1))
    return out


def md_uuid(name: str) -> str:
    try:
        r = subprocess.run(["mdadm", "--detail", "--export", "/dev/" + name], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"^MD_UUID=(\S+)", r.stdout, re.M)
    return m.group(1).lower() if m else ""


def known_uuids(path: Path = Path("/etc/mdadm/mdadm.conf")) -> set[str]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return set()
    return {u.lower() for ln in lines if not ln.lstrip().startswith("#") for u in re.findall(r"\bUUID=([0-9A-Fa-f:]+)", ln)}


def media_offline(fstab: Path = Path("/etc/fstab"), mounts: Path = Path("/proc/self/mounts"), media: str = MEDIA) -> bool:
    """Медиатека есть в fstab, но не подключена."""
    try:
        rows = [ln.split() for ln in fstab.read_text(encoding="utf-8", errors="replace").splitlines()]
        now = [ln.split() for ln in mounts.read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return False
    wanted = any(len(f) > 3 and not f[0].startswith("#") and f[1] == media and "noauto" not in f[3].split(",") for f in rows)
    return wanted and not any(len(f) > 1 and f[1] == media for f in now)


def extras_offline(fstab: Path = Path("/etc/fstab"), mounts: Path = Path("/proc/self/mounts")) -> list[str]:
    """Дополнительные массивы (/srv/raidN, их создаёт мастер RAID), которые не подключены."""
    try:
        rows = [ln.split() for ln in fstab.read_text(encoding="utf-8", errors="replace").splitlines()]
        now = {f[1] for f in (ln.split() for ln in mounts.read_text(encoding="utf-8", errors="replace").splitlines()) if len(f) > 1}
    except OSError:
        return []
    return [f[1].rsplit("/", 1)[1] for f in rows if len(f) > 3 and re.fullmatch(r"/srv/raid\d{1,2}", f[1]) and not f[0].startswith("#") and f[1] not in now]


# ---------- SMART ----------
def read_smart(path: str) -> dict | None:
    """JSON от smartctl; {"asleep": True} для уснувшего диска; None — SMART недоступен."""
    try:
        r = subprocess.run(["smartctl", "-i", "-H", "-A", "-l", "devstat,7", "-n", "standby,0", "-j", path],
                           capture_output=True, text=True, timeout=60)
        data = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    messages = " ".join(str(m.get("string", "")) for m in (data.get("smartctl") or {}).get("messages") or [])
    if re.search(r"\b(STANDBY|SLEEP) mode", messages):
        return {"asleep": True}
    if not any(k in data for k in ("smart_status", "ata_smart_attributes", "nvme_smart_health_information_log")):
        return None
    return data


def evaluate(data: dict, kind: str, cfg: dict, prev: dict, now: float) -> dict:
    """Разбор ответа smartctl → {level, problems: [{code, value}], temp, wear, hours, crc, crc_at}."""
    problems: dict[str, int | None] = {}
    wear = hours = crc = None
    temp = (data.get("temperature") or {}).get("current")
    hours = (data.get("power_on_time") or {}).get("hours")

    if (data.get("smart_status") or {}).get("passed") is False:
        problems["health_failed"] = None
    codes = {5: "reallocated", 187: "reported", 197: "pending", 198: "uncorrectable"}
    for a in (data.get("ata_smart_attributes") or {}).get("table") or []:
        aid, raw = a.get("id"), _int((a.get("raw") or {}).get("value"))
        if aid in codes and raw > 0:
            problems[codes[aid]] = raw
        if aid == 199:
            crc = raw
        if a.get("when_failed") == "now":
            problems["attr_failing"] = None
        if a.get("name") in WEAR_ATTRS and kind == "ssd" and 0 < _int(a.get("value")) <= 100:
            wear = 100 - _int(a.get("value"))        # нормированное значение — остаток ресурса

    # точные данные об износе важнее догадки по атрибуту
    for page in (data.get("ata_device_statistics") or {}).get("pages") or []:
        for row in page.get("table") or []:
            if row.get("name") == "Percentage Used Endurance Indicator" and (row.get("flags") or {}).get("valid", True):
                wear = _int(row.get("value"))
    if "current_percent" in (data.get("endurance_used") or {}):
        wear = _int(data["endurance_used"]["current_percent"])

    nvme = data.get("nvme_smart_health_information_log") or {}
    if nvme:
        if _int(nvme.get("critical_warning")) & ~0x02:      # бит 1 — температура, она проверяется отдельно
            problems["nvme_warning"] = None
        if _int(nvme.get("media_errors")) > 0:
            problems["media_errors"] = _int(nvme["media_errors"])
        if "available_spare" in nvme and _int(nvme["available_spare"]) < _int(nvme.get("available_spare_threshold")):
            problems["spare_low"] = None
        if "percentage_used" in nvme:
            wear = _int(nvme["percentage_used"])
    if wear is not None and wear >= _int(cfg["wear_percent"]):
        problems["wear"] = wear

    if temp is not None:
        limit = _int(cfg["temp_" + kind])
        had = {p["code"] for p in prev.get("problems") or []}
        if temp >= limit + 10 - (TEMP_HYSTERESIS if "temp_high" in had else 0):
            problems["temp_high"] = temp
        elif temp >= limit - (TEMP_HYSTERESIS if had & {"temp", "temp_high"} else 0):
            problems["temp"] = temp

    # ошибки CRC копятся за всю жизнь диска: важен только рост
    crc_at = prev.get("crc_at")
    if crc is not None and prev.get("crc") is not None and crc > prev["crc"]:
        crc_at = now
    if crc_at and now - crc_at < CRC_KEEP:
        problems["crc"] = None

    level = "crit" if set(problems) & CRIT else "warn" if problems else "ok"
    return {"level": level, "problems": [{"code": c, "value": v} for c, v in problems.items()],
            "temp": temp, "wear": wear, "hours": hours, "crc": crc, "crc_at": crc_at}


def collect(disks: list[dict], reader, cfg: dict, previous: dict, mdstat: str, now: float,
            stopped: list[str] = (), offline: bool = False, extra: list[str] = ()) -> dict:
    old = {d.get("id"): d for d in previous.get("disks") or []}
    out = []
    for d in disks:
        ident = d["serial"] or d["name"]
        prev = old.get(ident) or {}
        data = reader(d["path"])
        if data is None or data.get("asleep"):
            # уснул или не ответил: прежний результат остаётся в силе, чтобы проблема не «исчезала»
            res = {k: prev.get(k) for k in ("temp", "wear", "hours", "crc", "crc_at")}
            res.update(level=prev.get("level") or "unknown", problems=prev.get("problems") or [])
            asleep = bool(data)
        else:
            res, asleep = evaluate(data, d["kind"], cfg, prev, now), False
        out.append({**{k: d[k] for k in ("name", "model", "size", "kind", "role")}, "id": ident, "asleep": asleep, **res})
    arrays = degraded_arrays(mdstat)
    levels = [d["level"] for d in out] + (["crit"] if arrays or stopped or offline or extra else [])
    return {"checked": int(now), "disks": out, "degraded": arrays, "stopped": list(stopped), "media_offline": bool(offline),
            "extras_offline": list(extra),
            "level": max(levels, key=RANK.__getitem__, default="unknown"),
            "notified": previous.get("notified") or {}}


# ---------- уведомления ----------
def problem_text(lang: str, p: dict) -> str:
    return TEXT[lang][p["code"]].format(n=p.get("value"))


def new_messages(status: dict, lang: str) -> tuple[list[str], str, dict]:
    """Строки о проблемах, о которых ещё не сообщали, их худший уровень и новое состояние «уже сообщено»."""
    before = status.get("notified") or {}
    after, lines, level = {}, [], "warn"
    t = TEXT[lang]
    for d in status["disks"]:
        seen = before.get(d["id"]) or {}
        fresh = [p for p in d["problems"]
                 if p["code"] not in seen or (p["code"] in COUNTED and _int(p["value"]) > _int(seen[p["code"]]))]
        if d["problems"]:
            after[d["id"]] = {p["code"]: p["value"] for p in d["problems"]}
        if fresh:
            lines.append(f"{d['model']} ({t[d['role']]}, {d['name']}): " + ", ".join(problem_text(lang, p) for p in fresh))
            if any(p["code"] in CRIT for p in fresh):
                level = "crit"
    for name in status["degraded"]:
        after["array:" + name] = {"degraded": None}
        if "array:" + name not in before:
            lines.append(t["degraded"].format(name=name))
            level = "crit"
    # Ключи «array:…» забываются, как только беда прошла: повторится — сообщим снова
    broken = {"array:" + n + ":stopped": t["stopped"].format(name=n) for n in status.get("stopped") or []}
    if not broken and status.get("media_offline"):
        broken["array::media"] = t["media"]
    if not status.get("stopped"):
        broken.update({f"array::{n}": t["extra"].format(name=n) for n in status.get("extras_offline") or []})
    for key, line in broken.items():
        after[key] = {"stopped": None}
        if key not in before:
            lines.append(line)
            level = "crit"
    # диск, который сейчас не виден, не забывается: вернётся — повторного сообщения не будет
    present = {d["id"] for d in status["disks"]}
    for key, value in before.items():
        if not key.startswith("array:") and key not in present:
            after[key] = value
    return lines, level, after


def send(url: str, text: str, level: str) -> bool:
    if not url.startswith(("https://", "http://")):
        return False
    req = urllib.request.Request(url, data=text.encode("utf-8"), method="POST", headers={
        "Title": f"Slimhub: {socket.gethostname()}".encode("ascii", "replace").decode(),
        "Priority": "5" if level == "crit" else "4", "Tags": "warning",
        "Content-Type": "text/plain; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=15):
            return True
    except (OSError, ValueError) as e:
        print(f"<3>Уведомление не отправлено: {e}", file=sys.stderr)
        return False


def check(cfg: dict, status_file: Path = STATUS_FILE, disks=None, reader=read_smart, mdstat: str | None = None,
          sender=send, now: float | None = None) -> dict:
    live = mdstat is None
    if live:
        try:
            mdstat = MDSTAT.read_text()
        except OSError:
            mdstat = ""
    status = collect(list_disks() if disks is None else disks, reader, cfg, _read_json(status_file), mdstat,
                     time.time() if now is None else now,
                     stopped_arrays(mdstat, known_uuids(), md_uuid) if live else [], live and media_offline(), extras_offline() if live else [])
    lines, level, after = new_messages(status, cfg["language"])
    delivered = True
    if lines:
        for line in lines:
            print(("<2>" if level == "crit" else "<4>") + line)     # префикс — приоритет в журнале systemd
        if cfg["notify_url"]:
            delivered = sender(cfg["notify_url"], "\n".join(lines + [TEXT[cfg["language"]]["advice"]]), level)
    if delivered:       # не дошло — повторить при следующей проверке
        status["notified"] = after
    _write_json(status_file, status)
    return status


def summary(status_file: Path = STATUS_FILE, now: float | None = None) -> dict | None:
    """Результат для лаунчера; None — контроль не установлен или ещё не запускался."""
    st = _read_json(status_file)
    if "disks" not in st:
        return None
    now = time.time() if now is None else now
    keys = ("name", "model", "size", "kind", "role", "level", "problems", "temp", "wear", "hours", "asleep")
    return {"level": st.get("level") or "unknown", "disks": [{k: d.get(k) for k in keys} for d in st["disks"]],
            "degraded": st.get("degraded") or [], "stopped": st.get("stopped") or [], "mediaOffline": bool(st.get("media_offline")), "extrasOffline": st.get("extras_offline") or [],
            "age": max(0, int(now - _int(st.get("checked")))),
            "stale": now - _int(st.get("checked")) > STALE_AFTER}


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    cmd = args[0] if args else "check"
    cfg = load_config()
    if cmd == "check":
        check(cfg)
        return 0
    if cmd == "status":
        st = summary()
        if not st:
            print("Проверки ещё не было: sudo slimhub-smart check")
            return 1
        for d in st["disks"]:
            what = ", ".join(problem_text(cfg["language"], p) for p in d["problems"]) or "-"
            print(f"{d['name']:8} {d['role']:7} {d['level']:8} {d['temp'] if d['temp'] is not None else '-'}°C  {d['model']}: {what}")
        for name in st["degraded"]:
            print(TEXT[cfg["language"]]["degraded"].format(name=name))
        for name in st["stopped"]:
            print(TEXT[cfg["language"]]["stopped"].format(name=name))
        if st["mediaOffline"]:
            print(TEXT[cfg["language"]]["media"])
        for name in st["extrasOffline"]:
            print(TEXT[cfg["language"]]["extra"].format(name=name))
        print(f"проверено {st['age'] // 60} мин назад")
        return 0
    if cmd == "test-notify":
        if not cfg["notify_url"]:
            print(f"Не задан notify_url в {CONFIG_FILE}", file=sys.stderr)
            return 1
        ok = send(cfg["notify_url"], TEXT[cfg["language"]]["test"], "warn")
        print("отправлено" if ok else "не отправлено")
        return 0 if ok else 1
    print("Использование: slimhub-smart check | status | test-notify", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
