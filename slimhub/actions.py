"""Действия лаунчера: открыть ярлык на своём рабочем столе sway, питание, выключение экрана (swayidle)."""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import uuid

from slimhub import i18n

log = logging.getLogger(__name__)


# ---------------- sway ----------------

def sway_available() -> bool:
    return bool(os.environ.get("SWAYSOCK")) and shutil.which("swaymsg") is not None


def swaymsg(*args: str, timeout: float = 3.0) -> str | None:
    try:
        r = subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("swaymsg %s: %s", args, e)
        return None
    if r.returncode != 0:
        log.warning("swaymsg %s: %s", args, (r.stderr or r.stdout).strip())
        return None
    return r.stdout


def workspace_windows(tree: dict, num: int) -> int:
    """Число окон на рабочем столе с номером num в дереве `swaymsg -t get_tree`."""
    def count(node):
        n = 0
        for ch in (node.get("nodes") or []) + (node.get("floating_nodes") or []):
            if ch.get("type") in ("con", "floating_con") and (ch.get("pid") or ch.get("app_id") or ch.get("window")):
                n += 1
            n += count(ch)
        return n

    def walk(node):
        if node.get("type") == "workspace" and node.get("num") == num:
            return count(node)
        for ch in node.get("nodes") or []:
            r = walk(ch)
            if r is not None:
                return r
        return None

    return walk(tree) or 0


def has_windows(ws: int) -> bool:
    out = swaymsg("-t", "get_tree")
    if not out:
        return False
    try:
        return workspace_windows(json.loads(out), ws) > 0
    except ValueError:
        return False


def goto_workspace(ws: int) -> bool:
    if not sway_available():
        return False
    return swaymsg("workspace", "number", str(int(ws))) is not None


# ---------------- запуск ----------------

def spawn(argv: list[str]) -> None:
    """Запуск программы отдельно от лаунчера: при перезапуске лаунчера она продолжит работать.
    Через systemd-run --scope программа получает свой cgroup и не попадает под остановку службы."""
    rt = os.environ.get("XDG_RUNTIME_DIR") or ""
    if shutil.which("systemd-run") and rt and os.path.exists(os.path.join(rt, "systemd", "private")):
        unit = "slimhub-app-" + uuid.uuid4().hex[:8]
        cmd = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--unit", unit, "--", *argv]
    else:
        cmd = argv
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)


def find_chromium(kiosk: dict) -> str | None:
    """Первый найденный браузер на Chromium из config.json → kiosk.browsers."""
    for name in kiosk.get("browsers") or []:
        path = shutil.which(name) or (f"/snap/bin/{name}" if os.path.exists(f"/snap/bin/{name}") else None)
        if path:
            return path
    return None


# Экранная клавиатура (slimhub-osk) в Chromium: без этих флагов Chromium на Wayland не сообщает
# о полях ввода (text-input-v3), и клавиатура в киосках не появлялась бы. Добавляются сами, если их нет
# в kiosk.flags; выключить — "ime": false в разделе kiosk config.json.
CHROMIUM_IME_FLAGS = ("--enable-wayland-ime", "--wayland-text-input-version=3")


def kiosk_argv(tile: dict, target: str, kiosk: dict) -> list[str]:
    """Команда окна-киоска: Chromium/Chrome в режиме --app или встроенное окно WebKit.

    Режим --app: окно без вкладок, адресной строки и меню. Все окна-киоски работают в одном
    процессе браузера, повторный запуск открывает новое окно на текущем рабочем столе.
    sway разворачивает такие окна на весь экран (правило for_window в sway.conf).
    """
    engine = (kiosk.get("engine") or "auto").lower()
    browser = find_chromium(kiosk) if engine in ("auto", "chromium") else None
    if browser:
        flags = list(kiosk.get("flags") or [])
        if kiosk.get("ime", True):
            flags += [f for f in CHROMIUM_IME_FLAGS if f.split("=")[0] not in {x.split("=")[0] for x in flags}]
        return [browser, *flags, "--app=" + target]
    return [sys.executable, "-P", "-m", "slimhub.webapp", "--title", tile.get("name") or target, target]


