# 8. Решение проблем

## Журналы

| Что | Команда |
|---|---|
| Лаунчер | `journalctl --user -u slimhub -f` |
| sway | `~/.local/state/slimhub/sway.log` |
| sway прошлого запуска | `~/.local/state/slimhub/sway.log.prev` (при каждом входе `sway.log` сохраняется как `.prev`) |
| Нагрузка и перегрузки системы | `journalctl -t slimhub-health --since "-1h"`; только перегрузки: `journalctl -t slimhub-health -p warning` |
| Ядро (зависания, soft lockup) | `sudo journalctl -k --since "-1h"`; после перезагрузки — `sudo journalctl -k -b -1` |
| Состояние службы | `systemctl --user status slimhub` |
| Перезапуск лаунчера | `systemctl --user restart slimhub` |

Команды `--user` выполняйте от имени пользователя экрана ТВ (по SSH: войти под ним).
Если вы вошли по SSH под другим пользователем: `sudo machinectl shell ИМЯ@ --uid ИМЯ`.

## Типичные проблемы

**После перезагрузки чёрный экран с курсором или консоль.**
Проверьте автовход: `systemctl cat getty@tty1` (должен быть `--autologin ИМЯ`), блок `# >>> slimhub >>>`
в `~/.profile` (и в `~/.bash_profile`/`~/.bash_login`, если они есть: bash читает только первый из них), журнал `~/.local/state/slimhub/sway.log`. Запуск вручную на tty1: `sway`.

