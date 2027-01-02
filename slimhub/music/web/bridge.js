/* Мост «Музыки» с Python (как bridge.js «Фотографий»).
 *   JS → Python:  Music.call(cmd, args) → Promise с ответом
 *   Python → JS:  window.music.reply(id, result) · window.music.push(type, data)
 * Открытая в обычном браузере страница работает в демо-режиме: каталог вымышленный, звука нет, время идёт само,
 * вход подтверждается через 3 с.
 */
(function () {
  'use strict';
  const handler = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.music;
  const native = !!handler;
  const listeners = {};
  const pending = new Map();
  let seq = 0;
  const emit = (t, d) => (listeners[t] || []).forEach(fn => { try { fn(d); } catch (e) { console.error(e); } });

  window.music = {
    reply(id, r) { const p = pending.get(id); if (p) { pending.delete(id); p(r); } },
    push(t, d) { emit(t, d); }
  };

  // ---------- демо ----------
  const NAMES = [['Северный ветер', 'Полустанок', 222], ['Окна во двор', 'Тихий квартал', 245], ['Дорога домой', 'Полустанок', 311], ['Бумажный змей', 'Марта Линь', 198],
    ['Ночной трамвай', 'Депо №4', 287], ['Тёплый снег', 'Марта Линь', 235], ['Последний вагон', 'Депо №4', 204], ['Маяк', 'Тихий квартал', 263], ['Июльский дождь', 'Марта Линь', 219], ['Перрон', 'Полустанок', 241]];
  const TR = NAMES.map(([title, artist, dur], i) => ({ id: 't' + i, title, artist, album: 'Дальние огни', albumId: 'al1', dur, cover: '', p: 'me', liked: i % 4 === 1 }));
  const card = (kind, id, title, sub) => ({ kind, id, title, sub, cover: '' });
  const demo = {
    mods: [{ type: 'yandex', title: 'Яндекс Музыка', about: 'Нужна подписка · неофициальный доступ', on: true }, { type: 'spotify', title: 'Spotify', about: 'Нужны Premium и свои ключи', on: false }],
    prof: [{ id: 'me', type: 'yandex', name: 'Гость', service: 'Яндекс Музыка', active: true, loggedIn: true }, { id: 'a', type: 'yandex', name: 'Анна', service: 'Яндекс Музыка', active: false, loggedIn: true }],
    st: { track: TR[0], idx: 0, len: 10, playing: false, loading: false, pos: 84, dur: 222, repeat: 'off', shuffle: false, radio: '' },
    q: TR.slice(), timer: null,
    vis: () => demo.prof.filter(p => demo.mods.find(m => m.type === p.type).on),
    sum() { const v = demo.vis(); if (v.length && !v.some(p => p.active)) demo.prof.forEach(p => { p.active = p === v[0]; }); return { ok: true, profiles: v, active: (v.find(p => p.active) || {}).id || '' }; },
    // вход в Spotify: шаги приходят событиями, как от настоящего сервиса
    step: (n, head, steps, url, status) => ({ step: n, head, steps, note: '', url, address: url ? '192.168.1.10:8420' : '', status }),
    join(type, name) { demo.prof.forEach(p => { p.active = false; }); demo.prof.push({ id: type + demo.prof.length, type, name, service: demo.mods.find(m => m.type === type).title, active: true, loggedIn: true,
      caps: type === 'spotify' ? { home: true, library: true, search: true, like: true, credit: true, voice: false } : undefined }); },
    push() { emit('state', Object.assign({}, demo.st)); },
    go(i) { const s = demo.st; Object.assign(s, { idx: i, track: demo.q[i], len: demo.q.length, pos: 0, dur: demo.q[i].dur, playing: true }); demo.push(); return { ok: true }; }
  };
  setInterval(() => { const s = demo.st; if (native || !s.playing) return; s.pos += 1; if (s.pos >= s.dur) demo.go((s.idx + 1) % s.len); else emit('pos', { pos: s.pos, dur: s.dur }); }, 1000);
  const DEMO = {
    profiles: demo.sum,
    profileSwitch(a) { demo.prof.forEach(p => { p.active = p.id === a.id; }); return demo.sum(); },
    profileRemove(a) { if (demo.prof.length > 1) { demo.prof = demo.prof.filter(p => p.id !== a.id); demo.prof[0].active = true; } return demo.sum(); },
    modules: () => ({ ok: true, modules: demo.mods.map(m => Object.assign({ profiles: demo.prof.filter(p => p.type === m.type).length }, m)) }),
    moduleSet(a) { demo.mods.find(m => m.type === a.type).on = a.on; return Object.assign(demo.sum(), DEMO.modules()); },
    loginStart(a) {
      clearTimeout(demo.timer);
      if (a.type === 'spotify') {
        const next = (ms, fn) => { demo.timer = setTimeout(fn, ms); }, ev = d => emit('login', Object.assign(d, { state: 'step' }));
        next(4000, () => { ev(demo.step('access', 'Шаг 2 из 3: доступ', ['Продолжите на телефоне или наведите камеру на QR-код.', 'Разрешите доступ на странице Spotify.', 'Скопируйте адрес страницы, которая не открылась, и вставьте его на странице Slimhub.'], 'http://192.168.1.10:8421/pair?t=demo', 'Жду данных с телефона'));
          next(4000, () => { ev(demo.step('pair', 'Шаг 3 из 3: устройство', ['Откройте приложение Spotify на телефоне в той же сети.', 'Включите любую песню и откройте список устройств.', 'Выберите «Slimhub».'], '', 'Жду выбора в приложении Spotify'));
            next(4000, () => { demo.join('spotify', 'Мария'); emit('login', Object.assign(demo.sum(), { state: 'ok' })); }); }); });
        return Object.assign({ ok: true, title: 'Spotify', code: '' }, demo.step('keys', 'Шаг 1 из 3: ключи', ['Наведите камеру телефона на QR-код.', 'Создайте ключи на сайте Spotify: страница подскажет как.', 'Вставьте их на странице и отправьте.'], 'http://192.168.1.10:8420/pair?t=demo', 'Жду данных с телефона'));
      }
      return DEMO.loginDevice();
    },
    loginDevice() { demo.timer = setTimeout(() => emit('login', Object.assign(demo.sum(), { state: 'ok' })), 3000); return { ok: true, url: 'https://example.org/device', code: 'demo1234', title: 'Яндекс Музыка' }; },
    loginCancel() { clearTimeout(demo.timer); return { ok: true }; },
    home: () => ({ ok: true, sections: [
      { title: '', items: [card('radio', 'wave', 'Моя волна', 'под ваш вкус'), card('likes', 'likes', 'Мне нравится', 'избранные треки'), card('playlist', 'p0', 'Плейлист дня', 'плейлист')] },
      { title: 'Жанры', items: ['Русский рок', 'Поп', 'Джаз', 'Классика', 'Электроника', 'Детское', 'Рок', 'Фолк'].map((n, i) => card('tag', 'g' + i, n, 'подборка')) },
      { title: 'Настроение', items: ['В дороге', 'Спокойный вечер', 'Бодрое утро', 'За работой', 'Праздник', 'Для сна'].map((n, i) => card('tag', 'm' + i, n, 'подборка')) }] }),
    library: () => ({ ok: true, sections: [
      { title: 'Плейлисты', items: [card('likes', 'likes', 'Мне нравится', 'избранные треки'), card('playlist', 'p1', 'Для гостей', 'плейлист'), card('playlist', 'p2', 'Кухня', 'плейлист')] },
      { title: 'Альбомы', items: [card('album', 'al1', 'Дальние огни', 'Полустанок · 2024'), card('album', 'al2', 'Двор', 'Тихий квартал · 2019')] }] }),
    open(a) {
      if (a.kind === 'tag') return { ok: true, kind: 'tag', id: a.id, title: 'Подборка', sub: '', cover: '', sections: [{ title: 'Плейлисты', items: [card('radio', 'x', 'Слушать без остановки', 'бесконечный поток'), card('playlist', 'p3', 'Новое', 'плейлист'), card('playlist', 'p4', 'Лучшее', 'плейлист')] }] };
      return { ok: true, kind: a.kind, id: a.id, title: a.kind === 'likes' ? 'Мне нравится' : a.kind === 'album' ? 'Дальние огни' : 'Плейлист', sub: 'Полустанок', cover: '', tracks: TR };
    },
    search(a) { const q = a.query.toLowerCase(), tracks = TR.filter(t => (t.title + ' ' + t.artist).toLowerCase().includes(q)); return { ok: true, query: a.query, tracks, sections: tracks.length ? [{ title: 'Альбомы', items: [card('album', 'al1', 'Дальние огни', 'Полустанок')] }] : [] }; },
    like(a) { TR.concat(demo.q).forEach(t => { if (t.id === a.track.id) t.liked = a.on; }); demo.push(); return { ok: true, liked: a.on }; },
    state: () => Object.assign({ ok: true }, demo.st),
    queue: () => ({ ok: true, tracks: demo.q, title: '' }),
    play(a) { demo.q = a.tracks.slice(); demo.order = null; demo.st.shuffle = false; demo.st.radio = ''; demo.go(a.index || 0); return a.shuffle ? DEMO.shuffle({ first: true }) : { ok: true }; },
    // перемешать очередь или вернуть прежний порядок: песня, которая играет, остаётся (service.py, cmd_shuffle)
    shuffle(a) {
      const s = demo.st, cur = demo.q[s.idx];
      if (demo.order) { demo.q = demo.order; demo.order = null; }
      else {
        demo.order = demo.q.slice();
        const mix = list => { for (let i = list.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [list[i], list[j]] = [list[j], list[i]]; } return list; };
        demo.q = a.first ? mix(demo.q.slice()) : [cur].concat(mix(demo.q.filter(t => t !== cur)));
      }
      s.shuffle = !!demo.order;
      if (a.first) return demo.go(0);
      s.idx = demo.q.indexOf(cur); demo.push();
      return { ok: true, shuffle: s.shuffle };
    },
    radio(a) { demo.q = TR.slice(3, 8); demo.order = null; demo.st.shuffle = false; demo.st.radio = a.id || 'wave'; return demo.go(0); },
    jump: a => demo.go(a.index),
    toggle() { demo.st.playing = !demo.st.playing; demo.push(); return { ok: true }; },
    next: () => demo.go((demo.st.idx + 1) % demo.st.len),
    prev: () => demo.go(Math.max(0, demo.st.idx - 1)),
    seek(a) { demo.st.pos = a.pos; emit('pos', { pos: a.pos, dur: demo.st.dur }); return { ok: true }; },
    repeat() { demo.st.repeat = { off: 'all', all: 'one', one: 'off' }[demo.st.repeat]; demo.push(); return { ok: true }; },
    launcher: () => ({ ok: true })
  };

  window.Music = {
    native,
    boot: window.MUSIC_BOOT || { native: false, language: (navigator.language || 'ru').slice(0, 2), scaleMode: 'adaptive', profiles: { profiles: demo.prof, active: 'me' }, state: demo.st, voice: false },
    /* p — профиль, cover — строка сервиса, size: 200 | 400 */
    imageUrl(p, cover, size) { return native && cover ? 'slimhub-music://img/' + encodeURIComponent(p) + '/' + encodeURIComponent(cover) + '?s=' + size : ''; },
    call(cmd, args) {
      if (native) {
        return new Promise(resolve => {
          const id = ++seq;
          pending.set(id, resolve);
          handler.postMessage({ id, cmd, args: args || {} });
        });
      }
      const fn = DEMO[cmd];
      const res = fn ? fn(args || {}) : { ok: false, code: 'unknown_command' };
      return new Promise(r => setTimeout(() => r(JSON.parse(JSON.stringify(res))), 120));
    },
    on(type, fn) { (listeners[type] = listeners[type] || []).push(fn); }
  };
})();
