/* Заводские настройки лаунчера.
   Сохранённые настройки пользователя лежат в ~/.config/slimhub/settings.json и перекрывают эти значения. */
window.SLIMHUB_DEFAULTS = {
  // Язык интерфейса: '' — из config.json / системы (SLIMHUB_LANG, LANG), иначе en | ru | de
  language: '',

  // Главный экран
  layout: 'carousel',      // carousel | list | grid
  loop: true,              // бесконечная прокрутка (карусель и список)
  showSub: true,           // подписи у ярлыков
  tileBorder: false,       // рамка у ярлыков
  showHints: true,         // подсказки навигации внизу слева
  showStatus: true,        // строка состояния внизу справа
  showPower: false,        // кнопка питания в правом верхнем углу
  pointerOff: [],          // идентификаторы указателей (аэромышь, мышь), которые отключены в системе
  navTop: true,            // верхние кнопки (настройки, питание) достижимы стрелкой ↑ с пульта
  showAddTile: true,       // плитка «Добавить ярлык»

  // Управление (Настройки → Пульт и ввод): две кнопки у каждого действия — пульт и клавиатура (keys.js)
  keys: window.SlimKeys.defaults(),
  powerKey: 'menu',        // кнопка питания: menu (меню питания) | off (выключение с подтверждением) | none (ничего) |
                           // devices (переключить только устройства из powerDevs)
  powerDevs: [],
  keyRepeat: true,         // повтор при удержании стрелки

  // HDMI-CEC: кто кем управляет (служба slimhub-cec получает эти ключи через cecprefs.py)
  cecRemote: true,         // пульт телевизора управляет сервером
  cecControl: true,        // сервер управляет телевизором и ресивером
  cecPower: 'none',        // кнопка питания на пульте ТВ: none (ничего) | menu (меню питания)
  cecInput: true,          // переключать ТВ на сервер при подключении и включении
  keyRepeatDelay: 500,     // мс до начала повтора
  keyRepeatRate: 150,      // мс между повторами

  // Оформление
  theme: 'red',            // red | teal | blue
  bg: 'lines',             // lines | cinema | wave | hex | dark | black | file:<имя файла>
  bgDim: 50,               // приглушение заставки, %
  scaleMode: 'adaptive',   // adaptive (по пропорциям экрана) | fit (1280×720 с полями) | fill (1280×720 с обрезкой)

  // Экранная клавиатура (slimhub-osk) в полях ввода всех программ: auto (пока не печатают на физической
  // клавиатуре) | always | off. Служба читает этот ключ из settings.json сама.
  osk: 'auto',

  // Затемнение и сон
  dimAfter: 300,           // секунд простоя до затемнения, 0 = никогда
  dimLevel: 75,            // сила затемнения, %
  screenOff: 1800,         // секунд до выключения экрана (DPMS), 0 = никогда
  clockOnDim: true,        // часы поверх затемнения
  keepScreenMusic: false,  // пока играет музыка, экран не затемняется и не выключается

  // Выходы (Настройки → Изображение и звук). Какие выходы показывают картинку, хранит ~/.config/slimhub/outputs.json (slimhub/outputs).
  outKeepAwake: true,      // при простое гаснут только выходы с картинкой: выход-ресивер не теряет звук
  devPower: {},            // телевизор, монитор, ресивер: чем включать и выключать (devpower.py)
  setNames: {},            // какие настройки выбирали на какие слова на экране «похожее» (voice.js)
  outLongMenu: true,       // удержание «Выкл. звук» (650 мс) в любой программе — окно выбора выхода звука
  outCycle: null,          // id выходов в этом окне; null — все, где можно включить звук

  // Голосовой поиск (slimhub/voice): кнопка микрофона; ночное обновление модели, распознавания и поиска на YouTube
  voice: true,
  youtubeUpdate: true,
  ytQuality: 1080,         // качество видео YouTube по умолчанию: 1080 | 720 | 480 | 360 (slimhub/cinema/providers/youtube.py)

  // Улучшение быстродействия (Настройки → Система → Быстродействие), slimhub/preload.py:
  // off | low (прогрев без окон) | medium (+ 3 последних приложения в скрытых окнах) | high (+ 5) | max (все ярлыки)
  preload: 'low',

  // Энергопотребление (Настройки → Состояние): цена за 1 кВт·ч и валюта для подсчёта стоимости
  energyPrice: 0.35,
  energyCurrency: '€',
  // VPN без входа: «Не напоминать» убирает пункт из «Требует внимания».
  vpnNoRemind: false,

  // AdGuard VPN: выбранное место {iso, city, country, connect} или null — «как в прошлый раз»
  vpnLoc: null,
  // Избранные места VPN [{iso, city, country, connect, label}]: в окне «Страна VPN» сверху и в быстром меню
  // (долгое «Меню» в киоске и плеере, slimhub/vpnpick.py). label — название на языке интерфейса для окна вне лаунчера.
  vpnFav: [],

  // Голосовой помощник: как пользователь называет выходы и устройства Bluetooth. Запоминается при выборе из списка
  // («звук на ресивер» → HDMI 2), удаляется в Настройки → Изображение и звук. {слово: {id, label}} и {слово: {mac, name}}
  outNames: {},
  btNames: {},

  // Язык и регион
  // Раскладки экранной клавиатуры (ru | en | de), по кнопке языка на клавиатуре; служба slimhub-osk читает ключ сама.
  kbLayouts: ['en'],
  city: 'Берлин',
  units: 'C',              // C | F
  h24: true,
  blink: true,
  showSec: false,

  // Ярлыки. kind: app (программа) | url (веб-адрес)
  // app: target — команда запуска, ws — рабочий стол sway.
  // url: target — адрес, mode — app (киоск: своё окно без панелей на своём столе) | tab (вкладка Firefox на столе 2).
  // icon: значок из набора лаунчера (icons.js → tileChoices): film, tv, music, photo, book, globe, download, …
  // Ярлыки приложений Runtipi (Jellyfin, Immich и любые другие) добавляются сами при установке приложения
  // и исчезают при удалении: id 'rt:<приложение>:<магазин>', поле rt. Здесь их нет.
  // Примеры (поле ph — id приложения в магазине Runtipi): заполняют главный экран, пока приложений мало.
  // Открывают страницу приложения в магазине Runtipi. Установленное приложение (или любой добавленный ярлык)
  // занимает место примера: своего, иначе первого. Скрытый пример остаётся в списке (удалять ярлыки в интерфейсе нельзя).
  tiles: [
    // «Фильмотека» (slimhub/cinema): ТВ-оболочка для Jellyfin с плеером mpv, вход через Quick Connect
    { id: 'jf', name: 'Кинотеатр', sub: 'Jellyfin', kind: 'app', icon: 'film', ws: 3, visible: true, target: 'slimhub-cinema' },
    // «Фотографии» (slimhub/photos): ТВ-оболочка для Immich, вход по QR-коду с телефона
    { id: 'pf', name: 'Фотографии', sub: 'Immich', kind: 'app', icon: 'photo', ws: 4, visible: true, target: 'slimhub-photos' },
    // «Музыка» (slimhub/music): ТВ-оболочка для музыкального сервиса, вход по коду с телефона
    { id: 'mu', name: 'Музыка', sub: 'Яндекс Музыка', kind: 'app', icon: 'music', ws: 11, visible: true, target: 'slimhub-music' },
    // «SlimTube» (web/voice.js, режим tube): YouTube в самом лаунчере — недавние видео и поиск; своего окна и стола нет
    { id: 'yt', name: 'SlimTube', sub: 'YouTube', kind: 'app', icon: 'play', ws: 1, visible: true, target: 'slimtube' },
    // «ТВ» (slimhub/tv): эфирные телеканалы из списков iptv-org и своей ссылки
    { id: 'tv', name: 'ТВ', sub: 'Телеканалы', kind: 'app', icon: 'tv', ws: 12, visible: true, target: 'slimhub-tv' },
    { id: 'ph-jellyfin', ph: 'jellyfin', name: 'Медиасервер', sub: 'Jellyfin Server', kind: 'url', mode: 'app', icon: 'mediaserver', ws: 7, visible: true, target: 'http://localhost/app-store/migrated/jellyfin' },
    { id: 'ph-immich', ph: 'immich', name: 'Фото и видео', sub: 'Immich', kind: 'url', mode: 'app', icon: 'photo', ws: 8, visible: true, target: 'http://localhost/app-store/migrated/immich' },
    { id: 'ph-navidrome', ph: 'navidrome', name: 'Музыка', sub: 'Navidrome', kind: 'url', mode: 'app', icon: 'music', ws: 9, visible: true, target: 'http://localhost/app-store/migrated/navidrome' },
    { id: 'ph-adguard', ph: 'adguard', name: 'Защита сети', sub: 'AdGuard Home', kind: 'url', mode: 'app', icon: 'shield', ws: 10, visible: true, target: 'http://localhost/app-store/migrated/adguard' },
    { id: 'ff', name: 'Браузер', sub: 'Firefox', kind: 'app', icon: 'globe', ws: 2, visible: true, target: 'firefox' },
    { id: 'rt', name: 'Приложения', sub: 'Runtipi', kind: 'url', mode: 'app', icon: 'apps', ws: 5, visible: true, target: 'http://localhost' },
    { id: 'ck', name: 'Сервер', sub: 'Cockpit', kind: 'url', mode: 'app', icon: 'server', ws: 6, visible: true, target: 'https://localhost:9090' }
  ],
  // Ярлыки приложений Runtipi, удалённые пользователем: не добавлять снова, пока приложение установлено.
  rtHidden: [],
  // Примеры уже добавлены (служебное: прежним установкам они добавляются один раз при обновлении).
  phSeeded: true,
  // Ярлык «Фотографии» добавлен в этой версии: прежним установкам он добавляется один раз (после «Кинотеатра»).
  pfSeeded: true,
  // Ярлык «Музыка» — то же (после «Фотографий»).
  muSeeded: true,
  // Пример AdGuard Home добавлен позже: прежним установкам — один раз.
  agSeeded: true,
  // Ярлык «SlimTube» добавлен позже: прежним установкам — один раз (после «Фотографий»).
  ytSeeded: true,
  // Ярлык «ТВ» — то же (после «SlimTube»).
  tvSeeded: true
};
