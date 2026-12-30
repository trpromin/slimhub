/* «ТВ» Slimhub: интерфейс по макету из прототипа лаунчера.
 * Каналы — плитками 4 × 3, страницы листаются вбок. Вверху — все каналы / избранное, категории, поиск,
 * страна, скрытые каналы и настройки. Управление: стрелки, OK (коротко — смотреть, долго — выбор потока), 1–9 (коротко — канал из
 * избранного, долго на канале — поставить его на эту цифру), Menu — верхняя панель, Back.
 * Шестерёнка → «Списки каналов»: слева разделы (встроенные, свои ссылки, папка tv-playlist), справа их содержимое;
 * всё это — панели одной нижней шторки, она вырастает вверх.
 * Видео показывает отдельное окно mpv поверх страницы; под ним — загрузка, «поток не отвечает» и выбор потока.
 */
(function () {
  'use strict';
  const M = window.Tv;
  const { T } = window.TvI18n;
  const $ = s => document.querySelector(s);

  const stage = $('#stage');
  const scaleMode = (window.SlimStage.MODES || []).includes(M.boot.scaleMode) ? M.boot.scaleMode : 'adaptive';
  const fit = () => window.SlimStage.apply(stage, scaleMode);
  fit(); window.addEventListener('resize', fit);

  const BACK_KEYS = ['Escape', 'BrowserBack', 'GoBack', 'Back', 'Exit'];
  const BACK_CODES = [166, 461, 10009];
  const isBack = e => BACK_KEYS.includes(e.key) || BACK_CODES.includes(e.keyCode);
  const MENU_KEYS = ['ContextMenu', 'F2'];
  const ARROWS = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'];

  const ico = d => '<svg class="svg-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="' + d + '"/></svg>';
  const I = {
    search: ico('M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4'),
    mic: ico('M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3'),
    gear: ico('M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h0a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h0a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v0a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z'),
    left: ico('M15 5l-7 7 7 7'), right: ico('M9 5l7 7-7 7'),
    x: ico('M6 6l12 12M18 6L6 18'), auto: ico('M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4'),
    link: ico('M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1'),
    re: ico('M20 12a8 8 0 1 1-2.3-5.6M20 3v4h-4'),
    list: ico('M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01'),
    plus: ico('M12 5v14M5 12h14'),
    globe: ico('M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18'),
    folder: ico('M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'),
    trash: ico('M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3'),
    dots: ico('M5 12h.01M12 12h.01M19 12h.01'),
    eye: ico('M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z'),
    eyeOff: ico('M2 12s3.6-6.5 10-6.5S22 12 22 12s-3.6 6.5-10 6.5S2 12 2 12zM4 4l16 16'),
    pulse: ico('M3 12h4l3-7 4 14 3-7h4'), clock: ico('M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2')
  };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const norm = s => String(s).toLowerCase().replace(/ё/g, 'е').trim();

  const CATS = [['', 'Все'], ['general', 'Общие'], ['news', 'Новости'], ['edu', 'Познавательные'], ['kids', 'Детские'], ['sport', 'Спорт'], ['music', 'Музыка']];
  const COLS = 4, ROWS = 3, PAGE = COLS * ROWS, HOLD = 600;

  const S = {
    channels: [], favorites: [], country: '', countryName: '', countries: [], auto: false, listsInfo: { on: 1, total: 1 },
    busy: true, failed: false,
    fav: false, cats: new Set(), showHidden: false, q: '',
    check: null,                           // проверка потоков: настройки, ход и итог
    zone: 'grid', i: 0,                    // где фокус: top | grid, и номер в этой зоне
    sheet: null, si: 0, dlg: null,
    pane: null, P: null, E: null, L: null, edited: false,    // панели шторки «Списки каналов»
    player: { state: 'off', channel: null, stream: 0 }, bi: 0,
    last: null,                            // чем включали: список для ↑↓ в плеере
    seen: null, refocus: null              // что шло в плеере: по возвращении фокус — на этот канал
  };

  // Скрытые (не открылся ни один поток) видны в избранном и по кнопке в топбаре
  const list = () => (S.fav ? S.favorites : S.channels).filter(c => (S.fav || S.showHidden || !c.hidden)
    && (!S.cats.size || c.cats.some(x => S.cats.has(x))) && (!S.q || norm(c.name).includes(norm(S.q))));
  const hiddenNow = () => S.channels.filter(c => c.hidden);
  const pageStart = () => Math.floor(S.i / PAGE) * PAGE;
  const topEls = () => [$('#tabA'), $('#tabF'), $('#catbtn'), $('#find'), $('#mic'), $('#country'), $('#hid'), $('#gear')].filter(e => !e.hidden);
  const inPlayer = () => S.player.state !== 'off';

  let toastT = 0;
  function toast(text) {
    const el = $('#toast'); el.textContent = text; el.classList.add('on');
    clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('on'), 3500);
  }
  const loading = on => $('#cload').classList.toggle('on', !!on);

  // ================= каналы =================
  function take(r) {
    for (const k of ['channels', 'favorites', 'country', 'countryName', 'countries', 'auto', 'listsInfo', 'etag']) if (r[k] !== undefined) S[k] = r[k];
  }
  let loadSeq = 0;
  async function load(cmd, args) {
    const seq = ++loadSeq;
    S.busy = true; render();
    // Список не изменился с прошлого раза — сервер отвечает без него (same), это сотни КБ через IPC WebKit
    const r = await M.call(cmd || 'list', (cmd || 'list') === 'list' ? Object.assign({ etag: S.etag }, args) : (args || {}));
    if (seq !== loadSeq) return r;
    S.busy = false;
    if (r.ok) { take(r); S.failed = !S.channels.length; } else S.failed = true;
    render();
    return r;
  }

  // Буквы вместо логотипа: «Россия 24» → «Р24», «НТВ» → «НТВ»
  function letters(name) {
    const w = name.replace(/[!.«»"]/g, ' ').split(/[\s-]+/).filter(Boolean);
    if (w.length < 2) return (w[0] || '?').slice(0, 3).toUpperCase();
    return w.slice(0, 3).map(x => (/^\d+$/.test(x) ? x : x[0])).join('').toUpperCase().slice(0, 4);
  }
  function cardHtml(c) {
    const url = M.logoUrl(c);
    return `<button class="card${c.hidden ? ' dead' : ''}"><span class="cov">${esc(letters(c.name))}${url ? `<img src="${esc(url)}" alt="" loading="lazy">` : ''}</span>`
      + (c.digit ? `<span class="num">${esc(c.digit)}</span>` : '')
      + `<b>${esc(c.name)}</b>` + (c.hidden ? `<small class="warn">${esc(T('Не отвечает'))}</small>`
        : `<small>${esc(c.streams.length ? T('Потоков: {n}', { n: c.streams.length }) : T('Нет потоков'))}</small>`) + '</button>';
  }
  const emptyHtml = (title, text, retry) => `<div class="empty"><b>${esc(T(title))}</b><span>${esc(T(text))}</span>${retry ? `<button class="btn" id="retry">${esc(T('Повторить'))}</button>` : ''}</div>`;

  // Страница 4 × 3; соседние — листанием вбок, по бокам галочки для мыши (как в SlimTube)
  function grid(L) {
    const from = pageStart(), box = $('#grid');
    if (S.busy && !S.channels.length) box.innerHTML = '<div class="spin"></div>';
    else if (L.length) box.innerHTML = L.slice(from, from + PAGE).map(cardHtml).join('');
    else if (S.fav && !S.favorites.length) box.innerHTML = emptyHtml('В избранном пусто', 'Выберите канал и удерживайте цифру 1–9.');
    else if (!S.countries.length && !S.fav) box.innerHTML = emptyHtml('Нет включённых списков', 'Включите списки: шестерёнка → «Списки каналов».');
    else if (S.failed && !S.fav) box.innerHTML = emptyHtml('Не удалось загрузить список каналов', 'Проверьте интернет и VPN.', true);
    else box.innerHTML = emptyHtml('Ничего не найдено', 'Выберите другую категорию или измените запрос.');
    box.querySelectorAll('.card').forEach((b, i) => { b.onclick = () => { S.zone = 'grid'; S.i = from + i; watch(list()[S.i]); mark(); }; });
    box.querySelectorAll('img').forEach(img => { img.onerror = () => img.remove(); });
    const retry = $('#retry'); if (retry) retry.onclick = () => load('list', { force: true });
    [['l', -1, I.left, 'Предыдущая страница'], ['r', 1, I.right, 'Следующая страница']].forEach(([side, by, icon, label]) => {
      const b = $('#pg' + side), to = from + by * PAGE;
      b.innerHTML = icon; b.setAttribute('aria-label', T(label)); b.hidden = to < 0 || to >= L.length;
      b.onmousedown = e => e.preventDefault();
      b.onclick = () => { S.zone = 'grid'; S.i = to; render(); };
    });
  }
  const key = (k, t) => `<span><b>${esc(k)}</b>${esc(T(t))}</span>`;
  function render() {
    $('#tabA').classList.toggle('on', !S.fav); $('#tabF').classList.toggle('on', S.fav);
    $('#country').textContent = T('Страна: {x}', { x: S.countryName });
    const picked = CATS.filter(c => S.cats.has(c[0]));
    $('#catbtn').textContent = T('Категории: {x}', { x: !picked.length ? T('все') : picked.length === 1 ? T(picked[0][1]) : picked.length });
    const hid = $('#hid');
    hid.innerHTML = (S.showHidden ? I.eye : I.eyeOff) + `<span>${hiddenNow().length}</span>`;
    hid.setAttribute('aria-label', T(S.showHidden ? 'Не показывать скрытые каналы' : 'Показать скрытые каналы'));
    hid.setAttribute('aria-pressed', S.showHidden);
    const L = list();
    if (S.refocus && !S.busy) {
      const at = L.findIndex(x => x.id === S.refocus.id && x.cc === S.refocus.cc);
      if (at >= 0) { S.zone = 'grid'; S.i = at; }
      S.refocus = null;
    }
    S.i = S.zone === 'grid' ? Math.max(0, Math.min(S.i, L.length - 1)) : S.i;
    grid(L);
    $('#foot').innerHTML = key('← → ↑ ↓', 'выбор') + key('OK', 'смотреть') + key(T('OK·удерж.'), 'потоки') + key('1–9', 'канал') + key(T('1–9·удерж.'), 'в избранное')
      + key('Menu', 'панель') + key('Home', 'главная') + `<span class="fc">${esc(T('Каналы: {n}', { n: L.length }))}</span>`;
    mark();
  }

  // ================= фокус =================
  const dlgEls = () => [$('#url'), $('#dcancel'), $('#dsave'), $('#ddel')].filter(e => !e.hidden);
  function mark() {
    document.querySelectorAll('.f').forEach(e => e.classList.remove('f'));
    if (S.dlg) { const d = dlgEls()[S.dlg.i]; if (d) d.classList.add('f'); return; }
    if (S.pane) {
      const box = { cty: '#ctyrows', act: '#actrows' }[S.pane];
      const el = S.pane === 'ed' ? (S.E.z === 'nav' ? $('#ednav').children[S.E.c] : $('#edrows').querySelectorAll('.row2')[S.E.i])
        : box && S.P && $(box).querySelectorAll('.row2')[S.P.i];
      if (el) { el.classList.add('f'); el.scrollIntoView({ block: 'nearest' }); }
      return;
    }
    if (S.sheet) { const o = $('#opts').children[S.si]; if (o) { o.classList.add('f'); o.scrollIntoView({ block: 'nearest' }); } return; }
    if (inPlayer()) { const b = $('#pmid').querySelectorAll('.btn')[S.bi]; if (b) b.classList.add('f'); return; }
    if (S.zone === 'grid' && !list().length) { const r = $('#retry'); if (r) r.classList.add('f'); return; }
    const el = S.zone === 'top' ? topEls()[S.i] : $('#grid').querySelectorAll('.card')[S.i - pageStart()];
    if (el) el.classList.add('f');
  }
  const focused = () => (!S.sheet && !S.dlg && !inPlayer() && S.zone === 'grid' ? list()[S.i] : undefined);
  const toGrid = () => { S.zone = 'grid'; S.i = 0; grid(list()); mark(); };

  // ================= просмотр =================
  async function play(c, extra) {
    const r = await M.call('play', Object.assign({ cc: c.cc, id: c.id }, extra || {}));
    if (r.ok && r.choose) streams(r.channel);
  }
  // из списка на экране: по нему потом ходят ↑↓ плеера
  function watch(c) {
    if (!c) return;
    S.last = list().map(x => [x.cc, x.id]);
    play(c, { ids: S.last });
  }
  function tune(d) {
    const c = S.favorites.find(x => x.digit === d);
    if (!c) return toast(T('Цифра {d} не назначена', { d }));
    const at = list().findIndex(x => x.id === c.id && x.cc === c.cc);
    if (at >= 0) { S.zone = 'grid'; S.i = at; grid(list()); mark(); }
    play(c, { ids: S.favorites.map(x => [x.cc, x.id]), direct: true });
  }
  async function bind(c, digit) {
    const r = await M.call('fav', { cc: c.cc, id: c.id, digit });
    if (!r.ok) return toast(T('Что-то пошло не так.'));
    S.favorites = r.favorites;
    const digitOf = x => { const f = r.favorites.find(y => y.id === x.id && y.cc === x.cc); x.digit = f ? f.digit : ''; };
    S.channels.forEach(digitOf);
    render(); toast(r.toast);
  }
  const playerFoot = () => (S.player.state === 'dead' ? key('← →', 'выбор') + key('OK', 'нажать') + key('Back', 'к каналам') : key('Back', 'к каналам'));
  function renderPlayer() {
    const p = S.player, c = p.channel;
    $('#lib').classList.toggle('on', p.state === 'off'); $('#play').classList.toggle('on', p.state !== 'off');
    if (p.state === 'off' || !c) return;
    const s = c.streams[p.stream];
    $('#pn').textContent = c.name;
    $('#ps').textContent = s ? [s.src, s.q ? s.q + 'p' : '', T('Поток {i} из {n}', { i: p.stream + 1, n: c.streams.length })].filter(Boolean).join(' · ') : '';
    const mid = $('#pmid');
    if (p.state === 'dead') {
      mid.innerHTML = `<span class="warn">${esc(T('Поток не отвечает'))}</span><span>${esc(T('Выберите другой поток из списка.'))}</span><div class="btns"><button class="btn">${esc(T('Выбрать поток'))}</button><button class="btn">${esc(T('К каналам'))}</button></div>`;
      const b = mid.querySelectorAll('.btn');
      b[0].onclick = () => streams(S.player.channel); b[1].onclick = () => M.call('stop');
    } else mid.innerHTML = p.state === 'menu' ? '' : `<span>${esc(T(p.state === 'loading' ? 'Загрузка…' : 'Идёт просмотр'))}</span>`;
    $('#pfoot').innerHTML = playerFoot();
  }
  M.on('player', d => {
    const was = S.player.state;
    S.player = d; S.bi = 0;
    if (S.pane) closeSheet(true);
    if (d.state !== 'menu') closeSheet(true);
    renderPlayer();
    if (d.state === 'menu' && d.channel) streams(d.channel);
    if (d.state === 'off' && was !== 'off') {
      // вернуть фокус на канал, который смотрели (↑↓ и цифры могли его сменить)
      S.refocus = S.seen; S.seen = null; load();
    } else mark();
    if (d.channel) S.seen = { id: d.channel.id, cc: d.channel.cc };
  });
  // ================= шторка =================
  // items: [{html, go}], первая — «Отмена»; kind: tiles (настройки) | list (потоки) | grid (страны)
  function sheet(sh) {
    S.sheet = sh; S.si = sh.at || 0;
    $('#shname').textContent = sh.title; $('#shsub').textContent = sh.sub || '';
    $('#opts').className = (sh.kind === 'tiles' ? 'opts' : sh.kind === 'grid' ? 'list2 grid4' : 'list2') + ' pane on';
    $('#opts').innerHTML = sh.items.map(r => `<button class="${sh.kind === 'tiles' ? 'opt' : 'row2'}">${r.html}</button>`).join('');
    [...$('#opts').children].forEach((b, i) => { b.onclick = () => choose(i); });
    const was = $('#sheet').classList.contains('on');
    S.pane = null; S.P = null; S.dlg = null;
    sbody.querySelectorAll('.pane').forEach(e => e.classList.toggle('on', e.id === 'opts'));
    fitBody($('#opts'), !was);
    $('#sheet').classList.add('on'); $('#scrim').classList.add('on'); mark();
  }
  // Высота шторки следует за панелью: вырастает вверх и возвращается обратно
  const sbody = $('#sbody');
  function fitBody(el, instant) {
    if (instant) sbody.style.transition = 'none';
    sbody.style.height = el.offsetHeight + 'px';
    if (instant) { void sbody.offsetHeight; sbody.style.transition = ''; }
  }
  function showPane(id, title, sub, el) {
    S.pane = id;
    sbody.querySelectorAll('.pane').forEach(e => e.classList.toggle('on', e === el));
    $('#shname').textContent = title; $('#shsub').textContent = sub;
    fitBody(el); mark();
  }
  function closeSheet(quiet) {
    const sh = S.sheet; if (!sh) return;
    const edited = S.edited;
    S.sheet = null; S.pane = null; S.P = null; S.dlg = null; S.edited = false; $('#url').blur();
    $('#sheet').classList.remove('on'); $('#scrim').classList.remove('on');
    if (!quiet && sh.cancel) sh.cancel();
    if (edited) { M.call('seen'); S.zone = 'grid'; S.i = 0; load(); } else mark();     // списки менялись: каналы заново
  }
  function choose(i) {
    const item = S.sheet && S.sheet.items[i]; if (!item) return;
    if (!item.go) return closeSheet();
    if (item.keep) return item.go();
    closeSheet(true); item.go();
  }
  const cancel = html => ({ html: html || esc(T('Отмена')) });

  function streams(c) {
    if (!c) return;
    const rows = c.streams.map((s, i) => {
      const note = [s.q ? s.q + 'p' : '', s.geo ? T('с ограничением по стране') : '', s.partial ? T('не круглосуточно') : '', s.own ? T('из своей ссылки') : ''].filter(Boolean).map(esc);
      if (s.bad) note.push(`<span class="warn">${esc(T('не отвечал'))}</span>`);
      return { html: `${esc(s.src || T('поток') + ' ' + (i + 1))}<small>${note.join(' · ')}</small><span class="radio${c.pick === i ? ' on' : ''}"></span>`,
        go: () => play(c, { stream: i, ids: S.last || undefined }) };
    });
    sheet({ title: c.name, sub: T(c.hidden ? 'Канал скрыт: ни один поток не отвечает' : 'Выберите поток'), kind: 'list', at: (c.pick >= 0 ? c.pick : 0) + (rows.length ? 1 : 0),
      items: [cancel(), ...rows], cancel: () => { if (S.player.state === 'menu') M.call('resume'); } });
  }
  function countries() {
    const items = S.countries.map(c => ({ html: `${esc(c.name)}<span class="radio${c.code === S.country ? ' on' : ''}"></span>`,
      go: () => { S.cats.clear(); S.q = ''; $('#q').value = ''; S.fav = false; S.zone = 'grid'; S.i = 0; S.channels = []; S.countryName = c.name; load('country', { cc: c.code }); } }));
    sheet({ title: T('Страна'), sub: T('Списки iptv-org'), kind: 'grid', at: S.countries.findIndex(c => c.code === S.country) + 1, items: [cancel(), ...items] });
  }
  // Категории: кнопка в топбаре, можно включить несколько; кружок — категория включена
  function catSheet(at, saved) {
    saved = saved || [...S.cats];
    const apply = () => { S.i = 0; render(); };
    const items = CATS.map(([id, name], i) => ({ keep: true,
      html: `${esc(T(id ? name : 'Все категории'))}<span class="radio${(id ? S.cats.has(id) : !S.cats.size) ? ' on' : ''}"></span>`,
      go: () => {
        if (!id) S.cats.clear(); else if (!S.cats.delete(id)) S.cats.add(id);
        if (S.cats.size === CATS.length - 1) S.cats.clear();
        apply(); catSheet(i + 1, saved);
      } }));
    const back = { html: esc(T('Отмена')), keep: true, go: () => { S.cats = new Set(saved); apply(); closeSheet(); } };
    sheet({ title: T('Категории'), sub: T('Можно включить несколько'), kind: 'grid', at, items: [back, ...items] });
  }
  function toggleHidden() {
    S.showHidden = !S.showHidden; render();
    const n = hiddenNow().length;
    toast(!S.showHidden ? T('Скрытые каналы убраны из списка') : n ? T('Показаны скрытые каналы: {n}', { n }) : T('Скрытых каналов нет'));
  }
  const tile = (icon, l, small, extra) => `<span class="ico">${icon}</span><span class="l"><b>${esc(T(l))}</b>${small ? `<small>${esc(T(small))}</small>` : ''}</span>${extra || ''}`;
  function settings(at) {
    sheet({ title: T('Настройки ТВ'), sub: T('Страна выбирается кнопкой вверху'), kind: 'tiles', at, items: [
      cancel(tile(I.x, 'Отмена')),
      { html: tile(I.auto, 'Автовыбор', S.auto ? 'потока: включён' : 'потока: выключен', `<span class="radio${S.auto ? ' on' : ''}"></span>`),
        go: async () => { const r = await M.call('auto', { on: !S.auto }); if (r.ok) { S.auto = r.auto; settings(1); } } },
      { html: tile(I.re, 'Обновить списки', 'скачать заново'), go: async () => { const r = await load('list', { force: true }); if (r.ok && !S.failed) toast(T('Списки обновлены')); } },
      { html: tile(I.list, 'Списки каналов', T('включено {a} из {b}', { a: S.listsInfo.on, b: S.listsInfo.total })), go: edOpen, keep: true }] });
  }

  // ================= «Списки каналов»: панели шторки =================
  const cnt = n => (n < 0 ? '' : T('Каналов: {n}', { n }));
  const shortUrl = u => u.replace(/^https?:\/\/(www\.)?/, '');
  const LINK_RE = /^https?:\/\/\S+\.m3u8?(\?\S*)?$/i;

  // Изменение списков: ответ несёт свежее состояние окна; каналы на экране обновятся, когда шторку закроют
  async function mut(cmd, args) {
    const r = await M.call(cmd, args);
    if (r.ok) { S.L = r.lists; S.listsInfo = r.listsInfo || S.listsInfo; S.edited = true; } else toast(T('Что-то пошло не так.'));
    return r;
  }
  async function edOpen() {
    const r = await M.call('lists');
    if (!r.ok) return toast(T('Что-то пошло не так.'));
    takeCheck(r.check);
    S.L = r.lists; S.listsInfo = r.listsInfo; S.P = null; S.E = { c: 0, z: 'nav', i: 0 };
    edShow();
  }
  const edCats = () => {
    const L = S.L, tot = L.countries.length, on = L.countries.filter(c => c.on).length;
    const lOn = L.links.filter(l => l.on).length, fOn = L.files.filter(f => f.on).length;
    const some = (a, b) => T('включено {a} из {b}', { a, b });
    return [
      { t: T('Встроенные'), sub: L.builtin ? T('iptv-org · стран {a} из {b}', { a: on, b: tot }) : T('выключены'), icon: I.globe, head: T('Встроенные списки'), rows: [
        { t: 'iptv-org (GitHub)', sub: esc(T('Каналы по странам, обновляются раз в сутки')), on: L.builtin, act: () => mut('builtin', { on: !L.builtin }) },
        { t: esc(T('Страны встроенных списков')), sub: esc(T('Включено {a} из {b}', { a: on, b: tot })), chev: true, off: !L.builtin, act: () => ctyShow(0) }] },
      { t: T('Свои ссылки'), sub: L.links.length ? some(lOn, L.links.length) : T('пока нет'), icon: I.link, head: T('Свои ссылки'), rows: [
        ...L.links.map(l => ({ t: esc(l.name), sub: esc([shortUrl(l.url), cnt(l.n)].filter(Boolean).join(' · ')), on: l.on, act: () => mut('link_on', { id: l.id, on: !l.on }), menu: () => actShow(l) })),
        ...(L.links.length ? [] : [{ note: T('Ссылок пока нет') }]),
        { t: esc(T('Добавить ссылку')), add: true, icon: I.plus, act: () => dialog(null) }] },
      { t: T('Папка'), sub: T('tv-playlist · включено {a} из {b}', { a: fOn, b: L.files.length }), icon: I.folder, head: T('Загрузки → tv-playlist'), rows: [
        ...L.files.map(f => ({ t: esc(f.name), sub: [esc(cnt(f.n)), f.new ? `<span class="new">${esc(T('новый файл'))}</span>` : ''].filter(Boolean).join(' · '), on: f.on, act: () => mut('file_on', { name: f.name, on: !f.on }) })),
        ...(!L.folder.found ? [{ note: T('Папка tv-playlist не найдена. Создайте её в «Загрузках» по сети.') }]
          : L.files.length ? [] : [{ note: T('В папке нет файлов .m3u и .m3u8') }]),
        { t: esc(T('Проверить папку')), sub: esc(T('Новые файлы ищутся при открытии окна')), icon: I.re, act: scanFolder }] },
      checkCat()
    ];
  };
  // ---------- проверка потоков: сервер открывает каждый поток включённых списков ----------
  const EVERY = [['6h', 'Каждые 6 часов'], ['day', 'Раз в сутки, в 04:00'], ['week', 'Раз в неделю, в 04:00'], ['backup', 'За 2 часа до резервной копии сервера']];
  const everyName = id => T((EVERY.find(e => e[0] === id) || EVERY[1])[1]);
  function when(ts) {
    const d = new Date(ts * 1000), lang = window.TvI18n.lang;
    const time = d.toLocaleTimeString(lang, { hour: '2-digit', minute: '2-digit' });
    return d.toDateString() === new Date().toDateString() ? time : d.toLocaleDateString(lang, { day: '2-digit', month: '2-digit' }) + ' ' + time;
  }
  function checkResult(c) {
    if (c.error) return T(c.error === 'net' ? 'Нет связи с интернетом: список не изменён' : 'Нет включённых списков');
    if (!c.at) return T('Проверка ещё не проводилась');
    return [T('Последняя: {x}', { x: when(c.at) }), T('убрано потоков: {n}', { n: c.removed }), T('скрыто каналов: {n}', { n: c.hidden }),
      c.returned ? T('вернулось: {n}', { n: c.returned }) : ''].filter(Boolean).join(' · ');
  }
  function checkCat() {
    const c = S.check || { auto: true, every: 'day' };
    const progress = T('Проверено потоков: {i} из {n}', { i: c.i || 0, n: c.total || 0 });
    const noBackup = c.every === 'backup' && !c.backup;
    return { t: T('Проверка потоков'), sub: c.running ? progress : c.auto ? everyName(c.every) : T('только по кнопке'), icon: I.pulse, head: T('Проверка потоков'), rows: [
      { t: esc(T('Проверять по расписанию')), sub: esc(T('Фоновая проверка подключённых списков')), on: c.auto, act: () => checkCall('check_set', { auto: !c.auto }) },
      { t: esc(T('Время проверки')), sub: noBackup ? `<span class="warn">${esc(T('Резервные копии не настроены: проверка раз в сутки, в 04:00'))}</span>` : esc(everyName(c.every)),
        icon: I.clock, chev: true, off: !c.auto, act: everyShow },
      { t: esc(T(c.running ? 'Остановить проверку' : 'Проверить сейчас')), sub: esc(c.running ? progress : checkResult(c)), icon: I.re,
        hint: c.running ? 'остановить' : 'проверить', act: () => checkCall(c.running ? 'check_stop' : 'check_run') },
      { note: T('Недоступные потоки исключаются из списка, а каналы без доступных потоков скрываются. При следующей проверке они тестируются повторно и восстанавливаются после возобновления вещания.') }] };
  }
  // Время проверки: список с кружками, фокус на выбранном
  function everyShow() {
    const cur = (S.check || {}).every || 'day';
    S.P = { id: 'act', cols: 1, i: EVERY.findIndex(e => e[0] === cur) + 1, rows: [
      { t: esc(T('Отмена')), icon: I.x, act: () => edShow() },
      ...EVERY.map(([id, name]) => ({ t: esc(T(name)), on: id === cur, plain: true, act: async () => { await checkCall('check_set', { every: id }); edShow(); } }))] };
    $('#actrows').innerHTML = S.P.rows.map(rowHtml).join('');
    bindRows('#actrows');
    showPane('act', T('Время проверки'), T('Когда проверять подключённые списки'), $('#pAct'));
  }
  async function checkCall(cmd, args) {
    const r = await M.call(cmd, args);
    if (!r.ok) return toast(T('Что-то пошло не так.'));
    takeCheck(r.check);
  }
  // Пока проверка идёт, спрашиваем о ходе; закончилась — сообщаем и берём каналы заново
  let checkT = 0;
  function takeCheck(c) {
    if (!c) return;
    const was = S.check;
    S.check = c;
    clearTimeout(checkT); checkT = 0;
    if (c.running) checkT = setTimeout(checkPoll, 1000);
    else if (was && was.running && (c.tried !== was.tried)) {
      toast(checkResult(c));
      if (S.sheet) S.edited = true; else if (!inPlayer()) load();
    }
  }
  async function checkPoll() {
    const r = await M.call('check_state');
    if (!r.ok) return;
    takeCheck(r.check);
    if (S.pane === 'ed') edShow();
  }
  const rowHtml = r => `<button class="row2${r.on === false && !r.plain || r.off ? ' off' : ''}${r.add ? ' add' : ''}">${r.icon || ''}<span class="t"><b>${r.t}</b>${r.sub ? `<small>${r.sub}</small>` : ''}</span>`
    + (r.menu ? `<span class="more" aria-hidden="true">${I.dots}</span>` : '')
    + (r.chev ? '<span class="chev">›</span>' : r.on === undefined ? '' : `<span class="radio${r.on ? ' on' : ''}"></span>`) + '</button>';
  // Слева разделы, справа содержимое — как в основных настройках. S.E: раздел c, где фокус z (nav | body), строка i
  function edShow() {
    const E = S.E, cats = edCats();
    if (S.keepAt) { S.keepAt = false; E.c = 1; E.z = 'body'; E.i = Math.max(0, cats[1].rows.filter(r => r.act).length - 2); }
    const cat = cats[E.c], rows = cat.rows.filter(r => r.act);
    E.i = Math.max(0, Math.min(E.i, rows.length - 1));
    S.P = { id: 'ed', rows, cols: 1, i: E.i };
    $('#ednav').innerHTML = cats.map((c, i) => `<button class="ni${i === E.c ? ' on' : ''}">${c.icon}<span class="t"><b>${esc(c.t)}</b><small>${esc(c.sub)}</small></span></button>`).join('');
    [...$('#ednav').children].forEach((b, i) => { b.onclick = () => { E.c = i; E.z = 'nav'; E.i = 0; edShow(); }; });
    $('#edrows').innerHTML = `<div class="gh">${esc(cat.head)}</div>` + cat.rows.map(r => (r.note ? `<div class="nonote">${esc(r.note)}</div>` : rowHtml(r))).join('');
    bindRows('#edrows');
    edFoot();
    if (S.pane === 'ed') { fitBody($('#pEd')); mark(); }
    else showPane('ed', T('Списки каналов'), T('Включайте списки и добавляйте свои'), $('#pEd'));
  }
  function edFoot() {
    const E = S.E, r = S.P && S.P.rows[E.i];
    $('#edfoot').innerHTML = E.z === 'nav' ? key('↑ ↓', 'раздел') + key('→', 'открыть') + key('Back', 'назад')
      : key('↑ ↓', 'выбор') + key('OK', r && r.on !== undefined ? 'включить / выключить' : (r && r.hint) || 'открыть')
        + (r && r.menu ? key(T('OK·удерж.'), 'изменить или удалить') : '') + key('←', 'к разделам');
  }
  function bindRows(box) {
    [...$(box).querySelectorAll('.row2')].forEach((b, i) => {
      b.onclick = e => {
        S.P.i = i; if (S.P.id === 'ed') { S.E.z = 'body'; S.E.i = i; }
        const r = S.P.rows[i];
        if (r && r.menu && e.target.closest('.more')) return r.menu();      // «⋯» мышью — то же, что долгое OK
        paneDo();
      };
    });
  }
  async function paneDo() {
    const r = S.P && S.P.rows[S.P.i]; if (!r) return;
    await r.act();
    if (S.pane === 'ed') edShow();
  }
  const edMenu = () => { const r = S.P && S.E.z === 'body' && S.P.rows[S.P.i]; if (r && r.menu) r.menu(); };
  function edKey(k, enter) {
    const E = S.E, n = S.P.rows.length;
    if (E.z === 'nav') {
      if (k === 'ArrowUp' || k === 'ArrowDown') { const c = Math.max(0, Math.min(3, E.c + (k === 'ArrowUp' ? -1 : 1))); if (c !== E.c) { E.c = c; E.i = 0; edShow(); } }
      else if (k === 'ArrowRight' || enter) { E.z = 'body'; E.i = 0; edShow(); }
    } else if (k === 'ArrowLeft') { E.z = 'nav'; edShow(); }
    else if (k === 'ArrowUp' || k === 'ArrowDown') { E.i = Math.max(0, Math.min(n - 1, E.i + (k === 'ArrowUp' ? -1 : 1))); S.P.i = E.i; edFoot(); mark(); }
    else if (enter) {
      const r = S.P.rows[E.i];
      if (r && r.menu) { const p = edPend = { live: true, t: setTimeout(() => { p.live = false; edMenu(); }, HOLD) }; }   // короткое OK — включить, долгое — меню
      else paneDo();
    }
  }
  let edPend = null;
  function ctyShow(at) {
    const L = S.L;
    S.P = { id: 'cty', cols: 4, i: at, rows: L.countries.map((c, i) => ({ act: async () => { await mut('cc', { cc: c.code, on: !c.on }); if (S.pane === 'cty') ctyShow(i); } })) };
    $('#ctyrows').innerHTML = L.countries.map(c => `<button class="row2">${esc(c.name)}<span class="radio${c.on ? ' on' : ''}"></span></button>`).join('');
    bindRows('#ctyrows');
    $('#ctyfoot').innerHTML = key('← → ↑ ↓', 'выбор') + key('OK', 'включить / выключить') + key('Back', 'назад');
    if (S.pane === 'cty') { fitBody($('#pCty')); mark(); } else showPane('cty', T('Страны встроенных списков'), T('Какие страны iptv-org показывать'), $('#pCty'));
  }
  function actShow(l) {
    S.P = { id: 'act', cols: 1, i: 0, rows: [
      { t: esc(T('Отмена')), icon: I.x, act: () => edShow() },
      { t: esc(T('Изменить адрес')), icon: I.link, act: () => dialog(l) },
      { t: esc(T('Удалить ссылку')), icon: I.trash, act: async () => { const r = await mut('link_del', { id: l.id }); if (r.ok) { toast(T('Ссылка удалена')); S.E.i = 0; edShow(); } } }] };
    $('#actrows').innerHTML = S.P.rows.map(rowHtml).join('');
    bindRows('#actrows');
    showPane('act', l.name, shortUrl(l.url), $('#pAct'));
  }
  async function scanFolder() {
    const r = await M.call('scan');
    if (!r.ok) return toast(T('Что-то пошло не так.'));
    S.L = r.lists; S.listsInfo = r.listsInfo; S.edited = true;
    toast(r.added.length ? T('Найдено новых файлов: {n}. Они выключены', { n: r.added.length })
      : r.removed.length ? T('Файлов убрано из списка: {n}', { n: r.removed.length }) : T('В папке без изменений'));
  }
  // Назад: страны / действия / ввод ссылки → список; внутри списка — к разделам, затем в «Настройки ТВ»
  function paneBack() {
    if (S.pane !== 'ed') return edShow();
    if (S.E.z === 'body') { S.E.z = 'nav'; edShow(); } else settings(3);
  }

  // ---------- ввод ссылки: панель шторки, поле включается только после OK (inputgate.js) ----------
  function dialog(l) {
    S.dlg = { i: 0, id: l ? l.id : '' };
    $('#url').value = l ? l.url : ''; $('#urlerr').hidden = true; $('#ddel').hidden = !l;
    showPane('lnk', T(l ? 'Изменить ссылку' : 'Добавить ссылку'), T('Адрес списка m3u или m3u8'), $('#pLnk'));
  }
  function dclose() { S.dlg = null; $('#url').blur(); edShow(); }
  const dfail = text => { $('#urlerr').textContent = T(text); $('#urlerr').hidden = false; fitBody($('#pLnk')); };
  async function dact(el) {
    if (el.id === 'url') return window.SlimInputGate ? window.SlimInputGate.activate(el) : el.focus();
    const id = S.dlg.id;
    if (el.id === 'dsave') {
      const v = $('#url').value.trim();
      if (!LINK_RE.test(v)) return dfail('Нужен адрес http(s), который заканчивается на .m3u или .m3u8');
      if (!id) toast(T('Скачиваю список…'));
      const r = await M.call(id ? 'link_edit' : 'link_add', id ? { id, url: v } : { url: v });
      if (!r.ok) return dfail(r.code === 'dup' ? 'Такая ссылка уже есть в списке' : r.code === 'limit' ? 'Слишком много ссылок' : 'Нужен адрес http(s), который заканчивается на .m3u или .m3u8');
      S.L = r.lists; S.listsInfo = r.listsInfo; S.edited = true; S.keepAt = !id;
      toast(T(id ? 'Ссылка изменена' : 'Ссылка добавлена и включена'));
    } else if (el.id === 'ddel') {
      const r = await mut('link_del', { id }); if (r.ok) toast(T('Ссылка удалена'));
    }
    dclose();
  }

  function topAct(el) {
    if (el.id === 'tabA' || el.id === 'tabF') { S.fav = el.id === 'tabF'; render(); }
    else if (el.id === 'find') { if (window.SlimInputGate) window.SlimInputGate.activate($('#q')); else $('#q').focus(); }
    else if (el.id === 'mic') M.call('voice');
    else if (el.id === 'country') countries();
    else if (el.id === 'catbtn') catSheet(Math.max(0, CATS.findIndex(c => S.cats.has(c[0]))) + 1);
    else if (el.id === 'hid') toggleHidden();
    else settings(1);
  }

  // ================= пульт и клавиатура =================
  const typing = () => document.activeElement === $('#q') && !$('#q').readOnly;
  function move(k) {
    const d = { ArrowLeft: -1, ArrowRight: 1 }[k];
    if (S.zone === 'top') {
      if (d) S.i = Math.max(0, Math.min(topEls().length - 1, S.i + d));
      else if (k === 'ArrowDown' && (list().length || $('#retry'))) { S.zone = 'grid'; S.i = 0; grid(list()); }
    } else {
      const n = list().length, at = S.i % PAGE, row = Math.floor(at / COLS), col = at % COLS, page = pageStart();
      if (k === 'ArrowRight') { if (col < COLS - 1 && S.i + 1 < n) S.i++; else if (page + PAGE < n) S.i = Math.min(n - 1, page + PAGE + row * COLS); }
      else if (k === 'ArrowLeft') { if (col > 0) S.i--; else if (page > 0) S.i = page - PAGE + row * COLS + COLS - 1; }
      else if (k === 'ArrowDown') { if (row < ROWS - 1) { if (S.i + COLS < n) S.i += COLS; else if (Math.floor((n - 1) / COLS) > Math.floor(S.i / COLS)) S.i = n - 1; } }
      else if (row > 0) S.i -= COLS;
      else { S.zone = 'top'; S.i = 0; return; }
      if (pageStart() !== page) grid(list());
    }
  }
  function back() {
    if (S.dlg) return dclose();
    if (S.pane) return paneBack();
    if (S.sheet) return closeSheet();
    if (inPlayer()) return void M.call('stop');
    if (S.zone !== 'grid') { if (list().length) return toGrid(); }
    if (S.q) { S.q = ''; $('#q').value = ''; S.i = 0; return render(); }
    if (S.fav) { S.fav = false; S.i = 0; return render(); }
    if (S.cats.size) { S.cats.clear(); S.i = 0; return render(); }
    M.call('launcher');
  }
  function menu() {
    if (S.dlg) return dclose();
    if (S.pane) return S.pane === 'ed' ? edMenu() : paneBack();
    if (S.sheet) return closeSheet();
    if (inPlayer()) return S.player.channel ? streams(S.player.channel) : undefined;
    if (S.zone !== 'top') { S.zone = 'top'; S.i = 0; mark(); } else if (list().length) toGrid();
  }

  let ok = null, num = null;       // нажатая OK и нажатая цифра: короткое — по отпусканию, долгое — по таймеру
  function press() {
    if (inPlayer()) { const b = $('#pmid').querySelectorAll('.btn')[S.bi]; if (b) b.click(); return; }
    if (S.zone === 'top') return topAct(topEls()[S.i]);
    const c = list()[S.i];
    if (!c) { const r = $('#retry'); if (r) r.click(); return; }
    const p = ok = { c, t: setTimeout(() => { p.c = null; streams(c); }, HOLD) };
  }
  window.addEventListener('keydown', e => {
    const k = e.key, enter = k === 'Enter' || k === ' ';
    if (typing()) {
      if (k === 'Enter' || k === 'ArrowDown' || isBack(e)) { e.preventDefault(); e.stopPropagation(); $('#q').blur(); if (!isBack(e) && list().length) toGrid(); else mark(); }
      return;
    }
    if (S.dlg) {
      const f = $('#url');
      if (document.activeElement === f && !f.readOnly) {
        if (k === 'Enter' || isBack(e)) { e.preventDefault(); e.stopPropagation(); f.blur(); if (k === 'Enter') S.dlg.i = dlgEls().indexOf($('#dsave')); mark(); }
        return;
      }
    }
    const digit = /^[1-9]$/.test(k);
    if (!ARROWS.includes(k) && !enter && !isBack(e) && !MENU_KEYS.includes(k) && !digit) return;
    e.preventDefault(); e.stopPropagation();
    if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
    if (e.repeat && !ARROWS.includes(k)) return;
    if (isBack(e)) return back();
    if (MENU_KEYS.includes(k)) return menu();
    if (digit) {      // коротко — включить (по отпусканию), долго на канале — в избранное
      if (S.sheet || S.dlg || num) return;
      const c = focused(), q = num = { k, t: setTimeout(() => { q.t = 0; if (c) bind(c, k); else tune(k); }, HOLD) };
      return;
    }
    if (S.dlg) {
      const n = dlgEls().length, i = S.dlg.i;
      if (enter) return dact(dlgEls()[i]);
      if (k === 'ArrowDown' && i === 0) S.dlg.i = 1; else if (k === 'ArrowUp') S.dlg.i = 0;
      else if (k === 'ArrowLeft' && i > 1) S.dlg.i--; else if (k === 'ArrowRight' && i > 0) S.dlg.i = Math.min(n - 1, i + 1);
      return mark();
    }
    if (S.pane) {
      if (S.P.id === 'ed') return edKey(k, enter);
      if (enter) return paneDo();
      const P = S.P, to = P.i + ({ ArrowLeft: P.cols > 1 ? -1 : 0, ArrowRight: P.cols > 1 ? 1 : 0, ArrowUp: -P.cols, ArrowDown: P.cols }[k] || 0);
      if (to >= 0 && to < P.rows.length) { P.i = to; mark(); }
      return;
    }
    if (S.sheet) {
      if (enter) return choose(S.si);
      const n = S.sheet.items.length, cols = S.sheet.kind === 'grid' ? COLS : 1;
      const d = S.sheet.kind === 'tiles' ? { ArrowLeft: -1, ArrowRight: 1 }[k] : S.sheet.kind === 'list' ? { ArrowUp: -1, ArrowDown: 1 }[k]
        : { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols }[k];
      if (d && S.si + d >= 0 && S.si + d < n) { S.si += d; mark(); }
      return;
    }
    if (inPlayer()) {
      if (k === 'ArrowLeft' || k === 'ArrowRight') { S.bi = k === 'ArrowLeft' ? 0 : 1; mark(); }
      else if (enter) press();
      return;
    }
    if (enter) { if (!ok) press(); return; }
    if (ok) { clearTimeout(ok.t); ok = null; }
    move(k); mark();
  }, true);
  window.addEventListener('keyup', e => {
    if (edPend && (e.key === 'Enter' || e.key === ' ')) { const p = edPend; edPend = null; clearTimeout(p.t); if (p.live && S.pane === 'ed') paneDo(); return; }
    if (num && e.key === num.k) { const q = num; num = null; if (q.t) { clearTimeout(q.t); tune(q.k); } return; }
    if (!ok || (e.key !== 'Enter' && e.key !== ' ')) return;
    const p = ok; ok = null; clearTimeout(p.t);
    if (p.c && !S.sheet && !inPlayer() && S.zone === 'grid') watch(p.c);
  }, true);

  // ================= события Python =================
  M.on('menu', menu);
  M.on('toast', d => d && d.text && toast(d.text));
  M.on('changed', () => load());
  M.on('activated', () => { if (!inPlayer() && !S.sheet && !S.dlg && !S.busy) load(); });
  // Голосовая команда: показать список, избранное, категорию или то, что искали
  M.on('view', d => {
    if (!d) return;
    closeSheet(true);
    S.fav = d.tab === 'fav'; S.cats = new Set(d.cat && CATS.some(c => c[0] === d.cat) ? [d.cat] : []); S.q = d.q || ''; $('#q').value = S.q;
    S.zone = 'grid'; S.i = 0;
    render();
  });

  // ================= мышь и поле поиска =================
  [$('#tabA'), $('#tabF'), $('#catbtn'), $('#mic'), $('#country'), $('#hid'), $('#gear')].forEach(el => { el.onclick = () => { S.zone = 'top'; S.i = Math.max(0, topEls().indexOf(el)); el.blur(); mark(); topAct(el); }; });
  $('#q').addEventListener('input', e => { S.q = e.target.value; const zone = S.zone, i = S.i; S.zone = 'top'; render(); S.zone = zone; S.i = i; mark(); });
  ['dcancel', 'dsave', 'ddel'].forEach(id => { $('#' + id).onclick = () => dact($('#' + id)); });
  $('#scrim').onclick = () => closeSheet(); $('#shx').onmousedown = e => e.preventDefault();
  $('#shx').onclick = () => { if (S.dlg) dclose(); else if (S.pane) paneBack(); else closeSheet(); };
  $('#shx').setAttribute('aria-label', T('Закрыть'));
  document.addEventListener('contextmenu', e => e.preventDefault(), true);

  // ================= старт =================
  $('#tabA').textContent = T('Все каналы'); $('#tabF').textContent = T('Избранное');
  $('#findico').innerHTML = I.search; $('#findico').style.display = 'flex'; $('#q').placeholder = T('Название канала');
  $('#mic').innerHTML = I.mic; $('#mic').hidden = !M.boot.voice; $('#mic').setAttribute('aria-label', T('Голосовой поиск'));
  $('#gear').innerHTML = I.gear; $('#gear').setAttribute('aria-label', T('Настройки'));
  $('#dlgs').textContent = T('Адрес списка m3u или m3u8. Каналы будут автоматически распределены по странам.');
  $('#dcancel').textContent = T('Отмена'); $('#dsave').textContent = T('Сохранить'); $('#ddel').textContent = T('Удалить ссылку');
  setTimeout(() => loading(false), 600);
  load();
})();
