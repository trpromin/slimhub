"""slimhub-backup: копирование и проверка копий."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time

from . import core, targets, content, engine, services, planning, jobs, report, recovery


# ---------------------------------------------------------------- копирование

def recover(runner: core.Runner, show: bool = True) -> None:
    """После сбоя или выключения: вернуть прежнее, если восстановление оборвалось посреди замены, запустить остановленные
    программы, снять блокировку, если VPN уже есть. Вызывается под замком: других операций сейчас нет.
    show=False — уже начинается новая операция, сообщать о прошлой в её окне не нужно."""
    s = services._stopped()
    if recovery.undo_restore() and s.get("containers"):
        services.start_apps(runner)
    if s.get("blocked") and services.vpn_connected():
        services.unblock_internet(runner)
    recovery.report_broken_restore(runner, show)


def fresh_source(cfg: dict, st: dict, present: set[str]) -> str | None:
    """Недавняя копия программ на диске (или в своём хранилище): в облако можно отправить её, ничего не останавливая."""
    ids = [d["id"] for d in cfg["dests"] if not targets.is_cloud(d["id"]) and d["id"] in present] + [core.STAGE]
    ok = {did: ((st["dests"].get(did) or {}).get("last") or {}).get("sys") or 0 for did in ids}
    best = max(ok, key=lambda k: ok[k])
    return best if time.time() - ok[best] < core.FRESH_HOURS * 3600 else None


def cached_sizes() -> dict:
    """Размеры элементов из последнего подсчёта (sizes.json): для прикидки времени, точный объём сообщает restic."""
    return (core.read_json(core.STATE / "sizes.json") or {}).get("sizes") or {}


def group_bytes(sz: dict, group: str) -> int:
    return sum(v or 0 for k, v in sz.items() if _group_of(k) == group)


def _group_of(item: str) -> str | None:
    try:
        return content.item_group(item)
    except core.BackupError:
        return None


def speed_of(did: str, limit: dict, way: str = "up") -> float:
    """Прикидка скорости до первых замеров: облако — по ограничению, иначе SPEED_CLOUD; диск — SPEED_DISK."""
    if not targets.is_cloud(did):
        return core.SPEED_DISK
    return (limit.get(way) or 0) * core.MBIT or core.SPEED_CLOUD


def run_backup(cfg: dict, pairs: list[tuple[str, str]], runner: core.Runner, reuse: bool = False, resume: bool = False) -> dict:
    """Копирует пары (назначение, группа). Ошибка одного назначения не отменяет остальные.

    В облако настройки и программы уходят не напрямую: пока программы остановлены, интернет может быть заблокирован,
    а отправка идёт часами. Поэтому сначала копия на диск (RAID, USB или своё хранилище), затем, при работающих
    программах, снимки отправляются в облако. reuse — взять готовую свежую копию с диска и программы не останавливать.
    resume — продолжается начатое: годится копия на диске любой давности, если в облаке её ещё нет.

    Первая часть (job.steps) — пока программы остановлены. Всё остальное — фон (job.bg): отправка в облако,
    большие файлы и очистка старых версий; окно в это время можно закрыть."""
    st = report.load_status()
    cands = targets.candidates(targets.lsblk_nodes(runner))
    local_sys = [d for d, g in pairs if g == "sys" and not targets.is_cloud(d)]
    cloud_sys = [d for d, g in pairs if g == "sys" and targets.is_cloud(d)]
    big = sorted([(d, g) for d, g in pairs if g != "sys"], key=lambda p: targets.is_cloud(p[0]))      # диски быстрее — сначала они
    present = {c["id"] for c in cands}
    source = fresh_source(cfg, st, present) if cloud_sys and reuse and not local_sys else None
    if resume and cloud_sys and not local_sys and not source:
        source = next(filter(None, (planning.owed_source(cfg, st, d, present) for d in cloud_sys)), None)
    wanted_cloud_sys = list(cloud_sys)
    started = time.time()
    will_block = bool(local_sys or (cloud_sys and not source)) and services.vpn_connected()
    offline = bool(services._stopped().get("blocked"))            # интернет закрыт с прошлого раза, VPN так и не подключился
    name = {d["id"]: d.get("name") or d["id"] for d in cfg["dests"]}
    limit = cfg["limit"]
    sz = cached_sizes()
    last_of = lambda did, g: ((st["dests"].get(did) or {}).get("last") or {}).get(g)      # noqa: E731

    def planned(did: str, g: str) -> tuple[int, int]:
        """(объём, прикидка секунд): первая копия — всё, дальше — только изменения (примерно 3 %)."""
        n = group_bytes(sz, g)
        work = n if not last_of(did, g) else n * 0.03
        return n, max(30, round(work / speed_of(did, limit)))

    stop_steps = ["block", "stop", "copy", "start", "vpn"]
    steps = ["check"]
    if local_sys or (cloud_sys and not source):
        steps += [x for x in stop_steps if will_block or x not in ("block", "vpn")]
    sys_targets = local_sys or ([core.STAGE] if cloud_sys and not source else [])
    if "copy" in steps:
        n = group_bytes(sz, "sys") * len(sys_targets)
        fresh = not all(last_of(d, "sys") for d in sys_targets)
        steps[steps.index("copy")] = {"id": "copy", "unit": "B", "total": n, "est": max(30, round((n if fresh else n * 0.03) / core.SPEED_DISK))}
    bg: list = []
    if cloud_sys:
        n, est = planned(cloud_sys[0], "sys")
        bg.append({"id": "upload", "unit": "B", "net": "up", "total": n * len(cloud_sys), "est": est * len(cloud_sys)})
    for did, g in big:
        n, est = planned(did, g)
        bg.append({"id": f"files:{g}:{did}", "group": g, "dest": name.get(did, did), "unit": "B", "total": n, "est": est,
                   "net": "up" if targets.is_cloud(did) else None})
    bg.append("keep")
    job = jobs.Job("backup", steps, bg, limit)
    run = int(time.time())
    errors: dict[str, str] = {}
    done: list[tuple[str, str]] = []
    waiting: dict[str, str] = {}                         # облако: отправка продолжится сама — «vpn» или «partial»

    def keep(**fields):
        """Итог на диск сразу, а не в конце: отправка идёт часами, и после сбоя готовое не должно пропасть. Остальное
        состояние перечитывается: за это время окно могло изменить расписание."""
        cur = report.load_status()
        cur.update(fields, dests=st["dests"])
        report.save_status(cur)

    def going(did: str, g: str, on: bool):
        d = st["dests"].setdefault(did, {})
        d["going"] = [x for x in d.get("going") or [] if x != g] + ([g] if on else [])
        if on and targets.is_cloud(did):
            d.setdefault("resume", "partial")

    def fail_dest(did: str, e: core.BackupError):
        if e.code not in core.NEED_USER and e.code not in core.WAIT_CODES:
            # не отвечает облако или просто нет сети; диск сломался или его вынули
            if targets.is_cloud(did):
                if not planning.online(did):
                    e = core.BackupError("no_network")
            elif did not in {c["id"] for c in targets.candidates(targets.lsblk_nodes(runner))}:
                e = core.BackupError("dest_missing")
        errors[did] = e.code
        d = st["dests"].setdefault(did, {})
        planning.note_failure(d, e, started)
        planning.tell(cfg, d, name.get(did, did), runner)
        keep()

    def responds(did: str):
        """Назначение снова принимает копию: уведомление о нём пропадает сразу, не дожидаясь конца копии."""
        d = st["dests"].setdefault(did, {})
        if d.pop("error", None):
            d.pop("since", None)
            keep()

    def saved(did: str, group: str, done: int, total: int):
        """Сколько уже лежит в копии: это переживает обрыв и перезагрузку и видно в окне и в «Требует внимания»."""
        d = st["dests"].setdefault(did, {})
        rows = d.setdefault("progress", {})
        if done > (rows.get(group) or {}).get("done", done):
            d.pop("tries", None)                         # копия продвинулась: неудачи считаются заново
        rows[group] = {"done": int(done), "total": int(total), "ts": time.time()}
        keep()

    def forget_saved(did: str, group: str):
        (st["dests"].get(did) or {}).get("progress", {}).pop(group, None)

    def room(place: targets.Place, need: int):
        free = place.free()
        if free is not None and need > free:
            raise core.BackupError("no_space", need=need, free=free)

    def copy(did: str, group: str, meter: jobs.Meter | None = None):
        for i in content.group_items(group, did):
            targets.require_online(*content.item_paths(i, cfg))
        with targets.Place(did, runner, cands) as place:
            restic = place.restic(limit=limit)
            restic.init()
            if did != core.STAGE:
                responds(did)
            last = st["dests"].setdefault(did, {}).setdefault("last", {})
            items = content.group_items(group, did)
            whole = {i: content.tree_size(*content.item_paths(i, cfg)) for i in items} if did != core.STAGE else {}
            before = 0                                   # объём уже скопированных элементов группы
            if not last.get(group):              # первая копия — полная: место проверяем заранее
                # уже скопированные части места больше не требуют: иначе после обрыва оно «кончилось» бы на полпути
                room(place, sum(content.tree_size(*content.item_paths(i, cfg)) for i in items) if group == "sys"
                     else sum(n for i in items for _, n in restic.left(i, cfg)[0]))
            copied, bad = [], None
            for i in items:
                cb, end = meter.part(sz.get(i) or 0) if meter else (None, None)
                note = None
                if did != core.STAGE:
                    def note(done, total, base=before):
                        saved(did, group, base + done, sum(whole.values()))
                try:
                    copied.append(restic.backup(i, run, cfg, progress=cb, saved=note))
                    if note:
                        before += whole[i]
                        note(0, 0, before)
                except core.BackupError as e:
                    if e.code != "read_error":
                        raise
                    bad = bad or e                   # остальное всё равно копируем
                if end:
                    end()
            if bad:
                raise bad                            # не «готово»: старые версии остаются, пользователь узнаёт о диске
            if any(copied):
                last[group] = time.time()
                if did != core.STAGE:
                    done.append((did, group))
            else:
                st["dests"][did].setdefault("empty", {})[group] = time.time()
            forget_saved(did, group)
            going(did, group, False)
            keep()

    def upload(did: str, src: targets.Place, snaps: list[dict], meter: jobs.Meter):
        with targets.Place(did, runner) as place:
            restic = place.restic(limit=limit)
            restic.init()
            responds(did)
            last = st["dests"].setdefault(did, {}).setdefault("last", {})
            total, got = sum(x["size"] or 0 for x in snaps), 0
            if not last.get("sys"):
                room(place, total)
            restic.deadline = time.monotonic() + core.CLOUD_HOURS * 3600
            saved(did, "sys", 0, total)
            for x in snaps:              # по одному: видно, сколько дошло; уже отправленные restic пропускает
                cb, end = meter.part(x["size"] or 0)
                restic.copy_from(src.restic(), [x["id"]], progress=cb)
                end()
                got += x["size"] or 0
                saved(did, "sys", got, total)
            made = ((st["dests"].get(src.id) or {}).get("last") or {}).get("sys") or time.time()
            last["sys"] = made                  # в облаке копия того времени, когда она сделана, а не отправлена
            st["dests"][did].setdefault("sent", {})["sys"] = time.time()
            done.append((did, "sys"))
            forget_saved(did, "sys")
            going(did, "sys", False)
            keep()

    def to_cloud(did: str, action):
        """Отправка в облако: «не закончено» — не ошибка, продолжится при следующей проверке расписания."""
        if did in errors or did in waiting:
            return
        try:
            action()
        except (core.BackupError, OSError) as e:
            if isinstance(e, core.BackupError) and e.code == "cloud_partial":
                waiting[did] = "partial"
            else:
                fail_dest(did, core.as_error(e))

    def partial() -> dict:
        res = {"done": [list(x) for x in done], "errors": dict(errors), "names": name}
        if waiting:
            res["waiting"] = dict(waiting)
        if vpn_down:
            res["vpn"] = "failed"                    # интернет остаётся заблокированным: окно предложит подключить VPN
        return res

    vpn_down = False
    try:
        # Начатое: если сервер выключится посреди работы или пропадёт связь, эти части продолжатся сами
        for did, g in pairs:
            going(did, g, True)
        keep()
        job.step("check")
        # Облако проверяем до остановки программ: ради недоступного облака их не трогаем
        for did in dict.fromkeys(cloud_sys + [d for d, _ in big if targets.is_cloud(d)]):
            if offline:
                waiting[did] = "vpn"
                continue
            try:
                with targets.Place(did, runner) as place:
                    place.refresh()
            except (core.BackupError, OSError) as e:
                fail_dest(did, core.as_error(e))
        cloud_sys = [d for d in cloud_sys if d not in errors and (d not in waiting or not source)]
        own = bool(cloud_sys) and not source and not local_sys
        if not local_sys and not own:
            job.drop(*stop_steps)
        if local_sys or own:
            try:
                if will_block:
                    job.step("block")
                    services.block_internet(runner)
                job.step("stop")
                services.stop_apps(runner)
                job.step("copy")
                meter = jobs.Meter(job, "copy", job.find("copy")["total"])
                for did in local_sys:
                    try:
                        copy(did, "sys", meter)
                        source = source or did
                    except (core.BackupError, OSError) as e:
                        fail_dest(did, core.as_error(e))
                if cloud_sys and not source:
                    try:
                        copy(core.STAGE, "sys", meter)
                        source = core.STAGE
                    except (core.BackupError, OSError) as e:
                        e = core.as_error(e)
                        if e.code == "no_space":
                            e = core.BackupError("no_space_stage", **e.detail)
                        for did in cloud_sys:
                            fail_dest(did, e)
            finally:
                job.step("start")
                failed = services.start_apps(runner)
                if failed:
                    errors["apps"] = "apps_not_started"
                    services.notify(cfg, "error", services.text(cfg, "error", "docker start"), runner)
        if will_block and (local_sys or own):
            job.step("vpn")
            if not services.reconnect_vpn(runner):
                vpn_down = True              # данные скопированы: это предупреждение в конце, а не ошибка копии
                job.step("vpn", "error")
                services.notify(cfg, "vpn", services.text(cfg, "vpn"), runner)
                for did in dict.fromkeys(cloud_sys + [d for d, _ in big if targets.is_cloud(d)]):
                    waiting.setdefault(did, "vpn")
        if source:
            for did in wanted_cloud_sys:
                going(did, "sys", True)                  # копия на диске есть, осталось отправить её (пусть и позже)
            keep()
        job.background(partial())                        # программы работают: дальше — в фоне
        if job.find("upload"):
            if cloud_sys and source:
                job.step("upload")
                meter = jobs.Meter(job, "upload", job.find("upload")["total"])
                try:
                    with targets.Place(source, runner, cands) as src:
                        # Свежий снимок каждого элемента: последняя копия на диск могла сорваться на середине
                        snaps = list(recovery.pick_snapshots(src.restic().snapshots(), run, content.group_items("sys")).values())
                        for did in cloud_sys:
                            to_cloud(did, lambda did=did: upload(did, src, snaps, meter))
                except (core.BackupError, OSError) as e:      # диск с готовой копией вынули
                    for did in cloud_sys:
                        if did not in errors:
                            fail_dest(did, core.as_error(e))
                if any(d in errors for d in cloud_sys):
                    job.step("upload", "error")
            else:
                job.step("upload", "skip")
        for did, g in big:
            sid = f"files:{g}:{did}"
            if did in errors or did in waiting:
                job.step(sid, "error" if did in errors else "skip")
                continue
            job.step(sid)
            meter = jobs.Meter(job, sid, job.find(sid)["total"])
            if targets.is_cloud(did):
                to_cloud(did, lambda did=did, g=g: copy(did, g, meter))
            else:
                try:
                    copy(did, g, meter)
                except (core.BackupError, OSError) as e:
                    fail_dest(did, core.as_error(e))
            if did in errors or did in waiting:
                job.step(sid, "error" if did in errors else "skip")
        job.step("keep")
        for did in dict.fromkeys(d for d, _ in done):
            if did in errors or did in waiting:
                continue
            try:
                with targets.Place(did, runner, cands) as place:
                    maintain(cfg, st, did, place.restic())
                    if place.cloud:
                        place.refresh()
            except (core.BackupError, OSError) as e:
                fail_dest(did, core.as_error(e))
        tidy_stage(cfg, st, runner)
        for did in dict.fromkeys(d for d, _ in pairs):
            d = st["dests"].setdefault(did, {})
            if did not in errors:
                planning.clear_failure(d)
            if did in waiting:
                d["resume"] = waiting[did]
            else:
                d.pop("resume", None)
        keep(pending=False, deferred=None, last_run=time.time())
        result = partial()
        dest_errors = [v for k, v in errors.items() if k != "apps"]
        if dest_errors:
            job.fail(core.BackupError(dest_errors[0]), result)
        else:
            job.finish(result)
            if done:
                services.notify(cfg, "success", services.text(cfg, "success", ", ".join(dict.fromkeys(name[d] for d, _ in done))), runner)
        return result
    except Exception as e:  # noqa: BLE001 — ход операции не должен остаться «идёт»
        err = e if isinstance(e, core.BackupError) else core.BackupError("internal", output=str(e)[:200])
        job.fail(err)
        # Ошибка записывается всем, до кого очередь не дошла: иначе проверка расписания через 5 минут начала бы всё
        # заново и снова остановила программы
        for did in dict.fromkeys(d for d, _ in pairs):
            if did not in errors and any(p not in done for p in pairs if p[0] == did):
                fail_dest(did, err)
        raise


def tidy_stage(cfg: dict, st: dict, runner: core.Runner) -> None:
    """Своё хранилище держит только последнюю копию и не нужно, если облаков с программами больше нет."""
    if not (core.STATE / core.STAGE).is_dir():
        return
    if not any(targets.is_cloud(d["id"]) and d.get("freq", {}).get("sys", "off") != "off" for d in cfg["dests"]):
        shutil.rmtree(core.STATE / core.STAGE, ignore_errors=True)
        st["dests"].pop(core.STAGE, None)
        return
    try:
        engine.Restic(core.STATE / core.STAGE, runner)("forget", "--host", core.RESTIC_HOST, "--group-by", "host,paths", "--keep-last", "1", "--prune")
    except core.BackupError:
        pass                                             # место освободится в следующий раз


def maintain(cfg: dict, st: dict, did: str, restic: engine.Restic) -> None:
    """Раз в месяц — проверка целостности, пробное восстановление и очистка места; старые версии — каждый раз.
    Сначала проверка: из повреждённой копии ничего не удаляем."""
    d = st["dests"].setdefault(did, {})
    now = time.time()
    bad = d.get("bad")
    if (cfg["keep"].get("test") and now - d.get("tested", 0) > core.CHECK_DAYS * 86400) or (bad and now - bad["ts"] > core.RECHECK_DAYS * 86400):
        n, of = (bad["n"], bad["of"]) if bad else next_check(restic, d.get("check"))
        try:
            restic.check(n, of)
        except core.BackupError as e:
            if e.code == "repo_damaged":             # та же часть перечитывается, пока копия не станет исправной
                d.update(bad={"n": n, "of": of, "ts": now, "output": e.detail.get("output")}, tested=now)
            raise
        d.pop("bad", None)
        d["check"] = [n, of]
        test_restore(restic)
        d["tested"] = now
    elif bad:
        raise core.BackupError("repo_damaged", output=bad.get("output"))
    restic("forget", "--host", core.RESTIC_HOST, "--group-by", "host,paths", *engine.forget_args(cfg["keep"]))
    if now - d.get("pruned", 0) > 30 * 86400:
        if d.get("pruned"):
            restic.drop_parts(set(d.get("going") or []))
            restic("prune")
        d["pruned"] = now                 # в первый раз очищать ещё нечего — только отсчёт


def next_check(restic: engine.Restic, last: list | None) -> tuple[int, int]:
    """Какую часть данных прочитать в этот раз. С диска — двенадцатую часть, за год всю копию; из облака — около
    CHECK_CLOUD. Маленькая копия читается целиком. Части идут по кругу."""
    newest: dict[str, dict] = {}
    for s in restic.snapshots():
        if s["run"] >= newest.get(s["item"], s)["run"]:
            newest[s["item"]] = s
    total = sum(s["size"] or 0 for s in newest.values())
    of = max(1, min(256, -(-total // core.CHECK_CLOUD)))
    if not restic.cloud:
        of = min(12, of)
    return ((last[0] if last else 0) % of) + 1, of


def test_restore(restic: engine.Restic, files: int = 3) -> int:
    """Пробное восстановление: несколько маленьких файлов из свежей копии, с проверкой содержимого."""
    snaps = [s for s in restic.snapshots() if s["item"] == "slim" or s["item"].startswith("app:")]
    if not snaps:
        return 0
    snap = max(snaps, key=lambda s: s["run"])
    r = restic("ls", "--json", "--no-lock", snap["id"])
    picked = []
    for line in r.stdout.splitlines():
        try:
            n = json.loads(line)
        except ValueError:
            continue
        if n.get("type") == "file" and 0 < n.get("size", 0) < 1024 * 1024 and not re.search(r"[*?\[\\\n]", n["path"]):
            picked.append(n["path"])
            if len(picked) >= files:
                break
    if not picked:
        return 0
    with tempfile.TemporaryDirectory(prefix="slimhub-test-", dir=core.STATE) as tmp:
        args = ["restore", snap["id"], "--target", tmp, "--verify"]
        for p in picked:
            args += ["--include", p]
        restic(*args)
        missing = [p for p in picked if not os.path.isfile(tmp + p)]
        if missing:
            raise core.BackupError("test_restore_failed")
    return len(picked)
