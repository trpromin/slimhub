/* Экраны приветствия и завершения.
 *
 * Приветствие закрывает интерфейс с первого кадра, пока лаунчер получает данные: настройки, сеть и состояние
 * сервера, контейнеры, погоду. Завершение показывается при выключении, перезагрузке и перезапуске, пока
 * лаунчер готовится: сохраняет настройки, просит закрыть окна программ, останавливает фоновые опросы.
 *
 * Правила обоих экранов:
 *   · на виду не меньше MIN мс, даже если всё готово сразу;
 *   · не дольше, чем нужно: если этапы идут дольше, экран ждёт их (приветствие — не дольше MAX_WELCOME);
 *   · кольцо показывает меньшее из двух: долю готовых этапов и долю прошедших MIN мс;
 *   · для завершения команда питания уходит только после минимума и подготовки.
 *
 * API:  SlimhubSplash.step('cfg')          — этап приветствия готов (cfg вызывает app.js, остальные приходят из Python)
 *       SlimhubSplash.exit(action, opts)   — экран завершения, возвращает Promise {ok, error?}
 */
(function () {
  'use strict';
  const root = document.getElementById('splash');
  if (!root) return;
  const S = window.Slimhub || { native: false, boot: {}, on() {} };
  const T = window.SlimhubI18n ? window.SlimhubI18n.T : (x, p) => (p ? x.replace(/\{(\w+)\}/g, (m, k) => p[k]) : x);   // тексты хранятся по-русски, T() переводит при показе
  const MIN = 2000, HOLD = 350, MAX_WELCOME = 9000, TASK_LIMIT = 9000, C = 326.73;
  const THEMES = { red: ['#C91D28', '#FF6B73', '#FF4B55', '201,29,40'], teal: ['#5EEAD4', '#5EEAD4', '#5EEAD4', '94,234,212'], blue: ['#2F6FEB', '#7DB0FF', '#7DB0FF', '47,111,235'] };
  const $ = id => document.getElementById(id);
  const arc = $('spArc'), stat = $('spStat'), chipsEl = $('spChips');
  const boot = S.boot || {}, saved = boot.settings || {};

  const WELCOME = [
    { id: 'cfg', label: 'Читаю настройки', chip: 'Настройки' },
    { id: 'sys', label: 'Проверяю сеть и состояние сервера', chip: 'Сеть' },
    { id: 'ct', label: 'Подключаю контейнеры', chip: 'Контейнеры' },
    { id: 'wx', label: 'Загружаю погоду', chip: 'Погода' }
  ];
  const EXIT = {
    poweroff: { title: 'Выключение', bye: 'До встречи', last: 'Отправляю команду выключения', chip: 'Питание', closes: 'Закрываю окна приложений', black: 'Команда выключения отправлена' },
    reboot: { title: 'Перезагрузка', bye: 'Скоро вернёмся', last: 'Отправляю команду перезагрузки', chip: 'Питание', closes: 'Закрываю окна приложений', black: 'Команда перезагрузки отправлена' },
    relaunch: { title: 'Перезапуск лаунчера', bye: 'Одну минуту', last: 'Перезапускаю лаунчер', chip: 'Лаунчер', closes: 'Проверяю открытые приложения', black: '' }
  };

  let run = null, raf = 0, blocking = true;

  // ---------- оформление ----------
  const th = THEMES[saved.theme] || THEMES.red;
  root.style.setProperty('--sp-acc', th[0]); root.style.setProperty('--sp-text', th[1]);
  root.style.setProperty('--sp-glow', th[2]); root.style.setProperty('--sp-bg', th[3]);

  const fit = () => {
    const sc = Math.min(innerWidth / 1280, innerHeight / 720);
    $('spIn').style.transform = 'translate(' + (innerWidth - 1280 * sc) / 2 + 'px,' + (innerHeight - 720 * sc) / 2 + 'px) scale(' + sc + ')';
  };
  window.addEventListener('resize', fit); fit();

  // Пока экран на виду, нажатия не доходят до интерфейса под ним.
  document.addEventListener('keydown', e => { if (blocking) { e.preventDefault(); e.stopImmediatePropagation(); } }, true);

  const hour = new Date().getHours();
  const greet = hour < 5 ? 'Доброй ночи' : hour < 12 ? 'Доброе утро' : hour < 18 ? 'Добрый день' : 'Добрый вечер';
  const host = (boot.sysinfo && boot.sysinfo.host) || '';
  const metaBase = (host ? host + ' · ' : '') + 'Slimhub' + (boot.version ? ' ' + boot.version : '');

  function show(kind, hello, meta, steps) {
    cancelAnimationFrame(raf);
    root.classList.toggle('off', kind === 'exit');
    root.classList.remove('bo');
    root.classList.add('on');
    blocking = true;
    $('spHello').textContent = T(hello);
    $('spMeta').textContent = meta;
    chipsEl.innerHTML = steps.map(s => '<span>' + T(s.chip) + '</span>').join('');
    // t0 — первый отрисованный кадр видимой страницы (см. frame), а не запуск скрипта: окно может появиться
    // на экране позже, и тогда минимум MIN прошёл бы, пока заставку никто не видел.
    run = { kind, steps: steps.map(s => ({ ...s, done: false })), t0: null, last: 0, disp: 0, phase: 'work', doneAt: 0 };
    raf = requestAnimationFrame(tick);
    if (window.SlimhubDiag) window.SlimhubDiag.event('splash.show', { kind });  // DIAG
    return run;
  }

  function mark(r, id) {
    const s = r.steps.find(x => x.id === id);
    if (s && !s.done) s.done = true;
  }

  function paint(r) {
    const N = r.steps.length;
    const vis = r.steps.map((s, i) => s.done && r.disp >= (i + 1) / N - 0.002);
    const cur = vis.indexOf(false);
    [...chipsEl.children].forEach((c, i) => { c.className = vis[i] ? 'done' : i === cur ? 'cur' : ''; });
    arc.style.strokeDashoffset = r.kind === 'welcome' ? C * (1 - r.disp) : C * r.disp;
    if (r.phase === 'work' || r.phase === 'final') {
      const n = vis.filter(Boolean).length;
      stat.innerHTML = '<b>' + T(r.steps[Math.max(0, cur)].label) + '…</b> · ' + T('{a} из {b}', { a: n, b: N });
    } else {
      stat.innerHTML = '<b>' + (r.kind === 'welcome' ? T('Готово') : T(r.exitInfo.title)) + '</b>';
    }
  }

  // Ошибка в кадре не должна оставить экран закрытым и заблокировать клавиши навсегда.
  function tick(now) {
    try { frame(now); } catch (e) {
      console.error(e);
      const r = run;
      if (r && r.kind === 'welcome') reveal();
      else if (r) finishExit(r, { ok: false, error: String(e) });
    }
  }

  function frame(now) {
    const r = run;
    if (!r) return;
    if (r.t0 === null) {
      // requestAnimationFrame срабатывает, когда страница рисуется; невидимую страницу не считаем
      if (document.visibilityState !== 'visible') { raf = requestAnimationFrame(tick); return; }
      r.t0 = r.last = now;
      if (window.SlimhubDiag) window.SlimhubDiag.event('splash.firstFrame', { kind: r.kind });  // DIAG
    }
    const t = now - r.t0, dt = Math.min(0.1, (now - r.last) / 1000);
    r.last = now;
    const N = r.steps.length, real = r.steps.filter(s => s.done).length;

    if (r.phase === 'work') {
      r.disp += (Math.min(real / N, t / MIN) - r.disp) * (1 - Math.exp(-dt * 14));
      if (r.kind === 'welcome') {
        if (t >= MAX_WELCOME) r.steps.forEach(s => { s.done = true; });  // не ждём дольше: нет сети, нет Docker
        if (t >= MIN && r.steps.every(s => s.done)) { r.phase = 'done'; r.doneAt = t; r.disp = 1; }
      } else if (t >= MIN && r.steps.slice(0, -1).every(s => s.done)) {
        // Подготовка закончена и минимум прошёл: можно отправлять команду.
        r.phase = 'final';
        Promise.resolve().then(r.final).then(res => { r.res = res || { ok: true }; }, e => { r.res = { ok: false, error: String(e) }; });
      }
    } else if (r.phase === 'final') {
      r.disp += (Math.min((N - 1) / N, 1) - r.disp) * (1 - Math.exp(-dt * 14));
      if (r.res) {
        if (!r.res.ok) { finishExit(r, r.res); return; }
        r.steps[N - 1].done = true; r.disp = 1; r.phase = 'done'; r.doneAt = t;
      }
    } else if (r.phase === 'done' && t - r.doneAt >= HOLD) {
      if (r.kind === 'welcome') reveal(); else finishExit(r, { ok: true });
      paint(r);
      return;
    }
    paint(r);
    raf = requestAnimationFrame(tick);
  }

  // ---------- приветствие ----------
  function reveal() {
    const stage = $('stage');
    blocking = false;
    if (stage) { stage.classList.add('rv'); setTimeout(() => stage.classList.remove('rv'), 1000); }
    root.classList.remove('on');
    if (window.SlimhubDiag) window.SlimhubDiag.event('splash.reveal', {});  // DIAG
    run = null;
  }

  function welcome() {
    const steps = WELCOME;
    const r = show('welcome', boot.restarted ? 'Лаунчер перезапущен' : greet, metaBase, steps);
    S.on('stats', () => mark(r, 'sys'));
    S.on('containers', () => mark(r, 'ct'));
    S.on('weather', () => mark(r, 'wx'));
    const city = saved.city !== undefined ? saved.city : (window.SLIMHUB_DEFAULTS || {}).city;
    if (!city || !String(city).trim()) mark(r, 'wx');          // город не задан: погоды не будет
    if (!S.native) setTimeout(() => r.steps.forEach(s => { s.done = true; }), 500);  // демо в браузере
    api.step = id => mark(r, id);
  }

  // ---------- завершение ----------
  function finishExit(r, res) {
    if (window.SlimhubDiag) window.SlimhubDiag.event('splash.exit', { action: r.action, ok: !!res.ok, error: res.error });  // DIAG
    cancelAnimationFrame(raf);
    run = null;
    if (!res.ok) {
      blocking = false;
      root.classList.remove('on');
      if (r.onFail) r.onFail();
    } else if (r.action !== 'relaunch' && S.native) {
      root.classList.add('bo');      // экран гаснет и остаётся чёрным, пока сервер не выключится или не перезагрузится
    } else if (!S.native) {
      setTimeout(() => { blocking = false; root.classList.remove('on'); }, 1400);   // демо: ничего не выключается
    }
    r.resolve(res);
  }

  function exit(action, opts) {
    const info = EXIT[action];
    if (!info) return Promise.resolve({ ok: false, error: T('неизвестное действие') });
    if (run && run.kind === 'exit') return Promise.resolve({ ok: false, error: T('уже выполняется') });
    opts = opts || {};
    const tasks = opts.tasks || [];
    const steps = [
      { id: 'save', label: 'Сохраняю настройки', chip: 'Настройки' },
      { id: 'win', label: info.closes, chip: 'Окна' },
      { id: 'bg', label: 'Останавливаю фоновые задачи', chip: 'Задачи' },
      { id: 'cmd', label: info.last, chip: info.chip }
    ];
    return new Promise(resolve => {
      const r = show('exit', info.bye, T(info.title) + (host ? ' · ' + host : ''), steps);
      r.action = action; r.exitInfo = info; r.resolve = resolve; r.onFail = opts.onFail;
      r.final = opts.final || (() => ({ ok: true }));
      $('spBlack').textContent = T(info.black);
      // Этапы подготовки идут по очереди; сбой или долгий ответ одного не задерживает остальные.
      const limit = ms => new Promise(res => setTimeout(res, ms));
      (async () => {
        for (let i = 0; i < 3; i++) {
          try { if (tasks[i]) await Promise.race([Promise.resolve().then(tasks[i]), limit(TASK_LIMIT)]); } catch (e) { /* идём дальше */ }
          mark(r, steps[i].id);
        }
      })();
    });
  }

  const api = { step() {}, exit };
  window.SlimhubSplash = api;
  welcome();
})();
