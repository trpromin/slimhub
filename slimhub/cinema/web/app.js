/* Фильмотека Slimhub: интерфейс по макету «Фильмотека Slimhub».
 * Экраны: вход (Quick Connect) → медиатека (список слева, карточка справа) → меню снизу (смотреть, с начала,
 * актёры, инфо о файле) · сезоны и серии · коллекция. Поиск по названию, описанию и актёрам — в поле сверху.
 * Управление с пульта: стрелки, OK, Back, PageUp/PageDown. Мышь и колесо тоже работают.
 */
(function () {
  'use strict';
  const { html, render, Component } = window.htmPreact;
  const C = window.Cinema;
  const { T, plural } = window.CinemaI18n;

  const stage = document.getElementById('stage');
  const scaleMode = (window.SlimStage.MODES || []).includes(C.boot.scaleMode) ? C.boot.scaleMode : 'adaptive';
  const fit = () => window.SlimStage.apply(stage, scaleMode);
  fit();
  window.addEventListener('resize', fit);

  const PITCH = 52;
  const BACK_KEYS = ['Escape', 'BrowserBack', 'GoBack', 'Back', 'Exit'];
  const BACK_CODES = [166, 461, 10009];
  const isBack = e => BACK_KEYS.includes(e.key) || BACK_CODES.includes(e.keyCode);
  const AV = ['#0E7490', '#9A3412', '#4338CA', '#BE185D', '#15803D', '#A16207'];
  const TICKS = 10000000;
  const store = {
    get(k) { try { return localStorage.getItem('cinema.' + k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem('cinema.' + k, v); } catch (e) { /* без хранилища — не запоминаем */ } }
  };

  // ---------- значки ----------
  const svg = (d, size, fill) => html`<svg width=${size || 24} height=${size || 24} viewBox="0 0 24 24" fill=${fill ? 'currentColor' : 'none'} stroke=${fill ? 'none' : 'currentColor'} stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${d}/></svg>`;
  const I = {
    film: s => svg('M3 5h18v14H3zM7 5v14M17 5v14M3 9.5h4M3 14.5h4M17 9.5h4M17 14.5h4', s),
    gear: s => svg('M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h0a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h0a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v0a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z', s),
    search: s => svg('M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4', s),
    play: s => svg('M7 4.5v15l13-7.5z', s, true),
    restart: s => svg('M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5', s),
    people: s => svg('M9 11a4 4 0 1 0 0-8a4 4 0 1 0 0 8zM2 21v-1a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v1M16 3.1a4 4 0 0 1 0 7.8M22 21v-1a6 6 0 0 0-4-5.6', s),
    file: s => svg('M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM14 3v6h6', s),
    list: s => svg('M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01', s),
    x: s => svg('M6 6l12 12M18 6L6 18', s),
    check: s => svg('M5 12l5 5 9-10', s),
    logout: s => svg('M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4M10 17l5-5-5-5M15 12H3', s),
    back: s => svg('M15 5l-7 7 7 7', s)
  };

  // ---------- форматирование ----------
  const dur = m => !m ? '' : m >= 60 ? T('{h} ч {m} мин', { h: Math.floor(m / 60), m: String(m % 60).padStart(2, '0') }) : T('{m} мин', { m });
  const hms = s => { s = Math.max(0, Math.round(s)); return Math.floor(s / 3600) + ':' + String(Math.floor(s % 3600 / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };
  const gb = b => !b ? '' : (b / 1e9).toFixed(1).replace('.', T(',')) + ' ' + T('ГБ');
  const mbit = b => !b ? '' : Math.round(b / 1e6) + ' ' + T('Мбит/с');
  const initials = n => (n || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();
  const hue = s => { let h = 0; for (const ch of s || '') h = (h * 31 + ch.charCodeAt(0)) % 360; return h; };
  const fallbackBg = it => it && it.demoColors ? `linear-gradient(165deg, ${it.demoColors[0]}, ${it.demoColors[1]})`
    : `linear-gradient(165deg, hsl(${hue(it && it.name)},45%,30%), hsl(${hue(it && it.name)},50%,8%))`;
  const img = (path, size) => C.imageUrl(path, size);
  function mark(text, q) {
    if (!q) return text;
    const i = text.toLowerCase().indexOf(q.toLowerCase());
    if (i < 0) return text;
    return html`${text.slice(0, i)}<mark>${text.slice(i, i + q.length)}</mark>${text.slice(i + q.length)}`;
  }
  const ERR = {
    network: 'Сервер не отвечает. Проверьте адрес и что Jellyfin запущен.',
    bad_url: 'Неверный адрес сервера.',
    server: 'Сервер ответил ошибкой.',
    not_found: 'Не найдено на сервере.',
    auth: 'Сеанс истёк, войдите снова.',
    no_mpv: 'Плеер mpv не установлен: sudo apt install mpv',
    busy: 'Плеер уже запущен.',
    no_source: 'У этого элемента нет файла для воспроизведения.',
    playback: 'Сервер не разрешил воспроизведение.',
    demo: 'В демо-режиме воспроизведение недоступно.'
  };
  const errText = r => T(ERR[r && r.code] || 'Что-то пошло не так.') + (r && r.code === 'playback' && r.error ? ' (' + r.error + ')' : '');

  class App extends Component {
    constructor() {
      super();
      const acc = C.boot.account || {};
      this.state = {
        phase: acc.loggedIn ? 'lib' : 'login', account: acc,
        // вход
        server: acc.server || '', serverName: acc.serverName || '', editServer: false, serverText: '', qc: { state: 'idle' }, lf: 0,
        // медиатека
        views: [], viewId: null, stack: [], zone: 'list', topIdx: 0, query: '',
        sheet: null, panel: null, opt: 0, details: {}, toast: null
      };
      this.cache = {};       // id медиатеки → элементы
      this.detTimer = null;
      this.inputRef = null;
      this.wheelAt = 0;
      this.stack = [];
      this.query = '';
      this.viewId = null;
    }

    // Экран загрузки Slimhub (#cload в index.html): пока идёт вход на сервер и первая загрузка медиатеки
    componentDidUpdate() {
      const s = this.state, scr = this.cur();
      const want = s.phase === 'lib' && !s.loadErr && (s.busy || (scr ? scr.kind === 'view' && scr.loading && !scr.items.length : s.views.length > 0));
      const el = document.getElementById('cload');
      if (el) el.classList.toggle('on', !!want);
    }

    componentDidMount() {
      document.addEventListener('keydown', e => this.onKey(e), true);
      document.addEventListener('contextmenu', e => e.preventDefault(), true);   // без меню Cut/Copy/Paste в поле поиска (правая кнопка, клавиша Menu на пульте)
      C.on('qc', d => this.onQc(d));
      C.on('menu', () => this.onMenuKey());
      C.on('auth', d => this.toLogin(T(ERR.auth), d && d.account));
      C.on('playback', d => this.onPlayback(d));
      C.on('activated', () => this.pulse('activated'));
      this.pulseTimer = setInterval(() => this.pulse('timer'), 5 * 60 * 1000);
      if (this.state.phase === 'lib') this.loadViews(); else this.startLogin();
    }

    toast(text, err) {
      clearTimeout(this.toastTimer);
      this.setState({ toast: { text, err } });
      this.toastTimer = setTimeout(() => this.setState({ toast: null }), err ? 6000 : 3500);
    }

    // ================= вход =================
    async startLogin() {
      let server = this.state.server;
      if (!server) {
        this.setState({ qc: { state: 'search' } });
        const r = await C.call('discover');
        server = r && r.servers && r.servers.length ? r.default : '';   // ничего не нашли — сразу поле адреса
        this.setState({ server });
      }
      if (server) this.requestCode(server); else this.setState({ qc: { state: 'noserver' }, editServer: true, serverText: '' }, () => this.focusInput());
    }

    async requestCode(server) {
      this.setState({ qc: { state: 'loading' }, server, editServer: false, lf: 0 });
      const r = await C.call('qcStart', { server });
      if (r.ok) this.setState({ qc: { state: 'wait', code: r.code }, server: r.server, serverName: r.serverName });
      else if (r.code === 'qc_disabled') this.setState({ qc: { state: 'disabled' }, serverName: r.serverName || '' });
      else this.setState({ qc: { state: 'error', err: errText(r) } });
    }

    onQc(d) {
      if (d.state === 'ok') {
        this.stack = [];
        this.setState({ account: d, phase: 'lib', qc: { state: 'idle' }, stack: [], views: [] });
        this.cache = {};
        this.loadViews();
      } else if (d.state === 'expired') this.setState({ qc: { state: 'expired' }, lf: 0 });
      else this.setState({ qc: { state: 'error', err: errText(d) } });
    }

    toLogin(msg, account) {
      this.cache = {};
      this.stack = [];
      this.query = '';
      this.setState({ phase: 'login', account: account || {}, stack: [], views: [], sheet: null, panel: null, zone: 'list', query: '' });
      if (msg) this.toast(msg, true);
      this.startLogin();
    }

    loginButtons() {
      const s = this.state;
      if (s.editServer) return ['input', 'connect', 'cancel'];
      const b = ['code', 'server'];
      return b;
    }

    loginAct(id) {
      const s = this.state;
      if (id === 'input') return this.focusInput();
      if (id === 'connect') return s.serverText.trim() && this.requestCode(s.serverText.trim());
      if (id === 'cancel') { C.call('qcCancel'); return this.setState({ editServer: false, lf: 0 }, () => this.requestCode(s.server)); }
      if (id === 'code') return this.requestCode(s.server);
      if (id === 'server') { C.call('qcCancel'); return this.setState({ editServer: true, serverText: s.server, lf: 0 }, () => this.focusInput()); }
    }

    focusInput() { setTimeout(() => this.inputRef && this.inputRef.focus(), 30); }

    // ================= медиатека =================
    async loadViews() {
      this.setState({ busy: true });
      const r = await C.call('views');
      if (!r.ok) {
        this.setState({ busy: false });
        if (r.code === 'auth') return;
        return this.setState({ loadErr: errText(r) });
      }
      const views = r.views;
      const saved = store.get('view');
      const v = views.find(x => x.id === saved) || views[0];
      this.setState({ views, account: Object.assign({}, this.state.account, r.account), busy: false, loadErr: null });
      if (!this.fp) this.pulse('init');   // исходные «отпечатки» медиатек для последующих сравнений
      if (v) this.openView(v.id, views); else this.setStack([]);
    }

    cur() { const st = this.stack; return st[st.length - 1] || null; }

    // Стек экранов: this.stack меняется сразу (следующий вызов в том же такте видит изменения), отрисовка — через setState.
    setStack(stack, extra, cb) { this.stack = stack; if (extra && 'query' in extra) this.query = extra.query; this.setState(Object.assign({ stack }, extra || {}), cb); }
    setQuery(query, extra, cb) { this.query = query; this.setState(Object.assign({ query }, extra || {}), cb); }

    setScreen(patch) {
      const stack = this.stack.slice();
      if (!stack.length) return;
      stack[stack.length - 1] = Object.assign({}, stack[stack.length - 1], patch);
      this.setStack(stack, null, () => this.scheduleDetail());
    }

    async openView(id, views) {
      const v = (views || this.state.views).find(x => x.id === id);
      if (!v) return;
      store.set('view', id);
      const cached = this.cache[id];
      this.viewId = id;
      this.setStack([{ kind: 'view', view: v, items: cached || [], sel: 0, loading: !cached }], { viewId: id, query: '' }, () => this.scheduleDetail());
      const r = await C.call('items', { kind: v.kind, parent: v.id });
      if (this.viewId !== id || this.stack.length !== 1) return;
      if (!r.ok) return this.setScreen({ loading: false, error: errText(r) });
      this.cache[id] = r.items;
      const old = this.cur();
      const keep = old && old.items[old.sel] ? r.items.findIndex(x => x.id === old.items[old.sel].id) : -1;
      this.setScreen({ items: r.items, loading: false, error: null, sel: keep >= 0 ? keep : 0 });
    }

    async openCollection(it) {
      this.setStack(this.stack.concat([{ kind: 'collection', parent: it, items: [], sel: 0, loading: true }]), { query: '', zone: 'list', sheet: null });
      const r = await C.call('items', { kind: 'collection', parent: it.id });
      if (this.cur() && this.cur().parent === it) this.setScreen(r.ok ? { items: r.items, loading: false } : { loading: false, error: errText(r) });
    }

    async openSeries(it) {
      this.setStack(this.stack.concat([{ kind: 'series', parent: it, items: [], seasons: [], season: null, sel: 0, loading: true }]), { query: '', zone: 'list', sheet: null, panel: null });
      const r = await C.call('seasons', { seriesId: it.id });
      if (!this.cur() || this.cur().parent !== it) return;
      if (!r.ok) return this.setScreen({ loading: false, error: errText(r) });
      const nu = r.nextUp;
      const season = (nu && r.seasons.find(s => s.id === nu.seasonId)) || r.seasons.find(s => !s.played) || r.seasons[0];
      this.setScreen({ seasons: r.seasons, nextUp: nu });
      if (season) this.loadSeason(season.id, nu && nu.id); else this.setScreen({ loading: false });
    }

    async loadSeason(seasonId, selectId) {
      const scr = this.cur();
      if (!scr || scr.kind !== 'series') return;
      this.setScreen({ season: seasonId, loading: !scr.items.length, items: scr.season === seasonId ? scr.items : [], sel: 0 });
      const r = await C.call('episodes', { seriesId: scr.parent.id, seasonId });
      const now = this.cur();
      if (!now || now.kind !== 'series' || now.season !== seasonId) return;
      if (!r.ok) return this.setScreen({ loading: false, error: errText(r) });
      const idx = selectId ? r.episodes.findIndex(e => e.id === selectId) : r.episodes.findIndex(e => !e.played);
      this.setScreen({ items: r.episodes, loading: false, sel: Math.max(0, idx) });
    }

    // элементы текущего экрана с учётом поиска: [{it, why}]
    visible(scr) {
      scr = scr || this.cur();
      if (!scr) return [];
      const q = (this.query || '').trim().toLowerCase();
      if (!q) return scr.items.map(it => ({ it }));
      const out = [];
      for (const it of scr.items) {
        if ((it.name || '').toLowerCase().includes(q)) { out.push({ it, rank: 0 }); continue; }
        const p = (it.people || []).find(x => (x.name || '').toLowerCase().includes(q));
        if (p) { out.push({ it, rank: 1, why: T('актёр') + ': ' + p.name }); continue; }
        if ((it.overview || '').toLowerCase().includes(q) || (it.genres || []).some(g => g.toLowerCase().includes(q))) out.push({ it, rank: 2, why: T('в описании') });
      }
      return out.sort((a, b) => a.rank - b.rank);
    }

    selected() { const scr = this.cur(); const v = this.visible(scr); return scr && v[Math.min(scr.sel, v.length - 1)] ? v[Math.min(scr.sel, v.length - 1)].it : null; }

    move(d) {
      const scr = this.cur();
      if (!scr) return;
      const n = this.visible(scr).length;
      if (!n) return;
      const sel = Math.max(0, Math.min(n - 1, Math.min(scr.sel, n - 1) + d));
      if (sel !== scr.sel) this.setScreen({ sel });
    }

    // Адреса картинок — в одном месте: предзагрузка и отрисовка должны запрашивать ровно один и тот же URL, иначе кэш не сработает
    posterUrl(it) {
      if (!it) return null;
      const isEp = it.type === 'Episode';
      return img(isEp ? (it.poster || it.backdrop) : it.poster, isEp ? 'maxWidth=600&quality=85' : 'maxHeight=600&quality=85');
    }
    backUrl(it) { return it ? img(it.backdrop, 'maxWidth=1920&quality=80') : null; }

    // Предзагрузка: постеры следующих 5 и предыдущих 2 элементов списка, фоны — следующих 2 и предыдущего.
    // Откладывается, чтобы при быстрой прокрутке не забивать пул загрузки (шесть потоков) ненужными запросами.
    schedulePreload() {
      clearTimeout(this.preTimer);
      this.preTimer = setTimeout(() => this.preload(), 150);
    }

    preload() {
      const scr = this.cur();
      if (!scr || !window.Cinema.native) return;
      const vis = this.visible(scr);
      if (!vis.length) return;
      const sel = Math.min(scr.sel, vis.length - 1);
      const want = [];
      const add = u => { if (u && !want.includes(u)) want.push(u); };
      const at = i => (vis[i] ? vis[i].it : null);
      for (let d = 1; d <= 5; d++) add(this.posterUrl(at(sel + d)));
      add(this.backUrl(at(sel + 1)));
      add(this.backUrl(at(sel + 2)));
      for (let d = 1; d <= 2; d++) add(this.posterUrl(at(sel - d)));
      add(this.backUrl(at(sel - 1)));
      this.preSeen = this.preSeen || new Map();   // url -> Image (держим ссылку, чтобы загрузку не отменил сборщик мусора)
      for (const u of want) {
        if (this.preSeen.has(u)) continue;
        const im = new Image();
        im.decoding = 'async';
        im.src = u;
        if (im.decode) im.decode().catch(() => {});
        this.preSeen.set(u, im);
      }
      // не копим бесконечно: оставляем последние 60
      while (this.preSeen.size > 60) this.preSeen.delete(this.preSeen.keys().next().value);
    }

    scheduleDetail() {
      this.schedulePreload();
      clearTimeout(this.detTimer);
      const it = this.selected();
      if (!it || this.state.details[it.id] || it.type === 'BoxSet') return;
      this.detTimer = setTimeout(() => this.fetchDetail(it.id), 280);
    }

    async fetchDetail(id, force) {
      if (this.state.details[id] && !force) return this.state.details[id];
      const r = await C.call('detail', { id });
      if (!r.ok) return null;
      this.setState({ details: Object.assign({}, this.state.details, { [id]: r.item }) });
      return r.item;
    }

    full(it) { return it ? Object.assign({}, it, this.state.details[it.id] || {}) : null; }

    // ---------- открыть элемент (OK) ----------
    open(it) {
      if (!it) return;
      if (it.type === 'BoxSet') return this.openCollection(it);
      if (it.type === 'Series') {
        this.setState({ sheet: { kind: 'item', it }, panel: null, opt: 0, zone: 'sheet' });
        C.call('seasons', { seriesId: it.id }).then(r => {
          if (r.ok && this.state.sheet && this.state.sheet.it === it) this.setState({ sheet: { kind: 'item', it, nextUp: r.nextUp || null, nuLoaded: true } });
        });
        return;
      }
      this.fetchDetail(it.id);
      this.setState({ sheet: { kind: 'item', it }, panel: null, opt: 0, zone: 'sheet' });
    }

    sheetOpts() {
      const sh = this.state.sheet;
      if (!sh) return [];
      if (sh.kind === 'account') return [{ id: 'close', icon: I.x, label: T('Отмена'), sub: '' }, { id: 'refresh', icon: I.restart, label: T('Обновить медиатеку'), sub: T('загрузить списки заново') }, { id: 'logout', dng: true, icon: I.logout, label: T('Выход из профиля'), sub: T('из Jellyfin на этом ТВ') }];
      const it = this.full(sh.it);
      const o = [];
      if (it.type === 'Series') {
        const nu = sh.nextUp;
        o.push({ id: 'playNext', pri: true, icon: I.play, label: nu ? T('Смотреть') : T('Сезоны и серии'), sub: nu ? T('S{s} E{e} · {n}', { s: nu.season, e: nu.episode, n: nu.name }) : (sh.nuLoaded ? T('всё просмотрено') : '…') });
        if (nu) o.push({ id: 'seasons', icon: I.list, label: T('Сезоны и серии'), sub: it.children ? plural(it.children, 'сезон') : '' });
        o.push({ id: 'cast', icon: I.people, label: T('Создатели'), sub: T('в ролях и создатели'), toggle: true });
        return o;
      }
      const hasProg = it.progress > 0 && it.positionTicks > 0;
      o.push({ id: 'play', pri: true, icon: I.play, label: hasProg ? T('Продолжить') : T('Смотреть'), sub: hasProg ? T('с {t}', { t: hms(it.positionTicks / TICKS) }) : T('с начала') });
      if (hasProg) o.push({ id: 'restart', icon: I.restart, label: T('С начала'), sub: '0:00:00' });
      o.push({ id: 'cast', icon: I.people, label: T('Создатели'), sub: T('в ролях и создатели'), toggle: true });
      const m = it.media;
      o.push({ id: 'file', icon: I.file, label: T('О файле'), sub: m ? [m.video.split(' · ').slice(0, 2).join(' '), gb(m.size)].filter(Boolean).join(' · ') : '…', toggle: true });
      return o;
    }

    async sheetAct(id) {
      const sh = this.state.sheet;
      if (id === 'close') return this.closeSheet();
      if (id === 'refresh') return this.refreshLibrary();
      if (id === 'logout') {
        const r = await C.call('logout');
        this.cache = {};
        this.setState({ sheet: null, zone: 'list' });
        return this.toLogin(null, r.account);
      }
      if (id === 'cast' || id === 'file') return this.setState({ panel: this.state.panel === id ? null : id });
      if (id === 'seasons') return this.openSeries(sh.it);
      if (id === 'playNext') {
        if (sh.nextUp) return this.play(sh.nextUp.id, false);
        return this.openSeries(sh.it);
      }
      if (id === 'play' || id === 'restart') return this.play(sh.it.id, id === 'restart');
    }

    async play(id, fromStart) {
      if (C.boot.mpv === false) return this.toast(T(ERR.no_mpv), true);
      this.playing = id;
      const r = await C.call('play', { id, fromStart });
      if (!r.ok) return this.toast(errText(r), true);
      this.closeSheet();
    }

    // ================= связь с сервером и обновление библиотеки =================
    // Проверка идёт при входе из лаунчера, раз в 5 минут и после возврата из mpv. Тот же запрос служит «пингом»:
    // две неудачи подряд — баннер «Нет связи с сервером», он сам исчезает, когда связь вернулась.
    async pulse(reason) {
      if (this.state.phase !== 'lib' || this.pulsing || !C.native) return;
      if (reason !== 'player' && reason !== 'init' && reason !== 'manual' && Date.now() - (this.lastPulse || 0) < 20000) return;   // активация приходит пачкой
      this.pulsing = true; this.lastPulse = Date.now();
      let r;
      try { r = await C.call('pulse'); } finally { this.pulsing = false; }
      if (!r.ok) {
        if (r.code === 'network' || r.code === 'server') {
          this.pulseFails = (this.pulseFails || 0) + 1;
          if (this.pulseFails >= 2 && !this.state.offline) this.setState({ offline: true });
        }
        return;
      }
      this.pulseFails = 0;
      if (this.state.offline) this.setState({ offline: false });
      const old = this.fp;
      this.fp = r.fp;
      if (!old) return;
      const ids = Object.keys(r.fp);
      if (ids.length !== Object.keys(old).length || ids.some(id => !(id in old))) { this.cache = {}; this.setState({ details: {} }); return this.loadViews(); }   // медиатеку добавили или убрали
      const changed = ids.filter(id => r.fp[id] !== old[id]);
      // детали несут свои poster/backdrop и перекрывают свежий список (см. full()), поэтому при любых изменениях их сбрасываем
      if (changed.length) this.setState({ details: {} });
      for (const id of changed) delete this.cache[id];
      if (changed.includes(this.viewId)) this.refreshView(this.viewId);
    }

    // Ручное обновление (меню профиля): всегда перечитывает медиатеки и открытый список, даже если сервер «ничего не менял»
    async refreshLibrary() {
      this.closeSheet();
      this.cache = {};
      this.setState({ details: {} });       // иначе устаревшие постеры из деталей перекроют свежий список
      this.fp = null;                       // новые исходные отпечатки для проверок после ручного обновления
      const r = await C.call('views');
      if (!r.ok) return r.code === 'auth' ? null : this.toast(errText(r), true);
      this.setState({ views: r.views, account: Object.assign({}, this.state.account, r.account), loadErr: null });
      this.pulse('manual');
      if (r.views.some(v => v.id === this.viewId)) return this.refreshView(this.viewId);
      if (r.views.length) return this.openView(r.views[0].id, r.views);
      this.setStack([]);
    }

    // Обновляет список открытой медиатеки на месте: выбранный элемент остаётся выбранным
    async refreshView(id) {
      const v = this.state.views.find(x => x.id === id);
      if (!v) return;
      const r = await C.call('items', { kind: v.kind, parent: v.id });
      if (!r.ok) { if (this.fp) this.fp[id] = null; return; }   // не вышло — следующая проверка попробует снова
      this.cache[id] = r.items;
      const base = this.stack[0];
      if (this.viewId !== id || !base || base.kind !== 'view') return;
      const vis = this.visible(base);
      const keep = vis[Math.min(base.sel, vis.length - 1)];
      const next = Object.assign({}, base, { items: r.items, loading: false, error: null });
      const idx = keep ? this.visible(next).findIndex(x => x.it.id === keep.it.id) : -1;
      next.sel = idx >= 0 ? idx : Math.min(base.sel, Math.max(0, this.visible(next).length - 1));
      this.setStack([next].concat(this.stack.slice(1)), null, () => this.scheduleDetail());
      this.toast(T('Медиатека «{n}» обновлена', { n: v.name }));
    }

    async onPlayback(d) {
      this.pulse('player');
      if (d.failed) this.toast(T('Не удалось воспроизвести.') + (d.error ? ' ' + d.error : ''), true);
      // свежий прогресс с сервера: строка списка, карточка и «Продолжить»
      const fresh = await this.fetchDetail(d.id, true);
      if (!fresh) return;
      const upd = list => list.map(x => (x.id === fresh.id ? Object.assign({}, x, { played: fresh.played, progress: fresh.progress, positionTicks: fresh.positionTicks }) : x));
      Object.keys(this.cache).forEach(k => { this.cache[k] = upd(this.cache[k]); });
      this.setStack(this.stack.map(s => Object.assign({}, s, { items: upd(s.items) })));
      if (fresh.type === 'Episode' && fresh.seriesId) {
        const r = await C.call('seasons', { seriesId: fresh.seriesId });
        if (r.ok) {
          const st2 = this.stack.map(s => (s.kind === 'series' && s.parent.id === fresh.seriesId ? Object.assign({}, s, { nextUp: r.nextUp, seasons: r.seasons }) : s));
          this.setStack(st2);
        }
        const sr = await C.call('detail', { id: fresh.seriesId });
        if (sr.ok) {
          const u2 = list => list.map(x => (x.id === sr.item.id ? Object.assign({}, x, { played: sr.item.played, unplayed: sr.item.unplayed }) : x));
          Object.keys(this.cache).forEach(k => { this.cache[k] = u2(this.cache[k]); });
          this.setStack(this.stack.map(s => Object.assign({}, s, { items: u2(s.items) })));
        }
      }
    }

    closeSheet() { this.setState({ sheet: null, zone: 'list' }); }

    // ---------- шапка ----------
    topItems() {
      const scr = this.cur();
      const items = [{ id: 'search' }];
      if (scr && scr.kind === 'view' && this.state.views.length > 1) this.state.views.forEach(v => items.push({ id: 'view', v }));
      if (scr && scr.kind === 'series') (scr.seasons || []).forEach(se => items.push({ id: 'season', se }));
      items.push({ id: 'user' });
      return items;
    }

    topAct(item) {
      if (item.id === 'search') return this.focusInput();
      if (item.id === 'view') { this.setState({ zone: 'list' }); return this.openView(item.v.id); }
      if (item.id === 'season') { this.setState({ zone: 'list' }); return this.loadSeason(item.se.id); }
      if (item.id === 'user') return this.setState({ sheet: { kind: 'account' }, opt: 0, zone: 'sheet', panel: null });
    }

    goBack() {
      const s = this.state;
      if (this.query) return this.setQuery('', null, () => this.setScreen({ sel: 0 }));
      if (this.stack.length > 1) {
        return this.setStack(this.stack.slice(0, -1), { zone: 'list' }, () => this.scheduleDetail());
      }
      C.call('home');
    }

    // ================= клавиши =================
    onKey(e) {
      const s = this.state;
      const k = e.key;
      const inInput = document.activeElement && document.activeElement.tagName === 'INPUT';
      if (s.phase === 'login') return this.onLoginKey(e, inInput);
      if (s.phase !== 'lib') return;

      if (inInput) {
        if (k === 'ArrowDown' || k === 'Enter') { e.preventDefault(); document.activeElement.blur(); this.setState({ zone: 'list' }); }
        else if (isBack(e)) { e.preventDefault(); document.activeElement.blur(); this.setQuery('', { zone: 'list' }, () => this.setScreen({ sel: 0 })); }
        return;
      }
      const nav = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter', 'PageUp', 'PageDown', ' '];
      if (nav.includes(k) || isBack(e)) e.preventDefault(); else return;

      if (s.zone === 'sheet') {
        const opts = this.sheetOpts();
        if (k === 'ArrowLeft') this.setState({ opt: Math.max(0, s.opt - 1) });
        else if (k === 'ArrowRight') this.setState({ opt: Math.min(opts.length - 1, s.opt + 1) });
        else if (k === 'Enter' || k === ' ') { const o = opts[Math.min(s.opt, opts.length - 1)]; if (o) this.sheetAct(o.id); }
        else if (isBack(e)) { if (s.panel) this.setState({ panel: null }); else this.closeSheet(); }
        return;
      }
      if (s.zone === 'top') {
        const items = this.topItems();
        const i = Math.min(s.topIdx, items.length - 1);
        if (k === 'ArrowLeft') this.setState({ topIdx: Math.max(0, i - 1) });
        else if (k === 'ArrowRight') this.setState({ topIdx: Math.min(items.length - 1, i + 1) });
        else if (k === 'ArrowDown' || isBack(e)) this.setState({ zone: 'list' });
        else if (k === 'Enter' || k === ' ') this.topAct(items[i]);
        return;
      }
      // список
      const scr = this.cur();
      if (k === 'ArrowDown') this.move(1);
      else if (k === 'ArrowUp') { if (!scr || scr.sel === 0 || !this.visible().length) this.setState({ zone: 'top', topIdx: 0 }); else this.move(-1); }
      else if (k === 'PageDown') this.move(10);
      else if (k === 'PageUp') this.move(-10);
      else if (k === 'Enter' || k === ' ') { if (scr && scr.error) { scr.kind === 'view' ? this.openView(scr.view.id) : this.goBack(); } else this.open(this.selected()); }
      else if (k === 'ArrowLeft') this.setState({ zone: 'top', topIdx: 0 });   // «вправо» ничего не открывает: меню фильма — только Enter
      else if (isBack(e)) this.goBack();
    }

    // Menu на пульте — как «влево» в списке: на панель поиска и медиатек
    onMenuKey() {
      const s = this.state;
      if (s.phase !== 'lib' || s.zone !== 'list') return;
      this.setState({ zone: 'top', topIdx: 0 });
    }

    onLoginKey(e, inInput) {
      const s = this.state, k = e.key;
      const btns = this.loginButtons();
      if (inInput) {
        if (k === 'Enter') { e.preventDefault(); document.activeElement.blur(); this.loginAct('connect'); }
        else if (k === 'ArrowDown') { e.preventDefault(); document.activeElement.blur(); this.setState({ lf: 1 }); }
        else if (isBack(e)) { e.preventDefault(); document.activeElement.blur(); this.loginAct('cancel'); }
        return;
      }
      if (['ArrowLeft', 'ArrowUp'].includes(k)) { e.preventDefault(); this.setState({ lf: Math.max(0, s.lf - 1) }); }
      else if (['ArrowRight', 'ArrowDown'].includes(k)) { e.preventDefault(); this.setState({ lf: Math.min(btns.length - 1, s.lf + 1) }); }
      else if (k === 'Enter' || k === ' ') { e.preventDefault(); this.loginAct(btns[Math.min(s.lf, btns.length - 1)]); }
      else if (isBack(e)) { e.preventDefault(); if (s.editServer) this.loginAct('cancel'); else C.call('home'); }
    }

    onWheel(e) {
      const now = Date.now();
      if (now - this.wheelAt < 120 || !e.deltaY) return;
      this.wheelAt = now;
      this.move(e.deltaY > 0 ? 1 : -1);
    }

    // ================= отрисовка =================
    render() {
      const s = this.state;
      return html`
        ${s.phase === 'login' ? this.renderLogin() : this.renderLib()}
        ${s.offline ? html`<div class="toast err" style="top:148px" role="alert">${T('Нет связи с сервером')}</div>` : null}
        ${s.toast ? html`<div class=${'toast' + (s.toast.err ? ' err' : '')} role="status">${s.toast.text}</div>` : null}`;
    }

    renderLogin() {
      const s = this.state, q = s.qc;
      const btns = this.loginButtons();
      const f = id => btns[Math.min(s.lf, btns.length - 1)] === id;
      let box;
      if (q.state === 'wait') box = html`<span class="cap">${T('Код')}</span><div class="num">${q.code.length === 6 ? q.code.slice(0, 3) + ' ' + q.code.slice(3) : q.code}</div><div class="st" style="display:flex;align-items:center;gap:10px"><span class="spin"></span>${T('Ждём подтверждения…')}</div>`;
      else if (q.state === 'expired') box = html`<div class="st">${T('Код больше не действует.')}</div><div class="st">${T('Нажмите «Новый код».')}</div>`;
      else if (q.state === 'disabled') box = html`<div class="err">${T('Quick Connect выключен на сервере.')}</div><div class="st">${T('Включите: Панель управления → Общие → «Разрешить быстрое подключение» (Quick Connect).')}</div>`;
      else if (q.state === 'error') box = html`<div class="err">${q.err}</div>`;
      else if (q.state === 'noserver') box = html`<div class="st">${T('Jellyfin не найден на этом компьютере. Введите адрес сервера.')}</div>`;
      else box = html`<span class="spin"></span><div class="st">${q.state === 'search' ? T('Ищем сервер Jellyfin…') : T('Получаем код…')}</div>`;
      return html`<div class="login">
        <div class="lbox">
          <div class="left">
            <div style="display:flex;align-items:center;gap:12px"><span class="mark">${I.film(24)}</span><span class="h1">${T('Кинотеатр')}</span></div>
            <h1>${T('Вход в Jellyfin')}</h1>
            <ol class="steps">
              <li>${T('Откройте Jellyfin на телефоне или компьютере и войдите.')}</li>
              <li>${html`${T('Профиль')} → <b>Quick Connect</b>`}</li>
              <li>${T('Введите код с экрана и подтвердите.')}</li>
            </ol>
            <p>${T('Сервер')}: <b>${s.serverName || '—'}</b> <span style="color:var(--muted)">${s.server}</span></p>
            ${s.editServer ? html`<div class="srv">
              <label class=${'fld' + (f('input') ? ' f' : '')} onClick=${() => this.setState({ lf: 0 }, () => this.focusInput())}>
                ${I.search(20)}<input ref=${el => { this.inputRef = el; }} value=${s.serverText} placeholder="http://192.168.1.20:8096"
                  onInput=${e => this.setState({ serverText: e.target.value })} onFocus=${() => this.setState({ lf: 0 })}/>
              </label>
              <div class="btns">
                <button class=${'btn pri' + (f('connect') ? ' f' : '')} onClick=${() => this.loginAct('connect')}>${T('Подключиться')}</button>
                <button class=${'btn' + (f('cancel') ? ' f' : '')} onClick=${() => this.loginAct('cancel')}>${T('Отмена')}</button>
              </div></div>`
              : html`<div class="btns">
                <button class=${'btn pri' + (f('code') ? ' f' : '')} onClick=${() => this.loginAct('code')}>${I.restart(20)}${T('Новый код')}</button>
                <button class=${'btn' + (f('server') ? ' f' : '')} onClick=${() => this.loginAct('server')}>${T('Другой сервер')}</button>
              </div>`}
          </div>
          <div class="code">${box}</div>
        </div>
      </div>`;
    }

    renderLib() {
      const s = this.state;
      const scr = this.cur();
      const vis = this.visible(scr);
      const sel = scr ? Math.min(scr.sel, Math.max(0, vis.length - 1)) : 0;
      const it = this.full(vis[sel] && vis[sel].it);
      const top = this.topItems();
      const tf = s.zone === 'top' ? Math.min(s.topIdx, top.length - 1) : -1;
      const title = !scr || scr.kind === 'view' ? T('Кинотеатр') : scr.parent.name;
      const n = vis.length;
      const off = 24 + Math.min(0, 2 * PITCH - sel * PITCH);
      const thumb = n > 1 ? Math.round(sel / (n - 1) * (516 - 44)) : 0;
      const backs = this.backdrops(scr, it);
      const account = s.account || {};
      return html`
        ${backs}
        <div class="shade"></div><div class="shade2"></div>
        <div class="top">
          <div style="display:flex;align-items:center;gap:12px;flex:none;max-width:320px">
            <span class="mark">${scr && scr.kind !== 'view' ? I.back(22) : I.film(24)}</span>
            <span class="h1" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${title}</span>
          </div>
          <label class=${'fld' + (tf === 0 ? ' f' : '')} onClick=${() => this.setState({ zone: 'top', topIdx: 0 }, () => this.focusInput())}>
            ${I.search(22)}
            <input ref=${el => { this.inputRef = el; }} value=${s.query} placeholder=${T('Название, описание или актёр')}
              onInput=${e => this.setQuery(e.target.value, null, () => this.setScreen({ sel: 0 }))}
              onFocus=${() => this.setState({ zone: 'top', topIdx: 0 })}/>
          </label>
          ${top.map((t, i) => t.id === 'view' ? html`<button class=${'pill' + (t.v.id === s.viewId ? ' on' : '') + (tf === i ? ' f' : '')} onClick=${() => this.topAct(t)}>${t.v.name}</button>`
            : t.id === 'season' ? html`<button class=${'pill' + (t.se.id === scr.season ? ' on' : '') + (tf === i ? ' f' : '')} onClick=${() => this.topAct(t)}>${t.se.season != null ? T('Сезон {n}', { n: t.se.season }) : t.se.name}</button>`
            : t.id === 'user' ? html`<button class=${'tb' + (tf === i ? ' f' : '')} title=${T('Настройки') + (account.userName ? ' · ' + account.userName : '')} aria-label=${T('Настройки')} onClick=${() => this.topAct(t)}>${I.gear(24)}</button>` : null)}
        </div>

        ${scr && n ? html`<div class="sbar" aria-hidden="true"><i style=${'top:' + thumb + 'px'}></i></div>` : null}
        <div class="list" onWheel=${e => this.onWheel(e)}>
          <div class="rows" style=${'transform:translateY(' + off + 'px)'}>
            ${vis.map((v, i) => this.renderRow(v, i === sel, i, s.zone !== 'list', i < sel - 2))}
          </div>
        </div>
        ${!scr || scr.loading || s.busy ? html`<div class="busy"><span class="spin"></span></div>`
          : scr.error || s.loadErr ? html`<div class="empty">${scr.error || s.loadErr}<br/><span style="color:var(--soft)">${T('OK — повторить')}</span></div>`
          : !n ? html`<div class="empty">${s.query ? T('Ничего не найдено по запросу «{q}».', { q: s.query }) : T('Здесь пока пусто.')}</div>` : null}
        ${!s.views.length && !s.busy && !s.loadErr ? html`<div class="empty">${T('В Jellyfin нет медиатек с фильмами, сериалами или коллекциями.')}</div>` : null}

        ${it ? this.renderDetail(it) : null}

        <div class="foot">
          ${s.zone === 'top'
            ? html`<span><b>← →</b> ${T('выбрать')}</span><span><b>OK</b> ${T('открыть')}</span><span><b>↓</b> ${T('к списку')}</span><span><b>Home</b> ${T('главная')}</span>`
            : html`<span><b>↑ ↓</b> ${T('выбрать')}</span><span><b>OK</b> ${scr && scr.kind === 'series' ? T('меню серии') : T('меню')}</span><span><b>←</b> ${T('поиск и медиатеки')}</span><span><b>Back</b> ${s.query ? T('сбросить поиск') : s.stack.length > 1 ? T('назад') : T('в лаунчер')}</span><span><b>Home</b> ${T('главная')}</span>`}
          ${n ? html`<span class="cnt" style="margin-left:auto"><b>${sel + 1}</b> ${T('из')} ${n}</span>` : null}
        </div>
        ${this.renderSheet()}`;
    }

    backdrops(scr, it) {
      // две последние картинки: текущая и предыдущая — плавная смена
      const key = it ? (it.backdrop || it.poster || it.id) : null;
      if (key && key !== this.lastBack) { this.prevBack = this.lastBackEl; this.lastBack = key; }
      const style = x => x ? (this.backUrl(x) ? `background-image:url("${this.backUrl(x)}")` : x.poster && img(x.poster, 'maxHeight=900&quality=80') ? `background-image:url("${img(x.poster, 'maxHeight=900&quality=80')}");filter:blur(18px) brightness(.7);transform:scale(1.1)` : `background:radial-gradient(ellipse 80% 90% at 78% 35%, ${(x.demoColors || ['hsl(' + hue(x.name) + ',40%,26%)'])[0]} 0%, ${(x.demoColors || [0, 'hsl(' + hue(x.name) + ',50%,6%)'])[1]} 70%)`) : '';
      const curEl = it ? { k: key, st: style(it) } : null;
      this.lastBackEl = curEl;
      const prev = this.prevBack && curEl && this.prevBack.k !== curEl.k ? this.prevBack : null;
      return html`${prev ? html`<div class="back on" key=${'b' + prev.k} style=${prev.st}></div>` : null}
        ${curEl ? html`<div class="back on" key=${'b' + curEl.k} style=${curEl.st + ';animation:fadein .8s'}></div>` : null}`;
    }

    renderRow(v, on, i, dim, gone) {   // gone — строки выше двух над выбранной: скрыты сразу, чтобы при прокрутке не мелькал обрезанный край
      const it = v.it, q = (this.query || '').trim();
      let right;
      if (v.why) right = html`<span class="why">${v.why}</span>`;
      else if (it.type === 'Episode') right = html`<span class="y">${dur(it.minutes)}</span>`;
      else if (it.type === 'BoxSet') right = it.children ? html`<span class="y">${it.children}</span>` : null;
      else right = html`<span class="y">${it.year || ''}</span>`;
      const label = it.type === 'Episode' && it.episode != null ? it.episode + '. ' + it.name : it.name;
      return html`<button key=${it.id} class=${'row' + (on ? ' on' : '') + (on && dim ? ' dim' : '') + (gone ? ' gone' : '')}
          onClick=${() => { this.setScreen({ sel: i }); this.setState({ zone: 'list' }); this.open(it); }}>
        <span class="t">${mark(label, q)}</span>
        ${it.progress > 0 && !it.played ? html`<span class="pc">${it.progress}%</span>` : null}
        ${it.type === 'Series' && it.unplayed > 0 ? html`<span class="cnt">${it.unplayed}</span>` : null}
        ${it.played ? html`<span class="ck">${I.check(11)}</span>` : null}
        ${right}
      </button>`;
    }

    renderDetail(it) {
      const isEp = it.type === 'Episode';
      const pu = this.posterUrl(it);
      let genre = (it.genres || []).join(', ');
      if (isEp) genre = T('Сезон {s} · Серия {e}', { s: it.season, e: it.episode });
      if (it.type === 'BoxSet') genre = T('Коллекция');
      const meta = [];
      if (it.year && it.type !== 'BoxSet') meta.push(html`<span>${it.year}</span>`);
      if (it.type === 'Series' && it.children) meta.push(html`<span>${plural(it.children, 'сезон')}</span>`);
      if (it.type === 'BoxSet' && it.children) meta.push(html`<span>${plural(it.children, 'элемент')}</span>`);
      if (it.minutes && it.type !== 'Series') meta.push(html`<span>${dur(it.minutes)}</span>`);
      const withDots = meta.flatMap((m, i) => i ? [html`<span class="dot">•</span>`, m] : [m]);
      const rest = it.progress > 0 && it.minutes ? Math.round(it.minutes * (1 - it.progress / 100)) : 0;
      return html`<section class="det" key=${'d' + it.id}>
        <div style="display:flex;gap:32px">
          <div class=${'poster' + (isEp ? ' wide' : '')} style=${pu ? `background-image:url("${pu}"), ${fallbackBg(it)}` : `background:${fallbackBg(it)}`}>${pu ? '' : it.name}</div>
          <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:14px">
            ${genre ? html`<div class="genre">${genre}</div>` : null}
            <h2 class=${'title' + (it.name.length > 28 ? ' sm' : '')}>${it.name}</h2>
            <div class="meta">${withDots}
              ${it.age ? html`<span class="b">${it.age}</span>` : null}
              ${it.badge ? html`<span class="b">${it.badge}</span>` : null}
              ${it.rating ? html`<span class="star">★ ${String(it.rating).replace('.', T(','))}</span>` : null}
            </div>
            ${it.overview ? html`<p class="ov">${it.overview}</p>` : null}
            ${it.progress > 0 && !it.played ? html`<div class="prog">
              <span style="display:block;width:140px;height:4px;border-radius:2px;background:rgba(255,255,255,.2)"><span style=${'display:block;height:4px;border-radius:2px;background:var(--acc);width:' + it.progress + '%'}></span></span>
              <span>${T('Просмотрено {p}% · осталось {r}', { p: it.progress, r: dur(rest) })}</span></div>` : null}
            ${it.type === 'Series' && it.unplayed > 0 ? html`<div class="prog">${T('Не просмотрено')}: ${plural(it.unplayed, 'серия')}</div>` : null}
            ${it.played ? html`<div class="prog">${I.check(16)} ${T('Просмотрено')}</div>` : null}
          </div>
        </div>
      </section>`;
    }

    face(p, k, big) {
      const u = img(p.img, 'maxHeight=120&quality=85');
      const st = u ? `background-image:url("${u}")` : `background:${AV[(hue(p.name) + k) % AV.length]}`;
      return big ? html`<div class="person"><span class="face" style=${st}>${u ? '' : initials(p.name)}</span>
          <span style="display:flex;flex-direction:column;gap:2px;min-width:0"><span class="n">${p.name}</span><span class="r">${p.role}</span></span></div>`
        : html`<span class="face" style=${st}>${u ? '' : initials(p.name)}</span>`;
    }

    renderSheet() {
      const s = this.state, sh = s.sheet;
      const on = !!sh;
      const opts = this.sheetOpts();
      const it = sh && sh.kind === 'item' ? this.full(sh.it) : null;
      const people = it ? it.people || [] : [];
      const actors = people.filter(p => p.type === 'Actor').slice(0, 6);
      const CREW = [['Director', 'Режиссёр'], ['Writer', 'Сценарий'], ['Composer', 'Музыка'], ['Producer', 'Продюсер']];
      const crew = CREW.map(([t, label]) => ({ label: T(label), names: people.filter(p => p.type === t).slice(0, 2).map(p => p.name).join(', ') })).filter(x => x.names).slice(0, 3);
      const m = it && it.media;
      const kv = m ? [['Видео', m.video], ['Аудио', m.audio], ['Субтитры', m.subs || T('нет')], ['Контейнер', m.container], ['Каналы', m.channels || '—'], ['Битрейт', mbit(m.bitrate)]] : [];
      const meta = it ? [it.year, it.type === 'Series' ? (it.children ? plural(it.children, 'сезон') : '') : dur(it.minutes), it.age, it.rating ? '★ ' + String(it.rating).replace('.', T(',')) : ''].filter(Boolean).join(' · ') : '';
      const pu = it ? img(it.type === 'Episode' ? (it.poster || it.backdrop) : it.poster, 'maxHeight=200') : null;
      // высота панели растёт с числом рядов актёров (2 в ряд, по 72px), меню выдвигается выше
      const castRows = Math.max(2, Math.ceil(actors.length / 2));
      const panelH = s.panel === 'cast' ? Math.max(190, 44 + castRows * 72 + (castRows - 1) * 16 + 10) : s.panel ? 202 : 0;
      return html`
        <button class=${'scrim' + (on ? ' on' : '')} tabindex="-1" aria-label=${T('Закрыть меню')} onClick=${() => this.closeSheet()}></button>
        <div class=${'sheet' + (on ? ' on' : '')} role="dialog" aria-label=${T('Меню')}>
          <div class="grab"></div>
          ${sh && sh.kind === 'account' ? html`<div class="shead">
              <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:4px">
                <span style="font:700 24px Manrope,sans-serif">${(s.account || {}).userName || ''}</span>
                <span style="font-size:14px;color:#9FB0C2">${(s.account || {}).serverName || ''} · ${(s.account || {}).server || ''}</span></div></div>`
            : it ? html`<div class="shead">
              <span class="mini" style=${pu ? `background-image:url("${pu}"), ${fallbackBg(it)}` : `background:${fallbackBg(it)}`}></span>
              <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:4px">
                <span style="font:700 24px Manrope,sans-serif;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${it.type === 'Episode' ? it.episode + '. ' + it.name : it.name}</span>
                <span style="font-size:14px;color:#9FB0C2">${it.type === 'Episode' ? T('S{s} E{e} · {n}', { s: it.season, e: it.episode, n: it.seriesName || '' }) + ' · ' : ''}${meta}</span></div>
              <button class="xb" onClick=${() => this.closeSheet()} aria-label=${T('Закрыть')}>${I.x(20)}</button></div>` : null}
          <div class="panel" style=${'height:' + panelH + 'px'}>
            <div class=${'pane' + (s.panel === 'cast' ? ' on' : '')}>
              <div class="pcast">
                <div class="col"><div class="cap">${T('В ролях')}</div>
                  <div class="agrid">${actors.length ? actors.map((p, k) => html`<div class="prow">${this.face(p, k)}<span class="pt"><span class="n">${p.name}</span><span class="r">${p.role}</span></span></div>`)
                    : html`<div style="color:var(--muted)">${it && !this.state.details[it.id] && it.type !== 'Series' ? T('Загрузка…') : T('Нет данных об актёрах.')}</div>`}</div></div>
                <div class="crew"><div class="cap">${T('Съёмочная группа')}</div>
                  ${crew.map(c => html`<div style="display:flex;flex-direction:column;gap:2px"><span style="font-size:13px;color:var(--muted)">${c.label}</span><span style="font-size:16px;font-weight:500">${c.names}</span></div>`)}</div>
              </div>
            </div>
            <div class=${'pane' + (s.panel === 'file' ? ' on' : '')}>
              ${m ? html`<div class="kvs">${kv.map(x => html`<div class="kv"><span class="k">${T(x[0])}</span><span class="v">${x[1] || '—'}</span></div>`)}</div>`
                : html`<div style="color:var(--muted)">${T('Загрузка…')}</div>`}
            </div>
          </div>
          <div class="opts">
            ${opts.map((o, i) => html`<button class=${'opt' + (o.pri ? ' pri' : '') + (o.dng ? ' dng' : '') + (s.zone === 'sheet' && i === Math.min(s.opt, opts.length - 1) ? ' f' : '') + (o.toggle && s.panel === o.id ? ' act' : '')}
                onClick=${() => { this.setState({ opt: i }); this.sheetAct(o.id); }}>
              <span class="ico">${o.icon(26)}</span>
              <span class="l"><b>${o.label}</b>${o.sub ? html`<small>${o.sub}</small>` : null}</span>
            </button>`)}
          </div>
        </div>`;
    }
  }

  render(html`<${App}/>`, stage);
})();
