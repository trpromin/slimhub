/* Slimhub: пуск/пауза и переключение треков с пульта на музыкальных сайтах в окне-киоске.
 *
 * slimhub.webapp внедряет файл до скриптов сайта и по кнопкам пульта вызывает window.__slimhubMedia('toggle' | 'next' | 'prev').
 * Порядок поиска:
 *   1. Media Session API: сайты (Яндекс Музыка, Spotify, YouTube Music…) сами регистрируют обработчики play/pause/
 *      nexttrack/previoustrack — перехватываем их регистрацию и вызываем напрямую;
 *   2. кнопки известных сервисов на странице (ниже SITES);
 *   3. <audio>/<video> на странице: пуск/пауза.
 */
(function () {
  'use strict';
  if (window.__slimhubMedia) return;

  const handlers = {};
  try {
    const ms = navigator.mediaSession;
    if (ms && ms.setActionHandler) {
      const orig = ms.setActionHandler.bind(ms);
      ms.setActionHandler = function (action, fn) {
        handlers[action] = fn || null;
        return orig(action, fn);
      };
    }
  } catch (_) { /* Media Session нет — останутся кнопки сайта */ }

  // Кнопки сервисов: первый найденный видимый селектор. Сайты меняют разметку — добавляйте варианты сюда.
  const SITES = [
    { host: /(^|\.)music\.yandex\.(ru|com|by|kz|uz)$|(^|\.)music\.ya\.ru$/,
      toggle: ['button[aria-label="Пауза"]', 'button[aria-label="Воспроизведение"]', 'button[aria-label="Play"]', 'button[aria-label="Pause"]',
               '[data-test-id="PAUSE_BUTTON"]', '[data-test-id="PLAY_BUTTON"]', '.player-controls__btn_play'],
      next: ['button[aria-label="Следующая песня"]', 'button[aria-label="Следующий трек"]', 'button[aria-label="Next song"]',
             '[data-test-id="NEXT_TRACK_BUTTON"]', '.player-controls__btn_next'],
      prev: ['button[aria-label="Предыдущая песня"]', 'button[aria-label="Предыдущий трек"]', 'button[aria-label="Previous song"]',
             '[data-test-id="PREVIOUS_TRACK_BUTTON"]', '.player-controls__btn_prev'] },
    { host: /(^|\.)open\.spotify\.com$/,
      toggle: ['[data-testid="control-button-playpause"]'],
      next: ['[data-testid="control-button-skip-forward"]'],
      prev: ['[data-testid="control-button-skip-back"]'] }
  ];

  function shown(el) {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && !el.disabled;
  }

  function siteButton(cmd) {
    const site = SITES.find(s => s.host.test(location.hostname));
    if (!site) return null;
    for (const sel of site[cmd] || []) {
      const el = [...document.querySelectorAll(sel)].find(shown);
      if (el) return el;
    }
    return null;
  }

  function mediaEls() { return [...document.querySelectorAll('audio,video')]; }

  function playing() {
    try { if (navigator.mediaSession && navigator.mediaSession.playbackState !== 'none') return navigator.mediaSession.playbackState === 'playing'; } catch (_) {}
    return mediaEls().some(m => !m.paused && !m.ended);
  }

  function call(action) {
    const fn = handlers[action];
    if (typeof fn !== 'function') return false;
    try { fn({ action }); return true; } catch (_) { return false; }
  }

  window.__slimhubMedia = function (cmd) {
    if (cmd === 'toggle') {
      const on = playing();
      if (call(on ? 'pause' : 'play')) return 'session';
      const b = siteButton('toggle');
      if (b) { b.click(); return 'button'; }
      const m = mediaEls().find(x => !x.paused) || mediaEls()[0];
      if (m) { m.paused ? m.play().catch(() => {}) : m.pause(); return 'element'; }
      return 'none';
    }
    const action = cmd === 'next' ? 'nexttrack' : 'previoustrack';
    if (call(action)) return 'session';
    const b = siteButton(cmd);
    if (b) { b.click(); return 'button'; }
    return 'none';
  };
  // для проверки: какие действия Media Session зарегистрировал сайт
  window.__slimhubMedia.actions = () => Object.keys(handlers).filter(k => typeof handlers[k] === 'function');
})();
