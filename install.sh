#!/usr/bin/env bash
# Slimhub — установка на Ubuntu 24.04 и 26.04 LTS прямо из клона репозитория.
#
#   git clone https://github.com/trpromin/slimhub.git
#   cd slimhub
#   sudo ./install.sh
#
# Автовход на tty1 и запуск sway включены по умолчанию (отключить: --no-autologin).
# Повторный запуск обновляет установку (git pull && sudo ./install.sh).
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
CHROMIUM=1
POLKIT=1
APT=1
SOFTWARE_RENDER=0
SOFTWARE_CURSOR=auto
HEALTH_LOG=1
COCKPIT=1
VPN=1
JELLYFIN=1
RUNTIPI=1
IMMICH=1
JELLYFIN_SERVER=1
CEC=1
WIFI=1

usage() {
  cat <<EOF
Использование: sudo ./install.sh [параметры]

  --user ИМЯ          пользователь, под которым работает экран ТВ (по умолчанию тот, кто вызвал sudo)
  --no-autologin      не настраивать автовход на tty1 и запуск sway (по умолчанию автовход включён)
  --autologin         то же, что по умолчанию (оставлено для совместимости)
  --no-sway-config    не трогать ~/.config/sway/config
  --no-docker-group   не добавлять пользователя в группу docker (список контейнеров будет недоступен)
  --no-firefox        не устанавливать Firefox
  --no-chromium       не устанавливать Chromium (киоски откроются во встроенном окне WebKit)
  --no-polkit         не разрешать перезагрузку и выключение без пароля
  --no-apt            не устанавливать пакеты (только файлы Slimhub)
  --no-cockpit        не устанавливать Cockpit (веб-панель сервера, порт 9090)
  --no-vpn            не устанавливать AdGuard VPN (adguardvpn-cli и служба slimhub-vpn, см. install-vpn.sh)
  --no-jellyfin       не устанавливать клиент Jellyfin Desktop (Flatpak)
  --no-jellyfin-server  не разворачивать Jellyfin Server в Docker (порт 8096)
  --no-runtipi        не устанавливать Runtipi (магазин приложений, порты 80/443)
  --no-immich         не разворачивать Immich в Docker (порт 2283, нужно ~6 ГБ места)
  --no-cec            не настраивать HDMI-CEC (пульт телевизора через USB-адаптер Pulse-Eight)
  --no-wifi           не ставить NetworkManager для Wi-Fi (подключение к Wi-Fi в Cockpit)
  --software-render   программная отрисовка лаунчера, GTK и WebKit без GPU (для виртуальных машин)
  --software-cursor   программный курсор мыши, если курсор не виден (в виртуальных машинах включается сам)
  --no-software-cursor  не включать программный курсор даже в виртуальной машине
  --no-health-log     не ставить журналирование состояния системы (slimhub-health.timer, постоянный журнал)
  -h, --help          эта справка
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_NAME="${2:-}"; shift ;;
    --autologin) AUTOLOGIN=1 ;;
    --no-autologin) AUTOLOGIN=0 ;;
    --no-sway-config) SWAY_CONFIG=0 ;;
    --no-docker-group) DOCKER_GROUP=0 ;;
    --no-firefox) FIREFOX=0 ;;
    --no-chromium) CHROMIUM=0 ;;
    --no-polkit) POLKIT=0 ;;
    --no-apt) APT=0 ;;
    --software-render) SOFTWARE_RENDER=1 ;;
    --software-cursor) SOFTWARE_CURSOR=1 ;;
    --no-software-cursor) SOFTWARE_CURSOR=0 ;;
    --no-health-log) HEALTH_LOG=0 ;;
    --no-cockpit) COCKPIT=0 ;;
    --no-vpn) VPN=0 ;;
    --no-jellyfin) JELLYFIN=0 ;;
    --no-runtipi) RUNTIPI=0 ;;
    --no-immich) IMMICH=0 ;;
    --no-jellyfin-server) JELLYFIN_SERVER=0 ;;
    --no-cec) CEC=0 ;;
    --no-wifi) WIFI=0 ;;
    --media-dir) echo "!! --media-dir больше не нужен: Jellyfin видит /mnt, /srv и /media целиком" >&2; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Неизвестный параметр: $1" >&2; usage; exit 2 ;;
  esac
  shift
