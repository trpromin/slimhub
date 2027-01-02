/* «Музыка» Slimhub: интерфейс по макету «Slimhub: Музыка».
 * Экраны: главная (подборки) и избранное — вкладки сверху; из них открываются список песен, страница подборки,
 * поиск (поле в верхней панели) и очередь. Каждый экран лежит в стопке со своими данными: «Назад» возвращает сразу,
 * на то же место.
 * Управление: стрелки, OK, Back, Menu (верхняя панель); долгое OK на песне — «Нравится», «К альбому», «Повтор».
 * Пуск/пауза и перемотка пульта играют из любого места, поэтому строка плеера фокуса не получает: её кнопки — для мыши.
 * Какой сервис отвечает, интерфейс не знает: он показывает карточки и песни в общем формате (music/providers).
 */
(function () {
  'use strict';
  const M = window.Music;
  const { T, plural } = window.MusicI18n;
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];

  const stage = $('#stage');
  const scaleMode = (window.SlimStage.MODES || []).includes(M.boot.scaleMode) ? M.boot.scaleMode : 'adaptive';
  const fit = () => window.SlimStage.apply(stage, scaleMode);

  // ---------- кнопки (как в «Фотографиях») ----------
  const BACK_KEYS = ['Escape', 'BrowserBack', 'GoBack', 'Back', 'Exit'];
  const BACK_CODES = [166, 461, 10009];
  const isBack = e => BACK_KEYS.includes(e.key) || BACK_CODES.includes(e.keyCode);
  let KEYS = M.boot.keys || { play: ['MediaPlayPause', 'p'], rewind: ['MediaRewind', 'j'], forward: ['MediaFastForward', 'l'] };
  M.on('keys', d => { KEYS = d; });
  const MEDIA_CODES = { play: [179, 415, 19], rewind: [412, 177], forward: [417, 176] };
  const MEDIA_KEYS = { play: ['MediaPlayPause', 'MediaPlay', 'MediaPause', 'MediaStop'], rewind: ['MediaRewind', 'MediaTrackPrevious'], forward: ['MediaFastForward', 'MediaTrackNext'] };
  const normKey = k => (typeof k === 'string' && k.length === 1 ? k.toLowerCase() : k);
  const mediaAct = e => ['play', 'rewind', 'forward'].find(a => (KEYS[a] || []).includes(normKey(e.key)) || MEDIA_KEYS[a].includes(e.key) || MEDIA_CODES[a].includes(e.keyCode));
  M.on('mediakey', d => { if (d && d.key) document.dispatchEvent(new KeyboardEvent('keydown', { key: d.key, bubbles: true, cancelable: true })); });

  // ---------- значки ----------
  const ico = d => `<svg class="svg-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
  const I = {
    gear: ico('M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h0a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h0a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v0a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z'),
    home: ico('M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z'),
    heart: ico('M12 20s-8-5-8-11a4.3 4.3 0 0 1 8-2.2A4.3 4.3 0 0 1 20 9c0 6-8 11-8 11z'),
    search: ico('M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4'),
    mic: ico('M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3'),
    play: ico('M7 4l13 8-13 8z'), pause: ico('M8 5v14M16 5v14'),
    prev: ico('M6 5v14M19 5L9 12l10 7z'), next: ico('M18 5v14M5 5l10 7-10 7z'),
    rep: ico('M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4'),
    rep1: ico('M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4M10.8 10.5l1.7-1v5.2'),
    list: ico('M8 6h13M8 12h13M8 18h13M3 6h1M3 12h1M3 18h1'),
    shuffle: ico('M16 4h4v4M4 20L20 4M20 16v4h-4M14 14l6 6M4 4l5 5'),
    wave: ico('M3 12h2l2-6 4 13 3-10 2 5 1-2h4'),
    album: ico('M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18zM12 10a2 2 0 1 0 0 4a2 2 0 1 0 0-4z'),
    note: ico('M9 18V6l10-2v12M9 18a3 2 0 1 1-6 0 3 2 0 0 1 6 0zM19 16a3 2 0 1 1-6 0 3 2 0 0 1 6 0z'),
    user: ico('M12 4a4 4 0 1 0 0 8a4 4 0 1 0 0-8zM4 21c0-4 3.6-6 8-6s8 2 8 6'),
    plus: ico('M12 5v14M5 12h14'), x: ico('M6 6l12 12M18 6L6 18'),
    re: ico('M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5'),
    plug: ico('M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4'),
    out: ico('M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4M10 17l5-5-5-5M15 12H3')
  };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const tm = s => { s = Math.max(0, Math.floor(s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(s % 60).padStart(2, '0'); };

  // ---------- состояние ----------
  const S = {
    phase: 'boot', login: null, lf: 0,
    prof: M.boot.profiles || { profiles: [], active: '' },
    st: M.boot.state || {},
    stack: [],                 // экраны: {type, kind, id, title, data, err, busy, f — где фокус, top — прокрутка}
    top: false, topIdx: 0,     // фокус на верхней панели
    sheet: null, opt: 0,       // шторка: {title, sub, items}
    q: ''
  };
  const cur = () => S.stack[S.stack.length - 1];
  const caps = () => (S.prof.profiles.find(p => p.active) || {}).caps || { home: true, library: true, search: true, like: true };
  // Сервис песни — подписью, когда этого требуют его правила (caps credit)
  const credit = t => { const p = t && S.prof.profiles.find(x => x.id === t.p); return p && p.caps && p.caps.credit ? p.service : ''; };

  function loading(on) { $('#cload').classList.toggle('on', !!on); }
  let toastT = 0;
  function toast(text, err) {
    const el = $('#toast'); el.textContent = text; el.classList.toggle('err', !!err); el.classList.add('on');
    clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('on'), err ? 6000 : 3000);
  }
  const ERR = {
    network: 'Музыкальный сервис не отвечает. Проверьте интернет и VPN.', auth: 'Сеанс истёк, войдите снова.',
    forbidden: 'Сервис не дал доступ. Возможно, запись недоступна в вашей стране или без подписки.', not_found: 'Не найдено: возможно, запись удалена из сервиса.',
    no_module: 'Модуль музыкального сервиса не установлен. Запустите install.sh ещё раз.', no_mpv: 'Плеер mpv не установлен. Запустите install.sh ещё раз.',
    limit: 'Слишком много запросов к музыкальному сервису. Попробуйте позже.', phone_port: 'Не удалось открыть страницу для телефона. Перезапустите «Музыку».',
    pair: 'Плеер Spotify ждёт входа: выберите «Slimhub» в списке устройств приложения Spotify и включите песню снова.',
    soloist: 'Плеер Spotify закрылся. Включите песню ещё раз.', expired_build: 'Плеер Spotify устарел, а новую версию скачать не удалось. Проверьте интернет.',
    empty: 'Здесь пока пусто.', play: 'Запись не воспроизводится.', server: 'Музыкальный сервис ответил ошибкой. Попробуйте позже.'
  };
  const errText = r => T(ERR[r && r.code] || 'Что-то пошло не так.');

  // ================= обложки и карточки =================
  const hue = s => { let h = 7; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h % 360; };
  const KIND_ICO = { radio: I.wave, likes: I.heart, album: I.album, artist: I.user, playlist: I.list, tag: I.note, track: I.note };
  function cov(o, kind, size) {
    const h = hue(o.title), url = M.imageUrl(o.p || S.prof.active, o.cover, size || 200);
    return `<span class="cov" style="background:linear-gradient(135deg,hsl(${h} 50% 38%),hsl(${(h + 70) % 360} 45% 15%))">${KIND_ICO[kind] || I.note}${url ? `<img src="${esc(url)}" alt="" loading="lazy" onerror="this.remove()">` : ''}</span>`;
  }
  const cardHtml = (c, key) => `<button class="card" data-k="${key}">${cov(c, c.kind)}<b>${esc(c.title)}</b><small>${esc(c.sub)}</small></button>`;
  const secHtml = (s, i) => `<div class="sec">${s.title ? `<div class="cap">${esc(s.title)}</div>` : ''}<div class="row">${s.items.map((c, j) => cardHtml(c, `c${i}.${j}`)).join('')}</div></div>`;
  const lineHtml = (t, i) => `<button class="line" data-k="t${i}"><span class="n">${i + 1}</span><span class="t">${esc(t.title)}</span><span class="a">${esc(t.artist)}</span><span class="h">${t.liked ? I.heart : ''}</span><span class="d">${t.dur ? tm(t.dur) : ''}</span></button>`;
  const listHtml = ts => `<div class="list">${ts.map(lineHtml).join('')}</div>`;

  // ================= экраны =================
  const songs = scr => (scr && scr.data && scr.data.tracks) || [];
  const isList = scr => scr.type === 'queue' || (scr.type === 'open' && scr.kind !== 'tag' && !(scr.data && scr.data.sections));

  function sumText(ts) {
    const sec = ts.reduce((a, t) => a + (t.dur || 0), 0), n = plural(ts.length, '{n} песня', '{n} песни', '{n} песен');
    const h = Math.floor(sec / 3600), m = Math.max(1, Math.round(sec % 3600 / 60));
    return sec ? n + ' · ' + (h ? T('{h} ч {m} мин', { h, m }) : T('{m} мин', { m })) : n;
  }

  const NONE = { none: '<circle cx="10.500" cy="10.500" r="7"/><path d="M15.700 15.700L21 21M8 8l5 5M13 8l-5 5"/>', heart: '<path d="M12 20s-8-5-8-11a4.300 4.300 0 0 1 8-2.200A4.300 4.300 0 0 1 20 9c0 6-8 11-8 11z"/>' };
  const noneHtml = (ico, title, text, btns) => `<div class="none"><svg viewBox="0 0 24 24" aria-hidden="true">${NONE[ico]}</svg><b role="status">${esc(title)}</b><span>${text.map(esc).join('<br>')}</span><div class="nbtns">${btns.map(b => `<button class="btn" data-k="${b[0]}">${b[1]}${esc(b[2])}</button>`).join('')}</div></div>`;
  function bodyHtml(scr) {
    if (scr.err) return `<div class="msg"><b>${esc(T('Не удалось загрузить'))}</b><span>${esc(scr.err)}</span><button class="btn" data-k="retry">${I.re}${esc(T('Повторить'))}</button></div>`;
    if (!scr.data) return '<div class="spin" role="status"></div>';
    const d = scr.data;
    if (isList(scr)) {
      const ts = d.tracks, title = scr.type === 'queue' ? d.title || T('Очередь') : d.title;
      const cover = scr.type === 'queue' ? S.st.track || { title } : { title, cover: d.cover };
      const buttons = scr.type === 'queue' ? '' : `<button class="pill" data-k="bplay">${I.play}${esc(T('Слушать'))}</button><button class="pill" data-k="bshuf">${I.shuffle}${esc(T('Перемешать'))}</button>`;
      return `<div class="side">${cov(cover, scr.type === 'queue' ? 'track' : scr.kind, 400)}<h2>${esc(title)}</h2><p>${d.sub ? esc(d.sub) + '<br>' : ''}${esc(ts.length ? sumText(ts) : T('Здесь пока пусто.'))}</p>${ts.length ? buttons : ''}</div><div class="songs">${listHtml(ts)}</div>`;
    }
    const secs = (d.sections || []).map(secHtml).join('');
    if (scr.type === 'search') {
      if (!secs && !d.tracks.length) return noneHtml('none', T('Ничего не найдено'), [T('По запросу «{q}» ничего нет.', { q: scr.q }), T('Проверьте запрос или попробуйте короче.')], [['efind', I.search, T('Изменить запрос')], ['ehome', I.home, T('Главная')]]);
      return (d.tracks.length ? `<div class="sec"><div class="cap">${esc(T('Песни'))}</div>${listHtml(d.tracks.slice(0, 5))}</div>` : '') + secs +
        (d.tracks.length > 5 ? `<div class="sec"><div class="cap">${esc(T('Ещё песни'))}</div><div class="list">${d.tracks.slice(5).map((t, i) => lineHtml(t, i + 5)).join('')}</div></div>` : '');
    }
    if (!secs && scr.type === 'fav') return noneHtml('heart', T('В избранном пока пусто'), [T('Отмечайте песни сердечком — они появятся здесь.')], [['ehome', I.home, T('Главная')]]);
    return secs || `<div class="msg"><b>${esc(T('Здесь пока пусто.'))}</b></div>`;
  }

  /* Перерисовать экран. Верхняя панель и строка плеера живут отдельно: поле поиска не теряет курсор. */
  function render() {
    const scr = cur(); if (!scr) return;
    const m = $('#main');
    m.classList.toggle('split', isList(scr) && !!scr.data && !scr.err);
    m.innerHTML = bodyHtml(scr);
    const sc = scroller(); if (scr.top) sc.scrollTop = scr.top;
    marks(); renderTop(); renderFoot(); focusMain(scr.f);
  }
  const scroller = () => $('#main .songs') || $('#main');

  function renderTop() {
    const root = S.stack[0] || {};
    $('#tabH').classList.toggle('on', root.type === 'home'); $('#tabF').classList.toggle('on', root.type === 'fav');
    $('#tabF').hidden = !caps().library; $('#find').hidden = !caps().search; $('#mic').hidden = !M.boot.voice || caps().voice === false;
    const p = S.prof.profiles.find(x => x.active);
    $('#who').textContent = p ? p.name : '';
    markTop();
  }
  function renderFoot() {
    const scr = cur(), line = isList(scr) || scr.type === 'search' && !(scr.data && !songs(scr).length), h = (k, t) => `<span><b>${k}</b>${esc(t)}</span>`;
    $('#foot').innerHTML = h('← → ↑ ↓', T('выбор')) + h('OK', line ? T('играть') : T('открыть')) + (line ? h(esc(T('OK·удерж.')), T('меню песни')) : '') +
      h('Play/Pause', T('пауза')) + h('« »', T('песня назад и вперёд')) + h('Back', S.stack.length > 1 || S.stack[0].type !== 'home' ? T('назад') : T('главная')) + h('Home', T('главная'));
  }

  /* Играющая песня и отметки «Нравится» — без перерисовки списка. */
  const same = (a, b) => !!a && !!b && a.id === b.id && a.p === b.p;
  function marks() {
    const scr = cur(), ts = songs(scr), t = S.st.track;
    let done = false;
    $$('#main .line').forEach(el => {
      const i = +el.dataset.k.slice(1), x = ts[i]; if (!x) return;
      const on = scr.type === 'queue' ? i === S.st.idx : !done && same(x, t);
      if (on) done = true;
      const was = el.classList.contains('cur'), want = on ? (S.st.playing ? 'play' : 'pause') : '';
      if (was !== on || el.dataset.m !== want) { el.classList.toggle('cur', on); el.dataset.m = want; el.querySelector('.n').innerHTML = on ? (S.st.playing ? I.play : I.pause) : i + 1; }
      if (same(x, t) && !!x.liked !== !!t.liked) { x.liked = t.liked; el.querySelector('.h').innerHTML = x.liked ? I.heart : ''; }
    });
  }

  // ---------- загрузка ----------
  async function fetchScr(scr) {
    if (scr.type === 'home') return M.call('home');
    if (scr.type === 'fav') return M.call('library');
    if (scr.type === 'queue') return M.call('queue');
    if (scr.type === 'search') return M.call('search', { query: scr.q });
    return M.call('open', { kind: scr.kind, id: scr.id });
  }
  // Главная, избранное, плейлисты, альбомы, исполнители: сначала сохранённое (кэш на диске), свежее приходит следом
  const cacheKey = scr => (scr.type === 'home' ? { what: 'home' } : scr.type === 'fav' ? { what: 'library' }
    : scr.type === 'open' ? { what: 'open', kind: scr.kind, id: scr.id } : null);
  async function load(scr) {
    const tok = scr.tok = (scr.tok || 0) + 1;
    scr.err = ''; if (!scr.keep) scr.data = null;
    if (cur() === scr) render();
    const ck = !scr.data && cacheKey(scr);
    if (ck) {
      const c = await M.call('cached', ck);
      if (scr.tok === tok && c && c.ok && !scr.data) { scr.data = c; if (cur() === scr && S.phase === 'lib') render(); }
    }
    const r = await fetchScr(scr);
    if (scr.tok !== tok) return;
    if (r.ok) scr.data = r; else if (scr.data && scr.data.cached) { /* сервис не ответил: остаётся сохранённое */ } else { scr.err = errText(r); scr.data = null; }
    if (cur() === scr && S.phase === 'lib') render();
    // «Включи …» голосом: найденное сразу играет с первой песни
    if (scr.type === 'search' && S.autoPlay && S.autoPlay === scr.q) {
      S.autoPlay = null;
      if (r.ok && songs(scr).length) playFrom(scr, 0); else if (r.ok) toast(T('Песен по запросу «{q}» не нашлось', { q: scr.q }), true);
    }
  }
  function remember() { const scr = cur(); if (scr) scr.top = scroller().scrollTop; }
  function push(scr) { remember(); S.stack.push(scr); topOff(); load(scr); }
  function pop() { S.stack.pop(); render(); }
  const roots = {};
  function tab(type) {
    remember(); setQuery('');
    const scr = roots[type] || (roots[type] = { type });
    S.stack = [scr];
    if (scr.data) render(); else load(scr);
  }
  function resetRoots() { delete roots.home; delete roots.fav; }

  function openCard(c) {
    if (c.kind === 'radio') { M.call('radio', { id: c.id, title: c.title }).then(r => { if (!r.ok) toast(errText(r), true); }); return; }
    push({ type: 'open', kind: c.kind, id: c.id });
  }
  function playFrom(scr, index, shuffle) {
    M.call('play', { tracks: songs(scr), index, shuffle: !!shuffle }).then(r => { if (!r.ok) toast(errText(r), true); });
  }

  // ================= поиск =================
  const SEARCH_MIN = 2, SEARCH_WAIT = 450;
  let searchT = 0;
  const normQ = s => s.replace(/\s+/g, ' ').trim();
  function setQuery(v) { S.q = v; if ($('#q').value !== v) $('#q').value = v; clearTimeout(searchT); }
  function onInput() {
    S.q = $('#q').value; clearTimeout(searchT);
    if (normQ(S.q).length >= SEARCH_MIN) searchT = setTimeout(runSearch, SEARCH_WAIT);
    else if (!normQ(S.q) && cur().type === 'search') pop();
  }
  function runSearch() {
    clearTimeout(searchT);
    const q = normQ(S.q); if (!q || S.phase !== 'lib') return;
    let scr = cur();
    if (scr.type === 'search') { if (scr.q === q && !scr.err) return; Object.assign(scr, { q, f: '', top: 0 }); }
    else { remember(); scr = { type: 'search', q }; S.stack.push(scr); }
    load(scr);
  }
  const typing = () => document.activeElement === $('#q');
  // Голосовой поиск лаунчера ({text, play}): поиск ведёт себя так же, как после набора; play — сразу включить найденное.
  // Пустой текст с play («включи музыку») — первый поток главной («Моя волна»). До входа и библиотеки команда ждёт.
  M.on('voiceText', d => { if (!d) return; if (S.phase !== 'lib') { S.voiceWait = d; return; } runVoice(d); });
  function runVoice(d) {
    closeSheet();
    const act = S.prof.profiles.find(p => p.active);
    if (caps().voice === false) { toast(T('Правила {s} не разрешают управление голосом.', { s: act ? act.service : '' }), true); return; }
    const q = normQ(String(d.text || '').slice(0, 200));
    if (q || !d.play) closeNow();           // поиск: развёрнутый плеер сворачивается, иначе результатов не видно
    if (!q) { if (d.play) playWave(); else tab('home'); return; }
    S.autoPlay = d.play ? q : null;
    setQuery(q); topOff(); runSearch();
  }
  async function playWave() {
    const home = roots.home && roots.home.data ? roots.home.data : await M.call('home');
    const c = ((home && home.sections) || []).flatMap(s => s.items || []).find(x => x.kind === 'radio');
    if (c) openCard(c); else tab('home');
  }

  // ================= строка плеера =================
  function renderBar() {
    const s = S.st, t = s.track;
    $('#lib').classList.toggle('nobar', !t);
    if (!t) return;
    const key = t.p + '|' + t.id;
    if ($('#pbar').dataset.t !== key) { $('#pbar').dataset.t = key; $('#pcov').innerHTML = cov(t, 'track'); }
    $('#pt').textContent = t.title;
    $('#pa').textContent = [credit(t), t.artist, s.radio ? '' : T('{i} из {n}', { i: s.idx + 1, n: s.len })].filter(Boolean).join(' · ');
    const btn = (id, i, label) => { const b = $(id); b.innerHTML = i; b.setAttribute('aria-label', label); };
    btn('#bprev', I.prev, T('Предыдущая песня')); btn('#bnext', I.next, T('Следующая песня'));
    btn('#bplay', s.playing ? I.pause : I.play, s.playing ? T('Пауза') : T('Играть'));
    btn('#blike', I.heart, t.liked ? T('Убрать из избранного') : T('Нравится')); $('#blike').classList.toggle('liked', !!t.liked);
    btn('#bshuf', I.shuffle, shufText()); $('#bshuf').classList.toggle('on', !!s.shuffle); $('#bshuf').hidden = !!s.radio;
    btn('#brep', repIco(), repText()); $('#brep').classList.toggle('on', s.repeat !== 'off');
    btn('#bqueue', I.list, T('Очередь'));
    renderPos();
    if (S.np) renderNow();
  }
  function renderPos() {
    const s = S.st;
    $('#ppos').textContent = tm(s.pos); $('#pdur').textContent = tm(s.dur);
    $('#pfill').style.width = (s.dur ? Math.min(100, s.pos / s.dur * 100) : 0) + '%';
    if (S.np) { $('#nppos').textContent = tm(s.pos); $('#npdur').textContent = tm(s.dur); $('#npfill').style.width = $('#pfill').style.width; }
  }

  // ---------- развёрнутый плеер: открывается удержанием OK на любом месте экрана ----------
  // Слева обложка и кнопки, справа список воспроизведения. ← → — между кнопками, ↑ ↓ — в список и по нему, ← из списка — к
  // кнопкам, OK — нажать или перейти к песне, удержание OK — в избранное (песня под фокусом в списке, иначе та, что играет),
  // Back — закрыть. Музыка играет дальше; кнопки пульта (пуск, перемотка) работают как везде.
  const NPC = () => [
    ['prev', I.prev, T('Предыдущая песня'), () => media('rewind')],
    ['play', S.st.playing ? I.pause : I.play, S.st.playing ? T('Пауза') : T('Играть'), () => media('play')],
    ['next', I.next, T('Следующая песня'), () => media('forward')],
    ['like', I.heart, S.st.track && S.st.track.liked ? T('Убрать из избранного') : T('Нравится'), () => S.st.track && like(S.st.track, !S.st.track.liked)],
    ['rep', repIco(), repText(), repeat]]
    .concat(S.st.radio ? [] : [['shuf', I.shuffle, shufText(), shuffle]]);      // у «Моей волны» порядок выбирает сервис
  function openNow() {
    if (!S.st.track || S.np) return false;
    S.np = true; S.npf = 1; S.npz = 'c'; S.npi = S.st.idx || 0; S.npQ = [];
    $('#np').classList.add('on'); $('#np').dataset.t = ''; renderNow();
    return true;
  }
  function closeNow() { S.np = false; $('#np').classList.remove('on'); resetShift(); }
  // Страница никогда не прокручивается целиком: если что-то сдвинуло окно (фокус, scrollIntoView), возвращаем на место
  function resetShift() { for (const e of [document.documentElement, document.body, $('#np'), $('#lib')]) if (e && (e.scrollTop || e.scrollLeft)) { e.scrollTop = 0; e.scrollLeft = 0; } }
  function loadNowQueue() {
    M.call('queue').then(r => { if (!S.np || !r || !r.ok) return; S.npQ = r.tracks || []; if (S.npz === 'q') S.npi = Math.min(S.npi, Math.max(0, S.npQ.length - 1)); renderQueue(true); });
  }
  function renderQueue(scroll) {
    const box = $('#npql'), cur = S.st.idx;
    $('#npqh').textContent = T('Далее') + (S.npQ.length ? ' · ' + S.npQ.length : '');
    box.innerHTML = S.npQ.map((t, i) => `<button class="nprow${i === cur ? ' cur' : ''}${S.npz === 'q' && i === S.npi ? ' f' : ''}" data-i="${i}" tabindex="-1">`
      + `<span class="n">${i === cur ? (S.st.playing ? I.play : I.pause) : i + 1}</span><span class="t">${esc(t.title)}</span><span class="a">${esc(t.artist || '')}</span><span class="h">${t.liked ? I.heart : ''}</span></button>`).join('')
      || `<div class="npempty">${esc(T('Очередь пуста'))}</div>`;
    box.querySelectorAll('.nprow').forEach(b => { b.onclick = () => { M.call('jump', { index: +b.dataset.i }); }; });
    // Прокручивается только сам список: scrollIntoView сдвигал и окно целиком (оно overflow: hidden, вернуть его нечем)
    if (scroll) { const el = box.querySelector(S.npz === 'q' ? '.nprow.f' : '.nprow.cur'); if (el) box.scrollTop = el.offsetTop - (box.clientHeight - el.offsetHeight) / 2; }
  }
  function renderNow() {
    const s = S.st, t = s.track;
    if (!t) return closeNow();
    const key = t.p + '|' + t.id, np = $('#np');
    if (np.dataset.t !== key) {
      np.dataset.t = key; $('#npcov').innerHTML = cov(t, 'track', 640);
      const h = hue(t.title); $('#npbg').style.background = `radial-gradient(110% 90% at 15% 10%,hsl(${h} 30% 30%),#262932 65%)`;
      loadNowQueue();
    }
    $('#npt').textContent = t.title;
    $('#npa').textContent = [t.artist, t.album].filter(Boolean).join(' · ');
    $('#npn').textContent = [credit(t), s.radio ? T('Моя волна') : T('{i} из {n}', { i: s.idx + 1, n: s.len })].filter(Boolean).join(' · ');
    $('#nppos').textContent = tm(s.pos); $('#npdur').textContent = tm(s.dur);
    $('#npfill').style.width = (s.dur ? Math.min(100, s.pos / s.dur * 100) : 0) + '%';
    const ctl = $('#npctl'), list = NPC(), on = { rep: s.repeat !== 'off', shuf: !!s.shuffle };
    S.npf = Math.min(S.npf, list.length - 1);
    ctl.innerHTML = list.map((c, i) => `<button class="npb${S.npz === 'c' && i === S.npf ? ' f' : ''}${c[0] === 'play' ? ' big' : ''}${on[c[0]] ? ' on' : ''}${c[0] === 'like' && t.liked ? ' liked' : ''}" data-i="${i}" aria-label="${esc(c[2])}" tabindex="-1">${c[1]}</button>`).join('');
    ctl.querySelectorAll('button').forEach(b => { b.onclick = () => { S.npz = 'c'; S.npf = +b.dataset.i; list[S.npf][3](); renderNow(); }; });
    renderQueue(false);
    $('#npfoot').innerHTML = `<span><b>← →</b>${esc(T('выбор'))}</span><span><b>↑ ↓</b>${esc(T('список'))}</span><span><b>OK</b>${esc(T('нажать'))}</span>${caps().like ? `<span><b>${esc(T('OK·удерж.'))}</b>${esc(T('избранное'))}</span>` : ''}<span><b>Back</b>${esc(T('закрыть'))}</span>`;
  }
  function npKey(k, press, e) {
    if (isBack(e)) return closeNow();
    const n = NPC().length, q = S.npQ || [];
    if (S.npz === 'c') {
      if (k === 'ArrowLeft') S.npf = Math.max(0, S.npf - 1);
      else if (k === 'ArrowRight') S.npf = Math.min(n - 1, S.npf + 1);
      else if ((k === 'ArrowDown' || k === 'ArrowUp') && q.length) { S.npz = 'q'; S.npi = Math.min(Math.max(0, S.st.idx || 0), q.length - 1); renderNow(); return renderQueue(true); }
      else if (press) return npOk(S.st.track, () => { NPC()[S.npf][3](); renderNow(); });
    } else {
      if (k === 'ArrowUp') S.npi = Math.max(0, S.npi - 1);      // из списка к кнопкам — только ←
      else if (k === 'ArrowDown') S.npi = Math.min(q.length - 1, S.npi + 1);
      else if (k === 'ArrowLeft') S.npz = 'c';
      else if (press) { const index = S.npi; return npOk(q[index], () => M.call('jump', { index })); }
    }
    renderNow(); renderQueue(true);
  }

  // Короткое OK — по отпусканию клавиши, удержание — добавить песню в избранное или убрать
  function npOk(t, short) {
    if (ok) return;
    const p = ok = { el: null, short, t: setTimeout(() => { p.short = null; if (S.np && t && caps().like) like(t, !t.liked); }, LONG_OK) };
  }

  M.on('state', d => {
    const old = S.st; S.st = d;
    if (S.phase !== 'lib') return;
    renderBar();
    const scr = cur(), mixed = !!old.shuffle !== !!d.shuffle;
    if (mixed && S.np) loadNowQueue();
    if (scr && scr.type === 'queue' && (mixed || old.len !== d.len || !same(old.track, d.track))) { scr.keep = true; remember(); load(scr); } else marks();
  });
  // Окно снова на экране: в фоне секунды не приходили
  M.on('activated', async () => { const r = await M.call('state'); if (r.ok) { S.st = r; if (S.phase === 'lib') { renderBar(); marks(); } } });
  M.on('pos', d => { S.st.pos = d.pos; S.st.dur = d.dur; if (S.phase === 'lib') renderPos(); });
  M.on('error', d => {
    toast(d.code === 'preview' ? T('«{t}»: без подписки доступен только отрывок.', { t: d.title }) : (d.title ? '«' + d.title + '». ' : '') + errText(d), d.code !== 'preview');
  });
  function like(t, on) {
    M.call('like', { track: t, on }).then(r => {
      if (!r.ok) { toast(errText(r), true); return; }
      (S.npQ || []).forEach(x => { if (same(x, t)) x.liked = on; });
      if (S.np) renderNow();
      [...new Set(S.stack.concat(Object.values(roots)))].forEach(s => songs(s).forEach(x => { if (same(x, t)) x.liked = on; }));
      $$('#main .line').forEach(el => { const x = songs(cur())[+el.dataset.k.slice(1)]; if (same(x, t)) el.querySelector('.h').innerHTML = on ? I.heart : ''; });
      toast(on ? T('Добавлено в избранное') : T('Убрано из избранного'));
    });
  }
  const REP = { off: 'выключен', all: 'весь список', one: 'одна песня' };
  const repIco = () => (S.st.repeat === 'one' ? I.rep1 : I.rep);
  const repText = () => T('Повтор: {v}', { v: T(REP[S.st.repeat] || REP.off) });
  const shufText = () => T('Перемешивание: {v}', { v: S.st.shuffle ? T('включено') : T('выключено') });
  // значок меняется по ответу команды, не дожидаясь события state
  function repeat() { M.call('repeat').then(r => { if (!r.ok || !r.repeat) return; S.st.repeat = r.repeat; renderBar(); toast(repText()); }); }
  function shuffle() { M.call('shuffle').then(r => { if (!r.ok) return; if (!!S.st.shuffle !== r.shuffle) { S.st.shuffle = r.shuffle; renderBar(); if (S.np) loadNowQueue(); } toast(shufText()); }); }
  function openQueue() { if (cur().type !== 'queue') push({ type: 'queue', f: 't' + S.st.idx }); }
  const media = a => { if (S.st.track) M.call(a === 'play' ? 'toggle' : a === 'rewind' ? 'prev' : 'next'); };

  // ================= фокус =================
  /* В основной части фокус ходит по видимым кнопкам: ←/→ — по своей строке, ↑/↓ — в ближайшую строку. */
  const items = () => $$('#main [data-k]');
  const focused = () => $('#main .f');
  function focusMain(key) {
    const el = (key && $(`#main [data-k="${key}"]`)) || $('#main .line') || items()[0];
    setFocus(el);
  }
  function setFocus(el) {
    $$('#main .f').forEach(x => x.classList.remove('f'));
    if (!el) return;
    el.classList.add('f'); cur().f = el.dataset.k; if (el.matches('.line')) cur().line = el.dataset.k;
    const sec = el.closest('.sec'), sc = scroller();
    if (sec && !sec.previousElementSibling && (!el.matches('.line') || !el.previousElementSibling)) sc.scrollTop = 0;   // к первому ряду — вместе с заголовком
    else if (sec && !el.matches('.line')) sec.scrollIntoView({ block: 'nearest' });
    el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  function near(from, dir) {
    if (from.matches('.line') && (dir === 'ArrowUp' || dir === 'ArrowDown')) {      // длинный список: соседняя строка без замеров
      const s = dir === 'ArrowDown' ? from.nextElementSibling : from.previousElementSibling;
      if (s) return s;
    }
    const a = from.getBoundingClientRect(), row = from.closest('.row'), hor = dir === 'ArrowLeft' || dir === 'ArrowRight', sg = dir === 'ArrowRight' || dir === 'ArrowDown' ? 1 : -1;
    if (dir === 'ArrowRight' && from.closest('.side') && cur().line) return $(`#main [data-k="${cur().line}"]`);      // от кнопок — к прежней песне
    if (hor && row) return sg > 0 ? from.nextElementSibling : from.previousElementSibling;
    let best = null, bv = Infinity;
    for (const el of items()) {
      if (el === from) continue;
      const b = el.getBoundingClientRect(), dx = (b.left + b.right - a.left - a.right) / 2, dy = (b.top + b.bottom - a.top - a.bottom) / 2;
      if (hor) { if (dx * sg <= 1 || b.right > a.left && b.left < a.right) continue; }
      else if ((sg > 0 ? b.top - a.bottom : a.top - b.bottom) < -2 || (b.left >= a.right || b.right <= a.left) && !el.closest('.row')) continue;
      const v = hor ? Math.abs(dy) + Math.abs(dx) / 10 : Math.abs(dy) * 4 + Math.abs(dx);
      if (v < bv) { bv = v; best = el; }
    }
    return best;
  }
  const topEls = () => [$('#tabH'), $('#tabF'), $('#find'), $('#mic'), $('#gear')].filter(e => !e.hidden);
  function markTop() {
    topEls().forEach((el, i) => el.classList.toggle('f', S.top && i === S.topIdx));
    $('#main').classList.toggle('off', S.top || !!S.sheet);
  }
  function topOn(i) {
    const els = topEls(), on = els.findIndex(e => e.classList.contains('on'));
    S.top = true; S.topIdx = i != null ? i : cur().type === 'search' ? els.indexOf($('#find')) : Math.max(0, on); markTop();
  }
  function topOff() { S.top = false; $('#q').blur(); markTop(); }
  function topAct(el) {
    if (el === $('#tabH')) { topOff(); tab('home'); } else if (el === $('#tabF')) { topOff(); tab('fav'); }
    else if (el === $('#find')) { if (window.SlimInputGate) window.SlimInputGate.activate($('#q')); else $('#q').focus(); }
    else if (el === $('#mic')) M.call('voice');
    else if (el === $('#gear')) openProfiles();
  }

  // ---------- нажатие ----------
  function cardOf(key) { const [s, i] = key.slice(1).split('.').map(Number); return cur().data.sections[s].items[i]; }
  function act(el) {
    const k = el.dataset.k, scr = cur();
    if (k === 'retry') return load(scr);
    if (k === 'ehome') return tab('home');
    if (k === 'efind') { topOn(topEls().indexOf($('#find'))); $('#q').focus(); return $('#q').select(); }
    if (k === 'bplay') return playFrom(scr, 0);
    if (k === 'bshuf') return playFrom(scr, 0, true);
    if (k[0] === 'c') return openCard(cardOf(k));
    const i = +k.slice(1), t = songs(scr)[i];
    if (!t) return;
    if (scr.type === 'queue' ? i === S.st.idx : el.classList.contains('cur')) return void M.call('toggle');     // OK на играющей песне — пауза
    if (scr.type === 'queue') return void M.call('jump', { index: i });
    playFrom(scr, i);
  }

  // ================= шторка: меню песни и профили =================
  function openSheet(sh) { if (S.np) return; S.sheet = sh; S.opt = sh.opt || 0; renderSheet(); $('#scrim').classList.add('on'); $('#sheet').classList.add('on'); markTop(); }
  function closeSheet() { if (!S.sheet) return; S.sheet = null; $('#scrim').classList.remove('on'); $('#sheet').classList.remove('on'); markTop(); }
  function renderSheet() {
    const sh = S.sheet;
    $('#shname').textContent = sh.title; $('#shsub').textContent = sh.sub || '';
    $('#opts').innerHTML = sh.items.map((m, i) => `<button class="opt${i === S.opt ? ' f' : ''}" data-o="${i}"${m.radio != null ? ` role="radio" aria-checked="${!!m.radio}"` : ''}><span class="ico">${m.ico}</span><span class="l"><b>${esc(m.l)}</b>${m.sub ? `<small>${esc(m.sub)}</small>` : ''}</span>${m.radio != null ? `<span class="radio${m.radio ? ' on' : ''}"></span>` : ''}</button>`).join('');
  }
  const CANCEL = () => ({ ico: I.x, l: T('Отмена'), go: () => {} });
  function songMenu(el) {
    const i = +el.dataset.k.slice(1), t = songs(cur())[i]; if (!t) return;
    const list = [CANCEL()];
    if (caps().like) list.push({ ico: I.heart, l: t.liked ? T('Убрать') : T('Нравится'), sub: t.liked ? T('из избранного') : T('добавить в избранное'), go: () => like(t, !t.liked) });
    if (t.albumId && t.p === S.prof.active && !(cur().kind === 'album' && cur().id === t.albumId)) list.push({ ico: I.album, l: T('К альбому'), sub: t.album, go: () => push({ type: 'open', kind: 'album', id: t.albumId }) });
    list.push({ ico: repIco(), l: T('Повтор'), sub: T(REP[S.st.repeat] || REP.off), go: repeat });
    if (S.st.track && !S.st.radio) list.push({ ico: I.shuffle, l: T('Перемешать'), sub: S.st.shuffle ? T('включено') : T('выключено'), go: shuffle });
    if (S.st.len && cur().type !== 'queue') list.push({ ico: I.list, l: T('Очередь'), sub: plural(S.st.len, '{n} песня', '{n} песни', '{n} песен'), go: openQueue });
    openSheet({ title: t.title, sub: [t.artist, t.album].filter(Boolean).join(' · '), opt: 1, items: list });
  }
  function openProfiles() {
    const ps = S.prof.profiles, act = ps.find(p => p.active);
    const several = new Set(ps.map(p => p.type)).size > 1;
    const sub = act ? [T('Профиль') + ': ' + act.name, act.service].filter(Boolean).join(' · ') : '';
    openSheet({ title: T('Настройки'), sub, opt: 1 + Math.max(0, ps.indexOf(act)), items: [
      CANCEL(),
      ...ps.map(p => ({ ico: I.user, l: p.name, sub: p.loggedIn ? (several ? p.service : '') : T('нужен вход'), radio: p.active, go: () => (p.loggedIn ? switchTo(p.id) : startLogin(p.id)) })),
      { ico: I.plus, l: T('Добавить'), sub: T('профиль по QR-коду'), go: addProfile },
      { ico: I.plug, l: T('Сервисы'), sub: T('подключить или отключить'), go: openMods },
      { ico: I.re, l: T('Обновить'), sub: T('загрузить списки заново'), go: refresh },
      ...(act ? [{ ico: I.out, l: T('Выйти'), sub: act.name, go: () => confirmOut(act) }] : [])] });
  }
  function confirmOut(p) {
    openSheet({ title: T('Выйти из профиля «{n}»?', { n: p.name }), sub: T('Избранное останется в музыкальном сервисе.'), items: [
      { ico: I.x, l: T('Отмена'), go: () => {} },
      { ico: I.out, l: T('Выйти'), go: async () => { const r = await M.call('profileRemove', { id: p.id }); if (r.ok) { S.prof = r; r.profiles.length ? afterLogin() : openMods(); } } }] });
  }
  // Подключён один сервис — сразу вход в него; несколько — выбор в окне «Сервисы»
  async function addProfile() {
    const r = await M.call('modules'), on = r.ok ? r.modules.filter(m => m.on) : [];
    if (on.length === 1) startLogin('', on[0].type); else openMods();
  }
  async function switchTo(id) {
    if (id === S.prof.active) return;
    const r = await M.call('profileSwitch', { id });
    if (r.ok) { S.prof = r; afterLogin(); }
  }
  function refresh() { const t = S.stack[0].type; resetRoots(); tab(t); }
  function optAct(i) { const m = S.sheet && S.sheet.items[i]; if (!m) return; closeSheet(); m.go(); }

  // ================= сервисы =================
  /* Строка — переключатель (OK), кнопка справа — вход. Без единого входа «Музыка» открывается этим окном. */
  async function openMods() {
    const from = S.phase === 'mods' ? S.mods : null;
    S.phase = 'mods'; S.mods = from || { list: [], r: 0, c: 0, was: S.prof.active };
    loading(false); closeSheet(); closeNow(); showScreen('mods'); renderMods();
    const r = await M.call('modules');
    if (S.phase !== 'mods') return;
    S.mods.list = r.ok ? r.modules : [];
    if (!from) { const i = S.mods.list.findIndex(m => m.on); S.mods.r = Math.max(0, i); S.mods.c = i >= 0 && !anyIn() ? 1 : 0; }
    renderMods();
  }
  const anyIn = () => S.prof.profiles.some(p => p.loggedIn);
  function renderMods() {
    const m = S.mods;
    $('#mtitle').textContent = T('Музыкальные сервисы');
    $('#mlead').textContent = anyIn() ? T('Отключённый сервис исчезает из «Музыки», вход в него сохраняется.') : T('Подключите сервис и войдите в него с телефона.');
    $('#mlist').innerHTML = m.list.map((x, i) => `<div class="mod"><button class="mrow${m.r === i && !m.c ? ' f' : ''}" data-m="${i}.0" role="switch" aria-checked="${x.on}">${I.note}<span class="l"><b>${esc(x.title)}</b><small>${esc(x.about)}</small></span>`
      + `<span class="st">${esc(!x.on ? T('отключён') : x.profiles ? plural(x.profiles, '{n} профиль', '{n} профиля', '{n} профилей') : T('нужен вход'))}</span><span class="sw${x.on ? ' on' : ''}"></span></button>`
      + `${x.on ? `<button class="btn${m.r === i && m.c ? ' f' : ''}" data-m="${i}.1">${I.plus}${esc(x.profiles ? T('Добавить профиль') : T('Войти'))}</button>` : ''}</div>`).join('');
    $('#mclose').textContent = T('Закрыть'); $('#mclose').classList.toggle('f', m.r >= m.list.length);
    $('#mfoot').innerHTML = `<span><kbd>← → ↑ ↓</kbd>${esc(T('выбор'))}</span><span><kbd>OK</kbd>${esc(m.r >= m.list.length || m.c ? T('нажать') : T('включить или отключить'))}</span><span><kbd>Back</kbd>${esc(anyIn() ? T('назад') : T('главная'))}</span>`;
    const f = $('#mlist .f'); if (f) f.scrollIntoView({ block: 'nearest' });
  }
  async function modAct(r, c) {
    const x = S.mods.list[r];
    if (!x) return closeMods();
    if (c) return startLogin('', x.type);
    const res = await M.call('moduleSet', { type: x.type, on: !x.on });
    if (!res.ok) { toast(errText(res), true); return; }
    S.prof = { profiles: res.profiles, active: res.active };
    if (S.phase !== 'mods') return;
    S.mods.list = res.modules;
    const now = res.modules[r];
    if (now && now.on && !now.profiles) return startLogin('', now.type);
    renderMods();
  }
  function closeMods() {
    if (!anyIn()) return void M.call('launcher');
    if (S.prof.active !== S.mods.was) afterLogin(); else enter();
  }
  function modsKey(k, press, e) {
    const m = S.mods, n = m.list.length;
    if (isBack(e)) return closeMods();
    if (press) return void modAct(m.r, m.c);
    if (k === 'ArrowUp') m.r = Math.max(0, m.r - 1); else if (k === 'ArrowDown') m.r = Math.min(n, m.r + 1);
    else if (k === 'ArrowLeft') m.c = 0; else if (k === 'ArrowRight') m.c = 1;
    if (!m.list[m.r] || !m.list[m.r].on) m.c = 0;
    renderMods();
  }
  $('#mlist').addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (!b) return; b.blur(); [S.mods.r, S.mods.c] = b.dataset.m.split('.').map(Number); modAct(S.mods.r, S.mods.c); });
  $('#mclose').onclick = closeMods;

  // ================= вход =================
  const showScreen = id => ['login', 'mods', 'lib'].forEach(x => $('#' + x).classList.toggle('on', x === id));
  async function startLogin(id, type) {
    S.phase = 'login'; S.login = { state: 'busy', id, type }; S.lf = 0;
    loading(false); closeSheet(); showScreen('login'); renderLogin();
    const r = await M.call('loginStart', id ? { id } : type ? { type } : {});
    if (S.phase !== 'login') return;
    if (r.ok && r.done) { S.prof = { profiles: r.profiles, active: r.active }; afterLogin(); return; }      // вход не нужен
    S.login = r.ok ? Object.assign({}, r, { state: 'wait', id, type }) : { state: 'error', id, type, err: errText(r) };
    renderLogin();
  }
  function renderLogin() {
    const L = S.login, wait = L.state === 'wait', busy = L.state === 'busy', ok = L.state === 'ok';
    $('#ltitle').textContent = T('Музыка');
    // Вход из нескольких шагов (Spotify): заголовок, шаги и состояние присылает сервис
    if (L.step && wait) $('#lblock').innerHTML = window.SlimhubQr.block({ cap: L.title, title: L.head, steps: L.steps, note: L.note,
      state: L.url ? 'wait' : 'busy', url: L.url, address: L.address, status: L.status });
    else $('#lblock').innerHTML = window.SlimhubQr.block({
      cap: L.title || '', title: ok ? T('Вход выполнен') : wait || busy ? T('Войдите с телефона') : T('Вход не выполнен'),
      steps: [T('Наведите камеру телефона на QR-код.'), T('Введите код с экрана.'), T('Подтвердите вход в свою учётную запись.')],
      note: L.step ? '' : T('Пароль вводится только на странице музыкального сервиса. Slimhub хранит ключ доступа, выданный при входе.'),
      state: L.state, url: L.url, code: wait ? L.code : '', address: wait ? window.SlimhubQr.shortUrl(L.url) : '',
      status: wait ? T('Жду подтверждения на телефоне') : L.state === 'error' ? L.err : ''
    });
    $('#lfoot').innerHTML = `<span><kbd>← →</kbd>${esc(T('выбор'))}</span><span><kbd>OK</kbd>${esc(T('нажать'))}</span><span><kbd>Back</kbd>${esc(S.prof.profiles.length ? T('назад') : T('главная'))}</span>`;
    $('#lbtn').textContent = L.step ? T('Начать заново') : T('Новый код'); $('#lclose').textContent = ok ? T('Готово') : T('Закрыть'); $('#lclose').classList.toggle('go', ok);
    $('#lbtn').hidden = busy || ok || !!L.step && wait; $('#lclose').hidden = false;
    $('#lbtn').classList.toggle('go', !wait);
    const f = $('#lbtn').hidden ? 1 : S.lf;
    $('#lbtn').classList.toggle('f', f === 0); $('#lclose').classList.toggle('f', f === 1);
  }
  function closeLogin() {
    M.call('loginCancel');
    if (anyIn()) enter(); else openMods();
  }
  M.on('login', d => {
    if (d.state === 'ok') S.prof = d;
    if (S.phase !== 'login') return;
    if (d.state === 'step') { S.login = Object.assign({}, S.login, d, { state: 'wait' }); renderLogin(); return; }
    if (d.state === 'ok') {
      S.login = Object.assign({}, S.login, { state: 'ok' }); renderLogin();
      setTimeout(() => { if (S.phase === 'login' && S.login.state === 'ok') afterLogin(); }, 1500);
    } else { const { id, type, step, title } = S.login; S.login = { state: 'error', id, type, step, title, err: d.state === 'expired' ? step ? T('Время вышло. Нажмите «Начать заново».') : T('Код устарел. Нажмите «Новый код».') : errText(d) }; renderLogin(); }
  });
  M.on('auth', d => {
    S.prof = d; if (S.phase !== 'lib') return;
    toast(errText({ code: 'auth' }), true);
    if (d.id === d.active) startLogin(d.id);
  });

  function enter() {
    S.phase = 'lib'; showScreen('lib'); renderBar(); if (cur()) render(); else tab('home');
    if (S.voiceWait) { const d = S.voiceWait; S.voiceWait = null; runVoice(d); }      // голосовая команда пришла раньше входа
  }
  function afterLogin() { resetRoots(); S.stack = []; S.top = false; setQuery(''); enter(); }

  // ================= пульт и клавиатура =================
  const NAV = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Enter', ' '];
  function back() {
    if (S.np) return closeNow();
    if (S.sheet) return closeSheet();
    if (S.top) { topOff(); return; }
    const scr = cur();
    if (S.stack.length > 1) { if (scr.type === 'search') setQuery(''); return pop(); }
    if (scr.type === 'fav') return tab('home');
    if (scroller().scrollTop > 8 && items()[0]) return setFocus(items()[0]);
    M.call('launcher');
  }
  const LONG_OK = 650;
  let ok = null;
  document.addEventListener('keydown', e => {
    const k = e.key;
    if (S.phase === 'boot') return;
    if (typing() && S.phase === 'lib') {                       // набор: буквы и ←/→ — полю
      if (k === 'Enter' || k === 'ArrowDown') { e.preventDefault(); $('#q').blur(); runSearch(); topOff(); }
      else if (isBack(e)) { e.preventDefault(); $('#q').blur(); }
      return;
    }
    const act_ = mediaAct(e);
    if (!NAV.includes(k) && !isBack(e) && !act_) return;
    e.preventDefault();
    const press = k === 'Enter' || k === ' ';
    if (e.repeat && (press || act_ || isBack(e))) return;
    if (S.phase === 'login') {
      if (k === 'ArrowLeft' || k === 'ArrowRight') { S.lf = k === 'ArrowLeft' ? 0 : 1; renderLogin(); }
      else if (press) { if (S.login.state === 'ok') afterLogin(); else if (S.lf === 1 || $('#lbtn').hidden) closeLogin(); else startLogin(S.login.id, S.login.type); }
      else if (isBack(e)) closeLogin();
      return;
    }
    if (act_) return media(act_);
    if (S.phase === 'mods') return modsKey(k, press, e);
    if (S.np) return npKey(k, press, e);
    if (isBack(e)) return back();
    if (S.sheet) {
      const n = S.sheet.items.length, d = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -4, ArrowDown: 4 }[k];
      if (press) { ok = { t: 0, el: null }; return optAct(S.opt); }
      let to = S.opt + d; if (d === 4 && to >= n && Math.floor(S.opt / 4) < Math.floor((n - 1) / 4)) to = n - 1;
      if (to >= 0 && to < n) { S.opt = to; renderSheet(); }
      return;
    }
    if (S.top) {
      const els = topEls();
      if (k === 'ArrowLeft') { S.topIdx = Math.max(0, S.topIdx - 1); markTop(); }
      else if (k === 'ArrowRight') { S.topIdx = Math.min(els.length - 1, S.topIdx + 1); markTop(); }
      else if (press) topAct(els[S.topIdx]);
      else if (k === 'ArrowDown') topOff();
      return;
    }
    const f = focused();
    if (press) {
      if (!f || ok) return;
      // долгое OK — всегда развёрнутый плеер (пока что-то играет), короткое — по отпусканию
      if (!S.st.track) { if (!f.matches('.line')) return act(f); const q = ok = { el: f, t: setTimeout(() => { q.el = null; songMenu(f); }, LONG_OK) }; return; }
      const p = ok = { el: f, t: setTimeout(() => { p.el = null; openNow(); }, LONG_OK) };
      return;
    }
    const to = f ? near(f, k) : items()[0];
    if (to) setFocus(to); else if (k === 'ArrowUp') topOn();
  }, true);
  document.addEventListener('keyup', e => {
    if (!ok || (e.key !== 'Enter' && e.key !== ' ')) return;
    const p = ok; ok = null; clearTimeout(p.t);
    if (p.short) { if (S.np) p.short(); return; }      // развёрнутый плеер
    if (p.el && p.el.isConnected && !S.sheet && !S.top) act(p.el);
  }, true);
  window.addEventListener('blur', () => { if (ok) { clearTimeout(ok.t); ok = null; } });   // отпускание уйдёт другому окну
  // Menu пульта: верхняя панель и обратно; в развёрнутом плеере не действует (он закрывается по Back, шторок над ним нет)
  M.on('menu', () => { if (S.phase !== 'lib') return; if (S.np) return; if (S.sheet) closeSheet(); else if (S.top) topOff(); else { const f = focused(); if (f && f.matches('.line')) songMenu(f); else topOn(); } });

  // ================= мышь =================
  $('#main').addEventListener('click', e => { const el = e.target.closest('[data-k]'); if (!el) return; topOff(); setFocus(el); act(el); });
  $('#main').addEventListener('contextmenu', e => { const el = e.target.closest('.line'); if (el) { topOff(); setFocus(el); songMenu(el); } });
  topEls().concat($('#mic')).forEach(el => { el.onclick = () => { S.top = true; S.topIdx = Math.max(0, topEls().indexOf(el)); markTop(); topAct(el); if (el.blur && el !== $('#find')) el.blur(); }; });
  $('#q').addEventListener('input', onInput);
  $('#opts').addEventListener('click', e => { const b = e.target.closest('[data-o]'); if (b) optAct(+b.dataset.o); });
  $('#scrim').onclick = closeSheet; $('#shx').onclick = closeSheet; $('#shx').onmousedown = e => e.preventDefault(); $('#shx').setAttribute('aria-label', T('Закрыть'));
  $('#lbtn').onclick = () => startLogin(S.login.id, S.login.type); $('#lclose').onclick = () => (S.login && S.login.state === 'ok' ? afterLogin() : closeLogin());
  const bar = { '#bprev': () => media('rewind'), '#bplay': () => media('play'), '#bnext': () => media('forward'), '#blike': () => S.st.track && like(S.st.track, !S.st.track.liked), '#bshuf': shuffle, '#brep': repeat, '#bqueue': openQueue };
  Object.keys(bar).forEach(id => { $(id).onclick = () => { $(id).blur(); bar[id](); }; });
  $('#track').onclick = e => { const r = $('#track').getBoundingClientRect(); M.call('seek', { pos: (e.clientX - r.left) / r.width * S.st.dur }); };

  document.addEventListener('contextmenu', e => e.preventDefault(), true);
  window.addEventListener('resize', fit);
  fit();

  // ================= старт =================
  $('#tabH').innerHTML = I.home + esc(T('Главная')); $('#tabF').innerHTML = I.heart + esc(T('Избранное'));
  $('#findico').innerHTML = I.search; $('#findico').style.display = 'flex'; $('#q').placeholder = T('Песня, альбом, исполнитель');
  $('#mic').innerHTML = I.mic; $('#mic').hidden = !M.boot.voice || caps().voice === false; $('#mic').setAttribute('aria-label', T('Голосовой поиск'));
  $('#gear').innerHTML = I.gear; $('#gear').setAttribute('aria-label', T('Настройки'));
  if (S.prof.profiles.some(p => p.loggedIn)) { enter(); setTimeout(() => loading(false), 600); } else if (S.prof.profiles.length) startLogin(S.prof.active); else openMods();
})();
