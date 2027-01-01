"""Каталог настроек лаунчера для голосового помощника: что есть, где лежит и как это называют.

Только данные; поиск и разбор фраз — voice/control.py, экран — web/voice.js.
Тексты title, section и подписи значений — русские ключи T() из web/i18n.js (на них же написаны кнопки настроек,
по ним экран находит нужный элемент и ставит на него фокус). Переименовали элемент в app.js или app/*.js — поправьте и здесь:
за этим следит tests/test_voice_control.py.

kind:  view   — поставить фокус на элемент (или на первый в разделе);
       window — поставить фокус и нажать: откроется окно этой настройки;
       choice — список значений (values), можно задать голосом;
       toggle — переключатель (key), можно включить и выключить голосом.
"""
from __future__ import annotations

TABS = {"status": "Состояние", "storage": "Диски и копии", "network": "Подключения", "av": "Изображение и звук",
        "home": "Главный экран", "tiles": "Ярлыки", "input": "Пульт и ввод", "system": "Система"}

ITEMS: dict[str, dict] = {}


def _item(id_: str, title: str, section: str | None, ru: list, en: list, de: list, kind: str = "view", **extra):
    tab = id_.split(".")[0]
    ITEMS[id_] = dict(id=id_, tab=tab if tab in TABS else None, section=section, title=title, kind=kind,
                      words={"ru": ru, "en": en, "de": de}, **extra)


def _toggle(id_: str, key: str, title: str, section: str, ru: list, en: list, de: list):
    _item(id_, title, section, ru, en, de, "toggle", key=key)


def _choice(id_: str, key: str, title: str, section: str, values: list, ru: list, en: list, de: list):
    _item(id_, title, section, ru, en, de, "choice", key=key, values=values)


# ---------- Состояние ----------
_item("status.net", "Статус сети", "Статус сети",
      ["статус сети", "состояние сети", "айпи адрес", "ip адрес", "адрес в сети"],
      ["network status", "ip address"], ["netzwerkstatus", "ip adresse"])
_item("status.res", "Ресурсы", "Ресурсы",
      ["ресурсы сервера", "загрузка процессора", "оперативная память", "температура процессора"],
      ["resources", "cpu load", "memory usage", "cpu temperature"], ["ressourcen", "prozessorauslastung", "arbeitsspeicher"])

# ---------- Диски и копии ----------
_item("storage.raid", "Диски и RAID", "Хранилище", ["диски и рейд", "диски", "рейд массив", "жесткие диски", "состояние дисков"],
      ["disks and raid", "raid array", "hard drives"], ["festplatten", "raid verbund", "laufwerke"], "window")
_item("storage.backup", "Резервные копии", "Хранилище", ["резервные копии", "резервное копирование", "бэкап", "восстановление из копии"],
      ["backups", "backup copies", "restore"], ["sicherungen", "datensicherung", "wiederherstellen"], "window")
_item("storage.notify", "Уведомления", "Хранилище", ["уведомления", "оповещения", "сообщения о проблемах"],
      ["notifications", "alerts"], ["benachrichtigungen", "meldungen"], "window")
_item("storage.shares", "Сетевые папки", "Хранилище", ["сетевые папки", "общие папки", "доступ к папкам", "самба"],
      ["network folders", "shared folders", "samba"], ["netzwerkordner", "freigaben", "samba"], "window")
_item("storage.stores", "Хранилища", "Хранилище", ["хранилища", "облака", "облачный диск", "гугл диск"],
      ["cloud storage", "storages", "google drive"], ["speicherorte", "cloudspeicher"], "window")
_item("storage.files", "Файлы", "Хранилище", ["файлы", "флешка", "usb диск", "внешний диск"],
      ["files", "usb drive", "flash drive"], ["dateien", "usb stick", "externe festplatte"], "window")

# ---------- Подключения ----------
_item("network.wifi", "Wi-Fi", "Настройки", ["вайфай", "беспроводная сеть", "сеть wi fi", "пароль сети"],
      ["wi fi", "wireless network", "wifi password"], ["wlan", "drahtloses netzwerk", "wlan passwort"], "window")
