#!/usr/bin/env bash
# Slimhub — AdGuard VPN: установка adguardvpn-cli и службы состояния slimhub-vpn.
#
#   sudo ./install-vpn.sh            # установить или обновить (повторный запуск безопасен)
#   sudo ./install-vpn.sh --port 7381
#
# Что делает:
#   1. Ставит adguardvpn-cli официальным установщиком AdGuard (/opt/adguardvpn_cli, ссылка в /usr/local/bin),
#      если он ещё не установлен.
#   2. Создаёт системного пользователя slimhub-vpn (без входа в систему) и каталог /var/lib/slimhub-vpn.
#   3. Ставит обёртку /usr/local/sbin/slimhub-vpn-cli и правило sudo: служба может запускать от root
#      только status, connect [-l место], disconnect, kill-stale, list-locations, login.
#   4. Ставит и запускает службу slimhub-vpn.service: HTTP только на 127.0.0.1, GET/POST /api/vpn.
#
# Автоподключение: если вход в AdGuard VPN выполнен, служба сама подключает VPN при старте (загрузка системы,
# перезапуск службы) и переподключает, если он выключился сам (обрыв сети, остановка туннеля): проверка раз
# в 15 с, при неудачах паузы растут до 2 минут. Выключенный через лаунчер VPN служба не включает.
# Отключить: --no-autoconnect в ExecStart службы.
# Сам скрипт VPN не подключает напрямую, DNS и файрвол не меняет, ничего не удаляет и не перезагружает.
# Вход в аккаунт AdGuard — в лаунчере (Настройки → Система → «Как войти» → QR-код и код устройства)
# или вручную в терминале: sudo slimhub-vpn-cli login
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT=7381
SVC_USER=slimhub-vpn
STATE_DIR=/var/lib/slimhub-vpn
CLI=/opt/adguardvpn_cli/adguardvpn-cli
INSTALLER_URL=https://raw.githubusercontent.com/AdguardTeam/AdGuardVPNCLI/master/scripts/release/install.sh