done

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
  # DIAG: grim — снимки экрана для диагностики отрисовки (docs/09-diagnostics.md). Вырезать перед релизом.
  PKGS+=(grim)
  # Cockpit ставится без рекомендуемых пакетов, поэтому модуль дисков добавляем явно.
  # Модуль сети cockpit-networkmanager работает только с NetworkManager; Ubuntu Server по умолчанию
  # использует systemd-networkd (netplan), для него модуля Cockpit нет.
  if [ "$COCKPIT" -eq 1 ]; then
    PKGS+=(cockpit cockpit-storaged)
    systemctl is-active --quiet NetworkManager 2>/dev/null && PKGS+=(cockpit-networkmanager)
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
  [ "$JELLYFIN_SERVER" -eq 1 ] && PKGS+=(intel-gpu-tools)
  [ "$JELLYFIN" -eq 1 ] && PKGS+=(flatpak)
  # HDMI-CEC: cec-ctl и cec-follower (v4l-utils), inputattach для Pulse-Eight, ir-keytable для раскладки пульта
  [ "$CEC" -eq 1 ] && PKGS+=(v4l-utils inputattach ir-keytable)
  apt-get install -y --no-install-recommends "${PKGS[@]}"
  if [ "$FIREFOX" -eq 1 ] && ! command -v firefox >/dev/null 2>&1; then
    say "Устанавливаю Firefox (snap)"
    if command -v snap >/dev/null 2>&1; then snap install firefox || warn "Firefox не установлен, поставьте вручную"
    else apt-get install -y firefox || warn "Firefox не установлен, поставьте вручную"; fi
  fi
  # Chromium: окна-киоски для URL-ярлыков (--app, без вкладок и адресной строки).
  if [ "$CHROMIUM" -eq 1 ] && ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1 \
     && ! command -v google-chrome >/dev/null 2>&1 && [ ! -x /snap/bin/chromium ]; then
    say "Устанавливаю Chromium (snap) для режима киоска"
    if command -v snap >/dev/null 2>&1; then snap install chromium || warn "Chromium не установлен — киоски откроются во встроенном окне WebKit"
    else warn "snap недоступен — установите Chromium или Google Chrome вручную"; fi
  fi
fi