_item("network.bt", "Bluetooth", "Настройки", ["блютуз", "беспроводные наушники", "беспроводная колонка", "сопряжение устройств"],
      ["bluetooth", "wireless headphones", "pairing"], ["bluetooth", "kopplung", "kabellose kopfhörer"], "window")
_item("network.vpn", "AdGuard VPN", "Настройки", ["впн", "страна впн", "адгард"], ["vpn", "vpn country", "adguard"],
      ["vpn", "vpn land", "adguard"], "window")
_item("network.vpnex", "Сайты без VPN", "Настройки", ["сайты без впн", "исключения впн", "список исключений"],
      ["sites without vpn", "vpn exclusions"], ["seiten ohne vpn", "vpn ausnahmen"], "window")

# ---------- Изображение и звук ----------
_item("av.outputs", "Найденные выходы", "Найденные выходы",
      ["выход звука", "выход изображения", "выходы", "разрешение экрана", "частота обновления", "второй монитор"],
      ["audio output", "video output", "screen resolution", "refresh rate", "second monitor"],
      ["tonausgang", "bildausgang", "auflösung", "bildwiederholrate", "zweiter monitor"])
_toggle("av.keepAwake", "outKeepAwake", "Не гасить выходы без картинки", "Экран при простое и затемнение",
        ["не гасить выходы без картинки", "ресивер засыпает", "звук пропадает при простое"],
        ["keep audio outputs awake", "receiver falls asleep"], ["ausgänge wach halten", "receiver schläft ein"])
_choice("av.screenOff", "screenOff", "Гасить экран через", "Экран при простое и затемнение",
        [(0, "Никогда"), (900, "15 мин"), (1800, "30 мин"), (3600, "1 ч")],
        ["гасить экран", "выключение экрана", "отключение экрана", "таймер выключения экрана", "экран гаснет"],
        ["screen off timer", "turn screen off after", "display sleep"],
        ["bildschirm ausschalten nach", "bildschirm aus timer", "displayruhe"])
_toggle("av.longMute", "outLongMenu", "Удержание «Выкл. звук»", "Быстрое переключение звука",
        ["удержание выключения звука", "быстрое переключение звука", "выбор выхода долгим нажатием"],
        ["hold mute", "quick audio switching"], ["stumm gedrückt halten", "schneller tonwechsel"])
_toggle("av.tvRemote", "cecRemote", "Пульт телевизора управляет сервером", "HDMI-CEC",
        ["пульт телевизора", "управление с пульта телевизора", "пульт тв", "hdmi cec", "cec"],
        ["tv remote", "tv remote control", "hdmi cec", "cec"], ["fernseher fernbedienung", "tv fernbedienung", "hdmi cec", "cec"])
_toggle("av.tvControl", "cecControl", "Сервер управляет устройствами", "HDMI-CEC",
        ["управление устройствами", "управление техникой", "сервер управляет устройствами"],
        ["device control", "server controls devices"], ["gerätesteuerung"])
_choice("av.tvPower", "cecPower", "Кнопка питания на пульте ТВ", "HDMI-CEC",
        [("none", "Ничего"), ("menu", "Меню питания")],
        ["кнопка питания на пульте тв", "кнопка питания на пульте телевизора", "кнопка выключения пульта телевизора"],
        ["tv remote power button"], ["ein aus taste der tv fernbedienung"])
_toggle("av.tvInput", "cecInput", "Переключать ТВ на сервер", "HDMI-CEC",
        ["переключение телевизора на сервер", "переключать телевизор на сервер", "переключать тв на сервер", "вход телевизора"],
        ["switch tv to server", "tv input switching"], ["fernseher auf server umschalten"])
_choice("av.scale", "scaleMode", "Масштаб интерфейса", "Масштаб",
        [("adaptive", "Адаптивно"), ("fit", "Вписать"), ("fill", "Заполнить")],
        ["масштаб интерфейса", "масштаб", "размер интерфейса", "размер элементов"],
        ["interface scale", "scaling", "interface size"], ["skalierung", "oberflächengröße"])
