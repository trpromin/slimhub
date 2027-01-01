#!/usr/bin/env bash
# Slimhub — установка на Ubuntu 24.04 и 26.04 LTS прямо из клона репозитория.
#
#   git clone https://github.com/trpromin/slimhub.git
#   cd slimhub
#   sudo ./install.sh
#
# Автовход на tty1 и запуск sway включены по умолчанию (отключить: --no-autologin).
# Повторный запуск обновляет установку (git pull && sudo ./install.sh). Параметры запоминаются
# в /etc/slimhub/install.args; забыть их: --reset-options. Обновление из лаунчера — docs/20-releases.md.
set -euo pipefail

PREFIX=/opt/slimhub
ETC=/etc/slimhub
BIN=/usr/local/bin
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

USER_NAME="${SUDO_USER:-}"
AUTOLOGIN=1
SWAY_CONFIG=1
DOCKER_GROUP=1
FIREFOX=1
POLKIT=1
APT=1
SOFTWARE_RENDER=0
SOFTWARE_CURSOR=auto
HEALTH_LOG=1
COCKPIT=1
VPN=1
CINEMA=1
MUSIC=1
RUNTIPI=1
CEC=1
DDC=1
WIFI=1
BLUETOOTH=1
FREE_DNS_PORT=auto   # auto — освободить порт 53, если ставится Runtipi (там AdGuard Home и Pi-hole)
RAID=1
SMART=1
NOTIFY_URL=""
BACKUP=1
SHARES=1
FILES=1
STORAGE=1
OSK=1
VOICE=1
RAPL=1
DMI=1

usage() {
  cat <<EOF
Использование: sudo ./install.sh [параметры]

  --user ИМЯ          пользователь, под которым работает экран ТВ (по умолчанию тот, кто вызвал sudo)
  --no-autologin      не настраивать автовход на tty1 и запуск sway (по умолчанию автовход включён)
  --autologin         то же, что по умолчанию (оставлено для совместимости)
  --no-sway-config    не трогать ~/.config/sway/config
  --no-docker-group   не добавлять пользователя в группу docker (список контейнеров будет недоступен)
  --no-firefox        не устанавливать Firefox
  --no-polkit         не разрешать перезагрузку, выключение и управление Wi-Fi без пароля
  --no-apt            не устанавливать пакеты (только файлы Slimhub)
  --no-cockpit        не устанавливать Cockpit (веб-панель сервера, порт 9090)
  --no-vpn            не устанавливать AdGuard VPN (adguardvpn-cli и служба slimhub-vpn, см. install-vpn.sh)
  --no-cinema         не ставить mpv для «Фильмотеки» (ярлык «Кинотеатр»: ТВ-оболочка для Jellyfin); --no-jellyfin — то же
  --no-music          не ставить модуль «Музыки» (библиотека yandex-music в /opt/slimhub-music)
  --no-runtipi        не устанавливать Runtipi (магазин приложений: Jellyfin, Immich и др., порты 80/443)
  --no-cec            не настраивать HDMI-CEC (пульт телевизора через USB-адаптер Pulse-Eight)
  --no-ddc            не ставить управление питанием монитора по DDC/CI (ddcutil; голосом «выключи монитор»
                      тогда гасит выход видеокарты)
  --no-wifi           не ставить NetworkManager для Wi-Fi (подключение к Wi-Fi из лаунчера)
  --no-bluetooth      не ставить BlueZ (подключение пультов, клавиатур и наушников по Bluetooth из лаунчера)
  --no-raid           не ставить мастер RAID (создание массива и замена диска в настройках лаунчера, помощник slimhub-raid)
  --no-backup         не ставить резервное копирование (restic, rclone, помощник slimhub-backup, расписание)
  --no-shares         не ставить сетевые папки (Samba, wsdd2, avahi, помощник slimhub-shares)
  --no-files          не ставить окно «Файлы» и просмотр USB-дисков (помощник slimhub-files)
  --no-storage        не ставить «Хранилища» (облака и диски для Фильмотеки и копий, помощник slimhub-storage)
  --no-osk           не ставить экранную клавиатуру slimhub-osk (поля ввода во всех программах)
  --no-voice          не скачивать модель распознавания речи (около 500 МБ); остальное ставится, модель можно выбрать в настройках
  --no-dmi            не ставить помощника slimhub-dmi (число планок памяти для энергопотребления: без него считается 2)
  --no-rapl           не открывать пользователю датчик энергии процессора (RAPL): потребление процессора будет оценкой
  --free-dns-port     освободить порт 53 (отключить заглушку systemd-resolved) и без Runtipi
                      (с Runtipi делается само: без этого AdGuard Home и Pi-hole из Runtipi не запускаются)
  --keep-dns-stub     не трогать заглушку systemd-resolved (порт 53); если раньше была отключена — вернуть
  --software-render   программная отрисовка лаунчера, GTK и WebKit без GPU (для виртуальных машин)
  --software-cursor   программный курсор мыши, если курсор не виден (в виртуальных машинах включается сам)
  --no-software-cursor  не включать программный курсор даже в виртуальной машине
  --no-smart          не ставить контроль здоровья дисков (служба slimhub-smart)
  --notify-url URL    адрес для уведомлений о дисках на телефон (ntfy), пишется в /etc/slimhub/smart.json
  --no-health-log     не ставить журналирование состояния системы (slimhub-health.timer, постоянный журнал)
  --reset-options     забыть параметры прошлых запусков и поставить всё заново по умолчанию
  -h, --help          эта справка
EOF
}

# Сначала параметры прошлых запусков, затем нынешние: последние сильнее.
. "$REPO/system/install-options.sh"
read_saved_options "$ETC/install.args"
case " $* " in *" --reset-options "*) SAVED_IN=() ;; esac
set -- ${SAVED_IN[@]+"${SAVED_IN[@]}"} "$@"

while [ $# -gt 0 ]; do
  case "$1" in
    --reset-options) ;;
    --user) USER_NAME="${2:-}"; shift ;;
    --autologin) AUTOLOGIN=1 ;;
    --no-autologin) AUTOLOGIN=0 ;;
    --no-sway-config) SWAY_CONFIG=0 ;;
    --no-docker-group) DOCKER_GROUP=0 ;;
    --no-firefox) FIREFOX=0 ;;
    --no-chromium) ;;   # прежний параметр: Chromium больше не ставится
    --no-polkit) POLKIT=0 ;;
    --no-apt) APT=0 ;;
    --software-render) SOFTWARE_RENDER=1 ;;
    --software-cursor) SOFTWARE_CURSOR=1 ;;
    --no-software-cursor) SOFTWARE_CURSOR=0 ;;
    --no-health-log) HEALTH_LOG=0 ;;
    --no-cockpit) COCKPIT=0 ;;
    --no-vpn) VPN=0 ;;
    --no-cinema|--no-jellyfin) CINEMA=0 ;;
    --no-music) MUSIC=0 ;;
    --no-runtipi) RUNTIPI=0 ;;
    # Jellyfin Server и Immich больше не разворачиваются отдельно — ставятся в Runtipi
    --no-immich|--no-jellyfin-server) echo "!! $1 больше не нужен: Jellyfin и Immich ставятся в Runtipi" >&2 ;;
    --no-cec) CEC=0 ;;
    --no-ddc) DDC=0 ;;
    --no-wifi) WIFI=0 ;;
    --no-bluetooth) BLUETOOTH=0 ;;
    --free-dns-port) FREE_DNS_PORT=1 ;;
    --keep-dns-stub) FREE_DNS_PORT=0 ;;
    --no-raid) RAID=0 ;;
    --no-smart) SMART=0 ;;
    --notify-url) NOTIFY_URL="${2:-}"; shift ;;
    --no-backup) BACKUP=0 ;;
    --no-shares) SHARES=0 ;;
    --no-files) FILES=0 ;;
    --no-storage) STORAGE=0 ;;
    --no-osk) OSK=0 ;;
    --no-voice) VOICE=0 ;;
    --no-rapl) RAPL=0 ;;
    --no-dmi) DMI=0 ;;
    --media-dir) echo "!! --media-dir больше не нужен: Jellyfin видит /mnt, /srv и /media целиком" >&2; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Неизвестный параметр: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

collect_options

say()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mОшибка:\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "запустите через sudo: sudo ./install.sh"
[ -n "$USER_NAME" ] || die "не удалось определить пользователя, укажите --user ИМЯ"
id "$USER_NAME" >/dev/null 2>&1 || die "пользователь $USER_NAME не найден"
[ "$USER_NAME" != "root" ] || die "экран ТВ не должен работать от root, укажите --user ИМЯ"
USER_HOME="$(getent passwd "$USER_NAME" | cut -d: -f6)"
USER_GROUP="$(id -gn "$USER_NAME")"
[ -f "$REPO/slimhub/app.py" ] || die "запускайте из папки репозитория slimhub"
write_saved_options "$ETC/install.args"

if [ -r /etc/os-release ]; then
  . /etc/os-release
  if [ "${ID:-}" != "ubuntu" ]; then warn "проверено на Ubuntu 24.04 и 26.04, у вас ${PRETTY_NAME:-неизвестная система}"; fi
fi

# Лаунчер запускается как «python3 -P» (флаг появился в Python 3.11; в Ubuntu 22.04 — 3.10).
if command -v /usr/bin/python3 >/dev/null 2>&1 &&    ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  die "нужен Python 3.11 или новее (Ubuntu 24.04 и новее). Обновите систему: sudo do-release-upgrade"
fi

# В виртуальной машине GTK4 часто не работает с GL — подсказываем про --software-render.
VIRT="$(systemd-detect-virt 2>/dev/null || true)"
if [ -n "$VIRT" ] && [ "$VIRT" != "none" ] && [ "$SOFTWARE_RENDER" -eq 0 ]; then
  warn "обнаружена виртуальная машина ($VIRT). Рекомендуется --software-render: без него лаунчер может падать с «Protocol error»"
fi
# Аппаратный курсор в виртуальных машинах (VirtualBox, VMware) часто невидим: по умолчанию в ВМ
# включаем программный курсор (WLR_NO_HARDWARE_CURSORS=1). Явно: --software-cursor / --no-software-cursor.
if [ "$SOFTWARE_CURSOR" = "auto" ]; then
  if [ -n "$VIRT" ] && [ "$VIRT" != "none" ]; then SOFTWARE_CURSOR=1; else SOFTWARE_CURSOR=0; fi
fi

