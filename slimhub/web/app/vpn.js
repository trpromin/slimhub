/* Slimhub — лаунчер. AdGuard VPN: переключение, выбор страны, вход. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T, GREEN, YELLOW, GREY, locale, countryRu, titleCase, pingColor, vpnKey, vpnSame, vpnPlain, vpnMatch, vpnName, VPN_HOLD_MS, qrBlock } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({
    toggleVpn() {
      const st = this.state.stats, v = (st && st.vpn) || {}, vs = v.state;
      if (vs === 'not_installed') return this.notify(T('AdGuard VPN не установлен: sudo ./install-vpn.sh'));
      if (vs === 'not_logged_in') return this.openVpnHelp();
      const on = !v.connected, loc = this.state.vpnLoc;
      this.notify(on ? T('Подключаю VPN…') : T('Отключаю VPN…'));
      this.vpnSwitching = true;
      S.call('vpn', on && loc ? { on, location: loc.connect } : { on }).then(r => {
        this.vpnSwitching = false;
        if (r && r.vpn && this.state.stats) this.setState({ stats: { ...this.state.stats, vpn: r.vpn } }, () => this.vpnSync());
        if (!r || !r.ok) this.notify(T('VPN: {err}', { err: (r && r.error) || T('ошибка') }));
        else this.notify(on ? T('VPN подключён') : T('VPN отключён'));
      });
    },

    openVpnPick() {
      const v = (this.state.stats && this.state.stats.vpn) || {};
      if (v.state === 'not_logged_in') return this.openVpnHelp();
      if (v.state === 'not_installed') return this.notify(T('AdGuard VPN не установлен: sudo ./install-vpn.sh'));
      this.setState({ vpnPick: true, vpnQ: '', vpnLocsErr: '' });
      this.loadVpnLocs();   // пинг — прямо сейчас; прежний список виден, пока идёт новый
    },
    // Места и пинг от adguardvpn-cli list-locations (через службу slimhub-vpn)
    loadVpnLocs() {
      if (this.vpnLocsBusy) return;
      this.vpnLocsBusy = true;
      S.call('vpnLocations', {}).then(r => {
        this.vpnLocsBusy = false;
        if (r && r.ok) this.setState({ vpnLocs: r.locations || [], vpnPremium: r.premium_hidden || 0, vpnLocsErr: '' }, () => this.vpnSync());
        else this.setState(s => ({ vpnLocs: s.vpnLocs || [], vpnLocsErr: (r && r.error) || T('не удалось получить список') }));
      });
    },
    vpnKnown() {
      const s = this.state;
      return (s.vpnLocs || []).concat(s.vpnFav || [], s.vpnLoc ? [s.vpnLoc] : []);
    },
    // Куда VPN подключён сейчас: место из списка; не нашлось (список ещё не пришёл) — как назвала служба
    vpnCurrent(v) {
      if (!v || !v.connected) return null;
      const m = vpnMatch(v.location, this.vpnKnown());
      return m ? vpnPlain(m) : (v.location ? { iso: '', city: '', country: titleCase(v.location), connect: v.location, ping: null } : null);
    },
    // Выбор следует за фактическим подключением: служба переподключила к другому месту (обрыв, перезагрузка) или
    // VPN переключили из быстрого меню — кнопка «Страна» и следующее подключение берут его, а не устаревший выбор.
    vpnSync() {
      const v = this.state.stats && this.state.stats.vpn;
      if (this.vpnSwitching || !v || !v.connected) return;
      const m = vpnMatch(v.location, this.vpnKnown());
      if (m && !vpnSame(m, this.state.vpnLoc)) this.setState({ vpnLoc: vpnPlain(m) });
    },
    // OK на месте: короткое нажатие выбирает его (по отпусканию), долгое — в избранное или из избранного.
    // true — нажатие принято (фокус на месте из списка), обычный щелчок по кнопке отменяется.
    vpnOkDown(e) {
      const el = document.activeElement && document.activeElement.closest && document.activeElement.closest('[data-vpn-key]');
      if (!el) return false;
      e.preventDefault();
      if (e.repeat || this.vpnHold) return true;
      const key = el.getAttribute('data-vpn-key');
      this.vpnHold = { el, timer: setTimeout(() => { this.vpnHold.timer = null; this.toggleVpnFav(key); }, VPN_HOLD_MS) };
      return true;
    },
    vpnOkUp(e) {
      const hold = this.vpnHold;
      if (!hold) return;
      this.vpnHold = null;
      e.preventDefault();
      if (!hold.timer) return;                  // долгое нажатие уже сработало
      clearTimeout(hold.timer);
      if (hold.el.isConnected && document.activeElement === hold.el) hold.el.click();
    },
    toggleVpnFav(key) {
      const favs = this.state.vpnFav || [];
      const l = this.vpnKnown().find(x => vpnKey(x) === key);
      if (!l) return;
      const name = vpnName(l);
      // место переезжает между разделами списка — фокус остаётся на нём
      const refocus = () => { const el = document.querySelector('[data-vpn-key="' + CSS.escape(key) + '"]'); if (el) el.focus(); };
      if (favs.some(f => vpnKey(f) === key)) {
        this.setState({ vpnFav: favs.filter(f => vpnKey(f) !== key) }, refocus);
        this.notify(T('Убрано из избранного: {name}', { name }));
      } else {
        const p = vpnPlain(l);
        this.setState({ vpnFav: favs.concat([{ iso: p.iso, city: p.city, country: p.country, connect: p.connect, label: name }]) }, refocus);
        this.notify(T('В избранном: {name}', { name }));
      }
    },
    pickVpnLoc(l) {
      const loc = l ? vpnPlain(l) : null;
      const name = loc ? vpnName(loc) : T('как в прошлый раз');
      const v = (this.state.stats && this.state.stats.vpn) || {};
      this.setState({ vpnLoc: loc, vpnPick: false });
      if (v.connected && loc) {
        this.notify(T('Переключаю VPN: {name}…', { name }));
        this.vpnSwitching = true;
        S.call('vpn', { on: true, location: loc.connect }).then(r => {
          this.vpnSwitching = false;
          if (r && r.vpn && this.state.stats) this.setState({ stats: { ...this.state.stats, vpn: r.vpn } }, () => this.vpnSync());
          this.notify(r && r.ok ? T('VPN подключён: {name}', { name }) : T('VPN: {err}', { err: (r && r.error) || T('ошибка') }));
        });
      } else {
        this.notify(T('Сервер VPN: {name}', { name }) + (v.connected ? '' : T(' (VPN выключен)')));
      }
    },

    // Вход в AdGuard VPN по коду устройства. Служба slimhub-vpn запускает `adguardvpn-cli login` в фоне; лаунчер показывает
    // ссылку как QR-код и код цифрами, пароль в лаунчере не вводится. Опрос раз в 2 с, пока окно открыто и вход идёт.
    // Порядок вызовов: окно открылось → start сразу (как в артефакте: «Запрашиваю код входа…»). Каждый запуск получает
    // свой номер vlSeq: ответы прежнего запуска (опрос, отмена) приходят позже и не должны перебить новый.
    openVpnHelp() { this.setState({ vpnHelp: true, vpnLogin: null }, () => this.startVpnLogin()); },
    closeVpnHelp() { this.stopVpnLogin(); this.setState({ vpnHelp: false, vpnLogin: null }); },
    stopVpnLogin() {
      clearInterval(this.vpnLoginTimer); this.vpnLoginTimer = null;
      this.vlSeq = (this.vlSeq || 0) + 1;
      const l = this.state.vpnLogin;
      if (!this.state.vpnHelp) return Promise.resolve();
      return (!l || l.state === 'starting' || l.state === 'waiting') ? S.call('vpnLogin', { action: 'cancel' }) : Promise.resolve();
    },
    startVpnLogin() {
      clearInterval(this.vpnLoginTimer);
      const seq = this.vlSeq = (this.vlSeq || 0) + 1;
      this.setState({ vpnLogin: { state: 'starting' } });
      S.call('vpnLogin', { action: 'start' }).then(r => this.applyVpnLogin(r, seq));
      this.vpnLoginTimer = setInterval(() => {
        const l = this.state.vpnLogin;
        if (seq !== this.vlSeq || !this.state.vpnHelp || !l || (l.state !== 'starting' && l.state !== 'waiting')) { clearInterval(this.vpnLoginTimer); this.vpnLoginTimer = null; return; }
        S.call('vpnLogin', { action: 'status' }).then(r => this.applyVpnLogin(r, seq));
      }, 2000);
    },
    // «Новый код» и «Повторить»: сначала дождаться отмены, потом запуск (команды моста идут параллельно,
    // и start, пришедший раньше cancel, вернул бы старый код, а cancel затем отменил бы его).
    restartVpnLogin() {
      this.setState({ vpnLogin: { state: 'starting' } });
      this.stopVpnLogin().then(() => { if (this.state.vpnHelp) this.startVpnLogin(); });
    },
    applyVpnLogin(r, seq) {
      if (!r || seq !== this.vlSeq || !this.state.vpnHelp) return;   // ответ прежнего запуска или окно закрыто
      if (r.state === 'idle') r = { ok: false, state: 'failed', error: T('Вход прерван. Начните заново.') };   // служба перезапустилась
      if (r.state !== 'starting' && r.state !== 'waiting') { clearInterval(this.vpnLoginTimer); this.vpnLoginTimer = null; }
      this.setState({ vpnLogin: r });
      if (r.state === 'success') this.notify(T('AdGuard VPN: вход выполнен'));
    },

    openVpnTerm() {
      this.closeVpnHelp();
      const ck = this.state.tiles.find(t => t.id === 'ck');
      if (!ck) return this.notify(T('Ярлык Cockpit удалён. Терминал: https://localhost:9090/system/terminal'));
      this.closeSettings();
      const target = ck.target.replace(/\/+$/, '') + '/system/terminal';
      if (!S.native) { this.setState({ openId: 'ck' }); return; }
      S.call('open', { tile: { ...ck, target, fresh: true } }).then(r => {
        if (!r || !r.ok) this.notify(T('Не удалось открыть терминал: {err}', { err: (r && r.error) || T('ошибка') }));
      });
      this.notify(T('Откроется Cockpit: раздел «Терминал»'));
    },

    // Вход в AdGuard VPN: «Запрашиваю код входа…» → QR-код, ссылка и код → «Вход выполнен».
    // Служба slimhub-vpn держит `adguardvpn-cli login` в фоне; пароль вводится только на странице AdGuard.
    // При ошибке — «Повторить» и запасной путь через терминал (команда из config.json → vpn).
    renderVpnHelp() {
      const l = this.state.vpnLogin || { state: 'starting' }, st = l.state;
      const h = Object.assign({ login: 'sudo slimhub-vpn-cli login' }, S.boot.vpnHelp || {});
      const close = () => this.closeVpnHelp();
      const wait = st === 'waiting', ok = st === 'success', busy = st === 'starting', fail = !wait && !ok && !busy;   // failed, expired, cancelled
      const mins = l.expires_at ? Math.max(1, Math.ceil((l.expires_at * 1000 - Date.now()) / 60000)) : null;
      const btn = (label, fn, cls, af) => html`<button class=${'btn' + (cls || '')} data-autofocus=${af ? 'true' : null} onClick=${fn}>${label}</button>`;
      return html`
  <div class="qrw" data-modal="vpnHelp" role="dialog" aria-label=${T('Вход в AdGuard VPN')} style="animation: fade .2s both">
    <div class="qrw-top"><h2>AdGuard VPN</h2></div>
    <div class="qrw-body">
      ${qrBlock({
        cap: T('Подключения') + ' · AdGuard VPN', title: ok ? T('Вход выполнен') : fail ? T('Вход не выполнен') : T('Войдите с телефона'),
        steps: wait || busy ? [T('Наведите камеру телефона на QR-код.'), !wait || l.code ? T('Введите код с экрана.') : null, T('Подтвердите вход в аккаунте AdGuard.')] : [],
        note: ok ? T('AdGuard VPN готов. Ваше соединение защищено.') : fail ? T('Можно войти и в терминале на сервере:') + ' ' + h.login : T('Ваш сервер Slimhub не сохраняет ваш пароль.'),
        state: wait ? 'wait' : ok ? 'ok' : busy ? 'busy' : 'error', url: l.url, label: T('QR-код для входа'), code: wait ? l.code : '',
        address: wait ? window.SlimhubQr.shortUrl(l.url) : '',
        status: wait ? T('Жду подтверждения на телефоне') + (mins ? '. ' + T('Код действует ещё {n} мин.', { n: mins }) : '') : ok ? '' : busy ? T('Запрашиваю код входа…') : l.error || T('Вход не выполнен')
      })}
    </div>
    <div class="qrw-nav" data-nav-row>
      <div style="display: flex; gap: 12px">${wait ? btn(T('Новый код'), () => this.restartVpnLogin()) : fail ? btn(T('Терминал в Cockpit'), () => this.openVpnTerm()) : null}${ok || this.state.vpnNoRemind ? null : btn(T('Не напоминать'), () => { this.setState({ vpnNoRemind: true }); close(); })}</div>
      <div>${ok ? btn(T('Готово'), close, ' go', true) : btn(T('Закрыть'), close, '', !fail)}${fail ? btn(T('Повторить'), () => this.restartVpnLogin(), ' go', true) : null}</div>
    </div>
    <div class="qrw-foot"><span><kbd>← → ↑ ↓</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('подтвердить')}</span><span><kbd>Back</kbd>${T('назад')}</span></div>
  </div>`;
    },

    // Диалог «Страна VPN»: места из adguardvpn-cli list-locations с пингом. Поиск — как в окне «Часовой пояс».
    // Избранные места — сверху (жёлтая звёздочка); удержание OK на месте добавляет его в избранное или убирает.
    // Отмечено место, куда VPN подключён сейчас, а если он выключен — выбранное для следующего подключения.
    renderVpnPick() {
      const s = this.state, close = () => this.setState({ vpnPick: false });
      const v = (s.stats && s.stats.vpn) || {}, mark = this.vpnCurrent(v) || s.vpnLoc;
      const favs = s.vpnFav || [], isFav = l => favs.some(f => vpnSame(f, l));
      const q = s.vpnQ.trim().toLowerCase();
      const hit = l => !q || [countryRu(l.iso, l.country), l.country, l.city, l.iso].some(x => x && String(x).toLowerCase().includes(q));
      const byName = (a, b) => countryRu(a.iso, a.country).localeCompare(countryRu(b.iso, b.country), locale()) || (a.city || '').localeCompare(b.city || '', locale());
      const all = (s.vpnLocs || []).slice().sort(byName);
      // избранное — с пингом из свежего списка; места, которых сейчас нет в списке (тариф, сбой), тоже показываем
      const favRows = favs.map(f => all.find(l => vpnSame(l, f)) || { ...f, ping: undefined }).filter(hit);
      const rest = all.filter(l => hit(l) && !isFav(l));
      const row = (l, label) => html`
        <div key=${vpnKey(l) || label} data-nav-row style="display: flex"><button class="wrow" role="radio" data-vpn-key=${l ? vpnKey(l) : null}
          aria-checked=${(l ? vpnSame(l, mark) : !mark) ? 'true' : 'false'} onClick=${() => this.pickVpnLoc(l)}>
          <span style="flex: 1; min-width: 0; font-weight: 600; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${l && isFav(l) ? html`<span aria-label=${T('в избранном')} style=${'color: ' + YELLOW + '; margin-right: 8px'}>★</span>` : null}${label || vpnName(l)}</span>
          ${l && l.ping !== undefined ? html`<span style=${'flex: none; font-size: 13px; font-variant-numeric: tabular-nums; color: ' + pingColor(l.ping)}>${l.ping == null ? '—' : l.ping + ' ' + T('мс')}</span>` : null}
        </button></div>`;
      const head = t => html`<span style="font-size: 13px; color: #8B98A7; padding: 4px 2px 0">${t}</span>`;
      const ph = mark ? T('Сейчас: {x}', { x: vpnName(mark) }) : T('Поиск: страна или город');
      return html`
  <div data-modal="vpnPick" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Страна VPN')} onClick=${e => e.stopPropagation()} style="width: 400px; max-height: 680px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 16px; min-width: 0">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">VPN</span>
        <span style="display: flex; align-items: center; gap: 14px; min-width: 0">
          <span style=${'font-size: 14px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: ' + (v.connected ? GREEN : GREY)}>● ${v.connected ? T('Подключено') + (mark ? ': ' + vpnName(mark) : '') : T('Выключен')}</span>
          <button class=${v.connected ? 'sw on' : 'sw'} aria-label="VPN" aria-pressed=${v.connected ? 'true' : 'false'} onClick=${() => this.toggleVpn()}></button>
        </span>
      </div>
      <div data-nav-row style="display: flex"><button class="btn" data-autofocus onClick=${close} style="flex: 1">${T('Отмена')}</button></div>
      <div data-nav-row class="srow"><label class="vsearch"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4"/></svg>
        <input aria-label=${T('Поиск: страна или город')} placeholder=${T('Страна или город')} maxlength="40" value=${s.vpnQ} onInput=${e => this.setState({ vpnQ: e.target.value })}/></label>${window.SlimhubVoice.micButton(this, 'vpn')}</div>
      ${!s.vpnLocs ? html`<span style="font-size: 14px; color: #8B98A7">${T('Получаю список серверов и пинг…')}</span>` : null}
      ${s.vpnLocsErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.vpnLocsErr}</span>` : null}
      ${s.vpnLocs && q && !favRows.length && !rest.length ? html`<span style="font-size: 14px; color: #8B98A7">${T('Ничего не найдено.')}</span>` : null}
      <div role="radiogroup" aria-label=${T('Страна VPN')} style="display: flex; flex-direction: column; gap: 8px; max-height: 400px; overflow-y: auto; margin: 0 -6px; padding: 2px 6px">
        ${!q ? row(null, T('Как в прошлый раз')) : null}
        ${favRows.length ? head(T('Избранное')) : null}
        ${favRows.map(l => row(l))}
        ${favRows.length && rest.length ? head(T('Все места')) : null}
        ${rest.map(l => row(l))}
      </div>
      <span style="font-size: 13px; color: #8B98A7; line-height: 1.45; border-top: 1px solid rgba(255,255,255,.12); padding-top: 12px">${T('Чтобы добавить локацию в избранное или удалить из него, удерживайте OK. Избранное доступно в быстром меню VPN.')}${s.vpnLocs && s.vpnPremium ? ' ' + T('Ещё мест на платном тарифе: {n}.', { n: s.vpnPremium }) : ''}</span>
    </div>
  </div>`;
    },
  });
})();
