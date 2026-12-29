/* Slimhub — лаунчер. Энергопотребление и цена электричества. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, T, YELLOW, GREY, num, parsePrice } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({

    // ---------- энергопотребление (power.py): ватты сейчас, кВт·ч и стоимость ----------
    // Стоимость считается здесь: цена кВт·ч и валюта — настройки лаунчера (energyPrice, energyCurrency).
    energyVals() {
      const s = this.state, e = s.stats && s.stats.energy, n = s.now;
      const price = s.enPriceText == null ? s.energyPrice : parsePrice(s.enPriceText);
      const money = k => (k == null || price == null ? '—' : (k * price >= 100 ? num(Math.round(k * price), 0) : num(k * price, 2)) + ' ' + s.energyCurrency);
      const kwh = k => (k == null ? '—' : T('{x} кВт·ч', { x: num(k, k < 10 ? 2 : (k < 100 ? 1 : 0)) }));
      const w1 = x => T('{x} Вт', { x: num(x, 1) });
      const priceText = s.enPriceText != null ? s.enPriceText : num(s.energyPrice, s.energyPrice < 1 ? 2 : (s.energyPrice % 1 ? 2 : 0));
      const base = { priceText, priceBad: price == null, priceLabel: (price == null ? '—' : priceText) + ' ' + s.energyCurrency };
      if (!e || !e.ok) return { ...base, ok: false, wText: '…', short: null };
      const hours = e.hours.map((v, i) => (i === e.hours.length - 1 && v == null ? e.watts : v));
      const known = hours.filter(v => v != null);
      const top = Math.max(...known, 1), low = known.length ? Math.min(...known) : e.watts;
      // прогноз считает power.py: средние сутки за последние 12 месяцев (нет данных — последние 24 часа, иначе мощность сейчас)
      const dayKwh = e.dayKwh, perMonth = e.avgDayKwh * 30.44, perYear = e.avgDayKwh * 365;
      const p = e.parts || {}, tot = Math.max(e.watts, 0.1);
      const part = (label, v, col) => ({ label, val: w1(v || 0), w: ((v || 0) / tot * 100).toFixed(1) + '%', col });
      const mem = e.memory || { dimms: 2 };
      const parts = [part(T('Процессор'), p.cpu, '#60A5FA')];
      if (e.disks) parts.push(part(T('Диски · {n}', { n: e.disks }), p.disks, '#F4A261'));
      parts.push(part(T('Материнская плата'), p.board, '#C9D4DF'), part(T('Память · {n}', { n: mem.dimms }), p.memory, '#A78BFA'));
      const rows = [
        { label: T('Прогноз на месяц'), kwh: kwh(perMonth), cost: money(perMonth) },
        { label: T('Прогноз на год'), kwh: kwh(perYear), cost: money(perYear) }
      ];
      const basis = T('Расчёт по цене {x} за кВт·ч.', { x: base.priceLabel }) + ' ' + T('Прогноз по данным за последние 24 часа и до 12 месяцев. Оценка по усреднённой модели, погрешность около ±15 %.');
      const memNote = mem.detected ? '' : ' ' + T('Число планок памяти не определено, считается {n}.', { n: mem.dimms });
      const hint = price == null ? T('Введите число, например 0,35') : memNote.trim();
      return {
        ...base, ok: true, wText: num(Math.round(e.watts), 0), short: T('{x} Вт', { x: num(Math.round(e.watts), 0) }),
        dayCost: money(dayKwh), dayKwh: num(dayKwh, dayKwh < 10 ? 2 : 1),
        bars: hours.map((v, i) => ({ h: v == null ? '0%' : Math.max(4, v / top * 100).toFixed(1) + '%', bg: i === hours.length - 1 ? 'var(--acc)' : 'rgba(255,255,255,.22)' })),
        range: known.length > 1 ? T('от {a} до {b}', { a: w1(low), b: w1(top) }) : '',
        parts, rows, basis, hint, hintCol: price == null ? YELLOW : GREY
      };
    },
    setEnergyPrice(text) {
      const v = parsePrice(text);
      this.setState(v == null ? { enPriceText: text } : { enPriceText: text, energyPrice: v });
    },
    // Окно «Цена за 1 кВт·ч» (как в артефакте): цена и валюта, «Готово» или «Отмена».
    openEnPrice() {
      this.idle = 0;
      this.enBefore = { price: this.state.energyPrice, cur: this.state.energyCurrency };
      this.setState({ enOpen: true, enPriceText: null });
    },
    cancelEnPrice() {   // «Отмена» и «Назад»: прежние цена и валюта
      const b = this.enBefore || {};
      this.setState({ enOpen: false, enPriceText: null, energyPrice: b.price != null ? b.price : this.state.energyPrice, energyCurrency: b.cur || this.state.energyCurrency });
    },
    closeEnPrice() {    // «Готово»: неверная цена не сохраняется
      const t = this.state.enPriceText;
      if (t != null && parsePrice(t) == null) return this.cancelEnPrice();
      this.setState({ enOpen: false, enPriceText: null });
    },

    energyBlock(en) {
      return html`
          <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Расход электроэнергии')}</span>
          <div style="display: flex; justify-content: space-between; align-items: flex-end; gap: 16px">
            <div style="display: flex; flex-direction: column; gap: 4px">
              <div style="display: flex; align-items: baseline; gap: 6px; font-family: Manrope, sans-serif; font-weight: 700"><span style="font-size: 40px; line-height: 1">${en.wText}</span><span style="font-size: 18px; color: #B4C0CC">${T('Вт')}</span></div>
              <span style="font-size: 13px; color: #8B98A7">${T('Текущее потребление')}</span>
            </div>
            ${en.ok ? html`<div style="display: flex; flex-direction: column; align-items: flex-end; gap: 4px">
              <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 28px; line-height: 1; color: var(--acc-text)">${en.dayCost}</span>
              <span style="font-size: 13px; color: #8B98A7">${T('за сутки · {x} кВт·ч', { x: en.dayKwh })}</span>
            </div>` : null}
          </div>
          ${en.ok ? html`
          <div style="display: flex; flex-direction: column; gap: 6px">
            <div role="img" aria-label=${T('Потребление по часам за сутки') + (en.range ? ', ' + en.range : '')} style="height: 64px; display: flex; align-items: flex-end; gap: 3px; padding-bottom: 1px; border-bottom: 1px solid rgba(255,255,255,.12)">
              ${en.bars.map(b => html`<span style=${'flex: 1 1 0; min-width: 0; height: ' + b.h + '; border-radius: 3px 3px 0 0; background: ' + b.bg + '; transition: height .6s'}></span>`)}
            </div>
            <div style="display: flex; justify-content: space-between; gap: 12px; font-size: 12px; color: #8B98A7"><span>${T('24 ч назад')}</span><span>${en.range}</span><span>${T('сейчас')}</span></div>
          </div>
          <div style="display: flex; flex-direction: column; gap: 10px">
            <div style="height: 10px; border-radius: 5px; overflow: hidden; display: flex; gap: 2px; background: rgba(255,255,255,.06)">
              ${en.parts.map(p => html`<span style=${'width: ' + p.w + '; background: ' + p.col + '; transition: width .6s'}></span>`)}
            </div>
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px 18px; font-size: 13px">
              ${en.parts.map(p => html`<span style="display: flex; justify-content: space-between; gap: 10px"><span style="color: #B4C0CC"><span class="rled" style=${'background: ' + p.col + '; margin-right: 8px'}></span>${p.label}</span><span>${p.val}</span></span>`)}
            </div>
          </div>
          <div style="display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 10px 18px; font-size: 14px; padding-top: 14px; border-top: 1px solid rgba(255,255,255,.07)">
            ${en.rows.map(r => html`<span style="color: #8B98A7">${r.label}</span><span style="text-align: right">${r.kwh}</span><span style="text-align: right; font-weight: 600; min-width: 72px">${r.cost}</span>`)}
          </div>` : null}
          ${en.ok ? html`<span style="font-size: 12px; color: #8B98A7; padding-top: 14px; border-top: 1px solid rgba(255,255,255,.07)">${en.basis}</span>` : null}`;
    },

    // Окно «Расход электроэнергии» (Настройки → Система → «Энергопотребление»): мощность, график за сутки, доли узлов и прогноз
    renderEnInfo() {
      const close = () => this.setState({ enInfo: false }), en = this.energyVals();
      return html`
  <div data-modal="enInfo" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Расход электроэнергии')} onClick=${e => e.stopPropagation()} style="width: 560px; max-height: 680px; overflow-y: auto; box-sizing: border-box; background: #181A20; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 24px 28px; display: flex; flex-direction: column; gap: 12px; animation: zoom .25s both">
      ${this.energyBlock(en)}
      <div data-nav-row style="display: flex; justify-content: flex-end"><button class="btn" data-autofocus onClick=${close}>${T('Закрыть')}</button></div>
    </div>
  </div>`;
    },

    renderEnPrice() {
      const s = this.state, en = this.energyVals();
      const enter = e => { if (e.key === 'Enter') { e.preventDefault(); this.closeEnPrice(); } };
      return html`
  <div data-modal="enOpen" onClick=${() => this.cancelEnPrice()} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Цена за 1 кВт·ч')} onClick=${e => e.stopPropagation()} style="width: 440px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Цена за 1 кВт·ч')}</span>
      <label for="en-price" style="font-size: 14px; color: #B4C0CC">${T('По этой цене считается стоимость.')}</label>
      <div data-nav-row style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
        <input id="en-price" class="in" inputmode="decimal" maxlength="8" value=${en.priceText} onInput=${e => this.setEnergyPrice(e.target.value)} onKeyDown=${enter} style=${'width: 130px; flex: none' + (en.priceBad ? '; border-color: ' + YELLOW : '')}/>
        <span style="font-size: 18px; font-weight: 600; color: #B4C0CC">${T('{x} за 1 кВт·ч', { x: s.energyCurrency })}</span>
      </div>
      ${en.priceBad ? html`<span style=${'font-size: 14px; line-height: 1.4; color: ' + YELLOW}>${T('Введите число, например 0,35')}</span>` : (en.ok && en.hint ? html`<span style="font-size: 13px; color: #8B98A7">${en.hint}</span>` : null)}
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 4px">
        <button class="btn" onClick=${() => this.cancelEnPrice()}>${T('Отмена')}</button>
        <button class="btn" data-autofocus onClick=${() => this.closeEnPrice()}>${T('Готово')}</button>
      </div>
    </div>
  </div>`;
    },
  });
})();
