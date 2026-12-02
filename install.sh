#!/usr/bin/env bash
# Slimhub — установка на Ubuntu 24.04 LTS прямо из клона репозитория.
#
#   git clone https://github.com/trpromin/slimhub.git
#   cd slimhub
#   sudo ./install.sh --autologin
#
# Повторный запуск обновляет установку (git pull && sudo ./install.sh).
set -euo pipefail

PREFIX=/opt/slimhub
ETC=/etc/slimhub
BIN=/usr/local/bin
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

USER_NAME="${SUDO_USER:-}"
AUTOLOGIN=0
SWAY_CONFIG=1
DOCKER_GROUP=1
FIREFOX=1
POLKIT=1
APT=1
SOFTWARE_RENDER=0

usage() {
  cat <<EOF
Использование: sudo ./install.sh [параметры]

  --user ИМЯ          пользователь, под которым работает экран ТВ (по умолчанию тот, кто вызвал sudo)
  --autologin         автовход на tty1 и запуск sway при входе
  --no-sway-config    не трогать ~/.config/sway/config
  --no-docker-group   не добавлять пользователя в группу docker (список контейнеров будет недоступен)
  --no-firefox        не устанавливать Firefox
  --no-polkit         не разрешать перезагрузку и выключение без пароля
  --no-apt            не устанавливать пакеты (только файлы Slimhub)
  --software-render   программная отрисовка лаунчера (для виртуальных машин без GL)
  -h, --help          эта справка
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_NAME="${2:-}"; shift ;;
    --autologin) AUTOLOGIN=1 ;;
    --no-sway-config) SWAY_CONFIG=0 ;;
    --no-docker-group) DOCKER_GROUP=0 ;;
    --no-firefox) FIREFOX=0 ;;
    --no-polkit) POLKIT=0 ;;
    --no-apt) APT=0 ;;
    --software-render) SOFTWARE_RENDER=1 ;;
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
  if [ "${ID:-}" != "ubuntu" ]; then warn "проверено на Ubuntu 24.04, у вас ${PRETTY_NAME:-неизвестная система}"; fi
fi

# Лаунчер запускается как «python3 -P» (флаг появился в Python 3.11; в Ubuntu 22.04 — 3.10).
if command -v /usr/bin/python3 >/dev/null 2>&1 &&    ! /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  die "нужен Python 3.11 или новее (Ubuntu 24.04). Обновите систему: sudo do-release-upgrade"
fi

# В виртуальной машине GTK4 часто не работает с GL — подсказываем про --software-render.
VIRT="$(systemd-detect-virt 2>/dev/null || true)"
if [ -n "$VIRT" ] && [ "$VIRT" != "none" ] && [ "$SOFTWARE_RENDER" -eq 0 ]; then
  warn "обнаружена виртуальная машина ($VIRT). Если лаунчер падает с «Protocol error», установите с --software-render"
fi

# ---------- пакеты ----------
if [ "$APT" -eq 1 ]; then
  say "Устанавливаю пакеты"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  PKGS=(python3 python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0
        sway swayidle foot wl-clipboard xdg-desktop-portal-wlr
        pipewire pipewire-pulse wireplumber
        dbus-user-session polkitd apparmor docker.io)
  apt-get install -y --no-install-recommends "${PKGS[@]}"
  if [ "$FIREFOX" -eq 1 ] && ! command -v firefox >/dev/null 2>&1; then
    say "Устанавливаю Firefox (snap)"
    if command -v snap >/dev/null 2>&1; then snap install firefox || warn "Firefox не установлен, поставьте вручную"
    else apt-get install -y firefox || warn "Firefox не установлен, поставьте вручную"; fi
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

# Программная отрисовка (виртуальные машины)
if [ "$SOFTWARE_RENDER" -eq 1 ]; then
  say "Включаю программную отрисовку лаунчера (GSK_RENDERER=cairo)"
  install -Dm644 "$REPO/system/software-render.conf" /etc/systemd/user/slimhub.service.d/software-render.conf
else
  rm -f /etc/systemd/user/slimhub.service.d/software-render.conf
  rmdir /etc/systemd/user/slimhub.service.d 2>/dev/null || true
fi

# AppArmor: WebKitGTK запускает bubblewrap, которому в Ubuntu 24.04 нужен профиль с разрешением userns.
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
  PROFILE="$USER_HOME/.profile"
  touch "$PROFILE"; chown "$USER_NAME:$USER_GROUP" "$PROFILE"
  if ! grep -q '>>> slimhub >>>' "$PROFILE"; then
    cat >> "$PROFILE" <<'EOF'

# >>> slimhub >>>
# Запуск экрана ТВ при входе на tty1 (добавлено установщиком Slimhub)
if [ -z "${WAYLAND_DISPLAY:-}" ] && [ "$(tty)" = "/dev/tty1" ]; then
  mkdir -p "$HOME/.local/state/slimhub"
  exec sway > "$HOME/.local/state/slimhub/sway.log" 2>&1
fi
# <<< slimhub <<<
EOF
  fi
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