# ---------- пакеты ----------
if [ "$APT" -eq 1 ]; then
  say "Устанавливаю пакеты"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  PKGS=(python3 python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0
        sway swayidle foot wl-clipboard xdg-desktop-portal-wlr
        pipewire pipewire-pulse wireplumber
        dbus-user-session polkitd apparmor docker.io docker-compose-v2 curl)
  # Cockpit ставится без рекомендуемых пакетов, поэтому модуль дисков добавляем явно.
  # Модуль сети cockpit-networkmanager работает только с NetworkManager; Ubuntu Server по умолчанию
  # использует systemd-networkd (netplan), для него модуля Cockpit нет.
  if [ "$COCKPIT" -eq 1 ]; then
    PKGS+=(cockpit cockpit-storaged)
    systemctl is-active --quiet NetworkManager 2>/dev/null && PKGS+=(cockpit-networkmanager)
  fi
  # USB-адаптер Wi-Fi в режиме «флешки» (Realtek 0bda:1a2b после полного выключения питания): интерфейса Wi-Fi
  # нет, пока адаптер не переключён. Ставим usb-modeswitch с правилом udev (оно же переключает адаптер
  # при каждом включении) и переключаем сейчас, чтобы ниже адаптер нашёлся.
  if [ "$WIFI" -eq 1 ]; then
    for d in /sys/bus/usb/devices/*; do
      [ -r "$d/idVendor" ] && [ "$(cat "$d/idVendor"):$(cat "$d/idProduct")" = "0bda:1a2b" ] && WIFI_DISK=1
    done
    if [ "${WIFI_DISK:-0}" -eq 1 ]; then
      say "USB-адаптер Wi-Fi в режиме диска (0bda:1a2b): ставлю usb-modeswitch и переключаю"
      apt-get install -y --no-install-recommends usb-modeswitch usb-modeswitch-data
      install -Dm644 "$REPO/system/wifi/39-slimhub-wifi-modeswitch.rules" /etc/udev/rules.d/39-slimhub-wifi-modeswitch.rules
      udevadm control --reload 2>/dev/null || true
      usb_modeswitch -v 0bda -p 1a2b -K >/dev/null 2>&1 || warn "usb_modeswitch не сработал — переподключите адаптер"
      for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
        ls -d /sys/class/net/*/wireless >/dev/null 2>&1 && break
        sleep 1
      done
    fi
  fi
  # Wi-Fi: если есть адаптер, ставим NetworkManager, но только для Wi-Fi — проводная сеть остаётся
  # у systemd-networkd (netplan), SSH и Docker не затрагиваются. Подключение к сети — в Cockpit → «Сеть».
  WIFI_IF="$(for d in /sys/class/net/*/wireless; do [ -d "$d" ] && basename "$(dirname "$d")"; done 2>/dev/null | head -1 || true)"
  if [ "$WIFI" -eq 1 ] && [ -n "$WIFI_IF" ]; then
    # Настройка кладётся до установки пакета: NetworkManager запускается сразу после установки
    # и без неё попытался бы взять и проводной интерфейс.
    install -Dm644 "$REPO/system/networkmanager-wifi-only.conf" /etc/NetworkManager/conf.d/90-slimhub-wifi-only.conf
    PKGS+=(network-manager)
    [ "$COCKPIT" -eq 1 ] && PKGS+=(cockpit-networkmanager)
  elif [ "$WIFI" -eq 1 ]; then
    say "Адаптер Wi-Fi не найден — NetworkManager не ставлю (появится адаптер — запустите install.sh снова)"
  fi
  # Bluetooth: если есть адаптер, ставим BlueZ (bluetoothctl для окна «Bluetooth» в лаунчере) и модуль Bluetooth
  # для PipeWire — без него наушники и колонки подключаются, но звук на них не идёт.
  if [ "$BLUETOOTH" -eq 1 ] && ls -d /sys/class/bluetooth/hci* >/dev/null 2>&1; then
    PKGS+=(bluez libspa-0.2-bluetooth)
  elif [ "$BLUETOOTH" -eq 1 ]; then
    say "Адаптер Bluetooth не найден — BlueZ не ставлю (появится адаптер — запустите install.sh снова)"
  fi
  # Мастер RAID: mdadm (массивы), smartmontools (проверка нового диска перед заменой), rsync (перенос медиатеки на массив)
  [ "$RAID" -eq 1 ] && PKGS+=(mdadm smartmontools rsync)
  PKGS+=(openssh-client)   # ssh-keygen: проверка подписи обновлений
  [ "$SMART" -eq 1 ] && PKGS+=(smartmontools)
  # Резервные копии: restic (копии с шифрованием и версиями), nftables (блокировка интернета на время копии без VPN),
  # rclone (облака), openssh-client (ssh-keyscan: ключ сервера SFTP)
  [ "$BACKUP" -eq 1 ] && PKGS+=(restic nftables rclone openssh-client)
  # «Хранилища»: rclone (облака), fuse3 (облако как папка для Jellyfin: rclone mount), openssh-client (ключ сервера SFTP)
  [ "$STORAGE" -eq 1 ] && PKGS+=(rclone fuse3 openssh-client)
  # dmidecode: число планок памяти для расчёта энергопотребления
  [ "$DMI" -eq 1 ] && PKGS+=(dmidecode)
  # intel_gpu_top: проверка, что Jellyfin/Plex/Immich перекодируют видео на видеокарте
  [ "$RUNTIPI" -eq 1 ] && PKGS+=(intel-gpu-tools)
  # «Фильмотека»: плеер mpv (прямое воспроизведение с аппаратным декодированием), шрифт Inter для его кнопок
  [ "$CINEMA" -eq 1 ] && PKGS+=(mpv fonts-inter)
  # «Музыка»: тот же mpv (без окна) и pip — им ставится библиотека сервиса, в Ubuntu её нет
  [ "$MUSIC" -eq 1 ] && PKGS+=(mpv python3-pip)
  # «ТВ»: эфирные каналы тоже играет mpv
  PKGS+=(mpv)
  # Звук и видео в окне-киоске (WebKitGTK играет через GStreamer): потоковые AAC/MP3/H.264 музыкальных и видеосайтов
  PKGS+=(gstreamer1.0-plugins-bad gstreamer1.0-libav)
  # HDMI-CEC: cec-ctl и cec-follower (v4l-utils), inputattach для Pulse-Eight, ir-keytable для раскладки пульта
  [ "$CEC" -eq 1 ] && PKGS+=(v4l-utils inputattach ir-keytable)
  # Питание монитора голосом и из настроек по DDC/CI (slimhub/devpower.py)
  [ "$DDC" -eq 1 ] && PKGS+=(ddcutil)
  # Раскладки физической клавиатуры (Настройки → Регион): список всех раскладок Ubuntu — xkb-data; часовые пояса — tzdata
  PKGS+=(xkb-data tzdata)
  # Синхронизация времени по сети (переключатель в «Дата и время»): нужна служба, которую видит timedatectl.
  # Ubuntu ставит systemd-timesyncd или chrony; если нет ни одной — ставим systemd-timesyncd.
  if ! ls /usr/lib/systemd/ntp-units.d/*.list /etc/systemd/ntp-units.d/*.list >/dev/null 2>&1; then
    PKGS+=(systemd-timesyncd)
  fi
  # Экранная клавиатура: окно на GTK3 с gtk-layer-shell (gtk4-layer-shell в Ubuntu 24.04 нет)
  [ "$OSK" -eq 1 ] && PKGS+=(gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1 python3-gi-cairo)
  # Голосовой поиск: окружения Python для распознавания и yt-dlp, запись с микрофона (parec), плеер для YouTube
  PKGS+=(python3-venv pulseaudio-utils mpv fonts-inter)
  # Выходы (Настройки → Выходы): окно «Звук» по удержанию «Выкл. звук» — GTK3 с gtk-layer-shell и значками SVG,
  # второй выход с картинкой — копия через wl-mirror
  PKGS+=(gir1.2-gtk-3.0 gir1.2-gtklayershell-0.1 librsvg2-common wtype)
  # Samba из пакета запускается сразу с настройкой по умолчанию. Если до этого её не было, ниже службы
  # выключаются: сеть открывает только пользователь в «Сетевые папки».
  SAMBA_NEW=0
  if [ "$SHARES" -eq 1 ] && ! command -v smbd >/dev/null 2>&1; then SAMBA_NEW=1; fi
  [ "$SHARES" -eq 1 ] && PKGS+=(samba samba-vfs-modules avahi-daemon)   # vfs-modules: корзина
  apt-get install -y --no-install-recommends "${PKGS[@]}"
  if [ "$SHARES" -eq 1 ]; then
    # wsdd2 — сервер виден в «Сети» Windows (universe: без него всё работает по имени или адресу)
    apt-get install -y --no-install-recommends wsdd2 >/dev/null 2>&1 || warn "wsdd2 не установлен — в «Сети» Windows сервер не появится сам"
    if [ "$SAMBA_NEW" -eq 1 ] && [ -d /run/systemd/system ]; then
      systemctl disable --now smbd nmbd wsdd2 samba-ad-dc >/dev/null 2>&1 || true
    fi
  fi
  # Broadlink RM4 mini: ИК-команды телевизору, ресиверу и своим устройствам (slimhub/irblaster.py; universe)
  apt-get install -y --no-install-recommends python3-broadlink >/dev/null 2>&1 \
    || warn "python3-broadlink не установлен — управление через Broadlink RM4 mini не заработает"
  apt-get install -y --no-install-recommends wl-mirror >/dev/null 2>&1 \
    || warn "wl-mirror не установлен — второй выход с картинкой покажет пустой экран, а не копию"
  if [ "$FIREFOX" -eq 1 ] && ! command -v firefox >/dev/null 2>&1; then
    say "Устанавливаю Firefox (snap)"
    if command -v snap >/dev/null 2>&1; then snap install firefox || warn "Firefox не установлен, поставьте вручную"
    else apt-get install -y firefox || warn "Firefox не установлен, поставьте вручную"; fi
  fi
fi

# ---------- порт 53 для DNS-сервера в Docker ----------
# В Ubuntu systemd-resolved слушает 127.0.0.53:53 и 127.0.0.54:53, и контейнер AdGuard Home или Pi-hole из Runtipi
# не может занять порт 53: Runtipi откатывает установку, а контейнер остаётся в состоянии «Created».
# Поэтому с Runtipi заглушка отключается сама (--keep-dns-stub — не трогать). Сервер продолжает резолвить имена
# через systemd-resolved (DNS от роутера), перестаёт слушать только заглушка. Откат: --keep-dns-stub или uninstall.sh.
[ "$FREE_DNS_PORT" = auto ] && FREE_DNS_PORT=$RUNTIPI
NO_STUB=/etc/systemd/resolved.conf.d/slimhub-no-stub.conf
# Встроенный DNS Docker (127.0.0.11) запоминает адрес DNS сервера при запуске контейнера: после смены заглушки
# запущенные контейнеры шлют запросы на прежний адрес (127.0.0.53 — «connection refused») и не видят имён.
# Перезапуск подхватывает новый /etc/resolv.conf. Вызывается только когда режим DNS действительно поменялся.
restart_containers_for_dns() {
  command -v docker >/dev/null 2>&1 && systemctl is-active --quiet docker 2>/dev/null || return 0
  local ids; ids="$(docker ps -q)"
  [ -n "$ids" ] || return 0
  say "Перезапускаю запущенные контейнеры ($(echo "$ids" | wc -l)): DNS сервера изменился"
  # shellcheck disable=SC2086
  docker restart $ids >/dev/null || warn "не все контейнеры перезапущены: sudo docker restart \$(sudo docker ps -q)"
}
if [ "$FREE_DNS_PORT" -eq 1 ]; then
  if systemctl is-active --quiet systemd-resolved 2>/dev/null; then
    # Повторный запуск ничего не перезапускает, если всё уже настроено (иначе DNS сервера на миг пропадает).
    if ! cmp -s "$REPO/system/resolved-no-stub.conf" "$NO_STUB" \
       || [ "$(readlink /etc/resolv.conf)" != /run/systemd/resolve/resolv.conf ]; then
      say "Освобождаю порт 53 для AdGuard Home и Pi-hole: отключаю заглушку systemd-resolved"
      install -Dm644 "$REPO/system/resolved-no-stub.conf" "$NO_STUB"
      ln -sf /run/systemd/resolve/resolv.conf /etc/resolv.conf
      systemctl restart systemd-resolved
      getent hosts ubuntu.com >/dev/null 2>&1 || warn "имена не резолвятся: проверьте DNS на роутере (resolvectl status)"
      restart_containers_for_dns
    else
      say "Порт 53: заглушка systemd-resolved уже отключена"
    fi
    if ss -lntuHp 'sport = :53' 2>/dev/null | grep -q systemd-resolve; then
      warn "systemd-resolved всё ещё слушает порт 53 ($(ss -lntuHp 'sport = :53' | grep systemd-resolve | awk '{print $5}' | sort -u | tr '\n' ' '))"
      warn "AdGuard Home и Pi-hole из Runtipi не запустятся: проверьте $NO_STUB (resolvectl status)"
    fi
  else
    say "systemd-resolved не работает — порт 53 свободен, ничего менять не нужно"
  fi
elif [ -f "$NO_STUB" ]; then
  say "Порт 53: возвращаю заглушку systemd-resolved (--keep-dns-stub)"
  rm -f "$NO_STUB"
  ln -sf /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf
  systemctl restart systemd-resolved 2>/dev/null || true
  restart_containers_for_dns
fi

# ---------- дополнительные службы ----------
if [ "$APT" -eq 1 ]; then
  if [ "$COCKPIT" -eq 1 ]; then
    say "Cockpit: https://localhost:9090"
    systemctl enable --now cockpit.socket || warn "не удалось включить cockpit.socket"
    # Cockpit читает список разделов при запуске сессии: раздел «Сеть» (cockpit-networkmanager) появляется
    # только в новых сессиях. Перезапуск сбрасывает открытые сессии, чтобы раздел был виден сразу.
    if dpkg -s cockpit-networkmanager >/dev/null 2>&1; then
      systemctl restart cockpit.socket cockpit.service 2>/dev/null || true
    fi
  fi


  # AdGuard VPN: adguardvpn-cli и служба состояния slimhub-vpn (127.0.0.1:7381). Если вход выполнен, служба подключает VPN при старте.
  if [ "$VPN" -eq 1 ]; then
    say "AdGuard VPN (install-vpn.sh)"
    "$REPO/install-vpn.sh" || warn "AdGuard VPN не настроен: sudo ./install-vpn.sh (см. docs/05-integrations.md)"
  fi

  # Runtipi: официальный установщик создаёт ./runtipi в текущем каталоге. Нужны свободные порты 80 и 443.
  # Запускать его нужно сразу в /opt: Runtipi записывает абсолютный путь установки в .env
  # (ROOT_FOLDER_HOST), и после переноса каталога контейнер не пересоздаётся (после перезагрузки
  # «Приложения» не открывались: «error mounting /opt/runtipi-setup/…: not a directory»).
  if [ "$RUNTIPI" -eq 1 ] && [ ! -d /opt/runtipi ]; then
    say "Runtipi (установщик runtipi.io), каталог /opt/runtipi"
    ( cd /opt && curl -fsSL https://setup.runtipi.io | bash )       || warn "Runtipi не установлен (порты 80/443 заняты или нет сети)"
  fi
  # Установки прошлых версий Slimhub: путь /opt/runtipi-setup/runtipi в .env чинится на месте.
  if [ -f /opt/runtipi/.env ] && grep -q '/opt/runtipi-setup/runtipi' /opt/runtipi/.env; then
    warn "Runtipi: в /opt/runtipi/.env старый путь /opt/runtipi-setup/runtipi — исправляю"
    cp -a /opt/runtipi/.env /opt/runtipi/.env.before-path-fix
    sed -i 's#/opt/runtipi-setup/runtipi#/opt/runtipi#g' /opt/runtipi/.env
    ( cd /opt/runtipi && docker compose up -d --force-recreate )       || warn "Runtipi не перезапущен: cd /opt/runtipi && sudo docker compose up -d --force-recreate"
  fi

fi

# ---------- «Музыка»: библиотека сервиса ----------
# Неофициальная библиотека yandex-music (LGPL-3.0) ставится отдельно от системного Python и обновляется при каждом запуске
# install.sh: API сервиса меняется, и новая версия — первое, что стоит попробовать, если «Музыка» перестала отвечать.
# Новая версия кладётся рядом и подменяет прежнюю целиком: обрыв сети не оставит половину. Не вышло — остаётся прежняя.
MUSIC_LIB=/opt/slimhub-music
if [ "$MUSIC" -eq 1 ] && [ "$APT" -eq 1 ]; then
  say "Модуль «Музыки» (yandex-music) в $MUSIC_LIB"
  rm -rf "$MUSIC_LIB.new"
  if PIP_ROOT_USER_ACTION=ignore /usr/bin/python3 -m pip install --quiet --disable-pip-version-check --no-cache-dir \
       --target "$MUSIC_LIB.new" 'yandex-music>=3.3,<4'; then
    rm -rf "$MUSIC_LIB"
    mv "$MUSIC_LIB.new" "$MUSIC_LIB"
    chmod -R a+rX "$MUSIC_LIB"
  else
    rm -rf "$MUSIC_LIB.new"
    warn "библиотека yandex-music не установлена (нет сети?): «Музыка» предложит запустить install.sh ещё раз"
  fi
fi

# ---------- файлы Slimhub ----------
say "Копирую Slimhub в $PREFIX"
rm -rf "$PREFIX.new"
mkdir -p "$PREFIX.new"
cp -a "$REPO/slimhub" "$PREFIX.new/"
find "$PREFIX.new" -name '__pycache__' -type d -prune -exec rm -rf {} +
cp "$REPO/LICENSE" "$PREFIX.new/" 2>/dev/null || true
# Установка из клона: коммит берёт git от имени пользователя (git от root в чужой папке запускать нельзя).
if [ -e "$REPO/.git" ]; then
  COMMIT="$(cd / && runuser -u "$USER_NAME" -- git -C "$REPO" rev-parse --short HEAD 2>/dev/null || true)"
  if [[ "$COMMIT" =~ ^[0-9a-f]{4,40}$ ]]; then printf 'COMMIT = "%s"\n' "$COMMIT" > "$PREFIX.new/slimhub/_commit.py"; fi
fi
rm -rf "$PREFIX"
mv "$PREFIX.new" "$PREFIX"
chmod -R a+rX "$PREFIX"

cat > "$BIN/slimhub" <<EOF
#!/bin/sh
# Slimhub launcher
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub "\$@"
EOF
cat > "$BIN/slimhub-webapp" <<EOF
#!/bin/sh
# Slimhub: отдельное окно для веб-интерфейса
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.webapp "\$@"
EOF
cat > "$BIN/slimhub-osk" <<EOF
#!/bin/sh
# Slimhub: экранная клавиатура (метод ввода для sway)
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.osk "\$@"
EOF
cat > "$BIN/slimhub-remote" <<EOF
#!/bin/sh
# Slimhub: привязка кнопок радиопульта к клавишам (slimhub-remote scan | list | add | remove)
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.remotes "\$@"
EOF
cat > "$BIN/slimhub-cinema" <<EOF
#!/bin/sh
# Slimhub: «Фильмотека», ТВ-оболочка для Jellyfin (ярлык «Кинотеатр»)
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.cinema "\$@"
EOF
cat > "$BIN/slimhub-photos" <<EOF
#!/bin/sh
# Slimhub: «Фотографии», ТВ-оболочка для Immich (ярлык «Фотографии»)
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.photos "\$@"
EOF
cat > "$BIN/slimhub-music" <<EOF
#!/bin/sh
# Slimhub: «Музыка», ТВ-оболочка для музыкальных сервисов (ярлык «Музыка»); slimhub-music --check — проверка сервиса
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.music "\$@"
EOF
cat > "$BIN/slimhub-tv" <<EOF
#!/bin/sh
# Slimhub: «ТВ», эфирные телеканалы (ярлык «ТВ»)
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.tv "\$@"
EOF
cat > "$BIN/slimhub-outputs" <<EOF
#!/bin/sh
# Slimhub: выходы изображения и звука (slimhub-outputs status | reset | picture | audio | idle-off | idle-on)
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.outputs "\$@"
EOF
cat > "$BIN/slimhub-voice" <<EOF
#!/bin/sh
# Slimhub: компоненты голосового поиска (slimhub-voice install | update | status | check)
export PYTHONPATH="$PREFIX\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -P -m slimhub.voice.update "\$@"
EOF
chmod 755 "$BIN/slimhub-voice" "$BIN/slimhub" "$BIN/slimhub-webapp" "$BIN/slimhub-osk" "$BIN/slimhub-cinema" "$BIN/slimhub-photos" "$BIN/slimhub-music" "$BIN/slimhub-tv" "$BIN/slimhub-remote" "$BIN/slimhub-outputs"
# Радиопульты: общие привязки кнопок (hwdb). Свои привязки лежат в 71-slimhub-remotes-user.hwdb и при обновлении не трогаются.
install -Dm644 "$REPO/system/remotes/70-slimhub-remotes.hwdb" /etc/udev/hwdb.d/70-slimhub-remotes.hwdb
systemd-hwdb update 2>/dev/null || true
udevadm trigger --subsystem-match=input --action=change 2>/dev/null || true
install -Dm755 "$REPO/system/slimhub-home-on-empty" "$BIN/slimhub-home-on-empty"
install -Dm755 "$REPO/system/slimhub-autopause" "$BIN/slimhub-autopause"
rm -f "$BIN/slimhub-pip"   # прежняя «картинка в картинке»

# «Фотографии» — то же: после выхода в лаунчер остаются в фоне со старым кодом
pkill -TERM -f '^/usr/bin/python3 -P -m slimhub\.photos' 2>/dev/null || true
# «Музыка» — тоже; её mpv закрывается вместе с ней (ниже по mpv определяется, что идёт фильм)
pkill -TERM -f '^/usr/bin/python3 -P -m slimhub\.music' 2>/dev/null && sleep 1 || true
# «ТВ» — тоже: эфир прерывать не жалко, и по его mpv ниже не должно казаться, что идёт фильм
pkill -TERM -f '^/usr/bin/python3 -P -m slimhub\.tv' 2>/dev/null && sleep 1 || true

# «Кинотеатр» работает в одном экземпляре и после выхода в лаунчер остаётся в фоне со старым кодом: вход из
# лаунчера лишь показывает его. Закрываем, чтобы следующий запуск взял обновлённые файлы. Пока играет mpv — не трогаем.
if pgrep -f '^/usr/bin/python3 -P -m slimhub\.cinema' >/dev/null 2>&1; then
  if pgrep -x mpv >/dev/null 2>&1; then
    warn "«Кинотеатр» не закрыт: идёт воспроизведение (mpv). Новая версия запустится после его перезапуска"
  else
    say "Закрываю работающий «Кинотеатр» — следующий вход запустит новую версию"
    pkill -TERM -f '^/usr/bin/python3 -P -m slimhub\.cinema' 2>/dev/null || true
  fi
fi

say "Устанавливаю службу и конфигурацию sway"
install -Dm644 "$REPO/system/slimhub.service" /etc/systemd/user/slimhub.service
# Экранная клавиатура: служба запускается из sway.conf; без файла службы запуск просто не происходит.
if [ "$OSK" -eq 1 ]; then
  install -Dm644 "$REPO/system/slimhub-osk.service" /etc/systemd/user/slimhub-osk.service
else
  rm -f /etc/systemd/user/slimhub-osk.service
fi
# Голосовой поиск: ночное обновление — службы пользователя, запускаются из sway.conf. Микрофон пульта принимает сам
# лаунчер (slimhub/voice/remote.py); прежняя служба демона ATVVoice убирается.
systemctl --user -M "$USER_NAME@" stop slimhub-voice-remote.service >/dev/null 2>&1 || true
rm -f /etc/systemd/user/slimhub-voice-remote.service
VOICE_UNITS=(slimhub-voice-update.service slimhub-voice-update.timer)
for u in "${VOICE_UNITS[@]}"; do install -Dm644 "$REPO/system/voice/$u" "/etc/systemd/user/$u"; done
# «ТВ»: проверка потоков по расписанию — службы пользователя, запускаются из sway.conf
for u in slimhub-tv-check.service slimhub-tv-check.timer; do install -Dm644 "$REPO/system/tv/$u" "/etc/systemd/user/$u"; done
install -Dm644 "$REPO/system/sway.conf" "$ETC/sway.conf"

# Кнопка питания: logind её не обрабатывает (иначе сервер выключался бы сразу), решает лаунчер (окно «Питание»).
install -Dm644 "$REPO/system/logind-slimhub.conf" /etc/systemd/logind.conf.d/90-slimhub-power.conf
if [ -d /run/systemd/system ]; then
  # reload читает logind.conf.d без перезапуска сеансов; на сервере без logind ничего страшного
  systemctl kill -s HUP systemd-logind 2>/dev/null || warn "не удалось перечитать настройки logind (подействуют после перезагрузки)"
fi

# Переменные окружения для sway: читаются блоком в ~/.profile перед запуском sway.
{
  echo "# Slimhub: переменные окружения sway (создаётся install.sh, перезаписывается при обновлении)."
  echo "# Свои значения — в ~/.profile ПЕРЕД блоком slimhub или здесь после переустановки с нужными параметрами."
  if [ "$SOFTWARE_CURSOR" -eq 1 ]; then
    echo "# Программный курсор: аппаратный в виртуальных машинах часто не виден (install.sh --no-software-cursor отключает)."
    echo "export WLR_NO_HARDWARE_CURSORS=1"
  fi
} > "$ETC/sway.env"
chmod 644 "$ETC/sway.env"

# Журналирование: постоянный журнал systemd и снимок состояния системы каждые 30 с (journalctl -t slimhub-health).
if [ "$HEALTH_LOG" -eq 1 ]; then
  say "Журналирование: постоянный журнал и slimhub-health.timer"
  install -Dm644 "$REPO/system/journald-slimhub.conf" /etc/systemd/journald.conf.d/slimhub.conf
  install -Dm755 "$REPO/system/slimhub-health" /usr/local/sbin/slimhub-health
  install -Dm644 "$REPO/system/slimhub-health.service" /etc/systemd/system/slimhub-health.service
  install -Dm644 "$REPO/system/slimhub-health.timer" /etc/systemd/system/slimhub-health.timer
  if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    systemctl restart systemd-journald 2>/dev/null || warn "не удалось перезапустить journald"
    systemctl enable --now slimhub-health.timer >/dev/null 2>&1 || warn "не удалось включить slimhub-health.timer"
  fi
else
  # Повторная установка с --no-health-log убирает ранее поставленное.
  if [ -f /etc/systemd/system/slimhub-health.timer ]; then
    systemctl disable --now slimhub-health.timer >/dev/null 2>&1 || true
  fi
  rm -f /etc/systemd/system/slimhub-health.timer /etc/systemd/system/slimhub-health.service /usr/local/sbin/slimhub-health \
        /etc/systemd/journald.conf.d/slimhub.conf
fi

# HDMI-CEC: пульт телевизора через USB-адаптер Pulse-Eight. Адаптер распознаётся сам: правило udev
# при подключении запускает slimhub-cec@ttyACMx.service, при отключении служба останавливается.
if [ "$CEC" -eq 1 ]; then
  say "HDMI-CEC: служба запустится сама при подключении адаптера Pulse-Eight"
  install -Dm755 "$REPO/system/cec/slimhub-cec" /usr/local/sbin/slimhub-cec
  install -Dm644 "$REPO/system/cec/slimhub-cec@.service" /etc/systemd/system/slimhub-cec@.service
  install -Dm644 "$REPO/system/cec/70-slimhub-cec.rules" /etc/udev/rules.d/70-slimhub-cec.rules
  install -Dm644 "$REPO/system/cec/cec-keymap.toml" "$ETC/cec-keymap.toml"
  [ -f "$ETC/cec.conf" ] || install -Dm644 "$REPO/system/cec/cec.conf" "$ETC/cec.conf"
  # Настройки CEC из интерфейса: пишет лаунчер, читает служба (slimhub/cecprefs.py)
  install -d -m 755 -o "$USER_NAME" -g "$USER_GROUP" /var/lib/slimhub-cec
  if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    udevadm control --reload 2>/dev/null || true
    # адаптер уже подключён — запустить службу сейчас (повторная установка перезапускает её с новыми файлами)
    systemctl try-restart 'slimhub-cec@*.service' 2>/dev/null || true
    udevadm trigger --action=add --subsystem-match=tty --sysname-match='ttyACM*' 2>/dev/null || true
  fi
else
  systemctl stop 'slimhub-cec@*.service' 2>/dev/null || true
  rm -f /usr/local/sbin/slimhub-cec /etc/systemd/system/slimhub-cec@.service /etc/udev/rules.d/70-slimhub-cec.rules "$ETC/cec-keymap.toml"
  rm -rf /var/lib/slimhub-cec
  udevadm control --reload 2>/dev/null || true
fi

# Включение и выключение телевизора, монитора и ресивера из лаунчера (slimhub/devpower.py). Лаунчер — служба
# systemd --user вне активной сессии, поэтому доступ к /dev/cecN и /dev/i2c-N даёт группа, а не «uaccess».
if [ "$CEC" -eq 1 ] && getent group video >/dev/null && ! id -nG "$USER_NAME" | tr ' ' '\n' | grep -qx video; then
  say "Добавляю $USER_NAME в группу video (команды HDMI-CEC из лаунчера)"
  usermod -aG video "$USER_NAME"
fi
if [ "$DDC" -eq 1 ]; then
  say "DDC/CI: доступ к шинам монитора для группы i2c"
  echo i2c-dev > /etc/modules-load.d/slimhub-ddc.conf
  groupadd -f --system i2c
  # только шины видеокарты: на остальных шинах i2c (SMBus) есть, например, память модулей ОЗУ
  cat > /etc/udev/rules.d/70-slimhub-ddc.rules <<'EOF_DDC'
SUBSYSTEM=="i2c-dev", KERNEL=="i2c-[0-9]*", ATTRS{class}=="0x030000|0x038000", GROUP="i2c", MODE="0660"
EOF_DDC
  usermod -aG i2c "$USER_NAME"
  if [ -d /run/systemd/system ]; then
    modprobe i2c-dev 2>/dev/null || true
    udevadm control --reload 2>/dev/null || true
    udevadm trigger --action=add --subsystem-match=i2c-dev 2>/dev/null || true
  fi
else
  rm -f /etc/modules-load.d/slimhub-ddc.conf /etc/udev/rules.d/70-slimhub-ddc.rules
  udevadm control --reload 2>/dev/null || true
fi

# Энергопотребление в лаунчере: датчик энергии процессора (RAPL) читает только root. Правило udev открывает
# чтение основной группе пользователя экрана ТВ. Без него лаунчер оценивает процессор по загрузке.
if [ "$RAPL" -eq 1 ]; then
  say "Энергопотребление: доступ к датчику RAPL для группы $USER_GROUP"
  sed "s/@GROUP@/$USER_GROUP/g" "$REPO/system/energy/60-slimhub-rapl.rules.in" > /etc/udev/rules.d/60-slimhub-rapl.rules
  chmod 644 /etc/udev/rules.d/60-slimhub-rapl.rules
  if [ -d /run/systemd/system ]; then
    udevadm control --reload 2>/dev/null || true
    udevadm trigger --action=add --subsystem-match=powercap 2>/dev/null || true
  fi
else
  rm -f /etc/udev/rules.d/60-slimhub-rapl.rules
  udevadm control --reload 2>/dev/null || true
fi

# Jellyfin, Immich и другие серверные приложения ставятся в Runtipi (веб-интерфейс «Приложения»),
# лаунчер сам добавляет ярлыки установленных приложений. Здесь — только подготовка, работающая из коробки:
#  - аппаратное ускорение видео (Intel Quick Sync / VA-API, /dev/dri) для приложений, которые перекодируют
#    видео: файлы user-config Runtipi (действуют, когда приложение установлено);
#  - общая медиатека Runtipi /opt/runtipi/media (её используют Jellyfin, Plex, Emby, Immich, Navidrome…):
#    если это отдельный диск или RAID из fstab, Docker запускается после его подключения.
if [ "$RUNTIPI" -eq 1 ] && [ -d /opt/runtipi ]; then
  STORES="$(find /opt/runtipi/repos -mindepth 1 -maxdepth 1 -type d -printf '%f\n' 2>/dev/null)"
  [ -n "$STORES" ] || STORES=migrated   # магазин по умолчанию в Runtipi 4
  # Jellyfin при «Хранилищах»: свой шаблон — видеокарта (если есть) и том медиатек из хранилищ (/media/storage)
  DRI_APPS="plex emby immich"
  if [ "$STORAGE" -eq 1 ]; then
    for store in $STORES; do
      uc="/opt/runtipi/user-config/$store/jellyfin/docker-compose.yml"
      if [ ! -f "$uc" ] || grep -q 'slimhub-managed' "$uc"; then
        install -d "$(dirname "$uc")"
        if [ -e /dev/dri/renderD128 ]; then cp "$REPO/system/runtipi/user-config-jellyfin.yml" "$uc"
        else sed '/#dri$/d' "$REPO/system/runtipi/user-config-jellyfin.yml" > "$uc"; fi
        chmod 644 "$uc"
      elif ! grep -q '/media/storage' "$uc"; then
        warn "Jellyfin ($store): свой user-config без тома хранилищ — добавьте строку из system/runtipi/user-config-jellyfin.yml"
      fi
    done
  else
    DRI_APPS="jellyfin $DRI_APPS"
  fi
  if [ -e /dev/dri/renderD128 ]; then
    for store in $STORES; do
      for app in $DRI_APPS; do
        uc="/opt/runtipi/user-config/$store/$app/docker-compose.yml"
        # свой файл пользователя (без метки slimhub-managed) не трогаем
        if [ ! -f "$uc" ] || grep -q 'slimhub-managed' "$uc"; then
          install -d "$(dirname "$uc")"
          sed "s/@APP@/$app/g" "$REPO/system/runtipi/user-config-dri.yml" > "$uc"
          chmod 644 "$uc"
        fi
      done
    done
    say "Runtipi: аппаратное ускорение видео (/dev/dri) для Jellyfin, Plex, Emby и Immich — включится при установке приложения"
  else
    warn "нет /dev/dri/renderD128 — приложения Runtipi будут перекодировать видео без видеокарты (виртуальная машина?)"
  fi
  # Файловый менеджер (filebrowser-quantum): корнем делаем медиатеку Runtipi, а не /runtipi целиком — там нельзя
  # создавать папки и лежат базы и настройки приложений. Файлы действуют после установки приложения.
  STORES="$(find /opt/runtipi/repos -mindepth 1 -maxdepth 1 -type d -printf '%f\n' 2>/dev/null)"
  [ -n "$STORES" ] || STORES=migrated
  for store in $STORES; do
    fd="/opt/runtipi/user-config/$store/filebrowser-quantum"
    if [ ! -f "$fd/docker-compose.yml" ] || grep -q 'slimhub-managed' "$fd/docker-compose.yml"; then
      install -d "$fd"
      sed "s/@STORE@/$store/g" "$REPO/system/runtipi/filebrowser-quantum.yml" > "$fd/docker-compose.yml"
      install -m644 "$REPO/system/runtipi/filebrowser-quantum-config.yaml" "$fd/slimhub-config.yaml"
      chmod 644 "$fd/docker-compose.yml"
    fi
  done

  # Права на медиатеку: Runtipi создаёт её как root:root 755, а filebrowser-quantum работает от uid 1000 и получает
  # 403 при создании файлов и папок. Меняем владельца только у каталогов root (верхние уровни, без файлов:
  # на большой медиатеке полный обход долгий). Если медиатека в fstab, но не подключена — не трогаем точку подключения.
  MEDIA=/opt/runtipi/media
  if [ -d "$MEDIA" ] && { ! findmnt --fstab "$MEDIA" >/dev/null 2>&1 || findmnt "$MEDIA" >/dev/null 2>&1; }; then
    # Папку с копией на RAID (slimhub-backup) не трогаем: она должна остаться доступной только root.
    find "$MEDIA" -xdev -maxdepth 3 -path "$MEDIA/slimhub-backup" -prune -o -type d -user 0 -exec chown 1000:1000 {} + 2>/dev/null || true
    chmod 775 "$MEDIA" 2>/dev/null || true
  fi

  # Приложения с большими пользовательскими данными (SFTPGo, Nextcloud, Pinchflat…): том данных — в медиатеку
  # (system/runtipi/media-volumes.list), чтобы он лежал на RAID, а не на системном диске. Остальное — в app-data.
  # Не трогаем: свой файл пользователя (без метки slimhub-managed) и приложения, у которых данные уже есть в app-data
  # (иначе после подмены тома они «пропадут» из приложения; перенос — вручную, docs/05-integrations.md).
  LIST="$REPO/system/runtipi/media-volumes.list"
  for store in $STORES; do
    for app in $(grep -v -E '^\s*(#|$)' "$LIST" | awk '{print $1}' | sort -u); do
      uc="/opt/runtipi/user-config/$store/$app/docker-compose.yml"
      src="/opt/runtipi/repos/$store/apps/$app/docker-compose.yml"
      [ -f "$src" ] || continue
      if [ -f "$uc" ] && ! grep -q 'slimhub-managed-media' "$uc"; then continue; fi
      if [ ! -f "$uc" ]; then
        old="$(find "/opt/runtipi/app-data/$store/$app/data" -mindepth 1 -maxdepth 3 -type f -not -path '*/db*' -not -path '*/postgres*'                -not -path '*/mysql*' -not -path '*/mariadb*' -not -path '*/redis*' -not -path '*/config*' 2>/dev/null | head -1 || true)"
        if [ -n "$old" ]; then
          warn "$app ($store): данные уже в app-data — том в медиатеку не переношу (перенос вручную: docs/05-integrations.md)"
          continue
        fi
      fi
      out="$(mktemp)"; echo "# slimhub-managed-media — файл создан install.sh. Свой вариант: удалите эту строку." > "$out"
      echo "services:" >> "$out"
      ok=1
      for svc in $(awk -v a="$app" '$1==a{print $2}' "$LIST" | sort -u); do
        grep -q "^  $svc:" "$src" || { ok=0; break; }
        echo "  $svc:" >> "$out"; echo "    volumes:" >> "$out"
        awk -v a="$app" -v s="$svc" '$1==a && $2==s{print $3, $4}' "$LIST" | while read -r cpath sub; do
          echo "      - \${ROOT_FOLDER_HOST}/media/$app/$sub:$cpath" >> "$out"
        done
      done
      if [ "$ok" -eq 1 ]; then
        install -d "$(dirname "$uc")"; install -m644 "$out" "$uc"
        awk -v a="$app" '$1==a{print $4}' "$LIST" | sort -u | while read -r sub; do
          install -d -m777 "$MEDIA/$app" "$MEDIA/$app/$sub" 2>/dev/null || true
        done
      fi
      rm -f "$out"
    done
  done

  # Immich: база помнит проверку папок хранилища (system_metadata.system-flags), а при пустом хранилище маркеров
  # .immich нет, и Immich падает с «Failed to read … /.immich». Бывает, если медиатеку пересоздали, а базу оставили.
  # Базу здесь не меняем — только предупреждаем и показываем лечение.
  for store in $STORES; do
    idb="/opt/runtipi/app-data/$store/immich/data/db"
    iup="$MEDIA/data/images/immich"
    if [ -d "$idb" ] && [ -n "$(ls -A "$idb" 2>/dev/null)" ] && [ -d "$iup" ] && [ ! -e "$iup/encoded-video/.immich" ]; then
      warn "Immich ($store): база данных есть, а в хранилище $iup нет маркеров .immich — Immich может не запуститься."
      warn "  Если фото не нужны: docker exec immich_${store}-immich-db-1 sh -c 'psql -U \$POSTGRES_USER -d \$POSTGRES_DB -c \"delete from system_metadata where key='\\''system-flags'\\''\"' и перезапустить Immich;"
      warn "  если нужны — восстановите хранилище. При переустановке очищайте базу и хранилище Immich вместе (docs/08-troubleshooting.md)."
    fi
  done
