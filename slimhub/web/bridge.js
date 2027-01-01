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
    const st = { vol: 40, muted: false, cpu: 18, ram: 3.1, vpn: false, logged: false, loc: 'FRANKFURT', fault: 'none' };   // VPN: вход ещё не выполнен, как в артефакте
    // Демо-список в формате службы (adguardvpn-cli list-locations): английские названия, пинг в мс.
    const demoLocs = [['DE', 'Germany', 'Frankfurt', 24], ['NL', 'Netherlands', 'Amsterdam', 31], ['CH', 'Switzerland', 'Zurich', 38],
      ['FR', 'France', 'Paris', 42], ['PL', 'Poland', 'Warsaw', 47], ['SE', 'Sweden', 'Stockholm', 55], ['GB', 'United Kingdom', 'London', 58],
      ['US', 'United States', 'New York', 104]].map(r => ({ iso: r[0], country: r[1], city: r[2], ping: r[3], connect: r[2] }));
    // Мастер RAID в демо: условные диски, массив создаётся «по шагам». При неисправности «RAID деградирован» — массив md0 на одном диске,
    // неисправный sdb (SMART) и новый sdc для замены.
    const GB9 = 1e9, raid = { extras: [], jf: null, arrays: [], job: null, added: false };
    const dDisk = (name, port, model, serial, size, extra) => Object.assign({ name, path: '/dev/' + name, size, model, serial, tran: 'sata', port, rotational: true,
      partitions: [], eligible: true, reason: null, reason_text: '', has_data: [], smart: [], smart_text: '' }, extra || {});
    const mem = n => ({ name: n, disk: n, whole_disk: true, state: 'in_sync', in_sync: true, faulty: false, spare: false });
    // «RAID заполнен» без созданного массива показывает условный RAID1, чтобы было что заполнять
    const arraysNow = () => (st.fault === 'raidfull' && !raid.arrays.length ? [{ name: 'md0', level: 'raid1', size: 1000 * GB9, raid_disks: 2, active: 2, degraded: false,
      recovering: false, progress: null, eta: null, mount: '/opt/runtipi/media', members: [mem('sdb'), mem('sdc')] }] : raid.arrays);
    const raidDisks = () => {
      // Диск выпал из массива, заменить пока нечем: виден только оставшийся
      if (st.fault === 'raidnodisk' || st.fault === 'raidstop') return [dDisk('sda', 1, 'TOSHIBA MQ01ABD1', 'Z89JCI6VT7JE', 1000 * GB9, { eligible: false, reason: 'md_member', reason_text: T('уже входит в массив RAID') })];
      if (st.fault === 'raidpick') {
        return [dDisk('sda', 1, 'TOSHIBA MQ01ABD1', 'Z89JCI6VT7JE', 1000 * GB9, { eligible: false, reason: 'md_member', reason_text: T('уже входит в массив RAID') }),
          dDisk('sdb', 2, 'Verbatim Vi550', 'DEMO-NEW', 1000 * GB9), dDisk('sdc', 3, 'WDC WD10SPZX', 'WX21A5R4K7QN', 1000 * GB9, { has_data: ['ntfs'] })];
      }
      if (st.fault === 'raid') {
        return [dDisk('sda', 1, 'TOSHIBA MQ01ABD1', 'Z89JCI6VT7JE', 1000 * GB9, { eligible: false, reason: 'md_member', reason_text: T('уже входит в массив RAID') }),
          dDisk('sdb', 2, 'TOSHIBA MQ01ABD1', '787GCPXKT7JE', 1000 * GB9, { smart: ['reallocated', 'pending'], smart_text: T('переназначенные сектора') + ', ' + T('нестабильные сектора') }),
          dDisk('sdc', 3, 'WDC WD10SPZX', 'WX21A5R4K7QN', 1000 * GB9, raid.added ? { eligible: false, reason: 'md_member', reason_text: T('уже входит в массив RAID') } : {})];
      }
      const members = arraysNow().flatMap(a => a.members.map(m => m.disk));
      return [dDisk('sda', 1, 'Samsung SSD 870', 'S5Y1NX0T', 256 * GB9, { eligible: false, reason: 'mounted', reason_text: T('используется системой') }),
        dDisk('sdb', 2, 'TOSHIBA MQ01ABD1', 'DEMO-SDB', 1000 * GB9), dDisk('sdc', 3, 'WDC WD10SPZX', 'DEMO-SDC', 1000 * GB9),
        dDisk('sdd', 4, 'WDC WD20EZRZ', 'DEMO-SDD', 2000 * GB9, { has_data: ['ntfs'] })]
        .map(d => (members.includes(d.name) ? Object.assign(d, { eligible: false, reason: 'md_member', reason_text: T('уже входит в массив RAID') }) : d));
    };
    const raidInfo = () => {
      const disks = raidDisks(), faulty = ['raid', 'raidnodisk', 'raidpick'].includes(st.fault), added = raid.added && st.fault === 'raid';
      const stopped = st.fault === 'raidstop';
      const arrays = faulty || stopped ? [] : arraysNow().map(a => Object.assign({}, a));
      if (faulty) arrays.push({ name: 'md0', level: 'raid1', size: 1000 * GB9, raid_disks: 2, active: added ? 2 : 1, degraded: !added,
        recovering: added, progress: added ? 37 : null, eta: added ? 4800 : null, mount: '/opt/runtipi/media', members: [mem('sda')] });
      if (stopped) arrays.push({ name: 'md0', level: '', size: 1000 * GB9, raid_disks: 0, active: 0, degraded: false, stopped: true, offline: true, recovering: false, mount: null, members: [mem('sda')] });
      const free = disks.filter(d => d.eligible).map(d => d.name), taken = raid.arrays.length > 0;
      return { extras: raid.extras, media_taken: taken, next_extra: 'raid' + (raid.extras.length + 2), offline_mounts: [], jellyfin: raid.jf, ok: true, mdadm: true, installed: true, media_offline: stopped || st.fault === 'raidlost', fstab_stale: st.fault === 'raidlost', mount: '/opt/runtipi/media', disks, arrays, free,
        replace: st.fault === 'raidpick' ? ['sdb', 'sdc'].map(disk => ({ array: 'md0', disk })) : st.fault === 'raid' && !added ? [{ array: 'md0', disk: 'sdc' }] : [], job: raid.job };
    };
    const raidHint = () => { const i = raidInfo(); return { extras: raid.extras, arrays: i.arrays.length, stopped: st.fault === 'raidstop', offline: i.media_offline, degraded: i.arrays.some(a => a.degraded), replace: i.replace.length, free: i.free.length,
      rebuilding: (i.arrays.find(a => a.recovering) || {}).progress ?? null, busy: !!(raid.job && raid.job.state === 'running'), installed: true }; };
    const raidRun = (kind, ids, result) => {
      raid.job = { kind, state: 'running', steps: ids.map(id => ({ id, status: 'wait' })), result: null, error: null };
      ids.forEach((id, i) => setTimeout(() => {
        raid.job.steps.forEach((s, j) => { s.status = j < i ? 'ok' : j === i ? 'run' : 'wait'; });
        if (i === ids.length - 1) setTimeout(() => { raid.job.steps.forEach(s => { s.status = 'ok'; }); raid.job.state = 'done'; raid.job.result = result(); }, 1200);
      }, 600 + i * 1200));
    };
    // Резервные копии в демо: RAID и USB-диск, копия идёт «по шагам»; ничего не копируется
    const bk = { config: null, status: { dests: {} }, job: null, copy: false, clouds: [], keys: [], polls: 0, phone: null };
    const GBn = 1e9;
    const bkDests = () => [].concat(arraysNow().length || st.fault === 'raid' || st.fault === 'raidnodisk' ? [
      { id: 'fs-raid', kind: 'raid', name: 'md0', device: 'md0', fstype: 'ext4', size: 1000 * GBn, free: 614 * GBn, has_repo: bk.copy }] : [], [
      { id: 'fs-usb', kind: 'usb', name: 'Backup 2TB', device: 'sde1', fstype: 'ext4', size: 2000 * GBn, free: 1800 * GBn, has_repo: bk.copy }], bk.clouds.map(c => Object.assign({ has_repo: bk.copy }, c)));
    const bkSizes = { slim: 0.4 * GBn, 'app:migrated/immich': 9 * GBn, 'app:migrated/jellyfin': 8 * GBn, 'app:migrated/adguard': 0.2 * GBn, photo: 420 * GBn, film: 610 * GBn, music: 85 * GBn, rest: 19 * GBn };
    // Ход операции в демо. Время «виртуальное»: job.clock идёт в десятки раз быстрее настоящего, чтобы за минуту показать часы работы.
    // Скорость каждого этапа немного плавает, а у облачных этапов её режет заданное ограничение (Мбит/с, отдельно на отправку и на загрузку).
    const MBs = 125000;      // байт в секунду в одном Мбит/с
    bk.limit = { up: 0, down: 0 };
    const bkRun = (kind, fg, bgList, result) => {
      clearInterval(bk.timer);
      const mk = t => Object.assign({ status: 'wait', done: 0, speed: 0, cap: 0, text: '' }, t, { est: Math.round(t.unit === 's' ? t.total : t.total / Math.min(t.nat, t.net && bk.limit[t.net] ? bk.limit[t.net] * MBs : Infinity)) });
      const job = bk.job = { id: Date.now(), kind, state: 'running', clock: 0, steps: fg.map(mk), bg: bgList.map(mk), bgActive: bgList.length > 0, result: null, error: null };
      let noise = 1;
      bk.timer = setInterval(() => {
        const inBg = job.state !== 'running', list = inBg ? job.bg : job.steps, dt = 0.5 * (inBg ? 300 : 40);
        job.clock += dt;
        job.limit = { up: bk.limit.up, down: bk.limit.down };
        job.steps.concat(job.bg).forEach(t => { if (t.status === 'wait' && t.unit === 'B') t.est = Math.round(t.total / Math.min(t.nat, t.net && bk.limit[t.net] ? bk.limit[t.net] * MBs : Infinity)); });
        noise = Math.max(0.7, Math.min(1.25, noise + (Math.random() - 0.5) * 0.3));
        const cur = list.find(t => t.status !== 'ok');
        if (cur) {
          cur.status = 'run';
          const cap = cur.net && bk.limit[cur.net] ? bk.limit[cur.net] * MBs : 0;
          if (cur.unit === 's') cur.done += dt * (0.9 + 0.2 * Math.random());
          else { cur.speed = Math.min(cur.nat * noise, cap || Infinity); cur.cap = cap; cur.done += cur.speed * dt; }
          cur.text = cur.note ? cur.note(Math.min(1, cur.done / cur.total)) : '';
          if (cur.done >= cur.total) { cur.done = cur.total; cur.status = 'ok'; cur.speed = 0; }
        }
        if (!inBg && job.steps.every(t => t.status === 'ok')) { job.state = 'done'; job.result = result(); }
        if (job.state === 'done' && job.bg.every(t => t.status === 'ok')) { job.bgActive = false; clearInterval(bk.timer); }
      }, 500);
    };
    const nAppsOf = ids => ids.filter(k => k.startsWith('app:')).length;
    const appStep = (word, n) => f => T(word, { a: Math.min(n, Math.floor(f * n) + 1), b: n });
    const bgOf = (groups, net, nat) => groups.map(g => ({ id: g, unit: 'B', total: bkSizes[g], net, nat }));
    const bkWords = ['lake', 'orbit', 'maple', 'violin', 'copper', 'harbor'];
    // «Хранилища» в демо: облака общие с копиями (bk.clouds), USB-диск, медиатека подключается и сканируется за ~15 с
    const stor = { add: {}, added: null, list: [], libs: [], disks: [{ uuid: 'DEMO-0001', name: 'FILMS', fstype: 'exfat', size: 1000 * GBn, usb: true, device: 'sdc' }],
      cache: { place: 'system', gb: 15, set: false, used: 0, low: false, places: [{ id: 'system', free: 80 * GBn }, { id: 'media', free: 640 * GBn }] }, volume: false, job: null, scanAt: 0 };
    const storTree = { '': ['Видео', 'Фото', 'Документы'], 'Видео': ['Фильмы', 'Сериалы', 'Мультфильмы'], 'Видео/Фильмы': ['Классика', 'Новые'] };
    const storage = (action, d) => {
      if (action === 'conflicts' || action === 'resolve') return cfCall('storage', action, d);
      const all = () => bk.clouds.map(c => ({ id: c.id, kind: c.kind, name: c.name, cloud: true, free: c.free, state: 'ok', backup: !!(bk.config && bk.config.dests.some(x => x.id === c.id)) }))
        .concat(stor.list).map(s => Object.assign({}, s, { libs: stor.libs.filter(l => l.storage === s.id).map(l => l.id) }));
      const pubLib = l => { const s = all().find(x => x.id === l.storage) || {}; return Object.assign({}, l, { storageName: s.name, storageKind: s.kind, path: '/media/storage/' + l.id, state: 'ok' }); };
      if (['phone-start', 'phone-poll', 'phone-stop', 'fields', 'cloud-keys', 'cloud-start', 'cloud-poll', 'cloud-form'].includes(action)) return backup(action, d);
      if (action === 'scan') return { ok: true, storages: all(), libs: stor.libs.map(pubLib), disks: stor.disks.filter(x => !stor.list.some(s => s.uuid === x.uuid)),
        cloud: { rclone: true, kinds: ['google', 'onedrive', 'yandex', 'webdav', 'sftp', 's3', 'b2', 'other'], keys: bk.keys }, cache: stor.cache,
        jellyfin: { installed: true, running: true, volume: stor.volume, custom: false }, job: stor.job, copy: null, add: stor.add };
      if (action === 'check') { const s = all().find(x => x.id === d.id) || {}; return new Promise(res => setTimeout(() => res({ ok: true, id: d.id, state: 'ok', free: s.free }), 700)); }
      if (action === 'disk-add') { const x = stor.disks.find(k => k.uuid === d.uuid); stor.list.push({ id: 'disk-' + x.uuid, uuid: x.uuid, kind: 'disk', name: x.name, cloud: false, state: 'ok', free: 380 * GBn, backup: false }); return { ok: true, id: 'disk-' + x.uuid, name: x.name }; }
      if (action === 'rename') { const s = stor.list.find(x => x.id === d.id) || bk.clouds.find(x => x.id === d.id); if (s) s.name = d.name; return { ok: true, name: d.name }; }
      if (action === 'remove') { const gone = stor.libs.filter(l => l.storage === d.id); stor.libs = stor.libs.filter(l => l.storage !== d.id); stor.list = stor.list.filter(x => x.id !== d.id); bk.clouds = bk.clouds.filter(x => x.id !== d.id); return { ok: true, removed: gone }; }
      if (action === 'browse') return new Promise(res => setTimeout(() => res({ ok: true, path: d.path || '', dirs: storTree[d.path || ''] || [] }), 400));
      if (action === 'cache') { Object.assign(stor.cache, { place: d.place, gb: d.gb, set: true }); return { ok: true, cache: stor.cache }; }
      if (action === 'lib-add' || action === 'lib-retry') {
        const id = d.id || 'lib-' + Math.floor(Math.random() * 1e8).toString(16).padStart(8, '0');
        if (!d.id) stor.libs.push({ id, storage: d.storage, folder: d.folder, kind: d.kind, name: d.name, previews: d.previews, jf: null });
        const restart = !stor.volume, t0 = Date.now();
        stor.add[id] = { phase: 'job' };
        stor.job = { kind: 'libadd', state: 'running', lib: id, steps: [{ id: 'mount', status: 'run' }, { id: 'jellyfin', status: 'wait', restart }] };
        const step = () => {
          const t = (Date.now() - t0) / 1000, j = stor.job, lib = stor.libs.find(l => l.id === id);
          if (!lib) { j.state = 'cancelled'; delete stor.add[id]; return; }
          j.steps[0].status = t > 2 ? 'ok' : 'run';
          j.steps[1].status = t > 2 ? (t > (restart ? 8 : 3) ? 'ok' : 'run') : 'wait';
          if (t > (restart ? 8 : 3)) {
            j.state = 'done'; stor.volume = true;
            if (st.fault === 'jfwait') { stor.add[id] = { phase: 'error', kept: true, error: T('Jellyfin пока не видит хранилище. Перезапустите Jellyfin в Runtipi («Остановить», затем «Запустить»): медиатека появится сама.') }; return; }
            lib.jf = 'demo'; stor.scanAt = Date.now(); stor.added = { id, name: lib.name }; stor.add[id] = { phase: 'done', ts: Date.now() / 1000 };
          } else setTimeout(step, 500);
        };
        setTimeout(step, 500);
        return { ok: true, id, path: '/media/storage/' + id };
      }
      if (action === 'job') return { ok: true, job: stor.job, copy: cf.job.storage ? Object.assign({}, cf.job.storage) : null, add: stor.add };
      if (action === 'jf-check') return new Promise(res => setTimeout(() => res({ ok: true, state: 'ok', user: 'admin', server: 'http://localhost:8091' }), 500));
      if (action === 'jf-scan') { const t = (Date.now() - stor.scanAt) / 1000; return { ok: true, running: t < 6, progress: Math.min(100, t * 17), count: Math.min(42, Math.round(t * 7)) }; }
      if (action === 'lib-remove') { stor.libs = stor.libs.filter(l => l.id !== d.id); return { ok: true }; }
      if (action === 'lib-previews') { const l = stor.libs.find(x => x.id === d.id); if (l) l.previews = !!d.on; return { ok: true, lib: l }; }
      return { ok: true };
    };
    const backup = (action, d) => {
      if (action === 'scan') return { ok: true, restic: true, dests: bkDests(), sizes: bkSizes, sizing: false, apps: Object.keys(bkSizes).filter(k => k.startsWith('app:')), raids: raid.extras.map(x => x.name),
        has_key: !!bk.config, vpn: true, playing: false, config: bk.config && Object.assign({ schedule: { time: '03:00', wday: 6, mday: 1 } }, bk.config, { limit: bk.limit }),
        next: (() => { const t = ((bk.config || {}).schedule || { time: '03:00' }).time.split(':'), n = new Date(); n.setHours(+t[0], +t[1], 0, 0); if (n <= new Date()) n.setDate(n.getDate() + 1); return n / 1000; })(),
        missed: st.fault === 'missed' ? Math.floor(Date.now() / 864e5) * 86400 + 7200 : null,
        cloud: { rclone: true, kinds: ['google', 'onedrive', 'yandex', 'webdav', 'sftp', 's3', 'b2', 'other'], keys: bk.keys }, status: bk.status, blocked: false, job: bk.job,
        notify_log: bk.config && bk.config.notify.ever ? [{ ts: Math.floor(Date.now() / 1000) - 86400 * 2, event: 'success', text: 'Копия готова: Slimhub', sent: true }, { ts: Math.floor(Date.now() / 1000) - 3600 * 5, event: 'error', text: 'Копия не удалась: USB-диск не подключён', sent: false }] : [] };
      // Облака в демо: телефон «отвечает» сам через несколько секунд
      const cloudOk = (kind, id) => {
        const c = { id: id || 'cloud-' + ('0000000' + Math.floor(Math.random() * 1e8).toString(16)).slice(-8), kind, name: { google: 'Google Drive', onedrive: 'OneDrive', yandex: 'Yandex Disk', webdav: 'cloud.example.org' }[kind] || kind,
          cloud: true, free: kind === 'sftp' ? null : 1200 * GBn };
        bk.clouds = bk.clouds.filter(x => x.id !== c.id).concat(c);
        return { ok: true, state: 'ok', id: c.id, name: c.name, free: c.free, has_repo: true };
      };
      if (action === 'phone-start') { bk.phone = d; bk.polls = 0; return { ok: true, url: 'http://192.168.1.110:8420/pair?t=demo0demo0de#AAAAAAAAAAAAAAAAAAAAAA', address: '192.168.1.110:8420' }; }
      if (action === 'phone-poll') {
        if (++bk.polls < 3) return { ok: true, state: 'wait' };
        if (bk.phone.what === 'keys') { bk.keys.push(bk.phone.kind); const login = backup('cloud-start', bk.phone); return { ok: true, state: 'ok', result: { ok: true, login } }; }
        return { ok: true, state: 'ok', result: bk.phone.what === 'key' ? { key: bkWords.join('-') } : cloudOk(bk.phone.kind, bk.phone.id) };
      }
      if (action === 'fields') return { ok: true, fields: { keys: [['client_id', 'Client ID'], ['client_secret', 'Client secret', 1]], form: [['url', 'WebDAV URL'], ['user', 'User'], ['pass', 'Password', 1], ['folder', 'Folder']] }[d.what]
        .map(f => ({ name: f[0], label: f[1], secret: !!f[2], optional: f[0] === 'folder', placeholder: f[0] === 'folder' ? 'slimhub-backup' : '' })) };
      if (action === 'cloud-keys') { bk.keys.push(d.kind); return { ok: true }; }
      if (action === 'cloud-form') return cloudOk(d.kind, d.id);
      if (action === 'cloud-start') { bk.polls = 0; bk.phone = d; return { ok: true, id: d.id || 'cloud-new', code: { google: 'GQVQ-JKEC', onedrive: 'XXXR9P379', yandex: 'h5nbcr6c' }[d.kind], url: { google: 'https://www.google.com/device', onedrive: 'https://microsoft.com/devicelogin', yandex: 'https://oauth.yandex.ru/device' }[d.kind], interval: 5 }; }
      if (action === 'cloud-poll') return ++bk.polls < 2 ? { ok: true, state: 'pending' } : cloudOk(bk.phone.kind, bk.phone.id);
      if (action === 'keygen') return { ok: true, key: bkWords.join('-') };
      if (action === 'setup') {
        const kinds = { 'fs-raid': 'raid', 'fs-usb': 'usb' }, full = f => Object.assign({ sys: 'off', photo: 'off', film: 'off', music: 'off', rest: 'off' }, f);
        const old = bk.config ? bk.config.dests : [];
        bk.config = { show_key: bk.config ? bk.config.show_key : !!d.show_key,
          keep: bk.config ? bk.config.keep : { daily: 7, weekly: 4, monthly: 2, test: true },
          notify: bk.config ? bk.config.notify : { url: null, events: { error: true, nospace: true, vpn: true, stale: true, success: false } },
          dests: old.filter(o => !d.dests.some(n => n.id === o.id)).concat(d.dests.map(n => ({ id: n.id, kind: kinds[n.id] || bkDests().find(x => x.id === n.id).kind, name: bkDests().find(x => x.id === n.id).name, freq: full(n.freq) }))) };
        return { ok: true };
      }
      if (action === 'run') {
        if (d.later) return { ok: true, later: true };
        const cloud = bk.config.dests.some(x => x.id.startsWith('cloud-')), sysIds = Object.keys(bkSizes).filter(k => k === 'slim' || k.startsWith('app:'));
        const sysBytes = sysIds.reduce((x, k) => x + bkSizes[k], 0), n = nAppsOf(sysIds);
        const groups = ['photo', 'film', 'music', 'rest'].filter(g => bk.config.dests.some(x => x.freq[g] && x.freq[g] !== 'off'));
        bkRun('backup', [
          { id: 'check', unit: 's', total: 25, note: () => T('Проверяю, хватит ли места на дисках и отвечают ли облака') },
          { id: 'block', unit: 's', total: 10, note: () => T('Закрываю выход в интернет: пока копируются базы, ничего не должно уйти в сеть') },
          { id: 'stop', unit: 's', total: 70, note: appStep('Останавливаю программы: {a} из {b}', n) },
          { id: 'copy', unit: 'B', total: sysBytes, nat: 70 * MBs, note: () => T('Копирую базы и настройки программ') },
          { id: 'start', unit: 's', total: 80, note: appStep('Запускаю программы: {a} из {b}', n) },
          { id: 'vpn', unit: 's', total: 30, note: () => T('Подключаю VPN и открываю интернет') }],
          [].concat(cloud ? [{ id: 'upload', unit: 'B', total: sysBytes, net: 'up', nat: 30 * MBs }] : [], bgOf(groups, cloud ? 'up' : null, cloud ? 22 * MBs : 150 * MBs),
            [{ id: 'keep', unit: 's', total: 240, note: () => T('Удаляю старые версии и проверяю, что копию можно открыть') }]), () => {
          const now = Date.now() / 1000;
          bk.copy = true; bk.status.last_run = now;
          bk.config.dests.forEach(x => { bk.status.dests[x.id] = { last: { sys: now } }; });
          return { errors: {} };
        });
        return { ok: true, started: true };
      }
      if (action === 'limit') { bk.limit = { up: +d.up || 0, down: +d.down || 0 }; if (bk.job) bk.job.limit = Object.assign({}, bk.limit); return { ok: true, limit: bk.limit }; }
      if (action === 'job') return { ok: true, job: bk.job };
      if (action === 'open') {
        const now = Math.floor(Date.now() / 1000), items = Object.keys(bkSizes);
        return { ok: true, dates: [0, 7, 14, 21].map(n => ({ run: now - n * 86400, items: n < 14 ? items : items.filter(k => k !== 'film') })), sizes: bkSizes, need: bkSizes, free: 190 * GBn, free_media: 1500 * GBn, same_fs: false };
      }
      if (action === 'restore') {
        const items = d.mode === 'slim' || d.mode === 'full' || d.mode === 'apps' ? ['slim'] : d.items, all = d.items || [], cloud = String(d.dest || '').startsWith('cloud-');
        const sysIds = all.filter(k => k === 'slim' || k.startsWith('app:')), media = all.filter(k => !(k === 'slim' || k.startsWith('app:')));
        const sysBytes = sysIds.reduce((x, k) => x + (bkSizes[k] || 0), 0) || 0.4 * GBn, n = Math.max(1, nAppsOf(sysIds));
        bkRun('restore', [
          { id: 'check', unit: 's', total: 40, note: () => T('Читаю список снимков и проверяю ключ') },
          { id: 'download', unit: 'B', total: sysBytes, net: cloud ? 'down' : null, nat: (cloud ? 45 : 180) * MBs, note: () => cloud ? T('Скачиваю настройки и базы из облака') : T('Читаю настройки и базы из копии') },
          { id: 'block', unit: 's', total: 10, note: () => T('Закрываю выход в интернет, пока заменяются данные') },
          { id: 'stop', unit: 's', total: 70, note: appStep('Останавливаю программы: {a} из {b}', n) },
          { id: 'replace', unit: 'B', total: sysBytes, nat: 90 * MBs, note: () => T('Заменяю данные программ. Прежние откладываются в отдельную папку') },
          { id: 'start', unit: 's', total: 120, note: appStep('Запускаю программы: {a} из {b}', n) },
          { id: 'vpn', unit: 's', total: 30, note: () => T('Подключаю VPN и открываю интернет') }],
          bgOf(media, cloud ? 'down' : null, cloud ? 45 * MBs : 160 * MBs), () => ({ items }));
        return { ok: true };
      }
      if (action === 'key') return { ok: true, key: bkWords.join('-') };
      if (action === 'hide-key') { bk.config.show_key = false; return { ok: true }; }
      if (action === 'edit') { bk.config.dests.forEach(x => { if (x.id === d.id) x.freq = d.freq; }); return { ok: true }; }
      if (action === 'remove') { bk.config.dests = bk.config.dests.filter(x => x.id !== d.id); return { ok: true }; }
      if (action === 'settings') {
        if (d.keep) Object.assign(bk.config.keep, d.keep);
        const n = d.notify;
        if (n) {
          if (n.enable === true) { bk.config.notify.url = 'https://ntfy.sh/slimhub-demo0000'; bk.config.notify.ever = true; }
          if (n.enable === false) bk.config.notify.url = null;
          Object.assign(bk.config.notify.events, n.events || {});
        }
        if (d.limit != null) bk.limit = { up: +d.limit.up || 0, down: +d.limit.down || 0 };
        if (d.schedule) bk.config.schedule = d.schedule;
        return { ok: true, notify: bk.config.notify, keep: bk.config.keep, limit: bk.limit };
      }
      return { ok: true };
    };
    // Сетевые папки (SMB) в демо: Samba не нужна, папки и пользователи живут до перезагрузки страницы
    const SHR = '/opt/runtipi/media', shr = { on: false, configured: false, shares: [], users: [], opts: { discover: true, smb2: false, encrypt: false }, job: null, polls: 0, scans: 0, made: {} };
    const shrPresets = () => [['share', '/share'], ['movies', '/data/movies'], ['tv', '/data/tv'], ['music', '/data/music'], ['photo', '/data/images/immich'], ['down', '/torrents/complete']]
      .map(p => ({ id: p[0], path: SHR + p[1], ro: p[0] === 'photo' }));
    const shrTree = { [SHR]: ['data', 'torrents', 'usenet'], [SHR + '/data']: ['books', 'images', 'movies', 'music', 'podcasts', 'tv'], [SHR + '/data/images']: ['immich'], [SHR + '/torrents']: ['complete', 'watch'], '/media/usb-backup': ['Archiv', 'Video 2019'] };
    const shrRun = () => {
      const ids = ['samba', 'folders', 'config', 'user', 'services'];
      shr.job = { state: 'running', steps: ids.map(id => ({ id, status: 'wait' })) };
      ids.forEach((id, i) => setTimeout(() => {
        shr.job.steps.forEach((x, j) => { x.status = j < i ? 'ok' : j === i ? 'run' : 'wait'; });
        if (i === ids.length - 1) setTimeout(() => { shr.job.steps.forEach(x => { x.status = 'ok'; }); shr.job.state = 'done'; shr.on = shr.configured = true; emit('stats', stats()); }, 900);
      }, 100 + i * 900));
    };
    const shrHint = () => ({ on: shr.on, configured: shr.configured, count: shr.shares.length });
    const shares = (action, d) => {
      if (action === 'scan') {
        const raidOk = raidInfo().arrays.length > 0;
        return { ok: true, installed: true, on: shr.on, configured: shr.configured, name: 'SLIMHUB', ip: '192.168.1.20', root: SHR, systemDisk: !raidOk, free: raidOk ? 614e9 : 107e9, presets: shrPresets(),
          shares: shr.shares.map(x => Object.assign({}, x)), users: shr.users.slice(), opts: Object.assign({}, shr.opts), foreign: false, job: shr.job,
          clients: shr.on && shr.shares.length && shr.scans++ > 1 ? [{ host: 'PC-Wohnzimmer', user: shr.users[0], share: shr.shares[0].id }] : [] };
      }
      if (action === 'setup') {
        const paths = Object.fromEntries(shrPresets().map(p => [p.id, p]));
        shr.users = [d.user];
        shr.shares = d.presets.map((x, i) => ({ id: 's' + (i + 1), name: x.name, path: paths[x.id].path, ro: paths[x.id].ro, trash: !paths[x.id].ro, access: { [d.user]: paths[x.id].ro ? 'ro' : 'rw' } }));
        shrRun();
        return { ok: true };
      }
      if (action === 'job') return { ok: true, job: JSON.parse(JSON.stringify(shr.job)) };
      if (action === 'phone-start') { shr.polls = 0; shr.phoneUser = d.user; return { ok: true, url: 'http://192.168.1.20:8420/pair?t=demo0demo0de#AAAAAAAAAAAAAAAAAAAAAA', address: '192.168.1.20:8420' }; }
      if (action === 'phone-poll') return ++shr.polls < 5 ? { ok: true, state: 'wait' } : { ok: true, state: 'ok', user: shr.phoneUser || (shr.users.includes('anna') ? 'max' : 'anna'), pass: 'demo-password' };
      if (action === 'phone-stop') return { ok: true };
      if (action === 'ls') {
        const raidOk = raidInfo().arrays.length > 0;
        if (!d.path) return { ok: true, path: '', up: '', reason: null, dirs: [{ path: SHR, name: T('Медиатека'), kind: 'media' }, { path: '/media/usb-backup', name: 'Backup 2TB', kind: 'disk' }] };
        const top = d.path === SHR || d.path === '/media/usb-backup';
        const reason = d.path === SHR ? 'root' : d.path === SHR + '/data' || d.path === SHR + '/data/images' ? 'immich' : null;
        return { ok: true, path: d.path, up: top ? '' : d.path.replace(/\/[^/]+$/, ''), reason, ro: d.path.startsWith(SHR + '/data/images/immich'), systemDisk: !raidOk, dirs: (shrTree[d.path] || []).concat(shr.made[d.path] || []).map(n => ({ path: d.path + '/' + n, name: n })) };
      }
      if (action === 'mkdir') {
        if ((shrTree[d.path] || []).concat(shr.made[d.path] || []).includes(d.name)) return { ok: false, error: T('Такая папка уже есть.') };
        (shr.made[d.path] = shr.made[d.path] || []).push(d.name); return { ok: true, path: d.path + '/' + d.name };
      }
      if (action === 'share-save') {
        const x = { id: d.id || 's' + Date.now(), name: d.name, path: d.path, ro: d.path.startsWith(SHR + '/data/images/immich'), trash: d.trash, access: d.access }, i = shr.shares.findIndex(y => y.id === x.id);
        if (i < 0) shr.shares.push(x); else shr.shares[i] = x;
      } else if (action === 'share-del') shr.shares = shr.shares.filter(x => x.id !== d.id);
      else if (action === 'user-save') { if (!shr.users.includes(d.name)) { shr.users.push(d.name); shr.shares.forEach(x => { x.access[d.name] = 'no'; }); } }
      else if (action === 'user-del') { shr.users = shr.users.filter(x => x !== d.name); shr.shares.forEach(x => { delete x.access[d.name]; }); }
      else if (action === 'opts') Object.assign(shr.opts, d, d.smb2 ? { encrypt: false } : {});
      else if (action === 'power') shr.on = d.on;
      emit('stats', stats());
      return { ok: true };
    };
    // Дата, время и раскладки в демо
    const clock = { tz: (Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'), offset: '', ntp: true, canNtp: true, synced: true };
    const kbLayouts = [['us', 'English (US)', [['intl', 'English (US, intl., with dead keys)']]], ['de', 'German', [['nodeadkeys', 'German (no dead keys)']]],
      ['ru', 'Russian', [['phonetic', 'Russian (phonetic)']]], ['ua', 'Ukrainian', []], ['fr', 'French', []]]
      .map(l => ({ id: l[0], name: l[1], en: l[1], latin: !['ru', 'ua'].includes(l[0]), variants: l[2].map(v => ({ id: v[0], name: v[1], en: v[1], latin: true })) }));
    const kb = { layouts: [{ layout: 'us', variant: '' }], switch: ['grp:alt_shift_toggle', 'grp:win_space_toggle'] };   // до двух сочетаний
    const kbState = () => ({ ok: true, layouts: kb.layouts.slice(), switch: kb.switch, active: null, live: true, max: 4,
      noLatin: !kb.layouts.some(x => !['ru', 'ua'].includes(x.layout)) });
    // Wi-Fi в демо (как в артефакте): подключено к S-NETZ-5GHz, сохранены S-NETZ-5GHz и Gast-Cafe; Nachbar-WLAN отклоняет пароль.
    const wifi = { cur: 'S-NETZ-5GHz', saved: ['S-NETZ-5GHz', 'Gast-Cafe'], radio: true, timer: null, done: null };
    const wifiNets = [['S-NETZ-5GHz', 82, 'WPA2', 'psk', '5'], ['FRITZ!Box 7590 NK', 64, 'WPA3', 'psk', '5'], ['TP-Link_2.4_A1B2', 48, 'WPA2', 'psk', '2.4'],
      ['Gast-Cafe', 41, '', 'open', '2.4'], ['Nachbar-WLAN', 22, 'WPA2', 'psk', '2.4']].map(r => ({ ssid: r[0], signal: r[1], security: r[2], kind: r[3], band: r[4] }));
    const wifiList = () => wifiNets.map(n => Object.assign({}, n, { in_use: n.ssid === wifi.cur, saved: wifi.saved.includes(n.ssid) }))
      .sort((a, b) => (b.in_use - a.in_use) || (b.signal - a.signal));
    const wifiState = () => {
      const n = wifiNets.find(x => x.ssid === wifi.cur);
      return { available: true, reason: null, iface: 'wlan0', radio: wifi.radio, connected: !!(n && wifi.radio),
        ssid: n ? n.ssid : null, signal: n ? n.signal : null, security: n ? n.security : null, band: n ? n.band : null };
    };
    // Bluetooth в демо (как в артефакте): пульт и K380 подключены, наушники сохранены. Новые появляются после поиска:
    // Keychron K2 просит набрать код, Galaxy S23 не отвечает, наушники и колонка — одно устройство звука за раз.
    const bt = { powered: true, saved: ['rc', 'kb', 'hp'], cur: ['rc', 'kb'], seen: false, job: null };
    const btAll = [['rc', 'Air Mouse G20', 'mouse', 92, -42], ['kb', 'Logitech K380', 'kbd', 78, -50], ['hp', 'Sony WH-1000XM4', 'headphones', 54, -61],
      ['kb2', 'Keychron K2', 'kbd', null, -48], ['pad', 'Xbox Wireless Controller', 'pad', null, -55], ['bar', 'JBL Bar 500', 'speaker', null, -63],
      ['ph', 'Galaxy S23', 'phone', null, -70]].map((r, i) => ({ id: r[0], mac: 'DE:MO:00:00:00:0' + (i + 1), name: r[1], kind: r[2], bat: r[3], rssi: r[4] }));
    const btById = mac => btAll.find(d => d.mac === mac);
    const btDevices = () => btAll.filter(d => bt.saved.includes(d.id) || bt.seen).map(d => {
      const paired = bt.saved.includes(d.id), connected = bt.cur.includes(d.id);
      return { mac: d.mac, name: d.name, named: true, icon: null, kind: d.kind, paired, trusted: paired, connected, battery: connected ? d.bat : null, rssi: d.rssi };
    }).sort((a, b) => (b.paired - a.paired) || (b.connected - a.connected) || (b.rssi - a.rssi));
    const btState = () => ({ available: true, reason: null, powered: bt.powered, blocked: false,
      connected: bt.powered ? btAll.filter(d => bt.cur.includes(d.id)).map(d => ({ mac: d.mac, name: d.name })) : [] });
    const btDone = d => {
      const audio = k => k === 'headphones' || k === 'speaker';
      bt.cur = bt.cur.filter(id => !(audio(d.kind) && audio((btAll.find(x => x.id === id) || {}).kind))).concat(d.id);
      if (!bt.saved.includes(d.id)) bt.saved.push(d.id);
      setTimeout(() => emit('stats', stats()), 100);
    };
    // Ход подключения считается по времени от начала, как опрашивает окно: работа → (код) → готово или ошибка.
    const btJob = () => {
      const j = bt.job;
      if (!j) return { ok: true, state: 'idle' };
      const d = btById(j.mac), t = Date.now() - j.at, base = { mac: j.mac, name: d.name, kind: d.kind, passkey: null, confirm: false, code: null, error: null };
      if (j.state === 'cancelled' || j.state === 'done' || j.state === 'failed') return Object.assign(base, j.res || {}, { ok: j.state !== 'failed', state: j.state });
      const paired = bt.saved.includes(d.id);
      if (d.id === 'ph' && t > 1500) { j.state = 'failed'; j.res = { code: 'unreachable', error: T('устройство не отвечает: включите его и переведите в режим сопряжения') }; return btJob(); }
      if (d.id === 'kb2' && !paired && t > 900 && t < 5200) return Object.assign(base, { ok: true, state: 'passkey', step: 'pair', passkey: '482913' });
      if (t > (d.id === 'kb2' && !paired ? 6200 : 1300)) { j.state = 'done'; btDone(d); return btJob(); }
      return Object.assign(base, { ok: true, state: 'working', step: paired ? 'connect' : 'pair' });
    };
    const storeKey = 'slimhub.settings';
    // Энергопотребление как у power.py (RAPL + модель): средняя мощность по часам суток — ночью простой, вечером Jellyfin.
    const EN_HOURS = [14.8, 14.6, 14.5, 14.5, 14.6, 15.0, 15.9, 16.4, 15.7, 15.2, 15.6, 16.8, 15.4, 15.1, 15.3, 16.2, 17.9, 19.6, 24.8, 27.1, 26.4, 22.3, 18.2, 16.0];
    function energy() {
      const n = new Date(), H = n.getHours(), hot = st.fault === 'hot' || st.fault === 'crit';
      const cpu = 2.5 + 32.5 * Math.pow(hot ? 0.85 : st.cpu / 100, 1.1);
      const busy = Math.min(1, st.cpu / 100 * 1.2), ld = hot ? 0.85 : st.cpu / 100, lerp = (a, b, x) => a + (b - a) * x;
      const disks = 2 * lerp(0.6, 1.7, busy) + lerp(0.5, 2.0, busy), board = lerp(3.0, 5.0, ld), mem = 2 * lerp(1.0, 2.5, ld), wall = (cpu + disks + board + mem) / 0.85, dc = cpu + disks + board + mem;
      const hours = Array.from({ length: 24 }, (_, i) => (i === 23 ? +wall.toFixed(2) : EN_HOURS[(H - 23 + i + 24) % 24]));
      const day = hours.reduce((a, b) => a + b, 0) / 1000;
      return {
        ok: true, watts: +wall.toFixed(1), source: 'rapl', raplAvailable: true,
        parts: { cpu: +(cpu * wall / dc).toFixed(2), disks: +(disks * wall / dc).toFixed(2), board: +(board * wall / dc).toFixed(2), memory: +(mem * wall / dc).toFixed(2) },
        memory: { dimms: 2, type: 'DDR4', detected: true },
        disks: 3, hours,
        avg24: +(hours.reduce((a, b) => a + b, 0) / 24).toFixed(2),
        dayKwh: +day.toFixed(4), avgDayKwh: 0.382, avgDays: 243, forecastBasis: 'days'
      };
    }
    function smartState() {
      const bad = st.fault === 'smart';
      const disk = (name, model, size, kind, role, extra) => Object.assign({ name, model, size, kind, role, level: 'ok', problems: [], temp: 34, wear: 3, hours: 2140, asleep: false }, extra || {});
      const info = raidInfo(), used = info.arrays.flatMap(a => a.members.map(m => m.disk));
      return { level: bad ? 'crit' : 'ok', degraded: [], age: 240, stale: false, disks: info.disks.map(d => disk(d.name, d.model, d.size, 'ssd',
        d.reason === 'mounted' ? 'system' : used.includes(d.name) ? 'raid' : 'other',
        bad && d.name === 'sdb' ? { level: 'crit', problems: [{ code: 'pending', value: 8 }, { code: 'reallocated', value: 24 }] } : null)) };
    }
    // USB-диск и окно «Файлы» в демо: диск вставляется пунктом «USB-диск вставлен» (вкладка демо), файлы условные
    const FL = 'fs-DEMO', flDisk = 'SAMSUNG T7';
    const fF = (name, size, kind) => ({ name, size, kind, dir: false, mtime: 1765300000 + name.length * 86400 * 3 });
    const fD = (name, items) => ({ name, size: 0, kind: 'dir', dir: true, mtime: 1765300000, items: items || [] });
    const fl = { job: null, tree: {
      [FL]: fD('', [fD('DCIM', [2041, 2042, 2043, 2044, 2046, 2048].map(n => fF('IMG_' + n + '.jpg', n * 2100, 'photo')).concat([fF('IMG_2045.heic', 2.1e6, 'no'), fF('VID_2047.mp4', 480e6, 'video')])),
        fD('Музыка', [fF('01 Утро.mp3', 8e6, 'music'), fF('02 Дорога.mp3', 9e6, 'music')]), fD('Фильмы', [fF('Концерт.mkv', 6.8e9, 'video'), fF('Отпуск на озере.mp4', 2.3e9, 'video')]), fF('Инструкция.pdf', 1.4e6, 'other')]),
      downloads: fD('', [fD(flDisk, [fD('DCIM', [fF('IMG_2041.jpg', 1.2e6, 'photo'), fF('IMG_2042.jpg', 1.3e6, 'photo')])])]), media: fD('', ['images', 'movies', 'music', 'tv'].map(n => fD(n))) } };
    const flUsb = () => st.fault === 'usb' && !fl.out;
    const flAt = (place, path) => (path || []).reduce((n, p) => n && n.items.find(i => i.name === p && i.dir), place === FL && !flUsb() ? null : fl.tree[place]);
    const flSum = n => (n.dir ? n.items.reduce((s, i) => s + flSum(i), 0) : n.size);
    const flMerge = (to, list) => list.forEach(i => {
      const have = to.items.find(x => x.name === i.name);
      if (!have) to.items.push(JSON.parse(JSON.stringify(i))); else if (have.dir && i.dir) flMerge(have, i.items);
      else if (have.size === i.size) fl.job.skipped++; else fl.clash.push({ n: fl.clash.length, rel: i.name, new: i, old: { size: have.size, mtime: have.mtime - 40 * 86400 }, have });
    });
    // «Совпадающие файлы» в демо: после копирования диска ещё раз или пункт «Совпадающие файлы» (вкладка демо)
    const cf = { files: [], storage: [], job: {}, timer: null };
    const cfSome = src => (src === 'files' ? [{ id: 'demo-f', kind: 'copy', name: flDisk, from: { place: FL, path: ['DCIM'] }, to: { place: 'downloads', path: [flDisk, 'DCIM'] },
      items: [['IMG_2041.jpg', 3.4e6, 2.9e6, 5], ['IMG_2042.jpg', 3.1e6, 3.1e6, -3], ['VID_2047.mp4', 480e6, 212e6, 5]].map((x, n) => ({ n, rel: x[0], new: { size: x[1], mtime: 1765300000 }, old: { size: x[2], mtime: 1765300000 - x[3] * 86400 } })) }]
      : [{ id: 'demo-s', title: T('Концерт'), from: 'OneDrive', to: T('Концерт') + ' (2024)', items: [{ n: 0, rel: T('Концерт') + '.mkv', new: { size: 8.4e9, mtime: 1762300000 }, old: { size: 6.8e9, mtime: 1754300000 } }] }]);
    const cfCount = src => cf[src].reduce((s, b) => s + b.items.length, 0);
    const cfCall = (src, action, d) => {
      if (action === 'conflicts') return { ok: true, batches: cf[src] };
      let total = 0;
      d.picks.forEach(p => { const b = cf[src].find(x => x.id === p.id); b.items = b.items.filter(x => { const c = (p.choices || {})[x.n] || p.all;
        if (c && c !== 'keep') total += x.new.size;
        if (c === 'replace' && x.have) x.have.size = x.new.size;
        return !c || (c === 'replace' && x.old.dir); }); });
      cf[src] = cf[src].filter(b => b.items.length);
      if (total) {
        const j = cf.job[src] = { id: Date.now(), kind: 'resolve', state: 'running', done: 0, total, failed: 0 };
        const t = setInterval(() => { j.done += total / 8; if (j.done >= total * 0.999) { clearInterval(t); j.state = 'done'; emit('stats', stats()); } }, 300);
      }
      return { ok: true, started: !!total };
    };
    const flHint = () => ({ disks: flUsb() ? [{ id: FL, name: flDisk, size: 1000e9, used: flSum(fl.tree[FL]), total: 1000e9 }] : [], failed: [], job: fl.job, conflicts: cfCount('files') });
    const files = (action, d) => {
      if (action === 'conflicts' || action === 'resolve') return cfCall('files', action, d);
      if (action === 'job' && cf.job.files && cf.job.files.state) { const j = cf.job.files; if (j.state !== 'running') cf.job.files = null; return { ok: true, job: Object.assign({}, j) }; }
      const no = { ok: false, error: T('Диск отключён'), code: 'disk_gone' }, at = flAt(d.place, d.path);
      if (action === 'open') return flUsb() ? { ok: true } : no;
      if (action === 'eject') { fl.out = true; setTimeout(() => emit('stats', stats()), 50); return { ok: true }; }
      if (action === 'job') return { ok: true, job: fl.job && Object.assign({}, fl.job) };
      if (action === 'cancel') { clearInterval(fl.timer); if (fl.job) fl.job.state = 'cancelled'; return { ok: true }; }
      if (action === 'targets') return { ok: true, targets: [{ place: 'downloads', path: [] }].concat(['downloads', 'media'].flatMap(p => fl.tree[p].items.filter(i => i.dir && i.name !== 'images').map(i => ({ place: p, path: [i.name] })))) };
      if (action === 'play') return { ok: false, error: T('В демо плеера нет') };
      if (action === 'info') {
        if (d.photo) return { ok: true, photo: [3840, 2160] };
        const kinds = {}; let n = 0;
        (function walk(x) { x.items.forEach(i => { if (i.dir) walk(i); else { kinds[i.kind] = (kinds[i.kind] || 0) + 1; n++; } }); })(at);
        return { ok: true, size: flSum(at), files: n, kinds, more: false };
      }
      if (action === 'close') return { ok: true };
      if (!at) return no;
      if (action === 'list') return { ok: true, ro: d.place === FL, free: d.place === FL ? 990.4e9 : 412e9, total: d.place === FL ? 1000e9 : 931e9,
        items: at.items.map(i => ({ name: i.name, dir: i.dir, size: i.size, kind: i.kind, mtime: i.mtime, lock: d.place === FL || (d.place === 'media' && !d.path.length) })).sort((a, b) => b.dir - a.dir || a.name.localeCompare(b.name)) };
      if (action === 'rename') { at.items.find(i => i.name === d.name).name = d.to; return { ok: true, name: d.to }; }
      const list = at.items.filter(i => !d.names || d.names.includes(i.name)), usb = d.place === FL;
      const dest = action === 'delete' ? null : usb ? { place: 'downloads', path: [flDisk].concat(d.path) } : d.dest;
      const total = list.reduce((s, i) => s + flSum(i), 0);
      fl.job = { id: Date.now(), kind: action, state: 'running', phase: 'copy', done: 0, total, files: 0, filesTotal: list.length, skipped: 0, failed: 0, dest, disk: usb ? FL : null };
      fl.clash = [];
      fl.timer = setInterval(() => {
        const j = fl.job;
        j.done = Math.min(total, j.done + total / 12);
        if (j.done < total * 0.999) return;
        clearInterval(fl.timer);
        if (dest) {
          let to = fl.tree[dest.place];
          dest.path.forEach(p => { let next = to.items.find(i => i.name === p); if (!next) to.items.push(next = fD(p)); to = next; });
          flMerge(to, list);
        }
        if (action !== 'copy') at.items = at.items.filter(i => !list.includes(i));
        j.state = 'done'; j.files = list.length;
        if (fl.clash.length) { j.conflicts = fl.clash.length; cf.files.push({ id: 'c' + j.id, kind: action, name: usb ? flDisk : '', from: { place: d.place, path: d.path }, to: dest, items: fl.clash }); }
        emit('stats', stats());
      }, 250);
      return { ok: true, started: true, job: fl.job.id };
    };
    // Голосовой поиск в демо: «слышит» по очереди три фразы — YouTube, Фильмотека, настройки
    const vc = { n: 0, seq: 0, last: null, busy: null, models: { active: 'parakeet3', have: new Set(['parakeet3']) } };
    const vcWall = i => 'wallpapers/' + ['cinema', 'wave', 'hex'][i % 3] + '.jpg';
    const vcSay = [['покажи на YouTube смешные коты', 'youtube', 'смешные коты'], ['найди маяк', 'cinema', 'маяк'], ['открой настройки звука', 'go', 'settings:sound'],
      ['настройки электропитания', 'suggest', ''], ['что ты умеешь', 'help', '']];
    // Экран «похожее» в демо: три строки из каталога (на сервере их подбирает voice/control.py)
    const vcNear = () => [['system.energy', 'system', 'Электроэнергия и тарифы', 'window'], ['av.screenOff', 'av', 'Гасить экран через', 'choice', 'screenOff'],
      ['av.dim', 'av', 'Затемнять после простоя', 'choice', 'dimAfter']].map(r => ({ id: r[0], tab: r[1], title: r[2], kind: r[3], key: r[4], section: '',
        path: [r[1] === 'av' ? 'Изображение и звук' : 'Система'], values: r[0] === 'av.screenOff' ? [[0, 'Никогда'], [1800, '30 мин']] : [[300, '5 мин']] }));
    const vcTube = () => Array.from({ length: 27 }, (_, i) => ({ id: 'demo' + i, type: 'Movie', name: T('Пример видео {n}', { n: i + 1 }), tagline: T('Канал'), seconds: 95 + i * 47, played: i % 4 === 2, progress: i % 4 !== 2 && i % 3 === 0 ? 12 + (i * 13) % 76 : 0, source: 'youtube', sourceName: 'YouTube', demo: vcWall(i) }));
    const vcFilms = () => [['Маяк', 2023], ['Маяк на краю света', 2019]].map((x, i) => ({ id: 'm' + i, type: 'Movie', name: T(x[0]), year: x[1], source: 'jf', sourceName: 'Jellyfin' }));
    const vcShow = (step, d) => emit('voice', Object.assign({ step, items: [], failed: [], phrase: '', query: '', kind: '', mode: 'search' }, vc.last, d));
    const vcLater = (ms, fn) => { const s = vc.seq; setTimeout(() => { if (s === vc.seq) fn(); }, ms); };
    const vcFind = kind => {
      vc.last = Object.assign({}, vc.last, { kind });
      vcShow('search');
      vcLater(2600, () => { vc.last.items = kind === 'youtube' ? vcTube() : vcFilms(); vcShow('results'); if (kind !== 'youtube') emit('voiceImg', { 'jf|m0': vcWall(0), 'jf|m1': vcWall(1) }); });
    };
    const vcListen = mode => {
      vc.seq++; vc.last = { mode };
      vcShow('listen');
      const s = vc.seq, lv = setInterval(() => { if (s !== vc.seq || vc.heard === s) return clearInterval(lv); emit('voiceLevel', { v: Math.random() }); }, 120);
      vc.hear = () => { if (vc.heard === s) return; vc.heard = s; vcShow('recog'); vcLater(1200, () => {
        const p = vcSay[vc.n++ % vcSay.length];
        vc.last = { mode, phrase: T(p[0]), query: T(p[2]), kind: p[1] };
        if (mode === 'check') return vcShow('check', { device: 'G20S PRO', ms: 1200, peak: -22, understood: { kind: p[1], query: T(p[2]) } });
        if (p[1] === 'go') return emit('voice', { step: 'go', target: p[2] });
        if (p[1] === 'suggest' || p[1] === 'help') return emit('voice', { step: 'device', phrase: T(p[0]), cmd: { kind: p[1], query: T(p[0]), items: p[1] === 'suggest' ? vcNear() : [] } });
        vcFind(p[1]);
      }); };
      vcLater(2500, vc.hear);
    };
    // «Сайты без VPN» (vpnExclusions): список AdGuard VPN в памяти, изменение «применяется» 1,2 с
    const vex = { mode: 'general', lists: { general: [], selective: [] } };
    const vexState = () => ({ ok: true, mode: vex.mode, items: vex.lists[vex.mode].slice() });
    const vexCall = d => new Promise(res => setTimeout(() => {
      if (d.action === 'mode') vex.mode = d.mode;
      const l = vex.lists[vex.mode];
      if (d.action === 'add') {
        const bad = (d.items || []).find(x => !/^(\*\.)?([a-z0-9-]+\.)+[a-z0-9-]{2,}$|^[0-9.]+$/i.test(String(x).replace(/^https?:\/\//, '').split('/')[0].replace(/^www\./, '')));
        if (bad) return res({ ok: false, code: 'bad_site' });
        d.items.forEach(x => { const t = String(x).toLowerCase().replace(/^https?:\/\//, '').split('/')[0].replace(/^www\./, ''); if (!l.includes(t)) l.push(t); });
      }
      if (d.action === 'remove') vex.lists[vex.mode] = l.filter(x => !d.items.includes(x));
      res(vexState());
    }, d.action === 'get' ? 300 : 1200));

    const voice = (action, d) => {
      if (action === 'start' && d.mode === 'dictate') {       // микрофон рядом с полем поиска: через 1,5 с «услышано»
        vc.seq++; vc.last = { mode: 'dictate', field: d.field };
        vcShow('listen');
        vcLater(1500, () => vcShow('dictated', { text: { settings: T('тема'), vpn: T('Германия'), tz: 'Berlin', hw: 'Deutsch', tube: T('смешные коты'), devinput: T('Подсветка') }[d.field] }));
      } else if (action === 'start') vcListen(d.mode === 'check' ? 'check' : 'search');
      else if (action === 'finish') { if (vc.hear) vc.hear(); }
      else if (action === 'close') vc.seq++;
      else if (action === 'retry') { vc.seq++; vcFind(vc.last.kind); }
      else if (action === 'cinema') { vc.seq++; vc.last = { mode: 'search', phrase: d.q, query: d.q }; vcFind('cinema'); }
      else if (action === 'music' || action === 'photos') { vc.seq++; vcShow('opened'); emit('notify', T(action === 'music' ? 'Искать в Музыке' : 'Искать в Фотографиях') + ': «' + d.q + '»'); }
      else if (action === 'youtube') { vc.seq++; vcFind('youtube'); }
      // SlimTube (ярлык): без запроса — страница «Рекомендации» или «Недавние» (view), с запросом — поиск на YouTube
      else if (action === 'tube') {
        vc.seq++; vc.last = { mode: 'tube', kind: 'youtube', phrase: d.q || '', query: d.q || '', items: [] };
        if (!d.q) {
          // «Недавние» — после первого открытого видео; «Рекомендации» — после входа в Google (шестерёнка), приходят через 1,5 с
          const view = d.view === 'recent' ? 'recent' : 'recs', signed = !!vc.yt;
          Object.assign(vc.last, { home: true, view });
          if (view === 'recent') { vc.last.items = vc.tubeSeen ? vcTube().slice(0, 7) : []; return vcShow('results'), { ok: true }; }
          vcShow('results', { needLogin: !signed, recLoading: signed });
          if (signed) vcLater(1500, () => { vc.last.items = vcTube().slice(4).map(x => Object.assign({}, x, { id: 'r' + x.id, name: T('Рекомендация {n}', { n: x.id.slice(4) }) })); vcShow('results'); });
        } else vcFind('youtube');
      }
      else if (action === 'open') { vc.tubeSeen = true; vcShow('opening', { at: d.i }); vcLater(1800, () => { vcShow('results', { at: d.i }); emit('notify', T('В демо-режиме воспроизведение недоступно')); }); }
      else if (action === 'stopOpening') { vc.seq++; vcShow('results', { at: d.at }); }
      else if (action === 'update') { vc.busy = { name: 'youtube', step: 'check', pct: null }; emit('stats', stats()); setTimeout(() => { vc.busy = null; emit('stats', stats()); }, 3000); }
      else if (action === 'model') {      // демо: «загрузка» модели за несколько секунд
        const step = pct => { vc.busy = pct > 100 ? null : { name: 'model', id: d.id, step: 'download', pct }; if (pct > 100) { vc.models.active = d.id; vc.models.have.add(d.id); } else vcLater(700, () => step(pct + 20)); emit('stats', stats()); };
        vc.seq++; step(0);
      }
      else if (action === 'modelRemove') vc.models.have.delete(d.id);
      else if (action === 'status') return { ok: true, installed: true, ready: true, youtube: true, device: 'G20S PRO', errors: {}, running: vc.busy, modelError: null,
        models: [['parakeet3', 'Parakeet TDT 0.6B v3', ['ru', 'de', 'en'], 488, 'NVIDIA, CC BY 4.0'], ['gigaam3', 'GigaAM v3', ['ru'], 170, 'Sber, MIT'],
          ['fastconformer-de', 'FastConformer German', ['de'], 108, 'NVIDIA, CC BY 4.0'], ['parakeet2', 'Parakeet TDT 0.6B v2', ['en'], 482, 'NVIDIA, CC BY 4.0']]
          .map(m => ({ id: m[0], name: m[1], langs: m[2], size: m[3], license: m[4], active: vc.models.active === m[0], installed: vc.models.have.has(m[0]) })),
        components: { model: { version: 'parakeet3-2026-12-25' }, stt: { version: '2.0.4' }, youtube: { version: '2026.12.12' } } };
      // Аккаунт Google для YouTube (voice/ytlogin.py): через 6 с «вход выполнен» (на сервере — окно входа Google)
      else if (action === 'account') return { ok: true, signedIn: !!vc.yt, name: vc.yt || '' };
      else if (action === 'loginStart') { vc.ytAt = Date.now(); return { ok: true }; }
      else if (action === 'loginPoll') { if (Date.now() - vc.ytAt < 6000) return { ok: true, state: 'wait' }; vc.yt = T('Домашний'); return { ok: true, state: 'ok', name: vc.yt }; }
      else if (action === 'logout') vc.yt = '';
      return { ok: true };
    };
    function stats() {
      st.cpu = Math.max(4, Math.min(92, Math.round(st.cpu + (Math.random() - 0.5) * 14)));
      st.ram = Math.max(2.4, Math.min(5.5, +(st.ram + (Math.random() - 0.5) * 0.12).toFixed(2)));
      const f = st.fault, lan = f !== 'lan', inet = f !== 'inet' && f !== 'lan';
      const full = f === 'full';
      const en = energy();
      return {
        cpu: st.cpu, cpuTemp: f === 'crit' ? 87 : (f === 'hot' ? 78 : Math.round(38 + st.cpu * 0.32)),
        ram: { used: (f === 'ram' ? 14.4 : st.ram) * 2 ** 30, total: 16 * 2 ** 30 },
        sys: { used: (full ? 106 : 21) * 2 ** 30, total: 128 * 2 ** 30 },
        storage: raidInfo().arrays.length ? { kind: 'mdadm', name: 'md0', used: (full || f === 'raidfull' ? 884 : 576) * 2 ** 30, total: 931 * 2 ** 30, ok: !raidInfo().arrays[0].degraded && !raidInfo().media_offline, stopped: raidInfo().media_offline, devices: raidInfo().arrays[0].active, devicesTotal: raidInfo().arrays[0].raid_disks } : { kind: 'none' },
        lan: { up: lan, wireless: f === 'wifi', speed: f === 'wifi' ? null : 1000, ip: lan ? '192.168.1.20' : null },
        inet,
        wifi: wifiState(),
        bt: btState(),
        raid: raidHint(),
        smart: smartState(),
        tipiIp: f === 'tipiip' ? { state: 'failed', old: '192.168.1.110', new: '192.168.1.20', error: 'not_applied' } : null,
        backup: { configured: !!bk.config, notify: !bk.config ? 'none' : bk.config.notify.url ? 'on' : bk.config.notify.ever ? 'off' : 'none', blocked: false, failed: false, missed: f === 'missed' ? Math.floor(Date.now() / 864e5) * 86400 + 7200 : null, busy: null },
        shares: shrHint(),
        files: flHint(),
        voice: { ready: true, running: vc.busy, errors: f === 'voicefail' ? { model: 'check' } : {} },
        stores: { count: stor.list.length + bk.clouds.length, libs: stor.libs.length, problems: 0, conflicts: cfCount('storage'), added: stor.added,
          waiting: stor.libs.filter(l => (stor.add[l.id] || {}).phase === 'error').map(l => ({ id: l.id, name: l.name, error: stor.add[l.id].error })) },
        energy: en,
        vpn: f === 'vpnlogin' || !st.logged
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
    const demoLogin = { state: 'idle', polls: 0, at: 0 };
    // Демо выходов: картинка на HDMI 1, звук на HDMI 2 (ресивер)
    const out = { picture: ['HDMI-A-1'], audio: 'out:HDMI-A-2', prev: null };
    const outSnap = () => {
      const rows = [
        { id: 'out:HDMI-A-1', connector: 'HDMI-A-1', kind: 'hdmi', label: 'HDMI 1 · LG TV', w: 3840, h: 2160, hz: 60, audioOk: true },
        { id: 'out:HDMI-A-2', connector: 'HDMI-A-2', kind: 'hdmi', label: 'HDMI 2 · Denon AVR', w: 1920, h: 1080, hz: 60, audioOk: true },
        { id: 'sink:bluez_output.demo', kind: 'bt', label: T('Наушники Bluetooth'), picture: null, audioOk: true },
        { id: 'sink:spdif', kind: 'spdif', label: 'S/PDIF', picture: null, audioOk: true },
        { id: 'sink:analog', kind: 'analog', label: T('Линейный выход'), picture: null, audioOk: true },
        // разъёмы, к которым ничего не подключено, — внизу списка, без переключателей
        { id: 'out:HDMI-A-3', kind: 'hdmi', label: 'HDMI 3', picture: null, audioOk: false, absent: true },
        { id: 'out:DP-1', kind: 'dp', label: 'DisplayPort 1', picture: null, audioOk: false, absent: true }
      ].map(r => Object.assign(r, { picture: r.connector ? out.picture.includes(r.connector) : null, audio: r.id === out.audio }));
      return { ok: true, sway: true, rows, picture: out.picture.slice(), main: rows.find(r => r.connector === out.picture[0]).label, pending: !!out.prev };
    };
    // Broadlink и свои устройства (демо)
    const ir = { seq: 0, custom: [], devices: { tv: {}, monitor: {}, receiver: {} }, wait: null, timer: null };
    const irState = () => ({ ok: true, installed: true, host: '192.168.1.57', devices: JSON.parse(JSON.stringify(ir.devices)), custom: ir.custom.map(c => Object.assign({}, c)) });
    // Устройства (devices.py, devnames.py): как на новом сервере — заведён только монитор
    const SYS = { tv: ['Телевизор', 'tv'], monitor: ['Монитор', 'tv'], receiver: ['Ресивер', 'av'] };
    const devs = { list: ['monitor'], names: {}, types: {}, out: {}, seq: 0 };
    const words = x => String(x || '').toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' ').trim();
    const devItem = id => {
      const own = ir.custom.find(c => c.id === id), type = own ? devs.types[id] : id, sys = own ? '' : SYS[id][0];
      return { id, sys, type, kind: own ? 'ir' : 'cec', own: !!own, listed: devs.list.includes(id), output: devs.out[id] || '',
        icon: own ? (SYS[type] ? SYS[type][1] : 'input') : SYS[id][1], names: devs.names[id] || [] };
    };
    const devListing = () => {
      const ids = ['tv', 'monitor', 'receiver'].concat(ir.custom.map(c => c.id));
      const named = Object.keys(devs.names).filter(id => id.includes(':') && devs.names[id].length)
        .map(id => ({ id, sys: id, type: id.startsWith('bt:') ? 'bt' : 'out', kind: id.startsWith('bt:') ? 'bt' : 'out', own: false, listed: true, output: '', icon: 'speaker', names: devs.names[id] }));
      return { ok: true, devices: ids.map(devItem).concat(named) };
    };
    const badName = (id, name) => {
      const n = words(name);
      if (!n) return { code: 'name_empty' };
      if (['звук', 'сервер', 'все', 'экран', 'vpn', 'устройство'].includes(n)) return { code: 'name_reserved' };
      for (const d of devListing().devices.filter(x => x.listed && x.id !== id)) {
        const taken = d.names.length ? d.names : [d.sys];
        if (taken.some(x => words(T(x)) === n || words(x) === n)) return { code: 'name_dup', owner: taken[0] };
      }
      return null;
    };
    const irCommand = a => ((ir.custom.find(c => c.id === a.device) || ir.devices[a.device] || {}).commands || []).find(c => c.id === a.cmd);
    const irEntry = id => ir.custom.find(c => c.id === id) || ir.devices[id];
    const cmdBad = (a, text) => {
      const n = words(text);
      if (!n) return 'cmd_name';
      return (irEntry(a.device).commands || []).some(c => c.id !== a.cmd && [c.name].concat(c.phrases).some(p => words(p) === n)) ? 'cmd_dup' : '';
    };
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
      tipiIpFix: () => new Promise(res => setTimeout(() => { if (st.fault === 'tipiip') st.fault = 'none'; emit('stats', stats()); res({ ok: true, new: '192.168.1.20' }); }, 1500)),
      // Громкость в демо: шаг 5 %, «без звука» запоминается (на сервере — wpctl, actions.volume)
      voice: a => voice(a.action, a.data || {}),
      settingsCatalog: () => ({ ok: true, items: [
        ['system.tz', 'system', 'Часовой пояс', 'Часы и язык', 'window', ['timezone', 'zeitzone']], ['av.dim', 'av', 'Затемнять после простоя', 'Экран', 'choice', ['гасить экран', 'dimming']],
        ['home.theme', 'home', 'Тема оформления', 'Оформление', 'choice', ['цвет', 'theme']], ['network.wifi', 'network', 'Wi-Fi', 'Настройки', 'window', ['вайфай', 'wlan']]
      ].map(r => ({ id: r[0], tab: r[1], title: r[2], section: r[3], kind: r[4], words: r[5], path: [] })) }),
      volume: a => {
        if (a.action === 'mute') st.muted = !st.muted;
        else if (a.action === 'up') { st.vol = Math.min(100, st.vol + 5); st.muted = false; }
        else if (a.action === 'down') { st.vol = Math.max(0, st.vol - 5); st.muted = false; }
        else if (a.action === 'set') { st.vol = a.value; st.muted = false; }
        else if (a.action === 'silence' || a.action === 'unsilence') st.muted = a.action === 'silence';
        return { ok: true, level: st.vol, muted: st.muted };
      },
      musicKey: () => ({ ok: true }),
      // Broadlink RM4 mini (irblaster.py): в демо пульт находится всегда, кнопка «записывается» за две секунды
      irFind: () => new Promise(res => setTimeout(() => res(irState()), 900)),
      irLearn: () => new Promise(res => { ir.wait = res; ir.timer = setTimeout(() => res(irState()), 2000); }),
      irCancel: () => { clearTimeout(ir.timer); if (ir.wait) ir.wait({ ok: false, code: 'bl_cancel' }); return irState(); },
      irSend: () => ({ ok: true }),
      irSave: a => { const c = ir.custom.find(x => x.id === a.device); Object.assign(c || ir.devices[a.device], { ready: true, mode: a.mode, on: !!a.on }); return irState(); },
      irStatus: () => irState(),
      irCmdCheck: a => { const code = cmdBad(a, a.name); return code ? { ok: false, code } : irState(); },
      irCmdSave: a => {
        const e = irEntry(a.device);
        e.commands = e.commands || [];
        if (a.cmd) Object.assign(irCommand(a), { two: a.two });
        else e.commands.push({ id: 'k' + (++devs.seq), name: a.name, phrases: [], two: a.two, before: false, times: [] });
        return irState();
      },
      irCmdEdit: a => {
        const c = irCommand(a);
        if (a.name != null) { const code = cmdBad(a, a.name); if (code) return { ok: false, code }; c.name = a.name; }
        if (a.phrases) { const code = a.phrases.map(p => cmdBad(a, p)).find(Boolean); if (code) return { ok: false, code }; c.phrases = a.phrases.slice(); }
        if (typeof a.before === 'boolean') c.before = a.before;
        if (a.times) c.times = a.times.slice();
        return irState();
      },
      irCmdRemove: a => { const e = irEntry(a.device); e.commands = e.commands.filter(c => c.id !== a.cmd); return irState(); },
      irCmdSend: () => ({ ok: true }),
      devNames: a => {
        if (a.action === 'find') return { ok: true, device: '' };
        if (a.action === 'set') {
          const bad = a.names.map(n => badName(a.device, n)).find(Boolean);
          if (bad) return Object.assign({ ok: false }, bad);
          devs.names[a.device] = a.names.slice();
          const own = ir.custom.find(c => c.id === a.device);
          if (own) own.name = a.names[0];
        }
        if (a.action === 'add') {
          const bad = badName('', a.name);
          if (bad) return Object.assign({ ok: false }, bad);
          let id = a.type;
          if (!SYS[id] || devs.list.includes(id)) { id = 'c0000000' + (++ir.seq); ir.custom.push({ id, name: a.name, ready: false, mode: '' }); devs.types[id] = a.type; }
          devs.list.push(id);
          devs.names[id] = [a.name];
          return Object.assign(devListing(), { device: id });
        }
        if (a.action === 'remove') {
          devs.list = devs.list.filter(x => x !== a.device);
          ir.custom = ir.custom.filter(c => c.id !== a.device);
          if (ir.devices[a.device]) ir.devices[a.device] = {};
          delete devs.names[a.device]; delete devs.out[a.device];
        }
        if (a.action === 'output') {
          Object.keys(devs.out).forEach(k => { if (devs.out[k] === a.output) delete devs.out[k]; });
          if (a.output) devs.out[a.device] = a.output; else delete devs.out[a.device];
        }
        return devListing();
      },
      // Телевизор, монитор, ресивер (devpower.py): в демо телевизор по CEC, монитор гасится, ресивер не настроен
      devPowerStatus: () => {
        let cfg = {};
        try { cfg = JSON.parse(localStorage.getItem(storeKey) || '{}').devPower || {}; } catch (e) { cfg = {}; }
        const all = { tv: ['cec', ['auto', 'cec', 'dpms', 'none']], monitor: ['dpms', ['auto', 'ddc', 'dpms', 'none']],
          receiver: ['cec', ['auto', 'cec', 'denon', 'yamaha', 'onkyo', 'broadlink', 'none']] };
        all.tv[1].splice(3, 0, 'broadlink'); all.monitor[1].splice(3, 0, 'broadlink');
        const devices = {};
        Object.keys(all).forEach(d => { const m = (cfg[d] || {}).method; const how = m && m !== 'auto' ? m : all[d][0];
          devices[d] = { resolved: how, methods: all[d][1], state: how === 'cec' || how === 'ddc' ? how : ['denon', 'yamaha', 'onkyo'].includes(how) ? 'net' : '' }; });
        return { ok: true, cec: true, ddc: false, outputs: [{ name: 'HDMI-A-1', label: 'HDMI 1 · LG TV' }], devices, broadlink: irState() };
      },
      devPowerToggle: a => {
        const on = !st.powerOn; st.powerOn = on;
        return { ok: true, on, results: a.devices.map(d => ({ ok: true, device: d, method: 'cec', on })) };
      },
      devPower: a => {
        let off = false;   // «Сервер управляет устройствами» выключено — как в devpower.py
        try { off = JSON.parse(localStorage.getItem(storeKey) || '{}').cecControl === false; } catch (e) { off = false; }
        const results = a.devices.map(d => (off && d !== 'monitor' && d !== 'screen'
          ? { ok: false, code: 'disabled', device: d === 'all' ? 'tv' : d }
          : { ok: true, device: d === 'all' ? 'tv' : d, method: d === 'monitor' ? 'dpms' : 'cec', on: a.on }));
        return { ok: results.every(r => r.ok), results };
      },
      closeApps: () => ({ ok: true, closed: 0, left: 0 }),
      stopBackground: () => ({ ok: true }),
      resumeBackground: () => ({ ok: true }),
      vpn: a => {
        if (st.fault === 'vpnlogin' || !st.logged) return { ok: false, error: T('вход в AdGuard VPN не выполнен') };
        st.vpn = !!a.on; if (a.on && a.location) st.loc = String(a.location).toUpperCase();
        setTimeout(() => emit('stats', stats()), 300); return { ok: true };
      },
      // Вход в AdGuard VPN по коду устройства (демо): ссылка и код появляются через секунду, «подтверждение» — через 5 опросов (~10 с, как в артефакте).
      vpnLogin: a => {
        const L = demoLogin;
        if (a.action === 'start') { Object.assign(L, { state: 'starting', polls: 0, at: Date.now() }); }
        else if (a.action === 'cancel') { Object.assign(L, { state: 'cancelled' }); }
        else if (L.state === 'starting' && Date.now() - L.at > 900) L.state = 'waiting';
        else if (L.state === 'waiting' && ++L.polls > 5) { L.state = 'success'; st.logged = true; if (st.fault === 'vpnlogin') st.fault = 'none'; setTimeout(() => emit('stats', stats()), 300); }
        const live = L.state === 'waiting' || L.state === 'success';
        return { ok: L.state !== 'failed', state: L.state, url: live ? 'https://auth.adguard.io/device_code?user_code=K7QM-4TXD' : null,
          code: live ? 'K7QM-4TXD' : null, expires_at: live ? Math.floor(L.at / 1000) + 25 * 60 : null, error: null };
      },
      vpnExclusions: a => vexCall(a),
      vpnLocations: () => new Promise(res => setTimeout(() => res(st.fault === 'vpnlogin' || !st.logged
        ? { ok: false, error: T('вход в AdGuard VPN не выполнен'), locations: [] }
        : { ok: true, locations: demoLocs, premium_hidden: 41 }), 600)),
      wifiList: a => new Promise(res => setTimeout(() => res({ ok: true, iface: 'wlan0', radio: wifi.radio, networks: wifi.radio ? wifiList() : [],
        current: wifi.radio ? wifi.cur : null }), a.rescan ? 900 : 50)),
      wifiConnect: a => new Promise(res => {
        clearTimeout(wifi.timer);
        wifi.done = res;
        wifi.timer = setTimeout(() => {
          wifi.done = null;
          if (a.ssid === 'Nachbar-WLAN') return res({ ok: false, code: 'auth', error: T('неверный пароль или сеть отклонила подключение') });
          wifi.cur = a.ssid; if (!wifi.saved.includes(a.ssid)) wifi.saved.push(a.ssid);
          emit('stats', stats()); res({ ok: true, ssid: a.ssid });
        }, 1600);
      }),
      wifiCancel: () => {
        clearTimeout(wifi.timer);
        if (wifi.done) { wifi.done({ ok: false, code: 'cancelled', error: T('подключение отменено') }); wifi.done = null; }
        return { ok: true };
      },
      wifiForget: a => {
        wifi.saved = wifi.saved.filter(x => x !== a.ssid); if (wifi.cur === a.ssid) wifi.cur = null;
        setTimeout(() => emit('stats', stats()), 100); return { ok: true, removed: 1 };
      },
      wifiRadio: a => { wifi.radio = !!a.on; setTimeout(() => emit('stats', stats()), 100); return { ok: true }; },
      btList: a => new Promise(res => setTimeout(() => {
        if (a.scan && bt.powered) bt.seen = true;
        res({ ok: true, powered: bt.powered, blocked: false, devices: bt.powered ? btDevices() : [] });
      }, a.scan ? 1500 : 50)),
      btConnect: a => {
        if (a.action === 'start') {
          if (bt.job && (bt.job.state === 'working')) return { ok: false, code: 'busy', error: T('уже идёт другое подключение') };
          bt.job = { mac: a.mac, at: Date.now(), state: 'working', res: null };
        } else if (a.action === 'cancel' && bt.job && bt.job.state === 'working') bt.job.state = 'cancelled';
        return btJob();
      },
      btDisconnect: a => { const d = btById(a.mac); if (d) bt.cur = bt.cur.filter(x => x !== d.id); setTimeout(() => emit('stats', stats()), 100); return { ok: true }; },
      btForget: a => { const d = btById(a.mac); if (d) { bt.saved = bt.saved.filter(x => x !== d.id); bt.cur = bt.cur.filter(x => x !== d.id); } setTimeout(() => emit('stats', stats()), 100); return { ok: true }; },
      // Видимость сервера (окно «Bluetooth» открыто): в демо через 6 с Pixel 8 сам просит сопряжения — один раз.
      btVisible: a => {
        clearTimeout(bt.reqTimer);
        if (a.on && bt.powered && !bt.asked) {
          bt.reqTimer = setTimeout(() => { bt.asked = true; emit('btReq', { req: { id: 1, mac: 'DE:MO:00:00:00:08', name: 'Pixel 8', kind: 'phone', type: 'confirm', passkey: '739204' } }); }, 6000);
        }
        return { ok: true, visible: !!a.on && bt.powered, alias: 'slimhub' };
      },
      btAnswer: a => {
        if (a.accept && !btAll.some(d => d.id === 'px')) {
          btAll.push({ id: 'px', mac: 'DE:MO:00:00:00:08', name: 'Pixel 8', kind: 'phone', bat: 64, rssi: -45 });
          bt.saved.push('px'); bt.cur.push('px');
          setTimeout(() => emit('stats', stats()), 100);
        }
        emit('btReq', { req: null });
        return { ok: true };
      },
      btPower: a => { bt.powered = !!a.on; if (!bt.powered) { bt.cur = []; bt.seen = false; } setTimeout(() => emit('stats', stats()), 100); return { ok: true }; },
      backup: a => backup(a.action, a.data || {}),
      storage: a => storage(a.action, a.data || {}),
      shares: a => shares(a.action, a.data || {}),
      files: a => files(a.action, a.data || {}),
      raidInfo: () => raidInfo(),
      raidPlan: a => {
        const ds = raidDisks().filter(d => (a.disks || []).includes(d.name)), n = ds.length, m = Math.min(...ds.map(d => d.size));
        const min = { '1': 2, '5': 3, '6': 4, '10': 4 };
        const levels = ['1', '5', '6', '10'].map(l => {
          const ok = n >= min[l] && (l !== '1' || n <= 4);
          return { level: l, ok, reason: ok ? null : (n < min[l] ? 'too_few_disks' : 'too_many_disks'), min: min[l],
            capacity: ok ? { '1': m, '5': m * (n - 1), '6': m * (n - 2), '10': m * n / 2 }[l] : 0, tolerance: ok ? { '1': n - 1, '5': 1, '6': 2, '10': 1 }[l] : 0 };
        });
        const sizes = ds.map(d => d.size);
        return { ok: true, levels, uneven: n > 0 && (Math.max(...sizes) - m) / Math.max(...sizes) > 0.05, has_data: ds.filter(d => d.has_data.length).map(d => d.name), wasted: sizes.reduce((x, y) => x + y, 0) - m * n };
      },
      raidCreate: a => {
        const cap = a.level === '1' ? 1000 * GB9 : 2000 * GB9;
        if (a.extra) {
          const n = raid.extras.length + 2, name = 'raid' + n;
          raidRun('create', ['wipe', 'array', 'format', 'config', 'initramfs', 'mount'].concat(a.inMedia ? ['stop', 'link', 'docker'] : []), () => {
            raid.arrays = raid.arrays.concat({ name: 'md' + (n - 1), level: 'raid' + a.level, size: cap, raid_disks: a.disks.length, active: a.disks.length, degraded: false, recovering: true, progress: 1, mount: '/srv/' + name, members: a.disks.map(mem) });
            raid.extras = raid.extras.concat({ name, mount: '/srv/' + name, online: true, link: a.inMedia, linked: a.inMedia, used: 2 * GB9, total: cap });
            raid.jf = a.inMedia ? { name, state: 'ok' } : null;
            return { array: 'md' + (n - 1), level: a.level, mount: '/srv/' + name, capacity: cap, disks: a.disks, extra: name, linked: a.inMedia };
          });
          fl.tree[name] = fD('', a.inMedia ? ['movies', 'tv', 'music'].map(x => fD(x, [])) : []);
          return { ok: true };
        }
        raidRun('create', ['wipe', 'array', 'format', 'copy', 'config', 'initramfs', 'stop', 'mount', 'docker'], () => {
          raid.arrays = [{ name: 'md0', level: 'raid' + a.level, size: cap, raid_disks: a.disks.length, active: a.disks.length, degraded: false, recovering: true, progress: 2, mount: '/opt/runtipi/media', members: a.disks.map(mem) }];
          return { array: 'md0', level: a.level, mount: '/opt/runtipi/media', capacity: cap, disks: a.disks };
        });
        return { ok: true };
      },
      raidAdd: a => {
        if (a.disk === 'sdb' && !a.ignoreSmart) return { ok: false, code: 'smart_bad', error: T('диск sdd с признаками износа (SMART: нестабильные сектора)') };
        raidRun('add', ['check', 'clean', 'add'], () => { raid.added = true; return { array: a.array, disk: a.disk }; });
        return { ok: true };
      },
      raidMedia: a => { raidRun('media', ['stop', 'link', 'docker'], () => { const x = raid.extras.find(e => e.name === a.name); x.link = x.linked = a.show; raid.jf = a.show ? { name: a.name, state: 'ok' } : null; return { name: a.name, linked: a.show }; }); return { ok: true }; },
      raidStart: () => { raidRun('start', ['assemble', 'stop', 'mount', 'docker'], () => { st.fault = 'raidnodisk'; return { arrays: ['md0'], mount: '/opt/runtipi/media' }; }); return { ok: true }; },
      raidJob: () => ({ ok: true, job: raid.job }),
      // прогноз для экрана голосового помощника («какая погода завтра»): неделя от сегодняшнего дня
      weatherForecast: a => new Promise(res => setTimeout(() => {
        const f = a && a.units === 'F' ? t => Math.round(t * 9 / 5 + 32) : t => t, day = i => new Date(Date.now() + i * 864e5).toISOString().slice(0, 10);
        const H = [[15, 'cloud', 5, 10], [16, 'cloud', 5, 20], [17, 'rain', 4, 60], [18, 'rain', 4, 70], [19, 'rain', 3, 50], [20, 'cloud', 3, 20],
          [21, 'cloud', 2, 10], [22, 'partly', 2, 0], [23, 'partly', 1, 0], [0, 'clear', 1, 0], [1, 'clear', 0, 0], [2, 'clear', 0, 0]];
        const D = [['cloud', T('облачно'), 1, 5, 40], ['rain', T('дождь'), 2, 6, 80], ['partly', T('переменная облачность'), 0, 4, 10], ['snow', T('снег'), -3, 1, 60],
          ['clear', T('ясно'), -5, 0, 0], ['partly', T('переменная облачность'), -2, 3, 10], ['cloud', T('облачно'), 1, 6, 30]];
        res({ ok: true, city: (a && a.city) || 'Берлин',
          now: { t: f(4), feels: f(1), wind: 5, hum: 82, text: T('облачно'), icon: 'cloud', time: day(0) + 'T14:30' },
          hours: H.map(h => ({ h: String(h[0]).padStart(2, '0'), icon: h[1], t: f(h[2]), p: h[3] })),
          days: D.map((d, i) => ({ date: day(i), icon: d[0], text: d[1], lo: f(d[2]), hi: f(d[3]), p: d[4] })) });
      }, 600)),
      weather: a => { setTimeout(() => { emit('weather', weather(a)); emit('music', demoMusic); }, 200); return { ok: true }; },
      // Дата и время (sysclock.py): пояс браузера, синхронизация включена; ручное время в демо не меняет часы
      clockState: () => Object.assign({ ok: true }, clock),
      clockZones: () => new Promise(res => setTimeout(() => res({ ok: true, zones: [['UTC', '+00:00'], ['Europe/Berlin', '+01:00'], ['Europe/Moscow', '+03:00'],
        ['Asia/Kolkata', '+05:30'], ['America/New_York', '-05:00'], ['America/Argentina/Buenos_Aires', '-03:00'], [clock.tz, '']].filter((z, i, a) => a.findIndex(y => y[0] === z[0]) === i).map(z => ({ id: z[0], offset: z[1] })) }), 300)),
      clockSet: a => {
        if (a.tz) { clock.tz = a.tz; clock.offset = ''; }
        else if ('ntp' in a) { clock.ntp = !!a.ntp; clock.synced = clock.ntp; }
        else if (a.time && clock.ntp) return { ok: false, code: 'ntp_on', error: T('сначала выключите синхронизацию времени по сети') };
        return Object.assign({ ok: true }, clock);
      },
      // Раскладки физической клавиатуры (xkb.py): короткий список вместо xkb-data
      kbCatalog: () => ({ ok: true, max: 4, layouts: kbLayouts, switch: [{ id: 'grp:alt_shift_toggle', name: 'Alt+Shift' }, { id: 'grp:win_space_toggle', name: 'Win+Space' }, { id: 'grp:caps_toggle', name: 'Caps Lock' }] }),
      kbState: () => kbState(),
      kbApply: a => { kb.layouts = a.layouts.map(x => ({ layout: x.layout, variant: x.variant || '' })); kb.switch = [].concat(a.switch || kb.switch).slice(0, 2); return kbState(); },
      setIdle: () => ({ ok: true }),
      pointers: () => ({ ok: true, devices: [{ id: '1d57:ad03:G20S_PRO_Mouse', name: 'G20S PRO Mouse' }, { id: '093a:2510:PixArt_Cherry_USB_Optical_Mouse', name: 'PixArt Cherry USB Optical Mouse' }] }),
      // Выходы (slimhub/outputs): два HDMI (телевизор и ресивер), наушники Bluetooth, S/PDIF, как в артефакте
      outputs: () => outSnap(),
      outputsAudio: a => { out.audio = a.id; return { ok: true }; },
      outputsPicture: a => {
        const pic = (a.picture || []).filter(Boolean);
        if (!pic.length) return { ok: false, error: 'last_picture' };
        if (a.confirm && !out.prev) out.prev = out.picture.slice();
        out.picture = pic;
        return Object.assign({ ok: true }, outSnap());
      },
      outputsConfirm: a => { if (!a.keep && out.prev) out.picture = out.prev; out.prev = null; return { ok: true }; }
    };
    const demoMusic = { title: 'Северный ветер', artist: 'Полустанок', playing: true, cover: '', pos: 60, dur: 222, at: Date.now() / 1000 };
    return {
      saved, handlers, weather,
      // Хуки прототипа (proto/glue.js): вход в VPN и готовые экраны голосового поиска и SlimTube
      logIn() { st.logged = true; emit('stats', stats()); },
      voiceShow(kind) {
        vc.seq++;
        const base = { mode: 'tube', kind: 'youtube', phrase: '', query: '', items: [] };
        const rec = () => vcTube().slice(4).map(x => Object.assign({}, x, { id: 'r' + x.id, name: T('Рекомендация {n}', { n: x.id.slice(4) }) }));
        if (kind === 'recs') { vc.yt = vc.yt || T('Домашний'); vc.last = Object.assign(base, { home: true, view: 'recs', items: rec() }); vcShow('results'); }
        else if (kind === 'recent') { vc.tubeSeen = true; vc.last = Object.assign(base, { home: true, view: 'recent', items: vcTube().slice(0, 7) }); vcShow('results'); }
        else if (kind === 'tube') { vc.last = Object.assign(base, { phrase: T('смешные коты'), query: T('смешные коты'), items: vcTube() }); vcShow('results'); }
        else if (kind === 'none-tube') { vc.last = Object.assign(base, { phrase: T('подводный цирк'), query: T('подводный цирк') }); vcShow('error', { code: 'nothing' }); }
        else if (kind === 'none-yt') { vc.last = { mode: 'search', kind: 'youtube', phrase: T('подводный цирк'), query: T('подводный цирк'), items: [] }; vcShow('error', { code: 'nothing' }); }
        else if (kind === 'none-film') { vc.last = { mode: 'search', kind: 'cinema', phrase: T('подводный цирк'), query: T('подводный цирк'), items: [] }; vcShow('error', { code: 'nothing' }); }
        else if (kind === 'vpn') { vc.last = { mode: 'search' }; vcShow('vpn', { vpn: { on: true, name: T('Германия'), busy: true } }); }
        else if (kind === 'youtube') { vc.last = { mode: 'search', kind: 'youtube', phrase: T('покажи на YouTube смешные коты'), query: T('смешные коты'), items: vcTube() }; vcShow('results'); }
        else if (kind === 'films') { vc.last = { mode: 'search', kind: 'cinema', phrase: T('найди маяк'), query: T('маяк'), items: vcFilms() }; vcShow('results'); emit('voiceImg', { 'jf|m0': vcWall(0), 'jf|m1': vcWall(1) }); }
      },
      setFault(f) {
        if (f === 'raidtwo' && !raid.arrays.length) raid.arrays = [{ name: 'md0', level: 'raid1', size: 1000 * GB9, raid_disks: 2, active: 2, degraded: false, recovering: false, progress: null, eta: null, mount: '/opt/runtipi/media', members: [mem('sda'), mem('sdx')] }];
        if (st.fault === 'jfwait') stor.libs.forEach(l => { if ((stor.add[l.id] || {}).phase === 'error') { l.jf = 'demo'; stor.add[l.id] = { phase: 'done', ts: Date.now() / 1000 }; stor.added = { id: l.id, name: l.name }; } });
        if (f === 'clash') { cf.files = cfSome('files'); cf.storage = cfSome('storage'); } else if (st.fault === 'clash') { cf.files = []; cf.storage = []; }
        st.fault = f; fl.out = false; emit('stats', stats());
        const off = c => (f === 'ctstop' && c.name === 'immich-server') || (f === 'rtdown' && c.app === 'Runtipi');
        emit('containers', { ok: true, runtipiDown: f === 'rtdown', list: containers.map(c => (off(c) ? { name: c.name, app: c.app, state: 'down', uptime: '' } : c)), runtipi });
      }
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
    // Адрес снимка для окна «Файлы»; в демо вместо снимков — обои
    fileUrl: (place, path, px) => (native ? 'slimhub://files/' + [place].concat(path).map(encodeURIComponent).join('/') + '?' + px
      : 'wallpapers/' + ['cinema', 'wave', 'hex'][[...path[path.length - 1]].reduce((s, c) => s + c.charCodeAt(0), 0) % 3] + '.jpg'),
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