_choice("av.dim", "dimAfter", "Затемнять после простоя", "Экран при простое и затемнение",
        [(60, "1 мин"), (300, "5 мин"), (600, "10 мин"), (1800, "30 мин"), (0, "Никогда")],
        ["затемнение экрана", "затемнять после простоя", "затемнение", "скринсейвер", "заставка при простое"],
        ["screen dimming", "dim after idle", "screensaver"], ["abdunkeln", "bildschirm abdunkeln", "bildschirmschoner"])
_choice("av.dimLevel", "dimLevel", "Сила затемнения", "Экран при простое и затемнение",
        [(40, "40 %"), (60, "60 %"), (75, "75 %"), (90, "90 %"), (100, "100 %")],
        ["сила затемнения", "уровень затемнения", "яркость затемнения"], ["dim level", "dimming strength"],
        ["abdunkelstärke", "stärke der abdunkelung"])
_toggle("av.keepScreenMusic", "keepScreenMusic", "Не гасить экран при воспроизведении музыки", "Экран при простое и затемнение",
        ["не гасить экран под музыку", "не выключать экран при музыке", "экран при воспроизведении музыки"],
        ["keep screen on while music plays", "screen during music"], ["bildschirm bei musik anlassen"])
_toggle("av.clockOnDim", "clockOnDim", "Часы на затемнённом экране", "Экран при простое и затемнение",
        ["часы на затемненном экране", "часы при затемнении", "часы на заставке"],
        ["clock on dimmed screen", "screensaver clock"], ["uhr beim abdunkeln", "uhr auf abgedunkeltem bildschirm"])

# ---------- Главный экран ----------
_choice("home.theme", "theme", "Тема оформления", "Оформление",
        [("red", "Красная"), ("teal", "Бирюзовая"), ("blue", "Синяя")],
        ["тема оформления", "тема", "цвет темы", "цветовая тема", "цвет интерфейса"], ["color theme", "theme", "accent color"],
        ["farbschema", "thema", "akzentfarbe"])
_item("home.bg", "Фон главного экрана", "Оформление", ["фон главного экрана", "обои", "фоновая картинка", "приглушение фона"],
      ["home background", "wallpaper"], ["hintergrund der startseite", "hintergrundbild"], "window")
_choice("home.layout", "layout", "Вид главного меню", "Меню и кнопки",
        [("carousel", "Карусель"), ("list", "Список"), ("grid", "Сетка")],
        ["вид главного меню", "вид меню", "форма меню", "расположение ярлыков"], ["menu layout", "menu style"],
        ["menüansicht", "menüform"])
_toggle("home.loop", "loop", "Бесконечная прокрутка", "Меню и кнопки",
        ["бесконечная прокрутка", "прокрутку по кругу"], ["endless scrolling", "infinite scroll"], ["endloses blättern", "endlosschleife"])
_toggle("home.sub", "showSub", "Подписи у ярлыков", "Меню и кнопки",
        ["подписи у ярлыков", "подписи под ярлыками", "подписи ярлыков"], ["tile captions", "tile subtitles"],
        ["untertitel der kacheln", "kachelbeschriftung"])
_toggle("home.border", "tileBorder", "Рамка у ярлыков", "Меню и кнопки",
        ["рамку у ярлыков", "рамки ярлыков", "обводку плиток"], ["tile border", "tile outline"], ["kachelrahmen", "rahmen der kacheln"])
_toggle("home.hints", "showHints", "Подсказки навигации", "Меню и кнопки",
        ["подсказки навигации", "подсказки", "строку подсказок", "подсказки внизу"], ["navigation hints", "hints", "key hints"],
        ["navigationshinweise", "hinweise", "tastenhinweise"])
_toggle("home.status", "showStatus", "Строка состояния", "Меню и кнопки",
        ["строку состояния", "строка статуса", "значки внизу"], ["status bar", "status line"], ["statusleiste", "statuszeile"])
