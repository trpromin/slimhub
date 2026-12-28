"""slimhub-backup: работа с restic."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from pathlib import Path

try:
    from slimhub import cloudstore as cloud                        # лаунчер и тесты
except ImportError:                                                 # помощник лежит в /usr/local/lib/slimhub-backup
    import cloudstore as cloud

from . import core, targets, content, jobs


# ---------------------------------------------------------------- restic

class Restic:
    def __init__(self, repo: Path | str, runner: core.Runner, password_file: Path | None = None, place: targets.Place | None = None,
                 limit: dict | None = None):
        self.repo, self.runner = repo, runner
        self.pw = password_file or core.key_file()
        self.place, self.limit = place, limit
        self.cloud = bool(place and place.cloud)
        self.deadline = None                 # когда закончить отправку, если она идёт несколькими командами

    def __call__(self, *args: str, check: bool = True, timeout: float | None = None, progress=None) -> subprocess.CompletedProcess:
        """progress(сделано, всего | None) — ход в байтах для долгих команд (backup, copy, restore)."""
        cache = core.STATE / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        cmd = ["restic", "-r", str(self.repo), "--password-file", str(self.pw), "--cache-dir", str(cache), "--retry-lock", "5m"]
        env = dict(self.place.env) if self.place else {}
        long = args[0] in ("backup", "copy", "restore")
        rc = False
        if self.cloud:
            cmd += ["-o", "rclone.program=rclone", "-o", "rclone.args=serve restic --stdio"]
            # Скорость ограничивает rclone, отдельно отправку и загрузку. Через его пульт (rc) ограничение
            # меняется на ходу: окно «Скорость сети» вызывает команду limit. Каждая команда restic начинается
            # с ограничения из файла, а не с того, что было при старте операции.
            env["RCLONE_BWLIMIT"] = core.bwlimit(core.current_limit(self.limit))
            if long:
                env.update(core.rc_start())
                rc = True
            if args[0] in ("backup", "copy"):
                # по истечении времени restic сам закрывает копию (SIGINT): отправленное остаётся, в следующий раз — остальное
                cmd = ["timeout", "--foreground", "-s", "INT", "-k", "300", str(self._time_left()), *cmd]
        try:
            if progress and long:
                r = self._watched([*cmd], list(args), env, timeout, progress)
            else:
                r = self.runner.run([*cmd, *args], check=False, timeout=timeout, env=env or None)
        finally:
            if rc:
                core.rc_stop()
        if self.cloud and r.returncode == 124:
            raise core.BackupError("cloud_partial")
        if check and r.returncode != 0:
            raise self.error(r)
        return r

    def _time_left(self) -> int:
        if self.deadline is None:
            return core.CLOUD_HOURS * 3600
        left = int(self.deadline - time.monotonic())
        if left < 60:
            raise core.BackupError("cloud_partial")
        return left

    def _watched(self, cmd: list[str], args: list[str], env: dict, timeout, progress) -> subprocess.CompletedProcess:
        """backup сообщает ход сам (--json); у copy и restore ход — сколько байт restic уже записал."""
        env["RESTIC_PROGRESS_FPS"] = "0.5"
        line = tick = None
        if args[0] == "backup":
            def line(s: str):
                if '"status"' not in s:
                    return
                m = json.loads(s)
                if m.get("message_type") == "status":
                    progress(int(m.get("bytes_done") or 0), int(m.get("total_bytes") or 0) or None)
        else:
            def tick(pid: int):
                n = core.restic_io(pid, "wchar")
                if n is not None:
                    progress(n, None)
        return self.runner.watch([*cmd, *args], tick=tick, line=line, timeout=timeout, env=env)

    def error(self, r: subprocess.CompletedProcess) -> core.BackupError:
        text = (r.stderr or "") + (r.stdout or "")
        if "wrong password" in text:
            return core.BackupError("wrong_key")
        if "no space left" in text.lower() or "disk quota" in text.lower():
            return core.BackupError("no_space")
        code = cloud.classify(text) if self.cloud else None
        return core.BackupError(code or "restic_failed", rc=r.returncode, output=text.strip()[-400:])

    def exists(self) -> bool:
        return self.place.has_repo() if self.place else (Path(self.repo) / "config").is_file()

    def init(self):
        """Создаёт хранилище; существующее проверяет нашим ключом (чужое не трогаем)."""
        if self.exists():
            try:
                self("cat", "config")
            except core.BackupError as e:
                if e.code == "wrong_key":
                    raise core.BackupError("repo_other_key")
                raise
            self("unlock", check=False)      # снимает только брошенные блокировки (выключение посреди копии)
            return
        if not self.cloud:
            Path(self.repo).mkdir(mode=0o700, exist_ok=True)
        self("init")

    def copy_from(self, source: "Restic", ids: list[str], progress=None) -> None:
        """Снимки из локального хранилища в это; отправляются только данные, которых здесь ещё нет."""
        self("copy", "--from-repo", str(source.repo), "--from-password-file", str(source.pw), *ids, progress=progress)

    def _tagged(self) -> list[tuple[dict, dict]]:
        r = self("snapshots", "--json", "--no-lock")
        try:
            data = json.loads(r.stdout or "[]") or []
        except ValueError:
            raise core.BackupError("restic_failed", output="snapshots")
        return [(s, dict(t.split("=", 1) for t in s.get("tags") or [] if "=" in t)) for s in data]

    def snapshots(self) -> list[dict]:
        """Законченные копии. Снимки частей (метка part) сюда не входят: восстанавливать из них нельзя."""
        out = []
        for s, tags in self._tagged():
            item, run = tags.get("item"), tags.get("run")
            if item and run and run.isdigit():
                try:
                    paths, _ = content.item_paths(item, None)
                except core.BackupError:
                    continue
                size = tags.get("size") or ""
                out.append({"id": s["id"], "item": item, "run": int(run), "paths": s.get("paths") or [],
                            "size": int(size) if size.isdigit() else None})
        return out

    def parts(self) -> list[dict]:
        return [{"id": s["id"], "item": t["part"], "run": int(t["run"]), "paths": s.get("paths") or []}
                for s, t in self._tagged() if t.get("part") and t.get("run", "").isdigit()]

    def drop_parts(self, keep: set[str]) -> None:
        """Части групп, которые больше не докопируются (группу выключили), держали бы место вечно."""
        ids = [p["id"] for p in self.parts() if content.item_group(p["item"]) not in keep]
        if ids:
            self("forget", *ids, check=False)

    def left(self, item: str, cfg: dict) -> tuple[list[tuple[str, int]], str | None, list[str]]:
        """(чего ещё нет в копии: файл и размер; последняя часть; все части). Новизна — по времени изменения файла (ctime):
        restic всё равно сверит содержимое, здесь нужна только прикидка, как разделить работу."""
        paths, excl = content.item_paths(item, cfg)
        full = max((s["run"] for s in self.snapshots() if s["item"] == item), default=0)
        parts = [p for p in self.parts() if p["item"] == item]
        part = max((p for p in parts if p["run"] >= full), key=lambda p: p["run"], default=None)
        have = set(part["paths"]) if part else set()
        skip, todo = {str(p) for p in excl}, []
        stack = [(str(p), False) for p in reversed(paths) if os.path.lexists(p)]
        while stack:
            p, inside = stack.pop()
            if p in skip:
                continue
            inside = inside or p in have
            try:
                s = os.lstat(p)
                if stat.S_ISDIR(s.st_mode):
                    stack += [(os.path.join(p, n), inside) for n in sorted(os.listdir(p), reverse=True)]
                elif s.st_ctime >= max(full, part["run"] if part and inside else 0):
                    todo.append((p, s.st_size))
            except OSError:
                continue
        return todo, part["id"] if part else None, [p["id"] for p in parts]

    def in_parts(self, item: str, cfg: dict, progress=None, saved=None, total: int = 0) -> tuple[str | None, list[str]]:
        """Копирует новое частями, кроме последней: её вместе с готовой копией запишет backup().

        restic сохраняет сделанное, только когда копия закончена, или примерно раз в 10 минут. На медленном или рвущемся
        канале это часы, отправленные заново. Поэтому каждая часть — законченный снимок с меткой part: в нём всё, что
        уже скопировано. Следующая берёт его за основу (--parent) и готовых файлов не читает. Готовая копия части
        заменяет, до неё они ещё и не дают очистке удалить отправленное."""
        todo, base, old = self.left(item, cfg)
        paths, excl = content.item_paths(item, cfg)
        size = core.PART_FIRST
        if saved:
            saved(max(0, total - sum(n for _, n in todo)), total)
        while sum(n for _, n in todo) > size * 1.5:
            take = got = 0
            while take < len(todo) and got < size:
                got += todo[take][1]
                take += 1
            if take >= len(todo):
                break
            args = ["backup", "--json", "--host", core.RESTIC_HOST, "--tag", f"slimhub,part={item},run={int(time.time())}"]
            for p in excl:
                args += ["--exclude", str(p)]
            if base:
                args += ["--parent", base]
            began = time.monotonic()
            with tempfile.NamedTemporaryFile(dir=core.ensure_run(), prefix="part-") as f:
                f.write(b"".join(os.fsencode(p) + b"\0" for p in without(paths, {p for p, _ in todo[take:]}, excl)))
                f.flush()
                r = self(*args, "--files-from-raw", f.name, check=False, progress=progress)
            if r.returncode not in (0, 3):           # 3 — не всё прочиталось: разберётся последняя, полная копия
                raise self.error(r)
            snap = next((x.get("snapshot_id") for x in _json_lines(r.stdout or "") if x.get("message_type") == "summary"), None)
            if not snap:
                break
            if old:
                self("forget", *old, check=False)
            base, old, todo = str(snap), [str(snap)], todo[take:]
            if saved:
                saved(max(0, total - sum(n for _, n in todo)), total)
            pace = got / max(1.0, time.monotonic() - began) * core.PART_SECONDS
            size = int(min(core.PART_MAX, size * 4, max(core.PART_MIN, pace)))
        return base, old

    def check(self, n: int, of: int) -> None:
        """Целостность хранилища: структура целиком и часть данных n из of, прочитанная и сверенная по контрольным суммам."""
        r = self("check", f"--read-data-subset={n}/{of}", check=False)
        if r.returncode != 0:
            if m := DAMAGED.search(f"{r.stderr or ''}\n{r.stdout or ''}"):
                raise core.BackupError("repo_damaged", output=m.group(0)[:200])
            raise self.error(r)                      # нет связи, нет места для кэша — о самой копии это ничего не говорит

    def backup(self, item: str, run: int, cfg: dict, progress=None, saved=None) -> bool:
        paths, excl = content.item_paths(item, cfg)
        have = [str(p) for p in paths if p.exists()]
        if not have:
            return False
        # размер — в метке: экран восстановления узнаёт его сразу, без чтения всего хранилища
        size = content.tree_size(paths, excl)
        base, parts = None, []
        if content.item_group(item) != "sys":
            if self.cloud and self.deadline is None:
                self.deadline = time.monotonic() + core.CLOUD_HOURS * 3600
            if progress:
                progress = steady(progress, size)
            base, parts = self.in_parts(item, cfg, progress, saved, size)
        args = ["backup", "--json", "--host", core.RESTIC_HOST, "--tag", f"slimhub,item={item},run={run},size={size}"]
        for p in excl:
            args += ["--exclude", str(p)]
        if base:
            args += ["--parent", base]
        r = self(*args, *have, check=False, progress=progress)
        if r.returncode == 3:            # часть файлов не прочиталась: удалены во время копии или не читается диск
            rows = _json_lines(f"{r.stderr or ''}\n{r.stdout or ''}")
            bad = core.unreadable([str(x["item"]) for x in rows if x.get("message_type") == "error" and x.get("item")])
            if bad:
                self._drop_incomplete(rows, size)
                raise core.BackupError("read_error", item=bad)
        elif r.returncode != 0:
            raise self.error(r)
        if parts:
            self("forget", *parts, check=False)
        return True

    def _drop_incomplete(self, rows: list[dict], size: int) -> None:
        """Диск отвалился посреди копии, в снимок попала только часть файлов: восстанавливать из него нечего. Если не
        прочиталось лишь несколько файлов, снимок остаётся."""
        s = next((x for x in rows if x.get("message_type") == "summary"), {})
        done = int(s.get("total_bytes_processed") or 0)
        if s.get("snapshot_id") and (not done or done < size * 0.9):
            self("forget", str(s["snapshot_id"]), check=False)

    def restore_missing(self, snap: str, target: Path, total: int, meter: jobs.Meter) -> None:
        """Продолжает оборванное восстановление: готовые файлы (совпали размер и время) заново не скачиваются.
        restic ставит время файла после содержимого, поэтому недописанный файл по времени не совпадёт."""
        r = self("ls", "--json", "--no-lock", snap)
        nodes = [x for x in _json_lines(r.stdout or "") if x.get("struct_type") == "node" and x.get("path")]
        parents = {os.path.dirname(x["path"]) for x in nodes}
        todo, sizes_ = [], {}
        for x in nodes:
            if x.get("type") == "dir" and x["path"] in parents:
                continue                                 # непустую папку создадут её файлы
            have = str(target) + x["path"]
            if restored(have, x):
                continue
            if x.get("type") == "file" and os.path.isfile(have) and not os.path.islink(have):
                os.unlink(have)
            todo.append(x["path"])
            sizes_[x["path"]] = int(x.get("size") or 0)
        done = max(0, total - sum(sizes_.values()))      # уже скачанное
        cb, end = meter.part(done)
        cb(done)
        end()
        for i in range(0, len(todo), core.RESTORE_BATCH):
            batch = todo[i:i + core.RESTORE_BATCH]
            args = [a for path in batch for a in ("--include", re.sub(r"([\\*?\[])", r"\\\1", path))]
            cb, end = meter.part(sum(sizes_[x] for x in batch))
            self("restore", snap, "--target", str(target), *args, progress=cb)
            end()

    def size_of(self, snap: dict) -> int:
        return snap["size"] if snap.get("size") is not None else self.restore_size([snap["id"]])

    def restore_size(self, ids: list[str]) -> int:
        if not ids:
            return 0
        r = self("stats", "--json", "--no-lock", "--mode", "restore-size", *ids)
        try:
            return int(json.loads(r.stdout or "{}").get("total_size") or 0)
        except ValueError:
            return 0


# Так restic check сообщает о повреждении. Обрыв связи во время проверки тоже кончается словами «repository contains errors»
DAMAGED = re.compile(r"pack [0-9a-f]{8,}: (?:does not exist|unexpected file size)[^\n]*|Pack ID does not match[^\n]*|repository is damaged|"
                     r"[^\n]*ciphertext verification failed|[^\n]*(?:hash|ID) (?:mismatch|does not match)[^\n]*|"
                     r"[^\n]*not (?:found in|contained in) (?:the )?index[^\n]*", re.I)


def restored(path: str, node: dict) -> bool:
    """Уже восстановлено: то, что лежит по этому пути, совпадает с записью restic ls."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if node.get("type") != "file":
        return True
    m = re.match(r"(.*?T\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)$", str(node.get("mtime")))
    if not m or not stat.S_ISREG(st.st_mode) or st.st_size != int(node.get("size") or 0):
        return False
    t = dt.datetime.fromisoformat(m[1] + (m[2] or "")[:7] + ("+00:00" if m[3] == "Z" else m[3])).timestamp()
    return abs(st.st_mtime - t) < 0.001


