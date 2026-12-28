"""Пути, настройки интерфейса и системная конфигурация.

~/.config/slimhub/settings.json  — настройки из интерфейса (пишет лаунчер сам)
~/.config/slimhub/config.json    — системные параметры (правится вручную, создаётся при первом запуске)
~/.config/slimhub/wallpapers/    — свои картинки для фона
"""
from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

PKG_DIR = Path(__file__).resolve().parent
WEB_DIR = PKG_DIR / "web"


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "slimhub"


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "slimhub"


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "slimhub"


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "slimhub"


def wallpaper_dir() -> Path:
    return config_dir() / "wallpapers"


# Системные параметры по умолчанию. Любой ключ можно переопределить в config.json.
DEFAULT_CONFIG: dict = {
    # Язык сообщений ядра: en (по умолчанию) | ru | de | auto (по LANG/LC_ALL). Выбор в настройках лаунчера (settings.json) важнее; SLIMHUB_LANG важнее всего.
    "language": "en",
    "browser": {
        # Команда браузера. Для URL-ярлыков в режиме «вкладка» вызывается: <command> --new-tab <url>
        "command": "firefox",
        "workspace": 2,
    },
    "kiosk": {
        # Окно-киоск (slimhub.webapp) для веб-ярлыков: масштаб страниц (1.75 = 175 %, удобно читать с дивана)
        # и управление с пульта — стрелки переводят фокус между ссылками, кнопками и полями, OK нажимает.
        "zoom": 1.75,
        "remote": True,
    },
    "osk": {
        # Экранная клавиатура slimhub-osk. Режим (auto | always | off) — в настройках лаунчера.
        # Через сколько минут после набора на физической клавиатуре экранная снова появляется сама;
        # 0 — пока клавиатуру не отключат (или до перезапуска).
        "physical_timeout_min": 30,
        # Языки букв, по кнопке смены языка по порядку.
        "layouts": ["en"],
        # Размер клавиатуры: 1 — как в артефакте (около половины высоты экрана).
        "scale": 1.0,
    },
    "storage": {
        # auto — сначала ZFS, затем mdadm; zfs | mdadm | none
        "type": "auto",
        # Имя пула ZFS или устройство mdadm (md0). Пусто — первый найденный.
        "name": "",
        # Точка монтирования mdadm-массива для подсчёта занятого места. Пусто — из /proc/mounts.
        "mount": "",
    },
    "vpn": {
        # Служба slimhub-vpn (install-vpn.sh): состояние и подключение AdGuard VPN.
        "api": "http://127.0.0.1:7381",
        # Для диалога «?»: пользователь службы и команды входа в терминале.
        "service_user": "slimhub-vpn",
        "login_command": "sudo slimhub-vpn-cli login",
        "status_command": "sudo slimhub-vpn-cli status",
    },
    # Свои команды включения и выключения для голосового помощника (devpower.py), когда CEC, DDC/CI и сеть
    # не подходят: {"tv": {"on": ["команда", "аргумент"], "off": [...]}, "monitor": {...}, "receiver": {...}}.
    "devPower": {},
    "raid": {
        # Помощник мастера RAID (install.sh, system/raid): создание массива и замена диска.
        "helper": "/usr/local/sbin/slimhub-raid",
        # Куда подключается новый массив: общая папка медиатеки Runtipi.
        "mount": "/opt/runtipi/media",
    },
    "shares": {
        # Помощник сетевых папок (install.sh, system/shares): Samba, папки и пользователи.
        "helper": "/usr/local/sbin/slimhub-shares",
    },
    "files": {
        # Помощник USB-дисков и окна «Файлы» (install.sh, system/files).
        "helper": "/usr/local/sbin/slimhub-files",
    },
    "docker": {
        "socket": "/var/run/docker.sock",
    },
    "energy": {
        # Подсчёт потребления (power.py, Настройки → Состояние → «Энергопотребление»): усреднённая модель, ±15 %.
        # Остальные параметры (board_w, dimm_w, dimms, disk_w, psu_efficiency, scale, offset_w …) и их
        # значения по умолчанию — в power.DEFAULTS и docs/04-configuration.md.
        "enabled": True,
    },
    "runtipi": {
        # Ярлыки для приложений, установленных в Runtipi (появляются и исчезают сами).
        "tiles": True,
        # Каталог магазинов приложений: <repos>/<магазин>/apps/<приложение>/config.json и metadata/logo.jpg.
        "repos": "/opt/runtipi/repos",
        # Адрес, по которому лаунчер открывает приложение: http://<host>:<порт>.
        "host": "localhost",
    },
    "network": {
        # Узлы для проверки интернета (TCP-подключение).
        "check_hosts": ["1.1.1.1:443", "9.9.9.9:443", "8.8.8.8:443"],
    },
    "idle": {
        # Команды выключения/включения экрана для swayidle. slimhub-outputs idle-off гасит только выходы с картинкой,
        # если включено «Не гасить выходы без картинки» (Настройки → Изображение и звук): иначе ресивер потерял бы звук.
        "off": "slimhub-outputs idle-off",
        "on": "slimhub-outputs idle-on",
    },
    "power": {
        "reboot": "systemctl reboot",
        "poweroff": "systemctl poweroff",
        "relaunch_unit": "slimhub.service",
    },
    "intervals": {
        "stats": 3,
        "containers": 5,
        "vpn": 10,
        "wifi": 10,
        "bluetooth": 10,
        "raid": 20,
        "internet": 20,
    },
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_json(path: Path):
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.warning("Не удалось прочитать %s: %s", path, e)
        return None


def _write_json_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def load_config() -> dict:
    path = config_dir() / "config.json"
    user = _read_json(path)
    if user is None and not path.exists():
        try:
            _write_json_atomic(path, DEFAULT_CONFIG)
            log.info("Создан %s", path)
        except OSError as e:
            log.warning("Не удалось создать %s: %s", path, e)
    return _deep_merge(DEFAULT_CONFIG, user if isinstance(user, dict) else {})


def load_settings() -> dict | None:
    data = _read_json(config_dir() / "settings.json")
    return data if isinstance(data, dict) else None


def save_settings(settings: dict) -> None:
    if not isinstance(settings, dict):
        raise ValueError("settings должен быть объектом")
    _write_json_atomic(config_dir() / "settings.json", settings)


IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif"}


def list_wallpapers() -> list[dict]:
    """Свои картинки из ~/.config/slimhub/wallpapers для выбора фона."""
    from urllib.parse import quote

    d = wallpaper_dir()
    out = []
    if d.is_dir():
        for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
            if p.is_file() and p.suffix.lower() in IMAGE_EXT:
                out.append({"id": "file:" + p.name, "name": p.stem, "url": "slimhub://wallpaper/" + quote(p.name)})
    return out
