/* Мост «ТВ» с Python (как bridge.js «Музыки»).
 *   JS → Python:  Tv.call(cmd, args) → Promise с ответом
 *   Python → JS:  window.tv.reply(id, result) · window.tv.push(type, data)
 * Открытая в обычном браузере страница работает в демо-режиме: каналы вымышленные, видео нет.
 */
(function () {
  'use strict';
  const handler = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.tv;
  const native = !!handler;
  const listeners = {};
  const pending = new Map();
  let seq = 0;
  const emit = (t, d) => (listeners[t] || []).forEach(fn => { try { fn(d); } catch (e) { console.error(e); } });

  window.tv = {
    reply(id, r) { const p = pending.get(id); if (p) { pending.delete(id); p(r); } },
    push(t, d) { emit(t, d); }
  };

  // ---------- демо ----------
  const NAMES = [['Первый канал', 'general'], ['Россия 1', 'general'], ['НТВ', 'general'], ['Россия К', 'edu'], ['Россия 24', 'news'],
    ['Карусель', 'kids'], ['ТВ Центр', 'general'], ['РЕН ТВ', 'general'], ['Спас', 'edu'], ['СТС', 'general'], ['Матч ТВ', 'sport'],
    ['Муз-ТВ', 'music'], ['Звезда', 'edu'], ['Мир', 'news'], ['Очень длинное название регионального телеканала', 'general']];
  const demo = {
    country: 'ru', auto: false, fav: { 1: 'd1' }, picks: {},
    // проверка потоков: в демо не открываются потоки каналов d5 и d10
    check: { auto: true, every: 'day', running: false, i: 0, total: 0, backup: true, at: 0, tried: 0, removed: 0, hidden: 0, returned: 0, error: '' },
    dead: [],
    builtin: true, off: [], nid: 1, scans: 0,
    links: [{ id: '1', url: 'https://tv.example.org/home.m3u', on: true, n: 18 }],
    files: { 'sport-ru.m3u8': { on: true, seen: true, n: 42 }, 'arhiv.m3u': { on: false, seen: true, n: 7 } },
    countries: [['ru', 'Россия'], ['de', 'Германия'], ['at', 'Австрия'], ['ch', 'Швейцария'], ['kz', 'Казахстан'], ['ua', 'Украина'], ['by', 'Беларусь'], ['pl', 'Польша'],
      ['fr', 'Франция'], ['it', 'Италия'], ['es', 'Испания'], ['uk', 'Великобритания'], ['nl', 'Нидерланды'], ['cz', 'Чехия'], ['tr', 'Турция'], ['gr', 'Греция'],
      ['lv', 'Латвия'], ['lt', 'Литва'], ['us', 'США']].map(c => ({ code: c[0], name: c[1] })),
    channels: NAMES.map(([name, cat], i) => ({ id: 'd' + i, cc: 'ru', name, cats: [cat], logo: false,
      streams: [{ src: 'demo.example', q: 1080 }, { src: 'demo.example', q: 576, geo: true }].slice(0, i % 3 ? 2 : 1) })),
    card(c) { if (demo.dead.includes(c.id)) c = Object.assign({}, c, { hidden: true, streams: c.streams.map(s => Object.assign({}, s, { bad: true })) }); const digit = Object.keys(demo.fav).find(d => demo.fav[d] === c.id) || ''; return Object.assign({ digit, pick: demo.picks[c.id] == null ? -1 : demo.picks[c.id] }, c); },
    shown() { return demo.countries.filter(c => demo.builtin && !demo.off.includes(c.code)); },
    list() {
      const shown = demo.shown();
      if (shown.length && !shown.some(c => c.code === demo.country)) demo.country = shown[0].code;
      return { ok: true, country: demo.country, countryName: demo.countries.find(c => c.code === demo.country).name, auto: demo.auto,
        listsInfo: demo.brief(), countries: shown, channels: demo.country === 'ru' && shown.length ? demo.channels.map(demo.card) : [],
        favorites: Object.keys(demo.fav).sort().map(d => demo.card(demo.channels.find(c => c.id === demo.fav[d]))) };
    },
    brief() { return { on: +demo.builtin + demo.links.filter(l => l.on).length + Object.values(demo.files).filter(f => f.on).length, total: 1 + demo.links.length + Object.keys(demo.files).length }; },
    lists() {
      return { ok: true, listsInfo: demo.brief(), lists: { builtin: demo.builtin, folder: { name: 'tv-playlist', found: true },
        countries: demo.countries.map(c => ({ code: c.code, name: c.name, on: !demo.off.includes(c.code) })),
        links: demo.links.map(l => ({ id: l.id, name: new URL(l.url).hostname, url: l.url, on: l.on, n: l.n })),
        files: Object.keys(demo.files).sort().map(n => ({ name: n, on: demo.files[n].on, new: !demo.files[n].seen, n: demo.files[n].n })) } };
    },
    player(state, id, stream) { emit('player', { state, channel: demo.card(demo.channels.find(c => c.id === id)), stream }); },
    last: null
  };
  const DEMO = {
    list: () => demo.list(),
    country(a) { demo.country = a.cc; return demo.list(); },
    play(a) {
      const c = demo.channels.find(x => x.id === a.id);
      if (a.stream == null && !demo.auto && !a.direct && demo.picks[c.id] == null && c.streams.length > 1) return { ok: true, choose: true, channel: demo.card(c) };
      const i = a.stream != null ? a.stream : demo.picks[c.id] || 0;
      if (a.stream != null) demo.picks[c.id] = i;
      demo.last = [c.id, i];
      setTimeout(() => demo.player(c.streams[i].geo ? 'dead' : 'playing', c.id, i), 300);
      return { ok: true };
    },
    resume() { if (demo.last) demo.player('playing', ...demo.last); return { ok: true }; },
    stop() { emit('player', { state: 'off', channel: null, stream: 0 }); return { ok: true }; },
    fav(a) {
      const old = Object.keys(demo.fav).find(d => demo.fav[d] === a.id);
      if (old) delete demo.fav[old];
      if (old !== a.digit) demo.fav[a.digit] = a.id;
      return { ok: true, favorites: demo.list().favorites, toast: (old === a.digit ? '− ' : a.digit + ': ') + demo.channels.find(c => c.id === a.id).name };
    },
    auto(a) { demo.auto = !!a.on; return demo.list(); },
    lists: () => Object.assign(demo.lists(), { check: demo.check }),
    check_state: () => ({ ok: true, check: demo.check }),
    check_set(a) { if (a.every) Object.assign(demo.check, { every: a.every, auto: true }); if (a.auto !== undefined) demo.check.auto = !!a.auto; return DEMO.check_state(); },
    check_run() {
      const c = demo.check;
      Object.assign(c, { running: true, i: 0, total: 40 });
      demo.timer = setInterval(() => {
        c.i += 10;
        if (c.i < c.total) return;
        clearInterval(demo.timer);
        demo.dead = ['d5', 'd10'];
        Object.assign(c, { running: false, at: Date.now() / 1000, tried: Date.now() / 1000, removed: 2, hidden: 2 });
      }, 700);
      return DEMO.check_state();
    },
    check_stop() { clearInterval(demo.timer); demo.check.running = false; return DEMO.check_state(); },
    seen() { Object.values(demo.files).forEach(f => { f.seen = true; }); return { ok: true }; },
    scan() {      // первая проверка: появился новый файл, а один исчез
      const out = { added: [], removed: [] };
      if (demo.scans++ === 0) { demo.files['new-playlist.m3u'] = { on: false, seen: false, n: 26 }; delete demo.files['arhiv.m3u']; out.added.push('new-playlist.m3u'); out.removed.push('arhiv.m3u'); }
      return Object.assign(demo.lists(), out);
    },
    builtin(a) { demo.builtin = !!a.on; return demo.lists(); },
    cc(a) { demo.off = demo.off.filter(c => c !== a.cc); if (!a.on) demo.off.push(a.cc); return demo.lists(); },
    link_add(a) {
      if (!/^https?:\/\/\S+\.m3u8?(\?\S*)?$/i.test(a.url)) return { ok: false, code: 'bad_url' };
      if (demo.links.some(l => l.url === a.url)) return { ok: false, code: 'dup' };
      demo.links.push({ id: String(++demo.nid), url: a.url, on: true, n: 12 + (a.url.length * 7) % 90 }); return demo.lists();
    },
    link_edit(a) {
      if (!/^https?:\/\/\S+\.m3u8?(\?\S*)?$/i.test(a.url)) return { ok: false, code: 'bad_url' };
      if (demo.links.some(l => l.url === a.url && l.id !== a.id)) return { ok: false, code: 'dup' };
      const l = demo.links.find(x => x.id === a.id); if (l) l.url = a.url; return demo.lists();
    },
    link_del(a) { demo.links = demo.links.filter(l => l.id !== a.id); return demo.lists(); },
    link_on(a) { const l = demo.links.find(x => x.id === a.id); if (l) l.on = !!a.on; return demo.lists(); },
    file_on(a) { const f = demo.files[a.name]; if (f) { f.on = !!a.on; f.seen = true; } return demo.lists(); },
    voice: () => ({ ok: true }),
    launcher: () => ({ ok: true })
  };

  window.Tv = {
    native,
    boot: window.TV_BOOT || { native: false, language: (navigator.language || 'ru').slice(0, 2), scaleMode: 'adaptive', voice: true },
    logoUrl(c) { return native && c.logo ? 'slimhub-tv://logo/' + encodeURIComponent(c.cc) + '/' + encodeURIComponent(c.id) : ''; },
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
      return new Promise(r => setTimeout(() => r(JSON.parse(JSON.stringify(res))), 60));
    },
    on(type, fn) { (listeners[type] = listeners[type] || []).push(fn); }
  };
})();