**sway запускается, лаунчера нет.**
`systemctl --user status slimhub`. Если служба не найдена — `systemctl --user daemon-reload`.
Если «cannot open display» — в конфигурации sway нет строк `import-environment` (см. [Настройка](04-configuration.md#полностью-своя-конфигурация)).

**Лаунчер падает: «bwrap: setting up uid map: Permission denied».**
WebKitGTK запускает bubblewrap, а в Ubuntu 24.04 и новее `kernel.apparmor_restrict_unprivileged_userns=1` запрещает ему user namespace.
`install.sh` ставит профиль `/etc/apparmor.d/slimhub-bwrap` (файл `system/apparmor-bwrap`). Вручную:
`sudo install -m644 system/apparmor-bwrap /etc/apparmor.d/slimhub-bwrap && sudo apparmor_parser -r /etc/apparmor.d/slimhub-bwrap`.

**Лаунчер падает: «Error 71 (Protocol error) dispatching to Wayland display» (виртуальная машина).**
GTK4 не может работать с GL в ВМ. Включите 3D-ускорение в гипервизоре (VMware: «Accelerate 3D graphics») и/или
переустановите с `--software-render` (создаёт `/etc/systemd/user/slimhub.service.d/software-render.conf`).
Если sway не запускается вовсе («Failed to create renderer», `EGL_NOT_INITIALIZED`), добавьте в блок Slimhub в `~/.profile`
перед `exec sway`: `export WLR_RENDERER=pixman` (курсор: `WLR_NO_HARDWARE_CURSORS=1` — см. `/etc/slimhub/sway.env`).

**Лаунчер почти чёрный (≈95% темнее), часы при этом идут, ввод работает (виртуальная машина).**
Это не затемнение по простою: у него большие часы по центру и подпись внизу, и оно снимается движением мыши.
Здесь же весь лаунчер выводится почти чёрным, обычно после зависания ВМ (в `journalctl -k` — `soft lockup`,
в `~/.local/state/slimhub/sway.log` — `Page-flip failed`). Причина: WebKit рисовал страницу через виртуальный
3D-GPU (VirtualBox VMSVGA с «3D-ускорением», драйвер `vmwgfx`), и после сбоя GPU его вывод портится.
Сразу помогает `systemctl --user restart slimhub`. Насовсем: переустановите с `--software-render`
(WebKit рисует программно), и/или выключите в VirtualBox «Дисплей → Включить 3D-ускорение».

**Снимок состояния лаунчера для разбора ошибок отрисовки.** От имени пользователя экрана ТВ:
```bash
gdbus call --session --dest io.github.trpromin.slimhub --object-path /io/github/trpromin/slimhub \
  --method org.freedesktop.Application.ActivateAction debug-dump [] {}
journalctl --user -u slimhub -n 5 | grep DEBUG
```
В журнал попадают состояние окна GTK, видимость страницы, состояние интерфейса (затемнение, открытые окна),
верхние элементы в центре экрана с прозрачностью и фоном, активные CSS-анимации. Если в снимке всё
«нормально» (`opacity` 1, `dimmed` false), а экран тёмный, проблема ниже страницы: в отрисовке WebKit/GPU.

**Экран приветствия висит дольше обычного (до 9 секунд).**
Он ждёт первые данные: состояние сети и сервера, контейнеры, погоду. Если сети нет или Docker остановлен, через 9 секунд
экран всё равно уберётся. Что именно задерживает: `journalctl --user -u slimhub -n 50` (ошибки сбора данных) и
`docker ps`. Погода не нужна: очистите поле «Город» в «Настройки → Погода и время».

**При выключении или перезагрузке окна закрываются дольше обычного.**
Перед командой питания лаунчер просит закрыть окна программ и ждёт до 4 секунд. Браузер с вопросом «закрыть вкладки?»
остаётся открытым, это не задерживает выключение дольше 4 секунд.

**Мышь подключена, но курсора на экране нет.**
Чаще всего это аппаратный курсор в виртуальной машине (VirtualBox, VMware) или у некоторых драйверов. Переустановите
(`sudo ./install.sh --software-cursor`, затем перезагрузка) или вручную добавьте в `/etc/slimhub/sway.env` строку
`export WLR_NO_HARDWARE_CURSORS=1`. В виртуальной машине `install.sh` включает это сам. Учтите, что курсор прячется
после 3 с без движения (`seat * hide_cursor 3000` в `/etc/slimhub/sway.conf`) и появляется снова при движении мыши.

**Сервер или лаунчер «завис» (часы не тикают, SSH не отвечает), потом ожил.**
Установщик ведёт журнал состояния: `slimhub-health.timer` раз в 30 с пишет строку `load=… cpu=… iowait=… steal=… psi_cpu=…`
(тег `slimhub-health`, а при перегрузке ещё и пять самых тяжёлых процессов), журнал systemd хранится на диске.
Разбор: `journalctl -t slimhub-health --since "-1h"` показывает, что росло перед зависанием.
- Большой `steal` и `psi_cpu` при невысокой загрузке процессов: ВМ не получала время процессора от гипервизора
  (хост перегружен). В журнале ядра будут `watchdog: BUG: soft lockup … stuck for 22s` сразу на всех процессорах,
  в том числе в пользовательских процессах. Это не ошибка Slimhub: добавьте ВМ процессоры/ресурсы, закройте тяжёлые
  программы на хосте, в VirtualBox на Windows проверьте, что включена аппаратная виртуализация и не используется
  режим совместимости с Hyper-V.
- Большой `iowait` и `psi_io`: диск; смотрите `d_state` и топ процессов в строках `ПЕРЕГРУЗКА`.
- Пропуск в строках (нет записей минуту и больше) — система стояла целиком.
Отключить: `sudo ./install.sh --no-health-log`.

**Лаунчер падает: «Unknown option: -P».**
Нужен Python 3.11+ (Ubuntu 24.04 и новее). На Ubuntu 22.04 (Python 3.10) сначала обновите систему: `sudo do-release-upgrade`.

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
Нет интернета или город не найден. Попробуйте название латиницей («Berlin»). Если сервер только что загрузился, подождите:
запрос повторяется сам (3, 6, 12, 24, 48, затем каждые 60 секунд), причина в журнале: `journalctl --user -u slimhub | grep погода`.
Значение хранится в `~/.cache/slimhub/weather.json`; если оно устарело или не подходит, удалите файл, лаунчер получит погоду заново.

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
