/* Slimhub — лаунчер. Пульт и ввод: проверка кнопок, назначение, указатель. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T, DEFAULTS, K, NOTE } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({

    // ---------- клавиатура и пульт ----------
    // Кнопки берутся из настроек «Управление» (keys.js): e.key → действие → то, что делает лаунчер.
    // Стрелки, «Назад», Home и Меню работают и на встроенных кнопках, пока те не отданы другому действию.
    // Окно «Проверка кнопок»: перехватывает всё раньше остальных обработчиков, только показывает нажатое
    // и само закрывается через 5 с после последнего нажатия.
    openKeyTest() {
      this.kt = e => {
        e.preventDefault(); e.stopImmediatePropagation();
        if (e.type === 'keydown' && !e.repeat) { this.wake(); this.keyTestSeen(K.norm(e.key)); }
        else if (e.type === 'mousedown') { this.wake(); this.keyTestSeen(['Левая кнопка мыши', 'Средняя кнопка мыши', 'Правая кнопка мыши'][e.button] || 'Кнопка мыши'); }
      };
      this.ktTypes = ['keydown', 'keyup', 'keypress', 'mousedown', 'mouseup', 'click', 'dblclick', 'auxclick', 'contextmenu', 'wheel'];
      this.ktTypes.forEach(t => window.addEventListener(t, this.kt, { capture: true, passive: false }));
      this.setState({ keyTest: { log: [], n: 0 } });
      this.keyTestArm();
    },
    keyTestArm() { clearTimeout(this.ktTimer); this.ktTimer = setTimeout(() => this.closeKeyTest(), 5000); },
    keyTestSeen(k) {
      if (!this.state.keyTest) return;
      this.setState(st => ({ keyTest: { log: [k, ...st.keyTest.log].slice(0, 6), n: st.keyTest.n + 1 } }));
      this.keyTestArm();
    },
    closeKeyTest() {
      clearTimeout(this.ktTimer);
      (this.ktTypes || []).forEach(t => window.removeEventListener(t, this.kt, { capture: true }));
      this.setState({ keyTest: null });
    },

    // «Музыка» играет в фоне: виджет того же размера, что погода. Время идёт от последнего события (now.at).
    // Фокуса у него нет, как и у погоды: управляют кнопки пульта. Нажатие мышью открывает «Музыку».
    renderNow() {
      const m = this.state.music;
      if (!m) return null;
      const pos = m.pos + (m.playing ? Math.max(0, this.state.now / 1000 - m.at) : 0), tile = this.state.tiles.find(t => t.target === 'slimhub-music');
      return html`
    <div class=${'glass wxbox nowbox' + (m.playing ? '' : ' paused')} role="status" aria-label=${(m.playing ? T('Сейчас играет') : T('Музыка на паузе')) + ': ' + m.title}
      onClick=${() => { if (tile) this.openTile(tile.id); }}>
      <span class="nowcov">${m.cover ? html`<img src=${'slimhub://music/' + m.cover} alt=""/>` : m.playing ? NOTE() : null}${m.playing ? null : html`<svg class="nowpause" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14M16 5v14"/></svg>`}</span>
      <span class="nowtxt"><b>${m.title}</b><small>${m.artist}</small></span>
      ${m.dur ? html`<i class="nowbar"><i style=${'width: ' + Math.min(100, pos / m.dur * 100).toFixed(1) + '%'}></i></i>` : null}
    </div>`;
    },

    renderKeyTest() {
      const { log, n } = this.state.keyTest, last = log[0];
      const label = k => (/кнопка мыши/i.test(k) ? T(k) : K.name(k));
      const hit = last && K.ACTIONS.find(a => this.state.keys[a[0]].includes(last));
      return html`
  <div data-modal="keyTest" style="position: absolute; inset: 0; background: rgba(0,0,0,.6); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Проверка кнопок')} style="width: min(520px, calc(100% - 64px)); box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; align-items: center; gap: 14px; text-align: center; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Проверка кнопок')}</span>
      <div role="status" style="display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; min-height: 130px">
        <span style=${'font: 800 ' + (last && label(last).length > 10 ? 30 : 52) + 'px Manrope, sans-serif'}>${last ? label(last) : '—'}</span>
        <span style="font-size: 16px; color: #8B98A7">${!last ? T('Нажмите любую кнопку пульта') : /кнопка мыши/i.test(last) ? T('мышь') : hit ? T(hit[1]) : T('не назначена')}</span>
      </div>
      <span style="font-size: 13px; color: #8B98A7; min-height: 18px">${log.length > 1 ? T('До этого:') + ' ' + log.slice(1).map(label).join(' · ') : ''}</span>
      <div style="align-self: stretch; height: 4px; border-radius: 2px; background: rgba(255,255,255,.1); overflow: hidden"><div key=${n} style="height: 100%; background: var(--acc); animation: ktleft 5s linear both"></div></div>
      <span style="font-size: 13px; color: #8B98A7">${T('Окно закроется само через 5 секунд без нажатий.')}</span>
    </div>
  </div>`;
    },
    startLearn(act, slot, col = slot) {
      const l = { act, slot, col };
      this.setState({ learn: l });
      clearTimeout(this.learnT);
      this.learnT = setTimeout(() => { if (this.state.learn === l) this.setState({ learn: null }); }, 15000);
    },
    assignKey(l, key) {
      if (key === 'Tab') { this.notify(T('Tab нужен для переходов по экрану. Выберите другую кнопку')); return; }
      const r = K.assign(this.state.keys, l.act, l.slot, key);
      if (r.rejected) {   // стрелки и OK сюда не доходят (они ходят по кнопкам окна)
        if (r.reason === 'locked') this.notify(T('Win+Q менять нельзя'));
        else if (r.reason === 'quitKey') this.notify(T('Для закрытия приложения не подходят буквы, цифры, Backspace, Tab, стрелки, Home, громкость и питание'));
        return;
      }
      const lab = a => T((K.ACTIONS.find(x => x[0] === a) || [a, a])[1]);
      clearTimeout(this.learnT);
      this.setState({ keys: r.map, learn: null });
      this.notify(!key ? T('«{a}»: кнопка убрана', { a: lab(l.act) })
        : r.other ? T('Кнопка {k} теперь у «{a}», а «{b}» получила {o}', { k: K.name(key), a: lab(l.act), b: lab(r.other[0]), o: K.name(r.old) })
        : T('«{a}»: {k}', { a: lab(l.act), k: K.name(key) }));
    },
    resetKeys() {
      this.setState({ keys: K.defaults(), learn: null, powerKey: DEFAULTS.powerKey, powerDevs: [], keyRepeat: DEFAULTS.keyRepeat, keyRepeatDelay: DEFAULTS.keyRepeatDelay, keyRepeatRate: DEFAULTS.keyRepeatRate, confirm: null, confirmBack: null });
      this.notify(T('Управление сброшено'));
    },

    // ---------- дата, время и часовой пояс сервера (sysclock.py, timedatectl) ----------
    // ---------- Настройки → Пульт и ввод → «Аэромышь» ----------
    async ptrLoad() {
      const r = await S.call('pointers', {});
      if (r && r.ok) this.setState({ ptrs: r.devices || [] });
    },
    ptrToggle(d, on) {
      const off = this.state.pointerOff.filter(x => x !== d.id);
      if (!on) off.push(d.id);
      this.setState({ pointerOff: off });
      this.notify(on ? T('Указатель включён: {x}', { x: d.name }) : T('Указатель отключён: {x}', { x: d.name }));
    },

    // Окно назначения кнопки: в нём любая нажатая клавиша становится выбранной (onKey → assignKey).
    renderLearn() {
      const s = this.state, l = s.learn, a = K.ACTIONS.find(x => x[0] === l.act);
      if (!a) return null;
      const cur = s.keys[l.act][l.slot], def = K.DEFAULT_KEYS[l.act][l.slot];
      const close = () => this.setState({ learn: null });
      const title = T('Кнопка «{x}»', { x: T(a[1]) });
      return html`
  <div data-modal="learn" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${title} onClick=${e => e.stopPropagation()} style="width: 460px; max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 22px; animation: zoom .25s both">
      <div style="display: flex; flex-direction: column; gap: 4px">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${title}</span>
        <span style="font-size: 14px; color: #8B98A7">${(l.col === undefined ? l.slot : l.col) ? T('Клавиатура') : T('Пульт')}</span>
      </div>
      <div role="status" style="display: flex; flex-direction: column; align-items: center; gap: 14px; padding: 8px 0 4px">
        <span style="min-width: 112px; box-sizing: border-box; padding: 18px 24px; text-align: center; border-radius: 16px; border: 2px solid var(--acc); background: var(--acc-soft); font: 700 30px Manrope, sans-serif">${K.name(cur)}</span>
        <span style="font-size: 15px; color: #C9D4DF; text-align: center">${T('Нажмите новую кнопку на пульте или клавиатуре')}</span>
      </div>
      <div data-nav-row style="display: flex; gap: 10px; flex-wrap: wrap">
        <button class="btn" onClick=${close} style="flex: 1 1 100px">${T('Отмена')}</button>
        <button class="btn" onClick=${() => this.assignKey(l, def)} style="flex: 2 1 180px">${T('Стандартная: {x}', { x: def ? K.name(def) : T('нет') })}</button>
        ${l.slot && cur ? html`<button class="btn" onClick=${() => this.assignKey(l, null)} style="flex: 1 1 100px">${T('Убрать')}</button>` : null}
      </div>
      <span style="font-size: 13px; color: #8B98A7">${T('Если кнопка уже занята, действия поменяются кнопками. Окно закроется само через 15 секунд.')}</span>
    </div>
  </div>`;
    },
  });
})();
