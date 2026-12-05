# 5. Интеграции

Каждая интеграция необязательна. Если компонента нет, лаунчер продолжает работать и показывает
«нет», «не установлен» или «нет доступа».

## Киоск

Веб-интерфейсы (Immich, Runtipi, Cockpit, Jellyfin) по умолчанию открываются киосками: окно браузера на весь
экран без вкладок, адресной строки и меню, у каждого сервиса свой рабочий стол.

**Почему Chromium, а не Firefox.** У Firefox режим `--kiosk` действует на весь браузер, а не на одно окно.
Если Firefox уже открыт обычным окном (а на столе 2 он работает в фоне), новый вызов с `--kiosk` откроет вкладку
в этом обычном окне. Для киоска пришлось бы держать отдельный профиль и отдельный процесс Firefox, а все
сервисы оказались бы вкладками одного окна, переключаться между которыми без панели нечем.
У Chromium и Google Chrome режим `--app=<адрес>` даёт именно то, что нужно: каждое окно без панелей, все окна
в одном процессе браузера, а sway разворачивает их на весь экран (правило для `app_id` вида
`chrome-localhost__-Default` в `/etc/slimhub/sway.conf`).

**Возврат к лаунчеру** не зависит от браузера: Home, «Домой» на пульте и Win перехватывает sway до того, как
клавиша попадёт в программу (`seat * shortcuts_inhibitor disable` не даёт программам на весь экран
отключить эти клавиши). Так же это работает в Firefox, Chromium и Chrome.

**Что ставится.** `install.sh` ставит Chromium (snap), если нет ни Chromium, ни Google Chrome, и кладёт политику
`slimhub.json` в `/etc/chromium-browser/policies/managed` (Chromium snap), `/etc/chromium/policies/managed`
(Chromium deb) и `/etc/opt/chrome/policies/managed` (Google Chrome):

| Политика | Зачем |
|---|---|
| `TranslateEnabled: false` | Не предлагать перевести страницу (параметрами командной строки это не отключается) |
| `DefaultBrowserSettingEnabled: false` | Не спрашивать про браузер по умолчанию |
| `BrowserSignin: 0` | Без входа в аккаунт Google |
| `MetricsReportingEnabled: false` | Без отправки статистики |
| `BackgroundModeEnabled: false` | Браузер завершается, когда закрыто последнее окно |

Политика действует на весь Chromium/Chrome этого компьютера, а не только на киоски.

**Параметры запуска** (`config.json → kiosk.flags`): `--password-store=basic` — без запроса пароля связки
ключей (в sway её нет), `--allow-insecure-localhost` — самоподписанный сертификат Cockpit на `localhost`
принимается без предупреждения. Для адресов вида `https://192.168.x.x` предупреждение будет: один раз нажмите
«Дополнительно → Перейти на сайт».

**Без Chromium** (`--no-chromium` или `kiosk.engine: "webkit"`) киоск открывается во встроенном окне WebKit
(`slimhub-webapp`). Вход и куки сохраняются в `~/.local/share/slimhub/webapp`, самоподписанные сертификаты
принимаются для адресов домашней сети. Совместимость с сайтами у WebKit ниже, чем у Chromium.

**Закрыть киоск** — Win+Q. После закрытия последнего окна на столе sway возвращает к лаунчеру.

## RAID

Источник выбирается в `config.json → storage.type`:

| Тип | Откуда данные | Занятое место |
|---|---|---|
| `zfs` | `zpool list`, `zpool status <пул>` | `zfs list -Hp -o used,avail <пул>` |
| `mdadm` | `/proc/mdstat` | `df` точки монтирования массива |
| `auto` (по умолчанию) | Сначала ZFS, если нет пулов — mdadm | |

Состояние:
- **в норме** — пул `ONLINE` / все диски массива `[UU]`;
- **деградирован · работает 1 из 2 дисков** — пул `DEGRADED`/`FAULTED` или в mdadm не хватает диска; виден
  и в строке состояния главного экрана красным;
- **не настроен** — ни ZFS, ни mdadm не найдены.

