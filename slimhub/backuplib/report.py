"""slimhub-backup: настройки, состояние и сводка для лаунчера."""
from __future__ import annotations

import datetime as dt
import time

from . import core, services, planning, recovery


# ---------------------------------------------------------------- состояние и сводка


def save_config(cfg: dict) -> None:
    core.write_json(core.ETC / "config.json", cfg)
    publish(cfg)


def load_status() -> dict:
    st = core.read_json(core.STATE / "status.json") or {}
    st.setdefault("dests", {})
    return st


def save_status(st: dict) -> None:
    core.write_json(core.STATE / "status.json", st)
    publish(core.load_config(), st)


def publish(cfg: dict | None, st: dict | None = None, now: dt.datetime | None = None) -> None:
    """Сводка без секретов — лаунчер читает её без sudo (строка состояния, главный экран копирования)."""
    st = st if st is not None else load_status()
    pub = {"configured": bool(cfg and cfg["dests"]), "dests": [], "blocked": bool(services._stopped().get("blocked")),
           "notify": services.notify_state(cfg),
           "deferred": st.get("deferred"), "pending": bool(st.get("pending")),
           "missed": planning.missed_at(cfg, st, now) if cfg else None}
    present = {d["id"] for d in (cfg or {}).get("dests", [])}
    for d in (cfg or {}).get("dests", []):
        s = st["dests"].get(d["id"], {})
        groups = [g for g in s.get("going") or [] if d.get("freq", {}).get(g, "off") != "off"]
        state = planning.dest_state(s)
        if state == "wait" and s["error"]["code"] == "dest_missing" and time.time() - s.get("since", time.time()) >= core.ABSENT_AFTER:
            state = "absent"
        # Без ошибки, но ждёт: настройки и программы прерваны, и ради повтора их пришлось бы остановить
        if not state and "sys" in groups and planning.needs_stop(cfg, st, (d["id"], "sys"), present):
            state = "paused"
        done, total = planning.saved_amount(s, groups)
        pub["dests"].append({"id": d["id"], "name": d.get("name"), "kind": d.get("kind"), "freq": d.get("freq", {}),
                             "last": s.get("last"), "error": s.get("error"), "state": state, "going": groups,
                             "done": done, "total": total,
                             "stops": any(planning.needs_stop(cfg, st, (d["id"], g), present) for g in groups)})
    pub["restore"] = recovery.restore_info()
    pub["schedule"] = (cfg or {}).get("schedule")          # «ТВ» проверяет потоки перед копией
    core.write_json(core.RUN / "public.json", pub, 0o644)
