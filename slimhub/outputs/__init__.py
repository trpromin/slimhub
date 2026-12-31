"""Выходы изображения и звука (Настройки → Изображение и звук, долгое «Меню», `slimhub-outputs`).

Картинка и звук разделяются: на одном выходе HDMI картинка, на другом (ресивер) только звук. Звук HDMI и
DisplayPort идёт внутри видеосигнала, поэтому выход «без картинки» не выключается: он остаётся включённым и
показывает пустой чёрный рабочий стол sway. Режим (разрешение) не меняется: при низком режиме ресивер может не
получить многоканальный звук.

  Выходы изображения — sway (`swaymsg -t get_outputs`), звук — PipeWire (`pw-dump`, `wpctl`).
  Выход HDMI в sway и выход звука HDMI в PipeWire связываются по имени монитора (EDID в sway и ELD в ALSA),
  а если имени нет — по порядку (первый HDMI-разъём ↔ первый выход звука HDMI).

  Что показывать картинку — список разъёмов в ~/.config/slimhub/outputs.json (его пишет только этот модуль).
  Настройки интерфейса (не гасить выходы без картинки, долгое «Меню», выходы для переключения) — settings.json.

Защита от потери картинки:
  1. последний выход с картинкой выключить нельзя (`set_picture` с пустым списком отказывает);
  2. смена в настройках требует подтверждения, иначе откат (лаунчер: `Rollback`);
  4. нет ни одного подключённого выхода с картинкой — картинка включается на первом (`ensure_picture`);
  5. ручной сброс: `slimhub-outputs reset`.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from slimhub import config
from slimhub.music import now as music_now, remote as music_remote

log = logging.getLogger(__name__)

BLANK_PREFIX = "slimhub-blank-"       # пустой рабочий стол выхода без картинки
MIRROR_APP_ID = "at.yrlf.wl_mirror"   # wl-mirror: копия картинки на втором выходе с картинкой
HOLD_MS = 650                         # долгое нажатие «Меню» (как долгое OK в «Фотографиях»)


# ---------------- запуск команд ----------------

def _run(cmd: list[str], timeout: float = 5) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return p.returncode, p.stdout if p.returncode == 0 else (p.stderr or p.stdout)


def sway_ok() -> bool:
    return bool(os.environ.get("SWAYSOCK")) and shutil.which("swaymsg") is not None


def swaymsg(cmd: str) -> tuple[int, str]:
    return _run(["swaymsg", cmd])


def sway_json(kind: str):
    rc, out = _run(["swaymsg", "-r", "-t", kind])
    if rc != 0:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def quote(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------------- изображение (sway) ----------------

def connector_label(name: str) -> tuple[str, str]:
    """Имя разъёма sway → (вид, подпись): HDMI-A-2 → (hdmi, «HDMI 2»), DP-1 → (dp, «DisplayPort 1»)."""
    m = re.match(r"^HDMI-[A-Z]-(\d+)$", name)
    if m:
        return "hdmi", "HDMI " + m.group(1)
    m = re.match(r"^DP-(\d+)$", name)
    if m:
        return "dp", "DisplayPort " + m.group(1)
    if name.startswith("eDP"):
        return "panel", name
    return "other", name


def parse_sway_outputs(data) -> list[dict]:
    """Ответ `swaymsg -t get_outputs` → выходы изображения в порядке разъёмов (HDMI-A-1, HDMI-A-2, DP-1 …)."""
    out = []
    for o in data or []:
        name = o.get("name")
        if not isinstance(name, str) or name.startswith("HEADLESS"):
            continue
        mode = o.get("current_mode") or {}
        kind, label = connector_label(name)
        model = (o.get("model") or "").strip()
        if model.lower() in ("unknown", "0x0000"):
            model = ""
        out.append({
            "name": name, "kind": kind, "label": label, "model": model, "make": (o.get("make") or "").strip(),
            "active": bool(o.get("active")), "power": o.get("power", o.get("dpms", True)) is not False,
            "width": mode.get("width"), "height": mode.get("height"),
            "refresh": round((mode.get("refresh") or 0) / 1000) or None,
            "workspace": (o.get("current_workspace") or ""),
        })

    def key(x):
        nums = [int(n) for n in re.findall(r"\d+", x["name"])]
        return ({"hdmi": 0, "dp": 1, "panel": 2}.get(x["kind"], 3), nums, x["name"])
    return sorted(out, key=key)


def absent_connectors(present: list[str], root: str = "/sys/class/drm") -> list[str]:
    """Разъёмы видеокарты, к которым ничего не подключено (sway их не показывает): card0-HDMI-A-2/status = disconnected."""
    out = set()
    for f in Path(root).glob("card*-*/status"):
        name = f.parent.name.partition("-")[2]
        try:
            status = f.read_text(encoding="ascii", errors="replace").strip()
        except OSError:
            continue
        if status == "disconnected" and name not in present and not name.startswith("Writeback"):
            out.add(name)
    return sorted(out)


def video_outputs() -> list[dict]:
    return parse_sway_outputs(sway_json("get_outputs")) if sway_ok() else []


# ---------------- звук (PipeWire) ----------------

# Профили карты ALSA с одним выходом: такой выход можно включить, даже если сейчас у карты другой профиль
CARD_PROFILES = {"output:analog-stereo": "analog", "output:iec958-stereo": "spdif"}


def _props(obj) -> dict:
    return ((obj.get("info") or {}).get("props") or {}) if isinstance(obj, dict) else {}


def parse_pw_dump(data) -> dict:
    """Вывод `pw-dump` → {sinks: [...], routes: [...], cards: [...], default: node.name | None}.

    sinks — узлы Audio/Sink: id, node (node.name), desc, device (id устройства), profile (device.profile.name),
            bt (адрес Bluetooth), kind: hdmi | bt | spdif | analog | other.
    routes — выходы HDMI карт ALSA (EnumRoute): device, index, name (hdmi-output-N), desc, available, monitor
            (имя монитора из ELD), profiles (индексы профилей с этим выходом), profile_names.
    cards — аналоговый и цифровой (S/PDIF) выходы карт, для которых сейчас нет узла (у карты включён другой профиль):
            node (имя узла, который появится), desc, kind, device, index (профиль), mapping, available.
    """
    sinks, routes, cards, default = [], [], [], None
    devices = {}
    for obj in data or []:
        if not isinstance(obj, dict):
            continue
        t = obj.get("type", "")
        p = _props(obj)
        # У объектов Metadata pw-dump кладёт свойства в верхний "props", а не в info.props (как у узлов и устройств)
        mname = (obj.get("props") or {}).get("metadata.name") or p.get("metadata.name")
        if t.endswith(":Metadata") and mname == "default":
            for m in obj.get("metadata") or []:
                if m.get("key") == "default.audio.sink":
                    v = m.get("value")
                    if isinstance(v, str):
                        try:
                            v = json.loads(v)
                        except ValueError:
                            v = {}
                    if isinstance(v, dict) and v.get("name"):
                        default = v["name"]
        elif t.endswith(":Node") and p.get("media.class") == "Audio/Sink":
            name = p.get("node.name") or ""
            prof = p.get("device.profile.name") or ""
            if p.get("api.bluez5.address") or name.startswith("bluez_"):
                kind = "bt"
            elif "hdmi" in prof or "hdmi" in name:
                kind = "hdmi"
            elif "iec958" in prof or "iec958" in name:
                kind = "spdif"
            elif "analog" in prof or "analog" in name:
                kind = "analog"
            else:
                kind = "other"
            sinks.append({"id": obj.get("id"), "node": name, "desc": p.get("node.description") or p.get("node.nick") or name,
                          "device": p.get("device.id"), "profile": prof, "bt": p.get("api.bluez5.address"), "kind": kind})
        elif t.endswith(":Device") and p.get("media.class") == "Audio/Device":
            devices[obj.get("id")] = obj
    for did, dev in devices.items():
        params = (dev.get("info") or {}).get("params") or {}
        dp = _props(dev)
        card = dp.get("device.name") or ""
        for pr in params.get("EnumProfile") or []:
            kind = CARD_PROFILES.get(pr.get("name")) if isinstance(pr, dict) else None
            if not kind or not card.startswith("alsa_card."):
                continue
            mapping = pr["name"].partition(":")[2]
            if any(s["device"] == did and mapping in s["profile"].split("+") for s in sinks):
                continue
            desc = re.sub(r"\s+Output$", "", pr.get("description") or mapping)
            cards.append({"node": f"alsa_output.{card[len('alsa_card.'):]}.{mapping}", "kind": kind, "device": did,
                          "desc": " ".join(x for x in (dp.get("device.description"), desc) if x),
                          "index": pr.get("index"), "mapping": mapping, "available": pr.get("available", "unknown")})
        profiles = {pr.get("index"): pr for pr in params.get("EnumProfile") or [] if isinstance(pr, dict)}
        for r in params.get("EnumRoute") or []:
            if not isinstance(r, dict) or r.get("direction") != "Output":
                continue
            rname = r.get("name") or ""
            if not rname.startswith("hdmi-output"):
                continue
            info = r.get("info") or []
            # info — плоский список: [число, ключ, значение, ключ, значение, …]
            kv = {}
            items = info[1:] if info and isinstance(info[0], int) else info
            for i in range(0, len(items) - 1, 2):
                if isinstance(items[i], str):
                    kv[items[i]] = items[i + 1]
            idx = [i for i in r.get("profiles") or [] if isinstance(i, int)]
            routes.append({
                "device": did, "index": r.get("index"), "name": rname, "desc": r.get("description") or rname,
                "available": r.get("available", "unknown"), "monitor": (kv.get("device.product.name") or "").strip(),
                "profiles": idx, "profile_names": [profiles[i].get("name", "") for i in idx if i in profiles],
                "profile_avail": {i: profiles[i].get("available", "unknown") for i in idx if i in profiles},
            })
    routes.sort(key=lambda r: (r["device"] or 0, [int(n) for n in re.findall(r"\d+", r["name"])] or [0]))
    return {"sinks": sinks, "routes": routes, "cards": cards, "default": default}


def audio_state() -> dict:
    empty = {"sinks": [], "routes": [], "cards": [], "default": None}
    if not shutil.which("pw-dump"):
        return empty
    rc, out = _run(["pw-dump"], timeout=6)
    try:
        return parse_pw_dump(json.loads(out)) if rc == 0 else empty
    except ValueError:
        return empty


def _route_mapping(route: dict) -> str:
    """hdmi-output-1 → hdmi-stereo-extra1 (имя части профиля ACP: output:hdmi-stereo-extra1)."""
    n = re.findall(r"\d+", route["name"])
    k = int(n[0]) if n else 0
    return "hdmi-stereo" if k == 0 else f"hdmi-stereo-extra{k}"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def match_hdmi(videos: list[dict], audio: dict) -> dict[str, dict]:
    """Разъём sway → выход звука HDMI {route, sink}. Сначала по имени монитора, затем по порядку."""
    routes = list(audio["routes"])
    sinks = [s for s in audio["sinks"] if s["kind"] == "hdmi"]
    vids = [v for v in videos if v["kind"] in ("hdmi", "dp")]
    res: dict[str, dict] = {}
    left = []
    for v in vids:
        model = _norm(v["model"])
        hit = None
        if model:
            hit = next((r for r in routes if r["monitor"] and (_norm(r["monitor"]) in model or model in _norm(r["monitor"]))), None)
        if hit:
            routes.remove(hit)
            res[v["name"]] = {"route": hit}
        else:
            left.append(v)
    # По порядку: выходы с монитором (ELD есть) — подключённым разъёмам по очереди
    rest = [r for r in routes if r["available"] != "no"] or routes
    for v, r in zip(left, rest):
        res[v["name"]] = {"route": r}
    if not audio["routes"]:      # нет данных о выходах карты: только узлы HDMI по порядку
        for v, s in zip(vids, sinks):
            res[v["name"]] = {"route": None, "sink": s}
        return res
    for name, m in res.items():
        r = m["route"]
        mp = _route_mapping(r)
        m["sink"] = next((s for s in sinks if s["device"] == r["device"] and s["profile"] in (mp, f"{mp}-output")), None) \
            or next((s for s in sinks if s["device"] == r["device"] and mp in s["profile"].split("+")), None)
    return res


# ---------------- сохранённая картинка ----------------

def state_path() -> Path:
    return config.config_dir() / "outputs.json"


def load_picture() -> list[str] | None:
    try:
        with open(state_path(), encoding="utf-8") as f:
            v = json.load(f).get("picture")
    except (OSError, ValueError, AttributeError):
        return None
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else None


def save_picture(names: list[str] | None) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"picture": names}, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, p)


def effective_picture(videos: list[dict], saved: list[str] | None) -> list[str]:
    """Какие подключённые выходы показывают картинку. Нет ни одного (защита 4) — первый подключённый."""
    names = [v["name"] for v in videos]
    # Выбор не сохранён или сохранённых выходов нет: остаёмся там, где картинка уже есть (активный выход с обычным
    # столом), а не прыгаем на новый выход, у которого разъём просто раньше по порядку.
    shown = [v["name"] for v in videos
             if v.get("active") and v.get("workspace") and not v["workspace"].startswith(BLANK_PREFIX)]
    fallback = shown[:1] or names[:1]
    if saved is None:
        return fallback
    pic = [n for n in names if n in saved]
    return pic or fallback


def settings() -> dict:
    return config.load_settings() or {}


# ---------------- список для интерфейса ----------------

def build_rows(videos: list[dict], audio: dict, picture: list[str], absent: list[str] = ()) -> list[dict]:
    """Строки «Найденные выходы»: выходы изображения (с их звуком HDMI), отдельные выходы звука и в конце
    неподключённые (absent: пустые видеоразъёмы и выходы карты, где система не видит штекера) — без переключателей.

    id: «out:<разъём>» или «sink:<node.name>»; audio — звук сейчас здесь; audioOk — звук можно включить;
    picture — None у выходов без изображения.
    """
    hdmi = match_hdmi(videos, audio)
    used = set()
    rows = []
    for v in videos:
        m = hdmi.get(v["name"]) or {}
        sink, route = m.get("sink"), m.get("route")
        if sink:
            used.add(sink["node"])
        audio_ok = bool(sink) or bool(route and route["available"] != "no" and route["profiles"])
        rows.append({
            "id": "out:" + v["name"], "kind": v["kind"], "label": v["label"] + (" · " + v["model"] if v["model"] else ""),
            "w": v["width"], "h": v["height"], "hz": v["refresh"], "picture": v["name"] in picture, "audio": bool(sink and sink["node"] == audio["default"]),
            "audioOk": audio_ok, "connector": v["name"],
        })
    for s in audio["sinks"]:
        if s["node"] in used:
            continue
        rows.append({"id": "sink:" + s["node"], "kind": s["kind"], "label": s["desc"], "picture": None,
                     "audio": s["node"] == audio["default"], "audioOk": True})
    off = [{"id": "out:" + n, "kind": connector_label(n)[0], "label": connector_label(n)[1]} for n in absent]
    for c in audio.get("cards") or []:
        row = {"id": "sink:" + c["node"], "kind": c["kind"], "label": c["desc"]}
        if c["available"] == "no":
            off.append(row)
        else:
            rows.append({**row, "picture": None, "audio": False, "audioOk": True})
    rows += [{**r, "picture": None, "audio": False, "audioOk": False, "absent": True} for r in off]
    return rows


def snapshot() -> dict:
    videos = video_outputs()
    audio = audio_state()
    picture = effective_picture(videos, load_picture())
    absent = absent_connectors([v["name"] for v in videos]) if sway_ok() else []
    rows = build_rows(videos, audio, picture, absent)
    return {"ok": True, "sway": sway_ok(), "rows": rows, "picture": picture,
            "main": next((r["label"] for r in rows if r.get("connector") == (picture[0] if picture else None)), "")}


# ---------------- звук: переключить ----------------

def set_audio(row_id: str) -> dict:
    """Сделать выход звуком по умолчанию. У HDMI, для которого в PipeWire нет узла (выбран другой профиль карты),
    сначала включается профиль карты с этим выходом."""
    if not shutil.which("wpctl"):
        return {"ok": False, "error": "wpctl"}
    audio = audio_state()
    if row_id.startswith("sink:"):
        node = row_id[5:]
        s = next((x for x in audio["sinks"] if x["node"] == node), None)
        if not s:       # узла нет: у карты включён другой профиль — включить нужный
            c = next((x for x in audio.get("cards") or [] if x["node"] == node), None)
            if not c:
                return {"ok": False, "error": "not_found"}
            rc, msg = _run(["wpctl", "set-profile", str(c["device"]), str(c["index"])])
            if rc != 0:
                return {"ok": False, "error": msg.strip()[:160]}
            for _ in range(15):        # узел появляется не сразу
                time.sleep(0.2)
                s = next((x for x in audio_state()["sinks"]
                          if x["device"] == c["device"] and c["mapping"] in x["profile"].split("+")), None)
                if s:
                    break
            if not s:
                return {"ok": False, "error": "no_sink"}
        _prepare_volume(s)
        rc, msg = _run(["wpctl", "set-default", str(s["id"])])
        return {"ok": rc == 0, **({} if rc == 0 else {"error": msg.strip()[:160]})}
    if not row_id.startswith("out:"):
        return {"ok": False, "error": "bad_id"}
    conn = row_id[4:]
    m = match_hdmi(video_outputs(), audio).get(conn)
    if not m:
        return {"ok": False, "error": "no_audio"}
    if not m.get("sink") and m.get("route"):
        r = m["route"]
        mp = _route_mapping(r)
        # Профиль только с этим выходом (output:hdmi-stereo-extra1), иначе любой доступный с ним
        cands = sorted(r["profiles"], key=lambda i: (
            r["profile_avail"].get(i) == "no",
            dict(zip(r["profiles"], r["profile_names"])).get(i, "") != f"output:{mp}"))
        if not cands:
            return {"ok": False, "error": "no_profile"}
        rc, msg = _run(["wpctl", "set-profile", str(r["device"]), str(cands[0])])
        if rc != 0:
            return {"ok": False, "error": msg.strip()[:160]}
        for _ in range(15):        # узел появляется не сразу
            time.sleep(0.2)
            audio = audio_state()
            m = match_hdmi(video_outputs(), audio).get(conn) or {}
            if m.get("sink"):
                break
    if not m.get("sink"):
        return {"ok": False, "error": "no_sink"}
    _prepare_volume(m["sink"])
    rc, msg = _run(["wpctl", "set-default", str(m["sink"]["id"])])
    return {"ok": rc == 0, **({} if rc == 0 else {"error": msg.strip()[:160]})}


def _prepare_volume(sink: dict) -> None:
    """Перед переключением звука на устройство — его запомненная громкость (не больше 60 %, новому 25 %), чтобы оно не
    прозвучало на громкости прежнего (slimhub/sinkvol.py)."""
    try:
        from slimhub import sinkvol
        if sink.get("node"):
            sinkvol.WATCHER.prepare(sink["node"], str(sink["id"]))
    except Exception:  # noqa: BLE001
        pass


def cycle_rows(rows: list[dict], cycle_ids) -> list[dict]:
    """Выходы для переключения (Настройки → Изображение и звук): выбранные пользователем, None — все, где можно включить звук."""
    ok = [r for r in rows if r["audioOk"]]
    if isinstance(cycle_ids, list) and cycle_ids:
        sel = [r for r in ok if r["id"] in cycle_ids]
        if sel:
            return sel
    return ok


# ---------------- картинка: применить ----------------

class Mirrors:
    """Копии картинки (wl-mirror) на втором и следующих выходах с картинкой."""
    procs: dict[str, subprocess.Popen] = {}

    @classmethod
    def sync(cls, main: str | None, extra: list[str]) -> None:
        for name in list(cls.procs):
            p = cls.procs[name]
            if name not in extra or p.poll() is not None:
                if p.poll() is None:
                    p.terminate()
                cls.procs.pop(name, None)
        if not main or not shutil.which("wl-mirror"):
            return
        for name in extra:
            if name not in cls.procs:
                try:
                    cls.procs[name] = subprocess.Popen(["wl-mirror", "--fullscreen-output", name, main],
                                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError as e:
                    log.warning("wl-mirror: %s", e)


def plan_commands(videos: list[dict], picture: list[str], workspaces, power: bool = True) -> list[str]:
    """Команды sway: все выходы включены; рабочие столы — на главном выходе с картинкой; на остальных — пустой стол.

    power — ещё и «разбудить» выходы (смена из настроек, сброс); при событиях sway о выходах экран не будится,
    иначе погашенный при простое экран сразу включился бы снова. Когда всё уже на местах, фокус не трогается
    (смена стола ставит фильм на паузу, system/slimhub-autopause)."""
    names = [v["name"] for v in videos]
    pic = [n for n in names if n in picture] or names[:1]
    if not pic:
        return []
    main = pic[0]
    cmds = [f"output {quote(v['name'])} enable" for v in videos if not v["active"]]
    if power:
        cmds += [f"output {quote(n)} power on" for n in names]
    moves = []
    focused = next((w["name"] for w in workspaces or [] if w.get("focused")), None)
    for w in workspaces or []:
        nm = w.get("name", "")
        if nm.startswith(BLANK_PREFIX) or w.get("output") == main:
            continue
        moves.append(f"workspace --no-auto-back-and-forth {quote(nm)}; move workspace to output {quote(main)}")
    for v in videos:
        if v["name"] != main and not (v.get("workspace") or "").startswith(BLANK_PREFIX):
            moves.append(f"focus output {quote(v['name'])}; workspace --no-auto-back-and-forth {quote(BLANK_PREFIX + v['name'])}")
    if moves:
        moves.append(f"workspace --no-auto-back-and-forth {quote(focused)}" if focused and not focused.startswith(BLANK_PREFIX)
                     else f"focus output {quote(main)}")
    return cmds + moves


def apply(picture: list[str] | None = None, power: bool = True) -> dict:
    """Применить картинку (по умолчанию — сохранённую) к выходам sway. Защита 4 — в effective_picture."""
    if not sway_ok():
        return {"ok": False, "error": "sway"}
    videos = video_outputs()
    saved = load_picture() if picture is None else picture
    pic = effective_picture(videos, saved)
    if picture is None and saved is None and pic:
        try:                # запомнить, где картинка, чтобы подключённое позже устройство её не забрало
            save_picture(pic)
        except OSError:
            log.warning("выходы: не удалось сохранить выбор картинки")
    for c in plan_commands(videos, pic, sway_json("get_workspaces"), power):
        rc, msg = swaymsg(c)
        if rc != 0:
            log.warning("swaymsg %s: %s", c, msg.strip()[:200])
    Mirrors.sync(pic[0] if pic else None, pic[1:])
    return {"ok": True, "picture": pic}


def set_picture(names: list[str]) -> dict:
    """Новый набор выходов с картинкой (из настроек). Пустой набор — отказ (защита 1)."""
    videos = video_outputs()
    known = [v["name"] for v in videos]
    names = [n for n in names if n in known] if known else list(names)
    if not names:
        return {"ok": False, "error": "last_picture"}
    old = load_picture() or []
    keep = [n for n in old if n not in known]      # отключённые сейчас разъёмы остаются в списке
    save_picture(names + keep)
    return apply(names)


def reset() -> dict:
    """Защита 5: картинка на первом подключённом выходе, звук по умолчанию (сохранённый выбор PipeWire сброшен)."""
    try:
        state_path().unlink()
    except OSError:
        pass
    res = apply(None)
    if shutil.which("wpctl"):
        rc, _ = _run(["wpctl", "clear-default"])
        if rc != 0:     # старый wpctl без clear-default: звук на выход с картинкой
            videos = video_outputs()
            if videos:
                set_audio("out:" + videos[0]["name"])
    return res


# ---------------- выключение экрана при простое ----------------

def idle_off() -> None:
    """swayidle: погасить экран. «Не гасить выходы без картинки» (по умолчанию) — гаснут только выходы с картинкой,
    иначе выход-ресивер потерял бы видеосигнал, а с ним и звук."""
    if not sway_ok():
        return
    if settings().get("keepScreenMusic") is True and (music_now.read() or {}).get("playing"):
        held_path().touch()         # лаунчер начнёт отсчёт заново, когда музыка замолчит (actions.IdleManager)
        return
    keep = settings().get("outKeepAwake", True) is not False
    videos = video_outputs()
    pic = effective_picture(videos, load_picture())
    for v in videos:
        if not keep or v["name"] in pic:
            swaymsg(f"output {quote(v['name'])} power off")


def held_path() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "slimhub-idle-held"


def idle_on_wake(wait: float = 0.4) -> None:
    """swayidle: нажали кнопку. Переключение трека и «Пуск/пауза» экран не включают: отметку о них пишут те, кто эти
    кнопки принимает (music/remote.py), и она появляется чуть позже самого нажатия — ждём её недолго. Следующее
    нажатие после такой кнопки ловит разовый swayidle."""
    if music_now.read() is not None:
        start = time.time()
        while time.time() - start < wait:
            if music_remote.key_at() >= start - 1.0:
                subprocess.Popen(["swayidle", "-w", "timeout", "1", "true", "resume", "slimhub-outputs idle-on; kill $PPID"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
                return
            time.sleep(0.05)
    idle_on()


def idle_on() -> None:
    if sway_ok():
        swaymsg("output * power on")
