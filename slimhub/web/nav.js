/* Slimhub: пространственная навигация стрелками (клавиатура, пульт).
 *
 * Одно правило: стрелка переносит фокус на ближайший по экрану элемент в этом направлении.
 *   · внутри группы: ←/→ — ближайший в той же строке; ↑/↓ — ближайшая строка сверху/снизу и в ней самый близкий по x
 *     (с cfg.leftFirst — самый левый: так ходят окна и настройки);
 *   · из группы выходят только по явной таблице exits (например, ярлыки ↑ → верхние кнопки);
 *   · выход запоминается: обратная стрелка сразу после перехода возвращает на тот же элемент, откуда ушли
 *     (→ затем ← = на месте). Память — только о последнем переходе стрелкой: любой другой перенос фокуса
 *     (мышь, Tab, возврат фокуса после окна) её стирает, иначе стрелка уводила бы на давно покинутый элемент.
 * Элементы кладут в группы функцией cfg.group(el); таблица exits: { группа: { направление: группа-назначения } }.
 * cfg.enter(группа, откуда, направление) — необязательно: какой элемент группы взять при входе (иначе ближайший).
 * cfg.refine(цель, откуда, направление) — необязательно: подменить найденную цель (например, активная кнопка строки).
 */
(function () {
  const OPP = { left: 'right', right: 'left', up: 'down', down: 'up' };
  const KEYS = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down' };
  // Последний переход стрелкой: { el, dir, from } — с el стрелка dir ведёт обратно на from.
  let last = null;
  // Фокус ушёл не туда, куда его перенесла стрелка (клик мышью, Tab, программный возврат), — память недействительна.
  document.addEventListener('focusin', e => { if (last && e.target !== last.el) last = null; }, true);

  // Положение элемента на экране без учёта прокрутки панелей: прокрученное окно ведёт себя как непрокрученное,
  // иначе элементы, ушедшие за край панели, становятся недостижимыми стрелками.
  function box(el) {
    const r = el.getBoundingClientRect();
    let sx = 0, sy = 0;
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) { sx += p.scrollLeft; sy += p.scrollTop; }
    const l = r.left + sx, t = r.top + sy, rr = r.right + sx, b = r.bottom + sy;
    return { l, r: rr, t, b, cx: (l + rr) / 2, cy: (t + b) / 2 };
  }

  // Ближайший кандидат из cands в направлении dir.
  // ←/→: только в той же строке (пересечение по вертикали), ближайший по горизонтали.
  // ↑/↓: сначала ближайшая строка (элементы, чьи центры лежат почти на одной высоте), в ней — ближайший по горизонтали.
  // Так строка с одинокой кнопкой справа (переключатель) не перепрыгивается ради более далёкой строки, совпавшей по x.
  // leftFirst — в найденной строке взять самый левый элемент, а не ближайший по x (окна и настройки).
  function best(from, cands, dir, leftFirst) {
    const a = box(from);
    if (dir === 'left' || dir === 'right') {
      let res = null, bestV = Infinity;
      for (const el of cands) {
        if (el === from) continue;
        const b = box(el);
        const along = dir === 'right' ? b.cx - a.cx : a.cx - b.cx;
        if (along <= 1 || !(b.t < a.b && b.b > a.t)) continue;
        const v = along + Math.abs(b.cy - a.cy);
        if (v < bestV) { bestV = v; res = el; }
      }
      return res;
    }
    const rows = [];
    let minAlong = Infinity;
    for (const el of cands) {
      if (el === from) continue;
      const b = box(el);
      const along = dir === 'down' ? b.cy - a.cy : a.cy - b.cy;
      // «ниже» — не в той же строке: подъём выделенного ярлыка и разница высот кнопок строкой не считаются
      if (along <= 0.25 * ((a.b - a.t) + (b.b - b.t))) continue;
      rows.push({ el, b, along });
      if (along < minAlong) minAlong = along;
    }
    let res = null, bestV = Infinity;
    for (const c of rows) {
      if (c.along > minAlong + 0.6 * Math.max(a.b - a.t, c.b.b - c.b.t)) continue;
      const v = (leftFirst ? c.b.l : Math.abs(c.b.cx - a.cx)) + c.along * 0.01;
      if (v < bestV) { bestV = v; res = c.el; }
    }
    return res;
  }

  function nearest(from, cands) {
    const a = box(from);
    let res = null, bestV = Infinity;
    for (const el of cands) {
      const b = box(el), v = Math.hypot(b.cx - a.cx, b.cy - a.cy);
      if (v < bestV) { bestV = v; res = el; }
    }
    return res;
  }

  // Куда пойдёт фокус от from при стрелке dir. null — никуда (край).
  // cfg.leftFirst: ↑/↓ всегда на левый край строки, без возврата на прежний элемент — путь вниз и вверх одинаков.
  function move(from, cands, dir, cfg) {
    const g = cfg.group(from);
    const leftFirst = !!cfg.leftFirst && (dir === 'up' || dir === 'down');
    // Обратная стрелка сразу после перехода возвращает туда, откуда пришли (сетка с неполным рядом, выходы из групп).
    const mem = !leftFirst && last && last.el === from ? last : null;
    let t = null;
    if (mem && mem.dir === dir && mem.from.isConnected && cands.includes(mem.from) && best(from, [mem.from], dir)) {
      t = mem.from;
    } else {
      const same = cands.filter(el => el !== from && cfg.group(el) === g);
      t = best(from, same, dir, leftFirst);
      if (!t) {
        const to = cfg.exits && cfg.exits[g] && cfg.exits[g][dir];
        if (!to) return null;
        const pool = cands.filter(el => cfg.group(el) === to);
        if (!pool.length) return null;
        t = (cfg.enter && cfg.enter(to, from, dir)) || nearest(from, pool);
      }
      if (t && cfg.refine) t = cfg.refine(t, from, dir) || t;
    }
    if (t) last = { el: t, dir: OPP[dir], from };
    return t;
  }

  window.SlimNav = { move, KEYS };
})();
