#!/usr/bin/env bash
# Slimhub — удаление. Пакеты (sway, WebKitGTK, Firefox) и настройки пользователя
# (~/.config/slimhub) не удаляются. Полностью: sudo ./uninstall.sh --purge
set -euo pipefail

USER_NAME="${SUDO_USER:-}"
PURGE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_NAME="${2:-}"; shift ;;
    --purge) PURGE=1 ;;
    -h|--help) echo "sudo ./uninstall.sh [--user ИМЯ] [--purge]"; exit 0 ;;
    *) echo "Неизвестный параметр: $1" >&2; exit 2 ;;
  esac
  shift
done
[ "$(id -u)" -eq 0 ] || { echo "запустите через sudo" >&2; exit 1; }

rm -rf /opt/slimhub /opt/slimhub-music /etc/slimhub
rm -f /usr/local/bin/slimhub /usr/local/bin/slimhub-webapp /usr/local/bin/slimhub-osk /usr/local/bin/slimhub-cinema /usr/local/bin/slimhub-photos /usr/local/bin/slimhub-music /usr/local/bin/slimhub-tv /usr/local/bin/slimhub-voice /usr/local/bin/slimhub-home-on-empty /usr/local/bin/slimhub-pip /usr/local/bin/slimhub-autopause /usr/local/bin/slimhub-remote /usr/local/bin/slimhub-outputs /etc/udev/hwdb.d/70-slimhub-remotes.hwdb
pkill -f slimhub-autopause 2>/dev/null || true
systemd-hwdb update 2>/dev/null || true
rm -f /etc/systemd/user/slimhub.service /etc/systemd/user/slimhub-osk.service
# Голосовой поиск: службы пользователя. Модель и программы (~/.local/share/slimhub/voice) удаляются с --purge.
if [ -n "$USER_NAME" ]; then
  systemctl --user -M "$USER_NAME@" stop slimhub-voice-update.timer slimhub-voice-update.service slimhub-voice-remote.service >/dev/null 2>&1 || true
  systemctl --user -M "$USER_NAME@" stop slimhub-tv-check.timer slimhub-tv-check.service >/dev/null 2>&1 || true
fi
rm -f /etc/systemd/user/slimhub-tv-check.service /etc/systemd/user/slimhub-tv-check.timer
rm -f /etc/systemd/user/slimhub-voice-remote.service /etc/systemd/user/slimhub-voice-update.service /etc/systemd/user/slimhub-voice-update.timer
rm -rf /etc/systemd/user/slimhub.service.d
if [ -f /etc/apparmor.d/slimhub-bwrap ]; then
  apparmor_parser -R /etc/apparmor.d/slimhub-bwrap 2>/dev/null || true
  rm -f /etc/apparmor.d/slimhub-bwrap
fi
rm -f /etc/polkit-1/rules.d/50-slimhub.rules
rm -f /usr/local/sbin/slimhub-update /etc/sudoers.d/slimhub-update
rm -rf /usr/local/lib/slimhub-update /var/lib/slimhub-update
[ "$PURGE" -eq 1 ] && rm -f /etc/slimhub/install.args
rm -f /etc/chromium-browser/policies/managed/slimhub.json /etc/chromium/policies/managed/slimhub.json /etc/opt/chrome/policies/managed/slimhub.json
systemctl disable --now slimhub-smart.timer >/dev/null 2>&1 || true
rm -f /etc/systemd/system/slimhub-smart.timer /etc/systemd/system/slimhub-smart.service /usr/local/sbin/slimhub-smart
rm -rf /usr/local/lib/slimhub-smart /var/lib/slimhub-smart
systemctl disable --now slimhub-tipi-ip.timer >/dev/null 2>&1 || true
rm -f /etc/systemd/system/slimhub-tipi-ip.timer /etc/systemd/system/slimhub-tipi-ip.service /usr/local/sbin/slimhub-tipi-ip \
      /etc/sudoers.d/slimhub-tipi-ip /etc/NetworkManager/dispatcher.d/90-slimhub-tipi-ip
