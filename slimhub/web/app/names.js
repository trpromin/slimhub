/* Slimhub — лаунчер. Устройства: раздел в Настройках → Пульт и ввод, профиль устройства (имена, выход звука, питание,
   команды пульта) и голосовые экраны. Список ведёт devices.py, имена — devnames.py, кнопки и команды — irblaster.py.
   Слова, которые помощник запомнил при выборе из списка (outNames, btNames), показываются именами в профиле.
   Методы компонента App (см. app.js) и window.SlimhubNames для voice.js. */
(function () {
  'use strict';
  const { html, S, T, GREEN, YELLOW, focusEl, visibleFocusables } = window.SlimhubUI;

  const MAX = 5;
  const ERRORS = {
    name_empty: 'Введите имя.', name_reserved: 'Это слово уже занято голосовыми командами.',
    name_dup: 'Это имя уже носит «{x}».', name_many: 'Не больше пяти имён на устройство.',
    name_last: 'Это единственное имя своего устройства: удалить его нельзя.', name_unknown: 'Устройство не найдено.',
    bl_dup: 'Устройство с таким названием уже есть.', bl_reserved: 'Это слово уже занято голосовыми командами.',
    bl_name: 'Введите имя.', bl_many: 'Слишком много устройств.', bl_none: 'Broadlink не отвечает.',
    bl_locked: 'RM4 mini заблокирован и не принимает команды.', bl_timeout: 'Сигнал не получен.',
    no_lib: 'Не установлена библиотека Broadlink. Запустите на сервере: sudo ./install.sh', no_codes: 'Кнопки пульта не записаны.',
    cmd_name: 'Введите название.', cmd_dup: 'Фраза уже используется.', cmd_many: 'Слишком много команд.', cmd_time: 'Неверное время.'
  };
  const errText = r => T(ERRORS[r && r.code] || 'Команда не выполнена.', { x: (r && r.owner) || '' });
  const sysName = d => (d.kind === 'cec' || d.kind === 'out' ? T(d.sys) : d.sys);
  const title = d => d.names[0] || sysName(d);
  const TYPES = { tv: 'Телевизор', monitor: 'Монитор', receiver: 'Ресивер или усилитель', other: 'Другое (ИК-пульт)', bt: 'Bluetooth', out: 'Выход звука' };
  const DEF_NAME = { tv: 'Телевизор', monitor: 'Монитор', receiver: 'Ресивер', other: '' };
  const METHOD = { auto: 'Автоматически', cec: 'HDMI-CEC', ddc: 'DDC/CI', dpms: 'Гасить выход', denon: 'Denon, Marantz', yamaha: 'Yamaha', onkyo: 'Onkyo, Pioneer', broadlink: 'Broadlink (ИК-пульт)', command: 'Своя команда', none: 'Не управлять' };
  const SLOTS = ['tv', 'monitor', 'receiver'];
  const kindName = d => T(TYPES[d.type] || TYPES.other);
  const low = x => String(x).toLowerCase().replace(/ё/g, 'е').trim();
  const cap = x => x.charAt(0).toUpperCase() + x.slice(1);
  // для голосовых экранов: убранные из списка телевизор или ресивер не предлагаются
  const load = () => S.call('devNames', {}).then(r => (r && r.ok ? r.devices.filter(d => d.listed || d.kind === 'bt' || d.kind === 'out') : []));
  const btMac = id => { const m = /bluez_output\.([0-9A-Fa-f_]{17})/.exec(String(id)); return m ? m[1].replace(/_/g, ':').toUpperCase() : ''; };
  const binding = row => (btMac(row.id) ? 'bt:' + btMac(row.id) : row.id);
  const save = (device, names) => S.call('devNames', { action: 'set', device, names });
  const subtitle = d => [...[d.sys && d.names.length ? sysName(d) : '', kindName(d)].filter(x => x && low(x) !== low(title(d))), d.names.length > 1 ? T('ещё: {x}', { x: d.names.slice(1).join(', ') }) : ''].filter(Boolean).join(' · ');

  // ---------- голосовые экраны (рисует voice.js, step = 'names') ----------
  const show = (app, ui, seq, patch) => {
    ui.devShow(app, seq, Object.assign({ step: 'names' }, patch));
    setTimeout(() => {
      const root = app.modalRoot('vcOpen'), el = root && (root.querySelector('[data-autofocus]') || visibleFocusables(root)[0]);
      if (el) focusEl(el);
    }, 60);
  };
  // Экран задал вопрос: следующая фраза — ответ на него, а не команда (служба голоса тоже это знает)
  const expect = (app, ctx) => {
    app.vcNames = ctx;
    S.call('voice', { action: 'expect', data: { on: true } });
  };
  const row = d => ({ id: d.id, icon: d.icon, label: title(d), sub: subtitle(d) });

  async function run(app, ui, seq, cmd) {
    app.vcNames = null;
    const list = await load();
    if (!ui.devLive(app, seq)) return;
    const d = list.find(x => x.id === cmd.id);
    if (cmd.unknown) return pickDevice(app, ui, seq, cmd, list, T('Не знаю устройства «{w}»', { w: cmd.unknown }));
    if (!d) return pickDevice(app, ui, seq, cmd, list);
    if (cmd.op === 'add') return cmd.name ? apply(app, ui, seq, d, null, cmd.name) : askName(app, ui, seq, d, null);
    if (cmd.op === 'remove') {
      if (!d.names.length) return fail(app, ui, seq, T('Своих имён нет'), T('У «{x}» только штатное название, его удалить нельзя.', { x: sysName(d) }));
      const at = cmd.at != null ? cmd.at : d.names.length === 1 ? 0 : null;     // названо само имя или оно одно
      return at == null ? pickName(app, ui, seq, cmd, d) : remove(app, ui, seq, d, at);
    }
    if (!d.names.length) return cmd.name ? apply(app, ui, seq, d, null, cmd.name) : askName(app, ui, seq, d, null);
    const at = cmd.at != null ? cmd.at : d.names.length === 1 ? 0 : null;
    if (at == null) return pickName(app, ui, seq, cmd, d);
    return cmd.name ? apply(app, ui, seq, d, at, cmd.name) : askName(app, ui, seq, d, at);
  }
  function pickDevice(app, ui, seq, cmd, list, head) {
    const items = list.filter(d => cmd.op !== 'remove' || d.names.length > (d.own ? 1 : 0));
    expect(app, { kind: 'device', cmd: Object.assign({}, cmd, { unknown: '', at: null }) });
    show(app, ui, seq, { view: 'pick', title: head || T('Какому устройству?'),
      why: T('Выберите устройство или нажмите кнопку микрофона и назовите его.'), items: items.map(row),
      onPick: id => run(app, ui, seq, Object.assign({}, cmd, { id, at: null, unknown: '' })) });
  }
  function pickName(app, ui, seq, cmd, d) {
    show(app, ui, seq, { view: 'pick', title: cmd.op === 'remove' ? T('Какое имя удалить?') : T('Какое имя заменить?'),
      why: T('У «{x}» несколько имён.', { x: title(d) }),
      items: d.names.map((n, i) => ({ id: String(i), icon: d.icon, label: n, sub: i ? '' : T('главное') })),
      onPick: id => {
        const at = Number(id);
        if (cmd.op === 'remove') return remove(app, ui, seq, d, at);
        return cmd.name ? apply(app, ui, seq, d, at, cmd.name) : askName(app, ui, seq, d, at);
      } });
  }
  function askName(app, ui, seq, d, at) {
    expect(app, { kind: 'name', id: d.id, at });
    show(app, ui, seq, { view: 'wait', title: at == null ? T('Скажите имя для «{x}»', { x: title(d) }) : T('Скажите новое имя вместо «{x}»', { x: d.names[at] }) });
  }
  const fail = (app, ui, seq, head, why, retry) => show(app, ui, seq, { view: 'error', title: head, why, retry });
  async function change(app, ui, seq, d, names, head) {
    app.vcNames = null;
    const before = d.names, r = await save(d.id, names);
    if (!ui.devLive(app, seq)) return;
    if (!r || !r.ok) return fail(app, ui, seq, T('Имя не подходит'), errText(r), () => askName(app, ui, seq, d, null));
    const now = r.devices.find(x => x.id === d.id) || Object.assign({}, d, { names });
    show(app, ui, seq, { view: 'done', title: head, dev: now,
      undo: () => save(d.id, before).then(res => { ui.shut(app); app.notify(res && res.ok ? T('Изменение отменено') : errText(res)); }) });
  }
  function apply(app, ui, seq, d, at, name) {
    const names = d.names.slice();
    if (at == null) names.push(name); else names[at] = name;
    return change(app, ui, seq, d, names, at == null ? T('Добавил имя «{x}»', { x: name }) : T('«{a}» теперь «{b}»', { a: d.names[at], b: name }));
  }
  function remove(app, ui, seq, d, at) {
    if (d.own && d.names.length === 1) return fail(app, ui, seq, T('Это единственное имя'), T('Переименуйте устройство или удалите его целиком.'));
    return change(app, ui, seq, d, d.names.filter((x, i) => i !== at), T('Удалил имя «{x}»', { x: d.names[at] }));
  }
  // Ответ голосом на вопрос экрана
  async function answer(app, ui, text) {
    const ctx = app.vcNames, seq = ui.devSeq(app), said = String(text).trim();
    if (!ctx || /^(отмена|отменить|cancel|abbrechen)$/i.test(said)) { app.vcNames = null; return ui.close(app, false); }
    app.vcDevPhrase = said;
    ui.devShow(app, seq, { step: 'doing', text: T('Минутку…'), phrase: said });
    const list = await load();
    if (!ui.devLive(app, seq)) return;
    if (ctx.kind === 'name') {
      const d = list.find(x => x.id === ctx.id);
      return d ? apply(app, ui, seq, d, ctx.at, cap(said)) : ui.shut(app);
    }
    const r = await S.call('devNames', { action: 'find', text: said });
    if (!ui.devLive(app, seq)) return;
    if (r && r.device) return run(app, ui, seq, Object.assign({}, ctx.cmd, { id: r.device }));
    return pickDevice(app, ui, seq, ctx.cmd, list, T('Не знаю устройства «{w}»', { w: said }));
  }
  // «Выключи люстру»: такого нет. Фильм не ищется — предлагаем то, что выключается.
  async function unknown(app, ui, seq, cmd) {
    const list = (await load()).filter(d => d.kind === 'cec' || d.kind === 'ir');
    if (!ui.devLive(app, seq)) return;
    show(app, ui, seq, { view: 'pick', title: T('Не знаю устройства «{w}»', { w: cmd.word }),
      why: T('Что выключить? Чтобы назвать устройство так, скажите «назови устройство».'), items: list.map(row),
      onPick: id => {
        const d = list.find(x => x.id === id);
        ui.power(app, seq, { devices: [id], on: false, names: d.names.length ? { [id]: d.names[0] } : {} });
      } });
  }

  // ---------- своя команда устройства: «включи подсветку телевизора» ----------
  function sendCmd(app, ui, cmd, id, title) {
    S.call('voice', { action: 'close', data: { home: false, resume: true } });     // туда, где нажали кнопку микрофона
    ui.shut(app);
    S.call('irCmdSend', { device: cmd.device, cmd: id, on: cmd.on }).then(r =>
      app.notify(r && r.ok ? T(cmd.name) + ' · ' + title : errText(r)));
  }
  function command(app, ui, seq, cmd) { return sendCmd(app, ui, cmd, cmd.cmd, cmd.title); }
  // Устройство названо, а фраза незнакома: выбранной команде она запоминается
  function ask(app, ui, seq, cmd) {
    show(app, ui, seq, { view: 'pick', title: T('{x}: выберите команду', { x: T(cmd.name) }),
      why: T('Фраза «{w}» будет сохранена.', { w: cmd.said }),
      items: cmd.items.map(c => ({ id: c.id, icon: 'input', label: c.name, sub: '' })),
      onPick: id => S.call('irStatus', {}).then(st => {
        const list = st && st.ok ? ((st.devices[cmd.device] || st.custom.find(c => c.id === cmd.device) || {}).commands || []) : [];
        const found = list.find(c => c.id === id);
        if (found) S.call('irCmdEdit', { device: cmd.device, cmd: id, phrases: found.phrases.concat(cap(cmd.said)) }).then(r => app.devBroadlink(r));
        sendCmd(app, ui, cmd, id, (cmd.items.find(c => c.id === id) || {}).name || '');
      }) });
  }

  function render(app, ui, vc) {
    const { center, devScreen, devRow, btn, hints, warn } = ui;
    if (vc.view === 'pick') return devScreen(vc, vc.title, vc.why, vc.items.map((it, i) => devRow(it, i, () => vc.onPick(it.id), html``)), null, T('выбрать'));
    const mic = app.state.voice !== false;
    if (vc.view === 'wait') return center(null, '#fff', vc.title, T('Нажмите кнопку микрофона и скажите имя.'),
      [mic ? btn(T('Сказать'), () => ui.dictate('devname'), true) : null, btn(T('Отмена'), () => ui.close(app, false), !mic)], hints(['OK', T('нажать')]));
    if (vc.view === 'error') return center(warn, YELLOW, vc.title, vc.why,
      [vc.retry ? btn(T('Сказать другое'), vc.retry, true) : null, btn(T('Закрыть'), () => ui.close(app, false), !vc.retry)], hints(['OK', T('нажать')]));
    const d = vc.dev;
    return center(html`<svg width="80" height="80" viewBox="0 0 24 24" fill="none" stroke=${GREEN} stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12.5l3 3 5-6"/></svg>`, '#fff', vc.title,
      html`<span style="display: block; margin-bottom: 12px">${T('{x}: можно называть так', { x: d.sys ? sysName(d) : kindName(d) })}</span>
        <span style="display: flex; flex-wrap: wrap; gap: 8px; justify-content: center">${d.names.concat(d.sys ? sysName(d) : []).map(n => html`<span class="vchip">«${n}»</span>`)}</span>`,
      [btn(T('Готово'), () => ui.close(app, false), true), btn(T('Отменить'), vc.undo),
        btn(T('Профиль'), () => { ui.close(app, true); app.openNames(d.id); })], hints(['← →', T('выбор')], ['OK', T('нажать')]));
  }

  // ---------- раздел «Устройства» и профиль ----------
  const sysTitle = d => (d.sys ? sysName(d) : '');
  // Заведённые устройства, названные Bluetooth и выходы и те, чьё слово помощник запомнил
  function all(app) {
    const st = app.state, list = (st.devList || []).filter(d => d.listed).map(d => Object.assign({}, d, { learned: [] }));
    const learn = (pick, make, word) => {
      let d = list.find(pick);
      if (!d) {
        d = Object.assign({ names: [], output: '', own: false }, (st.devList || []).find(x => x.id === make.id) || make, { learned: [] });
        list.push(d);
      }
      const w = cap(word);
      if (!d.names.concat(sysTitle(d)).some(n => low(n) === low(w))) { d.names = d.names.concat(w); d.learned.push(w); }
    };
    Object.entries(st.outNames || {}).forEach(([w, v]) => {
      const mac = btMac(v.id), id = mac ? 'bt:' + mac : 'out:' + v.id;
      learn(d => d.output === (mac ? id : v.id) || d.id === id, { id, type: mac ? 'bt' : 'out', kind: mac ? 'bt' : 'out', sys: v.label }, w);
    });
    Object.entries(st.btNames || {}).forEach(([w, v]) => {
      const id = 'bt:' + v.mac;
      learn(d => d.output === id || d.id === id, { id, type: 'bt', kind: 'bt', sys: v.name }, w);
    });
    return list;
  }
  const dev = (app, id) => all(app).find(d => d.id === id);
  const mainName = d => (d ? d.names[0] || sysTitle(d) : '');

  // расписание команды
  const DAYS = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс'];
  const STATE = { cec: 'HDMI-CEC', ddc: 'DDC/CI', net: 'сеть' };
  const clock = t => String(t.h).padStart(2, '0') + ':' + String(t.m).padStart(2, '0');
  const daysText = days => {
    const k = days.slice().sort().join('');
    return k === '0123456' ? T('каждый день') : k === '01234' ? T('будни') : k === '56' ? T('выходные') : days.slice().sort().map(i => T(DAYS[i])).join(', ');
  };

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({
    devTitle(id) { return mainName(dev(this, id)) || T(DEF_NAME[id] || 'Устройство'); },
    // устройства, которыми можно управлять по питанию: Bluetooth и выходы звука — нет
    devChoices() { return all(this).filter(d => d.kind !== 'bt' && d.kind !== 'out').map(d => ({ id: d.id, name: mainName(d) || T(DEF_NAME[d.id] || 'Устройство') })); },
    namesLoad() {
      return S.call('devNames', {}).then(r => new Promise(done => {
        if (r && r.ok) this.setState({ devList: r.devices }, done); else done();
      }));
    },
    openNames(id) {
      this.idle = 0;
      const open = () => this.namesShow({ step: id ? 'dev' : 'type', dev: id || null, value: '', err: '', at: null, type: '', cmd: '' }, true);
      open();
      this.pwLoad();
      this.namesLoad();
      this.outsLoad();
    },
    // выходы звука: нужны для подписи закреплённого выхода и для выбора
    outsLoad() {
      return S.call('outputs', {}).then(r => { if (r && r.ok) this.setState({ devOuts: r.rows.filter(x => x.audioOk && !x.absent) }, () => this.namesShow({})); });
    },
    namesShow(patch, fresh, focus) {
      this.setState(s => ({ namesOpen: fresh ? patch : s.namesOpen && Object.assign({}, s.namesOpen, patch) }), () => setTimeout(() => {
        const root = this.modalRoot('namesOpen'), el = root && ((focus && root.querySelector(focus)) || root.querySelector('[data-autofocus]') || visibleFocusables(root)[0]);
        if (el) focusEl(el);
      }, 40));
    },
    // запись команды, начатая в окне, прерывается вместе с ним
    namesStop() {
      const o = this.state.namesOpen;
      if (o && o.step === 'cmdLearn' && !o.failed) S.call('irCancel', {});
      this.cmdSeq = (this.cmdSeq || 0) + 1;
    },
    namesClose() { this.namesStop(); this.setState({ namesOpen: null }); },
    namesBack() {
      const o = this.state.namesOpen;
      this.namesStop();
      if (o.step === 'dev' || o.step === 'type' || o.step === 'learned') return this.setState({ namesOpen: null });
      if (o.step === 'newName') return this.namesShow({ step: 'type', err: '' });
      if (o.step === 'phrase' || o.step === 'time') return this.namesShow({ step: 'cmd', err: '' });
      this.namesShow({ step: 'dev', err: '', at: null, cmd: '' });
    },
    // Список имён целиком: запомненные слова, которых в нём нет, забываются, свои имена уходят на сервер
    async devSaveNames(d, names, done) {
      const gone = d.learned.filter(w => !names.includes(w)).map(low);
      const mine = names.filter(n => !d.learned.includes(n)), before = d.names.filter(n => !d.learned.includes(n));
      if (mine.join('\n') !== before.join('\n')) {
        const r = await save(d.id, mine);
        if (!r || !r.ok) return this.namesShow({ err: errText(r) }, false, 'input');
        this.setState({ devList: r.devices });
      }
      if (gone.length) {
        const drop = map => Object.fromEntries(Object.entries(map || {}).filter(([w]) => !gone.includes(low(w))));
        await new Promise(next => this.setState(s => ({ outNames: drop(s.outNames), btNames: drop(s.btNames) }), next));
      }
      if (done) done();
    },
    namesForget(k) {
      const rest = Object.assign({}, this.state.setNames);
      delete rest[k];
      this.setState({ setNames: rest }, () => this.namesShow({}));
      this.notify(T('Название «{w}» забыто', { w: k }));
    },
    async namesSubmit() {
      const o = this.state.namesOpen, name = cap(o.value.trim().replace(/\s+/g, ' ')), d = o.dev && dev(this, o.dev);
      if (o.busy) return;
      const fail = err => this.namesShow({ err, busy: false }, false, 'input');
      if (o.step === 'cmdName') {
        if (!name) return fail(T('Введите название.'));
        const r = await S.call(o.cmd ? 'irCmdEdit' : 'irCmdCheck', { device: o.dev, cmd: o.cmd, name });
        if (!r || !r.ok) return fail(r && r.code === 'cmd_dup' ? T('Команда уже есть.') : errText(r));
        this.devBroadlink(r);
        return o.cmd ? this.namesShow({ step: 'cmd', err: '' }) : this.namesShow({ step: 'cmdKind', value: name, err: '' });
      }
      if (o.step === 'phrase') {
        if (!name) return fail(T('Введите фразу.'));
        const c = this.devCommand(o.dev, o.cmd);
        const r = await S.call('irCmdEdit', { device: o.dev, cmd: o.cmd, phrases: c.phrases.concat(name) });
        if (!r || !r.ok) return fail(errText(r));
        this.devBroadlink(r);
        return this.namesShow({ step: 'cmd', err: '' });
      }
      if (!name) return fail(T(ERRORS.name_empty));
      if (o.step === 'newName') {
        this.setState({ namesOpen: Object.assign({}, o, { busy: true }) });
        const r = await S.call('devNames', { action: 'add', type: o.type, name });
        if (!r || !r.ok) return fail(errText(r));
        this.setState({ devList: r.devices });
        this.pwLoad();
        return this.namesOut(r.device);
      }
      const names = d.names.slice();
      if (names.some((n, i) => i !== o.at && low(n) === low(name))) return fail(T('Имя уже добавлено.'));
      if (o.at == null) names.push(name); else names[o.at] = name;
      this.devSaveNames(d, names, () => this.namesShow({ step: 'dev', err: '', at: null }));
    },
    // выбор выхода: сразу при добавлении устройства и из профиля
    namesOut(id) {
      this.namesShow({ step: 'out', dev: id, err: '', busy: false });
      this.outsLoad();
    },
    async devBind(id, output) {
      const r = await S.call('devNames', { action: 'output', device: id, output });
      if (r && r.ok) this.setState({ devList: r.devices }, () => this.namesShow({ step: 'dev' }));
      else this.notify(errText(r));
    },
    async devRemove(d) {
      const name = mainName(d), r = await S.call('devNames', { action: 'remove', device: d.id });
      if (!r || !r.ok) return this.notify(errText(r));
      const gone = d.learned.map(low), drop = map => Object.fromEntries(Object.entries(map || {}).filter(([w]) => !gone.includes(low(w))));
      this.setState(s => {
        const power = Object.assign({}, s.devPower);
        delete power[d.id];
        return { devList: r.devices, devPower: power, outNames: drop(s.outNames), btNames: drop(s.btNames), namesOpen: null };
      }, () => { this.flushSettings().then(() => this.pwLoad()); this.notify(T('Устройство «{x}» удалено', { x: name })); });
    },
    // свои команды: ответ сервера несёт свежий список
    devBroadlink(r) { if (r && r.ok && r.devices) this.setState(s => ({ pwStatus: Object.assign({}, s.pwStatus, { broadlink: r }) })); },
    devCommands(id) { return this.irEntry(id).commands || []; },
    devCommand(id, cmd) { return this.devCommands(id).find(c => c.id === cmd) || { name: '', phrases: [], times: [] }; },
    async cmdSet(device, cmd, change) {
      const r = await S.call('irCmdEdit', Object.assign({ device, cmd }, change));
      if (!r || !r.ok) { this.notify(errText(r)); return false; }
      this.devBroadlink(r);
      return true;
    },
    // статус устройства — откуда его спрашивает сервер; пусто — обратной связи нет
    stateSource(id) { return ((((this.state.pwStatus || {}).devices) || {})[id] || {}).state || ''; },
    // key: 'cmd' — одна кнопка, 'cmd_on' и 'cmd_off' — две
    async cmdRecord(two, key) {
      this.cmdSeq = (this.cmdSeq || 0) + 1;
      const seq = this.cmdSeq, o = this.state.namesOpen, device = o.dev, button = key || (two ? 'cmd_on' : 'cmd');
      const live = () => seq === this.cmdSeq && !!this.state.namesOpen;
      this.namesShow({ step: 'cmdLearn', two, key: button, failed: '' });
      if (!this.irData().host) {
        const f = await S.call('irFind', { host: '' });
        if (!live()) return;
        if (!f || !f.ok) return this.namesShow({ failed: errText(f) });
        this.devBroadlink(f);
      }
      const r = await S.call('irLearn', { device, button });
      if (!live()) return;
      if (!r || !r.ok) return this.namesShow({ failed: errText(r) });
      const sent = await S.call('irSend', { device, button });
      if (!live()) return;
      this.namesShow({ step: 'cmdCheck' });
      if (!sent || !sent.ok) this.notify(errText(sent));
    },
    async cmdKeep() {
      const o = this.state.namesOpen;
      if (o.two && o.key === 'cmd_on') return this.cmdRecord(true, 'cmd_off');
      const r = await S.call('irCmdSave', { device: o.dev, cmd: o.cmd, name: o.value, two: o.two });
      if (!r || !r.ok) return this.notify(errText(r));
      this.devBroadlink(r);
      this.namesShow({ step: 'dev', cmd: '' });
    },
    async cmdSend(on) {
      const o = this.state.namesOpen, r = await S.call('irCmdSend', { device: o.dev, cmd: o.cmd, on });
      this.notify(r && r.ok ? T('Сигнал отправлен') : errText(r));
    },
    // мастер кнопок питания поверх профиля; после закрытия профиль открывается снова
    devWizard(id) { this.setState({ namesOpen: null }); this.irStart(id); },

    renderDevices() {
      const list = this.state.devList ? all(this) : null, learned = Object.keys(this.state.setNames || {});
      return html`<section class="grp"><span class="gh">${T('Устройства')}</span>
        ${!list ? html`<span class="load" role="status" style="font-size: 13px; color: #8B98A7"><span class="spin" aria-hidden="true"></span>${T('Загрузка…')}</span>`
          : list.map(d => html`<button key=${d.id} class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openNames(d.id)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span style="min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${mainName(d)}</span>
            <span style="flex: none; color: #8B98A7">${low(mainName(d)) === low(kindName(d)) ? '' : kindName(d) + ' '}›</span></button>`)}
        <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openNames()} style="text-align: left">+ ${T('Добавить устройство')}</button>
        ${learned.length ? html`<button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.namesShow({ step: 'learned', dev: null }, true)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
          <span>${T('Названия настроек')}</span><span style="color: #8B98A7">${learned.length} ›</span></button>` : null}
      </section>`;
    },
    renderNames() {
      const o = this.state.namesOpen, d = o.dev ? dev(this, o.dev) : null, names = d ? d.names : [];
      const text = x => html`<span style="font-size: 15px; line-height: 1.5; color: #C9D4DF">${x}</span>`;
      const warn = x => html`<span role="alert" style=${'font-size: 14px; color: ' + YELLOW}>${x}</span>`;
      const gh = x => html`<span style="font: 600 12px Inter, sans-serif; letter-spacing: .06em; text-transform: uppercase; color: #8B98A7; margin-top: 8px">${x}</span>`;
      const row = (...b) => html`<div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; flex-wrap: wrap; margin-top: 4px">${b}</div>`;
      const b = (label, fn, af) => html`<button class="btn" data-nav data-autofocus=${af ? 'true' : null} onClick=${fn} style="flex: none">${label}</button>`;
      const item = (key, main, sub, fn, af) => html`<button class="btn" data-nav key=${key} data-autofocus=${af ? 'true' : null} onClick=${fn} style="display: flex; justify-content: space-between; align-items: center; gap: 12px; text-align: left; flex: none">
        <span style="min-width: 0"><span style="display: block; font-weight: 600; overflow-wrap: anywhere">${main}</span>${sub ? html`<span style="display: block; font-size: 13px; color: #8B98A7">${sub}</span>` : null}</span><span style="color: #8B98A7">›</span></button>`;
      const wait = x => html`<div role="status" class="load" style="display: flex; align-items: center; gap: 12px; min-height: 56px; font-size: 15px; color: #B4C0CC"><span class="spin" aria-hidden="true"></span>${x}</div>`;
      const form = (label, example) => [html`<div data-nav-row class="srow"><label class="vsearch"><input data-nav data-autofocus="true" type="text" maxlength="40" autocomplete="off" spellcheck="false" aria-label=${label} placeholder=${example} value=${o.value}
          onInput=${e => this.setState(s => ({ namesOpen: s.namesOpen && Object.assign({}, s.namesOpen, { value: e.target.value, err: '' }) }))}
          onKeyDown=${e => { if (e.key === 'Enter' && !e.target.readOnly) { e.preventDefault(); e.stopPropagation(); this.namesSubmit(); } }}/></label>
        ${window.SlimhubVoice.micButton(this, 'devinput')}</div>`,
        o.err ? warn(o.err) : null, row(b(T('Отмена'), () => this.namesBack()), b(T('Сохранить'), () => this.namesSubmit()))];
      const ring = on => html`<span aria-hidden="true" style=${'flex: none; width: 22px; height: 22px; box-sizing: border-box; border-radius: 50%; display: flex; align-items: center; justify-content: center; border: 2px solid ' + (on ? GREEN : '#5B6675')}>${on ? html`<span style=${'width: 10px; height: 10px; border-radius: 50%; background: ' + GREEN}></span>` : null}</span>`;
      // переключатель «кружок с точкой» (стиль .btn[role=checkbox] в app.css)
      const toggle = (main, sub, on, fn, attention) => html`<button class="btn" data-nav data-toggle="true" role="checkbox" aria-checked=${on ? 'true' : 'false'} onClick=${fn} style="display: flex; justify-content: space-between; align-items: center; gap: 12px; text-align: left; flex: none">
        <span style="min-width: 0"><span style="display: block; font-weight: 600">${main}</span><span style=${'display: block; font-size: 13px; color: ' + (attention ? YELLOW : '#8B98A7')}>${sub}</span></span></button>`;
      let head = d ? mainName(d) : T('Новое устройство'), body;
      if (o.step === 'learned') {
        head = T('Названия настроек');
        body = [Object.entries(this.state.setNames || {}).map(([k, v], i) => item(k, '«' + k + '» → ' + T(v.title), T('OK: удалить'), () => this.namesForget(k), i === 0)),
          row(b(T('Закрыть'), () => this.namesClose()))];
      } else if (o.step === 'type') body = [
        text(T('Тип устройства')),
        text(T('Bluetooth-устройства добавляются автоматически.')),
        ['tv', 'monitor', 'receiver', 'other'].map((t, i) => item(t, T(TYPES[t]), '', () => this.namesShow({ step: 'newName', type: t, value: DEF_NAME[t] ? T(DEF_NAME[t]) : '', err: '' }), i === 0)),
        row(b(T('Отмена'), () => this.namesClose()))];
      else if (o.step === 'newName') body = [text(T('Имя для голосового управления')), form(T('Имя'), T('Проектор'))];
      else if (!d || !this.state.pwStatus) body = [wait(T('Загрузка…')), row(b(T('Закрыть'), () => this.namesClose(), true))];
      else if (o.step === 'dev') {
        const hw = d.type !== 'bt' && d.type !== 'out', slot = SLOTS.includes(d.id), ready = !!this.irEntry(d.id).ready;
        const cfg = (this.state.devPower || {})[d.id] || {}, cur = cfg.method || 'auto';
        const info = (this.state.pwStatus.devices || {})[d.id] || { resolved: 'none' };
        const how = !slot ? T('Broadlink (ИК-пульт)') : cur === 'auto' ? T('Автоматически') + ' · ' + T(METHOD[info.resolved]) : T(METHOD[cur]);
        const ir = !slot || info.resolved === 'broadlink';
        const outs = this.state.devOuts || [];
        const bound = !d.output ? '' : (outs.find(x => binding(x) === d.output) || {}).label
          || ((this.state.devList || []).find(x => x.id === d.output) || {}).sys || T('Не подключено');
        const main = low(mainName(d));
        body = [
          [kindName(d), d.sys && d.names.length && !d.own ? sysName(d) : ''].filter((x, i, a) => x && a.indexOf(x) === i && low(x) !== low(head)).map(x => text(x)),
          gh(T('Имена')),
          names.length ? names.map((n, i) => item(i + n, n, [i ? '' : T('главное'), d.learned.includes(n) ? T('из выбора') : ''].filter(Boolean).join(' · '), () => this.namesShow({ step: 'one', at: i, err: '' }), i === 0))
            : text(sysTitle(d)),
          names.length < MAX ? b(T('+ Добавить имя'), () => this.namesShow({ step: 'input', at: null, value: '', err: '' }), !names.length) : null,
          d.type === 'bt' ? [gh(T('Подключение')), text(T('Bluetooth · прямой вывод звука'))] : null,
          hw ? [gh(T('Подключение')),
            item('out', T('Выход звука'), bound || T('не выбран'), () => this.namesOut(d.id)),
            item('pw', T('Питание'), how + (ir ? ' · ' + (ready ? T('кнопки записаны') : T('кнопки не записаны')) : ''), () => (slot ? this.namesShow({ step: 'power' }) : this.devWizard(d.id))),
            gh(T('Команды пульта')),
            this.devCommands(d.id).map(c => item(c.id, c.name, '«' + main + ', ' + low(c.name) + '»' + (c.phrases.length ? ' · ' + T('ещё: {x}', { x: low(c.phrases.join(', ')) }) : '') + (c.two ? ' · ' + T('две кнопки') : '') + (c.before ? ' · ' + T('перед выключением') : '') + ((c.times || []).length ? ' · ' + T('по расписанию: {x}', { x: c.times.map(clock).join(', ') }) : ''), () => this.namesShow({ step: 'cmd', cmd: c.id }))),
            b(T('+ Команда'), () => this.namesShow({ step: 'cmdName', cmd: '', value: '', err: '' }))] : null,
          row(hw ? b(T('Удалить устройство'), () => this.namesShow({ step: 'remove' })) : null, b(T('Закрыть'), () => this.namesClose()))];
      } else if (o.step === 'one') {
        const name = names[o.at], learned = d.learned.includes(name), rest = names.filter((x, i) => i !== o.at);
        head = name;
        body = [
          learned ? null : b(T('Изменить имя'), () => this.namesShow({ step: 'input', value: name, err: '' }), true),
          o.at && !learned ? b(T('Сделать главным'), () => this.devSaveNames(d, [name].concat(rest), () => this.namesShow({ step: 'dev' }))) : null,
          d.own && names.length === 1 ? text(T('Единственное имя не удаляется.'))
            : b(T('Удалить имя'), () => this.devSaveNames(d, rest, () => { this.notify(T('Имя «{x}» удалено', { x: name })); this.namesShow({ step: 'dev' }); })),
          o.err ? warn(o.err) : null,
          row(b(T('Назад'), () => this.namesBack(), learned))];
      } else if (o.step === 'input') {
        head = o.at == null ? T('Новое имя') : T('Изменить имя');
        body = [text(mainName(d)), form(T('Имя'), T('Гостиная'))];
      } else if (o.step === 'out') {
        head = T('Выход звука');
        // сопряжённые колонки и наушники — и те, что сейчас выключены
        const paired = (this.state.devList || []).filter(x => x.kind === 'bt' && (x.icon === 'speaker' || x.icon === 'head')
          && !(this.state.devOuts || []).some(y => binding(y) === x.id)).map(x => ({ id: x.id, label: x.sys }));
        const rows = [{ id: '', label: T('Не подключено') }].concat((this.state.devOuts || []).map(x => ({ id: binding(x), label: x.label })), paired);
        body = [
          text(T('Выход сервера для этого устройства')),
          rows.map(x => item(x.id || 'none', x.label, x.id === d.output ? T('выбрано') : '', () => this.devBind(d.id, x.id), x.id === d.output)),
          row(b(T('Назад'), () => this.namesBack()))];
      } else if (o.step === 'power') {
        head = T('Питание');
        const st = this.state.pwStatus, info = (st.devices || {})[d.id] || { resolved: 'none', methods: ['auto', 'none'] };
        const cfg = (this.state.devPower || {})[d.id] || {}, cur = cfg.method || 'auto', how = info.resolved, outs = st.outputs || [];
        const pick = m => this.setDevPower(d.id, { method: m }, () => { if (m === 'broadlink' && !this.irEntry(d.id).ready) this.devWizard(d.id); });
        const net = ['denon', 'yamaha', 'onkyo'].includes(how);
        body = [
          info.methods.map(m => html`<button class="btn" data-nav key=${m} role="radio" aria-checked=${m === cur ? 'true' : 'false'} data-autofocus=${m === cur ? 'true' : null} disabled=${m === 'cec' && !st.cec} onClick=${() => pick(m)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px; text-align: left; flex: none">
            <span style="font-weight: 600">${T(METHOD[m])}</span>${m === cur ? html`<span style="font-size: 13px; color: #8B98A7">${m === 'auto' ? T(METHOD[how]) : T('выбрано')}</span>` : null}</button>`),
          net ? html`<input class="in" data-nav aria-label=${mainName(d) + ': ' + T('адрес в сети')} placeholder=${T('Адрес в сети, например 192.168.1.40')} maxlength="100" value=${cfg.host || ''} onInput=${e => this.setState({ devPower: Object.assign({}, this.state.devPower, { [d.id]: Object.assign({}, cfg, { host: e.target.value.trim() }) }) })}/>` : null,
          how === 'broadlink' ? b(T('Запись кнопок питания'), () => this.devWizard(d.id)) : null,
          d.id !== 'receiver' && outs.length > 1 && (how === 'dpms' || how === 'ddc') ? [gh(T('Экран для гашения')),
            outs.map(x => item('scr' + x.name, x.label, x.name === cfg.output ? T('выбрано') : '', () => this.setDevPower(d.id, { output: x.name })))] : null,
          row(b(T('Назад'), () => this.namesBack()))];
      } else if (o.step === 'cmdName') {
        head = o.cmd ? T('Название команды') : T('Новая команда');
        body = [text(T('Пример: «…, оптика»')), form(T('Название команды'), T('Оптика'))];
      } else if (o.step === 'cmdKind') {
        head = o.value;
        body = [text(T('Тип кнопки')),
          item('one', T('Одна кнопка'), T('Переключатель вкл./выкл.'), () => this.cmdRecord(false), true),
          item('two', T('Две кнопки'), T('Раздельно: вкл. и выкл.'), () => this.cmdRecord(true)),
          row(b(T('Отмена'), () => this.namesBack()))];
      } else if (o.step === 'phrase') {
        head = T('Новая фраза');
        body = [text(T('Команда: {x}', { x: this.devCommand(d.id, o.cmd).name })), form(T('Фраза'), T('Амбилайт'))];
      } else if (o.step === 'cmdLearn') {
        head = o.value;
        body = o.failed ? [warn(o.failed), row(b(T('Отмена'), () => this.namesBack()), b(T('Повторить'), () => this.cmdRecord(o.two, o.key), true))]
          : [text(o.key === 'cmd_on' ? T('Направьте пульт на RM4 mini и нажмите кнопку включения.') : o.key === 'cmd_off' ? T('Направьте пульт на RM4 mini и нажмите кнопку выключения.') : T('Направьте пульт на RM4 mini и нажмите кнопку.')),
            wait(T('Ожидание сигнала…')), row(b(T('Отмена'), () => this.namesBack(), true))];
      } else if (o.step === 'cmdCheck') {
        head = o.value;
        body = [text(T('Сигнал отправлен. Устройство отреагировало?')),
          row(b(T('Отправить ещё раз'), () => S.call('irSend', { device: d.id, button: o.key }).then(r => this.notify(r && r.ok ? T('Сигнал отправлен') : errText(r)))),
            b(T('Записать заново'), () => this.cmdRecord(o.two, o.key)), b(T('Да'), () => this.cmdKeep(), true))];
      } else if (o.step === 'time') {
        const c = this.devCommand(d.id, o.cmd), t = o.t, source = this.stateSource(d.id);
        head = t.i == null ? T('Новое время') : T('Изменить время');
        const set = change => this.setState(s => ({ namesOpen: Object.assign({}, s.namesOpen, { t: Object.assign({}, s.namesOpen.t, change), err: '' }) }));
        const put = times => this.cmdSet(d.id, c.id, { times }).then(ok => { if (ok) this.namesShow({ step: 'cmd', err: '' }); });
        const wheel = (label, value, step, mod, key) => html`<div data-nav-row style="display: flex; align-items: center; gap: 10px">
          <span style="flex: 1; font-size: 15px; color: #C9D4DF">${label}</span>
          <button class="btn" data-nav data-autofocus=${key === 'h' ? 'true' : null} aria-label=${label + ' −'} onClick=${() => set({ [key]: (value - step + mod) % mod })} style="width: 56px">−</button>
          <span aria-live="polite" style="width: 64px; text-align: center; font: 700 28px Manrope, sans-serif">${String(value).padStart(2, '0')}</span>
          <button class="btn" data-nav aria-label=${label + ' +'} onClick=${() => set({ [key]: (value + step) % mod })} style="width: 56px">+</button></div>`;
        const opt = (label, on, fn) => html`<button class="btn" data-nav aria-pressed=${on ? 'true' : 'false'} onClick=${fn} style="flex: 1; min-width: 0; display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 12px 4px 10px">${ring(on)}<span>${label}</span></button>`;
        const keep = () => {
          if (!t.days.length) return this.namesShow({ err: T('Выберите день.') });
          const times = c.times.slice(), v = { h: t.h, m: t.m, days: t.days, on: t.on, ifOn: t.ifOn };
          if (t.i == null) times.push(v); else times[t.i] = v;
          put(times);
        };
        body = [
          text(T('Команда: {x}', { x: c.name })),
          wheel(T('Час'), t.h, 1, 24, 'h'),
          wheel(T('Минуты'), t.m, 5, 60, 'm'),
          gh(T('Дни')),
          html`<div data-nav-row style="display: flex; gap: 6px">${DAYS.map((n, i) => opt(T(n), t.days.includes(i), () => set({ days: t.days.includes(i) ? t.days.filter(x => x !== i) : t.days.concat(i) })))}</div>`,
          c.two ? [gh(T('Действие')), html`<div data-nav-row style="display: flex; gap: 10px">${opt(T('Вкл.'), t.on, () => set({ on: true }))}${opt(T('Выкл.'), !t.on, () => set({ on: false }))}</div>`]
            : text(T('Одна кнопка: команда переключает состояние.')),
          toggle(T('Только если включено'), source ? T('Статус: {x}', { x: T(STATE[source]) }) : T('Статус неизвестен: команда не выполнится'), t.ifOn, () => set({ ifOn: !t.ifOn }), !source),
          text(T('Выполняется, пока сервер включён.')),
          o.err ? warn(o.err) : null,
          row(t.i == null ? null : b(T('Удалить'), () => put(c.times.filter((x, i) => i !== t.i))), b(T('Отмена'), () => this.namesBack()), b(T('Сохранить'), keep))];
      } else if (o.step === 'cmd') {
        const c = this.devCommand(d.id, o.cmd);
        head = c.name;
        body = [
          text(T('Голосом: «{x}».', { x: low(mainName(d)) + ', ' + low(c.name) })),
          gh(T('Синонимы')),
          c.phrases.map(p => item(p, p, T('OK: удалить'), () => S.call('irCmdEdit', { device: d.id, cmd: c.id, phrases: c.phrases.filter(x => x !== p) }).then(r => { this.devBroadlink(r); this.namesShow({}); }))),
          b(T('+ Добавить фразу'), () => this.namesShow({ step: 'phrase', value: '', err: '' })),
          gh(T('Когда выполнять')),
          toggle(T('Перед выключением'), c.two ? T('Кнопка выключения, затем питание') : T('Команда, затем питание'), c.before, () => this.cmdSet(d.id, c.id, { before: !c.before }).then(ok => { if (ok) this.namesShow({}, false, '[data-toggle]'); })),
          gh(T('Расписание')),
          (c.times || []).map((t, i) => item('t' + i, clock(t), daysText(t.days) + (t.ifOn ? ' · ' + T('если включено') : '') + (c.two ? ' · ' + (t.on ? T('Вкл.') : T('Выкл.')) : ''), () => this.namesShow({ step: 'time', t: Object.assign({ i }, t), err: '' }))),
          b(T('+ Добавить время'), () => this.namesShow({ step: 'time', t: { i: null, h: 19, m: 0, days: [0, 1, 2, 3, 4, 5, 6], on: true, ifOn: !!this.stateSource(d.id) }, err: '' })),
          gh(T('Кнопки пульта')),
          c.two ? row(b(T('Проверить включение'), () => this.cmdSend(true), true), b(T('Проверить выключение'), () => this.cmdSend(false))) : b(T('Отправить'), () => this.cmdSend(), true),
          b(T('Переименовать'), () => this.namesShow({ step: 'cmdName', value: c.name, err: '' })),
          b(T('Записать заново'), () => this.namesShow({ step: 'cmdKind', value: c.name })),
          b(T('Удалить'), () => S.call('irCmdRemove', { device: d.id, cmd: c.id }).then(r => {
            if (!r || !r.ok) return this.notify(errText(r));
            this.devBroadlink(r);
            this.notify(T('Команда «{x}» удалена', { x: c.name }));
            this.namesShow({ step: 'dev', cmd: '' });
          })),
          row(b(T('Назад'), () => this.namesBack()))];
      } else {
        body = [text(T('Удалить устройство вместе с именами и командами?')),
          row(b(T('Отмена'), () => this.namesBack(), true), b(T('Удалить'), () => this.devRemove(d)))];
      }
      return html`
  <div data-modal="namesOpen" onClick=${() => this.namesClose()} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${head} onClick=${e => e.stopPropagation()} style="width: 520px; max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #262932; border-radius: 20px; padding: 24px 28px; display: flex; flex-direction: column; gap: 10px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 24px; overflow-wrap: anywhere">${head}</span>
      ${body}
    </div>
  </div>`;
    }
  });

  window.SlimhubNames = { run, unknown, answer, command, ask, render };
})();
