/* Slimhub — голосовой поиск: слушаю → распознаю → ищу → результаты, проверка микрофона и раздел в настройках.
 * Всю работу делает Python (slimhub/voice/service.py, команда voice), сюда приходит состояние целиком — событие voice.
 * app — компонент лаунчера; окно — app.state.vc (открыто — vcOpen).
 */
(function () {
  'use strict';
  const { html } = window.htmPreact;
  const S = window.Slimhub;
  const { T } = window.SlimhubI18n;

  const YELLOW = '#FFE600', GREEN = '#4ADE80', BLUE = '#38BDF8', GREY = '#8B98A7';
  const COLS = 3, ROWS = 2, PAGE = COLS * ROWS, SLOW_MS = 5000;
  const QUALITIES = [1080, 720, 480, 360];       // как QUALITIES в slimhub/cinema/providers/youtube.py
  const call = (action, data) => S.call('voice', { action, data: data || {} });

  // ---------- тексты ----------
  const ERR = {
    no_mic: ['Микрофон не найден', 'Разбудите пульт любой кнопкой и попробуйте снова. Пульт подключается в «Настройки → Подключения → Bluetooth».'],
    no_parec: ['Запись звука не работает', 'Не установлен пакет pulseaudio-utils. Запустите установку Slimhub ещё раз.'],
    silence: ['Ничего не слышно', 'Нажмите кнопку микрофона и говорите сразу, ближе к пульту.'],
    empty: ['Команда не распознана', 'Скажите, например: «найди фильм …», «покажи на YouTube …» или «открой настройки звука».'],
    stt_not_installed: ['Распознавание не установлено', 'Компоненты голосового поиска ещё загружаются.'],
    stt_broken: ['Распознавание не запустилось', 'Попробуйте ещё раз. Если не поможет — обновите компоненты: «Настройки → Пульт и ввод → Голосовое управление и поиск».'],
    stt_timeout: ['Распознавание не ответило вовремя', 'Сервер занят. Попробуйте ещё раз.'],
    nothing: ['Ничего не найдено', ''],
    no_source: ['Фильмотека не подключена', 'Войдите в Jellyfin или добавьте другой источник в «Кинотеатре».'],
    sources_down: ['Источники не отвечают', 'Проверьте, что сервер Jellyfin и другие источники Фильмотеки работают.'],
    timeout: ['Поиск не ответил за 20 секунд', ''],
    yt_empty: ['Что найти на YouTube?', 'Скажите, например: «покажи на YouTube смешных котов».'],
    yt_not_installed: ['Поиск на YouTube не установлен', 'Компонент ещё загружается или не прошёл проверку.'],
    music_missing: ['«Музыка» не установлена', 'Запустите на сервере установку без параметра --no-music: sudo ./install.sh'],
    tv_missing: ['«ТВ» не установлено', 'Запустите установку Slimhub ещё раз.'],
    photos_missing: ['«Фотографии» не установлены', 'Запустите установку Slimhub ещё раз.'],
    photos_nothing: ['Не нашёл таких фото', 'Скажите имя человека, название альбома или год: «фото с Машей», «альбом Отпуск», «фото 2019 года».'],
    yt_timeout: ['YouTube не ответил за 20 секунд', ''],
    yt_network: ['Нет связи с YouTube', 'Проверьте интернет и VPN.'],
    yt_bot: ['YouTube ограничил запросы', 'Так бывает при включённом VPN. Выберите другое место или попробуйте позже.'],
    yt_youtube: ['YouTube не ответил на запрос', 'Возможно, на стороне YouTube что-то изменилось. Обновление ставится каждую ночь.'],
    vpn_not_installed: ['AdGuard VPN не установлен', 'Установите его: Настройки → Подключения → AdGuard VPN.'],
    vpn_not_logged_in: ['Нет входа в AdGuard VPN', 'Войдите: Настройки → Подключения → AdGuard VPN.'],
    vpn_place: ['Не нашёл такой страны VPN', 'Скажите страну или город: «переключи страну на Германию».'],
    vpn_nofav: ['Нет другого места для переключения', 'Добавьте места в избранное в окне «Страна VPN» или назовите страну: «переключи страну на Германию».'],
    vpn_fail: ['VPN не переключился', 'Служба VPN не ответила или отказала. Попробуйте ещё раз или откройте «Настройки → Подключения → AdGuard VPN».'],
    internal: ['Что-то пошло не так', 'Попробуйте ещё раз.']
  };
  const OPEN_ERR = {
    yt_age: 'Видео только для взрослых: без входа в YouTube оно не откроется', yt_private: 'Видео закрыто автором',
    yt_region: 'Видео недоступно в вашей стране', yt_gone: 'Видео удалено или недоступно', no_mpv: 'Плеер mpv не установлен',
    yt_timeout: 'Видео не открылось вовремя. Попробуйте ещё раз', yt_refused: 'YouTube не отдал это видео. Попробуйте ещё раз'
  };
  const SETUP_ERR = { space: 'Не хватает места на системном диске: нужно около 2,5 ГБ.', network: 'Нет связи с сервером загрузки. Попробуем снова ночью.',
    check: 'Проверка после загрузки не прошла.', unpack: 'Загруженный файл повреждён.', install: 'Не удалось установить компонент.',
    unsupported: 'Для этого процессора компонента нет.' };
  const PARTS = { model: 'Языковая модель', stt: 'Распознавание речи', youtube: 'Поиск на YouTube' };
  const STEPS = { download: 'загрузка', unpack: 'распаковка', install: 'установка', check: 'проверка' };
  const VTYPES = { Movie: 'Фильм', Series: 'Сериал', BoxSet: 'Коллекция', Episode: 'Серия', Video: 'Видео' };
  const errText = code => T((ERR[code] || (code && OPEN_ERR[code] ? [OPEN_ERR[code]] : ERR.internal))[0]);

  // ---------- состояние ----------
  const set = (app, patch, cb) => app.setState(s => (s.vc ? { vc: Object.assign({}, s.vc, patch) } : null), cb);

  function event(app, d) {
    // Кнопку нажали в окне «Проверка кнопок»: показать её там и ничего не слушать
    if (d.step === 'listen' && app.state.keyTest) { call('close', { home: true }); app.keyTestSeen('Microphone'); return; }
    app.wake();
    if (d.step === 'go') { shut(app); return go(app, d.target); }
    if (d.step === 'opened') return shut(app);
    if (d.step === 'dictated') {                         // микрофон рядом с полем поиска: сказанное — в это поле
      if (d.field === 'devname') return window.SlimhubNames.answer(app, namesUi, d.text);
      if (d.field === 'tube') return call('tube', { q: d.text });
      shut(app);
      return app.dictated(d.field, d.text);
    }
    if (d.step === 'device') return device(app, d);      // погода, выходы, Bluetooth, Wi-Fi — дальше экран сам
    app.vcDev = (app.vcDev || 0) + 1;                    // другой шаг голосового поиска: поиск устройств больше не нужен
    if (d.step === 'vpn' && d.vpn && !d.vpn.busy) {      // «переключи VPN»: готово — экран закрывается, итог в уведомлении
      shut(app);
      return app.notify(!d.vpn.on ? T('VPN выключен') : d.vpn.name ? T('VPN включён: {x}', { x: d.vpn.name }) : T('VPN включён'));
    }
    const was = app.state.vc, keep = was && was.query === d.query && was.kind === d.kind && was.view === d.view && was.items && was.items.length;
    // Место фокуса прошлого шага (кнопка «Повторить») забываем: иначе фокус встал бы на ближайшую к ней карточку
    if (!was || was.step !== d.step) delete app.focusMem.vcOpen;
    clearTimeout(app.vcSlow);
    const slow = ['search', 'recog', 'opening'].includes(d.step);
    if (slow) app.vcSlow = setTimeout(() => set(app, { slow: true }), SLOW_MS);
    if (d.step === 'setup') poll(app);
    if (d.openError) app.notify(errText(d.openError));
    const sel = keep ? (d.at != null ? d.at : was.sel) : 0;
    const vc = Object.assign({ img: keep ? was.img : {}, level: 0, slow: false, status: was && was.status }, d, { sel });
    // Настройки и список контейнеров под экраном поиска закрываются; незаконченные мастера остаются открытыми
    app.setState(Object.assign({ vc, vcOpen: true, preview: false }, d.step === 'listen' && !was ? { powerOpen: false, langOpen: false, ctOpen: false } : null), () => {
      if (d.mode === 'tube' && d.step === 'results') account(app);
      if (d.step === 'error' && d.code === 'nothing') focusSoon('[data-vnone] .btn');
      if (d.items && d.items.length && ['results', 'search'].includes(d.step)) focusCard(app);
      else if (d.mode === 'tube' && d.step === 'results') focusSoon(d.view !== 'recent' && !d.recLoading ? '[data-vrecin] .btn' : '[data-vtab="' + d.view + '"]');
    });
  }
  const level = (app, d) => { if (app.vcBars) app.vcBars.style.setProperty('--lv', (0.45 + 0.55 * d.v).toFixed(2)); if (app.state.vc && app.state.vc.mode === 'check') app.vcLv = d.v; };
  const images = (app, d) => app.state.vc && set(app, { img: Object.assign({}, app.state.vc.img, d) });
  function played(app, d) { if (d.failed) app.notify(T('Не удалось воспроизвести видео')); focusCard(app); }
  function shut(app) {
    clearTimeout(app.vcSlow); clearInterval(app.vcPoll);
    app.vcDev = (app.vcDev || 0) + 1;      // поиск сетей и устройств останавливается
    app.vcNames = null;
    if (app.state.vcLogin) stopLogin(app);
    if (app.state.vcOpen) app.setState({ vcOpen: false, vc: null, vcMenu: null, vcLogin: null });
  }
  function close(app, home) { call('close', { home: !!home }); shut(app); }
  function back(app) {
    if (app.state.vcLogin) return closeLogin(app);
    if (app.state.vcMenu) return closeMenu(app);
    const vc = app.state.vc;
    if (vc && vc.step === 'error' && (vc.mode === 'tube' || (vc.mode === 'dictate' && vc.field === 'tube'))) return tube();
    if (vc && vc.step === 'opening') return call('stopOpening', { at: vc.at });
    close(app, !!(vc && vc.mode === 'check'));
  }
  const check = app => call('start', { mode: 'check' });
  // Кнопка микрофона рядом с полем поиска (правило проекта: у каждого поля поиска). Нет голосового поиска — нет и кнопки.
  const MIC_PATH = 'M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3';
  const hasMic = app => app.state.voice !== false && !!(app.state.stats && app.state.stats.voice);
  const dictate = field => call('start', { mode: 'dictate', field });
  const micButton = (app, field, cls) => (hasMic(app)
    ? html`<button class=${cls || 'micbtn'} data-mic=${field} data-vtop=${field === 'tube' ? true : null} aria-label=${T('Голосовой поиск')} onClick=${() => dictate(field)}><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${MIC_PATH}/></svg></button>`
    : null);
  function press(app, key) {      // кнопка «Голосовой поиск»: из sway (voiceKey) или нажатая в самом лаунчере
    if (app.state.keyTest) return app.keyTestSeen(key || 'Microphone');
    if (app.state.learn && key) return app.assignKey(app.state.learn, key);
    if (app.state.voice === false) return;
    const vc = app.state.vc;
    if (vc && vc.step === 'listen') call('finish');
    else if (vc && app.vcNames) dictate('devname');     // экран спросил имя или устройство: это ответ
    else call('start');
  }

  // ---------- куда ведёт «открой …» ----------
  function go(app, target) {
    const [kind, id] = [target.slice(0, target.indexOf(':')), target.slice(target.indexOf(':') + 1)];
    app.goHome();
    if (kind === 'tile') return app.openTile(id);
    const tab = t => app.openSettings(t);
    const on = {
      sound: () => tab('av'), screen: () => tab('av'), keys: () => tab('input'), region: () => tab('system'),
      tiles: () => tab('tiles'), system: () => tab('status'), wifi: () => { tab('network'); app.openWifi(); },
      bluetooth: () => { tab('network'); app.openBt(); }, vpn: () => (((app.state.stats || {}).vpn || {}).logged_in ? app.openVpnPick() : app.openVpnHelp()),
      raid: () => app.openRaid(), backup: () => window.SlimhubBackup.open(app), shares: () => window.SlimhubShares.open(app),
      files: () => window.SlimhubFiles.open(app), storage: () => window.SlimhubStorage.open(app), language: () => { tab('system'); app.setState({ langOpen: true }); },
      containers: () => app.toggleCt(), power: () => app.setState({ powerOpen: true, powerRemote: false }), mic: () => check(app), home: () => {}
    }[id];
    if (on) on();
  }
  // Названия ярлыков для «открой …»: на языке интерфейса, только видимые
  function sync(app) {
    call('tiles', { tiles: app.state.tiles.filter(t => t.visible).map(t => ({ id: t.id, name: T(t.name), sub: T(t.sub || '') })) });
  }

  // ---------- установка компонентов ----------
  function poll(app) {
    clearInterval(app.vcPoll);
    let idle = 0;
    const ask = () => call('status').then(r => {
      if (!r.ok) return;
      app.setState({ vcStatus: r });
      const setup = app.state.vc && app.state.vc.step === 'setup';
      if (setup && r.ready) { clearInterval(app.vcPoll); return set(app, { done: true }); }
      idle = r.running ? 0 : idle + 1;
      if (idle > 3 && !setup) clearInterval(app.vcPoll);       // установка закончилась (или не началась)
    });
    ask();
    app.vcPoll = setInterval(ask, 1500);
  }
  function update(app) {
    call('update').then(r => {
      app.notify(r.ok ? T('Проверяю обновления') : T('Голосовой поиск не установлен'));
      if (r.ok) poll(app);
    });
  }
  function pickModel(app, m) {
    if (app.state.vcStatus.running) return app.notify(T('Идёт установка, попробуйте позже'));
    if (m.active && app.state.vcStatus.ready) return;
    call('model', { id: m.id }).then(r => {
      app.notify(r.ok ? (m.installed ? T('Проверяю модель') : T('Скачиваю и проверяю модель'))
        : r.code === 'busy' ? T('Идёт установка, попробуйте позже') : T('Голосовой поиск не установлен'));
      if (r.ok) poll(app);
    });
  }
  function removeModel(app, m) {
    call('modelRemove', { id: m.id }).then(r => {
      app.notify(r.ok ? T('Модель удалена: {x}', { x: m.name }) : T('Идёт установка, попробуйте позже'));
      if (r.ok) load(app).then(() => setTimeout(() => { const el = document.querySelector('[data-model="' + m.id + '"]'); if (el) el.focus(); }, 60));
    });
  }
  const running = r => T('{part}: {step}', { part: T(PARTS[r.name] || ''), step: T(STEPS[r.step] || r.step) }) + (r.pct != null ? ' · ' + r.pct + ' %' : '');

  // ---------- пульт: сетка 3×2, у края — соседняя страница ----------
  const cardsUp = app => app.state.vc && app.topModal() === 'vcOpen' && ['results', 'search'].includes(app.state.vc.step) && app.state.vc.items.length > 0;
  function focusCard(app) {
    const vc0 = app.state.vc; app.vcGo = vc0 ? vc0.sel : null;
    setTimeout(() => {
      app.vcGo = null;
      if (!cardsUp(app)) return;
      const el = document.querySelector('[data-vi="' + app.state.vc.sel + '"]');
      if (el) el.focus({ preventScroll: true });
    }, 30);
  }
  function step(sel, n, key) {
    const page = Math.floor(sel / PAGE), at = sel % PAGE, row = Math.floor(at / COLS), col = at % COLS, last = Math.floor((n - 1) / PAGE);
    const to = (p, r, c) => Math.min(n - 1, p * PAGE + r * COLS + c);
    if (key === 'ArrowRight') {
      if (col < COLS - 1 && sel + 1 < n) return sel + 1;
      return page < last ? to(page + 1, row, 0) : sel;
    }
    if (key === 'ArrowLeft') return col > 0 ? sel - 1 : page > 0 ? to(page - 1, row, COLS - 1) : sel;
    if (key === 'ArrowUp') return row > 0 ? sel - COLS : sel;
    const down = sel + COLS;
    if (row === ROWS - 1) return sel;
    return down < n ? down : Math.floor((n - 1) / COLS) > Math.floor(sel / COLS) ? n - 1 : sel;
  }
  // Стрелки в шапке (качество, шестерёнка) и в шторке меню: ← → между кнопками; ↓ из шапки — к карточкам
  function moveAmong(sel, e) {
    const els = [...document.querySelectorAll(sel)], i = els.indexOf(document.activeElement);
    if (i < 0) return false;
    const j = e.key === 'ArrowLeft' ? i - 1 : e.key === 'ArrowRight' ? i + 1 : i;
    if (els[j] && j !== i) els[j].focus({ preventScroll: true });
    return true;
  }
  window.addEventListener('keydown', e => {
    const app = window.__slimhubApp;
    if (!app || !app.state.vcOpen || app.state.vcLogin || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
    if (!app.state.vcMenu) return;
    e.preventDefault(); e.stopImmediatePropagation(); app.wake();
    if (!moveAmong('[data-vm]', e)) focusSoon('[data-vm]');
  }, true);
  window.addEventListener('keydown', e => {
    const app = window.__slimhubApp;
    if (!app || app.state.vcMenu || app.state.vcLogin || !cardsUp(app) || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
    e.preventDefault(); e.stopImmediatePropagation(); app.wake();
    if (!app.repeatOk(e)) return;
    const vc = app.state.vc;
    const ae = document.activeElement;
    if (ae && ae.hasAttribute('data-vsearch') && ae.selectionStart === ae.selectionEnd && (e.key === 'ArrowLeft' ? ae.selectionStart > 0 : e.key === 'ArrowRight' && ae.selectionEnd < ae.value.length)) {
      ae.setSelectionRange(...(e.key === 'ArrowLeft' ? [Math.max(0, ae.selectionStart - 1), Math.max(0, ae.selectionStart - 1)] : [ae.selectionEnd + 1, ae.selectionEnd + 1]));
      return;
    }
    if (ae && ae.hasAttribute('data-vtop')) { if (e.key === 'ArrowDown') focusCard(app); else moveAmong('[data-vtop]', e); return; }
    if (ae && ae.closest('[data-vrecin]')) { if (e.key === 'ArrowUp') focusCard(app); return; }      // кнопка входа под недавними
    if (e.key === 'ArrowUp' && vc.sel % PAGE < COLS && focusQuality()) return;     // с верхнего ряда — к кнопке качества
    const sel = step(vc.sel, vc.items.length, e.key);
    if (sel === vc.sel && e.key === 'ArrowDown' && document.querySelector('[data-vrecin] .btn')) { document.querySelector('[data-vrecin] .btn').focus({ preventScroll: true }); return; }
    if (sel !== vc.sel) { app.vcGo = sel; set(app, { sel }, () => focusCard(app)); } else focusCard(app);
  }, true);

  // ---------- вид ----------
  const foot = (hints, right) => html`<div class="rfoot">${hints.map(h => html`<span><kbd>${h[0]}</kbd>${h[1]}</span>`)}${right ? html`<span class="vpage">${right}</span>` : null}</div>`;
  // Значки кнопок «ничего не найдено» и пустых экранов — как в «Музыке»
  const BI = {
    search: 'M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4', mic: 'M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3',
    retry: 'M20 12a8 8 0 1 1-2.500-5.800M20 3v5h-5', youtube: 'M3 8a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4v8a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4zM10 9l5 3-5 3z',
    login: 'M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4M10 17l5-5-5-5M15 12H3', clock: 'M12 7v5l3.500 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z',
    spark: 'M12 3l2.300 5.700L20 11l-5.700 2.300L12 19l-2.300-5.700L4 11l5.700-2.300zM19 17v4M17 19h4'
  };
  const btn = (text, fn, af, icon) => html`<button class="btn" data-autofocus=${af ? 'true' : null} onClick=${fn} style=${'height: 52px; padding: 0 24px; font-size: 17px' + (icon ? '; display: inline-flex; align-items: center; gap: 10px' : '')}>${icon ? html`<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${BI[icon]}/></svg>` : null}${text}</button>`;
  // Пустой экран: значок по центру, заголовок, пояснение и кнопки (один вид с «Ничего не найдено»)
  const emptyBox = (icon, title, text, buttons, attr) => html`<div class="vnone" data-vrecin=${attr ? '' : null}><svg viewBox="0 0 24 24" aria-hidden="true"><path d=${BI[icon]}/></svg>
    <b role="status">${title}</b>${text ? html`<span>${text}</span>` : null}${buttons ? html`<div data-nav-row>${buttons}</div>` : null}</div>`;
  const MIC = [() => T('Микрофон'), () => T('сказать заново')];
  const hints = (...h) => foot(h.concat([['Back', T('назад')], [MIC[0](), MIC[1]()]]));
  const quality = app => (QUALITIES.includes(app.state.ytQuality) ? app.state.ytQuality : QUALITIES[0]);
  function nextQuality(app) {     // OK на кнопке качества: следующее значение по кругу, действует со следующего видео
    const q = QUALITIES[(QUALITIES.indexOf(quality(app)) + 1) % QUALITIES.length];
    app.setState({ ytQuality: q });
    app.notify(T('Качество YouTube по умолчанию: {q}', { q: q + 'p' }));
  }
  const focusQuality = () => { const el = document.querySelector('[data-vtab][aria-selected="true"]') || document.querySelector('[data-vsearch]') || document.querySelector('[data-vtop]');   // первая кнопка шапки: поиск SlimTube или «Качество»
    if (el) { el.focus({ preventScroll: true }); return true; } return false; };
  // Menu в SlimTube, как в «Музыке»: на верхнюю панель (вкладка, на которой сидим, а в поиске — поле поиска) и обратно к карточкам.
  // Шторки и вход в Google не трогаем.
  function menu(app) {
    const vc = app.state.vc;
    if (!vc || vc.mode !== 'tube' || app.state.vcMenu || app.state.vcLogin) return;
    const ae = document.activeElement;
    if (ae && ae.hasAttribute('data-vtop') && cardsUp(app)) return focusCard(app);
    focusQuality();
  }
  const focusSoon = sel => setTimeout(() => { const el = document.querySelector(sel); if (el) el.focus({ preventScroll: true }); }, 40);

  // ---------- меню шестерёнки (шторка снизу, как в «Фотографиях» и «Фильмотеке»): качество и аккаунт Google ----------
  const account = app => call('account').then(r => { if (r && r.ok) app.setState({ vcAcc: { signedIn: !!r.signedIn, name: r.name || '' } }); });
  function openMenu(app) {
    app.setState({ vcMenu: { confirm: false } }, () => focusSoon('[data-vm="cancel"]'));
    account(app);
  }
  function closeMenu(app) { app.setState({ vcMenu: null }, () => focusSoon('[data-vg]')); }
  function menuAct(app, id) {
    if (id === 'cancel' || id === 'no') return id === 'no' ? app.setState({ vcMenu: { confirm: false } }, () => focusSoon('[data-vm="logout"]')) : closeMenu(app);
    if (id === 'quality') return nextQuality(app);
    if (id === 'login') { app.setState({ vcMenu: null }); return startLogin(app); }
    if (id === 'logout') return app.setState({ vcMenu: { confirm: true } }, () => focusSoon('[data-vm="no"]'));
    if (id === 'yes') {
      call('logout').then(() => { app.setState({ vcAcc: { signedIn: false, name: '' } }); app.notify(T('Вы вышли из аккаунта YouTube')); if (app.state.vc && app.state.vc.home) tube(app.state.vc.view); });
      return closeMenu(app);
    }
  }
  const GEAR = 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1.08-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1.08 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z';
  const ico = (d, size) => html`<svg width=${size || 24} height=${size || 24} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${d}/></svg>`;
  const ICONS = { cancel: 'M6 6l12 12M18 6L6 18', quality: 'M3 5h18v12H3zM8 21h8M12 17v4', login: 'M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4M10 17l5-5-5-5M15 12H3',
    logout: 'M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9', yes: 'M5 12.5l4.5 4.5L19 7.5', no: 'M6 6l12 12M18 6L6 18' };
  function renderMenu(app) {
    const m = app.state.vcMenu, acc = app.state.vcAcc || {};
    const opts = m.confirm
      ? [['no', T('Отмена'), ''], ['yes', T('Выйти'), T('YouTube без входа')]]
      : [['cancel', T('Отмена'), ''], ['quality', T('Качество: {q}', { q: quality(app) + 'p' }), T('для новых видео')],
        ['login', acc.signedIn ? T('Сменить аккаунт') : T('Войти в Google'), T('ввод с телефона')]].concat(acc.signedIn ? [['logout', T('Выйти'), T('из аккаунта')]] : []);
    const sub = m.confirm ? T('Выйти из аккаунта {x}?', { x: acc.name || 'Google' })
      : acc.signedIn ? T('Профиль YouTube: {x}', { x: acc.name || T('вход выполнен') }) : T('Без входа: YouTube может требовать подтверждение «не бот»');
    return html`<div class="vscrim" onClick=${() => closeMenu(app)}></div>
      <div class="vsheet" role="dialog" aria-label=${T('Меню YouTube')}><span class="vgrab" aria-hidden="true"></span>
        <div class="vshead"><b>${T('Настройки')}</b><span>${sub}</span></div>
        <button class="shx" data-nonav tabindex="-1" aria-label=${T('Закрыть')} onMouseDown=${e => e.preventDefault()} onClick=${() => closeMenu(app)}><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 9l7 7 7-7"/></svg></button>
        <div class="vopts">${opts.map(o => html`<button class="vopt" data-vm=${o[0]} onClick=${() => menuAct(app, o[0])}>
          <span class="vico">${ico(ICONS[o[0]])}</span><span class="vl"><b>${o[1]}</b>${o[2] ? html`<small>${o[2]}</small>` : null}</span></button>`)}</div></div>`;
  }

  // ---------- вход в аккаунт Google: окно WebKit со страницей Google и QR-кодом (voice/ytbrowser.py) ----------
  // Окно закрывает экран лаунчера; здесь ждём итог: вход выполнен, отменён или окно не открылось.
  function stopLogin(app) { clearInterval(app.vcLoginT); call('loginStop'); }
  function closeLogin(app) {
    const done = (app.state.vcLogin || {}).state === 'ok', vc = app.state.vc;
    stopLogin(app); app.setState({ vcLogin: null }, () => focusSoon('[data-vg]'));
    if (done && vc && vc.mode === 'tube' && vc.home) tube();      // вошли: сразу рекомендации
  }
  function startLogin(app) {
    clearInterval(app.vcLoginT);
    app.setState({ vcLogin: { state: 'open' } }, () => focusSoon('[data-vlogin] .btn'));
    call('loginStart').then(r => {
      if (!app.state.vcLogin) return;
      if (!r || !r.ok) return app.setState({ vcLogin: { state: 'error' } }, () => focusSoon('[data-vlogin] .btn'));
      app.vcLoginT = setInterval(() => call('loginPoll').then(p => {
        if (!app.state.vcLogin) return clearInterval(app.vcLoginT);
        if (!p || p.state === 'wait') return;
        clearInterval(app.vcLoginT);
        if (p.state === 'ok') {
          app.setState({ vcLogin: { state: 'ok', name: p.name || '' }, vcAcc: { signedIn: true, name: p.name || '' } }, () => focusSoon('[data-vlogin] .btn'));
        } else if (p.state === 'error') app.setState({ vcLogin: { state: 'error' } }, () => focusSoon('[data-vlogin] .btn'));
        else app.setState({ vcLogin: null }, () => focusSoon('[data-vg]'));      // отменено в окне входа
      }), 1500);
    });
  }
  function renderLogin(app) {
    const l = app.state.vcLogin, f = foot([['OK', T('нажать')], ['Back', T('назад')]]);
    const ok = html`<svg width="80" height="80" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="12" fill="#12302A"/><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="#4FC3AB" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    const box = body => html`<div class="rwiz vlogin" data-vlogin role="dialog" aria-label=${T('Вход в YouTube')}>${body}${f}</div>`;
    const mid = (icon, color, title, sub, btns) => html`<div style="flex: 1; min-height: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 16px; padding: 0 80px; text-align: center">
      ${icon}<span role="status" style=${'font: 800 34px Manrope, sans-serif; color: ' + color}>${title}</span>
      ${sub ? html`<span style="font-size: 18px; line-height: 1.5; color: #C9D4DF; max-width: 820px">${sub}</span>` : null}
      <div data-nav-row style="display: flex; gap: 12px; margin-top: 10px">${btns}</div></div>`;
    if (l.state === 'ok') return box(mid(ok, '#E6EDF3', T('Вход выполнен'), l.name ? T('Аккаунт: {x}', { x: l.name }) + ' · ' + T('YouTube будет открываться от имени этого аккаунта.') : T('YouTube будет открываться от имени этого аккаунта.'), btn(T('Готово'), () => closeLogin(app), true)));
    if (l.state === 'error') return box(mid(warn, YELLOW, T('Окно входа не открылось'), T('Попробуйте ещё раз. Если не поможет — перезапустите лаунчер.'), [btn(T('Закрыть'), () => closeLogin(app)), btn(T('Попробовать снова'), () => startLogin(app), true)]));
    return box(mid(spinner, '#E6EDF3', T('Открываю страницу входа Google…'), T('Войдите в аккаунт в открывшемся окне. Закрыть его — кнопка «Назад».'), btn(T('Отмена'), () => closeLogin(app), true)));
  }


  // «Слушаю» и «Распознаю»: затемнение, как у часов при бездействии, полосы и подпись — больше ничего
  function overlay(app, color, text) {
    return html`<div data-modal="vcOpen" role="dialog" aria-label=${text} class="vdim">
      <div class="vbars" aria-hidden="true" ref=${el => { app.vcBars = el; }} style=${'color: ' + color}>${[0, 1, 2, 3, 4, 5, 6, 7, 8].map(i => html`<i style=${'animation-delay: ' + (-(i * 37 % 90) / 100) + 's'}></i>`)}</div>
      <span role="status" class="vcap">${text}</span></div>`;
  }
  const wrap = (body, f) => html`<div class="rwiz" data-modal="vcOpen" role="dialog" aria-label=${T('Голосовой поиск')}>${body}${f}</div>`;
  const center = (icon, color, title, sub, btns, f) => wrap(html`
    <div style="flex: 1; min-height: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 16px; padding: 0 80px; text-align: center">
      ${icon}<span role="status" style=${'font: 800 34px Manrope, sans-serif; color: ' + color}>${title}</span>
      ${sub ? html`<span style="font-size: 18px; line-height: 1.5; color: #C9D4DF; max-width: 820px">${sub}</span>` : null}
      <div data-nav-row style="display: flex; gap: 12px; margin-top: 10px">${btns}</div></div>`, f);
  const warn = html`<svg width="80" height="80" viewBox="0 0 24 24" fill="none" stroke=${YELLOW} stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5L2.5 20h19zM12 10v4.5M12 17.4v.1"/></svg>`;
  const spinner = html`<span class="spin" aria-hidden="true"></span>`;

  function sub(it) {
    if (it.source === 'youtube') {
      const n = it.seconds || 0, p = x => String(x).padStart(2, '0');
      const len = it.live ? T('прямой эфир') : n ? (n >= 3600 ? Math.floor(n / 3600) + ':' + p(Math.floor(n / 60) % 60) : Math.floor(n / 60)) + ':' + p(n % 60) : '';
      return [it.tagline, len].filter(Boolean).join(' · ');
    }
    // найдено не по названию — почему: актёр или описание (voice/search.py, поле why)
    const why = it.why ? (it.why.actor ? T('В ролях: {x}', { x: it.why.actor }) : it.why.plot ? T('по описанию') : '') : '';
    return [T(VTYPES[it.type] || 'Видео'), it.year, why || it.sourceName].filter(Boolean).join(' · ');
  }
  // Отметки просмотра у видео YouTube: played — досмотрено, progress — процент начатого (1–99); у эфиров их нет
  const vmark = it => (it.source !== 'youtube' || it.live ? '' : it.played ? 'seen' : it.progress > 0 ? 'part' : '');
  const picture = (vc, it) => (it.source === 'youtube' ? (S.native ? 'https://i.ytimg.com/vi/' + it.id + '/mqdefault.jpg' : it.demo || '')
    : vc.img[it.source + '|' + it.id] ? (S.native ? 'slimhub://voice/' + vc.img[it.source + '|' + it.id] : vc.img[it.source + '|' + it.id]) : '');

  // ---------- SlimTube: ярлык на главном экране — недавние видео, поиск с клавиатуры или голосом ----------
  const tube = view => call('tube', { view: view === 'recent' ? 'recent' : 'recs' });
  function searchField(app, vc) {
    const go = e => { const q = e.target.value.trim(); if (q) call('tube', { q }); };
    return html`<label class="vfind">${ico('M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16.2 16.2L20.500 20.500', 20)}<input data-vsearch data-vtop type="search" enterkeyhint="search" autocomplete="off" spellcheck="false"
      placeholder=${T('Поиск на YouTube')} aria-label=${T('Поиск на YouTube')} value=${vc.query || ''} onFocus=${e => e.target.select()}
      onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); go(e); } }}/></label>`;
  }

  const loginHint = app => html`<div class="vrecin"><span>${T('Войдите в Google, чтобы здесь были ваши рекомендации YouTube.')}</span>
    ${btn(T('Войти в Google'), () => startLogin(app))}</div>`;
  const TAB_ICO = { recs: 'M12 3l2.300 5.700L20 11l-5.700 2.300L12 19l-2.300-5.700L4 11l5.700-2.300zM19 17v4M17 19h4', recent: 'M12 7v5l3.500 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z' };
  function tubeTop(app, vc, status) {
    const acc = app.state.vcAcc || {};
    const tab = (id, text) => html`<button class=${'vtab' + (vc.home && vc.view === id ? ' on' : '')} role="tab" data-vtab=${id} data-vtop aria-selected=${vc.home && vc.view === id ? 'true' : 'false'} onClick=${() => tube(id)}>${ico(TAB_ICO[id], 22)}${text}</button>`;
    return html`<div class="vbar">${tab('recs', T('Рекомендации'))}${tab('recent', T('Недавние'))}${searchField(app, vc)}${micButton(app, 'tube', 'vset')}
      <span class="vstat" role="status">${status}</span>${acc.signedIn && acc.name ? html`<span class="vwho">${acc.name}</span>` : null}
      <button class="vset" data-vg data-vtop aria-label=${T('Меню YouTube')} onClick=${() => openMenu(app)}>${ico(GEAR, 22)}</button></div>`;
  }

  function renderResults(app, vc) {
    const n = vc.items.length, page = Math.floor(vc.sel / PAGE), pages = Math.max(1, Math.ceil(n / PAGE)), busy = vc.step === 'search', opening = vc.step === 'opening';
    const where = vc.kind === 'youtube' ? T('Ищу на YouTube…') : T('Ищу в Фильмотеке…');
    // SlimTube без запроса: страница «Рекомендации» или «Недавние» (vc.view)
    const home = vc.mode === 'tube' && vc.home && vc.step !== 'search';
    // пока показать нечего — кружок, как в Фильмотеке; рекомендации ещё грузятся без подписи
    const loading = !n && (busy || (home && vc.recLoading));
    const cells = [];
    for (let i = 0; i < PAGE; i++) {
      const at = page * PAGE + i, it = vc.items[at];
      if (!it) continue;
      const src = picture(vc, it);
      const mk = vmark(it);
      cells.push(html`<button key=${it.source + it.id} class=${'rcard vcard' + (mk ? ' v' + mk : '')} data-vi=${at} data-autofocus=${at === vc.sel ? 'true' : null} tabindex=${at === vc.sel ? 0 : -1}
        aria-label=${it.name + (mk === 'seen' ? ', ' + T('просмотрено') : mk === 'part' ? ', ' + T('просмотрено {p}%', { p: it.progress }) : '')}
        onFocus=${() => { if (app.state.vc && app.vcGo == null && app.state.vc.sel !== at) set(app, { sel: at }); }} onClick=${() => { if (!opening) call('open', { i: at }); }}>
        <span class="vpic">${src ? html`<img src=${src} alt="" onError=${e => { e.target.style.visibility = 'hidden'; }}/>` : null}
          ${mk === 'seen' ? html`<span class="vck"><i aria-hidden="true">${ico('M5 12.500l4.500 4.500L19 7.500', 14)}</i>${T('Просмотрено')}</span>` : null}
          ${mk === 'part' ? html`<span class="vprog" aria-hidden="true"><i style=${'width: ' + Math.min(99, it.progress) + '%'}></i></span>` : null}</span>
        <span class="vname">${it.name}</span><span class="vsub">${sub(it)}${mk === 'part' ? html` · <b class="vpc">${it.progress}%</b>` : ''}</span>
        ${opening && at === vc.at ? html`<span class="vopen">${spinner}</span>` : null}</button>`);
    }
    const side = d => (page + d < 0 || page + d >= pages || busy || opening ? null : html`<button key=${'pg' + d} class=${'vpg ' + (d < 0 ? 'l' : 'r')} data-nonav tabindex="-1" aria-label=${d < 0 ? T('Предыдущая страница') : T('Следующая страница')}
      onMouseDown=${e => e.preventDefault()} onClick=${() => { const sel = Math.min(n - 1, (page + d) * PAGE + (d < 0 ? COLS - 1 : 0)); app.vcGo = sel; set(app, { sel }, () => focusCard(app)); }}>${ico(d < 0 ? 'M15 5l-7 7 7 7' : 'M9 5l7 7-7 7', 28)}</button>`);
    const down = (vc.failed || []).length ? T('Не ответили: {x}', { x: vc.failed.map(f => f.name).join(', ') }) : '';
    const tube = vc.kind === 'youtube' || vc.items.some(it => it.source === 'youtube');
    return wrap(html`
      ${vc.mode === 'tube' ? tubeTop(app, vc, busy && !loading ? where : opening ? T('Открываю видео…') : '') : html`<div class="vhead"><span class="vphrase">${'«' + vc.phrase + '»'}</span>
        <span class="vstat"><span role="status" class="vstat">${busy && !loading ? html`${spinner}${where}` : opening ? html`${spinner}${T('Открываю видео…')}` : ''}</span>
          ${tube ? html`<button class="btn vgear" data-vg data-vtop tabindex="-1" aria-label=${T('Меню YouTube')} onClick=${() => openMenu(app)}>${ico(GEAR, 22)}</button>` : null}</span></div>`}
      ${!n && !busy && vc.mode === 'tube' && !(home && vc.recLoading) ? (home && vc.view !== 'recent' && vc.needLogin
        ? emptyBox('spark', T('Рекомендации появятся после входа'), T('Войдите в Google, чтобы здесь были ваши рекомендации YouTube.'), btn(T('Войти в Google'), () => startLogin(app), true, 'login'), true)
        : home && vc.view !== 'recent' ? emptyBox('retry', T('Рекомендации не загрузились'), T('Проверьте интернет и VPN или повторите.'), btn(T('Повторить'), () => tube(), true, 'retry'), true)
        : emptyBox('clock', T('Недавних видео нет'), html`${T('Здесь будут видео, которые вы открывали.')}<br/>${T('Найдите видео: поле поиска вверху или кнопка микрофона на пульте.')}`, null, false))
        : html`<div class="vgrid">${loading ? html`<div class="load vload" role="status">${spinner}${busy ? where : null}</div>` : cells}${side(-1)}${side(1)}</div>`}
      ${app.state.vcMenu ? renderMenu(app) : null}
      <div class="vnote">${(busy || opening) && vc.slow ? (vc.kind === 'youtube' ? T('Ещё работаю… YouTube отвечает дольше обычного') : T('Ещё работаю… Источники отвечают дольше обычного')) : down ? html`<span style=${'color: ' + YELLOW}>${down}</span>` : ''}</div>`,
    foot([['← → ↑ ↓', T('выбор')], ['OK', T('открыть')], ['Back', T('назад')], [MIC[0](), MIC[1]()]],
      pages > 1 ? T('Страница {a} из {b}', { a: page + 1, b: pages }) + (page < pages - 1 ? ' ›' : '') : ''));
  }

  function renderCheck(app, vc) {
    const u = vc.understood || {}, bars = 20, on = Math.round(Math.max(0, Math.min(1, (vc.peak + 60) / 50)) * bars);
    const quiet = vc.peak < -38;
    const photoWhat = [u.person && u.person.name, u.album && u.album.name, u.year].filter(Boolean).join(' · ');
    const does = u.kind === 'youtube' ? T('Искать на YouTube: {q}', { q: u.query }) : u.kind === 'cinema' ? T('Искать в Фильмотеке: {q}', { q: u.query })
      : u.kind === 'music' ? (u.query ? T(u.play ? 'Включить в «Музыке»: {q}' : 'Искать в «Музыке»: {q}', { q: u.query }) : T('Открыть «Музыку»'))
      : u.kind === 'tv' ? ({ open: u.channel ? T('Включить канал: {x}', { x: u.channel }) : T('Открыть «ТВ»'), next: T('Переключить канал'), prev: T('Переключить канал'),
        stop: T('Выключить «ТВ»'), show: T('Показать каналы'), fav: T('Изменить избранные каналы'), unfav: T('Изменить избранные каналы') }[u.action] || T('Открыть «ТВ»'))
      : u.kind === 'photos' ? (photoWhat ? T('Показать фото: {x}', { x: photoWhat }) : T('Фото: не узнано, чьи или какие'))
      : u.kind === 'vpn' ? ({ on: T('Включить VPN'), off: T('Выключить VPN'), next: T('Переключить VPN на другое место') }[u.action] || T('Переключить VPN: {x}', { x: u.place }))
      : u.kind === 'go' ? T('Открыть окно или ярлык')
      : u.kind === 'power' ? T(u.on ? 'Включить: {x}' : 'Выключить: {x}', { x: devNames(u.devices, u.names) })
      : u.kind === 'ircmd' ? u.name + ' · ' + u.title : u.kind === 'ircmd_ask' ? T('{x}: выберите команду', { x: u.name })
      : u.kind === 'volume' ? T('Изменить громкость') : u.kind === 'media' ? T('Управлять воспроизведением')
      : u.kind === 'dim' ? T('Затемнить экран') : u.kind === 'help' ? T('Показать, что можно сказать')
      : u.kind === 'set' || u.kind === 'setting' ? T('Настройка: {x}', { x: T(u.item.title) })
      : u.kind === 'suggest' ? T('Предложить похожие настройки: {q}', { q: u.query })
      : u.kind === 'weather' ? T('Показать погоду') : u.kind === 'output' ? T('Переключить выход')
      : u.kind === 'bt' ? T('Подключить по Bluetooth') : u.kind === 'wifi' ? T('Найти сети Wi-Fi') : T('Команда не распознана');
    const row = (a, b) => html`<div class="vrow"><span style=${'color: ' + GREY}>${a}</span>${b}</div>`;
    const sec = (vc.ms / 1000).toLocaleString({ ru: 'ru-RU', de: 'de-DE' }[window.SlimhubI18n.lang] || 'en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    return wrap(html`<div class="rtop"><h2>${T('Проверка микрофона')}</h2></div>
      <div class="rbody" style="gap: 12px">
        ${row(T('Устройство'), html`<span>${vc.device}</span>`)}
        ${row(T('Громкость'), html`<span style="display: flex; align-items: center; gap: 14px">${quiet ? html`<span style=${'color: ' + YELLOW}>${T('Тихо: говорите ближе к пульту')}</span>` : null}<span class="vlevel" aria-hidden="true">${Array.from({ length: bars }, (_, i) => html`<i class=${i < on ? 'on' : ''}></i>`)}</span></span>`)}
        <div class="vrow" style="flex-direction: column; align-items: flex-start; gap: 6px"><span style=${'color: ' + GREY}>${T('Распознано за {x} с', { x: sec })}</span><span style="font: 700 24px Manrope, sans-serif">${vc.phrase ? '«' + vc.phrase + '»' : T('Слов не слышно')}</span>
          <span style="font-size: 16px; color: #C9D4DF">${does}</span></div>
        <div class="vrow" style="flex-direction: column; align-items: flex-start; gap: 6px"><span style=${'color: ' + GREY}>${T('Что можно сказать')}</span>
          <span style="font-size: 17px; line-height: 1.6">${T('«найди фильм Интерстеллар» · «покажи на YouTube смешных котов» · «открой настройки звука»')}</span></div>
        <div data-nav-row style="display: flex; gap: 12px; margin-top: 6px">${btn(T('Проверить ещё раз'), () => check(app), true)}${btn(T('Закрыть'), () => close(app, true))}</div>
      </div>`, foot([['← →', T('выбор')], ['OK', T('нажать')], ['Back', T('назад')]]));
  }

  function chooseModel(app) {
    close(app, true);
    app.openSettings('input');
    app.focusSetting({ tab: 'input', title: 'Модель распознавания', kind: 'view' });
  }
  function renderSetup(app, vc) {
    const st = app.state.vcStatus, r = st && st.running, f = foot([['OK', T('нажать')], ['Back', T('назад')]]);
    if (vc.installed === false) return center(warn, YELLOW, T('Голосовой поиск не установлен'), T('Запустите на сервере установку: sudo ./install.sh'), btn(T('Закрыть'), () => close(app), true), f);
    if (vc.done) return center(null, '#E6EDF3', T('Голосовой поиск готов'), T('Нажмите кнопку микрофона на пульте или проверьте микрофон.'), btn(T('Проверка микрофона'), () => check(app), true), f);
    // Модели нет (install.sh --no-voice): сама не качается, ведём к списку моделей
    if (vc.noModel && !r && !(st && st.ready)) return center(warn, YELLOW, T('Модель распознавания не выбрана'), T('Выберите модель в настройках: она скачается и установится сама.'), [btn(T('Закрыть'), () => close(app)), btn(T('Выбрать модель'), () => chooseModel(app), true)], f);
    const errs = (st && st.errors) || {}, bad = !r && st && (errs.model || errs.stt);
    if (bad) return center(warn, YELLOW, T('Голосовой поиск не готов'), T(SETUP_ERR[bad] || SETUP_ERR.install), [btn(T('Закрыть'), () => close(app)), btn(T('Попробовать снова'), () => update(app), true)], f);
    return center(html`<span class="spin" aria-hidden="true"></span>`, '#E6EDF3', T('Готовлю голосовой поиск'),
      html`${T('Один раз загружается языковая модель. Окно можно закрыть: загрузка продолжится.')}<br/><span style=${'color: ' + GREY}>${r ? running(r) : ''}</span>`, btn(T('Закрыть'), () => close(app), true), f);
  }

  // «Ничего не найдено» — не ошибка: спокойный вид, без жёлтого. SlimTube остаётся со своей верхней панелью, голос — с фразой
  const editQuery = () => { const el = document.querySelector('[data-vsearch]'); if (el) { if (window.SlimInputGate) window.SlimInputGate.activate(el); else el.focus({ preventScroll: true }); el.select(); } };
  function renderNone(app, vc) {
    const own = vc.mode === 'tube', yt = vc.kind === 'youtube', q = vc.query || vc.phrase;
    return wrap(html`
      ${own ? tubeTop(app, vc, '') : html`<div class="vhead"><span class="vphrase">${'«' + vc.phrase + '»'}</span></div>`}
      <div class="vnone"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.500" cy="10.500" r="7"/><path d="M15.700 15.700L21 21M8 8l5 5M13 8l-5 5"/></svg>
        <b role="status">${T('Ничего не найдено')}</b>
        <span>${yt ? T('По запросу «{q}» на YouTube ничего нет.', { q }) : T('В Фильмотеке нет ничего похожего на «{q}».', { q })}<br/>${yt ? (own ? T('Проверьте запрос или попробуйте короче.') : T('Попробуйте сказать иначе или короче.')) : T('Можно поискать на YouTube или сказать иначе.')}</span>
        <div data-nav-row data-vnone>${own ? btn(T('Изменить запрос'), editQuery, true, 'search') : yt ? null : btn(T('Искать на YouTube'), () => call('youtube'), true, 'youtube')}${btn(T('Сказать заново'), () => call('start', { mode: vc.mode, field: vc.field }), !own && yt, 'mic')}</div></div>`,
    hints(['← → ↑ ↓', T('выбор')], ['OK', T('нажать')]));
  }

  // Не расслышали или нечего выполнять — это не поломка: вместо жёлтого знака то, что можно сделать
  const CAN = { empty: 'Что вы хотите сделать?', silence: 'Ничего не слышно', yt_empty: 'Что найти на YouTube?' };
  const CAN_SAY = ['включи музыку', 'включи телевидение', 'какая погода сегодня', 'что ты умеешь'];
  function renderCan(app, vc) {
    const commands = vc.code !== 'yt_empty' && vc.mode !== 'dictate';      // в поле поиска диктуют слова, а не команды
    const list = (commands ? CAN_SAY.map(p => ({ id: 'say:' + p, icon: 'say', label: '«' + T(p) + '»', sub: T('Команда'), pick: () => call('say', { q: T(p) }) })) : [])
      .concat([{ id: 'again', icon: 'mic', label: T('Сказать заново'), pick: () => call('start', { mode: vc.mode, field: vc.field }) }]);
    const rows = list.map((r, i) => devRow(Object.assign({ low: true }, r), i, r.pick, null));
    const how = vc.code === 'empty' ? null : html`<span style="font-size: 16px; color: #C9D4DF">${T(ERR[vc.code][1])}</span>`;
    return devScreen(vc, T(CAN[vc.code]), commands ? T('Например:') : '', rows, how, T('выбрать'));
  }

  function renderError(app, vc) {
    if (vc.code === 'nothing' && ['youtube', 'cinema'].includes(vc.kind)) return renderNone(app, vc);
    if (CAN[vc.code]) return renderCan(app, vc);
    const e = ERR[vc.code] || ERR.internal, tube = vc.code === 'nothing' && vc.kind === 'cinema', again = vc.query && vc.code !== 'nothing';
    const said = vc.phrase ? T('Вы сказали: «{x}»', { x: vc.phrase }) : '';
    const text = html`${said}${said && e[1] ? html`<br/>` : null}${e[1] ? T(e[1]) : null}`;
    return center(warn, YELLOW, T(e[0]), said || e[1] ? text : null, [
      vc.code === 'yt_bot' ? btn(T('Войти в Google'), () => startLogin(app), true) : null,
      tube ? btn(T('Искать на YouTube'), () => call('youtube'), true) : null,
      vc.query && !again ? btn(T('Сказать заново'), () => call('start', { mode: vc.mode, field: vc.field })) : btn(T('Повторить'), () => (again ? call('retry') : call('start', { mode: vc.mode, field: vc.field })), !tube)
    ], hints(['OK', T('нажать')]));
  }

  // =====================================================================================================
  // Устройства и погода (voice/intent.py: weather, output, bt, wifi). Python только понимает фразу и присылает шаг
  // device с командой; выполняет экран — командами лаунчера, теми же, что окна настроек. Выбор устройства
  // заканчивается в обычном окне Bluetooth или Wi-Fi: там код сопряжения, пароль, ошибки и уведомление.
  // =====================================================================================================
  const low = x => String(x || '').toLowerCase().replace(/ё/g, 'е');
  const stem = w => (w.length > 5 ? w.slice(0, -2) : w.length > 3 ? w.slice(0, -1) : w);
  const words = x => low(x).split(/[^\p{L}\p{N}]+/u).filter(w => w.length >= 2);
  // слово из фразы подходит к названию: каждое значимое слово запроса (без окончания) есть в названии
  const fits = (word, name) => { const ws = words(word).filter(w => w.length >= 3).map(stem); const n = low(name); return ws.length > 0 && ws.every(w => n.includes(w)); };
  const sameWord = (a, b) => { const x = words(a).map(stem).join(' '), y = words(b).map(stem).join(' '); return !!x && x === y; };
  // типы выходов и устройств по смыслу слова — для выбора без вопроса, когда подходит ровно один
  const OUT_HINT = [[/наушник|гарнитур|headphone|kopfh|bluetooth|блют/, r => r.kind === 'bt'], [/оптическ|spdif|optic|toslink/, r => r.kind === 'spdif'],
    [/аналог|линейн|analog|line|джек|jack|колонк|speaker|lautspr/, r => r.kind === 'analog'], [/hdmi/, r => r.kind === 'hdmi']];
  const devSeq = app => (app.vcDev = (app.vcDev || 0) + 1);
  const devLive = (app, seq) => app.vcDev === seq;     // закрытие экрана и новый шаг голосового поиска меняют vcDev
  // Состояние экрана — от предыдущего шага того же сеанса (setState с функцией: шаги идут подряд, без ожидания отрисовки)
  function devShow(app, seq, patch) {
    if (patch.phrase !== undefined) app.vcDevPhrase = patch.phrase;
    app.setState(s => {
      if (app.vcDev !== seq) return null;
      const base = s.vc && s.vc.dev === seq ? s.vc : { phrase: app.vcDevPhrase || '' };
      const scan = patch.scan && typeof patch.scan === 'function' ? patch.scan(base.scan || {}) : patch.scan;
      return { vc: Object.assign({ mode: 'search', items: [], failed: [], query: '', kind: '', dev: seq }, base, patch, scan ? { scan } : {}), vcOpen: true };
    });
  }
  function devDone(app, text) { shut(app); if (text) app.notify(text); }

  function device(app, d) {
    const cmd = d.cmd || {}, seq = devSeq(app), phrase = d.phrase || '';
    devShow(app, seq, { step: 'doing', text: T('Минутку…'), phrase });
    if (cmd.kind === 'weather') return weather(app, seq, cmd);
    if (cmd.kind === 'output') return output(app, seq, cmd);
    if (cmd.kind === 'bt') return cmd.action === 'scan' ? scanBt(app, seq, cmd) : connectBt(app, seq, cmd);
    if (cmd.kind === 'wifi') return scanWifi(app, seq);
    if (cmd.kind === 'power') return power(app, seq, cmd);
    app.vcNames = null;
    if (cmd.kind === 'names') return window.SlimhubNames.run(app, namesUi, seq, cmd);
    if (cmd.kind === 'unknown_device') return window.SlimhubNames.unknown(app, namesUi, seq, cmd);
    if (cmd.kind === 'ircmd') return window.SlimhubNames.command(app, namesUi, seq, cmd);
    if (cmd.kind === 'ircmd_ask') return window.SlimhubNames.ask(app, namesUi, seq, cmd);
    if (cmd.kind === 'dim') { shut(app); return app.setState({ dimmed: true }); }
    if (cmd.kind === 'help') return devShow(app, seq, { step: 'help' });
    if (cmd.kind === 'set') return applySet(app, cmd);
    if (cmd.kind === 'setting') { shut(app); return openSetting(app, cmd.item); }
    if (cmd.kind === 'suggest') return devShow(app, seq, { step: 'suggest', sg: cmd });
    if (cmd.kind === 'unknown') return devShow(app, seq, { step: 'unknown', sg: cmd });
    devDone(app);
  }

  // ---------- телевизор, монитор, ресивер (devpower.py) ----------
  const DEV_NAME = { tv: 'Телевизор', monitor: 'Монитор', receiver: 'Ресивер', screen: 'Экран', all: 'Всё' };
  const POWER_ERR = {
    none: 'Не выбрано, чем управлять этим устройством.', no_cec: 'Не найден адаптер HDMI-CEC или нет доступа к нему.',
    no_answer: 'Устройство не отвечает. Проверьте, что оно подключено и что на нём включено управление по CEC или по сети.',
    no_output: 'Не найден подключённый экран.', which_output: 'Подключено несколько экранов: выберите нужный в настройках.',
    no_ddc: 'Монитор не отвечает по DDC/CI. Включите DDC/CI в меню монитора или выберите «Гасить выход».',
    no_host: 'Не указан адрес устройства в сети.', no_command: 'В config.json нет команды для этого действия.', failed: 'Команда не выполнена.',
    disabled: 'Выключено в настройках: HDMI-CEC → «Сервер управляет устройствами».',
    no_codes: 'Кнопки пульта не записаны.', no_lib: 'Не установлена библиотека Broadlink. Запустите на сервере: sudo ./install.sh',
    bl_none: 'Broadlink не отвечает.', bl_locked: 'RM4 mini заблокирован и не принимает команды.'
  };
  // свои устройства (irblaster.py) называются так, как их назвал пользователь
  const devName = (d, names) => (names && names[d]) || T(DEV_NAME[d] || d);
  const devNames = (list, names) => list.map(d => devName(d, names)).join(', ');
  // Итог для уведомления: что получилось и что нет
  function powerText(results, on) {
    const list = results || [], ok = list.filter(x => x.ok).map(x => x.device), bad = list.find(x => !x.ok);
    if (!list.length) return T(POWER_ERR.none);
    const names = {};
    list.forEach(x => { if (x.name) names[x.device] = x.name; });
    const done = ok.length ? T(on ? 'Включено: {x}' : 'Выключено: {x}', { x: devNames(ok, names) }) : '';
    const fail = bad ? devName(bad.device, names) + ' — ' + T(POWER_ERR[bad.code] || POWER_ERR.failed) : '';
    const wake = !on && list.some(x => x.ok && (x.method === 'dpms' || x.method === 'ddc')) ? T('Включить — любой кнопкой.') : '';
    return [done, wake, fail].filter(Boolean).join(' · ');
  }
  async function power(app, seq, cmd) {
    devShow(app, seq, { step: 'doing', text: T(cmd.on ? 'Включаю: {x}…' : 'Выключаю: {x}…', { x: devNames(cmd.devices, cmd.names) }) });
    await app.flushSettings();      // способ и адрес, только что выбранные в настройках
    const r = await S.call('devPower', { devices: cmd.devices, on: cmd.on });
    if (!devLive(app, seq)) return;
    const list = (r && r.results) || [], bad = list.find(x => !x.ok);
    if (bad && bad.code === 'which_output') {
      return devShow(app, seq, { step: 'ask', ask: { kind: 'screen', device: bad.device, on: cmd.on,
        items: (bad.outputs || []).map(o => ({ id: o.name, icon: 'tv', label: o.label })) } });
    }
    if (bad || !list.length) return devShow(app, seq, { step: 'powerfail', pw: { results: list, on: cmd.on } });
    call('close', { home: false, resume: !!cmd.on });      // туда, где нажали кнопку микрофона; после «включи» фильм идёт дальше
    shut(app);
    app.notify(powerText(list, cmd.on));
  }
  function renderPowerFail(app, vc) {
    const p = vc.pw, bad = p.results.find(x => !x.ok) || { device: 'all', code: 'none' };
    const setup = () => openSetting(app, bad.code === 'disabled'
      ? { id: 'av.tvControl', tab: 'av', title: 'Сервер управляет устройствами', section: 'HDMI-CEC', kind: 'toggle' }
      : { id: 'input.power', tab: 'input', title: 'Устройства', section: 'Устройства', kind: 'view' });
    return center(warn, YELLOW, T(p.on ? 'Не получилось включить: {x}' : 'Не получилось выключить: {x}', { x: bad.name || T(DEV_NAME[bad.device] || bad.device) }),
      T(POWER_ERR[bad.code] || POWER_ERR.failed), [btn(T('Настроить'), () => { shut(app); setup(); }, true), btn(T('Закрыть'), () => close(app, false))],
      foot([['← →', T('выбор')], ['OK', T('нажать')], ['Back', T('назад')]]));
  }

  // ---------- настройки: изменить значение, открыть на нужном элементе, похожие ----------
  const valueText = (item, v) => (item.kind === 'toggle' ? T(v ? 'включено' : 'выключено') : T(((item.values || []).find(x => x[0] === v) || [v, String(v)])[1]));
  function applySet(app, cmd) {
    const item = cmd.item, v = cmd.value;
    shut(app);
    if (item.id === 'system.lang') return app.setLang(v);
    // тема меняет и фон — так же, как выбор темы в настройках
    app.setState(item.id === 'home.theme' ? { theme: v, bg: { red: 'cinema', teal: 'wave', blue: 'hex' }[v], bgDim: 50 }
      : item.id === 'home.loop' ? { loop: v, ci: app.ciNow || 0 } : { [item.key]: v });
    app.notify(T(item.title) + ': ' + valueText(item, v));
  }
  function openSetting(app, item) {
    if (item.go) return go(app, item.go);
    app.goHome();
    app.openSettings(item.tab);
    app.focusSetting(item);
  }
  function pickSetting(app, query, item) {
    if (query) app.setState(s => ({ setNames: Object.assign({}, s.setNames, { [low(query)]: { id: item.id, title: item.title } }) }));
    shut(app);
    openSetting(app, item);
  }
  const SECTIONS = [['av', 'Изображение и звук'], ['home', 'Главный экран'], ['network', 'Подключения'], ['input', 'Пульт и ввод'],
    ['system', 'Система'], ['storage', 'Диски и копии']];
  function renderSuggest(app, vc) {
    const g = vc.sg || {}, q = g.query || '';
    const used = (app.state.setNames || {})[low(q)];
    const items = (g.items || []).slice();
    const at = used ? items.findIndex(x => x.id === used.id) : -1;
    if (at > 0) items.unshift(items.splice(at, 1)[0]);       // то, что выбирали на эти слова раньше, — первым
    const value = it => (it.key && it.kind !== 'view' && app.state[it.key] !== undefined
      ? html`<span style=${'font-size: 14px; color: ' + GREY}>${valueText(it, app.state[it.key])}</span>` : null);
    const rows = items.map((it, i) => devRow({ id: it.id, low: true, icon: it.tab || 'system', label: T(it.title),
      sub: it.tab ? [T('Настройки')].concat((it.path || []).map(x => T(x))).join(' → ') : T('Окно'), names: used && used.id === it.id ? [q] : [] },
      i, () => pickSetting(app, q, it), value(it)));
    if (!items.length) SECTIONS.forEach((x, i) => rows.push(devRow({ id: x[0], low: true, icon: x[0], label: T(x[1]), sub: T('Настройки') }, i,
      () => { shut(app); app.goHome(); app.openSettings(x[0]); }, null)));
    if (q) rows.push(devRow({ id: 'tube', low: true, icon: 'film', label: T('Искать на YouTube'), sub: '«' + vc.phrase + '»' }, rows.length,
      () => call('youtube', { q: vc.phrase }), null));
    return devScreen(vc, !q ? T('Что именно изменить?') : items.length ? T('Точной настройки нет — вот похожее') : T('Такой настройки не нашёл'),
      !q ? T('Назовите настройку, например «тема синяя», или выберите раздел.') : items.length ? T('Выберите — открою настройки сразу на этом месте.') : T('Не понял, какую настройку менять. Выберите раздел настроек или поищите эту фразу на YouTube.'),
      rows, used && at >= 0 ? T('То, что вы выбирали на эти слова раньше, стоит первым.') : null, T('открыть'));
  }

  // ---------- команда не распознана: честно сказать об этом и предложить похожее ----------
  function renderUnknown(app, vc) {
    if (!vc.phrase) return renderCan(app, Object.assign({}, vc, { code: 'empty' }));   // распознавать было нечего
    const g = vc.sg || {}, q = g.name || '';
    const list = (g.phrases || []).map(p => ({ id: 'say:' + p, icon: 'say', label: '«' + p + '»', sub: T('Команда'), pick: () => call('say', { q: p }) }))
      .concat((g.items || []).map(it => ({ id: it.id, icon: it.tab || 'system', label: T(it.title),
        sub: it.tab ? [T('Настройки')].concat((it.path || []).map(x => T(x))).join(' → ') : T('Окно'), pick: () => pickSetting(app, '', it) })))
      .concat(q ? [{ id: 'film', icon: 'film', label: T('Искать в Фильмотеке'), sub: '«' + q + '»', pick: () => call('cinema', { q }) },
        { id: 'tube', icon: 'film', label: T('Искать на YouTube'), sub: '«' + q + '»', pick: () => call('youtube', { q }) },
        { id: 'music', icon: 'music', label: T('Искать в Музыке'), sub: '«' + q + '»', pick: () => call('music', { q }) },
        { id: 'photos', icon: 'photo', label: T('Искать в Фотографиях'), sub: '«' + q + '»', pick: () => call('photos', { q }) }] : [])   // искать нечего — без поиска
      .concat([{ id: 'again', icon: 'mic', label: T('Сказать заново'), pick: () => call('start') }]);
    const rows = list.map((r, i) => devRow(Object.assign({ low: true }, r), i, r.pick, null));
    const example = html`<span style="font-size: 16px; color: #C9D4DF">${T('Что можно сказать')}: ${T('«найди фильм Интерстеллар» · «покажи на YouTube смешных котов» · «открой настройки звука»')}</span>`;
    return devScreen(vc, T('Команда не распознана'), T('Возможно, вы имели в виду:'), rows, example, T('выбрать'));
  }

  // ---------- «что ты умеешь» ----------
  // Примеры — на языке интерфейса; каждый проверяется тестом: помощник понимает его именно так
  const HELP = [
    ['Погода', ['какая погода сегодня', 'погода на выходных']],
    ['Выходы изображения и звука', ['переключи изображение HDMI 1', 'переключи выход на DisplayPort 2', 'звук на ресивер']],
    ['Музыка', ['включи музыку', 'следующий трек', 'пауза', 'выключи музыку', 'сделай громче']],
    ['YouTube', ['покажи на YouTube смешных котов']],
    ['Телеканалы', ['включи телевидение', 'включи канал Россия 1', 'следующий канал', 'добавь этот канал в избранное']],
    ['Фильмотека и удалённые источники', ['найди фильм Интерстеллар']],
    ['Фотографии', ['фото 2019 года']],
    ['Телевизор и ресивер', ['выключи телевизор', 'включи ресивер', 'громкость 30']],
    ['Настройки', ['настройки электропитания', 'тема синяя', 'гаси экран через 30 минут', 'затемни экран']],
    ['Сеть и устройства', ['переключи VPN', 'добавь сеть Wi-Fi', 'подключи колонку']]
  ];
  const HELP_INFO = {
    'Погода': 'Отвечаю на вопросы о погоде: сегодня, завтра, на выходных и на неделю.',
    'Выходы изображения и звука': 'Переключаю изображение и звук на нужный выход. Достаточно назвать разъём: HDMI 1, DisplayPort 2.',
    'Музыка': 'Включаю и выключаю музыку, ставлю на паузу, переключаю треки и меняю громкость.',
    'YouTube': 'Ищу видео на YouTube и сразу включаю.',
    'Телеканалы': 'Включаю телевидение и нужный канал, переключаю каналы и добавляю их в избранное.',
    'Фильмотека и удалённые источники': 'Ищу фильмы и сериалы в Фильмотеке и на подключённых удалённых источниках.',
    'Фотографии': 'Нахожу фотографии по году, месту, человеку или альбому.',
    'Телевизор и ресивер': 'Включаю и выключаю телевизор, монитор и ресивер, регулирую громкость.',
    'Настройки': 'Открываю и меняю настройки: тему, питание, подсказки, затемнение экрана.',
    'Сеть и устройства': 'Включаю VPN, добавляю сети Wi-Fi, подключаю колонки и наушники по Bluetooth.'
  };
  const HELP_ICO = { 'Телеканалы': 'tv', 'Погода': 'status', 'Выходы изображения и звука': 'av', 'Музыка': 'speaker', 'YouTube': 'film', 'Фильмотека и удалённые источники': 'film',
    'Фотографии': 'tiles', 'Телевизор и ресивер': 'tv', 'Настройки': 'system', 'Сеть и устройства': 'network' };
  function renderHelp(app, vc) {
    const rows = HELP.map((g, i) => devRow({ id: 'help' + i, icon: HELP_ICO[g[0]] || 'other', label: T(g[0]),
      sub: html`${T(HELP_INFO[g[0]])}<br/><span style="color: #C9D4DF">${g[1].map(x => '«' + T(x) + '»').join(' · ')}</span>` }, i, () => close(app), null));
    return wrap(html`
      <div class="rbody" style="padding-top: 4px; gap: 12px; align-items: center; padding-bottom: 24px">
        <div style="flex: none; display: flex; flex-direction: column; align-items: center; gap: 6px; margin: auto 0 6px; text-align: center; max-width: 900px">
          <span role="status" style="font: 800 30px Manrope, sans-serif">${T('Что я умею')}</span>
          <span style="font-size: 17px; line-height: 1.45; color: #C9D4DF">${T('Скажите команду своими словами — вот что я понимаю.')}</span></div>
        <div style="flex: none; display: flex; flex-direction: column; gap: 8px; width: 100%; max-width: 940px">${rows}</div>
        <span style="flex: none; margin-bottom: auto"></span>
      </div>`, hints(['↑ ↓', T('выбор')], ['OK', T('закрыть')]));
  }

  // ---------- выходы звука и изображения ----------
  async function output(app, seq, cmd) {
    const r = await S.call('outputs', {});
    if (!devLive(app, seq)) return;
    if (!r || !r.ok) return devDone(app, T('Не удалось получить список выходов'));
    const what = cmd.what, w = cmd.word || '';
    const rows = (r.rows || []).filter(x => !x.absent && (what === 'picture' ? x.connector : what === 'audio' ? x.audioOk : (x.connector || x.audioOk)));
    const names = app.state.outNames || {}, saved = Object.keys(names).find(k => sameWord(k, w));
    let row = (cmd.id && rows.find(x => x.id === cmd.id)) || (saved && rows.find(x => x.id === names[saved].id));     // cmd.id — своё имя выхода
    // назван сам разъём («HDMI 1», «DisplayPort 2»): ровно этот выход, без вопросов и без запоминания слова
    const port = /^(hdmi|displayport) (\d)$/.exec(low(w));
    if (port) {
      const hit = rows.filter(x => x.connector && low(x.label).startsWith(port[1] + ' ' + port[2]));
      if (hit.length === 1) return outApply(app, hit[0], what, null);
    }
    if (!row) {
      const byName = rows.filter(x => fits(w, x.label));
      const hint = OUT_HINT.find(h => h[0].test(low(w)));
      const byKind = hint ? rows.filter(hint[1]) : [];
      const one = byName.length === 1 ? byName : byKind.length === 1 ? byKind : [];
      row = one[0];
    }
    if (row) return outApply(app, row, what, null);
    devShow(app, seq, { step: 'ask', ask: { kind: what === 'picture' ? 'picture' : 'audio', what, word: w, rows,
      items: rows.map(x => ({ id: x.id, icon: x.kind, label: x.label, sub: outSub(x), names: Object.keys(names).filter(k => names[k].id === x.id),
        cur: what === 'picture' ? x.picture : x.audio })) } });
  }
  const outSub = x => [x.connector ? (x.w ? x.w + ' × ' + x.h + (x.hz ? ' · ' + Math.round(x.hz) + ' ' + T('Гц') : '') : '') : '',
    T({ hdmi: 'Цифровой · HDMI', bt: 'Bluetooth', spdif: 'Оптический', analog: 'Аналоговый', dp: 'DisplayPort', usb: 'USB' }[x.kind] || '')].filter(Boolean).join(' · ');
  function outApply(app, row, what, word) {
    if (word) app.setState(s => ({ outNames: Object.assign({}, s.outNames, { [low(word)]: { id: row.id, label: row.label } }) }));   // запоминается сразу
    const pic = what === 'picture' || (what === 'auto' && row.connector);
    shut(app);
    if (pic) return app.outPictureOnly(row, word);
    if (row.audio) return app.notify(T('Звук уже идёт на {x}', { x: row.label }) + (word ? ' · ' + T('запомнил «{w}»', { w: word }) : ''));
    S.call('outputsAudio', { id: row.id }).then(res => {
      if (res && res.ok) app.notify(T('Звук: {x}', { x: row.label }) + (word ? ' · ' + T('запомнил «{w}»', { w: word }) : ''));
      else app.notify(T('Звук не переключён: {x}', { x: (res && res.error) || '?' }));
    });
  }

  // ---------- Bluetooth: известное устройство ----------
  async function connectBt(app, seq, cmd) {
    const r = await S.call('btList', {});
    if (!devLive(app, seq)) return;
    if (!r || !r.ok) return devDone(app, T('Bluetooth не отвечает: {x}', { x: (r && r.error) || '?' }));
    if (r.powered === false) { devDone(app, T('Bluetooth выключен — включите его в окне Bluetooth')); return app.openBt(); }
    const all = (r.devices || []).filter(x => x.paired), w = cmd.word || '';
    const names = app.state.btNames || {}, saved = w && Object.keys(names).find(k => sameWord(k, w));
    if (cmd.action === 'disconnect') {      // «выключи колонку на кухне»
      const dev = all.find(x => x.mac === cmd.mac);
      const res = dev && dev.connected ? await S.call('btDisconnect', { mac: dev.mac }) : null;
      return devDone(app, !dev ? T('Устройство не найдено.') : !res ? T('Уже отключено: {x}', { x: dev.name })
        : res.ok ? T('Отключено: {x}', { x: dev.name }) : T('Bluetooth не отвечает: {x}', { x: res.error || '?' }));
    }
    if (cmd.mac && all.some(x => x.mac === cmd.mac)) return btGo(app, all.find(x => x.mac === cmd.mac), null);
    let list = saved ? all.filter(x => x.mac === names[saved].mac) : [];
    if (!list.length) {
      const typed = cmd.type ? all.filter(x => x.kind === cmd.type) : all;
      const named = typed.filter(x => fits(w.replace(/колонк\S*|наушник\S*|гарнитур\S*|устройств\S*/g, ''), x.name));
      list = named.length ? named : typed;
    }
    if (list.length === 1) return btGo(app, list[0], saved ? null : (cmd.type ? w : null));
    if (!list.length) return scanBt(app, seq, Object.assign({}, cmd, { none: true }));     // такого ещё нет — ищем новое
    devShow(app, seq, { step: 'ask', ask: { kind: 'bt', word: w, devs: list,
      items: list.map(x => ({ id: x.mac, icon: BT_ICON[x.kind] || 'other', label: x.name, sub: btSub(x), names: Object.keys(names).filter(k => names[k].mac === x.mac), cur: x.connected })) } });
  }
  const BT_ICON = { headphones: 'head', speaker: 'speaker', pad: 'pad', phone: 'phone', kbd: 'kbd', mouse: 'mouse', tv: 'tv' };
  const btSub = x => [T({ headphones: 'Наушники', speaker: 'Колонка', pad: 'Геймпад', phone: 'Телефон', kbd: 'Клавиатура', mouse: 'Мышь', computer: 'Компьютер', tv: 'Телевизор' }[x.kind] || 'Устройство'),
    x.battery != null ? T('заряд {n} %', { n: x.battery }) : ''].filter(Boolean).join(' · ');
  function btGo(app, dev, word) {
    if (word) app.setState(s => ({ btNames: Object.assign({}, s.btNames, { [low(word)]: { mac: dev.mac, name: dev.name } }) }));
    shut(app);
    if (dev.connected) return app.notify(T('Уже подключено: {x}', { x: dev.name }));
    app.openBt();
    setTimeout(() => app.btConnect(dev), 50);     // окно Bluetooth ведёт подключение: код сопряжения, ошибки, уведомление
  }

  // ---------- поиск: новое устройство Bluetooth, сеть Wi-Fi ----------
  async function scanBt(app, seq, cmd) {
    devShow(app, seq, { step: 'scan', scan: { kind: 'bt', none: !!cmd.none, items: [] } });
    S.call('btVisible', { on: true });
    let first = true;
    while (devLive(app, seq)) {
      const r = await S.call('btList', { scan: !first });
      first = false;
      if (!devLive(app, seq)) break;
      if (r && r.ok && r.powered === false) { devDone(app, T('Bluetooth выключен — включите его в окне Bluetooth')); app.openBt(); break; }
      const near = (r && r.ok ? r.devices : []).filter(x => !x.paired);
      devShow(app, seq, { scan: sc => { const old = sc.items || [], have = new Set(old.map(x => x.id));
        return Object.assign({}, sc, { items: old.concat(near.filter(x => !have.has(x.mac)).map(x => ({ id: x.mac, icon: BT_ICON[x.kind] || 'other', label: x.name, sub: btSub(x), dev: x }))) }); } });
    }
    S.call('btVisible', { on: false });
  }
  async function scanWifi(app, seq) {
    devShow(app, seq, { step: 'scan', scan: { kind: 'wifi', items: [] } });
    let first = true;
    while (devLive(app, seq)) {
      const r = await S.call('wifiList', first ? {} : { rescan: true });
      first = false;
      if (!devLive(app, seq)) break;
      if (r && r.ok && r.radio === false) { devDone(app, T('Wi-Fi выключен — включите его в окне Wi-Fi')); app.openWifi(); break; }
      if (r && !r.ok) { devDone(app, T('Wi-Fi: {x}', { x: r.error || '?' })); break; }
      const nets = (r.networks || []).filter(n => n.ssid);
      devShow(app, seq, { scan: sc => { const old = sc.items || [], have = new Set(old.map(x => x.id));
        return Object.assign({}, sc, { items: old.map(x => Object.assign({}, x, nets.find(n => n.ssid === x.id) ? { net: nets.find(n => n.ssid === x.id) } : {}))
          .concat(nets.filter(n => !have.has(n.ssid)).map(n => ({ id: n.ssid, net: n }))) }); } });
      await new Promise(res => setTimeout(res, 2500));
    }
  }
  function scanPick(app, it) {
    const sc = app.state.vc.scan;
    shut(app);
    if (sc.kind === 'wifi') {
      const n = it.net;
      if (n.in_use) return app.notify(T('Уже подключено к «{x}»', { x: n.ssid }));
      app.openWifi();
      return setTimeout(() => app.wifiPick(n), 50);       // открытая или сохранённая — сразу, иначе шаг пароля окна Wi-Fi
    }
    app.openBt();
    setTimeout(() => app.btConnect(it.dev), 50);
  }
  function askPick(app, it) {
    const a = app.state.vc.ask;
    if (a.kind === 'screen') {      // какой из экранов — телевизор или монитор: запоминается и команда повторяется
      const seq = app.vcDev;
      return app.setDevPower(a.device, { output: it.id }, () => { if (devLive(app, seq)) power(app, seq, { devices: [a.device], on: a.on }); });
    }
    if (a.kind === 'bt') return btGo(app, a.devs.find(x => x.mac === it.id), a.word);
    outApply(app, a.rows.find(x => x.id === it.id), a.what, a.word);
  }

  // ---------- экраны выбора и поиска ----------
  const DEV_ICO = {
    tv: 'M3 5h18v12H3zM8 21h8M12 17v4', hdmi: 'M3 5h18v12H3zM8 21h8M12 17v4', dp: 'M3 5h18v12H3zM8 21h8M12 17v4',
    head: 'M4 15v-3a8 8 0 0 1 16 0v3M4 15a2 2 0 0 1 2-2h1v7H6a2 2 0 0 1-2-2zM20 15a2 2 0 0 0-2-2h-1v7h1a2 2 0 0 0 2-2z',
    bt: 'M4 15v-3a8 8 0 0 1 16 0v3M4 15a2 2 0 0 1 2-2h1v7H6a2 2 0 0 1-2-2zM20 15a2 2 0 0 0-2-2h-1v7h1a2 2 0 0 0 2-2z',
    speaker: 'M7 3h10a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM12 11a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 7h.01',
    spdif: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z', analog: 'M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0zM12 16v5',
    usb: 'M12 3v14M8 7l4-4 4 4M7 13h10M12 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4z',
    phone: 'M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM11 18h2',
    pad: 'M6 8h12a4 4 0 0 1 4 4v1a4 4 0 0 1-7 2.6L14 14h-4l-1 1.6A4 4 0 0 1 2 13v-1a4 4 0 0 1 4-4zM7 11v3M5.5 12.5h3M16 12h.01M18 13h.01',
    kbd: 'M3 6h18v12H3zM7 10h.01M11 10h.01M15 10h.01M7 14h10', mouse: 'M7 9a5 5 0 0 1 10 0v6a5 5 0 0 1-10 0zM12 4v5',
    av: 'M3 5h18v12H3zM8 21h8M12 17v4', home: 'M3 11l9-7 9 7M5 10v10h14V10', network: 'M12 19.5h.01M9.2 16.6a4 4 0 0 1 5.6 0M6.3 13.7a8 8 0 0 1 11.4 0',
    input: 'M9 2h6a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM12 7h.01M10 14h4', system: 'M4 7h16M4 17h16M9 4v6M15 14v6',
    storage: 'M4 5h16v6H4zM4 13h16v6H4zM8 8h.01M8 16h.01', status: 'M3 12h4l3-7 4 14 3-7h4', tiles: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
    film: 'M4 5h16v14H4zM8 5v14M16 5v14M4 9h4M4 15h4M16 9h4M16 15h4',
    music: 'M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z', photo: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15.5 9h.01',
    say: 'M4 5h16v11H9l-5 4z', mic: 'M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3',
    other: 'M7 7l10 10-5 4V3l5 4L7 17', lock: 'M7 11V8a5 5 0 0 1 10 0v3M5 11h14v10H5z',
    w1: 'M12 19.5h.01M9.2 16.6a4 4 0 0 1 5.6 0', w2: 'M12 19.5h.01M9.2 16.6a4 4 0 0 1 5.6 0M6.3 13.7a8 8 0 0 1 11.4 0',
    w3: 'M12 19.5h.01M9.2 16.6a4 4 0 0 1 5.6 0M6.3 13.7a8 8 0 0 1 11.4 0M3.4 10.8a12 12 0 0 1 17.2 0'
  };
  const devRow = (it, i, onPick, right, radio) => html`<div key=${it.id} data-nav-row style="display: flex"><button class="wrow" role=${radio ? 'radio' : null} aria-checked=${radio ? (it.cur ? 'true' : 'false') : null}
      data-autofocus=${i === 0 ? 'true' : null} onClick=${onPick} style=${'padding: ' + (it.low ? '6px 18px; min-height: 60px' : '10px 18px; min-height: 72px')}>
    <span style="display: flex; align-items: center; gap: 16px; min-width: 0">
      <span style="display: flex; flex: none; color: #C9D4DF">${ico(DEV_ICO[it.icon] || DEV_ICO.other, 28)}</span>
      <span style="display: flex; flex-direction: column; gap: 3px; min-width: 0; text-align: left">
        <b style="font: 700 18px Manrope, sans-serif; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${it.label}</b>
        ${it.sub ? html`<small style=${'font-size: 14px; color: ' + GREY}>${it.sub}</small>` : null}</span></span>
    <span style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end">${right}
      ${(it.names || []).map(n => html`<span class="vchip">«${n}»</span>`)}</span></button></div>`;
  const devScreen = (vc, title, why, list, foot, hint) => wrap(html`
      <div class="vhead"><span class="vphrase">${vc.phrase ? '«' + vc.phrase + '»' : ''}</span></div>
      <div class="rbody" style="padding-top: 4px; gap: 12px; align-items: center; padding-bottom: 24px">
        <div style="flex: none; display: flex; flex-direction: column; align-items: center; gap: 6px; margin: auto 0 6px; text-align: center; max-width: 900px">
          <span role="status" style="font: 800 30px Manrope, sans-serif">${title}</span>
          <span style="font-size: 17px; line-height: 1.45; color: #C9D4DF">${why}</span></div>
        <div style="flex: none; display: flex; flex-direction: column; gap: 8px; width: 100%; max-width: 940px">${list}</div>
        ${foot ? html`<span style=${'flex: none; font-size: 14px; text-align: center; color: ' + GREY + '; margin-top: 4px'}>${foot}</span>` : null}
        <span style="flex: none; margin-bottom: auto"></span>
      </div>`, hints(['↑ ↓', T('выбор')], ['OK', hint]));

  function renderAsk(app, vc) {
    const a = vc.ask || { items: [] };
    const title = a.kind === 'screen' ? T('Какой выход: {x}?', { x: T(DEV_NAME[a.device]) })
      : { audio: T('Куда вывести звук?'), picture: T('Куда вывести изображение?'), bt: T('Что подключить по Bluetooth?') }[a.kind];
    const why = a.kind === 'screen' ? T('Подключено несколько экранов. Выберите — запомню.') : a.kind === 'bt' ? (a.word ? T('Под «{w}» подходят несколько устройств. Выберите — в следующий раз подключу сразу.', { w: a.word }) : T('Выберите устройство.'))
      : a.word ? T('Я ещё не знаю, что такое «{w}». Выберите — запомню это название.', { w: a.word }) : T('Выберите выход.');
    const cur = it => (it.cur ? html`<span style=${'font-size: 14px; color: ' + GREEN}>${a.kind === 'bt' ? T('подключено') : T('сейчас здесь')}</span>` : null);
    return devScreen(vc, title, why, a.items.map((it, i) => devRow(it, i, () => askPick(app, it), cur(it), true)),
      a.kind === 'screen' ? T('Изменить выбор: Настройки → Изображение и звук.') : a.kind === 'bt' ? T('Список — устройства, которые уже подключались: Настройки → Подключения → Bluetooth.') : T('Запомненные названия можно удалить: Настройки → Пульт и ввод → Устройства.'),
      a.kind === 'bt' ? T('подключить') : a.kind === 'screen' ? T('выбрать') : T('вывести сюда'));
  }
  function renderScan(app, vc) {
    const sc = vc.scan || { items: [] }, wifi = sc.kind === 'wifi';
    const title = wifi ? T('Подключение к Wi-Fi') : T('Новое устройство Bluetooth');
    const why = wifi ? T('Ищу сети рядом. Выберите свою — пароль спрошу на следующем шаге.')
      : (sc.none ? T('Такого устройства ещё нет в списке. ') : '') + T('Ищу устройства. Включите на устройстве режим сопряжения — обычно это долгое нажатие кнопки питания или Bluetooth.');
    const rows = sc.items.map((it, i) => {
      if (!wifi) return devRow(it, i, () => scanPick(app, it), html``);
      const n = it.net, bars = n.signal >= 67 ? 3 : n.signal >= 34 ? 2 : 1, lock = n.kind !== 'open' && !n.saved;
      return devRow({ id: it.id, icon: 'w' + bars, label: n.ssid, sub: [n.in_use ? T('подключено') : n.saved ? T('сохранена') : n.kind === 'open' ? T('Открытая') : T('Защищённая'), n.band ? Number(n.band).toLocaleString(LOC()) + ' ' + T('ГГц') : ''].filter(Boolean).join(' · ') },
        i, () => scanPick(app, it), lock ? html`<span style=${'display: flex; color: ' + GREY}>${ico(DEV_ICO.lock, 20)}</span>` : html``);
    });
    rows.push(html`<div key="spin" style=${'display: flex; align-items: center; justify-content: center; gap: 12px; min-height: 52px; font-size: 16px; color: ' + GREY}>
      ${spinner}${sc.items.length ? (wifi ? T('Ищу ещё сети…') : T('Ищу ещё устройства…')) : (wifi ? T('Ищу сети…') : T('Ищу устройства…'))}</div>`);
    return devScreen(vc, title, why, rows, null, wifi ? T('подключиться') : T('подключить'));
  }

  // ---------- погода ----------
  const LOC = () => ({ ru: 'ru-RU', de: 'de-DE' }[window.SlimhubI18n.lang] || 'en-US');
  const cap1 = x => x.charAt(0).toUpperCase() + x.slice(1);
  const wdName = (date, short) => cap1(new Date(date + 'T12:00:00').toLocaleDateString(LOC(), { weekday: short ? 'short' : 'long' }));
  const dayLabel = (days, i) => (i === 0 ? T('Сегодня') : i === 1 ? T('Завтра') : wdName(days[i].date));
  const deg = t => (t > 0 ? '+' : '') + t + '°';
  async function weather(app, seq, cmd) {
    const r = await S.call('weatherForecast', { city: (app.state.city || '').trim(), units: app.state.units });
    if (!devLive(app, seq)) return;
    if (!r || !r.ok) return devDone(app, T('Погода: {x}', { x: (r && r.error) || T('нет ответа') }));
    devShow(app, seq, { step: 'weather', wx: Object.assign({}, r, wxAnswer(cmd, r)) });
  }
  // Какие дни спросили и ответ в две строки: суть, затем подробность или совет по теме вопроса
  function wxAnswer(cmd, f) {
    const days = f.days || [], n = f.now || {}, city = f.city;
    let idx = cmd.day === 'tomorrow' ? [1] : cmd.day === 'after' ? [2] : cmd.day === 'weekend' ? days.map((d, i) => i).filter(i => [0, 6].includes(new Date(days[i].date + 'T12:00:00').getDay())).slice(0, 2)
      : cmd.day === 'week' ? days.map((d, i) => i) : /^wd\d$/.test(cmd.day || '') ? days.map((d, i) => i).filter(i => (new Date(days[i].date + 'T12:00:00').getDay() + 6) % 7 === +cmd.day.slice(2)).slice(0, 1) : [0];
    idx = idx.filter(i => days[i]);
    if (!idx.length) idx = [0];
    const pick = idx.map(i => days[i]), p = Math.max(...pick.map(d => d.p)), lo = Math.min(...pick.map(d => d.lo)), hi = Math.max(...pick.map(d => d.hi));
    const snowy = pick.some(d => d.icon === 'snow');
    const precip = () => (p >= 60 ? (snowy ? T('Снег почти наверняка ({p} %).', { p }) : T('Дождь почти наверняка ({p} %) — возьмите зонт.', { p }))
      : p >= 30 ? (snowy ? T('Возможен снег ({p} %).', { p }) : T('Возможен дождь ({p} %) — зонт на всякий случай.', { p })) : T('Осадков не ожидается.'));
    const tip = cmd.topic === 'rain' || cmd.topic === 'snow' || !cmd.topic ? precip()
      : cmd.topic === 'cold' ? (hi <= 0 ? T('Морозно — одевайтесь теплее.') : hi <= 8 ? T('Прохладно — понадобится куртка.') : T('Не холодно.'))
      : hi >= 25 ? T('Жарко.') : hi >= 15 ? T('Тепло.') : T('Прохладно.');
    let first;
    if (idx.length === 1 && idx[0] === 0 && cmd.day === 'today') first = T('Сейчас в городе {c} {t}, {x}. Днём до {hi}.', { c: city, t: deg(n.t), x: low(n.text), hi: deg(days[0] ? days[0].hi : n.t) });
    else if (idx.length === 1) first = T('{d} в городе {c}: {x}, от {lo} до {hi}.', { d: dayLabel(days, idx[0]), c: city, x: low(pick[0].text), lo: deg(lo), hi: deg(hi) });
    else if (cmd.day === 'week') first = T('На неделе в городе {c} от {lo} до {hi}.', { c: city, lo: deg(lo), hi: deg(hi) });
    else first = T('На выходных в городе {c} от {lo} до {hi}.', { c: city, lo: deg(lo), hi: deg(hi) });
    return { answer: [first, tip], focus: idx };
  }
  function renderWeather(app, vc) {
    const w = vc.wx || {}, n = w.now || {}, days = w.days || [];
    const lo = Math.min(...days.map(d => d.lo)), hi = Math.max(...days.map(d => d.hi)), span = Math.max(1, hi - lo);
    const RAIN = '#7DB0FF', I2 = (window.SlimhubIcons && window.SlimhubIcons.weather) || {};
    const wx = (name, px, color) => html`<svg width=${px} height=${px} viewBox="0 0 24 24" fill="none" stroke=${color || 'currentColor'} stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${(I2[name] || I2.cloud || (() => null))()}</svg>`;
    const upd = n.time ? T('обновлено в {x}', { x: n.time.slice(11, 16) }) : '';
    return wrap(html`
      <div class="vhead"><span class="vphrase">${'«' + vc.phrase + '»'}</span><span style=${'font-size: 16px; color: ' + GREY}>${[w.city, upd].filter(Boolean).join(' · ')}</span></div>
      <div class="rbody" style="padding-top: 2px; gap: 18px">
        <span role="status" style="display: flex; flex-direction: column; gap: 4px">${(w.answer || []).map((l, i) => html`<span style=${i ? 'font: 600 21px/1.35 Manrope, sans-serif; color: #C9D4DF' : 'font: 700 28px/1.3 Manrope, sans-serif'}>${l}</span>`)}</span>
        <div style="display: flex; gap: 18px; min-height: 0">
          <div class="rpanel" style="flex: none; width: 340px; gap: 10px; justify-content: center">
            <span style=${'font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: ' + GREY}>${T('Сейчас')}</span>
            <div style="display: flex; align-items: center; gap: 16px">${wx(n.icon, 72, '#E6EDF3')}<span style="font: 800 72px/1 Manrope, sans-serif">${deg(n.t)}</span></div>
            <span style="font-size: 18px">${n.text}</span>
            <div style="display: grid; grid-template-columns: auto 1fr; gap: 6px 16px; font-size: 15px; margin-top: 4px">
              <span style=${'color: ' + GREY}>${T('Ощущается')}</span><span>${deg(n.feels)}</span>
              <span style=${'color: ' + GREY}>${T('Ветер')}</span><span>${T('{x} м/с', { x: n.wind })}</span>
              <span style=${'color: ' + GREY}>${T('Влажность')}</span><span>${n.hum} %</span></div></div>
          <div style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 14px">
            <div class="rpanel" style="flex-direction: row; gap: 0; padding: 14px 10px">
              ${(w.hours || []).map(h => html`<div style="flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 6px; font-size: 15px">
                <span style=${'color: ' + GREY}>${h.h}</span>${wx(h.icon, 26)}<b style="font: 700 17px Manrope, sans-serif">${deg(h.t)}</b>
                <span style=${'font-size: 13px; color: ' + (h.p >= 30 ? RAIN : 'transparent')}>${h.p} %</span></div>`)}</div>
            <div class="rpanel" style="gap: 2px; padding: 8px 18px">
              ${days.map((d, i) => { const f = (w.focus || []).includes(i); return html`<div style=${'display: grid; grid-template-columns: 150px 36px 64px 54px minmax(0, 1fr) 54px; align-items: center; gap: 12px; height: 42px; padding: 0 10px; margin: 0 -10px; border-radius: 10px' + (f ? '; background: rgba(255,255,255,.08)' : '')}>
                <span style=${'font-weight: ' + (f ? 700 : 500)}>${dayLabel(days, i)}</span>${wx(d.icon, 24)}
                <span style=${'font-size: 14px; color: ' + (d.p >= 30 ? RAIN : GREY)}>${d.p >= 10 ? d.p + ' %' : ''}</span>
                <span style=${'text-align: right; color: ' + GREY}>${deg(d.lo)}</span>
                <span style="position: relative; height: 6px; border-radius: 3px; background: rgba(255,255,255,.1)"><i style=${'position: absolute; top: 0; bottom: 0; border-radius: 3px; background: linear-gradient(90deg, #7DB0FF, #FFE600); left: ' + ((d.lo - lo) / span * 100) + '%; right: ' + ((hi - d.hi) / span * 100) + '%'}></i></span>
                <span style="font-weight: 600">${deg(d.hi)}</span></div>`; })}</div>
          </div>
        </div>
      </div>`, hints());
  }

  function render(app, ui) {
    const vc = app.state.vc;
    if (!vc) return null;
    app.vcUi = ui || app.vcUi;
    if (app.state.vcLogin) return html`<div data-modal="vcOpen">${renderLogin(app)}</div>`;
    if (vc.step === 'listen') return overlay(app, GREEN, T('Слушаю…'));
    if (vc.step === 'recog') return overlay(app, BLUE, vc.slow ? T('Распознаю… Модель загружается') : T('Распознаю…'));
    if (vc.step === 'vpn') return overlay(app, BLUE, !vc.vpn.on ? T('Выключаю VPN…') : vc.vpn.name ? T('Подключаю VPN: {x}…', { x: vc.vpn.name }) : T('Включаю VPN…'));
    if (['search', 'results', 'opening'].includes(vc.step)) return renderResults(app, vc);
    if (vc.step === 'names') return window.SlimhubNames.render(app, namesUi, vc);
    if (vc.step === 'ask') return renderAsk(app, vc);
    if (vc.step === 'scan') return renderScan(app, vc);
    if (vc.step === 'weather') return renderWeather(app, vc);
    if (vc.step === 'doing') return overlay(app, BLUE, vc.text);
    if (vc.step === 'suggest') return renderSuggest(app, vc);
    if (vc.step === 'unknown') return renderUnknown(app, vc);
    if (vc.step === 'help') return renderHelp(app, vc);
    if (vc.step === 'powerfail') return renderPowerFail(app, vc);
    if (vc.step === 'check') return renderCheck(app, vc);
    if (vc.step === 'setup') return renderSetup(app, vc);
    return renderError(app, vc);
  }

  // ---------- Настройки → Пульт и ввод → «Голосовое управление и поиск» ----------
  // строка «Проверка микрофона» в блоке проверок
  function checkRow(app) {
    const s = app.state, st = s.vcStatus;
    if (!(s.stats && s.stats.voice) || !s.voice) return null;
    return html`<button class="btn" data-nav onClick=${() => check(app)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px"><span>${T('Проверка микрофона')}</span><span style="color: #8B98A7">${(st && st.device) || ''} ›</span></button>`;
  }
  const LANGS = { ru: 'русский', de: 'немецкий', en: 'английский' };
  function modelRow(app, m, r) {
    const busy = r && r.id === m.id, langs = m.langs.map(x => T(LANGS[x])).join(', ');
    const state = busy ? T(STEPS[r.step] || r.step) + (r.pct != null ? ' · ' + r.pct + ' %' : '')
      : m.active ? T('выбрана') : m.installed ? T('скачана') : T('скачать {n} МБ', { n: m.size });
    return html`<div key=${m.id} data-nav-row style="display: flex; gap: 8px">
      <button class="btn" data-nav data-model=${m.id} role="radio" aria-checked=${m.active ? 'true' : 'false'} aria-disabled=${r ? 'true' : 'false'} onClick=${() => pickModel(app, m)} style="flex: 1; min-width: 0; display: flex; justify-content: space-between; align-items: center; gap: 12px; text-align: left">
        <span style="min-width: 0"><span style="display: block; font-weight: 600">${m.name}</span><span style="display: block; font-size: 13px; color: #8B98A7">${langs} · ${m.license}</span></span>
        <span style=${'flex: none; font-size: 13px; color: ' + (m.active && !busy ? GREEN : GREY)}>${m.active && !busy ? '● ' : ''}${state}</span>
      </button>
      ${m.installed && !m.active && !r ? html`<button class="btn" data-nav aria-label=${T('Удалить') + ': ' + m.name} onClick=${() => removeModel(app, m)}>${T('Удалить')}</button>` : null}
    </div>`;
  }
  const NOT_INSTALLED = 'Не установлен. Запустите на сервере установку: sudo ./install.sh';
  function settings(app, { toggleRow, flip }) {
    const s = app.state, h = s.stats && s.stats.voice, st = s.vcStatus, errs = (h && h.errors) || {}, r = h && ((st && st.running) || h.running);
    if (!h) return html`<section class="grp"><span class="gh">${T('Голосовое управление и поиск')}</span><span style="font-size: 13px; color: #8B98A7">${T(NOT_INSTALLED)}</span></section>`;
    const parts = (st && st.components) || {}, models = (st && st.models) || [], bad = st && st.modelError;
    const val = r ? running(r) : errs.stt ? T('Не обновлено: {x}', { x: T(PARTS.stt) }) : h.ready ? T('Готов') : h.noModel ? T('Модель не выбрана') : T('Не установлен');
    const color = r ? GREY : errs.stt || !h.ready ? YELLOW : GREEN;
    const badModel = bad && models.find(m => m.id === bad.id);
    return html`<section class="grp"><span class="gh">${T('Голосовое управление и поиск')}</span>
      ${toggleRow(T('Поиск голосом'), T('Кнопка микрофона на пульте. Речь распознаётся на сервере и никуда не отправляется.'), s.voice, flip('voice', T('Голосовой поиск выключен'), T('Голосовой поиск включён')))}
      <span role="status" style=${'font-size: 13px; color: ' + color}>● ${val}${parts.stt ? ' · sherpa-onnx ' + parts.stt.version : ''}</span>
    </section>
    <section class="grp"><span class="gh">${T('Модель распознавания')}</span>
      <div role="radiogroup" aria-label=${T('Модель распознавания')} style="display: flex; flex-direction: column; gap: 8px">${models.map(m => modelRow(app, m, r))}</div>
      ${badModel && !r ? html`<span role="status" style=${'font-size: 13px; line-height: 1.5; color: ' + YELLOW}>${T('Не установлено: {x}', { x: badModel.name })}. ${T(SETUP_ERR[bad.code] || SETUP_ERR.install)}</span>` : null}
      <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Модель одного языка быстрее, но чужие слова и названия фильмов искажает.')}</span>
    </section>`;
  }
  // Настройки → Система → «Обновление системы»: пока здесь YouTube, позже — и сам лаунчер
  function systemUpdate(app, { toggleRow, flip }) {
    const s = app.state, h = s.stats && s.stats.voice, st = s.vcStatus, r = h && ((st && st.running) || h.running);
    const head = html`<span class="gh">${T('Обновление системы')}</span>`;
    if (!h) return html`<section class="grp">${head}<span style="font-size: 13px; color: #8B98A7">${T(NOT_INSTALLED)}</span></section>`;
    const yt = st && st.components && st.components.youtube, err = (h.errors || {}).youtube;
    const val = r && r.name === 'youtube' ? running(r) : err ? T('Не обновлено: {x}', { x: 'YouTube' }) : yt ? yt.version : '…';
    return html`<section class="grp">${head}
      ${toggleRow(T('Обновлять YouTube автоматически'), T('Новые версии ставятся ночью и проверяются.'), s.youtubeUpdate, flip('youtubeUpdate', T('Автообновление YouTube выключено'), T('Автообновление YouTube включено')))}
      <button class="btn" data-nav disabled=${!!r} onClick=${() => update(app)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
        <span style="white-space: nowrap">${T('Проверить обновления')}</span><span style=${'min-width: 0; text-align: right; overflow-wrap: anywhere; color: ' + (err ? YELLOW : GREY)}>${val} ›</span></button>
    </section>`;
  }
  const load = app => call('status').then(r => { if (r.ok) app.setState({ vcStatus: r }); });
  // Предупреждение для «Требует внимания»: нет сети — не повод, ночью попробует ещё раз
  function attention(app) {
    const h = app.state.stats && app.state.stats.voice;
    if (!h || h.running) return null;
    // Неудачный выбор другой модели виден в списке моделей; здесь — только когда голосовой поиск без неё не работает
    const bad = Object.keys(h.errors).filter(n => h.errors[n] !== 'network' && (n === 'youtube' || (app.state.voice && !(n === 'model' && h.ready))));
    if (!bad.length) return null;
    const e = h.errors[bad[0]], yt = bad[0] === 'youtube';
    return { title: yt ? T('YouTube не обновлён') : T('Голосовой поиск не обновлён: {x}', { x: bad.map(n => T(PARTS[n] || n)).join(', ') }),
      sub: T(SETUP_ERR[e] || SETUP_ERR.install) + (h.ready || yt ? ' ' + T('Работает прежняя версия.') : ''), btn: T('Открыть'), act: yt ? 'ytupdate' : 'voice' };
  }

  // то, чем пользуются экраны устройств (app/names.js)
  const namesUi = { devShow, devSeq, devLive, devScreen, devRow, center, btn, hints, warn, shut, close, dictate, power };

  window.SlimhubVoice = { systemUpdate, micButton, checkRow, event, level, images, played, back, close, press, menu, sync, render, settings, load, attention, step, tube, powerText, HELP };
})();
