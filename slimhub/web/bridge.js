/* Мост между интерфейсом и Python.
 *
 * В лаунчере (WebKitGTK) Python регистрирует обработчик webkit.messageHandlers.slimhub
 * и перед загрузкой страницы кладёт стартовые данные в window.SLIMHUB_BOOT.
 *   JS → Python:  Slimhub.call(cmd, args)  → Promise с ответом
 *   Python → JS:  window.slimhub.reply(id, result)  и  window.slimhub.push(type, data)
 *
 * Если страница открыта в обычном браузере (index.html напрямую), включается демо-режим:
 * данные условные, настройки хранятся в localStorage. Так удобно править интерфейс на ПК.
 */
(function () {
  const handler = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.slimhub;
  const native = !!handler;
  const T = (window.SlimhubI18n && window.SlimhubI18n.T) || (x => x);   // демо-тексты по-русски, T() — на язык интерфейса
  const listeners = {};
  const pending = new Map();
  let seq = 0;

  function emit(type, data) { (listeners[type] || []).forEach(fn => { try { fn(data); } catch (e) { console.error(e); } }); }

  // Вызывается из Python
  window.slimhub = {
    reply(id, result) { const p = pending.get(id); if (p) { pending.delete(id); p(result); } },
    push(type, data) { emit(type, data); }
  };

  // ---------- Демо-режим ----------
  const demo = (() => {
    if (native) return null;
    const st = { cpu: 18, ram: 3.1, vpn: true, loc: 'FRANKFURT', fault: 'none' };
    // Демо-список в формате службы (adguardvpn-cli list-locations): английские названия, пинг в мс.
    const demoLocs = [['DE', 'Germany', 'Frankfurt', 24], ['NL', 'Netherlands', 'Amsterdam', 31], ['CH', 'Switzerland', 'Zurich', 38],
      ['FR', 'France', 'Paris', 42], ['PL', 'Poland', 'Warsaw', 47], ['SE', 'Sweden', 'Stockholm', 55], ['GB', 'United Kingdom', 'London', 58],
      ['US', 'United States', 'New York', 104]].map(r => ({ iso: r[0], country: r[1], city: r[2], ping: r[3], connect: r[2] }));
    const storeKey = 'slimhub.settings';
    function stats() {
      st.cpu = Math.max(4, Math.min(92, Math.round(st.cpu + (Math.random() - 0.5) * 14)));
      st.ram = Math.max(2.4, Math.min(5.5, +(st.ram + (Math.random() - 0.5) * 0.12).toFixed(2)));
      const f = st.fault, lan = f !== 'lan', inet = f !== 'inet' && f !== 'lan';
      return {
        cpu: st.cpu, cpuTemp: Math.round(38 + st.cpu * 0.32),
        ram: { used: st.ram * 2 ** 30, total: 16 * 2 ** 30 },
        sys: { used: 21 * 2 ** 30, total: 128 * 2 ** 30 },
        storage: { kind: 'zfs', name: 'tank', used: 884 * 2 ** 30, total: 931 * 2 ** 30, ok: f !== 'raid', devices: f === 'raid' ? 1 : 2, devicesTotal: 2 },
        lan: { up: lan, wireless: false, speed: 1000 },
        inet,
        vpn: f === 'vpnlogin'
          ? { state: 'not_logged_in', installed: true, logged_in: false, connected: false, location: null, error: null }
          : { state: st.vpn ? 'connected' : 'disconnected', installed: true, logged_in: true, connected: st.vpn, location: st.vpn ? st.loc : null, error: null }
      };
    }
    const containers = [
      ['jellyfin', 'Jellyfin', 'up', '3 дн'], ['immich-server', 'Immich', 'up', '3 дн'],
      ['immich-machine-learning', 'Immich', 'restart', ''], ['immich-postgres', 'Immich', 'up', '3 дн'],
      ['immich-redis', 'Immich', 'up', '3 дн'], ['runtipi', 'Runtipi', 'up', '5 дн'],
      ['runtipi-reverse-proxy', 'Runtipi', 'up', '5 дн'], ['runtipi-db', 'Runtipi', 'up', '5 дн']
    ].map(r => ({ name: r[0], app: r[1], state: r[2], get uptime() { return T(r[3]); } }));
    function weather(s) {
      return { ok: true, temp: s && s.units === 'F' ? 39 : 4, code: 3, text: T('облачно'), icon: 'cloud', city: (s && s.city) || 'Берлин' };
    }
    // Приложения Runtipi (в лаунчере — из меток контейнеров runtipi.managed / runtipi.appurn): ярлыки появляются сами.
    // Установлен только Jellyfin: он займёт место примера «Кино», примеры «Фото» и «Музыка» останутся.
    const runtipi = [
      { urn: 'jellyfin:migrated', id: 'jellyfin', name: 'Jellyfin', sub: 'A media server for your home collection', url: 'http://localhost:8091', running: true, categories: ['media'] }
    ];
    setTimeout(() => { emit('stats', stats()); emit('containers', { ok: true, list: containers, runtipi }); }, 50);
    setInterval(() => emit('stats', stats()), 3000);
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(storeKey) || 'null'); } catch (e) { saved = null; }
    const handlers = {
      saveSettings: a => { try { localStorage.setItem(storeKey, JSON.stringify(a)); } catch (e) { /* без хранилища */ } return { ok: true }; },
      open: a => ({ ok: true }),
      listApps: () => ({ ok: true, apps: [
        { name: 'mpv', get sub() { return T('Видеоплеер'); }, icon: 'film', target: 'mpv --player-operation-mode=pseudo-gui' },
        { get name() { return T('Терминал'); }, sub: 'foot', icon: 'term', target: 'foot' },
        { get name() { return T('Звук'); }, sub: 'pavucontrol', icon: 'apps', target: 'pavucontrol' },
        { name: 'Bluetooth', sub: 'blueman', icon: 'apps', target: 'blueman-manager' }
      ] }),
      power: a => ({ ok: true, demo: true }),
      closeApps: () => ({ ok: true, closed: 0, left: 0 }),
      stopBackground: () => ({ ok: true }),
      resumeBackground: () => ({ ok: true }),
      vpn: a => {
        if (st.fault === 'vpnlogin') return { ok: false, error: T('вход в AdGuard VPN не выполнен') };
        st.vpn = !!a.on; if (a.on && a.location) st.loc = String(a.location).toUpperCase();
        setTimeout(() => emit('stats', stats()), 300); return { ok: true };
      },
      vpnLocations: () => new Promise(res => setTimeout(() => res(st.fault === 'vpnlogin'
        ? { ok: false, error: T('вход в AdGuard VPN не выполнен'), locations: [] }
        : { ok: true, locations: demoLocs, premium_hidden: 41 }), 600)),
      weather: a => { setTimeout(() => emit('weather', weather(a)), 200); return { ok: true }; },
      setIdle: () => ({ ok: true })
    };
    return {
      saved, handlers, weather,
      setFault(f) { st.fault = f; emit('stats', stats()); }
    };
  })();

  const boot = window.SLIMHUB_BOOT || {
    native: false,
    version: 'demo',
    settings: demo.saved,
    wallpapers: [],
    sysinfo: { host: 'mediacenter', os: 'Ubuntu Server 24.04 LTS', ip: '192.168.1.20', storage: 'ZFS mirror, 2 × 1 ТБ' },
    config: { browserWorkspace: 2 },
    vpnHelp: { serviceUser: 'slimhub-vpn', login: 'sudo slimhub-vpn-cli login', status: 'sudo slimhub-vpn-cli status', sshUser: 'tv', host: 'mediacenter' }
  };

  window.Slimhub = {
    native, boot,
    demo: demo,
    on(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    call(cmd, args) {
      if (!native) {
        const h = demo.handlers[cmd];
        return Promise.resolve(h ? h(args || {}) : { ok: false, error: T('нет команды {cmd}', { cmd }) });
      }
      const id = ++seq;
      return new Promise(resolve => {
        pending.set(id, resolve);
        handler.postMessage({ id, cmd, args: args || {} });
        setTimeout(() => { if (pending.has(id)) { pending.delete(id); resolve({ ok: false, error: T('нет ответа от службы') }); } }, 30000);
      });
    }
  };
})();
