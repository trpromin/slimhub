/* Тексты Фильмотеки: ключ — русский текст, словари en и de. Язык — как у лаунчера (CINEMA_BOOT.language).
 * T('текст {x}', {x: 1}) → перевод с подстановкой; plural(5, 'сезон') → «5 сезонов» / «5 seasons».
 */
(function () {
  'use strict';
  const boot = window.CINEMA_BOOT || {};
  const lang = ['ru', 'en', 'de'].includes(boot.language) ? boot.language
    : (['ru', 'en', 'de'].includes((navigator.language || '').slice(0, 2)) ? navigator.language.slice(0, 2) : 'ru');
  document.documentElement.lang = lang;

  const D = {
    en: {
      ',': '.', 'ГБ': 'GB', 'Мбит/с': 'Mbit/s', '{h} ч {m} мин': '{h} h {m} min', '{m} мин': '{m} min',
      'Кинотеатр': 'Cinema', 'Вход в Jellyfin': 'Sign in to Jellyfin',
      'Откройте Jellyfin на телефоне или компьютере и войдите.': 'Open Jellyfin on your phone or computer and sign in.',
      'Профиль': 'Profile', 'Введите код с экрана и подтвердите.': 'Enter the code from the screen and confirm.',
      'Сервер': 'Server', 'Код': 'Code', 'Ждём подтверждения…': 'Waiting for confirmation…',
      'Код больше не действует.': 'This code has expired.', 'Нажмите «Новый код».': 'Press “New code”.',
      'Quick Connect выключен на сервере.': 'Quick Connect is turned off on the server.',
      'Включите: Панель управления → Общие → «Разрешить быстрое подключение» (Quick Connect).': 'Turn it on: Dashboard → General → “Enable Quick Connect”.',
      'Jellyfin не найден на этом компьютере. Введите адрес сервера.': 'Jellyfin was not found on this computer. Enter the server address.',
      'Ищем сервер Jellyfin…': 'Looking for a Jellyfin server…', 'Получаем код…': 'Getting a code…',
      'Подключиться': 'Connect', 'Отмена': 'Cancel', 'Новый код': 'New code', 'Другой сервер': 'Other server',
      'Название, описание или актёр': 'Title, description or actor', 'Сезон {n}': 'Season {n}',
      'Загрузка…': 'Loading…', 'Нет связи с сервером': 'No connection to the server', 'Настройки': 'Settings', 'Обновить медиатеку': 'Refresh library', 'загрузить списки заново': 'reload the lists', 'Выход из профиля': 'Sign out of profile', 'Медиатека «{n}» обновлена': 'Library “{n}” updated', 'OK — повторить': 'OK — try again', 'Ничего не найдено по запросу «{q}».': 'Nothing found for “{q}”.',
      'Здесь пока пусто.': 'Nothing here yet.', 'В Jellyfin нет медиатек с фильмами, сериалами или коллекциями.': 'Jellyfin has no movie, TV show or collection libraries.',
      'выбрать': 'select', 'открыть': 'open', 'главная': 'home', 'к списку': 'to the list', 'меню серии': 'episode menu', 'меню': 'menu',
      'поиск и медиатеки': 'search and libraries', 'сбросить поиск': 'clear search', 'назад': 'back', 'в лаунчер': 'to the launcher', 'из': 'of',
      'актёр': 'actor', 'в описании': 'in description', 'Сезон {s} · Серия {e}': 'Season {s} · Episode {e}', 'Коллекция': 'Collection',
      'Просмотрено {p}% · осталось {r}': 'Watched {p}% · {r} left', 'Не просмотрено': 'Unwatched', 'Просмотрено': 'Watched', 'В ролях': 'Cast',
      'Выйти': 'Sign out', 'из Jellyfin на этом ТВ': 'of Jellyfin on this TV', 'Смотреть': 'Play', 'Сезоны и серии': 'Seasons and episodes',
      'S{s} E{e} · {n}': 'S{s} E{e} · {n}', 'всё просмотрено': 'all watched', 'Создатели': 'Creators', 'в ролях и создатели': 'cast and crew',
      'Продолжить': 'Resume', 'с {t}': 'from {t}', 'с начала': 'from the start', 'С начала': 'From start', 'О файле': 'File info',
      'Режиссёр': 'Director', 'Сценарий': 'Writer', 'Музыка': 'Music', 'Продюсер': 'Producer', 'Видео': 'Video', 'Аудио': 'Audio',
      'Субтитры': 'Subtitles', 'нет': 'none', 'Контейнер': 'Container', 'Размер': 'Size', 'Каналы': 'Channels', 'Битрейт': 'Bitrate',
      'Закрыть меню': 'Close menu', 'Меню': 'Menu', 'Закрыть': 'Close', 'Нет данных об актёрах.': 'No cast information.', 'Съёмочная группа': 'Crew',
      'Сервер не отвечает. Проверьте адрес и что Jellyfin запущен.': 'The server does not respond. Check the address and that Jellyfin is running.',
      'Неверный адрес сервера.': 'Invalid server address.', 'Сервер ответил ошибкой.': 'The server returned an error.',
      'Не найдено на сервере.': 'Not found on the server.', 'Сеанс истёк, войдите снова.': 'Session expired, please sign in again.',
      'Плеер mpv не установлен: sudo apt install mpv': 'The mpv player is not installed: sudo apt install mpv',
      'Плеер уже запущен.': 'The player is already running.', 'У этого элемента нет файла для воспроизведения.': 'This item has no playable file.',
      'Сервер не разрешил воспроизведение.': 'The server refused playback.', 'В демо-режиме воспроизведение недоступно.': 'Playback is not available in demo mode.',
      'Что-то пошло не так.': 'Something went wrong.', 'Не удалось воспроизвести.': 'Playback failed.'
    },
    de: {
      ',': ',', 'ГБ': 'GB', 'Мбит/с': 'Mbit/s', '{h} ч {m} мин': '{h} Std {m} Min', '{m} мин': '{m} Min',
      'Кинотеатр': 'Kino', 'Вход в Jellyfin': 'Bei Jellyfin anmelden',
      'Откройте Jellyfin на телефоне или компьютере и войдите.': 'Öffne Jellyfin auf dem Handy oder Computer und melde dich an.',
      'Профиль': 'Profil', 'Введите код с экрана и подтвердите.': 'Gib den Code vom Bildschirm ein und bestätige.',
      'Сервер': 'Server', 'Код': 'Code', 'Ждём подтверждения…': 'Warte auf Bestätigung…',
      'Код больше не действует.': 'Der Code ist abgelaufen.', 'Нажмите «Новый код».': 'Drücke „Neuer Code“.',
      'Quick Connect выключен на сервере.': 'Quick Connect ist auf dem Server ausgeschaltet.',
      'Включите: Панель управления → Общие → «Разрешить быстрое подключение» (Quick Connect).': 'Einschalten: Dashboard → Allgemein → „Quick Connect aktivieren“.',
      'Jellyfin не найден на этом компьютере. Введите адрес сервера.': 'Jellyfin wurde auf diesem Computer nicht gefunden. Gib die Serveradresse ein.',
      'Ищем сервер Jellyfin…': 'Suche Jellyfin-Server…', 'Получаем код…': 'Hole Code…',
      'Подключиться': 'Verbinden', 'Отмена': 'Abbrechen', 'Новый код': 'Neuer Code', 'Другой сервер': 'Anderer Server',
      'Название, описание или актёр': 'Titel, Beschreibung oder Schauspieler', 'Сезон {n}': 'Staffel {n}',
      'Загрузка…': 'Lädt…', 'Нет связи с сервером': 'Keine Verbindung zum Server', 'Настройки': 'Einstellungen', 'Обновить медиатеку': 'Mediathek aktualisieren', 'загрузить списки заново': 'Listen neu laden', 'Выход из профиля': 'Vom Profil abmelden', 'Медиатека «{n}» обновлена': 'Mediathek „{n}“ aktualisiert', 'OK — повторить': 'OK — erneut versuchen', 'Ничего не найдено по запросу «{q}».': 'Nichts gefunden für „{q}“.',
      'Здесь пока пусто.': 'Hier ist noch nichts.', 'В Jellyfin нет медиатек с фильмами, сериалами или коллекциями.': 'Jellyfin hat keine Mediatheken mit Filmen, Serien oder Sammlungen.',
      'выбрать': 'wählen', 'открыть': 'öffnen', 'главная': 'Start', 'к списку': 'zur Liste', 'меню серии': 'Folgenmenü', 'меню': 'Menü',
      'поиск и медиатеки': 'Suche und Mediatheken', 'сбросить поиск': 'Suche löschen', 'назад': 'zurück', 'в лаунчер': 'zum Launcher', 'из': 'von',
      'актёр': 'Schauspieler', 'в описании': 'in Beschreibung', 'Сезон {s} · Серия {e}': 'Staffel {s} · Folge {e}', 'Коллекция': 'Sammlung',
      'Просмотрено {p}% · осталось {r}': '{p} % gesehen · noch {r}', 'Не просмотрено': 'Ungesehen', 'Просмотрено': 'Gesehen', 'В ролях': 'Besetzung',
      'Выйти': 'Abmelden', 'из Jellyfin на этом ТВ': 'von Jellyfin auf diesem TV', 'Смотреть': 'Abspielen', 'Сезоны и серии': 'Staffeln und Folgen',
      'S{s} E{e} · {n}': 'S{s} F{e} · {n}', 'всё просмотрено': 'alles gesehen', 'Создатели': 'Mitwirkende', 'в ролях и создатели': 'Besetzung und Team',
      'Продолжить': 'Weiterschauen', 'с {t}': 'ab {t}', 'с начала': 'von Anfang an', 'С начала': 'Von vorne', 'О файле': 'Datei-Info',
      'Режиссёр': 'Regie', 'Сценарий': 'Drehbuch', 'Музыка': 'Musik', 'Продюсер': 'Produktion', 'Видео': 'Video', 'Аудио': 'Audio',
      'Субтитры': 'Untertitel', 'нет': 'keine', 'Контейнер': 'Container', 'Размер': 'Größe', 'Каналы': 'Kanäle', 'Битрейт': 'Bitrate',
      'Закрыть меню': 'Menü schließen', 'Меню': 'Menü', 'Закрыть': 'Schließen', 'Нет данных об актёрах.': 'Keine Angaben zur Besetzung.', 'Съёмочная группа': 'Team',
      'Сервер не отвечает. Проверьте адрес и что Jellyfin запущен.': 'Der Server antwortet nicht. Prüfe die Adresse und ob Jellyfin läuft.',
      'Неверный адрес сервера.': 'Ungültige Serveradresse.', 'Сервер ответил ошибкой.': 'Der Server meldet einen Fehler.',
      'Не найдено на сервере.': 'Auf dem Server nicht gefunden.', 'Сеанс истёк, войдите снова.': 'Sitzung abgelaufen, bitte neu anmelden.',
      'Плеер mpv не установлен: sudo apt install mpv': 'Der Player mpv ist nicht installiert: sudo apt install mpv',
      'Плеер уже запущен.': 'Der Player läuft bereits.', 'У этого элемента нет файла для воспроизведения.': 'Für diesen Eintrag gibt es keine abspielbare Datei.',
      'Сервер не разрешил воспроизведение.': 'Der Server hat die Wiedergabe abgelehnt.', 'В демо-режиме воспроизведение недоступно.': 'Im Demo-Modus ist keine Wiedergabe möglich.',
      'Что-то пошло не так.': 'Etwas ist schiefgelaufen.', 'Не удалось воспроизвести.': 'Wiedergabe fehlgeschlagen.'
    }
  };

  // Формы множественного числа: [одна, несколько (2–4), много] по-русски; [one, other] по-английски и по-немецки.
  const P = {
    'сезон': { ru: ['сезон', 'сезона', 'сезонов'], en: ['season', 'seasons'], de: ['Staffel', 'Staffeln'] },
    'серия': { ru: ['серия', 'серии', 'серий'], en: ['episode', 'episodes'], de: ['Folge', 'Folgen'] },
    'элемент': { ru: ['элемент', 'элемента', 'элементов'], en: ['item', 'items'], de: ['Titel', 'Titel'] }
  };

  function T(text, args) {
    let s = (lang !== 'ru' && D[lang] && D[lang][text]) || text;
    if (args) s = s.replace(/\{(\w+)\}/g, (m, k) => (args[k] !== undefined ? args[k] : m));
    return s;
  }

  function plural(n, word) {
    const f = P[word] && P[word][lang];
    if (!f) return n + ' ' + word;
    if (lang !== 'ru') return n + ' ' + (n === 1 ? f[0] : f[1]);
    const m10 = n % 10, m100 = n % 100;
    const i = m10 === 1 && m100 !== 11 ? 0 : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? 1 : 2;
    return n + ' ' + f[i];
  }

  window.CinemaI18n = { T, plural, lang };
})();
