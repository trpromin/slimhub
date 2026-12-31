/* Фотографии Slimhub: интерфейс по макету «Slimhub Фотографии».
 * Экраны: вход с телефона (QR) → все фото (сетка по месяцам) · альбомы → внутри альбома → просмотр со слайдшоу.
 * Меню шестерёнки (шторка снизу): отмена, «Музыка поверх фото», обновить библиотеку, выход из профиля.
 * Управление с пульта: стрелки, OK, Back, PageUp/PageDown, P (слайдшоу), + и − (масштаб). Мышь и колесо тоже работают.
 * Сетка виртуальная: в странице только видимые строки, поэтому тысячи снимков не тормозят ТВ.
 */
(function () {
  'use strict';
  const P = window.Photos;
  const { T, lang, month, day } = window.PhotosI18n;
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];

  const stage = $('#stage');
  const scaleMode = (window.SlimStage.MODES || []).includes(P.boot.scaleMode) ? P.boot.scaleMode : 'adaptive';
  const fit = () => { window.SlimStage.apply(stage, scaleMode); if (S.screen === 'photos' || S.screen === 'album') grid && grid.relayout(); };
  const BACK_KEYS = ['Escape', 'BrowserBack', 'GoBack', 'Back', 'Exit'];
  const BACK_CODES = [166, 461, 10009];
  const isBack = e => BACK_KEYS.includes(e.key) || BACK_CODES.includes(e.keyCode);
  // Пуск/пауза и перемотка: кнопки из «Настройки → Пульт и ввод» лаунчера (play, rewind, forward) плюс коды пультов webOS и Tizen.
  let KEYS = P.boot.keys || { play: ['MediaPlayPause', 'p'], rewind: ['MediaRewind', 'j'], forward: ['MediaFastForward', 'l'] };
  P.on('keys', d => { KEYS = d; });
  const MEDIA_CODES = { play: [179, 415, 19], rewind: [412, 177], forward: [417, 176] };
  const normKey = k => (typeof k === 'string' && k.length === 1 ? k.toLowerCase() : k);
  const PLAY_KEYS = ['MediaPlayPause', 'MediaPlay', 'MediaPause'];
  // перемотка и соседний трек — одно и то же: предыдущий / следующий альбом
  const REWIND_KEYS = ['MediaRewind', 'MediaTrackPrevious'], FORWARD_KEYS = ['MediaFastForward', 'MediaTrackNext'];
  const mediaAct = e => ['play', 'rewind', 'forward'].find(a => (KEYS[a] || []).includes(normKey(e.key)) || MEDIA_CODES[a].includes(e.keyCode)
    || (a === 'play' && PLAY_KEYS.includes(e.key)) || (a === 'rewind' && REWIND_KEYS.includes(e.key)) || (a === 'forward' && FORWARD_KEYS.includes(e.key)));
  // мультимедийные кнопки пульта ловит GTK (в WebKit они не доходят) и присылает событием — обрабатываем как обычное нажатие
  P.on('mediakey', d => { if (d && d.key) document.dispatchEvent(new KeyboardEvent('keydown', { key: d.key, bubbles: true, cancelable: true })); });
  const store = {
    get(k) { try { return localStorage.getItem('photos.' + k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem('photos.' + k, v); } catch (e) { /* без хранилища — не запоминаем */ } }
  };

  // ---------- значки ----------
  const ico = d => `<svg class="svg-ico" viewBox="0 0 24 24"><path d="${d}"/></svg>`;
  const I = {
    gear: ico('M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h0a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h0a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v0a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z'),
    photos: ico('M3 7a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3zM9 10m-1.8 0a1.8 1.8 0 1 0 3.6 0a1.8 1.8 0 1 0-3.6 0M21 16l-5-5-8 8'),
    albums: ico('M3 9a2.5 2.5 0 0 1 2.5-2.5h9A2.5 2.5 0 0 1 17 9v9a2.5 2.5 0 0 1-2.5 2.5h-9A2.5 2.5 0 0 1 3 18zM7 4h12a2 2 0 0 1 2 2v10'),
    search: ico('M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4'), mic: ico('M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3'),
    back: ico('M15 5l-7 7 7 7'), left: ico('M15 5l-7 7 7 7'), right: ico('M9 5l7 7-7 7'),
    x: ico('M6 6l12 12M18 6L6 18'),
    music: ico('M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z'),
    re: ico('M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5'),
    out: ico('M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4M10 17l5-5-5-5M15 12H3'),
    play: ico('M7 4l13 8-13 8z'), stop: ico('M6 6h12v12H6z'),
    zout: ico('M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-4.3-4.3M8 11h6'),
    zin: ico('M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-4.3-4.3M8 11h6M11 8v6'),
    info: ico('M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 11v5M12 8h.01'),
    eye: ico('M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z'),
    eyeoff: ico('M3 3l18 18M10.6 6.1A9.6 9.6 0 0 1 12 5c6 0 10 7 10 7a17 17 0 0 1-3.2 3.9M6.6 6.7C3.9 8.4 2 12 2 12s4 7 10 7a9.7 9.7 0 0 0 4-.9M9.9 9.9a3 3 0 0 0 4.2 4.2'),
    sortdesc: ico('M3 6h10M3 12h7M3 18h4M17 5v14M13 15l4 4 4-4'),
    sortasc: ico('M3 6h4M3 12h7M3 18h10M17 19V5M13 9l4-4 4 4'),
    photo: ico('M3 6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM9 10a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM21 16l-5-5-8 8')
  };
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  // ---------- данные ----------
  let PH = [];          // все снимки
  let ALB = [];         // альбомы
  let CUR = [];         // снимки открытого альбома
  const prep = a => { a.y = +a.t.slice(0, 4); a.m = +a.t.slice(5, 7) - 1; a.d = +a.t.slice(8, 10); return a; };
  const mb = b => b ? (b / 1048576).toFixed(1).replace('.', lang === 'en' ? '.' : ',') + ' ' + T('МБ') : '';
  const fmtDay = p => day(p.y, p.m, p.d);
  const rangeDay = (a, b) => a && b ? day(+a.slice(0, 4), +a.slice(5, 7) - 1, +a.slice(8, 10)) + ' — ' + day(+b.slice(0, 4), +b.slice(5, 7) - 1, +b.slice(8, 10)) : '';

  // ---------- состояние ----------
  const S = {
    phase: 'boot', screen: 'login', sel: 0, albSel: 0, album: null, albumSel: 0, vi: 0, vlist: null, vFrom: 'photos',
    musicKeys: !!P.boot.musicKeys, z: 1, px: 0, py: 0, hide: true, ctl: -1, sheet: false, gear: false, topIdx: 0, menu: false, opt: 0,
    login: { state: 'search' }, loadErr: ''
  };
  let grid = null;      // сетка текущего экрана («Все фото» или внутри альбома)
  const SCREENS = ['login', 'photos', 'albums', 'viewer'];

  function loading(on) { const el = $('#cload'); if (el) el.classList.toggle('on', !!on); }
  let toastT = 0;
  function toast(text, err) {
    const el = $('#toast'); el.textContent = text; el.classList.toggle('err', !!err); el.classList.add('on');
    clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('on'), err ? 6000 : 3000);
  }
  const ERR = {
    no_server: 'Immich не найден на этом сервере.', network: 'Сервер не отвечает. Проверьте, что Immich запущен.',
    port_busy: 'Порты 8420–8424 заняты другими программами.', auth: 'Сеанс истёк, войдите снова.', server: 'Не удалось загрузить фото.'
  };
  const errText = r => T(ERR[r && r.code] || 'Что-то пошло не так.');

  // ================= сцена и экраны =================
  function show(name) {
    ssStop(true); closeMenu(); S.gear = false; gearFocus();
    S.screen = name;
    const map = name === 'album' ? 'albums' : name;
    SCREENS.forEach(id => $('#' + id).classList.toggle('on', id === map));
    if (name !== 'album') $('#alscroll').hidden = true;
    if (name === 'photos') renderPhotos();
    else if (name === 'albums') renderAlbums();
    else if (name === 'album') renderAlbum();
    else if (name === 'login') renderLogin();
    else if (name === 'viewer') { panels(false); renderViewer(true); }
  }
  // при входе в просмотр строка подсказок видна 4 секунды, потом прячется вместе с панелью
  let hintT = 0;
  function showHints() {
    const v = $('#viewer'); v.classList.add('hints-on'); clearTimeout(hintT);
    hintT = setTimeout(() => v.classList.remove('hints-on'), 4000);
  }

  // ================= вход с телефона =================
  async function startLogin() {
    S.phase = 'login'; S.login = { state: 'search' }; S.lf = 0;
    loading(false); show('login');
    const r = await P.call('pairStart');
    if (S.phase !== 'login') return;
    if (r.ok) S.login = { state: 'wait', url: r.url, address: r.address, server: r.server };
    else S.login = { state: 'error', err: errText(r) };
    renderLogin();
  }
  // Экран — общий для всех входов по QR (web/qrlogin.js); кнопки: «Новый код» и «Закрыть».
  function renderLogin() {
    const L = S.login, wait = L.state === 'wait', busy = L.state === 'search', ok = L.state === 'ok';
    $('#ltitle').textContent = T('Фотографии');
    $('#lblock').innerHTML = window.SlimhubQr.block({
      cap: L.server ? T('Immich · сервер {s}', { s: window.SlimhubQr.shortUrl(L.server) }) : 'Immich',
      title: ok ? T('Вход выполнен') : wait || busy ? T('Войдите с телефона') : T('Вход не выполнен'),
      steps: [T('Наведите камеру телефона на QR-код.'), T('Введите логин и пароль Immich.')],
      note: T('Ваш сервер Slimhub не сохраняет ваш пароль.'),
      state: wait ? 'wait' : busy ? 'busy' : ok ? 'ok' : 'error', url: L.url, address: wait ? L.address : '',
      status: wait ? T('Жду подтверждения на телефоне') : busy || ok ? '' : L.state === 'expired' ? T('Ссылка устарела. Нажмите «Новый код».') : L.err
    });
    $('#lfoot').innerHTML = `<span><kbd>← →</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('нажать')}</span><span><kbd>Back</kbd>${T('главная')}</span>`;
    $('#lbtn').textContent = T('Новый код'); $('#lclose').textContent = ok ? T('Готово') : T('Закрыть'); $('#lclose').classList.toggle('go', ok);
    $('#lbtn').hidden = busy || ok; $('#lclose').hidden = false;
    $('#lbtn').classList.toggle('go', !wait);
    const f = busy || ok ? 1 : S.lf;
    $('#lbtn').classList.toggle('f', f === 0); $('#lclose').classList.toggle('f', f === 1);
  }
  P.on('pair', d => {
    if (S.phase !== 'login') return;
    if (d.state === 'ok') {
      if (d.account) S.account = d.account;      // имя профиля — в подзаголовок «Настроек»
      S.login = { state: 'ok' }; renderLogin();
      setTimeout(() => { if (S.phase === 'login' && S.login.state === 'ok') { S.phase = 'lib'; loadLibrary(); } }, 2000);
    }
    else if (d.state === 'expired') { S.login = { state: 'expired' }; renderLogin(); }
  });
  P.on('auth', () => { if (S.phase === 'lib') { toast(T('Сеанс истёк, войдите снова.'), true); startLogin(); } });
  // Menu пульта: прыжок на верхний левый элемент (вкладка «Все фото» или «← Альбомы»); повторное нажатие — обратно в сетку.
  // В просмотре — показать или спрятать панель управления.
  P.on('menu', () => {
    if (S.phase !== 'lib') return;
    if (S.menu) { closeMenu(); return; }
    if (S.screen === 'viewer') { panels(S.hide); return; }
    if (!['photos', 'albums', 'album'].includes(S.screen)) return;
    if (S.gear) gearOff(); else gearOn(0);
  });
  $('#lbtn').onclick = () => startLogin();
  const finishLogin = () => { if (S.phase === 'login' && S.login.state === 'ok') { S.phase = 'lib'; loadLibrary(); } };
  $('#lclose').onclick = () => (S.login && S.login.state === 'ok' ? finishLogin() : P.call('home'));

  // ================= библиотека =================
  const MIN_SPLASH = 2500;      // ручное обновление: заставка Slimhub не короче 2,5 с, чтобы было видно, что оно было
  async function loadLibrary(refresh) {
    S.phase = 'lib'; S.loadErr = '';
    loading(true);
    const t0 = Date.now();
    const r = await P.call('library', { refresh: !!refresh });
    if (refresh) { const left = MIN_SPLASH - (Date.now() - t0); if (left > 0) await new Promise(res => setTimeout(res, left)); }
    if (!r.ok) {
      if (r.code === 'auth') { loading(false); return startLogin(); }
      PH = []; ALB = []; S.loadErr = errText(r); loading(false); show('photos'); toast(S.loadErr, true); return;
    }
    PH = (r.photos || []).map(prep); ALB = sortAlbums(r.albums || []);
    S.sel = 0; S.albSel = 0; S.album = null; S.filter = null; S.libReady = true;
    loading(false); show('photos');
    if (refresh) toast(T('Библиотека обновлена'));
    if (S.wantFilter) { const f = S.wantFilter; S.wantFilter = null; applyFilter(f); }
  }

  // ================= голосовой поиск лаунчера: человек, альбом, год =================
  // {person, name, album, albumName, year}. Только альбом — обычный экран альбома; иначе тот же экран с отобранными
  // снимками и заголовком «Маша · 2019», «Назад» из него — во «Все фото». До входа и загрузки библиотеки команда ждёт.
  P.on('openFilter', f => { if (!f) return; if (S.phase !== 'lib' || !S.libReady) { S.wantFilter = f; return; } applyFilter(f); });
  async function applyFilter(f) {
    if (f.album && !f.person && !f.year) {
      const k = ALB.findIndex(a => a.id === f.album);
      if (k >= 0) return openAlbum(k);
    }
    ssStop(true); closeMenu();
    loading(true);
    const r = await P.call('filter', { person: f.person || undefined, album: f.album || undefined, year: f.year || undefined });
    loading(false);
    if (!r.ok) { if (r.code !== 'auth') toast(errText(r), true); return; }
    CUR = (r.photos || []).map(prep);
    S.album = null; S.albumSel = 0;
    S.filter = { title: [f.name, f.albumName, f.year].filter(Boolean).join(' · ') || T('Фото'),
      sub: CUR.length ? T('Снимков: {n}', { n: CUR.length }) : '' };
    show('album');
  }

  // ================= виртуальная сетка =================
  // Строки: заголовок месяца или ряд плиток. Положение считается по высотам, в странице только видимые строки.
  function makeGrid(scroller, mount, items, o) {
    const G = { items, rows: [], rowOf: [], colOf: [], total: 0, tile: 0, cols: 0, live: new Map(), o };
    const GAP = 10, PAD = 48, HEAD = 56;
    G.relayout = function () {
      const W = Math.max(300, scroller.clientWidth - PAD * 2);
      G.cols = o.cols ? o.cols(scroller.clientWidth) : (W > 1300 ? 8 : W > 1000 ? 6 : 5);
      G.tile = Math.floor((W - GAP * (G.cols - 1)) / G.cols);
      G.rows = []; G.rowOf = new Array(items.length); G.colOf = new Array(items.length);
      let top = 0, i = 0;
      while (i < items.length) {
        let end = i + 1;
        if (o.groups) { const key = items[i].y * 12 + items[i].m; while (end < items.length && items[end].y * 12 + items[end].m === key) end++; G.rows.push({ k: 'h', top, h: HEAD, label: month(items[i].y, items[i].m) + ' ' + items[i].y, count: end - i }); top += HEAD; }
        else end = items.length;
        for (let a = i; a < end; a += G.cols) {
          const b = Math.min(end, a + G.cols);
          G.rows.push({ k: 'r', top, h: G.tile + GAP, from: a, to: b });
          for (let j = a; j < b; j++) { G.rowOf[j] = G.rows.length - 1; G.colOf[j] = j - a; }
          top += G.tile + GAP;
        }
        i = end;
      }
      G.total = top;
      mount.style.height = G.total + 'px';
      mount.innerHTML = ''; G.live.clear();
      G.render();
    };
    G.render = function () {
      const vt = scroller.scrollTop - 500, vb = scroller.scrollTop + scroller.clientHeight + 500;
      // первая видимая строка — бинарным поиском
      let lo = 0, hi = G.rows.length - 1;
      while (lo < hi) { const m = (lo + hi) >> 1; if (G.rows[m].top + G.rows[m].h < vt) lo = m + 1; else hi = m; }
      const want = new Set();
      for (let r = lo; r < G.rows.length && G.rows[r].top < vb; r++) want.add(r);
      for (const [r, el] of G.live) if (!want.has(r)) { el.remove(); G.live.delete(r); }
      for (const r of want) {
        if (G.live.has(r)) continue;
        const row = G.rows[r], el = document.createElement('div');
        el.style.cssText = `position:absolute;left:0;right:0;top:${row.top}px;height:${row.h}px`;
        if (row.k === 'h') el.innerHTML = `<div class="grp" style="margin:0;padding-top:14px"><h3>${esc(row.label)}</h3><span>${row.count} ${T('фото')}</span></div>`;
        else {
          let h = '';
          for (let j = row.from; j < row.to; j++) {
            h += `<button class="tile${items[j].hidden ? ' hid' : ''}${j === o.sel() ? ' f' + (S.gear || S.menu ? ' off' : '') : ''}" data-i="${j}" style="position:absolute;top:0;left:${(j - row.from) * (G.tile + GAP)}px;width:${G.tile}px;height:${G.tile}px"><img alt="" draggable="false" src="${esc(P.imageUrl(items[j].id, 'thumb'))}">${items[j].hidden ? `<span class="hidtag">${esc(T('Скрыт'))}</span>` : ''}</button>`;
          }
          el.innerHTML = h;
        }
        mount.appendChild(el); G.live.set(r, el);
      }
      if (o.bar) {
        const m = scroller.scrollHeight - scroller.clientHeight || 1, tr = $('.sbar').clientHeight - 60;
        o.bar.style.top = (scroller.scrollTop / m * tr) + 'px';
      }
    };
    G.mark = function () {
      const s = o.sel();
      mount.querySelectorAll('.tile.f').forEach(t => t.classList.remove('f'));
      // фокус на верхней панели или в меню: рамка остаётся, но серая (класс off)
      const t = mount.querySelector(`.tile[data-i="${s}"]`); if (t) { t.classList.add('f'); t.classList.toggle('off', S.gear || S.menu); }
    };
    G.ensure = function () {
      const s = o.sel(); if (!items.length) return;
      const row = G.rows[G.rowOf[s]], vh = scroller.clientHeight;
      // над строкой плиток держим заголовок месяца, если он есть
      const first = o.groups && G.rows[G.rowOf[s] - 1] && G.rows[G.rowOf[s] - 1].k === 'h' ? G.rows[G.rowOf[s] - 1] : row;
      if (first.top < scroller.scrollTop) scroller.scrollTop = Math.max(0, first.top - 6);
      else if (row.top + row.h > scroller.scrollTop + vh - 20) scroller.scrollTop = row.top + row.h - vh + 36;
      G.render(); G.mark();
    };
    G.move = function (dx, dy) {
      let s = o.sel();
      if (dx) s = Math.max(0, Math.min(items.length - 1, s + dx));
      else if (dy) {
        let r = G.rowOf[s] + dy;
        while (G.rows[r] && G.rows[r].k !== 'r') r += dy;
        if (G.rows[r]) { const row = G.rows[r]; s = Math.min(row.to - 1, row.from + G.colOf[s]); }
        else return false;
      }
      o.set(s); G.ensure(); return true;
    };
    scroller.onscroll = () => G.render();
    mount.onclick = e => { const t = e.target.closest('.tile'); if (t) { o.set(+t.dataset.i); G.mark(); o.open(+t.dataset.i); } };
    G.relayout();
    return G;
  }

  // ================= все фото =================
  function emptyBlock(el, title, text) { el.hidden = false; el.innerHTML = `<b>${esc(title)}</b><span>${esc(text)}</span>`; }
  function renderPhotos() {
    $('#tabP').innerHTML = I.photos + esc(T('Все фото')); $('#tabA').innerHTML = I.albums + esc(T('Альбомы'));
    $('#tabP').classList.add('on'); $('#tabA').classList.remove('on');
    $('#gearP').innerHTML = I.gear; $('#gearP').setAttribute('aria-label', T('Настройки'));
    const f = $('#photos .foot');
    f.innerHTML = `<span><b>←↑↓→</b>${T('выбор')}</span><span><b>PgUp</b><b>PgDn</b>${T('по годам')}</span><span><b>OK</b>${T('открыть')}</span><span><b>Back</b>${T('вверх списка')}</span><span><b>Home</b>${T('главная')}</span><span class="fc"><b>${PH.length}</b> ${T('фото')}</span>`;
    const empty = !PH.length;
    $('#pscroll').hidden = empty; $('.sbar').hidden = empty;
    $('#pempty').hidden = true;
    if (empty) { emptyBlock($('#pempty'), S.loadErr || T('Фотографий пока нет'), S.loadErr ? '' : T('Загрузите снимки в Immich с телефона, и они появятся здесь.')); grid = null; return; }
    S.sel = Math.min(S.sel, PH.length - 1);
    grid = makeGrid($('#pscroll'), $('#pmount'), PH, {
      groups: true, bar: $('#psb'), sel: () => S.sel, set: i => { S.sel = i; },
      open: i => openViewer(PH, i, 'photos')
    });
    requestAnimationFrame(() => grid && grid.ensure());
  }

  // ================= альбомы =================
  // Порядок: от нового к старому или наоборот — и для фото внутри альбома, и для списка альбомов («Все фото» не затрагивает).
  // Пока кнопку не нажимали, остаётся порядок сервера; после нажатия выбор хранится между запусками.
  S.asc = store.get('sortAsc') === '1'; S.sortSet = store.get('sortAsc') !== null;
  function sortBy(l, key) {
    if (!S.sortSet) return l;
    const d = S.asc ? 1 : -1; return l.slice().sort((a, b) => key(a) < key(b) ? -d : key(a) > key(b) ? d : 0);
  }
  const sortAlb = l => sortBy(l, x => x.t);
  const sortAlbums = l => sortBy(l, x => x.to || '');
  const sortBtn = () => `<button class="tb" id="asort" aria-label="${esc(T(S.asc ? 'Сначала старые' : 'Сначала новые'))}">${S.asc ? I.sortasc : I.sortdesc}</button>`;
  // Плавная перестановка (FLIP): плитки, что были на экране, едут на новое место, новые — появляются; ~0,4 с
  function flipFrom(before, pairs) {
    pairs.forEach(([id, el], n) => {
      const old = before.get(id), r = el.getBoundingClientRect(), delay = Math.min(n * 7, 140);
      const opt = { duration: 420, delay, easing: 'cubic-bezier(.2,.8,.2,1)', fill: 'backwards' };
      if (old && (Math.abs(old.left - r.left) > 1 || Math.abs(old.top - r.top) > 1)) {
        const dx = old.left - r.left, dy = old.top - r.top;
        el.animate([{ transform: `translate(${dx}px,${dy}px)` }, { transform: `translate(${dx / 2}px,${dy / 2}px) scale(.9)`, offset: .5 }, { transform: 'none' }], opt);
      } else if (!old) el.animate([{ opacity: 0, transform: 'scale(.85)' }, { opacity: 1, transform: 'none' }], opt);
    });
  }
  function sortAct() {
    S.asc = !S.asc; S.sortSet = true; store.set('sortAsc', S.asc ? '1' : '0');
    if (S.screen === 'albums') {
      const g = $('#agrid'), els = $$('.alb');
      const before = new Map(); els.forEach((e, k) => before.set(ALB[k].id, e.getBoundingClientRect()));
      // после смены порядка — в начало списка: выбран первый альбом, лента наверху
      ALB = sortAlbums(ALB); S.albSel = 0;
      renderAlbums(); gearFocus();
      g.scrollTop = 0; const ne = $$('.alb');
      flipFrom(before, ne.map((e, k) => [ALB[k].id, e]));
    } else {
      const sc = $('#alscroll');
      const before = new Map(); $$('#almount .tile').forEach(e => before.set(CUR[+e.dataset.i].id, e.getBoundingClientRect()));
      // в альбоме после смены порядка — всегда в начало списка: выбран первый снимок, лента наверху
      CUR = sortAlb(CUR); S.albumSel = 0;
      renderAlbum(); gearFocus();
      sc.scrollTop = 0; if (grid) { grid.render(); grid.mark(); }
      flipFrom(before, $$('#almount .tile').map(e => [CUR[+e.dataset.i].id, e]));
    }
  }
  // Поиск (как в «Музыке»): название альбома или год; микрофон — голосовой поиск лаунчера
  const findHtml = () => `<div class="find" data-find>${I.search}<input class="fq" type="text" autocomplete="off" spellcheck="false" maxlength="80" placeholder="${esc(T('Альбом или год'))}" value="${esc(S.q || '')}"></div>`
    + (P.boot.voice ? `<button class="tb" data-mic aria-label="${esc(T('Голосовой поиск'))}">${I.mic}</button>` : '');
  function wireFind(root) {
    root.querySelectorAll('[data-find]').forEach(f => { f.onclick = () => { S.gear = true; S.topIdx = Math.max(0, topEls().indexOf(f)); gearFocus(); openFind(f); }; });
    root.querySelectorAll('.fq').forEach(i => { i.oninput = () => { S.q = i.value; }; });
    root.querySelectorAll('[data-mic]').forEach(b => { b.onclick = () => P.call('voice'); });
  }
  function openFind(f) { const i = f.querySelector('input'); if (window.SlimInputGate) window.SlimInputGate.activate(i); else i.focus(); }
  function runFind(q) {
    S.q = q.trim();
    const low = x => x.normalize('NFC').toLowerCase().replace(/ё/g, 'е').replace(/й/g, 'и');
    const n = low(S.q);
    if (!n) return;
    const a = ALB.findIndex(x => low(x.n).includes(n));
    if (/^(19|20)\d\d$/.test(n)) return applyFilter({ year: +n });
    if (a >= 0) return applyFilter({ album: ALB[a].id, albumName: ALB[a].n });
    toast(T('Ничего не найдено. Попробуйте название альбома или год.'), true);
  }
  function topbar(el, title, sub) {
    el.innerHTML = '';
    if (title == null) {
      el.innerHTML = `<button class="pill" data-tab="photos">${I.photos}${esc(T('Все фото'))}</button><button class="pill on" data-tab="albums">${I.albums}${esc(T('Альбомы'))}</button>${findHtml()}<span class="sp"></span>${sortBtn()}<button class="tb" data-gear aria-label="${esc(T('Настройки'))}">${I.gear}</button>`;
    } else {
      el.innerHTML = `<button class="pill" id="aback">${I.back}${esc(S.filter ? T('Все фото') : T('Альбомы'))}</button><div class="atitle"><h2>${esc(title)}</h2><span>${esc(sub)}</span></div><span class="sp"></span>${sortBtn()}<button class="tb" data-gear aria-label="${esc(T('Настройки'))}">${I.gear}</button>`;
      $('#aback').onclick = () => show(S.filter ? 'photos' : 'albums');
    }
    el.querySelectorAll('[data-tab]').forEach(b => { b.onclick = () => show(b.dataset.tab); });
    el.querySelectorAll('[data-gear]').forEach(b => { b.onclick = openMenu; });
    $('#asort').onclick = sortAct;
    wireFind(el);
  }
  function albCols() { return $('#albums').clientWidth > 1500 ? 5 : 4; }
  function renderAlbums() {
    topbar($('#atop'), null);
    $('#afoot').innerHTML = `<span><b>←↑↓→</b>${T('выбор')}</span><span><b>OK</b>${T('открыть альбом')}</span><span><b>OK</b>${T('удержать — скрыть из «Все фото»')}</span><span><b>Back</b>${T('назад')}</span><span><b>Home</b>${T('главная')}</span><span class="fc"><b>${ALB.length}</b> ${T('альбомов')}</span>`;
    const g = $('#agrid'); g.hidden = false; g.className = 'albums'; g.innerHTML = '';
    g.style.gridTemplateColumns = `repeat(${albCols()},1fr)`;
    $('#alscroll').hidden = true; $('#aempty').hidden = true;
    if (!ALB.length) { g.hidden = true; emptyBlock($('#aempty'), T('Альбомов пока нет'), T('Создайте альбом в Immich.')); return; }
    ALB.forEach((a, k) => {
      const b = document.createElement('button'); b.className = 'alb' + (a.hidden ? ' hid' : '') + (k === S.albSel ? ' f' + (S.gear || S.menu ? ' off' : '') : '');
      b.oncontextmenu = e => { e.preventDefault(); S.albSel = k; toggleHidden(k); };
      b.innerHTML = `<div class="cover"><img alt="" draggable="false" src="${esc(P.imageUrl(a.cover, 'thumb'))}">${a.hidden ? `<span class="hidtag">${esc(T('Скрыт'))}</span>` : ''}</div><div class="n">${esc(a.n)}</div><div class="m">${a.c} ${T('фото')} · ${esc(a.to ? day(+a.to.slice(0, 4), +a.to.slice(5, 7) - 1, +a.to.slice(8, 10)) : '')}</div>`;
      b.onclick = () => openAlbum(k);
      g.appendChild(b);
    });
    focusAlb();
  }
  function focusAlb() { $$('.alb').forEach((b, k) => { b.classList.toggle('f', k === S.albSel); b.classList.toggle('off', k === S.albSel && (S.gear || S.menu)); }); const f = $('.alb.f'); if (f) f.scrollIntoView({ block: 'nearest' }); }
  // Скрыть альбом из «Все фото» (долгое OK) или вернуть. В списке альбомов он остаётся с пометкой «Скрыт».
  async function toggleHidden(k) {
    const a = ALB[k]; if (!a) return;
    const want = !a.hidden;
    const r = await P.call('setHidden', { id: a.id, hidden: want });
    if (!r.ok) { toast(errText(r), true); return; }
    if (r.photos) { PH = r.photos.map(prep); ALB = sortAlbums(r.albums || ALB); S.sel = Math.min(S.sel, Math.max(0, PH.length - 1)); }
    else a.hidden = want;
    if (S.screen === 'albums') renderAlbums();
    toast(T(want ? 'Альбом «{n}» скрыт из «Все фото»' : 'Альбом «{n}» снова виден в «Все фото»', { n: a.n }));
  }
  async function openAlbum(k) {
    S.albSel = k; S.album = k; S.albumSel = 0; CUR = []; S.filter = null;
    loading(true);
    const r = await P.call('album', { id: ALB[k].id });
    loading(false);
    if (!r.ok) { if (r.code === 'auth') return; toast(errText(r), true); return; }
    CUR = sortAlb((r.photos || []).map(prep));
    show('album');
  }
  function renderAlbum() {
    const a = S.filter ? null : ALB[S.album];
    if (S.filter) topbar($('#atop'), S.filter.title, S.filter.sub); else topbar($('#atop'), a.n, rangeDay(a.from, a.to));
    $('#afoot').innerHTML = `<span><b>←↑↓→</b>${T('выбор')}</span><span><b>OK</b>${T('открыть')}</span><span><b>OK</b>${T('удержать — скрыть/вернуть')}</span><span><b>Back</b>${T('назад')}</span><span><b>Home</b>${T('главная')}</span><span class="fc"><b>${CUR.length}</b> ${T('фото')}</span>`;
    $('#agrid').hidden = true; $('#aempty').hidden = true;
    const sc = $('#alscroll'); sc.hidden = false;
    if (!CUR.length) { sc.hidden = true; emptyBlock($('#aempty'), S.filter ? T('Таких снимков нет') : T('В альбоме пусто'), S.filter ? T('Скажите иначе или откройте «Все фото».') : ''); grid = null; return; }
    S.albumSel = Math.min(S.albumSel, CUR.length - 1);
    grid = makeGrid(sc, $('#almount'), CUR, { groups: false, sel: () => S.albumSel, set: i => { S.albumSel = i; }, open: i => openViewer(CUR, i, 'album') });
    requestAnimationFrame(() => grid && grid.ensure());
  }

  // ================= меню шестерёнки =================
  const MENU_MAIN = [
    { id: 'close', ico: I.x, l: 'Отмена', sub: '' },
    { id: 'music', ico: I.music, l: 'Музыка поверх фото', toggle: () => S.musicKeys,
      sub: () => (S.musicKeys ? 'кнопки управляют музыкой' : 'кнопки: слайдшоу и альбомы') },
    { id: 'refresh', ico: I.re, l: 'Обновить библиотеку', sub: 'загрузить списки заново' },
    { id: 'logout', ico: I.out, l: 'Выход из профиля', sub: 'из Immich на этом ТВ' }];
  // Подтверждение выхода: та же шторка с двумя кнопками, «Отмена» первая.
  const MENU_CONFIRM = [
    { id: 'close', ico: I.x, l: 'Отмена', sub: 'остаться в профиле' },
    { id: 'logoutYes', ico: I.out, l: 'Выйти', sub: 'выйти из Immich на этом ТВ?' }];
  let MENU = MENU_MAIN;
  function renderMenu() {
    $('#shname').textContent = T('Настройки');
    const acc = P.boot.account || {};
    const name = S.account && S.account.userName, server = ((S.account && S.account.server) || acc.server || '').replace(/^https?:\/\//, '');
    $('#shsub').textContent = [T('Профиль Immich') + (name ? ': ' + name : ''), server].filter(Boolean).join(' · ');
    const o = $('#opts'); o.innerHTML = '';
    MENU.forEach((m, i) => {
      const b = document.createElement('button');
      b.className = 'opt' + (S.menu && i === S.opt ? ' f' : '');
      const sub = typeof m.sub === 'function' ? m.sub() : m.sub;
      if (m.toggle) { b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(m.toggle())); }
      b.innerHTML = `<span class="ico">${m.ico}</span><span class="l"><b>${esc(T(m.l))}</b>${sub ? `<small>${esc(T(sub))}</small>` : ''}</span>${m.toggle ? `<span class="sw${m.toggle() ? ' on' : ''}"></span>` : ''}`;
      b.onclick = () => menuAct(m.id); o.appendChild(b);
    });
  }
  function openMenu() { MENU = MENU_MAIN; S.menu = true; S.opt = 0; S.gear = false; gearFocus(); renderMenu(); $('#scrim').classList.add('on'); $('#sheet').classList.add('on'); if (grid) grid.mark(); if (S.screen === 'albums') focusAlb(); }
  function closeMenu() { const was = S.menu; S.menu = false; $('#scrim').classList.remove('on'); $('#sheet').classList.remove('on'); if (was) { if (grid) grid.mark(); if (S.screen === 'albums') focusAlb(); } }
  async function menuAct(id) {
    if (id === 'logout') { MENU = MENU_CONFIRM; S.opt = 0; renderMenu(); return; }
    if (id === 'music') {          // переключатель: шторка остаётся открытой
      S.musicKeys = !S.musicKeys; renderMenu();
      const r = await P.call('musicKeys', { on: S.musicKeys });
      if (!r.ok) { S.musicKeys = !S.musicKeys; renderMenu(); toast(errText(r), true); }
      return;
    }
    closeMenu();
    if (id === 'refresh') loadLibrary(true);
    else if (id === 'logoutYes') {
      loading(true); const r = await P.call('logout'); loading(false);
      PH = []; ALB = []; CUR = []; S.sel = 0; S.albSel = 0;
      S.account = r && r.account; startLogin();
    }
  }
  $('#scrim').onclick = closeMenu; $('#shx').onclick = closeMenu; $('#shx').onmousedown = e => e.preventDefault(); $('#shx').setAttribute('aria-label', T('Закрыть меню'));
  $('#tabP').onclick = () => show('photos'); $('#tabA').onclick = () => show('albums');
  $('#scrim').setAttribute('aria-label', T('Закрыть меню')); $('#sheet').setAttribute('aria-label', T('Меню'));
  $$('[data-gear]').forEach(b => { b.onclick = openMenu; });
  $('#findP').outerHTML = findHtml().replace('data-find>', 'data-find id="findP">'); wireFind($('#photos'));
  // Верхняя строка: вкладки «Все фото» / «Альбомы» (или «← Альбомы»), шестерёнка. ↑ из верхнего ряда — сюда, ←/→ — выбор, OK — нажать, ↓ — обратно.
  function topEls() { return S.screen === 'photos' ? [$('#tabP'), $('#tabA'), $('#findP'), ...$$('#photos [data-mic]'), $('#gearP')].filter(Boolean) : $$('#atop button, #atop [data-find]'); }
  function gearFocus() {
    // Фокус рисует класс .f (логический, по стрелкам). Настоящий фокус браузера остаётся на нажатой кнопке и рисовал
    // вторую рамку: «Все фото» оставалась выделенной, когда фокус уже ушёл в сетку. Снимаем его.
    const ae = document.activeElement;
    if (ae && ae.blur && ae.closest && ae.closest('.top')) ae.blur();
    $$('.top button, .top .find').forEach(b => b.classList.remove('f'));
    if (S.gear) { const el = topEls()[S.topIdx]; if (el) el.classList.add('f'); }
  }
  function gearOn(idx) {
    const els = topEls(); S.gear = true;
    const on = els.findIndex(b => b.classList.contains('on'));
    S.topIdx = idx != null ? idx : (on >= 0 ? on : 0);
    gearFocus(); if (grid) grid.mark(); if (S.screen === 'albums') focusAlb();
  }
  function gearOff() { S.gear = false; gearFocus(); if (grid) grid.mark(); if (S.screen === 'albums') focusAlb(); }

  // ================= просмотр =================
  const ZL = [1, 1.5, 2, 3, 4];
  function openViewer(list, i, from) { S.sheet = false; S.vlist = list; S.vi = i; S.vFrom = from; show('viewer'); }
  function apply() {
    const v = $('#vimg'), z = S.z;
    // размер самого снимка внутри окна (object-fit: contain), а не всего окна
    let rw = v.offsetWidth, rh = v.offsetHeight;
    if (v.naturalWidth && v.naturalHeight && rw && rh) { const k = Math.min(rw / v.naturalWidth, rh / v.naturalHeight); rw = v.naturalWidth * k; rh = v.naturalHeight * k; }
    const mx = Math.max(0, (rw * z - rw) / 2), my = Math.max(0, (rh * z - rh) / 2);
    S.px = Math.max(-mx, Math.min(mx, S.px)); S.py = Math.max(-my, Math.min(my, S.py));
    v.style.transform = `translate(${S.px}px,${S.py}px) scale(${z})`;
    $('#zval').textContent = Math.round(z * 100) + '%';
    $('#zbadge').textContent = T('Масштаб {n}%', { n: Math.round(z * 100) });
    $('#zbadge').classList.toggle('on', z > 1); $('#pan').classList.toggle('on', z > 1);
    if (z > 1 && rw && rh) {
      const pw = 92, ph = 62, sc = Math.min(pw / rw, ph / rh), iw = rw * sc, ih = rh * sc, ox = (pw - iw) / 2, oy = (ph - ih) / 2, vp = $('#panvp');
      vp.style.left = (ox + iw * (1 - 1 / z) / 2 - S.px / z * sc) + 'px'; vp.style.top = (oy + ih * (1 - 1 / z) / 2 - S.py / z * sc) + 'px';
      vp.style.width = (iw / z) + 'px'; vp.style.height = (ih / z) + 'px';
    }
    $('#zin').style.opacity = z >= 4 ? .4 : 1; $('#zout').style.opacity = z <= 1 ? .4 : 1;
  }
  function renderViewer(reset) {
    S.vEnd = false; if (!SS.end) $('#vend').classList.remove('on');
    const L = S.vlist, p = L && L[S.vi]; if (!p) return;
    const v = $('#vimg'); v.onload = apply; v.src = P.imageUrl(p.id, 'preview'); $('#panimg').src = P.imageUrl(p.id, 'thumb');
    if (reset) { S.z = 1; S.px = S.py = 0; }
    const a = S.vFrom === 'album' && S.album != null ? ALB[S.album] : null;
    $('#vtitle').textContent = a ? a.n : T('Все фото');
    $('#vsub').textContent = fmtDay(p);
    $('#vcount').textContent = T('{n} / {m}', { n: S.vi + 1, m: L.length });
    vHints();
    $('#vprev').style.visibility = S.vi > 0 ? 'visible' : 'hidden';
    $('#vnext').style.visibility = S.vi < L.length - 1 ? 'visible' : 'hidden';
    hideBtn();
    sheetInfo();
    requestAnimationFrame(apply);
    // соседние снимки подгружаются заранее
    [S.vi + 1, S.vi - 1].forEach(j => { if (L[j]) { const im = new Image(); im.src = P.imageUrl(L[j].id, 'preview'); } });
  }
  // Перемотка в просмотре альбома: предыдущий / следующий альбом (по кругу) с уведомлением.
  let switching = false;
  async function switchAlbum(dir) {
    if (S.vFrom !== 'album' || S.album == null || switching) { if (S.vFrom !== 'album') toast(T('Перемотка листает альбомы: откройте снимок из альбома')); return; }
    if (ALB.length < 2) { toast(T('Других альбомов нет')); return; }
    const idx = (S.album + dir + ALB.length) % ALB.length, a = ALB[idx];
    switching = true;
    const r = await P.call('album', { id: a.id });
    switching = false;
    if (!r.ok) { toast(errText(r), true); return; }
    if (S.screen !== 'viewer') return;
    CUR = sortAlb((r.photos || []).map(prep));
    if (!CUR.length) { toast(T('В альбоме пусто'), true); return; }
    S.album = idx; S.albSel = idx; S.albumSel = 0; S.vlist = CUR; S.vi = 0;
    if (SS.on) { SS.end = false; $('#vend').classList.remove('on'); }
    renderViewer(true);
    if (SS.on) ssSchedule();
    toast(T('Альбом: «{n}» · {i} из {m}', { n: a.n, i: idx + 1, m: ALB.length }));
  }

  // То же из сетки открытого альбома.
  async function stepAlbum(dir) {
    if (S.filter || S.album == null || switching) return;
    if (ALB.length < 2) { toast(T('Других альбомов нет')); return; }
    const idx = (S.album + dir + ALB.length) % ALB.length;
    switching = true;
    await openAlbum(idx);
    switching = false;
    if (S.album === idx) toast(T('Альбом: «{n}» · {i} из {m}', { n: ALB[idx].n, i: idx + 1, m: ALB.length }));
  }

  // Панель управления: скрыта по умолчанию. ↑ показывает и выбирает первую кнопку, ↓ или Back прячут.
  const CTLS = ['#ssbtn', '#ssdelay', '#zout', '#zval', '#zin', '#vhidebtn', '#vinfobtn'];
  function panels(on) {
    S.hide = !on; S.ctl = on ? 0 : -1;
    $('#viewer').classList.toggle('hide', S.hide);
    markCtl(); vHints(); showHints();
  }
  function markCtl() { CTLS.forEach((sel, i) => $(sel).classList.toggle('f', !S.hide && i === S.ctl)); }
  function vHints() {
    const h = S.hide
      ? [['← →', 'листать'], ['PgUp/Dn', 'масштаб'], ['↑', 'панель'], ['OK·удерж.', 'скрыть фото'], ['Back', 'выход']].concat(S.vFrom === 'album' ? [['« »', 'другой альбом']] : [])
      : [['← →', 'выбор'], ['OK', 'нажать'], ['↓', 'скрыть'], ['Back', 'скрыть']];
    $('#vhints').innerHTML = h.map(x => `<span><b>${x[0]}</b>${esc(T(x[1]))}</span>`).join('');
  }
  // Скрыть снимок из «Все фото» (с комментарием-запросом на удаление в Immich) или вернуть — повторное нажатие откатывает.
  function hideBtn() {
    const p = S.vlist && S.vlist[S.vi], b = $('#vhidebtn'); if (!p) return;
    b.innerHTML = p.hidden ? I.eye : I.eyeoff; b.setAttribute('aria-label', T(p.hidden ? 'Вернуть' : 'Скрыть фото')); b.classList.toggle('on', !!p.hidden);
  }
  let hideBusy = false;
  // p, al — снимок и его альбом; по умолчанию текущий снимок просмотра
  async function togglePhoto(p, al) {
    if (!p) { p = S.vlist && S.vlist[S.vi]; al = S.vFrom === 'album' && S.album != null ? ALB[S.album] : null; }
    if (!p || hideBusy) return;
    hideBusy = true;
    const want = !p.hidden;
    const r = await P.call('setPhotoHidden', { id: p.id, hidden: want, albumId: al ? al.id : undefined });
    hideBusy = false;
    if (!r.ok) { toast(errText(r), true); return; }
    p.hidden = want;
    if (r.photos) { PH = r.photos.map(prep); S.sel = Math.max(0, Math.min(S.sel, PH.length - 1)); }
    if (S.screen === 'viewer') hideBtn();
    else if (S.screen === 'album') {                       // плитка в сетке альбома: приглушить и пометить «Скрыт» или вернуть
      const t = $('#almount .tile[data-i="' + CUR.indexOf(p) + '"]');
      if (t) { t.classList.toggle('hid', want); const tag = t.querySelector('.hidtag'); if (want && !tag) t.insertAdjacentHTML('beforeend', `<span class="hidtag">${esc(T('Скрыт'))}</span>`); else if (!want && tag) tag.remove(); }
    }
    toast(want ? T(r.commented === true ? 'Фото скрыто, запрошено удаление'
      : r.commented === false ? 'Фото скрыто, комментарий не добавлен'
      : 'Фото скрыто (вне альбома, без комментария)')
      : T('Фото снова видно в «Все фото»'));
  }
  function sheetInfo() {
    const s = $('#vsheet'), p = S.vlist && S.vlist[S.vi]; s.classList.toggle('on', S.sheet && !!p); $('#vinfobtn').classList.toggle('on', S.sheet);
    if (!S.sheet || !p) return;
    s.innerHTML = [[T('Файл'), p.n], [T('Дата'), fmtDay(p)], [T('Размер'), mb(p.s) || '—'], [T('Разрешение'), p.w + ' × ' + p.h]]
      .map(r => `<div class="row"><span>${esc(r[0])}</span><span>${esc(r[1])}</span></div>`).join('');
  }
  function zoom(dir) { let k = ZL.findIndex(x => x >= S.z - .01); if (k < 0) k = 0; k = Math.max(0, Math.min(ZL.length - 1, k + dir)); S.z = ZL[k]; if (S.z === 1) S.px = S.py = 0; apply(); }
  function flip(d) {
    if (SS.on && SS.end) { ssNext(); return; }
    if (S.vEnd) { if (d > 0) { S.vi = 0; renderViewer(true); } else { S.vEnd = false; $('#vend').classList.remove('on'); } return; }
    let n = S.vi + d;
    if (n >= S.vlist.length) { if (SS.on || S.vlist.length < 2) return; manualEndCard(); return; }
    if (n < 0) { if (S.vlist.length < 2) return; n = S.vlist.length - 1; }
    S.vi = n; renderViewer(true);
    if (SS.on) ssSchedule();
  }
  function closeViewer() {
    if (SS.on) { ssStop(); return; }
    if (S.z > 1) { S.z = 1; S.px = S.py = 0; apply(); return; }
    if (!S.hide) { panels(false); return; }
    const from = S.vFrom, list = S.vlist; S.vlist = null; S.sheet = false; sheetInfo();
    // выбор в сетке — на последнем просмотренном снимке
    if (from === 'album') S.albumSel = Math.min(S.vi, CUR.length - 1); else S.sel = Math.min(S.vi, PH.length - 1);
    show(from === 'album' ? 'album' : 'photos');
  }

  // ================= слайдшоу =================
  /* Кадр 5 / 7 / 9 с (по умолчанию 7); после последнего фото — заставка 8 с, затем показ идёт с начала по кругу. */
  const SS = { on: false, end: false, t: 0, delay: 7, END_MS: 8000 };
  const DELAYS = [5, 7, 9];
  { const d = +store.get('ssDelay'); if (DELAYS.includes(d)) SS.delay = d; }
  function ssBar(ms) {
    const b = $('#ssprog'); b.style.transition = 'none'; b.style.width = '0';
    if (!ms) return; void b.offsetWidth; b.style.transition = 'width ' + ms + 'ms linear'; b.style.width = '100%';
  }
  function ssLabel() {
    $('#ssbtn').setAttribute('aria-label', SS.on ? T('Остановить') : T('Слайдшоу'));
    $('#ssico').innerHTML = SS.on ? I.stop : I.play;
    $('#ssbtn').classList.toggle('on', SS.on);
    $('#ssdelay').textContent = T('{n} с', { n: SS.delay });
  }
  function ssSchedule() { clearTimeout(SS.t); if (!SS.on) return; ssBar(SS.delay * 1000); SS.t = setTimeout(ssNext, SS.delay * 1000); }
  function ssEndCard() {
    const album = S.vFrom === 'album' && S.album != null;
    $('#vendcap').textContent = album ? T('Конец альбома') : T('Конец библиотеки');
    $('#vendh').textContent = album ? '«' + ALB[S.album].n + '»' : T('Последнее фото');
    $('#vendp').textContent = T('{n} фото · показ начнётся сначала', { n: S.vlist.length });
    $('#vend').classList.add('on');
    SS.end = true; clearTimeout(SS.t); ssBar(SS.END_MS); SS.t = setTimeout(ssNext, SS.END_MS);
  }
  // Ручной просмотр: на последнем фото → показывает ту же карточку конца; следующее → снова с первого (по кругу), ← — остаться.
  function manualEndCard() {
    const album = S.vFrom === 'album' && S.album != null;
    $('#vendcap').textContent = album ? T('Конец альбома') : T('Конец библиотеки');
    $('#vendh').textContent = album ? '«' + ALB[S.album].n + '»' : T('Последнее фото');
    $('#vendp').textContent = T('{n} фото · дальше — сначала', { n: S.vlist.length });
    $('#vend').classList.add('on'); S.vEnd = true;
  }
  function ssNext() {
    if (!SS.on) return;
    if (SS.end) { SS.end = false; $('#vend').classList.remove('on'); S.vi = 0; renderViewer(true); ssSchedule(); return; }
    if (S.vi >= S.vlist.length - 1) { ssEndCard(); return; }
    S.vi++; renderViewer(true); ssSchedule();
  }
  function ssStart() { SS.on = true; SS.end = false; panels(false); renderViewer(true); ssLabel(); ssSchedule(); }
  function ssStop(quiet) {
    const was = SS.on; SS.on = false; SS.end = false; clearTimeout(SS.t);
    $('#vend').classList.remove('on'); ssBar(0); ssLabel();
    if (was && !quiet) panels(false);
  }
  $('#ssbtn').onclick = () => SS.on ? ssStop() : ssStart();
  $('#ssdelay').onclick = () => { SS.delay = DELAYS[(DELAYS.indexOf(SS.delay) + 1) % DELAYS.length]; store.set('ssDelay', SS.delay); ssLabel(); if (SS.on && !SS.end) ssSchedule(); };

  // кнопки просмотра
  $('#zout').innerHTML = I.zout; $('#zin').innerHTML = I.zin;
  $('#zout').setAttribute('aria-label', T('Отдалить')); $('#zin').setAttribute('aria-label', T('Приблизить'));
  $('#vinfobtn').innerHTML = I.info; $('#vinfobtn').setAttribute('aria-label', T('Сведения'));
  $('#vprev').innerHTML = I.left; $('#vnext').innerHTML = I.right;
  $('#vprev').setAttribute('aria-label', T('Назад')); $('#vnext').setAttribute('aria-label', T('Вперёд'));
  $('#zin').onclick = () => zoom(1); $('#zout').onclick = () => zoom(-1);
  $('#zval').onclick = () => { S.z = 1; S.px = S.py = 0; apply(); };
  $('#vprev').onclick = () => flip(-1); $('#vnext').onclick = () => flip(1);
  $('#vhidebtn').onclick = () => togglePhoto();
  $('#vinfobtn').onclick = () => { S.sheet = !S.sheet; sheetInfo(); };
  $('#vimg').addEventListener('click', () => panels(S.hide));
  ssLabel();

  // ================= клавиши =================
  const NAV = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter', ' ', 'PageUp', 'PageDown', '+', '=', '-', '_', 'p', 'P'];
  document.addEventListener('keydown', e => {
    const k = e.key, s = S.screen;
    if (S.phase === 'boot') return;
    const ae = document.activeElement;
    if (ae && ae.classList && ae.classList.contains('fq')) {     // поле поиска: OK ищет, ↓ и Back выходят из поля
      if (k === 'Enter') { e.preventDefault(); ae.blur(); runFind(ae.value); }
      else if (k === 'Escape' || k === 'BrowserBack' || k === 'ArrowDown' || k === 'ArrowUp') { e.preventDefault(); if (k === 'Escape' || k === 'BrowserBack') { ae.value = ''; S.q = ''; } ae.blur(); if (k === 'ArrowUp') { S.gear = true; gearFocus(); } else gearOff(); }
      else if (k === 'ArrowLeft' || k === 'ArrowRight') { const edge = k === 'ArrowLeft' ? ae.selectionStart === 0 : ae.selectionEnd === ae.value.length; if (edge) { e.preventDefault(); ae.blur(); S.gear = true; S.topIdx = Math.max(0, Math.min(topEls().length - 1, S.topIdx + (k === 'ArrowLeft' ? -1 : 1))); gearFocus(); } }
      return;
    }
    const media = mediaAct(e);
    if (NAV.includes(k) || isBack(e) || media) e.preventDefault(); else return;
    const back = isBack(e);
    // удержание OK/Play автоповтором не должно нажимать кнопку снова и снова (мигание); долгое OK на альбоме считает таймер по первому нажатию
    if (e.repeat && (k === 'Enter' || k === ' ' || media === 'play')) return;

    if (s === 'login') {
      if (k === 'ArrowLeft' || k === 'ArrowRight') { S.lf = k === 'ArrowLeft' ? 0 : 1; renderLogin(); }
      else if (k === 'Enter' || k === ' ') { if (S.login.state === 'ok') finishLogin(); else if (S.lf === 1 || $('#lbtn').hidden) P.call('home'); else startLogin(); }
      else if (back) P.call('home');
      return;
    }
    if (S.menu) {
      if (k === 'ArrowLeft') S.opt = Math.max(0, S.opt - 1);
      else if (k === 'ArrowRight') S.opt = Math.min(MENU.length - 1, S.opt + 1);
      else if (k === 'Enter' || k === ' ') { menuAct(MENU[S.opt].id); return; }
      else if (back) closeMenu();
      renderMenu(); return;
    }
    if (S.gear && s !== 'viewer') {
      const els = topEls();
      if (k === 'ArrowLeft') { S.topIdx = Math.max(0, S.topIdx - 1); gearFocus(); }
      else if (k === 'ArrowRight') { S.topIdx = Math.min(els.length - 1, S.topIdx + 1); gearFocus(); }
      else if (k === 'Enter' || k === ' ') { const el = els[S.topIdx]; if (el) el.click(); }
      else if (k === 'ArrowDown' || back) gearOff();
      return;
    }
    if (s === 'photos') {
      if (!grid) { if (back) P.call('home'); else if (k === 'Enter' || k === ' ') loadLibrary(true); else if (k === 'ArrowUp') gearOn(); return; }
      if (media === 'play') { openViewer(PH, S.sel, 'photos'); ssStart(); return; }
      if (k === 'ArrowLeft') grid.move(-1, 0); else if (k === 'ArrowRight') grid.move(1, 0);
      else if (k === 'ArrowUp') { if (!grid.move(0, -1)) { $('#pscroll').scrollTop = 0; gearOn(); } }
      else if (k === 'ArrowDown') grid.move(0, 1);
      else if (k === 'Enter' || k === ' ') openViewer(PH, S.sel, 'photos');
      else if (k === 'PageDown' || k === 'PageUp') yearJump(k === 'PageDown' ? 1 : -1);
      else if (back) { if (S.sel === 0 && $('#pscroll').scrollTop < 8) P.call('home'); else { S.sel = 0; grid.ensure(); $('#pscroll').scrollTop = 0; grid.render(); grid.mark(); } }
      return;
    }
    if (s === 'albums') {
      const n = ALB.length, c = albCols();
      if (!n) { if (back) show('photos'); else if (k === 'ArrowUp') gearOn(); return; }
      if (media === 'play') { openAlbum(S.albSel).then(() => { if (S.screen === 'album' && CUR.length) { openViewer(CUR, 0, 'album'); ssStart(); } }); return; }
      if (k === 'ArrowLeft') S.albSel = Math.max(0, S.albSel - 1);
      else if (k === 'ArrowRight') S.albSel = Math.min(n - 1, S.albSel + 1);
      else if (k === 'ArrowUp') { if (S.albSel < c) { gearOn(); return; } S.albSel -= c; }
      else if (k === 'ArrowDown') S.albSel = Math.min(n - 1, S.albSel + c);
      else if (k === 'Enter' || k === ' ') {
        const idx = S.albSel; holdOk(() => toggleHidden(idx), () => { if (S.screen === 'albums') openAlbum(idx); });
        return;
      }
      else if (back) { show('photos'); return; }
      focusAlb(); return;
    }
    if (s === 'album') {
      if (media === 'rewind' || media === 'forward') { stepAlbum(media === 'rewind' ? -1 : 1); return; }
      if (!grid) { if (back) show(S.filter ? 'photos' : 'albums'); else if (k === 'ArrowUp') gearOn(); return; }
      if (media === 'play') { openViewer(CUR, S.albumSel, 'album'); ssStart(); return; }
      if (k === 'ArrowLeft') grid.move(-1, 0); else if (k === 'ArrowRight') grid.move(1, 0);
      else if (k === 'ArrowUp') { if (!grid.move(0, -1)) gearOn(); }
      else if (k === 'ArrowDown') grid.move(0, 1);
      else if (k === 'Enter' || k === ' ') { const idx = S.albumSel, al = ALB[S.album]; holdOk(() => togglePhoto(CUR[idx], al), () => { if (S.screen === 'album') openViewer(CUR, idx, 'album'); }); }
      else if (back) show(S.filter ? 'photos' : 'albums');
      return;
    }
    if (s === 'viewer') {
      if (media === 'play' || k === 'p' || k === 'P') { SS.on ? ssStop() : ssStart(); return; }
      if (media === 'rewind') { switchAlbum(-1); return; }
      if (media === 'forward') { switchAlbum(1); return; }
      if (k === 'PageUp' || k === '+' || k === '=') { zoom(1); return; }          // Pg+ — приблизить
      if (k === 'PageDown' || k === '-' || k === '_') { zoom(-1); return; }       // Pg− — отдалить
      if (back) { closeViewer(); return; }
      if (!S.hide) {                                                                // панель открыта: ←/→ выбор кнопки, OK нажать
        if (k === 'ArrowLeft') { S.ctl = Math.max(0, S.ctl - 1); markCtl(); }
        else if (k === 'ArrowRight') { S.ctl = Math.min(CTLS.length - 1, S.ctl + 1); markCtl(); }
        else if (k === 'ArrowDown') panels(false);
        else if (k === 'Enter' || k === ' ') $(CTLS[S.ctl]).click();
        return;
      }
      if (SS.on && (k === 'Enter' || k === ' ')) { ssStop(); return; }
      if (k === 'ArrowLeft') { if (S.z > 1) { S.px += 90; apply(); } else flip(-1); }
      else if (k === 'ArrowRight') { if (S.z > 1) { S.px -= 90; apply(); } else flip(1); }
      else if (k === 'ArrowUp') { if (S.z > 1) { S.py += 90; apply(); } else panels(true); }
      else if (k === 'ArrowDown') { if (S.z > 1) { S.py -= 90; apply(); } }
      else if (k === 'Enter' || k === ' ') holdOk(() => togglePhoto(), () => { if (S.screen === 'viewer' && S.hide) panels(true); });
    }
  }, true);

  // Долгое OK скрывает (альбом — в списке альбомов, снимок — в сетке альбома и в просмотре) или возвращает;
  // короткое делает обычное действие по отпусканию клавиши.
  const LONG_OK = 650;
  let okPress = null;
  function holdOk(onLong, onShort) {
    if (okPress) return;
    const p = okPress = { onShort, t: setTimeout(() => { p.fired = true; onLong(); }, LONG_OK) };
  }
  document.addEventListener('keyup', e => {
    if (!okPress || (e.key !== 'Enter' && e.key !== ' ')) return;
    const p = okPress; okPress = null; clearTimeout(p.t);
    if (!p.fired && !S.menu && !S.gear) p.onShort();
  }, true);

  // PgUp/PgDn: к первому снимку следующего (раньшего) года
  function yearJump(dir) {
    const cur = PH[S.sel].y; let i = S.sel;
    if (dir > 0) { while (i < PH.length && PH[i].y === cur) i++; if (i >= PH.length) i = PH.length - 1; }
    else { while (i > 0 && PH[i].y === cur) i--; while (i > 0 && PH[i - 1].y === PH[i].y) i--; }
    S.sel = i; grid.ensure();
  }

  document.addEventListener('contextmenu', e => e.preventDefault(), true);
  window.addEventListener('resize', fit);
  fit();

  // ================= старт =================
  $('#viewer').addEventListener('wheel', e => { e.preventDefault(); if (S.screen === 'viewer') { if (e.deltaY < 0) zoom(1); else zoom(-1); } }, { passive: false });
  S.account = P.boot.account || {};
  if (S.account.loggedIn) { S.phase = 'lib'; loadLibrary(); } else startLogin();
})();
