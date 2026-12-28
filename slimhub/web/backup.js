/* Slimhub — окно «Резервные копии»: настройка, ход копирования, восстановление.
 * Построено так же, как мастер «Диски и RAID» (классы .rwiz из app.css). Всё, что требует прав root,
 * делает помощник slimhub-backup: сюда приходит только его состояние (команда backup).
 * app — компонент лаунчера; состояние окна — app.state.bk, открыто ли окно — app.state.bkOpen.
 */
(function () {
  'use strict';
  const { html } = window.htmPreact;
  const S = window.Slimhub;
  const I = window.SlimhubIcons;
  const { T } = window.SlimhubI18n;

  const GREEN = '#4ADE80', YELLOW = '#FFE600', GREY = '#8B98A7';
  const LOCALES = { en: 'en-US', ru: 'ru-RU', de: 'de-DE' };
  const locale = () => LOCALES[window.SlimhubI18n.lang] || 'ru-RU';
  const call = (action, data) => S.call('backup', { action, data: data || {} });

  const GROUPS = ['sys', 'photo', 'film', 'music', 'rest', 'raids'];
  // Дополнительные массивы: группа есть, только если они есть; на сам такой массив его же данные не копируются
  const groupsOf = (info, dest) => GROUPS.filter(g => g !== 'raids' || ((info || {}).raids || []).some(n => !dest || dest.cloud || dest.name !== n));
  const groupName = g => ({ sys: T('Настройки и программы'), photo: T('Фото и видео (Immich)'), film: T('Фильмы и сериалы'), music: T('Музыка'), rest: T('Остальные файлы'), raids: T('Дополнительные массивы') })[g];
  const freqName = f => ({ daily: T('Ежедневно'), weekly: T('Еженедельно'), monthly: T('Ежемесячно'), off: T('Не копировать') })[f];
  const kindName = k => ({ raid: T('Диски RAID'), raid2: T('Второй RAID'), usb: T('USB-диск'), google: 'Google Drive', onedrive: 'OneDrive', yandex: T('Яндекс Диск'),
    webdav: 'Nextcloud / WebDAV', sftp: 'SFTP', s3: 'S3', b2: 'Backblaze B2', mega: 'MEGA', other: T('Другое облако') })[k] || k;
  // Облака: вход по коду (нужны свои ключи приложения, один раз) или адрес и пароль. Поля и подписи — у лаунчера (slimhub/backup.py).
  const BY_CODE = ['google', 'onedrive', 'yandex'];
  const CLOUDS = BY_CODE.concat(['webdav', 'sftp', 's3', 'b2', 'mega', 'other']);
  const isCloud = k => CLOUDS.includes(k);
  // MEGA в выборе хранилища не показываем; уже подключённое назначение MEGA продолжает работать
  const PICK = CLOUDS.filter(k => k !== 'mega');
  const cloudNote = k => ({ webdav: T('Адрес, логин, пароль'), sftp: T('Сервер по SSH'), s3: T('Ключи доступа'), b2: T('Ключи доступа'), mega: T('Почта и пароль'),
    other: T('Настройка rclone, в т. ч. Dropbox') })[k] || T('Вход с телефона');
  const DEFAULT_FREQ = { sys: 'daily', photo: 'weekly', film: 'off', music: 'off', rest: 'monthly', raids: 'off' };

  const size = n => {
    if (n == null) return '…';
    const f = (v, d) => v.toLocaleString(locale(), { maximumFractionDigits: d });
    if (n >= 1e12) return f(n / 1e12, 1) + ' ' + T('ТБ');
    if (n >= 1e9) return f(n / 1e9, n < 1e10 ? 1 : 0) + ' ' + T('ГБ');
    return f(Math.max(n ? 1 : 0, Math.round(n / 1e6)), 0) + ' ' + T('МБ');
  };
  const when = ts => (ts ? new Date(ts * 1000).toLocaleString(locale(), { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }) : '—');

  // Назначение в уведомлении и строке состояния
  const destName = d => (!d.name || d.name === kindName(d.kind) ? kindName(d.kind) : kindName(d.kind) + ' · ' + d.name);
  const amount = (kind, done, total) => (total ? T(isCloud(kind) ? 'Выгружено {a} из {b}' : 'Скопировано {a} из {b}', { a: size(done), b: size(total) }) : '');
  const loaded = r => (r.total ? T('Загружено {a} из {b}', { a: size(r.done), b: size(r.total) }) : '');
  // Эти ошибки повтором не исправить: кнопка ведёт в окно, где есть вход и настройки
  const FIX = ['cloud_login', 'cloud_hostkey', 'wrong_key', 'repo_other_key', 'repo_unsafe', 'repo_damaged', 'dest_storage'];
  const sentence = list => list.filter(Boolean).map(x => x.replace(/\.$/, '') + '.').join(' ');

  // «Требует внимания»: прерванные копии и восстановление, которые сами сейчас не продолжатся.
  // Пока ждём сеть или диск и повторяем попытки, здесь пусто; продолжилось — пункт пропадает сам.
  function attention(app, bh) {
    if (bh.busy) return [];
    const stopWarn = T('«Продолжить» остановит программы на несколько минут.');
    const out = (bh.problems || []).filter(p => !(p.state === 'paused' && bh.running)).map(p => {
      const x = destName(p), cont = p.state !== 'absent' && !(p.state === 'user' && FIX.includes(p.code));
      const title = p.state === 'stuck' ? (isCloud(p.kind) ? T('Облако не отвечает: {x}', { x }) : T('Копия на диск не идёт: {x}', { x }))
        : p.state === 'paused' ? T('Копия прервана: {x}', { x })
        : p.state === 'absent' ? T('Диск для копии не подключён: {x}', { x }) : T('Копия не удалась: {x}', { x });
      const why = p.state === 'stuck' ? T('Пробуем снова каждые полчаса.') : p.state === 'paused' ? T('Продолжится в ночное время расписания.')
        : p.state === 'absent' ? T('Копия продолжится, когда вы подключите диск.') : p.text;
      return { title, sub: sentence([amount(p.kind, p.done, p.total), why, cont && p.stops && stopWarn]), act: 'backup',
        btn: cont ? T('Продолжить') : T('Резервные копии'), run: cont ? () => open(app, 'resume') : null };
    });
    const r = bh.restore;
    if (r) {
      const cloud = String(r.dest || '').startsWith('cloud-'), cont = !(r.state === 'user' && FIX.includes(r.code));
      out.push({ title: r.state === 'stuck' && cloud ? T('Восстановление: облако не отвечает') : T('Восстановление прервалось'),
        sub: sentence([loaded(r), r.state === 'stuck' ? T('Пробуем снова каждые полчаса.') : r.text, cont && r.stops && stopWarn]), act: 'backup',
        btn: cont ? T('Продолжить') : T('Резервные копии'), run: cont ? () => open(app, 'restore') : null });
    }
    return out;
  }

  // Что происходит с незаконченной копией — одной строкой
  const pendingWord = (p, message) => (p.state === 'user' || p.state === 'stuck' ? message || T('ошибка')
    : p.state === 'retry' ? T('пробуем снова')
    : p.state === 'wait' ? (p.code === 'dest_missing' ? T('диск не подключён') : p.code === 'no_network' ? T('ждём интернет') : message || T('отправка продолжится'))
    : isCloud(p.kind) ? T('отправка продолжится') : T('копия продолжится'));

  // Коротко для столбца «Состояние» (не больше трёх слов): полный текст ошибки там не помещается
  const shortErr = code => ({
    no_network: T('ждём интернет'), dest_missing: T('диск не подключён'), cloud_offline: T('облако молчит'),
    cloud_login: T('нужен вход'), cloud_hostkey: T('нужен вход'), vpn_failed: T('VPN не подключён'),
    no_space: T('мало места'), no_space_stage: T('мало места'), wrong_key: T('ключ не подходит'),
    repo_damaged: T('копия повреждена'), read_error: T('диск не читается'), dest_io: T('ошибка диска'),
    interrupted: T('прервано'), busy: T('занято'), media_offline: T('нет медиатеки')
  })[code] || T('ошибка');

  const itemName = id => {
    if (id === 'slim') return 'Slimhub';
    if (id.startsWith('app:')) { const n = id.slice(4).split('/').pop(); return I.appTitle(n, n.charAt(0).toUpperCase() + n.slice(1)); }
    if (id.startsWith('raid:')) return T('Массив {x}', { x: id.slice(5) });
    return groupName(id);
  };
  const itemIsSys = id => id === 'slim' || id.startsWith('app:');

  // ---------- состояние ----------
  const set = (app, patch, done) => {
    const from = (app.state.bk || {}).step, moved = patch.step && patch.step !== from;
    if (moved && (from === 'login' || from === 'rkey')) call('phone-stop');
    app.setState(s => ({ bk: Object.assign({}, s.bk, patch) }), done);
    if (moved) focusStep(app);
  };
  // Новый шаг — фокус пульта на его главную кнопку или поле (data-autofocus), иначе на первую доступную.
  function focusStep(app) {
    setTimeout(() => {
      const root = document.querySelector('[data-modal="bkOpen"]');
      if (!root || app.state.bkAsk) return;
      const el = root.querySelector('[data-autofocus]:not([disabled])') || root.querySelector('button:not([disabled]), input');
      if (el) el.focus();
    }, 40);
  }

  // step 'noti' — окно уведомлений открывают прямо из «Настройки → Система → Уведомления»: «Назад» и «Готово» закрывают окно целиком
  // first 'resume' / 'restore' — кнопка «Продолжить» из «Требует внимания»: окно открывается и сразу продолжает
  function open(app, first) {
    clearInterval(app.bkTimer);
    app.bkTicks = 0; app.bkScanning = false;
    const then = first === 'resume' || first === 'restore' ? first : null;
    app.setState({ bkOpen: true, bkAsk: false, bk: first === 'noti' ? { step: 'noti', flow: '', direct: true } : { step: 'home', flow: '', then } }, () => refresh(app));
    app.bkTimer = setInterval(() => tick(app), 2000);
  }

  // Операция идёт в помощнике и от окна не зависит. Пока программы остановлены (первая часть операции), окно закрыть нельзя;
  // большие файлы, фото, фильмы и музыку помощник потом копирует или загружает в фоне, и окно можно закрыть.
  function running(bk) { return bk.step === 'run' && (!bk.job || bk.job.state === 'running'); }
  function canLeave(bk) { return !running(bk); }
  const bgActive = j => !!(j && j.state === 'done' && j.bgActive);

  // ---------- оценка времени ----------
  // Ответ помощника приходит раз в 2 секунды. Скорость сглаживается, остаток — это прежний остаток минус прошедшее время;
  // новый расчёт подмешивается лишь на треть и только когда заметно отличается. Поэтому цифры идут вниз ровно и без скачков,
  // но догоняют правду, если скорость изменилась (например, из-за ограничения в сети). Время в job.clock — секунды помощника.
  const nowOf = j => (j.clock != null ? j.clock : Date.now() / 1000);
  function feed(app, job) {
    if (!job) return;
    if (!app.bkEta || app.bkEta.id !== job.id) app.bkEta = { id: job.id, t: {} };
    const E = app.bkEta.t, now = nowOf(job);
    for (const x of (job.steps || []).concat(job.bg || [])) {
      if (x.status !== 'run') continue;
      const r = E[x.id] || (E[x.id] = { at: now, from: now, done: x.done, rate: null, left: null, n: 0, gap: null });
      const dt = now - r.at;
      if (dt <= 0) continue;
      const prior = Math.max(0, x.est - (now - r.from));
      r.n += 1;
      r.rate = r.rate == null ? (x.done - r.done) / dt : r.rate * 0.75 + ((x.done - r.done) / dt) * 0.25;
      const raw = r.rate > 0 ? (x.total - x.done) / r.rate : null;
      const want = r.n < 3 || raw == null ? prior : raw;   // первым замерам не верим, пока идёт прикидка помощника
      const jump = r.gap != null && dt > 4 * r.gap + 10;   // окно долго было закрыто: прежний остаток устарел
      r.gap = r.gap == null ? dt : r.gap * 0.8 + dt * 0.2;
      if (r.left == null || jump) r.left = want;
      else { const pred = Math.max(0, r.left - dt); r.left = Math.abs(want - pred) <= 0.05 * pred + 5 ? pred : pred + 0.33 * (want - pred); }
      r.at = now; r.done = x.done;
    }
  }

  function close(app) {
    if (!canLeave(app.state.bk || {})) return app.notify(T('Дождитесь окончания операции'));
    stop(app);
    app.setState({ bkOpen: false, bkAsk: false });
  }
  function stop(app) {
    clearInterval(app.bkTimer); app.bkTimer = null;
    if (['login', 'rkey'].includes((app.state.bk || {}).step)) call('phone-stop');
  }

  // Шаг назад; с главного экрана и с экрана результата — закрыть окно.
  function parent(bk) {
    const flow = bk.flow;
    return ({
      raid: 'home', dest: flow === 'add' ? 'home' : 'raid', nokopy: 'dest', data: 'dest',
      login: { restore: 'src', relogin: 'home' }[flow] || 'dest', typed: 'login', rkeytv: 'rkey',
      key: bk.extId ? 'data' : 'nokopy', confirm: { setup: 'key', add: 'data' }[flow] || 'home',
      keep: 'home', plan: 'home', noti: bk.direct ? null : 'home', notilog: 'noti', edit: 'home', keyview: 'home', src: 'home',
      rkey: 'src', what: bk.typed ? 'rkey' : 'src', rconfirm: 'what'
    })[bk.step];
  }
  function back(app) {
    if (app.state.bkAsk) return app.setState({ bkAsk: false });
    const bk = app.state.bk || {}, up = parent(bk);
    if (up === 'login') return startLogin(app, bk.login.kind, bk.login.id);
    if (up === 'rkey') return askKey(app);
    if (up) set(app, { step: up, err: '', busy: false }); else close(app);
  }

  function refresh(app) {
    if (app.bkScanning) return;
    app.bkScanning = true;
    call('scan').then(r => {
      app.bkScanning = false;
      if (!app.state.bkOpen) return;
      if (!r || !r.ok) return set(app, { fatal: (r && r.error) || T('ошибка') });
      const bk = app.state.bk, patch = { info: r, fatal: '' };
      // операция уже идёт (по расписанию или окно открыли заново)
      if (r.job && r.job.state === 'running' && bk.step !== 'run') Object.assign(patch, { step: 'run', job: r.job, flow: r.job.kind === 'restore' ? 'restore' : 'now' });
      if (r.job) feed(app, r.job);
      const first = !bk.info, then = bk.then;
      set(app, Object.assign(patch, { then: null }), () => {
        if (first) focusStep(app);
        if (then && !patch.step) resume(app, then === 'restore');
      });
    });
  }

  function tick(app) {
    if (!app.state.bkOpen) return stop(app);
    const bk = app.state.bk;
    app.bkTicks += 1;
    if (bk.step === 'run' || (bk.step === 'done' && bgActive(bk.job))) {
      call('job').then(r => {
        const j = r && r.job, now = app.state.bk;
        if (!app.state.bkOpen || !['run', 'done'].includes(now.step) || !j) return;
        feed(app, j);
        if (j.state === 'running' || (now.step === 'done' && j.state !== 'error')) return set(app, { job: j });
        set(app, { job: j, step: j.state === 'done' ? 'done' : 'fail', err: '' }, () => refresh(app));
      });
    } else if (bk.step === 'login' || bk.step === 'rkey') {
      pollLogin(app);
    } else if ((bk.info && bk.info.sizing && app.bkTicks % 2 === 0) || (bk.step === 'dest' && app.bkTicks % 4 === 0)) {
      refresh(app);   // размеры ещё считаются; на выборе диска ждём, пока его подключат
    }
  }

  // Действие помощника: пока ждём ответ, повторное нажатие не срабатывает.
  function act(app, action, data, ok, bad) {
    if (app.state.bk.busy) return;
    const at = app.state.bk.step, my = app.bkAct = (app.bkAct || 0) + 1;
    set(app, { busy: true, err: '', code: null }, () => call(action, data).then(function answer(r) {
      if (!app.state.bkOpen || app.bkAct !== my || !app.state.bk.busy) return;
      if (app.state.bk.step !== at) return set(app, { busy: false });
      // копию в облаке читает фоновая задача помощника: спрашиваем, пока не ответит
      if (r && r.ok && r.pending) return setTimeout(() => call(action, { token: r.token }).then(answer), 1500);
      set(app, { busy: false }, () => {
        if (r && r.ok) return ok(r);
        const err = (r && r.error) || T('ошибка');
        if (!bad || !bad(r || {}, err)) set(app, { err });
      });
    }));
  }

  // «Продолжить»: начатое идёт сразу, не дожидаясь паузы после неудач и времени расписания
  function resume(app, restore) {
    const info = app.state.bk.info || {};
    if (restore && info.playing) return app.notify(T('Сначала дождитесь окончания фильма'));
    const later = !restore && !!info.playing && (info.pending || []).some(p => p.stops);
    act(app, 'run', restore ? { resume: true, restore: true } : { resume: true, later }, r => {
      if (later) app.notify(T('Копия начнётся, когда просмотр закончится'));
      else if (r.started) return set(app, { step: 'run', job: null, flow: restore ? 'restore' : 'now' });
      refresh(app);
    });
  }

  // ---------- настройка ----------
  const found = info => (info && info.dests) || [];
  const configured = info => (info && info.config && info.config.dests) || [];
  const raidDest = info => found(info).find(d => d.kind === 'raid');

  function groupSize(info, g) {
    const z = info && info.sizes;
    if (!z) return null;
    if (g === 'raids') return Object.keys(z).filter(k => k.startsWith('raid:')).reduce((x, k) => x + z[k], 0);
    if (g !== 'sys') return z[g] || 0;
    return Object.keys(z).filter(itemIsSys).reduce((x, k) => x + z[k], 0);
  }

  // Сколько места понадобится для первой копии; уже скопированные группы не считаются (дальше только изменения).
  function need(info, destId, freq) {
    const last = (((info.status || {}).dests || {})[destId] || {}).last || {};
    let sum = 0;
    for (const g of GROUPS) {
      if (!freq[g] || freq[g] === 'off' || last[g]) continue;
      const n = groupSize(info, g);
      if (n == null) return null;
      sum += n;
    }
    return sum;
  }

  function startSetup(app) {
    const raid = raidDest(app.state.bk.info);
    set(app, { step: 'raid', flow: 'setup', useRaid: !!raid, extId: null, cloudKind: null, freq: Object.assign({}, DEFAULT_FREQ), show: true, saved: false, words: null, err: '' });
  }

  function toKey(app) {
    const bk = app.state.bk;
    if (bk.words) return set(app, { step: 'key', err: '' });
    act(app, 'keygen', {}, r => set(app, { step: 'key', words: r.key.split('-'), saved: false }));
  }

  function save(app, later) {
    const bk = app.state.bk, raid = raidDest(bk.info), dests = [];
    if (bk.flow === 'setup' && bk.useRaid && raid) dests.push({ id: raid.id, freq: { sys: 'daily' } });
    if (bk.extId) dests.push({ id: bk.extId, freq: bk.freq });
    act(app, 'setup', { dests, show_key: bk.show !== false }, () => startRun(app, later));
  }

  function startRun(app, later) {
    act(app, 'run', { later: !!later }, () => {
      if (later) { app.notify(T('Копия начнётся, когда просмотр закончится')); return set(app, { step: 'home' }, () => refresh(app)); }
      set(app, { step: 'run', job: null });
    });
  }

  // ---------- вход в облако и ввод с телефона ----------
  // Вход общий с окном «Хранилища» (storage.js): облако, подключённое здесь, сразу видно там, и наоборот.
  // Отсюда же — ключ восстановления копии с телефона (шаг rkey).
  const LG = window.SlimhubStorage.Login({
    key: 'bk', call, open: app => app.state.bkOpen, set, act, steps: { login: 'login', key: 'rkey', typed: 'typed' },
    keys: app => ((app.state.bk.info || {}).cloud || {}).keys || [], refresh: app => refresh(app), focus: app => focusStep(app),
    onKey: (app, key, fail) => set(app, { typed: key }, () => openCopy(app, undefined, () => set(app, { step: 'what', date: 0 }), (r, err) => { fail(err); return true; })),
    typeKey: app => set(app, { step: 'rkeytv', err: '' })
  });
  const startLogin = (app, kind, id, fresh) => LG.start(app, kind, id, fresh);
  const askKey = app => LG.askKey(app);
  const pollLogin = app => LG.poll(app, app.bkTicks);
  function afterLogin(app) {
    const bk = app.state.bk, res = bk.login.res;
    if (bk.flow === 'relogin') { app.notify(T('Вход выполнен')); return set(app, { step: 'home', flow: '' }, () => refresh(app)); }
    if (bk.flow !== 'restore') return set(app, { step: 'data', extId: res.id }, () => refresh(app));
    if (!res.has_repo) return set(app, { step: 'src', err: T('В этом облаке нет копии: {x}', { x: kindName(bk.login.kind) }) });
    set(app, { src: res.id, step: 'src' }, () => fromSource(app));
  }

  // ---------- восстановление ----------
  function startRestore(app) {
    set(app, { step: 'src', flow: 'restore', src: null, cloudKind: null, anyCloud: false, typed: '', copy: null, mode: 'apps', picked: {}, date: 0, err: '' }, () => refresh(app));
  }

  function openCopy(app, run, then, bad) {
    const bk = app.state.bk;
    act(app, 'open', { dest: bk.src, key: bk.typed || undefined, run }, r => {
      if (!r.dates.length) return set(app, { err: T('Здесь нет копии') });
      set(app, { copy: r }, then);
    }, bad);
  }

  function fromSource(app) {
    const bk = app.state.bk;
    if (!bk.info.has_key) return askKey(app);
    // ключ не подошёл (копия другой установки) — спрашиваем ключ этой копии
    act(app, 'open', { dest: bk.src }, r => set(app, { copy: r, step: 'what', date: 0, typed: '' }), r => r.code === 'wrong_key' && (askKey(app), true));
  }

  function chosenItems(bk) {
    const items = (bk.copy && bk.copy.dates[bk.date] && bk.copy.dates[bk.date].items) || [];
    if (bk.mode === 'full') return items;
    if (bk.mode === 'apps') return items.filter(itemIsSys);
    if (bk.mode === 'slim') return items.filter(i => i === 'slim');
    return items.filter(i => bk.picked[i]);
  }
  const bytes = (bk, items) => items.reduce((x, i) => x + ((bk.copy.sizes || {})[i] || 0), 0);
  // Не хватает места: настройки и программы пишутся на системный диск, фото и файлы — на диск медиатеки.
  function lacking(bk, items) {
    const c = bk.copy, needOf = k => ((c.need || c.sizes || {})[k] || 0);
    const sys = items.filter(itemIsSys).reduce((x, i) => x + needOf(i), 0), media = items.filter(i => !itemIsSys(i)).reduce((x, i) => x + needOf(i), 0);
    if (c.same_fs) return sys + media > c.free ? [sys + media, c.free] : null;
    if (sys > c.free) return [sys, c.free];
    return media > c.free_media ? [media, c.free_media] : null;
  }

  function doRestore(app) {
    const bk = app.state.bk;
    act(app, 'restore', { dest: bk.src, run: bk.copy.dates[bk.date].run, mode: bk.mode, items: chosenItems(bk), key: bk.typed || undefined },
      () => set(app, { step: 'run', job: null }));
  }

  // ---------- экраны ----------
  function render(app, ui) {
    const bk = app.state.bk || { step: 'home' }, info = bk.info, step = bk.step;
    const go = (s, extra) => set(app, Object.assign({ step: s, err: '' }, extra || {}));
    const sub = (t, c) => html`<span style=${'font-size: 14px; line-height: 1.4; color: ' + (c || GREY)}>${t}</span>`;
    const btn = (label, cls, fn, dis, af) => html`<button class=${cls || 'btn'} disabled=${!!dis} data-autofocus=${af ? 'true' : null} onClick=${fn} style="flex: none; height: 56px; padding: 0 28px; font-size: 18px">${label}</button>`;
    const radio = (label, on, fn, role, dis) => html`<button class="btn" role=${role || 'radio'} aria-checked=${on ? 'true' : 'false'} disabled=${!!dis} onClick=${fn} style="display: inline-flex; align-items: center; justify-content: space-between">${label}</button>`;
    const pill = (label, on, fn) => html`<button class=${'pill' + (on ? ' on' : '')} aria-pressed=${on ? 'true' : 'false'} onClick=${fn}>${label}</button>`;
    const nav = (left, right) => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: auto 0 14px; flex: none">
      <div style="display: flex; gap: 12px; flex-wrap: wrap">${left}</div><div style="display: flex; gap: 12px">${right}</div></div>`;
    const cancel = btn(T('Отмена'), 'btn', () => close(app)), prev = btn(T('Назад'), 'btn', () => back(app));
    const err = bk.err ? html`<span role="alert" style=${'font-size: 15px; color: ' + YELLOW}>${bk.err}</span>` : null;
    const strip = (c, text, action) => html`<div class="rstrip" data-nav-row style=${'border-color: ' + c + '66; background: ' + c + '14'}>
      <span class="rled" style=${'background: ' + c}></span><span style="flex: 1">${text}</span>${action || null}</div>`;
    const card = (o) => html`<button class=${'rcard' + (o.sel ? ' sel' : '')} disabled=${!!o.dis} data-autofocus=${o.af ? 'true' : null} aria-pressed=${o.check ? (o.sel ? 'true' : 'false') : null} onClick=${o.fn} style=${'min-height: ' + (o.h || 170) + 'px'}>
      ${o.badge ? html`<span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>` : null}
      ${o.check ? html`<span class="rchk"></span>` : null}
      <span style="font: 800 22px Manrope, sans-serif; padding-right: 30px">${o.title}</span>
      ${o.text ? html`<span style="font-size: 16px">${o.text}</span>` : null}
      ${o.note ? sub(o.note, o.noteColor) : null}</button>`;
    const cards = (list, cols) => html`<div data-nav-row style=${'display: grid; grid-template-columns: repeat(' + (cols || 2) + ', minmax(0, 1fr)); gap: 18px; flex: none; margin-top: 8px'}>${list}</div>`;
    const kv = (k, v) => html`<div class="rkv"><span style="color: #8B98A7">${k}</span><span style="font-weight: 600; text-align: right">${v}</span></div>`;
    // Этапы процесса: номер, заголовок и короткое пояснение (окна «Копия» и «Восстановление»)
    const phases = list => html`<div style="display: flex; flex-direction: column; gap: 14px">${list.filter(Boolean).map((x, i) => html`<div style="display: flex; gap: 14px; align-items: flex-start">
      <span style=${'flex: none; width: 26px; height: 26px; border-radius: 50%; box-sizing: border-box; display: flex; align-items: center; justify-content: center; font: 700 13px Manrope, sans-serif; color: #E6EDF3; border: 1px solid ' + (x[2] ? x[2] + '99' : 'rgba(255,255,255,.3)')}>${i + 1}</span>
      <div style="display: flex; flex-direction: column; gap: 3px; min-width: 0"><span style="font-weight: 600">${x[0]}</span>${x[1] ? sub(x[1]) : null}${x[3] ? sub(x[3], YELLOW) : null}</div></div>`)}</div>`;
    const panelHead = (t, c) => html`<span style=${'font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: ' + (c || GREY)}>${t}</span>`;

    const STEPS = {
      setup: [['raid', 'RAID'], ['dest', T('Куда')], ['data', T('Данные')], ['key', T('Ключ')], ['confirm', T('Подтверждение')], ['run', T('Выполнение')]],
      add: [['dest', T('Куда')], ['data', T('Данные')], ['confirm', T('Подтверждение')], ['run', T('Выполнение')]],
      now: [['confirm', T('Подтверждение')], ['run', T('Выполнение')]],
      restore: [['src', T('Откуда')], ['rkey', T('Ключ')], ['what', T('Что')], ['rconfirm', T('Подтверждение')], ['run', T('Выполнение')]]
    };
    const stepper = () => {
      const names = STEPS[bk.flow];
      if (!names || ['home', 'keep', 'noti', 'edit', 'keyview'].includes(step)) return null;
      const at = { nokopy: 'dest', done: 'run', fail: 'run', rkeytv: 'rkey', login: bk.flow === 'restore' ? 'src' : 'dest', typed: bk.flow === 'restore' ? 'src' : 'dest' }[step] || step;
      let cur = names.findIndex(n => n[0] === at);
      if (step === 'done') cur = names.length;
      return html`<div class="rsteps" style=${'--w: ' + (140 * names.length) + 'px'}>${names.map((n, i) => html`<span class=${'rst' + (i < cur ? ' dn' : i === cur ? ' cur' : '')}><b>${i < cur ? '✓' : i + 1}</b>${n[1]}</span>`)}</div>`;
    };
    const title = () => bk.flow === 'restore' && step !== 'home' ? T('Восстановление')
      : step === 'keep' ? T('Параметры хранения') : step === 'noti' ? T('Уведомления') : step === 'notilog' ? T('Последние уведомления') : step === 'keyview' ? T('Ключ восстановления')
      : step === 'edit' ? kindName((configured(info).find(d => d.id === bk.editId) || {}).kind)
      : bk.flow === 'relogin' ? kindName(bk.login.kind) : T('Резервные копии');

    const locked = !canLeave(bk), busyRun = running(bk);
    const wrap = body => html`
  <div class="rwiz" data-modal="bkOpen" role="dialog" aria-label=${title()}>
    <div class="rtop"><h2>${title()}</h2>${stepper()}</div>
    <div class="rbody">${body}</div>
    <div class="rfoot"><span><kbd>← → ↑ ↓</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('подтвердить')}</span>
      ${locked ? null : html`<span><kbd>Back</kbd>${T('назад')}</span>`}
      ${busyRun ? html`<span style="color: #FFE600">${T('Не выключайте сервер, пока операция не закончится.')}</span>` : null}</div>
  </div>
  ${app.state.bkAsk === 'net' ? netModal() : app.state.bkAsk ? askModal() : null}`;

    // ---------- скорость сети на ходу ----------
    const SPEEDS = [[0, T('Нет')]].concat([50, 20, 10, 5, 2].map(n => [n, String(n)]));
    const curLim = () => Object.assign({ up: 0, down: 0 }, (bk.job && bk.job.limit) || (info && info.config && info.config.limit), bk.netLim);
    const hasNet = j => !!(j && (j.steps || []).concat(j.bg || []).some(x => x.net && x.status !== 'ok'));
    const limWord = v => (v ? v + ' ' + T('Мбит/с') : T('без ограничения'));
    const openNet = () => { set(app, { netLim: null }); app.setState({ bkAsk: 'net' }, () => setTimeout(() => { const el = document.querySelector('[data-modal="bkAsk"] [data-autofocus]'); if (el) el.focus(); }, 60)); };
    const setLim = (dir, v) => { const n = Object.assign(curLim(), { [dir]: v }); set(app, { netLim: n }); call('limit', n); };
    const netModal = () => {
      const L = curLim(), row = (dir, name, first) => html`<div data-nav-row style="display: flex; flex-direction: column; gap: 8px; flex: none">
        <span style="font-weight: 600">${name}</span>
        <span style="display: flex; gap: 8px; flex-wrap: wrap">${SPEEDS.map((c, i) => html`<button class=${'pill' + ((L[dir] || 0) === c[0] ? ' on' : '')} aria-pressed=${(L[dir] || 0) === c[0] ? 'true' : 'false'} data-autofocus=${first && i === 0 ? 'true' : null} onClick=${() => setLim(dir, c[0])}>${c[1]}</button>`)}</span></div>`;
      return html`
  <div data-modal="bkAsk" role="dialog" aria-modal="true" aria-label=${T('Скорость сети')} style="position: absolute; inset: 0; background: rgba(0,0,0,.72); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div class="rpanel" style="width: 760px; gap: 18px">
      <span style="font: 800 26px Manrope, sans-serif">${T('Скорость сети')}</span>
      <span style="font-size: 15px; color: #8B98A7; line-height: 1.5">${T('Ограничение скорости, Мбит/с. Касается только облаков. Время пересчитается само.')}</span>
      ${row('up', T('Отправка в облако'), true)}${row('down', T('Загрузка из облака'))}
      <div data-nav-row style="display: flex; justify-content: flex-end">${btn(T('Готово'), 'btn', () => app.setState({ bkAsk: false }))}</div>
    </div>
  </div>`;
    };
    const netBox = j => (hasNet(j) ? html`<div style="display: flex; flex-direction: column; align-items: center; gap: 10px; text-align: center">
      ${sub('↑ ' + limWord(curLim().up) + ' · ↓ ' + limWord(curLim().down))}
      <button class="btn" onClick=${openNet} style="height: 44px; padding: 0 20px; font-size: 16px">${T('Скорость сети')}</button></div>` : null);

    // ---------- «Нет, только сейчас»: подтверждение словом ----------
    const askModal = () => {
      const word = T('ПОНЯТНО'), ok = (bk.word || '').trim().toLocaleUpperCase() === word;
      const no = () => app.setState({ bkAsk: false });
      const yes = () => {
        if (!ok) return;
        app.setState({ bkAsk: false });
        if (step === 'keyview') act(app, 'hide-key', {}, () => { set(app, { step: 'home', words: null }); refresh(app); });
        else set(app, { show: false });
      };
      return html`
  <div data-modal="bkAsk" role="dialog" aria-modal="true" aria-label=${T('Больше не показывать ключ?')} style="position: absolute; inset: 0; background: rgba(0,0,0,.72); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div class="rpanel" style="width: 640px; gap: 16px">
      <span style="font: 800 26px Manrope, sans-serif">${T('Больше не показывать ключ?')}</span>
      <span style="font-size: 16px; line-height: 1.5">${T('После этого экрана ключ нельзя будет посмотреть на телевизоре. Без ключа копию не открыть, и восстановить данные не получится.')}</span>
      <span style="font-size: 15px; color: #8B98A7">${T('Чтобы подтвердить, введите слово {word}', { word })}</span>
      <input class="in" data-autofocus="true" autocomplete="off" spellcheck="false" aria-label=${word} value=${bk.word || ''}
        onInput=${e => set(app, { word: e.target.value })} onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); yes(); } }} />
      <div data-nav-row style="display: flex; justify-content: flex-end; gap: 12px">${btn(T('Отмена'), 'btn', no)}${btn(T('Подтвердить'), 'btn', yes, !ok)}</div>
    </div>
  </div>`;
    };
    const keyWords = words => html`<div style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; flex: none">
      ${(words || []).map((w, i) => html`<div class="rpanel" style="flex-direction: row; align-items: baseline; padding: 14px 18px"><span style="color: #8B98A7; font-size: 14px">${i + 1}</span><span style="font: 700 26px Manrope, sans-serif">${w}</span></div>`)}</div>`;
    const showChoice = (show, yes, no) => html`<div data-nav-row style="display: flex; align-items: center; gap: 12px; flex: none">
      <span style="font-size: 16px; margin-right: 8px">${T('Можно посмотреть позже на этом телевизоре:')}</span>
      ${radio(T('Да'), show, yes)}${radio(T('Нет, только сейчас'), !show, no)}</div>`;
    const askHide = () => { set(app, { word: '' }, () => app.setState({ bkAsk: true })); };

    if (bk.fatal) return wrap(html`${strip(YELLOW, bk.fatal)}${nav(null, btn(T('Закрыть'), 'btn', () => close(app), false, true))}`);
    if (!info && (step === 'home' || step === 'noti')) return wrap(html`${sub(T('Читаю состояние копий…'))}`);

    // ---------- главный экран ----------
    if (step === 'home') {
      const cfg = configured(info), set_ = cfg.length > 0, st = (info.status || {}).dests || {};
      // незаконченное: по назначениям; пока идёт фоновая часть, это её обычный ход
      const pend = bgActive(info.job) ? [] : (info.pending || []).map(p => Object.assign({ code: (((st[p.id] || {}).error) || {}).code }, p));
      const failed = cfg.find(d => (st[d.id] || {}).error && !pend.some(p => p.id === d.id && p.state !== 'user' && p.state !== 'stuck'));
      const later = pend.find(p => p.state !== 'user' && p.state !== 'stuck');
      const contBtn = () => html`<button class="btn" data-autofocus=${info.blocked ? null : 'true'} disabled=${!!bk.busy} onClick=${() => resume(app, false)} style="flex: none; height: 40px; padding: 0 20px; font-size: 16px">${T('Продолжить')}</button>`;
      const rest = info.restore;      // незаконченное восстановление занимает строку состояния: оно важнее остального
      const small = (label, fn, af) => html`<button class="btn" data-autofocus=${af ? 'true' : null} disabled=${!!bk.busy} onClick=${fn} style="flex: none; height: 40px; padding: 0 20px; font-size: 16px">${label}</button>`;
      const external = cfg.some(d => d.kind !== 'raid');
      const ln = (c, t, a) => ({ c, t, a });
      const st0 = info.blocked ? ln(YELLOW, T('Интернет на сервере заблокирован: VPN не подключился после копии.'),
          btn(T('Подключить VPN'), 'btn', () => act(app, 'vpn-retry', {}, r => { if (!r.connected) app.notify(T('VPN всё ещё не подключается')); refresh(app); }), bk.busy, true))
        : rest ? ln(YELLOW, sentence([T('Восстановление не закончено'), loaded(rest), rest.message || T('Оно продолжится само')]),
          [small(T('Продолжить'), () => resume(app, true), true),
            small(bk.drop ? T('Точно отменить?') : T('Отменить'), () => (bk.drop ? act(app, 'run', { cancel_restore: true }, () => { set(app, { drop: false }); refresh(app); }) : set(app, { drop: true })))])
        : !set_ ? ln(GREY, T('Копий пока нет. Настройки, программы и фото не защищены.'))
        : failed ? ln(YELLOW, kindName(failed.kind) + ': ' + st[failed.id].message, pend.length ? contBtn() : null)
        : later ? ln(YELLOW, destName(later) + ': ' + pendingWord(later, (st[later.id] || {}).message), contBtn())
        : (info.status || {}).deferred ? ln(YELLOW, T('Копия отложена: начнётся, когда закончится фильм или загрузка.'))
        : (info.status || {}).pending ? ln(YELLOW, T('Копия начнётся в ближайшие минуты.'))
        : info.job && info.job.kind === 'restore' && info.job.state === 'error' && (info.job.error || {}).error === 'interrupted'
          ? ln(YELLOW, T('Восстановление прервалось: сервер выключился или произошёл сбой. Запустите его снова.'))
        : info.missed ? ln(YELLOW, T('Копия не сделана: сервер был выключен ({x}). Сделайте её сейчас или дождитесь следующей.', { x: when(info.missed) }))
        : !external ? ln(YELLOW, T('Внешней копии нет. Фото и видео не защищены от кражи, пожара и отказа всего массива.'))
        : ln(GREEN, T('Все копии в порядке.'));
      const bgj = bgActive(info.job) ? info.job : null;
      const bgLine = bgj ? strip(GREEN, (bgj.kind === 'restore' ? T('Фото, фильмы и музыка догружаются в фоне') : T('Большие файлы копируются в фоне')) + ': '
          + Math.floor(100 * (bgj.bg || []).reduce((a, x) => a + (['ok', 'skip', 'error'].includes(x.status) ? 1 : x.total ? Math.min(1, x.done / x.total) : 0) * (x.est || 60), 0) / ((bgj.bg || []).reduce((a, x) => a + (x.est || 60), 0) || 1)) + ' %',
        btn(T('Подробно'), 'btn', () => set(app, { step: 'done', flow: bgj.kind === 'restore' ? 'restore' : 'now', job: bgj }), false, !info.blocked)) : null;
      const missing = !info.restic ? strip(YELLOW, T('Не установлена программа restic: sudo ./install.sh')) : null;
      const row = d => {
        const s = st[d.id] || {}, here = found(info).find(x => x.id === d.id);
        const what = GROUPS.filter(g => d.freq[g] && d.freq[g] !== 'off').map(groupName).join(', ');
        const last = Math.max(0, ...Object.values(s.last || {}));
        const relog = isCloud(d.kind) && (!here || (s.error && ['cloud_login', 'cloud_hostkey'].includes(s.error.code)));
        const p = pend.find(x => x.id === d.id);
        // Отправка в это облако идёт прямо сейчас: «продолжится» тут неверно
        const jb = info.job, live = !!jb && (jb.state === 'running' || bgActive(jb));
        const sendItem = live && isCloud(d.kind) ? [].concat(jb.steps || [], jb.bg || []).find(x => x.status === 'run' && (x.id === 'upload' || x.id.endsWith(':' + d.id))) : null;
        const sending = !!sendItem || (live && jb.state === 'running' && isCloud(d.kind) && !!s.resume);
        const prog = p && p.total ? p : sendItem && sendItem.total ? sendItem : null;
        const state = relog ? [YELLOW, T('нужен вход')] : sending ? [GREEN, T('отправляется')]
          : p ? [YELLOW, pendingWord(p, p.state === 'user' || p.state === 'stuck' ? shortErr(p.code) : null)]
          : s.error ? [YELLOW, shortErr((s.error || {}).code)] : !here ? [YELLOW, T('диск не подключён')]
          : s.resume ? [YELLOW, T('отправка продолжится')] : last ? [GREEN, T('в порядке')] : [GREY, T('ещё не копировалось')];
        return html`<div class="rtr" data-nav-row style="grid-template-columns: 200px minmax(0,1fr) 200px 250px 130px; min-height: 56px">
          <span style="font-weight: 600">${kindName(d.kind)}<br/><span style="font-weight: 400; font-size: 13px; color: #8B98A7">${d.name === kindName(d.kind) ? T('облако') : d.name}</span></span>
          <span>${what}</span><span>${when(last)}</span>
          <span style="display: flex; flex-direction: column; gap: 3px; min-width: 0">
            <span style="display: flex; align-items: center; gap: 8px"><span class="rled" style=${'background: ' + state[0]}></span><span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap" title=${state[1]}>${state[1]}</span></span>
            ${prog ? html`<span style="font-size: 13px; color: #8B98A7">${amount(d.kind, prog.done, prog.total)}</span>
              <span class="rbar" style="display: block; height: 6px"><i style=${'width: ' + Math.floor(100 * Math.min(1, prog.done / prog.total)) + '%'}></i></span>` : null}</span>
          ${relog ? html`<button class="btn" onClick=${() => { set(app, { flow: 'relogin' }); startLogin(app, d.kind, d.id); }}>${T('Войти')}</button>`
            : html`<button class="btn" onClick=${() => go('edit', { flow: '', editId: d.id, freq: Object.assign({}, d.freq) })}>${T('Изменить')}</button>`}
        </div>`;
      };
      return wrap(html`
        ${bgLine}${missing}
        ${strip(st0.c, html`${set_ && !info.blocked && !rest ? st0.t.replace(/\.$/, '') : st0.t}${set_ && !info.blocked && !rest ? html`<span style="color: #8B98A7"> · ${T('Следующая копия: {x}', { x: when(info.next) })}</span>` : null}`,
          html`${st0.a || null}${set_ && !rest ? html`<button class="btn" onClick=${() => go('plan', { flow: '', plan: Object.assign({}, info.config.schedule) })} style="flex: none; height: 40px; padding: 0 20px; font-size: 16px">${T('Расписание')}</button>` : null}`)}
        ${cards(!set_ ? [
          card({ title: T('Настроить копирование'), badge: true, af: !info.blocked, dis: !info.restic, text: T('Что, куда и как часто копировать'), note: raidDest(info) ? T('RAID найден.') : T('RAID не найден, этот шаг можно пропустить.'), fn: () => startSetup(app) }),
          card({ title: T('Восстановить из копии'), dis: !info.restic, text: T('Новая установка или замена системного диска'), note: T('Понадобятся диск с копией или вход в облако и ключ восстановления.'), fn: () => startRestore(app) })
        ] : [
          card({ title: T('Сделать копию сейчас'), text: T('Все назначения сразу'), note: T('Программы остановятся на несколько минут.'), fn: () => go('confirm', { flow: 'now' }) }),
          card({ title: T('Восстановить'), text: T('Всё, только Slimhub или выбранные программы'), note: T('Последняя копия: {x}', { x: when((info.status || {}).last_run) }), fn: () => startRestore(app) })
        ])}
        ${set_ ? html`<div class="rtbl">
          <div class="rtr th" style="grid-template-columns: 200px minmax(0,1fr) 200px 250px 130px"><span>${T('Назначение')}</span><span>${T('Что копируется')}</span><span>${T('Последняя копия')}</span><span>${T('Состояние')}</span><span></span></div>
          ${cfg.map(row)}</div>` : null}
        ${err}
        ${nav(set_ ? [
          btn(T('Подключить хранилище'), 'btn', () => go('dest', { flow: 'add', extId: null, cloudKind: null, freq: Object.assign({}, DEFAULT_FREQ) })),
          btn(T('Параметры хранения'), 'btn', () => go('keep', { flow: '', keep: Object.assign({ limit: Object.assign({ up: 0, down: 0 }, info.config.limit) }, info.config.keep) })),
          info.config.show_key ? btn(T('Ключ доступа'), 'btn', () => act(app, 'key', {}, r => go('keyview', { flow: '', words: r.key.split('-') }))) : null
        ] : null, btn(T('Закрыть'), 'btn', () => close(app), false, set_ && !info.blocked))}`);
    }

    // ---------- настройка: RAID ----------
    if (step === 'raid') {
      const raid = raidDest(info);
      return wrap(html`
        ${sub(raid ? T('Быстрая копия настроек и программ на случай отказа системного диска. Фото и видео сюда не копируются: они уже лежат на RAID.') : T('RAID хранит данные на двух дисках сразу и защищает от отказа одного из них. Он не обязателен.'))}
        ${cards(raid ? [
          card({ title: T('Копировать на RAID'), badge: true, check: true, sel: bk.useRaid, af: true, text: raid.name + ' · ' + T('свободно {x}', { x: size(raid.free) }), note: T('Настройки и программы, {x}, ежедневно.', { x: size(groupSize(info, 'sys')) }), fn: () => set(app, { useRaid: true }) }),
          card({ title: T('Пропустить'), check: true, sel: !bk.useRaid, text: T('Без копии на RAID'), note: T('Тогда нужна внешняя копия. Добавить RAID можно позже.'), fn: () => set(app, { useRaid: false }) })
        ] : [
          card({ title: T('Создать RAID'), text: T('RAID не найден'), note: T('Откроется мастер «Диски и RAID». Нужно минимум 2 свободных диска. Потом вернитесь к настройке копий.'), fn: () => { close(app); app.openRaid(); } }),
          card({ title: T('Пропустить'), badge: true, check: true, sel: true, af: true, text: T('Продолжить без RAID'), note: T('Копия будет только внешней: облако или USB-диск. RAID можно добавить позже.'), fn: () => set(app, { useRaid: false }) })
        ])}
        ${strip(YELLOW, T('RAID не заменяет внешнюю копию: он не поможет при краже, пожаре, скачке напряжения или случайном удалении.'))}
        ${nav(null, [cancel, prev, btn(T('Далее'), 'btn', () => go('dest'))])}`);
    }

    // ---------- маленькие карточки по группам: облака и диски ----------
    const mini = o => html`<button class=${'rcard' + (o.sel ? ' sel' : '')} disabled=${!!o.dis} data-autofocus=${o.af ? 'true' : null} aria-pressed=${o.sel ? 'true' : 'false'} onClick=${o.fn}
      style="gap: 3px; padding: 11px 44px 11px 18px; min-height: 68px; border-radius: 16px">
      <span class="rchk" style="top: 50%; margin-top: -12px"></span>
      <span style="font: 700 18px Manrope, sans-serif">${o.title}</span>${o.note ? sub(o.note) : null}</button>`;
    const group = (head, list, empty) => html`<div style="display: flex; flex-direction: column; gap: 9px; flex: none">${panelHead(head)}
      ${list && list.length ? html`<div data-nav-row style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px">${list}</div>` : sub(empty)}</div>`;
    const clouds = (sel, pick, af) => {
      const c = info.cloud || {}, have = c.kinds || [], keys = c.keys || [];
      if (!c.rclone) return strip(GREY, T('Для облаков нужна программа rclone: sudo ./install.sh'));
      const one = (k, i) => mini({ title: kindName(k), sel: sel === k, dis: !have.includes(k), af: af && !i,
        note: !have.includes(k) ? T('Нет в установленном rclone') : BY_CODE.includes(k) && !keys.includes(k) ? T('Вход с телефона, свои ключи') : cloudNote(k), fn: () => pick(k) });
      return html`${group(T('Вход по QR-коду'), BY_CODE.map(one))}${group(T('Адрес и пароль или ключ'), PICK.slice(3).map(k => one(k, 1)))}`;
    };

    // ---------- вход: облако, ключи приложения, ключ восстановления ----------
    if (step === 'login' || step === 'rkey') {
      const l = bk.login || {}, key = step === 'rkey', src = found(info).find(d => d.id === bk.src) || {};
      return LG.render(app, { ui, btn, nav, err, wrap, cancel, prev, sub,
        cap: key ? T('Копия найдена: {x}', { x: kindName(src.kind) }) : kindName(l.kind),
        next: key ? null : { label: bk.flow === 'relogin' ? T('Готово') : T('Далее'), fn: () => afterLogin(app) } });
    }
    if (step === 'typed') return LG.renderTyped(app, { btn, nav, err, wrap, cancel, prev, sub });

    // ---------- настройка: куда ----------
    if (step === 'dest') {
      const used = new Set(configured(info).map(d => d.id));
      const list = found(info).filter(d => d.kind !== 'raid' && !d.cloud && !used.has(d.id));
      const raidToo = bk.flow === 'add' && raidDest(info) && !used.has(raidDest(info).id) ? [raidDest(info)] : [];
      const all = list.concat(raidToo);
      // Облака, в которые уже вошли (здесь или в «Хранилищах»): вход заново не нужен
      const ready = found(info).filter(d => d.cloud && !used.has(d.id));
      return wrap(html`
        ${ready.length ? group(T('Подключённые хранилища'), ready.map((d, i) => mini({ title: d.name === kindName(d.kind) ? kindName(d.kind) : d.name, sel: bk.extId === d.id, af: i === 0,
          note: kindName(d.kind) + (d.free != null ? ' · ' + T('свободно {x}', { x: size(d.free) }) : '') + (d.has_repo ? ' · ' + T('копия уже есть') : ''),
          fn: () => set(app, { extId: d.id, cloudKind: null }) }))) : null}
        ${clouds(bk.cloudKind, k => set(app, { cloudKind: k, extId: null }), !all.length && !ready.length)}
        ${group(T('Диск рядом'), all.length ? all.map((d, i) => mini({ title: kindName(d.kind), sel: bk.extId === d.id, dis: !!d.error, af: i === 0,
          note: d.error ? d.error_text : (d.name || d.device) + ' · ' + T('свободно {x}', { x: size(d.free) }) + (d.has_repo ? ' · ' + T('копия уже есть') : ''),
          fn: () => set(app, { extId: d.id, cloudKind: null }) })) : null,
          T('USB-диск появится здесь, когда вы его подключите. Диск не форматируется, копия ложится в папку slimhub-backup.'))}
        ${err}
        ${nav(bk.flow === 'setup' && bk.useRaid && raidDest(info) ? btn(T('Без внешней копии'), 'btn', () => go('nokopy', { extId: null })) : null,
          [cancel, prev, btn(T('Далее'), 'btn', () => (bk.cloudKind ? startLogin(app, bk.cloudKind) : raidDest(info) && bk.extId === raidDest(info).id ? go('data', { freq: { sys: 'daily', photo: 'off', film: 'off', rest: 'off' } }) : go('data')), !bk.cloudKind && !all.concat(ready).some(d => d.id === bk.extId))])}`);
    }
    if (step === 'nokopy') {
      return wrap(html`
        ${strip(YELLOW, T('Без внешней копии фото и видео останутся в одном месте.'))}
        ${cards([
          card({ title: T('Выбрать внешнюю копию'), badge: true, af: true, text: T('Облако, сервер или USB-диск'), note: T('Поможет при краже, пожаре, ошибке в системе и отказе всего массива.'), fn: () => go('dest') }),
          card({ title: T('Продолжить без неё'), text: T('Копия только на RAID'), note: T('Защищены только настройки и программы. Подключить хранилище можно позже.'), fn: () => { set(app, { extId: null }, () => toKey(app)); } })
        ])}
        ${err}${nav(null, [cancel, prev])}`);
    }

    // ---------- настройка: данные ----------
    if (step === 'data' || step === 'edit') {
      const id = step === 'edit' ? bk.editId : bk.extId;
      const dest = found(info).find(d => d.id === id), isRaid = !!dest && dest.kind === 'raid';
      const n = need(info, id, bk.freq), free = dest ? dest.free : null;
      const nothing = GROUPS.every(g => !bk.freq[g] || bk.freq[g] === 'off');
      const short = n != null && free != null && n > free;
      const cols = 'grid-template-columns: 250px 110px minmax(0,1fr); min-height: 62px';
      const space = nothing ? strip(YELLOW, T('Ничего не выбрано.'))
        : !dest ? strip(YELLOW, isCloud((configured(info).find(d => d.id === id) || {}).kind) ? T('нужен вход') : T('диск не подключён'))
        : n == null ? strip(GREY, T('Считаю размеры данных…'))
        : free == null && dest.cloud ? strip(YELLOW, T('{dest}: облако не сообщает свободное место. Проверьте сами, что хватит {need}.', { dest: kindName(dest.kind), need: size(n) }))
        : short ? strip(YELLOW, T('Не хватает места: нужно {need}, свободно {free} ({dest}). Продолжить нельзя, уменьшите выбор.', { need: size(n), free: size(free), dest: kindName(dest.kind) }))
        : strip(GREEN, T('Места достаточно: нужно {need}, свободно {free} ({dest}).', { need: size(n), free: size(free), dest: kindName(dest.kind) }));
      const bad = nothing || short || (step === 'data' && (n == null || !dest));
      return wrap(html`
        ${sub(T('Первая копия полная, дальше отправляются только изменения. Поэтому несколько версий занимают ненамного больше места, чем одна. Файлы хранятся зашифрованными: открыть их можно только через восстановление в Slimhub.'))}
        <div class="rtbl">
          <div class="rtr th" style="grid-template-columns: 250px 110px minmax(0,1fr)"><span>${T('Данные')}</span><span>${T('Размер')}</span><span>${T('Как часто')}</span></div>
          ${groupsOf(info, dest).map(g => html`<div class="rtr" data-nav-row style=${cols}>
            <span style="font-weight: 600">${groupName(g)}</span><span>${size(groupSize(info, g))}</span>
            ${isRaid && g !== 'sys' && g !== 'raids' ? html`<span style="color: #8B98A7">${T('Уже лежат на этом RAID, копия здесь не защитит')}</span>`
              : html`<span style="display: flex; gap: 8px">${['daily', 'weekly', 'monthly', 'off'].map(f => pill(freqName(f), (bk.freq[g] || 'off') === f, () => set(app, { freq: Object.assign({}, bk.freq, { [g]: f }) })))}</span>`}
          </div>`)}
        </div>
        ${space}${err}
        ${step === 'edit'
          ? nav([isCloud((configured(info).find(d => d.id === id) || {}).kind) ? btn(T('Войти снова'), 'btn', () => { const k = configured(info).find(d => d.id === id).kind; set(app, { flow: 'relogin' }); startLogin(app, k, id); }) : null, btn(T('Убрать назначение'), 'btn', () => act(app, 'remove', { id }, () => { app.notify(isCloud((configured(info).find(d => d.id === id) || {}).kind) ? T('Назначение убрано. Копия в облаке осталась, вход — в «Хранилищах».') : T('Назначение убрано. Файлы копии на диске остались.')); go('home'); refresh(app); }))],
              [cancel, prev, btn(T('Сохранить'), 'btn', () => act(app, 'edit', { id, freq: bk.freq }, () => { go('home'); refresh(app); }), bad || bk.busy)])
          : nav(null, [cancel, prev, btn(T('Далее'), 'btn', () => (bk.flow === 'add' ? go('confirm') : toKey(app)), bad || bk.busy, true)])}`);
    }

    // ---------- ключ ----------
    if (step === 'key') {
      return wrap(html`
        ${sub(T('Запишите эти шесть слов и храните отдельно от сервера. Без них копию не открыть.'))}
        ${keyWords(bk.words)}
        ${showChoice(bk.show !== false, () => set(app, { show: true }), () => { if (bk.show !== false) askHide(); })}
        <div data-nav-row style="display: flex; flex: none">${radio(T('Я сохранил ключ'), !!bk.saved, () => set(app, { saved: !bk.saved }), 'checkbox')}</div>
        ${err}
        ${nav(null, [cancel, prev, btn(T('Далее'), 'btn', () => go('confirm'), !bk.saved)])}`);
    }
    if (step === 'keyview') {
      return wrap(html`
        ${sub(T('Запишите эти шесть слов и храните отдельно от сервера. Без них копию не открыть.'))}
        ${keyWords(bk.words)}
        ${showChoice(true, () => {}, askHide)}
        ${err}${nav(null, btn(T('Назад'), 'btn', () => back(app), false, true))}`);
    }

    // ---------- подтверждение копии ----------
    if (step === 'confirm') {
      const plans = [];
      const raid = raidDest(info);
      let hasSys = false;
      if (bk.flow === 'now') configured(info).forEach(d => { plans.push({ id: d.id, kind: d.kind, name: d.name, freq: d.freq }); if (d.freq.sys !== 'off') hasSys = true; });
      else {
        if (bk.flow === 'setup' && bk.useRaid && raid) { plans.push({ id: raid.id, kind: 'raid', name: raid.name, freq: { sys: 'daily' } }); hasSys = true; }
        const ext = found(info).find(d => d.id === bk.extId);
        if (ext) { plans.push({ id: ext.id, kind: ext.kind, name: ext.name, freq: bk.freq }); if (bk.freq.sys !== 'off') hasSys = true; }
      }
      // Один блок на назначение: куда, что и как часто, размер первой копии и свободное место
      const planBlock = p => {
        const last = ((((info.status || {}).dests || {})[p.id]) || {}).last || {}, dest = found(info).find(d => d.id === p.id);
        const n = need(info, p.id, p.freq), free = dest ? dest.free : null, groups = GROUPS.filter(g => p.freq[g] && p.freq[g] !== 'off');
        return html`<div style="display: flex; flex-direction: column">
          ${kv(T('Куда'), kindName(p.kind) + (p.name === kindName(p.kind) ? ' · ' + T('облако') : ' · ' + p.name))}
          ${groups.map(g => kv(groupName(g), freqName(p.freq[g]) + ' · ' + (last[g] ? T('только изменения') : size(groupSize(info, g)))))}
          ${n == null ? null : kv(T('Первая копия'), n === 0 ? T('только изменения') : size(n) + (free != null ? ' · ' + T('свободно {x}', { x: size(free) }) : ''))}
        </div>`;
      };
      const keep = (info.config && info.config.keep) || { daily: 7, weekly: 4, monthly: 2 };
      const apps = (info.apps || []).map(itemName).join(', ');
      const toCloud = (bk.flow === 'now' ? configured(info).map(d => d.kind) : [(found(info).find(d => d.id === bk.extId) || {}).kind]).some(isCloud);
      const hasBig = plans.some(p => GROUPS.some(g => g !== 'sys' && p.freq[g] && p.freq[g] !== 'off'));
      const adguard = (info.apps || []).some(a => /adguard/i.test(a));
      return wrap(html`
        ${info.playing ? strip(YELLOW, T('Сейчас идёт фильм. Копия начнётся сама, когда просмотр закончится.')) : null}
        <div style="display: flex; gap: 32px; flex: 1; min-height: 0">
          <div class="rpanel" style="flex: 1; gap: 10px">
            ${panelHead(T('Что получится'))}
            ${plans.map((p, i) => html`${i ? html`<div style="height: 1px; background: rgba(255,255,255,.12); margin: 4px 0"></div>` : null}${planBlock(p)}`)}
            ${kv(T('Хранить версий'), T('{d} дневных · {w} недельных · {m} месячных', { d: keep.daily, w: keep.weekly, m: keep.monthly }))}
            ${toCloud ? sub(T('Первая отправка в облако может идти несколько дней и продолжится сама, если прервётся. Скорость: «Параметры хранения».')) : null}
          </div>
          <div class="rpanel" style="width: 470px; flex: none; border-color: rgba(255,230,0,.4); gap: 16px">
            ${panelHead(T('Процесс копирования'), YELLOW)}
            ${phases(hasSys ? [
              info.vpn ? [T('Интернет блокируется'), T('VPN включён: пока он не подключится снова, ничего не уйдёт в сеть. Домашняя сеть и пульт работают.')] : null,
              [T('Программы останавливаются'), (apps ? apps + '. ' : '') + T('Так базы копируются целыми. Займёт несколько минут, в первый раз дольше.'), null,
                adguard ? T('Без AdGuard Home сайты на других устройствах могут не открываться.') : null],
              [T('Копируются настройки и базы'), T('Данные программ и настройки Slimhub попадают в копию.')],
              [T('Программы запускаются'), T('Сервер снова работает как обычно.')],
              hasBig ? [T('Большие файлы копируются в фоне'), T('Фото, фильмы, музыка и файлы идут уже после запуска, сервером можно пользоваться.')] : null
            ] : [
              [T('Программы не останавливаются'), T('Настройки и программы в эту копию не входят.')],
              hasBig ? [T('Файлы копируются в фоне'), T('Сервером можно пользоваться как обычно.')] : null
            ])}
            ${err}
          </div>
        </div>
        ${nav(null, [cancel, prev, info.playing
          ? btn(T('Начать после фильма'), 'btn', () => (bk.flow === 'now' ? startRun(app, true) : save(app, true)), bk.busy, true)
          : btn(bk.flow === 'now' ? T('Начать копирование') : T('Сохранить и сделать копию'), 'btn', () => (bk.flow === 'now' ? startRun(app, false) : save(app, false)), bk.busy, true)])}`);
    }

    // ---------- ход операции ----------
    // Время: на этапах и общий остаток считаются в feed(); здесь только показ (округление до «около N мин», чтобы цифры не мельтешили).
    const E = (app.bkEta && app.bkEta.t) || {};
    const span = sec => {
      if (sec == null) return '';
      if (sec < 45) return T('меньше минуты');
      const m = Math.round(sec / 60);
      if (m < 60) return T('около {m} мин', { m: m < 10 ? m : Math.round(m / 5) * 5 });
      let h = Math.floor(m / 60), r = Math.round((m % 60) / 10) * 10;
      if (r === 60) { h += 1; r = 0; }
      return r && h < 10 ? T('около {h} ч {m} мин', { h, m: r }) : T('около {h} ч', { h });
    };
    const rate = n => size(n) + T('/с');
    const over = x => ['ok', 'skip', 'error'].includes(x.status);
    const est = x => x.est || 60;
    const left = x => (over(x) ? 0 : x.status === 'run' && E[x.id] && E[x.id].left != null ? E[x.id].left : est(x));
    // шаг без счётчика (остановка программ, VPN) движется по времени с начала, но не доходит до конца сам
    const frac = x => (over(x) ? 1 : x.unit === 's' && !x.done && x.started && x.status === 'run' ? Math.min(0.9, (Date.now() / 1000 - x.started) / est(x))
      : x.total ? Math.min(1, x.done / x.total) : 0);
    const part = list => { const w = list.reduce((a, x) => a + est(x), 0) || 1; return list.reduce((a, x) => a + frac(x) * est(x), 0) / w; };
    const sumLeft = list => list.reduce((a, x) => a + left(x), 0);
    const bar = p => html`<div class="rbar"><i style=${'width: ' + Math.max(2, Math.min(100, p * 100)) + '%'}></i></div>`;
    const stepName = (id, restore) => ({ check: restore ? T('Чтение копии') : T('Проверка свободного места'), download: T('Получение настроек из копии'), block: T('Блокировка интернета'),
      stop: T('Остановка программ'), copy: T('Копия настроек и баз'), replace: T('Замена данных'), start: T('Запуск программ'),
      vpn: T('VPN подключается, интернет открывается'), upload: T('Отправка настроек и программ в облако'), keep: T('Удаление старых версий и проверка') })[id] || groupName(id) || id;
    const label = (x, restore) => (x.group ? groupName(x.group) + (x.dest ? ' → ' + x.dest : '') : stepName(x.id, restore));
    // Подробности текущего этапа: что происходит, сколько сделано, с какой скоростью, не ограничена ли сеть
    const detail = x => {
      const r = E[x.id], bytes = x.unit === 'B';
      return html`<div style="display: flex; flex-direction: column; gap: 6px; margin-top: 6px">
        ${x.text ? sub(x.text) : null}
        ${bytes ? html`${bar(frac(x))}${sub(T('{a} из {b}', { a: size(x.done), b: size(x.total) }) + (r && r.rate > 0 ? ' · ' + rate(r.rate) : '')
          + (x.cap ? ' · ' + T('ограничено до {x}', { x: rate(x.cap) }) : ''))}` : null}</div>`;
    };
    const rowTime = x => (over(x) ? null : x.status === 'run' ? T('осталось {t}', { t: span(left(x)) }) : span(est(x)));
    const stepRow = (x, restore) => html`<div class="rrow" style=${'height: auto; min-height: 36px; align-items: flex-start; padding: 5px 0; opacity: ' + (x.status === 'wait' ? '.55' : '1')}>
      <span class=${'rdot' + (x.status === 'ok' ? ' ok' : x.status === 'run' ? ' run' : x.status === 'error' ? ' err' : '')}>${x.status === 'ok' ? '✓' : x.status === 'error' ? '✕' : ''}</span>
      <div style="flex: 1; min-width: 0"><div style="display: flex; justify-content: space-between; gap: 16px; align-items: baseline">
        <span style=${'font-weight: ' + (x.status === 'run' ? 600 : 400)}>${label(x, restore)}</span>
        <span style=${'font-size: 14px; white-space: nowrap; color: ' + (x.status === 'run' ? '#E6EDF3' : GREY)}>${rowTime(x)}</span></div>
        ${x.status === 'run' ? detail(x) : null}</div></div>`;
    // Фоновая часть: файлы, фото, фильмы и музыка идут после запуска программ, сервером можно пользоваться
    const bgBlock = (job, restore, finished) => {
      const list = job.bg || [], p = part(list), t = sumLeft(list), active = list.some(x => x.status !== 'ok');
      return html`<div class="rpanel" style="gap: 10px">
        <div style="display: flex; justify-content: space-between; align-items: baseline"><span style="font: 700 20px Manrope, sans-serif">${restore ? T('Фото, фильмы и музыка догружаются') : T('Большие файлы копируются')}</span>
          <span style="font: 800 26px Manrope, sans-serif">${active ? Math.floor(p * 100) + ' %' : '✓'}</span></div>
        ${bar(p)}
        ${sub(active ? T('Осталось {t}. Идёт в фоне, сервером можно пользоваться как обычно.', { t: span(t) }) : T('Готово.'))}
        <div style="display: flex; flex-direction: column; margin-top: 4px">${list.map(x => stepRow(x, restore))}</div></div>`;
    };
    if (step === 'run') {
      const job = bk.job, restore = bk.flow === 'restore', steps = (job && job.steps) || [], bgl = (job && job.bg) || [];
      const cur = steps.find(x => x.status === 'run'), p = part(steps);
      return wrap(html`
        <div style="display: flex; gap: 64px; align-items: stretch; padding-top: 6px; flex: 1; min-height: 0; margin-bottom: 14px">
          <div style="flex: none; width: 280px; display: flex; flex-direction: column; align-items: center; gap: 18px">
            <div style="position: relative; width: 240px; height: 240px">
              <svg width="240" height="240" viewBox="0 0 260 260" aria-hidden="true"><circle cx="130" cy="130" r="112" fill="none" stroke="rgba(255,255,255,.1)" stroke-width="16"/>
                <circle cx="130" cy="130" r="112" fill="none" stroke="#4ADE80" stroke-width="16" stroke-linecap="round" stroke-dasharray="704" stroke-dashoffset=${704 * (1 - p)} transform="rotate(-90 130 130)" style="transition: stroke-dashoffset .6s"/></svg>
              <div style="position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 0 30px">
                <span style="font: 800 50px Manrope, sans-serif">${Math.floor(p * 100)} %</span>
