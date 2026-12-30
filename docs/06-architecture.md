# 6. Устройство

## Схема

```mermaid
flowchart LR
  subgraph boot[Загрузка]
    getty[agetty: автовход на tty1] --> profile["~/.profile"] --> sway[sway]
  end
  sway -->|systemctl --user start| svc[slimhub.service]
  subgraph launcher[Лаунчер · стол 1]
    py[Python + GTK4] <-->|мост| web[WebKitGTK: HTML/CSS/JS]
  end
  svc --> py
  py -->|swaymsg, systemd-run| apps[Программы · столы 2, 3, 4+]
  py -->|swayidle| dpms[Выключение экрана]
  py --> sys["/proc, /sys, zpool, mdstat"]
  py --> docker[(Сокет Docker)]
  py -->|HTTP 127.0.0.1:7381| vpnd["slimhub-vpn (пользователь slimhub-vpn)"]
  vpnd -->|sudo, 3 действия| vpn["slimhub-vpn-cli → adguardvpn-cli (root)"]
  py --> meteo[Open-Meteo]
  py --> power[systemctl reboot / poweroff]
  py -->|nmcli, polkit| nm[NetworkManager: только Wi-Fi]
  py -->|bluetoothctl, группа bluetooth| bz[BlueZ: bluetoothd]
```

## Компоненты

| Компонент | Где | Роль |
|---|---|---|
| sway | `/etc/slimhub/sway.conf` | Композитор Wayland. Без панелей и рамок, рабочие столы, клавиша Home, автозапуск |
| `slimhub.service` | `/etc/systemd/user/` | Служба systemd --user, перезапускает лаунчер при сбое |
| Лаунчер | `/opt/slimhub/slimhub/app.py` | Окно GTK4 на весь экран с WebKitGTK 6.0, мост JS ↔ Python, сбор данных |
| Интерфейс | `/opt/slimhub/slimhub/web/` | HTML/CSS/JS на Preact + htm, без сборки и без интернета |
| Киоск | `slimhub/webapp.py` (WebKitGTK) | Окно без панелей для веб-ярлыков в режиме «Киоск» |
| `slimhub-outputs` | `/opt/slimhub/slimhub/outputs/` | Выходы изображения и звука, окно «Звук» по долгому «Меню» (GTK3 + gtk-layer-shell), сброс `slimhub-outputs reset` |
| `slimhub-osk.service` | `/opt/slimhub/slimhub/osk/` | Экранная клавиатура: метод ввода Wayland для полей всех программ, окно GTK3 + gtk-layer-shell |
| Голосовой поиск | `/opt/slimhub/slimhub/voice/` | Кнопка микрофона, распознавание на сервере, поиск в Фильмотеке и на YouTube; службы `slimhub-voice-remote`, `slimhub-voice-update.timer` ([Голосовой поиск](18-voice.md)) |
| Фильмотека | `/opt/slimhub/slimhub/cinema/` | ТВ-оболочка для Jellyfin: окно GTK4 + WebKit, плеер mpv ([Фильмотека](11-cinema.md)) |
| Фотографии | `/opt/slimhub/slimhub/photos/` | ТВ-оболочка для Immich: окно GTK4 + WebKit, вход по QR ([Фотографии](12-photos.md)) |
| Музыка | `/opt/slimhub/slimhub/music/` | ТВ-оболочка для музыкальных сервисов: окно GTK4 + WebKit, звук — mpv без окна ([Музыка](18-music.md)) |

Лаунчер работает нативно, не в Docker: ему нужен прямой доступ к Wayland, `/dev/dri`, sway IPC, `/proc`,
`zpool`/`mdstat` и `systemctl`. Docker остаётся для сервисов: Runtipi и его приложения (Jellyfin, Immich и др.).

## Рабочие столы

| Стол | Что | Как попадает |
|---|---|---|
| 1 | Лаунчер | `assign [app_id="^io\.github\.trpromin\.slimhub$"] workspace number 1` |
| 2 | Firefox, всегда в фоне | `assign [app_id="^firefox$"] workspace number 2`, `exec firefox` в `~/.config/sway/config` |
| 3 | Фильмотека (Jellyfin) и её плеер mpv | Поле `ws` ярлыка «Кинотеатр» |
| 4 | Фотографии (Immich) | Поле `ws` ярлыка «Фотографии» |
| 5–6 | Киоски заводских ярлыков: Runtipi, Cockpit | Поле `ws` ярлыка |
| 7–10 | Примеры («Медиасервер», «Фото и видео», «Музыка», «Защита сети»): страница приложения в магазине Runtipi | Поле `ws` ярлыка |
| 11 | Музыка | Поле `ws` ярлыка «Музыка» (у прежних установок — следующий свободный) |
| 12 | ТВ и её плеер mpv | Поле `ws` ярлыка «ТВ» (у прежних установок — следующий свободный) |
| 4, 10+ | Добавленные программы, киоски и ярлыки приложений Runtipi | Следующий свободный номер при добавлении ярлыка |

Открытие ярлыка-программы: `swaymsg workspace number N`; если на столе уже есть окно — всё; если окно ярлыка
приготовлено заранее (скрытое, см. ниже) — оно показывается; иначе запуск `systemd-run --user --scope -- <команда>`.
Окно появляется на текущем (только что выбранном) столе.

## Улучшение быстродействия

`slimhub/preload.py` (поток лаунчера) и `slimhub/warm.py` (короткий процесс прогрева). Интерфейс присылает уровень
(`settings.json → preload`) и видимые ярлыки командой `preload` — при старте и при каждом изменении.

- **Прогрев** (уровень «Низкое» и выше, один раз за запуск лаунчера): `python3 -m slimhub.warm [--cinema] [--photos]
  <адреса киосков>` с `nice 10`. GET стартовых страниц киосков; постеры медиатек Фильмотеки (первые 40 на полку и
  заставка первого фильма) и плитки «Все фото» с обложками альбомов — в дисковые кэши `~/.cache/slimhub/{cinema,photos}/img`
  с теми же ключами, что просит окно (`cinema/service.py → cached_image`, `photos/service.py → cached_thumb`).
