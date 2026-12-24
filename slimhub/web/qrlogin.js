/* Slimhub — единый экран «данные с телефона»: Immich, Jellyfin, AdGuard VPN, облака, ключ восстановления, ntfy.
 * Слева подпись, заголовок, нумерованные шаги и примечание, справа карточка: QR-код, код с экрана, адрес, состояние.
 * Возвращает строку HTML (все тексты экранируются): годится и для Preact (dangerouslySetInnerHTML), и для «Фотографий».
 * Стили — qrlogin.css. Нижняя строка кнопок и подсказок — у каждого окна своя, классы .qrw-nav и .qrw-foot.
 */
(function () {
  'use strict';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

  // Тёмные модули на белой плашке (телефон читает только такой), тихая зона — 2 модуля. Интернет не нужен (vendor/qrcode.js).
  // Не получилось (слишком длинная ссылка) — пустая строка.
  function svg(text, label) {
    try {
      const q = window.qrcode(0, 'M'); q.addData(text); q.make();
      const n = q.getModuleCount(); let d = '';
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (q.isDark(y, x)) d += `M${x + 2} ${y + 2}h1v1h-1z`;
      return `<svg viewBox="0 0 ${n + 4} ${n + 4}" shape-rendering="crispEdges" role="img" aria-label="${esc(label || 'QR')}"><path d="${d}" fill="#000"/></svg>`;
    } catch (e) { return ''; }
  }

  const mark = ok => `<svg class="qrl-ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="12" fill="${ok ? '#12302A' : '#35181B'}"/>`
    + `<path d="${ok ? 'M5 12.5l4.5 4.5L19 7.5' : 'M7 7l10 10M17 7L7 17'}" fill="none" stroke="${ok ? '#4FC3AB' : '#F87171'}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

  // Состояния 'ok' и 'error' — финальный экран: крупный значок по центру, заголовок, состояние и примечание.
  // o: { cap, title, steps: [текст], note, url (что в QR), label, code, address, status, state: 'busy' | 'wait' | 'ok' | 'error' | 'idle' }
  function block(o) {
    const st = o.state || 'wait', code = o.code ? String(o.code) : '';
    if (st === 'ok' || st === 'error') {
      return `<div class="qrl qrl-res ${st}">${mark(st === 'ok')}${o.cap ? `<span class="qrl-cap">${esc(o.cap)}</span>` : ''}<span class="qrl-t">${esc(o.title)}</span>
        ${o.status ? `<span class="qrl-st" role="status">${esc(o.status)}</span>` : ''}${o.note ? `<span class="qrl-note">${esc(o.note)}</span>` : ''}</div>`;
    }
    const pic = st === 'busy' ? '<span class="qrl-spin big" aria-hidden="true"></span>'
      : o.url ? `<div class="qrl-box">${svg(o.url, o.label)}</div>` : '';
    const steps = (o.steps || []).filter(Boolean);
    return `<div class="qrl">
      <div class="qrl-l">${o.cap ? `<span class="qrl-cap">${esc(o.cap)}</span>` : ''}<span class="qrl-t">${esc(o.title)}</span>
        ${steps.length ? `<ol class="qrl-steps">${steps.map(s => `<li><span>${esc(s)}</span></li>`).join('')}</ol>` : ''}
        ${o.note ? `<span class="qrl-note">${esc(o.note)}</span>` : ''}</div>
      <div class="qrl-c"><div class="qrl-pic">${pic}</div>
        ${code ? `<span class="qrl-code${code.length > 12 ? ' long' : ''}" data-qr-code>${esc(code)}</span>` : ''}
        ${o.address ? `<span class="qrl-addr">${esc(o.address)}</span>` : ''}
        <span class="qrl-st" role="status">${st === 'wait' ? '<span class="qrl-spin" aria-hidden="true"></span>' : ''}<span>${esc(o.status)}</span></span></div>
    </div>`;
  }

  // Адрес для подписи: без «https://», параметров и одноразового ключа.
  const shortUrl = u => String(u || '').replace(/^https?:\/\//, '').replace(/[?#].*$/, '').replace(/\/$/, '');

  window.SlimhubQr = { svg, block, shortUrl };
})();
