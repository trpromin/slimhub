/* Slimhub — окно «Сетевые папки» (SMB): включение, папки, пользователи, подключение.
 * Построено как «Диски и RAID» и «Резервные копии» (классы .rwiz из app.css). Команда лаунчера shares
 * (slimhub/shares.py): всё, что требует прав root, делает помощник slimhub-shares; в демо отвечает bridge.js.
 * app — компонент лаунчера; состояние окна — app.state.sh, открыто ли окно — app.state.shOpen.
 */
(function () {
  'use strict';
  const { html } = window.htmPreact;
  const S = window.Slimhub;
  const { T } = window.SlimhubI18n;

  const GREEN = '#4ADE80', YELLOW = '#FFE600', GREY = '#8B98A7';
  const LOCALES = { en: 'en-US', ru: 'ru-RU', de: 'de-DE' };
  const call = (action, data) => S.call('shares', { action, data: data || {} });
  const size = n => {
    const f = (v, d) => v.toLocaleString(LOCALES[window.SlimhubI18n.lang] || 'ru-RU', { maximumFractionDigits: d });
    return n >= 1e12 ? f(n / 1e12, 1) + ' ' + T('ТБ') : f(n / 1e9, 0) + ' ' + T('ГБ');
  };
  const rightName = r => ({ no: T('Нет доступа'), ro: T('Просмотр'), rw: T('Изменение') })[r];
  const okUser = u => /^[a-z][a-z0-9_-]{1,30}$/.test(u);
  const okName = n => { const t = n.trim(); return !!t && t.length <= 60 && !/[\\/\[\]:|<>+=;,*?"%#]/.test(t) && t[0] !== '.' && t[t.length - 1] !== '.'; };
  // Тексты готовых папок; пути и наличие сообщает сервер
  const presetText = () => ({
    share: [T('Общая папка'), T('Документы и обмен файлами'), T('Новая пустая папка')],
    movies: [T('Фильмы'), T('Копировать фильмы с компьютера'), T('Медиатека Jellyfin')],
    tv: [T('Сериалы'), T('Копировать сериалы с компьютера'), T('Медиатека Jellyfin')],
    music: [T('Музыка'), T('Музыкальная коллекция'), T('Медиатека Navidrome')],
    photo: [T('Фото и видео (Immich)'), T('Снимки с телефонов'), T('Только просмотр')],
    down: [T('Загрузки'), T('Готовые загрузки'), T('Папка программ Runtipi')]
  });
  const presetsOf = info => { const t = presetText(); return info.presets.map(p => Object.assign({ name: t[p.id][0], text: t[p.id][1], note: t[p.id][2] }, p)); };
  // Пароль, который легко набрать пультом и на телефоне
  const WORDS = ['maple', 'orbit', 'harbor', 'violin', 'copper', 'meadow', 'lantern', 'river', 'granite', 'walnut', 'summit', 'velvet', 'falcon', 'amber', 'cedar', 'comet'];
  const makePass = () => { const r = crypto.getRandomValues(new Uint16Array(4)); return [0, 1, 2].map(i => WORDS[r[i] % WORDS.length]).join('-') + '-' + (10 + r[3] % 90); };

  // ---------- состояние ----------
  const stopPhone = app => { clearInterval(app.shPhone); call('phone-stop'); };
  const set = (app, patch, done) => {
    const moved = patch.step && patch.step !== (app.state.sh || {}).step;
    if (moved && (app.state.sh || {}).step === 'phone') stopPhone(app);
    app.setState(s => ({ sh: Object.assign({}, s.sh, patch) }), done);
    if (moved) focusStep(app);
  };
  function focusStep(app) {
    setTimeout(() => {
      const root = document.querySelector('[data-modal="shOpen"]');
      if (!root || !app.state.shOpen) return;
      const el = root.querySelector('[data-autofocus]:not([disabled])') || root.querySelector('button:not([disabled]), input');
      if (el) el.focus();
    }, 40);
    // итоговый экран «Как подключиться»: фокус на «Готово», даже если окно успело перерисоваться после первой попытки
    setTimeout(() => {
      const root = document.querySelector('[data-modal="shOpen"]'), sh = app.state.sh || {};
      if (!root || !app.state.shOpen || !['done', 'howto'].includes(sh.step)) return;
      const el = root.querySelector('[data-autofocus]:not([disabled])');
      if (el && !root.contains(document.activeElement)) el.focus();
    }, 450);
  }
  function refresh(app, patch) {
    return call('scan').then(r => {
      if (!app.state.shOpen) return;
      if (!r || !r.ok) return set(app, { busy: false, err: (r && r.error) || T('Не получилось. Попробуйте ещё раз.') });
      const first = !app.state.sh.info;
      set(app, Object.assign({ info: r, busy: false }, patch || {}));
      if (first) focusStep(app);
    });
  }
  function act(app, action, data, next) {
    set(app, { busy: true, err: '' });
    call(action, data).then(r => {
      if (!app.state.shOpen) return;
      if (!r || !r.ok) return set(app, { busy: false, err: (r && r.error) || T('Не получилось. Попробуйте ещё раз.') });
      refresh(app, typeof next === 'function' ? next(r) : next);
    });
  }
  function open(app) {
    stop(app);
    // настройка, начатая раньше, идёт в помощнике: окно показывает её ход дальше
    app.setState({ shOpen: true, sh: { step: 'home', flow: '' } }, () => refresh(app).then(() => {
      const j = app.state.shOpen && app.state.sh.info && app.state.sh.info.job;
      if (j && j.state === 'running') { set(app, { step: 'run', flow: 'setup', job: j }); watch(app); }
    }));
  }
  const running = sh => sh.step === 'run' && (!sh.job || sh.job.state === 'running');
  function stop(app) { clearInterval(app.shTimer); if ((app.state.sh || {}).step === 'phone') stopPhone(app); }
  function close(app) {
    stop(app);
    app.setState({ shOpen: false, sh: null });
  }
  function back(app) {
    const sh = app.state.sh || {};
    if (running(sh)) return app.notify(T('Дождитесь окончания операции'));
    if (sh.step === 'run') return set(app, { step: sh.sel ? 'access' : 'home', flow: sh.sel ? 'setup' : '', err: '', busy: false, job: null });
    const setup = sh.flow === 'setup';
    const up = ({
      folders: 'home', access: 'folders', confirm: 'access', pick: 'home', browse: 'pick',
      edit: sh.draft && sh.draft.isNew ? (sh.draft.custom ? 'browse' : 'pick') : 'home',
      users: 'home', user: 'users', phone: setup ? 'access' : 'user', howto: 'home', opts: 'home', ask: sh.askFrom
    })[sh.step];
    if (up) set(app, { step: up, err: '', busy: false }); else close(app);
  }

  function watch(app) {
    clearInterval(app.shTimer);
    app.shTimer = setInterval(() => call('job').then(r => {
      if (!app.state.shOpen || app.state.sh.step !== 'run') return clearInterval(app.shTimer);
      if (!r || !r.job || r.job.state === 'running') return r && r.job && set(app, { job: r.job });
      clearInterval(app.shTimer);
      if (r.job.state === 'done') return refresh(app, { job: r.job, step: 'done', pass: '' });
      set(app, { job: r.job });
      focusStep(app);
    }), 400);
  }
  function startRun(app) {
    const sh = app.state.sh, names = presetText();
    set(app, { busy: true, err: '' });
    call('setup', { presets: sh.sel.map(id => ({ id, name: names[id][0] })), user: sh.user, pass: sh.pass }).then(r => {
      if (!app.state.shOpen) return;
      if (!r || !r.ok) return set(app, { busy: false, err: (r && r.error) || T('Не получилось. Попробуйте ещё раз.') });
      set(app, { step: 'run', job: null, busy: false });
      watch(app);
    });
  }
  function askPhone(app) {
    clearInterval(app.shPhone);
    const from = app.state.sh;
    call('phone-start', { user: from.fixUser ? from.user : null }).then(r => {
      if (!app.state.shOpen) return;
      if (!r || !r.ok) return set(app, { err: (r && r.error) || T('Не получилось. Попробуйте ещё раз.') });
      set(app, { step: 'phone', phone: r, err: '' });
      app.shPhone = setInterval(() => call('phone-poll').then(p => {
        if (!app.state.shOpen || app.state.sh.step !== 'phone') return clearInterval(app.shPhone);
        if (p.state === 'expired') { clearInterval(app.shPhone); return set(app, { phone: Object.assign({}, app.state.sh.phone, { expired: true }) }); }
        if (p.state !== 'ok') return;
        const sh = app.state.sh;
        set(app, { step: sh.flow === 'setup' ? 'access' : 'user', user: p.user, pass: p.pass, showPass: false, fromPhone: true });
      }), 1000);
    });
  }
  const browse = (app, path) => call('ls', { path }).then(r => {
    if (!app.state.shOpen) return;
    if (!r || !r.ok) return set(app, { err: (r && r.error) || T('Не получилось. Попробуйте ещё раз.') });
    set(app, { step: 'browse', dir: r, newDir: null, err: '' });
    focusStep(app);
  });

  // ---------- экраны ----------
  function render(app, ui) {
    const sh = app.state.sh || { step: 'home' }, info = sh.info, step = sh.step;
    const go = (s, extra) => set(app, Object.assign({ step: s, err: '' }, extra || {}));
    const sub = (t, c) => html`<span style=${'font-size: 14px; line-height: 1.45; color: ' + (c || GREY)}>${t}</span>`;
    const btn = (label, fn, dis, af) => html`<button class="btn" disabled=${!!dis} data-autofocus=${af ? 'true' : null} onClick=${fn} style="flex: none; height: 56px; padding: 0 28px; font-size: 18px">${label}</button>`;
    const small = (label, fn, dis) => html`<button class="btn" disabled=${!!dis} onClick=${fn} style="flex: none">${label}</button>`;
    const pill = (label, on, fn, dis) => html`<button class=${'pill' + (on ? ' on' : '')} disabled=${!!dis} aria-pressed=${on ? 'true' : 'false'} onClick=${fn} style=${dis ? 'opacity: .4' : ''}>${label}</button>`;
    const nav = (left, right) => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: auto 0 14px; flex: none">
      <div style="display: flex; gap: 12px; flex-wrap: wrap">${left}</div><div style="display: flex; gap: 12px">${right}</div></div>`;
    const cancel = btn(T('Отмена'), () => (sh.flow === 'setup' ? close(app) : go('home'))), prev = btn(T('Назад'), () => back(app));
    const err = sh.err ? html`<span role="alert" style=${'font-size: 15px; color: ' + YELLOW}>${sh.err}</span>` : null;
    const strip = (c, text, action) => html`<div data-nav-row style=${'display: flex; align-items: center; gap: 14px; min-height: 52px; box-sizing: border-box; padding: 6px 8px 6px 20px; border-radius: 14px; font-size: 16px; line-height: 1.4; flex: none; border: 1px solid ' + c + '66; background: ' + c + '14'}>
      <span class="rled" style=${'background: ' + c + '; width: 12px; height: 12px'}></span><span style="flex: 1">${text}</span>${action || null}</div>`;
    const panelHead = t => html`<span style="font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: #8B98A7">${t}</span>`;
    const kv = (k, v) => html`<div class="rkv"><span style="color: #8B98A7; flex: none">${k}</span><span style="font-weight: 600; text-align: right; min-width: 0; overflow-wrap: anywhere">${v}</span></div>`;
    const toggle = (title, note, on, fn) => html`<div data-nav-row style="display: flex; justify-content: space-between; align-items: center; gap: 24px; min-height: 58px">
      <div style="display: flex; flex-direction: column; gap: 3px"><span style="font-weight: 600; font-size: 17px">${title}</span>${note ? sub(note) : null}</div>
      <button class=${'sw' + (on ? ' on' : '')} role="switch" aria-checked=${on ? 'true' : 'false'} aria-label=${title} onClick=${fn}></button></div>`;
    const cut = 'overflow: hidden; text-overflow: ellipsis; white-space: nowrap';

    const STEPS = [['folders', T('Папки')], ['access', T('Вход')], ['confirm', T('Подтверждение')], ['run', T('Выполнение')]];
    const stepper = () => {
      if (sh.flow !== 'setup' || step === 'home') return null;
      const cur = step === 'done' ? STEPS.length : STEPS.findIndex(n => n[0] === (step === 'phone' ? 'access' : step));
      return html`<div class="rsteps" style=${'--w: ' + 140 * STEPS.length + 'px'}>${STEPS.map((n, i) => html`<span class=${'rst' + (i < cur ? ' dn' : i === cur ? ' cur' : '')}><b>${i < cur ? '✓' : i + 1}</b>${n[1]}</span>`)}</div>`;
    };
    const title = ({ pick: T('Добавить папку'), browse: T('Выбор папки'), edit: sh.draft && !sh.draft.isNew ? sh.draft.old : T('Добавить папку'), users: T('Пользователи'),
      user: sh.fixUser ? T('Новый пароль') : T('Новый пользователь'), howto: T('Как подключиться'), opts: T('Параметры') })[step] || T('Сетевые папки');
    const wrap = body => html`
  <div class="rwiz" data-modal="shOpen" role="dialog" aria-label=${title}>
    <div class="rtop"><h2>${title}</h2>${stepper()}</div>
    <div class="rbody">${body}</div>
    <div class="rfoot"><span><kbd>← → ↑ ↓</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('подтвердить')}</span>${running(sh) ? null : html`<span><kbd>Back</kbd>${T('назад')}</span>`}</div>
  </div>`;
    if (!info) return wrap(sub(T('Читаю настройки…')));

    const win = '\\\\' + (info.opts.discover ? info.name : info.ip), url = 'smb://' + info.ip;
    const noRaid = () => (!info.systemDisk ? null : strip(YELLOW, T('RAID не создан: папки лежат на системном диске, свободно {x}.', { x: size(info.free) }),
      small(T('Диски и RAID'), () => { close(app); app.openRaid(); })));
    const rights = s => {
      const by = r => info.users.filter(u => s.access[u] === r);
      const p = [by('rw').length ? T('изменение: {x}', { x: by('rw').join(', ') }) : '', by('ro').length ? T('просмотр: {x}', { x: by('ro').join(', ') }) : ''].filter(Boolean).join(' · ');
      return p || T('никому не открыта');
    };

    // ---------- главный экран ----------
    if (step === 'home' && !info.configured) {
      const line = t => html`<div style="display: flex; gap: 12px; font-size: 16px; line-height: 1.45"><span style=${'color: ' + GREEN}>✓</span><span>${t}</span></div>`;
      return wrap(html`
        ${info.installed ? strip(GREY, T('Доступ по сети выключен. Файлы сервера с других устройств не видны.'))
          : strip(YELLOW, T('Сетевые папки не установлены. Обновите Slimhub на сервере: sudo ./install.sh'))}
        ${err}
        ${noRaid()}
        <div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; flex: none; margin-top: 8px">
          <button class="rcard" data-autofocus="true" disabled=${!info.installed} onClick=${() => go('folders', { flow: 'setup', sel: ['share', 'movies'], user: '', pass: '', showPass: false, fixUser: false, fromPhone: false })} style="min-height: 210px">
            <span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>
            <span style="font: 800 22px Manrope, sans-serif">${T('Настроить сетевые папки')}</span>
            <span style="font-size: 16px; line-height: 1.45">${T('Выбрать папки и задать имя и пароль для входа')}</span>
            ${sub(T('Около минуты. Программы не останавливаются.'))}</button>
          <div class="rpanel" style="gap: 14px">${panelHead(T('Что это даёт'))}
            ${line(T('Папки сервера открываются на компьютере и телефоне как обычные.'))}
            ${line(T('Фильмы и музыку можно копировать на сервер прямо с компьютера.'))}
            ${line(T('Вход только по имени и паролю и только из домашней сети.'))}</div>
        </div>
        ${nav(null, btn(T('Закрыть'), () => close(app)))}`);
    }
    if (step === 'home') {
      const cols = 'grid-template-columns: 210px minmax(0,1fr) minmax(0,1fr) 130px 130px; min-height: 54px';
      const n = info.on ? info.clients.length : 0;
      return wrap(html`
        ${info.on ? strip(GREEN, html`${T('Доступ включён')}<span style="color: #8B98A7"> · Windows: </span>${win}<span style="color: #8B98A7"> · macOS, Linux, ${T('телефон')}: </span>${url}`, small(T('Как подключиться'), () => go('howto', { os: 'win' })))
          : strip(GREY, T('Доступ выключен. Папки и пользователи сохранены.'), small(T('Включить'), () => act(app, 'power', { on: true }), sh.busy))}
        ${noRaid()}
        ${info.shares.length ? html`<div class="rtbl" style="flex: 0 1 auto; min-height: 90px; overflow-y: auto">
          <div class="rtr th" style="grid-template-columns: 210px minmax(0,1fr) minmax(0,1fr) 130px 130px"><span>${T('Папка')}</span><span>${T('Где лежит')}</span><span>${T('Доступ')}</span><span>${T('Сейчас')}</span><span></span></div>
          ${info.shares.map((s, i) => { const c = info.on ? info.clients.filter(x => x.share === s.id).length : 0; return html`<div class="rtr" key=${s.id} data-nav-row style=${cols}>
            <span style=${'font-weight: 600; ' + cut}>${s.name}</span><span style=${'color: #8B98A7; ' + cut} title=${s.path}>${s.path.replace(info.root, '…')}</span><span style=${cut}>${rights(s)}</span>
            <span style=${'color: ' + (c ? GREEN : GREY)}>${c ? T('открыта: {n}', { n: c }) : '—'}</span>
            <button class="btn" data-autofocus=${i ? null : 'true'} onClick=${() => go('edit', { flow: '', draft: Object.assign({}, s, { access: Object.assign({}, s.access), old: s.name }) })}>${T('Изменить')}</button></div>`; })}</div>`
          : sub(T('Открытых папок нет. Добавьте первую.'))}
        ${n ? sub(T('Подключены: {x}', { x: info.clients.map(c => c.host + ' (' + c.user + ')').filter((x, i, a) => a.indexOf(x) === i).join(', ') })) : null}
        ${err}
        ${nav([btn(T('Добавить папку'), () => go('pick', { flow: 'add' }), false, !info.shares.length), btn(T('Пользователи'), () => go('users', { flow: '' })), btn(T('Параметры'), () => go('opts', { flow: '' })),
          info.on ? btn(T('Выключить доступ'), () => go('ask', { flow: '', askFrom: 'home', ask: { title: T('Выключить доступ по сети?'), text: T('Папки перестанут открываться на других устройствах, незаконченное копирование прервётся. Файлы, папки и пользователи сохранятся.'), yes: T('Выключить'), act: ['power', { on: false }] } })) : null],
          btn(T('Закрыть'), () => close(app)))}`);
    }

    // ---------- готовые папки ----------
    const presetCard = (p, o) => html`<button class=${'rcard' + (o.sel ? ' sel' : '')} key=${p.id} disabled=${!!o.dis} data-autofocus=${o.af ? 'true' : null} aria-pressed=${o.check ? (o.sel ? 'true' : 'false') : null} onClick=${o.fn} style="min-height: 138px; gap: 7px; padding: 18px 20px">
      ${o.check ? html`<span class="rchk"></span>` : null}
      <span style="font: 800 20px Manrope, sans-serif; padding-right: 30px">${p.name}</span><span style="font-size: 15px; line-height: 1.4">${p.text}</span>${sub(o.dis ? T('Уже открыта') : p.note)}</button>`;
    const grid3 = list => html`<div data-nav-row style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; flex: none">${list}</div>`;
    if (step === 'folders') {
      const sel = sh.sel || [], flip = id => set(app, { sel: sel.includes(id) ? sel.filter(x => x !== id) : sel.concat(id) });
      return wrap(html`
        ${sub(T('Отметьте папки, которые нужны на других устройствах. Остальные можно добавить потом.'))}
        ${grid3(presetsOf(info).map((p, i) => presetCard(p, { check: true, sel: sel.includes(p.id), af: !i, fn: () => flip(p.id) })))}
        ${sel.includes('photo') ? sub(T('Фото открываются только для просмотра: если менять их мимо Immich, он потеряет снимки. Добавляйте и удаляйте фото в приложении Immich.')) : null}
        ${noRaid()}
        ${nav(null, [cancel, prev, btn(T('Далее'), () => go('access'), !sel.length)])}`);
    }
    if (step === 'pick') {
      const used = info.shares.map(s => s.path), presets = presetsOf(info), free = presets.filter(p => !used.includes(p.path));
      const access = r => Object.fromEntries(info.users.map((u, i) => [u, i ? 'no' : r]));
      return wrap(html`
        ${grid3(presets.map(p => presetCard(p, { dis: used.includes(p.path), af: free[0] === p, fn: () => go('edit', { draft: { isNew: true, name: p.name, path: p.path, ro: p.ro, trash: !p.ro, access: access(p.ro ? 'ro' : 'rw') } }) })))}
        ${nav(btn(T('Выбрать другую папку'), () => browse(app, ''), false, !free.length), [prev])}`);
    }
    if (step === 'browse') {
      const d = sh.dir, make = () => { const n = (sh.newDir || '').trim(); if (okName(n)) call('mkdir', { path: d.path, name: n }).then(r => (r.ok ? browse(app, r.path) : set(app, { err: r.error }))); };
      const note = x => (x.kind === 'disk' ? T('диск') : x.kind === 'media' && info.systemDisk ? T('системный диск') : '');
      const why = { immich: T('Здесь лежат фото Immich, поэтому целиком эту папку открыть нельзя. Выберите папку внутри или готовый пункт «Фото и видео».'),
        backup: T('Здесь лежат резервные копии, эту папку открыть нельзя.'), root: d.path ? T('Целиком эту папку открыть нельзя. Выберите или создайте папку внутри.') : null,
        hidden: T('Служебные и скрытые папки открыть нельзя.') }[d.reason];
      return wrap(html`
        <div style="font-size: 16px; flex: none"><span style="color: #8B98A7">${T('Сейчас:')} </span><b style="font-weight: 600">${d.path || T('диски сервера')}</b></div>
        <div style="flex: 0 1 auto; min-height: 60px; overflow-y: auto; display: flex; flex-direction: column; gap: 8px; padding: 3px">
          ${d.path ? html`<button class="wrow" style="flex: none" onClick=${() => browse(app, d.up)}><span>↑ ${T('На уровень выше')}</span></button>` : null}
          ${d.dirs.map((x, i) => html`<button class="wrow" key=${x.path} style="flex: none" data-autofocus=${i ? null : 'true'} onClick=${() => browse(app, x.path)}><span style="font-size: 16px">${x.name}</span><span style="color: #8B98A7">${note(x)} ›</span></button>`)}
          ${d.dirs.length ? null : sub(T('Внутри нет папок. Можно открыть для сети эту папку или создать новую.'))}
        </div>
        ${d.path && why ? sub(why) : null}
        ${sh.newDir != null ? html`<div data-nav-row style="display: flex; gap: 12px; align-items: center; flex: none"><input class="in" id="sh-newdir" aria-label=${T('Название новой папки')} placeholder=${T('Название новой папки')} autocomplete="off" value=${sh.newDir} style="height: 52px; font-size: 18px"
          onInput=${e => set(app, { newDir: e.target.value })} onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); make(); } }}/>${btn(T('Создать'), make, !okName(sh.newDir))}</div>` : null}
        ${err}
        ${nav(d.path && !d.ro && sh.newDir == null ? btn(T('Новая папка'), () => { set(app, { newDir: '' }); setTimeout(() => { const el = document.getElementById('sh-newdir'); if (el) el.focus(); }, 60); }) : null,
          [cancel, prev, btn(T('Открыть эту папку для сети'), () => go('edit', { draft: { isNew: true, custom: true, name: d.path.split('/').pop(), path: d.path, ro: d.ro, trash: !d.ro, access: Object.fromEntries(info.users.map((u, i) => [u, i ? 'no' : d.ro ? 'ro' : 'rw'])) } }), !d.path || !!d.reason || info.shares.some(s => s.path === d.path), !d.dirs.length)])}`);
    }

    // ---------- папка: название, права, корзина ----------
    if (step === 'edit') {
      const d = sh.draft, up = p => set(app, { draft: Object.assign({}, app.state.sh.draft, p), err: '' });
      const taken = info.shares.some(s => s.id !== d.id && s.name.toLowerCase() === d.name.trim().toLowerCase()), good = okName(d.name) && !taken;
      const save = () => { if (good) act(app, 'share-save', { id: d.id, name: d.name.trim(), path: d.path, ro: d.ro, trash: d.trash, access: d.access }, { step: 'home', draft: null }); };
      return wrap(html`
        <div style="display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); gap: 24px; flex: 0 1 auto; min-height: 0">
          <div class="rpanel" style="gap: 16px">
            <label style="display: flex; flex-direction: column; gap: 7px; font-size: 15px; color: #B4C0CC">${T('Название в сети')}
              <input class="in" autocomplete="off" spellcheck="false" maxlength="60" value=${d.name} style="height: 52px; font-size: 18px" onInput=${e => up({ name: e.target.value })} onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); save(); } }}/></label>
            ${good ? sub(win + '\\' + d.name.trim()) : sub(taken ? T('Такое название уже есть.') : T('Нужно название без знаков \\ / : * ? " < > |'), YELLOW)}
            <div style="display: flex; flex-direction: column; gap: 5px">${panelHead(T('Где лежит'))}<span style="font-size: 15px; overflow-wrap: anywhere">${d.path}</span></div>
            ${d.ro ? null : toggle(T('Корзина'), T('Удалённое по сети хранится 30 дней.'), d.trash, () => up({ trash: !d.trash }))}
          </div>
          <div class="rpanel" style="overflow-y: auto">${panelHead(T('Кому открыта'))}
            ${info.users.map((u, i) => html`<div key=${u} data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 58px"><span style=${'font-weight: 600; font-size: 17px; ' + cut}>${u}</span>
              <span style="display: flex; gap: 8px; flex: none">${['no', 'ro', 'rw'].map(r => html`<button class=${'pill' + (d.access[u] === r ? ' on' : '')} disabled=${d.ro && r === 'rw'} data-autofocus=${!i && d.access[u] === r ? 'true' : null} aria-pressed=${d.access[u] === r ? 'true' : 'false'} onClick=${() => up({ access: Object.assign({}, d.access, { [u]: r }) })} style=${d.ro && r === 'rw' ? 'opacity: .4' : ''}>${rightName(r)}</button>`)}</span></div>`)}
            ${sub(d.ro ? T('Эту папку ведёт Immich, поэтому по сети её можно только просматривать.') : T('«Изменение» — копировать, переименовывать и удалять файлы.'))}</div>
        </div>
        ${err}
        ${nav(d.isNew ? null : btn(T('Закрыть папку для сети'), () => go('ask', { askFrom: 'edit', ask: { title: T('Закрыть папку «{x}» для сети?', { x: d.old }), text: T('Она исчезнет с других устройств. Файлы на сервере останутся.'), yes: T('Закрыть для сети'), act: ['share-del', { id: d.id }] } })),
          [cancel, d.isNew ? prev : null, btn(d.isNew ? T('Добавить') : T('Сохранить'), save, !good || sh.busy)])}`);
    }

    // ---------- имя и пароль ----------
    if (step === 'access' || step === 'user') {
      const setup = step === 'access', u = sh.user || '', p = sh.pass || '';
      const taken = !sh.fixUser && info.users.includes(u), uBad = u && (!okUser(u) || taken), pBad = p && p.length < 8, good = okUser(u) && !taken && p.length >= 8;
      const next = () => { if (!good) return; if (setup) go('confirm'); else act(app, 'user-save', { name: u, pass: p }, { step: 'users', pass: '', user: '' }); };
      const enter = e => { if (e.key === 'Enter') { e.preventDefault(); next(); } };
      const lbl = 'display: flex; flex-direction: column; gap: 7px; font-size: 15px; color: #B4C0CC';
      return wrap(html`
        ${sub(setup ? T('С этим именем и паролем вы войдёте в папки с компьютера или телефона. Других людей можно добавить потом.')
          : sh.fixUser ? T('На устройствах, где пароль сохранён, его нужно будет ввести заново.') : T('Новый пользователь пока не видит ни одной папки. Доступ задаётся в настройках каждой папки.'))}
        <div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 24px; flex: none">
          <label style=${lbl}>${T('Имя пользователя')}<input class="in" data-autofocus=${sh.fixUser || u ? null : 'true'} disabled=${!!sh.fixUser} autocomplete="off" autocapitalize="off" spellcheck="false" maxlength="31" value=${u} style="height: 52px; font-size: 18px"
            onInput=${e => set(app, { user: e.target.value.toLowerCase() })} onKeyDown=${enter}/>${sub(taken ? T('Такое имя уже есть.') : T('Латинские строчные буквы и цифры, первой стоит буква.'), uBad ? YELLOW : GREY)}</label>
          <label style=${lbl}>${T('Пароль')}<input class="in" data-autofocus=${sh.fixUser || u ? 'true' : null} type=${sh.showPass ? 'text' : 'password'} autocomplete="new-password" spellcheck="false" value=${p} style="height: 52px; font-size: 18px"
            onInput=${e => set(app, { pass: e.target.value, fromPhone: false })} onKeyDown=${enter}/>${sub(sh.fromPhone && p ? T('Пароль получен с телефона.') : T('Не короче 8 знаков.'), pBad ? YELLOW : GREY)}</label>
        </div>
        <div data-nav-row style="display: flex; gap: 12px; flex: none">${small(T('Придумать пароль'), () => set(app, { pass: makePass(), showPass: true, fromPhone: false }))}
          ${small(sh.showPass ? T('Скрыть пароль') : T('Показать пароль'), () => set(app, { showPass: !sh.showPass }), !p)}${small(T('Ввести с телефона'), () => askPhone(app))}</div>
        ${sub(T('Это отдельный пароль для сетевых папок. Сервер хранит только его хеш, посмотреть пароль потом нельзя, можно задать новый.'))}
        ${err}${nav(null, [cancel, prev, btn(setup ? T('Далее') : T('Сохранить'), next, !good || sh.busy)])}`);
    }
    if (step === 'phone') {
      const r = sh.phone || {};
      return wrap(html`${ui.qr({ cap: T('Сетевые папки'), title: T('Введите данные с телефона'), steps: [T('Наведите камеру телефона на QR-код.'), sh.fixUser ? T('Введите новый пароль.') : T('Введите имя и пароль для входа в папки.')],
        note: T('Данные шифруются на странице телефона.'), state: 'wait', url: r.expired ? '' : r.url, address: r.expired ? '' : r.address, status: r.expired ? T('Код устарел. Получите новый.') : T('Жду данные с телефона') })}${nav(r.expired ? btn(T('Новый код'), () => askPhone(app), false, true) : null, [prev])}`);
    }

    // ---------- подтверждение, ход, результат ----------
    const chosen = presetsOf(info).filter(p => (sh.sel || []).includes(p.id));
    if (step === 'confirm') return wrap(html`
        ${info.foreign ? strip(YELLOW, T('На сервере уже есть своя настройка Samba. Она будет сохранена в smb.conf.before-slimhub и заменена.')) : null}
        <div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; flex: none">
          <div class="rpanel">${panelHead(T('Папки'))}${chosen.map(p => kv(p.name, p.ro ? T('Просмотр') : T('Изменение')))}</div>
          <div class="rpanel">${panelHead(T('Вход'))}${kv(T('Имя пользователя'), sh.user)}${kv(T('Откуда'), T('только домашняя сеть'))}${kv(T('Имя сервера'), info.name)}
            ${sub(T('Будет включена Samba. Фильмы, программы и контейнеры продолжат работать.'))}</div>
        </div>
        ${err}
        ${nav(null, [cancel, prev, btn(T('Включить доступ'), () => startRun(app), sh.busy, true)])}`);
    if (step === 'run') {
      const NAMES = { samba: T('Проверка Samba'), folders: T('Создание папок'), config: T('Настройка доступа из домашней сети'), user: T('Учётная запись'), services: T('Запуск служб') };
      const failed = sh.job && sh.job.state === 'error';
      return wrap(html`<div style="display: flex; flex-direction: column; gap: 10px; padding-top: 16px; max-width: 700px; flex: none">${((sh.job && sh.job.steps) || []).map(x => html`<div class="rrow" key=${x.id}>
        <span class=${'rdot' + (x.status === 'ok' ? ' ok' : x.status === 'run' && !failed ? ' run' : '')}>${x.status === 'ok' ? '✓' : x.status === 'run' && !failed ? '…' : ''}</span><span style=${x.status === 'wait' ? 'color: #8B98A7' : x.status === 'fail' ? 'color: ' + YELLOW : ''}>${NAMES[x.id] || x.id}</span></div>`)}</div>
        ${failed ? html`<span role="alert" style=${'font-size: 16px; line-height: 1.45; overflow-wrap: anywhere; color: ' + YELLOW}>${sh.job.message || T('Не получилось. Попробуйте ещё раз.')}</span>${nav(null, [btn(T('Закрыть'), () => close(app)), btn(T('Назад'), () => back(app), false, true)])}` : null}`);
    }

    // ---------- как подключиться (и экран результата) ----------
    if (step === 'done' || step === 'howto') {
      const os = sh.os || 'win', first = info.shares[0];
      const HOW = {
        win: ['Windows', [T('Откройте Проводник.'), T('Введите в адресной строке {x} и нажмите Enter.', { x: win }), T('Введите имя и пароль и отметьте «Запомнить учётные данные».')],
          T('Чтобы папка была всегда под рукой: правая кнопка мыши на ней, затем «Подключить сетевой диск».')],
        mac: ['macOS', [T('В Finder нажмите ⌘K.'), T('Введите {x} и нажмите «Подключиться».', { x: url }), T('Выберите «Зарегистрированный пользователь», введите имя и пароль.')], T('Сервер виден и в боковой панели Finder, в разделе «Сеть».')],
        android: ['Android', [T('Откройте файловый менеджер с поддержкой SMB.'), T('Добавьте сетевое хранилище SMB с адресом {x}.', { x: info.ip }), T('Введите имя и пароль.')], T('Если встроенный менеджер не умеет SMB, подойдёт, например, Material Files.')],
        ios: ['iPhone, iPad', [T('Откройте приложение «Файлы».'), T('Нажмите «…» вверху и выберите «Подключиться к серверу».'), T('Введите {x}, затем имя и пароль.', { x: url })], ''],
        linux: ['Linux', [T('Откройте файловый менеджер.'), T('Введите в адресной строке {x}.', { x: url }), T('Введите имя и пароль.')], '']
      };
      const h = HOW[os];
      return wrap(html`
        ${step === 'done' ? html`<div style="display: flex; align-items: center; gap: 18px; flex: none"><span style="flex: none; width: 52px; height: 52px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font: 800 26px Manrope, sans-serif; background: #4ADE80; color: #06210F">✓</span>
          <div><div style="font: 800 26px Manrope, sans-serif">${T('Сетевые папки включены')}</div>${sub(T('Осталось подключиться с компьютера или телефона.'))}</div></div>` : null}
        <div data-nav-row style="display: flex; gap: 10px; flex: none">${Object.keys(HOW).map(k => html`<button class=${'pill' + (k === os ? ' on' : '')} aria-pressed=${k === os ? 'true' : 'false'} onClick=${() => set(app, { os: k })}>${HOW[k][0]}</button>`)}</div>
        <div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; flex: none">
          <div class="rpanel" style="gap: 16px">${h[1].map((t, i) => html`<div style="display: flex; gap: 14px; align-items: center; font-size: 18px; line-height: 1.4"><span class="rdot">${i + 1}</span><span style="overflow-wrap: anywhere">${t}</span></div>`)}${h[2] ? sub(h[2]) : null}</div>
          <div class="rpanel">${kv(T('Адрес'), os === 'win' ? win : url)}${kv(T('По номеру'), os === 'win' ? '\\\\' + info.ip : info.ip)}${kv(T('Имя пользователя'), info.users.join(', '))}${first ? kv(T('Папки'), info.shares.map(s => s.name).join(', ')) : null}</div>
        </div>
        ${sub(T('Из интернета папки недоступны. Вне дома подключайтесь через VPN к домашней сети.'))}
        ${nav(null, btn(T('Готово'), () => go('home', { flow: '' }), false, true))}`);
    }

    // ---------- пользователи ----------
    if (step === 'users') {
      const cols = 'grid-template-columns: 240px minmax(0,1fr) 170px 130px; min-height: 58px';
      return wrap(html`
        ${sub(T('У каждого свои имя, пароль и набор папок. К входу на сервер и в Immich или Jellyfin эти имена не относятся.'))}
        <div class="rtbl" style="flex: 0 1 auto; min-height: 90px; overflow-y: auto">
          <div class="rtr th" style="grid-template-columns: 240px minmax(0,1fr) 170px 130px"><span>${T('Имя')}</span><span>${T('Доступные папки')}</span><span></span><span></span></div>
          ${info.users.map(u => { const f = info.shares.filter(s => s.access[u] && s.access[u] !== 'no').map(s => s.name); return html`<div class="rtr" key=${u} data-nav-row style=${cols}><span style="font-weight: 600">${u}</span><span style=${cut + (f.length ? '' : '; color: ' + GREY)}>${f.join(', ') || T('нет')}</span>
            <button class="btn" onClick=${() => go('user', { user: u, pass: '', showPass: false, fixUser: true, fromPhone: false })}>${T('Новый пароль')}</button>
            <button class="btn" disabled=${info.users.length < 2} onClick=${() => go('ask', { askFrom: 'users', ask: { title: T('Удалить пользователя «{x}»?', { x: u }), text: T('Он больше не сможет войти в сетевые папки. Файлы останутся.'), yes: T('Удалить'), act: ['user-del', { name: u }], next: 'users' } })}>${T('Удалить')}</button></div>`; })}</div>
        ${info.users.length < 2 ? sub(T('Единственного пользователя удалить нельзя.')) : null}${err}
        ${nav(btn(T('Добавить пользователя'), () => go('user', { user: '', pass: '', showPass: false, fixUser: false, fromPhone: false }), false, true), [prev])}`);
    }

    // ---------- параметры ----------
    if (step === 'opts') {
      const o = info.opts, ch = p => act(app, 'opts', p, null);
      return wrap(html`
        <div class="rpanel" style="gap: 8px; flex: none">
          ${toggle(T('Показывать сервер в «Сети»'), T('Windows и macOS находят его сами. Если выключить, нужно вводить адрес.'), o.discover, () => ch({ discover: !o.discover }))}
          ${toggle(T('Поддержка старых устройств'), T('SMB 2 для старых телевизоров и медиаплееров. SMB 1 небезопасен и не поддерживается.'), o.smb2, () => ch({ smb2: !o.smb2 }))}
          ${toggle(T('Обязательное шифрование'), o.smb2 ? T('Нужен SMB 3: сначала выключите поддержку старых устройств.') : T('Файлы нельзя перехватить в домашней сети. Копирование может идти медленнее.'), o.encrypt, () => (o.smb2 ? set(app, { err: T('Шифрование не работает со старыми устройствами (SMB 2).') }) : ch({ encrypt: !o.encrypt })))}
        </div>
        <div class="rpanel" style="flex: none">${kv(T('Имя сервера'), info.name)}${kv(T('Рабочая группа'), 'WORKGROUP')}${kv(T('Откуда'), T('только домашняя сеть'))}</div>
        ${err}${nav(null, [prev])}`);
    }

    // ---------- вопрос ----------
    if (step === 'ask') return wrap(html`
        <div class="rpanel" style="max-width: 820px; gap: 14px; margin-top: 20px"><span style="font: 800 26px Manrope, sans-serif">${sh.ask.title}</span><span style="font-size: 17px; line-height: 1.5">${sh.ask.text}</span></div>
        ${err}${nav(null, [btn(T('Отмена'), () => back(app), false, true), btn(sh.ask.yes, () => act(app, sh.ask.act[0], sh.ask.act[1], { step: sh.ask.next || 'home', draft: null }), sh.busy)])}`);
    return wrap(nav(null, btn(T('Закрыть'), () => close(app), false, true)));
  }

  window.SlimhubShares = { open, close, back, stop, render };
})();
