// Picks the language before the page is drawn: ?lang=de, then the visitor's earlier choice,
// then the browser's languages in their order, otherwise English.
(function () {
  var known = ['en', 'de', 'ru'];
  var wanted = [new URLSearchParams(location.search).get('lang')];
  try { wanted.push(localStorage.getItem('slimhub-lang')); } catch (e) { /* storage is blocked */ }
  wanted = wanted.concat(navigator.languages || [navigator.language]);
  var lang = 'en';
  for (var i = 0; i < wanted.length; i++) {
    var code = String(wanted[i] || '').toLowerCase().split('-')[0];
    if (known.indexOf(code) >= 0) { lang = code; break; }
  }
  var root = document.documentElement;
  root.lang = lang;
  // the page itself is English: hide it for the moment until the texts are replaced
  if (lang !== 'en') {
    root.classList.add('wait');
    setTimeout(function () { root.classList.remove('wait'); }, 1500);
  }
})();
