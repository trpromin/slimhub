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