- **Скрытые окна** («Среднее» — 3, «Высокое» — 5, «Максимальное» — все): киоск `slimhub.webapp --preload <ключ>`,
  `slimhub-cinema --preload <ключ>`, `slimhub-photos --preload <ключ>`, `slimhub-music --preload <ключ>`. Ключ — id ярлыка, приведённый к имени файла.
  Программа создаёт окно и грузит страницу, но не показывает окно (в дереве sway его нет), у киоска выключены звук
  и автовоспроизведение. Пока окно скрыто, программа держит `$XDG_RUNTIME_DIR/slimhub-preload/<ключ>.pid`.
  Фильмотека, Фотографии и Музыка — единственные копии (GApplication): с `--preload` при уже запущенной копии программа
  сразу выходит, не трогая её.
- **Показ:** `open` → переключить стол → на нём нет окон → `preload.reveal`: pid из файла, проверка `/proc/<pid>/cmdline`
  (`--preload <ключ>`), `SIGUSR1`. Программа удаляет pid-файл, включает звук и показывает окно на текущем столе
  (Фильмотека и Фотографии — через `activate`, как обычный повторный запуск). Киоск, ждавший дольше 30 мин,
  перезагружает страницу.
- **После фона** (`slimhub/webshow.py`, Фильмотека и Фотографии): пока окно скрыто или стоит на другом столе
  (sway: suspended), WebKitGTK страницу не рисует. Фон окон GTK тёмный (`#0B0F14`), чтобы до первого кадра не было
  белого экрана; после каждого показа окна страница должна за 6 с отрисовать кадр (`requestAnimationFrame` через
  `call_async_javascript_function`), иначе процесс WebKit перезапускается и страница загружается заново.
  Отсчёт идёт только для загруженной страницы: при первом запуске окно показано раньше, чем загрузилась страница.
- **Порядок:** вес запуска уменьшается вдвое за 3 дня (`~/.local/state/slimhub/usage.json`), равные — по порядку на
  главном экране; примеры-заготовки (`ph`) без запусков пропускаются.
- **Проверка раз в 60 с:** лишние скрытые окна (ярлык убран, уровень снижен, порядок сменился) и скрытые дубли
  окна, открытого обычным запуском, получают `SIGTERM`; закрывшееся или упавшее окно готовится снова не раньше
  чем через 10 мин. Первое окно — через 20 с после старта лаунчера, дальше по одному с паузой 4 с. При
  `MemAvailable` < 1,5 ГБ новые окна не запускаются, < 1 ГБ — закрывается самое неважное скрытое.
  Лаунчер закрывает только скрытые окна; показанное окно — обычная программа.
- Скрытые окна живут в своих scope systemd: перезапуск лаунчера их не трогает, новая копия находит их по pid-файлам.
  Экран завершения (`stopBackground`) закрывает скрытые окна.

## Сторожок: защита от зависаний

`slimhub/watchdog.py`. Зависшая программа с окном закрывается сама, а не остаётся с мёртвым интерфейсом и занятым ядром.
Причина появления: 26.12.2026 Фильмотека на WebKitGTK 2.52.6 встала на 2,5 часа — главный поток ждал кучу JavaScriptCore
(`JSC::Heap::acquireAccessSlow`), другой поток крутил `sched_yield` в `pas_lock_lock_slow` на 100 % ядра. Пульт не работал,
`SIGTERM` не доходил (его принимает тот же зависший главный цикл), systemd о зависании не знал. Уровни защиты:

1. **Главный цикл** (`Guard`, каждая программа с окном: лаунчер, Фильмотека, Фотографии, киоски, `slimhub-osk`).
   Цикл GLib раз в секунду «отмечается»; поток-сторож проверяет отметку каждые 2 с. Нет отметки 45 с — причина и стеки
   потоков (Python — `faulthandler`, все потоки — из `/proc`) пишутся в `~/.local/state/slimhub/watchdog.log`, процесс
   завершается `os._exit(70)`. Лаунчер и `slimhub-osk` поднимает systemd (`Restart=on-failure`), скрытое окно — «Улучшение
   быстродействия» (не раньше чем через 10 мин), открытое пользователем приложение закрывается: лаунчер (стол 1) остаётся.
   Дочерние процессы Фильмотеки (mpv) закрываются вместе с ней. Если сам сторож «проспал» срок (процесс останавливали
   `SIGSTOP`, система спала, сервер перегружен), отсчёт начинается заново, но пульс для systemd и наблюдателя идёт:
   медленная программа жива, и убивать её снаружи нельзя.
2. **«Горячий» поток.** Любой поток, кроме главного, который 5 мин подряд занимает ≥ 90 % ядра (счёт по
   `/proc/self/task/*/stat`), считается зависшим: так ловится вращение внутри WebKit при живом главном цикле.
3. **Страница WebKit** (`PageGuard`, окна с `WebKit.WebView`). Раз в 15 с странице отправляется пустой вызов JavaScript;
   нет ответа 20 с — процесс страницы перезапускается (`terminate_web_process`, приложение перезагружает страницу;
   у киоска `webapp` обработчика не было — теперь есть). Загружающаяся страница не проверяется, но не дольше 3 мин.
   Больше трёх перезапусков за 10 мин — перезапускается вся программа. Пока открыто окно страницы (`alert`, `confirm`,
   `prompt`), её JavaScript стоит и ждёт человека, поэтому отсчёт на это время останавливается (`dialog_open`: виджет
   `WebKitScriptDialogImpl` внутри `WebView`, сигнала о закрытии окна у WebKitGTK нет).
