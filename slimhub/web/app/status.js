/* Slimhub — лаунчер. Состояние сервера: показатели, здоровье дисков. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, S, T, DOWN_GRACE, GiB, GREEN, YELLOW, GREY, locale, countryRu, vpnSame, vpnName, VPN_TXT, VPN_COL, num, gb, usedOf, pct, speedText } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({

    // ---------- данные системы ----------
    sysVals() {
      const s = this.state, st = s.stats;
      const bs = p => (10000 / Math.max(p, 1)).toFixed(1) + '%';
      // col — цвет значения: оранжевый с порога предупреждения (80 %, 75 °C), красный выше (90 %, 85 °C)
      const meter = (label, val, p, col) => ({ label: T(label), val, w: p + '%', bs: bs(p), col: col || '#B4C0CC' });
      const pcol = p => (p >= 80 ? YELLOW : null);
      if (!st) {
        return {
          meters: ['Процессор', 'Память', 'Системный диск', 'RAID-хранилище'].map(l => meter(l, '…', 0)),
          statuses: [{ label: T('Подключение'), text: '…', color: GREY }],
          attn: [], raidStatus: '…', raidText: '…', raidColor: GREY, netText: '…', netColor: GREY, vpnText: '…', vpnColor: GREY, vpnSub: '…', vpnShort: '…', vpnBtn: '…', vpnPing: null, vpnShow: false, vpnOn: false, diskText: '…', diskColor: GREY, diskFree: '', raidAttn: false, bkHint: {}
        };
      }
      const cpuVal = st.cpu + ' %' + (st.cpuTemp != null ? ' · ' + st.cpuTemp + ' °C' : '');
      const tc = st.cpuTemp == null ? null : (st.cpuTemp >= 75 ? YELLOW : null);
      const rp = pct(st.ram.used, st.ram.total), sp = pct(st.sys.used, st.sys.total);
      const sto = st.storage || { kind: 'none' };
      const hasSto = sto.kind && sto.kind !== 'none';
      const dp = hasSto ? pct(sto.used, sto.total) : 0;
      const meters = [
        meter('Процессор', cpuVal, st.cpu, tc),
        meter('Память', T('{a} из {b} ГБ', { a: num(st.ram.used / GiB, 1), b: Math.round(st.ram.total / GiB) }), rp, pcol(rp)),
        meter('Системный диск', T('занято {x}', { x: usedOf(st.sys.used, st.sys.total) }), sp, pcol(sp)),
        meter('RAID-хранилище', !hasSto ? T('не найдено') : (sto.used == null ? (sto.total ? T('объём {x}, заполнение неизвестно', { x: gb(sto.total) }) : T('заполнение неизвестно')) : T('занято {x}', { x: usedOf(sto.used, sto.total) })), dp, hasSto && sto.used != null ? pcol(dp) : null)
      ];
      const extras = (st.raid || {}).extras || [];
      extras.forEach(x => { const p = x.total ? pct(x.used, x.total) : 0;
        meters.push({ label: T('Массив {x}', { x: x.name }), val: x.offline ? T('не подключён') : x.total ? T('занято {x}', { x: usedOf(x.used, x.total) }) : '…', w: p + '%', bs: bs(p), col: (x.total && pcol(p)) || '#B4C0CC' }); });
      let raidStatus, raidText, raidColor;
      // Настроен = есть пул ZFS или массив mdadm. Без него это не «в норме» и не проблема: серый «не настроен».
      const rhs = st.raid || {};
      const raidOn = hasSto || rhs.arrays > 0;
      if (sto.stopped || rhs.stopped) { raidStatus = raidText = T('не запущен'); raidColor = YELLOW; }
      else if (rhs.offline) { raidStatus = raidText = T('не подключён'); raidColor = YELLOW; }
      else if (!raidOn) { raidStatus = T('не настроен'); raidText = T('не настроен'); raidColor = GREY; }
      else if (!hasSto) {
        raidStatus = rhs.degraded ? T('деградирован') : T('в норме'); raidText = raidStatus; raidColor = rhs.degraded ? YELLOW : GREEN;
      } else if (sto.ok) {
        // «2 диска», «3 диска», «5 дисков»: число, а не «оба»/«все», чтобы запись подходила для любого числа дисков
        const dn = sto.devicesTotal, dm = dn % 100;
        const disksTxt = (dm >= 11 && dm <= 14) || dn % 10 === 0 || dn % 10 >= 5 ? T('{n} дисков', { n: dn }) : (dn % 10 === 1 ? T('{n} диск', { n: dn }) : T('{n} диска', { n: dn }));
        raidStatus = T('в норме') + ' · ' + (dn ? disksTxt : sto.kind.toUpperCase());
        raidText = T('в норме'); raidColor = GREEN;
      } else {
        raidStatus = T('деградирован') + (sto.devicesTotal ? ' · ' + T('{a} из {b} дисков', { a: sto.devices, b: sto.devicesTotal }) : '');
        raidText = T('деградирован'); raidColor = YELLOW;
      }
      const lan = st.lan && st.lan.up, inet = !!st.inet;
      const vpn = st.vpn || {};
      // Пять состояний службы slimhub-vpn; старый формат {installed, connected} тоже понимаем.
      const vs = vpn.state || (!vpn.installed ? 'not_installed' : (vpn.connected ? 'connected' : 'disconnected'));
      // Где подключены: выбранное место, если программа сообщила его же; иначе — как сообщила программа.
      // Одно место для главного экрана, переключателя и кнопки: подключён — куда на самом деле, иначе — выбранное
      const sel = s.vpnLoc, cur = this.vpnCurrent(vpn), shown = cur || sel;
      const vpnCountry = cur ? countryRu(cur.iso, cur.country) : '';
      const vpnWhere = cur ? vpnName(cur) : '';
      const rh = st.raid || {};
      // Здоровье дисков (служба slimhub-smart); null — контроль не установлен
      const sm = st.smart || null;
      const smartColor = !sm || sm.stale ? GREY : sm.level === 'crit' || sm.level === 'warn' ? YELLOW : sm.level === 'ok' ? GREEN : GREY;
      const smartText = !sm ? '' : sm.stale ? T('нет свежих данных') : sm.level === 'crit' ? T('опасно') : sm.level === 'warn' ? T('внимание') : sm.level === 'ok' ? T('в норме') : T('нет данных');
      // Одна строка на кнопке «Диски и RAID». Что массива нет, уже написано выше, у полосы «RAID-хранилище».
      // Сначала неполадки массива, иначе: здоровье дисков и есть ли свободные.
      const smLevel = sm && !sm.stale ? sm.level : null;
      const health = !sm ? '' : sm.stale ? T('нет свежих данных') : smLevel === 'crit' ? T('опасно') : smLevel === 'warn' ? T('внимание') : smLevel === 'ok' ? T('в норме') : T('нет данных');
      const extraOff = extras.filter(x => x.offline), raidDown = !!(rh.stopped || rh.offline || extraOff.length);
      const diskText = rh.stopped ? T('RAID не запущен') : rh.offline ? T('Медиатека не подключена') : extraOff.length ? T('Массив {x} не подключён', { x: extraOff[0].name }) : rh.rebuilding != null ? T('RAID: перестройка {p} %', { p: Math.round(rh.rebuilding) })
        : rh.degraded ? (rh.replace > 0 ? T('RAID: есть диск для замены') : T('RAID деградирован'))
        : health ? T('Диски: {x}', { x: health }) : T('Диски и RAID');
      const diskFree = !raidDown && rh.rebuilding == null && !rh.degraded && rh.free > 0 ? T('есть свободные') : '';
      const diskColor = raidDown || rh.degraded || rh.rebuilding != null ? YELLOW : smartColor;
      const raidAttn = raidDown || !!(rh.degraded && rh.replace > 0) || !!(sm && sm.level === 'crit');
      // «Требует внимания»: только то, что решается действием пользователя
      const attn = [];
      if (raidDown) attn.push({ title: rh.stopped ? T('Массив RAID не запущен') : rh.offline ? T('Медиатека не подключена') : T('Массив {x} не подключён', { x: extraOff.map(x => x.name).join(', ') }),
        sub: rh.offline ? T('Фото и фильмы недоступны, новые файлы попадают на системный диск.') : T('Файлы на этом массиве недоступны.'), btn: T('Диски и RAID'), act: 'raid' });
      const bh = st.backup || {};
      if (bh.blocked && !bh.busy) attn.push({ title: T('Интернет заблокирован'), sub: T('VPN не подключился после копии.'), btn: T('Резервные копии'), act: 'backup' });
      else {
        const left = window.SlimhubBackup.attention(this, bh);      // прерванные копии и восстановление
        attn.push(...left);
        if (bh.failed && !left.length && !bh.busy) attn.push({ title: T('Копия не удалась'), sub: T('Подробности в окне «Резервные копии».'), btn: T('Резервные копии'), act: 'backup' });
      }
      if (bh.restoreBroken) attn.push({ title: T('Восстановление прервалось'), sub: T('Сервер выключился или произошёл сбой. Запустите восстановление снова.'), btn: T('Резервные копии'), act: 'backup' });
      if (bh.missed && !bh.busy) attn.push({ title: T('Копия не сделана'), sub: T('Сервер был выключен в назначенное время: {x}.', { x: new Date(bh.missed * 1000).toLocaleString(locale(), { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }) }), btn: T('Резервные копии'), act: 'backup' });
      const sth = st.stores || {};
      if (sth.problems) attn.push({ title: T('Хранилище недоступно'), sub: T('Медиатек Фильмотеки без связи: {n}. Фильмы из них не откроются.', { n: sth.problems }), btn: T('Хранилища'), act: 'storage' });
      const wait = sth.waiting || [];
      if (wait.length) attn.push({ title: T('Медиатека ещё не добавлена: {x}', { x: wait.map(x => x.name).join(', ') }), sub: wait[0].error || T('Медиатека ещё не появилась в Jellyfin.'), btn: T('Хранилища'), act: 'storage' });
      const clash = this.cfRun ? 0 : window.SlimhubConflicts.count(this);
      if (clash) attn.push({ title: T('Совпадающие файлы: {n}', { n: clash }), sub: T('При копировании на сервере нашлись другие файлы с такими же именами. Решите, что с ними делать.'), btn: T('Решить'), act: 'conflicts' });
      // Порог включается на отметке, выключается на 5 пунктов ниже: у границы не мигает
      const va = window.SlimhubVoice.attention(this);
      if (va) attn.push(va);
      const was = this.attnOn || (this.attnOn = {});
      const over = (key, v, th) => (was[key] = v != null && (v >= th || (!!was[key] && v >= th - 5)));
      if (!(st.lan && st.lan.up)) attn.push({ title: T('Нет сети'), sub: T('Сервер не видит локальную сеть. Проверьте кабель и роутер.') });
      else if (!st.inet) attn.push({ title: T('Нет интернета'), sub: T('Сеть есть, но выхода в интернет нет. Проверьте роутер и кабель провайдера.') });
      if (rh.degraded && rh.rebuilding == null) {
        const repl = rh.replace > 0;
        attn.push({ title: T('Данные без защиты'), sub: T('Массив работает не на всех дисках.') + ' ' + (repl ? T('Найден новый диск для замены.') : T('Вставьте новый диск.')), btn: repl ? T('Заменить диск') : T('Диски и RAID'), act: 'raid' });
      }
      ((sm && sm.disks) || []).filter(d => d.problems.length).forEach(d => attn.push({
        title: d.level === 'crit' ? T('Диск может выйти из строя') : T('Диск требует внимания'),
        sub: d.model + ' · ' + this.smartRole(d) + ': ' + d.problems.map(p => this.smartProblem(p)).join(', ') + '.', btn: T('Подробнее'), act: 'smart' }));
      if (vs === 'not_logged_in' && !s.vpnNoRemind) attn.push({ title: T('VPN не подключён'), sub: T('Вход в AdGuard VPN не выполнен.'), btn: T('Войти'), act: 'vpn' });
      // Контейнеры: Runtipi не работает — совет перезагрузить сервер; прочие остановленные — открыть список
      // (сам Runtipi сюда не входит). Во время копии и восстановления контейнеры остановлены намеренно.
      const isDown = k => !bh.busy && !!(this.downAt || {})[k] && Date.now() - this.downAt[k] >= DOWN_GRACE;
      const rtDown = isDown('#rt');
      const stopped = ((s.containers && s.containers.ok && s.containers.list) || []).filter(c => c.app !== 'Runtipi' && isDown(c.name));
      if (rtDown) attn.push({ title: T('Runtipi не работает'), sub: T('Приложения сервера могут быть недоступны. Рекомендуем перезагрузить сервер.'), btn: T('Перезагрузка'), act: 'reboot' });
      // Runtipi помнит прежний адрес сервера (slimhub-tipi-ip не смог поставить новый сам)
      const tip = st.tipiIp;
      if (tip && !rtDown) attn.push({ title: T('Runtipi настроен на старый адрес сети'),
        sub: T('Сервер теперь {new}, а Runtipi помнит {old}: ссылки на приложения в Runtipi не открываются.', { new: tip.new || '—', old: tip.old || '—' }), btn: T('Исправить'), act: 'tipiip' });
      if (stopped.length) attn.push({ title: T('Остановлены контейнеры: {n}', { n: stopped.length }), sub: stopped.slice(0, 4).map(c => c.name).join(', ') + (stopped.length > 4 ? ' …' : ''), btn: T('Контейнеры'), act: 'ct' });
      const tcrit = over('tempC', st.cpuTemp, 85), twarn = over('tempW', st.cpuTemp, 75);
      if (tcrit) attn.push({ title: T('Температура процессора близка к критической'), sub: st.cpuTemp + ' °C. ' + T('Снизьте нагрузку и проверьте вентиляцию.') });
      else if (twarn) attn.push({ title: T('Высокая температура процессора'), sub: st.cpuTemp + ' °C. ' + T('Проверьте вентиляцию, не закрывайте корпус.') });
      if (over('ram', rp, 80)) attn.push({ title: T('Мало оперативной памяти'), sub: T('Занято {x}.', { x: usedOf(st.ram.used, st.ram.total) }) + ' ' + T('Остановите ненужные контейнеры.'), btn: T('Контейнеры'), act: 'ct' });
      if (over('sto', hasSto && sto.used != null ? dp : null, 90)) attn.push({ title: T('Хранилище почти заполнено'), sub: T('Занято {x}.', { x: usedOf(sto.used, sto.total) }) + ' ' + T('Освободите место или добавьте диски большего объёма.'), btn: T('Диски и RAID'), act: 'raid' });
      extras.forEach(x => { if (over('x' + x.name, x.total ? pct(x.used, x.total) : null, 90)) attn.push({ title: T('Массив {x} почти заполнен', { x: x.name }), sub: T('Занято {x}.', { x: usedOf(x.used, x.total) }), btn: T('Диски и RAID'), act: 'raid' }); });
      if (over('sys', sp, 80)) attn.push({ title: T('Системный диск почти заполнен'), sub: T('Занято {x}.', { x: usedOf(st.sys.used, st.sys.total) }) + ' ' + T('Удалите ненужное или очистите журналы.') });
      // Одна строка «Подключение»: чем подключён сервер (кабель или Wi-Fi) и что доступно
      const via = st.lan && st.lan.wireless ? 'Wi-Fi' : T('Кабель') + speedText(st.lan && st.lan.speed);
      const statuses = [
        { label: T('Подключение'), text: !lan ? T('нет сети') : via + ' · ' + (inet ? T('интернет есть') : T('только локальная сеть')), color: lan && inet ? GREEN : YELLOW }
      ];
      return {
        meters, statuses, netLink: { wifi: !!(st.lan && st.lan.wireless), title: !lan ? T('нет сети') : via, sub: !lan ? '' : inet ? T('интернет есть') : T('только локальная сеть'), color: lan && inet ? GREEN : YELLOW }, attn, smart: sm, smartColor, smartText, raidStatus, raidText, raidColor, diskText, diskColor, diskFree, raidAttn, bkHint: bh,
        netText: !lan ? T('нет сети') : (!inet ? T('нет интернета') : T('в сети')), netColor: lan && inet ? GREEN : YELLOW,
        vpnText: vs === 'connected' && vpnWhere ? T('подключён') + ' · ' + vpnWhere : (VPN_TXT[vs] ? T(VPN_TXT[vs]) : '…'), vpnColor: VPN_COL[vs] || GREY,
        vpnShort: vs === 'connected' ? (vpnCountry || T('подключён')) : (VPN_TXT[vs] ? T(VPN_TXT[vs]) : '…'),
        vpnBtn: shown ? countryRu(shown.iso, shown.country) + (shown.city ? ' · ' + shown.city : '') : T('Выбрать'),
        // пинг до этого места: свежий из списка мест, если он уже загружен, иначе запомненный при выборе
        vpnPing: shown ? ((s.vpnLocs || []).find(l => vpnSame(l, shown)) || shown).ping : null,
        vpnShow: !!st.vpn && vs !== 'not_installed',   // AdGuard VPN не установлен — его настроек и статуса нигде нет
        vpnSub: vs === 'connected' ? T('Домашняя сеть работает в обход VPN.')
          : vs === 'disconnected' ? T('Домашняя сеть работает в обход VPN.')
          : vs === 'not_logged_in' ? T('Нет входа.')
          : vs === 'not_installed' ? T('Не установлен. Установка: sudo ./install-vpn.sh')
          : (vpn.error || T('Служба VPN не ответила.')),
        vpnOn: !!vpn.connected,
        vpnLogin: vs === 'not_logged_in'
      };
    },

    // ---------- здоровье дисков (SMART) ----------
    openSmart() { this.setState({ smartOpen: true }); },
    // «Требует внимания» → «Исправить»: Runtipi перезапускается с текущим адресом (приложения не трогаются), до двух минут
    fixTipiIp() {
      if (this.tipiFixing) return;
      this.tipiFixing = true;
      this.notify(T('Ставлю в Runtipi текущий адрес сервера…'));
      S.call('tipiIpFix', {}).then(r => {
        this.tipiFixing = false;
        this.notify(r && r.ok ? T('Адрес Runtipi исправлен: {x}', { x: r.new || '' }) : T('Не удалось исправить адрес Runtipi. Перезагрузите сервер.'));
      });
    },
    smartRole(d) { return d.role === 'system' ? T('системный диск') : d.role === 'raid' ? T('диск RAID') : T('другой диск'); },
    smartProblem(p) {
      const text = {
        health_failed: 'самопроверка SMART не пройдена', attr_failing: 'атрибут SMART ниже порога', pending: 'нечитаемые секторы: {n}',
        uncorrectable: 'неисправимые секторы: {n}', reallocated: 'переназначенные секторы: {n}', reported: 'неисправленные ошибки чтения: {n}',
        crc: 'растут ошибки передачи (проверьте кабель)', nvme_warning: 'критическое предупреждение NVMe', spare_low: 'заканчиваются резервные блоки',
        media_errors: 'ошибки носителя: {n}', wear: 'износ: {n} %', temp: 'температура {n} °C', temp_high: 'перегрев: {n} °C'
      }[p.code];
      return text ? T(text, { n: p.value }) : p.code;
    },
    renderSmart() {
      const sm = (this.state.stats || {}).smart || { disks: [], age: 0 };
      const close = () => this.setState({ smartOpen: false });
      const color = l => (l === 'crit' || l === 'warn' ? YELLOW : l === 'ok' ? GREEN : GREY);
      const word = l => l === 'crit' ? T('опасно') : l === 'warn' ? T('внимание') : l === 'ok' ? T('в норме') : T('нет данных');
      const facts = d => [this.smartRole(d), Math.round(d.size / 1e9) + ' ' + T('ГБ'), d.temp != null ? d.temp + ' °C' : null,
        d.wear != null ? T('износ: {n} %', { n: d.wear }) : null, d.hours != null ? T('наработка: {n} ч', { n: d.hours }) : null,
        d.asleep ? T('спит') : null].filter(Boolean).join(' · ');
      return html`
  <div data-modal="smartOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Здоровье дисков')} onClick=${e => e.stopPropagation()} style="width: min(640px, calc(100% - 64px)); max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Здоровье дисков')}</span>
      <span style=${'font-size: 14px; color: ' + (sm.stale ? '#FFE600' : '#8B98A7')}>${T('Проверено {n} мин назад', { n: Math.round(sm.age / 60) })}</span>
      ${sm.disks.map(d => html`
        <div style="display: flex; flex-direction: column; gap: 4px; padding: 14px 18px; border-radius: 12px; border: 1px solid rgba(255,255,255,.08); font-size: 15px">
          <span style="display: flex; justify-content: space-between; gap: 12px"><span style="font-weight: 600">${d.model}</span><span style=${'color: ' + color(d.level)}>● ${word(d.level)}</span></span>
          <span style="font-size: 13px; font-weight: 400; color: #8B98A7">${facts(d)}</span>
          ${d.problems.length ? html`<span style=${'font-size: 13px; font-weight: 400; color: ' + color(d.level)}>${d.problems.map(p => this.smartProblem(p)).join(', ')}</span>` : null}
        </div>`)}
      <div data-nav-row style="display: flex; justify-content: flex-end"><button class="btn" data-autofocus="true" onClick=${close}>${T('Закрыть')}</button></div>
    </div>
  </div>`;
    },
  });
})();
