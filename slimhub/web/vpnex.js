/* Slimhub — окно «Сайты без VPN» (Настройки → Подключения → AdGuard VPN): исключения сайтов AdGuard VPN.
 * Режим general — через VPN всё, кроме сайтов списка; selective — через VPN только сайты списка. У каждого режима
 * свой список. Изменения применяются сразу, без переподключения (adguardvpn-cli site-exclusions через службу slimhub-vpn).
 * Вид — как у «Сетевых папок» и «Резервных копий» (классы .rwiz из app.css). Команда лаунчера vpnExclusions (app.py),
 * в демо отвечает bridge.js. Состояние окна — app.state.vex, открыто ли — app.state.vexOpen.
 */
(function () {
  'use strict';
  const { html } = window.htmPreact;
  const S = window.Slimhub;
  const { T } = window.SlimhubI18n;
  const YELLOW = '#FFE600', GREY = '#8B98A7';

  // Быстрое добавление: всё, что нужно YouTube (страницы, видео, картинки)
  const PRESETS = [{ id: 'youtube', name: 'YouTube', items: ['youtube.com', '*.youtube.com', 'youtu.be', '*.googlevideo.com', '*.ytimg.com', '*.ggpht.com'] }];

  const call = (action, data) => S.call('vpnExclusions', Object.assign({ action }, data || {}));
  const set = (app, patch, cb) => app.setState(s => ({ vex: Object.assign({}, s.vex, patch) }), cb);
  const errText = r => (r && r.code === 'bad_site' ? T('Это не похоже на адрес сайта. Пример: youtube.com или *.example.com')
    : (r && r.error) || T('Служба VPN не ответила'));

  function load(app) {
    call('get').then(r => set(app, r && r.ok ? { mode: r.mode, items: r.items, loaded: true, err: '' } : { loaded: true, err: errText(r) }));
  }
  function open(app) {
    app.setState({ vexOpen: true, vex: { mode: null, items: [], loaded: false, busy: false, err: '', text: '' } });
    load(app);
  }
  function close(app) { app.setState({ vexOpen: false, vex: null }); }
  const back = close;

  // Изменение идёт несколько секунд (AdGuard применяет настройки): кнопки заняты, ответ — новый список
  function change(app, action, data, done) {
    if (app.state.vex.busy) return;
    set(app, { busy: true, err: '' });
    call(action, data).then(r => {
      if (!app.state.vexOpen) return;
      set(app, Object.assign({ busy: false }, r && r.mode ? { mode: r.mode, items: r.items } : {}, r && r.ok ? {} : { err: errText(r) }), () => { if (r && r.ok && done) done(); });
    });
  }
  function addText(app) {
    const text = (app.state.vex.text || '').trim();
    if (!text) return;
    const items = text.split(/[\s,;]+/).filter(Boolean).slice(0, 20);
    change(app, 'add', { items }, () => { set(app, { text: '' }); app.notify(T('Добавлено: {x}', { x: items.join(', ') })); });
  }

  function render(app) {
    const v = app.state.vex || {}, general = v.mode !== 'selective', busy = v.busy;
    const title = general ? T('Сайты без VPN') : T('Сайты через VPN');
    const sub = (t, c) => html`<span style=${'font-size: 14px; line-height: 1.45; color: ' + (c || GREY)}>${t}</span>`;
    const btn = (label, fn, dis, af) => html`<button class="btn" disabled=${!!dis} data-autofocus=${af ? 'true' : null} onClick=${fn} style="flex: none">${label}</button>`;
    const pill = (label, on, fn) => html`<button class=${'pill' + (on ? ' on' : '')} disabled=${busy} aria-pressed=${on ? 'true' : 'false'} onClick=${fn}>${label}</button>`;
    const have = new Set(v.items || []);
    const presets = PRESETS.filter(p => !p.items.every(x => have.has(x)));
    const body = !v.loaded ? sub(T('Читаю список…')) : html`
      <div class="rpanel">
        <span style="font-weight: 600">${T('Режим')}</span>
        <div data-nav-row style="display: flex; gap: 10px; flex-wrap: wrap">
          ${pill(T('Всё через VPN, кроме списка'), general, () => !general && change(app, 'mode', { mode: 'general' }))}
          ${pill(T('Через VPN только список'), !general, () => general && change(app, 'mode', { mode: 'selective' }))}
        </div>
        ${sub(general ? T('Сайты из списка открываются напрямую, с обычным адресом сервера. Остальное идёт через VPN.')
          : T('Через VPN идут только сайты из списка, остальное — напрямую.'))}
      </div>
      <div class="rpanel">
        <span style="font-weight: 600">${T('Добавить сайт')}</span>
        <div data-nav-row style="display: flex; gap: 10px">
          <input class="in" style="flex: 1; min-width: 0" data-autofocus=${(v.items || []).length ? null : 'true'} value=${v.text || ''} disabled=${busy}
            placeholder=${T('youtube.com или *.example.com')} aria-label=${T('Адрес сайта')} autocomplete="off" spellcheck="false"
            onInput=${e => set(app, { text: e.target.value })} onKeyDown=${e => { if (e.key === 'Enter') { e.preventDefault(); addText(app); } }}/>
          ${btn(T('Добавить'), () => addText(app), busy || !(v.text || '').trim())}
        </div>
        ${presets.length ? html`<div data-nav-row style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center">
          ${sub(T('Быстро:'))}${presets.map(p => html`<button class="pill" disabled=${busy} onClick=${() => change(app, 'add', { items: p.items.filter(x => !have.has(x)) }, () => app.notify(T('Добавлено: {x}', { x: p.name })))}>${p.name}</button>`)}
        </div>` : null}
        ${sub(T('example.com — сам сайт и www; *.example.com — все его поддомены. Можно и IP-адрес.'))}
      </div>
      ${v.err ? html`<span role="alert" style=${'font-size: 15px; color: ' + YELLOW}>${v.err}</span>` : null}
      ${busy ? sub(T('Применяю настройки AdGuard VPN…')) : null}
      <div class="rpanel">
        <span style="font-weight: 600">${T('Список')} · ${(v.items || []).length}</span>
        ${(v.items || []).length ? (v.items || []).map(x => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 48px; border-top: 1px solid rgba(255,255,255,.07); padding-top: 8px">
          <span style="font-size: 17px; overflow-wrap: anywhere">${x}</span>${btn(T('Убрать'), () => change(app, 'remove', { items: [x] }), busy)}</div>`)
          : sub(general ? T('Список пуст: всё идёт через VPN.') : T('Список пуст: через VPN ничего не идёт.'))}
      </div>
      <div data-nav-row style="display: flex; justify-content: flex-end; margin: 4px 0 14px">${btn(T('Готово'), () => close(app), false, !!(v.items || []).length)}</div>`;
    return html`
  <div class="rwiz" data-modal="vexOpen" role="dialog" aria-label=${title}>
    <div class="rtop"><h2>${title}</h2></div>
    <div class="rbody">${body}</div>
    <div class="rfoot"><span><kbd>← → ↑ ↓</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('подтвердить')}</span><span><kbd>Back</kbd>${T('назад')}</span></div>
  </div>`;
  }

  window.SlimhubVpnEx = { open, close, back, render };
})();
