/* Мультиязычность интерфейса. Ключ — русский исходный текст; нет перевода — показывается он сам.
 *   T('Настройки')                    → «Settings» (en) / «Einstellungen» (de)
 *   T('Выше: {n}', { n: 3 })          → подстановка {имя}
 * Язык берётся из настроек (state.language), иначе из SLIMHUB_BOOT.language (его задаёт Python). */
(function () {
  const LANGS = [['en', 'English'], ['ru', 'Русский'], ['de', 'Deutsch']];
  const D = { en: {}, de: {} };   // словари — в lang/*.js, подключаются сразу после этого файла

  const boot = window.SLIMHUB_BOOT || {};
  let current = (boot.settings && boot.settings.language) || boot.language || 'en';   // по умолчанию английский
  if (!D[current] && current !== 'ru') current = 'en';
  const subs = [];

  function T(ru, p) {
    let s = (D[current] && D[current][ru]) || ru;
    if (p) s = s.replace(/\{(\w+)\}/g, (m, k) => (p[k] !== undefined ? p[k] : m));
    return s;
  }
  window.SlimhubI18n = {
    T, languages: LANGS, dict: D,
    get lang() { return current; },
    set(code) {
      if (!LANGS.some(l => l[0] === code)) return current;
      current = code;
      document.documentElement.lang = code;
      subs.forEach(fn => { try { fn(code); } catch (e) { console.error(e); } });
      return current;
    },
    onChange(fn) { subs.push(fn); }
  };
  document.documentElement.lang = current;
})();
