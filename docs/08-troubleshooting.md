# 8. Решение проблем

## Журналы

| Что | Команда |
|---|---|
| Лаунчер | `journalctl --user -u slimhub -f` |
| sway | `~/.local/state/slimhub/sway.log` |
| sway прошлого запуска | `~/.local/state/slimhub/sway.log.prev` (при каждом входе `sway.log` сохраняется как `.prev`) |
| Здоровье дисков | `sudo slimhub-smart check`, затем `slimhub-smart status`; журнал: `journalctl -u slimhub-smart` |
| Нагрузка и перегрузки системы | `journalctl -t slimhub-health --since "-1h"`; только перегрузки: `journalctl -t slimhub-health -p warning` |
| Ядро (зависания, soft lockup) | `sudo journalctl -k --since "-1h"`; после перезагрузки — `sudo journalctl -k -b -1` |
| Фильмотека (Jellyfin) | `less ~/.local/state/slimhub/cinema.log`; подробно — `slimhub-cinema --windowed --debug` из терминала |
| Состояние службы | `systemctl --user status slimhub` |
| Перезапуск лаунчера | `systemctl --user restart slimhub` |

Команды `--user` выполняйте от имени пользователя экрана ТВ (по SSH: войти под ним).
Если вы вошли по SSH под другим пользователем: `sudo machinectl shell ИМЯ@ --uid ИМЯ`.

## Типичные проблемы

**Нет картинки после смены выходов.** Подождите 12 с — без подтверждения настройки возвращаются. Не помогло — по SSH
(или в терминале Cockpit) от имени пользователя Slimhub: `slimhub-outputs reset`. Картинка вернётся на первый выход,
звук — по умолчанию. `slimhub-outputs status` покажет, где картинка и где звук.

**Звук HDMI не переключается на нужный выход.** Выход звука HDMI связывается с разъёмом по имени монитора (EDID), а без
имени — по порядку разъёмов. Проверьте `slimhub-outputs status` и `wpctl status`; ресивер должен быть включён: выключенный
не сообщает о себе (нет ELD), и PipeWire не предлагает для него выход.

**Короткое нажатие «Меню» не доходит до программы.** Нужен `wtype` (`sudo apt install wtype`). Без него выключите
Настройки → Выходы → «Долгое нажатие «Меню»».

**Фильмотека: «Сервер не отвечает».** Проверьте адрес с портом (Jellyfin из Runtipi обычно `http://localhost:8091`,
отдельный — `:8096`) и что контейнер запущен (Настройки → Система → контейнеры или `docker ps`). Адрес меняется
кнопкой «Другой сервер» на экране входа.

**Фильмотека: «Quick Connect выключен на сервере».** Панель управления Jellyfin → Общие → «Разрешить быстрое
подключение». Код живёт несколько минут; если устарел — «Новый код».

**Фильмотека снова просит войти.** Токен отозван на сервере (Панель управления → Устройства или выход на всех
устройствах). Войдите по коду ещё раз. Начать с нуля: удалите `~/.config/slimhub/cinema.json`.

**Фильм не запускается («Не удалось воспроизвести»).** Есть ли mpv: `mpv --version` (иначе `sudo apt install mpv`).
Причина в журнале `~/.local/state/slimhub/cinema.log`; частые — у пользователя Jellyfin нет права «воспроизведение
медиа» или файл недоступен контейнеру. Плеер рисует кнопки шрифтом Inter (`fonts-inter`); без него — запасной шрифт.

**Видео дёргается или грузит процессор.** Проверьте аппаратное декодирование: `mpv --hwdec=vaapi --msg-level=vd=v <файл>`
(в выводе «Using hardware decoding»). На Intel нужен драйвер VA-API `intel-media-va-driver`.

**Экранная клавиатура не появляется.** Проверьте режим (Настройки → Регион → «Поведение экранной клавиатуры») и службу:
`systemctl --user status slimhub-osk`, `journalctl --user -u slimhub-osk -b`. «композитор не поддерживает» — sway слишком
старый; «уже работает другой метод ввода» — уберите fcitx/ibus из автозапуска. Если недавно печатали на физической
клавиатуре, в режиме «Автоматически» экранная не появляется сама 30 минут: нажмите Menu на пульте в поле.
В Chromium, запущенном не из лаунчера, нужны `--enable-wayland-ime --wayland-text-input-version=3`. Первое поле
в программе, кроме лаунчера и Firefox, иногда не замечается (особенность sway): Home и обратно.

