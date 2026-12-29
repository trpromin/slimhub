/* Slimhub — USB-диск и окно «Файлы»: просмотр, копирование на сервер, порядок в «Загрузках» и медиатеке.
 * Команда лаунчера files (slimhub/files.py): диск подключает и файлы копирует помощник slimhub-files; в демо отвечает
 * bridge.js. Список дисков и ход копирования приходят со статистикой (stats.files).
 * app — компонент лаунчера; окно — app.state.fl (открыто — flOpen), вопросы поверх него — flAsk,
 * «Обнаружен USB-диск» — usbAsk.
 */
(function () {
  'use strict';
  const { html } = window.htmPreact;
  const S = window.Slimhub;
  const { T } = window.SlimhubI18n;

  const GREEN = '#4ADE80', YELLOW = '#FFE600', GREY = '#8B98A7';
  const LOCALES = { en: 'en-US', ru: 'ru-RU', de: 'de-DE' };
  const HOLD = 650, PAGE = 120;
  const call = (action, data) => S.call('files', { action, data: data || {} });
  const locale = () => LOCALES[window.SlimhubI18n.lang] || 'ru-RU';
  const num = (v, d) => v.toLocaleString(locale(), { maximumFractionDigits: d });
  const size = n => (n >= 1e12 ? num(n / 1e12, 1) + ' ' + T('ТБ') : n >= 1e9 ? num(n / 1e9, 1) + ' ' + T('ГБ')
    : n >= 1e6 ? num(n / 1e6, 0) + ' ' + T('МБ') : num(Math.ceil(n / 1e3), 0) + ' ' + T('КБ'));

  // ---------- диски и места ----------
  const hint = app => (app.state.stats && app.state.stats.files) || {};
  const disks = app => hint(app).disks || [];
  const isExtra = place => /^raid\d+$/.test(place);        // дополнительный массив /srv/raidN
  const extras = app => (((app.state.stats || {}).raid || {}).extras || []).filter(x => !x.offline).map(x => x.name);
  const isUsb = place => place !== 'downloads' && place !== 'media' && !isExtra(place);
  const placeName = (app, place) => (place === 'downloads' ? T('Загрузки') : place === 'media' ? T('Медиатека') : isExtra(place) ? T('Массив {x}', { x: place })
    : (disks(app).find(d => d.id === place) || {}).name || 'USB');
  // Папки медиатеки созданы Runtipi с английскими именами: показываем названия, как в «Сетевых папках»
  const label = (place, depth, name) => (place === 'media' && depth === 0
    && ({ movies: T('Фильмы'), tv: T('Сериалы'), music: T('Музыка'), images: T('Фотографии'), books: T('Книги'), podcasts: T('Подкасты') })[name]) || name;
  const where = (app, place, path) => [placeName(app, place)].concat(path.map((p, i) => label(place, i, p))).join(' › ');

  // ---------- состояние ----------
  const root = name => document.querySelector('[data-modal="' + name + '"]');
  const over = fl => !!(fl && (fl.menu || fl.ask || fl.pick || (fl.job && fl.jobShown)));
  const set = (app, patch, focus) => app.setState(s => {
    if (!s.fl) return null;
    const fl = Object.assign({}, s.fl, patch);
    return { fl, flAsk: over(fl) };
  }, () => { if (focus !== undefined) refocus(app, focus); });
  // Фокус: на файл name, в окне вопроса — на кнопку с data-autofocus, иначе на первый файл
  function refocus(app, name) {
    setTimeout(() => {
      const ask = app.state.flAsk, el = root(ask ? 'flAsk' : 'flOpen');
      if (!el || !app.state.flOpen) return;
      const file = !ask && name && [...el.querySelectorAll('[data-file]')].find(e => e.dataset.file === name);
      const to = file || el.querySelector('[data-autofocus]:not([disabled])') || el.querySelector('[data-file]') || el.querySelector('button:not([disabled])');
      if (to) { to.focus({ preventScroll: true }); to.scrollIntoView({ block: 'nearest' }); }
    }, 40);
  }
  const fresh = (place, path) => ({ place, path: path || [], items: null, ro: true, error: '', cur: null, info: {}, limit: PAGE, sel: null, menu: null, view: null, ask: null, pick: null });

  function open(app, place) {
    const to = place || (disks(app)[0] || {}).id || 'downloads';
    app.setState({ usbAsk: null, flOpen: true, flAsk: false, fl: Object.assign(fresh(to), { job: null, jobShown: false }) }, () => {
      go(app, to, []);
      call('job').then(r => { if (r.ok && r.job && r.job.state === 'running' && r.job.kind !== 'resolve') { set(app, { job: r.job }); poll(app); } });
    });
  }
  // Открыть папку; диск при первом входе подключается (только для чтения)
  function go(app, place, path, focus) {
    const seq = app.flSeq = (app.flSeq || 0) + 1;
    clearTimeout(app.flInfo);
    set(app, fresh(place, path));
    const list = () => call('list', { place, path });
    const mount = () => call('open', { id: place }).then(r => (r.ok ? list() : r));
    (isUsb(place) ? (path.length ? list().then(r => (r.code === 'disk_gone' ? mount() : r)) : mount()) : list()).then(r => {
      if (app.flSeq !== seq || !app.state.flOpen) return;
      if (!r.ok) return set(app, { items: [], error: r.error }, null);
      const at = focus ? r.items.findIndex(i => i.name === focus) : 0;
      set(app, { items: r.items, ro: r.ro, free: r.free, total: r.total, limit: Math.max(PAGE, at + PAGE) }, focus || null);
      const first = r.items[Math.max(0, at)];
      if (first) look(app, first.name);
    });
  }
  const refresh = app => { if (app.state.fl) reload(app, app.state.fl.cur); };       // окно «Совпадающие файлы» закрылось
  const reload = (app, focus) => go(app, app.state.fl.place, app.state.fl.path, focus);
  function stop(app) {
    clearInterval(app.flPoll); clearTimeout(app.flHold); clearTimeout(app.flInfo);
    app.flSeq = (app.flSeq || 0) + 1;
    app.flPlay = null;
    if (app.state.flOpen) call('close');        // диск отключится; начатое копирование продолжается
  }
  function close(app) { stop(app); app.setState({ flOpen: false, flAsk: false, fl: null }); }
  function eject(app, id) {
    const name = placeName(app, id);
    call('eject', { id }).then(r => {
      app.notify(r.ok ? T('Диск «{name}» можно вынимать', { name }) : r.error);
      if (r.ok && app.state.flOpen && app.state.fl.place === id) go(app, 'downloads', []);
    });
  }
  const up = app => { const { place, path } = app.state.fl; if (path.length) go(app, place, path.slice(0, -1), path[path.length - 1]); };
  function back(app) {
    const fl = app.state.fl;
    if (app.state.usbAsk) return app.setState({ usbAsk: null });
    if (!fl) return;
    if (fl.view) return set(app, { view: null }, fl.view);
    if (fl.ask || fl.pick) return set(app, { ask: null, pick: null }, fl.cur);
    if (fl.menu) return set(app, { menu: null }, fl.cur);
    if (fl.job && fl.jobShown) return set(app, fl.job.state === 'running' ? { jobShown: false } : { job: null, jobShown: false }, fl.cur);
    if (fl.sel) return set(app, { sel: null }, fl.cur);
    if (fl.path.length) return up(app);
    close(app);
  }

  // ---------- файлы ----------
  const itemOf = (fl, name) => (fl.items || []).find(i => i.name === name);
  function look(app, name) {
    const fl = app.state.fl;
    if (!fl || !fl.items) return;
    const at = fl.items.findIndex(i => i.name === name), item = fl.items[at];
    if (!item) return;
    if (fl.cur !== name || at > fl.limit - 30) set(app, { cur: name, limit: Math.max(fl.limit, at + PAGE) });
    clearTimeout(app.flInfo);
    if (fl.info[name] || (!item.dir && item.kind !== 'photo')) return;
    const seq = app.flSeq;                      // сведения — когда фокус остановился, а не при пролистывании
    app.flInfo = setTimeout(() => call('info', { place: fl.place, path: fl.path.concat(name), photo: !item.dir }).then(r => {
      if (r.ok && app.flSeq === seq && app.state.fl) set(app, { info: Object.assign({}, app.state.fl.info, { [name]: r }) });
    }), 300);
  }
  const toggle = (app, name) => {
    const sel = app.state.fl.sel || [];
    set(app, { sel: sel.includes(name) ? sel.filter(x => x !== name) : sel.concat(name), menu: null }, name);
  };
  function openItem(app, item) {
    const fl = app.state.fl;
    if (fl.sel) return toggle(app, item.name);
    if (item.dir) return go(app, fl.place, fl.path.concat(item.name));
    if (item.kind === 'photo') return set(app, { view: item.name });
    if (item.kind === 'video' || item.kind === 'music') return play(app, item);
    app.notify(item.kind === 'no' ? T('Этот формат фото пока не открывается. Скопировать файл можно.') : T('Этот тип файла на телевизоре не открывается'));
  }
  function play(app, item) {
    const fl = app.state.fl;
    app.flPlay = { seq: app.flSeq, name: item.name, kind: item.kind };
    call('play', { place: fl.place, path: fl.path.concat(item.name) }).then(r => { if (!r.ok) app.notify(r.error); });
  }
  // Плеер закрылся. После песни — следующая из этой папки, после видео — обратно к списку.
  function played(app, d) {
    const p = app.flPlay, fl = app.state.fl;
    app.flPlay = null;
    if (d.failed) return app.notify(T('Не удалось воспроизвести «{name}»', { name: d.id }));
    if (!p || !d.ended || p.kind !== 'music' || !fl || p.seq !== app.flSeq) return;
    const same = fl.items.filter(i => i.kind === 'music'), next = same[same.findIndex(i => i.name === p.name) + 1];
    if (next) { set(app, {}, next.name); play(app, next); }
  }
  // Menu: действия с выбранными или с тем, что в фокусе
  function menu(app) {
    const fl = app.state.fl;
    if (!fl || fl.view) return;
    if (fl.menu) return back(app);
    if (app.state.flAsk) return;
    const at = document.activeElement && document.activeElement.dataset.file;
    const names = fl.sel && fl.sel.length ? fl.sel : at ? [at] : [];
    if (names.length) set(app, { menu: { names, at: at || names[0] } }, null);
  }

  // ---------- операции ----------
  function run(app, action, data) {
    const fl = app.state.fl;
    set(app, { menu: null, ask: null, pick: null, sel: null });
    call(action, Object.assign({ place: fl.place, path: fl.path }, data)).then(r => {
      if (!r.ok) { app.notify(r.error); refocus(app, fl.cur); return; }
      app.flMine = r.job;
      set(app, { job: { id: r.job, kind: action, state: 'running', phase: 'scan', done: 0, total: 0 }, jobShown: true }, null);
      poll(app);
    });
  }
  function poll(app) {
    clearInterval(app.flPoll);
    app.flPoll = setInterval(() => call('job').then(r => {
      const fl = app.state.fl, j = r.job;
      if (!fl || !fl.job) return clearInterval(app.flPoll);
      if (!r.ok || !j || j.id !== fl.job.id) return;
      if (j.state === 'running') return set(app, { job: j });
      clearInterval(app.flPoll);
      app.flSeen = j.id;                        // итог показан здесь — уведомление не нужно
      const shown = fl.jobShown && j.state !== 'cancelled';
      if (!shown) app.notify(result(app, j));
      const here = !isUsb(fl.place);            // папка на сервере изменилась
      set(app, shown ? { job: j } : { job: null, jobShown: false });
      if (here) reload(app, fl.cur); else refocus(app, fl.cur);
      if (here && shown) setTimeout(() => refocus(app), 60);
    }), 700);
  }
  function result(app, j) {
    if (j.state === 'error') return j.message || T('Ошибка');
    if (j.state === 'cancelled') return T('Остановлено. Уже скопированное осталось на месте.');
    if (j.conflicts && j.kind !== 'resolve') return T('Скопировано не всё: на сервере уже есть другие файлы с такими именами ({n}). Решите в «Требует внимания».', { n: j.conflicts });
    const head = j.kind === 'delete' ? T('Удалено') : j.kind === 'move' ? T('Перемещено') : T('Скопировано');
    return head + (j.dest ? ': ' + where(app, j.dest.place, j.dest.path) : '') + (j.failed ? '. ' + T('Не удалось: {n}', { n: j.failed }) : '');
  }
  // Действие с именами: null — всё содержимое открытой папки (вместе со скрытыми файлами)
  const toServer = (app, names) => run(app, 'copy', { names });

  // ---------- новости из статистики: диск вставлен или вынут, копирование закончилось ----------
  function stats(app, d) {
    const f = (d && d.files) || {}, list = f.disks || [], ids = list.map(x => x.id), known = app.usbKnown;
    app.usbKnown = ids;
    // Диски, которые уже были при запуске лаунчера, окном не предлагаются: они есть в настройках.
    // Диск «Хранилищ» тоже: он подключён постоянно для Фильмотеки, в «Файлах» открывается только для чтения.
    if (known) list.filter(x => !known.includes(x.id) && !x.storage).forEach(x => {
      if (app.state.flOpen) app.notify(T('Обнаружен USB-диск') + ': ' + x.name); else app.usbNew = x;
    });
    if (app.usbNew && !ids.includes(app.usbNew.id)) app.usbNew = null;
    if (app.state.usbAsk && !ids.includes(app.state.usbAsk.id)) app.setState({ usbAsk: null });
    // Поверх других окон (мастер RAID, ввод пароля…) вопрос не появляется: ждёт, пока их закроют
    const top = app.topModal();
    if (app.usbNew && (!top || top === 'settings' || top === 'ctOpen')) {
      app.wake();
      app.setState({ usbAsk: app.usbNew });
      app.usbNew = null;
    }
    const bad = (f.failed || []).filter(x => !(app.usbBad || []).includes(x.id));
    bad.forEach(x => app.notify(x.name + ': ' + x.error));
    app.usbBad = (f.failed || []).map(x => x.id);
    const fl = app.state.fl;
    if (app.state.flOpen && fl && isUsb(fl.place) && !ids.includes(fl.place) && known && known.includes(fl.place)) {
      app.notify(T('USB-диск отключён'));
      go(app, 'downloads', []);
    }
    // Копирование закончилось, пока окно было закрыто
    const j = f.job;
    if (j && j.state === 'running') app.flRun = j.id;
    else if (j && app.flRun === j.id) {
      app.flRun = null;
      if (app.flSeen !== j.id && !app.state.flOpen && !app.cfRun) app.notify(result(app, j));
    }
  }

  // ---------- пульт: короткое OK открывает, долгое — отмечает; в просмотре фото стрелки листают ----------
  function keys(e) {
    const app = window.__slimhubApp, fl = app && app.state.fl;
    if (!fl || app.topModal() !== 'flOpen') return;
    const eat = () => { e.preventDefault(); e.stopImmediatePropagation(); app.wake(); };
    if (fl.view) {
      if (!['ArrowLeft', 'ArrowRight', 'Enter'].includes(e.key)) return;
      eat();
      if (e.type === 'keydown' && e.key !== 'Enter') turn(app, e.key === 'ArrowRight' ? 1 : -1);
      return;
    }
    const name = e.target.dataset && e.target.dataset.file;
    if (e.key !== 'Enter' || !name) return;
    eat();
    if (e.type === 'keydown') {
      if (e.repeat) return;
      app.flDown = name;
      clearTimeout(app.flHold);
      app.flHold = setTimeout(() => { if (app.flDown === name && app.topModal() === 'flOpen') { app.flDown = null; toggle(app, name); } }, HOLD);
    } else if (app.flDown === name) {
      clearTimeout(app.flHold);
      app.flDown = null;
      const item = itemOf(app.state.fl, name);
      if (item) openItem(app, item);
    }
  }
  function turn(app, dir) {
    const fl = app.state.fl, same = fl.items.filter(i => i.kind === 'photo');
    const next = same[(same.findIndex(i => i.name === fl.view) + dir + same.length) % same.length];
    set(app, { view: next.name, cur: next.name, limit: Math.max(fl.limit, fl.items.indexOf(next) + PAGE) });
    const after = same[(same.indexOf(next) + dir + same.length) % same.length];
    new Image().src = photo(fl, after.name, true);      // следующий снимок готовится заранее
  }
  window.addEventListener('keydown', keys, true);
  window.addEventListener('keyup', keys, true);

  // ---------- вид ----------
  const ICONS = {
    dir: 'M3 6h6l2 2h10v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z', video: 'M4 5h16v14H4zM10 9l5 3-5 3z',
    photo: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01', music: 'M9 18V6l10-2v12M9 18a3 2 0 1 1-6 0 3 2 0 0 1 6 0zM19 16a3 2 0 1 1-6 0 3 2 0 0 1 6 0z',
    other: 'M6 3h9l4 4v14H6zM14 3v5h5', no: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01'
  };
  const icon = (k, px) => html`<svg width=${px} height=${px} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d=${ICONS[k] || ICONS.other}/></svg>`;
  const photo = (fl, name, full) => S.fileUrl(fl.place, fl.path.concat(name), full ? Math.min(3840, Math.ceil(Math.max(1280, window.innerWidth * (window.devicePixelRatio || 1)))) : 480);
  const pic = (src, fit) => html`<img key=${src} src=${src} alt="" loading="lazy" onError=${e => { e.target.style.visibility = 'hidden'; }} style=${'position: absolute; inset: 0; width: 100%; height: 100%; object-fit: ' + fit}/>`;
  const btn = (text, fn, o) => html`<button class="btn" data-autofocus=${o && o.af ? 'true' : null} disabled=${!!(o && o.dis)} onClick=${fn} style="flex: none; height: 52px; padding: 0 24px; font-size: 17px">${text}</button>`;
  const btnRow = inner => html`<div data-nav-row style="display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 12px">${inner}</div>`;
  const grey = text => html`<span style=${'font-size: 15px; line-height: 1.5; color: ' + GREY}>${text}</span>`;
  const plain = text => html`<span style="font-size: 16px; line-height: 1.5; overflow-wrap: anywhere">${text}</span>`;
  const box = (modal, title, body, width) => html`<div data-modal=${modal} style="position: absolute; inset: 0; background: rgba(0,0,0,.65); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${title} style=${'width: ' + (width || 640) + 'px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 26px 28px; display: flex; flex-direction: column; gap: 14px'}>
      <span style="font: 800 24px Manrope, sans-serif; overflow-wrap: anywhere">${title}</span>${body}</div></div>`;

  function renderUsb(app) {
    const d = app.state.usbAsk;
    return box('usbAsk', T('Обнаружен USB-диск'), html`
      ${grey('«' + d.name + '» · ' + (d.used ? T('занято {a} из {b}', { a: size(d.used), b: size(d.total || d.size) }) : size(d.size)))}
      ${btnRow([btn(T('Отмена'), () => app.setState({ usbAsk: null })), btn(T('Просмотреть'), () => open(app, d.id), { af: true })])}`, 560);
  }

  function renderJob(app, fl) {
    const j = fl.job, busy = j.state === 'running', usb = j.disk && disks(app).some(d => d.id === j.disk);
    const pct = j.state === 'done' ? 100 : j.total ? Math.min(99, Math.floor(j.done / j.total * 100)) : 0;
    const title = busy ? (j.kind === 'delete' ? T('Удаляю…') : j.kind === 'move' ? T('Перемещаю…') : T('Копирую…'))
      : j.state === 'error' ? T('Не получилось') : j.kind === 'delete' ? T('Удалено') : j.kind === 'move' ? T('Перемещено') : T('Скопировано');
    return box('flAsk', title, html`
      ${j.dest ? grey('→ ' + where(app, j.dest.place, j.dest.path)) : null}
      ${j.state === 'error' ? html`<span style=${'font-size: 16px; line-height: 1.5; color: ' + YELLOW}>${j.message}</span>` : null}
      ${j.kind !== 'delete' && j.state !== 'error' ? html`<div class="rbar"><i style=${'width: ' + pct + '%'}></i></div>` : null}
      ${busy && j.kind !== 'delete' ? grey(j.phase === 'scan' ? T('Считаю файлы…') : T('{a} из {b} · файлов: {n} из {m}', { a: size(j.done), b: size(j.total), n: j.files, m: j.filesTotal })) : null}
      ${busy && j.kind === 'copy' ? grey(T('Окно можно свернуть: копирование продолжится.')) : null}
      ${!busy && j.skipped ? grey(T('Уже были на месте и пропущены: {n}', { n: j.skipped })) : null}
      ${!busy && j.conflicts ? html`<span style=${'font-size: 16px; line-height: 1.5; color: ' + YELLOW}>${T('На сервере уже есть другие файлы с такими именами: {n}. Они не тронуты — решите, что с ними делать.', { n: j.conflicts })}${usb ? ' ' + T('Диск пока не вынимайте.') : ''}</span>` : null}
      ${!busy && j.failed ? html`<span style=${'font-size: 15px; color: ' + YELLOW}>${T('Не удалось: {n}', { n: j.failed })}</span>` : null}
      ${btnRow(busy ? [btn(T('Остановить'), () => call('cancel')), btn(T('Свернуть'), () => back(app), { af: true })]
        : [j.state === 'done' && j.dest ? btn(T('Открыть папку'), () => { set(app, { job: null, jobShown: false }); go(app, j.dest.place, j.dest.path); }) : null,
          usb && j.state === 'done' && !j.conflicts ? btn(T('Извлечь диск'), () => { set(app, { job: null, jobShown: false }); eject(app, j.disk); }) : null,
          btn(j.conflicts ? T('Решить позже') : T('Готово'), () => back(app), { af: !j.conflicts }),
          !busy && j.conflicts ? btn(T('Решить'), () => { set(app, { job: null, jobShown: false }); window.SlimhubConflicts.open(app); }, { af: true }) : null])}`);
  }

  function renderAsk(app) {
    const fl = app.state.fl, usb = isUsb(fl.place), items = fl.items || [];
    if (fl.ask) {
      const a = fl.ask, name = a.names && a.names[0];
      if (a.type === 'copy') {
        const folder = fl.path[fl.path.length - 1], to = where(app, 'downloads', [placeName(app, fl.place)].concat(fl.path));
        return box('flAsk', folder ? T('Скопировать папку «{name}» на сервер?', { name: folder }) : T('Скопировать весь диск на сервер?'), html`
          ${plain(T('Файлы появятся в папке: {path}', { path: to }))}
          ${grey(T('Структура папок сохранится. На диске всё останется.'))}
          ${btnRow([btn(T('Отмена'), () => back(app)), btn(T('Скопировать'), () => toServer(app, null), { af: true })])}`);
      }
      if (a.type === 'del') return box('flAsk', a.names.length > 1 ? T('Удалить выбранное ({n})?', { n: a.names.length }) : T('Удалить «{name}»?', { name }), html`
        ${plain(T('Восстановить удалённое не получится.'))}
        ${btnRow([btn(T('Отмена'), () => back(app), { af: true }), btn(T('Удалить'), () => run(app, 'delete', { names: a.names }))])}`);
      const value = a.value.trim(), dis = !value || value === name || /[\\/]/.test(value) || value[0] === '.' || items.some(i => i.name === value);
      const save = () => {
        if (dis) return;
        call('rename', { place: fl.place, path: fl.path, name, to: value }).then(r => {
          if (!r.ok) return app.notify(r.error);
          set(app, { ask: null });
          reload(app, r.name);
        });
      };
      return box('flAsk', T('Переименовать'), html`<input class="in" data-autofocus="true" aria-label=${T('Новое имя')} value=${a.value} style="height: 52px; font-size: 18px"
          onInput=${e => set(app, { ask: Object.assign({}, a, { value: e.target.value }) })} onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); save(); } }}/>
        ${btnRow([btn(T('Отмена'), () => back(app)), btn(T('Сохранить'), save, { dis })])}`);
    }
    if (fl.pick) {
      const names = fl.pick.names, same = t => t.place === fl.place && (t.path.join('/') === fl.path.join('/') || (!fl.path.length && names.includes(t.path[0])));
      const list = fl.pick.targets.filter(t => !same(t));
      return box('flAsk', fl.pick.move ? T('Переместить в…') : T('Копировать в…'), html`<div style="display: flex; flex-direction: column; gap: 8px; max-height: 420px; overflow-y: auto; padding: 2px">
        ${list.map((t, i) => html`<button class="btn" data-autofocus=${i ? null : 'true'} onClick=${() => run(app, fl.pick.move ? 'move' : 'copy', { names, dest: t })} style="flex: none; text-align: left">${where(app, t.place, t.path)}</button>`)}</div>
        ${btnRow(btn(T('Отмена'), () => back(app), { af: !list.length }))}`);
    }
    if (fl.menu) {
      const names = fl.menu.names, one = names.length === 1;
      const fixed = usb || fl.ro || names.some(n => (itemOf(fl, n) || {}).lock);
      const pick = move => call('targets').then(r => (r.ok ? set(app, { menu: null, pick: { names, move, targets: r.targets } }, null) : app.notify(r.error)));
      const acts = [
        usb ? [T('Скопировать на сервер'), () => toServer(app, names)] : [T('Копировать в…'), () => pick(false)],
        fixed ? null : [T('Переместить в…'), () => pick(true)],
        fixed || !one ? null : [T('Переименовать'), () => set(app, { menu: null, ask: { type: 'ren', names, value: names[0] } }, null)],
        fixed ? null : [T('Удалить'), () => set(app, { menu: null, ask: { type: 'del', names } }, null)],
        fl.sel ? [T('Снять выбор'), () => set(app, { menu: null, sel: null }, fl.menu.at)] : [T('Выбрать несколько'), () => toggle(app, fl.menu.at)]
      ].filter(Boolean);
      return box('flAsk', one ? label(fl.place, fl.path.length, names[0]) : T('Выбрано: {n}', { n: names.length }), html`
        ${usb ? grey(T('Копируется в папку: {path}', { path: where(app, 'downloads', [placeName(app, fl.place)].concat(fl.path)) })) : null}
        ${acts.map((a, i) => html`<button class="btn" data-autofocus=${i ? null : 'true'} onClick=${a[1]} style="height: 52px; font-size: 17px; text-align: left">${a[0]}</button>`)}`);
    }
    return fl.job ? renderJob(app, fl) : null;
  }

  const foot = (hints, right) => html`<div class="rfoot">${hints.map(h => html`<span><kbd>${h[0]}</kbd>${h[1]}</span>`)}${right ? html`<span style="margin-left: auto">${right}</span>` : null}</div>`;
  const renderView = fl => html`<div class="rwiz" data-modal="flOpen" role="dialog" aria-label=${fl.view} style="background: #000">
    <button data-autofocus="true" aria-label=${fl.view} style="position: relative; flex: 1; min-height: 0; border: none; outline: none; background: #000; padding: 0">${pic(photo(fl, fl.view, true), 'contain')}</button>
    ${foot([['← →', T('листать')], ['Back', T('назад')]], fl.view)}</div>`;

  function renderInfo(app, fl, cur) {
    const many = fl.sel && fl.sel.length, k = cur && cur.kind, inf = (cur && fl.info[cur.name]) || {};
    const type = { dir: T('Папка'), video: T('Видео'), photo: T('Фото'), music: T('Музыка'), no: T('Фото'), other: T('Файл') };
    const rows = [];
    if (many) {
      const files = fl.items.filter(i => fl.sel.includes(i.name) && !i.dir);
      if (files.length) rows.push([T('Размер файлов'), size(files.reduce((s, i) => s + i.size, 0))]);
    } else if (cur) {
      rows.push([T('Тип'), type[k]]);
      if (cur.dir && inf.ok) {
        rows.push([T('Размер'), (inf.more ? '> ' : '') + size(inf.size)]);
        [['photo', T('Фото')], ['video', T('Видео')], ['music', T('Музыка')]].forEach(g => {
          const n = (inf.kinds[g[0]] || 0) + (g[0] === 'photo' ? inf.kinds.no || 0 : 0);
          if (n) rows.push([g[1], num(n, 0)]);
        });
        if (inf.kinds.other) rows.push([T('Другое'), num(inf.kinds.other, 0)]);
      }
      if (!cur.dir) rows.push([T('Размер'), size(cur.size)]);
      if (cur.mtime > 0) rows.push([T('Изменён'), new Date(cur.mtime * 1000).toLocaleDateString(locale(), { day: '2-digit', month: '2-digit', year: 'numeric' })]);
      if (inf.photo) rows.push([T('Разрешение'), inf.photo.join(' × ')]);
    }
    const used = fl.total ? (fl.total - fl.free) / fl.total * 100 : 0;
    return html`<aside class="rpanel" aria-label=${T('Сведения')} style="width: 380px; flex: none; box-sizing: border-box; margin-bottom: 16px; gap: 10px; overflow: hidden">
      <div style="position: relative; height: 180px; flex: none; border-radius: 12px; background: #000; overflow: hidden; display: flex; align-items: center; justify-content: center">
        ${many ? html`<span style="font: 800 56px Manrope, sans-serif">${fl.sel.length}</span>` : icon(k || 'dir', 72)}
        ${!many && k === 'photo' ? pic(photo(fl, cur.name), 'cover') : null}</div>
      <span style="font: 800 20px Manrope, sans-serif; overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden">${many ? T('Выбрано: {n}', { n: fl.sel.length }) : cur ? label(fl.place, fl.path.length, cur.name) : where(app, fl.place, fl.path.slice(0, 0))}</span>
      ${rows.map(r => html`<div class="rkv" style="font-size: 15px; padding-bottom: 6px"><span style=${'color: ' + GREY}>${r[0]}</span><span>${r[1]}</span></div>`)}
      ${!many && k === 'no' ? html`<span style=${'font-size: 14px; color: ' + YELLOW}>${T('Этот формат фото пока не открывается. Скопировать файл можно.')}</span>` : null}
      ${fl.total ? html`<div style="margin-top: auto; display: flex; flex-direction: column; gap: 8px">
        <div style="display: flex; justify-content: space-between; gap: 12px; font-size: 14px"><span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${isUsb(fl.place) ? placeName(app, fl.place) : T('Сервер')}</span><span style=${'flex: none; color: ' + GREY}>${T('свободно {x}', { x: size(fl.free) })}</span></div>
        <div class="rbar"><i style=${'width: ' + Math.max(2, Math.round(used)) + '%'}></i></div></div>` : null}</aside>`;
  }

  function render(app) {
    const fl = app.state.fl;
    if (!fl) return null;
    if (fl.view) return renderView(fl);
    const usb = isUsb(fl.place), sel = fl.sel, all = fl.items || [], items = all.slice(0, fl.limit), ds = disks(app);
    const photos = all.filter(i => i.kind === 'photo').length, grid = photos > 0 && photos >= all.length / 2;
    const cur = itemOf(fl, fl.cur) || all[0];
    const out = usb ? fl.place : ds.length === 1 ? ds[0].id : null;       // какой диск извлечёт кнопка
    const mark = name => (sel ? html`<span class="rchk" style=${'position: static; flex: none' + (sel.includes(name) ? '; border-color: ' + GREEN + '; background: radial-gradient(circle,' + GREEN + ' 0 6px,transparent 6.5px)' : '')}></span>` : null);
    const note = i => (i.kind === 'no' ? T('не открывается') : i.dir ? (fl.info[i.name] && fl.info[i.name].ok ? (fl.info[i.name].more ? '> ' : '') + size(fl.info[i.name].size) : '') : size(i.size));
    const props = i => ({ key: i.name, 'data-file': i.name, 'aria-pressed': sel ? String(sel.includes(i.name)) : null, onFocus: () => look(app, i.name), onClick: () => openItem(app, i) });
    const row = i => html`<button class="wrow" ...${props(i)} style="flex: none; min-height: 54px; justify-content: flex-start; gap: 14px">
      ${mark(i.name)}<span style="display: flex; flex: none">${icon(i.kind, 24)}</span>
      <span style="flex: 1; min-width: 0; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 17px">${label(fl.place, fl.path.length, i.name)}</span>
      <span style=${'flex: none; color: ' + (i.kind === 'no' ? YELLOW : GREY)}>${note(i)}</span></button>`;
    const tile = i => html`<button class="rcard" ...${props(i)} style="padding: 8px; gap: 6px; border-radius: 14px">
      <span style="position: relative; height: 104px; border-radius: 8px; overflow: hidden; background: #000; display: flex; align-items: center; justify-content: center">${icon(i.kind, 38)}${i.kind === 'photo' ? pic(photo(fl, i.name), 'cover') : null}</span>
      <span style="display: flex; align-items: center; gap: 8px; min-width: 0">${mark(i.name)}<span style="min-width: 0; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${i.name}</span></span></button>`;
    const j = fl.job, empty = !!fl.items && !items.length;      // пусто или ошибка: фокус на «Закрыть» (в подпапке — на «Назад»)
    return html`<div class="rwiz" data-modal="flOpen" role="dialog" aria-label=${T('Файлы')}>
      <div class="rtop" style="align-items: center; gap: 24px"><h2>${T('Файлы')}</h2>
        <div data-nav-row style="display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px">
          ${ds.map(d => ['USB · ' + d.name, d.id]).concat([[T('Загрузки'), 'downloads'], [T('Медиатека'), 'media']], extras(app).map(x => [T('Массив {x}', { x }), x])).map(p => html`<button class=${'pill' + (fl.place === p[1] ? ' on' : '')} aria-pressed=${String(fl.place === p[1])} onClick=${() => go(app, p[1], [])}>${p[0]}</button>`)}
</div></div>
      <div class="rbody" style="flex-direction: row; gap: 20px; overflow: hidden">
        <div style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 10px">
          <div style=${'flex: none; display: flex; justify-content: space-between; gap: 16px; font-size: 15px; color: ' + GREY}><span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${where(app, fl.place, fl.path)}</span>
            <span style="flex: none">${sel ? T('Выбрано: {n}', { n: sel.length }) : fl.ro && fl.items ? T('только просмотр') : ''}</span></div>
          ${j && !fl.jobShown ? html`<button class="wrow" onClick=${() => set(app, { jobShown: true }, null)} style="flex: none; min-height: 48px"><span>${j.kind === 'delete' ? T('Удаляю…') : j.kind === 'move' ? T('Перемещаю…') : T('Копирую…')}</span><span style=${'color: ' + GREEN}>${j.total ? Math.floor(j.done / j.total * 100) + ' %' : ''}</span></button>` : null}
          ${sel ? html`<div data-nav-row style="flex: none; display: flex; gap: 10px">
            ${btn(T('Действия'), () => set(app, { menu: { names: sel, at: sel[0] } }, null), { dis: !sel.length })}${btn(T('Снять выбор'), () => set(app, { sel: null }, fl.cur))}</div>` : null}
          <div style="flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 8px">
            ${fl.path.length ? html`<button class="wrow" data-autofocus=${empty && fl.path.length ? '' : null} onClick=${() => up(app)} style="flex: none; min-height: 48px; justify-content: flex-start; gap: 14px"><span style="width: 24px; text-align: center; font-size: 20px">←</span><span style="font-size: 17px">${T('Назад')}</span></button>` : null}
            ${fl.items === null ? grey(html`<span class="load"><span class="spin" aria-hidden="true"></span>${usb && !fl.path.length ? T('Открываю диск…') : T('Загрузка…')}</span>`)
              : fl.error ? html`<span style=${'font-size: 16px; line-height: 1.5; color: ' + YELLOW}>${fl.error}</span>`
              : !items.length ? html`<div style=${'flex: 1; min-height: 240px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 16px; color: ' + GREY}>
                  <span style="display: flex; opacity: .55">${icon('dir', 88)}</span><span style="font: 600 20px Manrope, sans-serif">${T('Папка пуста.')}</span></div>`
              : grid ? html`<div style="display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 10px; padding-bottom: 12px">${items.map(tile)}</div>` : items.map(row)}
          </div>
        </div>
        ${renderInfo(app, fl, cur)}
      </div>
      <div data-nav-row class="flnav">
        <div style="display: flex; gap: 12px">
          ${usb && all.length ? html`<button class="btn" onClick=${() => set(app, { ask: { type: 'copy' } }, null)}>${fl.path.length ? T('Скопировать папку на сервер') : T('Скопировать весь диск на сервер')}</button>` : null}
          ${out ? html`<button class="btn" onClick=${() => eject(app, out)}>${T('Извлечь диск')}</button>` : null}</div>
        <button class="btn" data-autofocus=${empty && !fl.path.length ? '' : null} onClick=${() => close(app)}>${T('Закрыть')}</button></div>
      ${foot([['OK', T('открыть')], [T('Удерж. OK'), T('выбрать')], ['Menu', T('действия')], ['Back', T('назад')]])}</div>`;
  }

  // Строка в «Настройки → Диски и копии → Хранилище»: видна всегда (без диска открывает «Загрузки» и «Медиатеку»);
  // пока подключён USB-диск, показывает его имя
  function settingsRow(app) {
    const ds = disks(app);
    return html`<button class="btn" data-nav aria-haspopup="dialog" onClick=${() => open(app)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
      <span>${T('Файлы')}</span><span style=${'min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: ' + (ds.length ? GREEN : GREY)}>● ${ds.length ? 'USB: ' + ds.map(d => d.name).join(', ') : T('USB-диск не подключён')} ›</span></button>`;
  }

  // Строка «Файлы» в быстром меню: имя USB-диска или «не подключён»
  function quickState(app) { const ds = disks(app); return [ds.length ? 'USB: ' + ds.map(d => d.name).join(', ') : T('USB-диск не подключён'), ds.length ? GREEN : GREY]; }

  window.SlimhubFiles = { quickState, open, close, back, menu, stop, stats, played, refresh, where, render, renderAsk, renderUsb, settingsRow };
})();