_toggle("home.navTop", "navTop", "Верхние кнопки с пульта", "Меню и кнопки",
        ["верхние кнопки с пульта", "верхние кнопки"], ["top buttons with remote", "top buttons"], ["obere tasten"])
_toggle("home.powerIcon", "showPower", "Значок выключения", "Меню и кнопки",
        ["значок выключения", "кнопку питания на экране", "значок питания"], ["power icon", "power button icon"],
        ["ausschaltsymbol", "power symbol"])
_toggle("home.blink", "blink", "Мигающее двоеточие", "Часы",
        ["мигающее двоеточие", "мигание двоеточия", "мигание точек на часах"], ["blinking colon"], ["blinkender doppelpunkt"])
_toggle("home.sec", "showSec", "Показывать секунды", "Часы",
        ["секунды на часах", "показывать секунды", "секунды"], ["clock seconds", "seconds"], ["sekunden anzeigen", "sekunden"])

# ---------- Ярлыки ----------
_item("tiles.list", "Ярлыки на главном экране", "Ярлыки на главном экране",
      ["ярлыки на главном экране", "порядок ярлыков", "скрыть ярлык", "удалить ярлык"],
      ["home screen tiles", "tile order", "hide tile"], ["kacheln auf der startseite", "kachelreihenfolge", "kachel ausblenden"])
_item("tiles.new", "Новый ярлык", "Ярлыки на главном экране", ["новый ярлык", "добавить ярлык", "добавить приложение"],
      ["new tile", "add tile", "add app"], ["neue kachel", "kachel hinzufügen", "app hinzufügen"], "window")

# ---------- Пульт и ввод ----------
_item("input.keyTest", "Проверить кнопки", "Проверки", ["проверить кнопки", "проверка пульта", "тест кнопок", "не работает кнопка"],
      ["test buttons", "remote test"], ["tasten prüfen", "fernbedienung testen"], "window")
_item("input.mic", "Проверка микрофона", "Проверки", ["проверка микрофона", "микрофон", "микрофон плохо слышит"],
      ["microphone check", "microphone"], ["mikrofontest", "mikrofon"], "window")
_item("input.voice", "Поиск голосом", "Голосовое управление и поиск",
      ["поиск голосом", "голосовой помощник", "голосовое управление", "голосовой ассистент"],
      ["voice search", "voice assistant", "voice control"], ["sprachsuche", "sprachassistent", "sprachsteuerung"])
_item("input.voiceModel", "Модель распознавания", "Модель распознавания",
      ["модель распознавания", "модель голосового поиска", "сменить модель", "языковая модель"],
      ["speech model", "recognition model", "voice model"], ["erkennungsmodell", "sprachmodell"])
_item("input.hwkb", "Физическая клавиатура", "Клавиатуры", ["физическая клавиатура", "раскладка клавиатуры", "язык клавиатуры"],
      ["physical keyboard", "keyboard layout"], ["physische tastatur", "tastaturbelegung"], "window")
_item("input.oskLang", "Экранная клавиатура", "Клавиатуры",
      ["экранная клавиатура", "клавиатура на экране", "языки экранной клавиатуры"],
      ["on screen keyboard", "virtual keyboard"], ["bildschirmtastatur", "virtuelle tastatur"], "window")
_choice("input.osk", "osk", "Поведение экранной клавиатуры", "Клавиатуры",
        [("auto", "Автоматически"), ("always", "Всегда"), ("off", "Выключена")],
        ["поведение экранной клавиатуры", "когда показывать клавиатуру"], ["keyboard behavior", "when to show keyboard"],
        ["verhalten der bildschirmtastatur", "wann tastatur anzeigen"])