**Экранная клавиатура мешает пройти по форме стрелками.** Когда она только появилась, ↑ и ↓ уводят фокус дальше и
прячут её; набирать — OK. Выключить совсем: режим «Выключена».

**Окно «Диски и RAID»: «Мастер RAID не установлен» или «нет права sudo».**
Выполните `sudo ./install.sh` (без `--no-raid`): он ставит `/usr/local/sbin/slimhub-raid` и правило `/etc/sudoers.d/slimhub-raid` для пользователя лаунчера.
Проверка: `ls -l /usr/local/sbin/slimhub-raid /etc/sudoers.d/slimhub-raid`, `sudo -l | grep slimhub-raid`. Журнал операции: `cat /run/slimhub-raid/job.json`.

**Мастер не видит новый диск.** Диск должен быть целым, не смонтированным и не USB (`lsblk -o NAME,SIZE,TRAN,FSTYPE,MOUNTPOINTS`).
В списке «Недоступные диски» у каждого серого диска указана причина. SATA-диски без горячей замены определяются только после перезагрузки.

**AdGuard Home или Pi-hole из Runtipi не запускаются (контейнер «Created», в логе `failed to bind host port 0.0.0.0:53/tcp: address already in use`).**
Порт 53 занимает заглушка `systemd-resolved` (`ss -lntup | grep ':53 '` покажет `127.0.0.53` и `127.0.0.54`). `install.sh` с Runtipi
освобождает его сам; если сервер ставили с `--keep-dns-stub` или старой версией, запустите `sudo ./install.sh` ещё раз
(сервер продолжит резолвить имена через DNS роутера). Если установщик предупреждает, что заглушка всё ещё слушает порт, — `resolvectl status`.

Runtipi при такой ошибке откатывает установку: приложения нет в списке установленных, но контейнер `<приложение>_migrated-…`
остаётся в состоянии «Created», а папки — в `/opt/runtipi/apps` и `/opt/runtipi/app-data`. Пересоздавать контейнер вручную
бесполезно — Runtipi не будет считать приложение своим. Удалите контейнер (`docker rm <приложение>_migrated-<приложение>-1`)
и установите приложение в Runtipi заново: папки он перезапишет сам.
В AdGuard Home затем: Фильтры → DNS-перезаписи → `*.tipi.local` → IP сервера, а в роутере раздайте этот IP как DNS ([Интеграции](05-integrations.md)).

**После полного выключения пропал USB-адаптер Wi-Fi (`lsusb` показывает «Realtek … DISK» или «Driver CDROM Mode», `0bda:1a2b`).**
Адаптер теряет питание и просыпается «флешкой» с драйверами для Windows, интерфейса Wi-Fi нет. Нужен `usb-modeswitch`:
`sudo ./install.sh` ставит его и правило `/etc/udev/rules.d/39-slimhub-wifi-modeswitch.rules` (из `system/wifi/`), когда видит такой
адаптер. Вручную переключить сейчас: `sudo usb_modeswitch -v 0bda -p 1a2b -K`; через 2–3 секунды `lsusb` покажет `0bda:b851`
(802.11ax WLAN Adapter) и появится интерфейс `wlx…`. Другая модель — добавьте строку с её idVendor/idProduct в то же правило.

**VPN не включается сам после обрыва сети.**
Служба `slimhub-vpn` проверяет VPN раз в 15 с и подключает его, если он выключился сам (журнал: `journalctl -u slimhub-vpn`,
строки «поддержание VPN»). Если VPN выключен кнопкой в лаунчере, служба его не включает. Не подключается совсем — нужен вход:
Настройки → Система → «Войти» (или `sudo slimhub-vpn-cli login`).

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

**Лаунчер почти чёрный (≈95% темнее), часы при этом идут, ввод работает.**
Это не затемнение по простою: у того большие часы по центру и подпись внизу, и оно снимается движением мыши.
Наблюдалось только в VirtualBox: причина — его виртуальная видеокарта. Страница при этом в порядке, а испорчен вывод
окна WebKit → GTK; помогает смена размера окна или `systemctl --user restart slimhub`.

