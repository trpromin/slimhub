"""slimhub-backup: восстановление."""
from __future__ import annotations

import errno
import os
import pwd
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

from . import core, targets, content, services, planning, jobs, report, copying


# ---------------------------------------------------------------- восстановление

def extra_space(item: str, restore_size: int, cfg: dict) -> int:
    """Сколько места добавит восстановление. Настройки и программы пишутся рядом с прежними (их откладывают),
    а фото и файлы медиатеки — поверх имеющихся."""
    if content.item_group(item) == "sys":
        return restore_size
    paths, excl = content.item_paths(item, cfg)
    return max(0, restore_size - content.tree_size(paths, excl))


def dates_of(snaps: list[dict]) -> list[dict]:
    runs: dict[int, set] = {}
    for s in snaps:
        runs.setdefault(s["run"], set()).add(s["item"])
    return [{"run": r, "items": sorted(v)} for r, v in sorted(runs.items(), reverse=True)]


def pick_snapshots(snaps: list[dict], run: int, items: list[str]) -> dict[str, dict]:
    """Для каждого элемента — самая свежая копия не новее выбранной даты."""
    out = {}
    for item in items:
        have = [s for s in snaps if s["item"] == item and s["run"] <= run]
        if have:
            out[item] = max(have, key=lambda s: s["run"])
    return out


def mode_items(mode: str, snaps: list[dict], run: int, picked: list[str]) -> list[str]:
    have = []
    for s in snaps:
        if s["run"] <= run and s["item"] not in have:
            have.append(s["item"])
    if mode == "full":
        chosen = have
    elif mode == "apps":
        chosen = [i for i in have if content.item_group(i) == "sys"]
    elif mode == "slim":
        chosen = [i for i in have if i == "slim"]
    elif mode == "pick":
        chosen = [i for i in have if i in picked]
    else:
        raise core.BackupError("bad_request")
    return sorted(chosen, key=lambda i: (i != "slim", i))


def _safe_parent(path: Path, home: Path | None) -> bool:
    """Папку в домашнем каталоге не восстанавливаем через подставленную ссылку."""
    if home and str(path).startswith(str(home) + "/"):
        real = os.path.realpath(path.parent)
        return real == os.path.realpath(home) or real.startswith(os.path.realpath(home) + "/")
    return True


def _chown_tree(path: Path, uid: int, gid: int) -> None:
    for root, dirs, files in os.walk(path):
        for n in [root] + [os.path.join(root, x) for x in dirs + files]:
            try:
                os.lchown(n, uid, gid)
            except OSError:
                pass


