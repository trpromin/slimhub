// slimhub website: languages, the remote that really works, swipes, devices. No dependencies.
(function () {
  'use strict';
  const T = window.TEXTS;
  const $ = (id) => document.getElementById(id);
  const root = document.documentElement;
  const scene = $('features'), stage = $('stage'), card = $('card'), shot = $('shot');
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)');

  const LOOKS = ['red', 'blue', 'teal'];
  // tiles in the order of the texts: picture of the screen and icon of the launcher itself
  const TILES = [
    ['cinema', 'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4'],
    ['photos', 'M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM11 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0zM21 16l-5-5-8 8'],
    ['music', 'M9 18V5l11-2v13M9 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM20 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z'],
    ['tv', 'M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM8 21h8M12 17v4'],
    ['slimtube', 'M6.5 5h11a4 4 0 0 1 4 4v6a4 4 0 0 1-4 4h-11a4 4 0 0 1-4-4V9a4 4 0 0 1 4-4zM10 9.2v5.6l4.8-2.8z'],
    ['weather', 'M8 3v1.5M3.5 8H2M4.3 4.3l1 1M12.5 5.5a4 4 0 0 0-6.9 3.2M9 20h9a3.5 3.5 0 0 0 .4-7 5 5 0 0 0-9.6 1.2A3 3 0 0 0 9 20z'],
    ['raid', 'M4.5 4h15A1.5 1.5 0 0 1 21 5.500v4a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 9.500v-4A1.5 1.5 0 0 1 4.500 4zM4.500 13h15a1.5 1.5 0 0 1 1.5 1.5v4a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.500v-4A1.5 1.5 0 0 1 4.500 13zM7 7.500h.01M7 16.500h.01'],
    ['backup', 'M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6zM9 12l2 2 4-4'],
    ['shares', 'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'],
    ['files', 'M12 4v11M7 10l5 5 5-5M4 17v2a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-2'],
    ['status', 'M4 20V4M4 20h16M8 16l4-5 3 3 5-6'],
    ['shortcuts', 'M5 4h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM15 4h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1h-4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM5 14h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1zM15 14h4a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1h-4a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1z'],
    ['vpn', 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0zM3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9s1.3-6.4 3.8-9z']
  ];
  // outline and the part that lights up when the device is on
  const DEVICES = [
    ['M12 8h96a5 5 0 0 1 5 5v50a5 5 0 0 1-5 5H12a5 5 0 0 1-5-5V13a5 5 0 0 1 5-5zM36 78h48', 'M17 17h86v42H17z'],
    ['M12 24h96a5 5 0 0 1 5 5v32a5 5 0 0 1-5 5H12a5 5 0 0 1-5-5V29a5 5 0 0 1 5-5zM98 45a10 10 0 1 1-20 0 10 10 0 0 1 20 0zM88 35v6M20 66v6M100 66v6M22 55h.01M32 55h.01M42 55h.01', 'M21 35h42v9H21z'],
    ['M25 6h70a5 5 0 0 1 5 5v42a5 5 0 0 1-5 5H25a5 5 0 0 1-5-5V11a5 5 0 0 1 5-5zM60 58v18M44 77h32', 'M30 15h60v33H30z'],
    ['M15 10h90a6 6 0 0 1 6 6v24a6 6 0 0 1-6 6H15a6 6 0 0 1-6-6V16a6 6 0 0 1 6-6zM22 36h76M96 21h.01', 'M34 56c-6 7 6 11 0 19 6-8-6-12 0-19zM60 56c-6 7 6 11 0 19 6-8-6-12 0-19zM86 56c-6 7 6 11 0 19 6-8-6-12 0-19z']
  ];
  const SPECS = [
    'M8 5h8a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V8a3 3 0 0 1 3-3zM9.5 9.5h5v5h-5zM9 5V2.5M15 5V2.5M9 21.5V19M15 21.5V19M5 9H2.5M5 15H2.5M21.5 9H19M21.5 15H19',
    'M3 7h18a1 1 0 0 1 1 1v8H2V8a1 1 0 0 1 1-1zM6 10v3M10 10v3M14 10v3M18 10v3M4 16v2.5M8 16v2.5M12 16v2.5M16 16v2.5M20 16v2.5',
    'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM8 7h8v5H8zM8 17h.01M12 17h4'
  ];
  const BARS = [20, 34, 26, 48, 38, 60, 44, 72, 54, 84, 62, 92, 70, 80, 96, 74, 96, 80, 70, 92, 62, 84, 54, 72, 44, 60, 38, 48, 26, 34, 20];

  let lang = T[root.lang] ? root.lang : 'en';
  let look = 0, at = 0, open = false, next = 0, said = -1, typing = 0;
  const power = [true, true, true, true];   // TV, receiver, monitor, infrared

  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; };
  const picture = (k) => (TILES[k][0] === 'weather' ? 'img/weather.webp' : `img/${TILES[k][0]}-${LOOKS[look]}.webp`);
  const text = () => '<h3></h3><div class="tag"></div><p></p>';
  const fill = (box, t) => { box.children[0].textContent = t.h; box.children[1].textContent = t.tag; box.children[2].textContent = t.p; };

  /* ---- parts built once ---- */
  const tiles = TILES.map(([, d], k) => {
    const b = el('button', 'tile', `<svg class="ico" viewBox="0 0 24 24" width="40" height="40" stroke-width="1.7" aria-hidden="true"><path d="${d}"/></svg><b></b><small></small>`);
    b.type = 'button';
    b.addEventListener('click', () => { const d = offset(k); if (d) move(d); else ok(); });
    return $('tiles').appendChild(b);
  });
  const dots = TILES.map(() => $('dots').appendChild(el('i')));
  const current = $('card-text').firstElementChild;
  const sizers = TILES.map(() => { const d = el('div', '', text()); d.setAttribute('aria-hidden', 'true'); return $('card-text').appendChild(d); });
  const devices = DEVICES.map(([d, lit], k) => {
    const b = el('button', 'dev', `<svg viewBox="0 0 120 84" width="150" height="105" fill="none" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path class="lit" d="${lit}"/><path d="${d}"/></svg><b></b><span></span>`);
    b.type = 'button';
    b.addEventListener('click', () => { power[k] = !power[k]; draw(); });
    return $('devices').appendChild(b);
  });
  const specs = SPECS.map((d) => $('specs').appendChild(el('div', 'spec', `<svg class="ico tint" viewBox="0 0 24 24" width="40" height="40" stroke-width="1.6" aria-hidden="true"><path d="${d}"/></svg><b></b><span></span>`)));
  BARS.forEach((h, k) => { const i = $('bars').appendChild(el('i')); i.style.height = h + 'px'; i.style.animationDelay = -((k * 37) % 30) / 10 + 's'; });

  /* ---- drawing ---- */
  function offset(k) { const n = TILES.length; const d = (k - at + n) % n; return d > n / 2 ? d - n : d; }

  function draw() {
    const on = power[0];
    root.dataset.look = LOOKS[look];
    scene.classList.toggle('off', !on);
    scene.classList.toggle('open', open);
    tiles.forEach((b, k) => {
      const d = offset(k), far = Math.abs(d);
      b.classList.toggle('now', d === 0);
      b.tabIndex = d === 0 ? 0 : -1;
      b.setAttribute('aria-hidden', String(far > 2));
      b.style.transform = `translate(calc(-50% + ${d} * var(--s) + ${Math.sign(d) * 24}px), -50%) scale(${d === 0 ? 1.28 : 0.94})`;
      b.style.opacity = far > 2 ? 0 : far === 2 ? 0.6 : 1;
      b.style.zIndex = 10 - far;
      b.style.pointerEvents = far > 2 ? 'none' : '';
      dots[k].className = d === 0 ? 'now' : '';
    });
    const t = T[lang].tiles[at];
    fill(current, t);
    if (open && on) { shot.src = picture(at); shot.alt = t.h; }
    devices.forEach((b, k) => b.setAttribute('aria-pressed', String(power[k])));
    if (said < 0) {
      $('say').textContent = on ? T[lang].idle : '';
      $('answer').textContent = on ? T[lang].idleSub : '';
    }
    $('say').parentNode.classList.toggle('said', said >= 0);
  }

  function play(name) {
    card.classList.remove('pop', 'from-left', 'from-right');
    void card.offsetWidth;   // restart the animation
    card.classList.add(name);
  }

  function setLang(code) {
    lang = code;
    const t = T[lang];
    root.lang = lang;
    document.title = t.title;
    document.querySelector('meta[name=description]').content = t.description;
    document.querySelectorAll('[data-t]').forEach((e) => { e.textContent = t[e.dataset.t]; });
    document.querySelectorAll('[data-label]').forEach((e) => e.setAttribute('aria-label', t[e.dataset.label]));
    document.querySelectorAll('[data-alt]').forEach((e) => { e.alt = t[e.dataset.alt]; });
    document.querySelectorAll('[data-lang]').forEach((e) => e.setAttribute('aria-pressed', String(e.dataset.lang === lang)));
    ['up', 'right', 'down', 'left'].forEach((d, k) => document.querySelector(`[data-do=${d}]`).setAttribute('aria-label', t.dirs[k]));
    $('to-top').title = t.toTop;
    tiles.forEach((b, k) => { b.children[1].textContent = t.tiles[k].h; b.children[2].textContent = t.tiles[k].tag; fill(sizers[k], t.tiles[k]); });
    devices.forEach((b, k) => { b.children[1].textContent = t.devices[k][0]; b.children[2].textContent = t.devices[k][1]; });
    specs.forEach((b, k) => { b.children[1].textContent = t.specs[k][0]; b.children[2].textContent = t.specs[k][1]; });
    quiet();
    draw();
    root.classList.remove('wait');
  }

  /* ---- the remote ---- */
  function quiet() { clearInterval(typing); said = -1; }
  // the first press of any button only wakes the sleeping TV
  function awake() {
    if (power[0]) return true;
    power[0] = true; quiet(); draw();
    return false;
  }
  function move(d) {
    if (!awake()) return;
    quiet();
    const held = tiles.includes(document.activeElement);
    at = (at + d + TILES.length) % TILES.length;
    draw();
    if (open) play(d > 0 ? 'from-right' : 'from-left');
    else if (held) tiles[at].focus({ preventScroll: true });
  }
  function theme(d) {
    if (!awake()) return;
    look = (look + d + LOOKS.length) % LOOKS.length;
    prepare(); draw();
  }
  function ok() {
    if (!awake()) return;
    quiet();
    const held = tiles.includes(document.activeElement);
    open = !open;
    if (open && held) scene.focus({ preventScroll: true });   // the tile disappears, the arrow keys must go on working
    draw();
    if (open) play('pop');
  }
  function back() { if (!awake()) return; quiet(); open = false; draw(); }
  function speak() {
    if (!awake()) return;
    quiet();
    const n = next;
    const [phrase, answer, to] = T[lang].say[n];
    next = (n + 1) % T[lang].say.length;
    said = n; open = false;
    $('say').textContent = ''; $('answer').textContent = '';
    draw();
    const done = () => {
      clearInterval(typing);
      $('say').textContent = phrase; $('answer').textContent = answer;
      if (to >= 0) at = to;
      if (to === -2) power.fill(false);
      draw();
    };
    if (calm.matches) { done(); return; }
    let k = 0;
    typing = setInterval(() => {
      k += 1;
      if (k > phrase.length + 6) done(); else $('say').textContent = phrase.slice(0, k);
    }, 45);
  }
  const ACTIONS = {
    up: () => theme(1), down: () => theme(-1), left: () => move(-1), right: () => move(1), ok, back, mic: speak,
    power: () => { quiet(); power[0] = !power[0]; draw(); }
  };
  document.querySelectorAll('[data-do]').forEach((b) => b.addEventListener('click', ACTIONS[b.dataset.do]));
  scene.addEventListener('keydown', (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const name = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right', Escape: 'back' }[e.key];
    if (name) { e.preventDefault(); ACTIONS[name](); } else if (e.key === 'Enter' && e.target === scene) ok();
  });

  /* ---- swipes: the card follows the finger, a long enough pull turns to the next one ---- */
  let touch = null;
  stage.addEventListener('touchstart', (e) => { const p = e.touches[0]; touch = { x: p.clientX, y: p.clientY, side: null, dx: 0 }; }, { passive: true });
  stage.addEventListener('touchmove', (e) => {
    if (!touch || !power[0]) return;
    const dx = e.touches[0].clientX - touch.x, dy = e.touches[0].clientY - touch.y;
    if (touch.side === null && Math.max(Math.abs(dx), Math.abs(dy)) > 8) touch.side = Math.abs(dx) > Math.abs(dy);
    if (touch.side) { touch.dx = dx; stage.style.setProperty('--drag', Math.round(dx * 0.7) + 'px'); }
  }, { passive: true });
  const release = (turn) => () => {
    const g = touch; touch = null;
    stage.style.setProperty('--drag', '0px');
    if (turn && g && g.side && Math.abs(g.dx) > 45) move(g.dx < 0 ? 1 : -1);
  };
  stage.addEventListener('touchend', release(true));
  stage.addEventListener('touchcancel', release(false));

  /* ---- pictures are fetched only when the scene is near, the other themes only when chosen ---- */
  let near = false;
  const fetched = new Set();
  function prepare() {
    if (!near) return;
    document.querySelectorAll('[data-wall][data-src]').forEach((i) => { i.src = i.dataset.src; i.removeAttribute('data-src'); });
    TILES.forEach((x, k) => { const src = picture(k); if (!fetched.has(src)) { fetched.add(src); new Image().src = src; } });
  }
  new IntersectionObserver((list, self) => {
    if (list.some((e) => e.isIntersecting)) { near = true; self.disconnect(); prepare(); }
  }, { rootMargin: '200px' }).observe(scene);
  // the "up" button appears below the scene, so that it never covers the remote
  new IntersectionObserver((list) => {
    const e = list[list.length - 1];
    $('to-top').hidden = e.isIntersecting || e.boundingClientRect.bottom > 0;
  }).observe(scene);
  $('to-top').addEventListener('click', () => window.scrollTo({ top: 0, behavior: calm.matches ? 'auto' : 'smooth' }));

  $('shut').addEventListener('click', back);

  /* ---- menu, languages, copy ---- */
  const menu = $('menu'), burger = $('burger');
  const show = (on) => { menu.classList.toggle('shown', on); burger.setAttribute('aria-expanded', String(on)); };
  burger.addEventListener('click', () => show(!menu.classList.contains('shown')));
  menu.addEventListener('click', (e) => { if (e.target.closest('a')) show(false); });
  document.addEventListener('click', (e) => { if (!e.target.closest('.head')) show(false); });
  document.querySelector('.head').addEventListener('keydown', (e) => { if (e.key === 'Escape' && menu.classList.contains('shown')) { show(false); burger.focus(); } });
  document.querySelectorAll('[data-lang]').forEach((b) => b.addEventListener('click', () => {
    try { localStorage.setItem('slimhub-lang', b.dataset.lang); } catch (e) { /* storage is blocked */ }
    setLang(b.dataset.lang);
    show(false);
  }));
  $('copy').addEventListener('click', async () => {
    let name = 'copied';
    try { await navigator.clipboard.writeText($('commands').textContent); } catch (e) { name = 'failed'; }
    $('copy').textContent = T[lang][name];
  });

  setLang(lang);
})();
