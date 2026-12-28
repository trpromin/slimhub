/* Slimhub — лаунчер. Боковое быстрое меню. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, T, GiB, num } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({

    // Боковая панель (временная): уведомления, переход ко всем настройкам и питание
    renderSide(o) {
      const { s, sys, askRelaunch, askReboot, askOff } = o;
      const close = () => this.closeSide();
      const en = this.energyVals(), wifi = this.wifiVals(), bt = this.btVals();
      const st = s.stats || {}, v = st.vpn || {};
      const ct = (s.containers && s.containers.ok && s.containers.list) || [];
      const run = ct.filter(c => c.state !== 'down').length;
      const svg = d => html`<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
      const pc = p => (p >= 90 ? '#FFE600' : '#4ADE80');
      const gib = x => num(x / GiB, 1);
      const ram = st.ram ? st.ram.used / st.ram.total * 100 : 0, disk = st.sys ? st.sys.used / st.sys.total * 100 : 0;
      const act = a => a.run ? a.run() : a.act === 'raid' ? this.openRaid() : a.act === 'smart' ? this.openSmart() : a.act === 'backup' ? window.SlimhubBackup.open(this) : a.act === 'storage' ? window.SlimhubStorage.open(this) : a.act === 'conflicts' ? window.SlimhubConflicts.open(this) : a.act === 'ct' ? this.toggleCt() : a.act === 'reboot' ? askReboot() : a.act === 'tipiip' ? this.fixTipiIp() : a.act === 'voice' ? this.openSettings('input') : this.openVpnHelp();
      return html`
  <div onClick=${close} style=${'position: absolute; inset: 0; background: rgba(0,0,0,.22); animation: ' + (s.sideClosing ? 'fadeOut .3s ease both' : 'fade .25s both')}></div>
  <div data-modal="side" role="dialog" aria-label=${T('Быстрое меню')} class=${s.sideClosing ? 'sside out' : 'sside'}>
    <div class="shd">
      <span>${T('Быстрое меню')}</span>
      <button class="schev" data-nonav tabindex="-1" aria-label=${T('Закрыть')} onClick=${close}>${svg(html`<path d="M9 5l7 7-7 7"/>`)}</button>
    </div>
    <div class="sscroll">
      ${sys.attn.length ? html`
      <section class="scard sattn" role="region" aria-label=${T('Требует внимания: {n}', { n: sys.attn.length })}>
        <span class="scap" style="color: #FFE600">${T('Требует внимания: {n}', { n: sys.attn.length })}</span>
        ${sys.attn.map(a => html`<div class="sline" data-nav-row><span class="stxt"><b>${a.title}</b><small>${a.sub}</small></span>
          ${a.btn ? html`<button class="btn" onClick=${() => act(a)}>${a.btn}</button>` : null}</div>`)}
      </section>` : html`<section class="scard sok" role="region" aria-label=${T('Требует внимания: нет')}>
        <span class="okic"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></span>
        <span class="stxt"><b>${T('Всё в порядке')}</b><small>${T('Замечаний нет')}</small></span></section>`}
      <div class="bround" data-nav-row>
        ${[sys.vpnShow ? ['VPN', sys.vpnShort, !!v.connected, html`<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>`, () => this.toggleVpn(), sys.vpnLogin ? null : !!v.connected] : null,
           ['Bluetooth', !bt ? T('нет адаптера') : bt.color === '#4ADE80' ? T('{n} устр.', { n: ((st.bt || {}).connected || []).length }) : bt.val, !!bt && bt.color === '#4ADE80', html`<path d="M7 7l10 10-5 4V3l5 4L7 17"/>`, () => bt && bt.btn ? this.openBt() : this.openSettings('network')],
           ['Wi-Fi', wifi ? wifi.val : T('нет адаптера'), !!wifi && wifi.color === '#4ADE80', html`<path d="M2 8.5a15 15 0 0 1 20 0M5.5 12.5a10 10 0 0 1 13 0M9 16.2a5 5 0 0 1 6 0"/><circle cx="12" cy="19.5" r=".8"/>`, () => wifi && wifi.btn ? this.openWifi() : this.openSettings('network')]
          ].filter(Boolean).map((x, i) => html`<button data-autofocus=${i ? null : 'true'} class=${'brb' + (x[2] ? ' on' : '')} aria-pressed=${x[5] == null ? null : String(x[5])} onClick=${x[4]}><i>${svg(x[3])}</i><b>${x[0]}</b><small>${x[1]}</small></button>`)}
      </div>
      ${s.music ? html`<button class="scard bnow" onClick=${() => { const t = s.tiles.find(t => t.target === 'slimhub-music'); this.closeSide(); if (t) this.openTile(t.id); }}>
        <span class="sico">${svg(html`<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>`)}</span>
        <span class="stxt"><b>${s.music.title}</b><small>${s.music.artist} · ${s.music.playing ? T('Сейчас играет') : T('Музыка на паузе')}</small></span></button>` : null}
      <section class="scard">
        ${[[T('Процессор'), st.cpu || 0, (st.cpu || 0) + ' %' + (st.cpuTemp != null ? ' · ' + st.cpuTemp + ' °C' : '')],
           [T('Память'), ram, st.ram ? T('{a} из {b} ГБ', { a: gib(st.ram.used), b: Math.round(st.ram.total / GiB) }) : ''],
           [T('Системный диск'), disk, st.sys ? T('{a} из {b} ГБ', { a: Math.round(st.sys.used / GiB), b: Math.round(st.sys.total / GiB) }) : '']
          ].map(x => html`<div class="bbar"><span>${x[0]}<small>${x[2]}</small></span><u><u style=${'width:' + Math.min(100, x[1]).toFixed(0) + '%;background:' + pc(x[1])}></u></u></div>`)}
      </section>
      <div class="scard blist">
        ${(() => { const q = window.SlimhubFiles.quickState(this); return html`<button onClick=${() => window.SlimhubFiles.open(this)}><span>${T('Файлы')}</span><small style=${'color:' + q[1]}>${q[0]} ›</small></button>`; })()}
        <button onClick=${() => this.openRaid()}><span>${T('Диски и RAID')}</span><small style=${'color:' + sys.raidColor}>${sys.raidStatus} ›</small></button>
        <button onClick=${() => this.toggleCt()}><span>${T('Контейнеры')}</span><small style=${'color:' + (ct.length && run === ct.length ? '#4ADE80' : '#8B98A7')}>${ct.length ? T('{a} из {b} работают', { a: run, b: ct.length }) : '…'} ›</small></button>
      </div>
    </div>
    <div class="sfoot" data-nav-row>
      <button class="btn sall" aria-haspopup="dialog" onClick=${() => this.openSettings('status')}>${T('Все настройки')}</button>
      <button class="btn" aria-label=${T('Затемнить экран')} title=${T('Затемнить экран')} onClick=${() => { this.closeSide(); this.setState({ dimmed: true }); }}>${svg(html`<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/>`)}</button>
      <button class="btn" aria-label=${T('Перезагрузка')} title=${T('Перезагрузка')} onClick=${askReboot}>${svg(html`<path d="M20 12a8 8 0 1 1-2.5-5.8M20 3v5h-5"/>`)}</button>
      <button class="btn pwr" aria-label=${T('Выключение')} title=${T('Выключение')} onClick=${askOff}>${svg(html`<path d="M12 3v9M6.5 6.5a8 8 0 1 0 11 0"/>`)}</button>
    </div>
  </div>`;
    },
  });
})();
