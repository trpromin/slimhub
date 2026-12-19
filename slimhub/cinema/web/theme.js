// Оформление из лаунчера: тема (красная / синяя / бирюзовая) и «Рамка у ярлыков». Начальные значения приходят из Python
// в window.Cinema.boot, смена в настройках лаунчера — событием «look» на лету. В браузере без Python остаётся красная тема из :root в app.css.
(function () {
  const root = document.documentElement;
  function apply(d) {
    const vars = (d && d.themeVars) || {};
    for (const k of Object.keys(vars)) root.style.setProperty(k, vars[k]);
    root.classList.toggle('nb', !(d && d.tileBorder));   // как в лаунчере: без рамки — класс nb
  }
  apply(window.Cinema && window.Cinema.boot);
  if (window.Cinema && window.Cinema.on) window.Cinema.on('look', apply);
})();
