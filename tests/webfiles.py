"""Файлы интерфейса лаунчера, разделённые на части: тесты берут их так же, как web/index.html."""
import json
import re
import subprocess
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "slimhub" / "web"


def scripts() -> list[str]:
    """Все подключаемые скрипты в порядке index.html."""
    return re.findall(r'<script src="([^"]+)"', (WEB / "index.html").read_text(encoding="utf-8"))


def dictionary_files() -> list[Path]:
    return [WEB / s for s in scripts() if s == "i18n.js" or s.startswith("lang/")]


def app_files() -> list[Path]:
    """Компонент лаунчера: app.js и его части в app/."""
    return [WEB / s for s in scripts() if s == "app.js" or s.startswith("app/")]


def read(files) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def dictionaries() -> dict:
    code = ("global.window={};global.document={documentElement:{}};%s.forEach(f => require(f));"
            "console.log(JSON.stringify(window.SlimhubI18n.dict))" % json.dumps([str(p) for p in dictionary_files()]))
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
