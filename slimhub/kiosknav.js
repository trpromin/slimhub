/* Slimhub: управление с пульта на сайтах в окне-киоске (slimhub.webapp внедряет этот файл в каждую страницу).
 *
 * Стрелка переносит фокус на ближайший по экрану элемент в этом направлении: ссылку, кнопку, поле, вкладку,
 * пункт меню; ←/→ — только в своей строке. OK (Enter) нажимает выбранное, в том числе «кнопки» из div с обработчиком
 * клика. Если выше или ниже ничего нет, страница (или прокручиваемая панель под фокусом) прокручивается.
 * В поле ввода ←/→ двигают курсор, ↑/↓ уходят из поля; в выпадающем списке и ползунке стрелки остаются у них.
 * Удержание OK (не в поле ввода) — быстрое меню VPN лаунчера: сообщение slimhub → webapp.py → D-Bus vpnPicker.
 * Поэтому OK вне полей нажимает выбранное при отпускании, а не при нажатии.
 */
(function () {
  'use strict';
  if (window.__slimhubNav) return;
  window.__slimhubNav = true;

  const DIRS = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down' };
  const SEL = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex]:not([tabindex="-1"]),' +
    '[contenteditable=""],[contenteditable=true],[role=button],[role=link],[role=tab],[role=menuitem],[role=option],' +
    '[role=checkbox],[role=radio],[role=switch],[role=treeitem],[role=gridcell],[onclick]';
  const TEXT = /^(text|search|email|url|tel|password|number|date|time|datetime-local|month|week)$/;

  function visible(el) {
    if (el.disabled || el.getAttribute('aria-hidden') === 'true' || el.closest('[inert]')) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    if (r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) return false;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || parseFloat(st.opacity) === 0) return false;
    // элемент не перекрыт чужим слоем (открытое окно сайта поверх страницы)
    const x = Math.min(innerWidth - 1, Math.max(0, r.left + r.width / 2)), y = Math.min(innerHeight - 1, Math.max(0, r.top + r.height / 2));
    const top = document.elementFromPoint(x, y);
    return !top || el === top || el.contains(top) || top.contains(el);
  }

  function candidates() {
    const out = [];
    for (const el of document.querySelectorAll(SEL)) {
      // вложенный кликабельный элемент внутри уже выбранного (иконка в кнопке) — не отдельная цель
      if (el.parentElement && el.parentElement.closest(SEL) && !el.matches('a[href],button,input,select,textarea')) continue;
      if (visible(el)) out.push(el);
    }
    return out;
  }

  // Ближайший кандидат в направлении: ←/→ — только в той же строке (пересечение по вертикали);
  // ↑/↓ — ближайшая строка, в ней ближайший по горизонтали. Как навигация в лаунчере (web/nav.js).
  function best(from, cands, dir) {
    const a = from.getBoundingClientRect();
    const acx = (a.left + a.right) / 2, acy = (a.top + a.bottom) / 2;
    let res = null, bestV = Infinity;
    for (const el of cands) {
      if (el === from || el.contains(from) || from.contains(el)) continue;
      const b = el.getBoundingClientRect();
      const bcx = (b.left + b.right) / 2, bcy = (b.top + b.bottom) / 2;
      let along, across, overlap;
      if (dir === 'left' || dir === 'right') {
        along = dir === 'right' ? b.left - a.right : a.left - b.right;
        if ((dir === 'right' ? bcx - acx : acx - bcx) <= 1) continue;
        overlap = b.top < a.bottom && b.bottom > a.top;
        if (!overlap) continue;   // ←/→ только в своей строке, как в лаунчере
        across = Math.abs(bcy - acy);
      } else {
        along = dir === 'down' ? b.top - a.bottom : a.top - b.bottom;
        if ((dir === 'down' ? bcy - acy : acy - bcy) <= 1) continue;
        overlap = b.left < a.right && b.right > a.left;
        across = overlap ? 0 : Math.abs(bcx - acx);
      }
      const v = Math.max(0, along) + across * (dir === 'left' || dir === 'right' ? 3 : 2) + (overlap ? 0 : 20);
      if (v < bestV) { bestV = v; res = el; }
    }
    return res;
  }

  function scrollable(el, dir) {
    const vert = dir === 'up' || dir === 'down';
    for (let p = el; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      const st = getComputedStyle(p), ov = vert ? st.overflowY : st.overflowX;
      if ((ov === 'auto' || ov === 'scroll') && (vert ? p.scrollHeight > p.clientHeight : p.scrollWidth > p.clientWidth)) return p;
    }
    return null;
  }

  function scrollBy(dir, from) {
    const box = (from && scrollable(from, dir)) || document.scrollingElement || document.documentElement;
    const vert = dir === 'up' || dir === 'down', sign = dir === 'down' || dir === 'right' ? 1 : -1;
    const size = vert ? (box === document.scrollingElement ? innerHeight : box.clientHeight) : (box === document.scrollingElement ? innerWidth : box.clientWidth);
    box.scrollBy({ top: vert ? sign * size * 0.4 : 0, left: vert ? 0 : sign * size * 0.4, behavior: 'smooth' });
  }

  function focusEl(el) {
    if (!el.matches('a[href],button,input,select,textarea,summary,[tabindex]') ) el.setAttribute('tabindex', '-1');
    el.focus({ preventScroll: true });
    el.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' });
  }

  function textCaretStays(el, dir) {
    if (dir === 'up' || dir === 'down') return el.tagName === 'TEXTAREA' || el.isContentEditable;
    if (el.isContentEditable) return true;
    if (el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && TEXT.test(el.type || 'text'))) {
      // ←/→ двигают курсор, а с края поля уходят дальше
      try {
        const len = (el.value || '').length, s = el.selectionStart, e = el.selectionEnd;
        if (s == null) return true;
        return dir === 'left' ? !(s === 0 && e === 0) : !(s === len && e === len);
      } catch (_) { return true; }
    }
    return false;
  }

  const HOLD_MS = 650;      // как удержание OK в лаунчере и плеере
  let okTimer = null, okEl = null;
  const typing = el => !!el && (el.isContentEditable || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT' ||
    (el.tagName === 'INPUT' && !/^(button|submit|reset|checkbox|radio|image|file|color|range)$/.test(el.type || 'text')));
  function press(el) {
    if (!el || !el.isConnected) return;
    if (el.matches('a[href],button,input,select,textarea,summary') || el.matches(SEL)) el.click();
  }
  function vpnMenu() {
    try { window.webkit.messageHandlers.slimhub.postMessage('vpnPicker'); } catch (_) { /* не в окне slimhub */ }
  }
  window.addEventListener('keyup', e => {
    if (e.key !== 'Enter' || !okTimer) return;
    clearTimeout(okTimer);
    okTimer = null;
    e.preventDefault(); e.stopPropagation();
    press(okEl);              // короткое OK — нажать выбранное
    okEl = null;
  }, true);

  window.addEventListener('keydown', e => {   // window, фаза перехвата: раньше обработчиков самого сайта
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const ae = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    // OK вне поля ввода: короткое — нажать (при отпускании), удержание — быстрое меню VPN
    if (e.key === 'Enter' && !typing(ae)) {
      e.preventDefault(); e.stopPropagation();
      if (e.repeat || okTimer) return;
      okEl = ae;
      okTimer = setTimeout(() => { okTimer = null; okEl = null; vpnMenu(); }, HOLD_MS);
      return;
    }
    const dir = DIRS[e.key];
    if (dir) {
      if (ae && (ae.tagName === 'SELECT' || (ae.tagName === 'INPUT' && /^(range|date|time|number)$/.test(ae.type)) ||
                 ae.matches('[role=slider],[role=listbox] *,[role=spinbutton]'))) return;   // стрелки нужны самому элементу
      if (ae && textCaretStays(ae, dir)) return;
      const cands = candidates();
      let to = null;
      if (ae && visible(ae)) to = best(ae, cands, dir);
      else {
        // фокуса нет — берём верхний левый видимый элемент
        to = cands.slice().sort((x, y) => { const a = x.getBoundingClientRect(), b = y.getBoundingClientRect(); return (a.top - b.top) || (a.left - b.left); })[0] || null;
      }
      e.preventDefault(); e.stopPropagation();
      if (to) focusEl(to); else if (dir === 'up' || dir === 'down' || !ae) scrollBy(dir, ae);
      return;
    }
    if ((e.key === 'Enter' || e.key === ' ') && ae && !e.repeat) {
      // Enter у ссылок, кнопок и полей работает сам; «кнопки» из div/span нажимаем кликом
      if (ae.matches('a[href],button,input,select,textarea,summary')) return;
      if (e.key === ' ' && ae.isContentEditable) return;
      if (ae.matches(SEL)) { e.preventDefault(); e.stopPropagation(); ae.click(); }
    }
  }, true);
})();
