"""DIAG — диагностика отрисовки лаунчера на время разработки.

⚠ ВЫРЕЗАТЬ ПЕРЕД РЕЛИЗОМ. Всё, что относится к диагностике, помечено словом DIAG:  grep -rn DIAG
  Описание и список мест: docs/09-diagnostics.md

Что делает (только наблюдает, ничего не исправляет):
  · Timeline — журнал событий в ~/.local/state/slimhub/diag/timeline.log (JSON по строке): окно GTK (скрыто,
    активно, полноэкранное), WebKit (загрузка, падения), sway (окна, рабочие столы, выходы), ошибки из sway.log,
    события интерфейса (затемнение, панели, заставка, скачки времени, ошибки JS).
  · RenderProbe — раз в N секунд сравнивает яркость того, что WebKit считает страницей (снимок страницы), с тем,
    что реально на экране (grim). Если экран намного темнее страницы (два замера подряд), сохраняет «инцидент».
  · Инцидент — папка diag/incidents/<время>-<причина>/ со снимком экрана, снимком страницы, состоянием окна,
    DOM, деревом sway, хвостами журналов. Вручную: F9 в лаунчере или действие D-Bus diag-snapshot.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

ENV_KEYS = ("GSK_RENDERER", "GDK_BACKEND", "GDK_DEBUG", "LIBGL_ALWAYS_SOFTWARE", "WLR_RENDERER",
            "WLR_NO_HARDWARE_CURSORS", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE")


def diag_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "slimhub" / "diag"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def render_env() -> dict:
    env = {k: os.environ[k] for k in ENV_KEYS if k in os.environ}
    env.update({k: v for k, v in os.environ.items() if k.startswith("WEBKIT_")})
    return env


# ---------------- журнал событий ----------------

class Timeline:
    """JSON-строки с отметкой времени; файл ротируется по размеру (timeline.log, .1, .2 …)."""

    def __init__(self, path: Path, max_bytes: int = 2_000_000, keep: int = 3):
        self.path = Path(path)
        self.max_bytes = max_bytes
        self.keep = keep
        self.lock = threading.Lock()

    def event(self, kind: str, **data) -> None:
        line = json.dumps({"t": now_iso(), "kind": kind, **data}, ensure_ascii=False, default=str)
        with self.lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if self.path.exists() and self.path.stat().st_size + len(line) > self.max_bytes:
                    self._rotate()
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError as e:
                log.warning("DIAG timeline: %s", e)

    def _rotate(self) -> None:
        for i in range(self.keep - 1, 0, -1):
            src = self.path.with_name(f"{self.path.name}.{i}")
            if src.exists():
                os.replace(src, self.path.with_name(f"{self.path.name}.{i + 1}"))
        os.replace(self.path, self.path.with_name(self.path.name + ".1"))
        extra = self.path.with_name(f"{self.path.name}.{self.keep + 1}")
        if extra.exists():
            extra.unlink()

    def tail(self, n: int = 300) -> list[str]:
        with self.lock:
            try:
                return self.path.read_text(encoding="utf-8").splitlines()[-n:]
            except OSError:
                return []


# ---------------- изображения ----------------

def parse_ppm(data: bytes) -> tuple[int, int, bytes]:
    """Двоичный PPM (P6, 8 бит) → (ширина, высота, пиксели RGB). Комментарии в заголовке допускаются."""
    tokens: list[bytes] = []
    i = 0
    while len(tokens) < 4:
        while i < len(data) and data[i:i + 1].isspace():
            i += 1
        if data[i:i + 1] == b"#":
            i = data.index(b"\n", i) + 1
            continue
        j = i
        while j < len(data) and not data[j:j + 1].isspace():
            j += 1
        if j == i:
            raise ValueError("неполный заголовок PPM")
        tokens.append(data[i:j])
        i = j
    if tokens[0] != b"P6" or int(tokens[3]) != 255:
        raise ValueError("ожидается PPM P6 с глубиной 255")
    i += 1  # один пробельный символ после maxval
    w, h = int(tokens[1]), int(tokens[2])
    px = data[i:i + w * h * 3]
    if len(px) < w * h * 3:
        raise ValueError("данных меньше, чем в заголовке")
    return w, h, px


def mean_luma(px: bytes, w: int, h: int, stride: int, bpp: int, step: int = 4) -> float:
    """Средняя яркость (R+G+B)/3 по сетке с шагом step; px — строки по stride байт, bpp байт на пиксель."""
    s = n = 0
    for y in range(0, h, step):
        row = y * stride
        for x in range(0, w, step):
            o = row + x * bpp
            s += px[o] + px[o + 1] + px[o + 2]
            n += 1
    return s / (3 * n) if n else 0.0


def grim_luma(scale: float = 0.25, timeout: float = 6.0) -> float | None:
    """Яркость того, что сейчас на экране (снимок sway через grim, уменьшенный)."""
    if not shutil.which("grim"):
        return None
    try:
        r = subprocess.run(["grim", "-t", "ppm", "-s", str(scale), "-"], capture_output=True, timeout=timeout)
        if r.returncode != 0:
            return None
        w, h, px = parse_ppm(r.stdout)
        return mean_luma(px, w, h, w * 3, 3, step=2)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def texture_luma(tex) -> float | None:
    """Яркость Gdk.Texture (снимок страницы от WebKit)."""
    from gi.repository import Gdk
    try:
        dl = Gdk.TextureDownloader.new(tex)
        dl.set_format(Gdk.MemoryFormat.R8G8B8A8)
        data, stride = dl.download_bytes()
        return mean_luma(data.get_data(), tex.get_width(), tex.get_height(), stride, 4, step=8)
    except Exception as e:  # noqa: BLE001 — диагностика не должна ронять лаунчер
        log.warning("DIAG texture_luma: %s", e)
        return None


# ---------------- sway ----------------

def visible_windows(tree: dict) -> list[dict]:
    out: list[dict] = []

    def walk(n, ws=None):
        if n.get("type") == "workspace":
            ws = n.get("name")
        if n.get("pid") and n.get("visible"):
            out.append({"app_id": n.get("app_id") or (n.get("window_properties") or {}).get("class"),
                        "ws": ws, "fullscreen": n.get("fullscreen_mode"), "rect": n.get("rect")})
        for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []):
            walk(c, ws)

    walk(tree)
    return out


def launcher_alone_visible(tree: dict, app_id: str) -> bool:
    """На экране только лаунчер: тогда снимок экрана можно сравнивать со снимком страницы."""
    vis = visible_windows(tree)
    return bool(vis) and all(w["app_id"] == app_id for w in vis)


def swaymsg_json(*args: str, timeout: float = 4.0):
    try:
        r = subprocess.run(["swaymsg", "-r", *args], capture_output=True, text=True, timeout=timeout)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


SWAY_WINDOW_CHANGES = {"new", "close", "focus", "fullscreen_mode", "floating", "move", "urgent"}


def sway_event_summary(ev: dict) -> dict | None:
    """Короткая запись о событии sway или None, если событие шумное (смена заголовка и т. п.)."""
    if "container" in ev:
        if ev.get("change") not in SWAY_WINDOW_CHANGES:
            return None
        c = ev["container"] or {}
        return {"change": ev.get("change"), "app_id": c.get("app_id") or (c.get("window_properties") or {}).get("class"),
                "visible": c.get("visible"), "fullscreen": c.get("fullscreen_mode"), "rect": c.get("rect")}
    if "current" in ev:
        return {"change": ev.get("change"), "ws": (ev.get("current") or {}).get("name"),
                "old": (ev.get("old") or {}).get("name")}
    return {"change": ev.get("change"), "output": True}


class SwayWatcher(threading.Thread):
    """Подписка на события sway (окна, рабочие столы, выходы) → Timeline."""

    def __init__(self, timeline: Timeline):
        super().__init__(daemon=True, name="slimhub-diag-sway")
        self.timeline = timeline
        self.stop_ev = threading.Event()
        self.proc: subprocess.Popen | None = None

    def run(self) -> None:
        while not self.stop_ev.is_set():
            try:
                self.proc = subprocess.Popen(["swaymsg", "-r", "-m", "-t", "subscribe", '["window","workspace","output"]'],
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                for line in self.proc.stdout:
                    try:
                        s = sway_event_summary(json.loads(line))
                    except ValueError:
                        continue
                    if s:
                        self.timeline.event("sway", **s)
            except OSError as e:
                self.timeline.event("diag.error", where="sway-subscribe", error=str(e))
            self.stop_ev.wait(5)

    def stop(self) -> None:
        self.stop_ev.set()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def interesting_log_line(line: str) -> bool:
    return "[ERROR]" in line or "Page-flip" in line or "Atomic commit" in line


class LogTail(threading.Thread):
    """Новые строки ошибок из sway.log → Timeline (у sway.log своё относительное время, у нас — настоящее)."""

    def __init__(self, path: Path, timeline: Timeline, every: float = 2.0):
        super().__init__(daemon=True, name="slimhub-diag-swaylog")
        self.path = Path(path)
        self.timeline = timeline
        self.every = every
        self.stop_ev = threading.Event()

    def run(self) -> None:
        pos = self.path.stat().st_size if self.path.exists() else 0  # прошлое не переносим
        while not self.stop_ev.wait(self.every):
            try:
                size = self.path.stat().st_size
                if size < pos:  # новый сеанс sway перезаписал файл
                    pos = 0
                if size == pos:
                    continue
                with self.path.open("r", encoding="utf-8", errors="replace") as f:
                    f.seek(pos)
                    chunk = f.read()
                    pos = f.tell()
                for line in chunk.splitlines():
                    if interesting_log_line(line):
                        self.timeline.event("sway.log", line=line.strip()[:300])
            except OSError:
                continue

    def stop(self) -> None:
        self.stop_ev.set()


# ---------------- инциденты ----------------

class Incidents:
    def __init__(self, root: Path, keep: int = 30):
        self.root = Path(root)
        self.keep = keep

    def new(self, reason: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in reason)[:24] or "x"
        now = datetime.now()
        base = now.strftime("%Y%m%d-%H%M%S-") + f"{now.microsecond // 1000:03d}-" + safe
        d, n = self.root / base, 1
        while d.exists():
            n += 1
            d = self.root / f"{base}-{n}"
        d.mkdir(parents=True)
        self.prune(keep_also=d)
        return d

    def prune(self, keep_also: Path | None = None) -> None:
        """Оставить keep самых новых папок (по времени создания; только что созданная не удаляется никогда)."""
        dirs = sorted((p for p in self.root.iterdir() if p.is_dir()), key=lambda p: (p.stat().st_mtime_ns, p.name))
        extra = len(dirs) - self.keep
        for p in dirs:
            if extra <= 0:
                break
            if p != keep_also:
                shutil.rmtree(p, ignore_errors=True)
                extra -= 1

    def resolve(self, name: str) -> Path | None:
        """Папка инцидента по имени (только внутри root: имя приходит из JS)."""
        name = str(name)
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            return None
        p = self.root / name
        return p if p.is_dir() else None


def _write(path: Path, text: str) -> None:
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as e:
        log.warning("DIAG %s: %s", path.name, e)


def _cmd(args: list[str], timeout: float = 10.0) -> str:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.stdout + (("\n[stderr]\n" + r.stderr) if r.stderr.strip() else "")
    except (OSError, subprocess.SubprocessError) as e:
        return f"[не выполнено: {e}]"


def collect_system(d: Path, timeline: Timeline, sway_log: Path) -> None:
    """Всё, что можно собрать без GTK: дерево и выходы sway, журналы, процессы, окружение."""
    _write(d / "sway-tree.json", json.dumps(swaymsg_json("-t", "get_tree"), ensure_ascii=False, indent=1))
    _write(d / "sway-outputs.json", json.dumps(swaymsg_json("-t", "get_outputs"), ensure_ascii=False, indent=1))
    _write(d / "sway-version.json", json.dumps(swaymsg_json("-t", "get_version"), ensure_ascii=False))
    try:
        lines = sway_log.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
    except OSError:
        lines = []
    _write(d / "sway-log-tail.txt", "\n".join(lines))
    _write(d / "timeline-tail.log", "\n".join(timeline.tail(400)))
    _write(d / "journal-launcher.txt", _cmd(["journalctl", "--user", "-u", "slimhub", "-n", "300", "--no-pager"]))
    _write(d / "journal-kernel.txt", _cmd(["journalctl", "-k", "--since", "-60min", "--no-pager"]))
    _write(d / "processes.txt", _cmd(["ps", "-eo", "pid,ppid,etime,pcpu,rss,stat,args", "--sort=-pcpu"]))
    _write(d / "env.json", json.dumps(render_env(), ensure_ascii=False, indent=1))


# ---------------- проба отрисовки ----------------

class RenderProbe:
    """Сравнивает снимок страницы (WebKit) со снимком экрана (grim). Ничего не исправляет, только фиксирует.

    Отношение экран/страница около 1 — норма. Если меньше dark_ratio два замера подряд (через 2 с, чтобы не путать
    с плавными переходами), начинается эпизод «тёмный экран»: сохраняется инцидент, в журнал — dark_start; когда
    отношение вернётся, dark_end с длительностью. Замер делается, только когда на экране один лаунчер.
    """

    def __init__(self, app, session: "Session", interval: int, dark_ratio: float):
        self.app = app
        self.s = session
        self.interval = max(5, int(interval))
        self.dark_ratio = float(dark_ratio)
        self.busy = False
        self.dark_since: float | None = None
        self.last_sample_log = 0.0

    def start(self) -> None:
        from gi.repository import GLib
        GLib.timeout_add_seconds(self.interval, self._tick)

    def _tick(self) -> bool:
        if not self.busy and self.app.ready and self.app.view is not None:
            self.measure()
        return True

    def measure(self, manual: str | None = None, confirm: bool = False) -> None:
        from gi.repository import WebKit
        self.busy = True
        try:
            self.app.view.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE, None,
                                       self._on_snapshot, (manual, confirm))
        except Exception as e:  # noqa: BLE001
            self.busy = False
            self.s.timeline.event("diag.error", where="get_snapshot", error=str(e))

    def _on_snapshot(self, view, res, ud) -> None:
        try:
            tex = view.get_snapshot_finish(res)
        except Exception as e:  # noqa: BLE001
            self.busy = False
            self.s.timeline.event("diag.error", where="get_snapshot_finish", error=str(e))
            return
        page = texture_luma(tex)
        self.app.pool.submit(self._screen_side, tex, page, ud)

    def _screen_side(self, tex, page, ud) -> None:
        from slimhub import APP_ID
        manual, confirm = ud
        again = False
        try:
            tree = swaymsg_json("-t", "get_tree") or {}
            alone = launcher_alone_visible(tree, APP_ID)
            if not alone and not manual:
                return
            screen = grim_luma()
            ratio = (screen / page) if (screen is not None and page and page >= 3) else None
            now = time.monotonic()
            if now - self.last_sample_log >= 300:
                self.last_sample_log = now
                self.s.timeline.event("probe.sample", page=_r(page), screen=_r(screen), ratio=_r(ratio, 3))
            if manual:
                self.s.incident(manual, tex=tex, page=page, screen=screen, ratio=ratio)
                return
            dark = ratio is not None and ratio < self.dark_ratio
            if dark and self.dark_since is None:
                if not confirm:
                    again = True
                    return
                self.dark_since = now
                self.s.timeline.event("probe.dark_start", page=_r(page), screen=_r(screen), ratio=_r(ratio, 3))
                log.warning("DIAG экран темнее страницы: экран %.1f, страница %.1f, отношение %.3f", screen, page, ratio)
                self.s.incident("dark", tex=tex, page=page, screen=screen, ratio=ratio)
            elif not dark and self.dark_since is not None and ratio is not None:
                dur = now - self.dark_since
                self.dark_since = None
                self.s.timeline.event("probe.dark_end", seconds=round(dur, 1), ratio=_r(ratio, 3))
                log.warning("DIAG тёмный экран прошёл сам через %.0f с", dur)
        except Exception as e:  # noqa: BLE001
            self.s.timeline.event("diag.error", where="probe", error=str(e))
        finally:
            from gi.repository import GLib
            if again:
                GLib.timeout_add(2000, lambda: (self.measure(confirm=True), False)[1])
            else:
                self.busy = False


def _r(x, nd=1):
    return None if x is None else round(x, nd)


# ---------------- сеанс диагностики ----------------

class Session:
    """Собирает всё вместе. Создаётся в app.py, если config.json → diag.enabled."""

    def __init__(self, cfg: dict, sway_log: Path):
        root = diag_dir()
        self.timeline = Timeline(root / "timeline.log")
        self.incidents = Incidents(root / "incidents", keep=int(cfg.get("keep_incidents", 30)))
        self.cfg = cfg
        self.sway_log = Path(sway_log)
        self.watchers: list = []
        self.probe: RenderProbe | None = None
        self.app = None

    def event(self, kind: str, **data) -> None:
        self.timeline.event(kind, **data)

    def attach(self, app, win, view) -> None:
        """До win.present(): сигналы окна и WebKit, фоновые наблюдатели, проба."""
        from gi.repository import GLib, Gtk, WebKit
        self.app = app
        ev = self.event
        ev("start", pid=os.getpid(), env=render_env(),
           gtk=f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}",
           webkit=f"{WebKit.get_major_version()}.{WebKit.get_minor_version()}.{WebKit.get_micro_version()}")
        win.connect("realize", lambda w: ev("gtk.realize", renderer=type(w.get_renderer()).__name__ if w.get_renderer() else None))
        win.connect("map", lambda w: ev("gtk.map"))
        win.connect("unmap", lambda w: ev("gtk.unmap"))
        for prop in ("suspended", "is-active", "fullscreened", "maximized", "visible"):
            try:
                win.connect("notify::" + prop, lambda w, p: ev("gtk.window", prop=p.name, value=w.get_property(p.name)))
            except TypeError:
                pass  # свойства нет в этой версии GTK
        view.connect("notify::is-loading", lambda v, p: ev("webkit.loading", value=v.is_loading()))
        # Размер страницы: GTK4 не даёт сигнала изменения размера, раз в секунду сверяем.
        last = {"wh": None}

        def size_watch():
            wh = (view.get_width(), view.get_height())
            if wh != last["wh"]:
                last["wh"] = wh
                ev("gtk.view_size", w=wh[0], h=wh[1], scale=view.get_scale_factor())
            return True
        GLib.timeout_add_seconds(1, size_watch)

        if shutil.which("swaymsg") and os.environ.get("SWAYSOCK"):
            self.watchers.append(SwayWatcher(self.timeline))
        self.watchers.append(LogTail(self.sway_log, self.timeline))
        for w in self.watchers:
            w.start()
        if shutil.which("grim"):
            self.probe = RenderProbe(app, self, self.cfg.get("probe_interval", 15), self.cfg.get("dark_ratio", 0.35))
            self.probe.start()
        else:
            ev("diag.error", where="probe", error="нет grim: сравнение экрана со страницей выключено")

    def stop(self) -> None:
        for w in self.watchers:
            w.stop()
        self.event("stop")

    def snapshot(self, reason: str = "manual") -> None:
        """Ручной инцидент (F9, D-Bus diag-snapshot): с замером, даже если на экране не только лаунчер."""
        if self.probe and self.app and self.app.view is not None:
            self.probe.measure(manual=reason)
        else:
            self.app.pool.submit(self.incident, reason)

    def incident(self, reason: str, tex=None, page=None, screen=None, ratio=None) -> None:
        """Вызывается из рабочего потока: файлы пишет сам, GTK-часть (снимок страницы, окно, DOM) — в главном."""
        from gi.repository import GLib
        d = self.incidents.new(reason)
        if shutil.which("grim"):
            _cmd(["grim", str(d / "screen.png")])
        info = {"reason": reason, "time": now_iso(), "page_luma": _r(page), "screen_luma": _r(screen),
                "ratio": _r(ratio, 3), "dark_ratio": self.cfg.get("dark_ratio", 0.35)}
        _write(d / "info.json", json.dumps(info, ensure_ascii=False, indent=1))

        def gtk_side():
            app = self.app
            try:
                if tex is not None:
                    tex.save_to_png(str(d / "page.png"))
                if app is not None:
                    _write(d / "gtk.json", json.dumps(app.gtk_state(), ensure_ascii=False, indent=1))
                    app.dump_debug(incident=d.name)
            except Exception as e:  # noqa: BLE001
                self.event("diag.error", where="incident-gtk", error=str(e))
            return False
        GLib.idle_add(gtk_side)
        collect_system(d, self.timeline, self.sway_log)
        self.event("incident", dir=d.name, **info)
        log.warning("DIAG инцидент «%s» сохранён: %s", reason, d)

    def ui_dump(self, incident: str | None, text: str) -> bool:
        """Снимок интерфейса (JSON от window.slimhubDebug) в папку инцидента."""
        d = self.incidents.resolve(incident) if incident else None
        if d is None:
            return False
        _write(d / "ui.json", text)
        return True
