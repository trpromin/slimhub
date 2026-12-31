/* Slimhub — лаунчер. Broadlink RM4 mini: мастер записи кнопок пульта и свои устройства (irblaster.py).
   Методы компонента App (см. app.js). Всё хранит сервер: название своего устройства — сразу, как его ввели. */
(function () {
  'use strict';
  const { html, S, T, YELLOW, focusEl, visibleFocusables } = window.SlimhubUI;

  const NAMES = { tv: 'Телевизор', monitor: 'Монитор', receiver: 'Ресивер' };
  const KEY_TEXT = {
    power: 'Направьте пульт на RM4 mini и коротко нажмите кнопку питания.',
    on: 'Направьте пульт на RM4 mini и коротко нажмите кнопку включения.',
    off: 'Направьте пульт на RM4 mini и коротко нажмите кнопку выключения.'
  };
  const ERRORS = {
    bl_name: 'Введите название.', bl_dup: 'Устройство с таким названием уже есть.',
    bl_reserved: 'Это слово уже занято голосовыми командами.', bl_many: 'Слишком много устройств.',
    bl_none: 'Broadlink не отвечает.', bl_locked: 'RM4 mini заблокирован и не принимает команды.',
    bl_timeout: 'Сигнал не получен.', no_lib: 'Не установлена библиотека Broadlink. Запустите на сервере: sudo ./install.sh',
    no_codes: 'Кнопки пульта не записаны.'
  };
  const errText = r => T(ERRORS[r && r.code] || 'Команда не выполнена.');

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({
    irData() { const st = this.state.pwStatus; return (st && st.broadlink) || { devices: {}, custom: [], host: '' }; },
    irEntry(device) { return this.irData().devices[device] || this.irData().custom.find(c => c.id === device) || {}; },
    // Команда серверу: вместе с ответом приходит новый список устройств
    irCall(cmd, args) {
      return S.call(cmd, args).then(r => {
        if (r && r.ok) this.setState(s => ({ pwStatus: Object.assign({}, s.pwStatus, { broadlink: r }) }));
        return r || { ok: false };
      });
    },
    irShow(patch, fresh) {
      this.setState(s => ({ irOpen: fresh ? patch : s.irOpen && Object.assign({}, s.irOpen, patch) }), () => setTimeout(() => {
        const root = this.modalRoot('irOpen'), el = root && (root.querySelector('[data-autofocus]') || visibleFocusables(root)[0]);
        if (el) focusEl(el);
      }, 40));
    },
    // Ответ на прежний шаг (окно закрыли, начали заново) не должен перескакивать на другой экран
    irStep(patch, fresh) { this.irSeq = (this.irSeq || 0) + 1; this.irShow(patch, fresh); return this.irSeq; },
    irLive(seq) { return seq === this.irSeq && !!this.state.irOpen; },
    irStart(device) {
      const e = this.irEntry(device), name = e.name || '';
      if (name || e.ready) return this.irStep({ device, name, step: 'ready', mode: e.mode }, true);
      this.irSearch(device);
    },
    irNew() { this.irStep({ device: '', step: 'name', name: '' }, true); },
    irClose() {
      if (this.state.irOpen && this.state.irOpen.step === 'learn') S.call('irCancel', {});
      this.irSeq = (this.irSeq || 0) + 1;
      this.setState({ irOpen: null });
    },
    async irName() {
      const b = this.state.irOpen;
      if (b.busy) return;
      this.setState({ irOpen: Object.assign({}, b, { busy: true }) });
      const r = await this.irCall(b.device ? 'irRename' : 'irAdd', { device: b.device, name: b.name });
      const now = this.state.irOpen;
      if (!now || now.step !== 'name') return;
      if (!r.ok) return this.irShow({ busy: false, error: ERRORS[r.code] || 'Команда не выполнена.' });
      const device = b.device || r.value, name = this.irData().custom.find(c => c.id === device).name;
      if (b.device) return this.irStep({ device, name, step: 'ready', mode: this.irEntry(device).mode }, true);
      this.irSearch(device, name);
    },
    async irRemove() {
      const b = this.state.irOpen;
      this.irClose();
      const r = await this.irCall('irRemove', { device: b.device });
      this.notify(r.ok ? T('Устройство «{x}» удалено', { x: b.name }) : errText(r));
    },
    async irSearch(device, name, host) {
      const own = name !== undefined ? name : (this.irEntry(device).name || '');
      const seq = this.irStep({ device, name: own, step: 'search' }, true);
      const r = await this.irCall('irFind', { host: host || '' });
      if (!this.irLive(seq)) return;
      if (r.ok) return this.irShow({ step: 'mode' });
      this.irShow(r.code === 'bl_locked' ? { step: 'locked' } : r.code === 'no_lib' ? { step: 'nolib' } : { step: 'none', host: host || '' });
    },
    // одна кнопка: 'power'; две: сначала 'on', потом 'off'
    async irLearn(key, mode) {
      const device = this.state.irOpen.device;
      const seq = this.irStep(Object.assign({ step: 'learn', key, failed: null }, mode ? { mode } : null));
      const r = await S.call('irLearn', { device, button: key });
      if (!this.irLive(seq)) return;
      if (!r || !r.ok) return this.irShow({ failed: ERRORS[r && r.code] || 'Команда не выполнена.' });
      const sent = await S.call('irSend', { device, button: key });
      if (!this.irLive(seq)) return;
      this.irShow({ step: 'check' });
      if (!sent || !sent.ok) this.notify(errText(sent));
    },
    async irSend(button) {
      const r = await S.call('irSend', { device: this.state.irOpen.device, button });
      this.notify(r && r.ok ? T('Сигнал отправлен') : errText(r));
    },
    // Кнопки подтверждены: сохраняем; у телевизора, монитора и ресивера заодно выбирается способ «Broadlink»
    async irSave(on) {
      const b = this.state.irOpen, seq = this.irSeq;
      const r = await this.irCall('irSave', { device: b.device, mode: b.mode, on: !!on });
      if (!this.irLive(seq)) return;
      if (!r.ok) return this.notify(errText(r));
      if (NAMES[b.device]) this.setDevPower(b.device, { method: 'broadlink' });
      this.irStep({ step: 'done' });
    },

    // Строки в блоке «Включение и выключение голосом»: свои устройства и «Добавить устройство»
    renderIrList() {
      const row = 'display: flex; justify-content: space-between; align-items: center; gap: 12px';
      return html`${this.irData().custom.map(c => html`<button key=${c.id} class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.irStart(c.id)} style=${row}>
          <span style="min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${c.name}</span>
          <span style=${'flex: none; color: ' + (c.ready ? '#8B98A7' : YELLOW)}>${c.ready ? 'Broadlink' : T('не записаны')} ›</span>
        </button>`)}
        <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.irNew()} style="display: flex; align-items: center; gap: 12px">+ ${T('Добавить устройство')}</button>`;
    },
    renderIrButtons(device, name) {
      const ready = !!this.irEntry(device).ready;
      return html`<button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.irStart(device)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
        <span>${T('Кнопки пульта')} · ${T(name)}</span><span style=${'color: ' + (ready ? '#8B98A7' : YELLOW)}>${ready ? T('записаны') : T('не записаны')} ›</span>
      </button>`;
    },
    renderBroadlink() {
      const b = this.state.irOpen, d = b.device, own = !NAMES[d], ready = !!this.irEntry(d).ready, one = b.mode === 'one';
      const title = b.step === 'name' ? (d ? T('Название устройства') : T('Новое устройство')) : (own ? b.name : T(NAMES[d])) + ' · Broadlink';
      const btn = (label, act, focus) => html`<button class="btn" data-autofocus=${focus ? 'true' : null} onClick=${act}>${label}</button>`;
      const row = (...items) => html`<div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; flex-wrap: wrap; margin-top: 8px">${items}</div>`;
      const cancel = focus => btn(T('Отмена'), () => this.irClose(), focus);
      const text = x => html`<span style="font-size: 15px; line-height: 1.5; color: #B4C0CC">${x}</span>`;
      const warn = x => html`<span role="status" style=${'font-size: 15px; line-height: 1.5; color: ' + YELLOW}>${x}</span>`;
      const wait = x => html`<div role="status" class="load" style="display: flex; align-items: center; gap: 12px; min-height: 56px; font-size: 15px; color: #B4C0CC"><span class="spin" aria-hidden="true"></span>${x}</div>`;
      const option = (name, sub, act, focus) => html`<button class="btn" data-autofocus=${focus ? 'true' : null} onClick=${act} style="display: flex; flex-direction: column; align-items: flex-start; gap: 3px; padding: 12px 18px; text-align: left">
        <span style="font-weight: 600">${name}</span><span style="font-size: 13px; color: #8B98A7">${sub}</span></button>`;
      const wide = (label, act) => html`<button class="btn" style="flex: 1" onClick=${act}>${label}</button>`;
      const manage = () => own ? html`<div data-nav-row style="display: flex; gap: 10px">${wide(T('Переименовать'), () => this.irStep({ step: 'name', error: null, busy: false }))}${wide(T('Удалить'), () => this.irStep({ step: 'remove' }))}</div>` : null;
      let body;
      if (b.step === 'name') body = [
        text(T('Это название вы будете произносить: «включи вентилятор».')),
        html`<input class="in" data-nav data-autofocus="true" aria-label=${T('Название устройства')} placeholder=${T('Например, вентилятор')} maxlength="40" value=${b.name || ''} onInput=${e => this.setState({ irOpen: Object.assign({}, this.state.irOpen, { name: e.target.value, error: null }) })}/>`,
        b.error ? warn(T(b.error)) : null,
        row(cancel(), btn(d ? T('Сохранить') : T('Продолжить'), () => this.irName()))];
      else if (b.step === 'remove') body = [
        text(T('Удалить устройство и записанные кнопки пульта?')),
        row(btn(T('Отмена'), () => this.irStart(d), true), btn(T('Удалить'), () => this.irRemove()))];
      else if (b.step === 'search') body = [wait(T('Поиск Broadlink в домашней сети…')), row(cancel(true))];
      else if (b.step === 'none') body = [
        warn(T('Устройство не найдено.')),
        text(T('Проверьте, что RM4 mini включён и подключён к той же сети. Адрес можно ввести вручную.')),
        html`<input class="in" data-nav aria-label=${T('Адрес в сети')} placeholder=${T('Адрес в сети, например 192.168.1.40')} maxlength="100" value=${b.host || ''} onInput=${e => this.setState({ irOpen: Object.assign({}, this.state.irOpen, { host: e.target.value.trim() }) })}/>`,
        row(cancel(), btn(T('Искать снова'), () => this.irSearch(d), true), btn(T('Продолжить'), () => { const host = this.state.irOpen.host; if (host) this.irSearch(d, undefined, host); }))];
      else if (b.step === 'locked') body = [
        warn(T('RM4 mini заблокирован и не принимает команды.')),
        text(T('В приложении Broadlink откройте свойства устройства и выключите «Lock device».')),
        row(cancel(), btn(T('Проверить снова'), () => this.irSearch(d), true))];
      else if (b.step === 'nolib') body = [warn(T(ERRORS.no_lib)), row(btn(T('Закрыть'), () => this.irClose(), true))];
      else if (b.step === 'mode') body = [
        text(T('Какие кнопки есть на пульте устройства?')),
        option(T('Одна кнопка питания'), T('Она и включает, и выключает'), () => this.irLearn('power', 'one'), true),
        option(T('Отдельные кнопки'), T('Включение и выключение разными кнопками'), () => this.irLearn('on', 'two')),
        row(cancel())];
      else if (b.step === 'learn') body = b.failed
        ? [warn(T(b.failed)), row(cancel(), btn(T('Записать ещё раз'), () => this.irLearn(b.key), true))]
        : [text(T(KEY_TEXT[b.key])), wait(T('Ожидание сигнала…')), row(cancel(true))];
      else if (b.step === 'check') body = [
        text(T('Сигнал записан и отправлен устройству.')),
        text(T('Устройство отреагировало?')),
        row(btn(T('Отправить ещё раз'), () => this.irSend(b.key)), btn(T('Записать заново'), () => this.irLearn(b.key)),
          btn(T('Да'), () => (b.key === 'on' ? this.irLearn('off') : one ? this.irStep({ step: 'state' }) : this.irSave()), true))];
      else if (b.step === 'state') body = [
        text(T('Кнопка одна, поэтому сервер запоминает, включено ли устройство.')),
        text(T('Сейчас оно включено?')),
        row(btn(T('Включено'), () => this.irSave(true), true), btn(T('Выключено'), () => this.irSave(false)))];
      else if (b.step === 'done') body = [
        html`<span role="status" style="font-size: 15px; line-height: 1.5; color: #4ADE80">${T('Готово. Можно управлять голосом.')}</span>`,
        row(html`<button class="btn go" data-autofocus="true" onClick=${() => this.irClose()}>${T('Готово')}</button>`)];
      else if (!ready) body = [
        warn(T('Кнопки пульта не записаны.')),
        btn(T('Записать кнопки'), () => this.irSearch(d), true),
        manage(),
        row(btn(T('Закрыть'), () => this.irClose()))];
      else body = [
        one ? text(T('Одна кнопка питания. Если сервер ошибся с состоянием, отправьте сигнал ещё раз.')) : text(T('Записаны кнопки включения и выключения.')),
        one ? btn(T('Отправить сигнал питания'), () => this.irSend('power'))
          : html`<div data-nav-row style="display: flex; gap: 10px">${wide(T('Проверить включение'), () => this.irSend('on'))}${wide(T('Проверить выключение'), () => this.irSend('off'))}</div>`,
        btn(T('Записать заново'), () => this.irSearch(d)),
        manage(),
        row(btn(T('Закрыть'), () => this.irClose(), true))];
      return html`
  <div data-modal="irOpen" onClick=${() => this.irClose()} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${title} onClick=${e => e.stopPropagation()} style="width: 500px; max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #262932; border-radius: 20px; padding: 24px 28px; display: flex; flex-direction: column; gap: 12px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 24px; overflow-wrap: anywhere">${title}</span>
      ${body}
    </div>
  </div>`;
    }
  });
})();
