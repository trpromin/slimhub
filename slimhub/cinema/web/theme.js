// Тема оформления из лаунчера (красная / синяя / бирюзовая). Цвета приходят из Python (cinema/themes.py) в window.Cinema.boot.themeVars;
// в браузере без Python остаётся красная тема из :root в app.css.
(function () {
  const vars = (window.Cinema && window.Cinema.boot && window.Cinema.boot.themeVars) || {};
  const root = document.documentElement;
  for (const k of Object.keys(vars)) root.style.setProperty(k, vars[k]);
})();