# ---------- дополнительные службы ----------
if [ "$APT" -eq 1 ]; then
  if [ "$COCKPIT" -eq 1 ]; then
    say "Cockpit: https://localhost:9090"
    systemctl enable --now cockpit.socket || warn "не удалось включить cockpit.socket"
  fi

  if [ "$JELLYFIN" -eq 1 ]; then
    say "Jellyfin Desktop (Flatpak)"
    flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo       && flatpak install --system -y flathub org.jellyfin.JellyfinDesktop       || warn "Jellyfin Desktop не установлен: sudo flatpak install flathub org.jellyfin.JellyfinDesktop"
  fi

  # AdGuard VPN: adguardvpn-cli и служба состояния slimhub-vpn (127.0.0.1:7381). VPN не подключается.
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

  # Immich: официальный docker-compose проекта, веб-интерфейс на http://localhost:2283
  if [ "$IMMICH" -eq 1 ] && [ ! -f /opt/immich/docker-compose.yml ]; then
    say "Immich (Docker), каталог /opt/immich"
    ( install -d /opt/immich/library /opt/immich/postgres && cd /opt/immich       && curl -fsSL -o docker-compose.yml https://github.com/immich-app/immich/releases/latest/download/docker-compose.yml       && curl -fsSL -o .env https://github.com/immich-app/immich/releases/latest/download/example.env       && sed -i -e "s|^UPLOAD_LOCATION=.*|UPLOAD_LOCATION=/opt/immich/library|"                 -e "s|^DB_DATA_LOCATION=.*|DB_DATA_LOCATION=/opt/immich/postgres|"                 -e "s|^DB_PASSWORD=.*|DB_PASSWORD=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' 
')|" .env       && chmod 600 .env       && docker compose up -d )       || warn "Immich не запущен: смотрите /opt/immich, docker compose logs"
  fi

  # Jellyfin Server: свой docker-compose в /opt/jellyfin по аналогии с Immich.
  # Конфигурация и кэш — на системном SSD. Корни дисков /mnt, /srv, /media подключены только для чтения:
  # папки медиатек выбираются в веб-интерфейсе Jellyfin. /dev/dri — для Intel QSV.
  if [ "$JELLYFIN_SERVER" -eq 1 ]; then
    JF=/opt/jellyfin
    # sha256 docker-compose.yml из прошлой версии Slimhub (одна папка MEDIA_DIR → /media).
    JF_OLD_COMPOSE=63a8c4f969e4de34e340ab1b89b58aa964efa2d1b77be9652845f06f5c6d6a2b
    install -d /mnt /srv /media
    if [ ! -f "$JF/docker-compose.yml" ]; then
      say "Jellyfin Server (Docker), каталог $JF; диски /mnt, /srv, /media — только чтение"
      JF_UID="$(id -u "$USER_NAME")"; JF_GID="$(id -g "$USER_NAME")"
      TZ_NAME="$(timedatectl show -p Timezone --value 2>/dev/null || true)"
      [ -n "$TZ_NAME" ] || TZ_NAME="$(cat /etc/timezone 2>/dev/null || echo Etc/UTC)"
      install -d -o "$JF_UID" -g "$JF_GID" "$JF/config" "$JF/cache"
      install -m644 "$REPO/system/jellyfin/docker-compose.yml" "$JF/docker-compose.yml"
      RENDER_GID="$(getent group render | cut -d: -f3 || true)"
      {
        echo "# Jellyfin Server (Slimhub). После правки: cd $JF && sudo docker compose up -d"
        echo "PUID=$JF_UID"
        echo "PGID=$JF_GID"
        echo "TZ=$TZ_NAME"
        echo "CACHE_DIR=$JF/cache"
        echo "RENDER_GID=${RENDER_GID:-0}"
      } > "$JF/.env"
      if [ -e /dev/dri/renderD128 ] && [ -n "$RENDER_GID" ]; then
        install -m644 "$REPO/system/jellyfin/docker-compose.gpu.yml" "$JF/docker-compose.override.yml"
      else
        warn "нет /dev/dri/renderD128 или группы render — Jellyfin без аппаратного транскодирования (виртуальная машина?)"
      fi
      if ( cd "$JF" && docker compose up -d ); then
        say "Jellyfin: http://localhost:8096 — медиатеки добавляйте из папок /mnt, /srv или /media"
      else
        warn "Jellyfin не запущен: смотрите $JF, docker compose logs"
      fi
    elif [ "$(sha256sum "$JF/docker-compose.yml" | cut -d' ' -f1)" = "$JF_OLD_COMPOSE" ]; then
      # Файл от прошлой версии и не изменён вручную: переводим на корни дисков, старый сохраняем.
      JF_BAK="$JF/docker-compose.yml.before-roots.$(date +%Y%m%d-%H%M%S)"
      cp -a "$JF/docker-compose.yml" "$JF_BAK"
      install -m644 "$REPO/system/jellyfin/docker-compose.yml" "$JF/docker-compose.yml"
      say "Jellyfin: вместо одной папки подключены /mnt, /srv, /media (старый файл: $JF_BAK)"
      warn "медиатеки, добавленные в Jellyfin из /media/…, укажите заново по путям сервера (например, /mnt/raid/фильмы)"
      ( cd "$JF" && docker compose up -d ) || warn "Jellyfin не перезапущен: cd $JF && sudo docker compose up -d"
    elif cmp -s "$JF/docker-compose.yml" "$REPO/system/jellyfin/docker-compose.yml"; then
      say "Jellyfin уже настроен ($JF)"
    else
      say "Jellyfin: $JF/docker-compose.yml изменён вручную — не трогаю (подключение дисков: docs/05-integrations.md)"
    fi
  fi
fi

# ---------- файлы Slimhub ----------
say "Копирую Slimhub в $PREFIX"
rm -rf "$PREFIX.new"
mkdir -p "$PREFIX.new"
cp -a "$REPO/slimhub" "$PREFIX.new/"
find "$PREFIX.new" -name '__pycache__' -type d -prune -exec rm -rf {} +
cp "$REPO/LICENSE" "$PREFIX.new/" 2>/dev/null || true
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
chmod 755 "$BIN/slimhub" "$BIN/slimhub-webapp"
install -Dm755 "$REPO/system/slimhub-home-on-empty" "$BIN/slimhub-home-on-empty"

say "Устанавливаю службу и конфигурацию sway"
install -Dm644 "$REPO/system/slimhub.service" /etc/systemd/user/slimhub.service
install -Dm644 "$REPO/system/sway.conf" "$ETC/sway.conf"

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
  udevadm control --reload 2>/dev/null || true
fi

# Программная отрисовка (виртуальные машины)
if [ "$SOFTWARE_RENDER" -eq 1 ]; then
  say "Включаю программную отрисовку лаунчера (GTK: cairo, WebKit: Mesa llvmpipe)"
  install -Dm644 "$REPO/system/software-render.conf" /etc/systemd/user/slimhub.service.d/software-render.conf
else
  rm -f /etc/systemd/user/slimhub.service.d/software-render.conf
  rmdir /etc/systemd/user/slimhub.service.d 2>/dev/null || true
fi

# Политики Chromium/Chrome для киосков: без предложения перевода, входа в аккаунт и вопроса о браузере по умолчанию.
# Пути: Chromium snap (/etc/chromium-browser), Chromium deb (/etc/chromium), Google Chrome (/etc/opt/chrome).
for d in /etc/chromium-browser/policies/managed /etc/chromium/policies/managed /etc/opt/chrome/policies/managed; do
  install -Dm644 "$REPO/system/chromium-policy.json" "$d/slimhub.json"
done

# AppArmor: WebKitGTK запускает bubblewrap, которому в Ubuntu 24.04+ нужен профиль с разрешением userns.
if [ -d /etc/apparmor.d ] && command -v apparmor_parser >/dev/null 2>&1; then
  if ! grep -qs 'userns' /etc/apparmor.d/bwrap* 2>/dev/null; then
    say "Устанавливаю профиль AppArmor для bwrap"
    install -Dm644 "$REPO/system/apparmor-bwrap" /etc/apparmor.d/slimhub-bwrap
    apparmor_parser -r /etc/apparmor.d/slimhub-bwrap || warn "не удалось загрузить профиль AppArmor bwrap"
  fi
fi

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
  say "Разрешаю $USER_NAME перезагрузку и выключение (polkit)"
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

# Каталоги пользователя
install -d -o "$USER_NAME" -g "$USER_GROUP" "$USER_HOME/.config/slimhub" "$USER_HOME/.config/slimhub/wallpapers"

say "Готово."
echo
if [ "$AUTOLOGIN" -eq 1 ]; then
  echo "  Запуск:       sudo reboot — автовход на tty1 запустит sway и лаунчер"
else
  echo "  Запуск:       войдите на tty1 под $USER_NAME и выполните: sway"
fi
echo "  Настройки:    $USER_HOME/.config/slimhub/config.json (создаётся при первом запуске)"
echo "  Журнал:       journalctl --user -u slimhub -f   (от имени $USER_NAME)"
echo "  Удаление:     sudo ./uninstall.sh"