_item("input.power", "Телевизор, монитор и ресивер", "Включение и выключение голосом",
      ["ресивер", "усилитель", "включение телевизора", "выключение телевизора", "управление телевизором", "управление ресивером",
       "управление усилителем", "управление монитором", "пульт broadlink", "добавить устройство"],
      ["tv power", "receiver power", "monitor power", "tv control", "broadlink remote", "add device"],
      ["fernseher steuern", "receiver steuern", "verstärker steuern", "monitor steuern", "broadlink fernbedienung", "gerät hinzufügen"])
_item("input.names", "Имена устройств", "Имена устройств",
      ["имя устройства", "названия устройств", "как называть устройства", "переименовать устройство", "голосовые имена"],
      ["device names", "rename device", "voice names"],
      ["gerätenamen", "gerät umbenennen", "sprachnamen"])
_toggle("input.repeat", "keyRepeat", "Повтор при удержании", "Удержание кнопки",
        ["повтор при удержании", "повтор кнопок", "автоповтор"], ["key repeat", "repeat on hold"],
        ["tastenwiederholung", "wiederholung beim halten"])
_choice("input.repeatDelay", "keyRepeatDelay", "Задержка перед повтором", "Удержание кнопки",
        [(300, "0,3 с"), (500, "0,5 с"), (800, "0,8 с")], ["задержка перед повтором", "задержка кнопки"],
        ["repeat delay"], ["wiederholverzögerung"])
_choice("input.repeatRate", "keyRepeatRate", "Скорость повтора", "Удержание кнопки",
        [(300, "Медленно"), (150, "Средне"), (80, "Быстро")], ["скорость повтора", "скорость прокрутки"],
        ["repeat rate", "scroll speed"], ["wiederholrate", "scrollgeschwindigkeit"])
_item("input.airmouse", "Аэромышь", "Аэромышь", ["аэромышь", "курсор пульта", "указатель мыши", "мешает курсор"],
      ["air mouse", "pointer", "mouse cursor"], ["luftmaus", "mauszeiger", "cursor"])
_item("input.pwrKey", "При нажатии", "Кнопка выключения",
      ["кнопка выключения", "кнопка питания", "действие кнопки питания"], ["power button action", "power key"],
      ["funktion der ein aus taste", "ausschalttaste"], "choice", key="powerKey",
      values=[("menu", "Показывать меню питания"), ("off", "Выключать сервер"), ("none", "Ничего")])
_item("input.keys", "Навигация", "Навигация",
      ["назначение кнопок", "переназначить кнопки", "настроить кнопки пульта", "горячие клавиши"],
      ["key mapping", "remap buttons", "button assignment"], ["tastenbelegung", "tasten zuweisen"])

# ---------- Система ----------
_toggle("system.ytUpdate", "youtubeUpdate", "Обновлять YouTube автоматически", "Обновление системы",
        ["обновление системы", "обновление youtube", "автообновление ютуба", "обновлять автоматически"],
        ["system update", "youtube update"], ["systemaktualisierung", "youtube aktualisieren"])

_item("system.slimhubUpdate", "Обновить Slimhub", "Slimhub",
      ["обновить slimhub", "обновление лаунчера", "новая версия", "вернуть прежнюю версию"],
      ["update slimhub", "new version", "launcher update"], ["slimhub aktualisieren", "neue version"])

_item("system.server", "Сервер", "Сервер", ["информация о сервере", "адрес сервера", "версия slimhub", "версия системы", "cockpit"],
      ["server info", "server address", "slimhub version"], ["serverinformationen", "serveradresse", "slimhub version"])
_item("system.energy", "Расход электроэнергии", "Энергопотребление",
      ["энергопотребление", "расход электроэнергии", "сколько потребляет сервер", "мощность сервера"],
      ["power consumption", "energy usage", "how much power"], ["stromverbrauch", "energieverbrauch", "leistungsaufnahme"],
      "window")
_item("system.lang", "Язык интерфейса", "Язык и регион", ["язык интерфейса", "сменить язык", "настройки языка"],
      ["interface language", "change language"], ["sprache der oberfläche", "sprache ändern"], "window")
