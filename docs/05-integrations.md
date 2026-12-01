# 5. Интеграции

Каждая интеграция необязательна. Если компонента нет, лаунчер продолжает работать и показывает
«нет», «не установлен» или «нет доступа».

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
