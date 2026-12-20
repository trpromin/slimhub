// Оформление из лаунчера: тема (красная / синяя / бирюзовая). Начальные значения приходят из Python в window.Photos.boot,
// смена в настройках лаунчера — событием «look» на лету. В браузере без Python остаётся красная тема из :root в app.css.
(function () {
  const root = document.documentElement;
  function apply(d) {
    const vars = (d && d.themeVars) || {};
    for (const k of Object.keys(vars)) root.style.setProperty(k, vars[k]);
  }
  apply(window.Photos && window.Photos.boot);
  if (window.Photos && window.Photos.on) window.Photos.on('look', apply);
})();