fi

# Медиатека Runtipi на отдельном диске или RAID (строка /opt/runtipi/media в /etc/fstab, см. docs/05-integrations.md):
# Docker должен стартовать после подключения, иначе приложения запишут файлы на системный диск под точкой подключения.
if findmnt --fstab /opt/runtipi/media >/dev/null 2>&1; then
  # Деградированный RAID1 (один диск неисправен) запускается только через 30 с (slimhub-raid-boot, mdadm-last-resort). Таймаут устройства в fstab
  # не меньше этого, иначе монтирование отменяется за секунду до запуска массива и приложения пишут на системный диск.
  if grep -qE '^[^#]*[[:space:]]/opt/runtipi/media[[:space:]].*x-systemd\.device-timeout=([0-9]|[12][0-9]|30)s' /etc/fstab; then
    cp -a /etc/fstab /etc/fstab.slimhub-bak
    sed -i -E '/^[^#]*[[:space:]]\/opt\/runtipi\/media[[:space:]]/ s/x-systemd\.device-timeout=([0-9]|[12][0-9]|30)s/x-systemd.device-timeout=120s/' /etc/fstab
    say "fstab: таймаут ожидания медиатеки увеличен до 120 с (копия: /etc/fstab.slimhub-bak) — нужно для деградированного RAID"
  fi
  install -Dm644 "$REPO/system/runtipi/docker-after-media.conf" /etc/systemd/system/docker.service.d/slimhub-media.conf
  [ -d /run/systemd/system ] && systemctl daemon-reload
  findmnt /opt/runtipi/media >/dev/null 2>&1 || warn "медиатека /opt/runtipi/media есть в fstab, но не подключена: sudo mount /opt/runtipi/media"