def outward_link(roots: list[Path], base: Path) -> str | None:
    """Ссылка, ведущая из медиатеки наружу. Восстановление идёт от root поверх имеющихся файлов: по такой ссылке
    (её может оставить программа из контейнера) файлы записались бы в другое место сервера."""
    top = os.path.realpath(base)

    def outside(p: str) -> bool:
        real = os.path.realpath(p)
        return real != top and not real.startswith(top + "/")

    for root in roots:
        if os.path.lexists(root) and outside(str(root)):
            return str(root)
        for folder, dirs, files in os.walk(root):
            for name in dirs + files:
                p = os.path.join(folder, name)
                if os.path.islink(p) and outside(p):
                    return p
    return None


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def open_inside(path: Path, base: Path) -> int:
    """Каталог внутри base, открытый по частям без перехода по ссылкам; недостающие части создаются.
    Ссылка на пути — ошибка unsafe_link: программы работают, и такую ссылку мог подложить контейнер."""
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.relative_to(base).parts:
            try:
                nfd = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, 0o755, dir_fd=fd)
                nfd = os.open(part, _DIR_FLAGS, dir_fd=fd)
            except OSError:
                raise core.BackupError("unsafe_link", item=str(path))
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def merge_dir(sfd: int, dfd: int, where: str) -> None:
    """Переносит содержимое каталога sfd в dfd (одна файловая система): файлы заменяются, каталоги сливаются,
    каталог, которого нет, переносится целиком. Все действия — относительно открытых каталогов, ссылки не проходятся."""
    for name in os.listdir(sfd):
        st = os.stat(name, dir_fd=sfd, follow_symlinks=False)
        try:
            dst = os.stat(name, dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            dst = None
        if stat.S_ISDIR(st.st_mode) and dst is not None and stat.S_ISDIR(dst.st_mode):
            s2 = os.open(name, _DIR_FLAGS, dir_fd=sfd)
            try:
                try:
                    d2 = os.open(name, _DIR_FLAGS, dir_fd=dfd)
                except OSError:
                    raise core.BackupError("unsafe_link", item=os.path.join(where, name))
                try:
                    merge_dir(s2, d2, os.path.join(where, name))
                finally:
                    os.close(d2)
            finally:
                os.close(s2)
            continue
        if dst is not None and stat.S_ISDIR(dst.st_mode):
            continue                                   # на месте файла теперь каталог: его не трогаем
        if stat.S_ISDIR(st.st_mode) and dst is not None:
            os.unlink(name, dir_fd=dfd)                # файл или ссылка на месте каталога: встаёт восстановленный каталог
        os.replace(name, name, src_dir_fd=sfd, dst_dir_fd=dfd)


def merge_into(src: Path, dst: Path, base: Path) -> None:
    if not os.path.lexists(src):
        return
    sfd = os.open(src, _DIR_FLAGS)
    try:
        dfd = open_inside(dst, base)
        try:
            merge_dir(sfd, dfd, str(dst))
        finally:
            os.close(dfd)
    finally:
        os.close(sfd)


def safe_media(items: list[str], cfg: dict) -> None:
    bad = outward_link([p for i in items for p in content.item_paths(i, cfg)[0]], targets.media_dir())
    if bad:
        raise core.BackupError("unsafe_link", item=bad)


def journal_file() -> Path:
    return core.STATE / "restore.json"


def _remove(path: Path) -> None:
    if os.path.lexists(path):
        shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()


def _move(src: Path, dst: Path) -> None:
    """Перенос, который можно оборвать в любой момент: на новом месте — либо ничего, либо всё, на прежнем — так же."""
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    new, old = Path(f"{dst}.slimhub-new"), Path(f"{src}.slimhub-old")        # другая файловая система (отдельный /home)
    _remove(new)
    r = subprocess.run(["cp", "-a", "-T", str(src), str(new)], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if r.returncode != 0:
        _remove(new)
        raise core.BackupError("command_failed", command="cp", rc=r.returncode, output=(r.stderr or "").strip()[-300:])
    os.sync()
    os.rename(new, dst)
    os.rename(src, old)
    _remove(old)


def swap_in(staging: Path, previous: Path, items: list[str], cfg: dict) -> None:
    """Ставит восстановленное на место; прежнее сначала откладывается в previous.

    Каждый шаг заранее записан в журнал (restore.json): сбой посреди замены или выключение сервера — и undo_restore
    возвращает всё, как было. Смесь прежних и восстановленных программ не запускается."""
    home = content.config_home(cfg)
    moves: list[dict] = []
    core.write_json(journal_file(), {"phase": "swap", "moves": moves})
    for item in items:
        paths, _ = content.item_paths(item, cfg)
        for dst in paths:
            if dst == content.storage_list():
                continue                                    # не файл на место файла, а добавить недостающее: import_storages
            src = Path(str(staging) + str(dst))
            if home and dst == home / ".config" / "slimhub" and not os.path.lexists(src):
                # на новой установке пользователя могли назвать иначе: берём настройки из его прежней папки
                src = next(iter(sorted(staging.glob("home/*/.config/slimhub"))), src)
            if not os.path.lexists(src) or not _safe_parent(dst, home):
                continue
            in_home = bool(home) and dst == home / ".config" / "slimhub"
            new_parent = in_home and not dst.parent.exists()
            if any(Path(m["dst"]) in dst.parents for m in moves):
                _remove(dst)                                # прежнее уже отложено вместе с внешней папкой
            else:
                old = Path(str(previous) + str(dst)) if os.path.lexists(dst) else None
                moves.append({"dst": str(dst), "old": str(old) if old else None})
                core.write_json(journal_file(), {"phase": "swap", "moves": moves})
                if old:
                    old.parent.mkdir(parents=True, exist_ok=True)
                    _move(dst, old)
            dst.parent.mkdir(parents=True, exist_ok=True)
            _move(src, dst)
            if in_home:
                u = pwd.getpwuid(cfg["user_uid"])
                _chown_tree(dst, u.pw_uid, u.pw_gid)
                if new_parent:
                    os.lchown(dst.parent, u.pw_uid, u.pw_gid)
    os.sync()                                               # программы запускаются только на том, что уже на диске
    core.write_json(journal_file(), {"phase": "swapped"})


def undo_restore() -> bool:
    """Замена оборвалась на середине: вернуть прежнее. True — программы можно запускать.
    Не удалось — программы ждут следующей проверки; после трёх неудач запускаются как есть, чтобы не стоять вечно."""
    j = core.read_json(journal_file())
    if not isinstance(j, dict) or j.get("phase") != "swap":
        return True
    try:
        for m in reversed(j.get("moves") or []):
            dst, old = Path(m["dst"]), Path(m["old"]) if m.get("old") else None
            if old and not os.path.lexists(old):
                continue                                    # прежнее ещё не откладывали: оно на месте
            _remove(dst)
            if old:
                _move(old, dst)
        os.sync()
    except (OSError, core.BackupError) as e:
        n = int(j.get("tries") or 0) + 1
        print(f"<3>прежние настройки и программы не возвращены (попытка {n}): {e}", file=sys.stderr)
        core.write_json(journal_file(), {**j, "tries": n, "phase": "swap" if n < 3 else "stuck"})
        return n >= 3
    print("<4>восстановление оборвалось посреди замены: прежние настройки и программы возвращены", file=sys.stderr)
    core.write_json(journal_file(), {"phase": "undone"})
    return True


def resume_file() -> Path:
    return core.STATE / "resume.json"


def resume_key() -> Path:
    """Ключ копии, пока восстановление не закончено (только root): введённый вручную иначе пришлось бы спрашивать снова."""
    return core.STATE / "resume.key"


def save_resume(rec: dict) -> None:
    core.write_json(resume_file(), rec)
    report.publish(core.load_config())


def drop_resume(rec: dict | None = None) -> None:
    """Восстановление закончено или отменено: убрать скачанное, но не поставленное на место, и ключ."""
    for base in [targets.media_dir()] + [core.EXTRA_DIR / n for n in targets.extra_raids()]:
        shutil.rmtree(base / core.RESTORE_DIR, ignore_errors=True)
    resume_key().unlink(missing_ok=True)
    resume_file().unlink(missing_ok=True)


def restore_info() -> dict | None:
    """Незаконченное восстановление — для лаунчера, без ключа."""
    rec = core.read_json(resume_file())
    if not isinstance(rec, dict):
        return None
    p = rec.get("progress") or {}
    return {"dest": rec["req"].get("dest"), "state": "manual" if rec.get("manual") else planning.dest_state(rec) or "wait",
            "error": rec.get("error"), "done": p.get("done") or 0, "total": p.get("total") or 0,
            "stops": not rec.get("sys_done")}


def note_restore(rec: dict, e: core.BackupError, cfg: dict, runner: core.Runner) -> core.BackupError:
    """Восстановление не дошло до конца: продолжить позже или отменить совсем."""
    if e.code in ("wrong_key", "nothing_selected", "raid_missing", "bad_request", "bad_item"):
        drop_resume(rec)
        report.publish(core.load_config())
        return e
    dest = rec["req"]["dest"]
    if e.code not in core.NEED_USER and e.code not in core.WAIT_CODES:
        if targets.is_cloud(dest):
            if not planning.online(dest):
                e = core.BackupError("no_network")
        elif dest not in {c["id"] for c in targets.candidates(targets.lsblk_nodes(runner))}:
            e = core.BackupError("dest_missing")
    planning.note_failure(rec, e, rec.get("tried") or time.time())
    if planning.dest_state(rec) in ("stuck", "user") and not rec.get("told"):
        rec["told"] = True
        services.notify(cfg, "error", services.text(cfg, "restore"), runner)
    save_resume(rec)
    return e


def tick_restore(runner: core.Runner) -> dict | None:
    """Продолжает оборванное восстановление. Не None — в этот раз копии по расписанию не делаются."""
    rec = core.read_json(resume_file())
    if not isinstance(rec, dict) or rec.get("manual"):
        return None
    age = time.time() - rec.get("started", 0)
    if not rec.get("sys_done") and age > core.RESTORE_SYS_AUTO:       # спустя сутки программы без спроса не заменяются
        rec["manual"] = True
        save_resume(rec)
        return None
    hold = {"ok": True, "skipped": "restore"} if age < 86400 else None
    dest = rec["req"]["dest"]
    if planning.dest_state(rec) == "user" or not planning.may_retry(rec):     # нет места, нужен вход и т. п.: ждём «Продолжить»
        return hold
    gone = None
    if targets.is_cloud(dest):
        if services._stopped().get("blocked"):
            return hold
        if not planning.online(dest):
            gone = "no_network"
    elif dest not in {c["id"] for c in targets.candidates(targets.lsblk_nodes(runner))}:
        gone = "dest_missing"
    if gone:
        if (rec.get("error") or {}).get("code") != gone:
            planning.note_failure(rec, core.BackupError(gone), time.time())
            save_resume(rec)
        return hold
    why = planning.busy(runner)
    if why:
        return {"ok": True, "skipped": why}
    try:
        run_restore({**rec["req"], "resume": True}, runner)
    except core.BackupError:
        pass                                             # записано в журнал продолжения
    return {"ok": True, "restore": True}


def report_broken_restore(runner: core.Runner, show: bool = True) -> None:
    """Восстановление, которое оборвали выключение или сбой. Скачивание продолжится само (tick_restore); если
    оборвалась замена настроек и программ — прежнее возвращено, и решает пользователь."""
    j = core.read_json(journal_file())
    if not isinstance(j, dict) or j.get("phase") == "swap":
        return
    rec = core.read_json(resume_file())
    if isinstance(rec, dict):
        shutil.rmtree(core.TIPI / ".slimhub-restore", ignore_errors=True)
        journal_file().unlink(missing_ok=True)
        if j.get("phase") not in ("undone", "stuck"):
            planning.note_failure(rec, core.BackupError("interrupted"), 0)
            save_resume(rec)
            return
        rec["manual"] = True
        planning.note_failure(rec, core.BackupError("interrupted"), 0)
        save_resume(rec)
    if show:
        cfg, now = core.load_config(), time.time()
        core.write_json(core.RUN / "job.json", {"kind": "restore", "state": "error", "steps": [], "bg": [], "bgActive": False,
                                      "limit": core.load_limit(), "started": now, "finished": now, "result": None, "pid": None,
                                      "error": core.BackupError("interrupted").as_dict()}, 0o644)
        services.notify(cfg, "error", services.text(cfg, "restore"), runner)
    if isinstance(rec, dict):
        return
    shutil.rmtree(core.TIPI / ".slimhub-restore", ignore_errors=True)
    for base in [targets.media_dir()] + [core.EXTRA_DIR / n for n in targets.extra_raids()]:
        shutil.rmtree(base / core.RESTORE_DIR, ignore_errors=True)
    journal_file().unlink(missing_ok=True)


def restart_runtipi(runner: core.Runner) -> bool:
    """Перезапускает Runtipi, чтобы он прочитал восстановленные настройки. True — служба после этого не работает.
    runtipi-cli сначала убирает свои контейнеры, а затем скачивает образы и создаёт их заново: без интернета
    служба остаётся выключенной, а приложения продолжают работать. Сбой не считается ошибкой отката."""
    cli = core.TIPI / "runtipi-cli"
    if not cli.is_file():
        return False
    try:
        runner.run([str(cli), "restart"], check=False, timeout=900)
        r = runner.run(["docker", "ps", "--filter", "name=^runtipi$", "--filter", "status=running",
                        "--format", "{{.Names}}"], check=False, timeout=60)
    except core.BackupError:
        return True
    return "runtipi" not in r.stdout.split()


def run_restore(req: dict, runner: core.Runner) -> dict:
    """req: dest, run, mode, items, pw (файл с ключом), user_uid.

    Первая часть — настройки и программы: программы останавливаются, интернет может быть закрыт. Фото, фильмы,
    музыка и остальные файлы — фоном, когда программы уже работают: они восстанавливаются в отдельную папку
    медиатеки и переносятся на место переименованием (см. merge_into), поэтому программы для них не останавливаются."""
    cfg = core.load_config() or {"dests": [], "keep": dict(core.DEFAULT_KEEP), "schedule": dict(core.DEFAULT_SCHEDULE),
                            "notify": {"url": None, "events": dict(core.DEFAULT_EVENTS)}, "limit": core.load_limit()}
    cfg.setdefault("user_uid", req.get("user_uid"))
    pw = Path(req["pw"])
    will_block = services.vpn_connected()
    from_cloud = targets.is_cloud(req["dest"])
    limit = cfg["limit"]
    rec = core.read_json(resume_file()) if req.get("resume") else None
    if not isinstance(rec, dict):
        drop_resume()                                    # новое восстановление заменяет незаконченное
        saved_pw = core.key_file()
        if pw != core.key_file() and pw.is_file():
            saved_pw = resume_key()
            core.write_secret(saved_pw, pw.read_text().strip())
        rec = {"req": {**{k: req.get(k) for k in ("dest", "run", "mode", "items", "user_uid")}, "pw": str(saved_pw)},
               "started": time.time(), "stamp": time.strftime("%Y%m%d-%H%M%S"), "done": [], "sizes": {}}
    rec.pop("manual", None)
    rec["tried"] = time.time()
    save_resume(rec)
    job = jobs.Job("restore", ["check", {"id": "download", "unit": "B", "net": "down" if from_cloud else None}]
              + (["block"] if will_block else []) + ["stop", "replace", "start"] + (["vpn"] if will_block else []), limit=limit)
    stamp = rec["stamp"]
    staging = core.TIPI / ".slimhub-restore" / stamp
    previous = core.TIPI / ".slimhub-previous" / stamp
    media_stage = targets.media_dir() / core.RESTORE_DIR
    stopped = killed = False
    written = [0.0]

    def keep_progress(item: str | None = None, done: int = 0, force: bool = True):
        """Сколько уже скачано: в журнал не чаще раза в 10 секунд."""
        if not force and time.monotonic() - written[0] < 10:
            return
        written[0] = time.monotonic()
        total = sum(rec["sizes"].values())
        got = sum(rec["sizes"].get(i, 0) for i in rec["done"]) + (min(done, rec["sizes"].get(item, 0)) if item else 0)
        if got > (rec.get("progress") or {}).get("done", got):
            rec.pop("tries", None)                       # продвинулось: неудачи считаются заново
        rec["progress"] = {"done": got, "total": total}
        save_resume(rec)
    umask = os.umask(0o022)          # восстановленные папки должны быть доступны программам
    try:
        core.write_json(journal_file(), {"phase": "start"})      # выключат сервер — после включения об этом узнает recover
        job.step("check")
        with targets.Place(req["dest"], runner) as place:
            restic = place.restic(pw, limit)
            snaps = restic.snapshots()
            items = mode_items(req.get("mode"), snaps, int(req["run"]), req.get("items") or [])
            chosen = pick_snapshots(snaps, int(req["run"]), items)
            if not chosen:
                raise core.BackupError("nothing_selected")
            if rec.pop("error", None):                   # копия снова читается: уведомление пропадает
                rec.pop("since", None)
                save_resume(rec)
            items = [i for i in items if i not in rec["done"]]
            sys_items = [i for i in items if i in chosen and content.item_group(i) == "sys"]
            media_items = [i for i in items if i in chosen and content.item_group(i) != "sys"]
            # Второго массива здесь нет (новый сервер): остальное восстанавливается, а выбранный отдельно — ошибка
            lost = [i for i in media_items if content.item_group(i) == "raids" and i[5:] not in targets.extra_raids()]
            if lost and req.get("mode") != "full":
                raise core.BackupError("raid_missing", name=lost[0][5:])
            media_items = [i for i in media_items if i not in lost]
            for i in media_items:
                targets.require_online(content.item_paths(i, cfg)[0])        # иначе файлы легли бы на системный диск
            core.TIPI.mkdir(parents=True, exist_ok=True)
            targets.media_dir().mkdir(parents=True, exist_ok=True)
            size = {i: restic.size_of(chosen[i]) for i in sys_items + media_items}
            rec["sizes"].update(size)
            keep_progress()
            have = content.tree_size([media_stage_of(i, cfg) / stamp for i in media_items if i == rec.get("staging")])
            need_sys = sum(size[i] for i in sys_items)
            need_media = sum(extra_space(i, size[i], cfg) for i in media_items if content.item_group(i) != "raids")
            need_media = max(0, need_media - have)       # уже скачанное место второй раз не требует
            for i in media_items:
                if (content.item_group(i) == "raids" and i != rec.get("staging")
                        and extra_space(i, size[i], cfg) > targets.free_bytes(content.item_paths(i, cfg)[0][0])):
                    raise core.BackupError("no_space", need=extra_space(i, size[i], cfg), free=targets.free_bytes(content.item_paths(i, cfg)[0][0]))
            same_fs = os.stat(core.TIPI).st_dev == os.stat(targets.media_dir()).st_dev
            for where, need in ((core.TIPI, need_sys + (need_media if same_fs else 0)),
                                (targets.media_dir(), 0 if same_fs else need_media)):
                if need and need > targets.free_bytes(where):
                    raise core.BackupError("no_space", need=need, free=targets.free_bytes(where))
            speed = copying.speed_of(req["dest"], limit, "down")
            job.plan("download", total=need_sys, est=max(10, round(need_sys / speed)))
            job.set_bg([{"id": f"media:{i}", "group": i, "unit": "B", "total": size[i], "est": max(30, round(size[i] / speed)),
                         "net": "down" if from_cloud else None} for i in media_items])
            if not sys_items:
                will_block = False
                job.drop("download", "block", "stop", "replace", "start", "vpn")
            else:
                job.step("download")
                shutil.rmtree(staging.parent, ignore_errors=True)
                staging.mkdir(parents=True, mode=0o700)
                os.chmod(staging.parent, 0o700)
                meter = jobs.Meter(job, "download", need_sys)
                for i in sys_items:
                    cb, end = meter.part(size[i])
                    restic("restore", chosen[i]["id"], "--target", str(staging), progress=cb)
                    end()
        if sys_items:
            if will_block:
                job.step("block")
                services.block_internet(runner)
            job.step("stop")
            services.stop_apps(runner)
            stopped = True
            job.step("replace")
            shutil.rmtree(previous.parent, ignore_errors=True)        # хранится только одно прежнее состояние
            previous.mkdir(parents=True, mode=0o700)
            os.chmod(previous.parent, 0o700)
            stores = core.read_json(Path(str(staging) + str(content.storage_list()))) if "slim" in sys_items else None
            swap_in(staging, previous, sys_items, cfg)
            content.import_storages(stores, req["dest"], runner)
            rec["done"] += sys_items
            rec["sys_done"] = True
            keep_progress()
            job.step("start")
            failed = services.start_apps(runner)
            stopped = False
        else:
            failed = []
        adopt(req, pw)
        rec["sys_done"] = True
        save_resume(rec)
        result = {"items": items, "apps_failed": len(failed), **({"skipped": [i[5:] for i in lost]} if lost else {})}
        internet = True
        if will_block:
            job.step("vpn")
            if not services.reconnect_vpn(runner):
                internet = False
                job.step("vpn", "error")
                services.notify(cfg, "vpn", services.text(cfg, "vpn"), runner)
                result["vpn"] = "failed"             # данные восстановлены: это предупреждение в конце, а не ошибка отката
        # Runtipi перезапускаем только когда интернет есть: runtipi-cli при перезапуске заново скачивает образы
        if "slim" in sys_items:
            if not internet:
                result["runtipi"] = "skipped"
            elif restart_runtipi(runner):
                result["runtipi"] = "not_started"    # тоже не ошибка: окно предложит запустить Runtipi вручную
        job.background(result)                       # программы работают: библиотеки — фоном
        if media_items:
            if from_cloud and not internet:
                for i in media_items:
                    job.step(f"media:{i}", "error")
                raise core.BackupError("cloud_blocked")       # программы восстановлены, а фото и файлы — нет: это уже ошибка
            # меньшие библиотеки первыми: их можно смотреть раньше
            with targets.Place(req["dest"], runner) as place:
                restic = place.restic(pw, limit)
                for i in sorted(media_items, key=lambda x: size[x]):
                    sid = f"media:{i}"
                    job.step(sid)
                    # Переносится переименованием, поэтому временная папка — на том же массиве, что и сами файлы
                    base = content.item_paths(i, cfg)[0][0] if content.item_group(i) == "raids" else targets.media_dir()
                    media_stage = base / core.RESTORE_DIR
                    target = media_stage / stamp
                    again = rec.get("staging") == i and target.is_dir()      # часть уже скачана до обрыва
                    if not again:
                        shutil.rmtree(media_stage, ignore_errors=True)
                        media_stage.mkdir(mode=0o700)
                    rec["staging"] = i
                    save_resume(rec)
                    meter = jobs.Meter(job, sid, size[i], seen=lambda n, i=i: keep_progress(i, n, force=False))
                    try:
                        if again:
                            restic.restore_missing(chosen[i]["id"], target, size[i], meter)
                        else:
                            cb, end = meter.part(size[i])
                            restic("restore", chosen[i]["id"], "--target", str(target), progress=cb)
                            end()
                    finally:
                        keep_progress(i, job.find(sid)["done"])
                    for p in content.item_paths(i, cfg)[0]:
                        merge_into(Path(str(target) + str(p)), p, base)
                    shutil.rmtree(media_stage, ignore_errors=True)
                    rec.pop("staging", None)
                    rec["done"].append(i)
                    keep_progress()
        drop_resume(rec)
        report.publish(core.load_config())
        job.finish(result)
        return result
    except core.BackupError as e:
        e = note_restore(rec, e, cfg, runner)
        job.fail(e)
        raise e
    except Exception as e:  # noqa: BLE001
        err = core.as_error(e) if isinstance(e, OSError) else core.BackupError("internal", output=str(e)[:200])
        job.fail(note_restore(rec, err, cfg, runner))
        raise
    except BaseException:                    # SIGTERM: сервер выключается — журнал остаётся для recover
        killed = True
        raise
    finally:
        os.umask(umask)
        undone = undo_restore()              # замена не закончена: сначала вернуть прежнее, потом запускать программы
        if stopped and undone:
            services.start_apps(runner)
        if not killed and (core.read_json(journal_file()) or {}).get("phase") != "swap":
            journal_file().unlink(missing_ok=True)
        if services._stopped().get("blocked") and services.vpn_connected():
            services.unblock_internet(runner)
        shutil.rmtree(staging.parent, ignore_errors=True)
        if not resume_file().exists():                   # иначе скачанные файлы ждут продолжения
            shutil.rmtree(media_stage, ignore_errors=True)
        if req.get("temp_pw"):
            try:
                pw.unlink()
            except OSError:
                pass


def media_stage_of(item: str, cfg: dict) -> Path:
    """Временная папка восстановления — на том же массиве, что и сами файлы."""
    return (content.item_paths(item, cfg)[0][0] if content.item_group(item) == "raids" else targets.media_dir()) / core.RESTORE_DIR


def adopt(req: dict, pw: Path) -> None:
    """Новая установка: запоминаем ключ (и настройки из копии), чтобы копии продолжались."""
    if core.key_file().exists() or not pw.is_file():
        return
    core.write_secret(core.key_file(), pw.read_text().strip())
    cfg = core.load_config()
    if cfg:
        if req.get("user_uid"):
            cfg["user_uid"] = req["user_uid"]
        # Данных входа в облако в копии нет. Облако, из которого восстановили, продолжает работать под новым входом;
        # для остальных окно предложит войти снова.
        here = {c["id"]: c for c in targets.list_clouds()}
        src = here.get(req.get("dest"))
        old = [d for d in cfg["dests"] if targets.is_cloud(d["id"]) and d["id"] not in here]
        same = [d for d in old if src and d.get("kind") == src["kind"]]
        if same and src["id"] not in {d["id"] for d in cfg["dests"]}:
            pick = next((d for d in same if d.get("name") == src["name"]), same[0])
            pick["id"], pick["name"] = src["id"], src["name"]
        report.save_config(cfg)
