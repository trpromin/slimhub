# 4. Настройка

## Файлы

| Файл | Кто пишет | Что в нём |
|---|---|---|
| `~/.config/slimhub/settings.json` | Лаунчер | Всё, что меняется в интерфейсе: ярлыки, тема, фон, затемнение, город… |
| `~/.config/slimhub/config.json` | Вы | Системные параметры: браузер, хранилище, адрес службы VPN, сокет Docker. Создаётся при первом запуске |
| `~/.config/slimhub/wallpapers/` | Вы | Свои картинки для фона |
| `/opt/slimhub/slimhub/web/defaults.js` | Репозиторий | Заводские настройки и ярлыки |
| `/etc/slimhub/sway.conf` | Репозиторий | Конфигурация sway для ТВ |
| `~/.config/sway/config` | Вы / установщик | `include /etc/slimhub/sway.conf` и ваши добавления |
| `~/.config/slimhub/cinema.json` | Фильмотека | Источники: тип, название, адрес, токены Quick Connect, текущий и стартовый источник (права 600). Удалить — настроить источники и войти заново ([Фильмотека](11-cinema.md)) |
| `~/.config/slimhub/providers/` | Фильмотека | Модули дополнительных типов источников ([Модули источников](11-cinema.md#модули-источников)) |
| `~/.cache/slimhub/cinema/img/` | Фильмотека | Кэш постеров и фото актёров (до 400 МБ), можно удалить |
| `~/.local/state/slimhub/cinema.log` | Фильмотека | Журнал (до 2 × 1 МБ) |
| `~/.config/slimhub/music.json` | Музыка | Подключённые сервисы и профили: сервис, имя, ключ доступа (права 600). Удалить — войти заново ([Музыка](18-music.md)) |
| `~/.config/slimhub/music-providers/` | Вы | Модули других музыкальных сервисов ([Музыка](18-music.md#другие-сервисы)) |
| `~/.local/state/slimhub/usage.json` | Лаунчер | Частота и давность запусков ярлыков для «Улучшения быстродействия». Можно удалить — история начнётся заново |
| `$XDG_RUNTIME_DIR/slimhub-preload/*.pid` | Скрытые окна | Пока окно, приготовленное заранее, не показано; исчезают сами |
| `~/.config/slimhub/outputs.json` | Лаунчер, `slimhub-outputs` | Выходы с картинкой: `{"picture": ["HDMI-A-1"]}`. Удалить — картинка на первом выходе |
| `~/.config/slimhub/sway-menu.conf` | Лаунчер | Привязки sway для долгого «Меню» (Настройки → Изображение и звук); подключается из `/etc/slimhub/sway.conf` |
| `~/.config/slimhub/sway-voice.conf` | Лаунчер | Привязка sway для кнопки «Голосовой поиск» (Настройки → Пульт и ввод) |
| `~/.local/share/slimhub/voice/` | `slimhub-voice` | Компоненты голосового поиска и их версии ([Голосовой поиск](18-voice.md)) |

После ручной правки `config.json` или добавления обоев перезапустите лаунчер:
кнопка питания → «Перезапустить лаунчер» или `systemctl --user restart slimhub`.

## config.json

Указывайте только то, что хотите изменить: остальное берётся из значений по умолчанию.

```json
{
  "language": "en",
  "browser": {
    "command": "firefox",
    "workspace": 2
  },
  "kiosk": {
    "zoom": 1.75,
    "remote": true
  },
  "osk": {
    "physical_timeout_min": 30,
    "layouts": ["en"],
    "scale": 1.0
  },
  "storage": {
    "type": "auto",
    "name": "",
    "mount": ""
  },
  "vpn": {
    "api": "http://127.0.0.1:7381",
    "service_user": "slimhub-vpn",
    "login_command": "sudo slimhub-vpn-cli login",
    "status_command": "sudo slimhub-vpn-cli status"
  },
  "docker": { "socket": "/var/run/docker.sock" },
  "network": { "check_hosts": ["1.1.1.1:443", "9.9.9.9:443", "8.8.8.8:443"] },
  "idle": {
    "off": "slimhub-outputs idle-off",
    "on": "slimhub-outputs idle-on"
  },
  "power": {
    "reboot": "systemctl reboot",
    "poweroff": "systemctl poweroff",
    "relaunch_unit": "slimhub.service"
  },
  "intervals": { "stats": 3, "containers": 5, "vpn": 10, "internet": 20 }
}
```

| Ключ | Значение |
|---|---|
| `language` | Язык по умолчанию: `en`, `ru`, `de`; `auto` — по `LANG` / `LC_ALL`. Выбор в Настройки → Система → «Язык интерфейса» (`language` в `settings.json`) важнее этого ключа, а переменная `SLIMHUB_LANG` важнее всего |
| `browser.command` | Браузер для URL-ярлыков «вкладка». Вызывается как `<command> --new-tab <url>` |
| `browser.workspace` | Рабочий стол браузера. Если меняете, поправьте и `assign [app_id="^firefox$"]` в sway |
| `kiosk.zoom` | Масштаб страниц в окне-киоске: `1.75` = 175 %, от `0.5` до `3` |
| `kiosk.remote` | `true` — управление с пульта в киоске: стрелки по ссылкам и кнопкам, OK нажимает, обводка выбранного |
| `osk.physical_timeout_min` | Через сколько минут после набора на физической клавиатуре экранная снова появляется сама. `0` — пока клавиатуру не отключат |
| `osk.layouts` | Языки букв экранной клавиатуры (`ru`, `en`, `de`), по умолчанию только `en`. Запасное значение: если в Настройки → Пульт и ввод → «Экранная клавиатура» выбор ещё не сделан, берётся оно |
| `osk.scale` | Размер экранной клавиатуры, от `0.5` до `2`. `1` — около половины высоты экрана |
| `storage.type` | `auto` (сначала ZFS, затем mdadm), `zfs`, `mdadm`, `none` |
| `storage.name` | Имя пула ZFS (`tank`) или массива mdadm (`md0`). Пусто — первый найденный |
| `storage.mount` | Точка монтирования mdadm-массива для подсчёта места. Пусто — из `/proc/mounts` |
| `vpn.api` | Адрес службы `slimhub-vpn`. Менять, только если `install-vpn.sh` запускался с `--port` |
| `vpn.service_user`, `vpn.login_command`, `vpn.status_command` | Что показывает диалог «?» |
| `docker.socket` | Путь к сокету Docker (для rootless Docker: `/run/user/1000/docker.sock`) |
| `energy.enabled` | `false` — не считать и не показывать потребление  |
| `energy.board_w` | Материнская плата, Вт: `[простой, максимум]`, растёт с загрузкой процессора. По умолчанию `[3.0, 5.0]`; число — постоянная мощность |
| `energy.dimm_w` | Одна планка памяти по типу, Вт: `[простой, максимум]`. По умолчанию `DDR3` `[1.2, 2.5]`, `DDR4` `[1.0, 2.5]`, `DDR5` `[1.5, 3.5]`, `default` `[1.0, 2.5]` (тип не определился) |
| `energy.dimms`, `energy.dimm_type` | Задать число планок и тип вручную (`4`, `"DDR5"`). По умолчанию `null`: определяются сами |
| `energy.dimms_fallback` | Сколько планок считать, если определить не удалось (по умолчанию 2) |
| `energy.dmi_helper` | Помощник, который читает список планок (`/usr/local/sbin/slimhub-dmi`) |
| `energy.cpu_idle_w`, `energy.cpu_max_w` | Процессор без нагрузки (2,5 Вт) и под полной. Нужны только без датчика RAPL. `cpu_max_w` по умолчанию `null`: предел PL1 из RAPL, а если его нет, 45 Вт |
| `energy.disk_w` | Мощность одного диска по типу, Вт: `[простой, работа, сон]`. По умолчанию `hdd25` — 0,6 / 1,7 / 0,2, `hdd35` — 4,5 / 7,0 / 0,8, `ssd` — 0,3 / 2,0 / 0,3, `nvme` — 0,5 / 3,5 / 0,5. Неизвестный HDD — среднее `hdd25` и `hdd35`. Меняйте только нужные типы, остальные сохранятся |
| `energy.disks` | `auto` — все найденные диски, или список имён: `["sda", "nvme0n1"]` |
| `energy.disk_kinds` | Подсказка, если тип определился неверно: `{"sda": "hdd35"}` (`hdd25`, `hdd35`, `ssd`, `nvme`) |
| `energy.standby_after_min` | Через сколько минут без обращений диски засыпают (если настроено `hdparm -S`). `0` — не засыпают |
| `energy.psu_efficiency` | Средний КПД блока питания или адаптера, 0,5–1 (по умолчанию 0,85) |
| `energy.scale`, `energy.offset_w` | Подгонка под розеточный ваттметр: итог × `scale` + `offset_w` |
| `network.check_hosts` | Узлы `адрес:порт` для проверки интернета TCP-подключением |
| `idle.off`, `idle.on` | Команды выключения и включения экрана для swayidle. `slimhub-outputs idle-off` гасит только выходы с картинкой, если включено «Не гасить выходы без картинки». Прежнее значение `swaymsg 'output * power off'` из старых установок лаунчер заменяет на него сам |
| `power.*` | Команды перезагрузки и выключения, имя службы для перезапуска лаунчера |
| `intervals.*` | Интервалы опроса в секундах |

## settings.json

Пишется лаунчером; руками править не нужно. Ключи совпадают с `defaults.js` (см. ниже). Удалите файл,
чтобы вернуть все настройки к заводским.

## Заводские ярлыки

Заводской набор и значения по умолчанию — `slimhub/web/defaults.js`. Формат ярлыка:

```js
{ id: 'jf', name: 'Кинотеатр', sub: 'Jellyfin', kind: 'app', icon: 'film', ws: 3, visible: true,
  target: 'slimhub-cinema' }

{ id: 'ha', name: 'Дом', sub: 'Home Assistant', kind: 'url', mode: 'tab', icon: 'link', ws: 2, visible: true,
  target: 'http://localhost:8123' }
```

Ярлыки приложений Runtipi в `defaults.js` не нужны: лаунчер добавляет их сам (id `rt:<приложение>:<магазин>`,
поле `rt`), см. [Интеграции](05-integrations.md#приложения-runtipi-jellyfin-immich-и-другие).
Ярлыки Runtipi, удалённые в прежних версиях лаунчера, запоминаются в `rtHidden` (вернуть — «Вернуть приложение
Runtipi»). Ярлык удаляется кнопкой «Удалить» в окне «Ярлык» или кнопкой «Удалить» пульта (с подтверждением).

| Поле | Значение |
|---|---|
| `id` | Уникальный идентификатор. `ck` использует кнопка «Открыть Cockpit» |
| `kind` | `app` — программа, `url` — веб-адрес |
| `target` | Команда (для `app`) или адрес (для `url`) |
| `mode` | Для `url`: `app` — киоск (своё окно без панелей), `tab` — вкладка Firefox |
| `ph` | Пример: id приложения в магазине Runtipi. Ярлык этого приложения займёт место примера |
| `ws` | Рабочий стол sway |
| `icon` | Значок из набора лаунчера: `mediaserver`, `film`, `tv`, `music`, `photo`, `book`, `globe`, `download`, `cloud`, `folder`, `doc`, `home`, `shield`, `key`, `chart`, `chat`, `code`, `game`, `spark`, `mail`, `tool`, `apps`, `server`, `link`, `term` (`slimhub/web/icons.js`) |
| `sub` | Подпись под названием |
| `visible` | Показывать на главном экране |

Правка `defaults.js` в репозитории переживает обновления; правка в `/opt/slimhub` будет перезаписана
при следующем `install.sh`.

## Свои обои

Положите картинки (`.jpg`, `.png`, `.webp`, `.avif`, `.gif`) в `~/.config/slimhub/wallpapers/` и перезапустите
лаунчер. Они появятся в Настройки → Главный экран → Фон главного экрана как «Своя: <имя файла>». Подходит размер 1920×1080 или больше.

## sway

`/etc/slimhub/sway.conf` подключается из `~/.config/sway/config`. Свои строки добавляйте после `include` —
они перекрывают значения Slimhub. Справка: `man 5 sway`.

### Разрешение и 4K

```
# список выходов: swaymsg -t get_outputs
output HDMI-A-1 mode 3840x2160@60Hz scale 2
```

Интерфейс рисуется на полотне в «точках сцены» и целиком масштабируется на экран, поэтому подходит любое
разрешение (1080p, 4K). Режим выбирается в **Настройки → Изображение и звук → «Масштаб интерфейса»**
(ключ `scaleMode` в `settings.json`):

| Режим | `scaleMode` | Что происходит |
|---|---|---|
| Адаптивно (по умолчанию) | `adaptive` | Полотно повторяет пропорции экрана: высота 720, ширина 720 × (ширина / высота экрана), от 960 (4:3) до 1720 (21:9). Для портретного экрана ширина 960, высота до 1720. Полей нет; они остаются только за этими пределами (например, 32:9). |
| Вписать | `fit` | Прежнее полотно 1280×720 целиком; при соотношении сторон не 16:9 по краям чёрные поля. |
| Заполнить | `fill` | Полотно 1280×720 на весь экран без полей; то, что не помещается, обрезается по краям. |

В адаптивном режиме раскладка перестраивается под полотно: сетка ярлыков получает столько колонок,
сколько помещается по ширине (3 при 4:3, 4 при 16:9, 6 при 21:9), а на портретном экране — до 4 рядов на странице;
карусель на широком экране показывает больше соседних ярлыков; меню на высоком экране стоит по центру по вертикали;
на узком экране строка состояния переносится над подсказками. Расчёт — `slimhub/web/stage.js`
(общий для заставки и интерфейса), тест — `tests/test_stage.py`.

### Раскладка клавиатуры

```
input type:keyboard xkb_layout "de,ru"
input type:keyboard xkb_options "grp:alt_shift_toggle"
```

### Рабочие столы и Firefox

В `/etc/slimhub/sway.conf` Firefox привязан к столу 2:

```
assign [app_id="^firefox$"] workspace number 2
assign [app_id="^firefox_firefox$"] workspace number 2
```

Автозапуск Firefox в фоне — строка `exec firefox` в `~/.config/sway/config`. Закомментируйте её,
чтобы экономить память: Firefox запустится при первом открытии URL-ярлыка.

### Полностью своя конфигурация

Установите с `--no-sway-config` и скопируйте `/etc/slimhub/sway.conf` в `~/.config/sway/config`.
Обязательные строки для работы Slimhub:

```
assign [app_id="^io\.github\.trpromin\.slimhub$"] workspace number 1
bindsym --no-repeat Home workspace number 1
exec systemctl --user import-environment WAYLAND_DISPLAY SWAYSOCK XDG_CURRENT_DESKTOP XDG_SESSION_TYPE PATH
exec systemctl --user start slimhub.service
```
