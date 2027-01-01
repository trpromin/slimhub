/* Настройки → Система → «Slimhub»: проверить, установить и откатить релиз.
 * Команда лаунчера update (slimhub/updatectl.py): ставит помощник slimhub-update от root, только подписанные релизы.
 * app — компонент лаунчера; состояние — app.state.upd.
 */
(function () {
  'use strict';
  const { html } = window.htmPreact;
  const S = window.Slimhub;
  const { T } = window.SlimhubI18n;

  const YELLOW = '#FFE600', GREY = '#8B98A7', GREEN = '#4ADE80';
  const STEPS = { download: 'Скачиваю и проверяю…', install: 'Устанавливаю…', restart: 'Перезапускаю…', restore: 'Возвращаю прежнюю версию…' };
  const ERRORS = {
    network: 'Нет связи с GitHub.', signature: 'Подпись релиза не подтверждена. Ничего не изменено.',
    no_key: 'Ключ релизов не задан. Обновите вручную.', no_options: 'Сначала один раз запустите на сервере: sudo ./install.sh',
    no_helper: 'Сначала один раз запустите на сервере: sudo ./install.sh', busy: 'Обновление уже идёт.',
    restored: 'Новая версия не установилась. Прежняя возвращена.', install: 'Установка не завершена. Подробности: /var/lib/slimhub-update/update.log',
    interrupted: 'Обновление прервано. Запустите ещё раз.', failed: 'Не удалось обновить.'
  };
  const call = (action, data) => S.call('update', { action, data: data || {} });
  const put = (app, patch) => app.setState(s => ({ upd: Object.assign({}, s.upd, patch) }));

  // Строки появляются и исчезают: фокус переносим сами, на «Отмена» при вопросе и на «Проверить» после него
  const focus = name => setTimeout(() => { const el = document.querySelector('[data-upd="' + name + '"]'); if (el) el.focus(); }, 50);
  const ask = (app, what) => { put(app, { ask: what }); focus(what ? 'cancel' : 'check'); };

  function take(app, r) {
    if (!r.ok) return put(app, { busy: false, error: r.code || 'failed' });
    const patch = { busy: false, error: null, current: r.current, run: r.run || {}, canRollback: r.canRollback };
    if ('latest' in r) Object.assign(patch, { latest: r.latest, newer: r.newer, checked: true });
    put(app, patch);
    if ((r.run || {}).state === 'running') poll(app);
  }
  let timer = null;
  function poll(app) {
    clearTimeout(timer);
    timer = setTimeout(() => call('status').then(r => take(app, r)), 3000);
  }
  const check = app => { put(app, { busy: true, error: null, ask: null }); call('check').then(r => take(app, r)); };
  function start(app, action, data) {
    put(app, { busy: true, error: null, ask: null });
    focus('check');
    call(action, data).then(r => (r.ok ? call('status').then(x => take(app, x)) : take(app, r)));
  }

  function section(app) {
    const u = app.state.upd;
    if (!u) {                       // первый показ раздела: состояние без обращения в интернет
      setTimeout(() => { if (!app.state.upd) { put(app, {}); call('status').then(r => take(app, r)); } });
      return null;
    }
    const run = u.run || {}, running = run.state === 'running';
    const err = u.error || (run.state === 'failed' ? run.code : null);
    const row = (label, value, color, act, name) => html`<button class="btn" data-nav data-upd=${name || ''} aria-disabled=${u.busy || running ? 'true' : 'false'} onClick=${() => { if (!u.busy && !running) act(); }}
      style="display: flex; justify-content: space-between; align-items: center; gap: 12px">
      <span>${label}</span><span style=${'min-width: 0; text-align: right; color: ' + color}>${value} ›</span></button>`;
    const state = running ? T(STEPS[run.step] || STEPS.download) : u.busy ? '…'
      : u.newer ? T('Доступна {x}', { x: u.latest.version }) : u.checked ? T('Установлена последняя') : (u.current || '');
    return html`<section class="grp"><span class="gh">Slimhub ${u.current || ''}</span>
      ${row(T('Проверить обновления'), state, u.newer ? GREEN : GREY, () => check(app), 'check')}
      ${u.newer && !running && u.ask !== 'install' ? row(T('Обновить Slimhub'), u.latest.version, GREY, () => ask(app, 'install')) : null}
      ${u.canRollback && !running && u.ask !== 'rollback' ? row(T('Вернуть прежнюю версию'), '', GREY, () => ask(app, 'rollback')) : null}
      ${u.ask && !running ? html`<span style="font-size: 13px; line-height: 1.5; color: #8B98A7">${T('Установка занимает несколько минут. Не выключайте сервер.')}</span>
        ${u.ask === 'install' && u.latest.notes ? html`<span style="font-size: 13px; line-height: 1.5; white-space: pre-wrap; max-height: 200px; overflow: auto">${u.latest.notes}</span>` : null}
        <div data-nav-row style="display: flex; gap: 8px">
          <button class="btn" data-nav data-upd="cancel" onClick=${() => ask(app, null)}>${T('Отмена')}</button>
          <button class="btn" data-nav onClick=${() => (u.ask === 'install' ? start(app, 'install', { version: u.latest.version }) : start(app, 'rollback'))}>${T('Продолжить')}</button>
        </div>` : null}
      ${err ? html`<span role="status" style=${'font-size: 13px; line-height: 1.5; color: ' + YELLOW}>${T(ERRORS[err] || ERRORS.failed)}</span>` : null}
      ${run.state === 'done' && run.restart ? html`<span role="status" style=${'font-size: 13px; color: ' + YELLOW}>${T('Обновлено. Перезапустите лаунчер.')}</span>` : null}
    </section>`;
  }

  window.SlimhubUpdate = { section };
})();