4. **Наблюдатель** (`Supervisor`, в лаунчере, раз в 15 с). Каждая программа раз в 2 с обновляет
   `$XDG_RUNTIME_DIR/slimhub-watchdog/<имя>.<pid>` (счётчик внутри). Не менялся 90 с (отсчёт по монотонным часам: перевод
   системного времени не мешает) — программа зависла целиком, вместе со сторожем (например, держит GIL), и убивается
   `SIGKILL`. Остановленные сигналом (`T`) и процессы без `slimhub` в командной строке (чужой pid) не трогаются.
5. **systemd** (`system/slimhub.service`: `WatchdogSec=120`, `NotifyAccess=main`, `WatchdogSignal=SIGKILL`). Поток-сторож
   лаунчера шлёт `WATCHDOG=1` (`sd_notify` по `NOTIFY_SOCKET`), пока главный цикл жив. Встал весь интерпретатор —
   systemd убивает и перезапускает лаунчер. Дочерние программы унаследуют `NOTIFY_SOCKET`, но `WATCHDOG_PID` у них чужой,
   поэтому лаунчер они не «кормят».

**Профилактика (`slimhub/webkitenv.py`).** Зависание 26.12 (Фильмотека), 27 и 29.12 («Музыка») и 29.12 («ТВ») одно и то же:
главный поток окна стоит в `JSC::Heap::acquireAccessSlow`, поток параллельной сборки мусора `Collector Thread` останавливает
остальные (`WTF::Thread::suspend`), а поток-уборщик аллокатора крутит `sched_yield` в `pas_lock_lock_slow`. Без параллельной
сборки (`JSC_useConcurrentGC=0`) в отдельном тесте потока `Collector Thread` нет. Переменную ставит `webkitenv.apply()` до `import gi` во всех
программах с окном WebKit: лаунчер, Фильмотека, Фотографии, «Музыка», «ТВ», киоски; «Музыка» и «ТВ» ещё и с отрисовкой без
DMA-BUF и Vulkan (`apply(render=True)`). Тест `tests/test_webkitenv.py` следит, чтобы вызов стоял до `import gi` в каждой.
В записи `watchdog.log` есть строка «окружение WebKit».

**Не вылечено (30.12.2026).** «ТВ» вставало ещё трижды с `JSC_useConcurrentGC=0`: поток `Collector Thread` в окне есть, и стек
тот же (в одной из записей главный поток в `pas_lock_lock_slow`, а в цикле крутится `ReceiveQueue`, IPC WebKit). Откат
WebKitGTK на 2.52.0-1 тоже не помог, поэтому версия ни при чём, а `JSC_useConcurrentGC` в окне «ТВ» поток не убирает
(в отдельном JSC-контексте убирает). Известные ошибки WebKit 330031 и 326046 (взаимная блокировка сборщика в
`ReadableStreamDefaultReader.releaseLock`) выглядят похоже, но кадры стека другие. Фильмотека, Фотографии и «Музыка» после
29.12 не вставали, окно «ТВ» всегда вставало после переключения каналов. Для разбора «ТВ» пишет подробный `tv.log`
(команды страницы и ответы с размером, события плеера, активность окна, «главный цикл опоздал на N с»), отвечает на
запрос списка каналов без самого списка, если он не изменился (`etag`), и грузит логотипы в 4 потока.
Настройки (окружение): `SLIMHUB_WATCHDOG=0` — не завершать программу (остаются пульс для systemd и Supervisor-файл),
`SLIMHUB_WATCHDOG_STALL=<с>` — порог зависания главного цикла (по умолчанию 45, не меньше 10). С `--dev` (отладчик
останавливает программу) завершение отключено так же.

## Мост JavaScript ↔ Python

Страница загружается по собственной схеме `slimhub://app/index.html` (файлы из `slimhub/web`).
Свои обои отдаются как `slimhub://wallpaper/<файл>`. Переход на другие адреса заблокирован;
внешние ссылки открываются в браузере.

Перед загрузкой страницы Python вставляет `window.SLIMHUB_BOOT`:

```json
{
  "native": true,
  "version": "0.1.0",
  "language": "en",
  "languages": [{ "code": "en", "name": "English" }, { "code": "ru", "name": "Русский" }, { "code": "de", "name": "Deutsch" }],
  "settings": { "...": "содержимое settings.json или null" },
  "wallpapers": [{ "id": "file:Мой фон.jpg", "name": "Мой фон", "url": "slimhub://wallpaper/..." }],
  "sysinfo": { "host": "mediacenter", "os": "Ubuntu 24.04.1 LTS", "ip": "192.168.1.20", "storage": "ZFS mirror, 2 × 1 ТБ · tank" },
  "config": { "browserWorkspace": 2 }
}
```

### Команды (JS → Python)

`Slimhub.call(cmd, args)` → `webkit.messageHandlers.slimhub.postMessage({id, cmd, args})`.
Python выполняет команду в пуле потоков и отвечает `window.slimhub.reply(id, result)`.
Ответ всегда `{ok: true, …}` или `{ok: false, error: "текст"}`.

