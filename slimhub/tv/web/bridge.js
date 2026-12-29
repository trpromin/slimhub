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
    country: 'ru', auto: false, url: '', fav: { 1: 'd1' }, picks: {},
    countries: [['ru', 'Россия'], ['de', 'Германия'], ['at', 'Австрия'], ['ch', 'Швейцария'], ['kz', 'Казахстан'], ['ua', 'Украина'], ['by', 'Беларусь'], ['pl', 'Польша'],
      ['fr', 'Франция'], ['it', 'Италия'], ['es', 'Испания'], ['uk', 'Великобритания'], ['nl', 'Нидерланды'], ['cz', 'Чехия'], ['tr', 'Турция'], ['gr', 'Греция'],
      ['lv', 'Латвия'], ['lt', 'Литва'], ['us', 'США']].map(c => ({ code: c[0], name: c[1] })),
    channels: NAMES.map(([name, cat], i) => ({ id: 'd' + i, cc: 'ru', name, cats: [cat], logo: false,
      streams: [{ src: 'demo.example', q: 1080 }, { src: 'demo.example', q: 576, geo: true }].slice(0, i % 3 ? 2 : 1) })),
    card(c) { const digit = Object.keys(demo.fav).find(d => demo.fav[d] === c.id) || ''; return Object.assign({ digit, pick: demo.picks[c.id] == null ? -1 : demo.picks[c.id] }, c); },
    list() {
      return { ok: true, country: demo.country, countryName: demo.countries.find(c => c.code === demo.country).name, auto: demo.auto, url: demo.url,
        countries: demo.countries, channels: demo.country === 'ru' ? demo.channels.map(demo.card) : [],
        favorites: Object.keys(demo.fav).sort().map(d => demo.card(demo.channels.find(c => c.id === demo.fav[d]))) };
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
    url(a) {
      if (a.url && !/^https?:\/\/\S+\.m3u8?(\?\S*)?$/i.test(a.url)) return { ok: false, code: 'bad_url' };
      demo.url = a.url; return demo.list();
    },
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
