/* Мост Фильмотеки с Python (как bridge.js лаунчера).
 *   JS → Python:  Cinema.call(cmd, args) → Promise с ответом
 *   Python → JS:  window.cinema.reply(id, result) · window.cinema.push(type, data)
 * Открытая в обычном браузере страница работает в демо-режиме с условными данными:
 * четыре источника (Jellyfin «Домашний сервер», недоступный «Офисный сервер», модуль «Папка с видео»,
 * модуль «Каталог в сети» — поиск у источника и выбор варианта воспроизведения),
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
    id, type: 'Movie', name, sort: name, year, genres, minutes, added: `2026-${String(id.slice(1) * 7 % 12 + 1).padStart(2, '0')}-01`, age, rating, overview, tagline: '', played, progress,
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
  const JF_CAPS = { collections: true, seasons: true, fileInfo: true, progress: true, logout: true };
  const TYPES = [
    { type: 'jellyfin', title: 'Jellyfin', builtin: true, login: 'quick_connect', icon: 'server', caps: JF_CAPS,
      description: 'Медиатека на сервере Jellyfin: фильмы, сериалы и подборки.',
      requires: 'Требуется: адрес сервера и учётная запись Jellyfin. Вход выполняется через Quick Connect.',
      fields: [{ key: 'server', label: 'Адрес сервера', placeholder: 'http://192.168.1.20:8096', kind: 'url', required: false, default: '' }] },
    { type: 'folder', title: 'Папка с видео', builtin: false, login: '', icon: 'folder', caps: { progress: true, fileInfo: true },
      description: 'Видеофайлы из папки на этом устройстве или на подключённом диске.',
      requires: 'Требуется: путь к папке. Учётная запись не нужна.',
      fields: [{ key: 'path', label: 'Путь к папке', placeholder: '/opt/runtipi/media/movies', kind: 'path', required: true, default: '' }] },
    { type: 'plex', title: 'Plex', builtin: false, login: 'link', icon: 'server', caps: { collections: true, seasons: true, fileInfo: true, progress: true, logout: true, search: true },
      description: 'Медиатека на сервере Plex Media Server: фильмы, сериалы и коллекции.',
      requires: 'Требуется: учётная запись Plex и доступ в интернет для входа. Вход — код на plex.tv/link.',
      fields: [{ key: 'url', label: 'Адрес сервера (необязательно)', placeholder: 'http://192.168.1.20:32400', kind: 'url', required: false, default: '' }] },
    { type: 'netdemo', title: 'Каталог в сети', builtin: false, login: '', icon: 'globe', caps: { seasons: true, progress: true, search: true, streamOptions: true },
      description: 'Пример модуля: каталог, который ищет у себя на сервере и предлагает варианты воспроизведения.',
      requires: 'Требуется: адрес сервера каталога.',
      fields: [{ key: 'url', label: 'Адрес сервера', placeholder: 'http://192.168.1.20:8080', kind: 'url', required: true, default: '' }] }
  ];
  // «Каталог в сети»: в списке — только «популярное», поиск находит и то, чего в списке нет
  const NET_EXTRA = [F('n1', 'Маяк на краю света', 2019, ['Приключения'], 109, '12+', 6.9, '#334155', '#0A0D12', 0, false, 'Смотритель маяка и потерпевший крушение капитан.', [['Лев Орлов', 'Смотритель']]),
    F('n2', 'Орбитальная станция', 2018, ['Фантастика'], 125, '12+', 6.5, '#312E81', '#07061A', 0, false, 'Документальная драма о первой станции.', [['Сара Хасанова', 'Инженер']])];
  const netStreams = choice => {
    const stream = choice.stream || 'a';
    const voices = stream === 'a' ? [{ id: 'dub', label: 'Дубляж', sub: 'студийный' }, { id: 'mvo', label: 'Многоголосый' }, { id: 'orig', label: 'Оригинал', sub: 'с субтитрами' }]
      : [{ id: 'mvo', label: 'Многоголосый' }];
    const voice = voices.some(v => v.id === choice.voice) ? choice.voice : voices[0].id;
    const qual = voice === 'orig' ? ['720p'] : ['1080p', '720p', '480p'];
    return [{ id: 'stream', label: 'Поток', value: stream, options: [{ id: 'a', label: 'Поток 1', sub: 'HLS' }, { id: 'b', label: 'Поток 2', sub: 'MP4' }] },
      { id: 'voice', label: 'Озвучка', value: voice, options: voices },
      { id: 'quality', label: 'Качество', value: qual.includes(choice.quality) ? choice.quality : qual[0], options: qual.map(q => ({ id: q, label: q })) }];
  };
  const SRC = [
    { id: 'home', type: 'jellyfin', name: 'Домашний сервер', fields: { server: 'http://localhost:8096' } },
    { id: 'office', type: 'jellyfin', name: 'Офисный сервер', fields: { server: 'http://office.local:8096' }, offline: true, logged: true },
    { id: 'disk', type: 'folder', name: 'Фильмы на диске', fields: { path: '/opt/runtipi/media/movies' } },
    { id: 'net', type: 'netdemo', name: 'Каталог в сети', fields: { url: 'http://192.168.1.20:8080' } }
  ];
  const demo = {
    logged: false, timer: null, active: 'home', startup: 'last',
    cur() { return SRC.find(x => x.id === demo.active) || SRC[0]; },
    pub(x) {
      const t = TYPES.find(y => y.type === x.type);
      const logged = !t.login || (x.id === 'home' ? demo.logged : !!x.logged);
      return { id: x.id, type: x.type, name: x.name, typeTitle: t.title, icon: t.icon, login: t.login, caps: t.caps, missing: false,
        active: x.id === demo.active, fields: x.fields, address: x.fields.server || x.fields.path || x.fields.url || '',
        account: { loggedIn: logged, server: x.fields.server || '', serverName: logged && x.type === 'jellyfin' ? x.name : '', userName: logged && x.type === 'jellyfin' ? 'Гость' : '' } };
    },
    summary() { return { ok: true, sources: SRC.map(demo.pub), active: demo.active, startup: demo.startup }; },
    sources: () => demo.summary(),
    sourceTypes: () => ({ ok: true, types: TYPES, errors: [] }),
    sourceSwitch(a) { if (!SRC.some(x => x.id === a.id)) return { ok: false, code: 'no_source' }; demo.active = a.id; return Object.assign(demo.summary(), { source: demo.pub(demo.cur()) }); },
    sourceAdd(a) {
      const t = TYPES.find(x => x.type === a.type);
      if (!t) return { ok: false, code: 'missing_module' };
      const x = { id: 'n' + Date.now(), type: a.type, name: a.name || t.title, fields: Object.assign({}, a.fields), logged: false };
      SRC.push(x);
      if (a.activate) demo.active = x.id;
      return Object.assign(demo.summary(), { source: demo.pub(x) });
    },
    sourceUpdate(a) {
      const x = SRC.find(y => y.id === a.id);
      if (!x) return { ok: false, code: 'no_source' };
      if (a.name) x.name = a.name;
      Object.assign(x.fields, a.fields || {});
      return Object.assign(demo.summary(), { source: demo.pub(x) });
    },
    sourceRemove(a) {
      if (SRC.length <= 1) return { ok: false, code: 'last_source' };
      const i = SRC.findIndex(y => y.id === a.id);
      if (i < 0) return { ok: false, code: 'no_source' };
      SRC.splice(i, 1);
      if (demo.active === a.id) demo.active = SRC[0].id;
      if (demo.startup === a.id) demo.startup = 'last';
      return demo.summary();
    },
    sourceStartup(a) { demo.startup = a.value; return demo.summary(); },
    sourceTest(a) {
      const x = a.id ? SRC.find(y => y.id === a.id) : { type: a.type, fields: a.fields || {}, offline: /office/.test((a.fields || {}).server || '') };
      if (!x) return { ok: false, code: 'no_source' };
      if (x.offline) return { ok: false, code: 'network' };
      if (x.type === 'folder') return x.fields.path ? { ok: true, state: 'online', detail: '10 файлов' } : { ok: false, code: 'not_found' };
      if (x.type === 'netdemo') return x.fields.url ? { ok: true, state: 'online', detail: 'каталог доступен' } : { ok: false, code: 'network' };
      const logged = a.id ? demo.pub(x).account.loggedIn : false;
      return { ok: true, state: logged ? 'online' : 'login', detail: 'Jellyfin 12.0.0' };
    },
    discover: () => ({ ok: true, servers: [{ url: 'http://localhost:8096', name: 'Домашний', version: '12.0.0' }], default: 'http://localhost:8096' }),
    qcStart(a) {
      clearTimeout(demo.timer);
      const src = demo.cur();
      if (src.offline) return { ok: false, code: 'network' };
      if (src.type === 'plex') {
        demo.timer = setTimeout(() => { src.logged = true; emit('qc', { state: 'ok', loggedIn: true, serverName: 'Plex', userName: 'Гость', source: src.id }); }, 3000);
        return { ok: true, code: 'K7QD', phoneUrl: 'https://plex.tv/link/?pin=K7QD', server: '', serverName: '', screen: { cap: 'Plex',
          steps: ['Наведите камеру телефона на QR-код.', 'Войдите в Plex, если он попросит.', 'Введите код с экрана, если он не подставился.'],
          note: 'Или откройте plex.tv/link на телефоне или компьютере. Ваш сервер Slimhub не видит ваш пароль.' } };
      }
      demo.timer = setTimeout(() => {
        if (src.id === 'home') demo.logged = true; else src.logged = true;
        emit('qc', { state: 'ok', loggedIn: true, server: a.server, serverName: src.name, userName: 'Гость', source: src.id });
      }, 3000);
      return { ok: true, code: '482 913'.replace(' ', ''), phoneUrl: 'http://192.168.1.20:8096/web/#/quickconnect?code=482913', server: a.server, serverName: src.name };
    },
    qcCancel() { clearTimeout(demo.timer); return { ok: true }; },
    logout() { const x = demo.cur(); if (x.id === 'home') demo.logged = false; else x.logged = false; return { ok: true, account: demo.pub(x).account }; },
    views() {
      const x = demo.cur();
      if (x.offline) return { ok: false, code: 'network' };
      if (x.type === 'folder') return { ok: true, views: [{ id: 'all', name: x.name, kind: 'movies' }], account: { loggedIn: true } };
      if (x.type === 'netdemo') return { ok: true, views: VIEWS.slice(0, 2), account: { loggedIn: true } };
      return { ok: true, views: VIEWS, account: demo.pub(x).account };
    },
    items(a) {
      if (a.parent === 'all') return { ok: true, items: MOVIES.map(m => Object.assign({}, m, { people: [], overview: '', genres: [], age: '', rating: null, badge: '' })) };
      const v = VIEWS.find(x => x.id === a.parent);
      if (a.kind === 'collection') return { ok: true, items: [MOVIES[0], MOVIES[1], MOVIES[5]] };
      return { ok: true, items: a.kind === 'movies' ? MOVIES : a.kind === 'tvshows' ? SERIES : v ? BOXSETS : [] };
    },
    // «Все медиатеки» голосом: найденное в других источниках (в демо — «Каталог в сети»)
    searchAll(a) {
      const q = (a.query || '').toLowerCase(), net = SRC.find(x => x.type === 'netdemo');
      if (!net || a.except === net.id) return { ok: true, groups: [] };
      return { ok: true, groups: [{ source: net.id, name: net.name, items: NET_EXTRA.filter(x => x.name.toLowerCase().includes(q)) }] };
    },
    search(a) {
      const q = (a.query || '').toLowerCase();
      const pool = a.kind === 'tvshows' ? SERIES : MOVIES.concat(NET_EXTRA);
      return { ok: true, query: a.query, items: pool.filter(x => x.name.toLowerCase().includes(q) || (x.overview || '').toLowerCase().includes(q)) };
    },
    streamOptions(a) {
      if (a.id === 'm10') return { ok: true, id: a.id, groups: [], message: 'Источники не нашли этот фильм. Попробуйте позже или через VPN.' };
      return { ok: true, id: a.id, groups: netStreams(a.choice || {}), message: '' };
    },
    detail(a) { const it = demo.cur().type === 'folder' ? demo.items({ parent: 'all' }).items.find(x => x.id === a.id) : all().concat(NET_EXTRA).find(x => x.id === a.id); return it ? { ok: true, item: Object.assign({}, it, { media: it.type === 'Movie' || it.type === 'Episode' ? media : null }) } : { ok: false, code: 'not_found' }; },
    seasons: () => ({ ok: true, seasons: SEASONS, nextUp: EPISODES[3] }),
    episodes: a => ({ ok: true, episodes: EPISODES.filter(e => !a.seasonId || e.seasonId === a.seasonId) }),
    nextEpisode: a => ({ ok: true, item: EPISODES[EPISODES.findIndex(e => e.id === a.id) + 1] || null }),
    play(a) { if (a.option) console.info('демо: play', a.id, JSON.stringify(a.option)); return { ok: false, code: 'demo' }; },
    favs: [],
    favorites() { return { ok: true, items: demo.favs.map(x => Object.assign({}, x, { sourceName: (SRC.find(y => y.id === x.source) || {}).name || '' })) }; },
    favorite(a) {
      demo.favs = demo.favs.filter(x => x.id !== a.item.id || x.source !== a.source);
      if (a.on) demo.favs.unshift(Object.assign({}, a.item, { source: a.source }));
      return demo.favorites();
    },
    home: () => ({ ok: true })
  };

  window.Cinema = {
    native,
    boot: window.CINEMA_BOOT || { native: false, language: (navigator.language || 'ru').slice(0, 2), account: demo.pub(demo.cur()).account,
      sources: demo.summary(), mpv: true, scaleMode: 'adaptive' },
    source: null,      // текущий источник: картинки запрашиваются у него
    imageUrl(path, size) {
      let source = window.Cinema.source;
      if (path && path[0] === '@') {      // картинка элемента из другого источника: «@источник/путь»
        const i = path.indexOf('/');
        source = path.slice(1, i); path = path.slice(i);
      }
      if (!path || !native || !source) return null;
      return 'slimhub-cinema://img/' + encodeURIComponent(source) + path + (path.includes('?') ? '&' : '?') + size;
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
