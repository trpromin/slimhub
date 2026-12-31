/* Мост «Фотографий» с Python (как bridge.js Фильмотеки).
 *   JS → Python:  Photos.call(cmd, args) → Promise с ответом
 *   Python → JS:  window.photos.reply(id, result) · window.photos.push(type, data)
 * Открытая в обычном браузере страница работает в демо-режиме с нарисованными снимками: вход подтверждается сам через 3 с.
 */
(function () {
  'use strict';
  const handler = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.photos;
  const native = !!handler;
  const listeners = {};
  const pending = new Map();
  let seq = 0;
  const emit = (t, d) => (listeners[t] || []).forEach(fn => { try { fn(d); } catch (e) { console.error(e); } });

  window.photos = {
    reply(id, r) { const p = pending.get(id); if (p) { pending.delete(id); p(r); } },
    push(t, d) { emit(t, d); }
  };

  // ---------- демо ----------
  function rng(s) { let a = s * 2654435761 >>> 0; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ t >>> 15, t | 1); t ^= t + Math.imul(t ^ t >>> 7, t | 61); return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  function scene(seed) {
    const r = rng(seed + 7), hue = Math.floor(r() * 360), port = seed % 7 === 0, W = port ? 200 : 300, H = port ? 300 : 200;
    const c1 = `hsl(${hue} 55% 30%)`, c2 = `hsl(${(hue + 40) % 360} 80% 62%)`;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W * 4}" height="${H * 4}" viewBox="0 0 ${W} ${H}"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${c1}"/><stop offset="1" stop-color="${c2}"/></linearGradient></defs><rect width="${W}" height="${H}" fill="url(#g)"/><circle cx="${W * (.3 + r() * .4)}" cy="${H * .35}" r="${12 + r() * 14}" fill="hsl(${(hue + 60) % 360} 90% 85%)"/><path d="M0 ${H} L0 ${H * .7} Q${W * .3} ${H * .5} ${W * .6} ${H * .72} T${W} ${H * .65} L${W} ${H}Z" fill="hsl(${hue} 40% 14%)" opacity=".85"/></svg>`;
    return { src: 'data:image/svg+xml;utf8,' + encodeURIComponent(svg), w: W * 4, h: H * 4 };
  }
  const DEMO_PH = []; {
    const r = rng(3); let d = Date.UTC(2026, 11, 18);
    for (let i = 0; i < 128; i++) {
      d -= (r() < .5 ? 0 : Math.ceil(r() * 5)) * 86400000;
      const s = scene(i + 1), iso = new Date(d).toISOString();
      DEMO_PH.push({ id: 'd' + i, t: iso, w: s.w, h: s.h, n: 'IMG_' + (4800 + i * 3) + '.jpg', s: Math.round((2.1 + r() * 5) * 1048576), src: s.src });
    }
  }
  const DEMO_AL = [['Отпуск, Сочи', 0, 30], ['Новый год', 30, 50], ['Дача', 50, 72], ['Семья', 72, 96], ['Горы', 96, 112], ['Дети', 112, 128]]
    .map(([n, a, b], i) => ({ id: 'a' + i, n, c: b - a, cover: 'd' + a, from: DEMO_PH[b - 1].t, to: DEMO_PH[a].t, a, b }));
  const demo = {
    timer: null,
    pairStart() {
      clearTimeout(demo.timer);
      demo.timer = setTimeout(() => emit('pair', { state: 'ok', account: { loggedIn: true, userName: 'Гость', server: 'http://192.168.1.110:3001' } }), 3000);
      return { ok: true, url: 'http://192.168.1.110:8420/pair?t=demo0demo0de#AAAAAAAAAAAAAAAAAAAAAA', address: '192.168.1.110:8420', server: 'http://192.168.1.110:3001' };
    },
    pairCancel() { clearTimeout(demo.timer); return { ok: true }; },
    logout() { return { ok: true, account: { loggedIn: false } }; },
    hidden: new Set(),
    library() {
      const hid = DEMO_AL.filter(a => demo.hidden.has(a.id));
      const photos = DEMO_PH.filter((p, i) => !hid.some(a => i >= a.a && i < a.b));
      return { ok: true, photos, albums: DEMO_AL.map(a => Object.assign({}, a, { hidden: demo.hidden.has(a.id) })), account: { loggedIn: true, userName: 'Гость', server: 'http://192.168.1.110:3001' } };
    },
    setHidden(a) { if (a.hidden) demo.hidden.add(a.id); else demo.hidden.delete(a.id); return demo.library(); },
    hp: new Set(),
    setPhotoHidden(a) { if (a.hidden) demo.hp.add(a.id); else demo.hp.delete(a.id); const l = demo.library(); return { ok: true, commented: a.hidden ? true : null, photos: l.photos.filter(p => !demo.hp.has(p.id)) }; },
    album: a => { const al = DEMO_AL.find(x => x.id === a.id); return { ok: true, photos: al ? DEMO_PH.slice(al.a, al.b).map(p => Object.assign({}, p, { hidden: demo.hp.has(p.id) })) : [] }; },
    // голосовой поиск лаунчера: человек (в демо — каждый пятый снимок), альбом, год
    filter: a => {
      const al = a.album && DEMO_AL.find(x => x.id === a.album);
      let ph = al ? DEMO_PH.slice(al.a, al.b) : DEMO_PH;
      if (a.year) ph = ph.filter(p => p.t.slice(0, 4) === String(a.year));
      if (a.person) ph = ph.filter((p, i) => DEMO_PH.indexOf(p) % 5 === 0);
      return { ok: true, photos: ph.map(p => Object.assign({}, p, { hidden: demo.hp.has(p.id) })) };
    },
    musicKeys: () => ({ ok: true }),
    home: () => ({ ok: true })
  };
  const demoSrc = {}; DEMO_PH.forEach(p => { demoSrc[p.id] = p.src; });

  window.Photos = {
    native,
    boot: window.PHOTOS_BOOT || { native: false, language: (navigator.language || 'ru').slice(0, 2), account: { loggedIn: false, server: '' }, scaleMode: 'adaptive' },
    /* size: thumb (плитка) | preview (на весь экран) */
    imageUrl(id, size) {
      if (!id) return '';
      return native ? 'slimhub-photos://img/' + id + '?s=' + size : (demoSrc[id] || '');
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
