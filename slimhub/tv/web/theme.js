// Оформление из лаунчера: тема (красная / синяя / бирюзовая). Начальные значения приходят из Python в window.Tv.boot,
// смена в настройках лаунчера — событием «look» на лету. В браузере без Python остаётся красная тема из app.css «Музыки».
(function () {
  const root = document.documentElement;
  function apply(d) {
    const vars = (d && d.themeVars) || {};
    for (const k of Object.keys(vars)) root.style.setProperty(k, vars[k]);
  }
  apply(window.Tv && window.Tv.boot);
  if (window.Tv && window.Tv.on) window.Tv.on('look', apply);
})();
