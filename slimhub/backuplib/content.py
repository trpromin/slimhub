"""slimhub-backup: что копируется: программы, настройки, медиатека."""
from __future__ import annotations

import json
import os
import pwd
import sys
import time
from pathlib import Path

try:
    from slimhub import cloudstore as cloud                        # лаунчер и тесты
except ImportError:                                                 # помощник лежит в /usr/local/lib/slimhub-backup
    import cloudstore as cloud

from . import core, targets


# ---------------------------------------------------------------- что копируется

def list_apps() -> list[tuple[str, str]]:
    """[(идентификатор, папка app-data)] установленных приложений Runtipi: app-data/<магазин>/<приложение>."""
    base = core.TIPI / "app-data"
    out = []
    try:
        top = sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []
    for p in top:
        if (p / "data").is_dir() or (p / "app.env").is_file():          # прежняя раскладка без магазина
            out.append((f"app:{p.name}", p.name))
            continue
        for q in sorted(x for x in p.iterdir() if x.is_dir() and not x.is_symlink()):
            out.append((f"app:{p.name}/{q.name}", f"{p.name}/{q.name}"))
    return [(i, rel) for i, rel in out if core.APP_RE.match(i)]


def config_home(cfg: dict | None) -> Path | None:
    uid = (cfg or {}).get("user_uid")
    if not isinstance(uid, int) or uid <= 0:
        return None
    try:
        return Path(pwd.getpwuid(uid).pw_dir)
    except KeyError:
        return None


def slim_paths(cfg: dict | None) -> list[Path]:
    home = config_home(cfg)
    paths = [core.SLIMHUB_CONFIG, core.ETC / "config.json"]
    if home:
        paths.append(home / ".config" / "slimhub")
    paths += [core.TIPI / x for x in (".env", "VERSION", "state", "data", "traefik", "user-config")]
    paths.append(storage_list())
    return paths


def storage_list() -> Path:
    """Список «Хранилищ» без паролей и ключей (его ведёт slimhub-storage). Входы в облака в копию не попадают."""
    return cloud.ETC / cloud.LIST_NAME


def import_storages(data, dest: str, runner: core.Runner) -> int:
    """Хранилища из копии добавляет их помощник: в облака останется войти снова. Сколько добавлено."""
    if not isinstance(data, dict) or not os.access(targets.STORAGE_HELPER, os.X_OK):
        return 0
    try:
        r = runner.run([targets.STORAGE_HELPER, "import"], check=False, timeout=120, input=json.dumps({"list": data, "dest": dest}))
        res = json.loads((r.stdout or "").strip().splitlines()[-1])
    except (core.BackupError, ValueError, IndexError):
        res = {}
    if not res.get("ok"):
        print(f"<4>хранилища из копии не добавлены: {res.get('error') or 'нет ответа'}", file=sys.stderr)
    return int(res.get("added") or 0)


def item_paths(item: str, cfg: dict | None) -> tuple[list[Path], list[Path]]:
    """(что копировать, что исключить) для элемента: slim, app:…, photo, film, rest."""
    media = targets.media_dir()
    if item == "slim":
        return slim_paths(cfg), []
    if core.APP_RE.match(item):
        rel = item[4:]
        if ".." in rel.split("/"):
            raise core.BackupError("bad_item", item=item)
        return [core.TIPI / "app-data" / rel, core.TIPI / "user-config" / rel], []
    if item in core.MEDIA_GROUPS:
        return [media / p for p in core.MEDIA_GROUPS[item]], []
    if item == "rest":
        excl = [media / p for ps in core.MEDIA_GROUPS.values() for p in ps]
        excl += [media / core.REPO_DIR, media / "lost+found", media / core.RESTORE_DIR, media / core.CACHE_DIR]
        excl += [media / "data" / n for n in targets.extra_raids()]           # второй массив, показанный в медиатеке: своя группа
        return [media], excl
    if m := core.RAID_ITEM.match(item):
        top = core.EXTRA_DIR / m.group(1)
        return [top], [top / core.REPO_DIR, top / "lost+found", top / core.RESTORE_DIR]
    raise core.BackupError("bad_item", item=item)


def group_items(group: str, dest: str | None = None) -> list[str]:
    """Элементы группы. Массив, на котором лежит сама копия (dest), в неё не входит: там она не защитит."""
    if group == "raids":
        return [f"raid:{n}" for n, uuid in targets.extra_raids().items() if dest != "fs-" + uuid]
    if group == "sys":
        return ["slim"] + [i for i, _ in list_apps()]
    return [group]


def item_group(item: str) -> str:
    return "sys" if item == "slim" or item.startswith("app:") else "raids" if item.startswith("raid:") else item


def tree_size(paths: list[Path], exclude: list[Path] = ()) -> int:
    skip = {str(p) for p in exclude}
    total = 0
    stack = [str(p) for p in paths if os.path.lexists(p) and str(p) not in skip]
    while stack:
        p = stack.pop()
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if not os.path.isdir(p) or os.path.islink(p):
            total += st.st_size
            continue
        try:
            with os.scandir(p) as it:
                stack.extend(e.path for e in it if e.path not in skip)
        except OSError:
            continue
    return total


def sizes(cfg: dict | None) -> dict:
    out = {}
    for item in ["slim"] + [i for i, _ in list_apps()] + [*core.MEDIA_GROUPS, "rest"] + group_items("raids"):
        paths, excl = item_paths(item, cfg)
        out[item] = tree_size(paths, excl)
    core.write_json(core.STATE / "sizes.json", {"ts": time.time(), "sizes": out})
    return out
