/* Slimhub — окно «Совпадающие файлы»: при копировании на сервере нашлись другие файлы с теми же именами. Копирование
 * их не трогает, решает пользователь: не заменять, заменить или оставить оба. Нерешённое хранят помощники slimhub-files
 * (окно «Файлы») и slimhub-storage (копирование из хранилищ), число приходит со статистикой, строка — в «Требует внимания».
 * Построено как мастер «Диски и RAID» (классы .rwiz из app.css). app — компонент лаунчера, app.state.cf — состояние окна
 * (открыто — cfOpen), app.cfRun — идущее копирование: оно продолжается и после закрытия окна.
 */
(function () {
  'use strict';
  const { html } = window.htmPreact;
  const S = window.Slimhub;
  const { T } = window.SlimhubI18n;

  const GREEN = '#4ADE80', YELLOW = '#FFE600', GREY = '#8B98A7';
  const LOCALES = { en: 'en-US', ru: 'ru-RU', de: 'de-DE' };
  const locale = () => LOCALES[window.SlimhubI18n.lang] || 'ru-RU';
  const ROWS = 100;                     // строк на одно копирование; для остальных — «Для всех»
  const CHOICES = ['keep', 'replace', 'both'];
  const choiceName = c => ({ keep: T('Не заменять'), replace: T('Заменить'), both: T('Оставить оба') })[c] || T('Не решено');
  const call = (src, action, data) => S.call(src, { action, data: data || {} });
  const jobOf = (src, r) => (r && r.ok && (src === 'storage' ? r.copy : r.job)) || null;

  const size = n => {
    const f = (v, d) => v.toLocaleString(locale(), { maximumFractionDigits: d });
    return n >= 1e9 ? f(n / 1e9, 1) + ' ' + T('ГБ') : n >= 1e6 ? f(n / 1e6, 1) + ' ' + T('МБ') : f(Math.ceil(n / 1e3), 0) + ' ' + T('КБ');
  };
  const when = t => (t > 0 ? new Date(t * 1000).toLocaleString(locale(), { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');

  // Сколько файлов ждут решения (без тех, что копируются сейчас)
  const count = app => { const st = app.state.stats || {}; return ((st.files || {}).conflicts || 0) + ((st.stores || {}).conflicts || 0); };

  const set = (app, patch, done) => app.setState(s => (s.cf ? { cf: Object.assign({}, s.cf, patch) } : null), done);
  const focus = app => setTimeout(() => {
    const el = document.querySelector('[data-modal="cfOpen"]');
    if (!el || !app.state.cfOpen || el.contains(document.activeElement)) return;
    const to = el.querySelector('[data-autofocus]:not([disabled])') || el.querySelector('button:not([disabled])');
    if (to) to.focus();
  }, 40);

  function open(app) {
    app.setState({ cfOpen: true, cf: { list: null, pick: {}, err: '' } }, () => load(app));
  }
  function load(app) {
    const st = app.state.stats || {};
    Promise.all([call('files', 'conflicts'), st.stores ? call('storage', 'conflicts') : null]).then(([f, s]) => {
      if (!app.state.cfOpen) return;
      const list = ((f && f.batches) || []).map(b => Object.assign({ src: 'files' }, b))
        .concat(((s && s.batches) || []).map(b => Object.assign({ src: 'storage' }, b)));
      const bad = (f && !f.ok && f.error) || (s && !s.ok && s.error);
      const err = app.state.cf.err || bad || '';
      if (!list.length && !app.cfRun && !err) { app.notify(T('Совпадающих файлов больше нет')); return close(app); }
      set(app, { list, err }, () => focus(app));
    });
  }
  function close(app) {
    app.setState({ cfOpen: false, cf: null }, () => { if (app.state.flOpen) window.SlimhubFiles.refresh(app); });
  }
  const back = close;

  // ---------- решения ----------
  const key = (b, x) => b.src + ':' + b.id + ':' + x.n;
  const allowed = x => CHOICES.filter(c => c !== 'replace' || !x.old.dir);      // папку файлом не заменяем
  const picked = (cf, b, x) => cf.pick[key(b, x)] || null;
  function turn(app, b, x) {                    // OK по кругу: не решено → не заменять → заменить → оставить оба
    const cf = app.state.cf, ring = [null].concat(allowed(x));
    const next = ring[(ring.indexOf(picked(cf, b, x)) + 1) % ring.length];
    set(app, { err: '', pick: Object.assign({}, cf.pick, { [key(b, x)]: next }) });
  }
  function all(app, choice) {
    const pick = {};
    app.state.cf.list.forEach(b => b.items.forEach(x => { if (allowed(x).includes(choice)) pick[key(b, x)] = choice; }));
    set(app, { err: '', pick });
  }
  const chosen = cf => (cf.list || []).reduce((n, b) => n + b.items.filter(x => picked(cf, b, x)).length, 0);

  function apply(app) {
    const cf = app.state.cf, queue = [];
    ['files', 'storage'].forEach(src => {
      const picks = cf.list.filter(b => b.src === src).map(b => {
        const some = {};
        b.items.forEach(x => { const c = picked(cf, b, x); if (c) some[x.n] = c; });
        const list = Object.values(some), same = list.length === b.items.length && new Set(list).size === 1;
        return list.length ? Object.assign({ id: b.id }, same ? { all: list[0] } : { choices: some }) : null;
      }).filter(Boolean);
      if (picks.length) queue.push({ src, picks });
    });
    app.cfRun = { queue, src: null, job: null, failed: 0 };
    set(app, { err: '', list: null, pick: {} });
    next(app);
  }
  function next(app) {
    const run = app.cfRun, q = run.queue.shift();
    if (!q) return finish(app, '');
    run.src = q.src; run.job = null;
    call(q.src, 'resolve', { picks: q.picks }).then(r => {
      if (!r || !r.ok) return finish(app, (r && r.error) || T('Ошибка'));
      if (!r.started) return next(app);
      clearInterval(app.cfPoll);
      app.cfPoll = setInterval(() => call(q.src, 'job').then(x => {
        const j = jobOf(q.src, x);
        if (!j || j.kind !== 'resolve' || app.cfRun !== run) return;
        if (q.src === 'files') app.flSeen = j.id;       // итог покажем здесь, а не уведомлением «Файлов»
        run.job = j;
        if (j.state === 'running') return set(app, {});
        clearInterval(app.cfPoll);
        run.failed += j.failed || 0;
        if (j.state === 'error') return finish(app, j.message || T('Ошибка'));
        if (j.state === 'cancelled') return finish(app, T('Остановлено. Нерешённые файлы остались в списке.'));
        next(app);
      }), 1000);
    });
  }
  function finish(app, err) {
    const failed = app.cfRun.failed;
    app.cfRun = null;
    const text = err || (failed ? T('Не удалось: {n}', { n: failed }) + '. ' + T('Эти файлы остались в списке.') : '');
    if (app.state.cfOpen) return set(app, { err: text }, () => load(app));
    app.notify(text || T('Совпадающие файлы: готово'));
  }

  // ---------- вид ----------
  const btn = (label, fn, o) => html`<button class="btn" data-autofocus=${o && o.af ? 'true' : null} disabled=${!!(o && o.dis)} onClick=${fn}
    style="flex: none; height: 56px; padding: 0 28px; font-size: 18px">${label}</button>`;
  const grey = t => html`<span style=${'font-size: 15px; line-height: 1.45; color: ' + GREY}>${t}</span>`;
  const clip = 'min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap';
  const COLS = 'grid-template-columns: minmax(0,1fr) 270px 270px 210px';

  // Откуда → куда. У «Файлов» места называются, как в их окне
  const route = (app, b) => {
    if (b.src === 'storage') return b.title + ' · ' + b.from + ' → ' + b.to;
    const w = window.SlimhubFiles.where;
    return (b.name || w(app, b.from.place, b.from.path)) + ' → ' + w(app, b.to.place, b.to.path) + (b.kind === 'move' ? ' · ' + T('перемещение') : '');
  };
  const side = (f, other) => html`<span style=${clip + '; font-size: 14px'}>${f.dir ? T('папка') : size(f.size)}<br/>
    <span style=${'font-size: 13px; color: ' + GREY}>${when(f.mtime)}${!f.dir && f.mtime > other.mtime + 2 && other.mtime > 0 ? ' · ' + T('новее') : ''}</span></span>`;

  function rows(app, b) {
    const cf = app.state.cf;
    return html`<div class="rtbl" key=${b.src + b.id}>
      <div class="rtr th" style=${COLS}><span style=${clip + '; font-size: 14px; letter-spacing: 0; text-transform: none; color: #E6EDF3'}>${route(app, b)}</span><span>${T('На сервере')}</span><span>${T('Новый файл')}</span><span>${T('Решение')}</span></div>
      ${b.items.slice(0, ROWS).map(x => { const c = picked(cf, b, x); return html`<div class="rtr" data-nav-row key=${x.n} style=${COLS + '; min-height: 60px'}>
        <span style=${clip + '; font-weight: 600'}>${x.rel}</span>${side(x.old, x.new)}${side(x.new, x.old)}
        <button class="btn" aria-label=${x.rel + ': ' + choiceName(c)} onClick=${() => turn(app, b, x)} style=${'white-space: nowrap; padding: 0 10px' + (c ? '' : '; color: ' + GREY)}>${choiceName(c)}</button></div>`; })}
      ${b.items.length > ROWS ? html`<div class="rtr" style="grid-template-columns: 1fr; min-height: 46px">${grey(T('И ещё файлов: {n}. Для них — кнопки «Для всех».', { n: b.items.length - ROWS }))}</div>` : null}
    </div>`;
  }

  function progress(app) {
    const j = (app.cfRun && app.cfRun.job) || {}, pct = j.total ? Math.min(99, Math.floor((j.done || 0) / j.total * 100)) : 0;
    return html`<div class="rpanel" style="flex: none">
      <span style="font: 700 20px Manrope, sans-serif">${T('Копирую…')}</span>
      <div class="rbar"><i style=${'width: ' + pct + '%'}></i></div>
      ${grey(T('{a} из {b}', { a: size(j.done || 0), b: size(j.total || 0) }))}
      ${grey(T('Окно можно закрыть: копирование продолжится.'))}</div>`;
  }

  function render(app) {
    const cf = app.state.cf, run = app.cfRun, list = cf.list || [], n = chosen(cf);
    const total = list.reduce((s, b) => s + b.items.length, 0);
    const replaces = list.some(b => b.items.some(x => picked(cf, b, x) === 'replace'));
    const err = cf.err ? html`<span role="alert" style=${'font-size: 16px; line-height: 1.45; overflow-wrap: anywhere; color: ' + YELLOW}>${cf.err}</span>` : null;
    return html`
  <div class="rwiz" data-modal="cfOpen" role="dialog" aria-label=${T('Совпадающие файлы')}>
    <div class="rtop"><h2>${T('Совпадающие файлы')}</h2>${total ? html`<span style=${'align-self: center; font-size: 16px; color: ' + (n === total ? GREEN : YELLOW)}>${T('Решено: {a} из {b}', { a: n, b: total })}</span>` : null}</div>
    <div class="rbody">
      ${run ? progress(app) : !cf.list ? grey(T('Читаю список…')) : html`
        ${grey(T('На сервере уже есть другие файлы с такими же именами. Они не тронуты: решите, что с ними делать. «Оставить оба» скопирует новый файл рядом, с номером в имени.'))}
        ${err}
        ${list.map(b => rows(app, b))}`}
    </div>
    <div style="flex: none; padding: 14px 56px; display: flex; flex-direction: column; gap: 10px">
      ${replaces ? html`<span style=${'font-size: 15px; color: ' + YELLOW}>${T('Заменённые файлы на сервере восстановить не получится.')}</span>` : null}
      <div data-nav-row style="display: flex; align-items: center; gap: 12px">
        ${run ? btn(T('Остановить'), () => call(run.src, run.src === 'storage' ? 'copy-cancel' : 'cancel'), { dis: !run.job }) : list.length ? html`<span style=${'font-size: 16px; color: ' + GREY}>${T('Для всех')}:</span>
          ${CHOICES.map(c => btn(choiceName(c), () => all(app, c)))}` : null}
        <span style="flex: 1"></span>
        ${btn(run ? T('Закрыть') : T('Решить позже'), () => close(app), { af: true })}
        ${!run && list.length ? btn(T('Применить'), () => apply(app), { dis: !n }) : null}</div>
    </div>
    <div class="rfoot"><span><kbd>← → ↑ ↓</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${list.length && !run ? T('сменить решение') : T('подтвердить')}</span><span><kbd>Back</kbd>${T('назад')}</span></div>
  </div>`;
  }

  window.SlimhubConflicts = { open, back, count, render };
})();
