/* Slimhub: пространственная навигация стрелками (клавиатура, пульт).
 *
 * Одно правило: стрелка переносит фокус на ближайший по экрану элемент в этом направлении.
 *   · внутри группы — ближайший с пересечением по перпендикулярной оси (←/→: та же строка, ↑/↓: тот же столбец);
 *     для ↑/↓ без пересечения — ближайший сверху/снизу (неполный последний ряд сетки);
 *   · из группы выходят только по явной таблице exits (например, ярлыки ↑ → верхние кнопки);
 *   · выход запоминается: обратная стрелка возвращает на тот же элемент, откуда ушли (→ затем ← = на месте).
 * Элементы кладут в группы функцией cfg.group(el); таблица exits: { группа: { направление: группа-назначения } }.
 * cfg.enter(группа, откуда, направление) — необязательно: какой элемент группы взять при входе (иначе ближайший).
 */
(function () {
  const OPP = { left: 'right', right: 'left', up: 'down', down: 'up' };
  const KEYS = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down' };
  const back = new WeakMap();   // элемент → { dir, from }: куда вернуться, если пойти в сторону dir

  function box(el) {
    const r = el.getBoundingClientRect();
    return { l: r.left, r: r.right, t: r.top, b: r.bottom, cx: (r.left + r.right) / 2, cy: (r.top + r.bottom) / 2 };
  }

  // Ближайший кандидат из cands в направлении dir. strict — только с пересечением по перпендикулярной оси.
  function best(from, cands, dir, strict) {
    const a = box(from), horiz = dir === 'left' || dir === 'right';
    let res = null, bestV = Infinity;
    for (const el of cands) {
      if (el === from) continue;
      const b = box(el);
      const along = horiz ? (dir === 'right' ? b.cx - a.cx : a.cx - b.cx) : (dir === 'down' ? b.cy - a.cy : a.cy - b.cy);
      if (along <= 1) continue;
      const overlap = horiz ? (b.t < a.b && b.b > a.t) : (b.l < a.r && b.r > a.l);
      if (strict && !overlap) continue;
      const perp = horiz ? Math.abs(b.cy - a.cy) : Math.abs(b.cx - a.cx);
      const v = along + perp * (overlap ? 1 : 3);
      if (v < bestV) { bestV = v; res = el; }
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
  function move(from, cands, dir, cfg) {
    const g = cfg.group(from);
    // Обратная стрелка сразу после перехода возвращает туда, откуда пришли (сетка с неполным рядом, выходы из групп).
    const mem = back.get(from);
    let t = null;
    if (mem && mem.dir === dir && mem.from.isConnected && cands.includes(mem.from) && best(from, [mem.from], dir, false)) {
      t = mem.from;
    } else {
      const same = cands.filter(el => el !== from && cfg.group(el) === g);
      t = best(from, same, dir, true);
      if (!t && (dir === 'up' || dir === 'down')) t = best(from, same, dir, false);
      if (!t) {
        const to = cfg.exits && cfg.exits[g] && cfg.exits[g][dir];
        if (!to) return null;
        const pool = cands.filter(el => cfg.group(el) === to);
        if (!pool.length) return null;
        t = (cfg.enter && cfg.enter(to, from, dir)) || nearest(from, pool);
      }
    }
    if (t) back.set(t, { dir: OPP[dir], from });
    return t;
  }

  window.SlimNav = { move, KEYS };
})();