В «Информации о сервере» показывается тип и состав, например «ZFS mirror, 2 × 1 ТБ · tank».
Размер дисков определяется по `/sys/class/block/*/size`.

ZFS-зеркало из двух дисков:

```bash
sudo apt install zfsutils-linux
sudo zpool create -o ashift=12 tank mirror /dev/disk/by-id/ata-…1 /dev/disk/by-id/ata-…2
```

Команды `zpool status` и `zfs list` работают без root, отдельных прав не нужно.

## Docker

Список контейнеров берётся из Docker Engine API через UNIX-сокет (`GET /containers/json?all=1`), без docker CLI.
Нужно право чтения сокета — установщик добавляет пользователя в группу `docker`
(вступает в силу после нового входа, то есть после перезагрузки).

> Группа `docker` фактически даёт права root. Если это неприемлемо, установите с `--no-docker-group`:
> кнопка «Контейнеры» покажет «нет доступа», остальное работает.

Название приложения берётся из метки `com.docker.compose.project` (у приложений Runtipi это имя приложения).
Состояния: `running` → работает; `restarting`, `created` или `(unhealthy)` → перезапуск; остальное → остановлен.

## AdGuard VPN

Лаунчер показывает состояние AdGuard VPN и подключает или отключает его. Сам лаунчер `adguardvpn-cli`
не запускает: это делает отдельная служба **slimhub-vpn**, которую ставит `install-vpn.sh`.

### Установка

```bash
sudo ./install-vpn.sh          # входит в sudo ./install.sh, если не указан --no-vpn
```

Скрипт можно запускать повторно: уже сделанные шаги он пропускает, файлы обновляет.