</div>
            </div>
            ${job ? null : sub(T('Запускаю…'))}
            ${netBox(job)}
          </div>
          <div style="flex: 1; min-width: 0; display: flex; flex-direction: column">
            ${steps.map(x => stepRow(x, restore))}
            ${bgl.length ? html`<div class="rpanel" style="margin-top: auto; gap: 6px; padding: 14px 24px; flex: none">
              <div style="display: flex; justify-content: space-between; align-items: baseline"><span style="font-weight: 600; font-size: 16px">${restore ? T('Дальше, в фоне: фото, фильмы и музыка') : T('Дальше, в фоне: большие файлы')}</span>
                <span style="font-size: 14px; color: #8B98A7">${span(sumLeft(bgl))}</span></div>
              ${bgl.map(x => html`<div style="display: grid; grid-template-columns: minmax(0,1fr) 90px 150px; gap: 12px; font-size: 15px; line-height: 24px"><span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${label(x, restore)}</span><span style="color: #8B98A7; text-align: right">${x.unit === 'B' ? size(x.total) : ''}</span><span style="color: #8B98A7; text-align: right; white-space: nowrap">${span(est(x))}</span></div>`)}
            </div>` : null}
          </div>
        </div>`);
    }

    // ---------- результат ----------
    const result = (color, mark, head, text, buttons, extra) => wrap(html`
      <div style="display: flex; align-items: center; gap: 20px; flex: none">
        <span style=${'flex: none; width: 60px; height: 60px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font: 800 30px Manrope, sans-serif; '
          + (color === GREEN ? 'background: #4ADE80; color: #06210F' : 'border: 2px solid ' + color + '; color: ' + color)}>${mark}</span>
        <div><div style="font: 800 28px Manrope, sans-serif">${head}</div>
          <div style="color: #8B98A7; font-size: 16px; margin-top: 4px; max-width: 1100px; line-height: 1.45">${text}</div></div>
      </div>
      ${extra || null}${err}${nav(null, buttons)}`);
    if (step === 'done') {
      const restore = bk.flow === 'restore';
      const slim = restore && ((bk.job && bk.job.result && bk.job.result.items) || []).includes('slim');
      const res = (bk.job && bk.job.result) || {};
      // Данные записаны, поэтому всё, что не получилось после этого (VPN, Runtipi, запуск программ), — предупреждение, а не ошибка
      const vpnDown = res.vpn === 'failed';
      const told = info && info.config && info.config.notify && info.config.notify.url;
      const warn = [
        vpnDown ? T('VPN не подключился') + '. ' + T('Интернет на сервере остаётся заблокированным. Домашняя сеть и пульт работают.')
          + (told ? ' ' + T('Уведомление ntfy отправлено без VPN: это единственное исключение, сервис ntfy видит ваш IP-адрес.') : '') : null,
        Object.values(res.waiting || {}).length ? (Object.values(res.waiting).includes('vpn') ? T('Копия в облако ещё не отправлена: она уйдёт сама, когда подключится VPN.') : T('Отправка в облако не закончена и продолжится сама.')) : null,
        restore && res.runtipi === 'not_started' ? T('Runtipi не запустился. Запустите его вручную или перезагрузите сервер.') : null,
        restore && (res.skipped || []).length ? T('Массива {x} на этом сервере нет, его файлы не восстановлены.', { x: res.skipped.join(', ') }) : null,
        restore && res.runtipi === 'skipped' ? T('Runtipi не перезапущен. Перезагрузите сервер, чтобы он применил восстановленные настройки.') : null,
        restore && res.apps_failed ? T('Не все программы запустились снова. Проверьте их в списке контейнеров.') : null].filter(Boolean).join(' ');
      const retry = btn(T('Подключить снова'), 'btn', () => act(app, 'vpn-retry', {}, r => {
        if (r.connected) call('job').then(j => set(app, { job: (j && j.job) || bk.job, err: '' }, () => refresh(app)));
        else set(app, { err: T('VPN всё ещё не подключается') });
      }), bk.busy, true);
      const relaunch = btn(T('Перезапустить Slimhub'), 'btn', () => S.call('power', { action: 'relaunch' }), false, !vpnDown);
      const hasBg = !!(bk.job && (bk.job.bg || []).length), bgOn = bgActive(bk.job);
      const steps = (bk.job && bk.job.steps) || [];
      const extra = html`<div style="display: flex; gap: 24px; flex: none; align-items: flex-start">
        <div class="rpanel" style=${'flex: ' + (hasBg ? '0 0 520px' : '1')}>
          ${panelHead(restore ? T('Что сделано') : T('Что получилось'))}
          ${steps.map(x => html`<div class="rrow" style="height: 34px; font-size: 16px"><span class="rdot ok" style="width: 24px; height: 24px; font-size: 12px">✓</span>${label(x, restore)}</div>`)}</div>
        ${hasBg ? html`<div style="flex: 1; min-width: 0">${bgBlock(bk.job, restore)}</div>` : null}</div>`;
      const netBtn = bgOn && hasNet(bk.job) ? btn(T('Скорость сети'), 'btn', openNet) : null;
      const closeBtn = btn(bgOn ? (restore ? T('Закрыть, загрузка продолжится') : T('Закрыть, копирование продолжится')) : T('Готово'), bgOn ? 'btn' : 'btn go', () => close(app), false, !vpnDown && !slim);
      return result(warn ? YELLOW : GREEN, warn ? '!' : '✓', restore ? (bgOn ? T('Программы запущены') : T('Восстановление закончено')) : (bgOn ? T('Базы скопированы') : T('Копия готова')),
        warn ? warn
          : slim ? T('Настройки Slimhub восстановлены. Перезапустите лаунчер, чтобы они применились.')
          : bgOn ? (restore ? T('Фото, фильмы и музыка догружаются в фоне: смотреть их можно по мере появления. Окно можно закрыть, загрузка не прервётся.') : T('Большие файлы копируются в фоне. Окно можно закрыть, копирование не прервётся.'))
          : restore ? T('Программы запущены.') : info && configured(info).every(d => d.kind === 'raid') ? T('Копия лежит на RAID. Внешнюю копию можно добавить позже.') : T('Данные скопированы.'),
        vpnDown ? [slim ? relaunch : btn(T('Закрыть'), 'btn', () => close(app)), retry]
          : slim ? [netBtn, relaunch, closeBtn] : [netBtn, closeBtn], extra);
    }
    if (step === 'fail') {
      const steps = (bk.job && bk.job.steps) || [], restore = bk.flow === 'restore';
      const rest = restore && info && info.restore, pend = !restore && info ? info.pending || [] : [];
      const goes = rest ? rest.state === 'wait' || rest.state === 'retry' : pend.some(p => p.state !== 'user' && p.state !== 'stuck');
      const note = goes ? (restore ? T('Восстановление продолжится само, скачанное сохранено.') : T('Копия продолжится сама, отправленное сохранено.'))
        : rest ? T('Скачанное сохранено.') : '';
      return result(YELLOW, '✕', restore ? T('Восстановить не удалось') : T('Копия не удалась'), sentence([(bk.job && bk.job.message) || T('ошибка'), note]),
        [btn(T('Закрыть'), 'btn', () => close(app), false, true),
          rest || pend.length ? btn(T('Продолжить'), 'btn', () => resume(app, !!rest), bk.busy) : null],
        html`<div class="rpanel" style="gap: 0">${steps.map(x => stepRow(x, restore))}</div>`);
    }

    // ---------- восстановление ----------
    if (step === 'src') {
      const list = found(info).filter(d => d.has_repo), all = !configured(info).length || bk.anyCloud;
      const pick = d => () => set(app, { src: d.id, cloudKind: null, err: '' });
      return wrap(html`
        ${group(T('Найденные копии'), list.map((d, i) => mini({ title: kindName(d.kind), sel: bk.src === d.id, af: i === 0, fn: pick(d),
          note: d.cloud ? (d.name === kindName(d.kind) ? T('облако') : d.name) : (d.name || d.device) + (d.kind === 'raid' ? ' · ' + T('Настройки и программы') : '') })),
          info.sizing ? T('Ищу копии на дисках…') : T('Копий на дисках не найдено. Подключите диск с копией или войдите в облако.'))}
        ${all ? clouds(bk.cloudKind, k => set(app, { cloudKind: k, src: null, err: '' }), !list.length) : null}
        ${bk.busy ? sub(T('Открываю копию…')) : null}${err}
        ${nav([btn(T('Проверить источники'), 'btn', () => refresh(app)), all ? null : btn(T('Подключить хранилище'), 'btn', () => set(app, { anyCloud: true }))],
          [cancel, prev, btn(T('Далее'), 'btn', () => (bk.cloudKind ? startLogin(app, bk.cloudKind) : fromSource(app)), !(bk.src || bk.cloudKind) || bk.busy)])}`);
    }
    if (step === 'rkeytv') {
      const open_ = () => openCopy(app, undefined, () => go('what', { date: 0 }));
      return wrap(html`
        ${sub(T('Введите шесть слов ключа через пробел. Ключ показывался при настройке копирования.'))}
        <input class="in" data-autofocus="true" autocomplete="off" spellcheck="false" aria-label=${T('Ключ восстановления')} value=${bk.typed || ''} style="flex: none; height: 56px; font-size: 20px"
          onInput=${e => set(app, { typed: e.target.value })} onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); open_(); } }} />
        ${bk.busy ? sub(T('Открываю копию…')) : null}${err}
        ${nav(null, [cancel, prev, btn(T('Далее'), 'btn', open_, bk.busy || (bk.typed || '').trim().split(/[\s-]+/).length < 6)])}`);
    }
    if (step === 'what') {
      const items = bk.copy.dates[bk.date].items, noMedia = items.every(itemIsSys);
      const chosen = chosenItems(bk), short = lacking(bk, chosen);
      const mode = (m, title_, text, dis) => card({ title: title_, check: true, sel: bk.mode === m, dis, af: bk.mode === m, h: 138, text,
        note: m === 'pick' ? (bk.mode === 'pick' ? T('Выбрано: {n}', { n: chosen.length }) : '') : dis ? T('В этой копии нет фото и файлов')
          : size(bytes(bk, m === 'full' ? items : m === 'apps' ? items.filter(itemIsSys) : items.filter(i => i === 'slim'))), noteColor: dis ? YELLOW : GREEN,
        fn: () => set(app, { mode: m }) });
      return wrap(html`
        <div data-nav-row style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; flex: none">
          <span style="font-size: 16px; margin-right: 8px">${T('Копия от:')}</span>
          ${bk.copy.dates.slice(0, 6).map((d, i) => pill(when(d.run), bk.date === i, () => { if (i !== bk.date) { set(app, { date: i }); openCopy(app, d.run); } }))}
        </div>
        ${cards([
          mode('full', T('Полный комплект'), T('Slimhub, все программы, фото, видео и файлы'), noMedia),
          mode('apps', T('Slimhub и все программы'), T('Настройки и базы, без фото и файлов')),
          mode('slim', T('Только Slimhub'), T('Настройки, ярлыки, Runtipi'), !items.includes('slim')),
          mode('pick', T('Выбрать из списка'), T('Отдельные программы и данные'))
        ], 4)}
        ${bk.mode === 'pick' ? html`<div data-nav-row style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; flex: none">
          ${items.map(i => radio(itemName(i) + ' · ' + size((bk.copy.sizes || {})[i]), !!bk.picked[i], () => set(app, { picked: Object.assign({}, bk.picked, { [i]: !bk.picked[i] }) }), 'checkbox'))}</div>` : null}
        ${!chosen.length ? strip(YELLOW, T('Ничего не выбрано.'))
          : short ? strip(YELLOW, T('Не хватает места: нужно {need}, свободно {free} ({dest}). Продолжить нельзя, уменьшите выбор.', { need: size(short[0]), free: size(short[1]), dest: T('сервер') }))
          : strip(GREEN, T('Будет восстановлено: {x}', { x: size(bytes(bk, chosen)) }))}
        ${err}
        ${nav(null, [cancel, prev, btn(T('Далее'), 'btn', () => go('rconfirm'), bk.busy || !chosen.length || !!short)])}`);
    }
    if (step === 'rconfirm') {
      const chosen = chosenItems(bk), src = found(info).find(d => d.id === bk.src) || {}, fresh = !configured(info).length;
      const modeName = { full: T('Полный комплект'), apps: T('Slimhub и все программы'), slim: T('Только Slimhub'), pick: T('Выбрано из списка') }[bk.mode];
      const immich = chosen.some(i => /(^|\/)immich$/.test(i.slice(4))) && !chosen.includes('photo');
      const media = chosen.some(i => !itemIsSys(i));
      return wrap(html`
        ${info.playing ? strip(YELLOW, T('Сейчас идёт фильм. Восстановление можно начать после просмотра.'), btn(T('Проверить ещё раз'), 'btn', () => refresh(app))) : null}
        <div style="display: flex; gap: 32px; flex: 1; min-height: 0">
          <div class="rpanel" style="flex: 1; gap: 10px">
            ${panelHead(T('Что получится'))}
            ${kv(T('Откуда'), kindName(src.kind) + (src.name ? ' · ' + src.name : ''))}
            ${kv(T('Копия от'), when(bk.copy.dates[bk.date].run))}
            ${kv(T('Что'), modeName)}
            ${kv(T('Состав'), chosen.map(itemName).join(', '))}
            ${kv(T('Размер'), size(bytes(bk, chosen)))}
            ${fresh ? sub(T('Это новая установка: программы будут установлены заново.')) : null}
          </div>
          <div class="rpanel" style=${'width: 470px; flex: none; gap: 16px; border-color: ' + 'rgba(255,230,0,.4)'}>
            ${panelHead(fresh ? T('Обратите внимание') : T('Будет заменено'), YELLOW)}
            ${phases([
              [info.vpn ? T('Программы остановятся, интернет заблокирован') : T('Программы остановятся'), info.vpn ? T('Пока VPN не подключится снова. Домашняя сеть и пульт работают.') : T('На всё время замены данных.')],
              fresh ? null : [T('Прежние данные откладываются'), T('Настройки и программы переносятся в папку .slimhub-previous.')],
              fresh ? [T('Это может занять много часов'), T('Время зависит от размера копии. Сервер не выключайте.')]
                : [T('Изменения после этой даты исчезнут'), T('Только в выбранных программах и данных. Остальное не меняется.')],
              media ? [T('Фото и файлы догружаются в фоне'), T('Сначала вернутся настройки и программы, они заработают через несколько минут. Фото, фильмы и музыка загрузятся потом, в фоне: смотреть их можно по мере появления.')]
                : [T('Программы запускаются'), T('Сервер снова работает как обычно.')],
              immich ? [T('Immich без фото'), T('Новые фото останутся на диске, но могут не отображаться в Immich.'), YELLOW] : null
            ])}
            ${err}
          </div>
        </div>
        ${nav(null, [cancel, prev, btn(T('Восстановить'), 'btn', () => doRestore(app), bk.busy || info.playing)])}`);
    }

    // ---------- хранение и проверка ----------
    if (step === 'keep') {
      const keep = bk.keep || {};
      const row = (k, name, choices, note) => html`<div class="rtr" data-nav-row style="grid-template-columns: 250px 360px minmax(0,1fr); min-height: 50px">
        <span style="font-weight: 600">${name}</span><span style="color: #8B98A7">${note}</span>
        <span style="display: flex; gap: 8px">${choices.map(c => pill(c[1], keep[k] === c[0], () => set(app, { keep: Object.assign({}, keep, { [k]: c[0] }) })))}</span></div>`;
      const nums = list => list.map(n => [n, String(n)]);
      const L = keep.limit || {}, speeds = [[0, T('Нет')]].concat([50, 20, 10, 5, 2].map(n => [n, String(n)]));
      const lim = (dir, name, note) => html`<div class="rtr" data-nav-row style="grid-template-columns: 250px 360px minmax(0,1fr); min-height: 50px">
        <span style="font-weight: 600">${name}</span><span style="color: #8B98A7">${note}</span>
        <span style="display: flex; gap: 8px; flex-wrap: wrap">${speeds.map(c => pill(c[1], (L[dir] || 0) === c[0], () => set(app, { keep: Object.assign({}, keep, { limit: Object.assign({}, L, { [dir]: c[0] }) }) })))}</span></div>`;
      return wrap(html`
        ${sub(T('Каждая версия хранит только изменения, но удалённые файлы занимают место, пока есть в старых версиях. Обычно хватает значений по умолчанию.'))}
        <div class="rtbl">
          <div class="rtr th" style="grid-template-columns: 250px 360px minmax(0,1fr)"><span>${T('Версии')}</span><span></span><span>${T('Сколько хранить')}</span></div>
          ${row('daily', T('Дневные'), nums([0, 3, 5, 7, 9, 16, 30]), T('По умолчанию {n}', { n: 7 }))}
          ${row('weekly', T('Недельные'), nums([0, 1, 2, 4, 8, 16]), T('По умолчанию {n}', { n: 4 }))}
          ${row('monthly', T('Месячные'), nums([0, 1, 2, 3, 6]), T('По умолчанию {n}', { n: 2 }))}
          ${row('test', T('Проверка копий'), [[true, T('Включено')], [false, T('Выключено')]], T('Рекомендуем. Раз в месяц: целостность и пробное восстановление'))}
        </div>
        <div class="rtbl">
          <div class="rtr th" style="grid-template-columns: 250px 360px minmax(0,1fr)"><span>${T('Скорость сети')}</span><span></span><span>${T('Ограничение скорости')}</span></div>
          ${lim('up', T('Отправка в облако'), T('Для копирования в облако'))}
          ${lim('down', T('Загрузка из облака'), T('Для восстановления из облака'))}
        </div>
        ${sub(T('Ограничение задаётся в Мбит/с и касается только облаков. Копии на RAID и USB-диск идут на полной скорости. Остальную сеть оно освобождает для фильмов и звонков.'))}
        ${err}${nav(null, [prev, btn(T('Сохранить'), 'btn', () => act(app, 'settings', { keep, limit: keep.limit }, () => { go('home'); refresh(app); }), bk.busy, true)])}`);
    }

    // ---------- расписание ----------
    if (step === 'plan') {
      const p = bk.plan || {}, up = patch => set(app, { plan: Object.assign({}, p, patch) });
      const uses = f => configured(info).some(d => Object.values(d.freq).includes(f));
      const shift = m => { const [h, n] = p.time.split(':').map(Number), t = (h * 60 + n + m + 1440) % 1440; up({ time: String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(t % 60).padStart(2, '0') }); };
      const big = x => html`<span role="status" style="min-width: 96px; text-align: center; font: 800 26px Manrope, sans-serif">${x}</span>`;
      const row = (name, note, body) => html`<div class="rtr" data-nav-row style="grid-template-columns: 190px 270px minmax(0,1fr); min-height: 80px">
        <span style="font-weight: 600">${name}</span><span style="color: #8B98A7">${note}</span><span style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">${body}</span></div>`;
      const day = i => new Date(2024, 0, 1 + i).toLocaleDateString(locale(), { weekday: 'short' });   // 1 января 2024 — понедельник
      return wrap(html`
        <div class="rtbl">
          ${row(T('Время начала'), T('Одно на все копии'), [btn(T('−30 мин'), 'btn', () => shift(-30), false, true), big(p.time), btn(T('+30 мин'), 'btn', () => shift(30))])}
          ${uses('weekly') ? row(T('День недели'), T('Для еженедельных копий'), [0, 1, 2, 3, 4, 5, 6].map(i => pill(day(i), p.wday === i, () => up({ wday: i })))) : null}
          ${uses('monthly') ? row(T('День месяца'), T('Для ежемесячных копий'), [btn('−', 'btn', () => up({ mday: p.mday > 1 ? p.mday - 1 : 28 })), big(p.mday), btn('+', 'btn', () => up({ mday: p.mday < 28 ? p.mday + 1 : 1 }))]) : null}
        </div>
        ${sub(T('Во время копии настроек программы останавливаются на несколько минут. Если идёт фильм, копия начнётся после него.'))}
        ${sub(T('Если сервер в это время выключен, копия не делается: в «Система» появится предупреждение, следующая копия пойдёт в свой срок.'))}
        ${err}${nav(null, [prev, btn(T('Сохранить'), 'btn', () => act(app, 'settings', { schedule: p }, () => { go('home'); refresh(app); }), bk.busy)])}`);
    }

    // ---------- уведомления ----------
    if (step === 'noti') {
      const n = (info.config && info.config.notify) || { events: {} };
      const change = (patch) => act(app, 'settings', { notify: patch }, r => set(app, { info: Object.assign({}, info, { config: Object.assign({}, info.config, { notify: r.notify }) }) }));
      const EVENTS = [['error', T('Ошибка копирования')], ['nospace', T('Не хватает места')], ['vpn', T('VPN не подключился')], ['missed', T('Сервер был выключен')], ['stale', T('Копии давно не было')], ['success', T('Успешная копия')]];
      // последние отправленные уведомления открываются отдельным окном
      const sent = info.notify_log || [];
      const logBtn = btn(T('Последние уведомления'), 'btn', () => go('notilog'));
      const bell = html`<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="#8B98A7" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>`;
      const cap = t => html`<span style="font: 700 14px Manrope, sans-serif; letter-spacing: .08em; text-transform: uppercase; color: #8B98A7; flex: none; margin-top: 4px">${t}</span>`;
      const closeLbl = bk.direct ? T('Закрыть') : T('Назад');
      // 1. копирование не настроено
      if (!info.config) return wrap(html`
        <div class="rpanel" style="min-height: 210px; box-sizing: border-box; justify-content: center; gap: 12px; flex: none; margin-top: 8px">
          ${bell}<span style="font: 800 22px Manrope, sans-serif">${T('Уведомления пока недоступны')}</span>
          <span style="font-size: 16px; line-height: 1.45">${T('Они настраиваются вместе с резервным копированием: сообщение приходит на телефон, когда копия не удалась или давно не делалась.')}</span></div>
        ${nav(null, [btn(closeLbl, 'btn', () => back(app), false, true), bk.direct ? btn(T('Настроить копирование'), 'btn go', () => go('home')) : null])}`);
      // 2. уведомления выключены: что даёт и кнопка «Включить»
      if (!n.url) return wrap(html`
        <div data-nav-row style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; flex: none; margin-top: 8px">
          <button class="rcard" onClick=${() => change({ enable: true })} disabled=${!!bk.busy} style="min-height: 210px">
            <span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>
            <span style="font: 800 22px Manrope, sans-serif">${T('Включить уведомления')}</span>
            <span style="font-size: 16px; line-height: 1.45">${T('Сообщения на телефон через приложение ntfy')}</span>
            ${sub(T('Около минуты. Понадобится приложение ntfy на телефоне.'))}</button>
          <div class="rpanel" style="gap: 12px">${cap(T('О чём сообщим'))}
            ${EVENTS.slice(0, 5).map(e => html`<span style="display: flex; gap: 12px; font-size: 16px; line-height: 1.4"><span style="color: #4ADE80">✓</span>${e[1]}</span>`)}
            ${sub(T('Сообщения идут через сервер ntfy.sh: в них только название диска и что случилось.'))}</div>
        </div>
        ${err}${nav(sent.length ? logBtn : null, btn(closeLbl, 'btn', () => back(app), false, true))}`);
      // 3. включены: о чём сообщать и QR-код для подписки
      return wrap(html`
        <div data-nav-row style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; flex: none">
          ${EVENTS.map(e => html`<button class=${'rcard' + (n.events[e[0]] ? ' sel' : '')} role="checkbox" aria-checked=${n.events[e[0]] ? 'true' : 'false'} onClick=${() => change({ events: { [e[0]]: !n.events[e[0]] } })}
            style="min-width: 0; min-height: 60px; justify-content: center; padding: 10px 12px; border-radius: 14px"><span class="rchk" style="top: 50%; margin-top: -12px; right: 10px"></span><span style="font: 700 14px Manrope, sans-serif; line-height: 1.25; padding-right: 30px; overflow-wrap: anywhere">${e[1]}</span></button>`)}
        </div>
        ${ui.qr({ cap: T('Приложение ntfy'), title: T('Подключите телефон'), steps: [T('Установите приложение ntfy.'), T('Наведите камеру телефона на QR-код.'), T('Подпишитесь на тему.')],
          note: T('В сообщениях только название диска и что случилось. Они идут через сервер ntfy.sh.'), state: 'idle', url: n.url, address: n.url.replace('https://', ''), status: T('Тема для подписки') })}
        ${err}${nav([btn(T('Выключить уведомления'), 'btn', () => change({ enable: false })), logBtn], btn(T('Готово'), 'btn go', () => (bk.direct ? close(app) : go('home')), false, true))}`);
    }
    if (step === 'notilog') {
      const sent = (info.notify_log || []).slice(-10).reverse();
      return wrap(html`
        ${sent.length ? html`<div class="rtbl">
          <div class="rtr th" style="grid-template-columns: 220px minmax(0, 1fr) 160px"><span>${T('Когда')}</span><span>${T('Сообщение')}</span><span>${T('Статус')}</span></div>
          ${sent.map(x => html`<div class="rtr" style="grid-template-columns: 220px minmax(0, 1fr) 160px; min-height: 52px">
            <span style="color: #8B98A7">${when(x.ts)}</span><span>${x.text}</span>
            <span style="display: flex; align-items: center; gap: 8px"><span class="rled" style=${'background: ' + (x.sent ? GREEN : YELLOW)}></span>${x.sent ? T('отправлено') : T('не доставлено')}</span></div>`)}</div>`
          : sub(T('Пока ничего не отправлялось.'))}
        ${nav(null, [prev])}`);
    }
    return wrap(nav(null, btn(T('Закрыть'), 'btn', () => close(app), false, true)));
  }

  window.SlimhubBackup = { open, close, back, stop, render, attention };
})();
