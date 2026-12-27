// Стрелка «назад» в окнах с шагом назад. Только для мыши: это ::before заголовка, фокуса пульта у неё нет.
// Нажатие повторяет клавишу Back (Escape).
(() => {
  // Только галочка, без фона и рамки, в левом поле — отдельно от верхней панели; зона нажатия крупнее значка.
  const ICON = "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='24' height='24' viewBox='0 0 24 24' fill='none' stroke='%239FB0C2' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M15 5l-7 7 7 7'/%3E%3C/svg%3E\")";
  const css = document.createElement('style');
  css.textContent = `[data-back]::before{content:"";position:absolute;width:48px;height:52px;background:${ICON} center no-repeat;cursor:pointer;pointer-events:auto;z-index:5}
[data-back="title"],:is(.vhead,.vbar)[data-back]{position:relative}
[data-back="title"]::before{left:-30px;top:50%;margin-top:-22px;width:30px;height:44px}
h2[data-back="title"]::before{left:-44px;width:44px}
.top[data-back]::before{left:-48px;top:0}
.vtop[data-back]::before{left:0;top:24px}
:is(.vhead,.vbar)[data-back]::before{left:0;top:18px}
.vbar[data-back]::before{top:25px}
[data-back="float"]::before{left:0;top:24px}`;
  document.head.appendChild(css);
  const SKIP = '.sfull,.sside,[data-modal="ctOpen"],[data-modal="keyTest"]';
  const visible = e => e.getClientRects().length > 0;
  const title = box => [...box.querySelectorAll('h1,h2,h3,span,div,b')].find(e => !e.closest('button') && e.childElementCount === 0 && e.textContent.trim() && visible(e) && parseFloat(getComputedStyle(e).fontSize) >= 18);
  const set = (e, kind) => { if (e && e.getAttribute('data-back') !== kind) e.setAttribute('data-back', kind); };
  const full = b => { const r = document.getElementById('stage') || document.body; return b.offsetWidth >= r.offsetWidth * .95 && b.offsetHeight >= r.offsetHeight * .95; };
  function mark() {
    // верхние панели приложений и шапки шторок
    document.querySelectorAll('.top, .vtop').forEach(e => { if (e.childElementCount) set(e, 'bar'); });
    // только полноэкранные окна: у модальных окон и шторок стрелки нет
    document.querySelectorAll('[role="dialog"], [role="alertdialog"]').forEach(box => {
      if (box.matches(SKIP) || box.closest('[data-modal="keyTest"]') || box.matches('.sheet') || !full(box)) return;
      if (box.getAttribute('data-back') === 'float' && !box.matches('.vdim')) box.removeAttribute('data-back');   // элемент переиспользован другим окном
      const head = box.querySelector('.vhead,.vbar');
      if (head) { if (box.getAttribute('data-back') === 'float') box.removeAttribute('data-back'); return set(head, 'bar'); }                 // SlimTube и результаты голосового поиска
      if (box.matches('.vdim')) return set(box, 'float'); // «Слушаю», «Распознаю»
      if (box.querySelector('[data-back]')) return;
      set(title(box), 'title');
    });
  }
  let queued = false;
  new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; mark(); }); } })
    .observe(document.documentElement, { childList: true, subtree: true });
  mark();
  const hit = e => { const t = e.target; if (!t.hasAttribute || !t.hasAttribute('data-back')) return false;
    const r = t.getBoundingClientRect(), k = r.width / (t.offsetWidth || r.width), x = (e.clientX - r.left) / k, y = (e.clientY - r.top) / k;
    const b = getComputedStyle(t, '::before'), px = v => parseFloat(v) || 0;
    const l = px(b.left), top = px(b.top) + px(b.marginTop);
    return x >= l && x <= l + px(b.width) && y >= top && y <= top + px(b.height); };
  ['pointerdown', 'mousedown', 'click'].forEach(type => window.addEventListener(type, e => {
    if (e.button !== 0 || !hit(e)) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (type !== 'click') return;
    const el = document.activeElement || document.body;
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true }));
    el.dispatchEvent(new KeyboardEvent('keyup', { key: 'Escape', code: 'Escape', bubbles: true }));
  }, true));
})();
