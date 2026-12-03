# 8. Решение проблем

## Журналы

| Что | Команда |
|---|---|
| Лаунчер | `journalctl --user -u slimhub -f` |
| sway | `~/.local/state/slimhub/sway.log` |
| Состояние службы | `systemctl --user status slimhub` |
| Перезапуск лаунчера | `systemctl --user restart slimhub` |

Команды `--user` выполняйте от имени пользователя экрана ТВ (по SSH: войти под ним).
Если вы вошли по SSH под другим пользователем: `sudo machinectl shell ИМЯ@ --uid ИМЯ`.

## Типичные проблемы

**После перезагрузки чёрный экран с курсором или консоль.**
Проверьте автовход: `systemctl cat getty@tty1` (должен быть `--autologin ИМЯ`), блок `# >>> slimhub >>>`
в `~/.profile`, журнал `~/.local/state/slimhub/sway.log`. Запуск вручную на tty1: `sway`.

**sway запускается, лаунчера нет.**
`systemctl --user status slimhub`. Если служба не найдена — `systemctl --user daemon-reload`.
Если «cannot open display» — в конфигурации sway нет строк `import-environment` (см. [Настройка](04-configuration.md#полностью-своя-конфигурация)).

**Лаунчер падает: «bwrap: setting up uid map: Permission denied».**
WebKitGTK запускает bubblewrap, а в Ubuntu 24.04 `kernel.apparmor_restrict_unprivileged_userns=1` запрещает ему user namespace.
`install.sh` ставит профиль `/etc/apparmor.d/slimhub-bwrap` (файл `system/apparmor-bwrap`). Вручную:
`sudo install -m644 system/apparmor-bwrap /etc/apparmor.d/slimhub-bwrap && sudo apparmor_parser -r /etc/apparmor.d/slimhub-bwrap`.

**Лаунчер падает: «Error 71 (Protocol error) dispatching to Wayland display» (виртуальная машина).**
GTK4 не может работать с GL в ВМ. Включите 3D-ускорение в гипервизоре (VMware: «Accelerate 3D graphics») и/или
переустановите с `--software-render` (создаёт `/etc/systemd/user/slimhub.service.d/software-render.conf`).
Если sway не запускается вовсе («Failed to create renderer», `EGL_NOT_INITIALIZED`), добавьте в блок Slimhub в `~/.profile`
перед `exec sway`: `export WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1`.

**Лаунчер падает: «Unknown option: -P».**
Нужен Python 3.11+ (Ubuntu 24.04). На Ubuntu 22.04 (Python 3.10) сначала обновите систему: `sudo do-release-upgrade`.

**После закрытия браузера чёрный экран.**
Sway остаётся на пустом столе. Служебная программа `slimhub-home-on-empty` (запускается из `sway.conf`) при закрытии
последнего окна на столе возвращает на стол 1. Проверка: `pgrep -af slimhub-home-on-empty`; вручную — кнопка Home.

**Лаунчер не на весь экран или не на первом столе.**
Правило `assign [app_id="^io\.github\.trpromin\.slimhub$"]` должно быть в конфигурации sway.
Проверка: `swaymsg -t get_tree | grep app_id`.

**Home не возвращает к лаунчеру.**
Пульт может присылать другой код. Узнать: `wev` (пакет `wev`), нажать кнопку, добавить в `~/.config/sway/config`
`bindsym <имя клавиши> workspace number 1`.

**Ярлык программы ничего не делает.**
Ошибка показывается всплывающей подсказкой. Частая причина — команды нет в `PATH` службы:
проверьте `systemctl --user show-environment | grep PATH` и укажите полный путь в ярлыке.

**Киоск открывается обычным окном с панелями или не на весь экран.**
Проверьте `swaymsg -t get_tree | grep app_id`: у киоска Chromium `app_id` начинается с `chrome-`. Если там
`chromium` или `google-chrome`, окно открыто без `--app` — проверьте режим ярлыка (кнопка «Киоск / Вкладка»).
Если Chromium не установлен, киоск откроется во встроенном окне WebKit: `snap install chromium`.

**В киоске предлагают перевести страницу или войти в Google.**
Нет политики: `ls /etc/chromium-browser/policies/managed/` (snap) или `/etc/opt/chrome/policies/managed/` (Chrome)
должен содержать `slimhub.json`. Повторите `sudo ./install.sh` и перезапустите браузер. Проверка — адрес `chrome://policy`.

**URL-ярлыки не открываются.**
Firefox должен работать на столе 2 или запускаться командой `firefox`. Другой браузер — `config.json → browser.command`.

**Перезагрузка и выключение: «нет прав».**
Нет правила polkit: переустановите без `--no-polkit` или проверьте `/etc/polkit-1/rules.d/50-slimhub.rules`.

**«Контейнеры · нет доступа».**
Пользователь не в группе `docker` или ещё не перелогинился: `id` должно показывать `docker`. После
`usermod -aG docker` нужна перезагрузка или новый вход.

**RAID «нет», хотя массив есть.**
Для ZFS: `zpool list` должен работать от имени пользователя. Для mdadm: `cat /proc/mdstat`.
Явно указать источник — `config.json → storage.type` и `storage.name`.

**VPN «не установлен».**
`ls /opt/adguardvpn_cli/adguardvpn-cli` и `systemctl status slimhub-vpn`. Установка: `sudo ./install-vpn.sh`.

**VPN «нет входа».**
`sudo slimhub-vpn-cli login`, затем `sudo slimhub-vpn-cli status`. Обычный `adguardvpn-cli login` от своего
пользователя не подходит: служба хранит вход в `/var/lib/slimhub-vpn`.

**VPN «ошибка».**
Текст ошибки — в Настройки → Система → AdGuard VPN и в `curl -s http://127.0.0.1:7381/api/vpn`.
«нет прав sudo» — проверьте `sudo visudo -cf /etc/sudoers.d/slimhub-vpn`, повторите `sudo ./install-vpn.sh`.
«служба slimhub-vpn не отвечает» — `systemctl status slimhub-vpn`, `journalctl -u slimhub-vpn`.
Если подключение даёт «Insufficient rights», служба вызывает программу не через обёртку — переустановите.

**Погода «нет данных».**
Нет интернета или город не найден. Попробуйте название латиницей («Berlin»).

**Экран не гаснет.**
Настройка «Выключать экран после» не «Никогда»; `pgrep -a swayidle` показывает процесс. Пока играет видео,
экран не гаснет — это так задумано.

**Jellyfin: транскодирование нагружает процессор, а не графику.**
Проверьте по шагам [Интеграции → Jellyfin Server](05-integrations.md#аппаратное-транскодирование-intel-quick-sync-qsv):
есть ли `/opt/jellyfin/docker-compose.override.yml`, видно ли устройство в контейнере
(`sudo docker exec -it jellyfin ls -l /dev/dri`), совпадает ли `RENDER_GID` в `.env` с `getent group render`,
показывает ли `vainfo` профили. После правки `.env`: `cd /opt/jellyfin && sudo docker compose up -d`.

**Jellyfin не видит фильмы.**
Jellyfin видит только `/mnt`, `/srv` и `/media` (те же пути, что на сервере). Проверьте, что диск смонтирован
внутри одного из них (`findmnt /mnt/raid`), а пул ZFS не остался в `/<имя пула>`. Внутри контейнера:
`sudo docker exec jellyfin ls /mnt`. Файлы должны быть доступны для чтения пользователю ТВ (`PUID` в `.env`).

**Высокое потребление памяти.**
Firefox в фоне занимает больше лаунчера. Закомментируйте `exec firefox` в `~/.config/sway/config` —
он будет запускаться при первом открытии ярлыка.
