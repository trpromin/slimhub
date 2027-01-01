# Параметры установки, которые помнит сервер (подключается из install.sh). Без этого повторный запуск
# — в том числе обновление из лаунчера — заново поставил бы всё, от чего отказались: --no-vpn, --no-runtipi и т. п.
# Файл /etc/slimhub/install.args: по параметру в строке, только root. --no-apt не запоминается: следующая версия
# может потребовать новых пакетов.

# read_saved_options ФАЙЛ → массив SAVED_IN. Чужой файл и ссылка не читаются.
read_saved_options() {
  SAVED_IN=()
  [ -f "$1" ] && [ ! -L "$1" ] && [ -r "$1" ] || return 0
  [ "$(stat -c %u "$1")" = "${SLIMHUB_OPTIONS_OWNER:-0}" ] || return 0
  mapfile -t SAVED_IN < "$1"
}

# collect_options — по переменным install.sh составляет массив SAVED_OUT. Вызывать до замены auto на значения.
collect_options() {
  SAVED_OUT=()
  local pair
  for pair in AUTOLOGIN:--no-autologin SWAY_CONFIG:--no-sway-config DOCKER_GROUP:--no-docker-group \
              FIREFOX:--no-firefox POLKIT:--no-polkit HEALTH_LOG:--no-health-log COCKPIT:--no-cockpit VPN:--no-vpn \
              CINEMA:--no-cinema MUSIC:--no-music RUNTIPI:--no-runtipi CEC:--no-cec DDC:--no-ddc WIFI:--no-wifi \
              BLUETOOTH:--no-bluetooth RAID:--no-raid SMART:--no-smart BACKUP:--no-backup SHARES:--no-shares \
              FILES:--no-files STORAGE:--no-storage OSK:--no-osk VOICE:--no-voice RAPL:--no-rapl DMI:--no-dmi; do
    local var="${pair%%:*}"
    if [ "${!var}" = "0" ]; then SAVED_OUT+=("${pair#*:}"); fi
  done
  if [ "$SOFTWARE_RENDER" = "1" ]; then SAVED_OUT+=(--software-render); fi
  case "$SOFTWARE_CURSOR" in 1) SAVED_OUT+=(--software-cursor) ;; 0) SAVED_OUT+=(--no-software-cursor) ;; esac
  case "$FREE_DNS_PORT" in 1) SAVED_OUT+=(--free-dns-port) ;; 0) SAVED_OUT+=(--keep-dns-stub) ;; esac
  if [ -n "$NOTIFY_URL" ]; then SAVED_OUT+=(--notify-url "$NOTIFY_URL"); fi
}

# write_saved_options ФАЙЛ — SAVED_OUT и пользователь экрана ТВ.
write_saved_options() {
  install -d -m 0755 "$(dirname "$1")"
  ( umask 077; printf '%s\n' --user "$USER_NAME" ${SAVED_OUT[@]+"${SAVED_OUT[@]}"} > "$1.new" )
  mv -f "$1.new" "$1"
}
