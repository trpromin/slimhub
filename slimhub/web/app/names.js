/* Slimhub — лаунчер. Имена устройств для голоса: окно «Имена устройств» (Настройки → Пульт и ввод) и экраны
   голосовых команд «назови / переименуй / удали имя» и «выключи <незнакомое>». Имена хранит devnames.py.
   Методы компонента App (см. app.js) и window.SlimhubNames для voice.js. */
(function () {
  'use strict';
  const { html, S, T, GREEN, YELLOW, focusEl, visibleFocusables } = window.SlimhubUI;

  const MAX = 5;
  const ERRORS = {
    name_empty: 'Введите имя.', name_reserved: 'Это слово уже занято голосовыми командами.',
    name_dup: 'Это имя уже носит «{x}».', name_many: 'Не больше пяти имён на устройство.',
    name_last: 'Это единственное имя своего устройства: удалить его нельзя.', name_unknown: 'Устройство не найдено.',
    bl_dup: 'Устройство с таким названием уже есть.', bl_reserved: 'Это слово уже занято голосовыми командами.'
  };
  const errText = r => T(ERRORS[r && r.code] || 'Команда не выполнена.', { x: (r && r.owner) || '' });
  const sysName = d => (d.kind === 'cec' || d.kind === 'out' ? T(d.sys) : d.sys);
  const title = d => d.names[0] || sysName(d);
  const kindName = d => T({ cec: 'HDMI-CEC', ir: 'ИК-пульт', bt: 'Bluetooth', out: 'Выход звука' }[d.kind]);
  const cap = x => x.charAt(0).toUpperCase() + x.slice(1);
  const load = () => S.call('devNames', {}).then(r => (r && r.ok ? r.devices : []));
  const save = (device, names) => S.call('devNames', { action: 'set', device, names });
  const subtitle = d => [d.sys && d.names.length ? sysName(d) : '', kindName(d), d.names.length > 1 ? T('ещё: {x}', { x: d.names.slice(1).join(', ') }) : ''].filter(Boolean).join(' · ');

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
        btn(T('Все имена'), () => { ui.close(app, true); app.openNames(d.id); })], hints(['← →', T('выбор')], ['OK', T('нажать')]));
  }

  // ---------- окно «Имена устройств» ----------
  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({
    openNames(id) {
      this.idle = 0;
      this.namesShow({ step: id ? 'dev' : 'list', dev: id || null, list: null, value: '', err: '', at: null }, true);
      this.namesLoad();
    },
    namesLoad() {
      return load().then(list => { if (this.state.namesOpen) this.namesShow({ list }); });
    },
    namesShow(patch, fresh, focus) {
      this.setState(s => ({ namesOpen: fresh ? patch : s.namesOpen && Object.assign({}, s.namesOpen, patch) }), () => setTimeout(() => {
        const root = this.modalRoot('namesOpen'), el = root && ((focus && root.querySelector(focus)) || root.querySelector('[data-autofocus]') || visibleFocusables(root)[0]);
        if (el) focusEl(el);
      }, 40));
    },
    namesBack() {
      const o = this.state.namesOpen;
      if (o.step === 'list') return this.setState({ namesOpen: null });
      if (o.step === 'dev') return this.namesShow({ step: 'list' }, false, '[data-dev="' + o.dev + '"]');
      this.namesShow({ step: 'dev', err: '' });
    },
    namesSave(names, done) {
      const o = this.state.namesOpen;
      return save(o.dev, names).then(r => {
        if (!this.state.namesOpen) return;
        if (!r || !r.ok) return this.namesShow({ err: errText(r) });
        this.namesShow({ step: 'dev', list: r.devices, err: '' });
        if (done) this.notify(done);
      });
    },
    namesSubmit() {
      const o = this.state.namesOpen, d = (o.list || []).find(x => x.id === o.dev), names = d.names.slice(), name = cap(o.value.trim());
      if (o.at == null) names.push(name); else names[o.at] = name;
      if (!name) return this.namesShow({ err: T(ERRORS.name_empty) });
      this.namesSave(names);
    },
    // Что помощник запомнил сам, когда выбирали из списка: «звук на ресивер», «подключи колонку»
    namesLearned() {
      const s = this.state, on = s.outNames || {}, bn = s.btNames || {}, sn = s.setNames || {};
      return Object.keys(on).map(k => ['outNames', k, on[k].label])
        .concat(Object.keys(bn).map(k => ['btNames', k, bn[k].name + ' · Bluetooth']), Object.keys(sn).map(k => ['setNames', k, T(sn[k].title)]));
    },
    namesForget(what, k) {
      const rest = Object.assign({}, this.state[what]);
      delete rest[k];
      this.setState({ [what]: rest }, () => this.namesShow({}));
      this.notify(T('Название «{w}» забыто', { w: k }));
    },
    renderNames() {
      const o = this.state.namesOpen, d = (o.list || []).find(x => x.id === o.dev);
      const text = x => html`<span style="font-size: 15px; line-height: 1.5; color: #C9D4DF">${x}</span>`;
      const row = (...b) => html`<div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 4px">${b}</div>`;
      const b = (label, fn, af) => html`<button class="btn" data-nav data-autofocus=${af ? 'true' : null} onClick=${fn}>${label}</button>`;
      const item = (key, main, sub, fn, af, dev) => html`<button class="btn" data-nav key=${key} data-dev=${dev} data-autofocus=${af ? 'true' : null} onClick=${fn} style="display: flex; justify-content: space-between; align-items: center; gap: 12px; text-align: left; flex: none">
        <span style="min-width: 0"><span style="display: block; font-weight: 600; overflow-wrap: anywhere">${main}</span>${sub ? html`<span style="display: block; font-size: 13px; color: #8B98A7">${sub}</span>` : null}</span><span style="color: #8B98A7">›</span></button>`;
      let head = T('Имена устройств'), body;
      if (!o.list) body = [html`<span class="load" role="status" style="font-size: 15px; color: #8B98A7"><span class="spin" aria-hidden="true"></span>${T('Загрузка…')}</span>`,
        row(b(T('Закрыть'), () => this.setState({ namesOpen: null }), true))];
      else if (o.step === 'list' || !d) body = [
        text(T('Голосом: «назови телевизор ящик», «переименуй лампу в торшер», «удали имя ящик».')),
        o.list.map((x, i) => item(x.id, title(x), subtitle(x), () => this.namesShow({ step: 'dev', dev: x.id }), i === 0, x.id)),
        this.namesLearned().length ? html`<span style="font-size: 13px; color: #8B98A7; margin-top: 6px">${T('Запомнил помощник, когда вы выбирали из списка')}</span>` : null,
        this.namesLearned().map(([what, k, to]) => html`<div key=${what + k} data-nav-row style="display: flex; flex: none; align-items: center; justify-content: space-between; gap: 12px">
          <span style="min-width: 0; overflow-wrap: anywhere"><b>«${k}»</b><span style="color: #8B98A7"> → ${to}</span></span>
          <button class="btn" data-nav onClick=${() => this.namesForget(what, k)}>${T('Забыть')}</button></div>`),
        row(b(T('Закрыть'), () => this.setState({ namesOpen: null })))];
      else if (o.step === 'dev') {
        head = title(d);
        body = [
          d.sys ? text(T('Штатное название «{x}» работает всегда.', { x: sysName(d) })) : null,
          d.names.map((n, i) => item(i + n, n, i ? '' : T('главное — показывается на экранах'), () => this.namesShow({ step: 'one', at: i, err: '' }), i === 0)),
          d.names.length < MAX ? html`<button class="btn" data-nav data-autofocus=${d.names.length ? null : 'true'} onClick=${() => this.namesShow({ step: 'input', at: null, value: '', err: '' })} style="flex: none">${T('+ Добавить имя')}</button>` : null,
          row(b(T('Назад'), () => this.namesBack()))];
      } else if (o.step === 'one') {
        const name = d.names[o.at], rest = d.names.filter((x, i) => i !== o.at);
        head = name;
        body = [
          b(T('Изменить имя'), () => this.namesShow({ step: 'input', value: name, err: '' }), true),
          o.at ? b(T('Сделать главным'), () => this.namesSave([name].concat(rest))) : null,
          !d.own || d.names.length > 1
            ? b(T('Удалить имя'), () => this.namesSave(rest, T('Имя «{x}» удалено', { x: name })))
            : text(T(ERRORS.name_last)),
          o.err ? html`<span role="alert" style=${'font-size: 14px; color: ' + YELLOW}>${o.err}</span>` : null,
          row(b(T('Назад'), () => this.namesBack()))];
      } else {
        head = o.at == null ? T('Новое имя') : T('Изменить имя');
        body = [
          text(o.at == null ? title(d) : d.names[o.at]),
          html`<div data-nav-row style="display: flex; gap: 8px"><input data-nav data-autofocus="true" type="text" maxlength="40" autocomplete="off" spellcheck="false" aria-label=${T('Имя')} placeholder=${T('Например, ящик')} value=${o.value}
              onInput=${e => this.setState(s => ({ namesOpen: s.namesOpen && Object.assign({}, s.namesOpen, { value: e.target.value, err: '' }) }))}
              onKeyDown=${e => { if (e.key === 'Enter' && !e.target.readOnly) { e.preventDefault(); e.stopPropagation(); this.namesSubmit(); } }}
              style="flex: 1; min-width: 0; height: 48px; box-sizing: border-box; border-radius: 10px; border: 2px solid transparent; background: #181A20; color: #fff; padding: 0 14px; font: inherit; font-size: 17px"/>
            ${window.SlimhubVoice.micButton(this, 'devinput')}</div>`,
          o.err ? html`<span role="alert" style=${'font-size: 14px; color: ' + YELLOW}>${o.err}</span>` : null,
          row(b(T('Отмена'), () => this.namesBack()), b(T('Сохранить'), () => this.namesSubmit()))];
      }
      return html`
  <div data-modal="namesOpen" onClick=${() => this.setState({ namesOpen: null })} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${head} onClick=${e => e.stopPropagation()} style="width: 520px; max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #262932; border-radius: 20px; padding: 24px 28px; display: flex; flex-direction: column; gap: 10px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 24px; overflow-wrap: anywhere">${head}</span>
      ${body}
    </div>
  </div>`;
    }
  });

  window.SlimhubNames = { run, unknown, answer, render };
})();
