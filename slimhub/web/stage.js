/* Размер сцены и масштаб под экран. Общий для заставки (splash.js) и интерфейса (app.js).
 *
 * Интерфейс рисуется на полотне в «точках сцены»; полотно целиком масштабируется на экран.
 * Режимы (настройка scaleMode, Настройки → Изображение и звук → «Масштаб интерфейса»):
 *   adaptive — полотно повторяет пропорции экрана: высота 720, ширина 720 × (ширина / высота экрана),
 *              от 960 (4:3) до 1720 (21:9 и шире). Для экранов уже 4:3 (портрет) ширина 960,
 *              высота растёт до 1720. Поля остаются только за этими пределами (32:9, очень вытянутый портрет).
 *   fit      — прежнее полотно 1280×720, вписано целиком, при другом соотношении сторон по краям поля.
 *   fill     — полотно 1280×720 на весь экран без полей, лишнее обрезается по краям.
 */
(function () {
  const BASE_W = 1280, BASE_H = 720, MIN_W = 960, MAX_W = 1720, MAX_H = 1720;
  const MODES = ['adaptive', 'fit', 'fill'];

  function size(mode, iw, ih) {
    iw = Math.max(1, iw || 1); ih = Math.max(1, ih || 1);
    let w = BASE_W, h = BASE_H;
    if (mode !== 'fit' && mode !== 'fill') {
      const a = iw / ih;
      if (a >= MIN_W / BASE_H) { h = BASE_H; w = Math.min(MAX_W, Math.round(BASE_H * a)); }
      else { w = MIN_W; h = Math.min(MAX_H, Math.round(MIN_W / a)); }
    }
    const sc = mode === 'fill' ? Math.max(iw / w, ih / h) : Math.min(iw / w, ih / h);
    return { w, h, sc, x: (iw - w * sc) / 2, y: (ih - h * sc) / 2 };
  }

  // Применить к элементу: размер полотна и преобразование; --u на странице — длина точки сцены. Возвращает расчёт.
  function apply(el, mode) {
    const r = size(mode, window.innerWidth, window.innerHeight);
    el.style.width = r.w + 'px';
    el.style.height = r.h + 'px';
    el.style.transform = 'translate(' + r.x + 'px,' + r.y + 'px) scale(' + r.sc + ')';
    // точка сцены в пикселях экрана — для экрана загрузки (loader.css)
    document.documentElement.style.setProperty('--u', r.sc + 'px');
    return r;
  }

  const api = { BASE_W, BASE_H, MIN_W, MAX_W, MAX_H, MODES, size, apply };
  if (typeof window !== 'undefined') window.SlimStage = api;
  if (typeof module !== 'undefined') module.exports = api;
})();
