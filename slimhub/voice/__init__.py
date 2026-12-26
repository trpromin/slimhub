"""Голосовой поиск: кнопка микрофона на пульте → фраза → поиск в Фильмотеке, на YouTube или нужное окно настроек.

Всё распознаётся на сервере, звук никуда не отправляется и на диск не пишется.

  key.py       кнопка «Голосовой поиск» (Настройки → Кнопки): привязка в sway
  remote.py    микрофон пульта Bluetooth: демон ATVVoice (D-Bus org.atvvoice.*)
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

from pathlib import Path

from slimhub import config

SAMPLES = Path(__file__).resolve().parent / "samples"


def root() -> Path:
    """Компоненты голосового поиска (около 1,2 ГБ): ~/.local/share/slimhub/voice."""
    return config.data_dir() / "voice"
