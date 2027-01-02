// Language buttons of the privacy policy: all three versions are in the page, style.css shows the one that matches <html lang>.
(function () {
  'use strict';
  const root = document.documentElement;
  const buttons = document.querySelectorAll('[data-lang]');
  const show = (lang) => {
    root.lang = lang;
    document.title = document.querySelector(`.policy[lang=${lang}]`).dataset.title;
    buttons.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lang === lang)));
    root.classList.remove('wait');
  };
  buttons.forEach((b) => b.addEventListener('click', () => {
    try { localStorage.setItem('slimhub-lang', b.dataset.lang); } catch (e) { /* storage is blocked */ }
    show(b.dataset.lang);
  }));
  show(root.lang);
})();
