/* Slimhub — лаунчер. Город, часы и часовой пояс, раскладки клавиатур. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T, KB_LANGS, wall, tzLabel, focusEl } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({
    // Окно «Город»: поле ввода, «Готово» или «Отмена» (прежний город).
    openCity() {
      this.idle = 0; this.cityBefore = this.state.city;
      this.setState({ cityOpen: true });
    },
    cancelCity() { this.setState({ cityOpen: false, city: this.cityBefore != null ? this.cityBefore : this.state.city }); },
    closeCity() { this.setState({ cityOpen: false, city: this.state.city.trim() }); },
    renderCity() {
      const s = this.state;
      const enter = e => { if (e.key === 'Enter') { e.preventDefault(); this.closeCity(); } };
      return html`
  <div data-modal="cityOpen" onClick=${() => this.cancelCity()} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Город')} onClick=${e => e.stopPropagation()} style="width: 440px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Город')}</span>
      <label for="city-in" style="font-size: 14px; color: #B4C0CC">${T('Для прогноза погоды. Можно по-русски или латиницей.')}</label>
      <input id="city-in" class="in" maxlength="60" value=${s.city} onInput=${e => this.setState({ city: e.target.value })} onKeyDown=${enter} style="width: 100%; box-sizing: border-box"/>
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 4px">
        <button class="btn" onClick=${() => this.cancelCity()}>${T('Отмена')}</button>
        <button class="btn" data-autofocus onClick=${() => this.closeCity()}>${T('Готово')}</button>
      </div>
    </div>
  </div>`;
    },

    clockLoad() {
      return S.call('clockState', {}).then(r => { if (r) this.setState({ clock: r }); return r; });
    },
    // {tz} | {ntp} | {time}: ответ — новое состояние часов или ошибка ({ok: false, error})
    clockSet(args) {
      return S.call('clockSet', args).then(r => {
        if (r && r.ok) { this.setState({ clock: r }); return r; }
        return r || { ok: false, error: T('нет ответа') };
      });
    },
    // Пояс сервера: из события stats (меняется и без лаунчера), иначе из ответа timedatectl, иначе при запуске
    clockTz() { const s = this.state; return (s.stats && s.stats.tz) || (s.clock && s.clock.tz) || S.boot.tz || null; },
    setNtp(on) {
      const c = this.state.clock;
      if (!c) return;
      if (on && !c.canNtp) { this.notify(T('Служба синхронизации времени не установлена: sudo ./install.sh')); return; }
      this.setState({ clock: { ...c, ntp: on } });
      this.clockSet({ ntp: on }).then(r => {
        if (r.ok) this.notify(on ? T('Синхронизация времени по сети включена') : T('Синхронизация времени по сети выключена'));
        else { this.setState({ clock: { ...this.state.clock, ntp: c.ntp } }); this.notify(r.error); }
      });
    },
    openTz() {
      this.setState({ tzOpen: true, tzQ: '', tzErr: '' });
      if (!this.state.tzZones) S.call('clockZones', {}).then(r => {
        if (r && r.ok) this.setState({ tzZones: r.zones });
        else this.setState({ tzZones: [], tzErr: (r && r.error) || T('нет ответа') });
      });
    },
    pickTz(id) {
      this.setState({ tzOpen: false });
      if (id === this.clockTz()) return;
      this.clockSet({ tz: id }).then(r => this.notify(r.ok ? T('Часовой пояс: {x}', { x: tzLabel(id) }) : r.error));
    },
    openTime() {
      const w = wall(new Date(), this.clockTz()), p2 = x => String(x).padStart(2, '0');
      this.setState({ timeOpen: true, tmD: p2(w.d), tmM: p2(w.mo), tmY: String(w.y), tmH: p2(w.h), tmMin: p2(w.mi), tmErr: '', tmBusy: false });
    },
    submitTime() {
      const s = this.state, n = x => (/^\d{1,4}$/.test(String(x).trim()) ? parseInt(x, 10) : NaN);
      const d = n(s.tmD), mo = n(s.tmM), y = n(s.tmY), h = n(s.tmH), mi = n(s.tmMin);
      if (!(y >= 2024 && y <= 2099)) return this.setState({ tmErr: T('Год — от 2024 до 2099.') });
      if (!(mo >= 1 && mo <= 12) || !(d >= 1 && d <= new Date(y, mo, 0).getDate())) return this.setState({ tmErr: T('Такой даты нет.') });
      if (!(h >= 0 && h <= 23) || !(mi >= 0 && mi <= 59)) return this.setState({ tmErr: T('Время — от 00:00 до 23:59.') });
      const p2 = x => String(x).padStart(2, '0');
      this.setState({ tmBusy: true, tmErr: '' });
      this.clockSet({ time: y + '-' + p2(mo) + '-' + p2(d) + ' ' + p2(h) + ':' + p2(mi) + ':00' }).then(r => {
        if (!this.state.timeOpen) return;
        if (r.ok) { this.setState({ timeOpen: false, tmBusy: false, now: new Date() }); this.notify(T('Дата и время установлены')); }
        else this.setState({ tmBusy: false, tmErr: r.error });
      });
    },
    renderTz() {
      const s = this.state, cur = this.clockTz(), close = () => this.setState({ tzOpen: false });
      // «buenos aires», «america / buenos» и «utc+03» тоже находятся
      const q = s.tzQ.trim().toLowerCase().replace(/\s*\/\s*/g, '/').replace(/ /g, '_').replace(/^gmt/, 'utc');
      const all = s.tzZones || [];
      const list = q ? all.filter(z => z.id.toLowerCase().includes(q) || ('utc' + z.offset).startsWith(q)) : all;
      // в пустой строке поиска видно, какой пояс выбран сейчас (список длинный и выбор может быть не на виду)
      const curZ = all.find(z => z.id === cur), curOff = curZ && curZ.offset ? ' · UTC' + curZ.offset : '';
      const ph = cur ? T('Сейчас: {x}', { x: tzLabel(cur) + curOff }) : T('Поиск: город или регион латиницей');
      return html`
  <div data-modal="tzOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Часовой пояс')} onClick=${e => e.stopPropagation()} style="width: 440px; max-height: 680px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Часовой пояс')}</span>
      <div data-nav-row style="display: flex"><button class="btn" data-autofocus onClick=${close} style="flex: 1">${T('Готово')}</button></div>
      <div data-nav-row class="srow"><label class="vsearch"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4"/></svg><input aria-label=${T('Поиск: город или регион латиницей')} placeholder=${ph} maxlength="40" value=${s.tzQ} onInput=${e => this.setState({ tzQ: e.target.value })}/></label>${window.SlimhubVoice.micButton(this, 'tz')}</div>
      ${!s.tzZones ? html`<span class="load" style="font-size: 14px; color: #8B98A7"><span class="spin" aria-hidden="true"></span>${T('Загрузка…')}</span>` : null}
      ${s.tzErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.tzErr}</span>` : null}
      ${s.tzZones && !list.length && !s.tzErr ? html`<span style="font-size: 14px; color: #8B98A7">${T('Ничего не найдено.')}</span>` : null}
      ${list.length ? html`
      <div role="radiogroup" aria-label=${T('Часовой пояс')} style="display: flex; flex-direction: column; gap: 8px; max-height: 400px; overflow-y: auto; margin: 0 -6px; padding: 2px 6px">
        ${list.map(z => html`
        <div key=${z.id} data-nav-row style="display: flex"><button class="wrow" role="radio" aria-checked=${z.id === cur ? 'true' : 'false'} onClick=${() => this.pickTz(z.id)}>
          <span style="font-weight: 600; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${tzLabel(z.id)}</span>
          <span style=${'flex: none; font-size: 13px; color: ' + (z.id === cur ? 'inherit' : '#8B98A7')}>${z.offset ? 'UTC' + z.offset : ''}</span>
        </button></div>`)}
      </div>` : null}
    </div>
  </div>`;
    },
    renderTime() {
      const s = this.state, c = s.clock || {}, close = () => this.setState({ timeOpen: false });
      const enter = e => { if (e.key === 'Enter') { e.preventDefault(); this.submitTime(); } };
      const field = (key, label, len, w, auto) => html`
        <label style="display: flex; flex-direction: column; gap: 6px; font-size: 13px; color: #8B98A7">${label}
          <input class="in" inputmode="numeric" data-autofocus=${auto ? 'true' : null} maxlength=${len} value=${s[key]} onInput=${e => this.setState({ [key]: e.target.value.replace(/\D/g, ''), tmErr: '' })} onKeyDown=${enter} style=${'width: ' + w + 'px; text-align: center; font-size: 20px'}/>
        </label>`;
      const body = c.ntp ? html`
      <span style="font-size: 15px; color: #B4C0CC; line-height: 1.5">${T('Сейчас время сверяется по сети. Чтобы задать его вручную, выключите синхронизацию.')}</span>
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 4px">
        <button class="btn" onClick=${close}>${T('Отмена')}</button>
        <button class="btn" data-autofocus onClick=${() => this.setNtp(false)}>${T('Выключить синхронизацию')}</button>
      </div>` : html`
      <div data-nav-row style="display: flex; align-items: flex-end; gap: 10px">
        ${field('tmD', T('День'), 2, 64)}${field('tmM', T('Месяц'), 2, 64)}${field('tmY', T('Год'), 4, 96)}
        <span style="width: 18px"></span>
        ${field('tmH', T('Час'), 2, 64)}<span style="font: 700 22px Manrope, sans-serif; padding-bottom: 8px">:</span>${field('tmMin', T('Минуты'), 2, 64)}
      </div>
      <span style="font-size: 13px; color: #8B98A7">${T('Время в поясе {x}.', { x: tzLabel(this.clockTz() || 'UTC') })}</span>
      ${s.tmErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.tmErr}</span>` : null}
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 4px">
        <button class="btn" onClick=${close}>${T('Отмена')}</button>
        <button class="btn" data-autofocus disabled=${s.tmBusy} onClick=${() => this.submitTime()}>${T('Готово')}</button>
      </div>`;
      return html`
  <div data-modal="timeOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Дата и время')} onClick=${e => e.stopPropagation()} style="width: 560px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Дата и время')}</span>
      ${body}
    </div>
  </div>`;
    },

    // ---------- раскладки физической клавиатуры (xkb.py: sway и ~/.config/slimhub/sway-keyboard.conf) ----------
    hwLoad() {
      return S.call('kbState', {}).then(r => { if (r) this.setState({ hw: r }); return r; });
    },
    openHw() {
      const lang = window.SlimhubI18n.lang;
      this.setState({ hwOpen: true, hwStep: 'list', hwQ: '', hwPick: null, hwErr: '' });
      this.hwLoad();
      if (!this.state.hwCat || this.state.hwCatLang !== lang)
        S.call('kbCatalog', { lang }).then(r => this.setState(r && r.ok ? { hwCat: r, hwCatLang: lang } : { hwErr: (r && r.error) || T('нет ответа') }));
    },
    hwBack() {
      const st = this.state.hwStep;
      if (st === 'list') return this.setState({ hwOpen: false });
      this.hwGo(st === 'variant' ? 'add' : 'list');
    },
    // Шаг окна: фокус — на главный элемент нового шага (поле поиска, первый вариант, кнопка «Добавить»)
    hwGo(step, extra) {
      this.setState({ hwStep: step, hwErr: '', ...(extra || {}) }, () => {
        const root = this.modalRoot('hwOpen'), el = root && root.querySelector('[data-autofocus]');
        if (el) focusEl(el);
      });
    },
    // Название раскладки из списка xkb-data: «Русский», «Русский (фонетическая)»; списка ещё нет — код
    hwName(x) {
      const cat = this.state.hwCat, l = cat && cat.layouts.find(y => y.id === x.layout);
      if (!l) return x.layout + (x.variant ? ' (' + x.variant + ')' : '');
      const v = x.variant && l.variants.find(y => y.id === x.variant);
      return v ? v.name : l.name;
    },
    hwShort(x) { return x.layout.toUpperCase() + (x.variant ? ' · ' + x.variant : ''); },
    hwCur() { const h = this.state.hw; return h && h.ok ? h : null; },
    // Применить сразу (swaymsg) и сохранить; ошибка остаётся в окне
    hwApply(layouts, sw, msg) {
      if (this.state.hwBusy) return Promise.resolve(null);
      this.setState({ hwBusy: true, hwErr: '' });
      return S.call('kbApply', { layouts, switch: sw }).then(r => {
        this.setState({ hwBusy: false });
        if (r && r.ok) { this.setState({ hw: r }); if (msg) this.notify(msg); return r; }
        this.setState({ hwErr: (r && r.error) || T('нет ответа') });
        return null;
      });
    },
    hwAdd(layout, variant) {
      const h = this.hwCur();
      if (!h) return;
      if (h.layouts.some(x => x.layout === layout && (x.variant || '') === variant)) { this.notify(T('Эта раскладка уже выбрана')); return; }
      if (h.layouts.length >= (h.max || 4)) { this.notify(T('Не больше {n} раскладок', { n: h.max || 4 })); return; }
      const item = { layout, variant };
      this.hwApply(h.layouts.concat(item), h.switch, T('Раскладка добавлена: {x}', { x: this.hwName(item) })).then(r => { if (r) this.hwGo('list'); });
    },
    hwRemove(i) {
      const h = this.hwCur();
      if (!h) return;
      if (h.layouts.length <= 1) { this.notify(T('Нужна хотя бы одна раскладка')); return; }
      const x = h.layouts[i];
      this.hwApply(h.layouts.filter((_, j) => j !== i), h.switch, T('Раскладка убрана: {x}', { x: this.hwName(x) }));
    },
    hwMove(i, d) {
      const h = this.hwCur();
      if (!h || i + d < 0 || i + d >= h.layouts.length) return;
      const l = h.layouts.slice();
      [l[i], l[i + d]] = [l[i + d], l[i]];
      this.hwApply(l, h.switch, i + d === 0 || i === 0 ? T('Основная раскладка: {x}', { x: this.hwName(l[0]) }) : null);
    },
    // Сочетания переключения: до двух; в старых ответах бывала одна строка
    hwSwitchList(h) { return [].concat((h && h.switch) || []); },
    hwSwitchNames(sw) {
      const cat = this.state.hwCat, list = [].concat(sw || []);
      return list.map(id => ((cat && cat.switch.find(o => o.id === id)) || {}).name || id).join(' · ');
    },
    hwToggleSwitch(id) {
      const h = this.hwCur(), cat = this.state.hwCat;
      if (!h || !cat) return;
      const cur = this.hwSwitchList(h), on = cur.includes(id);
      if (on && cur.length === 1) { this.notify(T('Нужно хотя бы одно сочетание')); return; }
      if (!on && cur.length >= 2) { this.notify(T('Не больше двух сочетаний: сначала снимите одно')); return; }
      const next = on ? cur.filter(x => x !== id) : cur.concat(id);
      const name = (cat.switch.find(o => o.id === id) || {}).name || id;
      this.hwApply(h.layouts, cat.switch.map(o => o.id).filter(x => next.includes(x)), T(on ? 'Сочетание убрано: {x}' : 'Сочетание добавлено: {x}', { x: name }));
    },
    renderHw() {
      const s = this.state, h = this.hwCur(), cat = s.hwCat, step = s.hwStep;
      const close = () => this.setState({ hwOpen: false }), back = () => this.hwBack();
      const row = 'display: flex; gap: 10px; justify-content: flex-end; margin-top: 4px';
      const svgI = d => html`<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d=${d}/></svg>`;
      const err = s.hwErr || (s.hw && !s.hw.ok ? s.hw.error : '');
      const errEl = err ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${err}</span>` : null;
      const listBox = items => html`<div style="display: flex; flex-direction: column; gap: 8px; max-height: 400px; overflow-y: auto; margin: 0 -6px; padding: 2px 6px">${items}</div>`;
      let title = T('Физическая клавиатура'), body;
      if (step === 'add') {
        title = T('Добавить раскладку');
        const q = s.hwQ.trim().toLowerCase();
        const all = cat ? cat.layouts : [];
        const list = q ? all.filter(l => l.name.toLowerCase().includes(q) || l.en.toLowerCase().includes(q) || l.id.toLowerCase() === q
          || l.variants.some(v => v.name.toLowerCase().includes(q) || v.en.toLowerCase().includes(q))) : all;
        body = html`
      <div data-nav-row class="srow"><label class="vsearch"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4"/></svg><input data-autofocus aria-label=${T('Поиск: язык или страна')} placeholder=${T('Поиск: язык или страна')} maxlength="40" value=${s.hwQ} onInput=${e => this.setState({ hwQ: e.target.value })}/></label>${window.SlimhubVoice.micButton(this, 'hw')}</div>
      ${!cat && !err ? html`<span class="load" style="font-size: 14px; color: #8B98A7"><span class="spin" aria-hidden="true"></span>${T('Загрузка…')}</span>` : null}
      ${errEl}
      ${cat && !list.length ? html`<span style="font-size: 14px; color: #8B98A7">${T('Ничего не найдено.')}</span>` : null}
      ${list.length ? listBox(list.map(l => html`
        <div key=${l.id} data-nav-row style="display: flex"><button class="wrow" disabled=${s.hwBusy} onClick=${() => (l.variants.length ? this.hwGo('variant', { hwPick: l }) : this.hwAdd(l.id, ''))}>
          <span style="font-weight: 600; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${l.name}</span>
          <span style="flex: none; font-size: 13px; color: #8B98A7">${l.id.toUpperCase()}${l.variants.length ? ' · ' + T('вариантов: {n}', { n: l.variants.length + 1 }) + ' ›' : ''}</span>
        </button></div>`)) : null}
      <div data-nav-row style=${row}><button class="btn" onClick=${back}>${T('Назад')}</button></div>`;
      } else if (step === 'variant' && s.hwPick) {
        const l = s.hwPick;
        title = l.name;
        const opts = [{ id: '', name: T('Стандартная'), en: '' }].concat(l.variants);
        body = html`
      <span style="font-size: 14px; color: #B4C0CC">${T('Вариант раскладки')}</span>
      ${errEl}
      ${listBox(opts.map((v, i) => html`
        <div key=${v.id || '-'} data-nav-row style="display: flex"><button class="wrow" data-autofocus=${i === 0 ? 'true' : null} disabled=${s.hwBusy} onClick=${() => this.hwAdd(l.id, v.id)}>
          <span style="font-weight: 600; text-align: left">${v.name}</span>
          <span style="flex: none; font-size: 13px; color: #8B98A7">${v.id || l.id}</span>
        </button></div>`))}
      <div data-nav-row style=${row}><button class="btn" onClick=${back}>${T('Назад')}</button></div>`;
      } else if (step === 'switch') {
        title = T('Переключение раскладок');
        const opts = (cat && cat.switch) || [];
        body = html`
      ${errEl}
      <span style="font-size: 14px; color: #B4C0CC">${T('Можно выбрать до двух сочетаний.')}</span>
      <div role="group" aria-label=${title} style="display: flex; flex-direction: column; gap: 10px; max-height: 360px; overflow-y: auto; padding: 2px 0">
        ${opts.map((o, i) => { const on = h && this.hwSwitchList(h).includes(o.id); return html`
        <button class="btn" role="checkbox" aria-checked=${on ? 'true' : 'false'} data-autofocus=${i === 0 ? 'true' : null} disabled=${s.hwBusy || !h}
          onClick=${() => this.hwToggleSwitch(o.id)}
          style="display: flex; justify-content: space-between; align-items: center; gap: 12px; text-align: left">
          <span>${o.name}</span>
        </button>`; })}
      </div>
      <div data-nav-row style=${row}><button class="btn" onClick=${back}>${T('Готово')}</button></div>`;
      } else {
        const lays = h ? h.layouts : [], max = (h && h.max) || 4;
        const swName = h && cat ? this.hwSwitchNames(h.switch) : '';
        body = html`
      ${errEl}
      ${!h && !err ? html`<span class="load" style="font-size: 14px; color: #8B98A7"><span class="spin" aria-hidden="true"></span>${T('Загрузка…')}</span>` : null}
      ${h ? html`
      <div style="display: flex; flex-direction: column; gap: 8px">
        ${lays.map((x, i) => html`
        <div key=${x.layout + ':' + x.variant} data-nav-row style="display: flex; align-items: center; gap: 8px">
          <div class="wrow" style="cursor: default; height: 44px; min-height: 44px; padding: 0 14px">
            <span style="font-weight: 600; font-size: 16px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-align: left">${this.hwName(x)}</span>
            <span style=${'flex: none; font-size: 12px; color: ' + (i === 0 ? 'var(--acc-text)' : '#8B98A7')}>${this.hwShort(x)}${i === 0 ? ' · ' + T('основная') : ''}</span>
          </div>
          <button class="ib" aria-label=${T('Выше')} disabled=${s.hwBusy || i === 0} onClick=${() => this.hwMove(i, -1)}>${svgI('M6 15l6-6 6 6')}</button>
          <button class="ib" aria-label=${T('Ниже')} disabled=${s.hwBusy || i === lays.length - 1} onClick=${() => this.hwMove(i, 1)}>${svgI('M6 9l6 6 6-6')}</button>
          <button class="ib" aria-label=${T('Убрать раскладку «{x}»', { x: this.hwName(x) })} disabled=${s.hwBusy || lays.length <= 1} onClick=${() => this.hwRemove(i)}>${svgI('M6 6l12 12M18 6L6 18')}</button>
        </div>`)}
      </div>
      <div data-nav-row style="display: flex; gap: 10px; flex-wrap: wrap">
        <button class="btn" disabled=${s.hwBusy || lays.length >= max || !cat} onClick=${() => this.hwGo('add', { hwQ: '' })}>${T('+ Добавить раскладку')}</button>
      </div>
      ${lays.length > 1 ? html`<button class="btn" data-nav aria-haspopup="dialog" disabled=${!cat} onClick=${() => this.hwGo('switch')} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
        <span>${T('Переключение раскладок')}</span><span style="color: #8B98A7; text-align: right">${swName} ›</span>
      </button>` : null}
      ${h.noLatin ? html`<span style="font-size: 14px; color: #FFE600; line-height: 1.4">${T('Нет латинской раскладки: адреса сайтов и пароли с физической клавиатуры не набрать. Экранная клавиатура работает как прежде.')}</span>` : null}
      <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${h.live === false ? T('Sway не найден: раскладки сохранятся и начнут действовать после перезапуска экрана.') : T('Не больше {n} раскладок, первая — основная.', { n: max })}</span>` : null}
      <div data-nav-row style=${row}><button class="btn" data-autofocus onClick=${close}>${T('Готово')}</button></div>`;
      }
      return html`
  <div data-modal="hwOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${title} onClick=${e => e.stopPropagation()} style="width: 600px; max-height: 680px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${title}</span>
      ${body}
    </div>
  </div>`;
    },

    // Включённые раскладки экранной клавиатуры (в порядке KB_LANGS); хотя бы одна включена всегда.
    kbList() {
      const v = this.state.kbLayouts;
      const l = KB_LANGS.map(x => x[0]).filter(c => Array.isArray(v) && v.includes(c));
      return l.length ? l : KB_LANGS.map(x => x[0]);
    },
    toggleKb(code) {
      const on = this.kbList();
      if (on.includes(code) && on.length === 1) { this.notify(T('Нужна хотя бы одна раскладка')); return; }
      const next = on.includes(code) ? on.filter(x => x !== code) : on.concat(code);
      this.setState({ kbLayouts: KB_LANGS.map(x => x[0]).filter(c => next.includes(c)) });
    },
    renderKb() {
      const on = this.kbList();
      const close = () => this.setState({ kbOpen: false });
      return html`
  <div data-modal="kbOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Экранная клавиатура')} onClick=${e => e.stopPropagation()} style="width: 340px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Экранная клавиатура')}</span>
      <div role="group" aria-label=${T('Экранная клавиатура')} style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px">
        <button class="btn" onClick=${close}>${T('Готово')}</button>
        ${KB_LANGS.map(l => html`
          <button class="btn" role="checkbox" aria-checked=${on.includes(l[0]) ? 'true' : 'false'} onClick=${() => this.toggleKb(l[0])}
            style="display: flex; justify-content: space-between; align-items: center">
            <span>${l[0].toUpperCase()} · ${l[1]}</span>
          </button>`)}
      </div>
      <span style="font-size: 13px; color: #8B98A7">${T('Нужна хотя бы одна раскладка.')}</span>
    </div>
  </div>`;
    },
  });
})();
