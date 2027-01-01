/* Slimhub — лаунчер. Полноэкранные настройки. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T, K, GiB, GREEN, YELLOW, GREY, BLUE, wall, tzLabel } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({

    // Поиск по настройкам: каталог тот же, что у голосового помощника (voice/catalog.py)
    setSettingsQuery(q) {
      this.setState({ setQ: q });
      if (q && !this.state.setCat && !this.catAsked) {
        this.catAsked = true;
        S.call('settingsCatalog', {}).then(r => { this.catAsked = false; this.setState({ setCat: (r && r.items) || [] }); });
      }
    },
    // Все слова запроса должны встретиться в названии, разделе или синонимах; совпадения в названии — первыми
    findSettings(query, tabs) {
      const norm = x => String(x).toLowerCase().replace(/ё/g, 'е').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
      const words = norm(query).split(' ').filter(Boolean);
      if (!words.length) return [];
      const hit = text => words.every(w => (' ' + text).includes(' ' + w));   // с начала слова: «тема» не находит «система»
      const tabName = id => (tabs.find(t => t[0] === id) || [id, ''])[1];
      return (this.state.setCat || []).map(it => {
        const title = norm(T(it.title));
        const all = title + ' ' + norm([it.section ? T(it.section) : '', tabName(it.tab)].concat(it.words || []).join(' '));
        return { it, rank: hit(title) ? 0 : hit(all) ? 1 : 2 };
      }).filter(x => x.rank < 2).sort((a, b) => a.rank - b.rank).map(x => x.it);
    },
    openFound(item) {
      this.setState({ setQ: '', tab: item.tab }, () => this.focusSetting(item));
    },
    // Сказанное в микрофон рядом с полем поиска (voice.js)
    dictated(field, text) {
      const q = String(text).slice(0, 40);
      if (field === 'settings') this.setSettingsQuery(q);
      else if (field === 'devinput') { if (this.state.namesOpen) this.namesShow({ value: q, err: '' }); }
      else this.setState({ [{ vpn: 'vpnQ', tz: 'tzQ', hw: 'hwQ' }[field]]: q });
    },

    renderSettings(o) {
      const { s, sys, sw, mk, pills, toggleRow, flip, list, icon, themeOpts, bgOpts, isPhoto, info, askRelaunch, askReboot, askOff } = o;
      const close = () => this.closeSettings();
      const wf = this.wifiVals(), bt = this.btVals();
      const mrow = m => html`
            <div style="display: flex; flex-direction: column; gap: 8px">
              <div style="display: flex; justify-content: space-between; align-items: baseline; gap: 12px; font-size: 14px"><span style="font-weight: 600">${m.label}</span><span style=${'color: ' + m.col}>${m.val}</span></div>
              <div style="height: 8px; border-radius: 4px; background: rgba(255,255,255,.1); overflow: hidden"><div style=${'height: 100%; border-radius: 4px; background: linear-gradient(90deg, #4ADE80 0%, #FFE600 50%, #F87171 100%) no-repeat; background-size: ' + m.bs + ' 100%; width: ' + m.w + '; transition: width .6s, background-size .6s'}></div></div>
            </div>`;
      const en = this.energyVals();
      // Строка «название — значение ›» и окно выбора из нескольких вариантов (chOpen), как «Язык интерфейса».
      this.chDefs = {};
      const choice = (key, title, items, opt = {}) => {
        this.chDefs[key] = { title, items, checks: opt.checks, note: opt.note, width: opt.width, noCancel: opt.noCancel, cards: opt.cards, sub: opt.sub };
        const cur = items.find(x => /\bon\b/.test(x.cls));
        return html`<button class="btn" data-nav aria-haspopup="dialog" disabled=${!!opt.disabled} onClick=${() => this.setState({ chOpen: key })} style=${'display: flex; justify-content: space-between; align-items: center; gap: 12px' + (opt.disabled ? '; opacity: .45' : '')}>
          <span>${title}</span><span style="color: #8B98A7">${opt.val != null ? opt.val : (cur ? cur.label : '')} ›</span>
        </button>`;
      };
      // Валюта и цена за кВт·ч — строки карточки «Энергопотребление» внизу «Системы»
      const energyCostRows = () => html`
          ${choice('cur', T('Валюта расчёта'), mk([['€', T('Евро · €')], ['₽', T('Рубль · ₽')], ['$', T('Доллар · $')], ['£', T('Фунт · £')]], s.energyCurrency, 'energyCurrency', x => T('Валюта: {x}', { x: x[0] })), { val: s.energyCurrency })}
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openEnPrice()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Цена за 1 кВт·ч')}</span><span style="color: #8B98A7">${en.priceLabel} ›</span>
          </button>`;
      const hiddenRt = this.hiddenRuntipi();
      const curLangName = (window.SlimhubI18n.languages.find(l => l[0] === window.SlimhubI18n.lang) || ['', ''])[1];
      const stats = (k) => (s.stats && s.stats[k]) || {};
      // Разделы: значок, название, строка состояния под названием и её цвет
      const nAttn = sys.attn.length;
      const bk = sys.bkHint;
      const storeBad = bk.blocked || bk.failed || stats('stores').problems;
      const vc = stats('voice');
      const list8 = [
        ['status', T('Состояние'), nAttn ? T('Требует внимания: {n}', { n: nAttn }) : (en.ok ? en.wText + ' ' + T('Вт') : T('Всё в порядке')), nAttn ? YELLOW : null, html`<path d="M3 12h4l3-8 4 16 3-8h4"/>`],
        ['storage', T('Диски и копии'), storeBad ? T('Есть проблема с копией или хранилищем') : sys.diskText, storeBad ? YELLOW : null, html`<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>`],
        ['network', T('Подключения'), 'Wi-Fi, Bluetooth, VPN', null, html`<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>`],
        ['av', T('Изображение и звук'), T('Выходы, масштаб, затемнение'), null, html`<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>`],
        ['home', T('Главный экран'), T('Тема, фон, меню, часы'), null, html`<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/>`],
        ['tiles', T('Ярлыки'), T('На главном экране: {n}', { n: list.filter(r => r.visible).length }), null, html`<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>`],
        ['input', T('Пульт и ввод'), T('Кнопки, голос, клавиатуры'), null, html`<rect x="7" y="2" width="10" height="20" rx="4"/><circle cx="12" cy="8" r="2"/><path d="M10 14h4M10 17h4"/>`],
        ['system', T('Система'), curLangName + (s.city.trim() ? ' · ' + s.city.trim() : ''), null, html`<circle cx="12" cy="12" r="3"/><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/>`]
      ];
      const cur = list8.find(x => x[0] === s.tab) || list8[0];
      // Два столбца, когда хватает ширины; на узком полотне (4:3, вертикально) — один
      const wide = false;   // остальные разделы — в один столбец
      const flex = { input: ['1.35', '1'] }[cur[0]] || ['1', '1'];
      const layout = (a, b) => (wide && b)
        ? html`<div class="scol" data-col="c0" style=${'flex: ' + flex[0] + ' 1 0'}>${a}</div><div class="scol" data-col="c1" style=${'flex: ' + flex[1] + ' 1 0'}>${b}</div>`
        : html`<div class="scol" data-col="c0" style="flex: 1 1 0; max-width: 760px">${a}${b}</div>`;
      let content = null;
      if (cur[0] === 'status') content = layout(html`
        ${sys.attn.length ? html`
        <section class="attn" role="region" aria-label=${T('Требует внимания: {n}', { n: sys.attn.length })}>
          <span style="font: 700 16px Manrope, sans-serif; color: #FFE600; margin-bottom: 6px">${T('Требует внимания: {n}', { n: sys.attn.length })}</span>
          ${sys.attn.map((a, i) => html`
            <div data-nav-row style=${'display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 12px 0;' + (i ? ' border-top: 1px solid rgba(255,255,255,.08)' : '')}>
              <div style="display: flex; flex-direction: column; gap: 3px"><span style="font-weight: 600; font-size: 15px">${a.title}</span><span style="font-size: 13px; color: #8B98A7">${a.sub}</span></div>
              ${a.btn ? html`<button class="btn" onClick=${() => a.run ? a.run() : a.act === 'raid' ? this.openRaid() : a.act === 'smart' ? this.openSmart() : a.act === 'backup' ? window.SlimhubBackup.open(this) : a.act === 'storage' ? window.SlimhubStorage.open(this) : a.act === 'conflicts' ? window.SlimhubConflicts.open(this) : a.act === 'ct' ? this.toggleCt() : a.act === 'reboot' ? askReboot() : a.act === 'tipiip' ? this.fixTipiIp() : a.act === 'voice' ? this.openSettings('input') : a.act === 'ytupdate' ? this.openSettings('system') : this.openVpnHelp()} style="white-space: nowrap">${a.btn}</button>` : null}
            </div>`)}
        </section>` : html`
        <section class="attn ok" role="region" aria-label=${T('Требует внимания: нет')}>
          <span class="okic"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></span>
          <span class="okt"><b>${T('Всё в порядке')}</b><span>${T('Замечаний нет: диски, копии, сеть и VPN работают.')}</span></span>
        </section>`}
<section class="grp netst"><span class="gh">${T('Статус сети')}</span>
          ${(() => {
            const n = sys.netLink || { title: '…', sub: '', color: GREY };
            const up = x => x.charAt(0).toUpperCase() + x.slice(1);
            const ip = s.stats && s.stats.lan && s.stats.lan.ip;
            return html`
          <div class="netrow">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke=${n.color} stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${n.wifi ? html`<path d="M2.5 9a15 15 0 0 1 19 0"/><path d="M5.5 12.5a10.5 10.5 0 0 1 13 0"/><path d="M8.8 16a5.5 5.5 0 0 1 6.4 0"/><circle cx="12" cy="19.3" r=".8"/>` : html`<rect x="9" y="3" width="6" height="6" rx="1"/><rect x="3" y="15" width="6" height="6" rx="1"/><rect x="15" y="15" width="6" height="6" rx="1"/><path d="M12 9v3M6 15v-3h12v3"/>`}</svg>
            <div class="netmain"><b>${up(n.title)}</b>${n.sub ? html`<span style=${'color: ' + n.color}>● ${up(n.sub)}</span>` : null}</div>
            ${ip ? html`<div class="netip"><small>${T('IP-адрес')}</small><b>${ip}</b></div>` : null}
          </div>`;
          })()}
        </section>
<section class="grp"><span class="gh">${T('Ресурсы')}</span>
          ${sys.meters.slice(0, 3).map(mrow)}
        </section>
`, !S.native ? html`
        <section class="grp"><span class="gh">${T('Проверить оповещения (только в демо-режиме)')}</span>
          <div data-nav-row style="display: flex; gap: 8px; flex-wrap: wrap">${pills([['none', T('Всё в порядке')], ['raid', T('RAID деградирован')], ['raidnodisk', T('RAID: нет нового диска')], ['raidstop', T('RAID не запущен')], ['raidlost', T('RAID: оба диска новые')], ['raidpick', T('RAID: выбор диска')], ['raidtwo', T('RAID: второй массив')], ['jfwait', T('Медиатека ждёт Jellyfin')], ['usb', T('USB-диск вставлен')], ['voicefail', T('Голосовой поиск не обновлён')], ['inet', T('Нет интернета')], ['lan', T('Нет сети')], ['wifi', T('Через Wi-Fi')], ['vpnlogin', T('VPN: нет входа')], ['ctstop', T('Контейнер остановлен')], ['rtdown', T('Runtipi не работает')], ['tipiip', T('Runtipi: старый адрес')], ['ram', T('Мало памяти')], ['hot', T('Жарко')], ['crit', T('Перегрев')], ['full', T('Диск заполнен')], ['raidfull', T('RAID заполнен')], ['smart', T('Сбой диска')], ['missed', T('Копия не сделана')], ['clash', T('Совпадающие файлы')]].map(x => ({ label: x[1], cls: s.fault === x[0] ? 'pill on' : 'pill', pick: () => { this.setState({ fault: x[0] }); S.demo.setFault(x[0]); } })))}</div>
        </section>` : null);
      if (cur[0] === 'storage') content = layout(html`
<section class="grp"><span class="gh">${T('Хранилище')}</span>
          ${mrow(sys.meters[3])}
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openRaid()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span style="white-space: nowrap">${T('Диски и RAID')}</span><span style=${'color: ' + sys.diskColor + '; white-space: nowrap; overflow: hidden; text-overflow: ellipsis'}>● ${sys.diskText}${sys.diskFree ? html`, <span style=${'color: ' + BLUE}>${sys.diskFree}</span>` : ''} ›</span>
          </button>
          ${window.SlimhubStorage.settingsRow(this, { GREEN, YELLOW, GREY })}
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => window.SlimhubBackup.open(this)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Резервные копии')}</span><span style=${'color: ' + (sys.bkHint.blocked || sys.bkHint.failed ? YELLOW : sys.bkHint.configured ? GREEN : GREY)}>● ${sys.bkHint.busy ? T('идёт операция') : sys.bkHint.blocked ? T('интернет заблокирован') : sys.bkHint.failed ? T('ошибка') : sys.bkHint.configured ? T('настроено') : T('не настроено')} ›</span>
          </button>
          ${(() => { const ns = (sys.bkHint && sys.bkHint.notify) || 'none';
            return html`<button class="btn" data-nav aria-haspopup="dialog" onClick=${() => window.SlimhubBackup.open(this, 'noti')} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Уведомления')}</span><span style=${'color: ' + (ns === 'on' ? GREEN : GREY)}>● ${ns === 'on' ? T('включено') : ns === 'off' ? T('выключено') : T('не настроено')} ›</span>
          </button>`; })()}
          ${(() => { const h = (s.stats && s.stats.shares) || {}; return html`<button class="btn" data-nav aria-haspopup="dialog" onClick=${() => window.SlimhubShares.open(this)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Сетевые папки')}</span><span style=${'color: ' + (h.on ? GREEN : GREY)}>● ${h.on ? T('открыто: {n}', { n: h.count }) : h.configured ? T('выключено') : T('не настроено')} ›</span>
          </button>`; })()}
          ${window.SlimhubFiles.settingsRow(this)}
        </section>`, null);
      if (cur[0] === 'network') content = layout(html`
<section class="grp"><span class="gh">${T('Настройки')}</span>
          ${wf && wf.btn ? html`
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openWifi()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>Wi-Fi</span><span style=${'min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: ' + wf.color}>● ${wf.val} ›</span>
          </button>` : null}
          ${wf && !wf.btn ? html`
          <div style="display: flex; flex-direction: column; gap: 3px">
            <div style="display: flex; justify-content: space-between; align-items: baseline; gap: 12px"><span style="font-weight: 600">Wi-Fi</span><span style=${'color: ' + wf.color}>${wf.val}</span></div>
            <span style="font-size: 13px; color: #8B98A7">${wf.sub}</span>
          </div>` : null}
          ${bt && bt.btn ? html`
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openBt()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>Bluetooth</span><span style=${'min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: ' + bt.color}>● ${bt.val} ›</span>
          </button>` : null}
          ${bt && !bt.btn ? html`
          <div style="display: flex; flex-direction: column; gap: 3px">
            <div style="display: flex; justify-content: space-between; align-items: baseline; gap: 12px"><span style="font-weight: 600">Bluetooth</span><span style=${'color: ' + bt.color}>${bt.val}</span></div>
            <span style="font-size: 13px; color: #8B98A7">${bt.sub}</span>
          </div>` : null}
          ${sys.vpnShow ? html`
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => sys.vpnLogin ? this.openVpnHelp() : this.openVpnPick()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>AdGuard VPN</span><span style=${'min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: ' + (sys.vpnLogin ? '#8B98A7' : sys.vpnColor)}>● ${sys.vpnLogin ? T('не настроено') : sys.vpnText} ›</span>
          </button>` : null}
          ${sys.vpnShow ? html`          ${sys.vpnLogin ? null : html`
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => window.SlimhubVpnEx.open(this)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Сайты без VPN')}</span><span style="color: #8B98A7">${T('исключения')} ›</span>
          </button>`}` : null}
        </section>`, null);
      if (cur[0] === 'av') content = layout(html`
${this.renderOutputsTab({ sw, toggleRow, flip, choice, mk, scale: html`
        <section class="grp"><span class="gh">${T('Масштаб')}</span>
        ${choice('scale', T('Масштаб интерфейса'), mk([['adaptive', T('Адаптивно')], ['fit', T('Вписать')], ['fill', T('Заполнить')]], s.scaleMode, 'scaleMode', x => T('Масштаб интерфейса: {x}', { x: x[1].toLowerCase() })).map((o, i) => ({ ...o, desc: [T('Раскладка подстраивается под пропорции экрана, без полей.'), T('Полотно 16:9 целиком, при другом экране по краям поля.'), T('Полотно 16:9 на весь экран, края обрезаются.')][i] })))}
        </section>`, dimRows: html`
        ${choice('dim', T('Затемнять после простоя'), mk([[60, T('1 мин')], [300, T('5 мин')], [600, T('10 мин')], [1800, T('30 мин')], [0, T('Никогда')]], s.dimAfter, 'dimAfter', x => x[0] ? T('Затемнение через {x}', { x: x[1] }) : T('Затемнение выключено')))}
        ${choice('level', T('Сила затемнения'), mk([[40, '40 %'], [60, '60 %'], [75, '75 %'], [90, '90 %'], [100, '100 %']], s.dimLevel, 'dimLevel', x => T('Уровень затемнения: {x}', { x: x[1] })))}
        ${toggleRow(T('Не гасить экран при воспроизведении музыки'), T('Пока играет музыка, экран не затемняется и не выключается.'), s.keepScreenMusic, flip('keepScreenMusic', T('Музыка: экран гаснет как обычно'), T('Музыка: экран не гаснет')))}
        ${toggleRow(T('Часы на затемнённом экране'), T('Время и погода поверх затемнения.'), s.clockOnDim, flip('clockOnDim', T('Часы на затемнённом экране скрыты'), T('Часы на затемнённом экране показаны')))}
        <button class="btn" onClick=${() => { clearTimeout(this.pv); this.setState({ dimmed: true, preview: true }); this.pv = setTimeout(() => this.setState({ dimmed: false, preview: false }), 4000); }} style="align-self: flex-start; display: flex; align-items: center; gap: 10px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>${T('Предпросмотр на 4 с')}</button>` })}`, null);
      if (cur[0] === 'home') content = layout(html`
<section class="grp"><span class="gh">${T('Оформление')}</span>
        ${choice('theme', T('Тема оформления'), themeOpts)}
        ${choice('bg', T('Фон главного экрана'), bgOpts, { note: T('Свои картинки можно добавить в папку {path} и перезапустить лаунчер.', { path: '~/.config/slimhub/wallpapers' }) })}
        ${isPhoto ? choice('bgDim', T('Приглушить фон'), mk([[0, T('Без приглушения')], [25, '25 %'], [50, '50 %'], [65, '65 %'], [80, '80 %']], s.bgDim, 'bgDim', x => x[0] ? T('Приглушение фона: {x}', { x: x[1] }) : T('Фон без приглушения'))) : null}
        </section>
<section class="grp"><span class="gh">${T('Меню и кнопки')}</span>
        ${choice('layout', T('Вид главного меню'), mk([['carousel', T('Карусель')], ['list', T('Список')], ['grid', T('Сетка')]], s.layout, 'layout', x => T('Форма меню: {x}', { x: x[1].toLowerCase() })))}
        ${s.layout !== 'grid' ? toggleRow(T('Бесконечная прокрутка'), T('После последнего ярлыка снова идёт первый.'), s.loop, () => { this.setState({ loop: !s.loop, ci: this.ciNow || 0 }); this.notify(s.loop ? T('Бесконечная прокрутка выключена') : T('Бесконечная прокрутка включена')); }) : null}
        ${toggleRow(T('Подписи у ярлыков'), T('Строка под названием ярлыка.'), s.showSub, flip('showSub', T('Подписи у ярлыков скрыты'), T('Подписи у ярлыков показаны')))}
        ${toggleRow(T('Рамка у ярлыков'), T('Обводка плиток на главном экране.'), s.tileBorder, flip('tileBorder', T('Рамка у ярлыков выключена'), T('Рамка у ярлыков включена')))}
        ${toggleRow(T('Подсказки навигации'), T('Клавиши управления внизу слева.'), s.showHints, flip('showHints', T('Подсказки навигации скрыты'), T('Подсказки навигации показаны')))}
        ${toggleRow(T('Строка состояния'), T('Сеть, VPN, RAID и контейнеры внизу справа.'), s.showStatus, flip('showStatus', T('Строка состояния скрыта'), T('Строка состояния показана')))}
        ${toggleRow(T('Верхние кнопки с пульта'), T('Стрелками можно дойти до кнопок настроек и питания.'), s.navTop, flip('navTop', T('Верхние кнопки с пульта недоступны'), T('Верхние кнопки с пульта доступны')))}
        ${toggleRow(T('Значок выключения'), T('В правом верхнем углу главного экрана.'), s.showPower, flip('showPower', T('Кнопка питания скрыта'), T('Кнопка питания показана')))}
        </section>`, html`
<section class="grp"><span class="gh">${T('Часы')}</span>
        <div style="display: flex; justify-content: space-between; align-items: center"><span style="font-weight: 600">${T('Мигающее двоеточие')}</span><button class=${sw(s.blink)} aria-label=${T('Мигание двоеточия')} onClick=${flip('blink', T('Мигание двоеточия выключено'), T('Мигание двоеточия включено'))}></button></div>
        <div style="display: flex; justify-content: space-between; align-items: center"><span style="font-weight: 600">${T('Показывать секунды')}</span><button class=${sw(s.showSec)} aria-label=${T('Показывать секунды')} onClick=${flip('showSec', T('Секунды скрыты'), T('Секунды показаны'))}></button></div>
        </section>`);
      if (cur[0] === 'tiles') content = layout(html`
        <section class="grp"><span class="gh">${T('Ярлыки на главном экране')}</span>
        <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openAdd('app')} style="display: flex; justify-content: space-between; align-items: center; gap: 12px"><span>+ ${T('Новый ярлык')}</span><span style="color: #8B98A7">›</span></button>
        <div style="display: flex; flex-direction: column; gap: 8px">
          ${list.map(r => html`
            <div key=${r.id} data-nav-row style=${'display: flex; align-items: center; gap: 10px; padding: 10px 12px; border: 1px solid rgba(255,255,255,.08); border-radius: 14px; background: #000'}>
              <button class="rowbtn" aria-label=${T('Изменить ярлык «{name}»', { name: r.name })} onClick=${r.edit}>
                <span style="display: flex; align-items: center; gap: 10px; min-width: 0">
                  <span style=${'flex: none; color: var(--acc-text); display: flex; opacity: ' + (r.ph ? '.55' : '1')}>${icon(r.icon, 20)}</span>
                  <span style="font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${r.name}</span>
                  ${r.ph ? html`<span class="ibadge">${T('Установить')}</span>` : null}
                </span>
                <span style="font-size: 12px; color: #8B98A7; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${r.kindLabel}</span>
              </button>
              <button class="ib" aria-label=${T('Выше')} onClick=${r.up}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 15l6-6 6 6"/></svg></button>
              <button class="ib" aria-label=${T('Ниже')} onClick=${r.down}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></button>
              <button class=${sw(r.visible)} aria-label=${T('Показывать на главном экране')} onClick=${r.toggle}></button>
            </div>`)}
          <div style="display: flex; align-items: center; gap: 10px; padding: 10px 12px; border: 1px dashed rgba(255,255,255,.22); border-radius: 14px; background: #000">
            <div style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px">
              <span style="font-weight: 600">${T('Добавить ярлык')}</span>
              <span style="font-size: 12px; color: #8B98A7">${T('Всегда в конце списка')}</span>
            </div>
            <span aria-hidden="true" style="flex: none; width: 98px"></span>
            <button class=${sw(s.showAddTile)} aria-label=${T('Показывать плитку «Добавить ярлык»')} onClick=${() => { this.setState({ showAddTile: !s.showAddTile, ci: 0 }); this.notify(s.showAddTile ? T('Ярлык «Добавить» скрыт') : T('Ярлык «Добавить» показан')); }}></button>
          </div>
        </div>
        </section>`, null);
      if (cur[0] === 'input') content = layout(html`
        <section class="grp"><span class="gh">${T('Клавиатуры')}</span>

          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openHw()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Физическая клавиатура')}</span><span style="color: #8B98A7">${s.hw && s.hw.ok ? s.hw.layouts.map(x => x.layout.toUpperCase()).join(', ') : (s.hw ? T('недоступно') : '…')} ›</span>
          </button>
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.setState({ kbOpen: true })} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Экранная клавиатура')}</span><span style="color: #8B98A7">${this.kbList().map(x => x.toUpperCase()).join(', ')} ›</span>
          </button>
          ${choice('osk', T('Поведение экранной клавиатуры'), mk([['auto', T('Автоматически')], ['always', T('Всегда')], ['off', T('Выключена')]], s.osk, 'osk', x => T('Экранная клавиатура: {x}', { x: x[1].toLowerCase() })).map((o, i) => ({ ...o, desc: [T('Появляется в полях ввода во всех программах. Если печатать на физической клавиатуре, скрывается.'), T('Появляется в полях ввода всегда, даже при подключённой клавиатуре.'), T('Не появляется. Ввод только с физической клавиатуры.')][i] })), { cards: true, width: 560, sub: T('Когда показывать клавиатуру в полях ввода.') })}
        </section>
        <section class="grp"><span class="gh">${T('Удержание кнопки')}</span>
          ${toggleRow(T('Повтор при удержании'), T('Листать карусель при удержании.'), s.keyRepeat, flip('keyRepeat', T('Повтор при удержании выключен'), T('Повтор при удержании включен')))}
          ${choice('rdel', T('Задержка перед повтором'), mk([[300, T('0,3 с')], [500, T('0,5 с')], [800, T('0,8 с')]], s.keyRepeatDelay, 'keyRepeatDelay', x => T('Задержка перед повтором: {x}', { x: x[1] })), { note: T('Сколько держать до повтора.') })}
          ${choice('rrate', T('Скорость повтора'), mk([[300, T('Медленно')], [150, T('Средне')], [80, T('Быстро')]], s.keyRepeatRate, 'keyRepeatRate', x => T('Скорость повтора: {x}', { x: x[1].toLowerCase() })))}
        </section>
        <section class="grp"><span class="gh">${T('Аэромышь')}</span>
          ${(() => {
            // Устройства из системы плюс отключённые, которых сейчас нет (чтобы их можно было включить обратно)
            const known = s.ptrs || [], ids = new Set(known.map(d => d.id));
            const list = known.concat(s.pointerOff.filter(id => !ids.has(id)).map(id => ({ id, name: id.split(':').slice(2).join(':').replace(/_/g, ' ') || id, absent: true })));
            return list.length
              ? list.map(d => toggleRow(d.name, s.pointerOff.includes(d.id) ? T('Курсор отключён') : d.absent ? T('Не подключено') : T('Курсор работает'), !s.pointerOff.includes(d.id), () => this.ptrToggle(d, s.pointerOff.includes(d.id)), d.name))
              : s.ptrs ? html`<span style="font-size: 13px; color: #8B98A7">${T('Мышей и аэромышей не найдено.')}</span>`
              : html`<span class="load" style="font-size: 13px; color: #8B98A7"><span class="spin" aria-hidden="true"></span>${T('Загрузка…')}</span>`;
          })()}
          <span style="font-size: 13px; color: #8B98A7">${T('Выключите указатель пульта, если курсор мешает. Кнопки пульта продолжат работать.')}</span>
        </section>
        ${window.SlimhubVoice.settings(this, { toggleRow, flip })}
        ${this.renderDevices()}
        ${(() => {
          // Две кнопки у каждого действия: пульт и клавиатура. Нажатие открывает окно назначения (renderLearn).
          const cols = html`<span style="display: flex; gap: 8px; font: 500 12px Inter, sans-serif; letter-spacing: .06em; text-transform: uppercase; color: #8B98A7"><span style="width: 128px; text-align: center">${T('Пульт')}</span><span style="width: 128px; text-align: center">${T('Клавиатура')}</span></span>`;
          const hd = (title) => html`<span class="gh" style="display: flex; justify-content: space-between; align-items: center">${title}${cols}</span>`;
          const keyBtn = (a, slot, col) => html`<button class="btn" data-nav aria-haspopup=${K.locked(a[0], slot) ? null : 'dialog'} disabled=${K.locked(a[0], slot)} aria-label=${T(a[1]) + ': ' + (col ? T('клавиша клавиатуры') : T('кнопка пульта'))} onClick=${() => this.startLearn(a[0], slot, col)} style="width: 128px; height: 56px; padding: 0 14px; display: flex; justify-content: center; align-items: center; gap: 6px; box-sizing: border-box"><span title=${K.name(s.keys[a[0]][slot])} style="font-weight: 600; font-size: 16px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${K.name(s.keys[a[0]][slot])}</span>${K.locked(a[0], slot) ? null : html`<span style="color: #8B98A7; flex: none">›</span>`}</button>`;
          // У «Назад» и «Меню» значения в колонках показаны наоборот: на пульте — кнопка «Назад»/«Меню» пульта, на клавиатуре — Esc/F2
          // (только вид: назначения и привязка к слотам не меняются)
          const SWAP_COLS = ['back', 'menu'];
          const keyRow = a => html`
            <div data-nav-row style="display: flex; justify-content: space-between; align-items: center; gap: 12px; min-height: 64px">
              <div style="display: flex; flex-direction: column; gap: 2px; min-width: 0"><span style="font-weight: 600">${T(a[1])}</span><span style="font-size: 13px; color: #8B98A7">${T(a[2])}</span></div>
              <div style="display: flex; gap: 8px; flex: none">${SWAP_COLS.includes(a[0]) ? html`${keyBtn(a, 1, 0)}${keyBtn(a, 0, 1)}` : html`${keyBtn(a, 0, 0)}${keyBtn(a, 1, 1)}`}</div>
            </div>`;
          const grpSection = g => html`<section class="grp">${hd(T(g[0]))}${g[1].map(keyRow)}</section>`;
          // кнопка питания может управлять только выбранными устройствами; удалённые из списка не считаются
          const pwrDevs = this.devChoices(), pwrOn = s.powerKey === 'devices' ? (s.powerDevs || []).filter(id => pwrDevs.some(d => d.id === id)) : [];
          return html`
        ${K.GROUPS.filter(g => g[0] !== 'Мышь и правка').map(grpSection)}
        <section class="grp">${hd(T('Кнопка выключения'))}
          ${choice('pwr', T('При нажатии'), mk([['menu', T('Показывать меню питания')], ['off', T('Выключать сервер')], ['none', T('Ничего')]], s.powerKey, 'powerKey', x => ({ menu: T('Кнопка питания: меню'), off: T('Кнопка питания: выключение'), none: T('Кнопка питания отключена') })[x[0]]), { note: T('Серверу требуется подтверждение.'),
            val: s.powerKey === 'devices' ? pwrDevs.filter(d => pwrOn.includes(d.id)).map(d => d.name).join(', ') || T('Не выбрано') : undefined,
            checks: { main: T('Питание сервера'), title: T('Подключённые устройства'), items: pwrDevs.map(d => ({ id: d.id, label: d.name, on: pwrOn.includes(d.id),
              toggle: () => {      // отметка снимает варианты выше; снята последняя — снова меню питания
                const next = pwrOn.includes(d.id) ? pwrOn.filter(x => x !== d.id) : pwrOn.concat(d.id);
                this.setState({ powerDevs: next, powerKey: next.length ? 'devices' : 'menu' });
              } })) } })}
          ${keyRow(K.POWER)}
        </section>
        ${K.GROUPS.filter(g => g[0] === 'Мышь и правка').map(grpSection)}
        <section class="grp"><span class="gh">${T('Проверки')}</span>
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openKeyTest()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px"><span>${T('Проверить кнопки')}</span><span style="color: #8B98A7">›</span></button>
          ${window.SlimhubVoice.checkRow(this)}
        </section>`;
        })()}
        <section class="grp">
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.setState({ confirm: 'keysReset' })} style="display: flex; justify-content: space-between; align-items: center; gap: 12px"><span>${T('Вернуть кнопки по умолчанию')}</span><span style="color: #8B98A7">›</span></button>
        </section>`, null);
      if (cur[0] === 'system') content = layout(html`
        <section class="grp"><span class="gh">${T('Сервер')}</span>
          <div style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr); gap: 10px 18px; font-size: 14px">
            <span style="color: #8B98A7">${T('Хост')}</span><span>${(info.host || '—') + (info.os ? ' · ' + info.os : '')}</span>
            <span style="color: #8B98A7">${T('Адрес')}</span><span>${(s.stats ? s.stats.lan && s.stats.lan.ip : info.ip) || '—'}</span>
            <span style="color: #8B98A7">Slimhub</span><span>${S.boot.version || '—'}</span>
            <span style="color: #8B98A7">Cockpit</span><span>${'https://' + ((s.stats ? s.stats.lan && s.stats.lan.ip : info.ip) || 'localhost') + ':9090'}</span>
          </div>
          ${(() => {
            // Улучшение быстродействия (preload.py). Рекомендация — по объёму памяти сервера.
            const ram = s.stats && s.stats.ram && s.stats.ram.total;
            const rec = !ram || ram >= 7.5 * GiB ? 'high' : ram >= 3.5 * GiB ? 'medium' : 'low';
            const lv = [
              ['off', T('Отключено'), T('Приложения запускаются только по нажатию на ярлык.')],
              ['low', T('Низкое'), T('Без окон: веб-ярлыки получают первый запрос, постеры Фильмотеки и снимки Фотографий заранее лежат в кэше. Памяти почти не нужно.')],
              ['medium', T('Среднее'), T('Низкое и 3 приложения, которыми пользовались последними, — в скрытых окнах. Около 1 ГБ памяти.')],
              ['high', T('Высокое'), T('Низкое и 5 последних приложений в скрытых окнах. Около 1,5–2 ГБ памяти.')],
              ['max', T('Максимальное'), T('Низкое и все подходящие ярлыки главного экрана в скрытых окнах. Около 300 МБ на каждый.')]
            ].map(x => [x[0], x[0] === rec ? T('{x} · рекомендуется', { x: x[1] }) : x[1], x[2], x[1]]);
            const items = mk(lv, s.preload, 'preload', x => T('Улучшение быстродействия: {x}', { x: x[3].toLowerCase() }))
              .map((it, i) => ({ ...it, desc: lv[i][2] }));
            // Описания уровней длинные: окно вдвое шире обычного, но не шире сцены (её ширина — по пропорциям экрана)
            return choice('preload', T('Ускорение запуска'), items, {
              width: 800,
              noCancel: true,
              val: (lv.find(x => x[0] === s.preload) || lv[0])[3],
              note: T('Заранее готовятся киоски (веб-ярлыки в отдельном окне), Фильмотека и Фотографии: по нажатию окно появляется сразу. Другие программы запускаются как обычно. При свободной памяти меньше 1,5 ГБ новые окна не готовятся.')
            });
          })()}
        </section>
        <section class="grp"><span class="gh">${T('Язык и регион')}</span>
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.setState({ langOpen: true })} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Язык интерфейса')}</span><span style="color: #8B98A7">${curLangName} ›</span>
          </button>
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openCity()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Город')}</span><span style="color: #8B98A7">${s.city.trim() || '—'} ›</span>
          </button>
          ${choice('units', T('Единицы температуры'), mk([['C', T('Градусы Цельсия · °C')], ['F', T('Градусы Фаренгейта · °F')]], s.units, 'units', x => T('Единицы температуры: {x}', { x: x[0] === 'C' ? '°C' : '°F' })), { val: s.units === 'F' ? '°F' : '°C' })}
        </section>
        ${(() => {
          // Дата и время сервера: пояс, синхронизация по сети (timedatectl), ручная установка, формат часов
          const c = s.clock, tz = this.clockTz(), w = wall(s.now, tz), p2 = x => String(x).padStart(2, '0');
          const nowTxt = p2(w.d) + '.' + p2(w.mo) + '.' + w.y + ' ' + (s.h24 ? p2(w.h) : (w.h % 12 || 12)) + ':' + p2(w.mi) + (s.h24 ? '' : (w.h < 12 ? ' AM' : ' PM'));
          const ntpSub = !c ? '…' : !c.canNtp ? T('Служба синхронизации времени не установлена: sudo ./install.sh')
            : !c.ntp ? T('Выключена: время задаётся вручную.') : c.synced ? T('Время сверено с серверами точного времени.') : T('Ждёт первой сверки с сервером времени…');
          const off = c && c.tz === tz && c.offset ? ' · UTC' + c.offset : '';
          return html`
        <section class="grp"><span class="gh">${T('Дата и время')}</span>
          ${c && c.ok === false ? html`<span style="font-size: 13px; color: #FCA5A5; line-height: 1.5">${c.error}</span>` : null}
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openTz()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Часовой пояс')}</span><span style="color: #8B98A7; text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${tz ? tzLabel(tz) + off : '—'} ›</span>
          </button>
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openTime()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Дата и время')}</span><span style="color: #8B98A7">${nowTxt} ›</span>
          </button>
          ${toggleRow(T('Синхронизация по сети'), ntpSub, !!(c && c.ntp), () => this.setNtp(!(c && c.ntp)))}
          <div style="display: flex; justify-content: space-between; align-items: center"><span style="font-weight: 600">${T('24-часовой формат')}</span><button class=${sw(s.h24)} aria-label=${T('24-часовой формат')} onClick=${flip('h24', T('Формат времени: 12 часов'), T('Формат времени: 24 часа'))}></button></div>
        </section>`;
        })()}
        <section class="grp"><span class="gh">${T('Энергопотребление')}</span>
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.setState({ enInfo: true })} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Расход электроэнергии')}</span><span style="color: #8B98A7">${en.ok ? en.short : '…'} ›</span>
          </button>
          ${energyCostRows()}
        </section>
        ${window.SlimhubVoice.systemUpdate(this, { toggleRow, flip })}`, null);
      const q = s.setQ.trim(), found = q ? this.findSettings(q, list8) : [];
      return html`
  <div data-modal="settings" role="dialog" aria-label=${T('Настройки')} class="sfull">
    <div class="snav">
      <div style="display: flex; justify-content: flex-start; gap: 14px; align-items: center; padding: 0 6px 12px">
        <button class="ib" data-nonav tabindex="-1" aria-label=${T('Назад')} onClick=${() => { if (this.fromSide) { delete this.focusMem.side; this.setState({ settings: false, side: true }); } else close(); }}><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg></button><span style="font-family: Manrope, sans-serif; font-weight: 800; font-size: 28px">${T('Настройки')}</span>

      </div>
      <div data-nav-row class="srow ssearch" style="display: none">
        <label class="vsearch"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4"/></svg>
          <input data-ssearch type="search" autocomplete="off" spellcheck="false" maxlength="40" aria-label=${T('Поиск по настройкам')} placeholder=${T('Поиск по настройкам')} value=${s.setQ} onInput=${e => this.setSettingsQuery(e.target.value)}/></label>
        ${window.SlimhubVoice.micButton(this, 'settings')}
      </div>
      <div role="tablist" aria-orientation="vertical" data-col="nav" style="display: flex; flex-direction: column; gap: 6px; overflow-y: auto; min-height: 0">
        ${list8.map(t => html`<button role="tab" aria-selected=${s.tab === t[0] ? 'true' : 'false'} data-autofocus=${s.tab === t[0] ? 'true' : null} data-nav-active=${s.tab === t[0] ? 'true' : null} class=${s.tab === t[0] ? 'sitem on' : 'sitem'} onFocus=${() => { if (s.tab !== t[0]) this.setState({ tab: t[0] }); }} onClick=${() => { if (s.tab !== t[0]) this.setState({ tab: t[0] }); else this.enterSection(); }}>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${t[4]}</svg>
          <span style="display: flex; flex-direction: column; gap: 2px; min-width: 0"><b>${t[1]}</b><small style=${t[3] ? 'color: ' + t[3] : ''}>${t[2]}</small></span>
        </button>`)}
      </div>
    </div>
    <div class="spane">
      <h2>${q ? T('Поиск по настройкам') : cur[1]}</h2>
      <div class=${'sbody big'} key=${q ? 'search' : cur[0]}>${q ? layout(html`
        <section class="grp">
          ${!s.setCat ? html`<span style="font-size: 14px; color: #8B98A7">${T('Загрузка…')}</span>` : null}
          ${s.setCat && !found.length ? html`<span style="font-size: 14px; color: #8B98A7">${T('Ничего не найдено.')}</span>` : null}
          ${found.map(it => html`<button key=${it.id} class="btn" data-nav data-found=${it.id} onClick=${() => this.openFound(it)} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T(it.title)}</span><span style="color: #8B98A7">${(it.path || []).map(x => T(x)).join(' · ')} ›</span>
          </button>`)}
        </section>`, null) : content}</div>
    </div>
  </div>`;
    },
  });
})();
