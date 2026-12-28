"""slimhub-backup: программы Docker, VPN и блокировка интернета, уведомления."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import urllib.request
from pathlib import Path

from . import core, report


# ---------------------------------------------------------------- программы (Docker)

def boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def _stopped() -> dict:
    d = core.read_json(core.STATE / "stopped.json") or {}
    if d.get("blocked") and d.get("boot") != boot_id():
        d["blocked"] = False                 # после перезагрузки правил nftables уже нет
    return d


def _set_stopped(**kw) -> None:
    d = _stopped()
    d.update(kw)
    core.write_json(core.STATE / "stopped.json", d)


def runtipi_containers(runner: core.Runner, skip: re.Pattern | None = None) -> list[str]:
    """Работающие контейнеры Runtipi (его службы и приложения); чужие контейнеры не трогаем."""
    if not shutil.which("docker"):
        return []
    fmt = '{{.ID}}|{{.Names}}|{{.Label "runtipi.managed"}}|{{.Label "com.docker.compose.project.working_dir"}}'
    r = runner.run(["docker", "ps", "--no-trunc", "--format", fmt], timeout=60)
    out = []
    for line in r.stdout.splitlines():
        f = line.split("|")
        if len(f) != 4:
            continue
        cid, name, managed, wd = f
        if skip and skip.search(name):
            continue
        if managed == "true" or name.startswith("runtipi") or wd == str(core.TIPI) or wd.startswith(str(core.TIPI) + "/"):
            db = 0 if re.search(r"db|postgres|redis|mariadb|mysql|mongo|valkey", name) else 1
            out.append((db, name, cid))
    return [c for _, _, c in sorted(out)]           # базы первыми — так же и запускаем


def stop_apps(runner: core.Runner, keep_dns: bool = False) -> list[str]:
    ids = runtipi_containers(runner, core.DNS_APPS if keep_dns else None)
    if ids:
        # запоминаем до остановки: после сбоя tick запустит их снова (и те, что не запустились в прошлый раз)
        _set_stopped(containers=[c for c in _stopped().get("containers") or [] if c not in ids] + ids)
        runner.run(["docker", "stop", "-t", "60", *reversed(ids)], timeout=900)
    return ids


def start_apps(runner: core.Runner) -> list[str]:
    """Запускает остановленные программы. Не запустившиеся остаются в списке, их снова запустит проверка расписания:
    Docker мог быть выключен (сервер завершал работу, мастер RAID остановил службы). Сколько раз Docker ответил отказом,
    считается для каждой программы: дольше START_TRIES проверок не пробуем."""
    s = _stopped()
    ids, tries = list(s.get("containers") or []), dict(s.get("tries") or {})
    failed, left = [], []
    down = False
    for cid in ids:
        if down:
            failed.append(cid)
            left.append(cid)
            continue
        try:
            r = runner.run(["docker", "start", cid], check=False, timeout=300)
            rc, why = r.returncode, (r.stderr or "").lower()
        except core.BackupError as e:                         # не ответил за отведённое время
            rc, why = 1, e.code
        if rc == 0 or "no such container" in why:        # удалена, пока шла копия, — запускать нечего
            tries.pop(cid, None)
            continue
        failed.append(cid)
        if "docker daemon" in why or why == "command_missing":
            down = True                                  # Docker не работает: остальные тоже не запустятся
        else:
            tries[cid] = tries.get(cid, 0) + 1
        if tries.get(cid, 0) < core.START_TRIES:
            left.append(cid)
    _set_stopped(containers=left, tries={c: n for c, n in tries.items() if c in left})
    return failed


# ---------------------------------------------------------------- VPN и блокировка интернета

def vpn_request(body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(core.VPN_API, data=data, headers={"Content-Type": "application/json"} if data else {},
                                 method="POST" if data else "GET")
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return {}


def vpn_connected() -> bool:
    return vpn_request().get("state") == "connected"


def cgroup_of(pid: str) -> str | None:
    try:
        for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
            if line.startswith("0::/") and len(line) > 4:
                return line[4:]
    except OSError:
        pass
    return None


def vpn_cgroups(runner: core.Runner) -> list[str]:
    found = []
    r = runner.run(["pgrep", "-f", "adguardvpn"], check=False, timeout=10)
    for pid in r.stdout.split():
        cg = cgroup_of(pid)
        if cg:
            found.append(cg)
    found.append(core.VPN_UNIT_CGROUP)
    return [c for i, c in enumerate(found)
            if c not in found[:i] and re.fullmatch(r"[A-Za-z0-9_.@\\:/-]+", c) and Path("/sys/fs/cgroup", c).is_dir()]


def local_networks(runner: core.Runner) -> tuple[list[str], list[str]]:
    """Подсети, подключённые напрямую (кроме туннелей): домашняя сеть и сети Docker."""
    v4, v6 = [], []
    for fam, out in (("-4", v4), ("-6", v6)):
        r = runner.run(["ip", "-j", fam, "route", "show"], check=False, timeout=10)
        try:
            routes = json.loads(r.stdout or "[]")
        except ValueError:
            continue
        for x in routes:
            dst, dev = x.get("dst") or "", x.get("dev") or ""
            if dst == "default" or x.get("gateway") or "/" not in dst or re.match(r"tun|tap|wg|utun|ppp", dev):
                continue
            if int(dst.split("/")[1]) >= (8 if fam == "-4" else 32) and re.fullmatch(r"[0-9a-fA-F.:/]+", dst):
                out.append(dst)
    return v4, v6


def block_rules(cgroups: list[str], v4: list[str], v6: list[str]) -> str:
    """Правила nftables: наружу — только сама VPN; домашняя сеть, пульт и Docker работают."""
    nets4 = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "224.0.0.0/4",
             "255.255.255.255"]
    nets4 += [n for n in v4 if not _inside(n, nets4)]
    nets6 = ["::1", "fe80::/10", "fc00::/7", "ff00::/8"]
    nets6 += [n for n in v6 if not _inside(n, nets6)]
    lan = f"    ip daddr {{ {', '.join(nets4)} }} accept\n    ip6 daddr {{ {', '.join(nets6)} }} accept\n"
    allow = "".join(f'    socket cgroupv2 level {len(c.split("/"))} "{c}" accept\n' for c in cgroups)
    return (f"table inet {core.NFT_TABLE}\ndelete table inet {core.NFT_TABLE}\ntable inet {core.NFT_TABLE} {{\n"
            "  chain output {\n    type filter hook output priority 0; policy accept;\n"
            f'    oifname "lo" accept\n{lan}{allow}    counter reject\n  }}\n'
            "  chain forward {\n    type filter hook forward priority 0; policy accept;\n"
            f"{lan}    counter reject\n  }}\n}}\n")


def _inside(net: str, nets: list[str]) -> bool:
    import ipaddress
    try:
        a = ipaddress.ip_network(net, strict=False)
        return any(a.version == b.version and a.subnet_of(b)
                   for b in (ipaddress.ip_network(x, strict=False) for x in nets))
    except ValueError:
        return True                                  # непонятную запись в правила не добавляем


def block_internet(runner: core.Runner, also_self: bool = False) -> None:
    cg = vpn_cgroups(runner)
    if also_self:                                    # для уведомления ntfy — единственное исключение
        own = cgroup_of("self")
        if own:
            cg.append(own)
    v4, v6 = local_networks(runner)
    runner.run(["nft", "-f", "-"], input=block_rules(cg, v4, v6), timeout=30)
    _set_stopped(blocked=True, boot=boot_id())


def unblock_internet(runner: core.Runner) -> None:
    runner.run(["nft", "delete", "table", "inet", core.NFT_TABLE], check=False, timeout=30)
    _set_stopped(blocked=False)
    report.publish(core.load_config())


def reconnect_vpn(runner: core.Runner, wait: float | None = None) -> bool:
    """Ждёт VPN и только после этого снимает блокировку. False — блокировка остаётся."""
    wait = float(os.environ.get("SLIMHUB_BACKUP_VPN_WAIT") or 120) if wait is None else wait
    end = time.monotonic() + wait
    asked = False
    while True:
        if vpn_connected():
            unblock_internet(runner)
            return True
        if not asked:
            vpn_request({"action": "connect"})
            asked = True
        if time.monotonic() >= end:
            return False
        time.sleep(min(5.0, max(wait / 4, 0.2)))


# ---------------------------------------------------------------- уведомления

NOTIFY_LOG_KEEP = 20


def notify_state(cfg: dict | None) -> str:
    """Для строки «Уведомления» в настройках: on — включены, off — были включены и выключены, none — не настроены."""
    n = (cfg or {}).get("notify") or {}
    return "on" if n.get("url") else "off" if n.get("ever") else "none"


def notify_log() -> list[dict]:
    log = core.read_json(core.STATE / "notify.json") or []
    return [x for x in log if isinstance(x, dict)][-NOTIFY_LOG_KEEP:]


def _log_notify(event: str, text: str, sent: bool) -> None:
    """Последние отправленные уведомления: их показывает окно «Уведомления»."""
    try:
        core.write_json(core.STATE / "notify.json", (notify_log() + [{"ts": int(time.time()), "event": event, "text": text, "sent": sent}])[-NOTIFY_LOG_KEEP:])
    except OSError:
        pass


def notify(cfg: dict | None, event: str, text: str, runner: core.Runner) -> None:
    n = (cfg or {}).get("notify") or {}
    url = n.get("url")
    if not url or not core.NTFY_RE.match(url) or not (n.get("events") or {}).get(event):
        return
    blocked = _stopped().get("blocked")
    sent = False
    try:
        if blocked:
            block_internet(runner, also_self=True)
        req = urllib.request.Request(url, data=text.encode("utf-8"), method="POST", headers={"Title": "Slimhub"})
        urllib.request.urlopen(req, timeout=20).close()
        sent = True
    except (OSError, ValueError, core.BackupError):
        pass
    finally:
        if blocked:
            try:
                block_internet(runner)
            except core.BackupError:
                pass
        _log_notify(event, text, sent)


# Тексты уведомлений: помощник ставится отдельно от лаунчера, поэтому свои, на языке из настроек.
TEXTS = {
    "ru": {"error": "Копия не удалась: {x}", "nospace": "Не хватает места для копии: {x}",
           "vpn": "VPN не подключился после копии. Интернет на сервере заблокирован.",
           "missed": "Копия не сделана: сервер был выключен.",
           "restore": "Восстановление прервалось. Запустите его снова.",
           "stuck": "Облако или диск копии не отвечает: {x}. Попытки продолжаются.",
           "stale": "Копии давно не было: {x}", "success": "Копия готова: {x}"},
    "de": {"error": "Sicherung fehlgeschlagen: {x}", "nospace": "Nicht genug Platz für die Sicherung: {x}",
           "vpn": "VPN wurde nach der Sicherung nicht verbunden. Das Internet des Servers ist gesperrt.",
           "missed": "Sicherung nicht erstellt: Der Server war ausgeschaltet.",
           "restore": "Die Wiederherstellung wurde unterbrochen. Starten Sie sie erneut.",
           "stuck": "Cloud oder Sicherungsdatenträger antwortet nicht: {x}. Es wird weiter versucht.",
           "stale": "Seit längerem keine Sicherung: {x}", "success": "Sicherung fertig: {x}"},
    "en": {"error": "Backup failed: {x}", "nospace": "Not enough space for the backup: {x}",
           "vpn": "VPN did not reconnect after the backup. The server's internet access is blocked.",
           "missed": "Backup not made: the server was switched off.",
           "restore": "The restore was interrupted. Start it again.",
           "stuck": "The backup cloud or drive is not responding: {x}. Retrying.",
           "stale": "No backup for a while: {x}", "success": "Backup finished: {x}"},
}


def text(cfg: dict | None, event: str, x: str = "") -> str:
    return TEXTS.get((cfg or {}).get("language"), TEXTS["en"])[event].format(x=x)