def without(paths: list[Path], later: set[str], excl: list[Path] = ()) -> list[str]:
    """Что передать restic, чтобы скопировать всё, кроме later: папки, где откладывать нечего, — целиком."""
    skip, open_dirs = later | {str(p) for p in excl}, set()
    for f in skip:
        while (f := os.path.dirname(f)) not in open_dirs:
            open_dirs.add(f)
    out, stack = [], [str(p) for p in paths if os.path.lexists(p)]
    while stack:
        p = stack.pop()
        if p in skip:
            continue
        if p in open_dirs and os.path.isdir(p) and not os.path.islink(p):
            try:
                stack += [os.path.join(p, n) for n in os.listdir(p)]
            except OSError:
                continue
        else:
            out.append(p)
    return sorted(out)


def steady(progress, size: int):
    """Каждая часть считает байты заново, начиная с уже готовых. На экране ход не должен прыгать назад."""
    top = [0]

    def cb(done: int, total: int | None = None):
        top[0] = max(top[0], done)
        progress(top[0], max(size, total or 0) or None)
    return cb


def _json_lines(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        if line.startswith("{"):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def forget_args(keep: dict) -> list[str]:
    """Политика хранения. --keep-monthly 1 оставил бы только текущий месяц, поэтому прошлые месяцы — на один больше."""
    args = ["--keep-last", "1"]
    if keep.get("daily"):
        args += ["--keep-daily", str(keep["daily"])]
    if keep.get("weekly"):
        args += ["--keep-weekly", str(keep["weekly"])]
    if keep.get("monthly"):
        args += ["--keep-monthly", str(keep["monthly"] + 1)]
    return args
