/* Slimhub — лаунчер. Выходы звука и изображения, питание устройств. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({
    // ---------- Настройки → Изображение и звук ----------
    async outLoad() {
      const r = await S.call('outputs', {});
      if (r && r.ok) this.setState({ outData: r });
    },
    async outAudio(r) {
      if (r.audio) return;
      const res = await S.call('outputsAudio', { id: r.id });
      if (res && res.ok) this.notify(T('Звук: {x}', { x: r.label }));
      else this.notify(T('Звук не переключён: {x}', { x: (res && res.error) || '?' }));
      this.outLoad();
    },
    // Картинка на выходе. Последний выход с картинкой не выключается (подсказка под списком); выключение картинки
    // требует подтверждения, иначе через 12 с откат (Python откатит и сам через 15 с, если интерфейс не ответит).
    async outPicture(r, rows) {
      const pics = rows.filter(x => x.picture);
      if (r.picture && pics.length <= 1) {
        clearTimeout(this.outGuardT);
        this.setState({ outGuard: r.id });
        this.outGuardT = setTimeout(() => this.setState({ outGuard: null }), 6000);
        return;
      }
      const off = !!r.picture;
      const next = off ? pics.filter(x => x.id !== r.id) : pics.concat([r]);
      const res = await S.call('outputsPicture', { picture: next.map(x => x.connector), confirm: off });
      if (!res || !res.ok) { this.notify(T('Картинка не переключена: {x}', { x: (res && res.error) || '?' })); return; }
      this.setState({ outData: res, outGuard: null });
      if (off) {
        this.outConfirmStop();
        this.setState({ outConfirm: { left: 12, name: next[0].label } });
        this.outConfirmT = setInterval(() => {
          const c = this.state.outConfirm;
          if (!c) return this.outConfirmStop();
          if (c.left <= 1) this.outConfirmAnswer(false);
          else this.setState({ outConfirm: { ...c, left: c.left - 1 } });
        }, 1000);
      }
    },
    // Голосом «картинку на проектор»: картинка только на этом выходе. Прежний экран гаснет — подтверждение 12 с
    // и откат, как в настройках.
    async outPictureOnly(r, word) {
      const res = await S.call('outputsPicture', { picture: [r.connector], confirm: true });
      if (!res || !res.ok) { this.notify(T('Картинка не переключена: {x}', { x: (res && res.error) || '?' })); return; }
      this.setState({ outData: res });
      this.notify(T('Изображение: {x}', { x: r.label }) + (word ? ' · ' + T('запомнил «{w}»', { w: word }) : ''));
      this.outConfirmStop();
      this.setState({ outConfirm: { left: 12, name: r.label } });
      this.outConfirmT = setInterval(() => {
        const c = this.state.outConfirm;
        if (!c) return this.outConfirmStop();
        if (c.left <= 1) this.outConfirmAnswer(false);
        else this.setState({ outConfirm: { ...c, left: c.left - 1 } });
      }, 1000);
    },
    outConfirmStop() {
      clearInterval(this.outConfirmT);
      this.outConfirmT = null;
      if (this.state.outConfirm) this.setState({ outConfirm: null });
    },
    async outConfirmAnswer(keep) {
      this.outConfirmStop();
      await S.call('outputsConfirm', { keep });
      if (!keep) { this.notify(T('Настройки выходов возвращены')); setTimeout(() => this.outLoad(), 1500); }
    },

    renderOutputsTab(o) {
      const { sw, toggleRow, flip, choice, mk } = o, s = this.state, d = s.outData;
      const rows = (d && d.rows) || [];
      const svg = (p, size = 22) => html`<svg width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
      const ICO = {
        hdmi: html`<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 21h8M12 17v4"/>`,
        bt: html`<path d="M4 14v-2a8 8 0 0116 0v2"/><path d="M4 14h3v6H5a1 1 0 01-1-1v-5zM20 14h-3v6h2a1 1 0 001-1v-5z"/>`,
        spdif: html`<path d="M9 3v5M15 3v5M7 8h10v4a5 5 0 01-10 0V8zM12 17v4"/>`,
        other: html`<rect x="3" y="7" width="18" height="10" rx="2"/><circle cx="8" cy="12" r="1.6"/><path d="M13 10h5M13 14h5"/>`
      };
      const ico = k => ICO[{ dp: 'hdmi', panel: 'hdmi' }[k] || k] || ICO.other;
      const sub = r => r.absent ? T('не подключён') : r.picture === null
        ? ({ bt: T('Bluetooth'), spdif: T('Цифровой выход'), analog: T('Аналоговый выход'), hdmi: T('Выход звука HDMI') }[r.kind] || T('Выход звука'))
        : [r.w && r.h ? r.w + '×' + r.h : '', r.hz ? r.hz + ' ' + T('Гц') : '', r.picture ? '' : T('чёрный экран')].filter(Boolean).join(' · ');
      const dash = html`<span style="height: 30px; display: flex; align-items: center; color: #8B98A7">—</span>`;
      const col = (label, inner) => html`<div style="flex: none; width: 70px; display: flex; flex-direction: column; align-items: center; gap: 6px"><span style="font-size: 11px; color: #8B98A7">${label}</span>${inner}</div>`;
      const pics = rows.filter(r => r.picture).length;
      const guard = rows.find(r => r.id === s.outGuard);
      const sel = rows.filter(r => r.audioOk), cyc = s.outCycle;
      const inCycle = sel.filter(r => !Array.isArray(cyc) || !cyc.length || cyc.includes(r.id)).length;
      return html`
        <section class="grp"><span class="gh">${T('Найденные выходы')}</span>
          ${!d ? html`<span style="color: #8B98A7">…</span>` : null}
          ${d && d.sway === false ? html`<span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('sway недоступен: выходы изображения не видны.')}</span>` : null}
          ${d && !rows.length ? html`<span style="font-size: 13px; color: #8B98A7">${T('Выходы не найдены.')}</span>` : null}
          <div class="outs" style="display: flex; flex-direction: column; gap: 8px">
            ${rows.map(r => { const locked = r.picture && pics <= 1; return html`
            <div key=${r.id} data-nav-row=${r.absent ? null : true} style=${'display: flex; align-items: center; gap: 12px; padding: 12px 14px; border-radius: 14px; background: #000; border: 1px solid rgba(255,255,255,.1)' + (r.absent ? '; opacity: .45' : '')}>
              <span style="flex: none; width: 40px; height: 40px; border-radius: 10px; background: rgba(255,255,255,.06); color: var(--acc-text); display: flex; align-items: center; justify-content: center">${svg(ico(r.kind))}</span>
              <div style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px">
                <span style="font-weight: 600; font-size: 15px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${r.label}</span>
                <span style="font-size: 12px; color: #8B98A7">${sub(r)}</span>
              </div>
              ${col(T('Звук'), r.audioOk ? html`<button class=${sw(r.audio)} role="switch" aria-checked=${r.audio ? 'true' : 'false'} aria-disabled=${r.audio ? 'true' : null} aria-label=${T('Звук на выходе {x}', { x: r.label })} style=${r.audio ? 'opacity: .5' : ''} onClick=${() => this.outAudio(r)}></button>` : dash)}
              ${col(T('Картинка'), r.picture === null ? dash : html`<button class=${sw(r.picture)} role="switch" aria-checked=${r.picture ? 'true' : 'false'} aria-disabled=${locked ? 'true' : null} aria-label=${T('Картинка на выходе {x}', { x: r.label })} style=${locked ? 'opacity: .5' : ''} onClick=${() => this.outPicture(r, rows)}></button>`)}
            </div>`; })}
          </div>
          ${guard ? html`<span role="status" style="font-size: 13px; line-height: 1.5; color: var(--acc-text)">${T('Последний выход с картинкой. Сначала включите картинку на другом выходе.')}</span>` : null}
          <span style="font-size: 12.5px; line-height: 1.5; color: #8B98A7">${T('Без картинки выход остаётся включённым: иначе пропадёт звук.')}</span>
        </section>
        <section class="grp"><span class="gh">${T('Экран при простое')}</span>
          ${toggleRow(T('Не гасить выходы без картинки'), T('Звук не прервётся при гашении экрана'), s.outKeepAwake, () => { this.setState({ outKeepAwake: !s.outKeepAwake }); this.notify(s.outKeepAwake ? T('Гаснут все выходы') : T('Выходы без картинки не гаснут')); })}
          ${choice('off', T('Гасить экран через'), mk([[0, T('Никогда')], [900, T('15 мин')], [1800, T('30 мин')], [3600, T('1 ч')]], s.screenOff, 'screenOff', x => x[0] ? T('Экран выключится через {x}', { x: x[1] }) : T('Автовыключение экрана отключено')), { note: T('Во время видео экран не гаснет. Включить — любой клавишей.') })}
        </section>
        <section class="grp"><span class="gh">${T('Быстрое переключение звука')}</span>
          ${toggleRow(T('Удержание «Выкл. звук»'), T('Работает в любом приложении'), s.outLongMenu, () => { this.setState({ outLongMenu: !s.outLongMenu }); this.notify(s.outLongMenu ? T('Удержание «Выкл. звук» выключено') : T('Удержание «Выкл. звук» включено')); })}
          <button class="btn" data-nav aria-haspopup="dialog" disabled=${!sel.length} onClick=${() => this.setState({ cycleOpen: sel.filter(r => !Array.isArray(cyc) || !cyc.length || cyc.includes(r.id)).map(r => r.id) })} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Выходы для переключения')}</span><span style="color: #8B98A7">${T('{n} из {m}', { n: inCycle, m: sel.length })} ›</span>
          </button>
        </section>
        <section class="grp"><span class="gh">HDMI-CEC</span>
          <span style="font-size: 13px; color: #8B98A7; line-height: 1.45">${T('Кто кем управляет по кабелю HDMI. Сигнал телевизора никогда не выключает и не усыпляет сервер.')}</span>
          ${s.pwStatus && !s.pwStatus.cec ? html`<span style="font-size: 13px; color: #FFE600; line-height: 1.45">${T('Адаптер HDMI-CEC не найден: настройки подействуют после подключения.')}</span>` : null}
          ${toggleRow(T('Пульт телевизора управляет сервером'), T('Стрелки, OK, Back, пауза'), s.cecRemote, () => { if (s.cecRemote) this.setState({ confirm: 'cecRemoteOff' }); else { this.setState({ cecRemote: true }); this.notify(T('Пульт телевизора управляет сервером')); } })}
          ${toggleRow(T('Сервер управляет устройствами'), T('Включение и выключение телевизора и ресивера'), s.cecControl, flip('cecControl', T('Сервер не управляет телевизором и ресивером'), T('Сервер управляет устройствами')))}
          ${choice('cecpw', T('Кнопка питания на пульте ТВ'), mk([['none', T('Ничего')], ['menu', T('Меню питания')]], s.cecPower, 'cecPower', x => T('Кнопка питания на пульте ТВ') + ': ' + x[1]))}
          ${s.cecControl ? toggleRow(T('Переключать ТВ на сервер'), T('При подключении и включении; может перебить другой вход'), s.cecInput, flip('cecInput', T('Вход телевизора не переключается'), T('Переключать ТВ на сервер'))) : null}
        </section>
        ${this.renderDevPower(choice)}
        ${(() => {
          const on = s.outNames || {}, bn = s.btNames || {}, sn = s.setNames || {}, keys = Object.keys(on).concat(Object.keys(bn), Object.keys(sn));
          if (!keys.length) return null;
          const forget = (what, k) => { const x = Object.assign({}, s[what]); delete x[k]; this.setState({ [what]: x }); this.notify(T('Название «{w}» забыто', { w: k })); };
          return html`<section class="grp"><span class="gh">${T('Названия для голосового помощника')}</span>
            <span style="font-size: 13px; color: #8B98A7; line-height: 1.45">${T('Как вы называли выходы и устройства: «звук на ресивер», «подключи колонку». Помощник запоминает название, когда вы выбираете из списка.')}</span>
            ${Object.keys(on).map(k => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px">
              <span style="min-width: 0"><b>«${k}»</b><span style="color: #8B98A7"> → ${on[k].label}</span></span>
              <button class="btn" data-nav onClick=${() => forget('outNames', k)}>${T('Забыть')}</button></div>`)}
            ${Object.keys(bn).map(k => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px">
              <span style="min-width: 0"><b>«${k}»</b><span style="color: #8B98A7"> → ${bn[k].name} · Bluetooth</span></span>
              <button class="btn" data-nav onClick=${() => forget('btNames', k)}>${T('Забыть')}</button></div>`)}
            ${Object.keys(sn).map(k => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px">
              <span style="min-width: 0"><b>«${k}»</b><span style="color: #8B98A7"> → ${T(sn[k].title)}</span></span>
              <button class="btn" data-nav onClick=${() => forget('setNames', k)}>${T('Забыть')}</button></div>`)}
          </section>`;
        })()}`;
    },

    // Настройки → Изображение и звук: чем включаются и выключаются телевизор, монитор и ресивер (devpower.py)
    pwLoad() { S.call('devPowerStatus', {}).then(r => { if (r && r.ok) this.setState({ pwStatus: r }); }); },
    setDevPower(device, patch, done) {
      this.setState(s => ({ devPower: Object.assign({}, s.devPower, { [device]: Object.assign({}, (s.devPower || {})[device], patch) }) }),
        () => this.flushSettings().then(() => { this.pwLoad(); if (done) done(); }));
    },
    devPowerTest(device, on) {
      this.flushSettings().then(() => S.call('devPower', { devices: [device], on })).then(r => this.notify(window.SlimhubVoice.powerText(r && r.results, on)));
    },
    renderDevPower(choice) {
      const s = this.state, st = s.pwStatus;
      const METHOD = { auto: 'Автоматически', cec: 'HDMI-CEC', ddc: 'DDC/CI', dpms: 'Гасить выход', denon: 'Denon, Marantz', yamaha: 'Yamaha', onkyo: 'Onkyo, Pioneer', command: 'Своя команда', none: 'Не управлять' };
      const HINT = {
        cec: 'По HDMI через USB-адаптер Pulse-Eight; на устройстве должен быть включён HDMI-CEC.',
        ddc: 'Монитор засыпает по команде через кабель; DDC/CI в меню монитора должен быть включён.',
        dpms: 'Сервер перестаёт подавать картинку: монитор засыпает, телевизор может только погаснуть. Включается любой кнопкой.',
        denon: 'На ресивере включите сетевое управление в режиме ожидания (Network Control).',
        yamaha: 'Ресивер с MusicCast в той же сети.', onkyo: 'На ресивере включите Network Standby.',
        command: 'Команды из файла config.json, раздел devPower.', none: 'Голосовые команды для этого устройства не действуют.'
      };
      const block = (d, name) => {
        const info = (st && st.devices && st.devices[d]) || { resolved: 'none', methods: ['auto', 'none'] };
        const cfg = (s.devPower || {})[d] || {}, cur = cfg.method || 'auto', how = info.resolved;
        const items = info.methods.map(m => ({ label: T(METHOD[m]), cls: m === cur ? 'pill on' : 'pill', pick: () => this.setDevPower(d, { method: m }) }));
        const outs = (st && st.outputs) || [];
        const outItems = outs.map(o => ({ label: o.label, cls: cfg.output === o.name ? 'pill on' : 'pill', pick: () => this.setDevPower(d, { output: o.name }) }));
        return html`
          <div style="display: flex; flex-direction: column; gap: 10px">
            ${choice('pw_' + d, T(name), items, { val: cur === 'auto' ? T('Автоматически') + ' · ' + T(METHOD[how]) : T(METHOD[cur]) })}
            ${HINT[how] ? html`<span style="font-size: 13px; color: #8B98A7; line-height: 1.45">${T(HINT[how])}</span>` : null}
            ${['denon', 'yamaha', 'onkyo'].includes(how) ? html`<input class="in" data-nav aria-label=${T(name) + ': ' + T('адрес в сети')} placeholder=${T('Адрес в сети, например 192.168.1.40')} maxlength="100" value=${cfg.host || ''} onInput=${e => this.setState({ devPower: Object.assign({}, this.state.devPower, { [d]: Object.assign({}, cfg, { host: e.target.value.trim() }) }) })}/>` : null}
            ${d !== 'receiver' && outs.length > 1 && (how === 'dpms' || how === 'ddc') ? choice('pwo_' + d, T('Выход') + ' · ' + T(name), outItems, { val: (outs.find(o => o.name === cfg.output) || {}).label || T('не выбран') }) : null}
            ${how !== 'none' && (d === 'monitor' || s.cecControl) ? html`<div data-nav-row style="display: flex; gap: 10px">
              <button class="btn" data-nav aria-label=${T(name) + ': ' + T('Включить')} onClick=${() => this.devPowerTest(d, true)}>${T('Включить')}</button>
              <button class="btn" data-nav aria-label=${T(name) + ': ' + T('Выключить')} onClick=${() => this.devPowerTest(d, false)}>${T('Выключить')}</button></div>` : null}
          </div>`;
      };
      return html`
        <section class="grp"><span class="gh">${T('Включение и выключение голосом')}</span>
          <span style="font-size: 13px; color: #8B98A7; line-height: 1.45">${T('«Выключи телевизор», «включи ресивер», «выключи всё». Сервер этими командами не выключается.')}</span>
          ${st ? [block('tv', 'Телевизор'), block('monitor', 'Монитор'), block('receiver', 'Ресивер')] : html`<span style="font-size: 13px; color: #8B98A7">${T('Загрузка…')}</span>`}
        </section>`;
    },

    // Окно «Выходы для переключения»: какие выходы звука предлагает долгое «Меню». OK отмечает, «Подтвердить» сохраняет.
    renderOutCycle() {
      const s = this.state, draft = s.cycleOpen || [], rows = ((s.outData && s.outData.rows) || []).filter(r => r.audioOk);
      const close = () => this.setState({ cycleOpen: null });
      const flipRow = id => this.setState({ cycleOpen: draft.includes(id) ? draft.filter(x => x !== id) : draft.concat([id]) });
      const save = () => { this.setState({ outCycle: draft.length === rows.length ? null : draft, cycleOpen: null }); this.notify(T('Выходы для переключения сохранены')); };
      return html`
  <div data-modal="cycleOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Выходы для переключения')} onClick=${e => e.stopPropagation()} style="width: min(520px, calc(100% - 64px)); max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Выходы для переключения')}</span>
      <div style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px">
        ${rows.map((r, i) => { const on = draft.includes(r.id); return html`
          <button key=${r.id} class="btn" role="checkbox" aria-checked=${on ? 'true' : 'false'} data-autofocus=${i === 0 ? 'true' : null} onClick=${() => flipRow(r.id)}
            style="display: flex; justify-content: space-between; align-items: center; gap: 12px; min-height: 56px">
            <span style="font-weight: 600; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${r.label}</span>
          </button>`; })}
      </div>
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 6px">
        <button class="btn" onClick=${close}>${T('Отмена')}</button>
        <button class="btn" disabled=${!draft.length} onClick=${save}>${T('Подтвердить')}</button>
      </div>
    </div>
  </div>`;
    },

    // «Применить настройки?» после выключения картинки на выходе: по умолчанию в фокусе «Отмена», без ответа — откат.
    renderOutConfirm() {
      const c = this.state.outConfirm;
      return html`
  <div data-modal="outConfirm" style="position: absolute; inset: 0; z-index: 30; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="alertdialog" aria-label=${T('Применить настройки?')} style="width: 480px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Применить настройки?')}</span>
      <span style="font-size: 15px; color: #B4C0CC; line-height: 1.5">${T('Картинка перенесена на {name}. Без подтверждения настройки откатятся.', { name: c.name })}</span>
      <span role="timer" style="font-size: 13px; color: #8B98A7">${T('Откат через {n} с', { n: c.left })}</span>
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 6px">
        <button class="btn" data-autofocus="true" onClick=${() => this.outConfirmAnswer(false)}>${T('Отмена')}</button>
        <button class="btn" onClick=${() => this.outConfirmAnswer(true)}>${T('Подтвердить')}</button>
      </div>
    </div>
  </div>`;
    },
  });
})();