_item("system.city", "Город", "Язык и регион", ["город для погоды", "мой город", "местоположение"],
      ["city", "weather location"], ["stadt", "ort für das wetter"], "window")
_choice("system.units", "units", "Единицы температуры", "Язык и регион",
        [("C", "Градусы Цельсия · °C"), ("F", "Градусы Фаренгейта · °F")], ["единицы температуры", "фаренгейты или цельсии"],
        ["temperature units"], ["temperatureinheit"])
_choice("system.currency", "energyCurrency", "Валюта расчёта", "Энергопотребление",
        [("€", "Евро · €"), ("₽", "Рубль · ₽"), ("$", "Доллар · $"), ("£", "Фунт · £")], ["валюта расчета", "валюта"],
        ["currency"], ["währung"])
_item("system.price", "Цена за 1 кВт·ч", "Энергопотребление",
      ["цена электроэнергии", "тариф на электричество", "стоимость киловатт часа", "стоимость электроэнергии"],
      ["electricity price", "price per kilowatt hour"], ["strompreis", "preis pro kilowattstunde"], "view")  # блок «Энергопотребление» показываем на месте, окно цены и валюты не открываем
_item("system.tz", "Часовой пояс", "Дата и время", ["часовой пояс", "временная зона"], ["time zone"], ["zeitzone"], "window")
_item("system.ntp", "Синхронизация по сети", "Дата и время", ["синхронизация времени", "точное время"],
      ["time sync", "network time"], ["zeitsynchronisation", "netzwerkzeit"])
_item("system.time", "Дата и время", "Дата и время", ["дата и время", "установить время", "перевести часы"],
      ["date and time", "set the clock"], ["datum und uhrzeit", "uhrzeit", "uhr stellen"])
_toggle("system.h24", "h24", "24-часовой формат", "Дата и время",
        ["24 часовой формат", "формат времени", "круглосуточный формат часов"], ["24 hour clock", "time format"],
        ["24 stunden format", "zeitformat"])
_choice("system.preload", "preload", "Ускорение запуска", "Сервер",
        [("off", "Отключено"), ("low", "Низкое"), ("medium", "Среднее"), ("high", "Высокое"), ("max", "Максимальное")],
        ["ускорение запуска", "быстродействие", "предзагрузка приложений", "сделать быстрее"],
        ["startup speed", "performance", "preload apps"], ["startbeschleunigung", "leistung", "apps vorladen"])

# ---------- окна вне разделов ----------
_item("win.power", "Питание", None, ["выключение сервера", "перезагрузка сервера", "меню питания", "перезапуск лаунчера"],
      ["shut down server", "restart server", "power menu"], ["server herunterfahren", "server neu starten", "energiemenü"],
      go="settings:power")
_item("win.containers", "Контейнеры", None, ["контейнеры докер", "докер контейнеры"], ["docker containers"],
      ["docker container"], go="settings:containers")


