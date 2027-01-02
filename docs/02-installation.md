# 2. Установка

## Требования

| | |
|---|---|
| Система | Ubuntu Server 24.04 LTS или 26.04 LTS в минимальной сборке (в установщике Ubuntu — «Ubuntu Server (minimized)»; на других версиях не проверялось). Если в ней нет `git`: `sudo apt install git`. На 26.04 `sudo` — это sudo-rs: см. [AdGuard VPN](05-integrations.md#adguard-vpn) |
| Видео | Любая видеокарта с драйвером DRM/KMS (Intel UHD 630 подходит) |
| Память | Лаунчер в простое ≈ 300–500 МБ (оценка), Firefox в фоне — ещё столько же |
| Пользователь | Обычный пользователь (не root), от имени которого работает экран ТВ |

Docker, ZFS или mdadm и AdGuard VPN CLI необязательны: если чего-то нет, лаунчер покажет «нет», «не установлен» или «нет доступа».

### Рекомендуемое железо

Это не минимум, а рекомендация для плавной работы и комфорта.

| | | |
|---|---|---|
| Процессор | Intel Core i3 8-го поколения (i3-8100 и новее, со встроенной графикой) | Графика UHD 630 аппаратно декодирует H.264, HEVC и VP9 (8 и 10 бит), AV1 — нет; речь распознаётся почти мгновенно |
| Память | 8 ГБ DDR4 | Медиатека, фото и голосовая модель одновременно |
| Системный диск | SSD на 64 ГБ | Система и приложения; фильмы и фото — на отдельных дисках |

## Установка

```bash
git clone https://github.com/trpromin/slimhub.git
cd slimhub
sudo ./install.sh
sudo reboot
```

После перезагрузки пользователь, вызвавший `sudo`, автоматически входит на tty1, запускается sway, а в нём лаунчер.
Автовход включён по умолчанию; отключить его можно параметром `--no-autologin`.

### Что делает `install.sh`

1. Ставит пакеты: `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-webkit-6.0`, `sway`, `swayidle`, `foot`,
   `pipewire`, `wireplumber`, `pipewire-pulse`, `xdg-desktop-portal-wlr`, `dbus-user-session`, `polkitd`, `apparmor`, `docker.io`, `docker-compose-v2`, `cockpit`, `cockpit-storaged` (и `cockpit-networkmanager`, если работает NetworkManager), `intel-gpu-tools`, `mpv`, `fonts-inter`, `gstreamer1.0-plugins-bad`, `gstreamer1.0-libav` (звук и видео сайтов в киосках), `xkb-data` и `tzdata` (раскладки клавиатуры и часовые пояса), `systemd-timesyncd`, если нет ни его, ни chrony (синхронизация времени)
   Firefox (snap), если его ещё нет. [Киоски](05-integrations.md#киоск) открываются во встроенном окне WebKit, отдельный браузер для них не нужен. Затем: включает Cockpit, ставит AdGuard VPN через `install-vpn.sh`,
   запускает установщик Runtipi (`/opt/runtipi`). Jellyfin, Immich и другие серверные приложения ставятся в Runtipi,
   лаунчер сам добавляет их ярлыки; `install.sh` заранее готовит им доступ к видеокарте (`user-config`) и проверяет,
   где лежит медиатека ([Интеграции](05-integrations.md#приложения-runtipi-jellyfin-immich-и-другие)).
   Вместе с Runtipi освобождает порт 53 для AdGuard Home и Pi-hole: отключает заглушку `systemd-resolved`
   (сервер по-прежнему резолвит имена через DNS роутера). Не трогать — `--keep-dns-stub`.
   Каждый шаг отключается своим `--no-…`.
   Установка из интернета выполняется скриптами runtipi.io и AdGuard.
2. Копирует программу в `/opt/slimhub`, создаёт команды `/usr/local/bin/slimhub`, `slimhub-webapp` (окно-киоск), `slimhub-cinema`, `slimhub-osk` и `slimhub-remote` (привязка кнопок радиопульта), а также служебные `slimhub-autopause` (пауза фильма, когда плеер ушёл с экрана) и `slimhub-home-on-empty`; кладёт привязки радиопультов в `/etc/udev/hwdb.d/70-slimhub-remotes.hwdb`.
3. Устанавливает службу `slimhub.service` (systemd --user) и конфигурацию sway `/etc/slimhub/sway.conf`.
4. Записывает `~/.config/sway/config` со строкой `include /etc/slimhub/sway.conf` и автозапуском Firefox.
   Если файл уже был, старая версия сохраняется рядом как `config.before-slimhub.<дата>`.
5. Автовход на tty1 (`/etc/systemd/system/getty@tty1.service.d/slimhub-autologin.conf`, отключается `--no-autologin`)
   и запуск sway из `~/.profile` (блок между `# >>> slimhub >>>` и `# <<< slimhub <<<`). Если у пользователя
   есть `~/.bash_profile` или `~/.bash_login`, блок добавляется и туда: bash читает только первый из этих файлов,
   и без блока sway при входе не запустился бы.
6. Правило polkit `/etc/polkit-1/rules.d/50-slimhub.rules`: перезагрузка, выключение, Wi-Fi, часовой пояс, время и синхронизация времени без пароля.
7. Добавляет пользователя в группу `docker` (для списка контейнеров). После установки нужен перелогин или перезагрузка.
8. HDMI-CEC: пакеты `v4l-utils`, `inputattach`, `ir-keytable`, служба `slimhub-cec@.service` и правило udev
   `/etc/udev/rules.d/70-slimhub-cec.rules`. Адаптер Pulse-Eight можно подключить в любой момент — служба запустится сама
   (см. [Интеграции](05-integrations.md#пульт-телевизора-hdmi-cec)). Отключается `--no-cec`.
9. Wi-Fi: USB-адаптер в режиме «диска» (Realtek `0bda:1a2b`) переключает в режим Wi-Fi (`usb-modeswitch` и правило udev). Если есть адаптер, ставит `network-manager` и `cockpit-networkmanager`; NetworkManager управляет только Wi-Fi,
   проводная сеть остаётся у netplan/systemd-networkd. Подключение к сети — в лаунчере: Настройки → Подключения → «Wi-Fi» ([Интеграции](05-integrations.md#wi-fi)).
10. Bluetooth: если есть адаптер, ставит `bluez` и `libspa-0.2-bluetooth` (звук PipeWire на наушники и колонки), включает службу
   `bluetooth` и добавляет пользователя в группу `bluetooth`. Подключение устройств — в лаунчере: Настройки → Подключения →
   «Bluetooth» ([Интеграции](05-integrations.md#bluetooth)).

### Параметры

| Параметр | Назначение |
|---|---|
| `--user ИМЯ` | Пользователь экрана ТВ. По умолчанию тот, кто вызвал `sudo` |
| `--no-autologin` | Не настраивать автовход на tty1 и запуск sway (по умолчанию автовход включён; `--autologin` оставлен для совместимости) |
| `--no-sway-config` | Не трогать `~/.config/sway/config` (подключите `/etc/slimhub/sway.conf` сами) |
| `--no-docker-group` | Не добавлять в группу `docker`. Внимание: эта группа даёт права, равные root |
| `--no-firefox` | Не ставить Firefox |
| `--no-polkit` | Перезагрузка, выключение, Wi-Fi и смена времени будут спрашивать пароль (из лаунчера не сработают) |
| `--no-apt` | Не ставить пакеты, только файлы Slimhub |
| `--no-cockpit` | Не ставить Cockpit (веб-панель, `https://localhost:9090`) |
| `--no-vpn` | Не запускать `install-vpn.sh` (AdGuard VPN CLI и служба `slimhub-vpn`). Его можно запустить отдельно |
| `--no-cinema` (`--no-jellyfin`) | Не ставить mpv для [Фильмотеки](11-cinema.md) (ярлык «Кинотеатр»). Сервер Jellyfin это не затрагивает |
| `--no-music` | Не ставить модуль [Музыки](18-music.md) (библиотека yandex-music в `/opt/slimhub-music`) |
| `--no-runtipi` | Не ставить Runtipi (`/opt/runtipi`, порты 80/443) и не готовить `user-config` для его приложений |
| `--no-chromium` | Устарел и ничего не делает: Chromium больше не ставится, киоски открываются во встроенном окне WebKit |
| `--no-immich`, `--no-jellyfin-server`, `--media-dir` | Устарели и ничего не делают: Jellyfin и Immich ставятся в Runtipi, а Jellyfin видит `/mnt`, `/srv` и `/media` целиком |
| `--no-cec` | Не настраивать HDMI-CEC: пульт телевизора через USB-адаптер Pulse-Eight ([Интеграции](05-integrations.md#пульт-телевизора-hdmi-cec)) |
| `--no-ddc` | Не ставить `ddcutil` и доступ к DDC/CI: «выключи монитор» тогда гасит выход видеокарты ([Голосовой помощник](18-voice.md#телевизор-монитор-и-ресивер)) |
| `--no-backup` | Не ставить резервное копирование: пакеты `restic`, `rclone`, `nftables`, помощник `slimhub-backup`, правило sudo и расписание ([Резервные копии](13-backup.md)) |
| `--no-shares` | Не ставить [сетевые папки](14-shares.md) (пакеты `samba`, `samba-vfs-modules`, `avahi-daemon`, `wsdd2`, помощник `slimhub-shares`, правило sudo и таймер); уже установленные — выключить и убрать |
| `--no-files` | Не ставить [окно «Файлы» и просмотр USB-дисков](15-files.md) (помощник `slimhub-files` и правило sudo) |
| `--no-storage` | Не ставить [«Хранилища»](16-storage.md) — облака и диски для Фильмотеки (помощник `slimhub-storage`, таймер, правило sudo) |
| `--no-raid` | Не ставить мастер RAID (создание массива и замена диска в настройках лаунчера): пакеты `mdadm`, `smartmontools`, `rsync`, помощник `slimhub-raid` и правило sudo ([Интеграции](05-integrations.md#мастер-диски-и-raid-без-cockpit-и-консоли)) |
| `--no-osk` | Не ставить экранную клавиатуру `slimhub-osk` (пакеты `gir1.2-gtk-3.0`, `gir1.2-gtklayershell-0.1`, `python3-gi-cairo`, служба `slimhub-osk.service`) ([Интеграции](05-integrations.md#экранная-клавиатура)) |
| `--no-voice` | Не скачивать модель распознавания речи. Остальное (`sherpa-onnx`, `yt-dlp`, ночное обновление YouTube) ставится; модель можно выбрать позже в настройках ([Голосовой поиск](18-voice.md)) |
| `--no-dmi` | Не ставить помощника `slimhub-dmi` и `dmidecode`: число планок памяти для энергопотребления определяться не будет, считается 2 ([Интеграции](05-integrations.md#энергопотребление)) |
| `--no-rapl` | Не открывать датчик энергии процессора (RAPL) пользователю экрана ТВ: потребление процессора будет оценкой по загрузке. По умолчанию правило udev `/etc/udev/rules.d/60-slimhub-rapl.rules` даёт чтение `energy_uj` только основной группе этого пользователя ([Интеграции](05-integrations.md#энергопотребление)) |
| `--free-dns-port` | Освободить порт 53: отключить заглушку `systemd-resolved` (файл `/etc/systemd/resolved.conf.d/slimhub-no-stub.conf`), даже без Runtipi. С Runtipi это делается и без параметра: иначе AdGuard Home и Pi-hole из Runtipi не запускаются ([Диагностика](08-troubleshooting.md)). Если заглушка всё ещё занимает порт, установщик предупредит. `uninstall.sh` возвращает как было |
| `--keep-dns-stub` | Не отключать заглушку `systemd-resolved` (порт 53 остаётся занятым, DNS-серверы из Runtipi не запустятся). Если она была отключена прошлой установкой — вернуть |
| `--no-wifi` | Не ставить NetworkManager для Wi-Fi. По умолчанию ставится, только если есть адаптер Wi-Fi, и управляет только Wi-Fi ([Интеграции](05-integrations.md#wi-fi)) |
| `--no-bluetooth` | Не ставить BlueZ и не добавлять пользователя в группу `bluetooth`. По умолчанию ставится, только если есть адаптер Bluetooth ([Интеграции](05-integrations.md#bluetooth)) |
| `--software-cursor` / `--no-software-cursor` | Программный курсор мыши (`WLR_NO_HARDWARE_CURSORS=1` в `/etc/slimhub/sway.env`). В виртуальных машинах включается сам: аппаратный курсор там часто не виден. `--no-software-cursor` отключает |
| `--no-smart` | Не ставить контроль здоровья дисков (`slimhub-smart.timer`, пакет `smartmontools` для него). См. [Интеграции](05-integrations.md#здоровье-дисков-smart) |
| `--notify-url URL` | Адрес для уведомлений о дисках на телефон (ntfy или совместимый сервис); записывается в `/etc/slimhub/smart.json` |
| `--no-health-log` | Не ставить журналирование: по умолчанию `slimhub-health.timer` каждые 30 с пишет в журнал нагрузку, PSI и steal (`journalctl -t slimhub-health`), а журнал systemd хранится на диске (до 300 МБ). См. [Решение проблем](08-troubleshooting.md) |
| `--software-render` | Программная отрисовка лаунчера для виртуальных машин (VMware, VirtualBox): GTK через cairo (`GSK_RENDERER=cairo`), WebKit через Mesa llvmpipe (`LIBGL_ALWAYS_SOFTWARE=1`), без виртуального 3D-GPU. Около 5% ядра в простое |

### Без автовхода

Если установка шла с `--no-autologin`, войдите на tty1 под нужным пользователем и выполните `sway`.

## Обновление

```bash
cd slimhub
git pull
sudo ./install.sh
```

Повторный запуск безопасен: файлы заменяются, настройки пользователя (`~/.config/slimhub`) не трогаются,
блок в `~/.profile` и строка `include` не дублируются. Затем перезапустите лаунчер: кнопка питания →
«Перезапустить лаунчер» или `systemctl --user restart slimhub`.

## Удаление

```bash
sudo ./uninstall.sh            # программа, служба, автовход, polkit, include в конфиге sway
sudo ./uninstall.sh --purge    # плюс настройки пользователя ~/.config/slimhub и данные окон-приложений
```

Пакеты (sway, WebKitGTK, Firefox) и членство в группе `docker` не меняются.

## Что ставится, а что нужно поставить отдельно

`install.sh` ставит всё, кроме ZFS, если не указан соответствующий `--no-…`. Остальное можно поставить или переустановить вручную:

| Что | Зачем | Где описано |
|---|---|---|
| mpv | Плеер [Фильмотеки](11-cinema.md) (ярлык «Кинотеатр», команда `slimhub-cinema`) | [Фильмотека](11-cinema.md) |
| Docker + Runtipi | Магазин приложений: Jellyfin, Immich и др. Runtipi ставит `install.sh`, приложения — вы в Runtipi | [Интеграции](05-integrations.md#приложения-runtipi-jellyfin-immich-и-другие) |
| ZFS (`zfsutils-linux`) или mdadm | Хранилище данных, статус RAID | [Интеграции](05-integrations.md#raid) |
| AdGuard VPN | Статус и переключатель VPN. `sudo ./install-vpn.sh`, вход `sudo slimhub-vpn-cli login` | [Интеграции](05-integrations.md#adguard-vpn) |
| Cockpit | Ярлык «Сервер» (`https://localhost:9090`) | — |
