#!/usr/bin/env python3
"""slimhub-backup — резервные копии настроек, программ и медиатеки (restic) и восстановление из них.

Устанавливается в /usr/local/lib/slimhub-backup/ (root:root) и запускается как /usr/local/sbin/slimhub-backup:
лаунчер — через sudo, расписание — таймером systemd (slimhub-backup.timer, команда tick).

    slimhub-backup scan                 назначения, данные и их размеры, настройки
    slimhub-backup keygen               новый ключ восстановления (до команды setup)
    slimhub-backup setup|edit|remove|settings          настройки (JSON на stdin)
    slimhub-backup key|hide-key         показать ключ / больше не показывать
    slimhub-backup run|restore          долгие операции: идут в фоне, ход — в /run/slimhub-backup/job.json
    slimhub-backup open                 даты копий на диске (JSON на stdin, ключ — для новой установки)
    slimhub-backup vpn-retry            подключить VPN и снять блокировку интернета
    slimhub-backup tick                 расписание, отложенные копии, восстановление после сбоя

Вход в облака — в «Хранилищах» (помощник slimhub-storage, storagectl.py): копии пользуются готовым входом
через общий модуль cloudstore.py, который лежит рядом.

Помощник не доверяет вызывающему: назначения берутся только из своего списка дисков, пути данных заданы здесь,
ключ и параметры передаются через stdin (их не видно в списке процессов). Ошибки — коды BackupError.code,
тексты на языке пользователя подбирает лаунчер. Только стандартная библиотека Python, restic, rclone, nft и docker.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

try:
    from slimhub import cloudstore as cloud                        # лаунчер и тесты
    from slimhub.backuplib import core, targets, content, services, planning, jobs, report, copying, recovery
except ImportError:                                                 # помощник лежит в /usr/local/lib/slimhub-backup
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cloudstore as cloud
    from backuplib import core, targets, content, services, planning, jobs, report, copying, recovery


# ---------------------------------------------------------------- команды

def _dest_report(c: dict, runner: core.Runner) -> dict:
    info = dict(c, free=None, has_repo=False)
    try:
        with targets.Mounted(c["id"], runner, [c]) as mnt:
            info["free"] = targets.free_bytes(mnt)
            info["has_repo"] = (targets.repo_path(mnt) / "config").is_file()
    except core.BackupError as e:
        info["error"] = e.code
    for k in ("mount", "path", "viewed", "storage"):
        info.pop(k, None)
    return info


def relogged(st: dict) -> bool:
    """В облако вошли снова («Хранилища»): прежняя ошибка входа больше не держит расписание. True — что-то снято."""
    logins = {c["id"]: c.get("login_ts", 0) for c in targets.list_clouds()}
    changed = False
    for did, s in st["dests"].items():
        err = s.get("error") or {}
        if did in logins and err.get("code") in ("cloud_login", "cloud_hostkey") and logins[did] > err.get("ts", 0):
            planning.clear_failure(s)
            changed = True
    return changed


def cmd_scan(req: dict, runner: core.Runner) -> dict:
    cfg = core.load_config()
    base = cfg or {"user_uid": req.get("user_uid")}
    cached = core.read_json(core.STATE / "sizes.json")
    fresh = cached and time.time() - cached.get("ts", 0) < 900
    if not fresh:
        _spawn("_sizes", {"user_uid": base.get("user_uid")})
    st = report.load_status()
    if relogged(st):
        report.save_status(st)
    cands = targets.candidates(targets.lsblk_nodes(runner))
    running = (core.read_json(core.RUN / "job.json") or {}).get("state") == "running"
    dests = [_dest_report(c, runner) if (c["mount"] or not running) else {**c, "free": None} for c in cands]
    for d in dests:                                          # этот диск — сам дополнительный массив: его данные сюда не копируются
        d["raids"] = len(content.group_items("raids", d["id"]))
    dests += [{k: v for k, v in c.items() if k not in ("mount", "path", "viewed", "ts")} for c in targets.list_clouds()]
    return {"ok": True, "restic": shutil.which("restic") is not None, "dests": dests,
            "sizes": (cached or {}).get("sizes"), "sizing": not fresh,
            "apps": [i for i, _ in content.list_apps()], "raids": list(targets.extra_raids()), "has_key": core.key_file().is_file(), "vpn": services.vpn_connected(),
            "playing": planning.playing(runner), "raid_present": any(c["kind"] == "raid" for c in cands),
            "cloud": cloud.cloud_state(runner),
            "config": None if not cfg else {"dests": cfg["dests"], "keep": cfg["keep"], "notify": cfg["notify"], "limit": cfg["limit"], "schedule": cfg["schedule"],
                                            "show_key": cfg.get("show_key", True)},
            "next": planning.next_slot(cfg) if cfg else None, "missed": planning.missed_at(cfg, st) if cfg else None,
            "status": st, "blocked": bool(services._stopped().get("blocked")), "notify_log": services.notify_log(),
            "restore": recovery.restore_info(), "pending": pending_info(cfg, st, {c["id"] for c in cands})}


def pending_info(cfg: dict | None, st: dict, present: set[str]) -> list[dict]:
    """Незаконченные копии для окна: по назначениям — состояние, сколько уже в копии и остановятся ли программы."""
    out = []
    for d in (cfg or {}).get("dests", []):
        s = st["dests"].get(d["id"], {})
        groups = [g for g in s.get("going") or [] if d.get("freq", {}).get(g, "off") != "off"]
        if not groups and not s.get("error"):
            continue
        done, total = planning.saved_amount(s, groups)
        out.append({"id": d["id"], "kind": d.get("kind"), "name": d.get("name"), "groups": groups, "state": planning.dest_state(s),
                    "done": done, "total": total, "stops": any(planning.needs_stop(cfg, st, (d["id"], g), present) for g in groups)})
    return out


def cmd_keygen(req: dict, runner: core.Runner) -> dict:
    if core.key_file().exists() and core.load_config():
        raise core.BackupError("already_configured")
    k = core.new_key()
    core.write_secret(core.ETC / "key.pending", k)
    return {"ok": True, "key": k}


def _dest_entry(req: dict, cands: list[dict]) -> dict:
    c = next((x for x in cands if x["id"] == req.get("id")), None)
    if not c:
        raise core.BackupError("dest_missing")
    if c.get("cloud") and not targets.cloud_file(c["id"], "conf").is_file():
        raise core.BackupError("cloud_login")
    freq = {g: (req.get("freq") or {}).get(g, "off") for g in core.GROUPS}
    if any(v not in core.FREQ for v in freq.values()):
        raise core.BackupError("bad_request")
    if c["kind"] == "raid":                       # фото и файлы уже лежат на этом RAID — копия там не защитит
        freq = {g: (v if g in ("sys", "raids") else "off") for g, v in freq.items()}
    if all(v == "off" for v in freq.values()):
        raise core.BackupError("nothing_selected")
    return {"id": c["id"], "kind": c["kind"], "name": c["name"], "freq": freq}


def cmd_setup(req: dict, runner: core.Runner) -> dict:
    """Первая настройка или новое назначение: {dests: [{id, freq}], show_key, user_uid, language}."""
    if not shutil.which("restic"):
        raise core.BackupError("restic_missing")
    cfg = core.load_config()
    wanted = req.get("dests") or []
    if not wanted:
        raise core.BackupError("nothing_selected")
    cands = targets.all_dests(runner)
    entries = [_dest_entry(d, cands) for d in wanted]
    if not cfg:
        pending = core.ETC / "key.pending"
        if not pending.is_file():
            raise core.BackupError("no_key")
        cfg = {"version": 1, "user_uid": req.get("user_uid"), "dests": [], "keep": dict(core.DEFAULT_KEEP), "schedule": dict(core.DEFAULT_SCHEDULE),
               "notify": {"url": None, "events": dict(core.DEFAULT_EVENTS)}, "show_key": bool(req.get("show_key", True))}
        pw = pending
    else:
        pw = core.key_file()
    for e in entries:                              # сначала проверяем все хранилища, потом сохраняем
        with targets.Place(e["id"], runner, cands) as place:
            restic = place.restic(pw)
            if not place.cloud or restic.exists():      # в облаке хранилище создаст первая копия: это небыстро
                restic.init()
    if pw.name == "key.pending":
        os.replace(pw, core.key_file())
    cfg["language"] = req.get("language") if req.get("language") in services.TEXTS else cfg.get("language", "en")
    cfg["dests"] = [d for d in cfg["dests"] if d["id"] not in {e["id"] for e in entries}] + entries
    report.save_config(cfg)
    return {"ok": True}


def new_schedule() -> None:
    """Расписание изменилось: сроки до этой минуты не считаются пропущенными."""
    st = report.load_status()
    st["since"] = time.time()
    report.save_status(st)


def cmd_edit(req: dict, runner: core.Runner) -> dict:
    cfg = core.load_config()
    if not cfg or not any(d["id"] == req.get("id") for d in cfg["dests"]):
        raise core.BackupError("not_configured")
    entry = _dest_entry(req, targets.all_dests(runner))
    if entry["freq"] != next(d for d in cfg["dests"] if d["id"] == entry["id"]).get("freq"):
        new_schedule()
    cfg["dests"] = [entry if d["id"] == entry["id"] else d for d in cfg["dests"]]
    report.save_config(cfg)
    return {"ok": True}


def cmd_remove(req: dict, runner: core.Runner) -> dict:
    cfg = core.load_config()
    if not cfg:
        raise core.BackupError("not_configured")
    cfg["dests"] = [d for d in cfg["dests"] if d["id"] != req.get("id")]
    report.save_config(cfg)                               # сами копии не удаляются, вход в облако остаётся в «Хранилищах»
    st = report.load_status()
    d = st["dests"].get(str(req.get("id"))) or {}
    planning.clear_failure(d)                               # начатое в убранное назначение больше не продолжается
    for k in ("going", "resume", "progress"):
        d.pop(k, None)
    report.save_status(st)
    return {"ok": True}


def cmd_settings(req: dict, runner: core.Runner) -> dict:
    cfg = core.load_config()
    if not cfg:
        raise core.BackupError("not_configured")
    if req.get("language") in services.TEXTS:
        cfg["language"] = req["language"]
    keep = req.get("keep")
    if keep is not None:
        for k, choices in core.KEEP_CHOICES.items():
            if keep.get(k, cfg["keep"][k]) not in choices:
                raise core.BackupError("bad_request")
            cfg["keep"][k] = keep.get(k, cfg["keep"][k])
        cfg["keep"]["test"] = bool(keep.get("test", cfg["keep"]["test"]))
    if req.get("limit") is not None:
        cfg["limit"] = valid_limit(req["limit"])
        core.save_limit(cfg["limit"])
    sch = req.get("schedule")
    if sch is not None:
        if not (isinstance(sch, dict) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(sch.get("time")))
                and type(sch.get("wday")) is int and 0 <= sch["wday"] <= 6 and type(sch.get("mday")) is int and 1 <= sch["mday"] <= 28):
            raise core.BackupError("bad_request")
        sch = {k: sch[k] for k in core.DEFAULT_SCHEDULE}
        if sch != cfg["schedule"]:
            cfg["schedule"] = sch
            new_schedule()
    n = req.get("notify")
    if n is not None:
        if n.get("enable") and not cfg["notify"]["url"]:
            cfg["notify"]["url"] = "https://ntfy.sh/slimhub-" + secrets.token_urlsafe(12)
            cfg["notify"]["ever"] = True
        if n.get("enable") is False:
            cfg["notify"]["url"] = None
        for k in core.EVENTS:
            if k in (n.get("events") or {}):
                cfg["notify"]["events"][k] = bool(n["events"][k])
    report.save_config(cfg)
    return {"ok": True, "notify": cfg["notify"], "keep": cfg["keep"], "limit": cfg["limit"], "schedule": cfg["schedule"]}


def valid_limit(value) -> dict:
    if not (isinstance(value, dict) and all(type(value.get(k, 0)) is int and value.get(k, 0) in core.NET_LIMITS for k in ("up", "down"))):
        raise core.BackupError("bad_request")
    return {k: value.get(k, 0) for k in ("up", "down")}


def cmd_limit(req: dict, runner: core.Runner) -> dict:
    """Ограничение скорости облаков, в том числе на ходу: идущая отправка или загрузка получает его сразу."""
    limit = valid_limit({k: req.get(k, 0) for k in ("up", "down")})
    core.save_limit(limit)
    j = core.read_json(core.RUN / "job.json")
    if isinstance(j, dict) and j.get("state") in ("running", "done") and (j.get("state") == "running" or j.get("bgActive")):
        j["limit"] = limit
        core.write_json(core.RUN / "job.json", j, 0o644)
    return {"ok": True, "limit": limit, "applied": core.rc_bwlimit(limit)}


def cmd_key(req: dict, runner: core.Runner) -> dict:
    cfg = core.load_config()
    if not cfg:
        raise core.BackupError("not_configured")
    if not cfg.get("show_key", True):
        raise core.BackupError("key_hidden")
    return {"ok": True, "key": core.key_file().read_text().strip()}


def cmd_hide_key(req: dict, runner: core.Runner) -> dict:
    cfg = core.load_config()
    if not cfg:
        raise core.BackupError("not_configured")
    cfg["show_key"] = False
    report.save_config(cfg)
    return {"ok": True}


def _password_for(req: dict) -> tuple[Path, bool]:
    """Файл с ключом: сохранённый или введённый пользователем (временный, права 0600)."""
    typed = core.normalize_key(req.get("key"))
    if not typed:
        if not core.key_file().is_file():
            raise core.BackupError("no_key")
        return core.key_file(), False
    p = core.ensure_run() / ("key." + secrets.token_hex(6))
    core.write_secret(p, typed)
    return p, True


def _existing(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def cmd_open(req: dict, runner: core.Runner) -> dict:
    """Даты и состав копии. Облако отвечает дольше, чем ждёт экран: его читает фоновая задача, а экран спрашивает
    результат по token."""
    if req.get("token"):
        if not re.match(r"^[0-9a-f]{12}$", str(req["token"])):
            raise core.BackupError("bad_request")
        f = core.ensure_run() / f"open.{req['token']}.json"
        out = core.read_json(f)
        if out is None:
            return {"ok": True, "pending": True, "token": req["token"]}
        f.unlink(missing_ok=True)
        return out
    pw, temp = _password_for(req)
    dest = str(req.get("dest"))
    if targets.is_cloud(dest):
        for f in core.ensure_run().glob("open.*.json"):               # ответы, за которыми никто не пришёл
            f.unlink(missing_ok=True)
        token = secrets.token_hex(6)
        _spawn("_open", {"dest": dest, "run": req.get("run"), "pw": str(pw), "temp_pw": temp, "token": token})
        return {"ok": True, "pending": True, "token": token}
    return open_copy(dest, req.get("run"), pw, temp, runner)


def open_copy(dest: str, run, pw: Path, temp: bool, runner: core.Runner) -> dict:
    try:
        with targets.Place(dest, runner) as place:
            restic = place.restic(pw)
            if not restic.exists():
                raise core.BackupError("no_copy_here")
            snaps = restic.snapshots()
            dates = recovery.dates_of(snaps)[:24]
            out = []
            for d in dates:
                chosen = recovery.pick_snapshots(snaps, d["run"], sorted({s["item"] for s in snaps}))
                out.append({"run": d["run"], "items": sorted(chosen, key=lambda i: (i != "slim", i))})
            total, extra = {}, {}
            run = run if isinstance(run, int) else (out[0]["run"] if out else 0)
            for item, s in recovery.pick_snapshots(snaps, run, sorted({s["item"] for s in snaps})).items():
                total[item] = restic.size_of(s)
                extra[item] = recovery.extra_space(item, total[item], core.load_config() or {})
            tipi, media = _existing(core.TIPI), _existing(targets.media_dir())
            return {"ok": True, "dates": out, "sizes": total, "need": extra, "free": targets.free_bytes(tipi),
                    "free_media": targets.free_bytes(media), "same_fs": os.stat(tipi).st_dev == os.stat(media).st_dev}
    finally:
        if temp:
            pw.unlink(missing_ok=True)


def _spawn(command: str, params: dict) -> None:
    """Долгая операция отдельно от вызывающего: своя служба systemd (переживает перезапуск лаунчера)."""
    f = core.ensure_run() / f"params.{secrets.token_hex(6)}.json"
    core.write_json(f, {"command": command, "params": params})
    me = [sys.executable, "-I", str(Path(__file__).resolve()), "_worker", "--params", str(f)]
    if shutil.which("systemd-run") and Path("/run/systemd/system").is_dir():
        # After=docker: при выключении сервера служба останавливается раньше Docker и успевает запустить программы снова
        r = subprocess.run(["systemd-run", "--collect", "--quiet", "--no-block", "--property=After=docker.service",
                            f"--unit=slimhub-backup-{command.strip('_')}-{secrets.token_hex(3)}", *me],
                           capture_output=True)
        if r.returncode == 0:
            return
    subprocess.Popen(me, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def worker(command: str, params: dict, runner: core.Runner | None = None) -> None:
    runner = runner or core.Runner()
    if command == "_sizes":
        lock = open(core.ensure_run() / "sizes.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return
        content.sizes(core.load_config() or params)
        return
    if command == "_open":
        try:
            out = open_copy(params["dest"], params.get("run"), Path(params["pw"]), params.get("temp_pw"), runner)
        except core.BackupError as e:
            out = e.as_dict()
        core.write_json(core.RUN / f"open.{params['token']}.json", out)
        return
    lock = jobs.Lock()
    lock.acquire(wait=60)                # расписание могло занять замок на пару секунд
    try:
        copying.recover(runner, show=False)
        if command == "_run":
            cfg = core.load_config()
            if cfg:
                copying.run_backup(cfg, [tuple(p) for p in params["pairs"]], runner, reuse=bool(params.get("resume")),
                           resume=bool(params.get("resume")))
        elif command == "_restore":
            recovery.run_restore(params, runner)
    finally:
        lock.release()


def _start_job(command: str, params: dict, kind: str) -> dict:
    lock = jobs.Lock()
    lock.acquire()
    jobs.Job(kind, ["check"])                 # интерфейс сразу видит новую операцию, а не прошлый результат
    lock.release()
    _spawn(command, params)
    return {"ok": True, "started": True}


def cmd_resume(req: dict, runner: core.Runner) -> dict:
    """«Продолжить»: начатое идёт сразу, не дожидаясь паузы после неудач и времени расписания."""
    if req.get("restore") or req.get("cancel_restore"):
        rec = core.read_json(recovery.resume_file())
        if not rec:
            return {"ok": True, "started": False}
        if req.get("cancel_restore"):
            lock = jobs.Lock()
            lock.acquire()
            try:
                recovery.drop_resume(rec)
                report.publish(core.load_config())
            finally:
                lock.release()
            return {"ok": True}
        return _start_job("_restore", {**rec["req"], "resume": True}, "restore")
    cfg = core.load_config()
    if not cfg or not cfg["dests"]:
        raise core.BackupError("not_configured")
    st = report.load_status()
    pairs = planning.pending_pairs(cfg, st)
    if not pairs:
        return {"ok": True, "started": False}
    for did in {d for d, _ in pairs}:
        st["dests"].setdefault(did, {}).pop("tried", None)
        st["dests"][did].pop("tries", None)
    if req.get("later"):
        st["pending"] = "resume"
        report.save_status(st)
        return {"ok": True, "later": True}
    report.save_status(st)
    return _start_job("_run", {"pairs": pairs, "resume": True}, "backup")


def cmd_run(req: dict, runner: core.Runner) -> dict:
    if req.get("resume") or req.get("cancel_restore"):      # то же действие sudo, что и «Сделать копию сейчас»
        return cmd_resume(req, runner)
    cfg = core.load_config()
    if not cfg or not cfg["dests"]:
        raise core.BackupError("not_configured")
    if req.get("later"):
        st = report.load_status()
        st["pending"] = True
        report.save_status(st)
        return {"ok": True, "later": True}
    return _start_job("_run", {"pairs": planning.all_pairs(cfg)}, "backup")


def cmd_restore(req: dict, runner: core.Runner) -> dict:
    if not isinstance(req.get("run"), int) or req.get("mode") not in ("full", "apps", "slim", "pick"):
        raise core.BackupError("bad_request")
    items = req.get("items") or []
    if not all(isinstance(i, str) and (i in ("slim", *core.MEDIA_GROUPS, "rest") or core.APP_RE.match(i) or core.RAID_ITEM.match(i)) for i in items):
        raise core.BackupError("bad_request")
    pw, temp = _password_for(req)
    params = {"dest": str(req.get("dest")), "run": req["run"], "mode": req["mode"], "items": items,
              "pw": str(pw), "temp_pw": temp, "user_uid": req.get("user_uid")}
    try:
        return _start_job("_restore", params, "restore")
    except core.BackupError:
        if temp:
            pw.unlink(missing_ok=True)
        raise


def cmd_vpn_retry(req: dict, runner: core.Runner) -> dict:
    if not services._stopped().get("blocked"):
        return {"ok": True, "connected": services.vpn_connected()}
    services.block_internet(runner)                        # правила заново: VPN могла перейти в другую группу процессов
    if not services.reconnect_vpn(runner, float(os.environ.get("SLIMHUB_BACKUP_VPN_WAIT") or 20)):
        return {"ok": True, "connected": False}
    j = core.read_json(core.RUN / "job.json")
    if j and (j.get("result") or {}).get("vpn") == "failed":
        j["result"].pop("vpn")                        # предупреждение снято
        for s in j["steps"]:
            if s["id"] == "vpn":
                s["status"] = "ok"
        core.write_json(core.RUN / "job.json", j, 0o644)
    return {"ok": True, "connected": True}


def cmd_tick(req: dict, runner: core.Runner, now: dt.datetime | None = None) -> dict:
    lock = jobs.Lock()
    try:
        lock.acquire()
    except core.BackupError:
        return {"ok": True, "skipped": "busy"}
    try:
        copying.recover(runner)
        j = core.read_json(core.RUN / "job.json")
        if j and j.get("state") == "running" and time.time() - j.get("started", 0) > 90:   # оборвалась (выключение, сбой)
            j.update(state="error", error={"ok": False, "error": "interrupted"}, finished=time.time())
            core.write_json(core.RUN / "job.json", j, 0o644)
        elif j and j.get("bgActive"):                    # фоновую часть убили, а замок свободен: её больше никто не ведёт
            for x in j.get("bg") or []:
                if x.get("status") == "run":
                    x["status"] = "error"
            j.update(state="error", bgActive=False, error={"ok": False, "error": "interrupted"}, finished=time.time())
            core.write_json(core.RUN / "job.json", j, 0o644)
        now = now or dt.datetime.now()
        restoring = recovery.tick_restore(runner)
        if restoring:
            return restoring
        cfg = core.load_config()
        if not cfg or not cfg["dests"]:
            report.publish(cfg)
            return {"ok": True, "skipped": "not_configured"}
        st = report.load_status()
        if not st.get("since"):                          # первое расписание: прежние сроки не пропущены
            st["since"] = now.timestamp()
            report.save_status(st)
        if relogged(st):
            report.save_status(st)
        resume_asked = st.get("pending") == "resume"      # «Продолжить после фильма»
        manual = bool(st.get("pending")) and not resume_asked
        due, missed = planning.plan(cfg, st, now)
        pairs = planning.pending_pairs(cfg, st) if resume_asked else planning.all_pairs(cfg) if manual else due
        if not manual and services._stopped().get("blocked"):
            pairs = [p for p in pairs if not targets.is_cloud(p[0])]          # интернет закрыт до подключения VPN
        _missed(cfg, st, missed, runner)
        _stale(cfg, st, runner)
        if not pairs:
            report.publish(cfg, st, now)
            return {"ok": True, "skipped": "not_due"}
        present = {c["id"] for c in targets.all_dests(runner)}
        name = {d["id"]: d.get("name") or d["id"] for d in cfg["dests"]}
        # Назначения нет: диск вынут — ждём его молча, облако убрано из «Хранилищ» — нужен вход
        for did in {d for d, _ in pairs} - present:
            d = st["dests"].setdefault(did, {})
            code = "cloud_login" if targets.is_cloud(did) else "dest_missing"
            if (d.get("error") or {}).get("code") != code:
                planning.note_failure(d, core.BackupError(code), time.time())
            d["going"] = list(dict.fromkeys((d.get("going") or []) + [g for x, g in pairs if x == did]))
            planning.tell(cfg, d, name.get(did, did), runner)
        if not manual:                                   # диск с готовой копией вынут: без него пришлось бы остановить программы
            now_due = planning.pending_pairs(cfg, st) if resume_asked else planning.plan(cfg, st, now, present)[0]
            pairs = [p for p in pairs if p in now_due]
        if not manual and not resume_asked:
            pairs = [p for p in pairs if ready(cfg, st, p, present)]
        pairs = [p for p in pairs if p[0] in present]
        if not pairs:
            report.save_status(st)
            return {"ok": True, "skipped": "waiting"}
        why = planning.busy(runner)
        if why:
            st["deferred"] = why
            report.save_status(st)
            return {"ok": True, "skipped": why}
        cloud_sys = [d for d, g in pairs if g == "sys" and targets.is_cloud(d)]
        local_sys = [d for d, g in pairs if g == "sys" and not targets.is_cloud(d)]
        # Досылаем прежнюю копию, программы не трогаем; во время расписания вместо неё делается свежая
        resume = resume_asked or bool(not manual and cloud_sys and not local_sys and not planning.night(now, cfg["schedule"])
                                      and all(planning.owed_source(cfg, st, d, present) for d in cloud_sys))
        st["pending"] = False
        report.save_status(st)
        copying.run_backup(cfg, pairs, runner, reuse=not manual, resume=resume)
        return {"ok": True, "ran": [list(p) for p in pairs]}
    finally:
        lock.release()


def ready(cfg: dict, st: dict, pair: tuple[str, str], present: set[str]) -> bool:
    """Пора ли пробовать: прошла пауза, и то, чего ждали, появилось (без этого операция только мелькала бы на экране)."""
    did, g = pair
    d = st["dests"].get(did) or {}
    if not planning.may_retry(d, planning.needs_stop(cfg, st, pair, present)):
        return False
    code = (d.get("error") or {}).get("code")
    if code == "no_network":
        return planning.online(did)
    if code == "media_offline":
        try:
            for i in content.group_items(g, did):
                targets.require_online(*content.item_paths(i, cfg))
        except core.BackupError:
            return False
    return True


def _missed(cfg: dict, st: dict, missed: dict, runner: core.Runner) -> None:
    """Сообщение о пропущенной копии: одно на срок."""
    at = max(missed.values(), default=0)
    if at > st.get("missed_told", 0):
        services.notify(cfg, "missed", services.text(cfg, "missed"), runner)
        st["missed_told"] = at
        report.save_status(st)


def _stale(cfg: dict, st: dict, runner: core.Runner) -> None:
    """Напоминание, если копии нет дольше трёх периодов; не чаще раза в неделю."""
    if time.time() - st.get("stale_told", 0) < 7 * 86400:
        return
    for d in cfg["dests"]:
        last = st["dests"].get(d["id"], {}).get("last") or {}
        for g, f in d.get("freq", {}).items():
            if f in core.PERIOD_DAYS and last.get(g) and time.time() - last[g] > 3 * core.PERIOD_DAYS[f] * 86400:
                services.notify(cfg, "stale", services.text(cfg, "stale", d.get("name") or d["id"]), runner)
                st["stale_told"] = time.time()
                report.save_status(st)
                return


COMMANDS = {"scan": cmd_scan, "keygen": cmd_keygen, "setup": cmd_setup, "edit": cmd_edit, "remove": cmd_remove,
            "settings": cmd_settings, "key": cmd_key, "hide-key": cmd_hide_key, "open": cmd_open, "run": cmd_run,
            "restore": cmd_restore, "vpn-retry": cmd_vpn_retry, "tick": cmd_tick, "limit": cmd_limit}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="slimhub-backup")
    p.add_argument("command", choices=[*COMMANDS, "_worker"])
    p.add_argument("--params")
    args = p.parse_args(argv)
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(143))       # finally-блоки запустят программы снова
    try:
        if os.geteuid() != 0 and not os.environ.get("SLIMHUB_BACKUP_ALLOW_USER"):
            raise core.BackupError("need_root")
        try:
            cloud.migrate(core.ETC)                    # входы в облака прежних версий — в «Хранилища»
        except OSError:
            pass
        if args.command == "_worker":
            f = Path(args.params or "")
            if f.parent != core.RUN:
                raise core.BackupError("bad_request")
            data = core.read_json(f) or {}
            f.unlink(missing_ok=True)
            worker(data.get("command"), data.get("params") or {})
            return 0
        req = {}
        if not sys.stdin.isatty():
            raw = sys.stdin.read(65536).strip()
            if raw:
                req = json.loads(raw)
        if not isinstance(req, dict):
            raise core.BackupError("bad_request")
        # Пользователь экрана ТВ — тот, кто вызвал sudo; из запроса это поле не берётся.
        uid = os.environ.get("SUDO_UID", "")
        req["user_uid"] = int(uid) if uid.isdigit() and int(uid) > 0 else None
        out = COMMANDS[args.command](req, core.Runner())
    except core.BackupError as e:
        out = e.as_dict()
    except (ValueError, OSError) as e:
        out = {"ok": False, "error": "internal", "output": str(e)[:200]}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0 if out.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