# ---------- ещё синонимы (русские): как настройку называют в разговоре ----------
# Отдельной таблицей и в конце списков: первые два названия из words уходят модели подсказками. Слова, похожие на
# названия фильмов («тишина», «погода»), сюда не добавляются — иначе поиск фильма открывал бы настройку.
MORE_RU: dict[str, list] = {
    "status.net": ["айпишник", "сетевой адрес", "какой у сервера айпи"],
    "status.res": ["нагрузка на сервер", "загрузка сервера", "сколько памяти занято", "мониторинг сервера"],
    "storage.raid": ["накопители сервера", "здоровье дисков", "массив дисков"],
    "storage.backup": ["бекап", "архивные копии", "сохранение данных", "восстановить данные"],
    "storage.notify": ["извещения", "сообщения об ошибках", "уведомления о дисках"],
    "storage.shares": ["расшаренные папки", "доступ по сети", "сетевой диск", "доступ с компьютера"],
    "storage.stores": ["облачные хранилища", "яндекс диск", "подключить облако"],
    "storage.files": ["файловый менеджер", "съемный диск", "мои файлы", "флеш накопитель"],
    "network.wifi": ["вай фай", "беспроводной интернет", "подключение к интернету", "пароль от вайфая", "настройки роутера"],
    "network.bt": ["блютус", "блютуз устройства", "беспроводные устройства"],
    "network.vpn": ["випиэн", "обход блокировок", "смена страны"],
    "network.vpnex": ["исключения для сайтов"],
    "av.outputs": ["куда идет звук", "вывод звука", "вывод изображения", "аудиовыход", "разрешение монитора", "герцовка"],
    "av.keepAwake": ["ресивер отключается", "усилитель засыпает"],
    "av.screenOff": ["отключать экран", "выключать экран", "экран выключается", "экран тухнет", "спящий режим экрана"],
    "av.tvRemote": ["пульт от телевизора", "управление пультом тв"],
    "av.scale": ["размер шрифта", "крупнее интерфейс", "мелкий интерфейс", "мелкий шрифт", "размер значков"],
    "av.dim": ["притухание экрана", "приглушать экран", "экран темнеет", "хранитель экрана"],
    "home.theme": ["цвет оформления", "расцветка", "цвет меню", "поменять цвет"],
    "home.bg": ["картинка на фоне", "фоновое изображение", "задний фон", "заставка главного экрана"],
    "home.layout": ["вид главного экрана", "отображение меню", "меню списком или сеткой"],
    "home.loop": ["круговая прокрутка", "листать по кругу"],
    "home.sub": ["названия под значками", "надписи под ярлыками"],
    "home.hints": ["подсказки по кнопкам", "подсказки на экране"],
    "home.status": ["статусная строка", "нижняя панель", "индикаторы внизу"],
    "home.powerIcon": ["кнопка выключения на экране", "значок выключения на главном"],
    "home.blink": ["мигающие точки на часах"],
    "home.sec": ["секунды в часах", "отображать секунды"],
    "tiles.list": ["плитки на главном экране", "порядок значков", "убрать значок", "настроить ярлыки"],
    "tiles.new": ["добавить значок", "добавить плитку", "добавить сайт", "новое приложение"],
    "input.keyTest": ["проверка кнопок пульта", "кнопки не работают", "пульт не работает"],
    "input.mic": ["тест микрофона", "меня не слышно", "плохо распознает голос"],
    "input.voice": ["голосовой ввод", "голосовые команды помощника", "настройки помощника"],
    "input.voiceModel": ["качество распознавания", "модель помощника"],
    "input.hwkb": ["настоящая клавиатура", "внешняя клавиатура", "раскладка"],
    "input.oskLang": ["виртуальная клавиатура", "раскладки экранной клавиатуры"],
    "input.airmouse": ["воздушная мышь", "гироскоп пульта", "курсор на экране"],
    "input.keys": ["кнопки пульта", "раскладка пульта", "назначить кнопку"],
    "system.server": ["о системе", "о сервере", "версия программы", "панель управления сервером"],
    "system.energy": ["расход энергии", "сколько ест электричества", "потребление электричества", "счетчик электричества"],
    "system.lang": ["поменять язык", "язык меню", "русский язык"],
    "system.city": ["населенный пункт"],
    "system.tz": ["пояс времени", "часовая зона"],
    "system.time": ["настройка часов", "неправильное время", "часы спешат", "часы отстают"],
    "system.preload": ["производительность", "сервер тормозит", "программы долго открываются", "быстрый запуск"],
    "system.ytUpdate": ["обновления системы"],
    "win.power": ["выключить компьютер", "перезагрузить сервер", "перезапустить лаунчер"],
    "win.containers": ["докер", "запущенные контейнеры"],
}
for _id, _words in MORE_RU.items():
    ITEMS[_id]["words"]["ru"] += _words


# ---------- темы: запрос без точной настройки → связанные ----------
TOPICS: dict[str, dict] = {}


def _topic(id_: str, ru: list, en: list, de: list, items: list):
    TOPICS[id_] = {"words": {"ru": ru, "en": en, "de": de}, "items": items}


