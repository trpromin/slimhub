"""Голосовой поиск: кнопка микрофона на пульте → фраза → поиск в Фильмотеке, на YouTube или нужное окно настроек.

Всё распознаётся на сервере, звук никуда не отправляется и на диск не пишется.

  key.py       кнопка «Голосовой поиск» (Настройки → Пульт и ввод): привязка в sway
  remote.py    микрофон пульта Bluetooth: протокол ATVV через BlueZ, декодер ADPCM
  capture.py   запись с микрофона (parec) и конец фразы по тишине
  engine.py    распознавание: держит процесс worker.py в отдельном окружении Python
  worker.py    sherpa-onnx + модель Parakeet TDT v3 (25 языков), без импорта slimhub
  intent.py    фраза → команда по шаблонам (ru, en, de), нечёткое сравнение названий
  search.py    поиск в источниках Фильмотеки и на YouTube — отдельным процессом, его можно прервать
  service.py   порядок шагов и события для интерфейса (web/voice.js)
  update.py    установка и обновление компонентов: последняя версия разработчика, автопроверка, откат

Описание для пользователя — docs/18-voice.md.
"""
from __future__ import annotations

import logging
from pathlib import Path

from slimhub import config

SAMPLES = Path(__file__).resolve().parent / "samples"


def root() -> Path:
    """Компоненты голосового поиска (около 1,2 ГБ): ~/.local/share/slimhub/voice."""
    return config.data_dir() / "voice"


LOG_DAYS = 3


def setup_log() -> None:
    """Журнал голосового поиска ~/.local/state/slimhub/voice.log: нажатия кнопки, шаги, запись, ошибки (саму фразу
    не пишем). Файл меняется каждую ночь, хранятся LOG_DAYS последних — старые удаляются сами."""
    from logging.handlers import TimedRotatingFileHandler
    lg = logging.getLogger(__name__.rpartition(".")[0])
    if any(getattr(h, "_slimhub_voice", False) for h in lg.handlers):
        return
    try:
        config.state_dir().mkdir(parents=True, exist_ok=True)
        fh = TimedRotatingFileHandler(config.state_dir() / "voice.log", when="midnight", backupCount=LOG_DAYS, encoding="utf-8")
    except OSError:
        return
    fh._slimhub_voice = True
    fh.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(threadName)s %(levelname)s %(name)s: %(message)s", "%m-%d %H:%M:%S"))
    lg.addHandler(fh)
    lg.setLevel(logging.INFO)
