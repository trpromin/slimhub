/* Заводские настройки лаунчера. Отсюда же берётся «Сбросить ярлыки к заводским».
   Сохранённые настройки пользователя лежат в ~/.config/slimhub/settings.json и перекрывают эти значения. */
window.SLIMHUB_DEFAULTS = {
  // Главный экран
  layout: 'carousel',      // carousel | list | grid
  loop: true,              // бесконечная прокрутка (карусель и список)
  showSub: true,           // подписи у ярлыков
  tileBorder: false,       // рамка у ярлыков
  showHints: true,         // подсказки навигации внизу слева
  showStatus: true,        // строка состояния внизу справа
  showPower: false,        // кнопка питания в правом верхнем углу
  showAddTile: true,       // плитка «Добавить ярлык»

  // Оформление
  theme: 'red',            // red | teal | blue
  bg: 'cinema',            // cinema | wave | hex | dark | black | file:<имя файла>
  bgDim: 50,               // приглушение заставки, %

  // Затемнение и сон
  dimAfter: 300,           // секунд простоя до затемнения, 0 = никогда
  dimLevel: 75,            // сила затемнения, %
  screenOff: 1800,         // секунд до выключения экрана (DPMS), 0 = никогда
  clockOnDim: true,        // часы поверх затемнения

  // Погода и время
  city: 'Берлин',
  units: 'C',              // C | F
  h24: true,
  blink: true,
  showSec: false,

  // Ярлыки. kind: app (программа) | url (веб-адрес)
  // app: target — команда запуска, ws — рабочий стол sway.
  // url: target — адрес, mode — tab (вкладка Firefox) | app (отдельное окно без панелей).
  // icon: film | globe | photo | apps | server | link | term
  tiles: [
    { id: 'jf', name: 'Кинотеатр', sub: 'Jellyfin Desktop', kind: 'app', icon: 'film', ws: 3, visible: true, target: 'flatpak run org.jellyfin.JellyfinDesktop' },
    { id: 'ff', name: 'Браузер', sub: 'Firefox', kind: 'app', icon: 'globe', ws: 2, visible: true, target: 'firefox' },
    { id: 'im', name: 'Фото', sub: 'Immich', kind: 'url', mode: 'tab', icon: 'photo', ws: 2, visible: true, target: 'http://localhost:2283' },
    { id: 'rt', name: 'Приложения', sub: 'Runtipi', kind: 'url', mode: 'tab', icon: 'apps', ws: 2, visible: true, target: 'http://localhost' },
    { id: 'ck', name: 'Сервер', sub: 'Cockpit', kind: 'url', mode: 'tab', icon: 'server', ws: 2, visible: true, target: 'https://localhost:9090' },
    { id: 'jw', name: 'Медиатека', sub: 'Jellyfin, админка', kind: 'url', mode: 'tab', icon: 'link', ws: 2, visible: true, target: 'http://localhost:8096' }
  ]
};
