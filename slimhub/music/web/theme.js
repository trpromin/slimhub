// Оформление из лаунчера: тема (красная / синяя / бирюзовая). Начальные значения приходят из Python в window.Music.boot,
// смена в настройках лаунчера — событием «look» на лету. В браузере без Python остаётся красная тема из :root в app.css.
(function () {
  const root = document.documentElement;
  function apply(d) {
    const vars = (d && d.themeVars) || {};
    for (const k of Object.keys(vars)) root.style.setProperty(k, vars[k]);
  }
  apply(window.Music && window.Music.boot);
  if (window.Music && window.Music.on) window.Music.on('look', apply);
})();