**Экран приветствия висит дольше обычного (до 9 секунд).**
Он ждёт первые данные: состояние сети и сервера, контейнеры, погоду. Если сети нет или Docker остановлен, через 9 секунд
экран всё равно уберётся. Что именно задерживает: `journalctl --user -u slimhub -n 50` (ошибки сбора данных) и
`docker ps`. Погода не нужна: очистите поле «Город» в «Настройки → Язык и регион → Регион».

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

**Фильм не встаёт на паузу, когда уходишь с его стола.**
Проверьте, что установлен `/usr/local/bin/slimhub-autopause` (`install.sh`), sway перезапущен и служба работает:
`pgrep -af slimhub-autopause`. Окно плеера должно иметь app_id `mpv` (`swaymsg -t get_tree | grep app_id`).

**Лаунчер не на весь экран или не на первом столе.**
Правило `assign [app_id="^io\.github\.trpromin\.slimhub$"]` должно быть в конфигурации sway.
Проверка: `swaymsg -t get_tree | grep app_id`.

**Home не возвращает к лаунчеру.**
Пульт может присылать другой код. Узнать: `wev` (пакет `wev`), нажать кнопку, добавить в `~/.config/sway/config`
`bindsym <имя клавиши> workspace number 1`.

**Ярлык программы ничего не делает.**
Ошибка показывается всплывающей подсказкой. Частая причина — команды нет в `PATH` службы:
проверьте `systemctl --user show-environment | grep PATH` и укажите полный путь в ярлыке.

**Киоск открывается не на весь экран.**
Проверьте `swaymsg -t get_tree | grep app_id`: у киоска `app_id` — `io.github.trpromin.slimhub.webapp`, для него в
`/etc/slimhub/sway.conf` есть правило `fullscreen enable`. Окно с другим `app_id` открыто не из ярлыка-киоска.

**В киоске «Назад» не срабатывает.**
Окно читает кнопки из `settings.json` при открытии: после смены «Назад» в Управлении закройте киоск (Win+Q) и
откройте снова. Backspace и буквы как «назад» в киоске не работают — они нужны для набора текста.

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

**Вход AdGuard VPN: «Opening link in browser...» и ничего не происходит.**
На сервере нет браузера для root. Не нажимайте `b`: откройте ссылку `https://auth.adguard.io/device_code?user_code=…`
из терминала на телефоне или компьютере и подтвердите код, терминал оставьте открытым.

**VPN «нет входа».**
Настройки → Система → «Войти». Или в терминале: `sudo slimhub-vpn-cli login`, затем
`sudo slimhub-vpn-cli status`. Обычный `adguardvpn-cli login` от своего пользователя не подходит: служба хранит вход
в `/var/lib/slimhub-vpn`.

**В диалоге входа ошибка «служба ответила 404» или «не отвечает».**
Служба `slimhub-vpn` старой версии: обновите репозиторий и выполните `sudo ./install-vpn.sh` (он заменит обёртку, правило
sudo и службу, `login` теперь входит в список разрешённого). Журнал: `journalctl -u slimhub-vpn`.

**QR-код не появляется («программа не выдала ссылку»).**
Проверьте вручную: `sudo slimhub-vpn-cli login` должен напечатать ссылку `https://…/device_code?user_code=…`.
Нет интернета на сервере — ссылки не будет; если формат вывода программы изменился, пришлите вывод в issue.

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