rm -rf /usr/local/lib/slimhub-tipi-ip /var/lib/slimhub-tipi-ip
systemctl disable --now slimhub-health.timer >/dev/null 2>&1 || true
rm -f /etc/systemd/system/slimhub-health.timer /etc/systemd/system/slimhub-health.service /usr/local/sbin/slimhub-health
rm -f /etc/systemd/journald.conf.d/slimhub.conf
rm -f /etc/systemd/logind.conf.d/90-slimhub-power.conf
[ -d /run/systemd/system ] && systemctl kill -s HUP systemd-logind 2>/dev/null || true
systemctl stop 'slimhub-cec@*.service' >/dev/null 2>&1 || true
rm -rf /var/lib/slimhub-cec /run/slimhub-cec
rm -f /etc/modules-load.d/slimhub-ddc.conf /etc/udev/rules.d/70-slimhub-ddc.rules
rm -f /usr/local/sbin/slimhub-cec /etc/systemd/system/slimhub-cec@.service /etc/udev/rules.d/70-slimhub-cec.rules /etc/udev/rules.d/39-slimhub-wifi-modeswitch.rules \
      /etc/udev/rules.d/60-slimhub-rapl.rules
udevadm control --reload 2>/dev/null || true
# Резервные копии: идущая операция останавливается (программы она запускает сама), блокировка интернета снимается.
# Ключ и настройки (/etc/slimhub-backup) удаляются только с --purge; копии на дисках не трогаются никогда.
systemctl disable --now slimhub-backup.timer >/dev/null 2>&1 || true
systemctl stop 'slimhub-backup*.service' >/dev/null 2>&1 || true
command -v nft >/dev/null 2>&1 && nft delete table inet slimhub_backup >/dev/null 2>&1 || true
rm -f /etc/systemd/system/slimhub-backup.timer /etc/systemd/system/slimhub-backup.service \
      /usr/local/sbin/slimhub-backup /etc/sudoers.d/slimhub-backup
rm -rf /usr/local/lib/slimhub-backup /run/slimhub-backup
if [ "$PURGE" -eq 1 ]; then
  rm -rf /etc/slimhub-backup /var/lib/slimhub-backup
elif [ -d /etc/slimhub-backup ]; then
  echo "Ключ и настройки резервных копий оставлены в /etc/slimhub-backup."
fi
# Сетевые папки: доступ по сети выключается, возвращается прежний smb.conf. Файлы в папках не трогаются никогда;
# пользователи сетевых папок и настройки (/var/lib/slimhub-shares) удаляются только с --purge.
if [ -x /usr/local/sbin/slimhub-shares ]; then
  /usr/local/sbin/slimhub-shares teardown $([ "$PURGE" -eq 1 ] && echo --purge) >/dev/null || echo "Сетевые папки: не всё выключено, проверьте systemctl status smbd" >&2
fi
systemctl disable --now slimhub-shares-clean.timer >/dev/null 2>&1 || true
rm -f /etc/systemd/system/slimhub-shares-clean.timer /etc/systemd/system/slimhub-shares-clean.service \
      /usr/local/sbin/slimhub-shares /etc/sudoers.d/slimhub-shares