say()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mОшибка:\033[0m %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="${2:-}"; shift ;;
    -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "неизвестный параметр: $1 (см. --help)" ;;
  esac
  shift
done

[ "$(id -u)" -eq 0 ] || die "запустите через sudo: sudo ./install-vpn.sh"
[[ "$PORT" =~ ^[0-9]+$ ]] && [ "$PORT" -ge 1024 ] && [ "$PORT" -le 65535 ] || die "--port: число от 1024 до 65535"
for f in slimhub/vpnd.py slimhub/i18n.py slimhub/locales/ru.json system/vpn/slimhub-vpn-cli system/vpn/sudoers system/vpn/slimhub-vpn.service; do
  [ -f "$REPO/$f" ] || die "нет $f — запускайте из папки репозитория slimhub"
done
command -v python3 >/dev/null || die "нужен python3"
command -v sudo >/dev/null || die "нужен sudo"
command -v visudo >/dev/null || die "нужен visudo (пакет sudo)"

# ---------- 1. adguardvpn-cli ----------
if [ -x "$CLI" ]; then
  say "adguardvpn-cli уже установлен: $("$CLI" --version 2>/dev/null | head -1)"
else
  command -v curl >/dev/null || die "нужен curl"
  say "Устанавливаю adguardvpn-cli официальным установщиком AdGuard"
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT
  curl -fsSL "$INSTALLER_URL" -o "$TMP/install.sh" || die "не удалось скачать установщик AdGuard"
  # -a y: ответить «да» на вопросы установщика (каталог /opt/adguardvpn_cli и ссылка в /usr/local/bin).
  ( cd "$TMP" && USER=root sh ./install.sh -v -a y ) || die "установщик AdGuard завершился с ошибкой"
  [ -x "$CLI" ] || die "после установки нет $CLI"
  say "Установлен $("$CLI" --version 2>/dev/null | head -1)"
  if command -v gpg >/dev/null && [ -f "$CLI.sig" ]; then
    echo "   Проверить подпись можно так:"
    echo "     gpg --keyserver keys.openpgp.org --recv-key 28645AC9776EC4C00BCE2AFC0FE641E7235E2EC6"
    echo "     gpg --verify $CLI.sig $CLI"
  fi
fi

# ---------- 2. пользователь и каталоги ----------
if id "$SVC_USER" >/dev/null 2>&1; then
  say "Пользователь $SVC_USER уже есть"
else
  say "Создаю системного пользователя $SVC_USER (без пароля и входа в систему)"
  useradd --system --user-group --home-dir "$STATE_DIR" --no-create-home --shell /usr/sbin/nologin "$SVC_USER"
fi
install -d -m 0750 -o root -g "$SVC_USER" "$STATE_DIR"
# Данные AdGuard VPN (токен входа, настройки, журнал): только root.
install -d -m 0700 -o root -g root "$STATE_DIR/adguard"

# ---------- 3. обёртка и sudo ----------
say "Обёртка /usr/local/sbin/slimhub-vpn-cli и правило sudo"
install -D -m 0755 -o root -g root "$REPO/system/vpn/slimhub-vpn-cli" /usr/local/sbin/slimhub-vpn-cli
SUDO_TMP="$(mktemp)"
cp "$REPO/system/vpn/sudoers" "$SUDO_TMP"
if ! visudo -cqf "$SUDO_TMP" >/dev/null 2>&1; then
  # sudo-rs (Ubuntu 26.04) не знает опций syslog/pam_session. Они нужны только для чистоты auth.log,
  # поэтому без строк «Defaults» правило остаётся тем же, но логи опроса (каждые 10 с) будут шумнее.
  warn "visudo отклонил правило; повторяю без строк Defaults (sudo-rs: нет опций !syslog, !pam_session)"
  grep -v '^Defaults' "$REPO/system/vpn/sudoers" > "$SUDO_TMP"
  visudo -cf "$SUDO_TMP" || { rm -f "$SUDO_TMP"; die "правило sudo не прошло проверку visudo"; }
fi
install -m 0440 -o root -g root "$SUDO_TMP" /etc/sudoers.d/slimhub-vpn
rm -f "$SUDO_TMP"

# ---------- 4. служба ----------
say "Служба slimhub-vpn (127.0.0.1:$PORT)"
install -D -m 0644 -o root -g root "$REPO/slimhub/vpnd.py" /usr/local/lib/slimhub-vpn/vpnd.py
# Переводы сообщений службы: i18n.py и каталоги рядом с vpnd.py (vpnd.py импортирует их при отдельном запуске).
install -D -m 0644 -o root -g root "$REPO/slimhub/i18n.py" /usr/local/lib/slimhub-vpn/i18n.py
install -d -m 0755 -o root -g root /usr/local/lib/slimhub-vpn/locales
for f in "$REPO"/slimhub/locales/*.json; do
  install -m 0644 -o root -g root "$f" "/usr/local/lib/slimhub-vpn/locales/$(basename "$f")"
done
UNIT_TMP="$(mktemp)"
sed "s/@PORT@/$PORT/" "$REPO/system/vpn/slimhub-vpn.service" > "$UNIT_TMP"
install -m 0644 -o root -g root "$UNIT_TMP" /etc/systemd/system/slimhub-vpn.service
rm -f "$UNIT_TMP"

if [ -d /run/systemd/system ]; then
  systemctl daemon-reload
  systemctl enable slimhub-vpn.service >/dev/null 2>&1 || true
  # restart подхватывает новую версию службы; туннель VPN при этом не рвётся (KillMode=process).
  systemctl restart slimhub-vpn.service
  sleep 1
  if systemctl is-active --quiet slimhub-vpn.service; then
    say "Служба запущена"
  else
    warn "служба не запустилась: systemctl status slimhub-vpn; journalctl -u slimhub-vpn"
  fi
else
  warn "systemd не запущен — служба установлена, но не включена"
fi

# Настройка лаунчера: адрес службы (только если порт не стандартный).
if [ "$PORT" != "7381" ]; then
  warn "порт не 7381: укажите в ~/.config/slimhub/config.json → \"vpn\": {\"api\": \"http://127.0.0.1:$PORT\"}"
fi

echo
echo "  Состояние:   curl -s http://127.0.0.1:$PORT/api/vpn"
echo "  Вход:        в лаунчере: Настройки → Система → «Как войти» → QR-код; или в терминале:"
echo "               sudo slimhub-vpn-cli login       (один раз; пароль вводится только на странице AdGuard)"
echo "  Проверка:    sudo slimhub-vpn-cli status"
echo "  Служба:      systemctl status slimhub-vpn"
echo
warn "Подключение VPN (кнопка в лаунчере или POST /api/vpn) меняет маршруты и DNS всего сервера."
warn "Скрипт DNS и файрвол не менял. Если вход выполнен, служба подключит VPN сама при старте и переподключит после обрыва сети."