def open_tile(tile: dict, browser: dict, kiosk: dict | None = None) -> dict:
    kind = tile.get("kind")
    target = (tile.get("target") or "").strip()
    if not target:
        return {"ok": False, "error": i18n.t("actions.no_target")}
    try:
        if kind == "url":
            if not target.startswith(("http://", "https://")):
                return {"ok": False, "error": i18n.t("actions.bad_url")}
            if tile.get("mode") == "app":  # киоск: своё окно без панелей на своём рабочем столе
                ws = int(tile.get("ws") or 0)
                # fresh: открыть новое окно, даже если на столе уже есть (например, терминал Cockpit).
                if ws and goto_workspace(ws) and has_windows(ws) and not tile.get("fresh"):
                    return {"ok": True, "switched": True}
                kiosk = kiosk or {}
                if (kiosk.get("engine") or "auto").lower() == "chromium" and not find_chromium(kiosk):
                    return {"ok": False, "error": i18n.t("actions.chromium_missing")}
                spawn(kiosk_argv(tile, target, kiosk))
                return {"ok": True}
            ws = int(browser.get("workspace") or 2)
            goto_workspace(ws)
            spawn([*shlex.split(browser.get("command") or "firefox"), "--new-tab", target])
            return {"ok": True}
        # программа
        argv = shlex.split(target)
        if not argv or not shutil.which(argv[0]):
            return {"ok": False, "error": i18n.t("actions.program_missing", name=argv[0] if argv else target)}
        ws = int(tile.get("ws") or 0)
        if ws and goto_workspace(ws) and has_windows(ws):
            return {"ok": True, "switched": True}
        spawn(argv)
        return {"ok": True}
    except ValueError as e:
        return {"ok": False, "error": i18n.t("actions.bad_command", error=str(e))}
    except OSError as e:
        return {"ok": False, "error": str(e)}


# ---------------- завершение ----------------

def app_windows(tree: dict, skip_app_ids: tuple[str, ...] = ()) -> list[dict]:
    """Окна программ в дереве `swaymsg -t get_tree` (кроме перечисленных app_id): [{id, app_id, name}]."""
    out: list[dict] = []

    def walk(node):
        if node.get("type") in ("con", "floating_con") and node.get("pid"):
            app_id = node.get("app_id") or (node.get("window_properties") or {}).get("class") or ""
            if app_id not in skip_app_ids:
                out.append({"id": node.get("id"), "app_id": app_id, "name": node.get("name") or ""})
        for ch in (node.get("nodes") or []) + (node.get("floating_nodes") or []):
            walk(ch)

    walk(tree)
    return out


def close_app_windows(skip_app_ids: tuple[str, ...], timeout: float = 4.0) -> dict:
    """Просит закрыть все окна программ (кроме лаунчера) и ждёт, пока они исчезнут.
    Так браузеры и плееры успевают сохранить сессию до выключения или перезагрузки сервера."""
    if not sway_available():
        return {"ok": True, "closed": 0, "left": 0}

    def current() -> list[dict]:
        out = swaymsg("-t", "get_tree")
        try:
            return app_windows(json.loads(out), skip_app_ids) if out else []
        except ValueError:
            return []

    first = current()
    for w in first:
        swaymsg(f"[con_id={int(w['id'])}] kill")
    deadline = time.monotonic() + timeout
    left = first
    while left and time.monotonic() < deadline:
        time.sleep(0.2)
        left = current()
    return {"ok": True, "closed": len(first) - len(left), "left": len(left)}


def restart_mark_path() -> str:
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "slimhub-restarted")


def mark_restart() -> None:
    """Метка «лаунчер перезапущен по запросу»: новая копия покажет это на экране приветствия."""
    try:
        with open(restart_mark_path(), "w"):
            pass
    except OSError as e:
        log.warning("не удалось записать метку перезапуска: %s", e)


