/* Slimhub — ТВ-лаунчер. Перенос прототипа «ТВ-лаунчер медиасервера» из шаблонного формата артефакта
 * (<sc-if>, <sc-for>, {{…}}) в обычный JS на Preact + htm (файлы лежат локально в vendor/).
 * Логика компонента повторяет прототип; условные данные заменены живыми из Python (см. bridge.js).
 */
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
  let scaleMode = window.SlimStage.MODES.includes(savedScale) ? savedScale : DEFAULTS.scaleMode;
  const STAGE = window.SlimStage.size(scaleMode, window.innerWidth, window.innerHeight);

  const THEMES = {
    red: { label: 'Красная', acc: '#C91D28', accText: '#FF6B73', accInk: '#FFFFFF', accSoft: 'rgba(201,29,40,.28)', onBg: '#3A1D1D', onBd: '#8A3333', onInk: '#FFFFFF' },
    teal: { label: 'Бирюзовая', acc: '#5EEAD4', accText: '#5EEAD4', accInk: '#06201C', accSoft: 'rgba(94,234,212,.16)', onBg: '#123A35', onBd: '#2E8F80', onInk: '#FFFFFF' },
    blue: { label: 'Синяя', acc: '#2F6FEB', accText: '#7DB0FF', accInk: '#FFFFFF', accSoft: 'rgba(47,111,235,.26)', onBg: '#16254A', onBd: '#3462B8', onInk: '#FFFFFF' }
  };
  const BUILTIN_BG = {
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
  const VPN_HOLD_MS = 650;   // удержание OK («Меню») в окне «Страна VPN» — в избранное (как долгое «Выкл. звук», outputs.HOLD_MS)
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
  // Ярлыки собственных приложений Slimhub («Кинотека», «Фотографии»): отключать можно, удалять нельзя.
  const isOwnApp = t => !!t && t.kind === 'app' && /^slimhub-/.test(t.target || '');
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
  const MODALS = ['keyTest', 'btReq', 'vcOpen', 'learn', 'outConfirm', 'confirm', 'cycleOpen', 'tileEdit', 'addOpen', 'vpnHelp', 'vpnPick', 'vexOpen', 'enOpen', 'enInfo', 'cityOpen', 'tzOpen', 'timeOpen', 'hwOpen', 'chOpen', 'kbOpen', 'btOpen', 'wifiOpen', 'stAsk', 'stOpen', 'bkAsk', 'bkOpen', 'cfOpen', 'usbAsk', 'flAsk', 'flOpen', 'shOpen', 'smartOpen', 'raidOpen', 'langOpen', 'powerOpen', 'ctOpen', 'side', 'settings'];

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

  class App extends Component {
    constructor(props) {
      super(props);
      this.idle = 0;
      const saved = (S.boot && S.boot.settings) || {};
      const base = clone(DEFAULTS);
      PERSIST.forEach(k => { if (saved[k] !== undefined) base[k] = saved[k]; });
      if (!window.SlimhubI18n.languages.some(l => l[0] === base.language)) base.language = '';
      if (!THEMES[base.theme]) base.theme = DEFAULTS.theme;
      if (!window.SlimStage.MODES.includes(base.scaleMode)) base.scaleMode = DEFAULTS.scaleMode;
      if (!['auto', 'always', 'off'].includes(base.osk)) base.osk = DEFAULTS.osk;
      base.keys = K.normalize(base.keys);
      // Прежняя опция «Удержание «Удалить»»: теперь удержание любой выбранной кнопки пульта «Закрыть приложение»
      if (saved.delHold && !base.keys.quit[0] && K.quitKeyOk(base.keys.del[0])) base.keys.quit[0] = base.keys.del[0] || null;
      if (!['menu', 'off', 'none'].includes(base.powerKey)) base.powerKey = DEFAULTS.powerKey;
      if (!['none', 'menu'].includes(base.cecPower)) base.cecPower = DEFAULTS.cecPower;
      ['cecRemote', 'cecControl', 'cecInput'].forEach(k => { base[k] = base[k] !== false; });
      base.pointerOff = Array.isArray(base.pointerOff) ? base.pointerOff.filter(x => typeof x === 'string') : [];
      base.keyRepeat = base.keyRepeat !== false;
      if (![300, 500, 800].includes(base.keyRepeatDelay)) base.keyRepeatDelay = DEFAULTS.keyRepeatDelay;
      if (![80, 150, 300].includes(base.keyRepeatRate)) base.keyRepeatRate = DEFAULTS.keyRepeatRate;
      base.kbLayouts = KB_LANGS.map(l => l[0]).filter(c => Array.isArray(base.kbLayouts) && base.kbLayouts.includes(c));
      if (!base.kbLayouts.length) base.kbLayouts = DEFAULTS.kbLayouts.slice();
      if (!(typeof base.energyPrice === 'number' && base.energyPrice >= 0 && base.energyPrice <= 1000)) base.energyPrice = DEFAULTS.energyPrice;
      if (typeof base.energyCurrency !== 'string' || !base.energyCurrency.trim()) base.energyCurrency = DEFAULTS.energyCurrency;
      // Прежние заводские ярлыки отдельных Jellyfin (8096) и Immich (2283) из install.sh: эти приложения теперь
      // ставятся через Runtipi и получают ярлыки сами. Убираем, только если адрес не меняли.
      const OBSOLETE = { im: 'http://localhost:2283', jw: 'http://localhost:8096' };
      base.tiles = (base.tiles || []).filter(t => !(OBSOLETE[t.id] && t.target === OBSOLETE[t.id]));
      // Ярлык «Кинотеатр» прежних версий запускал Jellyfin Desktop (Flatpak). Теперь это «Фильмотека» (slimhub-cinema):
      // заводскую команду меняем и показываем ярлык; свою команду пользователя не трогаем.
      base.tiles = base.tiles.map(t => (t.id === 'jf' && t.target === 'flatpak run org.jellyfin.JellyfinDesktop'
        ? Object.assign({}, t, { target: 'slimhub-cinema', sub: t.sub === 'Jellyfin Desktop' ? 'Jellyfin' : t.sub, visible: true }) : t));
      if (!Array.isArray(base.rtHidden)) base.rtHidden = [];
      // Заготовки (ph) появились в этой версии: установке со своими сохранёнными ярлыками добавляем их один раз
      // в начало списка. Удалённые пользователем после этого не возвращаются (phSeeded).
      if (Array.isArray(saved.tiles) && saved.phSeeded === undefined) {
        const ph = DEFAULTS.tiles.filter(t => t.ph && !base.tiles.some(x => x.id === t.id));
        base.tiles = [...clone(ph), ...base.tiles];
        base.phSeeded = true;
      }
      // Пример AdGuard Home появился позже остальных: добавляем один раз после «Музыки».
      if (Array.isArray(saved.tiles) && saved.agSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'ph-adguard' || /^rt:adguard:/.test(t.rt || ''))) {
          const at = base.tiles.findIndex(t => t.id === 'ph-navidrome');
          // стол — следующий свободный: 10-й мог уже достаться приложению пользователя
          const ag = { ...clone(DEFAULTS.tiles.find(t => t.id === 'ph-adguard')), ws: Math.max(9, ...base.tiles.map(t => t.ws || 0)) + 1 };
          base.tiles.splice(at < 0 ? base.tiles.length : at + 1, 0, ag);
        }
        base.agSeeded = true;
      }
      // Ярлык «Фотографии» (slimhub-photos) появился позже: установке со своими ярлыками добавляем его один раз.
      if (Array.isArray(saved.tiles) && saved.pfSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'pf' || t.target === 'slimhub-photos')) {
          const pf = clone(DEFAULTS.tiles.find(t => t.id === 'pf')), at = base.tiles.findIndex(t => t.id === 'jf');
          base.tiles.splice(at < 0 ? 0 : at + 1, 0, pf);
        }
        base.pfSeeded = true;
      }
      // Ярлык «Музыка» (slimhub-music) — так же, один раз; стол — следующий свободный: 11-й мог достаться другой программе.
      if (Array.isArray(saved.tiles) && saved.muSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'mu' || t.target === 'slimhub-music')) {
          const mu = { ...clone(DEFAULTS.tiles.find(t => t.id === 'mu')), ws: Math.max(10, ...base.tiles.map(t => t.ws || 0)) + 1 };
          const at = base.tiles.findIndex(t => t.id === 'pf' || t.target === 'slimhub-photos');
          base.tiles.splice(at < 0 ? 0 : at + 1, 0, mu);
        }
        base.muSeeded = true;
      }
      // Ярлык «SlimTube» (YouTube в лаунчере) появился позже: добавляем один раз после «Музыки», «Фотографий» или «Кинотеатра».
      if (Array.isArray(saved.tiles) && saved.ytSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'yt' || t.target === 'slimtube')) {
          const yt = clone(DEFAULTS.tiles.find(t => t.id === 'yt'));
          const at = Math.max(base.tiles.findIndex(t => t.id === 'mu'), base.tiles.findIndex(t => t.id === 'pf'), base.tiles.findIndex(t => t.id === 'jf'));
          base.tiles.splice(at < 0 ? 0 : at + 1, 0, yt);
        }
        base.ytSeeded = true;
      }
      this.state = {
        ...base,
        now: new Date(), openId: null, settings: false, side: false, sideClosing: false, tab: 'status', dimmed: false, preview: false, ci: 0,
        learn: null, osd: null, powerRemote: false,
        powerOpen: false, langOpen: false, kbOpen: false, chOpen: null, cityOpen: false, pwStatus: null,
        // дата и время сервера (sysclock.py): состояние, окно «Часовой пояс» (список и поиск), окно «Дата и время» (поля)
        clock: null, tzOpen: false, tzZones: null, tzErr: '', tzQ: '', timeOpen: false, tmD: '', tmM: '', tmY: '', tmH: '', tmMin: '', tmErr: '', tmBusy: false,
        // окно «Физическая клавиатура» (xkb.py): шаг list | add | variant | switch, выбор, список раскладок, поиск
        hwOpen: false, hwStep: 'list', hw: null, hwCat: null, hwCatLang: '', hwQ: '', hwPick: null, hwErr: '', hwBusy: false,
        // размер сцены в точках (stage.js): ширина и высота полотна для раскладки
        stageW: STAGE.w, stageH: STAGE.h, barTight: false,
        // окно «Новый ярлык»: вид (app — программа, url — веб-адрес, rt — скрытые приложения Runtipi) и поля
        addOpen: false, aKind: 'app', aSel: null, aName: '', aSub: '', aIcon: 'apps', aUrl: '', aMode: 'app', aErr: '', aDrop: false,
        confirm: null, confirmArg: null, confirmBack: null, toasts: [], vpnHelp: false, vpnPick: false, vexOpen: false, vex: null, enOpen: false, enInfo: false, smartOpen: false, keyTest: null, raidOpen: false, raidStep: 'home', raidInfo: null, raidSel: [], raidPlan: null, raidLevel: null, raidErr: '', raidTarget: null, raidForce: false, raidJob: null, raidRec: null, vpnLocs: null, vpnLocsErr: '', vpnPremium: 0, vpnLogin: null, vpnQ: '', ctOpen: false, setClosing: false, ctClosing: false,
        // окно «Сети Wi-Fi»: шаг list | pass | connecting | err, список сетей (null — ещё не получен), выбранная сеть и пароль
        wifiOpen: false, wifiStep: 'list', wifiNets: null, wifiScan: false, wifiRadio: true, wifiCur: null, wifiListErr: '', wifiSel: null, wifiPass: '', wifiErr: '', wifiCode: '',
        // окно «Bluetooth»: шаг list | code | connecting | err, устройства (null — ещё не получены), выбранное, код сопряжения
        btOpen: false, btStep: 'list', btDevs: null, btScan: false, btPower: true, btListErr: '', btSel: null, btErr: '', btPass: null, btConfirm: false,
        btAlias: null, btVisible: false,
        // запрос от устройства, которое само начало сопряжение (bt_agent.py): {id, mac, name, kind, type, passkey}
        btReq: null,
        outData: null, outGuard: null, outConfirm: null, cycleOpen: null,   // Настройки → Изображение и звук
        vcOpen: false, vc: null, vcStatus: null,   // голосовой поиск (voice.js)
        stats: null, containers: null, weather: null, music: null, apps: null, fault: 'none',
        enPriceText: null,   // поле «Цена за 1 кВт·ч», пока его правят (null — показывается energyPrice)
        tileEdit: null, eName: '', eSub: '', eIcon: 'apps', eMode: 'app', eTarget: '', eErr: ''   // окно «Ярлык»
      };
      this.rtMissing = {};   // id ярлыка Runtipi → когда приложение пропало из Docker (мс)
      this.stageRef = null;
      this.focusMem = {};   // окно (или 'main') → { el, pt }: где был фокус, куда вернуть
    }

    // ---------- окна и фокус ----------
    topModal(s = this.state) { return MODALS.find(k => s[k]) || null; }
    modalRoot(name) {
      if (!this.stageRef) return null;
      return name ? this.stageRef.querySelector('[data-modal="' + name + '"]') : this.stageRef;
    }
    // С какого элемента начинать в окне: если в нём выбирают (радио-кнопки, вкладки, «пилюли»), то с выбранного сейчас,
    // иначе с data-autofocus.
    prefEl(root) {
      return root.querySelector('[role="radio"][aria-checked="true"],[role="tab"][aria-selected="true"],.pill.on') || root.querySelector('[data-autofocus]');
    }
    // Фокус в окно name: на запомненный элемент, если исчез — на ближайший к его месту, иначе на первый.
    // Для главного экрана (name = null) только возврат на запомненное: без фокуса там работает карусель.
    restoreFocus(name) {
      const root = this.modalRoot(name);
      if (!root) return;
      const mem = this.focusMem[name || 'main'];
      const els = visibleFocusables(root);
      if (mem && mem.el.isConnected && els.includes(mem.el)) return focusEl(mem.el);
      if (!name) return;
      const pref = els.length ? this.prefEl(root) : null;
      const el = mem ? nearestTo(els, mem.pt) : (pref && els.includes(pref) ? pref : els[0]);
      if (el) focusEl(el);
    }
    onFocusIn(e) {
      // фокус на кнопках вверху/внизу гасит выделенный ярлык — это делает CSS (:has([data-zone]:focus)), по реальному фокусу
      // сетка: выделение следует за фокусом (Tab, мышь, стрелки)
      if (e.target.matches && e.target.matches('[data-nav-index]')) {
        const i = Number(e.target.getAttribute('data-nav-index'));
        if (Number.isFinite(i) && i !== this.state.ci) this.setState({ ci: i });
      }
      const top = this.topModal(), root = this.modalRoot(top);
      if (root && root.contains(e.target) && e.target !== root)
        this.focusMem[top || 'main'] = { el: e.target, pt: center(e.target.getBoundingClientRect()) };
      this.liftSoon();
    }
    // Окно с полем ввода поднимается над экранной клавиатурой (slimhub-osk сообщает высоту событием «osk» — долю высоты
    // экрана) и плавно опускается, когда клавиатура скрыта. Сдвиг — свойство translate: оно не мешает анимации появления
    // окна; время и кривая те же, что у окон. Размеры считаются в единицах сцены (offset*), поэтому масштаб не важен.
    liftSoon() {
      cancelAnimationFrame(this.liftR);
      this.liftR = requestAnimationFrame(() => this.liftModals());
    }
    liftModals() {
      const f = document.activeElement, frac = this.oskFrac || 0;
      const field = f && f.matches && f.matches('input, textarea, [contenteditable="true"]') ? f : null;
      const calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      document.querySelectorAll('[data-modal] [role="dialog"]').forEach(d => {
        let y = 0;
        const ov = d.offsetParent;
        if (field && frac > 0 && ov && d.contains(field)) {
          const r = ov.getBoundingClientRect(), k = r.height / (ov.offsetHeight || 1) || 1;
          const kbTop = (window.innerHeight * (1 - frac) - r.top) / k;   // верх клавиатуры в единицах сцены
          const top = d.offsetTop, bottom = top + d.offsetHeight;
          y = Math.max(Math.min(0, kbTop - 16 - bottom), 16 - top);   // над клавиатурой, но не выше края экрана
        }
        const v = y ? '0 ' + Math.round(y) + 'px' : '';
        if ((d.style.translate || '') === v) return;
        d.style.transition = calm ? 'none' : 'translate .3s cubic-bezier(.2,.8,.2,1)';
        d.style.translate = v;
      });
    }
    // На главном экране снятие фокуса (возврат к ярлыкам) — забыть кнопку, чтобы после окна не вернуться на неё.
    onFocusOut(e) {
      this.liftSoon();
      // Кнопка закрывающегося окна при удалении тоже даёт focusout — её не считаем.
      const t = e.target;
      if (!e.relatedTarget && !this.topModal() && t.isConnected && !t.closest('[data-modal]')) delete this.focusMem.main;
    }
    cancelConfirm() {
      this.setState({ confirm: null, confirmArg: null, confirmBack: null, powerOpen: this.state.confirmBack === 'power' });
    }
    // Home / «Домой»: вернуться на главный экран и поставить фокус на ярлыки. sway забирает клавишу себе
    // (переключает на стол 1), поэтому сюда это приходит событием «home» из D-Bus; в браузере (демо) — обычной клавишей.
    // Home всегда ведёт на главный экран к выбранному (центральному) ярлыку: все окна закрываются сразу и без
    // сохранения, как «Назад». Идущая операция RAID при этом продолжается — окно RAID покажет её, если открыть снова.
    goHome() {
      this.wake();
      clearInterval(this.raidTimer); this.raidTimer = null;
      window.SlimhubBackup.stop(this);   // копирование идёт в помощнике и не прерывается
      window.SlimhubStorage.stop(this);  // подключение и сканирование идут в помощнике и в Jellyfin
      window.SlimhubShares.stop(this);
      window.SlimhubFiles.stop(this);    // начатое копирование файлов продолжается
      if (this.state.vcOpen) window.SlimhubVoice.close(this, true);   // запись, поиск и видео с YouTube останавливаются
      this.stopVpnLogin();
      if (this.state.wifiOpen) this.closeWifi();
      if (this.state.btOpen) this.closeBt();
      delete this.focusMem.main;   // не возвращаться на кнопку вверху/внизу, с которой открывали окно
      this.setState({
        openId: null,   // демо: заглушка приложения
        learn: null, powerRemote: false,
        confirm: null, confirmArg: null, confirmBack: null, tileEdit: null, addOpen: false, aDrop: false,
        vcOpen: false, vc: null, vpnHelp: false, vpnLogin: null, vpnPick: false, vexOpen: false, vex: null, enOpen: false, enInfo: false, enPriceText: null, smartOpen: false, raidOpen: false, bkOpen: false, bkAsk: false, stOpen: false, stAsk: false, shOpen: false, usbAsk: null, flAsk: false, flOpen: false, fl: null, cfOpen: false, cf: null, langOpen: false, kbOpen: false, chOpen: null, cityOpen: false, powerOpen: false,
        tzOpen: false, timeOpen: false, hwOpen: false,
        ctOpen: false, ctClosing: false, settings: false, side: false, setClosing: false
      }, () => this.focusTiles());
    }
    focusTiles() {
      const stage = this.stageRef;
      if (!stage) return;
      const ae = document.activeElement;
      // фокус на выбранном ярлыке: в карусели и списке он в центре, в сетке — выделенный (roving tabindex)
      const i = this.ciNow || 0;
      const t = stage.querySelector('[data-tile-index="' + i + '"], [data-nav-index="' + i + '"]');
      if (t) { focusEl(t); return; }
      if (ae && ae.dataset && ae.dataset.zone) { ae.blur(); delete this.focusMem.main; }
    }
    // «Назад» — на уровень ниже. true, если что-то закрыто.
    back() {
      const s = this.state;
      if (s.btReq) { this.btAnswer(false); return true; }   // «Назад» на запросе устройства — отклонить
      if (s.vcOpen) { window.SlimhubVoice.back(this); return true; }
      if (s.learn) { this.setState({ learn: null }); return true; }
      if (s.outConfirm) { this.outConfirmAnswer(false); return true; }   // «Назад» — как «Отмена»: откат
      if (s.confirm) { this.cancelConfirm(); return true; }
      if (s.cycleOpen) { this.setState({ cycleOpen: null }); return true; }
      if (s.tileEdit) { this.setState({ tileEdit: null }); return true; }   // без сохранения
      if (s.addOpen && s.aDrop) { this.closeDrop(); return true; }       // сначала закрыть список программ
      if (s.addOpen) { this.setState({ addOpen: false }); return true; }    // без добавления
      if (s.vpnHelp) { this.closeVpnHelp(); return true; }
      if (s.vpnPick) { this.setState({ vpnPick: false }); return true; }
      if (s.enOpen) { this.cancelEnPrice(); return true; }
      if (s.enInfo) { this.setState({ enInfo: false }); return true; }
      if (s.cityOpen) { this.cancelCity(); return true; }
      if (s.tzOpen) { this.setState({ tzOpen: false }); return true; }
      if (s.timeOpen) { this.setState({ timeOpen: false }); return true; }
      if (s.hwOpen) { this.hwBack(); return true; }
      if (s.chOpen) { this.setState({ chOpen: null }); return true; }
      if (s.kbOpen) { this.setState({ kbOpen: false }); return true; }
      if (s.wifiOpen) { this.wifiBack(); return true; }   // с пароля и ошибки — к списку, со списка — закрыть
      if (s.btOpen) { this.btBack(); return true; }       // с кода, подключения и ошибки — к списку, со списка — закрыть
      if (s.stOpen) { window.SlimhubStorage.back(this); return true; }
      if (s.bkOpen) { window.SlimhubBackup.back(this); return true; }
      if (s.cfOpen) { window.SlimhubConflicts.back(this); return true; }
      if (s.usbAsk || s.flOpen) { window.SlimhubFiles.back(this); return true; }
      if (s.shOpen) { window.SlimhubShares.back(this); return true; }
      if (s.vexOpen) { window.SlimhubVpnEx.back(this); return true; }
      if (s.smartOpen) { this.setState({ smartOpen: false }); return true; }
      if (s.raidOpen) { this.raidBack(); return true; }
      if (s.langOpen) { this.setState({ langOpen: false }); return true; }
      if (s.powerOpen) { this.setState({ powerOpen: false }); return true; }
      if (s.ctOpen) { this.toggleCt(); return true; }
      if (s.side) { this.closeSide(); return true; }
      if (s.settings) {
        // Из настроек вкладки «Назад» сначала возвращает к её названию в ряду вкладок, оттуда — закрывает меню
        const dlg = document.querySelector('[data-modal="settings"]'), ae = document.activeElement;
        const tab = dlg && dlg.querySelector('[role="tab"].on');
        if (tab && ae && ae !== tab && dlg.contains(ae) && ae.getAttribute('role') !== 'tab') {
          tab.focus();
          tab.scrollIntoView({ block: 'nearest', inline: 'nearest' });
          const body = dlg.querySelector('.sbody');
          if (body) body.scrollTop = 0;
          return true;
        }
        // из списка разделов — обратно в боковую панель, откуда пришли
        if (this.fromSide) { delete this.focusMem.side; this.setState({ settings: false, side: true }); }
        else this.closeSettings();
        return true;
      }
      if (s.openId) { this.setState({ openId: null }); return true; }
      // главный экран: с кнопок вверху и внизу — обратно к ярлыкам
      const ae = document.activeElement;
      if (ae && ae.dataset && ae.dataset.zone) { this.focusTiles(); return true; }
      return false;
    }

    // ---------- жизненный цикл ----------
    componentDidMount() {
      window.__slimhubApp = this;   // files.js: долгое OK и листание снимков
      window.__slimhubStage = (w, h) => this.setState({ stageW: w, stageH: h });
      this.timer = setInterval(() => {
        this.idle += 1;
        const s = this.state;
        const next = { now: new Date() };
        if (s.dimAfter > 0 && this.idle >= s.dimAfter && !s.dimmed && !s.confirm) next.dimmed = true;
        this.setState(next);
      }, 1000);
      S.on('stats', d => {
        // Появился новый диск для замены в деградировавшем RAID — сказать один раз, пока такой диск не пропадёт
        const rp = d && d.raid && d.raid.replace > 0;
        if (rp && !this.raidNotified) this.notify(T('Найден новый диск: его можно добавить в RAID (Настройки → Диски и копии → Диски и RAID)'));
        this.raidNotified = !!rp;
        // Новая проблема с диском — сказать один раз; постоянно она видна в нижней строке и в «Требует внимания»
        const bad = ((d && d.smart && d.smart.disks) || []).flatMap(x => x.problems.map(p => x.name + ':' + p.code));
        const added = d && d.stores && d.stores.added;
        if (added && this.stAdded !== added.id) {
          this.stAdded = added.id;
          if (!this.state.stOpen) this.notify(T('Медиатека «{x}» добавлена в Фильмотеку', { x: added.name }));
        }
        const known = this.smartKnown || new Set();
        if (bad.some(k => !known.has(k))) this.notify(T('Проблема с диском: подробности в Настройки → Диски и копии → Диски и RAID'));
        this.smartKnown = new Set(bad);
        // VPN «подключён», но данные через туннель не идут (служба переподключила и не помогло): сказать один раз,
        // а когда связь вернётся — сообщить об этом
        const dead = !!(d && d.vpn && d.vpn.tunnel === 'dead');
        if (dead && !this.vpnDead) this.notify(T('VPN подключён, но интернета через него нет. Выключите VPN или выберите другое место.'));
        if (!dead && this.vpnDead && d && d.vpn && d.vpn.state === 'connected') this.notify(T('Связь через VPN восстановлена'));
        this.vpnDead = dead;
        this.setState({ stats: d }, () => { window.SlimhubFiles.stats(this, d); this.vpnSync(); });   // USB-диск, копирование; место VPN
        // Список мест VPN нужен и без окна выбора: по нему служебное «FRANKFURT» становится «Германия, Frankfurt»
        if (d && d.vpn && d.vpn.logged_in && !this.vpnLocsAsked) { this.vpnLocsAsked = true; this.loadVpnLocs(); }
      });
      S.on('containers', d => { this.trackDown(d); this.setState({ containers: d }); this.syncRuntipi(d); });
      S.on('weather', d => this.setState({ weather: d }));
      S.on('music', d => this.setState({ music: d }));   // что играет в «Музыке»; null — ничего
      S.on('btReq', d => {
        const r = (d && d.req) || null;
        this.setState({ btReq: r });
        if (r) this.wake();   // запрос пришёл, пока работала заставка или экран был выключен
      });
      S.on('wake', () => this.wake());
      S.on('filePlayed', d => window.SlimhubFiles.played(this, d));   // плеер, запущенный из «Файлов», закрылся
      S.on('voice', d => window.SlimhubVoice.event(this, d));   // голосовой поиск: состояние, громкость, картинки, кнопка
      S.on('voiceLevel', d => window.SlimhubVoice.level(this, d));
      S.on('voiceImg', d => window.SlimhubVoice.images(this, d));
      S.on('voicePlayed', d => window.SlimhubVoice.played(this, d));
      S.on('voiceKey', d => window.SlimhubVoice.press(this, d && d.key));
      S.on('outputs', d => {   // выход подключён или отключён; откат картинки без подтверждения
        this.setState({ outData: d });
        if (d && d.reverted) { this.outConfirmStop(); this.notify(T('Настройки выходов возвращены')); }
      });
      S.on('storages', () => { this.wake(); window.SlimhubStorage.open(this, 'lib'); });   // Фильмотека: «Добавить хранилище»
      S.on('home', () => { if (this.state.keyTest) this.keyTestSeen('Home'); else this.goHome(); });   // Home/«Домой» (sway → D-Bus → лаунчер)
      S.on('notify', d => this.notify(d && d.text ? d.text : String(d)));
      S.on('power', () => { if (this.state.keyTest) this.keyTestSeen('Power'); else this.remotePower(); });   // кнопка питания (sway → D-Bus)
      S.on('tvPower', () => { if (this.state.keyTest) this.keyTestSeen('Power'); else this.tvPower(); });   // питание на пульте ТВ (CEC)
      S.on('osk', d => { this.oskFrac = (d && d.h) || 0; this.liftSoon(); });   // высота экранной клавиатуры (slimhub-osk → D-Bus)
      // Клавишу Menu окно забирает до WebKit (app.py, on_key_capture) и присылает сюда: так же, как нажатую в странице.
      S.on('menukey', () => this.onKey({ key: 'ContextMenu', code: 'ContextMenu', keyCode: 93, repeat: false, target: document.activeElement || document.body, preventDefault() {}, stopPropagation() {} }));
      S.on('menukeyUp', () => this.vpnMenuUp());   // отпускание той же клавиши (удержание «Меню» в окне «Страна VPN»)
      this.onKeyBound = e => this.onKey(e);
      this.wakeBound = () => this.wake();
      document.addEventListener('keydown', this.onKeyBound);
      this.onKeyUpBound = e => { const a = K.actionOf(this.state.keys, e); if (a === 'menu') this.vpnMenuUp(); };
      document.addEventListener('keyup', this.onKeyUpBound);
      this.onFocusInBound = e => this.onFocusIn(e);
      document.addEventListener('focusin', this.onFocusInBound);
      this.onFocusOutBound = e => this.onFocusOut(e);
      document.addEventListener('focusout', this.onFocusOutBound);
      // Кнопка «Назад» мыши и аэромыши-пульта (button 3).
      this.onMouseBackBound = e => {
        if (e.button !== 3) return;
        e.preventDefault();
        if (e.type === 'mouseup') { this.wake(); this.back(); }
      };
      window.addEventListener('mousedown', this.onMouseBackBound);
      window.addEventListener('mouseup', this.onMouseBackBound);
      // Нажатая мышью кнопка получает фокус — от неё и продолжают стрелки (WebKit на части платформ кнопки
      // по клику не фокусирует, и стрелка пошла бы от прежнего, давно покинутого элемента).
      this.onPointerFocusBound = e => {
        if (e.button !== 0) return;
        const el = e.target.closest && e.target.closest(FOCUSABLE);
        if (el && el !== document.activeElement && this.stageRef && this.stageRef.contains(el)) el.focus({ preventScroll: true });
      };
      window.addEventListener('pointerdown', this.onPointerFocusBound);
      window.addEventListener('pointermove', this.wakeBound, { passive: true });
      window.addEventListener('pointerdown', this.wakeBound, { passive: true });
      // Клик мышью в пустое место главного экрана снимает фокус с кнопки вверху/внизу: WebKitGTK сам его не снимает,
      // и стрелки продолжали бы ходить по кнопкам, а выделенный ярлык оставался погашенным.
      this.onPointerEmptyBound = e => {
        if (e.button !== 0 || this.topModal()) return;
        const ae = document.activeElement;
        if (!ae || !ae.dataset || !ae.dataset.zone) return;
        if (e.target.closest && e.target.closest('button,input,a,[tabindex]')) return;
        ae.blur(); delete this.focusMem.main;
      };
      window.addEventListener('pointerdown', this.onPointerEmptyBound);
      window.addEventListener('focus', this.wakeBound);
      S.call('setIdle', { screenOff: this.state.screenOff });
      this.syncPreload();
      window.SlimhubVoice.sync(this);
      this.refreshWeather();
      this.weatherTimer = setInterval(() => this.refreshWeather(), 30 * 60 * 1000);
    }
    componentWillUnmount() {
      clearInterval(this.timer); clearInterval(this.weatherTimer); clearInterval(this.raidTimer); clearInterval(this.bkTimer); clearInterval(this.vpnLoginTimer);
      clearTimeout(this.pv); clearTimeout(this.saveT); clearTimeout(this.wT); clearTimeout(this.preT);
      if (this.state.keyTest) this.closeKeyTest();
      document.removeEventListener('keydown', this.onKeyBound);
      document.removeEventListener('keyup', this.onKeyUpBound);
      document.removeEventListener('focusin', this.onFocusInBound);
      document.removeEventListener('focusout', this.onFocusOutBound);
      window.removeEventListener('mousedown', this.onMouseBackBound);
      window.removeEventListener('mouseup', this.onMouseBackBound);
      window.removeEventListener('pointerdown', this.onPointerFocusBound);
      window.removeEventListener('pointerdown', this.onPointerEmptyBound);
    }
    componentDidUpdate(prev, prevState) {
      const s = this.state;
      if (this.oskFrac) this.liftSoon();   // окно могло открыться или смениться, пока клавиатура на экране
      if (PERSIST.some(k => prevState[k] !== s[k])) {
        clearTimeout(this.saveT);
        this.saveT = setTimeout(() => {
          const out = {};
          PERSIST.forEach(k => { out[k] = this.state[k]; });
          S.call('saveSettings', out).then(r => {
            if (r && r.ok === false) this.notify(T('Настройки не сохранены: {err}', { err: r.error }));
            else if (r && r.quit && r.quit.ok === false && r.quit.error) this.notify(T('Закрыть приложение') + ': ' + r.quit.error);   // привязка кнопки пульта в sway не прошла
            else if (r && r.cec && r.cec.ok === false) this.notify('HDMI-CEC: ' + r.cec.error);
          });
        }, 400);
      }
      // Полные подписи нижней строки не помещаются в одну строку — переходим на короткие (меряем скрытую полную копию)
      if (this.barRef && this.barProbe) {
        const tight = this.barProbe.offsetWidth > this.barRef.clientWidth;
        if (tight !== !!s.barTight) this.setState({ barTight: tight });
      }
      if (prevState.screenOff !== s.screenOff) S.call('setIdle', { screenOff: s.screenOff });
      if (prevState.preload !== s.preload || prevState.tiles !== s.tiles) {
        clearTimeout(this.preT);
        this.preT = setTimeout(() => this.syncPreload(), 1500);
      }
      if (prevState.tiles !== s.tiles || prevState.language !== s.language) window.SlimhubVoice.sync(this);
      if (prevState.scaleMode !== s.scaleMode) { scaleMode = s.scaleMode; fit(); }
      if (prevState.city !== s.city || prevState.units !== s.units) {
        clearTimeout(this.wT);
        this.wT = setTimeout(() => this.refreshWeather(), prevState.city !== s.city ? 1500 : 100);
      }
      // Фокус для пульта и клавиатуры. Открылось окно поверх — первая кнопка нового окна (сразу, без задержки,
      // чтобы Enter не попал в кнопку под окном). Закрылось — фокус туда, где он был в окне ниже.
      // Фокус потерян внутри окна (кнопка исчезла, сменилась вкладка) — на ближайшую к прежнему месту.
      const prevTop = this.topModal(prevState), top = this.topModal();
      MODALS.forEach(k => { if (prevState[k] && !s[k]) delete this.focusMem[k]; });   // закрытое окно забывает фокус
      if (prevTop !== top) {
        if (top && (!prevTop || MODALS.indexOf(top) < MODALS.indexOf(prevTop))) {
          delete this.focusMem[top];
          // первая кнопка окна или его главное поле (data-autofocus: адрес, выбор программы)
          const root = this.modalRoot(top), els = root ? visibleFocusables(root) : [];
          const pref = root && this.prefEl(root);
          if (pref && els.includes(pref)) focusEl(pref);
          else if (els.length) focusEl(els[0]);
        } else this.restoreFocus(top);
      } else if (top) {
        const root = this.modalRoot(top), ae = document.activeElement;
        if (root && !(ae && ae !== root && root.contains(ae))) this.restoreFocus(top);
      }
      // мастер RAID: на каждом шаге фокус сразу на кнопке продолжения
      if (s.raidOpen && prevState.raidOpen && s.raidStep !== prevState.raidStep) this.raidFocus();
      // Настройки → Пульт и ввод: список указателей для «Аэромышь» (при каждом открытии вкладки)
      if (s.settings && s.tab === 'input' && !(prevState.settings && prevState.tab === 'input')) { this.ptrLoad(); window.SlimhubVoice.load(this); }
      // Настройки → Система: часы сервера; Пульт и ввод: выбранные раскладки физической клавиатуры
      if (s.settings && s.tab === 'system' && !(prevState.settings && prevState.tab === 'system')) this.clockLoad();
      if (s.settings && s.tab === 'input' && !(prevState.settings && prevState.tab === 'input')) this.hwLoad();
      // Настройки → Изображение и звук: список выходов, пока вкладка открыта — раз в 4 с (Bluetooth подключили, выход звука сменился)
      const outOn = !!(s.settings && s.tab === 'av');
      if (outOn && !this.outTimer) { this.outLoad(); this.pwLoad(); this.outTimer = setInterval(() => this.outLoad(), 4000); }
      if (!outOn && this.outTimer) { clearInterval(this.outTimer); this.outTimer = null; }
      // окно «Новый ярлык» → «Программа»: список установленных программ (один раз за запуск лаунчера)
      if (s.addOpen && s.aKind === 'app' && !(prevState.addOpen && prevState.aKind === 'app') && !s.apps) this.loadApps();
    }

    refreshWeather() {
      const s = this.state;
      if (!s.city || !s.city.trim()) return;
      S.call('weather', { city: s.city.trim(), units: s.units });
    }
    // Переключатель языка (Настройки → Система → «Язык интерфейса», окно выбора): интерфейс перерисовывается сразу, язык сохраняется в settings.json,
    // ядро Python переключает свои сообщения и название погоды.
    setLang(code) {
      this.setState({ langOpen: false });
      if (code === window.SlimhubI18n.lang && this.state.language === code) return;
      window.SlimhubI18n.set(code);
      // названия избранных мест VPN для быстрого меню (оно вне лаунчера и стран не переводит) — на новом языке
      this.setState(s => ({ language: code, vpnFav: (s.vpnFav || []).map(f => ({ ...f, label: vpnName(f) })) }));
      S.call('setLanguage', { language: code }).then(() => this.refreshWeather());
      this.notify(T('Язык: {name}', { name: (window.SlimhubI18n.languages.find(l => l[0] === code) || [code, code])[1] }));
    }
    loadApps() {
      S.call('listApps', {}).then(r => this.setState({ apps: r && r.ok ? r.apps : [] }));
    }

    // ---------- действия из прототипа ----------
    wake() { this.idle = 0; if (this.state.dimmed && !this.state.preview) this.setState({ dimmed: false }); }
    openSettings(tab) {
      const fromSide = this.state.side || (this.state.settings && this.fromSide);
      this.fromSide = !!fromSide;
      delete this.focusMem.settings;
      this.setState({ side: false, sideClosing: false, settings: true, tab, ctOpen: false, ctClosing: false });
    }
    closeSide() {
      if (!this.state.side || this.state.sideClosing) return;
      delete this.focusMem.main;
      this.setState({ sideClosing: true });
      setTimeout(() => {
        if (!this.state.sideClosing) return;      // за это время открыли настройки
        this.setState({ side: false, sideClosing: false }, () => { const m = this.topModal(); if (!m || m === 'ctOpen') this.focusTiles(); });
      }, 300);
    }
    // Из списка разделов — к первому пункту открытого раздела
    enterSection() {
      const root = this.modalRoot('settings'), col = root && root.querySelector('[data-col="c0"]');
      const el = col && visibleFocusables(col)[0];
      if (el) focusEl(el);
    }
    closeSettings() {
      this.closeSide();
      if (!this.state.settings || this.state.setClosing) return;
      this.setState({ setClosing: true });
      setTimeout(() => {
        delete this.focusMem.main;   // не возвращаться на кнопку настроек: фокус — на ярлыки
        this.setState({ settings: false, setClosing: false }, () => this.focusTiles());
      }, 300);
    }
    toggleCt() {
      if (this.state.ctClosing) return;
      if (!this.state.ctOpen) {
        if (this.state.settings || this.state.side) this.closeSettings();   // список открывается на главном экране, а не поверх настроек
        return this.setState({ ctOpen: true });
      }
      this.setState({ ctClosing: true });
      setTimeout(() => this.setState({ ctOpen: false, ctClosing: false }), 300);
    }
    // Когда контейнер (или весь Runtipi, ключ '#rt') впервые увиден остановленным. Предупреждение — только через
    // DOWN_GRACE: при загрузке сервера и обновлении приложений контейнеры ненадолго останавливаются сами.
    trackDown(d) {
      const now = Date.now(), was = this.downAt || {}, at = {};
      if (d && d.runtipiDown) at['#rt'] = was['#rt'] || now;
      ((d && d.ok && d.list) || []).filter(c => c.state === 'down').forEach(c => { at[c.name] = was[c.name] || now; });
      this.downAt = at;
    }
    // Ярлыки приложений Runtipi: появились в Docker — добавить, пропали больше чем на минуту — убрать
    // (обновление приложения пересоздаёт контейнеры, и на несколько секунд их нет). Сменился порт — обновить адрес.
    // Удалённые пользователем (rtHidden) не возвращаются, пока приложение установлено; после удаления
    // приложения из Runtipi отметка снимается, и при новой установке ярлык появится снова.
    syncRuntipi(d) {
      if (!d || !d.ok || !Array.isArray(d.runtipi)) return;   // Docker недоступен — ничего не трогаем
      const s = this.state, now = Date.now(), GRACE = 60000;
      const byId = new Map(d.runtipi.map(a => ['rt:' + a.urn, a]));
      let tiles = s.tiles, changed = false;
      const added = [];
      tiles = tiles.filter(t => {
        if (!t.rt) return true;
        if (byId.has(t.id)) { delete this.rtMissing[t.id]; return true; }
        const since = this.rtMissing[t.id] || (this.rtMissing[t.id] = now);
        if (now - since < GRACE) return true;
        delete this.rtMissing[t.id]; changed = true;
        return false;
      });
      // сколько установленных приложений каждого вида (одинаковые виды различаются по имени приложения)
      const kinds = {};
      d.runtipi.forEach(a => { const k = I.appIcon(a.id, a.categories); kinds[k] = (kinds[k] || 0) + 1; });
      const auto = a => autoTile(a, kinds[I.appIcon(a.id, a.categories)]);
      tiles = tiles.map(t => {
        const a = t.rt && byId.get(t.id);
        if (!a) return t;
        let n = t;
        if (a.url && t.target !== a.url) n = { ...n, target: a.url };
        // Не правленный вручную ярлык (edited) всегда соответствует приложению: значок, название, подпись.
        // Так обновляются и ярлыки прошлых версий (значок «Приложения», английское описание из магазина).
        if (!t.edited) {
          const f = auto(a);
          if (f.icon !== t.icon || f.name !== t.name || f.sub !== t.sub) n = { ...n, ...f };
        }
        if (n !== t) changed = true;
        return n;
      });
      let ws = this.nextWs();
      for (const [id, a] of byId) {
        if (!a.url || tiles.some(t => t.id === id) || s.rtHidden.includes(id)) continue;
        const t = { id, rt: a.urn, ...auto(a), kind: 'url', mode: 'app', ws: ws++, visible: true, target: a.url };
        tiles = placeTile(tiles, t, a.id);
        added.push(t.name); changed = true;
      }
      // Заготовка приложения, которое уже установлено (его ярлык есть или удалён пользователем), больше не нужна.
      const installed = new Set(d.runtipi.map(a => a.id));
      const before = tiles.length;
      tiles = tiles.filter(t => !(t.ph && installed.has(t.ph) && (tiles.some(x => x.rt && x.rt.split(':')[0] === t.ph) || s.rtHidden.some(h => h.startsWith('rt:' + t.ph + ':')))));
      if (tiles.length !== before) changed = true;
      // отметку «удалён пользователем» снимаем тоже после минуты отсутствия: при обновлении приложения она должна выжить
      const hidden = s.rtHidden.filter(id => {
        if (byId.has(id)) { delete this.rtMissing[id]; return true; }
        const since = this.rtMissing[id] || (this.rtMissing[id] = now);
        if (now - since < GRACE) return true;
        delete this.rtMissing[id];
        return false;
      });
      if (changed || hidden.length !== s.rtHidden.length) {
        this.setState({ ...(changed ? { tiles } : {}), ...(hidden.length !== s.rtHidden.length ? { rtHidden: hidden } : {}) });
      }
      if (added.length) this.notify(added.length === 1 ? T('Добавлен ярлык «{name}»', { name: added[0] }) : T('Добавлены ярлыки: {list}', { list: added.join(', ') }));
    }
    notify(text) {
      const id = (this.toastId = (this.toastId || 0) + 1);
      let list = this.state.toasts;
      let slot = [0, 1, 2, 3].find(k => !list.some(t => t.slot === k));
      if (slot === undefined) { slot = list[0].slot; list = list.slice(1); }
      this.setState({ toasts: [...list, { id, text, out: false, slot }] });
      setTimeout(() => this.setState({ toasts: this.state.toasts.map(t => (t.id === id ? { ...t, out: true } : t)) }), 3500);
      setTimeout(() => this.setState({ toasts: this.state.toasts.filter(t => t.id !== id) }), 3900);
    }
    openTile(id) {
      const t = this.state.tiles.find(x => x.id === id);
      if (!t) return;
      if (t.kind === 'app' && t.target === 'slimtube') return window.SlimhubVoice.tube(this);   // экран в самом лаунчере
      if (!S.native) { this.setState({ openId: id }); return; }  // демо: экран-заглушка из прототипа
      const browserWs = (S.boot.config && S.boot.config.browserWorkspace) || 2;
      S.call('open', { tile: t, browserWorkspace: browserWs }).then(r => {
        if (!r || !r.ok) this.notify(T('Не удалось открыть «{name}»: {err}', { name: T(t.name), err: (r && r.error) || T('ошибка') }));
      });
    }
    // Улучшение быстродействия: уровень и ярлыки главного экрана — ядру (preload.py решает, что готовить заранее).
    syncPreload() {
      if (!S.native) return;
      const tiles = this.state.tiles.filter(t => t.visible !== false)
        .map(t => ({ id: t.id, name: T(t.name), kind: t.kind, mode: t.mode, target: t.target, ws: t.ws, ph: t.ph || null }));
      S.call('preload', { level: this.state.preload, tiles });
    }
    nextWs() { return Math.max(3, ...this.state.tiles.map(t => t.ws || 0)) + 1; }
    // ---------- окно «Новый ярлык»: программа, веб-адрес, скрытые приложения Runtipi ----------
    openAdd(kind) {
      this.idle = 0;
      this.setState({ addOpen: true, aSel: null, aName: '', aSub: '', aUrl: '', aMode: 'app', aErr: '', ...this.addKindState(kind || 'app') });
    }
    // Список программ закрыт: фокус на поле выбора, Enter (OK на пульте) раскрывает список.
    addKindState(kind) { return { aKind: kind, aIcon: kind === 'url' ? 'link' : 'apps', aSel: null, aName: '', aSub: '', aErr: '', aDrop: false }; }
    // Выбор программы заполняет название, описание и значок (их можно поправить) и закрывает список.
    pickApp(a) { this.setState({ aSel: a.target, aName: a.name, aSub: a.sub || '', aIcon: a.icon || 'apps', aErr: '' }); this.closeDrop(); }
    // Открыть список программ: фокус на выбранную программу, иначе на первую.
    openDrop() {
      this.setState({ aDrop: true }, () => {
        const root = this.modalRoot('addOpen');
        const b = root && (root.querySelector('[data-ddi].on') || root.querySelector('[data-ddi]'));
        if (b) focusEl(b);
      });
    }
    // Закрыть список программ и вернуть фокус на поле выбора (выбранная строка исчезает вместе со списком).
    closeDrop() {
      this.setState({ aDrop: false }, () => {
        const b = this.modalRoot('addOpen') && this.modalRoot('addOpen').querySelector('[data-drop]');
        if (b) focusEl(b);
      });
    }
    // Скрытые приложения Runtipi: установлены, но ярлык удалён пользователем (rtHidden).
    hiddenRuntipi() {
      const d = this.state.containers;
      const list = d && d.ok && Array.isArray(d.runtipi) ? d.runtipi : [];
      return list.filter(a => this.state.rtHidden.includes('rt:' + a.urn));
    }
    restoreRuntipi(a) {
      const id = 'rt:' + a.urn;
      this.setState({ rtHidden: this.state.rtHidden.filter(x => x !== id) });
      setTimeout(() => this.syncRuntipi(this.state.containers), 0);   // ярлык создаётся заново по правилам
      if (!a.url) this.notify(T('«{name}» не запущено — ярлык появится после запуска', { name: a.name }));
      if (this.hiddenRuntipi().length <= 1) this.setState({ addOpen: false });
    }
    addConfirm() {
      const s = this.state, name = s.aName.trim();
      if (s.aKind === 'app' && !s.aSel) return this.setState({ aErr: T('Выберите программу') });
      if (!name) return this.setState({ aErr: T('Введите название') });
      let t;
      if (s.aKind === 'app') {
        t = { id: 'u' + Date.now(), name, sub: s.aSub.trim(), kind: 'app', icon: s.aIcon, ws: this.nextWs(), visible: true, target: s.aSel };
      } else {
        const url = s.aUrl.trim();
        if (!/^https?:\/\/\S+$/.test(url)) return this.setState({ aErr: T('Адрес должен начинаться с http:// или https://') });
        const bws = (S.boot.config && S.boot.config.browserWorkspace) || 2;
        const sub = s.aSub.trim() || (s.aMode === 'app' ? 'Киоск' : 'Вкладка Firefox');
        t = { id: 'u' + Date.now(), name, sub, kind: 'url', mode: s.aMode, icon: s.aIcon, ws: s.aMode === 'app' ? this.nextWs() : bws, visible: true, target: url };
      }
      this.setState({ tiles: placeTile(s.tiles, t, null), addOpen: false });
      this.notify(T('Ярлык «{name}» добавлен', { name }));
    }
    // ---------- окно «Ярлык»: название, описание, значок, способ открытия, удаление ----------
    openTileEdit(id) {
      const t = this.state.tiles.find(x => x.id === id);
      if (!t) return;
      this.setState({ tileEdit: id, eName: T(t.name), eSub: T(t.sub || ''), eIcon: t.icon || 'apps', eMode: t.mode || 'app', eTarget: t.target || '', eErr: '' });
    }
    saveTileEdit() {
      const s = this.state, i = s.tiles.findIndex(x => x.id === s.tileEdit);
      if (i < 0) return this.setState({ tileEdit: null });
      const t = s.tiles[i], name = s.eName.trim();
      if (!name) return this.setState({ eErr: T('Введите название') });
      const p = { name, sub: s.eSub.trim(), icon: s.eIcon, edited: true };   // edited: лаунчер больше не меняет значок и подпись сам
      // Адрес меняется только у своих веб-ярлыков: у приложений Runtipi он приходит из Docker, у заготовок — магазин.
      if (t.kind === 'url' && !t.rt && !t.ph) {
        const url = s.eTarget.trim();
        if (!/^https?:\/\/\S+$/.test(url)) return this.setState({ eErr: T('Адрес должен начинаться с http:// или https://') });
        p.target = url;
      }
      if (t.kind === 'url' && s.eMode !== (t.mode || 'app')) {
        const bws = (S.boot.config && S.boot.config.browserWorkspace) || 2, toKiosk = s.eMode === 'app';
        p.mode = s.eMode;
        p.ws = toKiosk ? (t.ws && t.ws !== bws ? t.ws : this.nextWs()) : bws;   // киоск — свой стол, вкладка — стол Firefox
        // подпись, выставленная лаунчером автоматически, меняется вместе со способом открытия
        if (['Киоск', 'Вкладка Firefox', 'Отдельное окно'].includes(p.sub)) p.sub = toKiosk ? 'Киоск' : 'Вкладка Firefox';
      }
      this.patch(i, p);
      this.setState({ tileEdit: null });
      this.notify(T('Ярлык «{name}» сохранён', { name }));
    }
    move(i, d) {
      const a = [...this.state.tiles], j = i + d;
      if (j < 0 || j >= a.length) return;
      [a[i], a[j]] = [a[j], a[i]];
      this.setState({ tiles: a });
    }
    patch(i, p) { const a = [...this.state.tiles]; a[i] = { ...a[i], ...p }; this.setState({ tiles: a }); }
    // Сохранить настройки сразу, не дожидаясь отложенной записи (400 мс после последнего изменения).
    flushSettings() {
      clearTimeout(this.saveT);
      const out = {};
      PERSIST.forEach(k => { out[k] = this.state[k]; });
      return S.call('saveSettings', out);
    }
    // Выключение, перезагрузка, перезапуск: экран завершения не меньше двух секунд, под ним идёт подготовка,
    // команда питания уходит после неё (подробнее в splash.js).
    power(action) {
      this.setState({ confirm: null });
      this.closeSettings();
      const fail = r => this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
      const sp = window.SlimhubSplash;
      if (!sp) {
        S.call('power', { action }).then(r => { if (!r || !r.ok) fail(r); else if (r.demo) this.notify(T('Готово (в демо-режиме ничего не выполняется)')); });
        return;
      }
      sp.exit(action, {
        tasks: [
          () => this.flushSettings(),
          () => (action === 'relaunch' ? null : S.call('closeApps', {})),   // при перезапуске приложения остаются работать
          () => S.call('stopBackground', {})
        ],
        final: () => S.call('power', { action }),
        onFail: () => { S.call('resumeBackground', {}); S.call('setIdle', { screenOff: this.state.screenOff }); }
      }).then(r => { if (!r || !r.ok) fail(r); });
    }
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
    }

    openVpnPick() {
      const v = (this.state.stats && this.state.stats.vpn) || {};
      if (v.state === 'not_logged_in') return this.openVpnHelp();
      if (v.state === 'not_installed') return this.notify(T('AdGuard VPN не установлен: sudo ./install-vpn.sh'));
      this.setState({ vpnPick: true, vpnQ: '', vpnLocsErr: '' });
      this.loadVpnLocs();   // пинг — прямо сейчас; прежний список виден, пока идёт новый
    }
    // Места и пинг от adguardvpn-cli list-locations (через службу slimhub-vpn)
    loadVpnLocs() {
      if (this.vpnLocsBusy) return;
      this.vpnLocsBusy = true;
      S.call('vpnLocations', {}).then(r => {
        this.vpnLocsBusy = false;
        if (r && r.ok) this.setState({ vpnLocs: r.locations || [], vpnPremium: r.premium_hidden || 0, vpnLocsErr: '' }, () => this.vpnSync());
        else this.setState(s => ({ vpnLocs: s.vpnLocs || [], vpnLocsErr: (r && r.error) || T('не удалось получить список') }));
      });
    }
    vpnKnown() {
      const s = this.state;
      return (s.vpnLocs || []).concat(s.vpnFav || [], s.vpnLoc ? [s.vpnLoc] : []);
    }
    // Куда VPN подключён сейчас: место из списка; не нашлось (список ещё не пришёл) — как назвала служба
    vpnCurrent(v) {
      if (!v || !v.connected) return null;
      const m = vpnMatch(v.location, this.vpnKnown());
      return m ? vpnPlain(m) : (v.location ? { iso: '', city: '', country: titleCase(v.location), connect: v.location, ping: null } : null);
    }
    // Выбор следует за фактическим подключением: служба переподключила к другому месту (обрыв, перезагрузка) или
    // VPN переключили из быстрого меню — кнопка «Страна» и следующее подключение берут его, а не устаревший выбор.
    vpnSync() {
      const v = this.state.stats && this.state.stats.vpn;
      if (this.vpnSwitching || !v || !v.connected) return;
      const m = vpnMatch(v.location, this.vpnKnown());
      if (m && !vpnSame(m, this.state.vpnLoc)) this.setState({ vpnLoc: vpnPlain(m) });
    }
    vpnMenuDown() {
      if (this.vpnHoldT) return;
      const el = document.activeElement && document.activeElement.closest && document.activeElement.closest('[data-vpn-key]');
      const key = el && el.getAttribute('data-vpn-key');
      if (!key) return;
      this.vpnHoldT = setTimeout(() => { this.vpnHoldT = null; this.toggleVpnFav(key); }, VPN_HOLD_MS);
    }
    vpnMenuUp() {
      if (this.vpnHoldT) { clearTimeout(this.vpnHoldT); this.vpnHoldT = null; }   // короткое нажатие: ничего
    }
    toggleVpnFav(key) {
      const favs = this.state.vpnFav || [];
      const l = this.vpnKnown().find(x => vpnKey(x) === key);
      if (!l) return;
      const name = vpnName(l);
      if (favs.some(f => vpnKey(f) === key)) {
        this.setState({ vpnFav: favs.filter(f => vpnKey(f) !== key) });
        this.notify(T('Убрано из избранного: {name}', { name }));
      } else {
        const p = vpnPlain(l);
        this.setState({ vpnFav: favs.concat([{ iso: p.iso, city: p.city, country: p.country, connect: p.connect, label: name }]) });
        this.notify(T('В избранном: {name}', { name }));
      }
    }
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
    }

    // ---------- мастер «Диски и RAID»: выбор действия, замена диска, создание массива ----------
    // Состояние дисков приходит от raidInfo (лаунчер читает его без прав root), изменения делает помощник slimhub-raid.
    // Шаги: home → (pick → level → confirm → run) создание, или (addConfirm → run) замена диска.
    openRaid() {
      this.setState({ raidOpen: true, raidStep: 'home', raidInfo: null, raidSel: [], raidPlan: null, raidLevel: null, raidErr: '', raidTarget: null, raidForce: false, raidJob: null, raidShow: true });
      this.raidRefresh();
      clearInterval(this.raidTimer);
      this.raidTimer = setInterval(() => this.raidRefresh(), 3000);
    }
    closeRaid() {
      const s = this.state;
      if (s.raidStep === 'run' && s.raidJob && s.raidJob.state === 'running') return this.notify(T('Дождитесь окончания операции'));
      clearInterval(this.raidTimer); this.raidTimer = null;
      this.setState({ raidOpen: false });
    }
    // «Назад» (Esc, пульт, мышь): на шаг выше; с главного экрана и с экрана результата — закрыть окно
    raidBack() {
      const s = this.state, up = { pick: 'home', level: 'pick', confirm: 'level', addConfirm: 'home' }[s.raidStep];
      if (up) this.setState({ raidStep: up, raidErr: '', raidForce: false }); else this.closeRaid();
    }
    raidFocus() {
      setTimeout(() => { const el = document.querySelector('[data-modal="raidOpen"] [data-autofocus]'); if (el) el.focus(); }, 40);
    }
    raidRefresh() {
      S.call('raidInfo', {}).then(r => {
        if (!this.state.raidOpen || !r || r.ok === false) return;
        const upd = { raidInfo: r };
        if (r.job) {
          // операция только что закончилась — сразу обновить состояние массива (идёт ли перестройка), а не ждать 3 секунды
          const was = this.state.raidJob;
          if (r.job.state === 'done' && was && was.state === 'running') setTimeout(() => this.raidRefresh(), 800);
          upd.raidJob = r.job;
          if (r.job.state === 'running' && this.state.raidStep !== 'run') upd.raidStep = 'run';   // операция уже идёт (окно открыто заново)
        }
        const free = new Set(r.free || []);
        upd.raidSel = this.state.raidSel.filter(n => free.has(n));   // вынутый диск снимается с выбора
        this.setState(upd);
      });
    }
    raidTogglePick(name) {
      const sel = this.state.raidSel;
      this.setState({ raidSel: sel.includes(name) ? sel.filter(n => n !== name) : [...sel, name], raidErr: '' });
    }
    // Рекомендуемый уровень: зеркало для двух дисков, иначе RAID 5 (если подходит)
    raidRecommended(plan, n) {
      const ok = l => (plan.levels || []).some(x => x.level === l && x.ok);
      if (n === 2 && ok('1')) return '1';
      if (ok('5')) return '5';
      const first = (plan.levels || []).find(x => x.ok);
      return first ? first.level : null;
    }
    raidToLevels() {
      const disks = this.state.raidSel;
      S.call('raidPlan', { disks }).then(r => {
        if (!r || !r.ok) return this.setState({ raidErr: (r && r.error) || T('ошибка') });
        const rec = this.raidRecommended(r, disks.length);
        this.setState({ raidPlan: r, raidStep: 'level', raidLevel: rec, raidRec: rec, raidErr: '' });
      });
    }
    raidStartCreate() {
      const s = this.state;
      const extra = this.raidExtra(s.raidInfo);
      S.call('raidCreate', { level: s.raidLevel, disks: s.raidSel, extra, inMedia: extra && s.raidShow !== false }).then(r => {
        if (r && r.ok) this.setState({ raidStep: 'run', raidJob: null, raidErr: '' }, () => this.raidRefresh());
        else this.setState({ raidErr: (r && r.error) || T('ошибка') });
      });
    }
    // Медиатека уже на массиве или диске: новый массив — дополнительный, в своей папке /srv/raidN
    raidExtra(info) { return !!info && !!info.media_taken && !info.fstab_stale; }
    raidMedia(name, show) {
      S.call('raidMedia', { name, show }).then(r => {
        if (r && r.ok) this.setState({ raidStep: 'run', raidJob: null, raidErr: '' }, () => this.raidRefresh());
        else this.setState({ raidErr: (r && r.error) || T('ошибка') });
      });
    }
    raidStart() {
      S.call('raidStart', {}).then(r => {
        if (r && r.ok) this.setState({ raidStep: 'run', raidJob: null, raidErr: '' }, () => this.raidRefresh());
        else this.setState({ raidErr: (r && r.error) || T('ошибка') });
      });
    }
    raidAskAdd(array, disk) { this.setState({ raidStep: 'addConfirm', raidTarget: { array, disk }, raidErr: '', raidForce: false }); }
    raidStartAdd(force) {
      const t = this.state.raidTarget;
      S.call('raidAdd', { array: t.array, disk: t.disk, ignoreSmart: !!force }).then(r => {
        if (r && r.ok) this.setState({ raidStep: 'run', raidJob: null, raidErr: '' }, () => this.raidRefresh());
        else this.setState({ raidErr: (r && r.error) || T('ошибка'), raidForce: !!(r && r.code === 'smart_bad') });
      });
    }

    // Вход в AdGuard VPN по коду устройства. Служба slimhub-vpn запускает `adguardvpn-cli login` в фоне; лаунчер показывает
    // ссылку как QR-код и код цифрами, пароль в лаунчере не вводится. Опрос раз в 2 с, пока окно открыто и вход идёт.
    // Порядок вызовов: окно открылось → start сразу (как в артефакте: «Запрашиваю код входа…»). Каждый запуск получает
    // свой номер vlSeq: ответы прежнего запуска (опрос, отмена) приходят позже и не должны перебить новый.
    openVpnHelp() { this.setState({ vpnHelp: true, vpnLogin: null }, () => this.startVpnLogin()); }
    closeVpnHelp() { this.stopVpnLogin(); this.setState({ vpnHelp: false, vpnLogin: null }); }
    stopVpnLogin() {
      clearInterval(this.vpnLoginTimer); this.vpnLoginTimer = null;
      this.vlSeq = (this.vlSeq || 0) + 1;
      const l = this.state.vpnLogin;
      if (!this.state.vpnHelp) return Promise.resolve();
      return (!l || l.state === 'starting' || l.state === 'waiting') ? S.call('vpnLogin', { action: 'cancel' }) : Promise.resolve();
    }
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
    }
    // «Новый код» и «Повторить»: сначала дождаться отмены, потом запуск (команды моста идут параллельно,
    // и start, пришедший раньше cancel, вернул бы старый код, а cancel затем отменил бы его).
    restartVpnLogin() {
      this.setState({ vpnLogin: { state: 'starting' } });
      this.stopVpnLogin().then(() => { if (this.state.vpnHelp) this.startVpnLogin(); });
    }
    applyVpnLogin(r, seq) {
      if (!r || seq !== this.vlSeq || !this.state.vpnHelp) return;   // ответ прежнего запуска или окно закрыто
      if (r.state === 'idle') r = { ok: false, state: 'failed', error: T('Вход прерван. Начните заново.') };   // служба перезапустилась
      if (r.state !== 'starting' && r.state !== 'waiting') { clearInterval(this.vpnLoginTimer); this.vpnLoginTimer = null; }
      this.setState({ vpnLogin: r });
      if (r.state === 'success') this.notify(T('AdGuard VPN: вход выполнен'));
    }

    // ---------- Wi-Fi ----------
    // Окно «Сети Wi-Fi» (Настройки → Подключения), как в артефакте: список → пароль → «Подключаюсь…» → ошибка.
    // NetworkManager управляет только адаптером Wi-Fi (wifi.py), проводная сеть не затрагивается. Поиск и подключение
    // получают свои номера wfScanSeq / wfConnSeq: ответ прежнего запуска (после «Назад» или закрытия окна) ничего не меняет.
    openWifi() {
      this.idle = 0;
      const w = (this.state.stats && this.state.stats.wifi) || {};
      this.setState({ wifiOpen: true, wifiStep: 'list', wifiNets: null, wifiRadio: w.radio !== false, wifiListErr: '', wifiSel: null, wifiPass: '', wifiErr: '', wifiCode: '' }, () => this.wifiLoad(true));
    }
    closeWifi() {
      if (this.state.wifiStep === 'connecting') S.call('wifiCancel', {});
      this.wfScanSeq = (this.wfScanSeq || 0) + 1; this.wfConnSeq = (this.wfConnSeq || 0) + 1;
      this.setState({ wifiOpen: false, wifiStep: 'list', wifiSel: null, wifiPass: '', wifiErr: '', wifiScan: false });
    }
    // «Назад», «К списку», «Отмена»: с пароля, ошибки и подключения — к списку (подключение прерывается), со списка — закрыть окно.
    wifiBack() {
      const st = this.state.wifiStep;
      if (st === 'list') return this.closeWifi();
      if (st === 'connecting') S.call('wifiCancel', {});
      this.wfConnSeq = (this.wfConnSeq || 0) + 1;
      this.setState({ wifiStep: 'list', wifiSel: null, wifiPass: '', wifiErr: '' }, () => this.wifiLoad(false));
    }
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
    }
    wifiPick(n) {
      if (n.in_use) return this.notify(T('Уже подключено к «{x}»', { x: n.ssid }));
      if (n.kind === 'enterprise') return this.notify(T('Сети со входом по логину (802.1X) лаунчер не поддерживает'));
      if (n.kind === 'open' || n.saved) return this.wifiConnect(n, null);
      this.wifiAskPass(n);
    }
    wifiAskPass(n) {
      this.setState({ wifiStep: 'pass', wifiSel: n, wifiPass: '', wifiErr: '' }, () => this.wifiFocus('[data-wifi-pass]'));
    }
    wifiFocus(sel) {
      const root = this.modalRoot('wifiOpen'), el = root && root.querySelector(sel);
      if (el) focusEl(el);
    }
    wifiSubmit() {
      const s = this.state, n = s.wifiSel, p = s.wifiPass;
      if (!n) return;
      if (!p) return this.setState({ wifiErr: T('Введите пароль.') });
      if (n.kind === 'psk' && p.length < 8) return this.setState({ wifiErr: T('Пароль сети WPA — от 8 символов.') });
      if (n.kind === 'psk' && p.length > 63 && !/^[0-9a-fA-F]{64}$/.test(p)) return this.setState({ wifiErr: T('Пароль сети WPA — не длиннее 63 символов.') });
      this.wifiConnect(n, p);
    }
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
    }
    wifiForget(n) {
      S.call('wifiForget', { ssid: n.ssid }).then(r => {
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(T('Сеть «{x}» забыта', { x: n.ssid }));
        if (this.state.wifiOpen) this.wifiLoad(false);
      });
    }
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
    }

    // ---------- Bluetooth ----------
    // Окно «Bluetooth» (Настройки → Подключения), как в артефакте: «Мои устройства» и «Доступные устройства»,
    // нажатие подключает или отключает. Подключение идёт в фоне (bluetooth.py), окно опрашивает его раз в секунду:
    // клавиатуре при сопряжении показывается код (шаг code), его набирают на ней и нажимают Enter.
    // Поиск и подключение получают свои номера btScanSeq / btConnSeq, как у Wi-Fi.
    openBt() {
      this.idle = 0;
      const b = (this.state.stats && this.state.stats.bt) || {};
      this.setState({ btOpen: true, btStep: 'list', btDevs: null, btPower: b.powered !== false, btListErr: '', btSel: null, btErr: '', btPass: null }, () => this.btLoad(true));
      this.btSetVisible(true);
    }
    // Пока окно открыто, сервер виден другим устройствам и принимает сопряжение, которое начинает телефон.
    btSetVisible(on) {
      S.call('btVisible', { on }).then(r => {
        if (r && r.ok) this.setState({ btVisible: !!r.visible, btAlias: r.alias || this.state.btAlias });
        else this.setState({ btVisible: false });
      });
    }
    // Ответ на запрос устройства: разрешить (оно станет доверенным) или отклонить.
    btAnswer(accept) {
      const r = this.state.btReq;
      if (!r) return;
      S.call('btAnswer', { id: r.id, accept: !!accept });
      this.setState({ btReq: null });
      if (accept && r.type !== 'display') {
        this.notify(T('Bluetooth: «{x}» разрешено', { x: r.name }));
        if (this.state.btOpen && this.state.btStep === 'list') setTimeout(() => { if (this.state.btOpen) this.btLoad(false); }, 3000);
      }
    }
    closeBt() {
      this.btSetVisible(false);
      if (this.state.btStep === 'connecting' || this.state.btStep === 'code') S.call('btConnect', { action: 'cancel' });
      this.btScanSeq = (this.btScanSeq || 0) + 1; this.btConnSeq = (this.btConnSeq || 0) + 1;
      clearTimeout(this.btPollT);
      this.setState({ btOpen: false, btStep: 'list', btSel: null, btErr: '', btPass: null, btScan: false });
    }
    btBack() {
      const st = this.state.btStep;
      if (st === 'list') return this.closeBt();
      if (st === 'connecting' || st === 'code') S.call('btConnect', { action: 'cancel' });
      this.btConnSeq = (this.btConnSeq || 0) + 1;
      clearTimeout(this.btPollT);
      this.setState({ btStep: 'list', btSel: null, btErr: '', btPass: null }, () => this.btLoad(false));
    }
    // Список: сразу то, что BlueZ уже знает; scan — затем поиск заново (~8 с, «Поиск устройств…»).
    btLoad(scan) {
      const seq = this.btScanSeq = (this.btScanSeq || 0) + 1;
      const live = () => seq === this.btScanSeq && this.state.btOpen;
      const apply = r => {
        if (!live()) return false;
        if (r && r.ok) { this.setState({ btDevs: r.devices || [], btPower: r.powered !== false, btListErr: '', btAlias: r.alias || this.state.btAlias }); return r.powered !== false; }
        this.setState({ btDevs: this.state.btDevs || [], btListErr: (r && r.error) || T('нет ответа') });
        return false;
      };
      this.setState({ btScan: !!scan });
      S.call('btList', {}).then(r => {
        if (!apply(r) || !scan) { if (live()) this.setState({ btScan: false }); return; }
        S.call('btList', { scan: true }).then(r2 => { apply(r2); if (live()) this.setState({ btScan: false }); });
      });
    }
    btPick(d) {
      if (d.connected) return this.btDisconnect(d);
      this.btConnect(d);
    }
    btConnect(d) {
      const seq = this.btConnSeq = (this.btConnSeq || 0) + 1;
      const live = () => seq === this.btConnSeq && this.state.btOpen;
      clearTimeout(this.btPollT);
      this.setState({ btStep: 'connecting', btSel: d, btErr: '', btPass: null, btConfirm: false });
      const handle = r => {
        if (!live()) return;
        const st = r && r.state;
        if (!r || (!r.ok && st !== 'failed')) return this.setState({ btStep: 'err', btErr: (r && r.error) || T('нет ответа') }, () => this.btFocus('[data-autofocus]'));
        if (st === 'working' || st === 'passkey') {
          if (st === 'passkey' && (this.state.btStep !== 'code' || this.state.btPass !== r.passkey)) this.setState({ btStep: 'code', btPass: r.passkey, btConfirm: !!r.confirm });
          else if (st === 'working' && this.state.btStep !== 'connecting') this.setState({ btStep: 'connecting', btPass: null });
          this.btPollT = setTimeout(() => S.call('btConnect', { action: 'status' }).then(handle), 1000);
          return;
        }
        if (st === 'done') {
          const audio = d.kind === 'headphones' || d.kind === 'speaker';
          this.notify(T('Bluetooth: подключено «{x}»', { x: r.name || d.name }) + (audio ? T('. Звук идёт на него') : ''));
          this.setState({ btStep: 'list', btSel: null, btPass: null }, () => this.btLoad(false));
          return;
        }
        if (st === 'failed') this.setState({ btStep: 'err', btErr: r.error || T('ошибка') }, () => this.btFocus('[data-autofocus]'));
      };
      S.call('btConnect', { action: 'start', mac: d.mac }).then(handle);
    }
    btFocus(sel) {
      const root = this.modalRoot('btOpen'), el = root && root.querySelector(sel);
      if (el) focusEl(el);
    }
    btDisconnect(d) {
      S.call('btDisconnect', { mac: d.mac }).then(r => {
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(T('Bluetooth: «{x}» отключено', { x: d.name }));
        if (this.state.btOpen) this.btLoad(false);
      });
    }
    btForget(d) {
      S.call('btForget', { mac: d.mac }).then(r => {
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(T('Устройство «{x}» удалено', { x: d.name }));
        if (this.state.btOpen) this.btLoad(false);
      });
    }
    // Переключатель в заголовке окна и кнопка «Включить Bluetooth».
    btPowerSet(on) {
      if (this.btPowerBusy) return;
      this.btPowerBusy = true;
      this.btScanSeq = (this.btScanSeq || 0) + 1;
      S.call('btPower', { on }).then(r => {
        this.btPowerBusy = false;
        if (!r || !r.ok) return this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
        this.notify(on ? T('Bluetooth включён') : T('Bluetooth выключен'));
        if (!on) return this.setState({ btPower: false, btDevs: [], btScan: false, btListErr: '', btVisible: false });
        this.setState({ btPower: true, btDevs: null, btScan: true, btListErr: '' });
        if (this.state.btOpen) setTimeout(() => { if (this.state.btOpen) { this.btLoad(true); this.btSetVisible(true); } }, 1000);
      });
    }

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
    }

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
    }
    keyTestArm() { clearTimeout(this.ktTimer); this.ktTimer = setTimeout(() => this.closeKeyTest(), 5000); }
    keyTestSeen(k) {
      if (!this.state.keyTest) return;
      this.setState(st => ({ keyTest: { log: [k, ...st.keyTest.log].slice(0, 6), n: st.keyTest.n + 1 } }));
      this.keyTestArm();
    }
    closeKeyTest() {
      clearTimeout(this.ktTimer);
      (this.ktTypes || []).forEach(t => window.removeEventListener(t, this.kt, { capture: true }));
      this.setState({ keyTest: null });
    }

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
    }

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
    }

    onKey(e) {
      // Из sway кнопки приходят событиями (Home, питание, Menu) и мимо перехвата окна проверки
      if (this.state.keyTest) { e.preventDefault(); if (!e.repeat) this.keyTestSeen(K.norm(e.key)); return; }
      const s = this.state;
      // Затемнённый экран, а музыка играет или на паузе: ↑ ↓ и кнопки громкости — громкость, ← → и перемотка — трек,
      // OK и «Пуск/пауза» — пауза и пуск. Затемнение остаётся; остальные кнопки снимают его, как обычно.
      if (s.dimmed && !s.preview && s.music && !s.confirm) {
        const da = K.actionOf(s.keys, e), dm = { volUp: 'up', up: 'up', volDown: 'down', down: 'down' };
        const dn = { left: 'prev', rewind: 'prev', right: 'next', forward: 'next', ok: 'toggle', play: 'toggle' };
        // Мультимедийные кнопки пульта — всегда, даже если в «Пульт и ввод» им назначено другое: G20S шлёт на перемотках
        // «следующий/предыдущий трек», на Play — «пуск» или «пауза»
        const MEDIA = { MediaPlayPause: 'toggle', MediaPlay: 'toggle', MediaPause: 'toggle', MediaTrackNext: 'next', MediaFastForward: 'next',
          MediaTrackPrevious: 'prev', MediaRewind: 'prev' };
        const mk = MEDIA[e.key] || dn[da];
        if (dm[da] || mk) {
          e.preventDefault(); this.idle = 0;
          if (!e.repeat || dm[da]) { if (dm[da]) this.volume(dm[da]); else S.call('musicKey', { action: mk }); }
          return;
        }
      }
      // Затемнение снимается первым нажатием, но само нажатие не теряется: стрелка сразу работает.
      this.wake();
      const inInput = e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA');
      // Окно назначения кнопки: следующая нажатая кнопка становится выбранной.
      // Стрелки и OK не назначаются: в этом окне они ходят по кнопкам («Отмена», «Стандартная», «Убрать»).
      if (s.learn && !K.RESERVED.includes(e.key)) {
        e.preventDefault();
        if (!e.repeat && !MODIFIER_KEYS.has(e.key)) this.assignKey(s.learn, K.norm(e.key));
        return;
      }
      // Буквы и знаки в полях ввода — это текст, а не кнопки управления.
      // (Backspace и Delete стирают символы, даже если их назначили на действие)
      if (inInput && (e.key.length === 1 || e.key === 'Backspace' || e.key === 'Delete')) return;
      const act = K.actionOf(s.keys, e);
      // Кнопка питания никогда не выключает сразу: окно «Питание», вопрос или ничего (настройка).
      if (act === 'power') { e.preventDefault(); if (!e.repeat) this.remotePower(); return; }
      // «Закрыть приложение»: удержание закрывает программу (sway, quitkey.py), лаунчер не закрывается. Короткое нажатие
      // доходит и сюда; если у кнопки нет другого действия, оно ничего не делает
      if (act === 'quit') { e.preventDefault(); return; }
      // Esc и кнопки пульта работают как «Назад» везде, и из поля ввода тоже.
      // Backspace стирает символ, а не закрывает окно, пока фокус в поле.
      if (act === 'back' && !(inInput && e.key === 'Backspace')) {
        e.preventDefault();
        if (!e.repeat) this.back();   // удержание клавиши не закрывает все уровни подряд
        return;
      }
      // Home — всегда на главный экран, и из поля ввода тоже: на ТВ sway всё равно забирает клавишу себе (событие «home»)
      if (act === 'home') { e.preventDefault(); this.goHome(); return; }
      if (act === 'menu') {
        e.preventDefault();
        if (e.repeat) return;
        // Повторное нажатие закрывает меню; поверх списка контейнеров — закрыть его; под другими окнами настройки не открываем.
        const t = this.topModal();
        if (t === 'vpnPick') { this.vpnMenuDown(); return; }   // удержание — в избранное / из избранного
        if (t === 'settings' || t === 'side') { this.closeSettings(); return; }
        if (t === 'flOpen' || t === 'flAsk') { window.SlimhubFiles.menu(this); return; }   // действия с файлом
        if (t === 'vcOpen') { window.SlimhubVoice.menu(this); return; }                    // SlimTube: фокус на первую кнопку верхней панели
        if (!t || t === 'ctOpen') this.setState({ side: true, ctOpen: false, ctClosing: false });
        return;
      }
      if (act === 'voice') { e.preventDefault(); if (!e.repeat) window.SlimhubVoice.press(this, K.norm(e.key)); return; }
      if (act === 'containers') {
        e.preventDefault();
        if (e.repeat) return;
        // Открыть список контейнеров; повторное нажатие закрывает; поверх других окон не открываем.
        const t = this.topModal();
        if (!t || t === 'ctOpen') this.toggleCt();
        return;
      }
      if (act === 'volUp' || act === 'volDown' || act === 'mute') { e.preventDefault(); this.volume(act === 'volUp' ? 'up' : act === 'volDown' ? 'down' : 'mute'); return; }
      // Пуск/пауза и перемотка: их ловит плеер Фильмотеки (mpv), здесь они не нужны, но клавишу не гасим.
      if (act === 'play' || act === 'rewind' || act === 'forward') return;
      if (act === 'del') { e.preventDefault(); if (!e.repeat) this.hideCurrentTile(); return; }
      if (act === 'mouseR') { e.preventDefault(); if (!e.repeat) this.editCurrentTile(); return; }
      // Левая кнопка мыши и OK на нестандартной кнопке нажимают то, что в фокусе (Enter и пробел работают сами).
      if ((act === 'mouseL' || act === 'ok') && e.key !== 'Enter' && e.key !== ' ') { e.preventDefault(); if (!e.repeat) this.pressOk(); return; }
      let k = e.key;
      if (act === 'up' || act === 'down' || act === 'left' || act === 'right') {
        k = { up: 'ArrowUp', down: 'ArrowDown', left: 'ArrowLeft', right: 'ArrowRight' }[act];
        if (!inInput && !this.repeatOk(e)) { e.preventDefault(); return; }
      }
      const top = this.topModal(), modal = top && this.modalRoot(top);
      if (modal) {
        const ae = document.activeElement, inside = ae && ae !== modal && modal.contains(ae);
        // Фокус ещё не в окне — сначала перевести его, затем выполнить намеренное движение,
        // чтобы первое нажатие не терялось.
        if (!inside && (k === 'Enter' || k === ' ' || k === 'Tab' || k.startsWith('Arrow'))) {
          e.preventDefault(); this.restoreFocus(top);
          if (k.startsWith('Arrow')) moveInModal(modal, k);
          return;
        }
        if (k === 'Tab') { e.preventDefault(); moveLinear(modal, e.shiftKey ? -1 : 1, true); return; }   // Tab не выходит из окна
        // В поле стрелки двигают курсор; дошёл до края текста — следующее нажатие переходит в соседнее поле или кнопку
        if (inInput && (k === 'ArrowLeft' || k === 'ArrowRight')) {
          const el = e.target, a = el.selectionStart, b = el.selectionEnd;
          const edge = a == null || (a === b && (k === 'ArrowLeft' ? a === 0 : a === el.value.length));
          if (!edge) return;
        }
        if (k.startsWith('Arrow')) { e.preventDefault(); moveInModal(modal, k); }
        return;
      }
      if (s.openId) { if (k === 'Enter') { e.preventDefault(); this.setState({ openId: null }); } return; }

      // главный экран: стрелки — пространственная навигация (nav.js), фокус — единственный источник правды
      if (k.startsWith('Arrow')) { e.preventDefault(); this.navMove(k); return; }
      if (k === 'Enter' || k === ' ') {
        const ae = document.activeElement;
        // кнопки верхней/нижней зоны и ярлыки сетки нажимаются сами (родное click кнопки)
        if (ae && ae.matches && ae.matches('[data-zone],[data-nav-index]')) return;
        e.preventDefault(); if (this.curAct) this.curAct();
      }
    }
    // Повтор стрелки при удержании: настройки «Удержание кнопки» (повтор вкл./выкл., задержка, скорость).
    repeatOk(e) {
      const s = this.state, now = performance.now();
      if (!e.repeat) { this._keyAt = now; this._navAt = now; return true; }
      if (!s.keyRepeat || now - (this._keyAt || 0) < s.keyRepeatDelay || now - (this._navAt || 0) < s.keyRepeatRate) return false;
      this._navAt = now;
      return true;
    }
    // «OK» и левая кнопка мыши с нестандартной кнопки: нажать кнопку в фокусе, на главном экране — выбранный ярлык.
    pressOk() {
      const ae = document.activeElement;
      if (ae && ae !== document.body && this.stageRef && this.stageRef.contains(ae) && typeof ae.click === 'function' && ae.tagName !== 'INPUT') { ae.click(); return; }
      if (!this.topModal() && this.curAct) this.curAct();
    }
    // Правая кнопка мыши: изменить выбранный ярлык (окно «Ярлык»).
    editCurrentTile() {
      if (!this.topModal() && this.curTileId) this.openTileEdit(this.curTileId);
    }
    // Кнопка питания: действие выбрано в «Управление → Кнопка выключения». Окно «Питание» и вопрос открываются
    // поверх главного экрана: остальные окна закрываются, как по Home.
    remotePower() {
      const s = this.state;
      this.wake();
      if (s.powerKey === 'none') return;
      if (s.powerOpen || (s.confirm === 'poweroff')) return;
      this.goHome();
      if (s.powerKey === 'off') this.setState({ confirm: 'poweroff', confirmArg: null, confirmBack: null });
      else this.setState({ powerOpen: true, powerRemote: true });
    }
    // Кнопка питания на пульте телевизора: только меню, выключение из него — с обычным подтверждением
    tvPower() {
      const s = this.state;
      this.wake();
      if (s.cecPower !== 'menu' || s.powerOpen || s.confirm === 'poweroff') return;
      this.goHome();
      this.setState({ powerOpen: true, powerRemote: true });
    }
    startLearn(act, slot, col = slot) {
      const l = { act, slot, col };
      this.setState({ learn: l });
      clearTimeout(this.learnT);
      this.learnT = setTimeout(() => { if (this.state.learn === l) this.setState({ learn: null }); }, 15000);
    }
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
    }
    resetKeys() {
      this.setState({ keys: K.defaults(), learn: null, powerKey: DEFAULTS.powerKey, keyRepeat: DEFAULTS.keyRepeat, keyRepeatDelay: DEFAULTS.keyRepeatDelay, keyRepeatRate: DEFAULTS.keyRepeatRate, confirm: null, confirmBack: null });
      this.notify(T('Управление сброшено'));
    }
    // Плашка сверху по центру: громкость, звук выключен. pct — шкала (null — без шкалы).
    showOsd(o) {
      this.setState({ osd: o });
      clearTimeout(this.osdT);
      this.osdT = setTimeout(() => this.setState({ osd: null }), 1600);
    }
    // Плашку громкости показывает сам лаунчер (Python, outputs/osd.py) — сверху экрана поверх любой программы,
    // одинаково для кнопок пульта и клавиатуры. Здесь — только ошибка (и плашка в демо в браузере, где Python нет).
    volume(action) {
      S.call('volume', { action }).then(r => {
        if (!r || !r.ok) return this.showOsd({ text: (r && r.error) || T('Громкость недоступна'), pct: null });
        if (!S.native) this.showOsd(r.muted ? { text: T('Звук выключен'), pct: 0 } : { text: T('Громкость {x} %', { x: r.level }), pct: Math.max(0, Math.min(100, r.level)) });
      });
    }
    // Удаление ярлыка: открытого в окне «Ярлык» или выбранного на главном экране.
    askDeleteTile() {
      const s = this.state, id = s.tileEdit || (!this.topModal() ? this.curTileId : null);
      if (!id) return this.notify(T('Нечего удалять: выберите ярлык'));
      if (isOwnApp(s.tiles.find(x => x.id === id))) return this.notify(T('Ярлык приложения Slimhub удалить нельзя'));
      this.setState({ confirm: 'delete', confirmArg: id, confirmBack: null });
    }
    // Del на главном экране ярлык не удаляет, а отключает (скрывает): вернуть можно в «Настройки → Ярлыки».
    // Удаляют ярлык только кнопкой «Удалить» в окне «Ярлык» (через меню).
    hideCurrentTile() {
      if (this.state.tileEdit) return this.askDeleteTile();   // в окне «Ярлык» клавиша удаления работает как кнопка «Удалить»
      if (this.topModal()) return;
      const id = this.curTileId, i = this.state.tiles.findIndex(x => x.id === id);
      if (i < 0) return this.notify(T('Нечего отключать: выберите ярлык'));
      const t = this.state.tiles[i];
      this.patch(i, { visible: false });
      this.setState({ ci: 0 });
      this.notify(T('Ярлык «{name}» скрыт', { name: T(t.name) }));
    }
    deleteTile(id) {
      const s = this.state, t = s.tiles.find(x => x.id === id);
      this.setState({ tiles: s.tiles.filter(x => x.id !== id), confirm: null, confirmArg: null, confirmBack: null, tileEdit: null, ci: 0, ...(t && t.rt ? { rtHidden: [...s.rtHidden, t.id] } : {}) });
      if (t) this.notify(T('Ярлык «{name}» удалён', { name: T(t.name) }));
    }
    // Стрелка на главном экране: только по ярлыкам (группа content).
    // Карусель и список — одна ось: вдоль неё листается выбор, поперёк стрелки ничего не делают.
    navMove(key) {
      const stage = this.stageRef, dir = SlimNav.KEYS[key];
      if (!stage || !dir) return;
      const layout = this.state.layout, list = layout === 'list';
      // Верхние кнопки (настройки, питание) достижимы стрелкой ↑ с ярлыков; «Контейнеры» внизу вне навигации.
      const cands = visibleFocusables(stage).filter(el => el.dataset.zone !== 'bottom' && (this.state.navTop || el.dataset.zone !== 'top') && (!el.matches('[data-tile-index]') || el.getAttribute('tabindex') === '0'));
      const cur = stage.querySelector('[data-nav-index].sel, [data-tile-index][tabindex="0"]');
      let ae = document.activeElement;
      // Фокуса нет (клик мышью в пустое место, закрытое окно): ставим его на выбранный ярлык и сразу выполняем движение.
      if (!ae || !cands.includes(ae)) {
        if (!cur) return;
        focusEl(cur); ae = cur;
      }
      if (ae.matches('[data-tile-index]')) {
        const [prev, next] = list ? ['up', 'down'] : ['left', 'right'];
        // В списке ↑ на первом ярлыке (без кольца) выходит к верхним кнопкам, а не упирается в край.
        const atTop = list && this.state.navTop && dir === 'up' && !this.state.loop && (this.ciNow || 0) === 0;
        if (!atTop) {
          if (dir === prev) { this.go(-1); return; }
          if (dir === next) { this.go(1); return; }
        }
      }
      // Стрелки ходят по ярлыкам и верхним кнопкам (настройки, питание): ↑ с ярлыков — на кнопки, ↓ — обратно на
      // выбранный ярлык. К «Контейнерам» внизу — мышь.
      const to = SlimNav.move(ae, cands, dir, {
        group: el => el.dataset.zone || 'content',
        // В списке ярлыки идут по вертикали, а кнопки справа вверху: → ведёт к ним, ← обратно.
        exits: this.state.navTop ? (list ? { content: { up: 'top', right: 'top' }, top: { down: 'content', left: 'content' } } : { content: { up: 'top' }, top: { down: 'content' } }) : {},
        enter: g => (g === 'content' ? cur : g === 'top' ? cands.find(el => el.dataset.zone === 'top') : null)
      });
      if (to) { focusEl(to); return; }
      // Край сетки: → в последнем столбце листает вперёд (на первый столбец того же ряда), ← в первом — назад.
      if (ae.matches('[data-nav-index]') && (dir === 'left' || dir === 'right')) {
        const per = this.gridPer, cols = this.gridCols, total = this.gridTotal, i = Number(ae.getAttribute('data-nav-index'));
        const np = Math.floor(i / per) + (dir === 'right' ? 1 : -1);
        if (np < 0 || np * per >= total) return;
        const row = Math.floor((i % per) / cols), rows = Math.ceil(Math.min(per, total - np * per) / cols);
        this.gridFocus(Math.min(np * per + Math.min(row, rows - 1) * cols + (dir === 'right' ? 0 : cols - 1), total - 1));
      }
    }
    // Листание страниц сетки (галочки, колесо): тот же ярлык на соседней странице, а если его там нет — последний.
    gridPage(d) {
      const per = this.gridPer, total = this.gridTotal, ci = this.ciNow || 0;
      const np = Math.floor(ci / per) + d;
      if (!per || np < 0 || np * per >= total) return false;
      this.idle = 0;
      this.gridFocus(Math.min(np * per + (ci % per), total - 1));
      return true;
    }
    gridFocus(i) {
      this.setState({ ci: i }, () => {
        const el = this.stageRef && this.stageRef.querySelector('[data-nav-index="' + i + '"]');
        if (el) focusEl(el);
      });
    }
    go(d) {
      const s = this.state, cn = this.cn || 1;
      const ci = this.ciNow || 0, j = ci + d;
      if (!s.loop && (j < 0 || j >= cn)) return;
      this.idle = 0;
      // Карусель/список: если фокус был на ярлыке, после сдвига оставляем его на выбранном.
      const fromTile = !!(document.activeElement && document.activeElement.dataset && document.activeElement.dataset.tileIndex !== undefined);
      const next = s.loop ? (j + cn) % cn : j;
      this.setState({ ci: next }, () => {
        if (!fromTile) return;
        const el = this.stageRef && this.stageRef.querySelector('[data-tile-index="' + next + '"]');
        if (el) focusEl(el);
      });
    }

    // ---------- данные системы ----------
    sysVals() {
      const s = this.state, st = s.stats;
      const bs = p => (10000 / Math.max(p, 1)).toFixed(1) + '%';
      // col — цвет значения: оранжевый с порога предупреждения (80 %, 75 °C), красный выше (90 %, 85 °C)
      const meter = (label, val, p, col) => ({ label: T(label), val, w: p + '%', bs: bs(p), col: col || '#B4C0CC' });
      const pcol = p => (p >= 80 ? YELLOW : null);
      if (!st) {
        return {
          meters: ['Процессор', 'Память', 'Системный диск', 'RAID-хранилище'].map(l => meter(l, '…', 0)),
          statuses: [{ label: T('Подключение'), text: '…', color: GREY }],
          attn: [], raidStatus: '…', raidText: '…', raidColor: GREY, netText: '…', netColor: GREY, vpnText: '…', vpnColor: GREY, vpnSub: '…', vpnShort: '…', vpnBtn: '…', vpnPing: null, vpnShow: false, vpnOn: false, diskText: '…', diskColor: GREY, diskFree: '', raidAttn: false, bkHint: {}
        };
      }
      const cpuVal = st.cpu + ' %' + (st.cpuTemp != null ? ' · ' + st.cpuTemp + ' °C' : '');
      const tc = st.cpuTemp == null ? null : (st.cpuTemp >= 75 ? YELLOW : null);
      const rp = pct(st.ram.used, st.ram.total), sp = pct(st.sys.used, st.sys.total);
      const sto = st.storage || { kind: 'none' };
      const hasSto = sto.kind && sto.kind !== 'none';
      const dp = hasSto ? pct(sto.used, sto.total) : 0;
      const meters = [
        meter('Процессор', cpuVal, st.cpu, tc),
        meter('Память', T('{a} из {b} ГБ', { a: num(st.ram.used / GiB, 1), b: Math.round(st.ram.total / GiB) }), rp, pcol(rp)),
        meter('Системный диск', T('занято {x}', { x: usedOf(st.sys.used, st.sys.total) }), sp, pcol(sp)),
        meter('RAID-хранилище', !hasSto ? T('не найдено') : (sto.used == null ? (sto.total ? T('объём {x}, заполнение неизвестно', { x: gb(sto.total) }) : T('заполнение неизвестно')) : T('занято {x}', { x: usedOf(sto.used, sto.total) })), dp, hasSto && sto.used != null ? pcol(dp) : null)
      ];
      const extras = (st.raid || {}).extras || [];
      extras.forEach(x => { const p = x.total ? pct(x.used, x.total) : 0;
        meters.push({ label: T('Массив {x}', { x: x.name }), val: x.offline ? T('не подключён') : x.total ? T('занято {x}', { x: usedOf(x.used, x.total) }) : '…', w: p + '%', bs: bs(p), col: (x.total && pcol(p)) || '#B4C0CC' }); });
      let raidStatus, raidText, raidColor;
      // Настроен = есть пул ZFS или массив mdadm. Без него это не «в норме» и не проблема: серый «не настроен».
      const rhs = st.raid || {};
      const raidOn = hasSto || rhs.arrays > 0;
      if (sto.stopped || rhs.stopped) { raidStatus = raidText = T('не запущен'); raidColor = YELLOW; }
      else if (rhs.offline) { raidStatus = raidText = T('не подключён'); raidColor = YELLOW; }
      else if (!raidOn) { raidStatus = T('не настроен'); raidText = T('не настроен'); raidColor = GREY; }
      else if (!hasSto) {
        raidStatus = rhs.degraded ? T('деградирован') : T('в норме'); raidText = raidStatus; raidColor = rhs.degraded ? YELLOW : GREEN;
      } else if (sto.ok) {
        // «2 диска», «3 диска», «5 дисков»: число, а не «оба»/«все», чтобы запись подходила для любого числа дисков
        const dn = sto.devicesTotal, dm = dn % 100;
        const disksTxt = (dm >= 11 && dm <= 14) || dn % 10 === 0 || dn % 10 >= 5 ? T('{n} дисков', { n: dn }) : (dn % 10 === 1 ? T('{n} диск', { n: dn }) : T('{n} диска', { n: dn }));
        raidStatus = T('в норме') + ' · ' + (dn ? disksTxt : sto.kind.toUpperCase());
        raidText = T('в норме'); raidColor = GREEN;
      } else {
        raidStatus = T('деградирован') + (sto.devicesTotal ? ' · ' + T('{a} из {b} дисков', { a: sto.devices, b: sto.devicesTotal }) : '');
        raidText = T('деградирован'); raidColor = YELLOW;
      }
      const lan = st.lan && st.lan.up, inet = !!st.inet;
      const vpn = st.vpn || {};
      // Пять состояний службы slimhub-vpn; старый формат {installed, connected} тоже понимаем.
      const vs = vpn.state || (!vpn.installed ? 'not_installed' : (vpn.connected ? 'connected' : 'disconnected'));
      // Где подключены: выбранное место, если программа сообщила его же; иначе — как сообщила программа.
      // Одно место для главного экрана, переключателя и кнопки: подключён — куда на самом деле, иначе — выбранное
      const sel = s.vpnLoc, cur = this.vpnCurrent(vpn), shown = cur || sel;
      const vpnCountry = cur ? countryRu(cur.iso, cur.country) : '';
      const vpnWhere = cur ? vpnName(cur) : '';
      const rh = st.raid || {};
      // Здоровье дисков (служба slimhub-smart); null — контроль не установлен
      const sm = st.smart || null;
      const smartColor = !sm || sm.stale ? GREY : sm.level === 'crit' || sm.level === 'warn' ? YELLOW : sm.level === 'ok' ? GREEN : GREY;
      const smartText = !sm ? '' : sm.stale ? T('нет свежих данных') : sm.level === 'crit' ? T('опасно') : sm.level === 'warn' ? T('внимание') : sm.level === 'ok' ? T('в норме') : T('нет данных');
      // Одна строка на кнопке «Диски и RAID». Что массива нет, уже написано выше, у полосы «RAID-хранилище».
      // Сначала неполадки массива, иначе: здоровье дисков и есть ли свободные.
      const smLevel = sm && !sm.stale ? sm.level : null;
      const health = !sm ? '' : sm.stale ? T('нет свежих данных') : smLevel === 'crit' ? T('опасно') : smLevel === 'warn' ? T('внимание') : smLevel === 'ok' ? T('в норме') : T('нет данных');
      const extraOff = extras.filter(x => x.offline), raidDown = !!(rh.stopped || rh.offline || extraOff.length);
      const diskText = rh.stopped ? T('RAID не запущен') : rh.offline ? T('Медиатека не подключена') : extraOff.length ? T('Массив {x} не подключён', { x: extraOff[0].name }) : rh.rebuilding != null ? T('RAID: перестройка {p} %', { p: Math.round(rh.rebuilding) })
        : rh.degraded ? (rh.replace > 0 ? T('RAID: есть диск для замены') : T('RAID деградирован'))
        : health ? T('Диски: {x}', { x: health }) : T('Диски и RAID');
      const diskFree = !raidDown && rh.rebuilding == null && !rh.degraded && rh.free > 0 ? T('есть свободные') : '';
      const diskColor = raidDown || rh.degraded || rh.rebuilding != null ? YELLOW : smartColor;
      const raidAttn = raidDown || !!(rh.degraded && rh.replace > 0) || !!(sm && sm.level === 'crit');
      // «Требует внимания»: только то, что решается действием пользователя
      const attn = [];
      if (raidDown) attn.push({ title: rh.stopped ? T('Массив RAID не запущен') : rh.offline ? T('Медиатека не подключена') : T('Массив {x} не подключён', { x: extraOff.map(x => x.name).join(', ') }),
        sub: rh.offline ? T('Фото и фильмы недоступны, новые файлы попадают на системный диск.') : T('Файлы на этом массиве недоступны.'), btn: T('Диски и RAID'), act: 'raid' });
      const bh = st.backup || {};
      if (bh.blocked && !bh.busy) attn.push({ title: T('Интернет заблокирован'), sub: T('VPN не подключился после копии.'), btn: T('Резервные копии'), act: 'backup' });
      else {
        const left = window.SlimhubBackup.attention(this, bh);      // прерванные копии и восстановление
        attn.push(...left);
        if (bh.failed && !left.length && !bh.busy) attn.push({ title: T('Копия не удалась'), sub: T('Подробности в окне «Резервные копии».'), btn: T('Резервные копии'), act: 'backup' });
      }
      if (bh.restoreBroken) attn.push({ title: T('Восстановление прервалось'), sub: T('Сервер выключился или произошёл сбой. Запустите восстановление снова.'), btn: T('Резервные копии'), act: 'backup' });
      if (bh.missed && !bh.busy) attn.push({ title: T('Копия не сделана'), sub: T('Сервер был выключен в назначенное время: {x}.', { x: new Date(bh.missed * 1000).toLocaleString(locale(), { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }) }), btn: T('Резервные копии'), act: 'backup' });
      const sth = st.stores || {};
      if (sth.problems) attn.push({ title: T('Хранилище недоступно'), sub: T('Медиатек Фильмотеки без связи: {n}. Фильмы из них не откроются.', { n: sth.problems }), btn: T('Хранилища'), act: 'storage' });
      const wait = sth.waiting || [];
      if (wait.length) attn.push({ title: T('Медиатека ещё не добавлена: {x}', { x: wait.map(x => x.name).join(', ') }), sub: wait[0].error || T('Медиатека ещё не появилась в Jellyfin.'), btn: T('Хранилища'), act: 'storage' });
      const clash = this.cfRun ? 0 : window.SlimhubConflicts.count(this);
      if (clash) attn.push({ title: T('Совпадающие файлы: {n}', { n: clash }), sub: T('При копировании на сервере нашлись другие файлы с такими же именами. Решите, что с ними делать.'), btn: T('Решить'), act: 'conflicts' });
      // Порог включается на отметке, выключается на 5 пунктов ниже: у границы не мигает
      const va = window.SlimhubVoice.attention(this);
      if (va) attn.push(va);
      const was = this.attnOn || (this.attnOn = {});
      const over = (key, v, th) => (was[key] = v != null && (v >= th || (!!was[key] && v >= th - 5)));
      if (!(st.lan && st.lan.up)) attn.push({ title: T('Нет сети'), sub: T('Сервер не видит локальную сеть. Проверьте кабель и роутер.') });
      else if (!st.inet) attn.push({ title: T('Нет интернета'), sub: T('Сеть есть, но выхода в интернет нет. Проверьте роутер и кабель провайдера.') });
      if (rh.degraded && rh.rebuilding == null) {
        const repl = rh.replace > 0;
        attn.push({ title: T('Данные без защиты'), sub: T('Массив работает не на всех дисках.') + ' ' + (repl ? T('Найден новый диск для замены.') : T('Вставьте новый диск.')), btn: repl ? T('Заменить диск') : T('Диски и RAID'), act: 'raid' });
      }
      ((sm && sm.disks) || []).filter(d => d.problems.length).forEach(d => attn.push({
        title: d.level === 'crit' ? T('Диск может выйти из строя') : T('Диск требует внимания'),
        sub: d.model + ' · ' + this.smartRole(d) + ': ' + d.problems.map(p => this.smartProblem(p)).join(', ') + '.', btn: T('Подробнее'), act: 'smart' }));
      if (vs === 'not_logged_in' && !s.vpnNoRemind) attn.push({ title: T('VPN не подключён'), sub: T('Вход в AdGuard VPN не выполнен.'), btn: T('Войти'), act: 'vpn' });
      // Контейнеры: Runtipi не работает — совет перезагрузить сервер; прочие остановленные — открыть список
      // (сам Runtipi сюда не входит). Во время копии и восстановления контейнеры остановлены намеренно.
      const isDown = k => !bh.busy && !!(this.downAt || {})[k] && Date.now() - this.downAt[k] >= DOWN_GRACE;
      const rtDown = isDown('#rt');
      const stopped = ((s.containers && s.containers.ok && s.containers.list) || []).filter(c => c.app !== 'Runtipi' && isDown(c.name));
      if (rtDown) attn.push({ title: T('Runtipi не работает'), sub: T('Приложения сервера могут быть недоступны. Рекомендуем перезагрузить сервер.'), btn: T('Перезагрузка'), act: 'reboot' });
      // Runtipi помнит прежний адрес сервера (slimhub-tipi-ip не смог поставить новый сам)
      const tip = st.tipiIp;
      if (tip && !rtDown) attn.push({ title: T('Runtipi настроен на старый адрес сети'),
        sub: T('Сервер теперь {new}, а Runtipi помнит {old}: ссылки на приложения в Runtipi не открываются.', { new: tip.new || '—', old: tip.old || '—' }), btn: T('Исправить'), act: 'tipiip' });
      if (stopped.length) attn.push({ title: T('Остановлены контейнеры: {n}', { n: stopped.length }), sub: stopped.slice(0, 4).map(c => c.name).join(', ') + (stopped.length > 4 ? ' …' : ''), btn: T('Контейнеры'), act: 'ct' });
      const tcrit = over('tempC', st.cpuTemp, 85), twarn = over('tempW', st.cpuTemp, 75);
      if (tcrit) attn.push({ title: T('Температура процессора близка к критической'), sub: st.cpuTemp + ' °C. ' + T('Снизьте нагрузку и проверьте вентиляцию.') });
      else if (twarn) attn.push({ title: T('Высокая температура процессора'), sub: st.cpuTemp + ' °C. ' + T('Проверьте вентиляцию, не закрывайте корпус.') });
      if (over('ram', rp, 80)) attn.push({ title: T('Мало оперативной памяти'), sub: T('Занято {x}.', { x: usedOf(st.ram.used, st.ram.total) }) + ' ' + T('Остановите ненужные контейнеры.'), btn: T('Контейнеры'), act: 'ct' });
      if (over('sto', hasSto && sto.used != null ? dp : null, 90)) attn.push({ title: T('Хранилище почти заполнено'), sub: T('Занято {x}.', { x: usedOf(sto.used, sto.total) }) + ' ' + T('Освободите место или добавьте диски большего объёма.'), btn: T('Диски и RAID'), act: 'raid' });
      extras.forEach(x => { if (over('x' + x.name, x.total ? pct(x.used, x.total) : null, 90)) attn.push({ title: T('Массив {x} почти заполнен', { x: x.name }), sub: T('Занято {x}.', { x: usedOf(x.used, x.total) }), btn: T('Диски и RAID'), act: 'raid' }); });
      if (over('sys', sp, 80)) attn.push({ title: T('Системный диск почти заполнен'), sub: T('Занято {x}.', { x: usedOf(st.sys.used, st.sys.total) }) + ' ' + T('Удалите ненужное или очистите журналы.') });
      // Одна строка «Подключение»: чем подключён сервер (кабель или Wi-Fi) и что доступно
      const via = st.lan && st.lan.wireless ? 'Wi-Fi' : T('Кабель') + speedText(st.lan && st.lan.speed);
      const statuses = [
        { label: T('Подключение'), text: !lan ? T('нет сети') : via + ' · ' + (inet ? T('интернет есть') : T('только локальная сеть')), color: lan && inet ? GREEN : YELLOW }
      ];
      return {
        meters, statuses, netLink: { wifi: !!(st.lan && st.lan.wireless), title: !lan ? T('нет сети') : via, sub: !lan ? '' : inet ? T('интернет есть') : T('только локальная сеть'), color: lan && inet ? GREEN : YELLOW }, attn, smart: sm, smartColor, smartText, raidStatus, raidText, raidColor, diskText, diskColor, diskFree, raidAttn, bkHint: bh,
        netText: !lan ? T('нет сети') : (!inet ? T('нет интернета') : T('в сети')), netColor: lan && inet ? GREEN : YELLOW,
        vpnText: vs === 'connected' && vpnWhere ? T('подключён') + ' · ' + vpnWhere : (VPN_TXT[vs] ? T(VPN_TXT[vs]) : '…'), vpnColor: VPN_COL[vs] || GREY,
        vpnShort: vs === 'connected' ? (vpnCountry || T('подключён')) : (VPN_TXT[vs] ? T(VPN_TXT[vs]) : '…'),
        vpnBtn: shown ? countryRu(shown.iso, shown.country) + (shown.city ? ' · ' + shown.city : '') : T('Выбрать'),
        // пинг до этого места: свежий из списка мест, если он уже загружен, иначе запомненный при выборе
        vpnPing: shown ? ((s.vpnLocs || []).find(l => vpnSame(l, shown)) || shown).ping : null,
        vpnShow: !!st.vpn && vs !== 'not_installed',   // AdGuard VPN не установлен — его настроек и статуса нигде нет
        vpnSub: vs === 'connected' ? T('Домашняя сеть работает в обход VPN.')
          : vs === 'disconnected' ? T('Домашняя сеть работает в обход VPN.')
          : vs === 'not_logged_in' ? T('Нет входа.')
          : vs === 'not_installed' ? T('Не установлен. Установка: sudo ./install-vpn.sh')
          : (vpn.error || T('Служба VPN не ответила.')),
        vpnOn: !!vpn.connected,
        vpnLogin: vs === 'not_logged_in'
      };
    }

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
    }
    setEnergyPrice(text) {
      const v = parsePrice(text);
      this.setState(v == null ? { enPriceText: text } : { enPriceText: text, energyPrice: v });
    }
    // Окно «Цена за 1 кВт·ч» (как в артефакте): цена и валюта, «Готово» или «Отмена».
    openEnPrice() {
      this.idle = 0;
      this.enBefore = { price: this.state.energyPrice, cur: this.state.energyCurrency };
      this.setState({ enOpen: true, enPriceText: null });
    }
    cancelEnPrice() {   // «Отмена» и «Назад»: прежние цена и валюта
      const b = this.enBefore || {};
      this.setState({ enOpen: false, enPriceText: null, energyPrice: b.price != null ? b.price : this.state.energyPrice, energyCurrency: b.cur || this.state.energyCurrency });
    }
    closeEnPrice() {    // «Готово»: неверная цена не сохраняется
      const t = this.state.enPriceText;
      if (t != null && parsePrice(t) == null) return this.cancelEnPrice();
      this.setState({ enOpen: false, enPriceText: null });
    }
    // Окно «Город»: поле ввода, «Готово» или «Отмена» (прежний город).
    openCity() {
      this.idle = 0; this.cityBefore = this.state.city;
      this.setState({ cityOpen: true });
    }
    cancelCity() { this.setState({ cityOpen: false, city: this.cityBefore != null ? this.cityBefore : this.state.city }); }
    closeCity() { this.setState({ cityOpen: false, city: this.state.city.trim() }); }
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
    }

    // ---------- дата, время и часовой пояс сервера (sysclock.py, timedatectl) ----------
    // ---------- Настройки → Пульт и ввод → «Аэромышь» ----------
    async ptrLoad() {
      const r = await S.call('pointers', {});
      if (r && r.ok) this.setState({ ptrs: r.devices || [] });
    }
    ptrToggle(d, on) {
      const off = this.state.pointerOff.filter(x => x !== d.id);
      if (!on) off.push(d.id);
      this.setState({ pointerOff: off });
      this.notify(on ? T('Указатель включён: {x}', { x: d.name }) : T('Указатель отключён: {x}', { x: d.name }));
    }
    // ---------- Настройки → Изображение и звук ----------
    async outLoad() {
      const r = await S.call('outputs', {});
      if (r && r.ok) this.setState({ outData: r });
    }
    async outAudio(r) {
      if (r.audio) return;
      const res = await S.call('outputsAudio', { id: r.id });
      if (res && res.ok) this.notify(T('Звук: {x}', { x: r.label }));
      else this.notify(T('Звук не переключён: {x}', { x: (res && res.error) || '?' }));
      this.outLoad();
    }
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
    }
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
    }
    outConfirmStop() {
      clearInterval(this.outConfirmT);
      this.outConfirmT = null;
      if (this.state.outConfirm) this.setState({ outConfirm: null });
    }
    async outConfirmAnswer(keep) {
      this.outConfirmStop();
      await S.call('outputsConfirm', { keep });
      if (!keep) { this.notify(T('Настройки выходов возвращены')); setTimeout(() => this.outLoad(), 1500); }
    }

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
    }

    // Настройки → Изображение и звук: чем включаются и выключаются телевизор, монитор и ресивер (devpower.py)
    pwLoad() { S.call('devPowerStatus', {}).then(r => { if (r && r.ok) this.setState({ pwStatus: r }); }); }
    setDevPower(device, patch, done) {
      this.setState(s => ({ devPower: Object.assign({}, s.devPower, { [device]: Object.assign({}, (s.devPower || {})[device], patch) }) }),
        () => this.flushSettings().then(() => { this.pwLoad(); if (done) done(); }));
    }
    devPowerTest(device, on) {
      this.flushSettings().then(() => S.call('devPower', { devices: [device], on })).then(r => this.notify(window.SlimhubVoice.powerText(r && r.results, on)));
    }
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
    }

    // Голосовой помощник: фокус на настройку item (catalog.py) в открытой вкладке; окно или список — сразу открыть.
    // Вкладка дорисовывается не сразу (выходы, часы), поэтому элемент ищется несколько раз.
    focusSetting(item) {
      let tries = 0;
      const title = T(item.title), section = item.section ? T(item.section) : '';
      const text = el => (el ? (el.textContent || '').trim() : '');
      const find = col => {
        const els = visibleFocusables(col);
        const row = els.find(el => el.getAttribute('aria-label') === title || text(el.querySelector('span')) === title);
        if (row) return row;
        // переключатель: подпись — в соседней части строки
        for (const span of col.querySelectorAll('span')) {
          if (text(span) !== title || span.classList.contains('gh')) continue;
          for (let box = span.parentElement; box && box !== col && !box.classList.contains('grp'); box = box.parentElement) {
            const near = els.find(el => box.contains(el));
            if (near) return near;
          }
        }
        const head = Array.from(col.querySelectorAll('.gh')).find(g => { const x = text(g.firstChild); return x === title || x === section; });
        return head ? els.find(el => head.parentElement.contains(el)) : null;
      };
      const step = () => {
        if (!this.state.settings || this.state.tab !== item.tab) return;      // человек уже ушёл из раздела
        const root = this.modalRoot('settings'), col = root && root.querySelector('[data-col="c0"]');
        const hit = col && find(col);
        const el = hit || (tries >= 15 && col && visibleFocusables(col)[0]);
        if (el) {
          focusEl(el);
          if (hit && (item.kind === 'window' || item.kind === 'choice')) el.click();
          return;
        }
        if (++tries <= 15) setTimeout(step, 120);
      };
      setTimeout(step, 120);
    }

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
    }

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
    }

    clockLoad() {
      return S.call('clockState', {}).then(r => { if (r) this.setState({ clock: r }); return r; });
    }
    // {tz} | {ntp} | {time}: ответ — новое состояние часов или ошибка ({ok: false, error})
    clockSet(args) {
      return S.call('clockSet', args).then(r => {
        if (r && r.ok) { this.setState({ clock: r }); return r; }
        return r || { ok: false, error: T('нет ответа') };
      });
    }
    // Пояс сервера: из события stats (меняется и без лаунчера), иначе из ответа timedatectl, иначе при запуске
    clockTz() { const s = this.state; return (s.stats && s.stats.tz) || (s.clock && s.clock.tz) || S.boot.tz || null; }
    setNtp(on) {
      const c = this.state.clock;
      if (!c) return;
      if (on && !c.canNtp) { this.notify(T('Служба синхронизации времени не установлена: sudo ./install.sh')); return; }
      this.setState({ clock: { ...c, ntp: on } });
      this.clockSet({ ntp: on }).then(r => {
        if (r.ok) this.notify(on ? T('Синхронизация времени по сети включена') : T('Синхронизация времени по сети выключена'));
        else { this.setState({ clock: { ...this.state.clock, ntp: c.ntp } }); this.notify(r.error); }
      });
    }
    openTz() {
      this.setState({ tzOpen: true, tzQ: '', tzErr: '' });
      if (!this.state.tzZones) S.call('clockZones', {}).then(r => {
        if (r && r.ok) this.setState({ tzZones: r.zones });
        else this.setState({ tzZones: [], tzErr: (r && r.error) || T('нет ответа') });
      });
    }
    pickTz(id) {
      this.setState({ tzOpen: false });
      if (id === this.clockTz()) return;
      this.clockSet({ tz: id }).then(r => this.notify(r.ok ? T('Часовой пояс: {x}', { x: tzLabel(id) }) : r.error));
    }
    openTime() {
      const w = wall(new Date(), this.clockTz()), p2 = x => String(x).padStart(2, '0');
      this.setState({ timeOpen: true, tmD: p2(w.d), tmM: p2(w.mo), tmY: String(w.y), tmH: p2(w.h), tmMin: p2(w.mi), tmErr: '', tmBusy: false });
    }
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
    }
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
      <input class="in" aria-label=${T('Поиск: город или регион латиницей')} placeholder=${ph} maxlength="40" value=${s.tzQ} onInput=${e => this.setState({ tzQ: e.target.value })}/>
      ${!s.tzZones ? html`<span style="font-size: 14px; color: #8B98A7">${T('Загрузка…')}</span>` : null}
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
    }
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
    }

    // ---------- раскладки физической клавиатуры (xkb.py: sway и ~/.config/slimhub/sway-keyboard.conf) ----------
    hwLoad() {
      return S.call('kbState', {}).then(r => { if (r) this.setState({ hw: r }); return r; });
    }
    openHw() {
      const lang = window.SlimhubI18n.lang;
      this.setState({ hwOpen: true, hwStep: 'list', hwQ: '', hwPick: null, hwErr: '' });
      this.hwLoad();
      if (!this.state.hwCat || this.state.hwCatLang !== lang)
        S.call('kbCatalog', { lang }).then(r => this.setState(r && r.ok ? { hwCat: r, hwCatLang: lang } : { hwErr: (r && r.error) || T('нет ответа') }));
    }
    hwBack() {
      const st = this.state.hwStep;
      if (st === 'list') return this.setState({ hwOpen: false });
      this.hwGo(st === 'variant' ? 'add' : 'list');
    }
    // Шаг окна: фокус — на главный элемент нового шага (поле поиска, первый вариант, кнопка «Добавить»)
    hwGo(step, extra) {
      this.setState({ hwStep: step, hwErr: '', ...(extra || {}) }, () => {
        const root = this.modalRoot('hwOpen'), el = root && root.querySelector('[data-autofocus]');
        if (el) focusEl(el);
      });
    }
    // Название раскладки из списка xkb-data: «Русский», «Русский (фонетическая)»; списка ещё нет — код
    hwName(x) {
      const cat = this.state.hwCat, l = cat && cat.layouts.find(y => y.id === x.layout);
      if (!l) return x.layout + (x.variant ? ' (' + x.variant + ')' : '');
      const v = x.variant && l.variants.find(y => y.id === x.variant);
      return v ? v.name : l.name;
    }
    hwShort(x) { return x.layout.toUpperCase() + (x.variant ? ' · ' + x.variant : ''); }
    hwCur() { const h = this.state.hw; return h && h.ok ? h : null; }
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
    }
    hwAdd(layout, variant) {
      const h = this.hwCur();
      if (!h) return;
      if (h.layouts.some(x => x.layout === layout && (x.variant || '') === variant)) { this.notify(T('Эта раскладка уже выбрана')); return; }
      if (h.layouts.length >= (h.max || 4)) { this.notify(T('Не больше {n} раскладок', { n: h.max || 4 })); return; }
      const item = { layout, variant };
      this.hwApply(h.layouts.concat(item), h.switch, T('Раскладка добавлена: {x}', { x: this.hwName(item) })).then(r => { if (r) this.hwGo('list'); });
    }
    hwRemove(i) {
      const h = this.hwCur();
      if (!h) return;
      if (h.layouts.length <= 1) { this.notify(T('Нужна хотя бы одна раскладка')); return; }
      const x = h.layouts[i];
      this.hwApply(h.layouts.filter((_, j) => j !== i), h.switch, T('Раскладка убрана: {x}', { x: this.hwName(x) }));
    }
    hwMove(i, d) {
      const h = this.hwCur();
      if (!h || i + d < 0 || i + d >= h.layouts.length) return;
      const l = h.layouts.slice();
      [l[i], l[i + d]] = [l[i + d], l[i]];
      this.hwApply(l, h.switch, i + d === 0 || i === 0 ? T('Основная раскладка: {x}', { x: this.hwName(l[0]) }) : null);
    }
    // Сочетания переключения: до двух; в старых ответах бывала одна строка
    hwSwitchList(h) { return [].concat((h && h.switch) || []); }
    hwSwitchNames(sw) {
      const cat = this.state.hwCat, list = [].concat(sw || []);
      return list.map(id => ((cat && cat.switch.find(o => o.id === id)) || {}).name || id).join(' · ');
    }
    hwToggleSwitch(id) {
      const h = this.hwCur(), cat = this.state.hwCat;
      if (!h || !cat) return;
      const cur = this.hwSwitchList(h), on = cur.includes(id);
      if (on && cur.length === 1) { this.notify(T('Нужно хотя бы одно сочетание')); return; }
      if (!on && cur.length >= 2) { this.notify(T('Не больше двух сочетаний: сначала снимите одно')); return; }
      const next = on ? cur.filter(x => x !== id) : cur.concat(id);
      const name = (cat.switch.find(o => o.id === id) || {}).name || id;
      this.hwApply(h.layouts, cat.switch.map(o => o.id).filter(x => next.includes(x)), T(on ? 'Сочетание убрано: {x}' : 'Сочетание добавлено: {x}', { x: name }));
    }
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
      <input class="in" data-autofocus aria-label=${T('Поиск: язык или страна')} placeholder=${T('Поиск: язык или страна')} maxlength="40" value=${s.hwQ} onInput=${e => this.setState({ hwQ: e.target.value })}/>
      ${!cat && !err ? html`<span style="font-size: 14px; color: #8B98A7">${T('Загрузка…')}</span>` : null}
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
      ${!h && !err ? html`<span style="font-size: 14px; color: #8B98A7">${T('Загрузка…')}</span>` : null}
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
    }

    // Включённые раскладки экранной клавиатуры (в порядке KB_LANGS); хотя бы одна включена всегда.
    kbList() {
      const v = this.state.kbLayouts;
      const l = KB_LANGS.map(x => x[0]).filter(c => Array.isArray(v) && v.includes(c));
      return l.length ? l : KB_LANGS.map(x => x[0]);
    }
    toggleKb(code) {
      const on = this.kbList();
      if (on.includes(code) && on.length === 1) { this.notify(T('Нужна хотя бы одна раскладка')); return; }
      const next = on.includes(code) ? on.filter(x => x !== code) : on.concat(code);
      this.setState({ kbLayouts: KB_LANGS.map(x => x[0]).filter(c => next.includes(c)) });
    }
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
    }

    // ---------- здоровье дисков (SMART) ----------
    openSmart() { this.setState({ smartOpen: true }); }
    // «Требует внимания» → «Исправить»: Runtipi перезапускается с текущим адресом (приложения не трогаются), до двух минут
    fixTipiIp() {
      if (this.tipiFixing) return;
      this.tipiFixing = true;
      this.notify(T('Ставлю в Runtipi текущий адрес сервера…'));
      S.call('tipiIpFix', {}).then(r => {
        this.tipiFixing = false;
        this.notify(r && r.ok ? T('Адрес Runtipi исправлен: {x}', { x: r.new || '' }) : T('Не удалось исправить адрес Runtipi. Перезагрузите сервер.'));
      });
    }
    smartRole(d) { return d.role === 'system' ? T('системный диск') : d.role === 'raid' ? T('диск RAID') : T('другой диск'); }
    smartProblem(p) {
      const text = {
        health_failed: 'самопроверка SMART не пройдена', attr_failing: 'атрибут SMART ниже порога', pending: 'нечитаемые секторы: {n}',
        uncorrectable: 'неисправимые секторы: {n}', reallocated: 'переназначенные секторы: {n}', reported: 'неисправленные ошибки чтения: {n}',
        crc: 'растут ошибки передачи (проверьте кабель)', nvme_warning: 'критическое предупреждение NVMe', spare_low: 'заканчиваются резервные блоки',
        media_errors: 'ошибки носителя: {n}', wear: 'износ: {n} %', temp: 'температура {n} °C', temp_high: 'перегрев: {n} °C'
      }[p.code];
      return text ? T(text, { n: p.value }) : p.code;
    }
    renderSmart() {
      const sm = (this.state.stats || {}).smart || { disks: [], age: 0 };
      const close = () => this.setState({ smartOpen: false });
      const color = l => (l === 'crit' || l === 'warn' ? YELLOW : l === 'ok' ? GREEN : GREY);
      const word = l => l === 'crit' ? T('опасно') : l === 'warn' ? T('внимание') : l === 'ok' ? T('в норме') : T('нет данных');
      const facts = d => [this.smartRole(d), Math.round(d.size / 1e9) + ' ' + T('ГБ'), d.temp != null ? d.temp + ' °C' : null,
        d.wear != null ? T('износ: {n} %', { n: d.wear }) : null, d.hours != null ? T('наработка: {n} ч', { n: d.hours }) : null,
        d.asleep ? T('спит') : null].filter(Boolean).join(' · ');
      return html`
  <div data-modal="smartOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Здоровье дисков')} onClick=${e => e.stopPropagation()} style="width: min(640px, calc(100% - 64px)); max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Здоровье дисков')}</span>
      <span style=${'font-size: 14px; color: ' + (sm.stale ? '#FFE600' : '#8B98A7')}>${T('Проверено {n} мин назад', { n: Math.round(sm.age / 60) })}</span>
      ${sm.disks.map(d => html`
        <div style="display: flex; flex-direction: column; gap: 4px; padding: 14px 18px; border-radius: 12px; border: 1px solid rgba(255,255,255,.08); font-size: 15px">
          <span style="display: flex; justify-content: space-between; gap: 12px"><span style="font-weight: 600">${d.model}</span><span style=${'color: ' + color(d.level)}>● ${word(d.level)}</span></span>
          <span style="font-size: 13px; font-weight: 400; color: #8B98A7">${facts(d)}</span>
          ${d.problems.length ? html`<span style=${'font-size: 13px; font-weight: 400; color: ' + color(d.level)}>${d.problems.map(p => this.smartProblem(p)).join(', ')}</span>` : null}
        </div>`)}
      <div data-nav-row style="display: flex; justify-content: flex-end"><button class="btn" data-autofocus="true" onClick=${close}>${T('Закрыть')}</button></div>
    </div>
  </div>`;
    }

    // Общее окно выбора из нескольких вариантов (параметры строки задаёт choice() в renderSettings).
    renderChoice() {
      const def = (this.chDefs || {})[this.state.chOpen];
      if (!def) return null;
      const close = () => this.setState({ chOpen: null });
      // Крупные карточки с описанием («Поведение экранной клавиатуры»): шире, свободнее, «Отмена» внизу
      if (def.cards) return html`
  <div data-modal="chOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${def.title} onClick=${e => e.stopPropagation()} style=${'width: min(' + (def.width || 560) + 'px, calc(100% - 64px)); max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 32px; display: flex; flex-direction: column; gap: 22px; animation: zoom .25s both'}>
      <div style="display: flex; flex-direction: column; gap: 8px">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${def.title}</span>
        ${def.sub ? html`<span style="font-size: 14px; line-height: 1.5; color: #8B98A7">${def.sub}</span>` : null}
      </div>
      <div role="radiogroup" aria-label=${def.title} style="display: flex; flex-direction: column; gap: 12px">
        ${def.items.map(o => { const on = /\bon\b/.test(o.cls); return html`
          <button class="btn" role="radio" aria-checked=${on ? 'true' : 'false'} data-autofocus=${on ? 'true' : null} onClick=${() => { o.pick(); this.setState({ chOpen: null }); }}
            style=${'display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; height: auto; min-height: 76px; padding: 16px 20px;'}>
            <span style="display: flex; flex-direction: column; gap: 6px; text-align: left">
              <span style="font-size: 17px; font-weight: 600">${o.label}</span>
              ${o.desc ? html`<span style="font-size: 14px; font-weight: 400; line-height: 1.5; color: #8B98A7">${o.desc}</span>` : null}
            </span>
          </button>`; })}
      </div>
    </div>
  </div>`;
      return html`
  <div data-modal="chOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${def.title} onClick=${e => e.stopPropagation()} style=${'width: ' + (def.width ? 'min(' + def.width + 'px, calc(100% - 64px))' : '400px') + '; max-height: 90%; overflow-y: auto; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both'}>
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${def.title}</span>
      <div role="radiogroup" aria-label=${def.title} style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px">
        ${def.items.map(o => { const on = /\bon\b/.test(o.cls); return html`
          <button class="btn" role="radio" aria-checked=${on ? 'true' : 'false'} data-autofocus=${on ? 'true' : null} onClick=${() => { o.pick(); this.setState({ chOpen: null }); }}
            style=${'display: flex; justify-content: space-between; align-items: center; gap: 12px;' + (o.desc ? ' padding-top: 10px; padding-bottom: 10px;' : '')}>
            <span style="display: flex; flex-direction: column; gap: 3px; text-align: left">
              <span style="display: flex; align-items: center; gap: 10px">${o.swatch ? html`<span class="dot" style=${'background: ' + o.swatch}></span>` : null}${o.label}</span>
              ${o.desc ? html`<span style="font-size: 13px; font-weight: 400; color: #8B98A7">${o.desc}</span>` : null}
            </span>
          </button>`; })}
      </div>
      ${def.note ? html`<span style="font-size: 13px; color: #8B98A7">${def.note}</span>` : null}
    </div>
  </div>`;
    }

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
    }

    energyBlock(en) {
      return html`
        <section class="grp"><span class="gh">${T('Энергопотребление')}</span>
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
          ${en.ok ? html`<span style="font-size: 12px; color: #8B98A7; padding-top: 14px; border-top: 1px solid rgba(255,255,255,.07)">${en.basis}</span>` : null}
        </section>`;
    }

    // Окно «Энергопотребление» (Настройки → Система → Сервер): мощность, график за сутки, доли узлов и прогноз
    renderEnInfo() {
      const close = () => this.setState({ enInfo: false }), en = this.energyVals();
      return html`
  <div data-modal="enInfo" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Энергопотребление')} onClick=${e => e.stopPropagation()} style="width: 560px; max-height: 680px; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 26px 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      ${this.energyBlock(en)}
      <div data-nav-row style="display: flex; justify-content: flex-end"><button class="btn" data-autofocus onClick=${close}>${T('Закрыть')}</button></div>
    </div>
  </div>`;
    }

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
    }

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
    }

    // Кнопка «Bluetooth ›» там же: справа подключённые устройства или состояние. Нет адаптера — кнопки нет.
    btVals() {
      const b = this.state.stats && this.state.stats.bt;
      if (!b || b.reason === 'no_adapter' || b.reason === 'pending') return null;
      const WHY = { no_bluez: 'BlueZ не установлен: sudo ./install.sh', bluez_down: 'Служба Bluetooth не запущена',
        bluez_error: 'Служба Bluetooth не ответила', no_controller: 'Служба Bluetooth не видит адаптер', denied: 'Нет прав на Bluetooth: sudo ./install.sh (группа bluetooth)' };
      if (!b.available) return { val: T('недоступен'), color: YELLOW, sub: T(WHY[b.reason] || 'Служба Bluetooth не ответила'), btn: false };
      if (!b.powered) return { val: T('выключен'), color: GREY, btn: true };
      const names = (b.connected || []).map(d => d.name);
      if (!names.length) return { val: T('нет устройств'), color: GREY, btn: true };
      return { val: names.join(', '), color: GREEN, btn: true };
    }

    // ---------- отрисовка ----------
    render() {
      const s = this.state, n = s.now, pad = x => String(x).padStart(2, '0');
      const sys = this.sysVals();
      const wc = wall(n, this.clockTz());   // часы в поясе сервера
      let h = wc.h, ampm = '';
      if (!s.h24) { ampm = h < 12 ? 'AM' : 'PM'; h = h % 12 || 12; }
      const hh = pad(h), mm = pad(wc.mi), ss = pad(wc.s);
      let date;
      try { date = n.toLocaleDateString(locale(), { weekday: 'long', day: 'numeric', month: 'long', ...(wc.tz ? { timeZone: wc.tz } : {}) }); }
      catch (e) { date = n.toLocaleDateString(locale(), { weekday: 'long', day: 'numeric', month: 'long' }); }
      const th = THEMES[s.theme] || THEMES.teal;
      const temp = tempText(s.weather, s.units);
      const w = s.weather;
      const wIcon = (w && w.ok && I.weather[w.icon]) || I.weather.cloud;
      const wSub = (s.city || '—') + (w ? (w.ok ? ' · ' + w.text : ' · ' + T('нет данных')) : '');
      const sw = on => (on ? 'sw on' : 'sw');
      const mk = (opts, cur, key, msg) => opts.map(o => ({ label: o[1], cls: o[0] === cur ? 'pill on' : 'pill', pick: () => { this.idle = 0; this.setState({ [key]: o[0] }); if (msg && o[0] !== cur) this.notify(msg(o)); } }));
      const icon = (k, size) => html`<svg width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${(I.tile[k] || I.tile.apps)()}</svg>`;
      // Значок плитки; у заготовки приглушён. На заготовке — плашка «Установить» (ibadge).
      const pic = (item, size) => (item.ph ? html`<span style="display: flex; opacity: .5">${icon(item.icon, size)}</span>` : icon(item.icon, size));
      const tsub = t => T(t.sub);
      const ibadge = html`<span class="ibadge">${T('Установить')}</span>`;   // плашка на примерах: программа ещё не установлена

      const vis = s.tiles.filter(t => t.visible);
      const citems = [
        ...vis.map(t => ({ name: T(t.name), sub: tsub(t), icon: t.icon, ph: !!t.ph, act: () => this.openTile(t.id) })),
        ...(s.showAddTile ? [{ name: T('Добавить'), sub: T('новый ярлык'), icon: 'add', act: () => this.openAdd('app') }] : [])
      ];
      const cn = Math.max(citems.length, 1);
      const ci = s.loop ? ((s.ci % cn) + cn) % cn : Math.min(Math.max(s.ci, 0), cn - 1);
      this.cn = cn; this.ciNow = ci; this.curAct = citems[ci] ? citems[ci].act : null; this.curTileId = vis[ci] ? vis[ci].id : null;
      // Сетка: колонки считаются из ширины сцены (поля по 150) и размера плитки (200 + промежуток 28),
      // рядов на странице — из высоты (2 при 720, больше на портретном экране).
      // Строки заданы явно — стрелки ходят по ним, без измерения координат.
      const SW = s.stageW, SH = s.stageH, dy = Math.round((SH - 720) / 2);
      const cols = Math.max(1, Math.floor(((SW - 300) + 28) / (200 + 28)));
      const gridRowsPer = Math.max(2, Math.min(4, 2 + Math.floor((SH - 720) / 200)));
      this.gridCols = cols;
      const gridItems = [
        ...vis.map((t, i) => ({ t, i })),
        ...(s.showAddTile ? [{ add: true, i: vis.length }] : [])
      ];
      const gridRows = [];
      for (let i = 0; i < gridItems.length; i += cols) gridRows.push(gridItems.slice(i, i + cols));
      // Сетка листается страницами по gridRowsPer рядов (8 ярлыков при 4×2); страница — та, где выбранный ярлык.
      const gridPer = cols * gridRowsPer, gridPages = [];
      for (let i = 0; i < gridRows.length; i += gridRowsPer) gridPages.push(gridRows.slice(i, i + gridRowsPer));
      const gp = Math.floor(ci / gridPer);
      this.gridPer = gridPer; this.gridTotal = gridItems.length;
      const carousel = citems.map((c, i) => {
        let off = i - ci;
        if (s.loop) { off = ((off % cn) + cn) % cn; if (off > cn / 2) off -= cn; }
        const a = Math.abs(off);
        return {
          ...c, cur: a === 0, x: off * 250, sc: a === 0 ? 1.15 : (a === 1 ? 0.9 : 0.78),
          op: a === 0 ? 1 : (a === 1 ? 0.85 : (a === 2 ? 0.45 : (a === 3 && s.stageW >= 1600 ? 0.2 : 0))), z: 10 - a, pe: a <= 2 ? 'auto' : 'none',
          y: off * 76, ls: a === 0 ? 1 : (a === 1 ? 0.7 : 0.58), lop: a === 0 ? 1 : (a === 1 ? 0.6 : (a === 2 ? 0.28 : 0)), subOp: a === 0 ? 1 : 0,
          bd: 'solid ' + (a === 0 ? 'var(--acc)' : 'transparent'), bg: a === 0 ? 'rgba(0,0,0,.9)' : 'rgba(0,0,0,.32)',
          click: () => (off === 0 ? c.act() : this.go(off))
        };
      });
      const subVis = s.showSub ? 'visible' : 'hidden';

      // фон
      const customBg = (S.boot.wallpapers || []);
      const cb = customBg.find(x => x.id === s.bg);
      const bgCss = cb ? '#000 url("' + cb.url + '") 50% 50%/cover no-repeat' : (BUILTIN_BG[s.bg] || BUILTIN_BG.dark);
      const isPhoto = ['cinema', 'wave', 'hex'].includes(s.bg) || !!cb;

      // подтверждения
      const delT = s.tiles.find(t => t.id === s.confirmArg);
      const conf = {
        cecRemoteOff: [T('Отключить пульт телевизора?'), T('Если другого пульта или клавиатуры нет, вернуть настройку будет нечем.'), T('Отключить'), 'btn'],
        keysReset: [T('Сбросить управление?'), T('Кнопки, повтор при удержании и кнопка питания вернутся к стандартным.'), T('Сбросить'), 'btn'],
        delete: delT && delT.ph
          ? [T('Удалить пример «{name}»?', { name: T(delT.name) }), T('Пример больше не появится.'), T('Удалить'), 'btn']
          : [T('Удалить ярлык «{name}»?', { name: delT ? T(delT.name) : '' }), delT && delT.rt ? T('Приложение в Runtipi останется.') : T('Программа на сервере останется.'), T('Удалить'), 'btn'],
        relaunch: [T('Перезапустить лаунчер?'), T('Открытые приложения продолжат работать.'), T('Перезапустить'), 'btn'],
        reboot: [T('Перезагрузить сервер?'), T('Медиатека, фото и сетевые папки будут недоступны около минуты.'), T('Перезагрузить'), 'btn'],
        poweroff: [T('Выключить сервер?'), T('Медиатека, фото и сетевые папки станут недоступны. Включить снова — кнопкой на корпусе.'), T('Выключить'), 'btn pwr']
      }[s.confirm] || ['', '', '', 'btn'];
      const doConfirm = () => (s.confirm === 'cecRemoteOff' ? (this.cancelConfirm(), this.setState({ cecRemote: false }), this.notify(T('Пульт телевизора отключён'))) : s.confirm === 'keysReset' ? this.resetKeys() : s.confirm === 'delete' ? this.deleteTile(s.confirmArg) : this.power(s.confirm));
      // Из меню питания: «Отмена»/«Назад» в подтверждении возвращает в меню питания (на уровень ниже).
      const ask = c => () => this.setState({ confirm: c, confirmBack: this.state.powerOpen ? 'power' : null, powerOpen: false });
      const askRelaunch = ask('relaunch'), askReboot = ask('reboot'), askOff = ask('poweroff');

      // контейнеры
      const stCol = { up: GREEN, restart: YELLOW, down: YELLOW };
      const stTxt = { up: T('работает'), restart: T('перезапуск'), down: T('остановлен') };
      const ctData = s.containers;
      const ct = ctData && ctData.ok ? ctData.list.map(c => ({ name: c.name, app: c.app, color: stCol[c.state] || GREY, state: (stTxt[c.state] || c.state) + (c.uptime ? ' · ' + c.uptime : ''), ok: c.state === 'up' })) : [];
      const ctSummary = !ctData ? '…' : (ctData.ok ? T('{a} из {b}', { a: ct.filter(c => c.ok).length, b: ct.length }) : T('нет доступа'));

      // список ярлыков в настройках
      // Корзина и способ открытия — в окне «Ярлык» (нажатие на название), в строке только порядок и видимость.
      const list = s.tiles.map((t, i) => ({
        ...t,
        name: T(t.name),
        kindLabel: t.ph ? 'Runtipi · ' + T(t.sub || 'приложение')
          : t.rt ? 'Runtipi · ' + t.target.replace(/^https?:\/\//, '')
          : t.kind === 'url' ? (t.mode === 'app' ? T('Киоск') : T('Вкладка')) + ' · ' + t.target.replace(/^https?:\/\//, '')
          : T('Программа') + ' · ' + (T(t.sub) || t.target),
        up: () => this.move(i, -1), down: () => this.move(i, 1),
        toggle: () => { this.patch(i, { visible: !t.visible }); this.notify(t.visible ? T('Ярлык «{name}» скрыт', { name: T(t.name) }) : T('Ярлык «{name}» показан', { name: T(t.name) })); },
        edit: () => this.openTileEdit(t.id)
      }));

      const toasts = [0, 1, 2, 3].map(k => { const t = s.toasts.find(x => x.slot === k); return { id: k, top: (k * 56) + 'px', vis: t ? 'visible' : 'hidden', text: t ? t.text : '', anim: !t ? 'none' : (t.out ? 'toastOut .35s cubic-bezier(.4,0,1,1) both' : 'toastIn .4s cubic-bezier(.2,.8,.2,1) both') }; });

      const info = S.boot.sysinfo || {};
      const cur = s.tiles.find(t => t.id === s.openId);
      const bws = (S.boot.config && S.boot.config.browserWorkspace) || 2;

      const pills = arr => arr.map(o => html`<button class=${o.cls} onClick=${o.pick}>${o.swatch ? html`<span class="dot" style=${'background: ' + o.swatch}></span>` : null}${o.label}</button>`);
      const toggleRow = (title, sub, on, flip, label) => html`
        <div style="display: flex; justify-content: space-between; align-items: center; gap: 16px">
          <div style="display: flex; flex-direction: column; gap: 2px"><span style="font-weight: 600">${title}</span>${sub ? html`<span style="font-size: 13px; color: #8B98A7">${sub}</span>` : null}</div>
          <button class=${sw(on)} aria-label=${label || title} onClick=${flip}></button>
        </div>`;
      const flip = (key, offMsg, onMsg) => () => { const v = this.state[key]; this.setState({ [key]: !v }); this.notify(v ? offMsg : onMsg); };

      const themeOpts = Object.keys(THEMES).map(k => ({ label: T(THEMES[k].label), swatch: THEMES[k].acc, cls: s.theme === k ? 'pill on' : 'pill', pick: () => { this.setState({ theme: k, bg: { red: 'cinema', teal: 'wave', blue: 'hex' }[k], bgDim: 50 }); if (k !== s.theme) this.notify(T('Тема: {x}', { x: T(THEMES[k].label) })); } }));
      const bgList = [['cinema', T('Заставка: кинозал')], ['wave', T('Заставка: волны')], ['hex', T('Заставка: соты')], ['dark', T('Тёмно-синий')], ['black', T('Чёрный')], ...customBg.map(x => [x.id, T('Своя: {name}', { name: x.name })])];
      const bgOpts = mk(bgList, s.bg, 'bg', o => T('Фон: {x}', { x: o[1].replace(T('Заставка: '), '') }));

      const rootStyle = `position: relative; width: ${SW}px; height: ${SH}px; overflow: hidden; background: #000; color: #E6EDF3; font-family: Inter, sans-serif; text-shadow: 0 1px 3px rgba(0,0,0,.55); --acc: ${th.acc}; --acc-text: ${th.accText}; --acc-ink: ${th.accInk}; --acc-soft: ${th.accSoft}; --on-bg: ${th.onBg}; --on-bd: ${th.onBd}; --on-ink: ${th.onInk}`;
      const onWheel = e => { const now = Date.now(); if (now - (this.lastWheel || 0) < 350) return; this.lastWheel = now; this.go(e.deltaY + e.deltaX > 0 ? 1 : -1); };

      const onGridWheel = e => { const now = Date.now(); if (now - (this.lastWheel || 0) < 450) return; this.lastWheel = now; this.gridPage(e.deltaY + e.deltaX > 0 ? 1 : -1); };

      // Нижняя строка: подсказки клавиш слева, статусы справа. Если полные тексты не помещаются в одну строку
      // (barTight, см. componentDidUpdate), «Home» подписывается «главная», а слово «Контейнеры» убирается.
      const kb = (k, label) => html`<span><b style="color: #C9D4DF; font-weight: 500; border: 1px solid #2A3644; border-radius: 6px; padding: 2px 7px">${k}</b> ${label}</span>`;
      const hintsRow = tight => html`
  <div style="display: flex; gap: 18px; align-items: center">
    ${kb('← → ↑ ↓', T('выбор'))}
    ${kb('OK', T('открыть'))}
    ${kb('Back', T('назад'))}
    ${kb('Menu', T('меню'))}
  </div>`;
      const en = this.energyVals();
      const ctIcon = html`<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/></svg>`;
      const statusRow = (tight, probe) => html`
  <div style=${'display: flex; gap: 18px; align-items: center' + (probe ? '' : '; margin-left: auto')}>
    <span>${T('Сеть')} <span style=${'color: ' + sys.netColor + (sys.netColor === GREEN ? '; font-weight: 700' : '')}>● ${sys.netText}</span></span>
    ${sys.vpnShow ? html`<span>VPN <span style=${'color: ' + sys.vpnColor + (sys.vpnColor === GREEN ? '; font-weight: 700' : '')}>● ${sys.vpnShort}</span></span>` : null}
    <span style=${sys.raidAttn || sys.raidColor === YELLOW ? 'cursor: pointer' : ''} onClick=${() => { if (!probe && (sys.raidAttn || sys.raidColor === YELLOW)) this.openRaid(); }}>RAID <span style=${'color: ' + sys.raidColor + (sys.raidColor === GREEN ? '; font-weight: 700' : '')}>● ${sys.raidText}</span></span>
    ${sys.smart && (sys.smart.level === 'warn' || sys.smart.level === 'crit') ? html`<span style="cursor: pointer" onClick=${() => { if (!probe) this.openSmart(); }}>${T('Диски')} <span style=${'color: ' + sys.smartColor}>● ${sys.smartText}</span></span>` : null}
    ${probe
      ? html`<span class="ctb"><b class="ctkey">${ctIcon}</b><span>${ctSummary}</span></span>`
      : html`<button class="ctb" data-nav data-zone="bottom" aria-label=${T('Контейнеры')} onClick=${() => this.toggleCt()}><b class="ctkey">${ctIcon}</b><span>${ctSummary}</span></button>`}
  </div>`;

      return html`
<div class=${s.tileBorder ? '' : 'nb'} ref=${el => { this.stageRef = el; }} style=${rootStyle}>
<div aria-hidden="true" style=${'position: absolute; inset: -2%; transition: opacity .8s; background: ' + bgCss}></div>
<div aria-hidden="true" style=${'position: absolute; inset: 0; transition: background .6s; background: rgba(5,6,9,' + (isPhoto ? (s.bgDim / 100).toFixed(2) : '0') + ')'}></div>

<div style="position: absolute; top: 40px; left: 40px; right: 56px; display: flex; justify-content: space-between; align-items: flex-start; animation: fade .8s both">
  <div style="display: flex; flex-direction: column; gap: 4px; margin-top: -12px">
    <div style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 72px; line-height: 1; letter-spacing: -1px; display: flex; align-items: baseline">
      <span>${hh}</span><span class=${s.blink ? 'colon' : ''}>:</span><span>${mm}</span>
      ${s.showSec ? html`<span style="font-size: 32px; color: #8B98A7; margin-left: 10px">${ss}</span>` : null}
      <span style="font-size: 22px; color: #8B98A7; margin-left: 10px">${ampm}</span>
    </div>
    <div style="font-size: 20px; color: #B4C0CC; text-transform: capitalize">${date}</div>
  </div>
  <div style="display: flex; align-items: center; gap: 20px">
    <div class="wxrow">
    ${this.renderNow()}
    <div class="glass wxbox" style="height: 56px; box-sizing: border-box; display: flex; align-items: center; gap: 12px; padding: 0 18px 0 12px; border: 1px solid transparent; border-radius: 16px; background: rgba(0,0,0,.32)">
      <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#DCE4EC" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${wIcon()}</svg>
      <div style="display: flex; flex-direction: column">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 20px; line-height: 1.1">${temp}</span>
        <span style="font-size: 12px; color: #8B98A7">${wSub}</span>
      </div>
    </div>
    </div>
    <button class="tb" data-nav data-zone="top" aria-label=${T('Настройки') + (sys.attn.length ? '. ' + T('Требует внимания: {n}', { n: sys.attn.length }) : '')} onClick=${() => this.setState({ side: true })}>
      <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>
      ${sys.attn.length ? html`<span class="tbn" aria-hidden="true">${sys.attn.length > 9 ? '9+' : sys.attn.length}</span>` : null}
    </button>
    ${s.showPower ? html`
    <button class="tb" data-nav data-zone="top" aria-label=${T('Питание')} onClick=${() => this.setState({ powerOpen: true, powerRemote: false })}>
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M12 3v9"/><path d="M6.3 7.3a8 8 0 1 0 11.4 0"/></svg>
    </button>` : null}
  </div>
</div>

${s.layout === 'grid' ? html`
<div class="gridwin" onWheel=${onGridWheel} style=${'position: absolute; top: ' + (184 + dy - (gridRowsPer - 2) * 100) + 'px; left: 0; right: 0; height: ' + (gridRowsPer * 200 + 56) + 'px; overflow: hidden'}>
  <div class="gridtrack" style=${'display: flex; width: 100%; height: 100%; transform: translateX(' + (-gp * 100) + '%)'}>
  ${gridPages.map((pageRows, pi) => html`
    <div key=${'gp' + pi} aria-hidden=${pi === gp ? null : 'true'} style="flex: none; width: 100%; box-sizing: border-box; display: flex; flex-direction: column; align-items: center; gap: 28px; padding: 12px 150px">
      ${pageRows.map((row, ri) => html`
    <div key=${'gr' + pi + '-' + ri} data-nav-row style=${'display: flex; justify-content: flex-start; gap: 28px; flex: none; width: ' + (cols * 228 - 28) + 'px'}>
      ${row.map(({ t, add, i }) => add ? html`
        <button key="add" class=${i === ci ? "tile sel" : "tile"} data-nav data-nav-index=${i} tabindex=${i === ci ? 0 : -1}
          onFocus=${() => { if (this.state.ci !== i) this.setState({ ci: i }); }}
          onClick=${() => this.openAdd('app')}
          style=${'animation-delay: ' + (0.1 + 0.07 * (i % gridPer)).toFixed(2) + 's; width: 200px; height: 172px; box-sizing: border-box; border-radius: 22px; border: 1px dashed rgba(255,255,255,.22); background: rgba(0,0,0,.2); color: #B4C0CC; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; font: 500 16px Inter, sans-serif'}>
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
          ${T('Добавить ярлык')}
        </button>` : html`
        <button key=${t.id} class=${i === ci ? "tile sel" : "tile"} data-nav data-nav-index=${i} tabindex=${i === ci ? 0 : -1}
          onFocus=${() => { if (this.state.ci !== i) this.setState({ ci: i }); }}
          onClick=${() => this.openTile(t.id)}
          style=${'animation-delay: ' + (0.1 + 0.07 * (i % gridPer)).toFixed(2) + 's; width: 200px; height: 172px; box-sizing: border-box; border-radius: 22px; border: 1px solid transparent; background: rgba(0,0,0,.32); color: #E6EDF3; display: flex; flex-direction: column; align-items: flex-start; justify-content: space-between; padding: 20px; text-align: left; font-family: Inter, sans-serif'}>
          <div style="width: 100%; display: flex; justify-content: space-between; align-items: flex-start">
            <span style="width: 52px; height: 52px; border-radius: 14px; background: var(--acc-soft); color: var(--acc-text); display: flex; align-items: center; justify-content: center">${pic(t, 28)}</span>
            ${t.ph ? ibadge : null}
          </div>
          <div style="display: flex; flex-direction: column; gap: 3px; width: 100%">
            <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 21px">${T(t.name)}</span>
            <span style=${'visibility: ' + subVis + '; font-size: 13px; color: #8B98A7; white-space: nowrap; overflow: hidden; text-overflow: ellipsis'}>${tsub(t)}</span>
          </div>
        </button>`)}
    </div>`)}
    </div>`)}
  </div>
  ${gp > 0 ? html`<div class="gpg" aria-hidden="true" onClick=${() => this.gridPage(-1)} style="left: 70px"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 6l-6 6 6 6"/></svg></div>` : null}
  ${gp < gridPages.length - 1 ? html`<div class="gpg" aria-hidden="true" onClick=${() => this.gridPage(1)} style="right: 70px"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6l6 6-6 6"/></svg></div>` : null}
  ${gridPages.length > 1 ? html`<div aria-hidden="true" style="position: absolute; bottom: 24px; left: 0; right: 0; display: flex; justify-content: center; gap: 8px">
    ${gridPages.map((_, pi) => html`<span style=${'height: 8px; width: ' + (pi === gp ? 24 : 8) + 'px; border-radius: 4px; background: ' + (pi === gp ? 'var(--acc)' : 'rgba(255,255,255,.3)') + '; transition: width .3s, background .3s'}></span>`)}
  </div>` : null}
</div>` : null}

${s.layout === 'carousel' ? html`
  <div onWheel=${onWheel} style=${'position: absolute; top: ' + (292 + dy) + 'px; left: 0; right: 0; height: 300px; animation: fade .6s both'}>
    ${carousel.map((c, i) => html`
      <button key=${'c' + i} class=${c.cur ? "ctile sel" : "ctile"} data-tile-index=${i} tabindex=${i === ci ? 0 : -1} onClick=${c.click} aria-label=${c.name} style=${`position: absolute; top: 40px; left: 50%; margin-left: -110px; width: 220px; height: 190px; box-sizing: border-box; border-radius: 24px; border: 1px ${c.bd}; background: ${c.bg}; color: #E6EDF3; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; font-family: Inter, sans-serif; transform: translateX(${c.x}px) scale(${c.sc}); opacity: ${c.op}; z-index: ${c.z}; pointer-events: ${c.pe}`}>
        <span style="width: 64px; height: 64px; border-radius: 18px; background: var(--acc-soft); color: var(--acc-text); display: flex; align-items: center; justify-content: center">${pic(c, 34)}</span>
        ${c.ph ? html`<span style="position: absolute; top: 12px; right: 12px">${ibadge}</span>` : null}
        <span style="display: flex; flex-direction: column; align-items: center; gap: 3px">
          <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 21px">${c.name}</span>
          <span style=${'visibility: ' + subVis + '; font-size: 13px; color: #8B98A7'}>${c.sub}</span>
        </span>
      </button>`)}
    <div style="position: absolute; bottom: 0; left: 0; right: 0; display: flex; justify-content: center; gap: 8px">
      ${citems.map((c, i) => html`<span style=${'height: 8px; width: ' + (i === ci ? 24 : 8) + 'px; border-radius: 4px; background: ' + (i === ci ? 'var(--acc)' : 'rgba(255,255,255,.3)') + '; transition: width .3s, background .3s'}></span>`)}
    </div>
  </div>` : null}

${s.layout === 'list' ? html`
  <div onWheel=${onWheel} style=${'position: absolute; top: ' + (190 + dy) + 'px; left: 56px; width: ' + Math.min(720, SW - 112) + 'px; height: 440px; animation: fade .6s both'}>
    <span class="lbar" aria-hidden="true" style="position: absolute; left: 0; top: 196px; width: 4px; height: 48px; border-radius: 2px; background: var(--acc)"></span>
    ${carousel.map((c, i) => html`
      <button key=${'l' + i} class=${c.cur ? "litem sel" : "litem"} data-tile-index=${i} tabindex=${i === ci ? 0 : -1} onClick=${c.click} style=${`position: absolute; left: 24px; top: 190px; height: 60px; box-sizing: border-box; display: flex; align-items: center; gap: 18px; padding: 0 12px; border: 1px solid transparent; background: transparent; color: #E6EDF3; text-align: left; font-family: Inter, sans-serif; transform-origin: left center; transform: translateY(${c.y}px) scale(${c.ls}); opacity: ${c.lop}; pointer-events: ${c.pe}`}>
        <span style="width: 48px; height: 48px; flex: none; border-radius: 14px; background: var(--acc-soft); color: var(--acc-text); display: flex; align-items: center; justify-content: center">${pic(c, 26)}</span>
        <span style="display: flex; align-items: baseline; gap: 16px; white-space: nowrap">
          <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 38px; letter-spacing: -.5px">${c.name}</span>
          ${c.ph ? html`<span style="align-self: center">${ibadge}</span>` : null}
          <span style=${'visibility: ' + subVis + '; font-size: 17px; color: #B4C0CC; opacity: ' + c.subOp + '; transition: opacity .3s'}>${c.sub}</span>
        </span>
      </button>`)}
  </div>` : null}

<div ref=${el => { this.barRef = el; }} style="position: absolute; bottom: 0; height: 52px; left: 40px; right: 56px; display: flex; flex-wrap: wrap-reverse; justify-content: space-between; align-items: center; column-gap: 24px; row-gap: 12px; white-space: nowrap; font-size: 14px; color: #8B98A7; animation: fade 1.2s both">
  ${s.showHints ? hintsRow(s.barTight) : null}
  ${s.showStatus ? statusRow(s.barTight, false) : null}
  ${s.showHints && s.showStatus ? html`<div ref=${el => { this.barProbe = el; }} aria-hidden="true" style="position: absolute; left: 0; bottom: 0; width: max-content; visibility: hidden; pointer-events: none; display: flex; column-gap: 24px">${hintsRow(false)}${statusRow(false, true)}</div>` : null}
</div>

${cur ? this.renderDemoApp(cur, bws) : null}

${s.side ? this.renderSide({ s, sys, askRelaunch, askReboot, askOff }) : null}
${s.settings ? this.renderSettings({ s, sys, sw, mk, pills, toggleRow, flip, list, icon, themeOpts, bgOpts, isPhoto, info, askRelaunch, askReboot, askOff }) : null}

${s.ctOpen ? html`
  <div onClick=${() => this.toggleCt()} style=${'position: absolute; inset: 0; background: rgba(0,0,0,.22); animation: ' + (s.ctClosing ? 'fadeOut .3s ease both' : 'fade .25s both')}></div>
  <div data-modal="ctOpen" class="ctbox" role="dialog" aria-label=${T('Контейнеры')} style=${'position: absolute; right: 56px; bottom: 94px; width: 500px; max-height: 560px; overflow-y: auto; box-sizing: border-box; background: rgba(6,7,10,.6); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); border: 1px solid rgba(255,255,255,.1); border-radius: 18px; padding: 18px 20px; display: flex; flex-direction: column; gap: 6px; animation: ' + (s.ctClosing ? 'upOut .3s cubic-bezier(.8,0,.8,.2) both' : 'up .3s cubic-bezier(.2,.8,.2,1) both')}>
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 20px">${T('Контейнеры Docker')}</span>
      <button class="schev" data-nonav tabindex="-1" aria-label=${T('Свернуть список')} onClick=${() => this.toggleCt()}><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 9l7 7 7-7"/></svg></button>
    </div>
    <div class="ctcard">
    ${ct.map(c => html`
      <div key=${c.name} class="ctrow" style="display: grid; grid-template-columns: minmax(0, 1fr) 90px 150px; gap: 10px; align-items: center; padding: 7px 0; border-top: 1px solid rgba(255,255,255,.06); font-size: 14px">
        <span style="font-family: ui-monospace, monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${c.name}</span>
        <span style="color: #8B98A7; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${c.app}</span>
        <span style=${'color: ' + c.color}>● ${c.state}</span>
      </div>`)}
    ${ctData && !ctData.ok ? html`<span style="font-size: 14px; color: #FCA5A5; padding: 7px 0; border-top: 1px solid rgba(255,255,255,.06)">${ctData.error || T('Сокет Docker недоступен')}</span>` : null}
    ${ctData && ctData.ok && !ct.length ? html`<span style="font-size: 14px; color: #8B98A7; padding: 7px 0; border-top: 1px solid rgba(255,255,255,.06)">${T('Контейнеров нет')}</span>` : null}
    </div>
    <span style="font-size: 12px; color: #9FB0C2; margin-top: 8px">${T('Из сокета Docker, обновление каждые 5 с.')}${S.native ? '' : T(' В демо-режиме список и статусы — пример.')}</span>
  </div>` : null}

<div onClick=${() => this.wake()} style=${`position: absolute; inset: 0; z-index: 40; background: rgba(3,5,8,${(s.dimLevel / 100).toFixed(2)}); opacity: ${s.dimmed ? 1 : 0}; pointer-events: ${s.dimmed ? 'auto' : 'none'}; transition: opacity 1.2s ease; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px`}>
  ${s.clockOnDim ? html`
    <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 140px; line-height: 1; color: #C9D4DF"><span>${hh}</span><span class=${s.blink ? 'colon' : ''}>:</span><span>${mm}</span></span>
    <span style="font-size: 24px; color: #8B98A7; text-transform: capitalize">${date} · ${temp}</span>` : null}
  ${s.music ? html`
    <span class="dimnow">${NOTE()}<span>${s.music.title}${s.music.artist ? html` <i>· ${s.music.artist}</i>` : null}${s.music.playing ? null : html` <i>· ${T('пауза')}</i>`}</span></span>
    <span class="dimkeys"><span><b>Play</b>${s.music.playing ? T('пауза') : T('пуск')}</span><span><b>◄◄ ►►</b>${T('трек')}</span></span>` : null}
  <span style="position: absolute; bottom: 30px; font-size: 14px; color: #8B98A7">${s.preview ? T('Предпросмотр затемнения · {x} %', { x: s.dimLevel }) : T('Нажмите любую клавишу или пошевелите мышью')}</span>
</div>

${s.powerOpen ? html`
  <div data-modal="powerOpen" onClick=${() => this.setState({ powerOpen: false })} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Питание')} onClick=${e => e.stopPropagation()} style="width: 340px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Питание')}</span>
      ${s.powerRemote ? html`<span style="font-size: 14px; color: #8B98A7">${T('Вызвано кнопкой питания. Сервер не выключится, пока вы не подтвердите.')}</span>` : null}
      <div style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px">
        <button class="btn" onClick=${() => this.setState({ powerOpen: false })}>${T('Отмена')}</button>
        <button class="btn" onClick=${askRelaunch}>${T('Перезапустить лаунчер')}</button>
        <button class="btn" onClick=${askReboot}>${T('Перезагрузка')}</button>
        <button class="btn pwr" onClick=${askOff}>${T('Выключение')}</button>
      </div>
    </div>
  </div>` : null}

${s.langOpen ? html`
  <div data-modal="langOpen" onClick=${() => this.setState({ langOpen: false })} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Язык интерфейса')} onClick=${e => e.stopPropagation()} style="width: 340px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Язык интерфейса')}</span>
      <div role="radiogroup" aria-label=${T('Язык интерфейса')} style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px">
        ${window.SlimhubI18n.languages.map(l => html`
          <button class="btn" role="radio" data-autofocus=${window.SlimhubI18n.lang === l[0] ? 'true' : null} aria-checked=${window.SlimhubI18n.lang === l[0] ? 'true' : 'false'} onClick=${() => this.setLang(l[0])}
            style="display: flex; justify-content: space-between; align-items: center">
            <span>${l[1]}</span>
          </button>`)}
      </div>
    </div>
  </div>` : null}

${s.vpnHelp ? this.renderVpnHelp() : null}

${s.vpnPick ? this.renderVpnPick() : null}
${s.enOpen ? this.renderEnPrice() : null}
${s.enInfo ? this.renderEnInfo() : null}
${s.cityOpen ? this.renderCity() : null}
${s.kbOpen ? this.renderKb() : null}
${s.hwOpen ? this.renderHw() : null}
${s.tzOpen ? this.renderTz() : null}
${s.timeOpen ? this.renderTime() : null}
${s.chOpen ? this.renderChoice() : null}
${s.cycleOpen ? this.renderOutCycle() : null}
${s.outConfirm ? this.renderOutConfirm() : null}
${s.learn ? this.renderLearn() : null}
${s.wifiOpen ? this.renderWifi() : null}
${s.btOpen ? this.renderBt() : null}
${s.raidOpen ? this.renderRaid() : null}
${s.smartOpen ? this.renderSmart() : null}
${s.keyTest ? this.renderKeyTest() : null}
${s.bkOpen ? window.SlimhubBackup.render(this, { qr: qrBlock }) : null}
${s.stOpen ? window.SlimhubStorage.render(this, { qr: qrBlock }) : null}
${s.shOpen ? window.SlimhubShares.render(this, { qr: qrBlock }) : null}
${s.vexOpen ? window.SlimhubVpnEx.render(this) : null}
${s.flOpen ? window.SlimhubFiles.render(this) : null}
${s.flAsk ? window.SlimhubFiles.renderAsk(this) : null}
${s.usbAsk ? window.SlimhubFiles.renderUsb(this) : null}
${s.cfOpen ? window.SlimhubConflicts.render(this) : null}

${s.addOpen ? this.renderAdd() : null}

${s.tileEdit ? this.renderTileEdit() : null}

${s.confirm ? html`
  <div data-modal="confirm" style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="alertdialog" aria-label=${conf[0]} style="width: 480px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${conf[0]}</span>
      <span style="font-size: 15px; color: #B4C0CC; line-height: 1.5">${conf[1]}</span>
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 6px">
        <button class="btn" onClick=${() => this.cancelConfirm()}>${T('Отмена')}</button>
        <button class=${conf[3]} onClick=${doConfirm}>${conf[2]}</button>
      </div>
    </div>
  </div>` : null}

${s.vcOpen ? window.SlimhubVoice.render(this, { qr: qrBlock }) : null}
${s.btReq ? this.renderBtReq() : null}

${s.osd ? html`
  <div role="status" class="osdbox" style="animation: down .25s both">
    ${s.osd.pct != null ? html`
      <span class="osdic">${svg(html`<path d="M11 5L6 9H3v6h3l5 4V5z"/>${s.osd.pct === 0 ? html`<path d="M16 9l6 6M22 9l-6 6"/>` : html`<path d="M15.5 8.5a5 5 0 010 7"/>${s.osd.pct >= 50 ? html`<path d="M18.5 6a9 9 0 010 12"/>` : null}`}`)}</span>
      <div class="osdbar"><i style=${'width: ' + s.osd.pct + '%'}></i></div>
      <b class="osdpct">${s.osd.pct} %</b>`
      : html`<span style="font: 600 18px Inter, sans-serif; text-align: center">${s.osd.text}</span>`}
  </div>` : null}

${s.toasts.length > 0 ? html`
  <div style="position: absolute; top: 144px; left: 40px; width: 0; height: 0; pointer-events: none">
    ${toasts.map(t => html`<div key=${t.id} style=${`position: absolute; left: 0; top: ${t.top}; visibility: ${t.vis}; height: 46px; box-sizing: border-box; display: flex; align-items: center; white-space: nowrap; background: #3A3F4B; box-shadow: 0 12px 30px rgba(0,0,0,.45); border-radius: 12px; padding: 0 18px; font-size: 15px; animation: ${t.anim}`}>${t.text}</div>`)}
  </div>` : null}
</div>`;
    }

    // Экран-заглушка приложения из прототипа. Показывается только в демо-режиме:
    // в лаунчере программа открывается по-настоящему на своём рабочем столе sway.
    renderDemoApp(cur, bws) {
      const isTab = cur.kind === 'url' && cur.mode !== 'app';
      const app = {
        name: T(cur.name), ws: cur.ws,
        window: cur.kind === 'app' ? T(cur.sub) : (isTab ? 'Firefox' : T('Киоск')),
        detail: cur.kind === 'app'
          ? T('Окно на весь экран на своём рабочем столе. Если программа уже запущена, лаунчер только переключает стол.')
          : (isTab ? T('Firefox работает в фоне на рабочем столе {ws} — открывается новая вкладка с адресом {url}', { ws: bws, url: cur.target }) : T('Киоск: окно без вкладок и адресной строки, на весь экран, на своём рабочем столе. «Назад» — предыдущая страница, с первой — главный экран; Home или Win — сразу на главный экран.')),
        cmd: cur.kind === 'app' ? 'swaymsg workspace number ' + cur.ws + '  ||  ' + cur.target : (isTab ? 'swaymsg workspace number ' + cur.ws + '  &&  firefox --new-tab ' + cur.target : 'swaymsg workspace number ' + cur.ws + '  ||  slimhub-webapp ' + cur.target)
      };
      return html`
  <div style="position: absolute; inset: 0; background: #06080B; display: flex; flex-direction: column; animation: zoom .35s cubic-bezier(.2,.8,.2,1) both">
    <div style="height: 56px; display: flex; align-items: center; justify-content: space-between; padding: 0 24px; border-bottom: 1px solid #1A222C; font-size: 14px; color: #8B98A7">
      <span>${T('sway · рабочий стол {ws} ·', { ws: app.ws })} <span style="color: #E6EDF3">${app.window}</span></span>
      <span>${T('Демо-режим: приложение продолжило бы работать в фоне')}</span>
    </div>
    <div style="flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px; text-align: center">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 44px">${app.name}</span>
      <span style="font-size: 18px; color: #B4C0CC; max-width: 640px">${app.detail}</span>
      <span style="font-family: ui-monospace, monospace; font-size: 15px; color: var(--acc-text); background: var(--acc-soft); border: 1px solid var(--acc); border-radius: 10px; padding: 10px 16px">${app.cmd}</span>
      <button class="btn" onClick=${() => this.setState({ openId: null })} style="margin-top: 16px; display: flex; align-items: center; gap: 10px; font-size: 17px; padding: 0 24px">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" aria-hidden="true"><path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/></svg>
        ${T('Домой (клавиша Home)')}
      </button>
    </div>
  </div>`;
    }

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
    }

    // Окно «Ярлык»: название, описание, значок, способ открытия, адрес (свои веб-ярлыки), удаление.
    renderTileEdit() {
      const s = this.state, t = s.tiles.find(x => x.id === s.tileEdit);
      if (!t) return null;
      const close = () => this.setState({ tileEdit: null });
      const save = () => this.saveTileEdit();
      const enter = e => { if (e.key === 'Enter') { e.preventDefault(); save(); } };
      const ico = k => html`<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${(I.tile[k] || I.tile.apps)()}</svg>`;
      const lbl = 'display: flex; flex-direction: column; gap: 6px; font-size: 14px; color: #B4C0CC';
      const isUrl = t.kind === 'url', ownUrl = isUrl && !t.rt && !t.ph;
      const kind = t.ph ? T('Установить') : t.rt ? T('Приложение Runtipi') : isUrl ? T('Веб-адрес') : T('Программа');
      const note = t.ph ? T('Открывает {x} в магазине Runtipi.', { x: T(t.sub || 'приложение') })
        : t.rt ? T('Адрес из Runtipi: {x}', { x: t.target.replace(/^https?:\/\//, '') })
        : !isUrl ? T('Команда: {x}', { x: t.target }) : '';
      const modes = [['app', T('Киоск')], ['tab', T('Вкладка Firefox')]];
      return html`
  <div data-modal="tileEdit" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Ярлык')} onClick=${e => e.stopPropagation()} style="width: 680px; max-height: 680px; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 26px 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <div style="display: flex; align-items: baseline; justify-content: space-between; gap: 12px">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Ярлык')}</span>
        <span style="font-size: 13px; color: #8B98A7">${kind}</span>
      </div>
      ${ownUrl ? html`<label style=${lbl}>${T('Адрес')}<input class="in" value=${s.eTarget} onInput=${e => this.setState({ eTarget: e.target.value, eErr: '' })} onKeyDown=${enter} placeholder="http://localhost:8123"/></label>` : null}
      <div data-nav-row style="display: flex; gap: 12px">
        <label style=${lbl + '; flex: 1'}>${T('Название')}<input class="in" value=${s.eName} maxlength="40" onInput=${e => this.setState({ eName: e.target.value, eErr: '' })} onKeyDown=${enter}/></label>
        <label style=${lbl + '; flex: 1.4'}>${T('Описание')}<input class="in" value=${s.eSub} maxlength="80" onInput=${e => this.setState({ eSub: e.target.value })} onKeyDown=${enter} placeholder=${T('Необязательно')}/></label>
      </div>
      <div style=${lbl}>${T('Значок')}
        <div class="icopick" data-nav-row>${I.tileChoices.map(c => html`<button class=${'ib' + (s.eIcon === c[0] ? ' on' : '')} aria-label=${T('Значок: {x}', { x: T(c[1]) })} aria-pressed=${s.eIcon === c[0] ? 'true' : 'false'} title=${T(c[1])} onClick=${() => this.setState({ eIcon: c[0] })}>${ico(c[0])}</button>`)}</div>
      </div>
      ${isUrl && !t.ph ? html`<div style=${lbl}>${T('Открывать')}
        <div data-nav-row style="display: flex; gap: 8px">${modes.map(m => html`<button class=${'pill' + (s.eMode === m[0] ? ' on' : '')} onClick=${() => this.setState({ eMode: m[0] })}>${m[1]}</button>`)}</div>
      </div>` : null}
      ${note ? html`<span style="font-size: 13px; color: #8B98A7; line-height: 1.5; word-break: break-word">${note}</span>` : null}
      ${s.eErr ? html`<span style="font-size: 13px; color: #FCA5A5">${s.eErr}</span>` : null}
      <div data-nav-row style="display: flex; gap: 10px; align-items: center; justify-content: flex-end; margin-top: 4px">
        ${isOwnApp(t) ? html`<span style="margin-right: auto"></span>` : html`<button class="btn" onClick=${() => this.askDeleteTile()} style="margin-right: auto">${T('Удалить')}</button>`}
        <button class="btn" onClick=${close}>${T('Отмена')}</button>
        <button class="btn" onClick=${save}>${T('Сохранить')}</button>
      </div>
    </div>
  </div>`;
    }

    // Окно «Новый ярлык» — в том же виде, что «Ярлык»: программа из списка, веб-адрес или скрытое приложение Runtipi.
    renderAdd() {
      const s = this.state, k = s.aKind;
      const close = () => this.setState({ addOpen: false });
      const add = () => this.addConfirm();
      const enter = e => { if (e.key === 'Enter') { e.preventDefault(); add(); } };
      const ico = n => html`<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${(I.tile[n] || I.tile.apps)()}</svg>`;
      const lbl = 'display: flex; flex-direction: column; gap: 6px; font-size: 14px; color: #B4C0CC';
      const hidden = this.hiddenRuntipi();
      const kinds = [['app', T('Программа')], ['url', T('Веб-адрес')], ...(hidden.length || k === 'rt' ? [['rt', T('Приложения Runtipi')]] : [])];
      const apps = s.apps, selApp = (apps || []).find(a => a.target === s.aSel);
      const fields = html`
      <div data-nav-row style="display: flex; gap: 12px">
        <label style=${lbl + '; flex: 1'}>${T('Название')}<input class="in" value=${s.aName} maxlength="40" onInput=${e => this.setState({ aName: e.target.value, aErr: '' })} onKeyDown=${enter}/></label>
        <label style=${lbl + '; flex: 1.4'}>${T('Описание')}<input class="in" value=${s.aSub} maxlength="80" onInput=${e => this.setState({ aSub: e.target.value })} onKeyDown=${enter} placeholder=${T('Необязательно')}/></label>
      </div>
      <div style=${lbl}>${T('Значок')}
        <div class="icopick" data-nav-row>${I.tileChoices.map(c => html`<button class=${'ib' + (s.aIcon === c[0] ? ' on' : '')} aria-label=${T('Значок: {x}', { x: T(c[1]) })} aria-pressed=${s.aIcon === c[0] ? 'true' : 'false'} title=${T(c[1])} onClick=${() => this.setState({ aIcon: c[0] })}>${ico(c[0])}</button>`)}</div>
      </div>`;
      return html`
  <div data-modal="addOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Новый ярлык')} onClick=${e => e.stopPropagation()} style="width: 680px; max-height: 680px; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 26px 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Новый ярлык')}</span>
      <div data-nav-row style="display: flex; gap: 8px; flex-wrap: wrap">${kinds.map(m => html`<button class=${'pill' + (k === m[0] ? ' on' : '')} data-autofocus=${k === m[0] ? '' : null} onClick=${() => { if (k !== m[0]) this.setState(this.addKindState(m[0])); }}>${m[1]}</button>`)}</div>

      ${k === 'app' ? html`
        <div style=${lbl}>${T('Программа')}
          <button class="in dd" data-drop aria-haspopup="listbox" aria-expanded=${s.aDrop ? 'true' : 'false'} onClick=${() => (s.aDrop ? this.closeDrop() : this.openDrop())}>
            ${selApp ? html`
              <span style="display: flex; flex: none; color: var(--acc-text)">${ico(selApp.icon || 'apps')}</span>
              <span style="flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #E6EDF3">${selApp.name}</span>
              <span style="flex: none; max-width: 220px; font-size: 13px; color: #8B98A7; font-family: ui-monospace, monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${selApp.sub}</span>`
            : html`<span style="flex: 1; color: #8B98A7">${apps ? T('Выберите программу') : T('Ищу программы…')}</span>`}
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style=${'flex: none; transition: transform .2s; transform: rotate(' + (s.aDrop ? 180 : 0) + 'deg)'}><path d="M6 9l6 6 6-6"/></svg>
          </button>
          ${s.aDrop ? html`<div class="ddlist" role="listbox" aria-label=${T('Программы на сервере')}>
            ${!apps ? html`<span style="font-size: 14px; color: #8B98A7; padding: 8px 10px">${T('Ищу программы…')}</span>` : null}
            ${apps && !apps.length ? html`<span style="font-size: 14px; color: #8B98A7; padding: 8px 10px">${T('Программ нет')}</span>` : null}
            ${(apps || []).map(a => html`<button key=${a.target} data-ddi class=${'ddi' + (s.aSel === a.target ? ' on' : '')} role="option" aria-selected=${s.aSel === a.target ? 'true' : 'false'} onClick=${() => this.pickApp(a)}>
              <span style="display: flex; flex: none">${ico(a.icon || 'apps')}</span>
              <span style="flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${a.name}</span>
              <span style="flex: none; max-width: 220px; font-size: 13px; opacity: .7; font-family: ui-monospace, monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${a.sub}</span>
            </button>`)}
          </div>` : null}
        </div>
        ${fields}
        <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Открывается на отдельном рабочем столе.')}</span>` : null}

      ${k === 'url' ? html`
        <label style=${lbl}>${T('Адрес')}<input class="in" value=${s.aUrl} onInput=${e => this.setState({ aUrl: e.target.value, aErr: '' })} onKeyDown=${enter} placeholder="http://localhost:8123"/></label>
        ${fields}
        <div style=${lbl}>${T('Открывать')}
          <div data-nav-row style="display: flex; gap: 8px">${[['app', T('Киоск')], ['tab', T('Вкладка Firefox')]].map(m => html`<button class=${'pill' + (s.aMode === m[0] ? ' on' : '')} onClick=${() => this.setState({ aMode: m[0] })}>${m[1]}</button>`)}</div>
        </div>
        <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Киоск — отдельное окно без панелей, вкладка — в Firefox.')}</span>` : null}

      ${k === 'rt' ? html`
        <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Установленные приложения без ярлыка.')}</span>
        <div style="display: flex; flex-direction: column; gap: 8px">
          ${hidden.length ? null : html`<span style="font-size: 14px; color: #8B98A7">${T('Таких приложений нет')}</span>`}
          ${hidden.map(a => { const f = autoTile(a, 1); return html`
            <div key=${a.urn} style="display: flex; align-items: center; gap: 12px; padding: 10px 12px; border: 1px solid rgba(255,255,255,.08); border-radius: 14px">
              <span style="display: flex; color: var(--acc-text)">${ico(f.icon)}</span>
              <span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px"><span style="font-weight: 600">${I.appTitle(a.id, a.name)}</span><span style="font-size: 12px; color: #8B98A7">${T(f.icon === 'apps' ? f.sub : f.name)}${a.url ? '' : ' · ' + T('не запущено')}</span></span>
              <button class="btn" onClick=${() => this.restoreRuntipi(a)}>${T('Вернуть')}</button>
            </div>`; })}
        </div>` : null}

      ${s.aErr ? html`<span style="font-size: 13px; color: #FCA5A5">${s.aErr}</span>` : null}
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 4px">
        <button class="btn" onClick=${close}>${k === 'rt' ? T('Закрыть') : T('Отмена')}</button>
        ${k === 'rt' ? null : html`<button class="btn" onClick=${add}>${T('Добавить')}</button>`}
      </div>
    </div>
  </div>`;
    }

    // Диалог «Страна VPN»: места из adguardvpn-cli list-locations с пингом. Поиск — как в окне «Часовой пояс».
    // Избранные места — сверху (жёлтая звёздочка); удержание OK (или «Меню») на месте добавляет его в избранное или убирает.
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
      <label class="vsearch"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM20 20l-4-4"/></svg>
        <input aria-label=${T('Поиск: страна или город')} placeholder=${T('Страна или город')} maxlength="40" value=${s.vpnQ} onInput=${e => this.setState({ vpnQ: e.target.value })}/></label>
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
      <span style="font-size: 13px; color: #8B98A7; line-height: 1.45; border-top: 1px solid rgba(255,255,255,.12); padding-top: 12px">${T('Удержите Menu на месте — добавить в избранное или убрать.')}${s.vpnLocs && s.vpnPremium ? ' ' + T('Ещё мест на платном тарифе: {n}.', { n: s.vpnPremium }) : ''}</span>
    </div>
  </div>`;
    }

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
    }

    // Запрос от устройства, которое само начало сопряжение (телефон в приложении-пульте, клавиатура): поверх всего.
    // confirm — тот же код на устройстве, auth/service — без кода, display — код набирают на самом устройстве.
    renderBtReq() {
      const r = this.state.btReq, code = String(r.passkey || '').replace(/^(\d{3})(\d{3})$/, '$1 $2');
      const ask = r.type !== 'display';
      const title = r.type === 'display' ? T('Наберите на «{x}» этот код и нажмите Enter', { x: r.name })
        : (r.type === 'confirm' ? T('«{x}» хочет сопрячься с сервером', { x: r.name }) : T('«{x}» хочет подключиться к серверу', { x: r.name }));
      return html`
  <div data-modal="btReq" style="position: absolute; inset: 0; z-index: 40; background: rgba(0,0,0,.6); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="alertdialog" aria-label=${T('Запрос Bluetooth')} style="width: 560px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; align-items: center; gap: 14px; text-align: center; animation: zoom .25s both">
      <span aria-hidden="true" style="width: 56px; height: 56px; border-radius: 14px; background: rgba(255,255,255,.07); display: flex; align-items: center; justify-content: center">${btIcon(r.kind, '#C9D4DF')}</span>
      <span style="font: 700 13px Manrope, sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--acc-text)">${T('Запрос Bluetooth')}</span>
      <span style="font: 700 22px Manrope, sans-serif; overflow-wrap: anywhere">${title}</span>
      ${r.type === 'confirm' ? html`<span style="font-size: 14px; color: #B4C0CC">${T('Разрешите, если на устройстве тот же код')}</span>` : null}
      ${code ? html`<span role="status" aria-label=${T('Код сопряжения: {x}', { x: r.passkey })} style="font: 700 52px Manrope, sans-serif; letter-spacing: .14em; padding: 12px 28px; border-radius: 14px; border: 1px solid var(--on-bd); background: rgba(255,255,255,.05)">${code}</span>` : null}
      ${r.type === 'auth' || r.type === 'service' ? html`<span style="font-size: 14px; color: #B4C0CC">${T('Разрешайте, только если подключаете это устройство сами.')}</span>` : null}
      <div data-nav-row style="display: flex; gap: 10px; justify-content: center; margin-top: 6px">
        ${ask ? html`<button class="btn" onClick=${() => this.btAnswer(false)}>${T('Отклонить')}</button>
        <button class="btn go" data-autofocus onClick=${() => this.btAnswer(true)}>${T('Разрешить')}</button>`
          : html`<button class="btn go" data-autofocus onClick=${() => this.btAnswer(false)}>${T('Скрыть')}</button>`}
      </div>
    </div>
  </div>`;
    }

    // Окно «Bluetooth» (как в артефакте): переключатель в заголовке, «Мои устройства» и «Доступные устройства»,
    // код сопряжения для клавиатуры, подключение и ошибка.
    renderBt() {
      const s = this.state, step = s.btStep, d = s.btSel, on = s.btPower;
      const close = () => this.closeBt(), back = () => this.btBack();
      const row = 'display: flex; gap: 10px; justify-content: flex-end';
      const spin = px => html`<span aria-hidden="true" style=${'flex: none; width: ' + px + 'px; height: ' + px + 'px; box-sizing: border-box; border-radius: 50%; border: ' + (px > 18 ? 3 : 2) + 'px solid rgba(255,255,255,.2); border-top-color: var(--acc); animation: spin .8s linear infinite'}></span>`;
      const statsB = (s.stats && s.stats.bt) || {};
      const nConn = !on ? 0 : (s.btDevs ? s.btDevs.filter(x => x.connected).length : (statsB.connected || []).length);
      let body;
      if (step === 'code' && d) {
        const code = String(s.btPass || '').replace(/^(\d{3})(\d{3})$/, '$1 $2');
        body = html`
      <div style="display: flex; flex-direction: column; align-items: center; gap: 12px; text-align: center; padding: 8px 0">
        <span style="font: 700 18px Manrope, sans-serif; overflow-wrap: anywhere">${d.name}</span>
        <span style="font-size: 14px; color: #B4C0CC">${s.btConfirm ? T('Проверьте, что на устройстве тот же код, и подтвердите') : T('Наберите этот код на клавиатуре и нажмите Enter')}</span>
        <span role="status" aria-label=${T('Код сопряжения: {x}', { x: s.btPass || '' })} style="font: 700 52px Manrope, sans-serif; letter-spacing: .14em; padding: 12px 28px; border-radius: 14px; border: 1px solid var(--on-bd); background: rgba(255,255,255,.05)">${code}</span>
        <span style="display: flex; align-items: center; gap: 10px; font-size: 14px; color: #8B98A7">${spin(16)}${s.btConfirm ? T('Жду подтверждения…') : T('Жду ввода кода…')}</span>
      </div>
      <div data-nav-row style=${row}><button class="btn" data-autofocus onClick=${back}>${T('Отмена')}</button></div>`;
      } else if (step === 'connecting' && d) {
        body = html`
      <div style="height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; text-align: center">
        ${spin(26)}<span style="font-size: 16px; overflow-wrap: anywhere">${T('Подключаюсь к «{x}»…', { x: d.name })}</span>
      </div>
      <div data-nav-row style=${row}><button class="btn" data-autofocus onClick=${back}>${T('Отмена')}</button></div>`;
      } else if (step === 'err' && d) {
        body = html`
      <div style="min-height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; text-align: center">
        <span aria-hidden="true" style="width: 44px; height: 44px; box-sizing: border-box; border-radius: 50%; background: rgba(248,113,113,.14); border: 2px solid #F87171; color: #F87171; display: flex; align-items: center; justify-content: center; font-size: 24px">!</span>
        <span style="font: 700 18px Manrope, sans-serif; overflow-wrap: anywhere">${T('Не удалось подключиться к «{x}»', { x: d.name })}</span>
        <span style="font-size: 14px; color: #B4C0CC; line-height: 1.5">${s.btErr}</span>
      </div>
      <div data-nav-row style=${row}>
        <button class="btn" onClick=${back}>${T('К списку')}</button>
        <button class="btn" data-autofocus onClick=${() => this.btConnect(d)}>${T('Повторить')}</button>
      </div>`;
      } else if (!on) {
        body = html`
      ${s.btListErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.btListErr}</span>` : null}
      <div style="height: 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; text-align: center">
        <span style="font: 700 18px Manrope, sans-serif">${T('Bluetooth выключен')}</span>
        <span style="font-size: 14px; color: #B4C0CC">${T('Включите его, чтобы подключить пульт, клавиатуру или наушники.')}</span>
      </div>
      <div data-nav-row style=${row}>
        <button class="btn" onClick=${close}>${T('Закрыть')}</button>
        <button class="btn" data-autofocus onClick=${() => this.btPowerSet(true)}>${T('Включить Bluetooth')}</button>
      </div>`;
      } else {
        const devs = s.btDevs || [];
        const head = t => html`<span style="font-size: 12px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: #8B98A7; padding: 6px 2px 0">${t}</span>`;
        const item = x => {
          const c = x.connected;
          const meta = [T(BT_KIND[x.kind] || BT_KIND.other), c ? T('подключено') : (x.paired ? T('не подключено') : T('режим сопряжения')),
            c && x.battery != null ? T('заряд {x} %', { x: x.battery }) : null].filter(Boolean).join(' · ');
          return html`
        <div data-nav-row style="display: flex; align-items: center; gap: 8px">
          <button class="wrow" onClick=${() => this.btPick(x)}>
            <span style="display: flex; align-items: center; gap: 14px; min-width: 0">
              <span aria-hidden="true" style="flex: none; width: 40px; height: 40px; border-radius: 10px; background: rgba(255,255,255,.07); display: flex; align-items: center; justify-content: center">${btIcon(x.kind, c ? GREEN : '#C9D4DF')}</span>
              <span style="display: flex; flex-direction: column; gap: 2px; min-width: 0; text-align: left"><span style="font-weight: 600; font-size: 16px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${x.name}</span><span style=${'font-size: 12px; color: ' + (c ? GREEN : '#8B98A7')}>${meta}</span></span>
            </span>
            <span style=${'flex: none; font-size: 13px; color: ' + (c ? '#B4C0CC' : '#E6EDF3')}>${c ? T('Отключить') : (x.paired ? T('Подключить') : T('Сопрячь'))}</span>
          </button>
          ${x.paired ? html`<button class="ib" aria-label=${T('Удалить устройство «{x}»', { x: x.name })} onClick=${() => this.btForget(x)}><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg></button>` : null}
        </div>`;
        };
        const mine = devs.filter(x => x.paired), near = devs.filter(x => !x.paired);
        body = html`
      ${s.btScan ? html`<div style="display: flex; align-items: center; gap: 10px; font-size: 14px; color: #8B98A7">${spin(16)}${T('Поиск устройств…')}</div>` : null}
      ${s.btListErr ? html`<span style="font-size: 14px; color: #FCA5A5; line-height: 1.5">${s.btListErr}</span>` : null}
      ${s.btDevs && !devs.length && !s.btScan && !s.btListErr ? html`<span style="font-size: 14px; color: #8B98A7">${T('Устройств не найдено.')}</span>` : null}
      ${devs.length ? html`
      <div style="display: flex; flex-direction: column; gap: 8px; max-height: 360px; overflow-y: auto; margin: 0 -6px; padding: 2px 6px">
        ${mine.length ? head(T('Мои устройства')) : null}${mine.map(item)}
        ${near.length ? head(T('Доступные устройства')) : null}${near.map(item)}
      </div>` : null}
      <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Чтобы подключить новое устройство, переведите его в режим сопряжения.')}${s.btVisible ? ' ' + T('Пока окно открыто, сервер виден как «{x}»: подключаться можно и с телефона.', { x: s.btAlias || 'slimhub' }) : ''}</span>
      <div data-nav-row style=${row}>
        <button class="btn" data-autofocus onClick=${close}>${T('Закрыть')}</button>
        <button class="btn" disabled=${s.btScan} onClick=${() => this.btLoad(true)}>${T('Найти устройства')}</button>
      </div>`;
      }
      const headTxt = !on ? T('Выключен') : (nConn ? T('Подключено: {x}', { x: nConn }) : T('Нет подключённых'));
      return html`
  <div data-modal="btOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label="Bluetooth" onClick=${e => e.stopPropagation()} style="width: 600px; max-height: 680px; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 16px; min-width: 0">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">Bluetooth</span>
        <span style="display: flex; align-items: center; gap: 14px; min-width: 0">
          <span style=${'font-size: 14px; white-space: nowrap; color: ' + (!on ? GREY : (nConn ? GREEN : YELLOW))}>● ${headTxt}</span>
          <button class=${on ? 'sw on' : 'sw'} aria-label="Bluetooth" aria-pressed=${on ? 'true' : 'false'} disabled=${step === 'connecting' || step === 'code'} onClick=${() => this.btPowerSet(!on)}></button>
        </span>
      </div>
      ${body}
    </div>
  </div>`;
    }

    renderRaid() {
      const s = this.state, info = s.raidInfo, job = s.raidJob, step = s.raidStep;
      const close = () => this.closeRaid(), back = () => this.raidBack();
      const running = step === 'run' && (!job || job.state === 'running');
      const disks = (info && info.disks) || [], arrays = (info && info.arrays) || [];
      const hdd = b => {   // размер диска в десятичных единицах, как на наклейке
        const tb = b / 1e12;
        if (tb >= 0.95) { const v = Math.round(tb * 10) / 10; return num(v, v % 1 ? 1 : 0) + ' ' + T('ТБ'); }
        return num(Math.round(b / 1e9), 0) + ' ' + T('ГБ');
      };
      const etaText = sec => {
        if (sec == null) return '';
        if (sec < 90) return T('меньше двух минут');
        const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60);
        return h ? T('{h} ч {m} мин', { h, m }) : T('{m} мин', { m });
      };
      const LVL = { '1': T('RAID 1 · зеркало'), '5': 'RAID 5', '6': 'RAID 6', '10': 'RAID 10' };
      const lvlName = l => LVL[String(l).replace('raid', '')] || String(l).toUpperCase();
      const byName = n => disks.find(d => d.name === n) || { name: n, size: 0, model: '', serial: '', port: null, has_data: [], smart: [] };
      const port = d => (d.port ? 'SATA ' + d.port : '—');
      const memberOf = d => arrays.find(a => (a.members || []).some(m => m.disk === d.name));
      const dsize = d => hdd(d.size);
      const sub = (t, c) => html`<span style=${'font-size: 14px; line-height: 1.4; color: ' + (c || GREY)}>${t}</span>`;
      const btn = (label, cls, fn, dis, af) => html`<button class=${cls} disabled=${!!dis} data-autofocus=${af ? 'true' : null} onClick=${fn} style="flex: none; height: 56px; padding: 0 28px; font-size: 18px">${label}</button>`;
      const stepper = (names, cur) => html`<div class="rsteps" style=${'--w: ' + (150 * names.length) + 'px'}>${names.map((t, i) => html`<span class=${'rst' + (i < cur ? ' dn' : i === cur ? ' cur' : '')}><b>${i < cur ? '✓' : i + 1}</b>${t}</span>`)}</div>`;
      const foot = (main, left) => html`<div data-nav-row style="display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: auto 0 14px; flex: none">
        <div>${left || null}</div><div style="display: flex; gap: 12px">${btn(T('Назад'), 'btn', back)}${main}</div></div>`;
      const err = s.raidErr ? html`<span style="font-size: 15px; color: #FCA5A5">${s.raidErr}</span>` : null;
      const bar = p => html`<div class="rbar"><i style=${'width: ' + Math.max(2, Math.min(100, p || 0)) + '%'}></i></div>`;
      const stepNames = { wipe: T('Очистка дисков'), array: T('Создание массива'), format: T('Форматирование ext4'), copy: T('Перенос файлов медиатеки'),
        config: T('Запись настроек (fstab, mdadm)'), initramfs: T('Обновление загрузчика'), stop: T('Остановка приложений'), assemble: T('Запуск массива'), link: T('Показ в медиатеке'), mount: T('Подключение массива'), docker: T('Перезапуск приложений'),
        check: T('Проверка диска'), clean: T('Подготовка диска'), add: T('Добавление в массив') };
      const CREATE = [T('Диски'), T('Уровень'), T('Подтверждение'), T('Выполнение')], ADD = [T('Диск'), T('Подтверждение'), T('Выполнение')];
      const wrap = (title, stepperEl, body) => html`
  <div class="rwiz" data-modal="raidOpen" role="dialog" aria-label=${title}>
    <div class="rtop"><h2>${title}</h2>${stepperEl}</div>
    <div class="rbody">${body}</div>
    <div class="rfoot"><span><kbd>← → ↑ ↓</kbd>${T('выбор')}</span><span><kbd>OK</kbd>${T('подтвердить')}</span>
      ${running ? html`<span style="color: #FFE600">${T('Не выключайте сервер, пока операция не закончится.')}</span><button class="btn" disabled style="margin-left: auto; height: 38px; padding: 0 18px; font-size: 14px">${T('Закрыть (после окончания)')}</button>` : html`<span><kbd>Back</kbd>${T('назад')}</span>`}</div>
  </div>`;

      // ---------- главный экран: что сделать ----------
      if (step === 'home') {
        if (!info) return wrap(T('Диски и RAID'), null, html`${sub(T('Читаю состояние дисков…'))}`);
        const free = disks.filter(d => d.eligible), repl = (info.replace || [])[0], choice = (info.replace || []).filter(x => repl && x.array === repl.array).length;
        const deg = arrays.find(a => a.degraded && !a.recovering), reb = arrays.find(a => a.recovering);
        const replArr = repl && arrays.find(a => a.name === repl.array), replDisk = repl && byName(repl.disk);
        const srcM = replArr && (replArr.members || []).find(m => m.in_sync);
        const canCreate = free.length >= 2 && info.mdadm && info.installed;
        const down = arrays.find(a => a.offline), lost = !down && !!info.fstab_stale, extras = info.extras || [], extra = this.raidExtra(info),
          gone = !info.media_offline && (info.offline_mounts || []).map(m => m.split('/').pop())[0], offline = !lost && !!(down || info.media_offline || gone), works = arrays.filter(a => !a.stopped);
        const strip = down ? [YELLOW, T('Массив {a} не запущен: при загрузке не нашёлся один из дисков.', { a: down.name }) + ' ' + (info.media_offline ? T('Фото и фильмы недоступны.') : T('Файлы на этом массиве недоступны.'))]
          : lost ? [YELLOW, T('Диска медиатеки больше нет в сервере. Верните его или создайте новый массив: он займёт место прежнего.')]
          : gone ? [YELLOW, T('Массив {x} не подключён. Файлы на нём недоступны.', { x: gone })]
          : offline ? [YELLOW, T('Медиатека {m} не подключена. Фото и фильмы недоступны, новые файлы попадают на системный диск.', { m: info.mount })]
          : deg ? [YELLOW, T('Массив {a} ({l}, {s}) работает на {x} из {y} дисков. Данные без защиты.', { a: deg.name, l: lvlName(deg.level), s: hdd(deg.size), x: deg.active, y: deg.raid_disks })]
          : reb ? [YELLOW, T('Массив {a} перестраивается: {p} %', { a: reb.name, p: Math.round(reb.progress || 0) }) + (reb.eta ? ' · ' + T('осталось около {t}', { t: etaText(reb.eta) }) : '')]
          : works.length ? [GREEN, T('Все массивы в порядке: {n}', { n: works.map(a => a.name + ' (' + lvlName(a.level) + ', ' + hdd(a.size) + ')').join(', ') })]
          : [GREY, T('Массивов RAID пока нет.')];
        const sm = (s.stats || {}).smart || null;
        const smBad = ((sm && sm.disks) || []).filter(d => d.problems.length);
        const healthColor = l => (l === 'crit' || l === 'warn' ? YELLOW : l === 'ok' ? GREEN : GREY);
        const healthWord = l => l === 'crit' ? T('опасно') : l === 'warn' ? T('внимание') : l === 'ok' ? T('в норме') : T('нет данных');
        const healthOf = name => ((sm && sm.disks) || []).find(d => d.name === name);
        const cols = 'grid-template-columns: 80px 56px minmax(0,1fr) 170px 250px 120px';
        const xcols = 'grid-template-columns: minmax(0,1fr) 150px 120px 150px 110px 230px';
        const stateOf = d => {
          const a = memberOf(d);
          if (a) return [GREEN, T('в массиве {a}', { a: a.name }), false];
          if (d.smart && d.smart.length) return [YELLOW, T('неисправен, отключить'), true];
          if (d.eligible) return [BLUE, repl && repl.disk === d.name ? T('новый, свободный') : T('свободный'), false];
          return [GREY, d.reason_text || d.reason, false];
        };
        return wrap(T('Диски и RAID'), null, html`
          ${!info.installed ? html`<span style="font-size: 14px; color: #FCA5A5">${T('Мастер RAID не установлен: sudo ./install.sh')}</span>` : (!info.mdadm ? html`<span style="font-size: 14px; color: #FCA5A5">${T('Не установлен mdadm: sudo apt install mdadm')}</span>` : null)}
          <div class="rstrip" style=${'border-color: ' + strip[0] + '66; background: ' + strip[0] + '14'}>
            <span class="rled" style=${'background: ' + strip[0]}></span><span style="flex: 1">${strip[1]}</span>
          </div>
          <div data-nav-row style=${'display: grid; grid-template-columns: repeat(' + (sm ? 3 : 2) + ', minmax(0, 1fr)); gap: 20px; flex: none'}>
            ${offline ? html`
            <button class="rcard sel" disabled=${!info.installed} data-autofocus="true" onClick=${() => this.raidStart()} style="min-height: 190px">
              <span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>
              <span style="font: 800 24px Manrope, sans-serif">${down ? T('Запустить массив') : gone ? T('Подключить массив') : T('Подключить медиатеку')}</span>
              <span style="font-size: 16px">${down ? T('Массив заработает без недостающего диска и подключится.') : T('Проверьте, что диски подключены, и повторите подключение.')}</span>
              ${sub(T('Приложения перезапустятся. На дисках ничего не стирается.'))}
              ${err}
            </button>` : html`
            <button class=${'rcard' + (repl ? ' sel' : '')} disabled=${!repl || !info.installed} data-autofocus=${repl ? 'true' : null} onClick=${() => repl && this.raidAskAdd(repl.array, repl.disk)} style="min-height: 190px">
              ${repl ? html`<span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>` : null}
              <span style="font: 800 24px Manrope, sans-serif">${T('Заменить диск')}</span>
              ${repl ? html`
                <span style="font-size: 16px">${choice > 1 ? T('Подходящих дисков: {n}. Выберите на следующем шаге.', { n: choice }) : T('Найден новый диск {d} · {m} · {s}', { d: replDisk.name, m: replDisk.model || T('Диск'), s: dsize(replDisk) })}</span>
                <div style="display: flex; gap: 12px; align-items: center">
                  <span style="display: inline-flex; align-items: center; gap: 8px; padding: 6px 12px; border-radius: 12px; border: 1px solid rgba(255,255,255,.14); background: #0A0B0F; font-size: 15px"><span class="rled" style=${'background: ' + GREEN}></span>${(srcM ? srcM.disk : '?') + ' · ' + T('в массиве')}</span>
                  <span style="color: #8B98A7">→</span>
                  <span style="display: inline-flex; align-items: center; gap: 8px; padding: 6px 12px; border-radius: 12px; border: 1px solid #4ADE80; background: #0A0B0F; font-size: 15px"><span class="rled" style=${'background: ' + GREEN}></span>${replDisk.name + ' · ' + T('новый')}</span>
                </div>
                ${sub(T('Данные скопируются с {s}, сервером можно пользоваться.', { s: srcM ? srcM.disk : '' }))}`
              : html`${sub(deg ? T('Нового диска пока нет. Вставьте диск (без горячей замены сначала выключите сервер), он появится здесь.') : arrays.length ? T('Все массивы работают нормально, заменять нечего.') : T('Массива RAID пока нет, заменять нечего.'))}`}
            </button>`}
            <button class="rcard" disabled=${!canCreate} onClick=${() => this.setState({ raidStep: 'pick', raidSel: [], raidErr: '' })} style="min-height: 190px">
              ${!offline && !repl && canCreate && (lost || !arrays.length) ? html`<span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>` : null}
              <span style="font: 800 24px Manrope, sans-serif">${T('Создать новый массив')}</span>
              <span style="font-size: 16px">${T('RAID 1, 5, 6 или 10 на свободных дисках')}</span>
              ${extra && canCreate ? sub(T('Дополнительный массив в своей папке. Медиатека останется как есть.')) : null}
              ${canCreate ? sub(T('Свободных дисков: {n}', { n: free.length }), BLUE) : html`<span style="font-size: 14px; line-height: 1.4; color: #FFE600">${T('Нужно минимум 2 свободных диска, сейчас свободно: {n}', { n: free.length })}</span>`}
              ${sub(T('Вставьте ещё диск (без горячей замены сначала выключите сервер).'))}
            </button>
            ${sm ? html`
            <button class="rcard" aria-haspopup="dialog" onClick=${() => this.openSmart()} style="min-height: 190px">
              <span style="font: 800 24px Manrope, sans-serif">${T('Здоровье дисков')}</span>
              <span style=${'font-size: 16px; color: ' + healthColor(sm.stale ? '' : sm.level)}>● ${sm.stale ? T('нет свежих данных') : healthWord(sm.level)}</span>
              ${smBad.length ? smBad.map(d => sub(d.name + ' · ' + d.model + ': ' + d.problems.map(p => this.smartProblem(p)).join(', '), healthColor(d.level))) : sub(T('Проверено дисков: {n}', { n: sm.disks.length }))}
              ${sub(T('Проверено {n} мин назад', { n: Math.round(sm.age / 60) }))}
            </button>` : null}
          </div>
          ${extras.length ? html`<div class="rtbl">
            <div class="rtr th" style=${xcols}><span>${T('Дополнительный массив')}</span><span>${T('Занято')}</span><span>${T('Папка')}</span><span>${T('В медиатеке')}</span><span></span><span></span></div>
            ${extras.map(x => html`<div class="rtr" data-nav-row key=${x.name} style=${xcols + '; min-height: 52px'}>
              <span style="font-weight: 600">${x.name}</span><span>${x.total ? hdd(x.used) + ' / ' + hdd(x.total) : '—'}</span><span style="color: #8B98A7">${x.mount}</span>
              <span style="display: flex; align-items: center; gap: 8px"><span class="rled" style=${'background: ' + (!x.online || (x.link && !x.linked) ? YELLOW : x.linked ? GREEN : '#6B7785')}></span>${!x.online ? T('не подключён') : x.linked ? T('показан') : x.link ? T('не подключён') : T('нет')}</span>
              <button class="btn" disabled=${!x.online} onClick=${() => { this.closeRaid(); window.SlimhubFiles.open(this, x.name); }}>${T('Открыть')}</button>
              <button class="btn" disabled=${!x.online || !!info.media_offline} onClick=${() => this.raidMedia(x.name, !x.link)}>${x.link ? T('Убрать из медиатеки') : T('Показать в медиатеке')}</button></div>`)}</div>
            ${info.jellyfin && info.jellyfin.state === 'error' ? sub(T('Фильмотека: {x}', { x: info.jellyfin.error }), YELLOW) : null}
            ${offline ? null : err}` : null}
          <div class="rtbl">
            <div class="rtr th" style=${cols}><span>${T('Порт')}</span><span>${T('Диск')}</span><span>${T('Модель · объём')}</span><span>${T('Серийный № (на наклейке)')}</span><span>${T('Состояние')}</span><span>${T('Здоровье')}</span></div>
            ${disks.map(d => { const st = stateOf(d); return html`
              <div class=${'rtr' + (st[2] ? ' bad' : '')} style=${cols}>
                <span style=${'font-weight: 600; color: ' + (st[2] ? '#FCA5A5' : '#E6EDF3')}>${port(d)}</span>
                <span style=${st[2] ? 'font-weight: 600; color: #FCA5A5' : ''}>${d.name}</span>
                <span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${(d.model || '—') + ' · ' + dsize(d)}</span>
                <span style=${st[2] ? 'font-weight: 600; color: #FCA5A5' : 'color: #8B98A7'}>${d.serial || '—'}</span>
                <span title=${d.smart_text || null} style=${'display: flex; align-items: center; gap: 8px; ' + (st[2] ? 'font-weight: 600; color: #FCA5A5' : '')}><span class="rled" style=${'background: ' + (st[0] === GREY ? '#6B7785' : st[0])}></span><span style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap">${st[1]}</span></span>
                <span style=${'color: ' + healthColor((healthOf(d.name) || {}).level)}>${healthOf(d.name) ? healthWord(healthOf(d.name).level) : '—'}</span>
              </div>`; })}
          </div>
          <div data-nav-row style="display: flex; justify-content: flex-end; margin: auto 0 14px">${btn(T('Закрыть'), 'btn', close, false, !repl && !offline)}</div>`);
      }

      // ---------- создание: выбор дисков ----------
      if (step === 'pick') {
        const free = disks.filter(d => d.eligible), rest = disks.filter(d => !d.eligible), picked = s.raidSel.map(byName);
        const total = picked.reduce((x, d) => x + d.size, 0);
        return wrap(T('Новый массив'), stepper(CREATE, 0), html`
          ${sub(T('Отметьте диски нового массива. Диски одного размера используются полностью.'))}
          <div data-nav-row style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px; flex: none">
            ${free.map(d => html`
              <button class=${'rcard' + (s.raidSel.includes(d.name) ? ' sel' : '')} onClick=${() => this.raidTogglePick(d.name)} style="min-height: 176px">
                <span class="rchk"></span>
                <span style="font-weight: 600; font-size: 18px">${d.name}</span>
                <span style="font-size: 14px; color: #8B98A7">${d.model || T('Диск')}</span>
                <span style="font-size: 14px; color: #8B98A7">${port(d)}${d.serial ? ' · ' + d.serial : ''}</span>
                <span style="font: 700 26px Manrope, sans-serif">${dsize(d)}</span>
                ${d.smart && d.smart.length ? sub(T('⚠ признаки износа: {x}', { x: d.smart_text }), '#FCA5A5')
                  : d.has_data && d.has_data.length ? sub(T('⚠ есть данные: {x}. Будут стёрты', { x: d.has_data.join(', ') }), YELLOW) : sub(T('чистый'), '#86EFAC')}
              </button>`)}
          </div>
          ${rest.map(d => html`<div style="display: flex; align-items: center; gap: 18px; padding: 10px 16px; border-radius: 14px; border: 1px solid rgba(255,255,255,.08); opacity: .75; flex: none"><span style="font-weight: 600">${d.name}</span><span style="color: #8B98A7; font-size: 14px">${(d.model || '') + ' · ' + dsize(d)}</span><span style="color: #8B98A7; font-size: 14px; margin-left: auto">${T('недоступен: {x}', { x: d.reason_text || d.reason })}</span></div>`)}
          ${err}
          ${foot(html`<button class="btn" data-autofocus="true" aria-disabled=${picked.length < 2 ? 'true' : null}
              onClick=${() => picked.length < 2 ? this.setState({ raidErr: T('Выберите минимум 2 диска') }) : this.raidToLevels()}
              style=${'flex: none; height: 56px; padding: 0 28px; font-size: 18px' + (picked.length < 2 ? '; opacity: .5' : '')}>${T('Далее')}</button>`,
            html`<span style="font: 700 22px Manrope, sans-serif">${T('Выбрано {n}', { n: picked.length })}</span><span style="color: #8B98A7; font-size: 16px; margin-left: 14px">${picked.length ? T('{x} суммарно', { x: hdd(total) }) : ''}</span>`)}`);
      }

      // ---------- создание: уровень ----------
      if (step === 'level') {
        const plan = s.raidPlan || { levels: [] }, n = s.raidSel.length;
        const DIAG = { '1': [['d', 'm', 'm'], ['d', 'm', 'm']], '5': [['d', 'd', 'p'], ['d', 'p', 'd'], ['p', 'd', 'd']], '6': [['d', 'd', 'p', 'p'], ['d', 'p', 'p', 'd']], '10': [['d', 'm', 'd', 'm'], ['d', 'm', 'd', 'm']] };
        const DESC = { '1': T('зеркало: диски хранят одно и то же'), '5': T('данные и чётность по всем дискам'), '6': T('две чётности'), '10': T('зеркала, объединённые вместе') };
        const NOTE = { '1': T('надёжно, но места меньше'), '5': T('золотая середина для дома'), '6': T('максимум надёжности из четырёх'), '10': T('быстро и надёжно, места вдвое меньше') };
        const diag = l => html`<div style=${'display: grid; gap: 5px; margin: 4px 0; grid-template-columns: repeat(' + DIAG[l][0].length + ', 20px)'}>${DIAG[l].flat().map(c => html`<div class=${'rblk' + (c === 'p' ? ' p' : c === 'm' ? ' m' : '')}></div>`)}</div>`;
        const why = l => l.reason === 'too_few_disks' ? T('нужно минимум {n} диска(ов)', { n: l.min }) : (l.reason === 'too_many_disks' ? T('для этого уровня слишком много дисков') : T('диск недоступен'));
        const lg = (c, t) => html`<span><span style=${'display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 7px; vertical-align: -1px; background: ' + c}></span>${t}</span>`;
        return wrap(T('Новый массив'), stepper(CREATE, 1), html`
          <div style="display: flex; justify-content: space-between; align-items: center; flex: none">
            ${sub(T('Дисков: {n}. Выберите, что важнее: объём или надёжность.', { n }))}
            <div style="display: flex; gap: 22px; font-size: 14px; color: #8B98A7">${lg('#4ADE80', T('данные'))}${lg('#F4A261', T('защита (чётность)'))}${lg('#60A5FA', T('копия'))}</div>
          </div>
          <div data-nav-row style="display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px; flex: none; margin-top: 8px">
            ${plan.levels.map(l => html`
              <button class=${'rcard' + (s.raidLevel === l.level ? ' sel' : '')} disabled=${!l.ok} onClick=${() => this.setState({ raidLevel: l.level }, () => this.raidFocus())} style="min-height: 300px">
                ${s.raidRec === l.level && l.ok ? html`<span class="rbadge">${T('РЕКОМЕНДУЕМ')}</span>` : null}
                <span style="font: 800 24px Manrope, sans-serif">${lvlName(l.level)}</span>
                ${sub(DESC[l.level])}
                ${diag(l.level)}
                <span style="font: 800 32px Manrope, sans-serif">${l.ok ? hdd(l.capacity) : '—'}</span>
                ${l.ok ? html`<span style="font-size: 15px">${T('можно потерять дисков: {n}', { n: l.tolerance })}</span>${sub(NOTE[l.level])}` : html`<span style="font-size: 14px; line-height: 1.4; color: #FFE600">${why(l)}</span>`}
              </button>`)}
          </div>
          ${plan.uneven ? sub(T('Диски разного размера: лишнее место на больших дисках не используется ({x}).', { x: hdd(plan.wasted) }), YELLOW) : null}
          ${err}
          ${foot(btn(T('Далее'), 'btn', () => this.setState({ raidStep: 'confirm', raidErr: '' }), !s.raidLevel, true))}`);
      }

      // ---------- создание: подтверждение ----------
      if (step === 'confirm') {
        const lv = ((s.raidPlan || {}).levels || []).find(l => l.level === s.raidLevel) || {}, chosen = s.raidSel.map(byName);
        const extra = this.raidExtra(info), shown = s.raidShow !== false, name = (info && info.next_extra) || 'raid2';
        const opt = (on, label) => html`<button class="btn" role="radio" aria-checked=${shown === on ? 'true' : 'false'} onClick=${() => this.setState({ raidShow: on })} style="display: inline-flex; align-items: center; justify-content: space-between; gap: 14px">${label}</button>`;
        return wrap(T('Новый массив'), stepper(CREATE, 2), html`
          <div style="display: flex; gap: 32px; flex: 1; min-height: 0">
            <div class="rpanel" style="flex: 1">
              <span style="font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: #8B98A7">${T('Что получится')}</span>
              <div class="rkv"><span style="color: #8B98A7">${T('Уровень')}</span><span style="font-weight: 600">${lvlName(s.raidLevel)}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Объём')}</span><span style="font-weight: 600">${hdd(lv.capacity || 0)}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Надёжность')}</span><span style="font-weight: 600">${T('переживёт отказ дисков: {n}', { n: lv.tolerance || 0 })}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Файловая система')}</span><span style="font-weight: 600">ext4</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Папка')}</span><span style="font-weight: 600">${extra ? '/srv/' + name : info ? info.mount : ''}</span></div>
              ${extra ? html`<div class="rkv" data-nav-row style="align-items: center"><span style="color: #8B98A7">${T('Показывать в медиатеке')}</span><span role="radiogroup" style="display: flex; gap: 10px">${opt(true, T('Да'))}${opt(false, T('Нет'))}</span></div>
                ${sub(shown ? T('Приложения и Фильмотека увидят массив как папку {x}. Приложения Runtipi один раз перезапустятся.', { x: 'media/data/' + name }) : T('Массив будет виден в «Файлах», сетевых папках и резервных копиях. Приложения не перезапускаются.'))}`
              : sub(T('Файлы из этой папки перенесутся на массив, приложения Runtipi перезапустятся на несколько секунд.'))}
              ${info && info.fstab_stale ? sub(T('Прежнего диска медиатеки в сервере нет: его строка в /etc/fstab будет отключена. Данные на самом диске не изменятся.'), YELLOW) : null}
            </div>
            <div class="rpanel" style="width: 470px; flex: none; border-color: rgba(248,113,113,.4)">
              <span style="font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: #F87171">${T('Будет безвозвратно стёрто')}</span>
              ${chosen.map(d => html`<div style="display: flex; align-items: center; gap: 12px; padding: 10px 14px; border-radius: 12px; background: rgba(248,113,113,.08); border: 1px solid rgba(248,113,113,.28); font-size: 15px">
                <span style="font-weight: 600">${d.name}</span><span style="color: #8B98A7">${(d.model || '') + ' · ' + dsize(d) + ' · ' + port(d)}</span>
                <span style=${'margin-left: auto; font-size: 13px; color: ' + (d.has_data && d.has_data.length ? YELLOW : '#86EFAC')}>${d.has_data && d.has_data.length ? T('⚠ данные: {x}', { x: d.has_data.join(', ') }) : T('пустой')}</span></div>`)}
              ${err}
            </div>
          </div>
          ${foot(btn(T('Создать RAID и стереть диски'), 'btn', () => this.raidStartCreate(), false, true))}`);
      }

      // ---------- замена: подтверждение ----------
      if (step === 'addConfirm') {
        const t = s.raidTarget || {}, arr = arrays.find(a => a.name === t.array) || {}, nd = byName(t.disk);
        const srcM = (arr.members || []).find(m => m.in_sync), sd = byName(srcM ? srcM.disk : '');
        const cand = ((info && info.replace) || []).filter(x => x.array === t.array).map(x => byName(x.disk)), dirty = (nd.has_data || []).length > 0;
        const mins = arr.size ? Math.max(5, Math.round(arr.size / 120e6 / 60)) : null;
        const tile = (d, c, note) => html`<div style=${'width: 310px; border-radius: 20px; padding: 18px 20px; display: flex; flex-direction: column; gap: 6px; background: #111318; border: ' + (c === GREEN ? '2px solid #4ADE80' : '1px solid rgba(255,255,255,.12)')}>
          <div style="display: flex; align-items: center; font-weight: 600; font-size: 18px"><span class="rled" style=${'background: ' + GREEN + '; margin-right: 8px'}></span>${d.name}</div>
          <span style="font-size: 14px; color: #8B98A7">${(d.model || '') + ' · ' + dsize(d)}</span>
          <span style="font-size: 14px; color: #8B98A7">${port(d)}${d.serial ? ' · ' + T('сер. № {x}', { x: d.serial }) : ''}</span>
          <span style="font-size: 14px; color: #86EFAC">${note}</span></div>`;
        const stp = (n, t1, t2) => html`<div style="display: flex; gap: 16px; align-items: flex-start"><span class="rdot" style="flex: none">${n}</span><div><div style="font-weight: 600; font-size: 17px">${t1}</div><div style="color: #8B98A7; font-size: 14px; margin-top: 3px; line-height: 1.4">${t2}</div></div></div>`;
        return wrap(T('Замена диска'), stepper(ADD, 1), html`
          <div style="display: flex; gap: 40px; flex: 1; min-height: 0">
            <div style="display: flex; flex-direction: column; gap: 14px; flex: none">
              <span style="font-size: 14px; letter-spacing: .06em; text-transform: uppercase; font-weight: 600; color: #8B98A7">${T('Массив {a}', { a: t.array })} · ${lvlName(arr.level || '')}</span>
              ${tile(sd, null, T('источник данных'))}
              <div style="text-align: center; color: #8B98A7; font-size: 26px">↓</div>
              ${tile(nd, GREEN, T('получит копию'))}
            </div>
            <div style="flex: 1; display: flex; flex-direction: column; gap: 20px; padding-top: 4px">
              <span style="font: 700 26px Manrope, sans-serif; line-height: 1.25">${T('Добавить {d} в массив {a}?', { d: t.disk, a: t.array })}</span>
              ${cand.length > 1 ? html`<div role="radiogroup" aria-label=${T('Новый диск')} style="display: flex; flex-direction: column; gap: 8px">
                ${cand.map(d => html`<button class="btn" role="radio" key=${d.name} aria-checked=${d.name === t.disk ? 'true' : 'false'} onClick=${() => this.setState({ raidTarget: { array: t.array, disk: d.name }, raidErr: '', raidForce: false })}
                  style="display: flex; align-items: center; justify-content: space-between; gap: 16px"><span>${d.name} · ${d.model || '—'} · ${dsize(d)}${d.serial ? ' · ' + d.serial : ''}</span>
                  <span style=${'font-size: 14px; color: ' + (d.has_data && d.has_data.length ? YELLOW : GREY)}>${d.has_data && d.has_data.length ? T('есть данные') : T('пустой')}</span></button>`)}</div>` : null}
              ${stp(1, T('Диск проверяется и очищается'), T('Проверка SMART. Всё, что на {d} было, будет стёрто.', { d: t.disk }))}
              ${dirty ? html`<div class="rpanel" style="flex: none; padding: 14px 20px"><span style=${'font-size: 16px; line-height: 1.45; color: ' + YELLOW}>${T('На диске {d} есть данные: {x}. Они будут безвозвратно стёрты.', { d: nd.name, x: nd.has_data.map(x => (x === 'linux_raid_member' ? T('часть другого RAID') : x === 'partition' ? T('разделы') : x)).join(', ') })}</span></div>` : null}
              ${stp(2, T('Данные копируются с {s}', { s: sd.name }), (mins ? T('Примерно {t}. ', { t: etaText(mins * 60) }) : '') + T('Файлы остаются доступными, сервером можно пользоваться.'))}
              ${stp(3, T('Защита возвращается'), T('Когда копирование закончится, массив снова переживёт отказ диска.'))}
              ${err}
            </div>
          </div>
          ${foot(s.raidForce ? btn(T('Всё равно добавить'), 'btn', () => this.raidStartAdd(true), false, true) : btn(dirty ? T('Стереть диск и добавить') : T('Добавить в массив'), 'btn', () => this.raidStartAdd(false), false, true))}`);
      }

      // ---------- выполнение и результат (общий для создания и замены) ----------
      const isAdd = job ? job.kind === 'add' : s.raidFlow === 'add';
      const isMedia = !!job && job.kind === 'media', isStart = !!job && (job.kind === 'start' || isMedia);
      const names = isAdd ? ADD : CREATE, steps = (job && job.steps) || [];
      const done = steps.filter(x => x.status === 'ok').length, total = steps.length || 1;
      const cur = steps.find(x => x.status === 'run');
      const finished = job && job.state === 'done', failed = job && job.state === 'error';
      const stIdx = finished ? names.length : names.length - 1;
      const jf = info && info.jellyfin;
      const jfLine = !jf ? null : html`<div class="rpanel">${sub(jf.state === 'run' ? T('Добавляю папки массива в медиатеки Jellyfin…') : jf.state === 'ok' ? T('Папки movies, tv и music этого массива добавлены в медиатеки Jellyfin.') : jf.error, jf.state === 'error' ? YELLOW : null)}</div>`;
      const res = (job && job.result) || {}, arr = arrays.find(a => a.name === res.array);
      const title = isMedia ? T('Массив и медиатека') : isStart ? T('Запуск массива') : isAdd ? T('Замена диска') : T('Новый массив'), top = isStart ? null : stepper(names, stIdx);
      if (finished && isStart) {
        const left = arrays.find(a => a.degraded && !a.recovering);
        return wrap(title, null, html`
          <div style="display: flex; align-items: center; gap: 20px; flex: none">
            <span style="flex: none; width: 60px; height: 60px; border-radius: 50%; background: #4ADE80; color: #06210F; display: flex; align-items: center; justify-content: center; font: 800 32px Manrope, sans-serif">✓</span>
            <div><div style="font: 800 28px Manrope, sans-serif">${isMedia ? (res.linked ? T('Массив {x} показан в медиатеке', { x: res.name }) : T('Массив {x} убран из медиатеки', { x: res.name }))
                : (res.mounts || []).length && !res.mounts.includes(info && info.mount) ? T('Массив подключён') : T('Медиатека подключена')}</div>
              <div style="color: #8B98A7; font-size: 16px; margin-top: 4px">${isMedia && !res.linked ? T('Файлы остались на массиве, в «Файлах» и сетевых папках он доступен.') : T('Приложения Runtipi перезапущены и видят файлы.')}</div></div>
          </div>
          ${isMedia && res.linked ? jfLine : null}
          ${left ? html`<div class="rpanel">${sub(T('Массив {a} работает на {x} из {y} дисков, данные без защиты. Проверьте кабель недостающего диска или вставьте новый.', { a: left.name, x: left.active, y: left.raid_disks }), YELLOW)}</div>` : null}
          <div data-nav-row style="display: flex; justify-content: flex-end; margin: auto 0 14px">${btn(T('Готово'), 'btn go', close, false, true)}</div>`);
      }
      if (finished) {
        const rebuild = arr && arr.recovering, starting = !rebuild && arr && arr.degraded;
        return wrap(title, stepper(names, stIdx), html`
          <div style="display: flex; align-items: center; gap: 20px; flex: none">
            <span style="flex: none; width: 60px; height: 60px; border-radius: 50%; background: #4ADE80; color: #06210F; display: flex; align-items: center; justify-content: center; font: 800 32px Manrope, sans-serif">✓</span>
            <div><div style="font: 800 28px Manrope, sans-serif">${isAdd ? T('Диск {d} добавлен в массив {a}', { d: res.disk, a: res.array }) : res.extra ? T('Массив {x} создан и подключён', { x: res.extra }) : T('Массив {a} создан и подключён', { a: res.array })}</div>
              <div style="color: #8B98A7; font-size: 16px; margin-top: 4px">${isAdd ? T('Дальше всё идёт само, сервером можно пользоваться как обычно.') : res.extra ? (res.linked ? T('Приложения Runtipi перезапущены и видят его в медиатеке.') : T('Он доступен в «Файлах», сетевых папках и резервных копиях.')) : T('Приложения Runtipi перезапущены и уже видят новую папку медиатеки.')}</div></div>
          </div>
          ${res.link_message ? html`<div class="rpanel">${sub(T('Показать массив в медиатеке не удалось: {x}', { x: res.link_message }), YELLOW)}</div>` : res.linked ? jfLine : null}
          <div style="display: flex; gap: 24px; flex: none">
            ${isAdd ? null : html`<div class="rpanel" style="flex: 1">
              <div class="rkv"><span style="color: #8B98A7">${T('Уровень')}</span><span style="font-weight: 600">${lvlName(res.level)} · ${T('дисков: {n}', { n: (res.disks || []).length })}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Объём')}</span><span style="font-weight: 600">${hdd(res.capacity || 0)}</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Файловая система')}</span><span style="font-weight: 600">ext4</span></div>
              <div class="rkv"><span style="color: #8B98A7">${T('Папка')}</span><span style="font-weight: 600">${res.mount}</span></div></div>`}
            <div class="rpanel" style="flex: 1">
              <div style="display: flex; justify-content: space-between; align-items: baseline"><span style="font: 700 20px Manrope, sans-serif">${isAdd ? T('Перестройка массива') : T('Первоначальная синхронизация')}</span>
                <span style="font: 800 26px Manrope, sans-serif">${rebuild ? Math.round(arr.progress || 0) + ' %' : (starting ? '…' : '100 %')}</span></div>
              ${bar(rebuild ? arr.progress : (starting ? 2 : 100))}
              ${sub(rebuild ? (arr.eta ? T('Осталось около {t}. ', { t: etaText(arr.eta) }) : '') + T('Идёт в фоне, сервером можно пользоваться. Полная защита появится, когда копирование закончится.') : (starting ? T('Перестройка начинается…') : T('Готово.')))}
            </div>
          </div>
          <div data-nav-row style="display: flex; justify-content: flex-end; margin: auto 0 14px">${btn(T('Готово'), 'btn go', close, false, true)}</div>`);
      }
      if (failed) {
        return wrap(title, top, html`
          <div style="display: flex; align-items: center; gap: 20px; flex: none">
            <span style="flex: none; width: 60px; height: 60px; border-radius: 50%; border: 2px solid #F87171; color: #F87171; display: flex; align-items: center; justify-content: center; font: 800 30px Manrope, sans-serif">✕</span>
            <div style="font: 800 26px Manrope, sans-serif">${T('Не получилось')}</div>
          </div>
          <div class="rpanel" style="border-color: rgba(248,113,113,.4)"><span style="font-size: 16px; color: #FCA5A5; line-height: 1.5">${job.message || T('ошибка')}</span>
            ${job.kind === 'create' ? sub(T('Создание отменено. Файлы медиатеки остались на прежнем месте, приложения работают.')) : null}</div>
          <div class="rpanel" style="gap: 0">${steps.map(x => html`<div class="rrow" style=${'opacity: ' + (x.status === 'wait' ? '.55' : '1')}><span class=${'rdot ' + (x.status === 'ok' ? 'ok' : x.status === 'error' ? 'err' : x.status === 'run' ? 'run' : '')}>${x.status === 'ok' ? '✓' : x.status === 'error' ? '✕' : ''}</span>${stepNames[x.id] || x.id}</div>`)}</div>
          <div data-nav-row style="display: flex; justify-content: flex-end; margin: auto 0 14px">${btn(T('Закрыть'), 'btn', close, false, true)}</div>`);
      }
      // идёт выполнение
      return wrap(title, top, html`
        <div style="display: flex; gap: 64px; align-items: flex-start; padding-top: 6px; flex: none">
          <div style="flex: none; width: 280px; display: flex; flex-direction: column; align-items: center; gap: 18px">
            <div style="position: relative; width: 240px; height: 240px">
              <svg width="240" height="240" viewBox="0 0 260 260" aria-hidden="true"><circle cx="130" cy="130" r="112" fill="none" stroke="rgba(255,255,255,.1)" stroke-width="16"/>
                <circle cx="130" cy="130" r="112" fill="none" stroke="#4ADE80" stroke-width="16" stroke-linecap="round" stroke-dasharray="704" stroke-dashoffset=${704 * (1 - done / total)} transform="rotate(-90 130 130)" style="transition: stroke-dashoffset .6s"/></svg>
              <div style="position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center"><span style="font: 800 50px Manrope, sans-serif">${T('{a} из {b}', { a: done, b: total })}</span><span style="color: #8B98A7; font-size: 15px">${T('шагов')}</span></div>
            </div>
            ${cur ? null : html`<span style="font-size: 17px; text-align: center; line-height: 1.4">${T('Запускаю…')}</span>`}
          </div>
          <div style="flex: 1; display: flex; flex-direction: column">
            ${steps.map(x => html`<div class="rrow" style=${'font-weight: ' + (x.status === 'run' ? 600 : 400) + '; opacity: ' + (x.status === 'wait' ? '.55' : '1')}><span class=${'rdot ' + (x.status === 'ok' ? 'ok' : x.status === 'run' ? 'run' : '')}>${x.status === 'ok' ? '✓' : ''}</span>${stepNames[x.id] || x.id}</div>`)}
            ${isStart ? null : html`<div class="rpanel" style="margin-top: 18px; gap: 10px">
              <span style="font-weight: 600; font-size: 16px">${isAdd ? T('Копирование данных на новый диск') : T('Синхронизация дисков')}</span>
              ${bar(0)}${sub(T('Начнётся после подключения и пойдёт в фоне.'))}
            </div>`}
          </div>
        </div>
