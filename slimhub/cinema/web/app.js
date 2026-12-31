/* Фильмотека Slimhub: интерфейс по макету «Фильмотека Slimhub».
 * Экраны: вход (Quick Connect) → медиатека (список слева, карточка справа) → меню снизу (смотреть, с начала,
 * актёры, инфо о файле) · сезоны и серии · коллекция. Поиск по названию, описанию и актёрам — в поле сверху.
 * Источники: переключатель в шапке, настройки источников, добавление
 * и проверка подключения. Что источник не умеет (caps), интерфейс не показывает.
 * Управление с пульта: стрелки, OK, Back, PageUp/PageDown. Мышь и колесо тоже работают.
 */
(function () {
  'use strict';
  const { html, render, Component } = window.htmPreact;
  const C = window.Cinema;
  const { T, plural } = window.CinemaI18n;
  const Sort = window.CinemaSort;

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
  const NEXT_SEC = 10;      // отсчёт до автозапуска следующей серии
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
    mic: s => svg('M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3', s),
    play: s => svg('M7 4.5v15l13-7.5z', s, true),
    next: s => svg('M5 5l10 7-10 7zM19 5v14', s),
    restart: s => svg('M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5', s),
    people: s => svg('M9 11a4 4 0 1 0 0-8a4 4 0 1 0 0 8zM2 21v-1a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v1M16 3.1a4 4 0 0 1 0 7.8M22 21v-1a6 6 0 0 0-4-5.6', s),
    file: s => svg('M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9zM14 3v6h6', s),
    list: s => svg('M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01', s),
    x: s => svg('M6 6l12 12M18 6L6 18', s),
    check: s => svg('M5 12l5 5 9-10', s),
    logout: s => svg('M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4M10 17l5-5-5-5M15 12H3', s),
    back: s => svg('M15 5l-7 7 7 7', s),
    server: s => svg('M5 4h14a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM5 13h14a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2zM7 7.5h.01M7 16.5h.01', s),
    globe: s => svg('M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18', s),
    folder: s => svg('M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z', s),
    plus: s => svg('M12 5v14M5 12h14', s),
    chev: s => svg('M6 9l6 6 6-6', s),
    warn: s => svg('M12 3.5l10 17.5H2zM12 10v5M12 18h.01', s),
    puzzle: s => svg('M4 7h4a2 2 0 1 1 4 0h4v4a2 2 0 1 1 0 4v4H4z', s),
    sort: s => svg('M4 6h16M7 12h10M10 18h4', s),
    right: s => svg('M9 5l7 7-7 7', s),
    layers: s => svg('M12 3l9 5-9 5-9-5zM3 13l9 5 9-5', s),
    down: s => svg('M12 4v11M7 10l5 5 5-5M5 20h14', s),
    tune: s => svg('M4 6h9M17 6h3M15 4v4M4 12h3M11 12h9M9 10v4M4 18h11M19 18h1M17 16v4', s)
  };
  const srcIcon = (src, size) => (I[src && src.icon] || I.server)(size);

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
  const FAV = '*fav';   // вкладка «Избранное»
  const LONG_OK = 650;  // удержание OK, мс
  // Для поиска «ё» = «е», «й» = «и»: голос и клавиатура пишут «алеша», в медиатеке — «Алёша». NFC — имена файлов с macOS
  // хранят эти буквы из двух знаков. Длина строки (NFC) не меняется, поэтому годится и для подсветки.
  const low = s => String(s || '').normalize('NFC').toLowerCase().replace(/ё/g, 'е').replace(/й/g, 'и');
  function mark(text, q) {
    if (!q) return text;
    text = text.normalize('NFC');
    const i = low(text).indexOf(low(q));
    if (i < 0) return text;
    return html`${text.slice(0, i)}<mark>${text.slice(i, i + q.length)}</mark>${text.slice(i + q.length)}`;
  }
  const ERR = {
    network: 'Сервер не отвечает. Проверьте адрес и убедитесь, что сервер запущен.',
    bad_url: 'Неверный адрес сервера.',
    server: 'Сервер ответил ошибкой.',
    not_found: 'Не найдено на сервере.',
    auth: 'Сеанс истёк, войдите снова.',
    no_mpv: 'Плеер mpv не установлен: sudo apt install mpv',
    busy: 'Плеер уже запущен.',
    no_source: 'У этого элемента нет файла для воспроизведения.',
    playback: 'Сервер не разрешил воспроизведение.',
    demo: 'В демо-режиме воспроизведение недоступно.',
    missing_module: 'Модуль этого источника не установлен.',
    no_source: 'Источник не найден.',
    last_source: 'Нельзя удалить единственный источник.',
    field_required: 'Заполните обязательные поля.',
    not_supported: 'Источник не поддерживает это действие.',
    youtube: 'YouTube не ответил на запрос. Обновление ставится каждую ночь.', bot: 'YouTube ограничил запросы. Попробуйте позже или смените место VPN.',
    age: 'Видео только для взрослых: без входа в YouTube оно не откроется.', private: 'Видео закрыто автором.',
    region: 'Видео недоступно в вашей стране.', gone: 'Видео удалено или недоступно.', refused: 'YouTube не отдал это видео. Попробуйте ещё раз.', timeout: 'Сервер не ответил вовремя.',
    not_installed: 'Поиск на YouTube не установлен (sudo ./install.sh).'
  };
  const STATUS = {
    checking: ['Проверка…', ''], online: ['Подключён', 'ok'], login: ['Требуется вход', 'warn'], auth: ['Требуется вход', 'warn'],
    offline: ['Нет связи', 'warn'], missing: ['Модуль не установлен', 'warn']
  };
  const normQ = q => (q || '').trim().replace(/\s+/g, ' ');
  const SEARCH_MIN = 2, SEARCH_WAIT = 450;   // поиск у источника (CAPS search): от 2 символов, после паузы в наборе
  const needsLogin = src => !!(src && src.login && !(src.account || {}).loggedIn);
  // Код, которого интерфейс не знает (свой код модуля источника), показывается текстом ошибки — модуль пишет его на языке
  // интерфейса. Внутренние ошибки и голые коды без текста — общей фразой.
  const errText = r => {
    const c = r && r.code;
    if (ERR[c]) return T(ERR[c]) + (c === 'playback' && r.error ? ' (' + r.error + ')' : '');
    return r && r.error && c !== 'internal' && r.error !== c ? r.error : T('Что-то пошло не так.');
  };

  class App extends Component {
    constructor() {
      super();
      const acc = C.boot.account || {};
      const sm = C.boot.sources || { sources: [], active: null, startup: 'last' };
      const active = sm.sources.find(x => x.id === sm.active);
      C.source = sm.active;
      this.state = { favs: [],
        phase: (active ? active.login && !acc.loggedIn : !acc.loggedIn) ? 'login' : 'lib',
        account: acc,
        // источники
        sources: sm.sources, active: sm.active, startup: sm.startup || 'last', status: {}, types: null, typeErrors: [],
        picker: null, page: null, unavail: null,
        // вход
        server: acc.server || '', serverName: acc.serverName || '', editServer: false, serverText: '', qc: { state: 'idle' }, lf: 0,
        // медиатека
        views: [], viewId: null, stack: [], zone: 'list', topIdx: 0, query: '',
        sheet: null, panel: null, opt: 0, details: {}, toast: null,
        streams: null,       // «Воспроизведение» (CAPS streamOptions): {id, groups, message, error, loading, f}; f — строка в фокусе, -1 — меню
        filt: null,          // открыто меню «Сортировка и фильтр»: {f}
        next: null           // предложение следующей серии: {item, left, f}; left === null — без отсчёта
      };
      this.cache = {};       // id медиатеки → элементы
      this.detTimer = null;
      this.inputRef = null;
      this.wheelAt = 0;
      this.foreign = new Map();   // id → источник: элементы, найденные не в текущем источнике
      this.stack = [];
      this.query = '';
      this.viewId = null;
      this.formRefs = {};
      this.dirtyActive = false;
      this.streams = null;   // копия state.streams без задержки отрисовки (см. setStreams)
      this.prefs = {};       // источник|медиатека → сортировка и фильтр
      this.winActive = true;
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
      document.addEventListener('keyup', e => this.onKeyUp(e), true);
      window.addEventListener('blur', () => { if (this.okPress) { clearTimeout(this.okPress.t); this.okPress = null; } });   // отпускание уйдёт другому окну
      document.addEventListener('contextmenu', e => e.preventDefault(), true);   // без меню Cut/Copy/Paste в поле поиска (правая кнопка, клавиша Menu на пульте)
      const mine = d => !d || !d.source || d.source === this.state.active;
      C.on('qc', d => { if (mine(d)) this.onQc(d); });
      C.on('menu', () => this.onMenuKey());
      C.on('auth', d => { if (mine(d) && this.state.phase !== 'settings') this.toLogin(T(ERR.auth), d && d.account); });
      C.on('playback', d => this.onPlayback(d));
      C.on('openItem', d => this.openItem(d));   // голосовой поиск лаунчера
      C.on('voiceText', d => this.voiceSearch(d));   // голосовой поиск лаунчера: запрос в строке поиска
      // состояние хранилищ и идущее копирование — при каждом возврате в Фильмотеку
      C.on('activated', () => { this.winActive = true; this.pulse('activated'); if (C.boot.storage) this.watchCopy(); });
      if (C.boot.storage) this.watchCopy();
      C.on('deactivated', () => { this.winActive = false; this.holdNext(); });
      this.pulseTimer = setInterval(() => this.pulse('timer'), 5 * 60 * 1000);
      if (this.state.phase === 'lib') this.loadViews(); else this.startLogin();
    }

    toast(text, err) {
      clearTimeout(this.toastTimer);
      this.setState({ toast: { text, err } });
      this.toastTimer = setTimeout(() => this.setState({ toast: null }), err ? 6000 : 3500);
    }

    // ================= вход =================
    // LOGIN "link": вход по коду на сайте службы (Plex) — адрес сервера не спрашивается, тексты даёт модуль
    linkLogin() { return (this.activeSrc() || {}).login === 'link'; }

    async startLogin() {
      if (this.linkLogin()) return this.requestCode(this.state.server);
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
      if (r.ok) this.setState({ qc: { state: 'wait', code: r.code, url: r.phoneUrl, screen: r.screen }, server: r.server, serverName: r.serverName });
      else if (r.code === 'qc_disabled') this.setState({ qc: { state: 'disabled' }, serverName: r.serverName || '' });
      else this.setState({ qc: { state: 'error', err: errText(r) } });
    }

    onQc(d) {
      if (d.state === 'ok') {
        const enter = () => {
          this.refreshSources();
          this.stack = [];
          this.setState({ account: d, phase: 'lib', qc: { state: 'idle' }, stack: [], views: [] });
          this.cache = {};
          this.loadViews();
        };
        if (this.state.phase !== 'login') return enter();
        this.qcEnter = enter;
        this.setState({ qc: { state: 'ok' }, lf: 0 });                 // экран успеха на две секунды
        setTimeout(() => { if (this.state.phase === 'login' && this.state.qc.state === 'ok') enter(); }, 2000);
      } else if (d.state === 'expired') this.setState({ qc: { state: 'expired' }, lf: 0 });
      else this.setState({ qc: { state: 'error', err: errText(d) } });
    }

    toLogin(msg, account) {
      this.closeNext();
      this.cache = {};
      this.stack = [];
      this.query = '';
      this.setState({ phase: 'login', account: account || {}, stack: [], views: [], sheet: null, panel: null, filt: null, zone: 'list', query: '' });
      if (msg) this.toast(msg, true);
      this.startLogin();
    }

    loginButtons() {
      const s = this.state;
      if (s.editServer) return ['input', 'cancel', 'connect'];
      if (s.qc.state === 'ok') return ['done'];
      const b = this.linkLogin() ? ['code'] : ['code', 'server'];
      if (s.sources.length > 1) b.push('sources');
      b.push('close');
      return b;
    }

    loginAct(id) {
      if (this.state.qc.state === 'ok') { if (id === 'done' && this.qcEnter) this.qcEnter(); return; }
      const s = this.state;
      if (id === 'input') return this.focusInput();
      if (id === 'close') { C.call('qcCancel'); return C.call('home'); }
      if (id === 'connect') return s.serverText.trim() && this.requestCode(s.serverText.trim());
      if (id === 'cancel') { C.call('qcCancel'); return this.setState({ editServer: false, lf: 0 }, () => this.requestCode(s.server)); }
      if (id === 'code') return this.requestCode(s.server);
      if (id === 'server') { C.call('qcCancel'); return this.setState({ editServer: true, serverText: s.server, lf: 0 }, () => this.focusInput()); }
      if (id === 'sources') return this.openSettings();
    }

    focusInput() { setTimeout(() => { const i = this.inputRef; if (i) { if (window.SlimInputGate) window.SlimInputGate.activate(i); else i.focus(); } }, 30); }

    // ================= медиатека =================
    async loadViews() {
      this.setState({ busy: true });
      this.loadFavs();
      const r = await C.call('views');
      if (!r.ok) {
        this.setState({ busy: false });
        if (r.code === 'auth') return;
        if (this.state.active) this.setStatus(this.state.active, { state: r.code === 'missing_module' ? 'missing' : 'offline' });
        if (['network', 'not_found', 'missing_module', 'no_source'].includes(r.code) && this.state.sources.length > 1) this.setState({ unavail: { code: r.code, f: 0 } });
        return this.setState({ loadErr: errText(r) });
      }
      if (this.state.active) this.setStatus(this.state.active, { state: 'online' });
      const views = r.views;
      const saved = store.get('view.' + this.state.active) || store.get('view');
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
      store.set('view.' + this.state.active, id);
      const cached = this.cache[id];
      this.viewId = id;
      this.setStack([{ kind: 'view', view: v, items: cached || [], sel: 0, loading: !cached }], { viewId: id, query: '' }, () => this.scheduleDetail());
      const r = await C.call('items', { kind: v.kind, parent: v.id });
      if (this.viewId !== id || this.stack.length !== 1) return;
      if (!r.ok) return this.setScreen({ loading: false, error: errText(r) });
      this.cache[id] = r.items;
      this.setScreen(this.keepSel(this.cur(), { items: r.items, loading: false, error: null }, 0));
    }

    async openCollection(it) {
      this.setStack(this.stack.concat([{ kind: 'collection', parent: it, items: [], sel: 0, loading: true }]), { query: '', zone: 'list', sheet: null });
      const r = await this.api('items', { kind: 'collection', parent: it.id });
      if (this.cur() && this.cur().parent === it) this.setScreen(r.ok ? { items: r.items, loading: false } : { loading: false, error: errText(r) });
    }

    async openSeries(it) {
      this.setStack(this.stack.concat([{ kind: 'series', parent: it, items: [], seasons: [], season: null, sel: 0, loading: true }]), { query: '', zone: 'list', sheet: null, panel: null });
      const r = await this.api('seasons', { seriesId: it.id });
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
      const r = await this.api('episodes', { seriesId: scr.parent.id, seasonId });
      const now = this.cur();
      if (!now || now.kind !== 'series' || now.season !== seasonId) return;
      if (!r.ok) return this.setScreen({ loading: false, error: errText(r) });
      const idx = selectId ? r.episodes.findIndex(e => e.id === selectId) : r.episodes.findIndex(e => !e.played);
      this.setScreen({ items: r.episodes, loading: false, sel: Math.max(0, idx) });
    }

    // Поля экрана patch с sel на том же элементе, что выбран сейчас; элемента больше нет в списке — sel = other
    keepSel(scr, patch, other) {
      const q = scr === this.cur() ? this.query : '';       // поиск относится только к верхнему экрану
      const vis = this.visible(scr, q);
      const was = vis[Math.min(scr.sel, vis.length - 1)];
      const now = this.visible(Object.assign({}, scr, patch), q);
      const i = was ? now.findIndex(x => x.it.id === was.it.id) : -1;
      return Object.assign({}, patch, { sel: i >= 0 ? i : Math.max(0, Math.min(other, now.length - 1)) });
    }

    // ================= сортировка и фильтр =================
    // Сортировка запоминается для каждой медиатеки; фильтр действует до сброса или перезапуска Фильмотеки.
    prefsOf(scr) {
      if (!scr || scr.kind !== 'view') return Sort.DEFAULTS;
      const key = this.state.active + '|' + scr.view.id;
      if (!this.prefs[key]) {
        let saved = {};
        try { saved = JSON.parse(store.get('sort.' + key)) || {}; } catch (e) { /* испорченная запись — как по умолчанию */ }
        this.prefs[key] = Object.assign({}, Sort.DEFAULTS, Sort.KEYS.includes(saved.by) ? { by: saved.by, desc: !!saved.desc } : {});
      }
      return this.prefs[key];
    }

    setPrefs(patch) {
      const scr = this.cur();
      if (!scr || scr.kind !== 'view') return;
      const key = this.state.active + '|' + scr.view.id;
      const vis = this.visible(scr), was = vis[Math.min(scr.sel, vis.length - 1)];
      const p = this.prefs[key] = Object.assign({}, this.prefsOf(scr), patch);
      store.set('sort.' + key, JSON.stringify({ by: p.by, desc: p.desc }));
      const i = was ? this.visible(scr).findIndex(x => x.it.id === was.it.id) : -1;
      this.setScreen({ sel: Math.max(0, i) });
    }

    filtered(scr) { const p = this.prefsOf(scr); return p.unplayed || !!p.genre; }
    // Что-то отличается от обычного вида (фильтр или своя сортировка): так же, как появляется строка «Сбросить фильтры»
    customized(scr) { const p = this.prefsOf(scr); return this.filtered(scr) || p.by !== 'name' || !!p.desc; }

    // Элементы в выбранном порядке. visible() зовут несколько раз за отрисовку — пересчитываем только при изменении.
    arranged(scr) {
      if (scr.kind !== 'view') return scr.items;
      const p = this.prefsOf(scr), m = this.arr;
      if (m && m.items === scr.items && m.p === p) return m.out;
      const out = Sort.arrange(scr.items, p);
      this.arr = { items: scr.items, p, out };
      return out;
    }

    filtRows() {
      const scr = this.cur();
      if (!scr || scr.kind !== 'view') return [];
      const p = this.prefsOf(scr);
      const keys = Sort.keys(scr.items), genres = Sort.genres(scr.items);
      if (!keys.includes(p.by)) keys.push(p.by);
      const by = { name: T('по названию'), year: T('по году'), added: T('по дате добавления'), rating: T('по рейтингу') };
      const dir = p.by === 'name' ? [T('от А до Я'), T('от Я до А')] : p.by === 'rating' ? [T('сначала низкие'), T('сначала высокие')] : [T('сначала старые'), T('сначала новые')];
      const cyc = (list, cur, d) => list[(Math.max(0, list.indexOf(cur)) + d + list.length) % list.length];
      const rows = [
        { id: 'by', label: T('Сортировка'), value: by[p.by], on: p.by !== 'name', turn: d => { const k = cyc(keys, p.by, d); if (k !== p.by) this.setPrefs({ by: k, desc: Sort.descFor(k) }); } },
        { id: 'dir', label: T('Порядок'), value: dir[p.desc ? 1 : 0], turn: () => this.setPrefs({ desc: !p.desc }) }
      ];
      if (((this.activeSrc() || {}).caps || {}).progress !== false) rows.push({ id: 'unplayed', label: T('Только непросмотренные'), value: p.unplayed ? T('да') : T('нет'), on: p.unplayed, turn: () => this.setPrefs({ unplayed: !p.unplayed }) });
      if (genres.length || p.genre) rows.push({ id: 'genre', label: T('Жанр'), value: p.genre || T('все'), on: !!p.genre, turn: d => this.setPrefs({ genre: cyc([''].concat(genres), p.genre, d) }) });
      if (this.customized(scr)) rows.push({ id: 'reset', label: T('Сбросить фильтры'), act: () => this.setPrefs(Sort.DEFAULTS) });
      return rows;
    }

    onFiltKey(e) {
      const k = e.key, rows = this.filtRows();
      if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter', ' '].includes(k) && !isBack(e)) return;
      e.preventDefault();
      const f = Math.min(this.state.filt.f, rows.length - 1), row = rows[f];
      if (isBack(e) || !row) this.setState({ filt: null });
      else if (k === 'ArrowUp') this.setState({ filt: { f: Math.max(0, f - 1) } });
      else if (k === 'ArrowDown') this.setState({ filt: { f: Math.min(rows.length - 1, f + 1) } });
      else if (row.turn) row.turn(k === 'ArrowLeft' ? -1 : 1);
      else if (k === 'Enter' || k === ' ') row.act();
    }

    renderFilt(focused) {
      const s = this.state, scr = this.cur();
      const rows = s.filt ? this.filtRows() : [];
      const f = s.filt ? Math.min(s.filt.f, rows.length - 1) : -1;
      return html`<span class="chipw">
        <button class=${'tb' + (focused || s.filt ? ' f' : '') + (this.customized(scr) ? ' act' : '')} aria-haspopup="dialog" aria-expanded=${s.filt ? 'true' : 'false'}
          title=${T('Сортировка и фильтр')} aria-label=${T('Сортировка и фильтр')} onClick=${() => this.setState({ filt: s.filt ? null : { f: 0 } })}>${I.sort(24)}</button>
        ${s.filt ? html`<div class="picker right" role="dialog" aria-label=${T('Сортировка и фильтр')}>
          <div class="cap" style="padding:4px 6px 10px">${T('Сортировка и фильтр')}</div>
          ${rows.map((r, i) => html`${r.id === 'reset' ? html`<div class="sep"></div>` : null}
            <button class=${'prow2' + (i === f ? ' f' : '')} onClick=${() => { this.setState({ filt: { f: i } }); r.turn ? r.turn(1) : r.act(); }}>
              <span class="pt">${r.label}</span>
              ${r.turn ? html`<span class=${'pv' + (r.on ? ' on' : '')}>${I.back(16)}<span>${r.value}</span>${I.right(16)}</span>` : null}</button>`)}
        </div>` : null}
      </span>`;
    }

    // элементы текущего экрана с учётом сортировки, фильтра и поиска: [{it, why}]
    visible(scr, query) {
      scr = scr || this.cur();
      if (!scr) return [];
      const raw = query === undefined ? this.query : query;
      const q = low(raw).trim();
      const rem = this.remoteFor(scr, raw);
      if (rem && rem.items) return rem.items.map(it => ({ it }));   // ответ источника: его порядок — по соответствию
      const items = this.arranged(scr);
      if (!q) return items.map(it => ({ it }));
      // Темы и имена в падеже («агентов», «Тома Хэнкса»): слова запроса без окончания, все должны встретиться в тексте
      const stem = w => (w.length > 5 ? w.slice(0, -2) : w.length > 3 ? w.slice(0, -1) : w);
      const words = q.split(/\s+/).filter(w => w.length >= 3).map(stem);
      const has = text => words.length > 0 && words.every(w => text.includes(w));
      const out = [];
      for (const it of items) {
        if (low(it.name).includes(q)) { out.push({ it, rank: 0 }); continue; }
        const p = (it.people || []).find(x => low(x.name).includes(q) || has(low(x.name)));
        if (p) { out.push({ it, rank: 1, why: T('актёр') + ': ' + p.name }); continue; }
        const ov = low(it.overview);
        if (ov.includes(q) || (it.genres || []).some(g => low(g).includes(q)) || has(ov + ' ' + low((it.genres || []).join(' ')))) out.push({ it, rank: 2, why: T('в описании') });
      }
      return out.sort((a, b) => a.rank - b.rank);
    }

    // ---------- поиск у источника (CAPS search) ----------
    // Без этой возможности поиск фильтрует загруженный список (visible). С ней — запрос к источнику по паузе в наборе:
    // каталог в сети не загружен целиком. Пока ответа нет (или он не пришёл), виден фильтр загруженного списка.
    srcCaps() { return (this.activeSrc() || {}).caps || {}; }

    // ---------- элементы из другого источника ----------
    // Фильм, найденный не в текущем источнике, открывается и играет без переключения: foreign помнит, чей он
    // (id → источник), и команды о нём идут этому источнику; пути его картинок помечены «@источник».
    capsOf(it) { return (this.srcById(it._src || this.foreign.get(it.id) || this.state.active) || {}).caps || {}; }

    adopt(x, sid) {
      this.foreign.set(x.id, sid);
      const at = p => (p && p[0] !== '@' ? '@' + sid + p : p);
      return Object.assign({}, x, { poster: at(x.poster), backdrop: at(x.backdrop) },
        x.people ? { people: x.people.map(p => Object.assign({}, p, { img: at(p.img) })) } : {});
    }

    async api(cmd, args) {
      const sid = this.foreign.get(args.id || args.seriesId || args.parent);
      if (!sid) return C.call(cmd, args);
      const r = await C.call(cmd, Object.assign({ source: sid }, args));
      if (!r || !r.ok) return r;
      const out = Object.assign({}, r);
      ['item', 'nextUp'].forEach(k => { if (out[k]) out[k] = this.adopt(out[k], sid); });
      ['items', 'episodes', 'seasons'].forEach(k => { if (out[k]) out[k] = out[k].map(x => this.adopt(x, sid)); });
      return out;
    }
    remoteSearch(scr) { return !!(this.srcCaps().search && scr && scr.kind === 'view' && scr.view.id !== FAV); }
    remoteFor(scr, raw) {
      const r = scr && scr.remote, q = normQ(raw);
      return r && q.length >= SEARCH_MIN && r.q === q && this.remoteSearch(scr) ? r : null;
    }

    scheduleSearch() {
      clearTimeout(this.searchTimer);
      const scr = this.cur(), q = normQ(this.query);
      if (!this.remoteSearch(scr) || q.length < SEARCH_MIN || (scr.remote && scr.remote.q === q && !scr.remote.error)) return;
      this.searchTimer = setTimeout(() => this.runSearch(q), SEARCH_WAIT);
    }

    async runSearch(q) {
      const scr = this.cur(), src = this.state.active, viewId = this.viewId;
      const stale = () => normQ(this.query) !== q || this.state.active !== src || this.viewId !== viewId || this.stack.length !== 1;
      if (stale() || !this.remoteSearch(scr)) return;
      this.setScreen({ remote: { q, loading: true } });
      const r = await C.call('search', { query: q, kind: scr.view.kind, parent: scr.view.id });
      if (stale()) return;
      if (!r.ok) {
        this.setScreen({ remote: { q, error: errText(r) } });
        return r.code === 'auth' ? null : this.toast(T('Поиск в источнике не удался: {e}', { e: errText(r) }), true);
      }
      this.setScreen({ remote: { q, items: r.items }, sel: 0 });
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
      const r = await this.api('detail', { id });
      if (!r.ok) return null;
      this.setState({ details: Object.assign({}, this.state.details, { [id]: r.item }) });
      return r.item;
    }

    // Карточка по id: {source, id}. Источник не переключается (только если текущий ещё не открыт: вход, ошибка).
    async openItem(d) {
      if (!d || !this.srcById(d.source)) return;
      const n = this.openSeq = (this.openSeq || 0) + 1, wait = ms => new Promise(r => setTimeout(r, ms));
      this.closeNext();
      if (this.state.phase === 'settings') this.closeSettings();
      if (this.state.picker || this.state.unavail || this.state.filt) this.setState({ picker: null, unavail: null, filt: null });
      if (this.state.active !== d.source) {
        if (this.state.phase === 'lib' && !this.state.loadErr) this.foreign.set(d.id, d.source);
        else await this.switchSource(d.source);
      }
      for (let i = 0; i < 100 && (this.state.busy || !this.cur()) && this.state.phase === 'lib' && !this.state.loadErr; i++) await wait(150);
      if (this.openSeq !== n || this.state.phase !== 'lib') return;   // нужен вход: его экран уже показан
      const it = await this.fetchDetail(d.id, true);
      if (this.openSeq !== n) return;
      if (!it) return this.toast(T('Не удалось открыть найденное. Попробуйте ещё раз.'), true);
      if (this.query) this.setQuery('');
      this.open(it);
    }

    // Голосовой поиск: Фильмотека открывается с запросом в строке поиска (как «Музыка»)
    async voiceSearch(d) {
      if (!d || !d.q) return;
      const n = this.openSeq = (this.openSeq || 0) + 1, wait = ms => new Promise(r => setTimeout(r, ms));
      this.closeNext();
      if (this.state.phase === 'settings') this.closeSettings();
      if (this.state.picker || this.state.unavail || this.state.filt || this.state.sheet || this.state.info) this.setState({ picker: null, unavail: null, filt: null, sheet: null, panel: null, info: null });
      for (let i = 0; i < 100 && (this.state.busy || !this.cur()) && this.state.phase === 'lib' && !this.state.loadErr; i++) await wait(150);
      if (this.openSeq !== n || this.state.phase !== 'lib') return;
      if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
      const found = this.searchAll(d.q, !!d.play);
      if (d.play) await found;
    }

    // «Включи …» голосом: запускается фильм с этим названием (точное совпадение, иначе первое по названию). Совпадения
    // только по актёру или описанию не запускаются — остаётся список. Само играет только из медиатек; найденное лишь
    // в сети (источник с вариантами потока) предлагается: offer — открыть его меню. true — было что открыть.
    async playFound(q, seq, offer) {
      if (seq !== this.allSeq || this.state.sheet || this.query !== q) return false;   // человек уже занят другим
      const scr = this.cur(), want = low(q).trim();
      const named = this.visible(scr, q).filter(v => !v.rank && v.it.type !== 'BoxSet').map(v => v.it);
      const online = x => !!this.capsOf(x).streamOptions;
      const best = list => list.find(x => low(x.name) === want) || list[0];
      const it = best(named.filter(x => !online(x))) || (offer ? best(named) : null);
      if (!it) return false;
      this.open(it);
      if (online(it)) this.toast(T('В медиатеке нет — нашлось в сети: «{t}»', { t: it.name }));
      else if (it.type === 'Series') this.playSeries(it); else this.play(it.id, false);
      return true;
    }

    // Сериал: следующая непросмотренная серия, нет такой — первая
    async playSeries(it) {
      const r = await this.api('seasons', { seriesId: it.id });
      if (!r.ok) return this.toast(errText(r), true);
      let ep = r.nextUp;
      if (!ep && r.seasons.length) {
        const e = await this.api('episodes', { seriesId: it.id, seasonId: r.seasons[0].id });
        ep = e.ok ? e.episodes[0] : null;
      }
      if (ep && this.state.sheet && this.state.sheet.it.id === it.id) this.play(ep.id, false);
    }

    // «Все медиатеки» (голосовой поиск): фильмы, сериалы и коллекции текущего источника одним списком (справа —
    // откуда), затем найденное в других источниках (команда searchAll, cinema/sources.py). Выбор фильма из другого
    // источника — подтверждение в окне источников. Поиск с клавиатуры по-прежнему ищет в открытой медиатеке.
    async searchAll(q, play) {
      const views = this.state.views || [], seq = this.allSeq = (this.allSeq || 0) + 1;
      // куда вернуться по Back; повторный поиск из результатов место не меняет
      if (this.viewId !== '*') this.beforeAll = { viewId: this.viewId, stack: this.stack, query: this.query };
      this.viewId = '*';
      this.setStack([{ kind: 'view', view: { id: '*', name: T('Все медиатеки'), kind: 'all' }, q, items: [], sel: 0, loading: true }], { viewId: '*', query: q, zone: 'list' }, () => this.scheduleDetail());
      const lists = await Promise.all(views.map(v => (this.cache[v.id] ? Promise.resolve({ ok: true, items: this.cache[v.id] })
        : C.call('items', { kind: v.kind, parent: v.id }).then(r => { if (r.ok) this.cache[v.id] = r.items; return r; }))));
      if (seq !== this.allSeq) return;
      const seen = new Set(), items = [];
      lists.forEach((r, i) => (r && r.ok ? r.items : []).forEach(it => { if (!seen.has(it.id)) { seen.add(it.id); items.push(Object.assign({}, it, { _where: views[i].name })); } }));
      // источник ищет у себя (CAPS search): каталог в сети не загружен целиком — ответ добавляется к спискам
      if (this.srcCaps().search) {
        const r = await C.call('search', { query: q });
        if (seq !== this.allSeq) return;
        if (r && r.ok) (r.items || []).forEach(it => { if (!seen.has(it.id)) { seen.add(it.id); items.push(Object.assign({}, it, { _where: T('поиск в источнике') })); } });
      }
      this.setScreen({ items, loading: false, sel: 0 });
      if (play && await this.playFound(q, seq)) return;
      const other = await C.call('searchAll', { query: q, except: this.state.active });
      if (seq !== this.allSeq) return;
      const more = [];
      ((other && other.ok && other.groups) || []).forEach(g => (g.items || []).forEach(it => {
        if (seen.has(it.id)) return;
        seen.add(it.id);
        more.push(Object.assign(this.adopt(it, g.source), { _where: g.name, _src: g.source }));
      }));
      if (more.length && this.cur()) this.setScreen({ items: this.cur().items.concat(more) });
      if (play && this.query === q) await this.playFound(q, seq, true);
    }

    // Back из результатов «Все медиатеки»: туда, где были до поиска, с тем же выделенным пунктом
    leaveAll() {
      const was = this.beforeAll;
      this.beforeAll = null;
      this.allSeq = (this.allSeq || 0) + 1;      // поиск, который ещё идёт, больше не нужен
      this.viewId = was.viewId;
      this.setStack(was.stack, { viewId: was.viewId, query: was.query, zone: 'list' }, () => this.scheduleDetail());
      // список не успел загрузиться до начала поиска (Фильмотеку открыли голосом)
      if (was.stack.length === 1 && was.stack[0].loading && was.viewId !== FAV) this.openView(was.viewId);
    }

    // «Ничего не найдено» и пустые списки: значок по центру, заголовок, пояснение и кнопка — как в «Музыке»
    renderNone(scr) {
      const s = this.state, q = normQ(s.query);
      const remoteErr = s.query && scr.remote && scr.remote.error && scr.remote.q === q ? scr.remote.error : '';
      if (this.searching(scr)) return html`<div class="empty">${T('Ищем «{q}»…', { q })}</div>`;
      const filtered = this.filtered(scr) && scr.items.length;
      const note = filtered ? T('Включён фильтр: сбросить его можно кнопкой «Сортировка и фильтр» вверху.') : '';
      const block = (d, title, lines, again) => html`<div class="none">${svg(d, 72)}<b role="status">${title}</b>
        <span>${lines.filter(Boolean).map((l, i) => html`${i ? html`<br/>` : null}${l}`)}</span>
        ${again ? html`<div class="nbtns"><button class=${'btn' + (this.state.zone === 'list' ? ' f' : '')} onClick=${() => this.editQuery()}>${I.search(20)}${T('Изменить запрос')}</button></div>` : null}</div>`;
      if (remoteErr) return block('M12 8v5M12 16.500v.01M10.300 3.900L2.400 18a2 2 0 0 0 1.700 3h15.800a2 2 0 0 0 1.700-3L13.700 3.900a2 2 0 0 0-3.400 0z', T('Поиск в источнике не удался'), [remoteErr], true);
      if (s.query) return block('M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4M8.500 8.500l5 5M13.500 8.500l-5 5', T('Ничего не найдено'), [T('По запросу «{q}» ничего нет.', { q: s.query }), T('Проверьте запрос или попробуйте короче.'), note], true);
      return block('M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z', scr.items.length ? T('Нет подходящих элементов') : T('Здесь пока пусто'), [note], false);
    }
    editQuery() { this.setState({ zone: 'top', topIdx: this.searchIdx() }, () => this.focusInput()); }

    full(it) { return it ? Object.assign({}, it, this.state.details[it.id] || {}) : null; }

    // ---------- открыть элемент (OK) ----------
    open(it) {
      if (!it) return;
      if (it.type === 'BoxSet') return this.openCollection(it);
      this.storageItem(it);
      if (it.type === 'Series') {
        this.setState({ sheet: { kind: 'item', it }, panel: null, opt: 0, zone: 'sheet' });
        this.api('seasons', { seriesId: it.id }).then(r => {
          if (r.ok && this.state.sheet && this.state.sheet.it === it) this.setState({ sheet: { kind: 'item', it, nextUp: r.nextUp || null, nuLoaded: true } });
        });
        return;
      }
      this.fetchDetail(it.id);
      this.setStreams(null, { sheet: { kind: 'item', it }, panel: null, opt: 0, zone: 'sheet' });
      if (this.capsOf(it).streamOptions) this.loadStreams(it.id, {});
    }

    // ---------- «Воспроизведение»: варианты потока от источника (CAPS streamOptions) ----------
    // Источник отдаёт группы (например, поток, озвучка, качество) с выбранным вариантом. Следующие группы могут зависеть
    // от предыдущих, поэтому после каждого изменения варианты запрашиваются заново с текущим выбором.
    // Как this.stack: this.streams меняется сразу (быстрые нажатия ← → видят предыдущее), отрисовка — через setState.
    setStreams(st, extra) { this.streams = st; this.setState(Object.assign({ streams: st }, extra || {})); }

    streamChoice(st) {
      const out = {};
      ((st || this.streams || {}).groups || []).forEach(g => { out[g.id] = g.value; });
      return out;
    }

    async loadStreams(id, choice) {
      const seq = this.streamSeq = (this.streamSeq || 0) + 1;
      const was = this.streams && this.streams.id === id ? this.streams : null;
      this.setStreams(Object.assign({ id, groups: [], message: '', f: -1 }, was, { loading: true, error: null }));
      const r = await this.api('streamOptions', { id, choice });
      const now = this.streams;
      if (seq !== this.streamSeq || !now || now.id !== id || !this.state.sheet) return;
      const groups = r.ok ? r.groups : now.groups;
      this.setStreams(Object.assign({}, now, { groups, message: r.ok ? r.message : '', error: r.ok ? null : errText(r), loading: false,
        f: now.f >= 0 && groups.length ? Math.min(now.f, groups.length - 1) : -1 }));
    }

    turnStream(gi, d) {
      const st = this.streams, g = st && st.groups[gi];
      if (!g || g.options.length < 2) return;
      const i = Math.max(0, g.options.findIndex(o => o.id === g.value));
      const value = g.options[(i + d + g.options.length) % g.options.length].id;
      const groups = st.groups.map((x, k) => (k === gi ? Object.assign({}, x, { value }) : x));
      this.setStreams(Object.assign({}, st, { groups }));
      this.loadStreams(st.id, this.streamChoice({ groups }));
    }

    streamSummary() {
      const st = this.streams;
      if (!st || (st.loading && !st.groups.length)) return '…';
      if (st.error) return st.error;
      if (!st.groups.length) return st.message || T('вариантов нет');
      return st.groups.map(g => (g.options.find(o => o.id === g.value) || {}).label).filter(Boolean).join(' · ');
    }

    onStreamsKey(e) {
      const k = e.key, st = this.streams, n = st.groups.length;
      if (k === 'ArrowUp') this.setStreams(Object.assign({}, st, { f: Math.max(0, st.f - 1) }));
      else if (k === 'ArrowDown') this.setStreams(Object.assign({}, st, { f: st.f + 1 < n ? st.f + 1 : -1 }));
      else if (k === 'ArrowLeft' || k === 'ArrowRight') this.turnStream(st.f, k === 'ArrowLeft' ? -1 : 1);
      else if (k === 'Enter' || k === ' ') { const it = this.state.sheet.it; this.play(it.id, false); }
      else if (isBack(e)) this.setStreams(Object.assign({}, st, { f: -1 }), { panel: null });
    }

    // ---------- медиатеки из «Хранилищ»: копирование в основную медиатеку сервера ----------
    curView() { return (this.state.views || []).find(v => v.id === this.viewId) || null; }
    storageItem(it) {
      const v = this.curView();
      if (!v || !v.storage || !it || this.foreign.has(it.id) || !['Movie', 'Series'].includes(it.type)) return;
      C.call('storageItem', { id: it.id }).then(r => {
        if (r && r.ok && r.storage) this.setState(s => ({ stItem: Object.assign({}, s.stItem, { [it.id]: r }) }));
      });
    }
    copyOpts(it) {
      const info = (this.state.stItem || {})[it.id], job = this.state.copy;
      if (!info) return [];
      if (job && job.state === 'running') {
        if (job.item === it.id) return [{ id: 'copyCancel', icon: I.x, label: T('Отменить копирование'), sub: this.copyText(job) }];
        return [{ id: 'copyBusy', icon: I.down, label: T('Скопировать на сервер'), sub: T('идёт другое копирование') }];
      }
      if (info.dup) return [{ id: 'copyDup', icon: I.check, label: T('Уже есть на сервере'), sub: (info.dup.library ? info.dup.library + ': ' : '') + info.dup.name }];
      return [{ id: 'copy', icon: I.down, label: T('Скопировать на сервер'), sub: T('в медиатеку «{x}»', { x: info.targetName || (it.type === 'Series' ? T('Сериалы') : T('Фильмы')) }) }];
    }
    copyText(j) {
      const pct = j.total ? Math.min(99, Math.floor(100 * (j.done || 0) / j.total)) : 0;
      return j.total ? T('{p} % · {a} из {b}', { p: pct, a: gb(j.done || 0) || '0 ' + T('ГБ'), b: gb(j.total) }) : T('считаю размер…');
    }
    async startCopy(it) {
      const r = await C.call('storageCopy', { id: it.id });
      if (!r.ok) return this.toast(r.code === 'dup' ? T('Уже есть на сервере') : errText(r), true);
      this.toast(T('Копирование началось: «{x}»', { x: it.name }));
      this.closeSheet();
      this.watchCopy();
    }
    // Ход копирования — раз в 2 с, пока идёт; в конце медиатека сервера сканируется сразу.
    watchCopy() {
      if (this.copyTimer) return;
      const step = async () => {
        const r = await C.call('storageState');
        const j = r && r.ok ? r.copy : null;
        if (r && r.ok && r.libs) this.setState(s => ({ views: (s.views || []).map(v => (v.storage && r.libs[v.id] ? Object.assign({}, v, { storage: Object.assign({}, v.storage, r.libs[v.id]) }) : v)) }));
        if (!j || j.state !== 'running') {
          clearInterval(this.copyTimer); this.copyTimer = null;
          const was = this.state.copy;
          this.setState({ copy: j && j.state === 'running' ? j : null, stItem: {} });
          if (was && j && j.id === was.id) {
            if (j.state === 'done') { this.toast(j.conflicts && j.kind !== 'resolve' ? T('«{x}»: на сервере уже есть другие файлы с такими именами ({n}). Решите в лаунчере: Настройки → Состояние → «Требует внимания».', { x: j.title, n: j.conflicts }) : T('Скопировано на сервер: «{x}»', { x: j.title }), !!(j.conflicts && j.kind !== 'resolve')); if (j.target) C.call('storageRefresh', { target: j.target }); }
            else if (j.state === 'cancelled') this.toast(T('Копирование отменено'));
            else if (j.state === 'error') this.toast(j.message || T('Копирование не удалось'), true);
          }
          return;
        }
        this.setState({ copy: j });
      };
      this.copyTimer = setInterval(step, 2000);
      step();
    }

    sheetOpts() {
      const sh = this.state.sheet;
      if (!sh) return [];
      const caps = sh.kind === 'item' ? this.capsOf(sh.it) : this.srcCaps();
      if (sh.kind === 'account' && sh.confirm) {
        return [{ id: 'close', icon: I.x, label: T('Отмена'), sub: T('остаться в профиле') },
          { id: 'logoutYes', icon: I.logout, label: T('Выйти'), sub: T('выйти из {x} на этом ТВ?', { x: (this.activeSrc() || {}).typeTitle || 'Jellyfin' }) }];
      }
      if (sh.kind === 'account') {
        const o = [{ id: 'close', icon: I.x, label: T('Отмена'), sub: '' }];
        o.push({ id: 'refresh', icon: I.restart, label: T('Обновить медиатеку'), sub: T('загрузить списки заново') });
        if (caps.logout && (this.state.account || {}).loggedIn) o.push({ id: 'logout', icon: I.logout, label: T('Выход из профиля'), sub: T('из {x} на этом ТВ', { x: (this.activeSrc() || {}).typeTitle || 'Jellyfin' }) });
        return o;
      }
      const it = this.full(sh.it);
      const o = [];
      if (it.type === 'Series') {
        const nu = sh.nextUp;
        o.push({ id: 'playNext', icon: I.play, label: nu ? T('Смотреть') : T('Сезоны и серии'), sub: nu ? T('S{s} E{e} · {n}', { s: nu.season, e: nu.episode, n: nu.name }) : (sh.nuLoaded ? T('всё просмотрено') : '…') });
        if (nu) o.push({ id: 'seasons', icon: I.list, label: T('Сезоны и серии'), sub: it.children ? plural(it.children, 'сезон') : '' });
        o.push({ id: 'autoplay', icon: I.next, label: T('Автозапуск'), sub: this.autoplay() ? T('вкл.') : T('выкл.') });
        o.push({ id: 'cast', icon: I.people, label: T('Создатели'), sub: T('в ролях и создатели'), toggle: true });
        return o.concat(this.copyOpts(it));
      }
      const hasProg = it.progress > 0 && it.positionTicks > 0;
      o.push({ id: 'play', icon: I.play, label: hasProg ? T('Продолжить') : T('Смотреть'), sub: hasProg ? T('с {t}', { t: hms(it.positionTicks / TICKS) }) : T('с начала') });
      if (hasProg) o.push({ id: 'restart', icon: I.restart, label: T('С начала'), sub: '0:00:00' });
      if (caps.streamOptions) o.push({ id: 'streams', icon: I.tune, label: T('Воспроизведение'), sub: this.streamSummary(), toggle: true });
      o.push({ id: 'cast', icon: I.people, label: T('Создатели'), sub: T('в ролях и создатели'), toggle: true });
      const m = it.media;
      if (caps.fileInfo) o.push({ id: 'file', icon: I.file, label: T('О файле'), sub: m ? [m.video.split(' · ').slice(0, 2).join(' '), gb(m.size)].filter(Boolean).join(' · ') : '…', toggle: true });
      return o.concat(this.copyOpts(it));
    }

    async sheetAct(id) {
      const sh = this.state.sheet;
      if (id === 'close') return this.closeSheet();
      if (id === 'refresh') return this.refreshLibrary();
      if (id === 'sources') { this.closeSheet(); return this.openSettings(); }
      if (id === 'logout') return this.setState({ sheet: { kind: 'account', confirm: true }, opt: 0 });   // сначала подтверждение
      if (id === 'logoutYes') {
        const r = await C.call('logout');
        this.cache = {};
        this.setState({ sheet: null, zone: 'list' });
        return this.toLogin(null, r.account);
      }
      if (id === 'cast' || id === 'file') return this.setState({ panel: this.state.panel === id ? null : id });
      if (id === 'streams') {   // панель открывается с фокусом на первой группе: ← → меняют вариант, OK — смотреть
        const st = this.streams;
        if (this.state.panel === 'streams') return this.setStreams(st && Object.assign({}, st, { f: -1 }), { panel: null });
        return this.setStreams(st && Object.assign({}, st, { f: st.groups.length ? 0 : -1 }), { panel: 'streams' });
      }
      if (id === 'autoplay') { store.set('autoplay', this.autoplay() ? '0' : '1'); return this.setState({}); }
      if (id === 'seasons') return this.openSeries(sh.it);
      if (id === 'playNext') {
        if (sh.nextUp) return this.play(sh.nextUp.id, false);
        return this.openSeries(sh.it);
      }
      if (id === 'play' || id === 'restart') return this.play(sh.it.id, id === 'restart');
      if (id === 'copy') return this.startCopy(sh.it);
      if (id === 'copyCancel') { await C.call('storageCancel'); return this.toast(T('Копирование останавливается…')); }
      if (id === 'copyDup') return this.toast(T('Этот фильм уже есть в медиатеке сервера — копировать не нужно.'));
      if (id === 'copyBusy') return this.toast(T('Дождитесь окончания копирования'));
    }

    async play(id, fromStart) {
      if (C.boot.mpv === false) return this.toast(T(ERR.no_mpv), true);
      this.playing = id;
      if ((this.activeSrc() || {}).type === 'youtube') this.toast(T('Открываю видео…'));   // адрес видео запрашивается несколько секунд
      const st = this.streams;
      const option = st && st.id === id && st.groups.length ? this.streamChoice(st) : undefined;
      const r = await this.api('play', { id, fromStart, option });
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
      const src = this.state.active;
      try { r = await C.call('pulse'); } finally { this.pulsing = false; }
      if (src !== this.state.active) return;     // источник сменили, пока шёл запрос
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
      if (ids.length !== Object.keys(old).length || ids.some(id => !(id in old))) { this.cache = {}; this.setState({ details: {} }); return this.reloadViews(old); }   // медиатеку добавили или убрали
      const changed = ids.filter(id => r.fp[id] !== old[id]);
      // детали несут свои poster/backdrop и перекрывают свежий список (см. full()), поэтому при любых изменениях их сбрасываем
      if (changed.length) this.setState({ details: {} });
      for (const id of changed) delete this.cache[id];
      if (changed.includes(this.viewId)) this.refreshView(this.viewId);
    }

    // Состав медиатек изменился, пока Фильмотека открыта: список обновляется на месте, без экрана загрузки и без возврата
    // в начало. Экран загрузки появится, только если открытую медиатеку убрали и нужно показать другую.
    async reloadViews(old) {
      const src = this.state.active, now = this.fp || {};
      const r = await C.call('views');
      if (src !== this.state.active) return;
      if (!r.ok) { this.fp = old; return; }      // не вышло — следующая проверка увидит то же изменение
      this.setState({ views: r.views, account: Object.assign({}, this.state.account, r.account), loadErr: null });
      if (this.viewId === FAV || this.viewId === '*') return;
      if (r.views.some(v => v.id === this.viewId)) { if (now[this.viewId] !== old[this.viewId]) this.refreshView(this.viewId); }
      else if (r.views.length) this.openView(r.views[0].id, r.views);
      else { this.viewId = null; this.setStack([]); }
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
      if (this.viewId === FAV || this.viewId === '*') return;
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
      const next = Object.assign({}, base, this.keepSel(base, { items: r.items, loading: false, error: null }, base.sel));
      this.setStack([next].concat(this.stack.slice(1)), null, () => this.scheduleDetail());
      this.toast(T('Медиатека «{n}» обновлена', { n: v.name }));
    }

    async onPlayback(d) {
      this.pulse('player');
      if (d.failed) this.toast(T('Не удалось воспроизвести.') + (d.error ? ' ' + d.error : ''), true);
      // свежий прогресс с сервера: строка списка, карточка и «Продолжить»
      const fresh = await this.fetchDetail(d.id, true);
      if (!fresh) return;
      if (d.ended && !d.failed && fresh.type === 'Episode' && fresh.seriesId) this.offerNext(fresh);
      const upd = list => list.map(x => (x.id === fresh.id ? Object.assign({}, x, { played: fresh.played, progress: fresh.progress, positionTicks: fresh.positionTicks }) : x));
      Object.keys(this.cache).forEach(k => { this.cache[k] = upd(this.cache[k]); });
      this.setStack(this.stack.map(s => Object.assign({}, s, this.keepSel(s, { items: upd(s.items) }, s.sel))));
      if (fresh.type === 'Episode' && fresh.seriesId) {
        const r = await this.api('seasons', { seriesId: fresh.seriesId });
        if (r.ok) {
          const st2 = this.stack.map(s => (s.kind === 'series' && s.parent.id === fresh.seriesId ? Object.assign({}, s, { nextUp: r.nextUp, seasons: r.seasons }) : s));
          this.setStack(st2);
        }
        const sr = await this.api('detail', { id: fresh.seriesId });
        if (sr.ok) {
          const u2 = list => list.map(x => (x.id === sr.item.id ? Object.assign({}, x, { played: sr.item.played, unplayed: sr.item.unplayed }) : x));
          Object.keys(this.cache).forEach(k => { this.cache[k] = u2(this.cache[k]); });
          this.setStack(this.stack.map(s => Object.assign({}, s, this.keepSel(s, { items: u2(s.items) }, s.sel))));
        }
      }
    }

    closeSheet() { this.setStreams(null, { sheet: null, zone: 'list' }); }

    // ================= следующая серия =================
    // Серия досмотрена до конца (не выход из плеера): предложение с отсчётом. Автозапуск выключен или пользователь
    // ушёл из Фильмотеки — то же предложение без отсчёта: само ничего не запустится.
    autoplay() { return store.get('autoplay') !== '0'; }

    async offerNext(ep) {
      const src = this.state.active;
      const r = await this.api('nextEpisode', { id: ep.id, seriesId: ep.seriesId });
      const s = this.state;
      if (!r.ok || !r.item || s.active !== src || s.phase !== 'lib') return;
      if (this.playing !== ep.id || s.sheet || s.picker || s.filt || s.unavail) return;    // пользователь уже занят другим
      this.closeNext();
      this.setState({ next: { item: r.item, left: this.autoplay() ? NEXT_SEC : null, f: 0 } });
      if (this.autoplay()) this.nextTimer = setInterval(() => this.tickNext(), 1000);
    }

    tickNext() {
      const n = this.state.next;
      if (!n || n.left === null) return clearInterval(this.nextTimer);
      if (n.left > 1) return this.setState({ next: Object.assign({}, n, { left: n.left - 1 }) });
      if (!this.winActive) return this.holdNext();
      this.playNext();
    }

    holdNext() {
      clearInterval(this.nextTimer);
      if (this.state.next) this.setState({ next: Object.assign({}, this.state.next, { left: null }) });
    }

    closeNext() {
      clearInterval(this.nextTimer);
      if (this.state.next) this.setState({ next: null });
    }

    playNext() {
      const n = this.state.next;
      if (!n) return;
      this.closeNext();
      const scr = this.cur(), it = n.item;
      if (scr && scr.kind === 'series' && scr.parent.id === it.seriesId) {      // выбранной в списке становится эта серия
        const i = this.visible(scr).findIndex(x => x.it.id === it.id);
        if (i >= 0) this.setScreen({ sel: i });
        else if (it.seasonId && it.seasonId !== scr.season) this.loadSeason(it.seasonId, it.id);
      }
      this.play(it.id, false);
    }

    onNextKey(e) {
      const k = e.key;
      if (!['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter', ' '].includes(k) && !isBack(e)) return;
      e.preventDefault();
      const n = this.state.next;
      if (isBack(e)) this.closeNext();
      else if (k === 'Enter' || k === ' ') { if (n.f === 0) this.playNext(); else this.closeNext(); }
      else this.setState({ next: Object.assign({}, n, { f: k === 'ArrowDown' || k === 'ArrowRight' ? 1 : 0 }) });
    }

    renderNext() {
      const n = this.state.next;
      if (!n) return null;
      const it = n.item;
      return html`<div class="dscrim"></div>
        <div class="dlg" role="alertdialog" aria-label=${T('Следующая серия')}>
          <div class="cap">${T('Следующая серия')}</div>
          <h2>${it.name}</h2>
          <p>${[it.seriesName, it.season != null && it.episode != null ? T('Сезон {s} · Серия {e}', { s: it.season, e: it.episode }) : '', dur(it.minutes)].filter(Boolean).join(' · ')}</p>
          ${n.left !== null ? html`<p>${T('Начнётся через {n} с', { n: n.left })}</p>` : null}
          <div class="dbtns">
            <button class=${'btn wide' + (n.f === 0 ? ' f' : '')} onClick=${() => this.playNext()}>${I.play(20)}${n.left !== null ? T('Смотреть сейчас') : T('Смотреть')}</button>
            <button class=${'btn wide' + (n.f === 1 ? ' f' : '')} onClick=${() => this.closeNext()}>${T('Отмена')}</button>
          </div>
        </div>`;
    }

    // ---------- шапка ----------
    topItems() {
      const scr = this.cur();
      const items = [];
      if (this.state.sources.length > 0) items.push({ id: 'source' });
      const fav = scr && scr.kind === 'view' && (this.state.favs.length || this.viewId === FAV);
      if (scr && scr.kind === 'view' && (this.state.views.length > 1 || fav)) this.state.views.forEach(v => items.push({ id: 'view', v }));
      if (fav) items.push({ id: 'view', v: { id: FAV, name: T('Избранное') } });
      if (scr && scr.kind === 'series') (scr.seasons || []).forEach(se => items.push({ id: 'season', se }));
      items.push({ id: 'search' });
      if (C.boot.voice) items.push({ id: 'mic' });
      if (scr && scr.kind === 'view') items.push({ id: 'sort' });
      items.push({ id: 'user' });
      return items;
    }

    searchIdx() { return Math.max(0, this.topItems().findIndex(t => t.id === 'search')); }

    topAct(item) {
      if (item.id === 'source') return this.openPicker();
      if (item.id === 'search') return this.focusInput();
      if (item.id === 'mic') return C.call('voice');
      if (item.id === 'sort') return this.setState({ filt: { f: 0 } });
      if (item.id === 'view') { this.setState({ zone: 'list' }); return item.v.id === FAV ? this.openFavorites() : this.openView(item.v.id); }
      if (item.id === 'season') { this.setState({ zone: 'list' }); return this.loadSeason(item.se.id); }
      if (item.id === 'user') return this.setState({ sheet: { kind: 'account' }, opt: 0, zone: 'sheet', panel: null });
    }

    goBack() {
      const s = this.state;
      if (this.viewId === '*' && this.stack.length === 1 && this.beforeAll && this.beforeAll.stack.length) return this.leaveAll();
      if (this.query) return this.setQuery('', null, () => this.setScreen({ sel: 0 }));
      if (this.stack.length > 1) {
        const stack = this.stack.slice(0, -1), extra = { zone: 'list' };
        // вернулись из сериала или коллекции в результаты поиска: запрос тот же, а не все подряд
        if (this.viewId === '*' && stack.length === 1) extra.query = stack[0].q || '';
        return this.setStack(stack, extra, () => this.scheduleDetail());
      }
      C.call('home');
    }

    // ================= источники =================
    activeSrc() { return this.state.sources.find(x => x.id === this.state.active) || null; }
    srcById(id) { return this.state.sources.find(x => x.id === id) || null; }
    setStatus(id, st) { this.setState({ status: Object.assign({}, this.state.status, { [id]: st }) }); }

    applySummary(r) {
      if (!r || !r.sources) return;
      C.source = r.active;
      this.setState({ sources: r.sources, active: r.active, startup: r.startup || 'last' });
    }

    async refreshSources() {
      const r = await C.call('sources');
      if (r.ok) this.applySummary(r);
      return r;
    }

    async ensureTypes() {
      if (this.state.types) return this.state.types;
      const r = await C.call('sourceTypes');
      const types = r.ok ? r.types : [];
      this.setState({ types, typeErrors: r.errors || [] });
      return types;
    }

    async checkSource(id) {
      this.setStatus(id, { state: 'checking' });
      const r = await C.call('sourceTest', { id });
      this.setStatus(id, r.ok ? { state: r.state, detail: r.detail }
        : { state: r.code === 'missing_module' ? 'missing' : 'offline', detail: errText(r) });
    }

    checkAll() { this.state.sources.forEach(x => this.checkSource(x.id)); }

    // Вход в источник: всё, что относится к прежнему, сбрасывается.
    enterSource(src) {
      src = src || this.activeSrc();
      this.closeNext();
      this.cache = {};
      this.stack = [];
      this.query = '';
      this.viewId = null;
      this.dirtyActive = false;
      const acc = (src && src.account) || {};
      const base = { account: acc, stack: [], views: [], details: {}, sheet: null, panel: null, zone: 'list', query: '',
        picker: null, page: null, unavail: null, filt: null, loadErr: null, busy: false,
        server: (src && src.fields && src.fields.server) || acc.server || '', serverName: acc.serverName || '',
        editServer: false, qc: { state: 'idle' }, lf: 0 };
      if (needsLogin(src) && !src.missing) this.setState(Object.assign(base, { phase: 'login' }), () => this.startLogin());
      else this.setState(Object.assign(base, { phase: 'lib' }), () => this.loadViews());
    }

    async switchSource(id) {
      if (this.state.phase === 'login') C.call('qcCancel');
      const r = await C.call('sourceSwitch', { id });
      if (!r.ok) return this.toast(errText(r), true);
      this.fp = null; this.pulseFails = 0; this.lastPulse = 0;   // проверка обновлений начинается заново для нового источника
      if (this.state.offline) this.setState({ offline: false });
      this.applySummary(r);
      this.enterSource(r.source);
    }

    // ---------- переключатель в шапке ----------
    openPicker() {
      const i = Math.max(0, this.state.sources.findIndex(x => x.id === this.state.active));
      this.setState({ picker: { f: i }, zone: 'top' });
      this.checkAll();
    }

    pickerItems() {
      return this.state.sources.map(src => ({ id: 'src', src })).concat([{ id: 'settings' }], C.boot.storage ? [{ id: 'storage' }] : []);
    }

    pickerAct(item) {
      if (item.id === 'src') {
        this.setState({ picker: null });
        if (item.src.id !== this.state.active) return this.switchSource(item.src.id);
        return;
      }
      this.setState({ picker: null });
      if (item.id === 'storage') return C.call('openStorages');   // мастер в лаунчере: облако, диск, папка
      return this.openSettings();
    }

    onPickerKey(e) {
      const k = e.key, items = this.pickerItems();
      const nav = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter', ' '];
      if (!nav.includes(k) && !isBack(e)) return;
      e.preventDefault();
      const f = Math.min(this.state.picker.f, items.length - 1);
      if (k === 'ArrowUp') this.setState({ picker: { f: Math.max(0, f - 1) } });
      else if (k === 'ArrowDown') this.setState({ picker: { f: Math.min(items.length - 1, f + 1) } });
      else if (k === 'Enter' || k === ' ') this.pickerAct(items[f]);
      else if (isBack(e) || k === 'ArrowLeft' || k === 'ArrowRight') this.setState({ picker: null });
    }

    // ---------- источник недоступен ----------
    unavailItems() {
      const other = this.state.sources.find(x => x.id !== this.state.active && !x.missing);
      const items = [{ id: 'retry' }];
      if (other) items.push({ id: 'other', src: other });
      items.push({ id: 'settings' });
      return items;
    }

    unavailAct(item) {
      if (item.id === 'retry') { this.setState({ unavail: null, loadErr: null }); return this.loadViews(); }
      this.setState({ unavail: null });
      if (item.id === 'other') return this.switchSource(item.src.id);
      return this.openSettings();
    }

    onUnavailKey(e) {
      const k = e.key, items = this.unavailItems();
      if (!['ArrowUp', 'ArrowDown', 'Enter', ' '].includes(k) && !isBack(e)) return;
      e.preventDefault();
      const f = Math.min(this.state.unavail.f, items.length - 1);
      if (k === 'ArrowUp') this.setState({ unavail: Object.assign({}, this.state.unavail, { f: Math.max(0, f - 1) }) });
      else if (k === 'ArrowDown') this.setState({ unavail: Object.assign({}, this.state.unavail, { f: Math.min(items.length - 1, f + 1) }) });
      else if (k === 'Enter' || k === ' ') this.unavailAct(items[f]);
      else if (isBack(e)) this.setState({ unavail: null });
    }

    // ================= настройки источников =================
    async openSettings(page) {
      const s = this.state;
      if (s.phase === 'login') C.call('qcCancel');
      this.returnPhase = s.phase === 'settings' ? this.returnPhase : s.phase;
      if (s.phase === 'login') this.dirtyActive = true;          // после настроек вход начнётся заново
      this.setState({ phase: 'settings', page: page || { kind: 'list', f: 1 }, picker: null, sheet: null, unavail: null, zone: 'list' });
      await this.refreshSources();
      this.checkAll();
      if (page && page.kind === 'types') this.ensureTypes();
    }

    closeSettings() {
      const src = this.activeSrc();
      if (this.dirtyActive || this.returnPhase !== 'lib' || !this.state.views.length) return this.enterSource(src);
      this.setState({ phase: 'lib', page: null, zone: 'list', account: (src && src.account) || this.state.account });
    }

    setPage(patch) { this.setState({ page: Object.assign({}, this.state.page, patch) }); }

    async openForm(type, src) {
      const types = await this.ensureTypes();
      const t = types.find(x => x.type === type);
      if (!t) return this.toast(T(ERR.missing_module), true);
      const values = { name: src ? src.name : '' };
      t.fields.forEach(f => { values[f.key] = src ? ((src.fields || {})[f.key] || '') : (f.default || ''); });
      this.formRefs = {};
      this.setState({ page: { kind: 'form', t, sourceId: src ? src.id : null, values, f: 1, test: null, back: src ? 'list' : 'types' } });
    }

    settingsCtrls() {
      const s = this.state, p = s.page || {};
      const c = [{ id: 'back', g: 0 }];
      if (p.kind === 'list') {
        s.sources.forEach((src, i) => {
          if (p.confirm === src.id) { c.push({ id: 'rmYes', src, g: i + 1 }, { id: 'rmNo', src, g: i + 1 }); return; }
          c.push({ id: 'use', src, g: i + 1 });
          if (!src.missing) c.push({ id: 'edit', src, g: i + 1 }, { id: 'check', src, g: i + 1 });
          if (s.sources.length > 1) c.push({ id: 'remove', src, g: i + 1 });
        });
        const g = s.sources.length + 1;
        c.push({ id: 'add', g }, { id: 'startup', g: g + 1 });
      } else if (p.kind === 'types') {
        (s.types || []).forEach(t => c.push({ id: 'type', t, g: 1 }));
      } else if (p.kind === 'form') {
        c.push({ id: 'in', key: 'name', g: 1 });
        p.t.fields.forEach((f, i) => c.push({ id: 'in', key: f.key, g: 2 + i }));
        const g = 2 + p.t.fields.length;
        c.push({ id: 'test', g }, { id: 'save', g });
      }
      return c;
    }

    async settingsAct(ctrl) {
      const s = this.state, p = s.page;
      if (ctrl.id === 'back') return this.settingsBack();
      if (ctrl.id === 'use') {
        if (ctrl.src.missing) return this.toast(T(ERR.missing_module), true);
        if (ctrl.src.id !== s.active) {
          const r = await C.call('sourceSwitch', { id: ctrl.src.id });
          if (!r.ok) return this.toast(errText(r), true);
          this.applySummary(r);
          this.dirtyActive = true;
        }
        return this.closeSettings();
      }
      if (ctrl.id === 'edit') return this.openForm(ctrl.src.type, ctrl.src);
      if (ctrl.id === 'check') return this.checkSource(ctrl.src.id);
      const focusOn = (id, src) => this.setPage({ f: Math.max(0, this.settingsCtrls().findIndex(c => c.id === id && c.src === src)) });
      if (ctrl.id === 'remove') return this.setState({ page: Object.assign({}, p, { confirm: ctrl.src.id }) }, () => focusOn('rmNo', ctrl.src));
      if (ctrl.id === 'rmNo') return this.setState({ page: Object.assign({}, p, { confirm: null }) }, () => focusOn('remove', ctrl.src));
      if (ctrl.id === 'rmYes') {
        const wasActive = ctrl.src.id === s.active;
        const r = await C.call('sourceRemove', { id: ctrl.src.id });
        if (!r.ok) return this.toast(errText(r), true);
        this.applySummary(r);
        if (wasActive) this.dirtyActive = true;
        return this.setPage({ confirm: null, f: 1 });
      }
      if (ctrl.id === 'add') { await this.ensureTypes(); return this.setState({ page: { kind: 'types', f: 1 } }); }
      if (ctrl.id === 'startup') {
        const opts = ['last'].concat(s.sources.map(x => x.id));
        const next = opts[(Math.max(0, opts.indexOf(s.startup)) + 1) % opts.length];
        const r = await C.call('sourceStartup', { value: next });
        if (r.ok) this.applySummary(r);
        return;
      }
      if (ctrl.id === 'type') return this.openForm(ctrl.t.type, null);
      if (ctrl.id === 'in') return this.focusField(ctrl.key);
      if (ctrl.id === 'test') return this.testForm();
      if (ctrl.id === 'save') return this.saveForm();
    }

    settingsBack() {
      const p = this.state.page;
      if (p.kind === 'list') {
        if (p.confirm) return this.setPage({ confirm: null });
        return this.closeSettings();
      }
      if (p.kind === 'types') return this.setState({ page: { kind: 'list', f: 1 } });
      if (p.kind === 'form') return p.back === 'types' ? this.setState({ page: { kind: 'types', f: 1 } }) : this.setState({ page: { kind: 'list', f: 1 } });
    }

    formFields() {
      const p = this.state.page, out = {};
      p.t.fields.forEach(f => { out[f.key] = (p.values[f.key] || '').trim(); });
      return out;
    }

    async testForm() {
      const p = this.state.page;
      this.setPage({ test: { state: 'checking' } });
      const r = await C.call('sourceTest', { type: p.t.type, fields: this.formFields() });
      if (this.state.page !== p && (!this.state.page || this.state.page.kind !== 'form')) return;
      this.setPage({ test: r.ok ? { state: r.state, detail: r.detail } : { state: 'error', text: errText(r) } });
    }

    async saveForm() {
      const p = this.state.page, s = this.state;
      const missing = p.t.fields.some(f => f.required && !(p.values[f.key] || '').trim());
      if (missing) return this.setPage({ test: { state: 'error', text: T(ERR.field_required) } });
      const args = { name: (p.values.name || '').trim(), fields: this.formFields() };
      let r;
      if (p.sourceId) r = await C.call('sourceUpdate', Object.assign({ id: p.sourceId }, args));
      else r = await C.call('sourceAdd', Object.assign({ type: p.t.type, activate: true }, args));
      if (!r.ok) return this.setPage({ test: { state: 'error', text: errText(r) } });
      this.applySummary(r);
      if (!p.sourceId) {                         // новый источник сразу становится текущим
        this.returnPhase = 'lib';
        return this.enterSource(r.source);
      }
      if (p.sourceId === s.active) this.dirtyActive = true;
      this.checkSource(p.sourceId);
      this.setState({ page: { kind: 'list', f: 1 } });
    }

    // Только через SlimInputGate: от простого focus() поле остаётся запертым (readonly) — ни клавиатуры, ни ввода
    focusField(key) { setTimeout(() => { const el = this.formRefs[key]; if (el) { if (window.SlimInputGate) window.SlimInputGate.activate(el); else el.focus(); } }, 30); }

    onSettingsKey(e, inInput) {
      const s = this.state, k = e.key;
      const ctrls = this.settingsCtrls();
      const f = Math.min(s.page.f || 0, ctrls.length - 1);
      const cur = ctrls[f];
      const jump = d => {
        if (d > 0) { const n = ctrls.findIndex(c => c.g > cur.g); if (n >= 0) this.setPage({ f: n }); }
        else {
          const prevG = ctrls.slice(0, f).reverse().find(c => c.g < cur.g);
          if (prevG) this.setPage({ f: ctrls.findIndex(c => c.g === prevG.g) });
        }
      };
      if (inInput) {
        if (k === 'Enter' || k === 'ArrowDown') { e.preventDefault(); document.activeElement.blur(); jump(1); }
        else if (k === 'ArrowUp') { e.preventDefault(); document.activeElement.blur(); jump(-1); }
        else if (isBack(e)) { e.preventDefault(); document.activeElement.blur(); }
        return;
      }
      const nav = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter', ' '];
      if (!nav.includes(k) && !isBack(e)) return;
      e.preventDefault();
      if (k === 'ArrowDown') jump(1);
      else if (k === 'ArrowUp') jump(-1);
      else if (k === 'ArrowLeft') { if (f > 0 && ctrls[f - 1].g === cur.g) this.setPage({ f: f - 1 }); }
      else if (k === 'ArrowRight') { if (f < ctrls.length - 1 && ctrls[f + 1].g === cur.g) this.setPage({ f: f + 1 }); }
      else if (k === 'Enter' || k === ' ') this.settingsAct(cur);
      else if (isBack(e)) this.settingsBack();
    }

    // ---------- отрисовка: источники ----------
    statusOf(src) {
      if (src.missing) return 'missing';
      const st = this.state.status[src.id];
      return st ? st.state : (src.id === this.state.active && this.state.loadErr ? 'offline' : '');
    }

    renderChip(focused) {
      const src = this.activeSrc();
      if (!src) return null;
      const st = this.statusOf(src);
      const warn = STATUS[st] && STATUS[st][1] === 'warn';
      const s = this.state;
      const items = s.picker ? this.pickerItems() : [];
      const pf = s.picker ? Math.min(s.picker.f, items.length - 1) : -1;
      return html`<span class="chipw">
        <button class=${'chip' + (focused || s.picker ? ' f' : '')} aria-haspopup="listbox" aria-expanded=${s.picker ? 'true' : 'false'}
            aria-label=${T('Источник: {n}. Сменить источник', { n: src.name })} onClick=${() => (s.picker ? this.setState({ picker: null }) : this.openPicker())}>
          <span class="ci">${srcIcon(src, 20)}<i class=${'sdot' + (warn ? ' warn' : '')}></i></span>
          <span class="ct"><b>${src.name}</b><small class=${warn ? 'warn' : ''}>${warn ? T(STATUS[st][0]) : src.typeTitle}</small></span>
          <span class="cv">${I.chev(18)}</span>
        </button>
        ${s.picker ? html`<div class="picker" role="listbox" aria-label=${T('Источники')}>
          <div class="cap" style="padding:4px 6px 10px">${T('Источники')}</div>
          ${items.map((it, i) => it.id === 'src' ? this.renderPickRow(it.src, i === pf)
            : html`<button class=${'prow2' + (i === pf ? ' f' : '')} onClick=${() => this.pickerAct(it)}>
                <span class="pi">${it.id === 'storage' ? I.plus(20) : I.gear(20)}</span>
                <span class="pt">${it.id === 'storage' ? T('Добавить хранилище') : T('Настройки источников')}</span></button>`)}
        </div>` : null}
      </span>`;
    }

    renderPickRow(src, f) {
      const st = this.statusOf(src);
      const warn = STATUS[st] && STATUS[st][1] === 'warn';
      const cur = src.id === this.state.active;
      const sub = [src.typeTitle, warn ? T(STATUS[st][0]) : ''].filter(Boolean).join(' · ');
      return html`<button class=${'prow2 src' + (cur ? ' cur' : '') + (f ? ' f' : '')} role="option" aria-selected=${cur ? 'true' : 'false'}
          onClick=${() => this.pickerAct({ id: 'src', src })}>
        <span class="pi">${srcIcon(src, 22)}<i class=${'sdot' + (warn ? ' warn' : '')}></i></span>
        <span class="pt"><b>${src.name}</b><small>${sub}</small></span>
        <span class=${'radio' + (cur ? ' on' : '')} aria-hidden="true"></span>
      </button>`;
    }

    renderUnavail() {
      const s = this.state;
      if (!s.unavail || s.phase !== 'lib') return null;
      const src = this.activeSrc() || {};
      const items = this.unavailItems();
      const f = Math.min(s.unavail.f, items.length - 1);
      const label = it => it.id === 'retry' ? T('Повторить попытку') : it.id === 'other' ? T('Перейти к источнику «{n}»', { n: it.src.name }) : T('Настройки источника');
      return html`<div class="dscrim"></div>
        <div class="dlg" role="alertdialog" aria-label=${T('Источник «{n}» недоступен', { n: src.name || '' })}>
          <span class="dico">${I.warn(30)}</span>
          <h2>${T('Источник «{n}» недоступен', { n: src.name || '' })}</h2>
          <p>${s.unavail.code === 'missing_module' ? T(ERR.missing_module) : T('Не удалось подключиться к источнику. Убедитесь, что сервер включён и доступен в вашей сети.')}</p>
          <div class="dbtns">${items.map((it, i) => html`<button class=${'btn wide' + (i === f ? ' f' : '')} onClick=${() => this.unavailAct(it)}>
            ${it.id === 'retry' ? I.restart(20) : null}${label(it)}</button>`)}</div>
        </div>`;
    }

    renderSettings() {
      const s = this.state, p = s.page || { kind: 'list' };
      const ctrls = this.settingsCtrls();
      const f = Math.min(p.f || 0, ctrls.length - 1);
      const isF = pred => { const c = ctrls[f]; return !!c && pred(c); };
      const title = p.kind === 'list' ? T('Источники') : p.kind === 'types' ? T('Добавить источник')
        : p.sourceId ? T('Настройка источника') : T('Новый источник: {t}', { t: p.t.title });
      let body = null;
      if (p.kind === 'list') body = this.renderSourceList(isF);
      else if (p.kind === 'types') body = this.renderTypes(isF);
      else if (p.kind === 'form') body = this.renderForm(isF);
      const hints = p.kind === 'form'
        ? html`<span><b>↑/↓</b> ${T('выбор')}</span><span><b>OK</b> ${T('ввод')}</span><span><b>Back</b> ${T('назад')}</span>`
        : html`<span><b>↑/↓</b> ${T('выбор')}</span><span><b>←/→</b> ${T('действие')}</span><span><b>OK</b> ${T('открыть')}</span><span><b>Back</b> ${T('назад')}</span>`;
      return html`<div class="set">
        <div class="sethead">
          <button class=${'xb' + (isF(c => c.id === 'back') ? ' f' : '')} aria-label=${T('Назад')} onClick=${() => this.settingsBack()}>${I.back(22)}</button>
          ${p.kind === 'form' ? html`<span class="mark">${srcIcon(p.t, 24)}</span>` : null}
          <span class="h1" style="font-size:28px">${title}</span>
        </div>
        <div class="setbody">${body}</div>
        <div class="foot">${hints}</div>
      </div>`;
    }

    renderSourceList(isF) {
      const s = this.state, p = s.page;
      const startupName = s.startup === 'last' ? T('Последний использованный') : ((this.srcById(s.startup) || {}).name || T('Последний использованный'));
      return html`
        <p class="lead">${T('Источники определяют, откуда Фильмотека получает каталог и видео. Переключить источник можно в верхней панели.')}</p>
        <div class="srows">${s.sources.map(src => {
          const st = this.statusOf(src);
          const lab = STATUS[st];
          if (p.confirm === src.id) {
            return html`<div class="srow2 confirm">
              <span class="sico warn">${I.warn(24)}</span>
              <span class="stx"><b>${T('Удалить источник «{n}»?', { n: src.name })}</b><small>${T('Настройки и вход этого источника будут удалены. Файлы на сервере не затрагиваются.')}</small></span>
              <button class=${'btn sm' + (isF(c => c.id === 'rmYes') ? ' f' : '')} onClick=${() => this.settingsAct({ id: 'rmYes', src })}>${T('Удалить')}</button>
              <button class=${'btn sm' + (isF(c => c.id === 'rmNo') ? ' f' : '')} onClick=${() => this.settingsAct({ id: 'rmNo', src })}>${T('Отмена')}</button>
            </div>`;
          }
          const fo = id => isF(c => c.id === id && c.src === src);
          return html`<div class=${'srow2' + (fo('use') ? ' f' : '')} onClick=${() => this.settingsAct({ id: 'use', src })}>
            <span class="sico">${srcIcon(src, 26)}</span>
            <span class="stx"><span style="display:flex;align-items:center;gap:10px;min-width:0"><b>${src.name}</b>${src.id === s.active ? html`<span class="tag">${T('Активен')}</span>` : null}</span>
              <small>${[src.typeTitle, src.address].filter(Boolean).join(' · ')}</small></span>
            ${lab ? html`<span class=${'tag ' + (lab[1] || 'muted')}>${T(lab[0])}</span>` : null}
            ${!src.missing ? html`<button class=${'btn sm' + (fo('edit') ? ' f' : '')} onClick=${e => { e.stopPropagation(); this.settingsAct({ id: 'edit', src }); }}>${T('Настроить')}</button>
              <button class=${'btn sm' + (fo('check') ? ' f' : '')} onClick=${e => { e.stopPropagation(); this.settingsAct({ id: 'check', src }); }}>${T('Проверить подключение')}</button>` : null}
            ${s.sources.length > 1 ? html`<button class=${'btn sm icon' + (fo('remove') ? ' f' : '')} aria-label=${T('Удалить')} title=${T('Удалить')} onClick=${e => { e.stopPropagation(); this.settingsAct({ id: 'remove', src }); }}>${I.x(18)}</button>` : null}
          </div>`;
        })}</div>
        <div style="display:flex;margin-top:14px">
          <button class=${'btn' + (isF(c => c.id === 'add') ? ' f' : '')} onClick=${() => this.settingsAct({ id: 'add' })}>${I.plus(20)}${T('Добавить источник')}</button>
        </div>
        <div class="srow3">
          <span class="stx"><b>${T('Источник при запуске')}</b><small>${T('Открывать последний использованный источник или всегда один и тот же')}</small></span>
          <button class=${'btn sel' + (isF(c => c.id === 'startup') ? ' f' : '')} onClick=${() => this.settingsAct({ id: 'startup' })}>${startupName}<span style="display:flex;margin-left:auto">${I.chev(18)}</span></button>
        </div>`;
    }

    renderTypes(isF) {
      const s = this.state;
      if (!s.types) return html`<div class="busy" style="position:static"><span class="spin"></span>${T('Загрузка…')}</div>`;
      return html`
        <p class="lead">${T('Выберите тип источника. Доступные типы определяются установленными модулями.')}</p>
        <div class="tcards">
          ${s.types.map(t => html`<button class=${'tcard2' + (isF(c => c.id === 'type' && c.t === t) ? ' f' : '')} onClick=${() => this.settingsAct({ id: 'type', t })}>
            <span style="display:flex;align-items:center;gap:14px"><span class="tico">${srcIcon(t, 32)}</span>
              <span class=${'tag ' + (t.builtin ? '' : 'mod')}>${t.builtin ? T('Встроенный') : T('Модуль')}</span></span>
            <b>${t.title}</b>
            <span class="td">${t.description}</span>
            <small>${t.requires}</small>
          </button>`)}
          <div class="tcard2 ext">
            <span class="tico muted">${I.puzzle(32)}</span>
            <b>${T('Расширения')}</b>
            <span class="td">${T('Дополнительные типы источников устанавливаются как модули. Поместите модуль в указанную папку и перезапустите Фильмотеку.')}</span>
            <code>~/.config/slimhub/providers/</code>
          </div>
        </div>
        ${s.typeErrors.length ? html`<div class="terr">${s.typeErrors.map(x => html`<div>${T('Модуль не загружен: {f} — {e}', { f: x.file.split('/').pop(), e: x.error })}</div>`)}</div>` : null}`;
    }

    renderForm(isF) {
      const p = this.state.page, t = p.t;
      const fields = [{ key: 'name', label: T('Название источника'), placeholder: T('Например: {n}', { n: t.type === 'jellyfin' ? T('Домашний сервер') : t.title }), required: false }].concat(t.fields);
      const set = (key, v) => this.setPage({ values: Object.assign({}, this.state.page.values, { [key]: v }), test: null });
      const tst = p.test;
      let msg = null;
      if (tst) {
        const ok = tst.state === 'online';
        const txt = tst.state === 'checking' ? T('Проверка подключения…')
          : tst.state === 'online' ? T('Подключение установлено.')
          : tst.state === 'login' ? (t.login === 'link' ? T('Сервер доступен. После сохранения выполните вход по коду.') : T('Сервер доступен. После сохранения выполните вход через Quick Connect.'))
          : tst.state === 'auth' ? T('Сервер доступен, но требуется повторный вход.')
          : tst.text || T('Что-то пошло не так.');
        msg = html`<div class=${'tmsg' + (ok || tst.state === 'login' ? ' ok' : tst.state === 'checking' ? '' : ' err')}>
          ${tst.state === 'checking' ? html`<span class="spin"></span>` : ok || tst.state === 'login' ? I.check(20) : I.warn(20)}
          <span>${txt}${tst.detail ? html` <span style="color:var(--muted)">${tst.detail}</span>` : null}</span></div>`;
      }
      const saveLabel = !p.sourceId && t.login ? T('Сохранить и войти') : T('Сохранить');
      return html`<div class="form">
        <div class="fcol">
          ${fields.map(fd => html`<div class="frow">
            <span class="lab">${fd.label}${fd.required ? ' *' : ''}</span>
            <label class=${'fld in' + (isF(c => c.id === 'in' && c.key === fd.key) ? ' f' : '')}>
              <input ref=${el => { this.formRefs[fd.key] = el; }} value=${p.values[fd.key] || ''} placeholder=${fd.placeholder || ''}
                spellcheck="false" autocomplete="off" inputmode=${fd.kind === 'url' ? 'url' : 'text'}
                onInput=${e => set(fd.key, e.target.value)}
                onFocus=${() => this.setPage({ f: this.settingsCtrls().findIndex(c => c.id === 'in' && c.key === fd.key) })}/>
            </label></div>`)}
          ${msg || html`<div class="tmsg"></div>`}
          <div class="btns">
            <button class=${'btn' + (isF(c => c.id === 'test') ? ' f' : '')} onClick=${() => this.settingsAct({ id: 'test' })}>${I.restart(20)}${T('Проверить подключение')}</button>
            <button class=${'btn' + (isF(c => c.id === 'save') ? ' f' : '')} onClick=${() => this.settingsAct({ id: 'save' })}>${saveLabel}</button>
          </div>
        </div>
        <div class="fside">
          <div class="cap">${t.title}</div>
          <p>${t.description}</p>
          <p>${t.requires}</p>
          ${t.login === 'quick_connect' ? html`<p>${T('Если адрес не указан, Фильмотека найдёт сервер Jellyfin на этом устройстве автоматически.')}</p>` : null}
        </div>
      </div>`;
    }

    // ================= клавиши =================
    onKey(e) {
      const s = this.state;
      const k = e.key;
      const inInput = document.activeElement && document.activeElement.tagName === 'INPUT';
      if (s.phase === 'login') return this.onLoginKey(e, inInput);
      if (s.phase === 'settings') return this.onSettingsKey(e, inInput);
      if (s.phase !== 'lib') return;
      if (s.unavail) return this.onUnavailKey(e);
      if (s.next) return this.onNextKey(e);
      if (s.info) return this.onInfoKey(e);
      if (s.picker) return this.onPickerKey(e);
      if (s.filt) return this.onFiltKey(e);

      if (inInput) {
        if (k === 'ArrowDown' || k === 'Enter') { e.preventDefault(); document.activeElement.blur(); this.setState({ zone: 'list' }); }
        else if (isBack(e)) {
          e.preventDefault(); document.activeElement.blur();
          if (this.viewId === '*') this.goBack(); else this.setQuery('', { zone: 'list' }, () => this.setScreen({ sel: 0 }));
        }
        else if (k === 'ArrowLeft' || k === 'ArrowRight') {   // как «вниз»: сразу уходим из поля на соседний элемент верхней панели
          e.preventDefault(); document.activeElement.blur();
          const n = this.topItems().length, i = Math.min(s.topIdx, n - 1);
          this.setState({ zone: 'top', topIdx: Math.max(0, Math.min(n - 1, i + (k === 'ArrowLeft' ? -1 : 1))) });
        }
        return;
      }
      const nav = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter', 'PageUp', 'PageDown', ' '];
      if (nav.includes(k) || isBack(e)) e.preventDefault(); else return;

      if (s.zone === 'sheet') {
        const opts = this.sheetOpts(), st = this.streams;
        if (s.panel === 'streams' && st && st.f >= 0) return this.onStreamsKey(e);
        if (k === 'ArrowUp' && s.panel === 'streams' && st && st.groups.length) return this.setStreams(Object.assign({}, st, { f: st.groups.length - 1 }));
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
      else if (k === 'Enter' || k === ' ') { if (scr && scr.error) { scr.kind === 'view' ? this.openView(scr.view.id) : this.goBack(); } else if (s.query && scr && !this.visible().length && !this.searching(scr)) this.editQuery(); else if (!e.repeat) this.okItem(this.selected(), it => this.open(it)); }
      else if (k === 'ArrowRight') { const it = this.selected(); if (it) this.setState({ info: it }); }   // → : полное описание, OK — меню
      else if (k === 'ArrowLeft') this.onMenuKey();                                                        // ← : на верхнюю панель, как Menu
      else if (isBack(e)) this.goBack();
    }

    // Экран «О фильме»: ↑ ↓ листают, OK — меню (смотреть), ← и Back — назад к списку
    onInfoKey(e) {
      const k = e.key;
      if (!(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'Enter', ' ', 'PageUp', 'PageDown'].includes(k) || isBack(e))) return;
      e.preventDefault();
      const box = document.querySelector('.inf-r');
      if (k === 'ArrowDown' || k === 'PageDown') { if (box) box.scrollBy({ top: k === 'PageDown' ? 360 : 140, behavior: 'smooth' }); }
      else if (k === 'ArrowUp' || k === 'PageUp') { if (box) box.scrollBy({ top: k === 'PageUp' ? -360 : -140, behavior: 'smooth' }); }
      else if (k === 'Enter' || k === ' ') { if (!e.repeat) this.okItem(this.state.info, it => this.setState({ info: null }, () => this.open(it))); }
      else this.setState({ info: null });
    }

    // ---------- избранное: удержание OK на фильме или сериале ----------
    // Короткое нажатие делает обычное действие по отпусканию клавиши, удержание — добавляет в избранное или убирает.
    okItem(it, onShort) {
      if (!it) return;
      if (it.type !== 'Movie' && it.type !== 'Series') return onShort(it);
      if (this.okPress) clearTimeout(this.okPress.t);
      const p = this.okPress = { run: () => onShort(it) };
      p.t = setTimeout(() => { p.fired = true; this.toggleFav(it); }, LONG_OK);
    }
    onKeyUp(e) {
      const p = this.okPress;
      if (!p || (e.key !== 'Enter' && e.key !== ' ')) return;
      this.okPress = null; clearTimeout(p.t);
      if (!p.fired) p.run();
    }

    sourceOf(it) { return it._src || this.foreign.get(it.id) || this.state.active; }
    isFav(it) { const sid = this.sourceOf(it); return this.state.favs.some(f => f.id === it.id && f.source === sid); }

    async loadFavs() {
      const r = await C.call('favorites');
      if (r && r.ok) this.setState({ favs: r.items });
    }

    async toggleFav(it) {
      const on = !this.isFav(it), bare = p => (p ? p.replace(/^@[^/]*/, '') : p), x = this.full(it);
      const item = Object.assign({}, x, { poster: bare(x.poster), backdrop: bare(x.backdrop) });
      const r = await C.call('favorite', { on, source: this.sourceOf(it), item });
      if (!r.ok) return this.toast(errText(r), true);
      this.setState({ favs: r.items }, () => { if (this.viewId === FAV) this.setScreen(this.keepSel(this.cur(), { items: this.favItems() }, 0)); });
      this.toast(on ? T('Добавлено в избранное: «{t}»', { t: it.name }) : T('Убрано из избранного: «{t}»', { t: it.name }));
    }

    favItems() {
      return this.state.favs.map(f => Object.assign(this.adopt(f, f.source), { _where: f.sourceName, _src: f.source !== this.state.active ? f.source : undefined }));
    }

    openFavorites() {
      this.viewId = FAV;
      this.setStack([{ kind: 'view', view: { id: FAV, name: T('Избранное'), kind: 'all' }, items: this.favItems(), sel: 0, loading: false }],
        { viewId: FAV, query: '' }, () => this.scheduleDetail());
    }

    // Menu на пульте и «влево» в списке: на панель поиска и медиатек
    onMenuKey() {
      const s = this.state;
      if (s.phase !== 'lib' || s.zone !== 'list' || s.next || s.unavail) return;
      this.setState({ zone: 'top', topIdx: 0 });
    }

    onLoginKey(e, inInput) {
      const s = this.state, k = e.key;
      const btns = this.loginButtons();
      if (inInput) {
        if (k === 'Enter') { e.preventDefault(); document.activeElement.blur(); this.loginAct('connect'); }
        else if (k === 'ArrowDown') { e.preventDefault(); document.activeElement.blur(); this.setState({ lf: 2 }); }
        else if (isBack(e)) { e.preventDefault(); document.activeElement.blur(); this.loginAct('cancel'); }
        return;
      }
      if (['ArrowLeft', 'ArrowUp'].includes(k)) { e.preventDefault(); this.setState({ lf: Math.max(0, s.lf - 1) }); }
      else if (['ArrowRight', 'ArrowDown'].includes(k)) { e.preventDefault(); this.setState({ lf: Math.min(btns.length - 1, s.lf + 1) }); }
      else if (k === 'Enter' || k === ' ') { e.preventDefault(); this.loginAct(btns[Math.min(s.lf, btns.length - 1)]); }
      else if (isBack(e)) { e.preventDefault(); if (s.editServer) this.loginAct('cancel'); else if (s.sources.length > 1) this.openSettings(); else C.call('home'); }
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
        ${s.phase === 'login' ? this.renderLogin() : s.phase === 'settings' ? this.renderSettings() : this.renderLib()}
        ${s.offline ? html`<div class="toast err" style="top:148px;bottom:auto" role="alert">${T('Нет связи с сервером')}</div>` : null}
        ${!s.offline && s.phase === 'lib' && this.curView() && this.curView().storage && !['ok', 'connecting'].includes(this.curView().storage.state)
          ? html`<div class="toast err" style="top:148px;bottom:auto" role="alert">${T('Хранилище «{x}» недоступно: фильмы из него не откроются, пока оно не вернётся.', { x: this.curView().storage.name })}</div>` : null}
        ${s.copy && s.copy.state === 'running' && s.phase === 'lib' && !s.toast ? html`<div class="toast" role="status">${T('Копирование «{x}» на сервер: {y}', { x: s.copy.title, y: this.copyText(s.copy) })}</div>` : null}
        ${s.toast ? html`<div class=${'toast' + (s.toast.err ? ' err' : '')} role="status">${s.toast.text}</div>` : null}`;
    }

    renderLogin() {
      const s = this.state, q = s.qc;
      const btns = this.loginButtons();
      const f = id => btns[Math.min(s.lf, btns.length - 1)] === id;
      const src = this.activeSrc() || {}, many = s.sources.length > 1;
      const where = many ? src.name : s.serverName;
      const status = {
        wait: T('Жду подтверждения на телефоне'), expired: T('Код больше не действует.') + ' ' + T('Нажмите «Новый код».'),
        disabled: T('Quick Connect выключен на сервере.') + ' ' + T('Включите: Панель управления → Общие → «Разрешить быстрое подключение» (Quick Connect).'),
        error: q.err, noserver: T('Jellyfin не найден на этом компьютере. Введите адрес сервера.'), search: T('Ищем сервер Jellyfin…')
      }[q.state] || T('Получаем код…');
      // Экран — общий для всех входов по QR (web/qrlogin.js). QR ведёт на страницу Quick Connect, код там уже подставлен.
      const bad = ['expired', 'disabled', 'error', 'noserver'].includes(q.state);
      const link = this.linkLogin(), screen = q.screen || {};
      const block = window.SlimhubQr.block(link ? {
        cap: [screen.cap || src.typeTitle, many ? src.name : null].filter((x, i, a) => x && a.indexOf(x) === i).join(' · '),
        title: q.state === 'ok' ? T('Вход выполнен') : bad ? T('Вход не выполнен') : T('Войдите с телефона'),
        steps: screen.steps, note: screen.note,
        state: q.state === 'wait' ? 'wait' : q.state === 'ok' ? 'ok' : bad ? 'error' : 'busy',
        url: q.url, label: T('Вход по коду'), status: q.state === 'ok' ? '' : status, address: q.state === 'wait' ? window.SlimhubQr.shortUrl(q.url) : '',
        code: q.state === 'wait' ? q.code : ''
      } : {
        cap: ['Jellyfin', where && where !== 'Jellyfin' ? where : null, window.SlimhubQr.shortUrl(s.server)].filter(Boolean).join(' · '),
        title: q.state === 'ok' ? T('Вход выполнен') : ['expired', 'disabled', 'error', 'noserver'].includes(q.state) ? T('Вход не выполнен') : T('Войдите с телефона'),
        steps: [T('Наведите камеру телефона на QR-код.'), T('Войдите в Jellyfin, если он попросит.'), T('Сверьте код с экраном и подтвердите.')],
        note: (q.state === 'ok' ? '' : T('Или в Jellyfin на телефоне или компьютере: Профиль → Quick Connect.') + ' ') + T('Ваш сервер Slimhub не сохраняет ваш пароль.'),
        state: q.state === 'wait' ? 'wait' : q.state === 'ok' ? 'ok' : ['expired', 'disabled', 'error', 'noserver'].includes(q.state) ? 'error' : 'busy',
        url: q.url, label: 'Quick Connect', status: q.state === 'ok' ? '' : status, address: q.state === 'wait' ? window.SlimhubQr.shortUrl(q.url) : '',
        code: q.state !== 'wait' ? '' : q.code.length === 6 ? q.code.slice(0, 3) + ' ' + q.code.slice(3) : q.code
      });
      const btn = (id, label, cls) => html`<button class=${'btn' + (cls || '') + (f(id) ? ' f' : '')} onClick=${() => this.loginAct(id)}>${label}</button>`;
      return html`<div class="qrw">
        <div class="qrw-top"><h2>${T('Кинотеатр')}</h2></div>
        <div class="qrw-body">
          ${s.editServer ? html`<div class="qrl"><div class="qrl-l">
              <span class="qrl-cap">Jellyfin</span><span class="qrl-t">${T('Адрес сервера')}</span>
              <span class="qrl-note">${q.state === 'noserver' ? status : T('Например, http://192.168.1.20:8096')}</span>
              <label class=${'fld' + (f('input') ? ' f' : '')} onClick=${() => this.setState({ lf: 0 }, () => this.focusInput())}>
                ${I.search(20)}<input ref=${el => { this.inputRef = el; }} value=${s.serverText} placeholder="http://192.168.1.20:8096"
                  onInput=${e => this.setState({ serverText: e.target.value })} onFocus=${() => this.setState({ lf: 0 })}/>
              </label></div></div>`
            : html`<div dangerouslySetInnerHTML=${{ __html: block }}></div>`}
        </div>
        <div class="qrw-nav">${q.state === 'ok' ? html`<div></div><div>${btn('done', T('Готово'), ' go')}</div>` : s.editServer
          ? html`<div></div><div>${btn('cancel', T('Отмена'))}${btn('connect', T('Подключиться'))}</div>`
          : html`<div>${btn('code', T('Новый код'), ['expired', 'error'].includes(q.state) ? ' go' : '')}${link ? null : btn('server', T('Другой сервер'))}${btns.includes('sources') ? btn('sources', T('Другой источник')) : null}</div><div>${btn('close', T('Закрыть'))}</div>`}</div>
        <div class="qrw-foot"><span><kbd>← →</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('нажать')}</span><span><kbd>Back</kbd>${s.editServer ? T('назад') : many ? T('источники') : T('в лаунчер')}</span></div>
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
      const n = vis.length;
      const off = 24 + Math.min(0, 2 * PITCH - sel * PITCH);
      const thumb = n > 1 ? Math.round(sel / (n - 1) * (516 - 44)) : 0;
      const backs = this.backdrops(scr, it);
      const account = s.account || {};
      return html`
        ${backs}
        <div class="shade"></div><div class="shade2"></div>
        ${s.picker ? html`<div class="pscrim" onClick=${() => this.setState({ picker: null })}></div>` : null}
        ${s.filt ? html`<div class="pscrim" onClick=${() => this.setState({ filt: null })}></div>` : null}
        <div class=${'top' + (s.picker || s.filt ? ' up' : '')}>
          ${top.some(t => t.id === 'source') ? this.renderChip(tf === 0) : null}
          ${top.map((t, i) => t.id === 'search' ? html`<label class=${'fld' + (tf === i ? ' f' : '')} onClick=${() => this.setState({ zone: 'top', topIdx: this.searchIdx() }, () => this.focusInput())}>
            ${I.search(22)}
            <input ref=${el => { this.inputRef = el; }} value=${s.query} placeholder=${this.remoteSearch(scr) ? T('Название фильма или сериала') : T('Название, описание или актёр')}
              onInput=${e => this.setQuery(e.target.value, null, () => { this.setScreen({ sel: 0 }); this.scheduleSearch(); })}
              onFocus=${() => this.setState({ zone: 'top', topIdx: this.searchIdx() })}/>
          </label>`
            : t.id === 'mic' ? html`<button class=${'tb' + (tf === i ? ' f' : '')} title=${T('Голосовой поиск')} aria-label=${T('Голосовой поиск')} onClick=${() => this.topAct(t)}>${I.mic(24)}</button>`
            : t.id === 'view' ? html`<button class=${'pill' + (t.v.id === s.viewId ? ' on' : '') + (tf === i ? ' f' : '')} onClick=${() => this.topAct(t)}>${t.v.name}${t.v.storage && t.v.storage.state !== 'ok' ? html` <span style="color:#FFE600" aria-label=${T('хранилище недоступно')}>●</span>` : null}</button>`
            : t.id === 'season' ? html`<button class=${'pill' + (t.se.id === scr.season ? ' on' : '') + (tf === i ? ' f' : '')} onClick=${() => this.topAct(t)}>${t.se.season != null ? T('Сезон {n}', { n: t.se.season }) : t.se.name}</button>`
            : t.id === 'sort' ? this.renderFilt(tf === i)
            : t.id === 'user' ? html`<button class=${'tb' + (tf === i ? ' f' : '')} title=${T('Настройки') + (account.userName ? ' · ' + account.userName : '')} aria-label=${T('Настройки')} onClick=${() => this.topAct(t)}>${I.gear(24)}</button>` : null)}
        </div>

        ${scr && n ? html`<div class="sbar" aria-hidden="true"><i style=${'top:' + thumb + 'px'}></i></div>` : null}
        <div class="list" onWheel=${e => this.onWheel(e)}>
          <div class="rows" style=${'transform:translateY(' + off + 'px)'}>
            ${vis.map((v, i) => this.renderRow(v, i === sel, i, s.zone !== 'list', i < sel - 2))}
          </div>
        </div>
        ${!scr && s.loadErr ? html`<div class="empty">${s.loadErr}</div>`
          : !scr || scr.loading || s.busy ? html`<div class="busy"><span class="spin"></span></div>`
          : scr.error || s.loadErr ? html`<div class="empty">${scr.error || s.loadErr}<br/><span style="color:var(--soft)">${T('OK — повторить')}</span></div>`
          : !n ? this.renderNone(scr) : null}
        ${!s.views.length && !s.busy && !s.loadErr ? html`<div class="empty">${T('В источнике нет медиатек с фильмами, сериалами или коллекциями.')}</div>` : null}

        ${it ? this.renderDetail(it) : null}
        ${s.info ? this.renderInfo(this.full(s.info)) : null}

        <div class="foot">
          ${s.picker
            ? html`<span><b>↑ ↓</b> ${T('выбор источника')}</span><span><b>OK</b> ${T('переключить')}</span><span><b>Back</b> ${T('закрыть')}</span>`
            : s.filt
            ? html`<span><b>↑ ↓</b> ${T('выбор')}</span><span><b>← →</b> ${T('изменить')}</span><span><b>Back</b> ${T('закрыть')}</span>`
            : s.zone === 'top'
            ? html`<span><b>← →</b> ${T('выбрать')}</span><span><b>OK</b> ${T('открыть')}</span><span><b>↓</b> ${T('к списку')}</span><span><b>Home</b> ${T('главная')}</span>`
            : html`<span><b>↑ ↓</b> ${T('выбрать')}</span><span><b>OK</b> ${scr && scr.kind === 'series' ? T('меню серии') : T('меню')}</span><span><b>OK·удерж.</b> ${T('избранное')}</span><span><b>→</b> ${T('описание')}</span><span><b>←</b> ${T('верхнее меню')}</span><span><b>Back</b> ${s.query ? T('сбросить поиск') : s.stack.length > 1 ? T('назад') : T('в лаунчер')}</span><span><b>Home</b> ${T('главная')}</span>`}
          ${n ? html`<span class="cnt" style="margin-left:auto"><b>${sel + 1}</b> ${T('из')} ${n}</span>` : null}
        </div>
        ${this.renderSheet()}
        ${this.renderNext()}
        ${this.renderUnavail()}`;
    }

    searching(scr) {
      const q = normQ(this.query);
      return this.remoteSearch(scr) && q.length >= SEARCH_MIN && !(scr.remote && scr.remote.q === q && !scr.remote.loading);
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
      if (it._src) right = html`<span class="why other">${it._where}</span>`;        // другой источник — всегда видно, откуда
      else if (v.why) right = html`<span class="why">${v.why}</span>`;
      else if (it._where) right = html`<span class="why">${it._where}</span>`;
      else if (it.type === 'Episode') right = html`<span class="y">${dur(it.minutes)}</span>`;
      else if (it.type === 'BoxSet') right = it.children ? html`<span class="y">${it.children}</span>` : null;
      else if (this.prefsOf(this.cur()).by === 'rating') right = html`<span class="y">${it.rating ? '★ ' + String(it.rating).replace('.', T(',')) : ''}</span>`;
      else right = html`<span class="y">${it.year || ''}</span>`;
      const label = it.type === 'Episode' && it.episode != null ? it.episode + '. ' + it.name : it.name;
      return html`<button key=${it.id} class=${'row' + (on ? ' on' : '') + (on && dim ? ' dim' : '') + (gone ? ' gone' : '')}
          onClick=${() => { this.setScreen({ sel: i }); this.setState({ zone: 'list' }); this.open(it); }}>
        <span class="t">${mark(label, q)}</span>
        ${it.progress > 0 && !it.played ? html`<span class="pc">${it.progress}%</span>` : null}
        ${it.type === 'Series' && it.unplayed > 0 ? html`<span class="cnt">${it.unplayed}</span>` : null}
        ${it.played ? html`<span class="ck">${I.check(11)}</span>` : null}
        ${(it.type === 'Movie' || it.type === 'Series') && this.viewId !== FAV && this.isFav(it) ? html`<span class="fav">♥</span>` : null}
        ${right}
      </button>`;
    }

    // Экран «О фильме»: постер, полное описание, в ролях, съёмочная группа и данные файла
    renderInfo(it) {
      const people = it.people || [], isEp = it.type === 'Episode';
      const actors = people.filter(p => p.type === 'Actor');
      const CREW = [['Director', 'Режиссёр'], ['Writer', 'Сценарий'], ['Composer', 'Музыка'], ['Producer', 'Продюсер']];
      const crew = CREW.map(([t, label]) => ({ label: T(label), names: people.filter(p => p.type === t).map(p => p.name).join(', ') })).filter(x => x.names);
      const m = it.media;
      const kv = m ? [['Видео', m.video], ['Аудио', m.audio], ['Субтитры', m.subs || T('нет')], ['Контейнер', m.container], ['Каналы', m.channels || '—'], ['Битрейт', mbit(m.bitrate)]] : [];
      const pu = this.posterUrl(it), bd = img(it.backdrop, 'maxWidth=1920&quality=80');
      const genre = isEp ? T('Сезон {s} · Серия {e}', { s: it.season, e: it.episode }) : it.type === 'BoxSet' ? T('Коллекция') : (it.genres || []).join(', ');
      const meta = [it.year, it.type === 'Series' ? (it.children ? plural(it.children, 'сезон') : '') : dur(it.minutes), it.age, it.badge, it.rating ? '★ ' + String(it.rating).replace('.', T(',')) : '', this.isFav(it) ? '♥ ' + T('В избранном') : ''].filter(Boolean);
      return html`<section class="info" role="dialog" aria-label=${T('О фильме')}>
        <div class="inf-bd" style=${bd ? `background-image:url("${bd}")` : `background:${fallbackBg(it)}`}></div><div class="inf-sh"></div>
        <div class="inf-l"><div class=${'poster' + (isEp ? ' wide' : '')} style=${pu ? `background-image:url("${pu}"), ${fallbackBg(it)}` : `background:${fallbackBg(it)}`}>${pu ? '' : it.name}</div></div>
        <div class="inf-r">
          ${genre ? html`<div class="genre">${genre}</div>` : null}
          <h2 class="title">${it.name}</h2>
          <div class="inf-meta">${meta.map((x, i) => html`<span>${i ? html`<i class="dot">•</i>` : null}${x}</span>`)}</div>
          ${it.tagline ? html`<p class="inf-tag">${it.tagline}</p>` : null}
          <p class="inf-ov">${it.overview || T('Описания нет.')}</p>
          ${actors.length ? html`<div class="cap">${T('В ролях')}</div>
            <div class="inf-cast">${actors.map((p, k) => html`<div class="prow">${this.face(p, k)}<span class="pt"><span class="n">${p.name}</span><span class="r">${p.role}</span></span></div>`)}</div>` : null}
          ${crew.length ? html`<div class="cap">${T('Съёмочная группа')}</div>
            <div class="inf-crew">${crew.map(c => html`<div><span>${c.label}</span><b>${c.names}</b></div>`)}</div>` : null}
          ${m ? html`<div class="cap">${T('О файле')}</div><div class="kvs">${kv.map(x => html`<div class="kv"><span class="k">${T(x[0])}</span><span class="v">${x[1] || '—'}</span></div>`)}</div>` : null}
        </div>
        <div class="foot"><span><b>↑ ↓</b> ${T('листать')}</span><span><b>OK</b> ${T('меню')}</span><span><b>OK·удерж.</b> ${T('избранное')}</span><span><b>←</b> ${T('назад')}</span><span><b>Back</b> ${T('назад')}</span></div>
      </section>`;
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
      const st = s.streams;
      const panelH = s.panel === 'cast' ? Math.max(190, 44 + castRows * 72 + (castRows - 1) * 16 + 10)
        : s.panel === 'streams' ? 44 + Math.max(1, st ? st.groups.length : 1) * 68 + 10 : s.panel ? 202 : 0;
      return html`
        <button class=${'scrim' + (on ? ' on' : '')} tabindex="-1" aria-label=${T('Закрыть меню')} onClick=${() => this.closeSheet()}></button>
        <div class=${'sheet' + (on ? ' on' : '')} role="dialog" aria-label=${T('Меню')}>
          <div class="grab"></div>
          ${sh && sh.kind === 'account' ? html`<div class="shead">
              <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:4px">
                <span style="font:700 24px Manrope,sans-serif">${T('Настройки')}</span>
                <span style="font-size:14px;color:#9FB0C2">${[(s.account || {}).userName ? T('Профиль {x}', { x: (this.activeSrc() || {}).typeTitle || 'Jellyfin' }) + ': ' + s.account.userName : '', (this.activeSrc() || {}).name, (s.account || {}).server || (this.activeSrc() || {}).address].filter(Boolean).join(' · ')}</span></div>
              <button class="shx" tabindex="-1" onMouseDown=${e => e.preventDefault()} onClick=${() => this.closeSheet()} aria-label=${T('Закрыть')}><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 9l7 7 7-7"/></svg></button></div>`
            : it ? html`<div class="shead">
              <span class="mini" style=${pu ? `background-image:url("${pu}"), ${fallbackBg(it)}` : `background:${fallbackBg(it)}`}></span>
              <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:4px">
                <span style="font:700 24px Manrope,sans-serif;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${it.type === 'Episode' ? it.episode + '. ' + it.name : it.name}</span>
                <span style="font-size:14px;color:#9FB0C2">${it.type === 'Episode' ? T('S{s} E{e} · {n}', { s: it.season, e: it.episode, n: it.seriesName || '' }) + ' · ' : ''}${meta}</span></div>
              <button class="shx" tabindex="-1" onMouseDown=${e => e.preventDefault()} onClick=${() => this.closeSheet()} aria-label=${T('Закрыть')}><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 9l7 7 7-7"/></svg></button></div>` : null}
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
            <div class=${'pane' + (s.panel === 'streams' ? ' on' : '')}>
              <div class="cap" style="padding-bottom:10px">${T('Воспроизведение')}</div>
              ${st && st.groups.length ? html`<div class="streams">${st.groups.map((g, gi) => {
                const o = g.options.find(x => x.id === g.value) || g.options[0];
                return html`<button class=${'prow2' + (s.zone === 'sheet' && st.f === gi ? ' f' : '')} onClick=${() => { this.setStreams(Object.assign({}, this.streams, { f: gi })); this.turnStream(gi, 1); }}>
                  <span class="pt"><b>${g.label}</b>${o.sub ? html`<small>${o.sub}</small>` : null}</span>
                  <span class="pv on">${g.options.length > 1 ? I.back(16) : null}<span>${o.label}</span>${g.options.length > 1 ? I.right(16) : null}</span></button>`;
              })}</div>`
                : html`<div style="color:var(--muted)">${!st || st.loading ? T('Загрузка…') : st.error || st.message || T('Источник не нашёл вариантов воспроизведения.')}</div>`}
            </div>
            <div class=${'pane' + (s.panel === 'file' ? ' on' : '')}>
              ${m ? html`<div class="kvs">${kv.map(x => html`<div class="kv"><span class="k">${T(x[0])}</span><span class="v">${x[1] || '—'}</span></div>`)}</div>`
                : html`<div style="color:var(--muted)">${T('Загрузка…')}</div>`}
            </div>
          </div>
          <div class=${'opts' + (it ? ' film' : '') + (opts.length > 4 ? ' many' : '')} style=${'grid-template-columns: repeat(' + (opts.length <= 3 ? 3 : 4) + ', minmax(0, 1fr))'}>
            ${opts.map((o, i) => html`<button class=${'opt' + (s.zone === 'sheet' && !(s.panel === 'streams' && st && st.f >= 0) && i === Math.min(s.opt, opts.length - 1) ? ' f' : '') + (o.toggle && s.panel === o.id ? ' act' : '')}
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