| Команда | Аргументы | Действие |
|---|---|---|
| `saveSettings` | объект настроек | Записать `settings.json` (атомарно) |
| `setLanguage` | `{language: en \| ru \| de}` | Переключатель языка в настройках: ядро сразу отвечает на новом языке; сам выбор хранится в `settings.json` |
| `open` | `{tile}` | Открыть ярлык (см. выше); готовое скрытое окно показывается вместо нового запуска: `{ok, preloaded: true}` |
| `preload` | `{level: off \| low \| medium \| high \| max, tiles}` | «Улучшение быстродействия»: уровень и видимые ярлыки главного экрана; ответ `{ok, level, windows: [id]}` — какие ярлыки будут в скрытых окнах |
| `listApps` | — | Программы из `.desktop`-файлов: `{apps: [{name, sub, icon, target}]}` |
| `power` | `{action: relaunch \| reboot \| poweroff}` | Питание |
| `closeApps` | — | Экран завершения: просит закрыть окна программ (кроме лаунчера) и ждёт до 4 с; `{ok, closed, left}` |
| `stopBackground` | — | Экран завершения: остановить фоновые опросы и `swayidle` |
| `resumeBackground` | — | Откат `stopBackground`, если команда питания не прошла |
| `vpn` | `{on: bool, location?}` | Подключить или отключить VPN через службу slimhub-vpn |
| `vpnLocations` | — | Доступные места AdGuard VPN с пингом: `{ok, locations:[{iso,country,city,ping,connect}], premium_hidden}` |
| `weather` | `{city, units}` | Задать город и единицы для `WeatherFeed`; результат придёт событием `weather`. Тот же город повторно не запрашивается |
| `setIdle` | `{screenOff: секунды}` | Перезапустить swayidle с новым таймаутом (0 — выключить) |
| `outputs` | — | Настройки → Изображение и звук: `{ok, sway, rows:[{id, kind, label, connector?, w, h, hz, picture: bool\|null, audio, audioOk, absent?}], picture, main, pending}` |
| `outputsAudio` | `{id}` | Звук по умолчанию на выход (`wpctl set-default`; у выхода без узла сначала профиль карты) |
| `outputsPicture` | `{picture: [разъём], confirm}` | Выходы с картинкой; пустой список — отказ `last_picture`. `confirm` — без `outputsConfirm` через 15 с откат |
| `outputsConfirm` | `{keep}` | Ответ на «Применить настройки?»: оставить или откатить сразу |
| `wifiList` | `{rescan?}` | Сети рядом: `{ok, iface, radio, current, networks:[{ssid, signal, security, kind: open\|psk\|wep\|enterprise, band, in_use, saved}]}`; `rescan` — искать заново |
| `wifiConnect` | `{ssid, password?}` | Подключиться (`nmcli --wait 20`); без пароля — открытая или сохранённая сеть. Ошибка: `{ok:false, code: auth\|not_found\|dhcp\|timeout\|denied\|cancelled…, error}` |
| `wifiCancel` | — | Прервать идущее подключение («Отмена»): созданный профиль удаляется |
| `wifiForget` | `{ssid}` | Удалить сохранённые профили сети |
| `wifiRadio` | `{on: bool}` | Включить или выключить Wi-Fi |
| `btList` | `{scan?}` | Устройства: `{ok, powered, blocked, devices:[{mac, name, named, icon, kind: kbd\|mouse\|pad\|headphones\|speaker\|phone\|computer\|tv\|other, paired, trusted, connected, battery, rssi}]}`; сначала сопряжённые, затем найденные рядом; `scan` — искать заново (~8 с) |
| `btConnect` | `{action: start\|status\|cancel, mac?}` | Подключение в фоне: `{ok, state: working\|passkey\|done\|failed\|cancelled, step: find\|pair\|connect, name, kind, passkey, confirm, code, error}`. `passkey` — код, который набирают на клавиатуре |
| `btDisconnect` | `{mac}` | Отключить устройство |
| `btForget` | `{mac}` | Удалить сопряжение |
| `btPower` | `{on: bool}` | Включить или выключить адаптер Bluetooth |
| `btVisible` | `{on: bool}` | Сервер виден другим устройствам и принимает сопряжение (пока открыто окно «Bluetooth», не дольше 10 мин): `{ok, visible, alias}` |
| `btAnswer` | `{id, accept: bool}` | Ответ на запрос устройства из события `btReq`: разрешить (устройство станет доверенным) или отклонить |
| `backup` | `{action, data?}` | Окно «Резервные копии»: `scan`, `job`, `setup`, `run`, `open`, `restore` и др.; помощник `slimhub-backup` через sudo ([Резервные копии](13-backup.md)) |
| `shares` | `{action, data?}` | Окно «Сетевые папки»: `scan`, `job`, `ls`, `setup`, `share-save`, `share-del`, `user-save`, `user-del`, `opts`, `power`, `mkdir`, `phone-start`, `phone-poll`, `phone-stop`; помощник `slimhub-shares` через sudo ([Сетевые папки](14-shares.md)) |
| `files` | `{action, data?}` | USB-диски и окно «Файлы»: `open`, `close`, `eject`, `list`, `info`, `targets`, `play`, `copy`, `move`, `delete`, `rename`, `job`, `cancel`; помощник `slimhub-files` (см. [Файлы](15-files.md)). Снимки — `slimhub://files/<место>/<путь>?<размер>` |
| `voice` | `{action, data?}` | Голосовой поиск: `start`, `finish`, `close`, `open`, `retry`, `youtube`, `status`, `update` и др. ([Голосовой поиск](18-voice.md#устройство)); картинки — `slimhub://voice/<ключ кэша>` |
| `raidInfo` | — | Диски, массивы и состояние мастера «Диски и RAID» (читается без прав root) |
| `raidPlan` | `{disks: [имя, …]}` | Какие уровни RAID доступны для выбранных дисков |
| `raidCreate` | `{level, disks, extra?, inMedia?}` | Создать массив: помощник `slimhub-raid create` через sudo. `extra` — дополнительный, в `/srv/raidN` |
| `raidMedia` | `{name, show}` | Показать дополнительный массив в медиатеке или убрать: `slimhub-raid media` |
| `raidAdd` | `{array, disk, ignoreSmart?}` | Добавить диск в массив (замена): помощник `slimhub-raid add` |
| `raidStart` | — | Запустить остановленный массив и подключить медиатеку: помощник `slimhub-raid start` |
| `raidJob` | — | Ход текущей операции мастера (`/run/slimhub-raid/job.json`) |

### События (Python → JS)

`window.slimhub.push(type, data)`:

| Событие | Период | Данные |
|---|---|---|
| `stats` | 3 с | `{cpu, cpuTemp, ram:{used,total}, sys:{used,total}, storage:{kind,name,used,total,ok,devices,devicesTotal}, lan:{up,iface,wireless,speed}, inet, vpn:{state,installed,logged_in,connected,location,error}, wifi:{available,reason,iface,radio,connected,ssid,signal,security,band}, bt:{available,reason,powered,blocked,connected:[{mac,name}]}, raid, energy:{ok,watts,source,parts:{cpu,disks,board,memory},memory:{dimms,type,detected},disks,hours[24],avg24,dayKwh,avgDayKwh,avgDays,forecastBasis}}` |
| `containers` | 5 с | `{ok, list:[{name, app, state: up\|restart\|down, uptime}], runtipiDown}` или `{ok:false, error, runtipiDown}`; `runtipiDown` — Runtipi установлен, но не работает |
| `weather` | 30 мин и по запросу | `{ok, temp, code, text, icon, city}` или `{ok:false, error}` |
| `home` | по нажатию Home | `{}`: sway перехватывает Home и сообщает лаунчеру через D-Bus; лаунчер закрывает окна и ставит фокус на выбранный ярлык |
| `outputs` | подключение или отключение выхода; откат | Как ответ команды `outputs`; `reverted: true` — картинка возвращена без подтверждения |
| `btReq` | по запросу устройства | `{req: {id, mac, name, kind, type: confirm\|auth\|service\|display, passkey} \| null}`: устройство само начало сопряжение (агент `bt_agent.py`); `null` — запрос закрыт |

Внутри `stats`: интернет проверяется раз в 20 с, VPN, Wi-Fi и Bluetooth раз в 10 с, хранилище раз в 15 с — между проверками
отправляется последнее значение. Размеры — в байтах.

## Выходы и долгое «Меню»

`slimhub/outputs/` (Настройки → Изображение и звук, команда `slimhub-outputs`):

- **Картинка.** Выходы изображения — sway (`get_outputs`). Выход без картинки остаётся включённым (звук HDMI идёт
  в видеосигнале) и показывает пустой стол `slimhub-blank-<разъём>`; рабочие столы лаунчера и программ — на первом
  выходе с картинкой, следующие выходы с картинкой — копия через `wl-mirror`. Выбор — `~/.config/slimhub/outputs.json`.
  Лаунчер применяет его при старте и после каждого события sway `output` (через 1,5 с), не включая погашенный экран.
- **Звук.** `pw-dump`: узлы `Audio/Sink`, выходы HDMI карт ALSA (`EnumRoute`) и звук по умолчанию (метаданные
  `default`). Разъём sway и выход HDMI связываются по имени монитора (EDID ↔ ELD `device.product.name`), иначе по
  порядку. Нет узла для выхода (у карты выбран другой профиль) — `wpctl set-profile`, затем `wpctl set-default`;
  так же включаются аналоговый выход и S/PDIF карты (профили `output:analog-stereo`, `output:iec958-stereo`).
- **Неподключённые.** Пустые видеоразъёмы — `/sys/class/drm/*/status`, выходы карты без штекера — профиль с
  `available: no`. В списке они последние (`absent`), в окно «Звук» не попадают.
- **Защита.** Пустой набор картинки — отказ; выключение картинки в настройках — подтверждение 12 с в интерфейсе и
  откат в Python через 15 с; нет подключённого выхода с картинкой — первый подключённый; `slimhub-outputs reset`.
- **Простой.** swayidle вызывает `slimhub-outputs idle-off` / `idle-on`: при «Не гасить выходы без картинки» гаснут
  только выходы с картинкой.
- **Удержание «Выкл. звук».** Лаунчер пишет `~/.config/slimhub/sway-menu.conf`: на каждую медиаклавишу «Выкл. звук»
  (XF86…, обе из «Кнопки»; букву `m` sway не привязывает) `bindsym --no-repeat` и `bindsym --release`, которые вызывают
  действия D-Bus `muteDown` и `muteUp` лаунчера. Отпустили раньше 650 мс — лаунчер переключает звук (`volume mute`).
  Удержали — процесс `python3 -m slimhub.outputs picker`: окно GTK3 + gtk-layer-shell в слое
  overlay с клавиатурой только для себя; повторное долгое нажатие его закрывает.

- **Кнопка пульта «Закрыть приложение».** Лаунчер пишет `~/.config/slimhub/sway-keys.conf` (`slimhub/quitkey.py`):
  на выбранную кнопку `bindsym --no-repeat` и `bindsym --release`, которые вызывают действия D-Bus `quitDown` и `quitUp`.
  Отпустили раньше 1,5 с — клавиша возвращается программе (`swaymsg mode slimhub-pass`, `wtype -k`, `swaymsg mode default`);
  удержали — `swaymsg '[con_id=__focused__ app_id="^(?!лаунчер$).*"] kill'`. Если лаунчер не отвечает, привязка сама
  возвращает клавишу программе. Win+Q закрывает сразу (`system/sway.conf`).

## Мост Фильмотеки

«Фильмотека» (`slimhub-cinema`) — отдельная программа со своим окном (app_id `io.github.trpromin.slimhub.cinema`,
стол 3). Устроена как лаунчер: страница `slimhub-cinema://app/index.html` из `slimhub/cinema/web`, общие файлы
лаунчера (Preact, шрифты, `stage.js`) — по адресу `slimhub-cinema://app/web/…`, картинки Jellyfin —
`slimhub-cinema://img/Items/…`: Python забирает их с токеном и кэширует в `~/.cache/slimhub/cinema/img`.
Перед загрузкой страницы в `window.CINEMA_BOOT` кладётся `{native, version, language, scaleMode, account:{loggedIn,
server, serverName, userName}, sources:{sources, active, startup}, mpv}`; `account` — учётная запись текущего источника.
Картинки — `slimhub-cinema://img/<id источника>/<путь>`.

`Cinema.call(cmd, args)` → `webkit.messageHandlers.cinema.postMessage({id, cmd, args})`, ответ — `window.cinema.reply(id, result)`:
`{ok: true, …}` или `{ok: false, code}` (`network`, `auth`, `qc_disabled`, `bad_url`, `not_found`, `server`, `no_mpv`, `busy`,
`missing_module`, `no_source`, `last_source`, `field_required`, `not_supported`…).

| Команда | Аргументы | Ответ |
|---|---|---|
| `sources` | — | `{sources:[{id, type, typeTitle, name, icon, login, caps, missing, active, address, fields, account}], active, startup}` |
| `sourceTypes` | — | `{types:[{type, title, description, requires, builtin, login, icon, caps, fields}], errors}` — встроенные типы и модули |
| `sourceSwitch` | `{id}` | Сделать источник текущим: список и `{source}` |
| `sourceAdd` | `{type, name, fields, activate}` | Новый источник: список и `{source}` |
| `sourceUpdate` | `{id, name, fields}` | Изменить источник (другой адрес Jellyfin — прежний вход забывается) |
| `sourceRemove` | `{id}` | Удалить; последний источник удалить нельзя (`last_source`) |
| `sourceStartup` | `{value: "last" \| id}` | Источник при запуске |
| `sourceTest` | `{id}` или `{type, fields}` | `{state: online\|login\|auth, detail}` или `{ok: false, code}` |

Остальные команды — команды каталога: их выполняет текущий источник (или указанный в `args.source`).

| Команда | Аргументы | Ответ |
|---|---|---|
| `discover` | — | `{servers:[{url, name, version}], default}`: сохранённый адрес, Jellyfin из Runtipi, `localhost:8096`, `:8091` |
| `qcStart` | `{server}` | `{code, server, serverName}`; ход входа — событием `qc` |
| `qcCancel` | — | Прекратить ожидание кода |
| `logout` | — | Выйти на сервере и забыть токен: `{account}` |
| `views` | — | `{views:[{id, name, kind: movies\|tvshows\|boxsets}], account}` |
| `items` | `{kind: movies\|tvshows\|boxsets\|collection, parent}` | `{items:[…]}` — элементы медиатеки или коллекции |
| `detail` | `{id}` | `{item}` — с людьми (фото), данными файла `media` и значком качества |
| `seasons` | `{seriesId}` | `{seasons, nextUp}` |
| `episodes` | `{seriesId, seasonId}` | `{episodes}` |
| `nextUp` | `{seriesId}` | `{item}` — следующая непросмотренная серия |
| `nextEpisode` | `{id, seriesId}` | `{item}` — серия по порядку после указанной или `null` (автозапуск) |
| `search` | `{query, kind, parent}` | `{query, items}` — поиск у источника (CAPS `search`), не больше 200 элементов; без этой возможности поиск фильтрует загруженный список |
| `streamOptions` | `{id, choice}` | `{id, groups:[{id, label, value, options:[{id, label, sub}]}], message}` — варианты воспроизведения (CAPS `streamOptions`); `choice` — выбор `{группа: вариант}`, после каждого изменения запрашивается заново |
| `play` | `{id, fromStart, option}` | Запустить mpv; `option` — выбор из «Воспроизведение» (только источникам со `streamOptions`); конец — событием `playback` |
| `home` | — | К лаунчеру (стол 1), Фильмотека остаётся в фоне |

Элемент списка: `{id, type: Movie|Series|BoxSet|Season|Episode, name, year, genres, genresAll, added, minutes, age, rating, overview, people:[{id,
name, role, type, img}], played, progress, positionTicks, unplayed, children, poster, backdrop, badge, seriesId, seasonId, season, episode}`
(`slimhub/cinema/jellyfin.py → item_summary`).

| Событие | Когда | Данные |
|---|---|---|
| `qc` | вход Quick Connect | `{state: ok, userName, …}`, `{state: expired}` или `{state: error, code}`; во всех событиях источников есть `source` |
| `auth` | сервер отверг токен | `{expired: true, account}` — интерфейс возвращается ко входу |
| `playback` | mpv закрылся | `{id, positionTicks, ended, failed, error}` — интерфейс обновляет прогресс, а после досмотренной серии (`ended`) предлагает следующую |
| `activated`, `deactivated` | окно стало активным или перестало им быть | `{}` — проверка обновлений; отсчёт до следующей серии прекращается |

## Мультиязычность ядра

`i18n.py` переводит строки, которые ядро отдаёт интерфейсу: ошибки команд, состояния VPN,
описания хранилища, погоду, время работы контейнеров. Каталоги лежат в `locales/<язык>.json`
(плоский словарь «ключ → текст»); английский каталог — язык по умолчанию и запасной, русский
сохранён как исходный каталог интерфейса. Язык берётся из `config.json → language` (по умолчанию
`en`) или `SLIMHUB_LANG`, значение `auto` — из `LANG` / `LC_ALL`.

Интерфейс переводится отдельно: `slimhub/web/i18n.js` (функция `T`) и словари `slimhub/web/lang/*.js` (ключ — русский текст из `T('…')`, словари `en` и `de`).
Переключатель — Настройки → Система → «Язык интерфейса»: выбор сохраняется в `settings.json` (ключ `language`) и
сообщает ядру команду `setLanguage`. Начальный язык: переменная `SLIMHUB_LANG`, затем `language` из `settings.json`,
затем `config.json`. В `window.SLIMHUB_BOOT` ядро передаёт текущий `language` и список `languages`.

## Структура репозитория

```
slimhub/
├── install.sh, uninstall.sh      установка и удаление
├── install-vpn.sh                AdGuard VPN: adguardvpn-cli, пользователь и служба slimhub-vpn
├── system/
│   ├── slimhub.service           служба systemd --user
│   ├── slimhub-osk.service       служба экранной клавиатуры (systemd --user)
│   ├── sway.conf                 конфигурация sway → /etc/slimhub/sway.conf
│   ├── polkit.rules.in           шаблон правила polkit: перезагрузка, выключение и Wi-Fi (NetworkManager)
│   ├── apparmor-bwrap            профиль AppArmor для bubblewrap (WebKitGTK)
│   ├── slimhub-home-on-empty     возврат на стол 1 при закрытии последнего окна
│   ├── slimhub-autopause         пауза фильма (mpv), когда он ушёл с экрана
│   ├── slimhub-health*           журнал нагрузки раз в 30 с (служба и таймер), journald-slimhub.conf
│   ├── smart/                    контроль здоровья дисков: slimhub-smart (служба и таймер), код — slimhub/smart.py
│   ├── raid/                     помощник slimhub-raid, правило sudo, служба запуска массива при загрузке
│   ├── backup/                   помощник slimhub-backup, правило sudo, служба и таймер расписания
│   ├── shares/                   помощник slimhub-shares, правило sudo, служба и таймер очистки корзин
│   ├── files/                    помощник slimhub-files и правило sudo
│   ├── wifi/, networkmanager-wifi-only.conf   USB Wi-Fi: переключение режима, NetworkManager только для Wi-Fi
│   ├── resolved-no-stub.conf, software-render.conf   порт 53 (с Runtipi; `--keep-dns-stub` — не трогать), программная отрисовка
│   ├── runtipi/                  user-config Runtipi с /dev/dri, порядок запуска Docker после медиатеки
│   ├── cec/                      HDMI-CEC: служба, правило udev, раскладка пульта
│   ├── energy/                   правило udev: чтение датчика RAPL для группы пользователя экрана ТВ
│   └── vpn/                      обёртка slimhub-vpn-cli, правило sudo, unit slimhub-vpn.service
├── slimhub/                      пакет Python → /opt/slimhub/slimhub
│   ├── app.py                    окно GTK4 + WebKitGTK, схема slimhub://, мост, сбор данных
│   ├── kioskmedia.js             пуск/пауза и треки с пульта на музыкальных сайтах в киоске
│   ├── kiosknav.js               управление с пульта на сайтах в киоске (стрелки по элементам)
│   ├── webapp.py                 окно-киоск WebKit: веб-ярлыки, «Назад» — история, затем лаунчер
│   ├── imfix.py                  text-input заранее, чтобы экранная клавиатура видела поля WebKit
│   ├── osk/                      экранная клавиатура slimhub-osk
│   ├── voice/                    голосовой поиск: запись, распознавание, команды, поиск, обновление компонентов
│   ├── outputs/                  выходы: картинка, звук, долгое «Меню», окно «Звук», slimhub-outputs
│   │   ├── wire.py               протокол Wayland на чистом Python (сокет, SCM_RIGHTS)
│   │   ├── im.py                 input-method-v2, захват клавиатуры, virtual-keyboard-v1
│   │   ├── policy.py             когда показывать, реакция на клавиши пульта
│   │   ├── layouts.py            раскладки ru/en/de, знаки, цифровой блок, навигация стрелками
│   │   └── app.py                окно GTK3 + gtk-layer-shell, настройки, автоповтор
│   ├── actions.py                sway, запуск программ, питание, swayidle
│   ├── preload.py                «Улучшение быстродействия»: выбор ярлыков, скрытые окна, pid-файлы, учёт запусков
│   ├── warm.py                   прогрев без окон: веб-ярлыки, кэш постеров Фильмотеки и снимков Фотографий
│   ├── webkitenv.py              окружение WebKitGTK до import gi: без параллельной сборки мусора JavaScriptCore (зависания окон)
│   ├── webshow.py                окно WebKit после фона: тёмный фон GTK, проверка кадра, перезапуск зависшей страницы
│   ├── watchdog.py               сторожок: зависший главный цикл, «горячий» поток, страница WebKit, пульс для лаунчера и systemd
│   ├── imgcache.py               дисковый кэш картинок Фильмотеки и Фотографий (без GTK)
│   ├── stats.py                  CPU, температура, память, диск, сеть, интернет
│   ├── power.py                  энергопотребление и накопители: RAPL, тип и мощность дисков, накопление кВт·ч
│   ├── storage.py                ZFS и mdadm
│   ├── backup.py                 резервные копии: клиент помощника slimhub-backup
│   ├── backupctl.py              slimhub-backup (от root): команды помощника, долгие операции в фоне
│   ├── backuplib/                части помощника (ставятся с ним в /usr/local/lib/slimhub-backup): core — пути, файлы,
│   │                             ключ; targets — диски и облака; content — что копируется; engine — restic; services —
│   │                             программы, блокировка интернета, уведомления; planning — расписание и повторы; jobs —
│   │                             ход операции; report — сводка для лаунчера; copying — копии; recovery — восстановление
│   ├── cloudstore.py             облака (общее для копий и хранилищ): вход по коду и по паролю, данные входа, rclone
│   ├── storages.py               хранилища: клиент помощника slimhub-storage, страница телефона, медиатеки Jellyfin, копирование
│   ├── storagectl.py             slimhub-storage (от root): диски и облака только для чтения, медиатеки, том Jellyfin, копирование
│   ├── phonepage.py              страница для телефона (QR): Immich, ключи и пароли облаков, ключ восстановления
│   ├── backup_words.txt          слова ключа восстановления (список BIP39)
│   ├── shares.py                 сетевые папки: клиент помощника slimhub-shares, ввод имени и пароля с телефона
│   ├── sharesctl.py              slimhub-shares (от root): smb.conf, пользователи Samba, службы, корзины
│   ├── files.py                  USB-диски и окно «Файлы»: клиент помощника slimhub-files, плеер, снимки
│   ├── filesctl.py               slimhub-files (от root): подключение USB только для чтения, копирование
│   ├── conflicts.py              совпадающие файлы (общее для slimhub-files и slimhub-storage): список и решения
│   ├── raid.py                   мастер RAID: клиент помощника slimhub-raid, состояние дисков и операций
│   ├── raidctl.py                slimhub-raid: сканирование дисков и (от root) создание массива, замена диска
│   ├── remotes.py                slimhub-remote: радиопульты, привязка кодов кнопок к клавишам (udev hwdb)
│   ├── docker.py                 контейнеры через сокет Docker
│   ├── wifi.py                   Wi-Fi: список сетей, подключение, сохранённые сети (nmcli)
│   ├── bluetooth.py              Bluetooth: устройства, сопряжение с кодом, подключение (bluetoothctl)
│   ├── bt_agent.py               агент BlueZ (D-Bus): запросы сопряжения от устройств → окно «Разрешить / Отклонить»
│   ├── vpn.py                    клиент службы slimhub-vpn (HTTP 127.0.0.1)
│   ├── vpnd.py                   служба slimhub-vpn: GET/POST /api/vpn → /usr/local/lib/slimhub-vpn
│   ├── weather.py                Open-Meteo
│   ├── apps.py                   установленные программы (.desktop)
│   ├── config.py                 пути, config.json, settings.json, обои
│   ├── i18n.py                   выбор языка, переводы ядра, подстановки и формы числа
│   ├── locales/                  каталоги переводов ru/en/de (плоские JSON-ключи)
│   └── web/
│       ├── index.html, app.css   страница и стили (из прототипа)
│       ├── app.js                интерфейс (Preact + htm): компонент App, главный экран, навигация
│       ├── app/                  части App: common.js (общее), по файлу на окно (raid, wifi, bluetooth, vpn, settings…)
│       ├── nav.js                пространственная навигация стрелками (SlimNav)
│       ├── i18n.js               перевод T() и выбор языка
│       ├── lang/                 словари en и de по разделам (порядок подключения — в index.html)
│       ├── stage.js              размер сцены и масштаб под экран (режимы adaptive, fit, fill)
│       ├── splash.js             экраны приветствия и завершения
│       ├── loader.css            экран загрузки #cload и кружок подгрузки .spin — общие для всех окон, размер знака как в splash
│       ├── bridge.js             мост и демо-режим
│       ├── storage.js            окно «Хранилища» и общий вход в облако (им же пользуется окно копий)
│       ├── backup.js             окно «Резервные копии»
│       ├── shares.js             окно «Сетевые папки»
│       ├── files.js              «Обнаружен USB-диск» и окно «Файлы»
│       ├── conflicts.js          окно «Совпадающие файлы»
│       ├── backarrow.js              галочка «назад» для мыши в полноэкранных окнах, общая для всех приложений
│       ├── qrlogin.js, qrlogin.css   единый экран «QR-код и телефон» для лаунчера, Фотографий и Фильмотеки
│       ├── defaults.js           заводские настройки и ярлыки
│       ├── icons.js              SVG-иконки
│       ├── fonts/                Inter, Manrope (OFL)
│       ├── wallpapers/           встроенные заставки
│       └── vendor/               Preact + htm (MIT), qrcode-generator (MIT, QR-код входа в VPN)
│   ├── photos/                   «Фотографии» — ТВ-оболочка для Immich (slimhub-photos, docs/12-photos.md)
│   ├── music/                    «Музыка» — музыкальные сервисы (slimhub-music, docs/18-music.md)
│   ├── tv/                       «ТВ» — эфирные телеканалы (slimhub-tv, docs/19-tv.md)
│   └── cinema/                   «Фильмотека» — ТВ-оболочка для Jellyfin (slimhub-cinema, docs/11-cinema.md)
│       ├── app.py                окно GTK4 + WebKitGTK, схема slimhub-cinema://, мост, кэш картинок, журнал
│       ├── providers/            общий интерфейс источника и поиск модулей (~/.config/slimhub/providers)
│       ├── sources.py            список источников, cinema.json, переключение и проверка
│       ├── service.py            учётная запись, поиск сервера, Quick Connect, запросы медиатек (без GTK)
│       ├── jellyfin.py           клиент API Jellyfin 10.8 … 12.x (urllib), приведение ответов к виду интерфейса
│       ├── player.py             mpv: запуск, JSON IPC, дорожки, внешние субтитры, отчёты о просмотре
│       ├── mpv/slimhub-osc.lua   кнопки плеера для пульта (вместо osc mpv)
│       └── web/                  index.html, app.css, app.js (Preact + htm), bridge.js (мост и демо), i18n.js
├── tests/                        модульные тесты (разбор данных, VPN, RAID, переводы, погода, Runtipi, Фильмотека)
│   ├── fake_jellyfin.py          поддельный сервер Jellyfin (режимы 12 и 10.8) для тестов и разработки Фильмотеки
│   └── integration/              raid-loop.sh — мастер RAID на loop-устройствах; osk-sway.sh — экранная клавиатура в sway без экрана
└── docs/                         эта документация
```

## Решения

- **WebKitGTK вместо чистого GTK4.** Внешний вид прототипа (размытие фона `backdrop-filter`, анимации,
  шрифты) переносится без переделки. Цена — больше памяти (≈ 300–500 МБ против 80–150 МБ у чистого GTK4)
  и пакет `gir1.2-webkit-6.0`.
- **Preact + htm без сборки.** Шаблоны прототипа (`<sc-if>`, `<sc-for>`, `{{…}}`) переведены в обычный JS
  почти один к одному; Node.js и сборщик не нужны, файлы лежат в репозитории (≈ 15 КБ).
- **Сцена с масштабированием.** Интерфейс рисуется на полотне в «точках сцены» (высота 720), ширина которого в адаптивном режиме повторяет пропорции экрана (`stage.js`); всё полотно масштабируется одним коэффициентом, поэтому чёткость на 4K не теряется.
- **Без внешних зависимостей Python.** Только стандартная библиотека и PyGObject из пакетов Ubuntu.
- **Экранная клавиатура как метод ввода Wayland, а не часть лаунчера.** Страница лаунчера не может печатать в другие
  окна, Wayland это запрещает. Метод ввода (`input-method-v2`) получает поле любой программы с `text-input-v3`.
  Готовые squeekboard и wvkbd рассчитаны на касание и мышь, пультом стрелками ими не пользоваться, поэтому своя.