1. Ставит `adguardvpn-cli` [официальным установщиком AdGuard](https://adguard-vpn.com/kb/adguard-vpn-for-linux/installation-and-setup/installation/)
   (`/opt/adguardvpn_cli`, ссылка `/usr/local/bin/adguardvpn-cli`), если он ещё не установлен.
2. Создаёт системного пользователя **`slimhub-vpn`** без пароля и входа в систему, каталог `/var/lib/slimhub-vpn`.
3. Ставит обёртку `/usr/local/sbin/slimhub-vpn-cli` и правило `/etc/sudoers.d/slimhub-vpn` (проверяется `visudo -c`). В Ubuntu 26.04 `sudo` — это sudo-rs, который не знает опций `!syslog` и `!pam_session`: тогда скрипт ставит то же правило без строки `Defaults`, а записи опроса (каждые 10 с) попадают в `auth.log`.
4. Ставит и запускает службу `slimhub-vpn.service`: HTTP только на `127.0.0.1:7381` (порт: `--port`).

**Скрипт не подключает VPN и не меняет сеть, DNS и файрвол.** Подключение — только по кнопке в лаунчере
или запросом к службе, и оно меняет маршруты и DNS всего сервера.

### Вход

Выполняется один раз вручную в терминале (на сервере, по ssh или в терминале Cockpit):

```bash
sudo slimhub-vpn-cli login      # ссылка с кодом устройства: открыть на телефоне или компьютере
sudo slimhub-vpn-cli status     # проверка: «VPN is disconnected» или «Connected to …»
```

Программа выводит ссылку вида `https://auth.adguard.io/device_code?user_code=XXXX-XXXX` и варианты
`b - Open link in browser`, `x - Cancel`. **Клавишу `b` не нажимайте**: программа работает от root на сервере,
браузера там нет, и «Opening link in browser...» ничего не откроет. Откройте ссылку на телефоне или компьютере
(в терминале Cockpit её можно выделить и скопировать), войдите в аккаунт AdGuard и подтвердите код. Терминал
не закрывайте: программа ждёт подтверждения и сама сообщит об успешном входе. Ссылка действует около 25 минут;
если время вышло — `x` и `sudo slimhub-vpn-cli login` заново.

Пароль вводится только на странице AdGuard, служба и лаунчер его не видят, не хранят и не пишут в журнал.
Вход сохраняется в `/var/lib/slimhub-vpn/adguard` (доступ только root), а не в домашней папке пользователя,
поэтому `adguardvpn-cli login` без обёртки для лаунчера не подойдёт. Эти же команды показывает диалог «?»
рядом с VPN в лаунчере (Настройки → Система); там же кнопка «Терминал в Cockpit».

Если раньше вход выполнялся обычным `adguardvpn-cli login`, повторите его через `sudo slimhub-vpn-cli login`.
Старые данные в `~/.local/share/adguardvpn-cli` не удаляются.

Через обёртку администратор может выполнить любую команду `adguardvpn-cli` с данными службы, например
`sudo slimhub-vpn-cli list-locations 10` или `sudo slimhub-vpn-cli config set-mode tun`.

### Права: почему root и как он ограничен

Для туннеля `adguardvpn-cli` требует root: без прав программа отвечает
«Insufficient rights, please try running the command with `sudo -E`». Поэтому права разделены так:

| Кто | Права | Что может |
|---|---|---|
| Служба `slimhub-vpn` (HTTP API) | Обычный системный пользователь | Принимать запросы на 127.0.0.1 и вызывать обёртку через `sudo -n` |
| `sudo` (`/etc/sudoers.d/slimhub-vpn`) | Только `slimhub-vpn-cli status`, `disconnect`, `list-locations`, `connect`, `connect -l *` | Ничего другого: ни shell, ни сам `adguardvpn-cli`, ни `login` |
| Обёртка `slimhub-vpn-cli` (root) | Для службы — ровно четыре действия без лишних аргументов, место проверяется по шаблону | Запускает `adguardvpn-cli` списком аргументов, `HOME=/var/lib/slimhub-vpn/adguard` |
| `adguardvpn-cli` и туннель | root | Маршруты, DNS, устройство tun |

Записи `sudo` от службы (опрос каждые 10 с) не попадают в `auth.log` (`!syslog, !pam_session` только для этих команд).

### API службы

Только `127.0.0.1`. Запросы с заголовком `Origin` (из браузера) и с чужим `Host` отклоняются (403),
поэтому страницы в киосках и браузере управлять VPN не могут.

**GET /api/vpn** — состояние прямо сейчас (каждый запрос вызывает `adguardvpn-cli status`, без кэша):

```bash
curl -s http://127.0.0.1:7381/api/vpn
```
```json
{"state": "connected", "installed": true, "logged_in": true, "connected": true,
 "location": "FRANKFURT", "mode": "TUN", "error": null}
```

| `state` | Когда |
|---|---|
| `not_installed` | `adguardvpn-cli` не установлен |
| `not_logged_in` | «You are not logged in» или «Your session has expired» |
| `connected` | «Connected to <место> in <режим> mode» |
| `disconnected` | «VPN is disconnected» |
| `error` | Другой ответ, нет ответа за 8 с, нет прав sudo. Текст — в `error` |

**POST /api/vpn** — подключить или отключить:

```bash
curl -s -X POST -H 'Content-Type: application/json' -d '{"action":"connect"}' http://127.0.0.1:7381/api/vpn
curl -s -X POST -H 'Content-Type: application/json' -d '{"action":"connect","location":"Frankfurt"}' http://127.0.0.1:7381/api/vpn
curl -s -X POST -H 'Content-Type: application/json' -d '{"action":"disconnect"}' http://127.0.0.1:7381/api/vpn
```

Ответ: `{"ok": true|false, "action", "error", "vpn": {…состояние после действия…}}`.

| Код | Когда |
|---|---|
| 200 | Выполнено (для `disconnect` и когда VPN уже был отключён) |
| 400 | Любое действие, кроме `connect`/`disconnect`; лишние поля; `location` не латиницей, длиннее 64 символов или у `disconnect`; не JSON |
| 409 | Вход не выполнен |
| 503 | `adguardvpn-cli` не установлен |
| 504 | Нет ответа за 10 с (подключение может завершиться в фоне — проверьте GET) |
| 502 | Другая ошибка `adguardvpn-cli` |

`location` — город, страна или ISO-код (как в `adguardvpn-cli connect -l`). Без `location` подключается
к последнему месту.

**GET /api/vpn/locations** — доступные места с пингом (`adguardvpn-cli list-locations` в момент запроса,
порядок программы — по пингу). Места, помеченные программой `PREMIUM` (недоступны на бесплатном тарифе),
в список не попадают, их число — в `premium_hidden`:

```json
{"ok": true, "premium_hidden": 41, "error": null, "locations": [
  {"iso": "DE", "country": "Germany", "city": "Frankfurt", "ping": 24, "connect": "Frankfurt"},
  {"iso": "NL", "country": "Netherlands", "city": "Amsterdam", "ping": 31, "connect": "Amsterdam"}]}
```

`connect` — значение для `POST {"action":"connect","location": …}`. Если название страны длиннее колонки таблицы
и город нельзя выделить однозначно, там ISO-код. Коды ответа как у POST (409 — нет входа, 504 — нет ответа за 10 с).

### В лаунчере

- Строка состояния: «VPN ● подключён / выключен / нет входа / не установлен / ошибка».
- Строка «Интернет» на вкладке «Система»: «доступен · через VPN», когда VPN подключён.
- Настройки → Система → AdGuard VPN: переключатель, кнопка «?» и строка **«Страна подключения»**. Кнопка
  открывает диалог «Страна VPN»: список доступных серверов из `list-locations` с пингом на каждой кнопке
  (зелёный до 60 мс, оранжевый до 150 мс, красный дальше), отсортированный по пингу, и вариант «Как в прошлый раз».
  Выбор сохраняется в настройках; если VPN включён, он сразу переподключается к выбранному месту.
  Страны показываются по-русски по ISO-коду, города — как у AdGuard.
- Строка состояния главного экрана при подключении показывает страну.
- Без входа переключатель и выбор страны открывают диалог «?».
- Состояние приходит в событии `stats` (поле `vpn`), опрос службы раз в 10 с.

### Остановка и удаление

`sudo systemctl stop slimhub-vpn` останавливает только API: туннель продолжает работать (`KillMode=process`).
Отключить VPN — переключателем или `sudo slimhub-vpn-cli disconnect`. Удаление вручную:

```bash
sudo slimhub-vpn-cli disconnect
sudo systemctl disable --now slimhub-vpn
sudo rm /etc/systemd/system/slimhub-vpn.service /etc/sudoers.d/slimhub-vpn /usr/local/sbin/slimhub-vpn-cli
sudo rm -r /usr/local/lib/slimhub-vpn /var/lib/slimhub-vpn
sudo userdel slimhub-vpn
curl -fsSL https://raw.githubusercontent.com/AdguardTeam/AdGuardVPNCLI/master/scripts/release/install.sh | sudo sh -s -- -u   # удалить adguardvpn-cli
```

### Локальная сеть мимо VPN

Чтобы телефоны в домашней сети видели Samba, Immich и Jellyfin, локальные адреса (192.168.x.x) и сети Docker
должны идти мимо VPN — настраивается исключениями AdGuard VPN CLI (`sudo slimhub-vpn-cli site-exclusions --help`).
Удалённый доступ к серверу из интернета через VPN-провайдера не работает; для этого нужен отдельный
Tailscale или WireGuard.

## Погода

[Open-Meteo](https://open-meteo.com) без ключа API: город → координаты через геокодер Open-Meteo,
затем текущая температура и код погоды (WMO). Запрос идёт из Python, каждые 30 минут и сразу после
смены города или единиц. Иконка и описание («облачно», «небольшой дождь», …) — по коду WMO.

Погода загружается в отдельном потоке (`WeatherFeed` в `weather.py`), который стартует вместе с приложением, раньше окна
и страницы лаунчера. Поэтому к показу лаунчера погода обычно уже есть. Если сети ещё нет (сервер только загрузился)
или Open-Meteo не ответил, попытки повторяются через 3, 6, 12, 24, 48 и затем каждые 60 секунд, а не ждут 30 минут.
Последнее удачное значение хранится в `~/.cache/slimhub/weather.json`: сразу после запуска показывается оно (если не старше
6 часов и город с единицами те же), а свежее приходит следом. Если обновление не удалось, на экране остаётся
прежнее значение.

## Питание

| Кнопка | Команда | Права |
|---|---|---|
| Перезапустить лаунчер | `systemctl --user restart slimhub.service` | Не нужны |
| Перезагрузка | `systemctl reboot` | Правило polkit `/etc/polkit-1/rules.d/50-slimhub.rules` |
| Выключение | `systemctl poweroff` | То же |

Программы, запущенные из лаунчера, работают в отдельных scope-юнитах systemd (`systemd-run --user --scope`)
и не закрываются при перезапуске лаунчера.

## Сон экрана

Лаунчер держит процесс `swayidle -w timeout <N> 'swaymsg "output * power off"' resume 'swaymsg "output * power on"'`
и перезапускает его при смене настройки «Выключать экран после». Плееры (mpv, Jellyfin Desktop) и Firefox
при воспроизведении видео ставят блокировку простоя Wayland, и экран не гаснет. Включить экран — любой клавишей.

## Cockpit

Веб-панель сервера на `https://localhost:9090` (ярлык «Сервер»). `install.sh` ставит Cockpit без рекомендуемых
пакетов и добавляет модули явно:

| Пакет | Что даёт | Когда ставится |
|---|---|---|
| `cockpit` | Обзор, журналы, службы, терминал, пользователи | Всегда (если нет `--no-cockpit`) |
| `cockpit-storaged` | Раздел «Хранилище»: диски, разделы, mdadm-массивы, SMART | Всегда |
| `cockpit-networkmanager` | Раздел «Сеть», подключение к Wi-Fi | Если есть адаптер Wi-Fi (вместе с NetworkManager) или NetworkManager уже работает |

Пакета `cockpit-networkd` в Ubuntu нет. Раздел «Сеть» в Cockpit управляет только NetworkManager, а Ubuntu Server
по умолчанию настраивает сеть через netplan и systemd-networkd.

### Wi-Fi

Если на сервере есть адаптер Wi-Fi, `install.sh` ставит NetworkManager и `cockpit-networkmanager`, но отдаёт
NetworkManager **только Wi-Fi** (`/etc/NetworkManager/conf.d/90-slimhub-wifi-only.conf`,
`unmanaged-devices=*,except:type:wifi`). Проводная сеть остаётся у systemd-networkd (netplan): SSH, Docker и мосты
контейнеров не затрагиваются. Файл кладётся до установки пакета, поэтому при первом запуске NetworkManager
проводной интерфейс не берёт. Отключить: `--no-wifi`. Адаптер подключили позже — запустите `sudo ./install.sh` снова.

Подключение: Cockpit → «Сеть» → интерфейс Wi-Fi → выбрать сеть, ввести пароль. NetworkManager сохраняет подключение
в netplan (`/etc/netplan/90-NM-*.yaml`) и подключается к сети сам после перезагрузки. Без браузера:

```bash
nmcli device wifi list
sudo nmcli device wifi connect "Имя сети" --ask
nmcli device status          # проводной интерфейс — «unmanaged», Wi-Fi — «connected»
```

Если подключены и кабель, и Wi-Fi, основным остаётся кабель: у его маршрута меньше метрика.

Пулы ZFS модуль дисков не показывает: их состояние видно в лаунчере (Настройки → Система) и командой `zpool status`.
Для работы с файлами через браузер есть отдельный модуль `cockpit-files` (`sudo apt install cockpit-files`).

## Jellyfin Server

Сервер медиатеки работает в Docker по той же схеме, что Immich: свой `docker-compose.yml` в `/opt/jellyfin`.
`install.sh` разворачивает его, если не указан `--no-jellyfin-server`. Веб-интерфейс и приложения — порт 8096,
ярлык «Медиатека» в лаунчере ведёт на `http://localhost:8096`.

### Что где лежит

| Путь на хосте | В контейнере | Что |
|---|---|---|
| `/opt/jellyfin/docker-compose.yml` | — | Описание сервиса. Повторный `install.sh` его не перезаписывает |
| `/opt/jellyfin/docker-compose.override.yml` | — | Проброс `/dev/dri` и группа `render`. Создаётся, только если есть `/dev/dri/renderD128` |
| `/opt/jellyfin/.env` | — | `PUID`, `PGID`, `TZ`, `CACHE_DIR`, `RENDER_GID` |
| `/opt/jellyfin/config` | `/config` | Настройки и база библиотек (системный SSD) |
| `/opt/jellyfin/cache` | `/cache` | Кэш: временные файлы транскодирования, обложки, миниатюры (SSD) |
| `/mnt`, `/srv`, `/media` | те же пути, **только чтение** | Корни дисков: всё, что смонтировано внутри, видно Jellyfin |

Контейнер работает от имени пользователя ТВ (`PUID`/`PGID`), не от root.

### Медиатеки: выбор папок в веб-интерфейсе

Отдельный путь к медиатеке при установке не задаётся. Jellyfin видит корни дисков `/mnt`, `/srv` и `/media`
под теми же путями, что на сервере, и папки выбираются мышкой или пультом:

1. Откройте ярлык «Медиатека» (`http://localhost:8096`) → **Панель управления → Медиатеки → Добавить медиатеку**.
2. Выберите тип (фильмы, сериалы, музыка) и нажмите **«+»** у «Папки».
3. Перейдите в нужную папку, например `/mnt/raid/Фильмы`, и сохраните.

Смонтируйте RAID внутри одного из корней: `/mnt/raid` (mdadm или ZFS с `mountpoint=/mnt/raid`), `/srv/…`
или `/media/…`. Пул ZFS по умолчанию монтируется в `/<имя пула>` (например, `/tank`) — этого пути Jellyfin
не видит. Перенесите его: `sudo zfs set mountpoint=/mnt/tank tank`.

Диски, смонтированные после запуска Jellyfin (USB-диск, RAID после обслуживания), появляются в контейнере
сами — для корней включено распространение монтирований (`propagation: rslave`).

Всё подключено только для чтения: Jellyfin не может удалить или испортить файлы. Поэтому в настройках медиатек
не включайте сохранение обложек и NFO «рядом с медиафайлами»: они хранятся в `/config`.

Нужна ещё папка вне этих корней — добавьте её в `volumes` в `docker-compose.yml` по образцу (`source` и `target`
одинаковые, `read_only: true`) и выполните `cd /opt/jellyfin && sudo docker compose up -d`.

**Переход с прошлой версии.** Раньше Jellyfin видел одну папку (`MEDIA_DIR` из `.env`) как `/media`.
Если `docker-compose.yml` не меняли вручную, `install.sh` заменит его новым (старый сохранится рядом как
`docker-compose.yml.before-roots.<дата>`) и перезапустит контейнер. Медиатеки, добавленные из `/media/…`,
после этого укажите заново по путям сервера. Строка `MEDIA_DIR` в `.env` больше не используется.
Если файл меняли вручную, установщик его не трогает.

### Аппаратное транскодирование Intel Quick Sync (QSV)

Встроенная графика i3-9100 — Intel UHD 630 (Coffee Lake, поколение Gen 9.5). Официальный образ Jellyfin уже
содержит драйверы Intel и OpenCL, на хосте ставить ничего не нужно.

**1. Проверить устройство и группу на хосте:**

```bash
ls -l /dev/dri                              # должен быть renderD128
getent group render | cut -d: -f3           # GID группы render, он записан в .env как RENDER_GID
```

**2. Проверить кодеки внутри контейнера:**

```bash
sudo docker exec -it jellyfin /usr/lib/jellyfin-ffmpeg/vainfo
```

В списке должны быть `VAProfileH264…`, `VAProfileHEVCMain`, `VAProfileHEVCMain10` с `VAEntrypointVLD` (декодирование)
и `VAEntrypointEncSlice` (кодирование).

**3. Настроить Jellyfin:** Панель управления → Воспроизведение → Транскодирование.

| Настройка | Значение для UHD 630 |
|---|---|
| Аппаратное ускорение | Intel QuickSync (QSV) |
| Устройство QSV | `/dev/dri/renderD128` |
| Аппаратное декодирование | H264, HEVC, HEVC 10bit, VP9, VP9 10bit, MPEG2, VC1. **Не включать** AV1 и HEVC RExt |
| Аппаратное кодирование | Включить |
| Кодирование в HEVC | По желанию (для клиентов с поддержкой HEVC) |
| Intel Low-Power кодировщик (H.264 / HEVC) | **Выключить** |
| Тональная компрессия (tone mapping) | Включить — для HDR-фильмов на SDR-экранах |

Пояснения:
- для UHD 630 документация Jellyfin рекомендует QSV и аппаратное H.264 и HEVC (8 и 10 бит); AV1 эта графика не
  декодирует, его поддержка начинается с Gen 12;
- VP9, MPEG2 и VC1 в документации Jellyfin не перечислены. Включайте их, только если они есть в выводе `vainfo`;
- Low-Power кодировщик на Gen 9.5 требует прошивки GuC/HuC (`options i915 enable_guc=2`). По документации это нужно
  только для Jasper Lake / Elkhart Lake или для ускорения tone mapping через OpenCL, поэтому здесь он выключен;
- Intel постепенно прекращает поддержку QSV (MediaSDK) на старых поколениях в Linux. Если после обновления
  QSV перестанет работать, выберите **VA-API** с тем же устройством и тем же набором кодеков.

**4. Проверить под нагрузкой:** запустите фильм с транскодированием (в клиенте выберите меньшее качество) и на хосте:

```bash
sudo intel_gpu_top
```

Загрузка движка **Video** означает, что QSV декодирует и кодирует, **VideoEnhance** — масштабирование и tone mapping.
В журнале транскодирования (Панель управления → Журналы, файл `FFmpeg.Transcode-…`) должны встречаться `qsv` или `vaapi`.

### Jellyfin через Runtipi вместо отдельного compose

Runtipi тоже может поставить Jellyfin. Тогда установите Slimhub с `--no-jellyfin-server`, иначе оба займут порт 8096.
Пробросить `/dev/dri` в приложение Runtipi можно своим compose-файлом в `user-config`:

```yaml
# /opt/runtipi/user-config/migrated/jellyfin/docker-compose.yml
services:
  jellyfin:
    devices:
      - /dev/dri:/dev/dri
    group_add:
      - "992"          # GID группы render: getent group render | cut -d: -f3
    volumes:
      - /mnt:/mnt:ro
```

```bash
cd /opt/runtipi
sudo ./runtipi-cli app stop jellyfin:migrated
sudo ./runtipi-cli app start jellyfin:migrated
```

`migrated` — имя стандартного магазина приложений. Свои файлы в `user-config` переживают обновления Runtipi,
а стандартные файлы приложений перезаписываются. Документация Runtipi показывает такой переопределяющий файл
на примере `volumes`; `devices` и `group_add` задаются в том же блоке `services`. Проверьте результат командой
`sudo docker exec -it <контейнер jellyfin> ls -l /dev/dri`.

## Jellyfin Desktop

Ярлык «Кинотеатр» по умолчанию запускает Flatpak-версию нового клиента Jellyfin Desktop (плеер на mpv,
аппаратное декодирование, прямой вывод звука на ресивер):

```bash
sudo apt install flatpak
sudo flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
sudo flatpak install flathub org.jellyfin.JellyfinDesktop
```

Если используете другой клиент, поменяйте команду ярлыка: удалите «Кинотеатр» и добавьте программу
через «+ Программа», или измените `defaults.js` (см. [Настройка](04-configuration.md#заводские-ярлыки)).

## Пульт телевизора (HDMI-CEC)

Пульт телевизора управляет лаунчером и программами через HDMI-CEC. Видеокарты ПК обычно не передают CEC,
поэтому нужен USB-адаптер **Pulse-Eight USB-CEC**. `install.sh` всё готовит заранее, адаптер можно подключить
в любой момент, перезагрузка не нужна.

### Подключение

1. Кабель HDMI идёт через адаптер: разъём HDMI сервера → вход адаптера, выход адаптера → телевизор.
2. USB-кабель адаптера — в любой USB-порт сервера.
3. На телевизоре включите HDMI-CEC: Samsung — Anynet+, LG — SimpLink, Sony — Bravia Sync,
   Philips — EasyLink, Panasonic — VIERA Link, остальные — HDMI-CEC или CEC.

Правило udev узнаёт адаптер (USB `2548:1001` или `2548:1002`) и запускает `slimhub-cec@ttyACM0.service`, при отключении
служба останавливается. Служба:

- подключает адаптер к драйверу ядра `pulse8-cec` (`inputattach --pulse8-cec`), появляется `/dev/cecN`;
- берёт физический адрес CEC из EDID телевизора (разъём HDMI, через который идёт адаптер) и следит за ним:
  если ТВ включили позже или переставили кабель, адрес обновится;
- регистрирует сервер у телевизора как проигрыватель «Slimhub» (`cec-ctl --playback`) и объявляет его
  активным источником: включённый ТВ переключится на этот вход;
- загружает раскладку кнопок `/etc/slimhub/cec-keymap.toml`;
- запускает `cec-follower`: он отвечает на запросы телевизора (состояние меню, питание). Части телевизоров
  без этих ответов не передают кнопки.

### Кнопки

| Кнопка пульта | Клавиша | Действие |
|---|---|---|
| ↑ ↓ ← → | стрелки | Выбор |
| OK, Enter | Enter | Открыть, нажать |
| Back / Return / Exit | Back (XF86Back) | «Назад»: на уровень ниже (в лаунчере), назад в браузере |
| Home / Root Menu | XF86HomePage | Вернуться к лаунчеру (правило sway, работает из любой программы) |
| Setup Menu, Contents Menu, Options | Menu | Настройки лаунчера |
| Красная | F2 | Настройки лаунчера |
| Синяя, зелёная, жёлтая | F1, F3, F4 | — |
| Channel + / − | Page Up / Page Down | Листание в браузере и программах |
| Цифры | 0–9 | Ввод цифр |
| Play, Pause, Stop, ⏪, ⏩, ⏮, ⏭ | клавиши мультимедиа | Управление воспроизведением (Jellyfin, браузер) |

Какие кнопки передаются, решает телевизор: многие не передают громкость (её регулирует сам ТВ),
а цветные и мультимедийные кнопки — только части моделей.

### Настройки

`/etc/slimhub/cec.conf` (создаётся один раз, при обновлении не перезаписывается):

| Параметр | По умолчанию | Значение |
|---|---|---|
| `OSD_NAME` | `Slimhub` | Имя в списке источников ТВ (до 14 символов) |
| `CONNECTOR` | `auto` | Разъём видеокарты, например `card1-HDMI-A-2` (`ls /sys/class/drm`); `auto` — первый подключённый HDMI |
| `PHYS_ADDR` | `auto` | Физический адрес, например `2.0.0.0` (вход HDMI 2 телевизора); `auto` — из EDID |
| `ACTIVE_SOURCE` | `1` | Переключать включённый ТВ на вход сервера при подключении адаптера и загрузке |
| `WAKE_TV` | `0` | `1` — включать телевизор при подключении адаптера и загрузке сервера |
| `FOLLOWER` | `1` | Отвечать на запросы ТВ (`cec-follower`) |
| `KEYMAP` | `/etc/slimhub/cec-keymap.toml` | Раскладка кнопок. Свою кладите в отдельный файл: стандартная перезаписывается при обновлении |

После правки: `sudo systemctl restart 'slimhub-cec@*'`.

### Проверка

```bash
systemctl status 'slimhub-cec@*'          # служба запущена, когда адаптер подключён
journalctl -u 'slimhub-cec@*' -b          # подключение, физический адрес, раскладка
cec-ctl -d /dev/cec0 -S                   # устройства CEC: телевизор и «Slimhub»
sudo evtest                               # выберите устройство пульта и нажимайте кнопки: какие коды приходят
sudo ir-keytable -t -s rc0                # то же на уровне CEC: коды кнопок (scancode) для своей раскладки
```

## Звук через HDMI

PipeWire ставится установщиком и запускается для пользователя автоматически. Выбрать выход HDMI:

```bash
wpctl status                 # список устройств, номер выхода HDMI
wpctl set-default <номер>
```