def consume_restart(max_age: float = 60.0) -> bool:
    """True, если метка есть и свежая; метка при этом удаляется."""
    path = restart_mark_path()
    try:
        fresh = time.time() - os.path.getmtime(path) <= max_age
        os.unlink(path)
        return fresh
    except OSError:
        return False


# ---------------- питание ----------------

def power(action: str, cfg: dict) -> dict:
    if action == "relaunch":
        mark_restart()
        unit = cfg.get("relaunch_unit") or "slimhub.service"
        if os.environ.get("INVOCATION_ID") and shutil.which("systemctl"):
            # Запущены службой systemd: она нас и перезапустит.
            subprocess.Popen(["systemctl", "--user", "restart", unit], start_new_session=True)
        else:
            os.execv(sys.executable, [sys.executable, "-P", "-m", "slimhub", *sys.argv[1:]])
        return {"ok": True}
    if action not in ("reboot", "poweroff"):
        return {"ok": False, "error": i18n.t("actions.unknown_action")}
    try:
        r = subprocess.run(shlex.split(cfg[action]), capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "error": str(e)}
    if r.returncode != 0:
        msg = (r.stderr or r.stdout or "").strip().splitlines()
        return {"ok": False, "error": (msg[-1] if msg else i18n.t("actions.no_permission"))[:160]}
    return {"ok": True}


# ---------------- громкость ----------------

SINK = "@DEFAULT_AUDIO_SINK@"
VOLUME_STEP = "5%"


def parse_volume(text: str) -> dict | None:
    """Вывод `wpctl get-volume`: «Volume: 0.45» или «Volume: 0.45 [MUTED]» → {level: 45, muted: bool}."""
    m = re.search(r"Volume:\s*([0-9]*\.?[0-9]+)(\s*\[MUTED\])?", text or "")
    if not m:
        return None
    return {"level": int(round(float(m.group(1)) * 100)), "muted": bool(m.group(2))}


def volume(action: str) -> dict:
    """Кнопки громкости лаунчера (Настройки → Управление): up | down | mute | get. Через PipeWire (wpctl), как в sway.conf."""
    cmds = {
        "up": ["set-volume", "-l", "1.0", SINK, VOLUME_STEP + "+"],
        "down": ["set-volume", SINK, VOLUME_STEP + "-"],
        "mute": ["set-mute", SINK, "toggle"],
        "get": None,
    }
    if action not in cmds:
        return {"ok": False, "error": i18n.t("actions.unknown_action")}
    if not shutil.which("wpctl"):
        return {"ok": False, "error": i18n.t("actions.wpctl_missing")}
    try:
        if cmds[action]:
            subprocess.run(["wpctl", *cmds[action]], capture_output=True, text=True, timeout=3, stdin=subprocess.DEVNULL, check=True)
        r = subprocess.run(["wpctl", "get-volume", SINK], capture_output=True, text=True, timeout=3, stdin=subprocess.DEVNULL, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "error": str(e)[:160]}
    v = parse_volume(r.stdout)
    if v is None:
        return {"ok": False, "error": i18n.t("actions.volume_unknown")}
    return {"ok": True, **v}


# ---------------- выключение экрана ----------------

class IdleManager:
    """Держит один процесс swayidle с таймаутом выключения экрана из настроек.
    swayidle учитывает блокировки простоя от плееров и браузера — во время видео экран не гаснет."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.seconds = None

    def set(self, seconds: int) -> dict:
        seconds = int(seconds or 0)
        if seconds == self.seconds and (self.proc is None or self.proc.poll() is None):
            return {"ok": True}
        self.stop()
        self.seconds = seconds
        if seconds <= 0:
            return {"ok": True}
        if not shutil.which("swayidle") or not os.environ.get("WAYLAND_DISPLAY"):
            return {"ok": False, "error": i18n.t("actions.swayidle_unavailable")}
        cmd = ["swayidle", "-w", "timeout", str(seconds), self.cfg["off"], "resume", self.cfg["on"]]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True}

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
