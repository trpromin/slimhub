/* Slimhub: поле ввода не включается, пока на нём не нажали OK.
 *
 * Стрелки переносят фокус на строку поиска или поле ввода, но писать в него (и показывать экранную клавиатуру) начинают
 * только после OK: до этого поле только для чтения, OK лишь «включает» его. Enter при отправке, Esc и уход фокуса снова
 * запирают поле. Нажатие мышью или пальцем включает поле сразу. Подключается во всех окнах slimhub (лаунчер, «Фильмотека»,
 * «Фото», «Музыка»).
 *
 * Одного readonly мало: WebKitGTK вызывает экранную клавиатуру и на поле только для чтения. Она перехватывала OK, поле не
 * отпиралось, и значение нельзя было изменить. Поэтому запертое поле несёт метку для slimhub-osk (osk/im.py, FieldState.locked):
 * autocapitalize="characters" вместе с выключенной проверкой орфографии. На такое поле клавиатура не реагирует.
 */
(function () {
  'use strict';
  if (window.__slimInputGate) return;
  window.__slimInputGate = true;
  const TYPES = /^(text|search|password|number|tel|email|url)?$/i;
  const gateable = el => !!el && el.nodeType === 1 && ((el.tagName === 'INPUT' && TYPES.test(el.getAttribute('type') || '')) || el.tagName === 'TEXTAREA');
  let armed = null, refocus = false;

  const MARK = { autocapitalize: 'characters', spellcheck: 'false' };   // метка запертого поля для slimhub-osk
  const saved = new WeakMap();   // прежние значения этих атрибутов
  function lock(el) {
    if (el.readOnly) return;
    saved.set(el, Object.keys(MARK).map(a => [a, el.getAttribute(a)]));
    Object.keys(MARK).forEach(a => el.setAttribute(a, MARK[a]));
    el.setAttribute('readonly', ''); el.setAttribute('data-gated', '');
  }
  function unlock(el) {
    if (!el.hasAttribute('data-gated')) return;
    (saved.get(el) || []).forEach(([a, v]) => { if (v === null) el.removeAttribute(a); else el.setAttribute(a, v); });
    el.removeAttribute('readonly'); el.removeAttribute('data-gated');
  }
  // Поле заперли или отперли: программа ввода узнаёт об этом только при новом фокусе
  function announce(el) {
    if (document.activeElement !== el) return;
    refocus = true;
    el.blur(); el.focus();
    try { const n = (el.value || '').length; el.setSelectionRange(n, n); } catch (_) { /* number, email: без выделения */ }
    refocus = false;
  }
  function arm(el) {
    armed = el;
    unlock(el);
    announce(el);
  }
  function disarm(el) {
    if (armed === el) armed = null;
    if (el.isConnected && gateable(el) && document.activeElement === el) { lock(el); announce(el); }
  }
  // Фокус из кода (открытие окна) приходит раньше, чем MutationObserver запрёт новое поле: запираем прямо перед фокусом
  [window.HTMLInputElement, window.HTMLTextAreaElement].forEach(type => {
    type.prototype.focus = function (options) {
      if (gateable(this) && this !== armed) lock(this);
      return HTMLElement.prototype.focus.call(this, options);
    };
  });

  // Все поля запираются сразу, как появились в странице, и снова — когда фокус ушёл: поле, которое получает фокус
  // уже редактируемым, успевает показать экранную клавиатуру до того, как focusin его запрёт
  const lockAll = root => {
    if (!root || root.nodeType !== 1) return;
    if (gateable(root) && root !== armed) lock(root);
    root.querySelectorAll && root.querySelectorAll('input,textarea').forEach(el => { if (gateable(el) && el !== armed) lock(el); });
  };
  const watch = () => {
    lockAll(document.body);
    new MutationObserver(list => list.forEach(m => m.addedNodes.forEach(lockAll))).observe(document.body, { childList: true, subtree: true });
  };
  if (document.body) watch(); else document.addEventListener('DOMContentLoaded', watch);

  document.addEventListener('focusin', e => {
    const el = e.target;
    if (!gateable(el) || el === armed || el.readOnly) return;
    lock(el);
  }, true);
  document.addEventListener('focusout', e => {
    const el = e.target;
    if (refocus || !gateable(el)) return;
    if (armed === el) armed = null;
    if (el.isConnected) lock(el);
  }, true);
  // Мышь и палец: поле включается сразу, до того как оно получит фокус
  const touch = e => { const el = e.target; if (gateable(el) && (armed !== el || el.hasAttribute('data-gated'))) arm(el); };
  document.addEventListener('pointerdown', touch, true);
  document.addEventListener('mousedown', touch, true);

  // Программный вход в поле по OK на «строке поиска» (подпись-кнопка рядом с полем): фокус и сразу включено
  window.SlimInputGate = { activate(el) { if (!el) return; el.focus(); if (gateable(el)) arm(el); } };

  window.addEventListener('keydown', e => {
    const el = e.target;
    if (!gateable(el)) return;
    if (el !== armed) {
      // OK на запертом поле только включает его: ни отправки, ни действия страницы
      if (e.key === 'Enter' && !e.ctrlKey && !e.altKey && !e.metaKey) {
        e.preventDefault(); e.stopImmediatePropagation();
        if (!e.repeat) arm(el);
      }
      return;
    }
    if ((e.key === 'Enter' && el.tagName !== 'TEXTAREA') || e.key === 'Escape') setTimeout(() => disarm(el), 0);
  }, true);
})();
