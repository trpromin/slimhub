/* Мост Фильмотеки с Python (как bridge.js лаунчера).
 *   JS → Python:  Cinema.call(cmd, args) → Promise с ответом
 *   Python → JS:  window.cinema.reply(id, result) · window.cinema.push(type, data)
 * Открытая в обычном браузере страница работает в демо-режиме с условными данными:
 * вход подтверждается сам через 3 с, воспроизведение недоступно.
 */
(function () {
  'use strict';
  const handler = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.cinema;
  const native = !!handler;
  const listeners = {};
  const pending = new Map();
  let seq = 0;
  const emit = (t, d) => (listeners[t] || []).forEach(fn => { try { fn(d); } catch (e) { console.error(e); } });

  window.cinema = {
    reply(id, r) { const p = pending.get(id); if (p) { pending.delete(id); p(r); } },
    push(t, d) { emit(t, d); }
  };

  // ---------- демо ----------
  const T = 10000000;
  const P = (name, role, type) => ({ id: null, name, role, type: type || 'Actor', img: null });
  const F = (id, name, year, genres, minutes, age, rating, c1, c2, progress, played, overview, cast) => ({
    id, type: 'Movie', name, sort: name, year, genres, minutes, age, rating, overview, tagline: '', played, progress,
    positionTicks: progress ? Math.round(minutes * 60 * T * progress / 100) : 0, poster: null, backdrop: null, badge: '4K HDR',
    people: cast.map(c => P(c[0], c[1])).concat([P('Ирина Соколова', '', 'Director'), P('Давид Арман', '', 'Writer')]), demoColors: [c1, c2]
  });
  const MOVIES = [
    F('m1', 'Маяк', 2023, ['Драма', 'Триллер'], 114, '16+', 7.6, '#6B4A2A', '#120C06', 42, false, 'Молодая инженер Вера приезжает на северный остров, чтобы перевести старый маяк на автоматику. Смотритель Аркадий не хочет уезжать и рассказывает ей о кораблях, которые видел только он. Когда начинается шторм и связь с материком пропадает, Вера начинает сомневаться, что это просто истории.', [['Анна Левкова', 'Вера'], ['Пётр Гордин', 'Аркадий'], ['Олег Ташин', 'Капитан Мельник']]),
    F('m2', 'Северный ветер', 2024, ['Драма'], 101, '12+', 7.1, '#1E3A5F', '#070D16', 0, true, 'Два брата возвращаются в родную деревню на берегу Белого моря, чтобы продать отцовский дом.', [['Иван Сабуров', 'Николай'], ['Глеб Арсеньев', 'Андрей']]),
    F('m3', 'Орбита', 2025, ['Фантастика'], 138, '12+', 8.1, '#4C1D95', '#0B0418', 0, false, 'За сутки до смены экипаж орбитальной станции теряет связь с Землёй. Запасов кислорода хватает на шесть дней, а единственный корабль для возвращения числится в ремонте.', [['Ксения Март', 'Командир Лис'], ['Дмитрий Волин', 'Инженер Ковалёв'], ['Сара Хасанова', 'Врач Назар']]),
    F('m4', 'Город огней', 2022, ['Мелодрама'], 96, '16+', 6.8, '#9D174D', '#14040B', 0, true, 'Ночной таксист и художница встречаются каждую пятницу на одном и том же перекрёстке.', [['Нина Варга', 'Лиза'], ['Максим Рогов', 'Артём']]),
    F('m5', 'Красная пустыня', 2021, ['Приключения'], 122, '12+', 7.3, '#9A3412', '#170804', 0, false, 'Экспедиция геологов ищет пропавший караван в горах Марокко.', [['Елена Вайс', 'Мира']]),
    F('m6', 'Глубина', 2024, ['Триллер'], 108, '16+', 7.0, '#0E7490', '#03141A', 0, false, 'Исследовательская подлодка застревает на дне Байкала.', [['Давид Арман', 'Командир']]),
    F('m7', 'Сад камней', 2020, ['Драма'], 99, '12+', 7.8, '#3F6212', '#0A1004', 0, false, 'Старый садовник в Киото берёт ученика из России.', [['Андрей Нор', 'Саша']]),
    F('m8', 'Ночной экспресс', 2023, ['Детектив'], 117, '16+', 7.4, '#1E40AF', '#050A1C', 15, false, 'В поезде Москва — Владивосток пропадает дипломат.', [['Павел Грин', 'Следователь']]),
    F('m9', 'Янтарь', 2025, ['Исторический'], 131, '12+', 7.2, '#A16207', '#150D02', 0, false, 'Калининград, 1946 год. Мастер ищет украденную янтарную шкатулку.', [['Дарья Север', 'Анна']]),
    F('m10', 'Последний рейс', 2022, ['Драма'], 104, '12+', 6.9, '#475569', '#0A0D12', 0, true, 'Пилот в последний день перед пенсией везёт необычного пассажира.', [['Олег Ширяев', 'Пилот']])
  ];
  const SERIES = [{ id: 's1', type: 'Series', name: 'Тихая гавань', sort: 'Тихая гавань', year: 2022, genres: ['Детектив'], minutes: 0, age: '16+', rating: 7.9,
    overview: 'Маленький порт на севере, где все друг друга знают, — и одно исчезновение, которое меняет всё.', people: [P('Анна Ким', 'Инспектор Лебедева'), P('Роман Фаст', 'Капитан')],
    played: false, progress: 0, unplayed: 4, children: 2, poster: null, backdrop: null, badge: '', demoColors: ['#155E75', '#041014'] }];
  const SEASONS = [1, 2].map(n => ({ id: 'se' + n, type: 'Season', name: 'Сезон ' + n, season: n, played: n === 1, unplayed: n === 1 ? 0 : 3 }));
  const EPISODES = [1, 2].flatMap(s => [1, 2, 3].map(e => ({ id: 'e' + s + e, type: 'Episode', name: ['Отлив', 'Чужой катер', 'Маяк не горит'][e - 1], season: s, episode: e,
    seasonId: 'se' + s, seriesId: 's1', seriesName: 'Тихая гавань', minutes: 46, year: 2022 + s - 1, overview: 'Серия ' + e + ' сезона ' + s + '. Инспектор Лебедева находит новую зацепку.',
    played: s === 1, progress: s === 2 && e === 1 ? 30 : 0, positionTicks: s === 2 && e === 1 ? 828 * T : 0, people: [], poster: null, backdrop: null, demoColors: ['#155E75', '#041014'] })));
  const BOXSETS = [{ id: 'c1', type: 'BoxSet', name: 'Северная трилогия', sort: 'Северная трилогия', children: 3, played: false, progress: 0, people: [], overview: 'Маяк, Северный ветер и Глубина: три истории о Севере.', demoColors: ['#1E3A5F', '#070D16'] }];
  const VIEWS = [{ id: 'v1', name: 'Фильмы', kind: 'movies' }, { id: 'v2', name: 'Сериалы', kind: 'tvshows' }, { id: 'v3', name: 'Коллекции', kind: 'boxsets' }];
  const all = () => MOVIES.concat(SERIES, EPISODES, BOXSETS);
  const media = { video: '2160p · HEVC · HDR10', audio: 'RUS 5.1 · ENG 5.1', subs: 'RUS, ENG', container: 'MKV', size: 14.3e9, bitrate: 17.2e6, file: 'film.mkv' };
  const demo = {
    logged: false, timer: null,
    discover: () => ({ ok: true, servers: [{ url: 'http://localhost:8096', name: 'Домашний', version: '12.0.0' }], default: 'http://localhost:8096' }),
    qcStart(a) {
      clearTimeout(demo.timer);
      demo.timer = setTimeout(() => { demo.logged = true; emit('qc', { state: 'ok', loggedIn: true, server: a.server, serverName: 'Домашний', userName: 'Гость' }); }, 3000);
      return { ok: true, code: '482 913'.replace(' ', ''), server: a.server, serverName: 'Домашний' };
    },
    qcCancel() { clearTimeout(demo.timer); return { ok: true }; },
    logout() { demo.logged = false; return { ok: true, account: { loggedIn: false, server: 'http://localhost:8096' } }; },
    views: () => ({ ok: true, views: VIEWS, account: { loggedIn: true, serverName: 'Домашний', userName: 'Гость' } }),
    items(a) {
      const v = VIEWS.find(x => x.id === a.parent);
      if (a.kind === 'collection') return { ok: true, items: [MOVIES[0], MOVIES[1], MOVIES[5]] };
      return { ok: true, items: a.kind === 'movies' ? MOVIES : a.kind === 'tvshows' ? SERIES : v ? BOXSETS : [] };
    },
    detail(a) { const it = all().find(x => x.id === a.id); return it ? { ok: true, item: Object.assign({}, it, { media: it.type === 'Movie' || it.type === 'Episode' ? media : null }) } : { ok: false, code: 'not_found' }; },
    seasons: () => ({ ok: true, seasons: SEASONS, nextUp: EPISODES[3] }),
    episodes: a => ({ ok: true, episodes: EPISODES.filter(e => !a.seasonId || e.seasonId === a.seasonId) }),
    play: () => ({ ok: false, code: 'demo' }),
    home: () => ({ ok: true })
  };

  window.Cinema = {
    native,
    boot: window.CINEMA_BOOT || { native: false, language: (navigator.language || 'ru').slice(0, 2), account: { loggedIn: false, server: '' }, mpv: true, scaleMode: 'adaptive' },
    imageUrl(path, size) {
      if (!path || !native) return null;
      return 'slimhub-cinema://img' + path + (path.includes('?') ? '&' : '?') + size;
    },
    call(cmd, args) {
      if (native) {
        return new Promise(resolve => {
          const id = ++seq;
          pending.set(id, resolve);
          handler.postMessage({ id, cmd, args: args || {} });
        });
      }
      const fn = demo[cmd];
      const res = fn ? fn(args || {}) : { ok: false, code: 'unknown_command' };
      return new Promise(r => setTimeout(() => r(JSON.parse(JSON.stringify(res))), 150));
    },
    on(type, fn) { (listeners[type] = listeners[type] || []).push(fn); }
  };
})();