else
  rm -f /etc/systemd/system/docker.service.d/slimhub-media.conf
  [ -d /opt/runtipi ] && warn "медиатека Runtipi (/opt/runtipi/media) на системном диске. Перенести на RAID или отдельный диск: docs/05-integrations.md"
fi

# Контейнеры получают DNS только при запуске: Docker ждёт, пока сеть его выдаст (действует со следующей загрузки)
if command -v dockerd >/dev/null 2>&1; then
  install -Dm644 "$REPO/system/runtipi/docker-wait-dns.conf" /etc/systemd/system/docker.service.d/slimhub-dns.conf
  [ -d /run/systemd/system ] && systemctl daemon-reload
fi

# Программная отрисовка (виртуальные машины)
if [ "$SOFTWARE_RENDER" -eq 1 ]; then
  say "Включаю программную отрисовку лаунчера (GTK: cairo, WebKit: Mesa llvmpipe)"
  install -Dm644 "$REPO/system/software-render.conf" /etc/systemd/user/slimhub.service.d/software-render.conf
else
  rm -f /etc/systemd/user/slimhub.service.d/software-render.conf
  rmdir /etc/systemd/user/slimhub.service.d 2>/dev/null || true
fi

# Киоски открываются во встроенном окне WebKit (slimhub.webapp). Прежние политики Chromium/Chrome от Slimhub убираем;
# сам браузер, если его поставили раньше, не трогаем: удалить — sudo snap remove chromium.
rm -f /etc/chromium-browser/policies/managed/slimhub.json /etc/chromium/policies/managed/slimhub.json \
      /etc/opt/chrome/policies/managed/slimhub.json

