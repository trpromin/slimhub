"""Команды пульта по расписанию (Настройки → Пульт и ввод → «Устройства» → команда → «Расписание»).

Лаунчер вызывает tick() каждые EVERY секунд. Выполняется только то, что назначено на текущую минуту: пропущенное
(сервер был выключен или спал) задним числом не выполняется — кнопка-переключатель сделала бы обратное.
Файл ir-schedule.json: {"last": "минута, уже обработанная"} — перезапуск лаунчера не повторяет команду.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime

from slimhub import config, devices as device_list, devpower, irblaster

log = logging.getLogger(__name__)
EVERY = 15
_lock = threading.Lock()


def _path():
    return config.config_dir() / "ir-schedule.json"


def due(now: datetime) -> list[tuple[str, str, dict]]:
    """[(устройство, команда, время)] на эту минуту."""
    listed = device_list.listed()
    return [(device, c["id"], t) for device, items in irblaster.commands().items() if device in listed
            for c in items for t in c["times"]
            if (t.get("h"), t.get("m")) == (now.hour, now.minute) and now.weekday() in (t.get("days") or [])]


def tick(now: datetime | None = None) -> None:
    now = now or datetime.now()
    if not _lock.acquire(blocking=False):
        return      # предыдущая минута ещё выполняется
    try:
        jobs = due(now)
        if not jobs:
            return
        minute = now.strftime("%Y-%m-%d %H:%M")
        last = config._read_json(_path())
        if isinstance(last, dict) and last.get("last") == minute:
            return
        config._write_json_atomic(_path(), {"last": minute})
        for device, cmd, t in jobs:
            if t.get("ifOn") and devpower.state(device) is not True:
                log.info("расписание %s: устройство не включено или статус неизвестен, пропуск", device)
                continue
            try:
                irblaster.command_send(device, cmd, t.get("on") is not False)
                log.info("расписание %s: команда отправлена", device)
            except irblaster.Error as e:
                log.info("расписание %s: %s %s", device, e.code, e)
    except Exception:  # noqa: BLE001
        log.exception("расписание команд")
    finally:
        _lock.release()