**Jellyfin (или Plex, Emby, Immich): транскодирование нагружает процессор, а не графику.**
Проверьте по шагам [Интеграции → Jellyfin: QSV](05-integrations.md#jellyfin-аппаратное-транскодирование-intel-quick-sync-qsv):
есть ли `/opt/runtipi/user-config/migrated/jellyfin/docker-compose.yml`, видно ли устройство в контейнере
(`sudo docker exec -it <контейнер> ls -l /dev/dri`), показывает ли `vainfo` профили. Если файл появился после
установки приложения — перезапустите приложение: `sudo ./runtipi-cli app stop jellyfin:migrated && sudo ./runtipi-cli app start jellyfin:migrated`
(из `/opt/runtipi`).

**Immich перезапускается, в журнале «Failed to read … /encoded-video/.immich».**
База Immich помнит, что папки хранилища уже проверялись, а в `/opt/runtipi/media/data/images/immich` маркеров `.immich` нет
(медиатеку пересоздали при сохранённой базе). Если фото не нужны, сбросьте флаг и перезапустите Immich:
`sudo docker exec immich_migrated-immich-db-1 sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -c "delete from system_metadata where key='"'"'system-flags'"'"'"'`,
затем `sudo docker restart immich_migrated-immich-1`. Если фото нужны — восстановите хранилище. При переустановке очищайте
базу (`/opt/runtipi/app-data/migrated/immich`) и хранилище Immich вместе. `install.sh` предупреждает об этой ситуации.

**Файловый менеджер (Quantum) отвечает 403 при создании файлов и папок, даже у администратора.**
Контейнер работает от uid 1000, а `/opt/runtipi/media` принадлежит root. Повторный запуск `install.sh` выставляет владельца
каталогам медиатеки, вручную: `sudo chown -R 1000:1000 /opt/runtipi/media`.

**Jellyfin не видит фильмы.**
Jellyfin из Runtipi видит общую медиатеку `/opt/runtipi/media/data` как `/media/data`. Положите фильмы в
`/opt/runtipi/media/data/movies` и т. п. и добавьте медиатеку с путём `/media/data/movies`. Проверьте, что RAID
подключён (`findmnt /opt/runtipi/media`) и файлы доступны пользователю 1000 (`ls -ln`).

**Ярлык приложения Runtipi не появился.**
Ярлык появляется, когда у приложения есть опубликованный порт (приложение запущено) и веб-интерфейс.
Проверьте метки: `docker ps --filter label=runtipi.managed=true --format '{{.Names}} {{.Ports}}'`. Если ярлык
скрыт, включите его переключателем в Настройки → Ярлыки; удалённый в прежней версии лаунчера возвращает
«Вернуть приложение Runtipi» (окно «Новый ярлык»). Пользователь ТВ должен быть в группе `docker` (иначе лаунчер не видит контейнеры).

**Высокое потребление памяти.**
Firefox в фоне занимает больше лаунчера. Закомментируйте `exec firefox` в `~/.config/sway/config` —
он будет запускаться при первом открытии ярлыка.

**Радиопульт (2,4 ГГц): часть кнопок не работает.**
Настройки → Кнопки → «Проверить кнопки». Если кнопка не доходит до лаунчера, посмотрите `slimhub-remote scan`
и `sudo evtest`: строка `MSC_SCAN` без `KEY_*` лечится `sudo slimhub-remote add …`, отсутствие данных — радиоуровень или
`hidraw` (см. [Радиопульт](05-integrations.md#радиопульт-24-ггц-с-usb-приёмником)).

**Пульт телевизора (HDMI-CEC) не управляет лаунчером.**
`systemctl status 'slimhub-cec@*'`. Если службы нет — адаптер не распознан: `lsusb` должен показывать `2548:1002`
(или `2548:1001`), `ls /dev/ttyACM*` — устройство. Если служба падает — `journalctl -u 'slimhub-cec@*' -b`:
«физический адрес не найден» — ТВ выключен из розетки или адаптер подключён не в тот разъём, задайте `CONNECTOR`
или `PHYS_ADDR` в `/etc/slimhub/cec.conf`. Служба работает, а кнопки не приходят — включите HDMI-CEC в настройках ТВ
(Anynet+, SimpLink, Bravia Sync…) и выберите на телевизоре вход «Slimhub»: часть ТВ передаёт кнопки только
активному источнику. Какие коды приходят: `sudo ir-keytable -t -s rc0`.

**Данные приложения Runtipi (SFTPGo, Nextcloud…) остаются на системном диске.**
Переопределение `/opt/runtipi/user-config/<магазин>/<приложение>/docker-compose.yml` (метка `slimhub-managed-media`) вступает в силу после остановки и запуска приложения в Runtipi. Если файла нет, `install.sh` предупредил «данные уже в app-data»: перенесите данные вручную (остановить приложение, `rsync -a` в `/opt/runtipi/media/<приложение>/<папка>`), удалите `user-config/…/docker-compose.yml` и запустите `install.sh` снова. `runtipi-cli` с «no route to host» — см. docs/05-integrations.md (адрес `INTERNAL_IP`).

**Фото или Кино открываются белым или пустым экраном.**
Окно вернулось из фона, а WebKit не возобновил отрисовку. Приложение само перезапускает процесс WebKit через 6 с — в журнале `~/.local/state/slimhub/{photos,cinema}.log` строка «страница не отрисовалась… — перезапуск»; «первый кадр после показа окна через N с» — медленный показ. Если белый экран остаётся — закройте приложение (`pkill -f 'slimhub\.photos'`) и приложите журнал.
