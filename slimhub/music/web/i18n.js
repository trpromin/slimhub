/* Тексты «Музыки»: ключ — русский текст, словари en и de. Язык — как у лаунчера (MUSIC_BOOT.language).
 * T('текст {x}', {x: 1}) → перевод с подстановкой; plural(n, '{n} песня', '{n} песни', '{n} песен') → нужная форма.
 * Полноту словарей проверяет tests/test_music.py. Названия подборок приходят от сервиса уже на нужном языке.
 */
(function () {
  'use strict';
  const boot = window.MUSIC_BOOT || {};
  const lang = ['ru', 'en', 'de'].includes(boot.language) ? boot.language
    : (['ru', 'en', 'de'].includes((navigator.language || '').slice(0, 2)) ? navigator.language.slice(0, 2) : 'ru');
  document.documentElement.lang = lang;

  const D = {
    en: {
      'Сервисы': 'Services',
      'подключить или отключить': 'connect or disconnect',
      'Музыкальные сервисы': 'Music services',
      'Отключённый сервис исчезает из «Музыки», вход в него сохраняется.': 'A disconnected service disappears from Music, its sign-in is kept.',
      'Подключите сервис и войдите в него с телефона.': 'Connect a service and sign in from your phone.',
      'отключён': 'disconnected',
      '{n} профиль': '{n} profile',
      '{n} профиля': '{n} profiles',
      '{n} профилей': '{n} profiles',
      'Добавить профиль': 'Add profile',
      'Войти': 'Sign in',
      'включить или отключить': 'connect or disconnect',
      'Начать заново': 'Start over',
      'Время вышло. Нажмите «Начать заново».': 'Time is up. Press “Start over”.',
      'Правила {s} не разрешают управление голосом.': '{s} rules do not allow voice control.',
      'Слишком много запросов к музыкальному сервису. Попробуйте позже.': 'Too many requests to the music service. Try again later.',
      'Не удалось открыть страницу для телефона. Перезапустите «Музыку».': 'Could not open the page for the phone. Restart Music.',
      'Плеер Spotify ждёт входа: выберите «Slimhub» в списке устройств приложения Spotify и включите песню снова.': 'The Spotify player needs a sign-in: choose “Slimhub” in the device list of the Spotify app and play the song again.',
      'Плеер Spotify закрылся. Включите песню ещё раз.': 'The Spotify player has closed. Play the song again.',
      'Плеер Spotify устарел, а новую версию скачать не удалось. Проверьте интернет.': 'The Spotify player is outdated and the new version could not be downloaded. Check the internet connection.',
      'Далее': 'Up next',
      'Очередь пуста': 'The queue is empty',
      'список': 'list', 'избранное': 'favourite',
      'Моя волна': 'My wave',
      'закрыть': 'close',
      'Готово': 'Done',
      'Музыка': 'Music', 'Главная': 'Home', 'Избранное': 'Favourites', 'Песня, альбом, исполнитель': 'Song, album, artist', 'Голосовой поиск': 'Voice search', 'Песен по запросу «{q}» не нашлось': 'No songs found for “{q}”',
      'Очередь': 'Queue', 'Слушать': 'Play', 'Перемешать': 'Shuffle', 'Песни': 'Songs', 'Ещё песни': 'More songs',
      '{n} песня': '{n} song', '{n} песни': '{n} songs', '{n} песен': '{n} songs', '{h} ч {m} мин': '{h} h {m} min', '{m} мин': '{m} min', '{i} из {n}': '{i} of {n}',
      'Не удалось загрузить': 'Could not load', 'Повторить': 'Try again', 'Ничего не найдено': 'Nothing found', 'По запросу «{q}» ничего нет.': 'There is nothing for “{q}”.', 'Изменить запрос': 'Edit query', 'В избранном пока пусто': 'No favourites yet', 'Отмечайте песни сердечком — они появятся здесь.': 'Mark songs with a heart and they will appear here.', 'Проверьте запрос или попробуйте короче.': 'Check the spelling or try a shorter query.',
      'Здесь пока пусто.': 'Nothing here yet.', 'Что-то пошло не так.': 'Something went wrong.',
      'Музыкальный сервис не отвечает. Проверьте интернет и VPN.': 'The music service does not respond. Check the internet connection and VPN.',
      'Сеанс истёк, войдите снова.': 'Session expired, please sign in again.',
      'Сервис не дал доступ. Возможно, запись недоступна в вашей стране или без подписки.': 'The service denied access. The recording may be unavailable in your country or without a subscription.',
      'Не найдено: возможно, запись удалена из сервиса.': 'Not found: it may have been removed from the service.',
      'Модуль музыкального сервиса не установлен. Запустите install.sh ещё раз.': 'The music service module is not installed. Run install.sh again.',
      'Плеер mpv не установлен. Запустите install.sh ещё раз.': 'The mpv player is not installed. Run install.sh again.',
      'Запись не воспроизводится.': 'The recording cannot be played.', 'Музыкальный сервис ответил ошибкой. Попробуйте позже.': 'The music service returned an error. Try again later.',
      '«{t}»: без подписки доступен только отрывок.': '“{t}”: only a preview is available without a subscription.',
      'выбор': 'select', 'играть': 'play', 'открыть': 'open', 'нажать': 'press', 'OK·удерж.': 'OK·hold', 'меню песни': 'song menu', 'пауза': 'pause', 'песня назад и вперёд': 'previous and next song', 'назад': 'back', 'главная': 'home',
      'Предыдущая песня': 'Previous song', 'Следующая песня': 'Next song', 'Пауза': 'Pause', 'Играть': 'Play', 'Нравится': 'Like', 'Убрать из избранного': 'Remove from favourites',
      'Добавлено в избранное': 'Added to favourites', 'Убрано из избранного': 'Removed from favourites', 'К альбому': 'Go to album', 'Убрать': 'Remove', 'из избранного': 'from favourites', 'добавить в избранное': 'add to favourites',
      'Повтор': 'Repeat', 'Повтор: {v}': 'Repeat: {v}', 'Перемешивание: {v}': 'Shuffle: {v}', 'включено': 'on', 'выключено': 'off', 'выключен': 'off', 'весь список': 'whole list', 'одна песня': 'one song',
      'Настройки': 'Settings', 'Профиль': 'Profile', 'нужен вход': 'sign-in required', 'Добавить': 'Add', 'профиль по QR-коду': 'profile by QR code',
      'Обновить': 'Refresh', 'загрузить списки заново': 'load the lists again', 'Выйти': 'Sign out', 'Выйти из профиля «{n}»?': 'Sign out of “{n}”?', 'Избранное останется в музыкальном сервисе.': 'Your favourites stay in the music service.', 'Отмена': 'Cancel',
      'Вход выполнен': 'Signed in', 'Войдите с телефона': 'Sign in from your phone', 'Вход не выполнен': 'Sign-in failed',
      'Наведите камеру телефона на QR-код.': 'Point your phone camera at the QR code.', 'Введите код с экрана.': 'Enter the code shown on the screen.', 'Подтвердите вход в свою учётную запись.': 'Confirm the sign-in to your account.',
      'Пароль вводится только на странице музыкального сервиса. Slimhub хранит ключ доступа, выданный при входе.': 'The password is entered only on the music service page. Slimhub stores the access key issued at sign-in.',
      'Жду подтверждения на телефоне': 'Waiting for confirmation on the phone', 'Новый код': 'New code', 'Закрыть': 'Close', 'Код устарел. Нажмите «Новый код».': 'The code has expired. Press “New code”.'
    },
    de: {
      'Сервисы': 'Dienste',
      'подключить или отключить': 'verbinden oder trennen',
      'Музыкальные сервисы': 'Musikdienste',
      'Отключённый сервис исчезает из «Музыки», вход в него сохраняется.': 'Ein getrennter Dienst verschwindet aus „Musik“, die Anmeldung bleibt erhalten.',
      'Подключите сервис и войдите в него с телефона.': 'Verbinden Sie einen Dienst und melden Sie sich mit dem Handy an.',
      'отключён': 'getrennt',
      '{n} профиль': '{n} Profil',
      '{n} профиля': '{n} Profile',
      '{n} профилей': '{n} Profile',
      'Добавить профиль': 'Profil hinzufügen',
      'Войти': 'Anmelden',
      'включить или отключить': 'verbinden oder trennen',
      'Начать заново': 'Neu beginnen',
      'Время вышло. Нажмите «Начать заново».': 'Die Zeit ist abgelaufen. Drücken Sie „Neu beginnen“.',
      'Правила {s} не разрешают управление голосом.': 'Die Regeln von {s} erlauben keine Sprachsteuerung.',
      'Слишком много запросов к музыкальному сервису. Попробуйте позже.': 'Zu viele Anfragen an den Musikdienst. Versuchen Sie es später erneut.',
      'Не удалось открыть страницу для телефона. Перезапустите «Музыку».': 'Die Seite für das Handy konnte nicht geöffnet werden. Starten Sie „Musik“ neu.',
      'Плеер Spotify ждёт входа: выберите «Slimhub» в списке устройств приложения Spotify и включите песню снова.': 'Der Spotify-Player braucht eine Anmeldung: Wählen Sie „Slimhub“ in der Geräteliste der Spotify-App und spielen Sie den Titel erneut ab.',
      'Плеер Spotify закрылся. Включите песню ещё раз.': 'Der Spotify-Player wurde beendet. Spielen Sie den Titel erneut ab.',
      'Плеер Spotify устарел, а новую версию скачать не удалось. Проверьте интернет.': 'Der Spotify-Player ist veraltet und die neue Version ließ sich nicht laden. Prüfen Sie die Internetverbindung.',
      'Далее': 'Als Nächstes',
      'Очередь пуста': 'Die Warteschlange ist leer',
      'список': 'Liste', 'избранное': 'Favorit',
      'Моя волна': 'Meine Welle',
      'закрыть': 'schließen',
      'Готово': 'Fertig',
      'Музыка': 'Musik', 'Главная': 'Start', 'Избранное': 'Favoriten', 'Песня, альбом, исполнитель': 'Titel, Album, Künstler', 'Голосовой поиск': 'Sprachsuche', 'Песен по запросу «{q}» не нашлось': 'Keine Titel für „{q}“ gefunden',
      'Очередь': 'Warteschlange', 'Слушать': 'Abspielen', 'Перемешать': 'Zufällig', 'Песни': 'Titel', 'Ещё песни': 'Weitere Titel',
      '{n} песня': '{n} Titel', '{n} песни': '{n} Titel', '{n} песен': '{n} Titel', '{h} ч {m} мин': '{h} Std. {m} Min.', '{m} мин': '{m} Min.', '{i} из {n}': '{i} von {n}',
      'Не удалось загрузить': 'Laden fehlgeschlagen', 'Повторить': 'Erneut versuchen', 'Ничего не найдено': 'Nichts gefunden', 'По запросу «{q}» ничего нет.': 'Zu „{q}“ gibt es nichts.', 'Изменить запрос': 'Suche ändern', 'В избранном пока пусто': 'Noch keine Favoriten', 'Отмечайте песни сердечком — они появятся здесь.': 'Markieren Sie Titel mit dem Herz, dann erscheinen sie hier.', 'Проверьте запрос или попробуйте короче.': 'Prüfen Sie die Schreibweise oder suchen Sie kürzer.',
      'Здесь пока пусто.': 'Hier ist noch nichts.', 'Что-то пошло не так.': 'Etwas ist schiefgelaufen.',
      'Музыкальный сервис не отвечает. Проверьте интернет и VPN.': 'Der Musikdienst antwortet nicht. Prüfen Sie Internet und VPN.',
      'Сеанс истёк, войдите снова.': 'Sitzung abgelaufen, bitte erneut anmelden.',
      'Сервис не дал доступ. Возможно, запись недоступна в вашей стране или без подписки.': 'Der Dienst hat den Zugriff verweigert. Die Aufnahme ist evtl. in Ihrem Land oder ohne Abo nicht verfügbar.',
      'Не найдено: возможно, запись удалена из сервиса.': 'Nicht gefunden: evtl. wurde der Eintrag aus dem Dienst entfernt.',
      'Модуль музыкального сервиса не установлен. Запустите install.sh ещё раз.': 'Das Modul des Musikdienstes ist nicht installiert. Führen Sie install.sh erneut aus.',
      'Плеер mpv не установлен. Запустите install.sh ещё раз.': 'Der Player mpv ist nicht installiert. Führen Sie install.sh erneut aus.',
      'Запись не воспроизводится.': 'Die Aufnahme lässt sich nicht abspielen.', 'Музыкальный сервис ответил ошибкой. Попробуйте позже.': 'Der Musikdienst meldet einen Fehler. Versuchen Sie es später erneut.',
      '«{t}»: без подписки доступен только отрывок.': '„{t}“: ohne Abo ist nur ein Ausschnitt verfügbar.',
      'выбор': 'wählen', 'играть': 'abspielen', 'открыть': 'öffnen', 'нажать': 'drücken', 'OK·удерж.': 'OK·halten', 'меню песни': 'Titelmenü', 'пауза': 'Pause', 'песня назад и вперёд': 'voriger und nächster Titel', 'назад': 'zurück', 'главная': 'Start',
      'Предыдущая песня': 'Voriger Titel', 'Следующая песня': 'Nächster Titel', 'Пауза': 'Pause', 'Играть': 'Abspielen', 'Нравится': 'Gefällt mir', 'Убрать из избранного': 'Aus Favoriten entfernen',
      'Добавлено в избранное': 'Zu Favoriten hinzugefügt', 'Убрано из избранного': 'Aus Favoriten entfernt', 'К альбому': 'Zum Album', 'Убрать': 'Entfernen', 'из избранного': 'aus Favoriten', 'добавить в избранное': 'zu Favoriten hinzufügen',
      'Повтор': 'Wiederholen', 'Повтор: {v}': 'Wiederholen: {v}', 'Перемешивание: {v}': 'Zufallswiedergabe: {v}', 'включено': 'an', 'выключено': 'aus', 'выключен': 'aus', 'весь список': 'ganze Liste', 'одна песня': 'ein Titel',
      'Настройки': 'Einstellungen', 'Профиль': 'Profil', 'нужен вход': 'Anmeldung nötig', 'Добавить': 'Hinzufügen', 'профиль по QR-коду': 'Profil per QR-Code',
      'Обновить': 'Aktualisieren', 'загрузить списки заново': 'Listen neu laden', 'Выйти': 'Abmelden', 'Выйти из профиля «{n}»?': 'Vom Profil „{n}“ abmelden?', 'Избранное останется в музыкальном сервисе.': 'Ihre Favoriten bleiben im Musikdienst erhalten.', 'Отмена': 'Abbrechen',
      'Вход выполнен': 'Angemeldet', 'Войдите с телефона': 'Mit dem Handy anmelden', 'Вход не выполнен': 'Anmeldung fehlgeschlagen',
      'Наведите камеру телефона на QR-код.': 'Richten Sie die Handykamera auf den QR-Code.', 'Введите код с экрана.': 'Geben Sie den Code vom Bildschirm ein.', 'Подтвердите вход в свою учётную запись.': 'Bestätigen Sie die Anmeldung bei Ihrem Konto.',
      'Пароль вводится только на странице музыкального сервиса. Slimhub хранит ключ доступа, выданный при входе.': 'Das Passwort wird nur auf der Seite des Musikdienstes eingegeben. Slimhub speichert den bei der Anmeldung ausgestellten Zugriffsschlüssel.',
      'Жду подтверждения на телефоне': 'Warte auf Bestätigung am Handy', 'Новый код': 'Neuer Code', 'Закрыть': 'Schließen', 'Код устарел. Нажмите «Новый код».': 'Der Code ist abgelaufen. Drücken Sie „Neuer Code“.'
    }
  };

  function T(text, params) {
    let s = (D[lang] && D[lang][text]) || text;
    if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => (params[k] != null ? params[k] : m));
    return s;
  }
  const rules = new Intl.PluralRules(lang);
  const plural = (n, one, few, many) => T(rules.select(n) === 'one' ? one : lang === 'ru' && rules.select(n) === 'few' ? few : many, { n });
  window.MusicI18n = { T, lang, plural, dict: D };
})();
