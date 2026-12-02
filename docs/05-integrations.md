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

Используется AdGuard VPN CLI. Установка и вход — по [инструкции AdGuard](https://adguard-vpn.com/kb/adguard-vpn-for-linux/):

```bash
curl -fsSL https://raw.githubusercontent.com/AdguardTeam/AdGuardVPNCLI/master/scripts/release/install.sh | sh -s -- -v
adguardvpn-cli login
adguardvpn-cli config set-mode TUN
```

Лаунчер вызывает команды из `config.json → vpn` и читает вывод `status` («Connected to …» — подключён).

**Права.** Режим TUN (VPN для всей системы) требует прав администратора, поэтому из лаунчера
`adguardvpn-cli connect` без пароля не сработает. Вариант — разрешить только эти команды через sudo:

```bash
sudo visudo -f /etc/sudoers.d/slimhub-vpn
```
```
ИМЯ_ПОЛЬЗОВАТЕЛЯ ALL=(root) NOPASSWD: /usr/local/bin/adguardvpn-cli connect, /usr/local/bin/adguardvpn-cli disconnect, /usr/local/bin/adguardvpn-cli status
```

и в `~/.config/slimhub/config.json`:

```json
{ "vpn": {
    "status": "sudo -n adguardvpn-cli status",
    "connect": "sudo -n adguardvpn-cli connect",
    "disconnect": "sudo -n adguardvpn-cli disconnect" } }
```

Путь к `adguardvpn-cli` проверьте командой `which adguardvpn-cli`.

**Локальная сеть мимо VPN.** Чтобы телефоны в домашней сети видели Samba, Immich и Jellyfin, локальные
адреса (192.168.x.x) и сети Docker должны идти мимо VPN — настраивается исключениями AdGuard VPN CLI.
Удалённый доступ к серверу из интернета через VPN-провайдера не работает; для этого нужен отдельный
Tailscale или WireGuard.

## Погода

[Open-Meteo](https://open-meteo.com) без ключа API: город → координаты через геокодер Open-Meteo,
затем текущая температура и код погоды (WMO). Запрос идёт из Python, каждые 30 минут и сразу после
смены города или единиц. Иконка и описание («облачно», «небольшой дождь», …) — по коду WMO.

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
| `cockpit-networkmanager` | Раздел «Сеть» | Только если работает NetworkManager |

Пакета `cockpit-networkd` в Ubuntu нет. Раздел «Сеть» в Cockpit управляет только NetworkManager, а Ubuntu Server
по умолчанию настраивает сеть через netplan и systemd-networkd. На таком сервере раздел показал бы
«NetworkManager не запущен», поэтому модуль не ставится; сеть настраивается в `/etc/netplan/*.yaml`.
Если переведёте сервер на NetworkManager (`renderer: NetworkManager` в netplan), повторите `sudo ./install.sh`.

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
| `/opt/jellyfin/.env` | — | `PUID`, `PGID`, `TZ`, `MEDIA_DIR`, `CACHE_DIR`, `RENDER_GID` |
| `/opt/jellyfin/config` | `/config` | Настройки и база библиотек (системный SSD) |
| `/opt/jellyfin/cache` | `/cache` | Кэш: временные файлы транскодирования, обложки, миниатюры (SSD) |
| `MEDIA_DIR`, по умолчанию `/srv/media` | `/media`, **только чтение** | Фильмы, сериалы, музыка |

Контейнер работает от имени пользователя ТВ (`PUID`/`PGID`), не от root. Медиатека подключена только для чтения:
Jellyfin не может удалить или испортить файлы. Поэтому в настройках библиотек не включайте сохранение обложек
и NFO «рядом с медиафайлами»: они хранятся в `/config`.

Медиатека на RAID: смонтируйте массив (например, в `/srv/media` или `/mnt/raid/media`), укажите путь
в `.env` и перезапустите:

```bash
sudo nano /opt/jellyfin/.env          # MEDIA_DIR=/mnt/raid/media
cd /opt/jellyfin && sudo docker compose up -d
```

При установке путь задаётся сразу: `sudo ./install.sh --media-dir /mnt/raid/media`. Если указанный каталог лежит
на системном диске, установщик предупредит: обычно это значит, что RAID ещё не смонтирован.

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
      - /mnt/raid/media:/media:ro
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

## Звук через HDMI

PipeWire ставится установщиком и запускается для пользователя автоматически. Выбрать выход HDMI:

```bash
wpctl status                 # список устройств, номер выхода HDMI
wpctl set-default <номер>
```