rm -rf /usr/local/lib/slimhub-shares /run/slimhub-shares
# USB-диски и окно «Файлы»: подключённые для просмотра диски отключаются, скопированные файлы остаются.
for m in /run/slimhub-files/mnt/*; do mountpoint -q "$m" 2>/dev/null && umount -l "$m" || true; done
rm -f /usr/local/sbin/slimhub-files /etc/sudoers.d/slimhub-files
rm -rf --one-file-system /usr/local/lib/slimhub-files /run/slimhub-files
# Хранилища: медиатеки из облаков и дисков отключаются. Входы в облака (/etc/slimhub-storage) удаляются только с --purge;
# файлы в самих облаках и на дисках не трогаются никогда.
systemctl disable --now slimhub-storage.timer >/dev/null 2>&1 || true
systemctl stop 'slimhub-storage*.service' >/dev/null 2>&1 || true
for m in /run/slimhub-storage/lib/* /run/slimhub-storage/disk/*; do mountpoint -q "$m" 2>/dev/null && umount -l "$m" || true; done
rm -f /etc/systemd/system/slimhub-storage.timer /etc/systemd/system/slimhub-storage.service \
      /usr/local/sbin/slimhub-storage /etc/sudoers.d/slimhub-storage /etc/tmpfiles.d/slimhub-storage.conf
rm -rf --one-file-system /usr/local/lib/slimhub-storage /run/slimhub-storage
if [ -f /etc/apparmor.d/local/fusermount3 ]; then           # свой блок правил AppArmor для rclone mount
  sed -i '/^# slimhub-storage begin$/,/^# slimhub-storage end$/d' /etc/apparmor.d/local/fusermount3
  [ -f /etc/apparmor.d/fusermount3 ] && apparmor_parser -r /etc/apparmor.d/fusermount3 2>/dev/null || true
fi
if [ "$PURGE" -eq 1 ]; then
  rm -rf /etc/slimhub-storage /var/lib/slimhub-storage /var/lib/slimhub-files
elif [ -d /etc/slimhub-storage ]; then
  echo "Входы в облака оставлены в /etc/slimhub-storage."
fi
# Мастер RAID: удаляются только помощник и правило sudo. Созданные массивы, fstab и mdadm.conf не трогаются.
systemctl disable slimhub-raid-boot.service >/dev/null 2>&1 || true
rm -f /etc/systemd/system/slimhub-raid-boot.service
rm -rf /var/lib/slimhub-raid
rm -f /usr/local/sbin/slimhub-raid /etc/sudoers.d/slimhub-raid /usr/local/sbin/slimhub-dmi /etc/sudoers.d/slimhub-dmi
rm -rf /usr/local/lib/slimhub-raid
if [ -f /etc/systemd/resolved.conf.d/slimhub-no-stub.conf ]; then
  rm -f /etc/systemd/resolved.conf.d/slimhub-no-stub.conf
  ln -sf /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf
  systemctl restart systemd-resolved 2>/dev/null || true
  # Встроенный DNS Docker в запущенных контейнерах помнит прежний адрес DNS — перезапуск подхватывает новый.
  if command -v docker >/dev/null 2>&1 && [ -n "$(docker ps -q 2>/dev/null)" ]; then
    # shellcheck disable=SC2046
    docker restart $(docker ps -q) >/dev/null || true
  fi
fi
rm -f /etc/systemd/system/docker.service.d/slimhub-dns.conf /etc/systemd/system/docker.service.d/slimhub-media.conf /etc/systemd/system/docker.service.d/slimhub-media-raid*.conf
# user-config Runtipi для видеокарты: только файлы с меткой slimhub-managed (свои файлы пользователя остаются)
grep -rl 'slimhub-managed' /opt/runtipi/user-config 2>/dev/null | xargs -r rm -f
rm -f /etc/systemd/system/getty@tty1.service.d/slimhub-autologin.conf
rmdir /etc/systemd/system/getty@tty1.service.d 2>/dev/null || true
systemctl daemon-reload 2>/dev/null || true

if [ -n "$USER_NAME" ] && id "$USER_NAME" >/dev/null 2>&1; then
  H="$(getent passwd "$USER_NAME" | cut -d: -f6)"
  for f in .profile .bash_profile .bash_login; do
    if [ -f "$H/$f" ]; then
      sed -i '/# >>> slimhub >>>/,/# <<< slimhub <<</d' "$H/$f"
    fi
  done
  if [ -f "$H/.config/sway/config" ]; then
    sed -i '\#^include /etc/slimhub/sway.conf$#d' "$H/.config/sway/config"
  fi
  if [ "$PURGE" -eq 1 ]; then
    rm -rf "$H/.config/slimhub" "$H/.local/share/slimhub" "$H/.cache/slimhub"
  fi
fi
echo "Slimhub удалён. Пакеты и группы docker и bluetooth не менялись."
# Данные Runtipi (базы приложений и медиатека) не удаляются. Immich хранит в базе признак «папки хранилища проверены»,
# поэтому базу (app-data/*/immich) и хранилище (media/data/images/immich) удаляйте только вместе, иначе после
# переустановки Immich не запустится («Failed to read … /.immich», см. docs/08-troubleshooting.md).
if ls -d /opt/runtipi/app-data/*/immich >/dev/null 2>&1; then
  echo "Внимание: данные Immich в /opt/runtipi сохранены. Не удаляйте базу или хранилище Immich по отдельности." >&2
fi
