/* Тексты «ТВ»: ключ — русский текст, словари en и de. Язык — как у лаунчера (TV_BOOT.language).
 * Полноту словарей проверяет tests/test_tv.py. Названия стран и сообщения плеера приходят из Python уже на нужном языке.
 */
(function () {
  'use strict';
  const boot = window.TV_BOOT || {};
  const lang = ['ru', 'en', 'de'].includes(boot.language) ? boot.language
    : (['ru', 'en', 'de'].includes((navigator.language || '').slice(0, 2)) ? navigator.language.slice(0, 2) : 'ru');
  document.documentElement.lang = lang;

  const D = {
    en: {
      'ТВ': 'TV', 'Все каналы': 'All channels', 'Избранное': 'Favourites', 'Название канала': 'Channel name', 'Голосовой поиск': 'Voice search',
      'Страна: {x}': 'Country: {x}', 'Настройки': 'Settings', 'Все': 'All', 'Общие': 'General', 'Новости': 'News', 'Познавательные': 'Knowledge',
      'Детские': 'Kids', 'Спорт': 'Sport', 'Музыка': 'Music', 'Потоков: {n}': 'Streams: {n}', 'Нет потоков': 'No streams',
      'Смотреть': 'Watch', 'OK·удерж.': 'Hold OK', 'Потоки': 'Streams', '1–9': '1–9', 'Канал': 'Channel', '1–9·удерж.': 'Hold 1–9',
      'В избранное': 'Favourite', 'Панель': 'Top bar', 'Главный экран': 'Home screen', 'Найдено каналов: {n}': 'Channels found: {n}',
      'Предыдущая страница': 'Previous page', 'Следующая страница': 'Next page',
      'В избранном пусто': 'No favourites yet', 'Выберите канал и удерживайте цифру 1–9.': 'Select a channel and hold a digit 1–9.',
      'Ничего не найдено': 'Nothing found', 'Выберите другую категорию или измените запрос.': 'Choose another category or change the search.',
      'Не удалось загрузить список каналов': 'Could not load the channel list', 'Проверьте интернет и VPN.': 'Check the internet connection and VPN.', 'Повторить': 'Try again',
      'Цифра {d} не назначена': 'Digit {d} is not assigned', 'Отмена': 'Cancel', 'Закрыть': 'Close', 'Выберите поток': 'Choose a stream',
      'не отвечал': 'did not respond', 'с ограничением по стране': 'country restricted', 'не круглосуточно': 'not 24/7', 'из своей ссылки': 'from your link', 'поток': 'stream',
      'Страна': 'Country', 'Списки iptv-org': 'iptv-org lists', 'Настройки ТВ': 'TV settings', 'Страна выбирается кнопкой вверху': 'The country is chosen with the button at the top',
      'Автовыбор': 'Auto select', 'потока: включён': 'stream: on', 'потока: выключен': 'stream: off', 'Обновить списки': 'Update lists', 'скачать заново': 'download again',
      'Своя ссылка': 'Own link', 'm3u: задана': 'm3u: set', 'm3u: не задана': 'm3u: not set', 'Списки обновлены': 'Lists updated',
      'Своя ссылка на список': 'Your own list link', 'Адрес списка m3u или m3u8. Каналы будут автоматически распределены по странам.': 'Address of an m3u or m3u8 list. Channels are sorted by country automatically.',
      'Сохранить': 'Save', 'Удалить ссылку': 'Remove link', 'Нужен адрес http(s), который заканчивается на .m3u или .m3u8': 'An http(s) address ending in .m3u or .m3u8 is required',
      'Ссылка сохранена': 'Link saved', 'Ссылка удалена': 'Link removed', 'Ввести адрес': 'Enter address', 'Назад': 'Back', 'нажать': 'press', 'выбор': 'select',
      'Загрузка…': 'Loading…', 'Идёт просмотр': 'Now playing', 'Поток не отвечает': 'The stream does not respond', 'Выберите другой поток из списка.': 'Choose another stream from the list.',
      'смотреть': 'watch', 'потоки': 'streams', 'канал': 'channel', 'в избранное': 'favourite', 'панель': 'top bar', 'главная': 'home', 'Каналы: {n}': 'Channels: {n}', 'к каналам': 'to channels', 'ввести адрес': 'enter address', 'назад': 'back',
      'Выбрать поток': 'Choose stream', 'К каналам': 'To channels', 'Поток {i} из {n}': 'Stream {i} of {n}', 'Что-то пошло не так.': 'Something went wrong.'
    },
    de: {
      'ТВ': 'TV', 'Все каналы': 'Alle Sender', 'Избранное': 'Favoriten', 'Название канала': 'Sendername', 'Голосовой поиск': 'Sprachsuche',
      'Страна: {x}': 'Land: {x}', 'Настройки': 'Einstellungen', 'Все': 'Alle', 'Общие': 'Allgemein', 'Новости': 'Nachrichten', 'Познавательные': 'Wissen',
      'Детские': 'Kinder', 'Спорт': 'Sport', 'Музыка': 'Musik', 'Потоков: {n}': 'Streams: {n}', 'Нет потоков': 'Keine Streams',
      'Смотреть': 'Ansehen', 'OK·удерж.': 'OK halten', 'Потоки': 'Streams', '1–9': '1–9', 'Канал': 'Sender', '1–9·удерж.': '1–9 halten',
      'В избранное': 'Favorit', 'Панель': 'Leiste', 'Главный экран': 'Startbildschirm', 'Найдено каналов: {n}': 'Sender gefunden: {n}',
      'Предыдущая страница': 'Vorherige Seite', 'Следующая страница': 'Nächste Seite',
      'В избранном пусто': 'Noch keine Favoriten', 'Выберите канал и удерживайте цифру 1–9.': 'Sender wählen und eine Ziffer 1–9 halten.',
      'Ничего не найдено': 'Nichts gefunden', 'Выберите другую категорию или измените запрос.': 'Andere Kategorie wählen oder Suche ändern.',
      'Не удалось загрузить список каналов': 'Senderliste konnte nicht geladen werden', 'Проверьте интернет и VPN.': 'Internetverbindung und VPN prüfen.', 'Повторить': 'Erneut versuchen',
      'Цифра {d} не назначена': 'Ziffer {d} ist nicht belegt', 'Отмена': 'Abbrechen', 'Закрыть': 'Schließen', 'Выберите поток': 'Stream wählen',
      'не отвечал': 'keine Antwort', 'с ограничением по стране': 'ländergesperrt', 'не круглосуточно': 'nicht rund um die Uhr', 'из своей ссылки': 'aus eigenem Link', 'поток': 'Stream',
      'Страна': 'Land', 'Списки iptv-org': 'iptv-org-Listen', 'Настройки ТВ': 'TV-Einstellungen', 'Страна выбирается кнопкой вверху': 'Das Land wird oben gewählt',
      'Автовыбор': 'Automatik', 'потока: включён': 'Stream: ein', 'потока: выключен': 'Stream: aus', 'Обновить списки': 'Listen laden', 'скачать заново': 'neu herunterladen',
      'Своя ссылка': 'Eigener Link', 'm3u: задана': 'm3u: gesetzt', 'm3u: не задана': 'm3u: nicht gesetzt', 'Списки обновлены': 'Listen aktualisiert',
      'Своя ссылка на список': 'Eigener Listen-Link', 'Адрес списка m3u или m3u8. Каналы будут автоматически распределены по странам.': 'Adresse einer m3u- oder m3u8-Liste. Die Sender werden automatisch nach Ländern sortiert.',
      'Сохранить': 'Speichern', 'Удалить ссылку': 'Link entfernen', 'Нужен адрес http(s), который заканчивается на .m3u или .m3u8': 'Benötigt wird eine http(s)-Adresse, die auf .m3u oder .m3u8 endet',
      'Ссылка сохранена': 'Link gespeichert', 'Ссылка удалена': 'Link entfernt', 'Ввести адрес': 'Adresse eingeben', 'Назад': 'Zurück', 'нажать': 'drücken', 'выбор': 'Auswahl',
      'Загрузка…': 'Wird geladen…', 'Идёт просмотр': 'Läuft', 'Поток не отвечает': 'Der Stream antwortet nicht', 'Выберите другой поток из списка.': 'Einen anderen Stream aus der Liste wählen.',
      'смотреть': 'ansehen', 'потоки': 'Streams', 'канал': 'Sender', 'в избранное': 'Favorit', 'панель': 'Leiste', 'главная': 'Start', 'Каналы: {n}': 'Sender: {n}', 'к каналам': 'zu den Sendern', 'ввести адрес': 'Adresse eingeben', 'назад': 'zurück',
      'Выбрать поток': 'Stream wählen', 'К каналам': 'Zu den Sendern', 'Поток {i} из {n}': 'Stream {i} von {n}', 'Что-то пошло не так.': 'Etwas ist schiefgelaufen.'
    }
  };
  function T(key, vars) {
    let s = (lang !== 'ru' && D[lang][key]) || key;
    for (const k of Object.keys(vars || {})) s = s.split('{' + k + '}').join(vars[k]);
    return s;
  }
  window.TvI18n = { T, lang, D };
})();
