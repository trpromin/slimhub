/* Slimhub — лаунчер. Окно «Сети Wi-Fi». Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T, GREEN, YELLOW, GREY, focusEl, sigBars, sigWord, bandText } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({

    // ---------- Wi-Fi ----------
    // Окно «Сети Wi-Fi» (Настройки → Подключения), как в артефакте: список → пароль → «Подключаюсь…» → ошибка.
    // NetworkManager управляет только адаптером Wi-Fi (wifi.py), проводная сеть не затрагивается. Поиск и подключение
    // получают свои номера wfScanSeq / wfConnSeq: ответ прежнего запуска (после «Назад» или закрытия окна) ничего не меняет.
    openWifi() {
      this.idle = 0;
      const w = (this.state.stats && this.state.stats.wifi) || {};
      this.setState({ wifiOpen: true, wifiStep: 'list', wifiNets: null, wifiRadio: w.radio !== false, wifiListErr: '', wifiSel: null, wifiPass: '', wifiErr: '', wifiCode: '' }, () => this.wifiLoad(true));
    },
    closeWifi() {
      if (this.state.wifiStep === 'connecting') S.call('wifiCancel', {});
      this.wfScanSeq = (this.wfScanSeq || 0) + 1; this.wfConnSeq = (this.wfConnSeq || 0) + 1;
      this.setState({ wifiOpen: false, wifiStep: 'list', wifiSel: null, wifiPass: '', wifiErr: '', wifiScan: false });
    },
    // «Назад», «К списку», «Отмена»: с пароля, ошибки и подключения — к списку (подключение прерывается), со списка — закрыть окно.
    wifiBack() {
      const st = this.state.wifiStep;
      if (st === 'list') return this.closeWifi();
      if (st === 'connecting') S.call('wifiCancel', {});
      this.wfConnSeq = (this.wfConnSeq || 0) + 1;
      this.setState({ wifiStep: 'list', wifiSel: null, wifiPass: '', wifiErr: '' }, () => this.wifiLoad(false));
    },
    // Список сетей: сразу то, что NetworkManager уже знает; rescan — затем поиск заново (несколько секунд, «Поиск сетей…»).
    wifiLoad(rescan) {
      const seq = this.wfScanSeq = (this.wfScanSeq || 0) + 1;
      const live = () => seq === this.wfScanSeq && this.state.wifiOpen;
      const apply = r => {
        if (!live()) return false;
        if (r && r.ok) { this.setState({ wifiNets: r.networks || [], wifiRadio: r.radio !== false, wifiCur: r.current || null, wifiListErr: '' }); return r.radio !== false; }
        this.setState({ wifiNets: this.state.wifiNets || [], wifiListErr: (r && r.error) || T('нет ответа') });
        return false;
      };
      this.setState({ wifiScan: !!rescan });
      S.call('wifiList', {}).then(r => {
        if (!apply(r) || !rescan) { if (live()) this.setState({ wifiScan: false }); return; }
        S.call('wifiList', { rescan: true }).then(r2 => { apply(r2); if (live()) this.setState({ wifiScan: false }); });
      });
    },
    wifiPick(n) {
      if (n.in_use) return this.notify(T('Уже подключено к «{x}»', { x: n.ssid }));
      if (n.kind === 'enterprise') return this.notify(T('Сети со входом по логину (802.1X) лаунчер не поддерживает'));
      if (n.kind === 'open' || n.saved) return this.wifiConnect(n, null);
      this.wifiAskPass(n);
    },
    wifiAskPass(n) {
      this.setState({ wifiStep: 'pass', wifiSel: n, wifiPass: '', wifiErr: '' }, () => this.wifiFocus('[data-wifi-pass]'));
    },
    wifiFocus(sel) {
      const root = this.modalRoot('wifiOpen'), el = root && root.querySelector(sel);
      if (el) focusEl(el);
    },
    wifiSubmit() {
      const s = this.state, n = s.wifiSel, p = s.wifiPass;
      if (!n) return;
      if (!p) return this.setState({ wifiErr: T('Введите пароль.') });
      if (n.kind === 'psk' && p.length < 8) return this.setState({ wifiErr: T('Пароль сети WPA — от 8 символов.') });
      if (n.kind === 'psk' && p.length > 63 && !/^[0-9a-fA-F]{64}$/.test(p)) return this.setState({ wifiErr: T('Пароль сети WPA — не длиннее 63 символов.') });
      this.wifiConnect(n, p);
    },
    wifiConnect(n, pass) {
      const seq = this.wfConnSeq = (this.wfConnSeq || 0) + 1;
      this.setState({ wifiStep: 'connecting', wifiSel: n, wifiErr: '' });
      S.call('wifiConnect', pass ? { ssid: n.ssid, password: pass } : { ssid: n.ssid }).then(r => {
        if (seq !== this.wfConnSeq || !this.state.wifiOpen || this.state.wifiStep !== 'connecting') return;
        if (r && r.ok) {
          this.setState({ wifiStep: 'list', wifiSel: null, wifiPass: '', wifiErr: '', wifiCur: n.ssid }, () => this.wifiLoad(false));
          this.notify(T('Wi-Fi: подключено к «{x}»', { x: n.ssid }));
          return;
        }
        if (r && r.code === 'cancelled') return;
        this.setState({ wifiStep: 'err', wifiErr: (r && r.error) || T('нет ответа'), wifiCode: (r && r.code) || 'failed', wifiPass: '' }, () => this.wifiFocus('[data-autofocus]'));
      });
    },
    wifiForget(n) {
      S.call('wifiForget', { ssid: n.ssid }).then(r => {
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(T('Сеть «{x}» забыта', { x: n.ssid }));
        if (this.state.wifiOpen) this.wifiLoad(false);
      });
    },
    // Переключатель в заголовке окна и кнопка «Включить Wi-Fi». Выключение рвёт подключение; при включении
    // NetworkManager сам возвращается к сохранённой сети (autoconnect), список ищется заново.
    wifiRadioSet(on) {
      if (this.wfRadioBusy) return;
      this.wfRadioBusy = true;
      this.wfScanSeq = (this.wfScanSeq || 0) + 1;   // ответ идущего поиска уже не нужен
      S.call('wifiRadio', { on }).then(r => {
        this.wfRadioBusy = false;
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(on ? T('Wi-Fi включён') : T('Wi-Fi выключен'));
        if (!on) return this.setState({ wifiRadio: false, wifiNets: [], wifiCur: null, wifiScan: false, wifiListErr: '' });
        this.setState({ wifiRadio: true, wifiNets: null, wifiScan: true, wifiListErr: '' });
        if (this.state.wifiOpen) setTimeout(() => { if (this.state.wifiOpen) this.wifiLoad(true); }, 1500);   // адаптеру нужно время на запуск
      });
    },

    // Кнопка «Wi-Fi ›» в Настройки → Подключения: справа сеть или состояние. Нет адаптера — кнопки нет
    // (проводной сервер); NetworkManager недоступен — строка без кнопки с причиной под ней.
    wifiVals() {
      const w = this.state.stats && this.state.stats.wifi;
      if (!w || w.reason === 'no_adapter' || w.reason === 'pending') return null;
      const WHY = { no_nm: 'NetworkManager не установлен: sudo ./install.sh', nm_down: 'NetworkManager не запущен', nm_error: 'NetworkManager не ответил',
        unmanaged: 'Адаптером Wi-Fi управляет не NetworkManager', no_device: 'NetworkManager не видит адаптер Wi-Fi' };
      if (!w.available) return { val: T('недоступен'), color: YELLOW, sub: T(WHY[w.reason] || 'NetworkManager не ответил'), btn: false };
      if (!w.radio) return { val: T('выключен'), color: GREY, btn: true };
      if (!w.connected) return { val: T('не подключён'), color: YELLOW, btn: true };
      return { val: w.ssid, color: GREEN, btn: true };
    },

    // Окно «Сети Wi-Fi» (как в артефакте). Пароль — обычное поле: экранная клавиатура slimhub-osk появляется в нём сама.
    renderWifi() {
      const s = this.state, step = s.wifiStep, n = s.wifiSel;
      const close = () => this.closeWifi(), back = () => this.wifiBack();
      const row = 'display: flex; gap: 10px; justify-content: flex-end';
      const spin = px => html`<span aria-hidden="true" style=${'flex: none; width: ' + px + 'px; height: ' + px + 'px; box-sizing: border-box; border-radius: 50%; border: ' + (px > 18 ? 3 : 2) + 'px solid rgba(255,255,255,.2); border-top-color: var(--acc); animation: spin .8s linear infinite'}></span>`;
      const meta = x => [x.security || T('открытая сеть'), bandText(x.band)].filter(Boolean);
      const statsW = (s.stats && s.stats.wifi) || {};
      // пока список не получен, сеть берём из общей статистики (радио — тоже оттуда, при открытии окна)
      const radio = s.wifiRadio;
      const cur = !radio ? null : (s.wifiNets ? s.wifiCur : (statsW.connected ? statsW.ssid : null));
      let body;
      if (step === 'pass' && n) {
        const enter = e => { if (e.key === 'Enter') { e.preventDefault(); this.wifiSubmit(); } };
        body = html`
      <div style="display: flex; flex-direction: column; gap: 4px; min-width: 0"><span style="font: 700 20px Manrope, sans-serif; overflow-wrap: anywhere">${n.ssid}</span><span style="font-size: 13px; color: #8B98A7">${meta(n).concat(T('сигнал {x}', { x: sigWord(n.signal) })).join(' · ')}</span></div>
      <label style="display: flex; flex-direction: column; gap: 6px; font-size: 14px; color: #B4C0CC">${T('Пароль')}
        <input class="in" type="password" data-wifi-pass autocomplete="off" maxlength="64" value=${s.wifiPass} onInput=${e => this.setState({ wifiPass: e.target.value, wifiErr: '' })} onKeyDown=${enter} style="font-size: 18px"/>
      </label>
      ${s.wifiErr ? html`<span style="font-size: 13px; color: #FCA5A5">${s.wifiErr}</span>` : null}
      <div data-nav-row style=${row + '; margin-top: 4px'}><button class="btn" onClick=${back}>${T('Назад')}</button><button class="btn" onClick=${() => this.wifiSubmit()}>${T('Подключиться')}</button></div>`;
      } else if (step === 'connecting' && n) {
        body = html`
      <div style="height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; text-align: center">
        ${spin(26)}<span style="font-size: 16px; overflow-wrap: anywhere">${T('Подключаюсь к «{x}»…', { x: n.ssid })}</span>
      </div>
      <div data-nav-row style=${row}><button class="btn" onClick=${back}>${T('Отмена')}</button></div>`;
      } else if (step === 'err' && n) {
        const needPass = n.kind !== 'open' && (!n.saved || s.wifiCode === 'auth' || s.wifiCode === 'bad_password');
        body = html`
      <div style="min-height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; text-align: center">
        <span aria-hidden="true" style="width: 44px; height: 44px; box-sizing: border-box; border-radius: 50%; background: rgba(248,113,113,.14); border: 2px solid #F87171; color: #F87171; display: flex; align-items: center; justify-content: center; font-size: 24px">!</span>
        <span style="font: 700 18px Manrope, sans-serif; overflow-wrap: anywhere">${T('Не удалось подключиться к «{x}»', { x: n.ssid })}</span>
        <span style="font-size: 14px; color: #B4C0CC; line-height: 1.5">${s.wifiErr}</span>
      </div>
      <div data-nav-row style=${row}>
        <button class="btn" onClick=${back}>${T('К списку')}</button>
        ${needPass ? html`<button class="btn" data-autofocus onClick=${() => this.wifiAskPass(n)}>${T('Ввести пароль заново')}</button>`
          : html`<button class="btn" data-autofocus onClick=${() => this.wifiConnect(n, null)}>${T('Повторить')}</button>`}
      </div>`;
      } else {
        const nets = s.wifiNets || [];
        body = html`
      ${s.wifiScan ? html`<div style="display: flex; align-items: center; gap: 10px; font-size: 14px; color: #8B98A7">${spin(16)}${T('Поиск сетей…')}</div>` : null}
      ${s.wifiListErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.wifiListErr}</span>` : null}
      ${s.wifiNets && !nets.length && !s.wifiScan && !s.wifiListErr ? html`<span style="font-size: 14px; color: #8B98A7">${T('Сетей не найдено.')}</span>` : null}
      ${nets.length ? html`
      <div style="display: flex; flex-direction: column; gap: 8px; max-height: 330px; overflow-y: auto; margin: 0 -6px; padding: 2px 6px">
        ${nets.map(x => {
          const on = x.in_use, nb = sigBars(x.signal);
          const m = meta(x).concat(on ? [T('подключено')] : (x.saved ? [T('сохранена')] : [])).join(' · ');
          return html`
        <div data-nav-row style="display: flex; align-items: center; gap: 8px">
          <button class="wrow" onClick=${() => this.wifiPick(x)}>
            <span style="display: flex; flex-direction: column; gap: 2px; min-width: 0; text-align: left"><span style="font-weight: 600; font-size: 16px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${x.ssid}</span><span style=${'font-size: 12px; color: ' + (on ? GREEN : '#8B98A7')}>${m}</span></span>
            <span style="display: flex; align-items: center; gap: 12px; flex: none">
              ${x.kind !== 'open' ? html`<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#8B98A7" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" role="img" aria-label=${T('Защищённая сеть')}><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>` : null}
              <span role="img" aria-label=${T('сигнал {x}', { x: sigWord(x.signal) })} style="display: flex; align-items: flex-end; gap: 2px; height: 20px">${[1, 2, 3, 4].map(i => html`<i style=${'display: block; width: 4px; height: ' + (4 + i * 4) + 'px; border-radius: 1px; background: ' + (i <= nb ? '#E6EDF3' : 'rgba(255,255,255,.22)')}></i>`)}</span>
            </span>
          </button>
          ${x.saved ? html`<button class="ib" aria-label=${T('Забыть сеть «{x}»', { x: x.ssid })} onClick=${() => this.wifiForget(x)}><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg></button>` : null}
        </div>`;
        })}
      </div>` : null}
      <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Доступные сети Wi-Fi.')}</span>
      <div data-nav-row style=${row}>
        <button class="btn" data-autofocus onClick=${close}>${T('Закрыть')}</button>
        <button class="btn" disabled=${s.wifiScan} onClick=${() => this.wifiLoad(true)}>${T('Обновить список')}</button>
      </div>`;
      }
      // Радио выключено: вместо списка — заглушка с кнопкой включения (шаги пароля и подключения сюда не доходят).
      if (!radio && step === 'list') body = html`
      ${s.wifiListErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.wifiListErr}</span>` : null}
      <div style="height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; text-align: center">
        <span style="font: 700 18px Manrope, sans-serif">${T('Wi-Fi выключен')}</span>
        <span style="font-size: 14px; color: #B4C0CC">${T('Включите его, чтобы увидеть доступные сети.')}</span>
      </div>
      <div data-nav-row style=${row}>
        <button class="btn" onClick=${close}>${T('Закрыть')}</button>
        <button class="btn" data-autofocus onClick=${() => this.wifiRadioSet(true)}>${T('Включить Wi-Fi')}</button>
      </div>`;
      return html`
  <div data-modal="wifiOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label="Wi-Fi" onClick=${e => e.stopPropagation()} style="width: 600px; max-height: 680px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 16px; min-width: 0">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">Wi-Fi</span>
        <span style="display: flex; align-items: center; gap: 14px; min-width: 0">
          <span style=${'font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: ' + (!radio ? GREY : (cur ? GREEN : YELLOW))}>● ${!radio ? T('Выключен') : (cur ? T('Подключено: {x}', { x: cur }) : T('Нет подключения'))}</span>
          <button class=${radio ? 'sw on' : 'sw'} aria-label="Wi-Fi" aria-pressed=${radio ? 'true' : 'false'} onClick=${() => this.wifiRadioSet(!radio)}></button>
        </span>
      </div>
      ${body}
    </div>
  </div>`;
    },
  });
})();
