/* DIAG — диагностика интерфейса на время разработки. ВЫРЕЗАТЬ ПЕРЕД РЕЛИЗОМ (docs/09-diagnostics.md, grep -rn DIAG).
 *
 * Отправляет в журнал диагностики (slimhub/diag.py → ~/.local/state/slimhub/diag/timeline.log):
 *   видимость страницы, фокус, размер, ошибки JS, скачки времени (страница стояла), смены состояния интерфейса
 *   (затемнение, панели, окна), события заставки. F9 — сохранить инцидент вручную.
 * Включается, только если Python передал boot.diag (config.json → diag.enabled); иначе всё — пустые заглушки.
 */
(function () {
  'use strict';
  const S = window.Slimhub;
  const off = { event() {}, state() {} };
  if (!S || !S.native || !(S.boot && S.boot.diag)) { window.SlimhubDiag = off; return; }

  const send = (kind, data) => { try { S.call('diagEvent', { kind, data: data || {} }); } catch (e) { /* не мешаем работе */ } };

  document.addEventListener('visibilitychange', () => send('visibility', { state: document.visibilityState }));
  window.addEventListener('focus', () => send('focus'));
  window.addEventListener('blur', () => send('blur'));
  window.addEventListener('resize', () => send('resize', { w: innerWidth, h: innerHeight, dpr: devicePixelRatio }));
  window.addEventListener('error', e => send('jsError', { msg: String(e.message).slice(0, 300), src: e.filename, line: e.lineno, col: e.colno }));
  window.addEventListener('unhandledrejection', e => send('jsRejection', { msg: String(e.reason).slice(0, 300) }));

  // Скачок времени: таймер раз в секунду не срабатывал дольше 3 с (страница или вся система стояли).
  let last = Date.now();
  setInterval(() => { const t = Date.now(), gap = t - last; last = t; if (gap > 3000) send('timeJump', { gapMs: gap }); }, 1000);

  // F9 — инцидент вручную, когда что-то видно глазами, а проба не сработала.
  document.addEventListener('keydown', e => {
    if (e.key === 'F9') { e.preventDefault(); send('manualKey'); S.call('diagSnapshot', { reason: 'F9' }); }
  }, true);

  const WATCH = ['dimmed', 'preview', 'settings', 'setClosing', 'powerOpen', 'confirm', 'ctOpen', 'vpnHelp', 'vpnPick', 'addMode', 'openId', 'theme', 'bg', 'bgDim'];
  window.SlimhubDiag = {
    event: send,
    // Вызывается из App.componentDidUpdate: только изменившиеся ключи из WATCH.
    state(prev, cur) {
      const ch = {};
      WATCH.forEach(k => { if (prev[k] !== cur[k]) ch[k] = cur[k]; });
      if (Object.keys(ch).length) send('state', ch);
    }
  };
  send('boot', { w: innerWidth, h: innerHeight, dpr: devicePixelRatio, ua: navigator.userAgent.slice(0, 160) });
})();
