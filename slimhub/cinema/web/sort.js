/* Сортировка и фильтр списка медиатеки (без интерфейса; тесты — tests/test_cinema_sort.py).
 * prefs: {by: name|year|added|rating, desc, unplayed, genre}. Порядок «по названию» — тот, в котором список
 * прислал источник. Элементы без года, даты или рейтинга всегда в конце, при равенстве — по названию.
 */
(function (root) {
  'use strict';
  const KEYS = ['name', 'year', 'added', 'rating'];
  const DEFAULTS = { by: 'name', desc: false, unplayed: false, genre: '' };
  const has = v => v !== null && v !== undefined && v !== '';
  const genresOf = it => it.genresAll || it.genres || [];

  // По чему можно сортировать: поле должно быть хотя бы у одного элемента
  const keys = items => KEYS.filter(k => k === 'name' || items.some(it => has(it[k])));
  const genres = items => [...new Set(items.flatMap(genresOf))].sort((a, b) => a.localeCompare(b));
  // Направление, с которого начинает новая сортировка: названия — с А, остальное — с новых и высоких
  const descFor = by => by !== 'name';

  function arrange(items, prefs) {
    const p = Object.assign({}, DEFAULTS, prefs);
    let out = items.filter(it => !(p.unplayed && it.played) && (!p.genre || genresOf(it).includes(p.genre)));
    if (p.by === 'name' || !KEYS.includes(p.by)) return p.desc ? out.reverse() : out;
    const known = out.filter(it => has(it[p.by])), rest = out.filter(it => !has(it[p.by]));
    const k = p.desc ? -1 : 1;
    known.sort((a, b) => (a[p.by] < b[p.by] ? -k : a[p.by] > b[p.by] ? k : 0));
    return known.concat(rest);
  }

  root.CinemaSort = { KEYS, DEFAULTS, keys, genres, descFor, arrange };
})(typeof window !== 'undefined' ? window : globalThis);
