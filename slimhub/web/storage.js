/* Slimhub — окно «Хранилища»: облака, серверы и постоянные диски для Фильмотеки и резервных копий.
 * Здесь же общий вход в облако (Login): им пользуется и окно «Резервные копии» — облако, подключённое в одном окне,
 * сразу видно в другом. Всё, что требует прав root, делает помощник slimhub-storage (команда storage).
 * Построено как мастер «Диски и RAID» (классы .rwiz из app.css). app.state.st — состояние окна, app.state.stOpen — открыто ли.
 */
(function () {
  'use strict';
  const { html } = window.htmPreact;
  const S = window.Slimhub;
  const { T } = window.SlimhubI18n;

  const GREEN = '#4ADE80', YELLOW = '#FFE600', GREY = '#8B98A7';
  const LOCALES = { en: 'en-US', ru: 'ru-RU', de: 'de-DE' };
  const locale = () => LOCALES[window.SlimhubI18n.lang] || 'ru-RU';
  const call = (action, data) => S.call('storage', { action, data: data || {} });

  // Облака: вход по коду (нужны свои ключи приложения, один раз) или адрес и пароль. Поля и подписи — у лаунчера (slimhub/storages.py).
  const BY_CODE = ['google', 'onedrive', 'yandex'];
  const kindName = k => ({ raid: T('Диски RAID'), raid2: T('Второй RAID'), usb: T('USB-диск'), disk: T('Диск'), google: 'Google Drive', onedrive: 'OneDrive', yandex: T('Яндекс Диск'),
    webdav: 'Nextcloud / WebDAV', sftp: 'SFTP', s3: 'S3', b2: 'Backblaze B2', mega: 'MEGA', other: T('Другое облако') })[k] || k;
  const cloudNote = k => ({ webdav: T('Адрес, логин, пароль'), sftp: T('Сервер по SSH'), s3: T('Ключи доступа'), b2: T('Ключи доступа'), mega: T('Почта и пароль'),
    other: T('Настройка rclone, в т. ч. Dropbox') })[k] || T('Вход с телефона');
  // Google Drive Slimhub видит только свои файлы (так выдан доступ): чужие фильмы в нём не найти. Для Фильмотеки пока нет.
  const NO_LIB = ['google'];
  const ADD_KINDS = ['onedrive', 'yandex', 'webdav', 'sftp', 's3', 'b2', 'other'];

  const size = n => {
    if (n == null) return '—';
    const f = (v, d) => v.toLocaleString(locale(), { maximumFractionDigits: d });
    if (n >= 1e12) return f(n / 1e12, 1) + ' ' + T('ТБ');
    if (n >= 1e9) return f(n / 1e9, n < 1e10 ? 1 : 0) + ' ' + T('ГБ');
    return f(Math.max(n ? 1 : 0, Math.round(n / 1e6)), 0) + ' ' + T('МБ');
  };

  // ---------- вход в облако: общий для «Хранилищ» и «Резервных копий» ----------
  // o: { key — где состояние окна (app.state[key]); call(action, data); open(app) — окно открыто; set(app, patch, done);
  //      steps: { login, key, typed } — имена шагов; keys(app) — виды облаков, для которых уже есть ключи приложения;
  //      act(app, action, data, ok) — действие с «занято»; refresh(app); focus(app); onKey(app, key, fail) — введён ключ
  //      восстановления копии (только копии); typeKey(app) — ввести ключ на телевизоре }
  // Состояние входа: login = { kind, id, what: 'keys' | 'form' | 'code' | 'key', state: 'busy' | 'wait' | 'ok' | 'error', url, address, code, status, res }
  function Login(o) {
    const st = app => app.state[o.key] || {};
    const login = (app, patch) => o.set(app, { login: Object.assign({}, st(app).login, patch) });
    const SEQ = o.key + 'LoginSeq', BUSY = o.key + 'LoginPolling';
    // Ответ относится к прежнему входу, если окно закрыли или начали заново.
    const same = (app, seq) => o.open(app) && app[SEQ] === seq && [o.steps.login, o.steps.key].includes(st(app).step);

    function start(app, kind, id, fresh) {
      const keys = o.keys(app);
      const what = !BY_CODE.includes(kind) ? 'form' : fresh || !keys.includes(kind) ? 'keys' : 'code';
      o.set(app, { step: o.steps.login, err: '', busy: false, login: { kind, id: id || null, what, state: 'busy' } }, () => (what === 'code' ? askCode(app) : askPhone(app)));
    }
    function askKey(app) {
      o.set(app, { step: o.steps.key, err: '', busy: false, code: null, login: { what: 'key', state: 'busy' } }, () => askPhone(app));
    }
    function askPhone(app) {
      const l = st(app).login, seq = app[SEQ] = (app[SEQ] || 0) + 1;
      o.call('phone-start', { what: l.what, kind: l.kind, name: l.kind ? kindName(l.kind) : '', id: l.id || undefined }).then(r => {
        if (same(app, seq)) login(app, r && r.ok ? { state: 'wait', url: r.url, address: r.address } : { state: 'error', status: (r && r.error) || T('ошибка') });
      });
    }
    function askCode(app) {
      const l = st(app).login, seq = app[SEQ] = (app[SEQ] || 0) + 1;
      login(app, { what: 'code', state: 'busy', status: '', url: '', address: '', code: '', phone: false });
      o.call('cloud-start', { kind: l.kind, id: l.id || undefined }).then(r => {
        if (same(app, seq)) login(app, r && r.ok ? { state: 'wait', url: r.url, code: r.code, pid: r.id } : { state: 'error', status: (r && r.error) || T('ошибка') });
      });
    }
    // ticks — счётчик тиков окна (раз в 2 с): код входа облако разрешает спрашивать не чаще раза в 5 с
    function poll(app, ticks) {
      const l = st(app).login, seq = app[SEQ];
      if (!l || l.state !== 'wait' || app[BUSY]) return;
      if (l.what === 'code' && ticks % 3) return;
      app[BUSY] = true;
      o.call(l.what === 'code' ? 'cloud-poll' : 'phone-poll', { id: l.pid }).then(r => {
        app[BUSY] = false;
        if (!same(app, seq)) return;
        if (!r || !r.ok) return login(app, { state: 'error', status: (r && r.error) || T('ошибка') });
        if (r.state === 'expired') return login(app, { state: 'error', status: T('Ссылка устарела. Нажмите «Новый код».') });
        if (r.state === 'ok') got(app, l.what === 'code' ? r : r.result || {});
      });
    }
    // Данные получены: ключи приложения → код; вход → дальше; ключ восстановления → открыть копию.
    function got(app, res) {
      const l = st(app).login;
      if (l.what === 'keys') {
        if (o.refresh) o.refresh(app);
        const c = res.login;                       // код уже показан на телефоне: только ждём подтверждения
        return c ? login(app, { what: 'code', state: 'wait', status: '', url: c.url, code: c.code, pid: c.id, address: '', phone: true }) : askCode(app);
      }
      if (l.what === 'key') {
        login(app, { state: 'busy' });
        return o.onKey(app, res.key, err => login(app, { state: 'error', status: err }));
      }
      login(app, { state: 'ok', res });
      if (o.refresh) o.refresh(app);
      if (o.focus) o.focus(app);
    }
    function typeOnTv(app) {
      const l = st(app).login;
      if (l.what === 'key') return o.typeKey(app);
      o.act(app, 'fields', { what: l.what, kind: l.kind }, r => o.set(app, { step: o.steps.typed, fields: r.fields, values: {} }));
    }
    function sendTyped(app) {
      const s = st(app), l = s.login;
      o.act(app, l.what === 'keys' ? 'cloud-keys' : 'cloud-form', l.what === 'keys' ? Object.assign({ kind: l.kind }, s.values) : { kind: l.kind, id: l.id || undefined, fields: s.values },
        r => o.set(app, { step: o.steps.login }, () => got(app, r)));
    }
    const again = app => { const l = st(app).login || {}; return l.what === 'key' ? askKey(app) : l.what === 'code' ? askCode(app) : start(app, l.kind, l.id, l.what === 'keys'); };

    // Экран входа. h: { ui (qr), btn, nav, err, wrap, cancel, prev, cap, next: { label, fn } | null, noteOk }
    function render(app, h) {
      const s = st(app), l = s.login || {}, k = l.kind, ok = l.state === 'ok', w = l.what, key = w === 'key', busy = l.state === 'busy' || (key && s.busy);
      const point = T('Наведите камеру телефона на QR-код.');
      const steps = ok ? [] : w === 'code' && l.phone ? [T('Код уже на телефоне: нажмите там кнопку входа.'), T('Войдите в аккаунт и введите код.'), T('Разрешите доступ.')]
        : w === 'code' ? [point, T('Войдите в аккаунт и введите код с экрана.'), T('Разрешите доступ.')]
        : w === 'keys' ? [point, T('Создайте приложение у провайдера по инструкции на телефоне.'), T('Вставьте его ID и секрет на телефоне.')]
        : w === 'form' ? [point, T('Введите на телефоне: {x}.', { x: cloudNote(k).toLocaleLowerCase() })] : [point, T('Введите шесть слов ключа.')];
      const note = ok ? (w === 'form' ? T('Эти данные сохраняются на вашем сервере Slimhub, чтобы Фильмотека и копии могли пользоваться хранилищем.') : (k === 'google' ? T('Slimhub видит только те файлы, которые создал сам.') + ' ' : '') + T('Ваш сервер Slimhub не сохраняет ваш пароль.'))
        : w === 'code' ? T('Ваш сервер Slimhub не сохраняет ваш пароль.') : w === 'keys' ? T('Нужно один раз. Ключи хранятся только на этом сервере.')
        : w === 'form' ? T('Данные шифруются на странице телефона и сохраняются на вашем сервере Slimhub.')
        : T('Ключ показывался при настройке копирования. Без него копию открыть нельзя.');
      const btn = h.btn;
      return h.wrap(html`
        ${h.ui.qr({ cap: h.cap || kindName(k),
          title: ok ? T('Вход выполнен') : l.state === 'error' ? T('Вход не выполнен') : { keys: T('Ключи приложения'), form: T('Введите данные с телефона'), key: T('Введите ключ восстановления') }[w] || T('Войдите с телефона'),
          steps, note, state: busy ? 'busy' : l.state, url: l.url, code: w === 'code' && l.state === 'wait' ? l.code : '',
          address: busy || ok || l.state === 'error' ? '' : l.address || window.SlimhubQr.shortUrl(l.url),
          status: ok ? (l.res && l.res.free != null ? T('свободно {x}', { x: size(l.res.free) }) : T('Подключено')) : key && s.busy ? T('Открываю копию…')
            : busy ? T('Запрашиваю код…') : l.state === 'error' ? l.status : w === 'code' ? T('Жду подтверждения на телефоне') : T('Жду данные с телефона') })}
        ${h.err}
        ${h.nav([ok || busy ? null : btn(T('Новый код'), l.state === 'error' ? 'btn go' : 'btn', () => again(app)),
            ok || w === 'code' || k === 'other' ? null : btn(T('Ввести на телевизоре'), 'btn', () => typeOnTv(app), s.busy),
            !ok && w === 'code' ? btn(T('Другие ключи'), 'btn', () => start(app, k, l.id, true)) : null],
          [h.cancel, h.prev, h.next ? btn(h.next.label, ok ? 'btn go' : 'btn', h.next.fn, !ok || s.busy, ok) : null])}`);
    }
    function renderTyped(app, h) {
      const s = st(app), v = s.values || {}, F = s.fields || [];
      const full = F.every(f => f.optional || (v[f.name] || '').trim());
      const send = () => { if (full) sendTyped(app); };
      return h.wrap(html`
        ${h.sub(T('Эти данные сохраняются на вашем сервере Slimhub, чтобы Фильмотека и копии могли пользоваться хранилищем.'))}
        <div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 24px; flex: none">
          ${F.map((f, i) => html`<label key=${f.name} style="display: flex; flex-direction: column; gap: 6px; font-size: 15px; color: #B4C0CC">${f.label}
            <input class="in" data-autofocus=${i ? null : 'true'} type=${f.secret ? 'password' : 'text'} autocomplete="off" spellcheck="false" placeholder=${f.placeholder || ''} value=${v[f.name] || ''}
              style="height: 52px; font-size: 18px" onInput=${e => o.set(app, { values: Object.assign({}, st(app).values, { [f.name]: e.target.value }) })}
              onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); send(); } }} />${f.hint ? html`<span style="font-size: 13px; color: #8B98A7">${f.hint}</span>` : null}</label>`)}
        </div>
        ${s.busy ? h.sub(T('Проверяю вход…')) : null}${h.err}
        ${h.nav(null, [h.cancel, h.prev, h.btn(T('Проверить и сохранить'), 'btn', send, s.busy || !full)])}`);
    }
    return { start, askKey, askPhone, askCode, poll, typeOnTv, sendTyped, render, renderTyped, again };
  }

  // ---------- окно «Хранилища» ----------
  const set = (app, patch, done) => {
    const from = (app.state.st || {}).step, moved = patch.step && patch.step !== from;
    if (moved && ['login'].includes(from)) call('phone-stop');
    app.setState(s => ({ st: Object.assign({}, s.st, patch) }), done);
    if (moved) focusStep(app);
  };
  function focusStep(app) {
    setTimeout(() => {
      const root = document.querySelector('[data-modal="stOpen"]');
      if (!root || app.state.stAsk) return;
      const el = root.querySelector('[data-autofocus]:not([disabled])') || root.querySelector('button:not([disabled]), input');
      if (el) el.focus();
    }, 40);
  }

  // Действие помощника: пока ждём ответ, повторное нажатие не срабатывает.
  function act(app, action, data, ok, bad) {
    if (app.state.st.busy) return;
    const at = app.state.st.step, my = app.stAct = (app.stAct || 0) + 1;
    set(app, { busy: true, err: '' }, () => call(action, data).then(r => {
      if (!app.state.stOpen || app.stAct !== my || !app.state.st.busy) return;
      if (app.state.st.step !== at) return set(app, { busy: false });
      set(app, { busy: false }, () => {
        if (r && r.ok) return ok(r);
        const err = (r && r.error) || T('ошибка');
        if (!bad || !bad(r || {}, err)) set(app, { err });
      });
    }));
  }

  const LG = Login({
    key: 'st', call, open: app => app.state.stOpen, set, act, steps: { login: 'login', key: 'login', typed: 'typed' },
    keys: app => ((app.state.st.info || {}).cloud || {}).keys || [], refresh: app => refresh(app), focus: focusStep,
    onKey: () => {}, typeKey: () => {}
  });

  // first: 'lib' — сразу мастер медиатеки (кнопка «Добавить хранилище» в Фильмотеке)
  function open(app, first) {
    clearInterval(app.stTimer);
    app.stTicks = 0; app.stScanning = false;
    const lib = first === 'lib';
    app.setState({ stOpen: true, stAsk: false, st: lib ? { step: 'lsrc', flow: 'lib', direct: true, cinema: true } : { step: 'home', flow: '' } }, () => refresh(app, true));
    app.stTimer = setInterval(() => tick(app), 2000);
  }
  // Добавление медиатеки идёт в лаунчере (storages.py, Adding): окно показывает ход, и его можно закрыть
  const running = st => st.step === 'lrun' && st.phase !== 'scan';
  function close(app) {
    if (running(app.state.st || {})) app.notify(T('Медиатека добавляется в фоне и появится в Фильмотеке сама'));
    stop(app);
    app.setState({ stOpen: false, stAsk: false });
  }
  function stop(app) {
    clearInterval(app.stTimer); app.stTimer = null;
    if ((app.state.st || {}).step === 'login') call('phone-stop');
  }

  function parent(st) {
    if (st.step === 'lfolder' && st.path) return 'up';
    return ({
      kind: st.flow === 'lib' ? 'lsrc' : 'home', login: st.flow === 'relogin' ? 'edit' : 'kind', typed: 'login', edit: 'home',
      lsrc: st.direct ? null : 'home', lfolder: 'lsrc', lopts: 'lfolder', lconfirm: 'lopts', ldone: st.direct ? null : 'home',
      lfail: 'lconfirm', libedit: 'home', cache: 'home'
    })[st.step];
  }
  function back(app) {
    if (app.state.stAsk) return app.setState({ stAsk: false });
    const st = app.state.st || {}, up = parent(st);
    if (up === 'up') return browse(app, st.path.split('/').slice(0, -1).join('/'));
    if (up === 'login') return LG.start(app, st.login.kind, st.login.id);
    if (up) set(app, { step: up, err: '', busy: false }); else close(app);
  }

  function refresh(app, check) {
    if (app.stScanning) return;
    app.stScanning = true;
    call('scan').then(r => {
      app.stScanning = false;
      if (!app.state.stOpen) return;
      if (!r || !r.ok) return set(app, { fatal: (r && r.error) || T('ошибка') });
      const first = !app.state.st.info;
      set(app, { info: r, fatal: '' }, first ? () => focusStep(app) : undefined);
      if (check) checkClouds(app, r);
    });
  }
  // Облака проверяются в фоне по одному: обращение к сети, а список нужен сразу.
  function checkClouds(app, info) {
    const ids = (info.storages || []).filter(s => s.cloud).map(s => s.id);
    const next = () => {
      const id = ids.shift();
      if (!id || !app.state.stOpen) return;
      call('check', { id }).then(r => {
        if (!app.state.stOpen) return;
        const inf = app.state.st.info;
        if (r && r.ok && inf) set(app, { info: Object.assign({}, inf, { storages: inf.storages.map(s => (s.id === id ? Object.assign({}, s, { state: r.state, free: r.free != null ? r.free : s.free, code: r.code }) : s)) }) });
        next();
      });
    };
    next();
  }

  function tick(app) {
    if (!app.state.stOpen) return stop(app);
    const st = app.state.st;
    app.stTicks += 1;
    if (st.step === 'login') LG.poll(app, app.stTicks);
    else if (st.step === 'lrun') runTick(app);
    else if (st.step === 'home' && app.stTicks % 5 === 0) refresh(app);
    else if (st.step === 'kind' && app.stTicks % 3 === 0) refresh(app);     // ждём, пока вставят диск
  }

  // ---------- мастер медиатеки ----------
  const storageOf = (info, id) => ((info && info.storages) || []).find(s => s.id === id);
  function startLib(app, sid) {
    set(app, { step: sid ? 'lfolder' : 'lsrc', flow: 'lib', sid: sid || null, path: '', dirs: null, folder: null, kind: 'movies', name: '', err: '' }, () => sid && browse(app, ''));
  }
  function browse(app, path) {
    const st = app.state.st, my = app.stBrowse = (app.stBrowse || 0) + 1;
    set(app, { step: 'lfolder', path, dirs: null, err: '', loading: true });
    call('browse', { id: st.sid, path }).then(r => {
      if (!app.state.stOpen || app.stBrowse !== my) return;
      set(app, r && r.ok ? { dirs: r.dirs, loading: false } : { dirs: [], loading: false, err: (r && r.error) || T('ошибка') }, () => focusStep(app));
    });
  }
  function pickFolder(app) {
    const st = app.state.st, s = storageOf(st.info, st.sid) || {};
    const last = st.path ? st.path.split('/').pop() : s.name;
    set(app, { step: 'lopts', folder: st.path, name: st.name || last, previews: !s.cloud, cachePlace: (st.info.cache || {}).place || 'system', cacheGb: (st.info.cache || {}).gb || 15 });
  }
  function toConfirm(app) {
    set(app, { step: 'lconfirm', jf: null }, () => call('jf-check').then(r => { if (app.state.stOpen) set(app, { jf: r && r.ok ? r : { state: 'none', error: (r && r.error) || T('ошибка') } }); }));
  }
  function startAdd(app) {
    const st = app.state.st, s = storageOf(st.info, st.sid) || {};
    const go = () => act(app, 'lib-add', { storage: st.sid, folder: st.folder, kind: st.kind, name: st.name.trim(), previews: !!st.previews },
      r => watch(app, r.id));
    if (s.cloud && !(st.info.cache || {}).set) act(app, 'cache', { place: st.cachePlace, gb: st.cacheGb }, go); else go();
  }
  const watch = (app, id, extra) => set(app, Object.assign({ step: 'lrun', lib: id, phase: 'job', job: null, kept: false, scan: null, err: '', since: Date.now() / 1000, sawRun: false }, extra || {}));
  function cancelAdd(app) {
    act(app, 'lib-remove', { id: app.state.st.lib }, () => { app.notify(T('Добавление отменено')); set(app, { step: 'home', flow: '' }); refresh(app); });
  }
  const retryAdd = (app, id, extra) => act(app, 'lib-retry', { id }, () => watch(app, id, extra));
  // Ход: задача помощника (подключение, Jellyfin) → медиатека в Jellyfin → сканирование.
  function runTick(app) {
    const st = app.state.st;
    if (app.stRunBusy) return;
    app.stRunBusy = true;
    const done = () => { app.stRunBusy = false; };
    if (st.phase === 'job' || st.phase === 'jf') {
      call('job').then(r => {
        done();
        const j = r && r.job, now = app.state.st, a = ((r && r.add) || {})[now.lib];
        if (!app.state.stOpen || now.step !== 'lrun' || !a || now.busy) return;
        const job = j && j.lib === now.lib ? j : now.job;
        if (a.phase === 'error') return set(app, { job, step: 'lfail', kept: !!a.kept, jfFail: !j || j.state !== 'error', err: a.error || T('ошибка') });
        if (a.phase === 'done') return set(app, { job, phase: 'scan', since: Math.max(now.since, a.ts || 0) - 2 });
        set(app, { job, phase: a.phase });
      });
    } else if (st.phase === 'scan') {
      call('jf-scan', { id: st.lib, since: st.since }).then(r => {
        done();
        const now = app.state.st;
        if (!app.state.stOpen || now.step !== 'lrun') return;
        if (!r || !r.ok) return set(app, { scanErr: (r && r.error) || '' });
        const age = Date.now() / 1000 - now.since, saw = now.sawRun || r.running;
        set(app, { scan: r, sawRun: saw });
        if (!r.running && (saw || age > 20)) set(app, { step: 'ldone', count: r.count }, () => refresh(app));
      });
    } else done();
  }
  // Обратно в Фильмотеку (её стол — 3, как у ярлыка «Кинотеатр»): запущенная просто покажется
  function openCinema(app) {
    close(app);
    S.call('open', { tile: { kind: 'app', target: 'slimhub-cinema', ws: 3 } });
  }

  // ---------- экраны ----------
  function render(app, ui) {
    const st = app.state.st || { step: 'home' }, info = st.info, step = st.step;
    const go = (s, extra) => set(app, Object.assign({ step: s, err: '' }, extra || {}));
    const sub = (t, c) => html`<span style=${'font-size: 14px; line-height: 1.4; color: ' + (c || GREY)}>${t}</span>`;
    const btn = (label, cls, fn, dis, af) => html`<button class=${cls || 'btn'} disabled=${!!dis} data-autofocus=${af ? 'true' : null} onClick=${fn} style="flex: none; height: 56px; padding: 0 28px; font-size: 18px">${label}</button>`;
    const cap = t => html`<span style="font: 700 14px Manrope, sans-serif; letter-spacing: .08em; text-transform: uppercase; color: #8B98A7; flex: none; margin-top: 4px">${t}</span>`;
    const opt = (title, subt, on, fn, af) => html`<button class=${'rcard' + (on ? ' sel' : '')} role="radio" aria-checked=${on ? 'true' : 'false'} data-autofocus=${af ? 'true' : null} onClick=${fn} style="min-height: 104px; justify-content: center">
      <span class="rchk"></span><span style="font: 800 21px Manrope, sans-serif">${title}</span>${sub(subt)}</button>`;
    const radio = (label, on, fn, dis) => html`<button class="btn" role="radio" aria-checked=${on ? 'true' : 'false'} disabled=${!!dis} onClick=${fn} style="display: inline-flex; align-items: center; justify-content: space-between">${label}</button>`;
    const pill = (label, on, fn, af) => html`<button class=${'pill' + (on ? ' on' : '')} aria-pressed=${on ? 'true' : 'false'} data-autofocus=${af ? 'true' : null} onClick=${fn}>${label}</button>`;
    const nav = (left, right) => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: auto 0 14px; flex: none">
      <div style="display: flex; gap: 12px; flex-wrap: wrap">${left}</div><div style="display: flex; gap: 12px">${right}</div></div>`;
    const cancel = btn(T('Отмена'), 'btn', () => close(app)), prev = btn(T('Назад'), 'btn', () => back(app));
    const err = st.err ? html`<span role="alert" style=${'font-size: 15px; color: ' + YELLOW}>${st.err}</span>` : null;
    const strip = (c, text, action) => html`<div data-nav-row style=${'display: flex; align-items: center; gap: 14px; padding: 12px 20px; border-radius: 14px; font-size: 16px; flex: none; border: 1px solid ' + c + '66; background: ' + c + '14'}>
      <span class="rled" style=${'background: ' + c + '; width: 12px; height: 12px'}></span><span style="flex: 1">${text}</span>${action || null}</div>`;
    const mini = o => html`<button class=${'rcard' + (o.sel ? ' sel' : '')} disabled=${!!o.dis} data-autofocus=${o.af ? 'true' : null} aria-pressed=${o.sel ? 'true' : 'false'} onClick=${o.fn}
      style="gap: 3px; padding: 11px 44px 11px 18px; min-height: 68px; border-radius: 16px">
      <span class="rchk" style="top: 50%; margin-top: -12px"></span>
      <span style="font: 700 18px Manrope, sans-serif">${o.title}</span>${o.note ? sub(o.note, o.noteColor) : null}</button>`;
    const panelHead = (t) => html`<span style="font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: #8B98A7">${t}</span>`;
    const group = (head, list, empty) => html`<div style="display: flex; flex-direction: column; gap: 9px; flex: none">${panelHead(head)}
      ${list && list.length ? html`<div data-nav-row style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px">${list}</div>` : sub(empty)}</div>`;
    const kv = (k, v) => html`<div class="rkv"><span style="color: #8B98A7">${k}</span><span style="font-weight: 600; text-align: right">${v}</span></div>`;
    const stateOf = s => ({ ok: [GREEN, T('подключено')], offline: [YELLOW, s.cloud ? T('нет связи') : T('диск не подключён')], login: [YELLOW, T('нужен вход')],
      error: [YELLOW, T('ошибка')], unknown: [GREY, T('проверяю…')] })[s.state] || [GREY, '—'];
    const adding = l => { const a = ((info || {}).add || {})[l.id]; return !l.jf && a && ['job', 'jf'].includes(a.phase) ? a : null; };
    const libState = l => adding(l) ? [GREY, T('добавляется…')] : l.state === 'ok' && !l.jf ? [YELLOW, T('ждёт Jellyfin')] : ({ ok: [GREEN, T('доступна')], connecting: [GREY, T('подключается…')], offline: [YELLOW, T('недоступна')], login: [YELLOW, T('нужен вход')],
      error: [YELLOW, l.message || T('ошибка')], off: [GREY, T('отключена')] })[l.state] || [GREY, '—'];
    const typeName = k => (k === 'tvshows' ? T('Сериалы') : T('Фильмы'));
    const where = l => (l.storageName || '') + (l.folder ? ' · ' + l.folder : '');

    const STEPS = [['lsrc', T('Хранилище')], ['lfolder', T('Папка')], ['lopts', T('Медиатека')], ['lconfirm', T('Подтверждение')], ['lrun', T('Выполнение')]];
    const stepper = () => {
      if (st.flow !== 'lib' || !['lsrc', 'kind', 'login', 'typed', 'lfolder', 'lopts', 'lconfirm', 'lrun', 'ldone', 'lfail'].includes(step)) return null;
      const at = { kind: 'lsrc', login: 'lsrc', typed: 'lsrc', ldone: 'lrun', lfail: 'lrun' }[step] || step;
      let cur = STEPS.findIndex(n => n[0] === at);
      if (step === 'ldone') cur = STEPS.length;
      return html`<div class="rsteps" style=${'--w: ' + (140 * STEPS.length) + 'px'}>${STEPS.map((n, i) => html`<span class=${'rst' + (i < cur ? ' dn' : i === cur ? ' cur' : '')}><b>${i < cur ? '✓' : i + 1}</b>${n[1]}</span>`)}</div>`;
    };
    const title = () => st.flow === 'lib' ? T('Медиатека из хранилища') : step === 'cache' ? T('Кэш облаков')
      : step === 'edit' ? ((storageOf(info, st.sid) || {}).name || T('Хранилище')) : step === 'libedit' ? ((((info || {}).libs || []).find(l => l.id === st.lid) || {}).name || T('Медиатека'))
      : ['kind', 'login', 'typed'].includes(step) ? T('Подключить хранилище') : T('Хранилища');
    const wrap = body => html`
  <div class="rwiz" data-modal="stOpen" role="dialog" aria-label=${title()}>
    <div class="rtop"><h2>${title()}</h2>${stepper()}</div>
    <div class="rbody">${body}</div>
    <div class="rfoot"><span><kbd>← → ↑ ↓</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('подтвердить')}</span>
      <span><kbd>Back</kbd>${running(st) ? T('закрыть') : T('назад')}</span></div>
  </div>
  ${app.state.stAsk ? askModal() : null}`;

    // ---------- подтверждение удаления ----------
    const askModal = () => {
      const a = app.state.stAsk, s = storageOf(info, st.sid) || {}, lib = ((info || {}).libs || []).find(l => l.id === st.lid) || {};
      const libs = ((info || {}).libs || []).filter(l => l.storage === s.id);
      const isLib = a === 'libremove';
      const no = () => app.setState({ stAsk: false });
      const yes = () => {
        app.setState({ stAsk: false });
        if (isLib) act(app, 'lib-remove', { id: lib.id }, () => { app.notify(T('Медиатека убрана из Фильмотеки')); go('home'); refresh(app); });
        else act(app, 'remove', { id: s.id }, () => { app.notify(T('Хранилище удалено')); go('home'); refresh(app); });
      };
      const text = isLib ? T('Медиатека «{x}» исчезнет из Jellyfin и Фильмотеки. Файлы в хранилище останутся.', { x: lib.name })
        : (libs.length ? T('Из Jellyfin и Фильмотеки исчезнут медиатеки: {x}.', { x: libs.map(l => l.name).join(', ') }) + ' ' : '')
          + (s.cloud ? T('Вход в облако забудется. Файлы в облаке останутся.') : T('Диск отключится. Файлы на нём останутся.'));
      return html`
  <div data-modal="stAsk" role="alertdialog" aria-modal="true" aria-label=${isLib ? T('Убрать медиатеку?') : T('Удалить хранилище?')} style="position: absolute; inset: 0; background: rgba(0,0,0,.72); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div class="rpanel" style="width: 640px; gap: 16px">
      <span style="font: 800 26px Manrope, sans-serif">${isLib ? T('Убрать медиатеку?') : T('Удалить хранилище?')}</span>
      <span style="font-size: 16px; line-height: 1.5">${text}</span>
      <div data-nav-row style="display: flex; justify-content: flex-end; gap: 12px">${btn(T('Отмена'), 'btn', no, false, true)}${btn(isLib ? T('Убрать') : T('Удалить'), 'btn', yes)}</div>
    </div>
  </div>`;
    };
    const ask = what => app.setState({ stAsk: what }, () => setTimeout(() => { const el = document.querySelector('[data-modal="stAsk"] [data-autofocus]'); if (el) el.focus(); }, 60));

    if (st.fatal) return wrap(html`${strip(YELLOW, st.fatal)}${nav(null, btn(T('Закрыть'), 'btn', () => close(app), false, true))}`);
    if (!info) return wrap(html`${sub(T('Читаю хранилища…'))}`);

    // ---------- главный экран ----------
    if (step === 'home') {
      const stores = info.storages || [], libs = info.libs || [];
      const bad = libs.filter(l => ['offline', 'login', 'error'].includes(l.state));
      const cache = info.cache || {};
      const head = !stores.length ? html`<div class="rpanel" style="min-height: 210px; box-sizing: border-box; justify-content: center; gap: 12px; flex: none; margin-top: 8px">
          <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#8B98A7" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 18a4 4 0 0 1-.5-7.97A5.5 5.5 0 0 1 17 8.5a4.5 4.5 0 0 1 .5 9z"/></svg>
          <span style="font: 800 22px Manrope, sans-serif">${T('Хранилищ пока нет')}</span>
          <span style="font-size: 16px; line-height: 1.45">${T('Подключите облако, сервер или диск — и добавьте папку с фильмами в Фильмотеку.')}</span></div>`
        : bad.length ? strip(YELLOW, T('Недоступно медиатек: {n}. Фильмы из них не откроются, пока хранилище не вернётся.', { n: bad.length }))
        : strip(GREEN, T('Хранилищ: {a}. Медиатек в Фильмотеке: {b}.', { a: stores.length, b: libs.length }));
      const used = s => [s.backup ? T('Резервные копии') : null, s.libs.length ? T('Фильмотека: {n}', { n: s.libs.length }) : null].filter(Boolean).join(', ') || '—';
      const cols = 'grid-template-columns: minmax(0,1.4fr) 140px minmax(0,1fr) 220px 130px; min-height: 56px';
      return wrap(html`
        ${head}
        ${cache.low ? strip(YELLOW, T('Мало места для кэша облаков: выделено {x}. Освободите место или уменьшите кэш.', { x: cache.gb + ' ' + T('ГБ') }),
          html`<button class="btn" onClick=${() => go('cache', { cachePlace: cache.place, cacheGb: cache.gb })} style="flex: none; height: 40px">${T('Кэш облаков')}</button>`) : null}
        ${stores.length ? html`<div class="rtbl">
          <div class="rtr th" style="grid-template-columns: minmax(0,1.4fr) 140px minmax(0,1fr) 220px 130px"><span>${T('Хранилище')}</span><span>${T('Свободно')}</span><span>${T('Используется')}</span><span>${T('Состояние')}</span><span></span></div>
          ${stores.map((s, i) => { const c = stateOf(s); return html`<div class="rtr" data-nav-row style=${cols}>
            <span style="font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${s.name}<br/><span style="font-weight: 400; font-size: 13px; color: #8B98A7">${kindName(s.kind)}</span></span>
            <span>${size(s.free)}</span><span style="font-size: 14px">${used(s)}</span>
            <span style="display: flex; align-items: center; gap: 8px"><span class="rled" style=${'background: ' + c[0]}></span><span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${c[1]}</span></span>
            <button class="btn" onClick=${() => go('edit', { sid: s.id, newName: s.name })}>${s.state === 'login' ? T('Войти') : T('Изменить')}</button>
          </div>`; })}</div>` : null}
        ${libs.length ? html`<div class="rtbl">
          <div class="rtr th" style="grid-template-columns: minmax(0,1.2fr) minmax(0,1.2fr) 120px 220px 130px"><span>${T('Медиатека Фильмотеки')}</span><span>${T('Откуда')}</span><span>${T('Тип')}</span><span>${T('Состояние')}</span><span></span></div>
          ${libs.map(l => { const c = libState(l); return html`<div class="rtr" data-nav-row style="grid-template-columns: minmax(0,1.2fr) minmax(0,1.2fr) 120px 220px 130px; min-height: 52px">
            <span style="font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${l.name}</span>
            <span style="font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${where(l)}</span><span>${typeName(l.kind)}</span>
            <span style="display: flex; align-items: center; gap: 8px"><span class="rled" style=${'background: ' + c[0]}></span><span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap" title=${c[1]}>${c[1]}</span></span>
            <button class="btn" onClick=${() => (adding(l) ? watch(app, l.id, { flow: 'lib', name: l.name }) : go('libedit', { lid: l.id }))}>${adding(l) ? T('Ход') : T('Изменить')}</button>
          </div>`; })}</div>` : null}
        ${err}
        ${nav([btn(T('Подключить хранилище'), 'btn', () => go('kind', { flow: 'add', pick: null })),
            stores.length ? btn(T('Добавить в Фильмотеку'), 'btn', () => startLib(app)) : null,
            btn(T('Кэш облаков'), 'btn', () => go('cache', { cachePlace: cache.place || 'system', cacheGb: cache.gb || 15 }))],
          btn(T('Закрыть'), 'btn', () => close(app), false, true))}`);
    }

    // ---------- подключить: диск или облако ----------
    if (step === 'kind') {
      const c = info.cloud || {}, have = c.kinds || [], keys = c.keys || [];
      const disks = info.disks || [];
      const pick = st.pick;
      const one = (k, i) => mini({ title: kindName(k), sel: pick === k, dis: !have.includes(k), af: !disks.length && !i,
        note: !have.includes(k) ? T('Нет в установленном rclone') : BY_CODE.includes(k) && !keys.includes(k) ? T('Вход с телефона, свои ключи') : cloudNote(k), fn: () => set(app, { pick: k }) });
      const disk = d => mini({ title: d.name, sel: pick === 'disk:' + d.uuid, af: disks[0] === d,
        note: (d.usb ? T('USB-диск') : T('Диск')) + ' · ' + d.fstype + ' · ' + size(d.size), fn: () => set(app, { pick: 'disk:' + d.uuid }) });
      const nextFn = () => {
        if (!pick) return;
        if (pick.startsWith('disk:')) return act(app, 'disk-add', { uuid: pick.slice(5) }, r => afterAdd(app, r.id));
        LG.start(app, pick);
      };
      return wrap(html`
        ${group(T('Диски'), disks.map(disk), T('Свободный диск появится здесь, когда вы его подключите. Диск не форматируется и подключается только для чтения.'))}
        ${c.rclone ? html`${group(T('Вход по QR-коду'), ['onedrive', 'yandex'].map(one))}${group(T('Адрес и пароль или ключ'), ADD_KINDS.slice(2).map((k, i) => one(k, i + 2)))}`
          : strip(GREY, T('Для облаков нужна программа rclone: sudo ./install.sh'))}
        ${sub(T('Google Drive пока не подходит для Фильмотеки: Slimhub видит в нём только свои файлы.'))}
        ${err}
        ${nav(null, [cancel, prev, btn(T('Далее'), 'btn', nextFn, !pick || st.busy)])}`);
    }
    if (step === 'login') {
      const l = st.login || {};
      return LG.render(app, { ui, btn, nav, err, wrap, cancel, prev, sub,
        next: { label: st.flow === 'relogin' ? T('Готово') : T('Далее'), fn: () => afterAdd(app, (l.res || {}).id) } });
    }
    if (step === 'typed') return LG.renderTyped(app, { btn, nav, err, wrap, cancel, prev, sub });

    // ---------- хранилище ----------
    if (step === 'edit') {
      const s = storageOf(info, st.sid);
      if (!s) return wrap(html`${sub(T('Хранилище не найдено'))}${nav(null, prev)}`);
      const c = stateOf(s), libs = (info.libs || []).filter(l => l.storage === s.id);
      const name = (st.newName || '').trim();
      return wrap(html`
        <div class="rpanel" style="flex: none">
          ${kv(T('Вид'), kindName(s.kind))}${kv(T('Состояние'), html`<span style=${'color: ' + c[0]}>● ${c[1]}</span>`)}
          ${kv(T('Свободно'), size(s.free))}
          ${kv(T('Резервные копии'), s.backup ? T('да') : T('нет'))}
          ${kv(T('Медиатеки Фильмотеки'), libs.length ? libs.map(l => l.name).join(', ') : T('нет'))}
        </div>
        <div data-nav-row style="display: flex; gap: 12px; align-items: center; flex: none">
          <label style="flex: 1; display: flex; flex-direction: column; gap: 6px; font-size: 15px; color: #B4C0CC">${T('Название')}
            <input class="in" data-autofocus=${s.state === 'login' ? null : 'true'} autocomplete="off" spellcheck="false" value=${st.newName || ''} style="height: 52px; font-size: 18px"
              onInput=${e => set(app, { newName: e.target.value })} onKeyDown=${e => { if (e.key === 'Enter' && name && name !== s.name) { e.preventDefault(); act(app, 'rename', { id: s.id, name }, () => { app.notify(T('Сохранено')); refresh(app); }); } }} /></label>
          ${btn(T('Сохранить'), 'btn', () => act(app, 'rename', { id: s.id, name }, () => { app.notify(T('Сохранено')); refresh(app); }), !name || name === s.name || st.busy)}
        </div>
        ${s.backup ? sub(T('В это хранилище идут резервные копии: удалить его можно после того, как вы уберёте его в окне «Резервные копии».')) : null}
        ${err}
        ${nav([s.cloud ? btn(T('Войти снова'), s.state === 'login' ? 'btn go' : 'btn', () => { set(app, { flow: 'relogin' }); LG.start(app, s.kind, s.id); }, false, s.state === 'login') : null,
            NO_LIB.includes(s.kind) ? null : btn(T('Добавить в Фильмотеку'), 'btn', () => startLib(app, s.id)),
            btn(T('Удалить'), 'btn', () => ask('remove'), s.backup)],
          [prev])}`);
    }

    // ---------- мастер медиатеки: хранилище ----------
    if (step === 'lsrc') {
      const stores = info.storages || [];
      const list = stores.map((s, i) => mini({ title: s.name, sel: st.sid === s.id, af: i === 0, dis: NO_LIB.includes(s.kind),
        note: NO_LIB.includes(s.kind) ? T('Пока не подходит для Фильмотеки') : kindName(s.kind) + (s.state === 'ok' ? '' : ' · ' + stateOf(s)[1]),
        noteColor: s.state === 'login' || s.state === 'offline' ? YELLOW : null, fn: () => set(app, { sid: s.id }) }));
      list.push(mini({ title: T('Подключить новое'), sel: false, af: !stores.length, note: T('Облако, сервер или диск'), fn: () => go('kind', { pick: null }) }));
      return wrap(html`
        ${sub(T('Откуда Фильмотеке брать фильмы или сериалы. Папка подключается только для чтения: в хранилище ничего не меняется.'))}
        ${group(T('Хранилища'), list)}
        ${err}
        ${nav(null, [cancel, st.direct ? null : prev, btn(T('Далее'), 'btn', () => browse(app, ''), !st.sid || NO_LIB.includes((storageOf(info, st.sid) || {}).kind))])}`);
    }

    // ---------- мастер медиатеки: папка ----------
    if (step === 'lfolder') {
      const s = storageOf(info, st.sid) || {}, dirs = st.dirs;
      const crumbs = [s.name].concat(st.path ? st.path.split('/') : []).join(' / ');
      return wrap(html`
        ${sub(T('Выберите папку с фильмами или сериалами. OK — открыть папку, Back — на уровень выше.'))}
        <div style="font: 700 20px Manrope, sans-serif; flex: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${crumbs}</div>
        <div class="rtbl" style="flex: 1 1 auto; min-height: 120px; overflow-y: auto">
          ${dirs == null ? html`<div class="rtr" style="grid-template-columns: 1fr">${T('Читаю папки…')}</div>`
            : !dirs.length ? html`<div class="rtr" style="grid-template-columns: 1fr; color: #8B98A7">${T('Вложенных папок нет.')}</div>`
            : dirs.map((d, i) => html`<button class="rtr" data-nav-row data-autofocus=${i === 0 ? 'true' : null} onClick=${() => browse(app, (st.path ? st.path + '/' : '') + d)}
                style="grid-template-columns: 1fr auto; width: 100%; background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; border-left: none; border-right: none; border-bottom: none; min-height: 46px">
                <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">📁 ${d}</span><span style="color: #8B98A7">›</span></button>`)}
        </div>
        ${err}
        ${nav(st.path ? btn(T('Наверх'), 'btn', () => browse(app, st.path.split('/').slice(0, -1).join('/'))) : null,
          [cancel, btn(T('Назад'), 'btn', () => go('lsrc')), btn(st.path ? T('Выбрать эту папку') : T('Выбрать корень'), 'btn go', () => pickFolder(app), dirs == null || st.busy, dirs != null && !dirs.length)])}`);
    }

    // ---------- мастер медиатеки: тип, название, превью, кэш ----------
    if (step === 'lopts') {
      const s = storageOf(info, st.sid) || {}, cache = info.cache || {};
      const places = cache.places || [{ id: 'system' }];
      const name = (st.name || '').trim();
      const taken = (info.libs || []).some(l => l.name.toLocaleLowerCase() === name.toLocaleLowerCase());
      return wrap(html`
        <div data-nav-row style="display: flex; align-items: center; gap: 12px; flex: none">
          <span style="font-size: 16px; min-width: 220px">${T('Что в папке')}</span>
          ${radio(T('Фильмы'), st.kind === 'movies', () => set(app, { kind: 'movies' }))}${radio(T('Сериалы'), st.kind === 'tvshows', () => set(app, { kind: 'tvshows' }))}
        </div>
        <label data-nav-row style="display: flex; align-items: center; gap: 12px; flex: none; font-size: 16px">
          <span style="min-width: 220px">${T('Название в Фильмотеке')}</span>
          <input class="in" data-autofocus="true" autocomplete="off" spellcheck="false" value=${st.name || ''} style="height: 52px; font-size: 18px; flex: 1"
            onInput=${e => set(app, { name: e.target.value })} /></label>
        ${taken ? sub(T('Медиатека с таким названием уже есть'), YELLOW) : null}
        <div data-nav-row style="display: flex; align-items: center; gap: 12px; flex: none">
          <span style="font-size: 16px; min-width: 220px">${T('Превью при перемотке')}</span>
          ${radio(T('Включить'), !!st.previews, () => set(app, { previews: true }))}${radio(T('Не делать'), !st.previews, () => set(app, { previews: false }))}
        </div>
        ${sub(s.cloud ? T('Для превью и картинок глав Jellyfin читает каждый файл целиком. Для облака это большой трафик и риск упереться в лимиты, поэтому по умолчанию выключено.')
          : T('Для превью и картинок глав Jellyfin один раз читает каждый файл целиком: первое сканирование будет дольше.'))}
        ${s.cloud && !cache.set ? html`
          <div data-nav-row style="display: flex; align-items: center; gap: 12px; flex: none">
            <span style="font-size: 16px; min-width: 220px">${T('Кэш облака')}</span>
            ${places.map(p => radio(p.id === 'media' ? T('Диск медиатеки') : T('Системный диск'), st.cachePlace === p.id, () => set(app, { cachePlace: p.id })))}
          </div>
          <div data-nav-row style="display: flex; align-items: center; gap: 8px; flex: none">
            <span style="font-size: 16px; min-width: 228px">${T('Размер кэша')}</span>
            ${[10, 15, 20].map(n => pill(n + ' ' + T('ГБ'), st.cacheGb === n, () => set(app, { cacheGb: n })))}
          </div>
          ${sub(T('Сюда ложатся уже просмотренные части фильмов: перемотка и повторный просмотр не качают их снова. Изменить можно в «Кэш облаков».'))}` : null}
        ${err}
        ${nav(null, [cancel, prev, btn(T('Далее'), 'btn', () => toConfirm(app), !name || name.length > 60 || taken)])}`);
    }

    // ---------- мастер медиатеки: подтверждение ----------
    if (step === 'lconfirm') {
      const s = storageOf(info, st.sid) || {}, jf = st.jf, j = info.jellyfin || {}, cache = info.cache || {};
      const ok = jf && jf.state === 'ok' && j.installed && !j.custom;
      const jfLine = !jf ? strip(GREY, T('Проверяю вход в Jellyfin…'))
        : !j.installed ? strip(YELLOW, T('Jellyfin не установлен в Runtipi. Установите его в «Приложениях» Runtipi.'))
        : jf.state === 'ok' ? strip(GREEN, T('Jellyfin: вход администратора «{x}».', { x: jf.user || '' }))
        : strip(YELLOW, jf.error || T('ошибка'));
      return wrap(html`
        <div class="rpanel" style="flex: none">
          ${kv(T('Хранилище'), s.name + ' · ' + kindName(s.kind))}${kv(T('Папка'), st.folder || T('корень'))}
          ${kv(T('Тип'), typeName(st.kind))}${kv(T('Название в Фильмотеке'), (st.name || '').trim())}
          ${kv(T('Превью при перемотке'), st.previews ? T('включены') : T('не делать'))}
          ${s.cloud ? kv(T('Кэш облака'), (cache.set ? cache.gb : st.cacheGb) + ' ' + T('ГБ') + ' · ' + ((cache.set ? cache.place : st.cachePlace) === 'media' ? T('диск медиатеки') : T('системный диск'))) : null}
        </div>
        ${jfLine}
        ${j.custom ? strip(YELLOW, T('У Jellyfin свой user-config в Runtipi: добавьте в него том из system/runtipi/user-config-jellyfin.yml.')) : null}
        ${j.installed && !j.volume && !j.custom ? strip(YELLOW, T('Jellyfin перезапустится один раз, чтобы увидеть хранилища: просмотр на других устройствах прервётся примерно на минуту. Дальше новые медиатеки — без перезапуска.')) : null}
        ${err}
        ${nav(null, [cancel, prev, btn(T('Добавить'), 'btn go', () => startAdd(app), !ok || st.busy, ok)])}`);
    }

    // ---------- мастер медиатеки: ход ----------
    if (step === 'lrun' || step === 'ldone' || step === 'lfail') {
      const j = st.job || {}, js = id => ((j.steps || []).find(x => x.id === id) || {});
      const mount = js('mount'), jfs = js('jellyfin');
      const ph = st.phase, done = step === 'ldone', fail = step === 'lfail';
      const stat = (s, active) => s === 'ok' ? 'ok' : s === 'error' ? 'error' : active ? 'run' : 'wait';
      const scan = st.scan || {};
      const rows = [
        [T('Подключение хранилища'), stat(mount.status, ph === 'job' && mount.status === 'run'), mount.status === 'run' ? T('Проверяю доступ к папке') : ''],
        [jfs.restart ? T('Перезапуск Jellyfin') : T('Jellyfin видит хранилище'), stat(jfs.status, jfs.status === 'run'),
          jfs.manual && jfs.status === 'run' ? T('Не получилось перезапустить автоматически. Перезапустите Jellyfin в Runtipi: «Остановить», затем «Запустить». Жду…')
            : jfs.restart && jfs.status === 'run' ? T('Около минуты') : ''],
        [T('Медиатека в Jellyfin'), ph === 'scan' || done ? 'ok' : fail && st.jfFail ? 'error' : ph === 'jf' ? 'run' : 'wait', ''],
        [T('Сканирование'), done ? 'ok' : ph === 'scan' ? 'run' : 'wait',
          ph === 'scan' || done ? (scan.progress != null && !done ? Math.round(scan.progress) + ' % · ' : '') + T('найдено: {n}', { n: done ? st.count : scan.count || 0 }) : '']
      ];
      const icon = s => html`<span style=${'flex: none; width: 26px; height: 26px; border-radius: 50%; box-sizing: border-box; display: flex; align-items: center; justify-content: center; font: 700 13px Manrope, sans-serif; '
        + (s === 'ok' ? 'background: #4ADE80; color: #06210F' : s === 'error' ? 'background: #FFE600; color: #1A1600' : s === 'run' ? 'border: 2px solid #38BDF8; color: #38BDF8' : 'border: 1px solid rgba(255,255,255,.3); color: #8B98A7')}>${s === 'ok' ? '✓' : s === 'error' ? '!' : s === 'run' ? '…' : ''}</span>`;
      return wrap(html`
        ${done ? strip(GREEN, T('Готово. В медиатеке «{x}» найдено: {n}.', { x: (st.name || '').trim(), n: st.count }))
          : fail ? strip(YELLOW, st.err || T('ошибка'))
          : ph === 'scan' ? strip(GREEN, T('Медиатека добавлена. Jellyfin сканирует папку: окно можно закрыть, медиатека появится в Фильмотеке сама.'))
          : strip(GREY, jfs.status === 'run' ? (jfs.restart ? T('Перезапуск Jellyfin') : T('Jellyfin видит хранилище')) + '…' : T('Подключаю хранилище…'))}
        ${!done && !fail && ph !== 'scan' ? sub(T('Окно можно закрыть: медиатека появится в Фильмотеке сама.')) : null}
        ${fail && st.kept ? sub(T('Медиатека сохранена. Slimhub повторит попытку сам, как только Jellyfin будет готов.')) : null}
        ${err && !fail ? err : null}
        <div class="rpanel" style="flex: none; gap: 16px">
          ${rows.map(r => html`<div style="display: flex; gap: 14px; align-items: flex-start">${icon(r[1])}
            <div style="display: flex; flex-direction: column; gap: 3px"><span style="font-weight: 600">${r[0]}</span>${r[2] ? sub(r[2], r[2].startsWith(T('Не получилось')) ? YELLOW : null) : null}</div></div>`)}
        </div>
        ${nav(null, done ? [st.cinema ? btn(T('Открыть Фильмотеку'), 'btn go', () => openCinema(app), false, true) : null, btn(T('Готово'), st.cinema ? 'btn' : 'btn go', () => (st.direct ? close(app) : go('home', { flow: '' })), false, !st.cinema)]
          : fail && st.kept ? [btn(T('Убрать'), 'btn', () => cancelAdd(app), st.busy), btn(T('Повторить'), 'btn', () => retryAdd(app, st.lib), st.busy), btn(T('Закрыть'), 'btn', () => close(app), false, true)]
          : fail ? [cancel, prev]
          : ph === 'scan' ? [btn(T('Закрыть'), 'btn', () => close(app), false, true)]
          : [btn(T('Отменить'), 'btn', () => cancelAdd(app), st.busy), btn(T('Закрыть'), 'btn', () => close(app), false, true)])}`);
    }

    // ---------- медиатека ----------
    if (step === 'libedit') {
      const l = (info.libs || []).find(x => x.id === st.lid);
      if (!l) return wrap(html`${sub(T('Медиатека не найдена'))}${nav(null, prev)}`);
      const c = libState(l);
      const prevOn = st.prevOn != null ? st.prevOn : !!l.previews;
      return wrap(html`
        <div class="rpanel" style="flex: none">
          ${kv(T('Откуда'), where(l))}${kv(T('Тип'), typeName(l.kind))}
          ${kv(T('Состояние'), html`<span style=${'color: ' + c[0]}>● ${c[1]}</span>`)}
          ${kv(T('Папка в Jellyfin'), l.path)}
        </div>
        <div data-nav-row style="display: flex; align-items: center; gap: 12px; flex: none">
          <span style="font-size: 16px; min-width: 220px">${T('Превью при перемотке')}</span>
          ${radio(T('Включить'), prevOn, () => act(app, 'lib-previews', { id: l.id, on: true }, () => set(app, { prevOn: true })), false)}
          ${radio(T('Не делать'), !prevOn, () => act(app, 'lib-previews', { id: l.id, on: false }, () => set(app, { prevOn: false })), false)}
        </div>
        ${!l.jf && l.state === 'ok' ? strip(YELLOW, (((info.add || {})[l.id] || {}).error) || T('Медиатека ещё не появилась в Jellyfin.'),
          html`<button class="btn" disabled=${!!st.busy} onClick=${() => retryAdd(app, l.id, { flow: 'lib', name: l.name })} style="flex: none; height: 40px">${T('Повторить')}</button>`) : null}
        ${err}
        ${nav([btn(T('Убрать из Фильмотеки'), 'btn', () => ask('libremove'))], [prev])}`);
    }

    // ---------- кэш облаков ----------
    if (step === 'cache') {
      const cache = info.cache || {}, places = cache.places || [{ id: 'system' }];
      const freeOf = id => (places.find(p => p.id === id) || {}).free;
      return wrap(html`
        ${sub(T('Облака подключаются через кэш на диске сервера: туда ложатся уже просмотренные части фильмов, и перемотка не качает их снова. Размер делится между медиатеками из облаков.'))}
        ${cap(T('Где хранить'))}
        <div data-nav-row style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; flex: none">
          ${places.map((p, i) => opt(p.id === 'media' ? T('Диск медиатеки') : T('Системный диск'), T('свободно {x}', { x: size(p.free) }), st.cachePlace === p.id, () => set(app, { cachePlace: p.id }), i === 0))}
        </div>
        ${cap(T('Размер кэша'))}
        <div data-nav-row style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px; flex: none">
          ${[10, 15, 20].map(n => opt(n + ' ' + T('ГБ'), n === 15 ? T('обычно хватает') : n === 10 ? T('меньше места') : T('больше места'), st.cacheGb === n, () => set(app, { cacheGb: n })))}
        </div>
        ${cache.used ? sub(T('Сейчас занято: {x}', { x: size(cache.used) })) : null}
        ${freeOf(st.cachePlace) != null && freeOf(st.cachePlace) < st.cacheGb * 1e9 ? strip(YELLOW, T('На этом диске меньше {x} свободно: кэш не поместится целиком.', { x: st.cacheGb + ' ' + T('ГБ') })) : null}
        ${err}
        ${nav(null, [prev, btn(T('Сохранить'), 'btn go', () => act(app, 'cache', { place: st.cachePlace, gb: st.cacheGb }, () => { app.notify(T('Сохранено')); go('home'); refresh(app); }),
          st.busy || (st.cachePlace === cache.place && st.cacheGb === cache.gb))])}`);
    }
    return wrap(html`${nav(null, prev)}`);
  }

  // После подключения: в мастере медиатеки — сразу выбор папки, иначе — к списку.
  function afterAdd(app, id) {
    const st = app.state.st;
    refresh(app);
    if (st.flow === 'relogin') { app.notify(T('Вход выполнен')); return set(app, { step: 'edit', flow: '' }); }
    if (st.flow === 'lib' && id) { set(app, { sid: id }); return call('scan').then(r => { if (r && r.ok) set(app, { info: r }, () => browse(app, '')); }); }
    app.notify(T('Хранилище подключено'));
    set(app, { step: 'home', flow: '' });
  }

  // Строка в «Настройки → Диски и копии → Хранилище»
  function settingsRow(app, colors) {
    const h = (app.state.stats && app.state.stats.stores) || null;
    if (!h) return null;
    const c = h.problems ? colors.YELLOW : h.count ? colors.GREEN : colors.GREY;
    const t = h.problems ? T('недоступно: {n}', { n: h.problems }) : h.count ? T('подключено: {n}', { n: h.count }) : T('не настроено');
    return html`<button class="btn" data-nav aria-haspopup="dialog" onClick=${() => open(app)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
      <span>${T('Хранилища')}</span><span style=${'color: ' + c}>● ${t} ›</span></button>`;
  }

  window.SlimhubStorage = { open, render, back, stop, close, Login, kindName, settingsRow, BY_CODE };
})();