# AppArmor: WebKitGTK запускает bubblewrap, которому в Ubuntu 24.04+ нужен профиль с разрешением userns.
if [ -d /etc/apparmor.d ] && command -v apparmor_parser >/dev/null 2>&1; then
  if ! grep -qs 'userns' /etc/apparmor.d/bwrap* 2>/dev/null; then
    say "Устанавливаю профиль AppArmor для bwrap"
    install -Dm644 "$REPO/system/apparmor-bwrap" /etc/apparmor.d/slimhub-bwrap
    apparmor_parser -r /etc/apparmor.d/slimhub-bwrap || warn "не удалось загрузить профиль AppArmor bwrap"
  fi
fi

# ---------- число планок памяти (энергопотребление) ----------
# Помощник slimhub-dmi только выводит `dmidecode -t 17`; правило sudo разрешает пользователю лаунчера запускать лишь его.
if [ "$DMI" -eq 1 ]; then
  say "Энергопотребление: помощник slimhub-dmi для подсчёта планок памяти"
  [[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "имя пользователя для правила sudo: $USER_NAME"
  install -D -m 0755 -o root -g root "$REPO/system/memory/slimhub-dmi" /usr/local/sbin/slimhub-dmi
  DMI_SUDO="$(mktemp)"
  sed "s/@USER@/$USER_NAME/" "$REPO/system/memory/sudoers" > "$DMI_SUDO"
  if visudo -cf "$DMI_SUDO" >/dev/null 2>&1; then
    install -m 0440 -o root -g root "$DMI_SUDO" /etc/sudoers.d/slimhub-dmi
  else
    warn "visudo отклонил правило sudo для slimhub-dmi — планки памяти будут считаться как 2"
  fi
  rm -f "$DMI_SUDO"
else
  rm -f /usr/local/sbin/slimhub-dmi /etc/sudoers.d/slimhub-dmi
fi

# ---------- контроль здоровья дисков ----------
# Таймер slimhub-smart от root читает SMART всех дисков и состояние RAID; лаунчер читает только результат.
if [ "$SMART" -eq 1 ]; then
  say "Контроль здоровья дисков: slimhub-smart.timer"
  install -D -m 0644 -o root -g root "$REPO/slimhub/smart.py" /usr/local/lib/slimhub-smart/smart.py
  install -D -m 0755 -o root -g root "$REPO/system/smart/slimhub-smart" /usr/local/sbin/slimhub-smart
  install -D -m 0644 "$REPO/system/smart/slimhub-smart.service" /etc/systemd/system/slimhub-smart.service
  install -D -m 0644 "$REPO/system/smart/slimhub-smart.timer" /etc/systemd/system/slimhub-smart.timer
  if [ -n "$NOTIFY_URL" ]; then
    # адрес темы ntfy — по сути пароль на чтение уведомлений: файл доступен только root
    python3 -I - "$NOTIFY_URL" <<'PY'
import json, os, sys
path = "/etc/slimhub/smart.json"
os.makedirs(os.path.dirname(path), exist_ok=True)
try:
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
except (OSError, ValueError):
    cfg = {"language": "en"}
cfg["notify_url"] = sys.argv[1]
with open(path, "w", encoding="utf-8") as f:
    json.dump(cfg, f, ensure_ascii=False, indent=2)
os.chmod(path, 0o600)
PY
  fi
  if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    systemctl enable --now slimhub-smart.timer >/dev/null 2>&1 || warn "не удалось включить slimhub-smart.timer"
    systemctl start --no-block slimhub-smart.service 2>/dev/null || true
  fi
  command -v smartctl >/dev/null 2>&1 || warn "smartctl не установлен — SMART не читается (sudo apt install smartmontools)"
else
  systemctl disable --now slimhub-smart.timer >/dev/null 2>&1 || true
  rm -f /etc/systemd/system/slimhub-smart.timer /etc/systemd/system/slimhub-smart.service /usr/local/sbin/slimhub-smart
  rm -rf /usr/local/lib/slimhub-smart /var/lib/slimhub-smart
fi

# ---------- адрес сервера в Runtipi ----------
# Runtipi запоминает адрес сервера при установке; сервер переехал (кабель → Wi-Fi, новый адрес от роутера) —
# ссылки на панели Runtipi и runtipi-cli перестают работать. slimhub-tipi-ip (root, таймер раз в минуту и
# NetworkManager при смене сети) ставит текущий адрес сам; не вышло — «Требует внимания» с кнопкой «Исправить».
TIPI_IP_FILES=(/etc/systemd/system/slimhub-tipi-ip.timer /etc/systemd/system/slimhub-tipi-ip.service
               /usr/local/sbin/slimhub-tipi-ip /etc/sudoers.d/slimhub-tipi-ip /etc/NetworkManager/dispatcher.d/90-slimhub-tipi-ip)
if [ "$RUNTIPI" -eq 1 ] && [ -d /opt/runtipi ]; then
  say "Адрес сервера в Runtipi: slimhub-tipi-ip.timer"
  [[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "имя пользователя для правила sudo: $USER_NAME"
  install -D -m 0644 -o root -g root "$REPO/slimhub/tipiip.py" /usr/local/lib/slimhub-tipi-ip/tipiip.py
  install -D -m 0755 -o root -g root "$REPO/system/tipi-ip/slimhub-tipi-ip" /usr/local/sbin/slimhub-tipi-ip
  install -D -m 0644 "$REPO/system/tipi-ip/slimhub-tipi-ip.service" /etc/systemd/system/slimhub-tipi-ip.service
  install -D -m 0644 "$REPO/system/tipi-ip/slimhub-tipi-ip.timer" /etc/systemd/system/slimhub-tipi-ip.timer
  if [ -d /etc/NetworkManager/dispatcher.d ]; then
    install -m 0755 -o root -g root "$REPO/system/tipi-ip/90-slimhub-tipi-ip" /etc/NetworkManager/dispatcher.d/90-slimhub-tipi-ip
  fi
  TIPI_SUDO="$(mktemp)"
  sed "s/@USER@/$USER_NAME/" "$REPO/system/tipi-ip/sudoers" > "$TIPI_SUDO"
  if visudo -cf "$TIPI_SUDO" >/dev/null 2>&1; then
    install -m 0440 -o root -g root "$TIPI_SUDO" /etc/sudoers.d/slimhub-tipi-ip
  else
    warn "visudo отклонил правило sudo для slimhub-tipi-ip — кнопка «Исправить» не заработает"
  fi
  rm -f "$TIPI_SUDO"
  if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    systemctl enable --now slimhub-tipi-ip.timer >/dev/null 2>&1 || warn "не удалось включить slimhub-tipi-ip.timer"
    systemctl start --no-block slimhub-tipi-ip.service 2>/dev/null || true
  fi
else
  systemctl disable --now slimhub-tipi-ip.timer >/dev/null 2>&1 || true
  rm -f "${TIPI_IP_FILES[@]}"
  rm -rf /usr/local/lib/slimhub-tipi-ip /var/lib/slimhub-tipi-ip
fi

# ---------- мастер RAID ----------
# Лаунчер читает состояние дисков сам, а создание массива и замену диска выполняет только помощник slimhub-raid
# от root через sudo (правило ниже). Помощник копируется в каталог root: пользователь его не изменит.
if [ "$RAID" -eq 1 ]; then
  say "Мастер RAID: помощник slimhub-raid и правило sudo для $USER_NAME"
  [[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "имя пользователя для правила sudo: $USER_NAME"
  install -D -m 0644 -o root -g root "$REPO/slimhub/raidctl.py" /usr/local/lib/slimhub-raid/raidctl.py
  install -D -m 0755 -o root -g root "$REPO/system/raid/slimhub-raid" /usr/local/sbin/slimhub-raid
  RAID_SUDO="$(mktemp)"
  sed "s/@USER@/$USER_NAME/" "$REPO/system/raid/sudoers" > "$RAID_SUDO"
  if visudo -cf "$RAID_SUDO" >/dev/null 2>&1; then
    install -m 0440 -o root -g root "$RAID_SUDO" /etc/sudoers.d/slimhub-raid
  else
    warn "visudo отклонил правило sudo для мастера RAID — мастер сможет только показывать диски"
  fi
  rm -f "$RAID_SUDO"
  # При загрузке: диск массива не нашёлся — запустить массив без него, пока systemd ещё ждёт медиатеку
  install -D -m 0644 "$REPO/system/raid/slimhub-raid-boot.service" /etc/systemd/system/slimhub-raid-boot.service
  [ -d /run/systemd/system ] && systemctl daemon-reload
  systemctl enable slimhub-raid-boot.service >/dev/null 2>&1 || warn "не удалось включить slimhub-raid-boot.service"
  command -v mdadm >/dev/null 2>&1 || warn "mdadm не установлен — мастер RAID не сможет создавать массивы (sudo apt install mdadm)"
else
  systemctl disable slimhub-raid-boot.service >/dev/null 2>&1 || true
  rm -f /usr/local/sbin/slimhub-raid /etc/sudoers.d/slimhub-raid /etc/systemd/system/slimhub-raid-boot.service
  rm -rf /usr/local/lib/slimhub-raid
fi

# ---------- резервные копии ----------
# Копии делает помощник slimhub-backup от root: лаунчер вызывает его через sudo (правило — только эти действия),
# расписание — systemd (slimhub-backup.timer). Настройки и ключ: /etc/slimhub-backup (только root).
if [ "$BACKUP" -eq 1 ]; then
  say "Резервные копии: помощник slimhub-backup, расписание и правило sudo для $USER_NAME"
  [[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "имя пользователя для правила sudo: $USER_NAME"
  install -D -m 0644 -o root -g root "$REPO/slimhub/backupctl.py" /usr/local/lib/slimhub-backup/backupctl.py
  install -D -m 0644 -o root -g root "$REPO/slimhub/cloudstore.py" /usr/local/lib/slimhub-backup/cloudstore.py
  rm -f /usr/local/lib/slimhub-backup/backupcloud.py    # прежнее имя общего модуля облаков
  rm -rf /usr/local/lib/slimhub-backup/backuplib        # части помощника ставятся заново: без старых модулей и кэша
  for part in "$REPO"/slimhub/backuplib/*.py; do
    install -D -m 0644 -o root -g root "$part" "/usr/local/lib/slimhub-backup/backuplib/$(basename "$part")"
  done
  install -D -m 0644 -o root -g root "$REPO/slimhub/backup_words.txt" /usr/local/lib/slimhub-backup/backup_words.txt
  install -D -m 0755 -o root -g root "$REPO/system/backup/slimhub-backup" /usr/local/sbin/slimhub-backup
  BACKUP_SUDO="$(mktemp)"
  sed "s/@USER@/$USER_NAME/" "$REPO/system/backup/sudoers" > "$BACKUP_SUDO"
  if visudo -cf "$BACKUP_SUDO" >/dev/null 2>&1; then
    install -m 0440 -o root -g root "$BACKUP_SUDO" /etc/sudoers.d/slimhub-backup
  else
    warn "visudo отклонил правило sudo для резервных копий — окно «Резервные копии» не заработает"
  fi
  rm -f "$BACKUP_SUDO"
  install -Dm644 "$REPO/system/backup/slimhub-backup.service" /etc/systemd/system/slimhub-backup.service
  install -Dm644 "$REPO/system/backup/slimhub-backup.timer" /etc/systemd/system/slimhub-backup.timer
  if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    systemctl enable --now slimhub-backup.timer >/dev/null 2>&1 || warn "не удалось включить slimhub-backup.timer"
  fi
  command -v restic >/dev/null 2>&1 || warn "restic не установлен — копии не будут делаться (sudo apt install restic)"
  command -v rclone >/dev/null 2>&1 || warn "rclone не установлен — копии в облако недоступны (sudo apt install rclone)"
  command -v nft >/dev/null 2>&1 || warn "nftables не установлен — копия при включённом VPN не начнётся (sudo apt install nftables)"
else
  systemctl disable --now slimhub-backup.timer >/dev/null 2>&1 || true
  rm -f /etc/systemd/system/slimhub-backup.timer /etc/systemd/system/slimhub-backup.service \
        /usr/local/sbin/slimhub-backup /etc/sudoers.d/slimhub-backup
  rm -rf /usr/local/lib/slimhub-backup
fi

# ---------- сетевые папки (SMB) ----------
# Samba настраивает помощник slimhub-shares от root: лаунчер вызывает его через sudo (правило — только эти действия),
# параметры и пароль идут через stdin. Состояние без паролей: /var/lib/slimhub-shares. Корзины чистит таймер.
if [ "$SHARES" -eq 1 ]; then
  say "Сетевые папки: помощник slimhub-shares и правило sudo для $USER_NAME"
  [[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "имя пользователя для правила sudo: $USER_NAME"
  install -D -m 0644 -o root -g root "$REPO/slimhub/sharesctl.py" /usr/local/lib/slimhub-shares/sharesctl.py
  install -D -m 0755 -o root -g root "$REPO/system/shares/slimhub-shares" /usr/local/sbin/slimhub-shares
  SHARES_SUDO="$(mktemp)"
  sed "s/@USER@/$USER_NAME/" "$REPO/system/shares/sudoers" > "$SHARES_SUDO"
  if visudo -cf "$SHARES_SUDO" >/dev/null 2>&1; then
    install -m 0440 -o root -g root "$SHARES_SUDO" /etc/sudoers.d/slimhub-shares
  else
    warn "visudo отклонил правило sudo для сетевых папок — окно «Сетевые папки» не заработает"
  fi
  rm -f "$SHARES_SUDO"
  install -Dm644 "$REPO/system/shares/slimhub-shares-clean.service" /etc/systemd/system/slimhub-shares-clean.service
  install -Dm644 "$REPO/system/shares/slimhub-shares-clean.timer" /etc/systemd/system/slimhub-shares-clean.timer
  if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    systemctl enable --now slimhub-shares-clean.timer >/dev/null 2>&1 || warn "не удалось включить slimhub-shares-clean.timer"
  fi
  # уже настроенные папки — пересоздать конфигурацию новой версией помощника
  /usr/local/sbin/slimhub-shares apply >/dev/null || warn "настройка сетевых папок не обновлена: sudo slimhub-shares apply"
  command -v smbd >/dev/null 2>&1 || warn "samba не установлена — сетевые папки не заработают (sudo apt install samba)"
else
  [ -x /usr/local/sbin/slimhub-shares ] && /usr/local/sbin/slimhub-shares teardown >/dev/null 2>&1 || true
  systemctl disable --now slimhub-shares-clean.timer >/dev/null 2>&1 || true
  rm -f /etc/systemd/system/slimhub-shares-clean.timer /etc/systemd/system/slimhub-shares-clean.service \
        /usr/local/sbin/slimhub-shares /etc/sudoers.d/slimhub-shares
  rm -rf /usr/local/lib/slimhub-shares
fi

# ---------- USB-диски и окно «Файлы» ----------
# Диск подключает (только для чтения) и файлы копирует помощник slimhub-files; лаунчер вызывает его через sudo.
if [ "$FILES" -eq 1 ]; then
  say "Файлы и USB-диски: помощник slimhub-files и правило sudo для $USER_NAME"
  [[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "имя пользователя для правила sudo: $USER_NAME"
  install -D -m 0644 -o root -g root "$REPO/slimhub/filesctl.py" /usr/local/lib/slimhub-files/filesctl.py
  install -D -m 0644 -o root -g root "$REPO/slimhub/sharesctl.py" /usr/local/lib/slimhub-files/sharesctl.py
  install -D -m 0644 -o root -g root "$REPO/slimhub/conflicts.py" /usr/local/lib/slimhub-files/conflicts.py
  install -D -m 0755 -o root -g root "$REPO/system/files/slimhub-files" /usr/local/sbin/slimhub-files
  FILES_SUDO="$(mktemp)"
  sed "s/@USER@/$USER_NAME/" "$REPO/system/files/sudoers" > "$FILES_SUDO"
  if visudo -cf "$FILES_SUDO" >/dev/null 2>&1; then
    install -m 0440 -o root -g root "$FILES_SUDO" /etc/sudoers.d/slimhub-files
  else
    warn "visudo отклонил правило sudo для окна «Файлы» — USB-диски не откроются"
  fi
  rm -f "$FILES_SUDO"
else
  rm -f /usr/local/sbin/slimhub-files /etc/sudoers.d/slimhub-files
  rm -rf /usr/local/lib/slimhub-files
fi

# ---------- хранилища: облака и диски для Фильмотеки и копий ----------
# Вход в облака, постоянные диски и медиатеки Фильмотеки из них — помощник slimhub-storage от root: лаунчер и Фильмотека
# вызывают его через sudo (правило — только эти действия). Данные входа: /etc/slimhub-storage (только root).
# Медиатеки подключаются в /run/slimhub-storage/lib (Jellyfin: /media/storage) при загрузке и раз в 5 минут.
if [ "$STORAGE" -eq 1 ]; then
  say "Хранилища: помощник slimhub-storage, подключение медиатек и правило sudo для $USER_NAME"
  [[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "имя пользователя для правила sudo: $USER_NAME"
  install -D -m 0644 -o root -g root "$REPO/slimhub/storagectl.py" /usr/local/lib/slimhub-storage/storagectl.py
  install -D -m 0644 -o root -g root "$REPO/slimhub/cloudstore.py" /usr/local/lib/slimhub-storage/cloudstore.py
  install -D -m 0644 -o root -g root "$REPO/slimhub/conflicts.py" /usr/local/lib/slimhub-storage/conflicts.py
  install -D -m 0644 -o root -g root "$REPO/system/runtipi/user-config-jellyfin.yml" /usr/local/lib/slimhub-storage/user-config-jellyfin.yml
  install -D -m 0755 -o root -g root "$REPO/system/storage/slimhub-storage" /usr/local/sbin/slimhub-storage
  install -D -m 0644 "$REPO/system/storage/tmpfiles.conf" /etc/tmpfiles.d/slimhub-storage.conf
  systemd-tmpfiles --create /etc/tmpfiles.d/slimhub-storage.conf 2>/dev/null || true
  STORAGE_SUDO="$(mktemp)"
  sed "s/@USER@/$USER_NAME/" "$REPO/system/storage/sudoers" > "$STORAGE_SUDO"
  if visudo -cf "$STORAGE_SUDO" >/dev/null 2>&1; then
    install -m 0440 -o root -g root "$STORAGE_SUDO" /etc/sudoers.d/slimhub-storage
  else
    warn "visudo отклонил правило sudo для хранилищ — окно «Хранилища» не заработает"
  fi
  rm -f "$STORAGE_SUDO"
  # AppArmor (Ubuntu 26.04+): профиль fusermount3 не пускает rclone mount в /run/slimhub-storage/lib — свой блок
  # в local/fusermount3 между метками, чужие строки файла не трогаем
  if [ -f /etc/apparmor.d/fusermount3 ] && command -v apparmor_parser >/dev/null 2>&1; then
    FM_LOCAL=/etc/apparmor.d/local/fusermount3
    mkdir -p /etc/apparmor.d/local
    touch "$FM_LOCAL"
    sed -i '/^# slimhub-storage begin$/,/^# slimhub-storage end$/d' "$FM_LOCAL"
    cat "$REPO/system/storage/apparmor-fusermount3" >> "$FM_LOCAL"
    apparmor_parser -r /etc/apparmor.d/fusermount3 || warn "не удалось обновить профиль AppArmor fusermount3 — облака не подключатся к Фильмотеке"
  fi
  install -Dm644 "$REPO/system/storage/slimhub-storage.service" /etc/systemd/system/slimhub-storage.service
  install -Dm644 "$REPO/system/storage/slimhub-storage.timer" /etc/systemd/system/slimhub-storage.timer
  if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    systemctl enable --now slimhub-storage.timer >/dev/null 2>&1 || warn "не удалось включить slimhub-storage.timer"
    # входы в облака прежних версий (у копий) переносятся в общее место; медиатеки подключаются сразу
    /usr/local/sbin/slimhub-storage tick </dev/null >/dev/null 2>&1 || warn "хранилища не подключились: sudo slimhub-storage tick"
  fi
  command -v rclone >/dev/null 2>&1 || warn "rclone не установлен — облака недоступны (sudo apt install rclone)"
  command -v fusermount3 >/dev/null 2>&1 || warn "fuse3 не установлен — облака не подключатся к Фильмотеке (sudo apt install fuse3)"
else
  systemctl disable --now slimhub-storage.timer >/dev/null 2>&1 || true
  for u in $(systemctl list-units --plain --no-legend 'slimhub-storage-lib-*' 2>/dev/null | awk '{print $1}'); do
    systemctl stop "$u" >/dev/null 2>&1 || true
  done
  rm -f /etc/systemd/system/slimhub-storage.timer /etc/systemd/system/slimhub-storage.service \
        /usr/local/sbin/slimhub-storage /etc/sudoers.d/slimhub-storage /etc/tmpfiles.d/slimhub-storage.conf
  rm -rf /usr/local/lib/slimhub-storage
  if [ -f /etc/apparmor.d/local/fusermount3 ]; then
    sed -i '/^# slimhub-storage begin$/,/^# slimhub-storage end$/d' /etc/apparmor.d/local/fusermount3
    [ -f /etc/apparmor.d/fusermount3 ] && apparmor_parser -r /etc/apparmor.d/fusermount3 2>/dev/null || true
  fi
fi

# ---------- обновление из лаунчера ----------
# Помощник slimhub-update от root качает релиз с GitHub, проверяет подпись ключом из system/update/allowed_signers
# и запускает install.sh из релиза. Лаунчер передаёт только номер версии.
say "Обновление из лаунчера: помощник slimhub-update и правило sudo для $USER_NAME"
[[ "$USER_NAME" =~ ^[a-z_][a-z0-9_-]*$ ]] || die "имя пользователя для правила sudo: $USER_NAME"
command -v ssh-keygen >/dev/null 2>&1 || warn "нет ssh-keygen (пакет openssh-client): обновление из лаунчера не сработает"
install -D -m 0644 -o root -g root "$REPO/slimhub/updatectl.py" /usr/local/lib/slimhub-update/updatectl.py
install -D -m 0644 -o root -g root "$REPO/system/update/allowed_signers" /usr/local/lib/slimhub-update/allowed_signers
install -D -m 0755 -o root -g root "$REPO/system/update/slimhub-update" /usr/local/sbin/slimhub-update
UPD_SUDO="$(mktemp)"
sed "s/@USER@/$USER_NAME/" "$REPO/system/update/sudoers" > "$UPD_SUDO"
if visudo -cf "$UPD_SUDO" >/dev/null 2>&1; then
  install -m 0440 -o root -g root "$UPD_SUDO" /etc/sudoers.d/slimhub-update
else
  warn "visudo отклонил правило sudo для обновления — из лаунчера оно не запустится"
fi
rm -f "$UPD_SUDO"

# ---------- sway для пользователя ----------
if [ "$SWAY_CONFIG" -eq 1 ]; then
  SWAY_DIR="$USER_HOME/.config/sway"
  SWAY_USER="$SWAY_DIR/config"
  INCLUDE="include $ETC/sway.conf"
  install -d -o "$USER_NAME" -g "$USER_GROUP" "$USER_HOME/.config" "$SWAY_DIR"
  if [ -f "$SWAY_USER" ] && grep -qxF "$INCLUDE" "$SWAY_USER"; then
    say "~/.config/sway/config уже подключает Slimhub"
  else
    if [ -f "$SWAY_USER" ]; then
      BK="$SWAY_USER.before-slimhub.$(date +%Y%m%d-%H%M%S)"
      cp -a "$SWAY_USER" "$BK"
      warn "старая конфигурация sway сохранена в $BK"
    fi
    cat > "$SWAY_USER" <<EOF
# Конфигурация sway для Slimhub. Основные настройки — в $ETC/sway.conf.
$INCLUDE

# Firefox всегда в фоне на рабочем столе 2 — URL-ярлыки открываются мгновенно.
# Закомментируйте, чтобы экономить память: Firefox запустится при первом открытии ярлыка.
exec firefox

# Свои настройки ниже перекрывают значения из $ETC/sway.conf, например:
# output HDMI-A-1 mode 3840x2160@60Hz scale 2
# input type:keyboard xkb_layout "de,ru"
EOF
    chown "$USER_NAME:$USER_GROUP" "$SWAY_USER"
  fi
fi

# ---------- автовход ----------
if [ "$AUTOLOGIN" -eq 1 ]; then
  say "Настраиваю автовход $USER_NAME на tty1 и запуск sway"
  install -d /etc/systemd/system/getty@tty1.service.d
  cat > /etc/systemd/system/getty@tty1.service.d/slimhub-autologin.conf <<EOF
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin $USER_NAME --noclear %I \$TERM
EOF
  # bash при входе читает ТОЛЬКО первый из ~/.bash_profile, ~/.bash_login, ~/.profile. Если
  # ~/.bash_profile или ~/.bash_login есть, без блока в них sway не запустился бы. Поэтому
  # блок пишется в ~/.profile и в каждый из этих файлов, который существует.
  PROFILES=("$USER_HOME/.profile")
  for f in .bash_profile .bash_login; do [ -f "$USER_HOME/$f" ] && PROFILES+=("$USER_HOME/$f"); done
  for PROFILE in "${PROFILES[@]}"; do
  touch "$PROFILE"; chown "$USER_NAME:$USER_GROUP" "$PROFILE"
  # Блок всегда пересоздаётся: так при обновлении он получает новые строки (например, чтение sway.env).
  sed -i '/# >>> slimhub >>>/,/# <<< slimhub <<</d' "$PROFILE"
  cat >> "$PROFILE" <<'EOF'

# >>> slimhub >>>
# Запуск экрана ТВ при входе на tty1 (добавлено установщиком Slimhub)
if [ -z "${WAYLAND_DISPLAY:-}" ] && [ "$(tty)" = "/dev/tty1" ]; then
  [ -r /etc/slimhub/sway.env ] && . /etc/slimhub/sway.env
  mkdir -p "$HOME/.local/state/slimhub"
  # Журнал прошлого запуска сохраняется (sway.log.prev), чтобы разбирать сбой после перезагрузки.
  [ -f "$HOME/.local/state/slimhub/sway.log" ] && mv -f "$HOME/.local/state/slimhub/sway.log" "$HOME/.local/state/slimhub/sway.log.prev"
  exec sway > "$HOME/.local/state/slimhub/sway.log" 2>&1
fi
# <<< slimhub <<<
EOF
  done
  systemctl daemon-reload 2>/dev/null || true
fi

# ---------- права ----------
if [ "$POLKIT" -eq 1 ]; then
  say "Разрешаю $USER_NAME перезагрузку, выключение, Wi-Fi и смену времени (polkit)"
  install -d /etc/polkit-1/rules.d
  sed "s/@USER@/$USER_NAME/g" "$REPO/system/polkit.rules.in" > /etc/polkit-1/rules.d/50-slimhub.rules
  chmod 644 /etc/polkit-1/rules.d/50-slimhub.rules
fi

if [ "$DOCKER_GROUP" -eq 1 ]; then
  if getent group docker >/dev/null; then
    if ! id -nG "$USER_NAME" | tr ' ' '\n' | grep -qx docker; then
      say "Добавляю $USER_NAME в группу docker (для списка контейнеров)"
      usermod -aG docker "$USER_NAME"
      warn "группа docker даёт права, равные root. Отказаться: --no-docker-group"
    fi
  else
    warn "группа docker не найдена (запуск с --no-apt?) — список контейнеров появится после установки docker.io и повторного запуска install.sh"
  fi
fi

# Bluetooth: служба bluetoothd и группа bluetooth. Лаунчер — служба systemd --user вне активной сессии,
# поэтому правило D-Bus «для пользователя у консоли» к нему не относится; группа bluetooth пускает его к bluetoothd.
if [ "$BLUETOOTH" -eq 1 ] && command -v bluetoothctl >/dev/null 2>&1; then
  systemctl enable --now bluetooth.service >/dev/null 2>&1 || warn "служба bluetooth не запустилась: systemctl status bluetooth"
  # WirePlumber, запущенный до установки libspa-0.2-bluetooth, Bluetooth не видит: без перезапуска BlueZ отвечает
  # «Protocol not available» и ни наушники, ни звук с телефона не работают.
  systemctl --user -M "$USER_NAME@" try-restart wireplumber.service >/dev/null 2>&1 || true
  if getent group bluetooth >/dev/null && ! id -nG "$USER_NAME" | tr ' ' '\n' | grep -qx bluetooth; then
    say "Добавляю $USER_NAME в группу bluetooth (окно «Bluetooth» в лаунчере)"
    usermod -aG bluetooth "$USER_NAME"
  fi
fi

# Каталоги пользователя
install -d -o "$USER_NAME" -g "$USER_GROUP" "$USER_HOME/.config/slimhub" "$USER_HOME/.config/slimhub/wallpapers"
# Раскладки физической клавиатуры: файл пишет лаунчер, sway подключает его из $ETC/sway.conf (include).
# Пустой файл — чтобы include всегда находил его; выбранные раскладки не трогаем.
KB_CONF="$USER_HOME/.config/slimhub/sway-keyboard.conf"
if [ ! -e "$KB_CONF" ]; then
  printf '# Раскладки физической клавиатуры: выбираются в лаунчере (Настройки → Регион).
' > "$KB_CONF"
  chown "$USER_NAME:$USER_GROUP" "$KB_CONF"
fi
# Кнопка пульта «Закрыть приложение»: файл пишет лаунчер, sway подключает его так же (include). Пустой — чтобы include находил его.
KEYS_CONF="$USER_HOME/.config/slimhub/sway-keys.conf"
if [ ! -e "$KEYS_CONF" ]; then
  printf '# Кнопка пульта «Закрыть приложение»: выбирается в лаунчере (Настройки → Кнопки).
' > "$KEYS_CONF"
  chown "$USER_NAME:$USER_GROUP" "$KEYS_CONF"
fi
# Удержание «Выкл. звук» (Настройки → Выходы): привязки пишет лаунчер, sway подключает файл так же (include).
MENU_CONF="$USER_HOME/.config/slimhub/sway-menu.conf"
if [ ! -e "$MENU_CONF" ]; then
  printf '# Удержание «Выкл. звук»: привязки пишет лаунчер (Настройки → Выходы).
' > "$MENU_CONF"
  chown "$USER_NAME:$USER_GROUP" "$MENU_CONF"
fi
# Кнопка «Голосовой поиск» (Настройки → Кнопки): привязку пишет лаунчер, sway подключает файл так же (include).
VOICE_CONF="$USER_HOME/.config/slimhub/sway-voice.conf"
if [ ! -e "$VOICE_CONF" ]; then
  printf '# Кнопка «Голосовой поиск»: выбирается в лаунчере (Настройки → Кнопки).\n' > "$VOICE_CONF"
  chown "$USER_NAME:$USER_GROUP" "$VOICE_CONF"
fi

# ---------- голосовой поиск ----------
# sherpa-onnx закреплённой версии, последний yt-dlp и модель распознавания, с проверкой. С --no-voice модель по умолчанию не
# качается (уже выбранная остаётся). Всё ставится от имени $USER_NAME в его домашнюю папку; по ночам обновляется YouTube.
VOICE_ARGS=(--default-model)
[ "$VOICE" -eq 1 ] || VOICE_ARGS=(--no-model)
RUN_DIR="/run/user/$(id -u "$USER_NAME")"
if [ -d "$RUN_DIR" ]; then systemctl --user -M "$USER_NAME@" daemon-reload >/dev/null 2>&1 || true; fi
if [ "$APT" -eq 1 ]; then
  say "Голосовой поиск и YouTube: загружаю и проверяю компоненты (несколько минут)"
  [ -d "$RUN_DIR" ] || RUN_DIR=""
  ( cd / && runuser -u "$USER_NAME" -- env HOME="$USER_HOME" XDG_RUNTIME_DIR="$RUN_DIR" "$BIN/slimhub-voice" install "${VOICE_ARGS[@]}" ) \
    || warn "не все компоненты голосового поиска готовы — следующая попытка ночью или в лаунчере: Настройки → Пульт и ввод → «Голосовой поиск»"
fi
if [ -d "/run/user/$(id -u "$USER_NAME")" ]; then
  systemctl --user -M "$USER_NAME@" start slimhub-voice-update.timer >/dev/null 2>&1 || true
  systemctl --user -M "$USER_NAME@" start slimhub-tv-check.timer >/dev/null 2>&1 || true
fi

say "Готово."
echo
if [ "$AUTOLOGIN" -eq 1 ]; then
  echo "  Запуск:       sudo reboot — автовход на tty1 запустит sway и лаунчер"
else
  echo "  Запуск:       войдите на tty1 под $USER_NAME и выполните: sway"
fi
echo "  Настройки:    $USER_HOME/.config/slimhub/config.json (создаётся при первом запуске)"
echo "  Журнал:       journalctl --user -u slimhub -f   (от имени $USER_NAME)"
echo "  Голос:        slimhub-voice status (от имени $USER_NAME); без модели распознавания — ./install.sh --no-voice"
[ "$OSK" -eq 1 ] && echo "  Клавиатура:   экранная клавиатура запускается вместе с sway (journalctl --user -u slimhub-osk)"
echo "  Выходы:       slimhub-outputs status; потеряли картинку — slimhub-outputs reset (по SSH)"
echo "  Удаление:     sudo ./uninstall.sh"
