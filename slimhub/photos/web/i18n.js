/* Тексты «Фотографий»: ключ — русский текст, словари en и de. Язык — как у лаунчера (PHOTOS_BOOT.language).
 * T('текст {x}', {x: 1}) → перевод с подстановкой. Даты форматирует Intl на языке интерфейса.
 */
(function () {
  'use strict';
  const boot = window.PHOTOS_BOOT || {};
  const lang = ['ru', 'en', 'de'].includes(boot.language) ? boot.language
    : (['ru', 'en', 'de'].includes((navigator.language || '').slice(0, 2)) ? navigator.language.slice(0, 2) : 'ru');
  document.documentElement.lang = lang;

  const D = {
    en: {
      'Готово': 'Done',
      'Альбом или год': 'Album or year',
      'Голосовой поиск': 'Voice search',
      'Ничего не найдено. Попробуйте название альбома или год.': 'Nothing found. Try an album name or a year.',
      'Вход не выполнен': 'Sign-in failed',
      'Фотографии': 'Photos', 'Все фото': 'All photos', 'Альбомы': 'Albums', 'Настройки': 'Settings', 'фото': 'photos', 'альбомов': 'albums',
      'Отмена': 'Cancel', 'Музыка поверх фото': 'Music over photos', 'кнопки управляют музыкой': 'buttons control music', 'кнопки: слайдшоу и альбомы': 'buttons: slideshow, albums', 'Обновить библиотеку': 'Refresh library', 'загрузить списки заново': 'load the lists again',
      'Выход из профиля': 'Sign out', 'из Immich на этом ТВ': 'of Immich on this TV', 'Выйти': 'Sign out', 'выйти из Immich на этом ТВ?': 'sign out of Immich on this TV?', 'остаться в профиле': 'stay signed in', 'Профиль Immich': 'Immich profile',
      'Войдите с телефона': 'Sign in from your phone', 'Immich · сервер {s}': 'Immich · server {s}',
      'Наведите камеру телефона на QR-код.': 'Point your phone camera at the QR code.',
      'Введите логин и пароль Immich.': 'Enter your Immich email and password.', 'Закрыть': 'Close',
      'Ваш сервер Slimhub не сохраняет ваш пароль.': 'Your Slimhub server does not store your password.',
      'Жду подтверждения на телефоне': 'Waiting for confirmation on the phone', 'Вход выполнен': 'Signed in',
      'Ссылка устарела. Нажмите «Новый код».': 'The link has expired. Press “New code”.', 'Новый код': 'New code',
      'Immich не найден на этом сервере.': 'Immich was not found on this server.',
      'Сервер не отвечает. Проверьте, что Immich запущен.': 'The server does not respond. Check that Immich is running.',
      'Порты 8420–8424 заняты другими программами.': 'Ports 8420–8424 are used by other programs.',
      'Сеанс истёк, войдите снова.': 'Session expired, please sign in again.', 'Не удалось загрузить фото.': 'Could not load photos.',
      'Что-то пошло не так.': 'Something went wrong.', 'Библиотека обновлена': 'Library refreshed',
      'Фотографий пока нет': 'No photos yet', 'Загрузите снимки в Immich с телефона, и они появятся здесь.': 'Upload pictures to Immich from your phone and they will appear here.',
      'Альбомов пока нет': 'No albums yet', 'В альбоме пусто': 'This album is empty', 'Таких снимков нет': 'No such photos', 'Скажите иначе или откройте «Все фото».': 'Try saying it differently or open “All photos”.', 'Снимков: {n}': 'Photos: {n}', 'Фото': 'Photos', 'Создайте альбом в Immich.': 'Create an album in Immich.',
      'главная': 'home', 'выбор': 'select', 'по годам': 'by year', 'открыть': 'open', 'открыть альбом': 'open album', 'вверх списка': 'to the top', 'назад': 'back', 'шестерёнка': 'gear',
      'Слайдшоу': 'Slideshow', 'Остановить': 'Stop', 'Время кадра': 'Frame time', '{n} с': '{n} s', 'Отдалить': 'Zoom out', 'Приблизить': 'Zoom in',
      'Сведения': 'Details', 'Масштаб {n}%': 'Zoom {n}%', 'Закрыть меню': 'Close menu', 'Меню': 'Menu', 'Файл': 'File', 'Дата': 'Date',
      'Размер': 'Size', 'Разрешение': 'Resolution', 'МБ': 'MB', 'Конец альбома': 'End of album', 'Конец библиотеки': 'End of library',
      'Последнее фото': 'Last photo', '{n} фото · показ начнётся сначала': '{n} photos · the show restarts from the beginning', '{n} фото · дальше — сначала': '{n} photos · next goes back to the start',
      'листать': 'browse', 'Сначала старые': 'Oldest first', 'Сначала новые': 'Newest first', 'масштаб': 'zoom', 'скрыть фото': 'hide photo', 'выход': 'exit', 'OK·удерж.': 'OK·hold', 'приблизить': 'zoom in', 'отдалить': 'zoom out', 'панель': 'controls', 'нажать': 'press', 'скрыть панель': 'hide controls', 'скрыть': 'hide', 'Альбом: «{n}» · {i} из {m}': 'Album: “{n}” · {i} of {m}', 'Других альбомов нет': 'No other albums', 'Перемотка листает альбомы: откройте снимок из альбома': 'Rewind and forward switch albums: open a photo from an album', 'другой альбом': 'other album', 'Скрыт': 'Hidden', 'удержать — скрыть из «Все фото»': 'hold — hide from “All photos”', 'Альбом «{n}» скрыт из «Все фото»': 'Album “{n}” is hidden from “All photos”', 'Альбом «{n}» снова виден в «Все фото»': 'Album “{n}” is shown in “All photos” again', 'Скрыть фото': 'Hide photo', 'удержать — скрыть/вернуть': 'hold — hide/restore', 'Вернуть': 'Restore', 'Фото скрыто, запрошено удаление': 'Photo hidden, deletion requested', 'Фото скрыто, комментарий не добавлен': 'Photo hidden, comment not added', 'Фото скрыто (вне альбома, без комментария)': 'Photo hidden (not in an album, no comment)', 'Фото снова видно в «Все фото»': 'Photo is shown in “All photos” again', 'Назад': 'Back', 'Вперёд': 'Forward', '{n} / {m}': '{n} / {m}'
    },
    de: {
      'Готово': 'Fertig',
      'Альбом или год': 'Album oder Jahr',
      'Голосовой поиск': 'Sprachsuche',
      'Ничего не найдено. Попробуйте название альбома или год.': 'Nichts gefunden. Versuchen Sie einen Albumnamen oder ein Jahr.',
      'Вход не выполнен': 'Anmeldung fehlgeschlagen',
      'Фотографии': 'Fotos', 'Все фото': 'Alle Fotos', 'Альбомы': 'Alben', 'Настройки': 'Einstellungen', 'фото': 'Fotos', 'альбомов': 'Alben',
      'Отмена': 'Abbrechen', 'Музыка поверх фото': 'Musik über Fotos', 'кнопки управляют музыкой': 'Tasten steuern die Musik', 'кнопки: слайдшоу и альбомы': 'Tasten: Diashow, Alben', 'Обновить библиотеку': 'Bibliothek aktualisieren', 'загрузить списки заново': 'Listen neu laden',
      'Выход из профиля': 'Abmelden', 'из Immich на этом ТВ': 'von Immich auf diesem TV', 'Выйти': 'Abmelden', 'выйти из Immich на этом ТВ?': 'Auf diesem TV von Immich abmelden?', 'остаться в профиле': 'angemeldet bleiben', 'Профиль Immich': 'Immich-Profil',
      'Войдите с телефона': 'Mit dem Handy anmelden', 'Immich · сервер {s}': 'Immich · Server {s}',
      'Наведите камеру телефона на QR-код.': 'Richten Sie die Handykamera auf den QR-Code.',
      'Введите логин и пароль Immich.': 'Geben Sie E-Mail und Passwort von Immich ein.', 'Закрыть': 'Schließen',
      'Ваш сервер Slimhub не сохраняет ваш пароль.': 'Ihr Slimhub-Server speichert Ihr Passwort nicht.',
      'Жду подтверждения на телефоне': 'Warte auf Bestätigung am Handy', 'Вход выполнен': 'Angemeldet',
      'Ссылка устарела. Нажмите «Новый код».': 'Der Link ist abgelaufen. Drücken Sie „Neuer Code“.', 'Новый код': 'Neuer Code',
      'Immich не найден на этом сервере.': 'Immich wurde auf diesem Server nicht gefunden.',
      'Сервер не отвечает. Проверьте, что Immich запущен.': 'Der Server antwortet nicht. Prüfen Sie, ob Immich läuft.',
      'Порты 8420–8424 заняты другими программами.': 'Die Ports 8420–8424 werden von anderen Programmen benutzt.',
      'Сеанс истёк, войдите снова.': 'Sitzung abgelaufen, bitte erneut anmelden.', 'Не удалось загрузить фото.': 'Fotos konnten nicht geladen werden.',
      'Что-то пошло не так.': 'Etwas ist schiefgelaufen.', 'Библиотека обновлена': 'Bibliothek aktualisiert',
      'Фотографий пока нет': 'Noch keine Fotos', 'Загрузите снимки в Immich с телефона, и они появятся здесь.': 'Laden Sie Bilder per Handy in Immich hoch, sie erscheinen hier.',
      'Альбомов пока нет': 'Noch keine Alben', 'В альбоме пусто': 'Dieses Album ist leer', 'Таких снимков нет': 'Keine solchen Fotos', 'Скажите иначе или откройте «Все фото».': 'Sagen Sie es anders oder öffnen Sie „Alle Fotos“.', 'Снимков: {n}': 'Fotos: {n}', 'Фото': 'Fotos', 'Создайте альбом в Immich.': 'Erstellen Sie ein Album in Immich.',
      'главная': 'Start', 'выбор': 'wählen', 'по годам': 'nach Jahr', 'открыть': 'öffnen', 'открыть альбом': 'Album öffnen', 'вверх списка': 'nach oben', 'назад': 'zurück', 'шестерёнка': 'Zahnrad',
      'Слайдшоу': 'Diashow', 'Остановить': 'Stopp', 'Время кадра': 'Bilddauer', '{n} с': '{n} s', 'Отдалить': 'Verkleinern', 'Приблизить': 'Vergrößern',
      'Сведения': 'Details', 'Масштаб {n}%': 'Zoom {n} %', 'Закрыть меню': 'Menü schließen', 'Меню': 'Menü', 'Файл': 'Datei', 'Дата': 'Datum',
      'Размер': 'Größe', 'Разрешение': 'Auflösung', 'МБ': 'MB', 'Конец альбома': 'Ende des Albums', 'Конец библиотеки': 'Ende der Bibliothek',
      'Последнее фото': 'Letztes Foto', '{n} фото · показ начнётся сначала': '{n} Fotos · die Show beginnt von vorn', '{n} фото · дальше — сначала': '{n} Fotos · weiter geht es von vorn',
      'листать': 'blättern', 'Сначала старые': 'Älteste zuerst', 'Сначала новые': 'Neueste zuerst', 'масштаб': 'Zoom', 'скрыть фото': 'Foto ausblenden', 'выход': 'Beenden', 'OK·удерж.': 'OK·halten', 'приблизить': 'vergrößern', 'отдалить': 'verkleinern', 'панель': 'Leiste', 'нажать': 'drücken', 'скрыть панель': 'Leiste ausblenden', 'скрыть': 'ausblenden', 'Альбом: «{n}» · {i} из {m}': 'Album: „{n}“ · {i} von {m}', 'Других альбомов нет': 'Keine weiteren Alben', 'Перемотка листает альбомы: откройте снимок из альбома': 'Vor- und Zurückspulen wechselt das Album: Foto aus einem Album öffnen', 'другой альбом': 'anderes Album', 'Скрыт': 'Ausgeblendet', 'удержать — скрыть из «Все фото»': 'halten — aus „Alle Fotos“ ausblenden', 'Альбом «{n}» скрыт из «Все фото»': 'Album „{n}“ ist in „Alle Fotos“ ausgeblendet', 'Альбом «{n}» снова виден в «Все фото»': 'Album „{n}“ ist wieder in „Alle Fotos“ sichtbar', 'Скрыть фото': 'Foto ausblenden', 'удержать — скрыть/вернуть': 'halten — aus-/einblenden', 'Вернуть': 'Wiederherstellen', 'Фото скрыто, запрошено удаление': 'Foto ausgeblendet, Löschung angefragt', 'Фото скрыто, комментарий не добавлен': 'Foto ausgeblendet, kein Kommentar', 'Фото скрыто (вне альбома, без комментария)': 'Foto ausgeblendet (kein Album, kein Kommentar)', 'Фото снова видно в «Все фото»': 'Foto ist wieder in „Alle Fotos“ sichtbar', 'Назад': 'Zurück', 'Вперёд': 'Weiter', '{n} / {m}': '{n} / {m}'
    }
  };

  function T(text, params) {
    let s = (D[lang] && D[lang][text]) || text;
    if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => (params[k] != null ? params[k] : m));
    return s;
  }
  const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
  // Даты хранятся как «местное время, записанное как UTC» (localDateTime Immich): читаем UTC-поля и показываем в UTC.
  const fmt = (o) => new Intl.DateTimeFormat(lang, Object.assign({ timeZone: 'UTC' }, o));
  const month = (y, m) => cap(fmt({ month: 'long' }).format(Date.UTC(y, m, 1)));
  const day = (y, m, d) => fmt({ day: 'numeric', month: 'long', year: 'numeric' }).format(Date.UTC(y, m, d)).replace(/\s*г\.$/, '');
  window.PhotosI18n = { T, lang, month, day };
})();
