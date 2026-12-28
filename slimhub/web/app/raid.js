/* Slimhub — лаунчер. Мастер «Диски и RAID». Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T, GREEN, YELLOW, GREY, BLUE, num } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({

    // ---------- мастер «Диски и RAID»: выбор действия, замена диска, создание массива ----------
    // Состояние дисков приходит от raidInfo (лаунчер читает его без прав root), изменения делает помощник slimhub-raid.
    // Шаги: home → (pick → level → confirm → run) создание, или (addConfirm → run) замена диска.
    openRaid() {
      this.setState({ raidOpen: true, raidStep: 'home', raidInfo: null, raidSel: [], raidPlan: null, raidLevel: null, raidErr: '', raidTarget: null, raidForce: false, raidJob: null, raidShow: true });
      this.raidRefresh();
      clearInterval(this.raidTimer);
      this.raidTimer = setInterval(() => this.raidRefresh(), 3000);
    },
    closeRaid() {
      const s = this.state;
      if (s.raidStep === 'run' && s.raidJob && s.raidJob.state === 'running') return this.notify(T('Дождитесь окончания операции'));
      clearInterval(this.raidTimer); this.raidTimer = null;
      this.setState({ raidOpen: false });
    },
    // «Назад» (Esc, пульт, мышь): на шаг выше; с главного экрана и с экрана результата — закрыть окно
    raidBack() {
      const s = this.state, up = { pick: 'home', level: 'pick', confirm: 'level', addConfirm: 'home' }[s.raidStep];
      if (up) this.setState({ raidStep: up, raidErr: '', raidForce: false }); else this.closeRaid();
    },
    raidFocus() {
      setTimeout(() => { const el = document.querySelector('[data-modal="raidOpen"] [data-autofocus]'); if (el) el.focus(); }, 40);
    },
    raidRefresh() {
      S.call('raidInfo', {}).then(r => {
        if (!this.state.raidOpen || !r || r.ok === false) return;
        const upd = { raidInfo: r };
        if (r.job) {
          // операция только что закончилась — сразу обновить состояние массива (идёт ли перестройка), а не ждать 3 секунды
          const was = this.state.raidJob;
          if (r.job.state === 'done' && was && was.state === 'running') setTimeout(() => this.raidRefresh(), 800);
          upd.raidJob = r.job;
          if (r.job.state === 'running' && this.state.raidStep !== 'run') upd.raidStep = 'run';   // операция уже идёт (окно открыто заново)
        }
        const free = new Set(r.free || []);
        upd.raidSel = this.state.raidSel.filter(n => free.has(n));   // вынутый диск снимается с выбора
        this.setState(upd);
      });
    },
    raidTogglePick(name) {
      const sel = this.state.raidSel;
      this.setState({ raidSel: sel.includes(name) ? sel.filter(n => n !== name) : [...sel, name], raidErr: '' });
    },
    // Рекомендуемый уровень: зеркало для двух дисков, иначе RAID 5 (если подходит)
    raidRecommended(plan, n) {
      const ok = l => (plan.levels || []).some(x => x.level === l && x.ok);
      if (n === 2 && ok('1')) return '1';
      if (ok('5')) return '5';
      const first = (plan.levels || []).find(x => x.ok);
      return first ? first.level : null;
    },
    raidToLevels() {
      const disks = this.state.raidSel;
      S.call('raidPlan', { disks }).then(r => {
        if (!r || !r.ok) return this.setState({ raidErr: (r && r.error) || T('ошибка') });
        const rec = this.raidRecommended(r, disks.length);
        this.setState({ raidPlan: r, raidStep: 'level', raidLevel: rec, raidRec: rec, raidErr: '' });
      });
    },
    raidStartCreate() {
      const s = this.state;
      const extra = this.raidExtra(s.raidInfo);
      S.call('raidCreate', { level: s.raidLevel, disks: s.raidSel, extra, inMedia: extra && s.raidShow !== false }).then(r => {
        if (r && r.ok) this.setState({ raidStep: 'run', raidJob: null, raidErr: '' }, () => this.raidRefresh());
        else this.setState({ raidErr: (r && r.error) || T('ошибка') });
      });
    },
    // Медиатека уже на массиве или диске: новый массив — дополнительный, в своей папке /srv/raidN
    raidExtra(info) { return !!info && !!info.media_taken && !info.fstab_stale; },
    raidMedia(name, show) {
      S.call('raidMedia', { name, show }).then(r => {
        if (r && r.ok) this.setState({ raidStep: 'run', raidJob: null, raidErr: '' }, () => this.raidRefresh());
        else this.setState({ raidErr: (r && r.error) || T('ошибка') });
      });
    },
    raidStart() {
      S.call('raidStart', {}).then(r => {
        if (r && r.ok) this.setState({ raidStep: 'run', raidJob: null, raidErr: '' }, () => this.raidRefresh());
        else this.setState({ raidErr: (r && r.error) || T('ошибка') });
      });
    },
    raidAskAdd(array, disk) { this.setState({ raidStep: 'addConfirm', raidTarget: { array, disk }, raidErr: '', raidForce: false }); },
    raidStartAdd(force) {
      const t = this.state.raidTarget;
      S.call('raidAdd', { array: t.array, disk: t.disk, ignoreSmart: !!force }).then(r => {
        if (r && r.ok) this.setState({ raidStep: 'run', raidJob: null, raidErr: '' }, () => this.raidRefresh());
        else this.setState({ raidErr: (r && r.error) || T('ошибка'), raidForce: !!(r && r.code === 'smart_bad') });
      });
    },

    renderRaid() {
      const s = this.state, info = s.raidInfo, job = s.raidJob, step = s.raidStep;
      const close = () => this.closeRaid(), back = () => this.raidBack();
      const running = step === 'run' && (!job || job.state === 'running');
      const disks = (info && info.disks) || [], arrays = (info && info.arrays) || [];
      const hdd = b => {   // размер диска в десятичных единицах, как на наклейке
        const tb = b / 1e12;
        if (tb >= 0.95) { const v = Math.round(tb * 10) / 10; return num(v, v % 1 ? 1 : 0) + ' ' + T('ТБ'); }
        return num(Math.round(b / 1e9), 0) + ' ' + T('ГБ');
      };
      const etaText = sec => {
        if (sec == null) return '';
        if (sec < 90) return T('меньше двух минут');
        const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60);
        return h ? T('{h} ч {m} мин', { h, m }) : T('{m} мин', { m });
      };
      const LVL = { '1': T('RAID 1 · зеркало'), '5': 'RAID 5', '6': 'RAID 6', '10': 'RAID 10' };
      const lvlName = l => LVL[String(l).replace('raid', '')] || String(l).toUpperCase();
      const byName = n => disks.find(d => d.name === n) || { name: n, size: 0, model: '', serial: '', port: null, has_data: [], smart: [] };
      const port = d => (d.port ? 'SATA ' + d.port : '—');
      const memberOf = d => arrays.find(a => (a.members || []).some(m => m.disk === d.name));
      const dsize = d => hdd(d.size);
      const sub = (t, c) => html`<span style=${'font-size: 14px; line-height: 1.4; color: ' + (c || GREY)}>${t}</span>`;
      const btn = (label, cls, fn, dis, af) => html`<button class=${cls} disabled=${!!dis} data-autofocus=${af ? 'true' : null} onClick=${fn} style="flex: none; height: 56px; padding: 0 28px; font-size: 18px">${label}</button>`;
      const stepper = (names, cur) => html`<div class="rsteps" style=${'--w: ' + (150 * names.length) + 'px'}>${names.map((t, i) => html`<span class=${'rst' + (i < cur ? ' dn' : i === cur ? ' cur' : '')}><b>${i < cur ? '✓' : i + 1}</b>${t}</span>`)}</div>`;
      const foot = (main, left) => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: auto 0 14px; flex: none">
        <div>${left || null}</div><div style="display: flex; gap: 12px">${btn(T('Назад'), 'btn', back)}${main}</div></div>`;
      const err = s.raidErr ? html`<span style="font-size: 15px; color: #FCA5A5">${s.raidErr}</span>` : null;
      const bar = p => html`<div class="rbar"><i style=${'width: ' + Math.max(2, Math.min(100, p || 0)) + '%'}></i></div>`;
      const stepNames = { wipe: T('Очистка дисков'), array: T('Создание массива'), format: T('Форматирование ext4'), copy: T('Перенос файлов медиатеки'),
        config: T('Запись настроек (fstab, mdadm)'), initramfs: T('Обновление загрузчика'), stop: T('Остановка приложений'), assemble: T('Запуск массива'), link: T('Показ в медиатеке'), mount: T('Подключение массива'), docker: T('Перезапуск приложений'),
        check: T('Проверка диска'), clean: T('Подготовка диска'), add: T('Добавление в массив') };
      const CREATE = [T('Диски'), T('Уровень'), T('Подтверждение'), T('Выполнение')], ADD = [T('Диск'), T('Подтверждение'), T('Выполнение')];
      const wrap = (title, stepperEl, body) => html`
  <div class="rwiz" data-modal="raidOpen" role="dialog" aria-label=${title}>
    <div class="rtop"><h2>${title}</h2>${stepperEl}</div>
    <div class="rbody">${body}</div>
    <div class="rfoot"><span><kbd>← → ↑ ↓</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('подтвердить')}</span>
      ${running ? html`<span style="color: #FFE600">${T('Не выключайте сервер, пока операция не закончится.')}</span><button class="btn" disabled style="margin-left: auto; height: 38px; padding: 0 18px; font-size: 14px">${T('Закрыть (после окончания)')}</button>` : html`<span><kbd>Back</kbd>${T('назад')}</span>`}</div>
  </div>`;

      // ---------- главный экран: что сделать ----------
      if (step === 'home') {
        if (!info) return wrap(T('Диски и RAID'), null, html`${sub(T('Читаю состояние дисков…'))}`);
        const free = disks.filter(d => d.eligible), repl = (info.replace || [])[0], choice = (info.replace || []).filter(x => repl && x.array === repl.array).length;
        const deg = arrays.find(a => a.degraded && !a.recovering), reb = arrays.find(a => a.recovering);
        const replArr = repl && arrays.find(a => a.name === repl.array), replDisk = repl && byName(repl.disk);
        const srcM = replArr && (replArr.members || []).find(m => m.in_sync);
        const canCreate = free.length >= 2 && info.mdadm && info.installed;
        const down = arrays.find(a => a.offline), lost = !down && !!info.fstab_stale, extras = info.extras || [], extra = this.raidExtra(info),
          gone = !info.media_offline && (info.offline_mounts || []).map(m => m.split('/').pop())[0], offline = !lost && !!(down || info.media_offline || gone), works = arrays.filter(a => !a.stopped);
        const strip = down ? [YELLOW, T('Массив {a} не запущен: при загрузке не нашёлся один из дисков.', { a: down.name }) + ' ' + (info.media_offline ? T('Фото и фильмы недоступны.') : T('Файлы на этом массиве недоступны.'))]
          : lost ? [YELLOW, T('Диска медиатеки больше нет в сервере. Верните его или создайте новый массив: он займёт место прежнего.')]
          : gone ? [YELLOW, T('Массив {x} не подключён. Файлы на нём недоступны.', { x: gone })]
          : offline ? [YELLOW, T('Медиатека {m} не подключена. Фото и фильмы недоступны, новые файлы попадают на системный диск.', { m: info.mount })]
          : deg ? [YELLOW, T('Массив {a} ({l}, {s}) работает на {x} из {y} дисков. Данные без защиты.', { a: deg.name, l: lvlName(deg.level), s: hdd(deg.size), x: deg.active, y: deg.raid_disks })]
          : reb ? [YELLOW, T('Массив {a} перестраивается: {p} %', { a: reb.name, p: Math.round(reb.progress || 0) }) + (reb.eta ? ' · ' + T('осталось около {t}', { t: etaText(reb.eta) }) : '')]
          : works.length ? [GREEN, T('Все массивы в порядке: {n}', { n: works.map(a => a.name + ' (' + lvlName(a.level) + ', ' + hdd(a.size) + ')').join(', ') })]
          : [GREY, T('Массивов RAID пока нет.')];
        const sm = (s.stats || {}).smart || null;
        const smBad = ((sm && sm.disks) || []).filter(d => d.problems.length);
        const healthColor = l => (l === 'crit' || l === 'warn' ? YELLOW : l === 'ok' ? GREEN : GREY);
        const healthWord = l => l === 'crit' ? T('опасно') : l === 'warn' ? T('внимание') : l === 'ok' ? T('в норме') : T('нет данных');
        const healthOf = name => ((sm && sm.disks) || []).find(d => d.name === name);
        const cols = 'grid-template-columns: 80px 56px minmax(0,1fr) 170px 250px 120px';
        const xcols = 'grid-template-columns: minmax(0,1fr) 150px 120px 150px 110px 230px';
        const stateOf = d => {
          const a = memberOf(d);
          if (a) return [GREEN, T('в массиве {a}', { a: a.name }), false];
          if (d.smart && d.smart.length) return [YELLOW, T('неисправен, отключить'), true];
          if (d.eligible) return [BLUE, repl && repl.disk === d.name ? T('новый, свободный') : T('свободный'), false];
          return [GREY, d.reason_text || d.reason, false];
        };
        return wrap(T('Диски и RAID'), null, html`
          ${!info.installed ? html`<span style="font-size: 14px; color: #FCA5A5">${T('Мастер RAID не установлен: sudo ./install.sh')}</span>` : (!info.mdadm ? html`<span style="font-size: 14px; color: #FCA5A5">${T('Не установлен mdadm: sudo apt install mdadm')}</span>` : null)}
          <div class="rstrip" style=${'border-color: ' + strip[0] + '66; background: ' + strip[0] + '14'}>
            <span class="rled" style=${'background: ' + strip[0]}></span><span style="flex: 1">${strip[1]}</span>
          </div>
          <div data-nav-row style=${'display: grid; grid-template-columns: repeat(' + (sm ? 3 : 2) + ', minmax(0, 1fr)); gap: 20px; flex: none'}>
            ${offline ? html`
            <button class="rcard sel" disabled=${!info.installed} data-autofocus="true" onClick=${() => this.raidStart()} style="min-height: 190px">
              <span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>
              <span style="font: 800 24px Manrope, sans-serif">${down ? T('Запустить массив') : gone ? T('Подключить массив') : T('Подключить медиатеку')}</span>
              <span style="font-size: 16px">${down ? T('Массив заработает без недостающего диска и подключится.') : T('Проверьте, что диски подключены, и повторите подключение.')}</span>
              ${sub(T('Приложения перезапустятся. На дисках ничего не стирается.'))}
              ${err}
            </button>` : html`
            <button class=${'rcard' + (repl ? ' sel' : '')} disabled=${!repl || !info.installed} data-autofocus=${repl ? 'true' : null} onClick=${() => repl && this.raidAskAdd(repl.array, repl.disk)} style="min-height: 190px">
              ${repl ? html`<span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>` : null}
              <span style="font: 800 24px Manrope, sans-serif">${T('Заменить диск')}</span>
              ${repl ? html`
                <span style="font-size: 16px">${choice > 1 ? T('Подходящих дисков: {n}. Выберите на следующем шаге.', { n: choice }) : T('Найден новый диск {d} · {m} · {s}', { d: replDisk.name, m: replDisk.model || T('Диск'), s: dsize(replDisk) })}</span>
                <div style="display: flex; gap: 12px; align-items: center">
                  <span style="display: inline-flex; align-items: center; gap: 8px; padding: 6px 12px; border-radius: 12px; border: 1px solid rgba(255,255,255,.14); background: #0A0B0F; font-size: 15px"><span class="rled" style=${'background: ' + GREEN}></span>${(srcM ? srcM.disk : '?') + ' · ' + T('в массиве')}</span>
                  <span style="color: #8B98A7">→</span>
                  <span style="display: inline-flex; align-items: center; gap: 8px; padding: 6px 12px; border-radius: 12px; border: 1px solid #4ADE80; background: #0A0B0F; font-size: 15px"><span class="rled" style=${'background: ' + GREEN}></span>${replDisk.name + ' · ' + T('новый')}</span>
                </div>
                ${sub(T('Данные скопируются с {s}, сервером можно пользоваться.', { s: srcM ? srcM.disk : '' }))}`
              : html`${sub(deg ? T('Нового диска пока нет. Вставьте диск (без горячей замены сначала выключите сервер), он появится здесь.') : arrays.length ? T('Все массивы работают нормально, заменять нечего.') : T('Массива RAID пока нет, заменять нечего.'))}`}
            </button>`}
            <button class="rcard" disabled=${!canCreate} onClick=${() => this.setState({ raidStep: 'pick', raidSel: [], raidErr: '' })} style="min-height: 190px">
              ${!offline && !repl && canCreate && (lost || !arrays.length) ? html`<span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>` : null}
              <span style="font: 800 24px Manrope, sans-serif">${T('Создать новый массив')}</span>
              <span style="font-size: 16px">${T('RAID 1, 5, 6 или 10 на свободных дисках')}</span>
              ${extra && canCreate ? sub(T('Дополнительный массив в своей папке. Медиатека останется как есть.')) : null}
              ${canCreate ? sub(T('Свободных дисков: {n}', { n: free.length }), BLUE) : html`<span style="font-size: 14px; line-height: 1.4; color: #FFE600">${T('Нужно минимум 2 свободных диска, сейчас свободно: {n}', { n: free.length })}</span>`}
              ${sub(T('Вставьте ещё диск (без горячей замены сначала выключите сервер).'))}
            </button>
            ${sm ? html`
            <button class="rcard" aria-haspopup="dialog" onClick=${() => this.openSmart()} style="min-height: 190px">
              <span style="font: 800 24px Manrope, sans-serif">${T('Здоровье дисков')}</span>
              <span style=${'font-size: 16px; color: ' + healthColor(sm.stale ? '' : sm.level)}>● ${sm.stale ? T('нет свежих данных') : healthWord(sm.level)}</span>
              ${smBad.length ? smBad.map(d => sub(d.name + ' · ' + d.model + ': ' + d.problems.map(p => this.smartProblem(p)).join(', '), healthColor(d.level))) : sub(T('Проверено дисков: {n}', { n: sm.disks.length }))}
              ${sub(T('Проверено {n} мин назад', { n: Math.round(sm.age / 60) }))}
            </button>` : null}
          </div>
          ${extras.length ? html`<div class="rtbl">
            <div class="rtr th" style=${xcols}><span>${T('Дополнительный массив')}</span><span>${T('Занято')}</span><span>${T('Папка')}</span><span>${T('В медиатеке')}</span><span></span><span></span></div>
            ${extras.map(x => html`<div class="rtr" data-nav-row key=${x.name} style=${xcols + '; min-height: 52px'}>
              <span style="font-weight: 600">${x.name}</span><span>${x.total ? hdd(x.used) + ' / ' + hdd(x.total) : '—'}</span><span style="color: #8B98A7">${x.mount}</span>
              <span style="display: flex; align-items: center; gap: 8px"><span class="rled" style=${'background: ' + (!x.online || (x.link && !x.linked) ? YELLOW : x.linked ? GREEN : '#6B7785')}></span>${!x.online ? T('не подключён') : x.linked ? T('показан') : x.link ? T('не подключён') : T('нет')}</span>
              <button class="btn" disabled=${!x.online} onClick=${() => { this.closeRaid(); window.SlimhubFiles.open(this, x.name); }}>${T('Открыть')}</button>
              <button class="btn" disabled=${!x.online || !!info.media_offline} onClick=${() => this.raidMedia(x.name, !x.link)}>${x.link ? T('Убрать из медиатеки') : T('Показать в медиатеке')}</button></div>`)}</div>
            ${info.jellyfin && info.jellyfin.state === 'error' ? sub(T('Фильмотека: {x}', { x: info.jellyfin.error }), YELLOW) : null}
            ${offline ? null : err}` : null}
          <div class="rtbl">
            <div class="rtr th" style=${cols}><span>${T('Порт')}</span><span>${T('Диск')}</span><span>${T('Модель · объём')}</span><span>${T('Серийный № (на наклейке)')}</span><span>${T('Состояние')}</span><span>${T('Здоровье')}</span></div>
            ${disks.map(d => { const st = stateOf(d); return html`
              <div class=${'rtr' + (st[2] ? ' bad' : '')} style=${cols}>
                <span style=${'font-weight: 600; color: ' + (st[2] ? '#FCA5A5' : '#E6EDF3')}>${port(d)}</span>
                <span style=${st[2] ? 'font-weight: 600; color: #FCA5A5' : ''}>${d.name}</span>
                <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${(d.model || '—') + ' · ' + dsize(d)}</span>
                <span style=${st[2] ? 'font-weight: 600; color: #FCA5A5' : 'color: #8B98A7'}>${d.serial || '—'}</span>
                <span title=${d.smart_text || null} style=${'display: flex; align-items: center; gap: 8px; ' + (st[2] ? 'font-weight: 600; color: #FCA5A5' : '')}><span class="rled" style=${'background: ' + (st[0] === GREY ? '#6B7785' : st[0])}></span><span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${st[1]}</span></span>
                <span style=${'color: ' + healthColor((healthOf(d.name) || {}).level)}>${healthOf(d.name) ? healthWord(healthOf(d.name).level) : '—'}</span>
              </div>`; })}
          </div>
          <div data-nav-row style="display: flex; justify-content: flex-end; margin: auto 0 14px">${btn(T('Закрыть'), 'btn', close, false, !repl && !offline)}</div>`);
      }

      // ---------- создание: выбор дисков ----------
      if (step === 'pick') {
        const free = disks.filter(d => d.eligible), rest = disks.filter(d => !d.eligible), picked = s.raidSel.map(byName);
        const total = picked.reduce((x, d) => x + d.size, 0);
        return wrap(T('Новый массив'), stepper(CREATE, 0), html`
          ${sub(T('Отметьте диски нового массива. Диски одного размера используются полностью.'))}
          <div data-nav-row style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px; flex: none">
            ${free.map(d => html`
              <button class=${'rcard' + (s.raidSel.includes(d.name) ? ' sel' : '')} onClick=${() => this.raidTogglePick(d.name)} style="min-height: 176px">
                <span class="rchk"></span>
                <span style="font-weight: 600; font-size: 18px">${d.name}</span>
                <span style="font-size: 14px; color: #8B98A7">${d.model || T('Диск')}</span>
                <span style="font-size: 14px; color: #8B98A7">${port(d)}${d.serial ? ' · ' + d.serial : ''}</span>
                <span style="font: 700 26px Manrope, sans-serif">${dsize(d)}</span>
                ${d.smart && d.smart.length ? sub(T('⚠ признаки износа: {x}', { x: d.smart_text }), '#FCA5A5')
                  : d.has_data && d.has_data.length ? sub(T('⚠ есть данные: {x}. Будут стёрты', { x: d.has_data.join(', ') }), YELLOW) : sub(T('чистый'), '#86EFAC')}
              </button>`)}
          </div>
          ${rest.map(d => html`<div style="display: flex; align-items: center; gap: 18px; padding: 10px 16px; border-radius: 14px; border: 1px solid rgba(255,255,255,.08); opacity: .75; flex: none"><span style="font-weight: 600">${d.name}</span><span style="color: #8B98A7; font-size: 14px">${(d.model || '') + ' · ' + dsize(d)}</span><span style="color: #8B98A7; font-size: 14px; margin-left: auto">${T('недоступен: {x}', { x: d.reason_text || d.reason })}</span></div>`)}
          ${err}
          ${foot(html`<button class="btn" data-autofocus="true" aria-disabled=${picked.length < 2 ? 'true' : null}
              onClick=${() => picked.length < 2 ? this.setState({ raidErr: T('Выберите минимум 2 диска') }) : this.raidToLevels()}
              style=${'flex: none; height: 56px; padding: 0 28px; font-size: 18px' + (picked.length < 2 ? '; opacity: .5' : '')}>${T('Далее')}</button>`,
            html`<span style="font: 700 22px Manrope, sans-serif">${T('Выбрано {n}', { n: picked.length })}</span><span style="color: #8B98A7; font-size: 16px; margin-left: 14px">${picked.length ? T('{x} суммарно', { x: hdd(total) }) : ''}</span>`)}`);
      }

      // ---------- создание: уровень ----------
      if (step === 'level') {
        const plan = s.raidPlan || { levels: [] }, n = s.raidSel.length;
        const DIAG = { '1': [['d', 'm', 'm'], ['d', 'm', 'm']], '5': [['d', 'd', 'p'], ['d', 'p', 'd'], ['p', 'd', 'd']], '6': [['d', 'd', 'p', 'p'], ['d', 'p', 'p', 'd']], '10': [['d', 'm', 'd', 'm'], ['d', 'm', 'd', 'm']] };
        const DESC = { '1': T('зеркало: диски хранят одно и то же'), '5': T('данные и чётность по всем дискам'), '6': T('две чётности'), '10': T('зеркала, объединённые вместе') };
        const NOTE = { '1': T('надёжно, но места меньше'), '5': T('золотая середина для дома'), '6': T('максимум надёжности из четырёх'), '10': T('быстро и надёжно, места вдвое меньше') };
        const diag = l => html`<div style=${'display: grid; gap: 5px; margin: 4px 0; grid-template-columns: repeat(' + DIAG[l][0].length + ', 20px)'}>${DIAG[l].flat().map(c => html`<div class=${'rblk' + (c === 'p' ? ' p' : c === 'm' ? ' m' : '')}></div>`)}</div>`;
        const why = l => l.reason === 'too_few_disks' ? T('нужно минимум {n} диска(ов)', { n: l.min }) : (l.reason === 'too_many_disks' ? T('для этого уровня слишком много дисков') : T('диск недоступен'));
        const lg = (c, t) => html`<span><span style=${'display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 7px; vertical-align: -1px; background: ' + c}></span>${t}</span>`;
        return wrap(T('Новый массив'), stepper(CREATE, 1), html`
          <div style="display: flex; justify-content: space-between; align-items: center; flex: none">
            ${sub(T('Дисков: {n}. Выберите, что важнее: объём или надёжность.', { n }))}
            <div style="display: flex; gap: 22px; font-size: 14px; color: #8B98A7">${lg('#4ADE80', T('данные'))}${lg('#F4A261', T('защита (чётность)'))}${lg('#60A5FA', T('копия'))}</div>
          </div>
          <div data-nav-row style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px; flex: none; margin-top: 8px">
            ${plan.levels.map(l => html`
              <button class=${'rcard' + (s.raidLevel === l.level ? ' sel' : '')} disabled=${!l.ok} onClick=${() => this.setState({ raidLevel: l.level }, () => this.raidFocus())} style="min-height: 300px">
                ${s.raidRec === l.level && l.ok ? html`<span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>` : null}
                <span style="font: 800 24px Manrope, sans-serif">${lvlName(l.level)}</span>
                ${sub(DESC[l.level])}
                ${diag(l.level)}
                <span style="font: 800 32px Manrope, sans-serif">${l.ok ? hdd(l.capacity) : '—'}</span>
                ${l.ok ? html`<span style="font-size: 15px">${T('можно потерять дисков: {n}', { n: l.tolerance })}</span>${sub(NOTE[l.level])}` : html`<span style="font-size: 14px; line-height: 1.4; color: #FFE600">${why(l)}</span>`}
              </button>`)}
          </div>
          ${plan.uneven ? sub(T('Диски разного размера: лишнее место на больших дисках не используется ({x}).', { x: hdd(plan.wasted) }), YELLOW) : null}
          ${err}
          ${foot(btn(T('Далее'), 'btn', () => this.setState({ raidStep: 'confirm', raidErr: '' }), !s.raidLevel, true))}`);
      }

      // ---------- создание: подтверждение ----------
      if (step === 'confirm') {
        const lv = ((s.raidPlan || {}).levels || []).find(l => l.level === s.raidLevel) || {}, chosen = s.raidSel.map(byName);
        const extra = this.raidExtra(info), shown = s.raidShow !== false, name = (info && info.next_extra) || 'raid2';
        const opt = (on, label) => html`<button class="btn" role="radio" aria-checked=${shown === on ? 'true' : 'false'} onClick=${() => this.setState({ raidShow: on })} style="display: inline-flex; align-items: center; justify-content: space-between; gap: 14px">${label}</button>`;
        return wrap(T('Новый массив'), stepper(CREATE, 2), html`
          <div style="display: flex; gap: 32px; flex: 1; min-height: 0">
            <div class="rpanel" style="flex: 1">
              <span style="font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: #8B98A7">${T('Что получится')}</span>
              <div class="rkv"><span style="color: #8B98A7">${T('Уровень')}</span><span style="font-weight: 600">${lvlName(s.raidLevel)}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Объём')}</span><span style="font-weight: 600">${hdd(lv.capacity || 0)}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Надёжность')}</span><span style="font-weight: 600">${T('переживёт отказ дисков: {n}', { n: lv.tolerance || 0 })}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Файловая система')}</span><span style="font-weight: 600">ext4</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Папка')}</span><span style="font-weight: 600">${extra ? '/srv/' + name : info ? info.mount : ''}</span></div>
              ${extra ? html`<div class="rkv" data-nav-row style="align-items: center"><span style="color: #8B98A7">${T('Показывать в медиатеке')}</span><span role="radiogroup" style="display: flex; gap: 10px">${opt(true, T('Да'))}${opt(false, T('Нет'))}</span></div>
                ${sub(shown ? T('Приложения и Фильмотека увидят массив как папку {x}. Приложения Runtipi один раз перезапустятся.', { x: 'media/data/' + name }) : T('Массив будет виден в «Файлах», сетевых папках и резервных копиях. Приложения не перезапускаются.'))}`
              : sub(T('Файлы из этой папки перенесутся на массив, приложения Runtipi перезапустятся на несколько секунд.'))}
              ${info && info.fstab_stale ? sub(T('Прежнего диска медиатеки в сервере нет: его строка в /etc/fstab будет отключена. Данные на самом диске не изменятся.'), YELLOW) : null}
            </div>
            <div class="rpanel" style="width: 470px; flex: none; border-color: rgba(248,113,113,.4)">
              <span style="font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: #F87171">${T('Будет безвозвратно стёрто')}</span>
              ${chosen.map(d => html`<div style="display: flex; align-items: center; gap: 12px; padding: 10px 14px; border-radius: 12px; background: rgba(248,113,113,.08); border: 1px solid rgba(248,113,113,.28); font-size: 15px">
                <span style="font-weight: 600">${d.name}</span><span style="color: #8B98A7">${(d.model || '') + ' · ' + dsize(d) + ' · ' + port(d)}</span>
                <span style=${'margin-left: auto; font-size: 13px; color: ' + (d.has_data && d.has_data.length ? YELLOW : '#86EFAC')}>${d.has_data && d.has_data.length ? T('⚠ данные: {x}', { x: d.has_data.join(', ') }) : T('пустой')}</span></div>`)}
              ${err}
            </div>
          </div>
          ${foot(btn(T('Создать RAID и стереть диски'), 'btn', () => this.raidStartCreate(), false, true))}`);
      }

      // ---------- замена: подтверждение ----------
      if (step === 'addConfirm') {
        const t = s.raidTarget || {}, arr = arrays.find(a => a.name === t.array) || {}, nd = byName(t.disk);
        const srcM = (arr.members || []).find(m => m.in_sync), sd = byName(srcM ? srcM.disk : '');
        const cand = ((info && info.replace) || []).filter(x => x.array === t.array).map(x => byName(x.disk)), dirty = (nd.has_data || []).length > 0;
        const mins = arr.size ? Math.max(5, Math.round(arr.size / 120e6 / 60)) : null;
        const tile = (d, c, note) => html`<div style=${'width: 310px; border-radius: 20px; padding: 18px 20px; display: flex; flex-direction: column; gap: 6px; background: #111318; border: ' + (c === GREEN ? '2px solid #4ADE80' : '1px solid rgba(255,255,255,.12)')}>
          <div style="display: flex; align-items: center; font-weight: 600; font-size: 18px"><span class="rled" style=${'background: ' + GREEN + '; margin-right: 8px'}></span>${d.name}</div>
          <span style="font-size: 14px; color: #8B98A7">${(d.model || '') + ' · ' + dsize(d)}</span>
          <span style="font-size: 14px; color: #8B98A7">${port(d)}${d.serial ? ' · ' + T('сер. № {x}', { x: d.serial }) : ''}</span>
          <span style="font-size: 14px; color: #86EFAC">${note}</span></div>`;
        const stp = (n, t1, t2) => html`<div style="display: flex; gap: 16px; align-items: flex-start"><span class="rdot" style="flex: none">${n}</span><div><div style="font-weight: 600; font-size: 17px">${t1}</div><div style="color: #8B98A7; font-size: 14px; margin-top: 3px; line-height: 1.4">${t2}</div></div></div>`;
        return wrap(T('Замена диска'), stepper(ADD, 1), html`
          <div style="display: flex; gap: 40px; flex: 1; min-height: 0">
            <div style="display: flex; flex-direction: column; gap: 14px; flex: none">
              <span style="font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: #8B98A7">${T('Массив {a}', { a: t.array })} · ${lvlName(arr.level || '')}</span>
              ${tile(sd, null, T('источник данных'))}
              <div style="text-align: center; color: #8B98A7; font-size: 26px">↓</div>
              ${tile(nd, GREEN, T('получит копию'))}
            </div>
            <div style="flex: 1; display: flex; flex-direction: column; gap: 20px; padding-top: 4px">
              <span style="font: 700 26px Manrope, sans-serif; line-height: 1.25">${T('Добавить {d} в массив {a}?', { d: t.disk, a: t.array })}</span>
              ${cand.length > 1 ? html`<div role="radiogroup" aria-label=${T('Новый диск')} style="display: flex; flex-direction: column; gap: 8px">
                ${cand.map(d => html`<button class="btn" role="radio" key=${d.name} aria-checked=${d.name === t.disk ? 'true' : 'false'} onClick=${() => this.setState({ raidTarget: { array: t.array, disk: d.name }, raidErr: '', raidForce: false })}
                  style="display: flex; align-items: center; justify-content: space-between; gap: 16px"><span>${d.name} · ${d.model || '—'} · ${dsize(d)}${d.serial ? ' · ' + d.serial : ''}</span>
                  <span style=${'font-size: 14px; color: ' + (d.has_data && d.has_data.length ? YELLOW : GREY)}>${d.has_data && d.has_data.length ? T('есть данные') : T('пустой')}</span></button>`)}</div>` : null}
              ${stp(1, T('Диск проверяется и очищается'), T('Проверка SMART. Всё, что на {d} было, будет стёрто.', { d: t.disk }))}
              ${dirty ? html`<div class="rpanel" style="flex: none; padding: 14px 20px"><span style=${'font-size: 16px; line-height: 1.45; color: ' + YELLOW}>${T('На диске {d} есть данные: {x}. Они будут безвозвратно стёрты.', { d: nd.name, x: nd.has_data.map(x => (x === 'linux_raid_member' ? T('часть другого RAID') : x === 'partition' ? T('разделы') : x)).join(', ') })}</span></div>` : null}
              ${stp(2, T('Данные копируются с {s}', { s: sd.name }), (mins ? T('Примерно {t}. ', { t: etaText(mins * 60) }) : '') + T('Файлы остаются доступными, сервером можно пользоваться.'))}
              ${stp(3, T('Защита возвращается'), T('Когда копирование закончится, массив снова переживёт отказ диска.'))}
              ${err}
            </div>
          </div>
          ${foot(s.raidForce ? btn(T('Всё равно добавить'), 'btn', () => this.raidStartAdd(true), false, true) : btn(dirty ? T('Стереть диск и добавить') : T('Добавить в массив'), 'btn', () => this.raidStartAdd(false), false, true))}`);
      }

      // ---------- выполнение и результат (общий для создания и замены) ----------
      const isAdd = job ? job.kind === 'add' : s.raidFlow === 'add';
      const isMedia = !!job && job.kind === 'media', isStart = !!job && (job.kind === 'start' || isMedia);
      const names = isAdd ? ADD : CREATE, steps = (job && job.steps) || [];
      const done = steps.filter(x => x.status === 'ok').length, total = steps.length || 1;
      const cur = steps.find(x => x.status === 'run');
      const finished = job && job.state === 'done', failed = job && job.state === 'error';
      const stIdx = finished ? names.length : names.length - 1;
      const jf = info && info.jellyfin;
      const jfLine = !jf ? null : html`<div class="rpanel">${sub(jf.state === 'run' ? T('Добавляю папки массива в медиатеки Jellyfin…') : jf.state === 'ok' ? T('Папки movies, tv и music этого массива добавлены в медиатеки Jellyfin.') : jf.error, jf.state === 'error' ? YELLOW : null)}</div>`;
      const res = (job && job.result) || {}, arr = arrays.find(a => a.name === res.array);
      const title = isMedia ? T('Массив и медиатека') : isStart ? T('Запуск массива') : isAdd ? T('Замена диска') : T('Новый массив'), top = isStart ? null : stepper(names, stIdx);
      if (finished && isStart) {
        const left = arrays.find(a => a.degraded && !a.recovering);
        return wrap(title, null, html`
          <div style="display: flex; align-items: center; gap: 20px; flex: none">
            <span style="flex: none; width: 60px; height: 60px; border-radius: 50%; background: #4ADE80; color: #06210F; display: flex; align-items: center; justify-content: center; font: 800 32px Manrope, sans-serif">✓</span>
            <div><div style="font: 800 28px Manrope, sans-serif">${isMedia ? (res.linked ? T('Массив {x} показан в медиатеке', { x: res.name }) : T('Массив {x} убран из медиатеки', { x: res.name }))
                : (res.mounts || []).length && !res.mounts.includes(info && info.mount) ? T('Массив подключён') : T('Медиатека подключена')}</div>
              <div style="color: #8B98A7; font-size: 16px; margin-top: 4px">${isMedia && !res.linked ? T('Файлы остались на массиве, в «Файлах» и сетевых папках он доступен.') : T('Приложения Runtipi перезапущены и видят файлы.')}</div></div>
          </div>
          ${isMedia && res.linked ? jfLine : null}
          ${left ? html`<div class="rpanel">${sub(T('Массив {a} работает на {x} из {y} дисков, данные без защиты. Проверьте кабель недостающего диска или вставьте новый.', { a: left.name, x: left.active, y: left.raid_disks }), YELLOW)}</div>` : null}
          <div data-nav-row style="display: flex; justify-content: flex-end; margin: auto 0 14px">${btn(T('Готово'), 'btn go', close, false, true)}</div>`);
      }
      if (finished) {
        const rebuild = arr && arr.recovering, starting = !rebuild && arr && arr.degraded;
        return wrap(title, stepper(names, stIdx), html`
          <div style="display: flex; align-items: center; gap: 20px; flex: none">
            <span style="flex: none; width: 60px; height: 60px; border-radius: 50%; background: #4ADE80; color: #06210F; display: flex; align-items: center; justify-content: center; font: 800 32px Manrope, sans-serif">✓</span>
            <div><div style="font: 800 28px Manrope, sans-serif">${isAdd ? T('Диск {d} добавлен в массив {a}', { d: res.disk, a: res.array }) : res.extra ? T('Массив {x} создан и подключён', { x: res.extra }) : T('Массив {a} создан и подключён', { a: res.array })}</div>
              <div style="color: #8B98A7; font-size: 16px; margin-top: 4px">${isAdd ? T('Дальше всё идёт само, сервером можно пользоваться как обычно.') : res.extra ? (res.linked ? T('Приложения Runtipi перезапущены и видят его в медиатеке.') : T('Он доступен в «Файлах», сетевых папках и резервных копиях.')) : T('Приложения Runtipi перезапущены и уже видят новую папку медиатеки.')}</div></div>
          </div>
          ${res.link_message ? html`<div class="rpanel">${sub(T('Показать массив в медиатеке не удалось: {x}', { x: res.link_message }), YELLOW)}</div>` : res.linked ? jfLine : null}
          <div style="display: flex; gap: 24px; flex: none">
            ${isAdd ? null : html`<div class="rpanel" style="flex: 1">
              <div class="rkv"><span style="color: #8B98A7">${T('Уровень')}</span><span style="font-weight: 600">${lvlName(res.level)} · ${T('дисков: {n}', { n: (res.disks || []).length })}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Объём')}</span><span style="font-weight: 600">${hdd(res.capacity || 0)}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Файловая система')}</span><span style="font-weight: 600">ext4</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Папка')}</span><span style="font-weight: 600">${res.mount}</span></div></div>`}
            <div class="rpanel" style="flex: 1">
              <div style="display: flex; justify-content: space-between; align-items: baseline"><span style="font: 700 20px Manrope, sans-serif">${isAdd ? T('Перестройка массива') : T('Первоначальная синхронизация')}</span>
                <span style="font: 800 26px Manrope, sans-serif">${rebuild ? Math.round(arr.progress || 0) + ' %' : (starting ? '…' : '100 %')}</span></div>
              ${bar(rebuild ? arr.progress : (starting ? 2 : 100))}
              ${sub(rebuild ? (arr.eta ? T('Осталось около {t}. ', { t: etaText(arr.eta) }) : '') + T('Идёт в фоне, сервером можно пользоваться. Полная защита появится, когда копирование закончится.') : (starting ? T('Перестройка начинается…') : T('Готово.')))}
            </div>
          </div>
          <div data-nav-row style="display: flex; justify-content: flex-end; margin: auto 0 14px">${btn(T('Готово'), 'btn go', close, false, true)}</div>`);
      }
      if (failed) {
        return wrap(title, top, html`
          <div style="display: flex; align-items: center; gap: 20px; flex: none">
            <span style="flex: none; width: 60px; height: 60px; border-radius: 50%; border: 2px solid #F87171; color: #F87171; display: flex; align-items: center; justify-content: center; font: 800 30px Manrope, sans-serif">✕</span>
            <div style="font: 800 26px Manrope, sans-serif">${T('Не получилось')}</div>
          </div>
          <div class="rpanel" style="border-color: rgba(248,113,113,.4)"><span style="font-size: 16px; color: #FCA5A5; line-height: 1.5">${job.message || T('ошибка')}</span>
            ${job.kind === 'create' ? sub(T('Создание отменено. Файлы медиатеки остались на прежнем месте, приложения работают.')) : null}</div>
          <div class="rpanel" style="gap: 0">${steps.map(x => html`<div class="rrow" style=${'opacity: ' + (x.status === 'wait' ? '.55' : '1')}><span class=${'rdot ' + (x.status === 'ok' ? 'ok' : x.status === 'error' ? 'err' : x.status === 'run' ? 'run' : '')}>${x.status === 'ok' ? '✓' : x.status === 'error' ? '✕' : ''}</span>${stepNames[x.id] || x.id}</div>`)}</div>
          <div data-nav-row style="display: flex; justify-content: flex-end; margin: auto 0 14px">${btn(T('Закрыть'), 'btn', close, false, true)}</div>`);
      }
      // идёт выполнение
      return wrap(title, top, html`
        <div style="display: flex; gap: 64px; align-items: flex-start; padding-top: 6px; flex: none">
          <div style="flex: none; width: 280px; display: flex; flex-direction: column; align-items: center; gap: 18px">
            <div style="position: relative; width: 240px; height: 240px">
              <svg width="240" height="240" viewBox="0 0 260 260" aria-hidden="true"><circle cx="130" cy="130" r="112" fill="none" stroke="rgba(255,255,255,.1)" stroke-width="16"/>
                <circle cx="130" cy="130" r="112" fill="none" stroke="#4ADE80" stroke-width="16" stroke-linecap="round" stroke-dasharray="704" stroke-dashoffset=${704 * (1 - done / total)} transform="rotate(-90 130 130)" style="transition: stroke-dashoffset .6s"/></svg>
              <div style="position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center"><span style="font: 800 50px Manrope, sans-serif">${T('{a} из {b}', { a: done, b: total })}</span><span style="color: #8B98A7; font-size: 15px">${T('шагов')}</span></div>
            </div>
            ${cur ? null : html`<span style="font-size: 17px; text-align: center; line-height: 1.4">${T('Запускаю…')}</span>`}
          </div>
          <div style="flex: 1; display: flex; flex-direction: column">
            ${steps.map(x => html`<div class="rrow" style=${'font-weight: ' + (x.status === 'run' ? 600 : 400) + '; opacity: ' + (x.status === 'wait' ? '.55' : '1')}><span class=${'rdot ' + (x.status === 'ok' ? 'ok' : x.status === 'run' ? 'run' : '')}>${x.status === 'ok' ? '✓' : ''}</span>${stepNames[x.id] || x.id}</div>`)}
            ${isStart ? null : html`<div class="rpanel" style="margin-top: 18px; gap: 10px">
              <span style="font-weight: 600; font-size: 16px">${isAdd ? T('Копирование данных на новый диск') : T('Синхронизация дисков')}</span>
              ${bar(0)}${sub(T('Начнётся после подключения и пойдёт в фоне.'))}
            </div>`}
          </div>
        </div>
`);
    },
  });
})();