`);
    }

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
        this.chDefs[key] = { title, items, note: opt.note, width: opt.width, noCancel: opt.noCancel, cards: opt.cards, sub: opt.sub };
        const cur = items.find(x => /\bon\b/.test(x.cls));
        return html`<button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.setState({ chOpen: key })} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
          <span>${title}</span><span style="color: #8B98A7">${opt.val != null ? opt.val : (cur ? cur.label : '')} ›</span>
        </button>`;
      };
      // Стоимость электроэнергии (валюта и цена за кВт·ч) — во вкладке «Система»; расчёт показан в «Состоянии»
      const energyCostSection = () => html`
        <section class="grp"><span class="gh">${T('Стоимость электроэнергии')}</span>
          ${choice('cur', T('Валюта расчёта'), mk([['€', T('Евро · €')], ['₽', T('Рубль · ₽')], ['$', T('Доллар · $')], ['£', T('Фунт · £')]], s.energyCurrency, 'energyCurrency', x => T('Валюта: {x}', { x: x[0] })), { val: s.energyCurrency })}
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openEnPrice()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Цена за 1 кВт·ч')}</span><span style="color: #8B98A7">${en.priceLabel} ›</span>
          </button>
        </section>`;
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
              ${a.btn ? html`<button class="btn" onClick=${() => a.run ? a.run() : a.act === 'raid' ? this.openRaid() : a.act === 'smart' ? this.openSmart() : a.act === 'backup' ? window.SlimhubBackup.open(this) : a.act === 'storage' ? window.SlimhubStorage.open(this) : a.act === 'conflicts' ? window.SlimhubConflicts.open(this) : a.act === 'ct' ? this.toggleCt() : a.act === 'reboot' ? askReboot() : a.act === 'tipiip' ? this.fixTipiIp() : a.act === 'voice' ? this.openSettings('input') : this.openVpnHelp()} style="white-space: nowrap">${a.btn}</button>` : null}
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
          ${window.SlimhubStorage.settingsRow(this, { GREEN, YELLOW, GREY })}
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
${this.renderOutputsTab({ sw, toggleRow, flip, choice, mk })}`, html`
        <section class="grp"><span class="gh">${T('Масштаб')}</span>
        ${choice('scale', T('Масштаб интерфейса'), mk([['adaptive', T('Адаптивно')], ['fit', T('Вписать')], ['fill', T('Заполнить')]], s.scaleMode, 'scaleMode', x => T('Масштаб интерфейса: {x}', { x: x[1].toLowerCase() })).map((o, i) => ({ ...o, desc: [T('Раскладка подстраивается под пропорции экрана, без полей.'), T('Полотно 16:9 целиком, при другом экране по краям поля.'), T('Полотно 16:9 на весь экран, края обрезаются.')][i] })))}
        </section>
<section class="grp"><span class="gh">${T('Затемнение')}</span>
        ${choice('dim', T('Затемнять после простоя'), mk([[60, T('1 мин')], [300, T('5 мин')], [600, T('10 мин')], [1800, T('30 мин')], [0, T('Никогда')]], s.dimAfter, 'dimAfter', x => x[0] ? T('Затемнение через {x}', { x: x[1] }) : T('Затемнение выключено')))}
        ${choice('level', T('Сила затемнения'), mk([[40, '40 %'], [60, '60 %'], [75, '75 %'], [90, '90 %'], [100, '100 %']], s.dimLevel, 'dimLevel', x => T('Уровень затемнения: {x}', { x: x[1] })))}
        ${toggleRow(T('Часы на затемнённом экране'), T('Время и погода поверх затемнения.'), s.clockOnDim, flip('clockOnDim', T('Часы на затемнённом экране скрыты'), T('Часы на затемнённом экране показаны')))}
        <button class="btn" onClick=${() => { clearTimeout(this.pv); this.setState({ dimmed: true, preview: true }); this.pv = setTimeout(() => this.setState({ dimmed: false, preview: false }), 4000); }} style="align-self: flex-start; display: flex; align-items: center; gap: 10px"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>${T('Предпросмотр на 4 с')}</button>
        </section>`);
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
        <section class="grp"><span class="gh">${T('Проверки')}</span>
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openKeyTest()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px"><span>${T('Проверить кнопки')}</span><span style="color: #8B98A7">›</span></button>
          ${window.SlimhubVoice.checkRow(this)}
        </section>
        ${window.SlimhubVoice.settings(this, { toggleRow, flip })}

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
              : html`<span style="font-size: 13px; color: #8B98A7">${s.ptrs ? T('Мышей и аэромышей не найдено.') : T('Загрузка…')}</span>`;
          })()}
          <span style="font-size: 13px; color: #8B98A7">${T('Выключите указатель пульта, если курсор мешает. Кнопки пульта продолжат работать.')}</span>
        </section>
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
          return html`
        ${K.GROUPS.filter(g => g[0] !== 'Мышь и правка').map(grpSection)}
        <section class="grp">${hd(T('Кнопка выключения'))}
          ${choice('pwr', T('При нажатии'), mk([['menu', T('Показывать меню питания')], ['off', T('Выключать сервер')], ['none', T('Ничего')]], s.powerKey, 'powerKey', x => ({ menu: T('Кнопка питания: меню'), off: T('Кнопка питания: выключение'), none: T('Кнопка питания отключена') })[x[0]]), { note: T('Выключение всегда просит подтверждение.') })}
          ${keyRow(K.POWER)}
        </section>
        ${K.GROUPS.filter(g => g[0] === 'Мышь и правка').map(grpSection)}`;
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
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.setState({ enInfo: true })} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Энергопотребление')}</span><span style="color: #8B98A7">${en.ok ? en.short : '…'} ›</span>
          </button>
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
        ${energyCostSection()}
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
          ${toggleRow(T('Синхронизация по сети'), ntpSub, !!(c && c.ntp), () => this.setNtp(!(c && c.ntp)))}
          <button class="btn" data-nav aria-haspopup="dialog" onClick=${() => this.openTime()} style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
            <span>${T('Дата и время')}</span><span style="color: #8B98A7">${nowTxt} ›</span>
          </button>
          <div style="display: flex; justify-content: space-between; align-items: center"><span style="font-weight: 600">${T('24-часовой формат')}</span><button class=${sw(s.h24)} aria-label=${T('24-часовой формат')} onClick=${flip('h24', T('Формат времени: 12 часов'), T('Формат времени: 24 часа'))}></button></div>
        </section>`;
        })()}`, html`
        <section class="grp"><span class="gh">${T('Быстродействие')}</span>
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
`);
      return html`
  <div data-modal="settings" role="dialog" aria-label=${T('Настройки')} class="sfull">
    <div class="snav">
      <div style="display: flex; justify-content: flex-start; gap: 14px; align-items: center; padding: 0 6px 12px">
        <button class="ib" data-nonav tabindex="-1" aria-label=${T('Назад')} onClick=${() => { if (this.fromSide) { delete this.focusMem.side; this.setState({ settings: false, side: true }); } else close(); }}><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg></button><span style="font-family: Manrope, sans-serif; font-weight: 800; font-size: 28px">${T('Настройки')}</span>

      </div>
      <div role="tablist" aria-orientation="vertical" data-col="nav" style="display: flex; flex-direction: column; gap: 6px; overflow-y: auto; min-height: 0">
        ${list8.map(t => html`<button role="tab" aria-selected=${s.tab === t[0] ? 'true' : 'false'} data-autofocus=${s.tab === t[0] ? 'true' : null} data-nav-active=${s.tab === t[0] ? 'true' : null} class=${s.tab === t[0] ? 'sitem on' : 'sitem'} onFocus=${() => { if (s.tab !== t[0]) this.setState({ tab: t[0] }); }} onClick=${() => { if (s.tab !== t[0]) this.setState({ tab: t[0] }); else this.enterSection(); }}>
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${t[4]}</svg>
          <span style="display: flex; flex-direction: column; gap: 2px; min-width: 0"><b>${t[1]}</b><small style=${t[3] ? 'color: ' + t[3] : ''}>${t[2]}</small></span>
        </button>`)}
      </div>
    </div>
    <div class="spane">
      <h2>${cur[1]}</h2>
      <div class=${'sbody big'} key=${cur[0]}>${content}</div>
    </div>
  </div>`;
    }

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
    }
  }

  // Сцена масштабируется на весь экран (1080p, 4K); её размер в точках зависит от режима и пропорций экрана
  // (stage.js). При смене размера интерфейс перестраивает раскладку под новое полотно.
  function fit() {
    const r = window.SlimStage.apply(stage, scaleMode);
    if (r.w !== STAGE.w || r.h !== STAGE.h) {
      STAGE.w = r.w; STAGE.h = r.h;
      if (window.__slimhubStage) window.__slimhubStage(r.w, r.h);
    }
  }
  window.addEventListener('resize', fit);
  // Контекстное меню (правая кнопка мыши, клавиша Menu на пульте) не открываем: в поле ввода оно (Cut, Copy, Paste, Undo…)
  // всплывало в углу экрана и ломало управление. Сигнал WebKit context-menu для этого меню не срабатывает, помогает только
  // отмена события в странице. Клавиша Menu открывает настройки (onKey). В киоск-окнах браузера меню остаётся.
  document.addEventListener('contextmenu', e => e.preventDefault(), true);
  // Сцена никогда не прокручивается целиком (защита от прокрутки при фокусе и колесе).
  document.addEventListener('scroll', e => {
    const t = e.target;
    if (t === document || t === stage || (t.parentElement === stage)) {
      if (t === document) { window.scrollTo(0, 0); } else { t.scrollTop = 0; t.scrollLeft = 0; }
    }
  }, true);
  fit();
  render(html`<${App}/>`, stage);
  if (window.SlimhubSplash) window.SlimhubSplash.step('cfg');   // интерфейс собран, настройки применены
})();
