# 7. Разработка

## Демо-режим

Откройте `slimhub/web/index.html` в любом браузере (Firefox, Chrome) — на ПК, без установки.
Если моста к Python нет, `bridge.js` включает демо-режим:

- данные условные (CPU и память «гуляют», контейнеры и погода — пример);
- настройки сохраняются в `localStorage` браузера;
- открытие ярлыка показывает экран-заглушку из прототипа;
- на вкладке «Система» есть кнопки «Проверить оповещения»: RAID деградирован, нет интернета, нет сети.

Так удобно менять вёрстку: правка → обновить страницу.

## Запуск из репозитория

На Ubuntu с установленными `python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0`:

```bash
cd slimhub
python3 -m slimhub --windowed --dev --debug
```

| Ключ | Действие |
|---|---|
| `--windowed` | Обычное окно вместо полноэкранного |
| `--dev` | Инструменты разработчика WebKit (правый клик → «Inspect Element»), вывод `console.log` в терминал |
| `--debug` | Подробный журнал Python |

Без sway (например, в GNOME) лаунчер работает, но не переключает рабочие столы: программы просто запускаются.

## Тесты

```bash
python3 -m unittest discover -s tests -v
```

Проверяется разбор `/proc/stat`, `/proc/meminfo`, маршрутов, `zpool status` (в норме и деградирован),
`/proc/mdstat`, ответа Docker, службы slimhub-vpn (все пять состояний, неверные запросы, клиент лаунчера), `.desktop`-файлов, дерева sway, чтение и запись настроек,
корректность `defaults.js` (если установлен Node.js).

## Как устроен интерфейс

- `app.js` — один компонент `App` (Preact). Методы повторяют логику прототипа: `openTile`, `addInstalled`,
  `addUrl`, `move`, `notify`, `closeSettings`, `toggleCt`, `sysVals` и т. д. Разметка — шаблоны `html\`…\``,
  стили инлайн, как в прототипе.
- `app.css` — классы прототипа (`.tile`, `.ctile`, `.pill`, `.sw`, `.btn`, …) без изменений.
- Сохраняемые ключи состояния — все ключи `SLIMHUB_DEFAULTS`. Любое их изменение через 0,4 с уходит в `saveSettings`.
- Навигация с пульта: `onKey` — карусель/список/сетка, верхние кнопки (`data-zone="top"`), кнопка контейнеров
  (`data-zone="bottom"`), открытые окна (`data-modal="top"`).

### Добавить настройку

1. Значение по умолчанию — в `defaults.js` (ключ автоматически станет сохраняемым).
2. Переключатель или кнопки — в `renderSettings` (`toggleRow`, `pills(mk(...))`).
3. Если нужен Python — новая команда `cmd_<имя>` в `app.py` и вызов `S.call('<имя>', {...})` в `app.js`,
   плюс обработчик в демо-режиме в `bridge.js`.

### Добавить перевод

1. Ключ и русский текст — в `slimhub/locales/ru.json`, переводы — в `en.json` и `de.json`.
   Каталоги плоские: `"weather.cloudy": "облачно"`.
2. В Python: `from slimhub import i18n`, затем `i18n.t("weather.cloudy")`.
   Подстановки — `i18n.t("weather.city_not_found", city=city)`, числа — `i18n.tn("ключ", n)`.
3. Неизвестный ключ возвращается как есть, а отсутствующий в выбранном языке — берётся из русского.

Язык выбирается в `config.json → language` (`ru`, `en`, `de`, `auto`) или переменной `SLIMHUB_LANG`.
Интерфейс (`app.js`) пока не использует переводы — это следующий шаг.

### Добавить источник данных

Функция в своём модуле (`stats.py`, `storage.py`…), вызов в `Collector.run` (`app.py`) с интервалом,
поле в событии `stats` и вывод в `sysVals()` (`app.js`). Демо-значение — в `bridge.js`.

## Проверка на сервере без телевизора

sway умеет работать без экрана:

```bash
WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 sway &
export SWAYSOCK=$(ls /run/user/$UID/sway-ipc.*.sock) WAYLAND_DISPLAY=wayland-1
slimhub &
grim screenshot.png       # снимок экрана (пакет grim)
```
