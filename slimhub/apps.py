"""Установленные программы из .desktop-файлов (apt, flatpak, snap, локальные)."""
from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from slimhub import i18n


def app_dirs() -> list[Path]:
    home = Path.home()
    data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    dirs = [data_home / "applications"]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d:
            dirs.append(Path(d) / "applications")
    dirs += [
        Path("/var/lib/flatpak/exports/share/applications"),
        home / ".local/share/flatpak/exports/share/applications",
        Path("/var/lib/snapd/desktop/applications"),
    ]
    seen, out = set(), []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            out.append(d)
    return out


def parse_desktop(text: str, lang: str | None = None) -> dict | None:
    lang = i18n.normalize(lang) or i18n.get_language()
    entry: dict[str, str] = {}
    in_main = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            in_main = line == "[Desktop Entry]"
            continue
        if in_main and "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            entry.setdefault(k.strip(), v.strip())
    if entry.get("Type") != "Application":
        return None
    if entry.get("NoDisplay", "").lower() == "true" or entry.get("Hidden", "").lower() == "true":
        return None
    if entry.get("Terminal", "").lower() == "true":
        return None
    name = entry.get(f"Name[{lang}]") or entry.get("Name")
    exe = entry.get("Exec")
    if not name or not exe:
        return None
    cmd = clean_exec(exe)
    if not cmd:
        return None
    cats = entry.get("Categories", "")
    try:
        first = shlex.split(cmd)
    except ValueError:
        first = cmd.split()
    binary = os.path.basename(first[0]) if first else ""
    if binary == "flatpak" and len(first) > 2:
        sub = first[-1]  # flatpak run … org.app.Id
    elif binary == "env" and len(first) > 1:
        sub = os.path.basename(next((a for a in first[1:] if "=" not in a), first[-1]))
    else:
        sub = binary
    return {"name": name, "sub": sub, "icon": icon_for(cats, binary), "target": cmd}


def clean_exec(exe: str) -> str:
    """Убирает коды полей %f %U и т. п. из строки Exec."""
    s = re.sub(r"%[fFuUdDnNickvm]", "", exe).replace("%%", "%")
    s = re.sub(r"\s+@@[uU]?\s*@@", " ", s)  # flatpak file forwarding
    s = s.replace("@@u", "").replace("@@", "")
    return re.sub(r"\s+", " ", s).strip()


def icon_for(categories: str, binary: str) -> str:
    c = categories.split(";")
    if "TerminalEmulator" in c:
        return "term"
    if "WebBrowser" in c:
        return "globe"
    if "Video" in c or "AudioVideo" in c or "Player" in c:
        return "film"
    if "Photography" in c or "Graphics" in c or "Viewer" in c:
        return "photo"
    if "System" in c or "Monitor" in c:
        return "server"
    return "apps"


def installed_apps() -> list[dict]:
    seen_ids: set[str] = set()
    by_name: dict[str, dict] = {}
    for d in app_dirs():
        try:
            files = sorted(d.glob("*.desktop"))
        except OSError:
            continue
        for f in files:
            if f.name in seen_ids:  # первый найденный файл с этим id важнее (XDG)
                continue
            seen_ids.add(f.name)
            try:
                app = parse_desktop(f.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if app and app["name"].lower() not in by_name:
                by_name[app["name"].lower()] = app
    return sorted(by_name.values(), key=lambda a: a["name"].lower())
