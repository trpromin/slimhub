/* «ТВ» Slimhub: интерфейс по макету из прототипа лаунчера.
 * Каналы — плитками 4 × 3, страницы листаются вбок. Вверху — все каналы / избранное, поиск, страна и настройки,
 * ниже — категории. Управление: стрелки, OK (коротко — смотреть, долго — выбор потока), 1–9 (коротко — канал из
 * избранного, долго на канале — поставить его на эту цифру), Menu — верхняя панель, Back.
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
    re: ico('M20 12a8 8 0 1 1-2.3-5.6M20 3v4h-4')
  };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const norm = s => String(s).toLowerCase().replace(/ё/g, 'е').trim();

  const CATS = [['', 'Все'], ['general', 'Общие'], ['news', 'Новости'], ['edu', 'Познавательные'], ['kids', 'Детские'], ['sport', 'Спорт'], ['music', 'Музыка']];
  const COLS = 4, ROWS = 3, PAGE = COLS * ROWS, HOLD = 600;

  const S = {
    channels: [], favorites: [], country: '', countryName: '', countries: [], auto: false, url: '',
    busy: true, failed: false,
    fav: false, cat: '', q: '',
    zone: 'grid', i: 0,                    // где фокус: top | cat | grid, и номер в этой зоне
    sheet: null, si: 0, dlg: null,
    player: { state: 'off', channel: null, stream: 0 }, bi: 0,
    last: null,                            // чем включали: список для ↑↓ в плеере
    seen: null, refocus: null              // что шло в плеере: по возвращении фокус — на этот канал
  };

  const list = () => (S.fav ? S.favorites : S.channels).filter(c => (!S.cat || c.cats.includes(S.cat)) && (!S.q || norm(c.name).includes(norm(S.q))));
  const pageStart = () => Math.floor(S.i / PAGE) * PAGE;
  const topEls = () => [$('#tabA'), $('#tabF'), $('#find'), $('#mic'), $('#country'), $('#gear')].filter(e => !e.hidden);
  const catEls = () => [...$('#cats').children];
  const inPlayer = () => S.player.state !== 'off';

  let toastT = 0;
  function toast(text) {
    const el = $('#toast'); el.textContent = text; el.classList.add('on');
    clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('on'), 3500);
  }
  const loading = on => $('#cload').classList.toggle('on', !!on);

  // ================= каналы =================
  function take(r) {
    for (const k of ['channels', 'favorites', 'country', 'countryName', 'countries', 'auto', 'url', 'etag']) if (r[k] !== undefined) S[k] = r[k];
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
    return `<button class="card"><span class="cov">${esc(letters(c.name))}${url ? `<img src="${esc(url)}" alt="" loading="lazy">` : ''}</span>`
      + (c.digit ? `<span class="num">${esc(c.digit)}</span>` : '')
      + `<b>${esc(c.name)}</b><small>${esc(c.streams.length ? T('Потоков: {n}', { n: c.streams.length }) : T('Нет потоков'))}</small></button>`;
  }
  const emptyHtml = (title, text, retry) => `<div class="empty"><b>${esc(T(title))}</b><span>${esc(T(text))}</span>${retry ? `<button class="btn" id="retry">${esc(T('Повторить'))}</button>` : ''}</div>`;

  // Страница 4 × 3; соседние — листанием вбок, по бокам галочки для мыши (как в SlimTube)
  function grid(L) {
    const from = pageStart(), box = $('#grid');
    if (S.busy && !S.channels.length) box.innerHTML = '<div class="spin"></div>';
    else if (L.length) box.innerHTML = L.slice(from, from + PAGE).map(cardHtml).join('');
    else if (S.fav && !S.favorites.length) box.innerHTML = emptyHtml('В избранном пусто', 'Выберите канал и удерживайте цифру 1–9.');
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
    $('#cats').innerHTML = CATS.map(([c, n]) => `<button class="pill${c === S.cat ? ' on' : ''}">${esc(T(n))}</button>`).join('');
    catEls().forEach((b, i) => { b.onclick = () => { S.cat = CATS[i][0]; S.i = 0; render(); }; });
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
    if (S.sheet) { const o = $('#opts').children[S.si]; if (o) { o.classList.add('f'); o.scrollIntoView({ block: 'nearest' }); } return; }
    if (inPlayer()) { const b = $('#pmid').querySelectorAll('.btn')[S.bi]; if (b) b.classList.add('f'); return; }
    if (S.zone === 'grid' && !list().length) { const r = $('#retry'); if (r) r.classList.add('f'); return; }
    const el = S.zone === 'top' ? topEls()[S.i] : S.zone === 'cat' ? catEls()[S.i] : $('#grid').querySelectorAll('.card')[S.i - pageStart()];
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
    if (S.dlg) dclose();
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
    $('#opts').className = sh.kind === 'tiles' ? 'opts' : sh.kind === 'grid' ? 'list2 grid4' : 'list2';
    $('#opts').innerHTML = sh.items.map(r => `<button class="${sh.kind === 'tiles' ? 'opt' : 'row2'}">${r.html}</button>`).join('');
    [...$('#opts').children].forEach((b, i) => { b.onclick = () => choose(i); });
    $('#sheet').classList.add('on'); $('#scrim').classList.add('on'); mark();
  }
  function closeSheet(quiet) {
    const sh = S.sheet; if (!sh) return;
    S.sheet = null; $('#sheet').classList.remove('on'); $('#scrim').classList.remove('on');
    if (!quiet && sh.cancel) sh.cancel();
    mark();
  }
  function choose(i) {
    const item = S.sheet && S.sheet.items[i]; if (!item) return;
    if (!item.go) return closeSheet();
    closeSheet(true); item.go();
  }
  const cancel = html => ({ html: html || esc(T('Отмена')) });

  function streams(c) {
    if (!c) return;
    const rows = c.streams.map((s, i) => {
      const note = [s.q ? s.q + 'p' : '', s.geo ? T('с ограничением по стране') : '', s.partial ? T('не круглосуточно') : '', s.own ? T('из своей ссылки') : ''].filter(Boolean).map(esc);
      if (s.bad) note.push(`<span class="warn">${esc(T('не отвечал'))}</span>`);
      return { html: `<span class="dot${c.pick === i ? ' on' : ''}"></span>${esc(s.src || T('поток') + ' ' + (i + 1))}<small>${note.join(' · ')}</small>`,
        go: () => play(c, { stream: i, ids: S.last || undefined }) };
    });
    sheet({ title: c.name, sub: T('Выберите поток'), kind: 'list', at: (c.pick >= 0 ? c.pick : 0) + (rows.length ? 1 : 0),
      items: [cancel(), ...rows], cancel: () => { if (S.player.state === 'menu') M.call('resume'); } });
  }
  function countries() {
    const items = S.countries.map(c => ({ html: `<span class="dot${c.code === S.country ? ' on' : ''}"></span>${esc(c.name)}`,
      go: () => { S.cat = ''; S.q = ''; $('#q').value = ''; S.fav = false; S.zone = 'grid'; S.i = 0; S.channels = []; S.countryName = c.name; load('country', { cc: c.code }); } }));
    sheet({ title: T('Страна'), sub: T('Списки iptv-org'), kind: 'grid', at: S.countries.findIndex(c => c.code === S.country) + 1, items: [cancel(), ...items] });
  }
  const tile = (icon, l, small, extra) => `<span class="ico">${icon}</span><span class="l"><b>${esc(T(l))}</b>${small ? `<small>${esc(T(small))}</small>` : ''}</span>${extra || ''}`;
  function settings(at) {
    sheet({ title: T('Настройки ТВ'), sub: T('Страна выбирается кнопкой вверху'), kind: 'tiles', at, items: [
      cancel(tile(I.x, 'Отмена')),
      { html: tile(I.auto, 'Автовыбор', S.auto ? 'потока: включён' : 'потока: выключен', `<span class="dot${S.auto ? ' on' : ''}"></span>`),
        go: async () => { const r = await M.call('auto', { on: !S.auto }); if (r.ok) { S.auto = r.auto; settings(1); } } },
      { html: tile(I.re, 'Обновить списки', 'скачать заново'), go: async () => { const r = await load('list', { force: true }); if (r.ok && !S.failed) toast(T('Списки обновлены')); } },
      { html: tile(I.link, 'Своя ссылка', S.url ? 'm3u: задана' : 'm3u: не задана'), go: dialog }] });
  }

  // ---------- окно ввода ссылки: поле включается только после OK (inputgate.js) ----------
  function dialog() {
    S.dlg = { i: 0 }; $('#url').value = S.url; $('#urlerr').hidden = true; $('#ddel').hidden = !S.url; $('#shade').hidden = false; mark();
  }
  function dclose() { S.dlg = null; $('#url').blur(); $('#shade').hidden = true; mark(); }
  async function saveUrl(url) {
    const r = await M.call('url', { url });
    if (!r.ok) { $('#urlerr').textContent = T('Нужен адрес http(s), который заканчивается на .m3u или .m3u8'); $('#urlerr').hidden = false; return; }
    take(r); S.failed = !S.channels.length; dclose(); render(); toast(T(url ? 'Ссылка сохранена' : 'Ссылка удалена'));
  }
  function dact(el) {
    if (el.id === 'url') return window.SlimInputGate ? window.SlimInputGate.activate(el) : el.focus();
    if (el.id === 'dsave') return saveUrl($('#url').value.trim());
    if (el.id === 'ddel') return saveUrl('');
    dclose();
  }

  function topAct(el) {
    if (el.id === 'tabA' || el.id === 'tabF') { S.fav = el.id === 'tabF'; render(); }
    else if (el.id === 'find') { if (window.SlimInputGate) window.SlimInputGate.activate($('#q')); else $('#q').focus(); }
    else if (el.id === 'mic') M.call('voice');
    else if (el.id === 'country') countries();
    else settings(1);
  }

  // ================= пульт и клавиатура =================
  const typing = () => document.activeElement === $('#q') && !$('#q').readOnly;
  function move(k) {
    const d = { ArrowLeft: -1, ArrowRight: 1 }[k];
    if (S.zone === 'top') {
      if (d) S.i = Math.max(0, Math.min(topEls().length - 1, S.i + d));
      else if (k === 'ArrowDown') { S.zone = 'cat'; S.i = CATS.findIndex(c => c[0] === S.cat); }
    } else if (S.zone === 'cat') {
      if (d) S.i = Math.max(0, Math.min(CATS.length - 1, S.i + d));
      else if (k === 'ArrowUp') { S.zone = 'top'; S.i = 0; }
      else if (k === 'ArrowDown' && (list().length || $('#retry'))) { S.zone = 'grid'; S.i = 0; grid(list()); }
    } else {
      const n = list().length, at = S.i % PAGE, row = Math.floor(at / COLS), col = at % COLS, page = pageStart();
      if (k === 'ArrowRight') { if (col < COLS - 1 && S.i + 1 < n) S.i++; else if (page + PAGE < n) S.i = Math.min(n - 1, page + PAGE + row * COLS); }
      else if (k === 'ArrowLeft') { if (col > 0) S.i--; else if (page > 0) S.i = page - PAGE + row * COLS + COLS - 1; }
      else if (k === 'ArrowDown') { if (row < ROWS - 1) { if (S.i + COLS < n) S.i += COLS; else if (Math.floor((n - 1) / COLS) > Math.floor(S.i / COLS)) S.i = n - 1; } }
      else if (row > 0) S.i -= COLS;
      else { S.zone = 'cat'; S.i = CATS.findIndex(c => c[0] === S.cat); return; }
      if (pageStart() !== page) grid(list());
    }
  }
  function back() {
    if (S.dlg) return dclose();
    if (S.sheet) return closeSheet();
    if (inPlayer()) return void M.call('stop');
    if (S.zone !== 'grid') { if (list().length) return toGrid(); }
    if (S.q) { S.q = ''; $('#q').value = ''; S.i = 0; return render(); }
    if (S.fav) { S.fav = false; S.i = 0; return render(); }
    if (S.cat) { S.cat = ''; S.i = 0; return render(); }
    M.call('launcher');
  }
  function menu() {
    if (S.dlg) return dclose();
    if (S.sheet) return closeSheet();
    if (inPlayer()) return S.player.channel ? streams(S.player.channel) : undefined;
    if (S.zone !== 'top') { S.zone = 'top'; S.i = 0; mark(); } else if (list().length) toGrid();
  }

  let ok = null, num = null;       // нажатая OK и нажатая цифра: короткое — по отпусканию, долгое — по таймеру
  function press() {
    if (inPlayer()) { const b = $('#pmid').querySelectorAll('.btn')[S.bi]; if (b) b.click(); return; }
    if (S.zone === 'top') return topAct(topEls()[S.i]);
    if (S.zone === 'cat') { S.cat = CATS[S.i][0]; return render(); }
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
    closeSheet(true); if (S.dlg) dclose();
    S.fav = d.tab === 'fav'; S.cat = CATS.some(c => c[0] === d.cat) ? d.cat : ''; S.q = d.q || ''; $('#q').value = S.q;
    S.zone = 'grid'; S.i = 0;
    render();
  });

  // ================= мышь и поле поиска =================
  [$('#tabA'), $('#tabF'), $('#mic'), $('#country'), $('#gear')].forEach(el => { el.onclick = () => { S.zone = 'top'; S.i = Math.max(0, topEls().indexOf(el)); el.blur(); mark(); topAct(el); }; });
  $('#q').addEventListener('input', e => { S.q = e.target.value; const zone = S.zone, i = S.i; S.zone = 'cat'; render(); S.zone = zone; S.i = i; mark(); });
  ['dcancel', 'dsave', 'ddel'].forEach(id => { $('#' + id).onclick = () => dact($('#' + id)); });
  $('#scrim').onclick = () => closeSheet(); $('#shx').onclick = () => closeSheet(); $('#shx').onmousedown = e => e.preventDefault();
  $('#shx').setAttribute('aria-label', T('Закрыть'));
  document.addEventListener('contextmenu', e => e.preventDefault(), true);

  // ================= старт =================
  $('#tabA').textContent = T('Все каналы'); $('#tabF').textContent = T('Избранное');
  $('#findico').innerHTML = I.search; $('#findico').style.display = 'flex'; $('#q').placeholder = T('Название канала');
  $('#mic').innerHTML = I.mic; $('#mic').hidden = !M.boot.voice; $('#mic').setAttribute('aria-label', T('Голосовой поиск'));
  $('#gear').innerHTML = I.gear; $('#gear').setAttribute('aria-label', T('Настройки'));
  $('#dlgt').textContent = T('Своя ссылка на список');
  $('#dlgs').textContent = T('Адрес списка m3u или m3u8. Каналы будут автоматически распределены по странам.');
  $('#dcancel').textContent = T('Отмена'); $('#dsave').textContent = T('Сохранить'); $('#ddel').textContent = T('Удалить ссылку');
  $('#dfoot').innerHTML = key('OK', 'ввести адрес') + key('Back', 'назад');
  setTimeout(() => loading(false), 600);
  load();
})();
