"""AdGuard VPN CLI: статус, подключение, отключение. Команды задаются в config.json → vpn."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess


def _cmd(s: str) -> list[str]:
    return shlex.split(s)


def installed(cfg: dict) -> bool:
    c = _cmd(cfg.get("status", ""))
    if c and c[0] == "sudo":  # sudo -n adguardvpn-cli … → проверяем саму программу
        c = [x for x in c[1:] if not x.startswith("-")]
    return bool(c) and shutil.which(c[0]) is not None


_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def parse_status(text: str) -> bool:
    t = _ANSI.sub("", text or "").lower()
    if "disconnected" in t or "not connected" in t:
        return False
    return "connected to" in t or "vpn is connected" in t


def status(cfg: dict) -> dict:
    if not installed(cfg):
        return {"installed": False, "connected": False}
    try:
        r = subprocess.run(_cmd(cfg["status"]), capture_output=True, text=True, timeout=8,
                           env={**os.environ, "LC_ALL": "C", "NO_COLOR": "1"}, stdin=subprocess.DEVNULL)
        return {"installed": True, "connected": parse_status(r.stdout + r.stderr)}
    except (OSError, subprocess.SubprocessError):
        return {"installed": True, "connected": False}


def switch(cfg: dict, on: bool) -> dict:
    if not installed(cfg):
        return {"ok": False, "error": "AdGuard VPN CLI не установлен"}
    cmd = _cmd(cfg["connect"] if on else cfg["disconnect"])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                           env={**os.environ, "NO_COLOR": "1"}, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "команда не ответила за 60 с"}
    except OSError as e:
        return {"ok": False, "error": str(e)}
    if r.returncode != 0:
        msg = _ANSI.sub("", (r.stderr or r.stdout or "").strip()).splitlines()
        return {"ok": False, "error": (msg[-1] if msg else "код " + str(r.returncode))[:160]}
    return {"ok": True}
