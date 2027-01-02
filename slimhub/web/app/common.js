/* Slimhub — лаунчер. Общие значения и функции компонента App и его частей (app.js, app/*.js). */
(function () {
  'use strict';
  const { html, render, Component } = window.htmPreact;
  const I = window.SlimhubIcons;
  const S = window.Slimhub;
  const { T } = window.SlimhubI18n;   // T('русский текст', {параметры}) → перевод на текущий язык
  const DEFAULTS = window.SLIMHUB_DEFAULTS;
  const PERSIST = Object.keys(DEFAULTS);
  const DOWN_GRACE = S.native ? 120000 : 0;   // мс: сколько контейнер должен быть остановлен до предупреждения
  const clone = o => JSON.parse(JSON.stringify(o));
  const K = window.SlimKeys;   // кнопки управления (keys.js)
  const GiB = 2 ** 30;

  // Сцена и её размер в точках (stage.js). Режим масштаба берётся из сохранённых настроек и меняется из «Экран».
  const stage = document.getElementById('stage');
  const savedScale = ((S.boot && S.boot.settings) || {}).scaleMode;
  const scaleMode = window.SlimStage.MODES.includes(savedScale) ? savedScale : DEFAULTS.scaleMode;
  const STAGE = window.SlimStage.size(scaleMode, window.innerWidth, window.innerHeight);

  const THEMES = {
    red: { label: 'Красная', acc: '#C91D28', accText: '#FF6B73', accInk: '#FFFFFF', accSoft: 'rgba(201,29,40,.28)', onBg: '#3A1D1D', onBd: '#8A3333', onInk: '#FFFFFF' },
    teal: { label: 'Бирюзовая', acc: '#5EEAD4', accText: '#5EEAD4', accInk: '#06201C', accSoft: 'rgba(94,234,212,.16)', onBg: '#123A35', onBd: '#2E8F80', onInk: '#FFFFFF' },
    blue: { label: 'Синяя', acc: '#2F6FEB', accText: '#7DB0FF', accInk: '#FFFFFF', accSoft: 'rgba(47,111,235,.26)', onBg: '#16254A', onBd: '#3462B8', onInk: '#FFFFFF' }
  };
  const BUILTIN_BG = {
    lines: '#080203 url(wallpapers/lines.jpg) 50% 50%/cover no-repeat',
    cinema: '#140404 url(wallpapers/cinema.jpg) 50% 85%/cover no-repeat',
    wave: '#02080C url(wallpapers/wave.jpg) 50% 50%/cover no-repeat',
    hex: '#040A14 url(wallpapers/hex.jpg) 50% 50%/cover no-repeat',
    dark: '#0B0F14',
    black: '#000'
  };
  const NOTE = () => html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18V6l10-2v12M9 18a3 2 0 1 1-6 0 3 2 0 0 1 6 0zM19 16a3 2 0 1 1-6 0 3 2 0 0 1 6 0z"/></svg>`;
  const GREEN = '#4ADE80', YELLOW = '#FFE600' /* любая проблема, как блок «Требует внимания» */, GREY = '#8B98A7', BLUE = '#60A5FA';
  // Названия стран по-русски по ISO-коду (Intl есть в WebKitGTK и Chromium); иначе — название от AdGuard.
  // Названия стран — на языке интерфейса (Intl.DisplayNames), запасной вариант — название от службы VPN.
  const LOCALES = { en: 'en-US', ru: 'ru-RU', de: 'de-DE' };
  const locale = () => LOCALES[window.SlimhubI18n.lang] || 'ru-RU';
  let regionNames = null, regionLang = '';
  const countryRu = (iso, fallback) => {
    try {
      if (regionLang !== window.SlimhubI18n.lang) {
        regionLang = window.SlimhubI18n.lang;
        try { regionNames = new Intl.DisplayNames([locale()], { type: 'region' }); } catch (e) { regionNames = null; }
      }
      return (regionNames && iso && regionNames.of(iso)) || fallback || iso || '';
    } catch (e) { return fallback || iso || ''; }
  };
  const titleCase = t => String(t || '').toLowerCase().replace(/(^|[\s-])\S/g, c => c.toUpperCase());
  const pingColor = p => (p == null ? GREY : (p < 60 ? GREEN : YELLOW));
  // Место AdGuard VPN. Служба называет текущее место словом из «Connected to FRANKFURT…» (город, иногда страна или код);
  // его сопоставляем с известными местами (список, избранное, выбор), чтобы главный экран, переключатель и кнопка
  // показывали одно и то же — то, куда VPN подключён на самом деле.
  const vpnKey = l => (l && (l.iso || '') + '|' + (l.city || '')) || '';
  const vpnSame = (a, b) => !!(a && b && vpnKey(a) === vpnKey(b));
  const vpnPlain = l => ({ iso: l.iso || '', city: l.city || '', country: l.country || '', connect: l.connect || l.city || l.iso, ping: l.ping });
  const vpnMatch = (name, known) => {
    const n = String(name || '').trim().toLowerCase();
    return (n && known.find(l => [l.city, l.connect, l.country, l.iso].some(x => x && String(x).toLowerCase() === n))) || null;
  };
  const vpnName = l => countryRu(l.iso, l.country) + (l.city ? ', ' + l.city : '');
  const VPN_HOLD_MS = 650;   // удержание OK в окне «Страна VPN» — в избранное (как долгое «Выкл. звук», outputs.HOLD_MS)
  const VPN_TXT = { connected: 'подключён', disconnected: 'выключен', not_logged_in: 'нет входа', not_installed: 'не установлен', error: 'ошибка' };   // русские ключи словаря: вывод через T(VPN_TXT[…])
  const VPN_COL = { connected: GREEN, disconnected: YELLOW, not_logged_in: YELLOW, not_installed: GREY, error: YELLOW };

  // ---------- форматирование ----------
  const num = (x, d) => x.toLocaleString(locale(), { minimumFractionDigits: d, maximumFractionDigits: d });
  // Цена за кВт·ч из поля ввода: «0,35», «0.35», «35 ct» → число; не число или вне 0…1000 → null
  const parsePrice = t => { const v = parseFloat(String(t == null ? '' : t).replace(',', '.').replace(/[^0-9.]/g, '')); return Number.isFinite(v) && v >= 0 && v <= 1000 ? v : null; };
  // Раскладки экранной клавиатуры (slimhub-osk читает kbLayouts из settings.json сама).
  const KB_LANGS = [['ru', 'Русский'], ['en', 'English'], ['de', 'Deutsch']];
  // Часы в часовом поясе сервера (stats.tz): WebKit запоминает пояс при запуске и смену пояса без перезапуска
  // не видит, поэтому часы, минуты и дата считаются через Intl с явным timeZone. Нет пояса или он неизвестен — местное время.
  const wallFmt = {};
  function wall(d, tz) {
    if (tz) {
      if (!(tz in wallFmt)) {
        try { wallFmt[tz] = new Intl.DateTimeFormat('en-US', { timeZone: tz, hourCycle: 'h23', year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: 'numeric', second: 'numeric' }); } catch (e) { wallFmt[tz] = null; }
      }
      const f = wallFmt[tz];
      if (f) {
        const p = {};
        for (const x of f.formatToParts(d)) p[x.type] = x.value;
        return { y: +p.year, mo: +p.month, d: +p.day, h: (+p.hour) % 24, mi: +p.minute, s: +p.second, tz };
      }
    }
    return { y: d.getFullYear(), mo: d.getMonth() + 1, d: d.getDate(), h: d.getHours(), mi: d.getMinutes(), s: d.getSeconds(), tz: null };
  }
  // «America/Argentina/Buenos_Aires» → «America / Argentina / Buenos Aires»
  const tzLabel = id => String(id || '').replace(/_/g, ' ').split('/').join(' / ');
  function gb(bytes) {
    const g = bytes / GiB;
    if (g >= 10000) return num(g / 1024, 1) + ' ' + T('ТБ');
    return (g < 10 ? num(g, 1) : num(Math.round(g), 0)) + ' ' + T('ГБ');
  }
  function usedOf(u, t) {
    const g = t / GiB;
    if (g >= 10000) return T('{a} из {b} ТБ', { a: num(u / GiB / 1024, 1), b: num(g / 1024, 1) });
    return T('{a} из {b} ГБ', { a: u / GiB < 10 ? num(u / GiB, 1) : num(Math.round(u / GiB), 0), b: num(Math.round(g), 0) });
  }
  const pct = (u, t) => (t > 0 ? Math.round(u / t * 100) : 0);
  const speedText = mb => (!mb || mb <= 0) ? '' : (mb >= 1000 ? ' · ' + num(mb / 1000, mb % 1000 ? 1 : 0) + ' ' + T('Гбит/с') : ' · ' + mb + ' ' + T('Мбит/с'));
  function tempText(w, units) {
    if (!w) return '…';
    if (!w.ok) return '—';
    const t = Math.round(w.temp);
    return units === 'C' ? (t > 0 ? '+' : '') + t + '°' : t + '°';
  }

  // ---------- клавиатурная навигация ----------
  const FOCUSABLE = 'button:not([disabled]),input,[tabindex="0"]';
  const MODIFIER_KEYS = new Set(['Shift', 'Control', 'Alt', 'Meta', 'AltGraph', 'CapsLock']);
  // Ярлыки частей Slimhub («Фильмотека», «Фотографии», «Музыка», «SlimTube», «ТВ»): отключать можно, удалять нельзя.
  const isOwnApp = t => !!t && t.kind === 'app' && /^(slimhub-|slimtube$)/.test(t.target || '');
  // Лишнюю копию такого ярлыка (добавили второй через «+ Программа») удалить можно: последний должен остаться.
  const isLastOwn = (t, tiles) => isOwnApp(t) && !tiles.some(x => x.id !== t.id && isOwnApp(x) && x.target === t.target);
  function visibleFocusables(root) {
    return Array.from(root.querySelectorAll(FOCUSABLE)).filter(el => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden' && el.closest('[aria-hidden="true"]') === null && !el.hasAttribute('data-nonav');
    });
  }
  // Линейный переход по порядку в DOM. wrap — по кругу (для Tab).
  function moveLinear(root, dir, wrap) {
    const els = visibleFocusables(root);
    if (!els.length) return false;
    const i = els.indexOf(document.activeElement);
    let j;
    if (i < 0) j = dir < 0 ? els.length - 1 : 0;
    else if (wrap) j = (i + dir + els.length) % els.length;
    else j = Math.min(els.length - 1, Math.max(0, i + dir));
    if (j === i) return false;
    focusEl(els[j]);
    return true;
  }
  const center = r => ({ x: r.left + r.width / 2, y: r.top + r.height / 2 });
  // Ближайший к точке элемент: куда вернуть фокус, если запомненный элемент исчез.
  function nearestTo(els, pt) {
    let best = null, bestD = Infinity;
    for (const el of els) {
      const c = center(el.getBoundingClientRect()), d = Math.hypot(c.x - pt.x, c.y - pt.y);
      if (d < bestD) { bestD = d; best = el; }
    }
    return best;
  }
  // Стрелки в окне: пространственная навигация (nav.js) среди видимых элементов окна.
  // ←/→ — в пределах строки на экране, ↑/↓ — к ближайшему сверху/снизу. Перенесённый ряд (flex-wrap) — это несколько
  // строк на экране. ↑/↓ всегда ставят фокус на левый край строки сверху/снизу (leftFirst), с какой бы кнопки
  // ни шли: путь вниз и вверх одинаков, и фокус не «прилипает» к правому столбцу (переключателям).
  // Исключение — строка вкладок: фокус на вкладке её открывает, поэтому входим на активную (data-nav-active).
  function moveInModal(root, key) {
    const dir = SlimNav.KEYS[key];
    const cands = visibleFocusables(root);
    if (!dir || !cands.length) return;
    const cur = document.activeElement;
    if (!cands.includes(cur)) { focusEl(cands[0]); return; }
    const full = root.dataset.modal === 'settings';
    const colOf = el => { const c = el.closest('[data-col]'); return c ? c.dataset.col : 'nav'; };
    const to = SlimNav.move(cur, cands, dir, {
      group: full ? colOf : () => 'm',
      exits: full ? { nav: { right: 'c0' }, c0: { left: 'nav', right: 'c1' }, c1: { left: 'c0' } } : null,
      enter: (g, from) => g === 'nav' ? cands.find(el => el.hasAttribute('data-nav-active'))
        : (from.hasAttribute('role') && from.getAttribute('role') === 'tab' ? cands.find(el => colOf(el) === g) : null),
      leftFirst: true,
      refine: (t, from, d) => {
        if (d !== 'up' && d !== 'down') return t;
        const row = t.closest('[role="tablist"]');
        if (!row || row.contains(from)) return t;
        return cands.find(el => row.contains(el) && el.hasAttribute('data-nav-active')) || t;
      }
    });
    if (to) { focusEl(to); return; }
    // Идти некуда, а колонка длиннее экрана: ↑ ↓ листают её. Из списка вкладок → листает колонку справа, если в ней нет кнопок.
    let box = null, step = 0;
    if (dir === 'up' || dir === 'down') { box = scrollParent(cur); step = dir === 'down' ? 160 : -160; }
    else if (dir === 'right' && full && colOf(cur) === 'nav') { box = [...root.querySelectorAll('.scol')].find(c => c.scrollHeight > c.clientHeight + 1) || null; step = 160; }
    if (box) box.scrollBy({ top: step, behavior: 'smooth' });
  }
  // Ближайшая прокручиваемая по вертикали панель вокруг элемента (null — такой нет).
  function scrollParent(el) {
    for (let p = el && el.parentElement; p && p !== document.body; p = p.parentElement) {
      const oy = getComputedStyle(p).overflowY;
      if ((oy === 'auto' || oy === 'scroll') && p.scrollHeight > p.clientHeight) return p;
    }
    return null;
  }
  // Фокус без прокрутки сцены; видимость обеспечиваем только внутри своей прокручиваемой панели.
  // Первый ряд кнопок панели докручивает её до самого верха, последний — до самого низа: заголовки и подписи
  // над первой и под последней кнопкой иначе остаются за краем. Фокус ушёл из панели (например, ↑ на вкладки) —
  // панель возвращается к началу или концу, смотря куда ушли.
  function focusEl(el) {
    const prev = document.activeElement, prevP = scrollParent(prev);
    el.focus({ preventScroll: true });
    // Поле в окне, которое ещё увеличивается анимацией, прокручивается к курсору и прячет первые буквы.
    // Короткий текст помещается целиком — возвращаем его к началу.
    if (el.tagName === 'INPUT') requestAnimationFrame(() => setTimeout(() => { if (el.scrollWidth <= el.clientWidth + 1) el.scrollLeft = 0; }, 300));
    if (prevP && !prevP.contains(el)) {
      const pr = prevP.getBoundingClientRect(), r = el.getBoundingClientRect();
      if (r.bottom <= pr.top + 1) prevP.scrollTop = 0;
      else if (r.top >= pr.bottom - 1) prevP.scrollTop = prevP.scrollHeight;
    }
    const p = scrollParent(el);
    if (!p) return;
    const r = el.getBoundingClientRect(), pr = p.getBoundingClientRect(), sc = pr.height / p.clientHeight || 1;
    const rows = visibleFocusables(p).map(x => x.getBoundingClientRect());
    const minTop = Math.min(...rows.map(x => x.top)), maxBottom = Math.max(...rows.map(x => x.bottom));
    // Положение элемента в содержимом панели (без прокрутки и масштаба сцены).
    const top = (r.top - pr.top) / sc + p.scrollTop, bottom = top + r.height / sc;
    if (r.top <= minTop + 4 && bottom + 8 <= p.clientHeight) p.scrollTop = 0;
    else if (r.bottom >= maxBottom - 4 && top - 8 >= p.scrollHeight - p.clientHeight) p.scrollTop = p.scrollHeight;
    else if (r.top < pr.top + 8) p.scrollTop -= (pr.top + 8 - r.top) / sc;
    else if (r.bottom > pr.bottom - 8) p.scrollTop += (r.bottom - pr.bottom + 8) / sc;
  }

  // Единый экран «данные с телефона» (qrlogin.js) внутри Preact.
  const qrBlock = o => html`<div style="flex: 1; min-height: 0; display: flex" dangerouslySetInnerHTML=${{ __html: window.SlimhubQr.block(o) }}></div>`;

  // Wi-Fi: сила сигнала (0–100 %) — полоски и слово, диапазон «2.4» | «5» | «6» — подпись в ГГц.
  const sigBars = p => (p >= 75 ? 4 : p >= 55 ? 3 : p >= 35 ? 2 : 1);
  const sigWord = p => T(p >= 75 ? 'отличный' : p >= 55 ? 'хороший' : p >= 35 ? 'средний' : 'слабый');
  const bandText = b => (b ? num(Number(b), b === '2.4' ? 1 : 0) + ' ' + T('ГГц') : '');
  // Bluetooth: вид устройства (bluetooth.py, по значку BlueZ) → подпись и картинка.
  const BT_KIND = { kbd: 'Клавиатура', mouse: 'Мышь', pad: 'Геймпад', headphones: 'Наушники', speaker: 'Колонка', phone: 'Телефон', computer: 'Компьютер', tv: 'Телевизор', other: 'Устройство' };
  const btIcon = (kind, color) => {
    const svg = inner => html`<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke=${color} stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${inner}</svg>`;
    switch (kind) {
      case 'kbd': return svg(html`<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>`);
      case 'mouse': return svg(html`<rect x="6" y="3" width="12" height="18" rx="6"/><path d="M12 7v4"/>`);
      case 'pad': return svg(html`<path d="M6 8h12a4 4 0 0 1 4 4v2a3 3 0 0 1-5.2 2L15 14H9l-1.8 2A3 3 0 0 1 2 14v-2a4 4 0 0 1 4-4z"/><path d="M7 10v3M5.5 11.5h3M16 11h.01M18 13h.01"/>`);
      case 'headphones': return svg(html`<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="4" height="6" rx="1.5"/><rect x="17" y="14" width="4" height="6" rx="1.5"/>`);
      case 'speaker': return svg(html`<rect x="5" y="2" width="14" height="20" rx="2"/><circle cx="12" cy="14" r="4"/><path d="M12 6h.01"/>`);
      case 'phone': return svg(html`<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>`);
      case 'computer': case 'tv': return svg(html`<rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>`);
      default: return svg(html`<path d="M7 7l10 10-5 5V2l5 5L7 17"/>`);
    }
  };

  // Окна сверху вниз: порядок закрытия по «Назад» и выбор окна, которое получает клавиши.
  // Совпадает с порядком наложения в разметке (последнее в DOM — сверху).
  const MODALS = ['keyTest', 'btReq', 'vcOpen', 'learn', 'outConfirm', 'confirm', 'irOpen', 'namesOpen', 'cycleOpen', 'tileEdit', 'addOpen', 'vpnHelp', 'vpnPick', 'vexOpen', 'enOpen', 'enInfo', 'cityOpen', 'tzOpen', 'timeOpen', 'hwOpen', 'chOpen', 'kbOpen', 'btOpen', 'wifiOpen', 'stAsk', 'stOpen', 'bkAsk', 'bkOpen', 'cfOpen', 'usbAsk', 'flAsk', 'flOpen', 'shOpen', 'smartOpen', 'raidOpen', 'langOpen', 'powerOpen', 'ctOpen', 'side', 'settings'];

  // Ярлык приложения Runtipi, пока его не правили в окне «Ярлык», строится из приложения:
  //   значок — в стиле лаунчера (по id, иначе по категории магазина);
  //   название — что это за сервис («Медиасервер», «Фото и видео», «Загрузки»…);
  //   подпись — само приложение («Jellyfin Server», «Immich»).
  // Если у двух установленных приложений одинаковый вид (Jellyfin и Plex — оба «Медиасервер»), название —
  // имя приложения, а вид уходит в подпись, чтобы ярлыки различались. sameKind — сколько приложений этого вида.
  function autoTile(a, sameKind) {
    const icon = I.appIcon(a.id, a.categories), kind = I.appSub[icon] || I.appSub.apps, title = I.appTitle(a.id, a.name);
    return icon === 'apps' || sameKind > 1 ? { icon, name: title, sub: kind } : { icon, name: kind, sub: title };
  }

  // Новый ярлык занимает место заготовки: своей (ph совпадает с id приложения Runtipi), иначе первой.
  // Заготовок нет — в конец списка. Видимость и место в карусели берутся у заготовки.
  function placeTile(tiles, t, appId) {
    let i = appId ? tiles.findIndex(x => x.ph === appId) : -1;
    if (i < 0) i = tiles.findIndex(x => x.ph);
    if (i < 0) return [...tiles, t];
    const out = [...tiles];
    out[i] = { ...t, visible: tiles[i].visible };
    return out;
  }
  // «Назад»: Esc, кнопки «Назад»/«Выход» пульта (XF86Back → BrowserBack и др.).
  // Backspace — только стирание символа: иначе он закрывает окно, если фокус не в поле (виртуальная клавиатура).
  const BACK_KEYS = ['Escape', 'BrowserBack', 'GoBack', 'Back', 'Exit'];
  const BACK_CODES = [166, 461, 10009];   // BrowserBack; Back на пультах webOS и Tizen
  const isBackKey = e => BACK_KEYS.includes(e.key) || BACK_CODES.includes(e.keyCode);

  window.SlimhubUI = {
    html, render, Component, I, S, T, DEFAULTS, PERSIST, DOWN_GRACE, clone, K, GiB, stage, scaleMode, STAGE, THEMES, BUILTIN_BG, NOTE, GREEN, YELLOW, GREY, BLUE, locale, countryRu, titleCase, pingColor, vpnKey, vpnSame, vpnPlain, vpnMatch, vpnName, VPN_HOLD_MS, VPN_TXT, VPN_COL, num, parsePrice, KB_LANGS, wall, tzLabel, gb, usedOf, pct, speedText, tempText, FOCUSABLE, MODIFIER_KEYS, isOwnApp, isLastOwn, visibleFocusables, moveLinear, center, nearestTo, moveInModal, focusEl, qrBlock, sigBars, sigWord, bandText, BT_KIND, btIcon, MODALS, autoTile, placeTile
  };
})();
