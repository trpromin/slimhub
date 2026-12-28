/* Slimhub — лаунчер. Окно «Bluetooth». Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T, GREEN, YELLOW, GREY, focusEl, BT_KIND, btIcon } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({

    // ---------- Bluetooth ----------
    // Окно «Bluetooth» (Настройки → Подключения), как в артефакте: «Мои устройства» и «Доступные устройства»,
    // нажатие подключает или отключает. Подключение идёт в фоне (bluetooth.py), окно опрашивает его раз в секунду:
    // клавиатуре при сопряжении показывается код (шаг code), его набирают на ней и нажимают Enter.
    // Поиск и подключение получают свои номера btScanSeq / btConnSeq, как у Wi-Fi.
    openBt() {
      this.idle = 0;
      const b = (this.state.stats && this.state.stats.bt) || {};
      this.setState({ btOpen: true, btStep: 'list', btDevs: null, btPower: b.powered !== false, btListErr: '', btSel: null, btErr: '', btPass: null }, () => this.btLoad(true));
      this.btSetVisible(true);
    },
    // Пока окно открыто, сервер виден другим устройствам и принимает сопряжение, которое начинает телефон.
    btSetVisible(on) {
      S.call('btVisible', { on }).then(r => {
        if (r && r.ok) this.setState({ btVisible: !!r.visible, btAlias: r.alias || this.state.btAlias });
        else this.setState({ btVisible: false });
      });
    },
    // Ответ на запрос устройства: разрешить (оно станет доверенным) или отклонить.
    btAnswer(accept) {
      const r = this.state.btReq;
      if (!r) return;
      S.call('btAnswer', { id: r.id, accept: !!accept });
      this.setState({ btReq: null });
      if (accept && r.type !== 'display') {
        this.notify(T('Bluetooth: «{x}» разрешено', { x: r.name }));
        if (this.state.btOpen && this.state.btStep === 'list') setTimeout(() => { if (this.state.btOpen) this.btLoad(false); }, 3000);
      }
    },
    closeBt() {
      this.btSetVisible(false);
      if (this.state.btStep === 'connecting' || this.state.btStep === 'code') S.call('btConnect', { action: 'cancel' });
      this.btScanSeq = (this.btScanSeq || 0) + 1; this.btConnSeq = (this.btConnSeq || 0) + 1;
      clearTimeout(this.btPollT);
      this.setState({ btOpen: false, btStep: 'list', btSel: null, btErr: '', btPass: null, btScan: false });
    },
    btBack() {
      const st = this.state.btStep;
      if (st === 'list') return this.closeBt();
      if (st === 'connecting' || st === 'code') S.call('btConnect', { action: 'cancel' });
      this.btConnSeq = (this.btConnSeq || 0) + 1;
      clearTimeout(this.btPollT);
      this.setState({ btStep: 'list', btSel: null, btErr: '', btPass: null }, () => this.btLoad(false));
    },
    // Список: сразу то, что BlueZ уже знает; scan — затем поиск заново (~8 с, «Поиск устройств…»).
    btLoad(scan) {
      const seq = this.btScanSeq = (this.btScanSeq || 0) + 1;
      const live = () => seq === this.btScanSeq && this.state.btOpen;
      const apply = r => {
        if (!live()) return false;
        if (r && r.ok) { this.setState({ btDevs: r.devices || [], btPower: r.powered !== false, btListErr: '', btAlias: r.alias || this.state.btAlias }); return r.powered !== false; }
        this.setState({ btDevs: this.state.btDevs || [], btListErr: (r && r.error) || T('нет ответа') });
        return false;
      };
      this.setState({ btScan: !!scan });
      S.call('btList', {}).then(r => {
        if (!apply(r) || !scan) { if (live()) this.setState({ btScan: false }); return; }
        S.call('btList', { scan: true }).then(r2 => { apply(r2); if (live()) this.setState({ btScan: false }); });
      });
    },
    btPick(d) {
      if (d.connected) return this.btDisconnect(d);
      this.btConnect(d);
    },
    btConnect(d) {
      const seq = this.btConnSeq = (this.btConnSeq || 0) + 1;
      const live = () => seq === this.btConnSeq && this.state.btOpen;
      clearTimeout(this.btPollT);
      this.setState({ btStep: 'connecting', btSel: d, btErr: '', btPass: null, btConfirm: false });
      const handle = r => {
        if (!live()) return;
        const st = r && r.state;
        if (!r || (!r.ok && st !== 'failed')) return this.setState({ btStep: 'err', btErr: (r && r.error) || T('нет ответа') }, () => this.btFocus('[data-autofocus]'));
        if (st === 'working' || st === 'passkey') {
          if (st === 'passkey' && (this.state.btStep !== 'code' || this.state.btPass !== r.passkey)) this.setState({ btStep: 'code', btPass: r.passkey, btConfirm: !!r.confirm });
          else if (st === 'working' && this.state.btStep !== 'connecting') this.setState({ btStep: 'connecting', btPass: null });
          this.btPollT = setTimeout(() => S.call('btConnect', { action: 'status' }).then(handle), 1000);
          return;
        }
        if (st === 'done') {
          const audio = d.kind === 'headphones' || d.kind === 'speaker';
          this.notify(T('Bluetooth: подключено «{x}»', { x: r.name || d.name }) + (audio ? T('. Звук идёт на него') : ''));
          this.setState({ btStep: 'list', btSel: null, btPass: null }, () => this.btLoad(false));
          return;
        }
        if (st === 'failed') this.setState({ btStep: 'err', btErr: r.error || T('ошибка') }, () => this.btFocus('[data-autofocus]'));
      };
      S.call('btConnect', { action: 'start', mac: d.mac }).then(handle);
    },
    btFocus(sel) {
      const root = this.modalRoot('btOpen'), el = root && root.querySelector(sel);
      if (el) focusEl(el);
    },
    btDisconnect(d) {
      S.call('btDisconnect', { mac: d.mac }).then(r => {
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(T('Bluetooth: «{x}» отключено', { x: d.name }));
        if (this.state.btOpen) this.btLoad(false);
      });
    },
    btForget(d) {
      S.call('btForget', { mac: d.mac }).then(r => {
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(T('Устройство «{x}» удалено', { x: d.name }));
        if (this.state.btOpen) this.btLoad(false);
      });
    },
    // Переключатель в заголовке окна и кнопка «Включить Bluetooth».
    btPowerSet(on) {
      if (this.btPowerBusy) return;
      this.btPowerBusy = true;
      this.btScanSeq = (this.btScanSeq || 0) + 1;
      S.call('btPower', { on }).then(r => {
        this.btPowerBusy = false;
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(on ? T('Bluetooth включён') : T('Bluetooth выключен'));
        if (!on) return this.setState({ btPower: false, btDevs: [], btScan: false, btListErr: '', btVisible: false });
        this.setState({ btPower: true, btDevs: null, btScan: true, btListErr: '' });
        if (this.state.btOpen) setTimeout(() => { if (this.state.btOpen) { this.btLoad(true); this.btSetVisible(true); } }, 1000);
      });
    },

    // Кнопка «Bluetooth ›» там же: справа подключённые устройства или состояние. Нет адаптера — кнопки нет.
    btVals() {
      const b = this.state.stats && this.state.stats.bt;
      if (!b || b.reason === 'no_adapter' || b.reason === 'pending') return null;
      const WHY = { no_bluez: 'BlueZ не установлен: sudo ./install.sh', bluez_down: 'Служба Bluetooth не запущена',
        bluez_error: 'Служба Bluetooth не ответила', no_controller: 'Служба Bluetooth не видит адаптер', denied: 'Нет прав на Bluetooth: sudo ./install.sh (группа bluetooth)' };
      if (!b.available) return { val: T('недоступен'), color: YELLOW, sub: T(WHY[b.reason] || 'Служба Bluetooth не ответила'), btn: false };
      if (!b.powered) return { val: T('выключен'), color: GREY, btn: true };
      const names = (b.connected || []).map(d => d.name);
      if (!names.length) return { val: T('нет устройств'), color: GREY, btn: true };
      return { val: names.join(', '), color: GREEN, btn: true };
    },

    // Запрос от устройства, которое само начало сопряжение (телефон в приложении-пульте, клавиатура): поверх всего.
    // confirm — тот же код на устройстве, auth/service — без кода, display — код набирают на самом устройстве.
    renderBtReq() {
      const r = this.state.btReq, code = String(r.passkey || '').replace(/^(\d{3})(\d{3})$/, '$1 $2');
      const ask = r.type !== 'display';
      const title = r.type === 'display' ? T('Наберите на «{x}» этот код и нажмите Enter', { x: r.name })
        : (r.type === 'confirm' ? T('«{x}» хочет сопрячься с сервером', { x: r.name }) : T('«{x}» хочет подключиться к серверу', { x: r.name }));
      return html`
  <div data-modal="btReq" style="position: absolute; inset: 0; z-index: 40; background: rgba(0,0,0,.6); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="alertdialog" aria-label=${T('Запрос Bluetooth')} style="width: 560px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; align-items: center; gap: 14px; text-align: center; animation: zoom .25s both">
      <span aria-hidden="true" style="width: 56px; height: 56px; border-radius: 14px; background: rgba(255,255,255,.07); display: flex; align-items: center; justify-content: center">${btIcon(r.kind, '#C9D4DF')}</span>
      <span style="font: 700 13px Manrope, sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--acc-text)">${T('Запрос Bluetooth')}</span>
      <span style="font: 700 22px Manrope, sans-serif; overflow-wrap: anywhere">${title}</span>
      ${r.type === 'confirm' ? html`<span style="font-size: 14px; color: #B4C0CC">${T('Разрешите, если на устройстве тот же код')}</span>` : null}
      ${code ? html`<span role="status" aria-label=${T('Код сопряжения: {x}', { x: r.passkey })} style="font: 700 52px Manrope, sans-serif; letter-spacing: .14em; padding: 12px 28px; border-radius: 14px; border: 1px solid var(--on-bd); background: rgba(255,255,255,.05)">${code}</span>` : null}
      ${r.type === 'auth' || r.type === 'service' ? html`<span style="font-size: 14px; color: #B4C0CC">${T('Разрешайте, только если подключаете это устройство сами.')}</span>` : null}
      <div data-nav-row style="display: flex; gap: 10px; justify-content: center; margin-top: 6px">
        ${ask ? html`<button class="btn" onClick=${() => this.btAnswer(false)}>${T('Отклонить')}</button>
        <button class="btn go" data-autofocus onClick=${() => this.btAnswer(true)}>${T('Разрешить')}</button>`
          : html`<button class="btn go" data-autofocus onClick=${() => this.btAnswer(false)}>${T('Скрыть')}</button>`}
      </div>
    </div>
  </div>`;
    },

    // Окно «Bluetooth» (как в артефакте): переключатель в заголовке, «Мои устройства» и «Доступные устройства»,
    // код сопряжения для клавиатуры, подключение и ошибка.
    renderBt() {
      const s = this.state, step = s.btStep, d = s.btSel, on = s.btPower;
      const close = () => this.closeBt(), back = () => this.btBack();
      const row = 'display: flex; gap: 10px; justify-content: flex-end';
      const spin = px => html`<span aria-hidden="true" style=${'flex: none; width: ' + px + 'px; height: ' + px + 'px; box-sizing: border-box; border-radius: 50%; border: ' + (px > 18 ? 3 : 2) + 'px solid rgba(255,255,255,.2); border-top-color: var(--acc); animation: spin .8s linear infinite'}></span>`;
      const statsB = (s.stats && s.stats.bt) || {};
      const nConn = !on ? 0 : (s.btDevs ? s.btDevs.filter(x => x.connected).length : (statsB.connected || []).length);
      let body;
      if (step === 'code' && d) {
        const code = String(s.btPass || '').replace(/^(\d{3})(\d{3})$/, '$1 $2');
        body = html`
      <div style="display: flex; flex-direction: column; align-items: center; gap: 12px; text-align: center; padding: 8px 0">
        <span style="font: 700 18px Manrope, sans-serif; overflow-wrap: anywhere">${d.name}</span>
        <span style="font-size: 14px; color: #B4C0CC">${s.btConfirm ? T('Проверьте, что на устройстве тот же код, и подтвердите') : T('Наберите этот код на клавиатуре и нажмите Enter')}</span>
        <span role="status" aria-label=${T('Код сопряжения: {x}', { x: s.btPass || '' })} style="font: 700 52px Manrope, sans-serif; letter-spacing: .14em; padding: 12px 28px; border-radius: 14px; border: 1px solid var(--on-bd); background: rgba(255,255,255,.05)">${code}</span>
        <span style="display: flex; align-items: center; gap: 10px; font-size: 14px; color: #8B98A7">${spin(16)}${s.btConfirm ? T('Жду подтверждения…') : T('Жду ввода кода…')}</span>
      </div>
      <div data-nav-row style=${row}><button class="btn" data-autofocus onClick=${back}>${T('Отмена')}</button></div>`;
      } else if (step === 'connecting' && d) {
        body = html`
      <div style="height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; text-align: center">
        ${spin(26)}<span style="font-size: 16px; overflow-wrap: anywhere">${T('Подключаюсь к «{x}»…', { x: d.name })}</span>
      </div>
      <div data-nav-row style=${row}><button class="btn" data-autofocus onClick=${back}>${T('Отмена')}</button></div>`;
      } else if (step === 'err' && d) {
        body = html`
      <div style="min-height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; text-align: center">
        <span aria-hidden="true" style="width: 44px; height: 44px; box-sizing: border-box; border-radius: 50%; background: rgba(248,113,113,.14); border: 2px solid #F87171; color: #F87171; display: flex; align-items: center; justify-content: center; font-size: 24px">!</span>
        <span style="font: 700 18px Manrope, sans-serif; overflow-wrap: anywhere">${T('Не удалось подключиться к «{x}»', { x: d.name })}</span>
        <span style="font-size: 14px; color: #B4C0CC; line-height: 1.5">${s.btErr}</span>
      </div>
      <div data-nav-row style=${row}>
        <button class="btn" onClick=${back}>${T('К списку')}</button>
        <button class="btn" data-autofocus onClick=${() => this.btConnect(d)}>${T('Повторить')}</button>
      </div>`;
      } else if (!on) {
        body = html`
      ${s.btListErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.btListErr}</span>` : null}
      <div style="height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; text-align: center">
        <span style="font: 700 18px Manrope, sans-serif">${T('Bluetooth выключен')}</span>
        <span style="font-size: 14px; color: #B4C0CC">${T('Включите его, чтобы подключить пульт, клавиатуру или наушники.')}</span>
      </div>
      <div data-nav-row style=${row}>
        <button class="btn" onClick=${close}>${T('Закрыть')}</button>
        <button class="btn" data-autofocus onClick=${() => this.btPowerSet(true)}>${T('Включить Bluetooth')}</button>
      </div>`;
      } else {
        const devs = s.btDevs || [];
        const head = t => html`<span style="font-size: 12px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: #8B98A7; padding: 6px 2px 0">${t}</span>`;
        const item = x => {
          const c = x.connected;
          const meta = [T(BT_KIND[x.kind] || BT_KIND.other), c ? T('подключено') : (x.paired ? T('не подключено') : T('режим сопряжения')),
            c && x.battery != null ? T('заряд {x} %', { x: x.battery }) : null].filter(Boolean).join(' · ');
          return html`
        <div data-nav-row style="display: flex; align-items: center; gap: 8px">
          <button class="wrow" onClick=${() => this.btPick(x)}>
            <span style="display: flex; align-items: center; gap: 14px; min-width: 0">
              <span aria-hidden="true" style="flex: none; width: 40px; height: 40px; border-radius: 10px; background: rgba(255,255,255,.07); display: flex; align-items: center; justify-content: center">${btIcon(x.kind, c ? GREEN : '#C9D4DF')}</span>
              <span style="display: flex; flex-direction: column; gap: 2px; min-width: 0; text-align: left"><span style="font-weight: 600; font-size: 16px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${x.name}</span><span style=${'font-size: 12px; color: ' + (c ? GREEN : '#8B98A7')}>${meta}</span></span>
            </span>
            <span style=${'flex: none; font-size: 13px; color: ' + (c ? '#B4C0CC' : '#E6EDF3')}>${c ? T('Отключить') : (x.paired ? T('Подключить') : T('Сопрячь'))}</span>
          </button>
          ${x.paired ? html`<button class="ib" aria-label=${T('Удалить устройство «{x}»', { x: x.name })} onClick=${() => this.btForget(x)}><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg></button>` : null}
        </div>`;
        };
        const mine = devs.filter(x => x.paired), near = devs.filter(x => !x.paired);
        body = html`
      ${s.btScan ? html`<div style="display: flex; align-items: center; gap: 10px; font-size: 14px; color: #8B98A7">${spin(16)}${T('Поиск устройств…')}</div>` : null}
      ${s.btListErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.btListErr}</span>` : null}
      ${s.btDevs && !devs.length && !s.btScan && !s.btListErr ? html`<span style="font-size: 14px; color: #8B98A7">${T('Устройств не найдено.')}</span>` : null}
      ${devs.length ? html`
      <div style="display: flex; flex-direction: column; gap: 8px; max-height: 360px; overflow-y: auto; margin: 0 -6px; padding: 2px 6px">
        ${mine.length ? head(T('Мои устройства')) : null}${mine.map(item)}
        ${near.length ? head(T('Доступные устройства')) : null}${near.map(item)}
      </div>` : null}
      <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Чтобы подключить новое устройство, переведите его в режим сопряжения.')}${s.btVisible ? ' ' + T('Пока окно открыто, сервер виден как «{x}»: подключаться можно и с телефона.', { x: s.btAlias || 'slimhub' }) : ''}</span>
      <div data-nav-row style=${row}>
        <button class="btn" data-autofocus onClick=${close}>${T('Закрыть')}</button>
        <button class="btn" disabled=${s.btScan} onClick=${() => this.btLoad(true)}>${T('Найти устройства')}</button>
      </div>`;
      }
      const headTxt = !on ? T('Выключен') : (nConn ? T('Подключено: {x}', { x: nConn }) : T('Нет подключённых'));
      return html`
  <div data-modal="btOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label="Bluetooth" onClick=${e => e.stopPropagation()} style="width: 600px; max-height: 680px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 16px; min-width: 0">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">Bluetooth</span>
        <span style="display: flex; align-items: center; gap: 14px; min-width: 0">
          <span style=${'font-size: 14px; white-space: nowrap; color: ' + (!on ? GREY : (nConn ? GREEN : YELLOW))}>● ${headTxt}</span>
          <button class=${on ? 'sw on' : 'sw'} aria-label="Bluetooth" aria-pressed=${on ? 'true' : 'false'} disabled=${step === 'connecting' || step === 'code'} onClick=${() => this.btPowerSet(!on)}></button>
        </span>
      </div>
      ${body}
    </div>
  </div>`;
    },
  });
})();