_topic("power",
       ["электропитание", "энергосбережение", "энергия", "электричество", "экономия электричества", "экономия энергии",
        "расход энергии", "сон", "спящий режим", "режим сна", "таймер сна", "режим ожидания", "питание"],
       ["power saving", "energy saving", "energy", "electricity", "sleep", "sleep mode", "sleep timer", "standby"],
       ["energiesparen", "stromsparen", "energie", "strom", "ruhezustand", "standby", "schlafmodus"],
       ["system.energy", "av.screenOff", "av.dim", "av.keepAwake", "input.power", "av.tvPower", "system.price", "input.pwrKey", "win.power"])
_topic("sound", ["звук", "громкость", "аудио", "колонки", "динамики", "наушники"],
       ["sound", "volume", "audio", "speakers", "headphones"], ["ton", "lautstärke", "audio", "lautsprecher", "kopfhörer"],
       ["av.outputs", "network.bt", "av.longMute", "av.keepAwake", "input.power"])
_topic("picture", ["изображение", "картинка", "экран", "дисплей", "телевизор", "монитор", "яркость"],
       ["picture", "image", "screen", "display", "brightness"], ["bild", "bildschirm", "anzeige", "helligkeit"],
       ["av.outputs", "av.scale", "av.screenOff", "av.dim", "av.dimLevel", "input.power", "av.tvRemote", "av.tvInput"])
_topic("network", ["сеть", "интернет", "подключение", "соединение"], ["network", "internet", "connection"],
       ["netzwerk", "internet", "verbindung"],
       ["network.wifi", "network.bt", "network.vpn", "network.vpnex", "status.net", "storage.shares"])
_topic("storage", ["память", "место на диске", "хранение", "копии", "накопители"], ["storage", "disk space", "drives"],
       ["speicher", "speicherplatz"],
       ["storage.raid", "storage.backup", "storage.stores", "storage.shares", "storage.files"])
_topic("look", ["внешний вид", "оформление", "дизайн", "интерфейс", "персонализация"],
       ["appearance", "look", "design", "interface", "personalization"], ["aussehen", "darstellung", "design", "oberfläche"],
       ["home.theme", "home.bg", "home.layout", "av.scale", "home.hints", "home.status"])
_topic("time", ["время", "часы", "дата"], ["time", "clock", "date"], ["zeit", "uhr", "datum"],
       ["system.time", "system.tz", "system.ntp", "system.h24", "home.sec"])
_topic("keys", ["кнопки", "пульт", "клавиатура", "управление", "мышь"],
       ["buttons", "remote", "keyboard", "controls", "mouse"], ["tasten", "fernbedienung", "tastatur", "bedienung", "maus"],
       ["input.keys", "input.keyTest", "input.oskLang", "input.hwkb", "input.repeat", "input.airmouse", "input.pwrKey"])
_topic("voice", ["голос", "микрофон", "распознавание речи"], ["voice", "microphone", "speech"],
       ["stimme", "mikrofon", "spracherkennung"], ["input.mic", "input.voice", "input.voiceModel"])
_topic("security", ["безопасность", "защита данных", "приватность"], ["security", "privacy"], ["sicherheit", "datenschutz"],
       ["storage.backup", "network.vpn", "storage.shares"])


def searchable() -> list[dict]:
    """Для поиска по настройкам в окне «Настройки»: всё, что лежит в разделах, вместе с синонимами на всех языках."""
    return [dict(public(i), words=[w for words in it["words"].values() for w in words])
            for i, it in ITEMS.items() if it["tab"]]


def public(id_: str) -> dict:
    """Что нужно экрану: без синонимов."""
    it = ITEMS[id_]
    out = {k: it[k] for k in ("id", "tab", "section", "title", "kind", "key", "go") if it.get(k) is not None}
    if it.get("values"):
        out["values"] = [[v, label] for v, label in it["values"]]
    out["path"] = [TABS[it["tab"]]] + ([it["section"]] if it["section"] != it["title"] else []) if it["tab"] else []
    return out
