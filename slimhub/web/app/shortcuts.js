/* Slimhub — лаунчер. Ярлыки: приложения Runtipi, добавление, изменение, удаление. Методы компонента App (см. app.js). */
(function () {
  'use strict';
  const { html, I, S, T, isLastOwn, focusEl, autoTile, placeTile } = window.SlimhubUI;

  (window.SlimhubAppParts = window.SlimhubAppParts || []).push({
    // Ярлыки приложений Runtipi: появились в Docker — добавить, пропали больше чем на минуту — убрать
    // (обновление приложения пересоздаёт контейнеры, и на несколько секунд их нет). Сменился порт — обновить адрес.
    // Удалённые пользователем (rtHidden) не возвращаются, пока приложение установлено; после удаления
    // приложения из Runtipi отметка снимается, и при новой установке ярлык появится снова.
    syncRuntipi(d) {
      if (!d || !d.ok || !Array.isArray(d.runtipi)) return;   // Docker недоступен — ничего не трогаем
      const s = this.state, now = Date.now(), GRACE = 60000;
      const byId = new Map(d.runtipi.map(a => ['rt:' + a.urn, a]));
      let tiles = s.tiles, changed = false;
      const added = [];
      tiles = tiles.filter(t => {
        if (!t.rt) return true;
        if (byId.has(t.id)) { delete this.rtMissing[t.id]; return true; }
        const since = this.rtMissing[t.id] || (this.rtMissing[t.id] = now);
        if (now - since < GRACE) return true;
        delete this.rtMissing[t.id]; changed = true;
        return false;
      });
      // сколько установленных приложений каждого вида (одинаковые виды различаются по имени приложения)
      const kinds = {};
      d.runtipi.forEach(a => { const k = I.appIcon(a.id, a.categories); kinds[k] = (kinds[k] || 0) + 1; });
      const auto = a => autoTile(a, kinds[I.appIcon(a.id, a.categories)]);
      tiles = tiles.map(t => {
        const a = t.rt && byId.get(t.id);
        if (!a) return t;
        let n = t;
        if (a.url && t.target !== a.url) n = { ...n, target: a.url };
        // Не правленный вручную ярлык (edited) всегда соответствует приложению: значок, название, подпись.
        // Так обновляются и ярлыки прошлых версий (значок «Приложения», английское описание из магазина).
        if (!t.edited) {
          const f = auto(a);
          if (f.icon !== t.icon || f.name !== t.name || f.sub !== t.sub) n = { ...n, ...f };
        }
        if (n !== t) changed = true;
        return n;
      });
      let ws = this.nextWs();
      for (const [id, a] of byId) {
        if (!a.url || tiles.some(t => t.id === id) || s.rtHidden.includes(id)) continue;
        const t = { id, rt: a.urn, ...auto(a), kind: 'url', mode: 'app', ws: ws++, visible: true, target: a.url };
        tiles = placeTile(tiles, t, a.id);
        added.push(t.name); changed = true;
      }
      // Заготовка приложения, которое уже установлено (его ярлык есть или удалён пользователем), больше не нужна.
      const installed = new Set(d.runtipi.map(a => a.id));
      const before = tiles.length;
      tiles = tiles.filter(t => !(t.ph && installed.has(t.ph) && (tiles.some(x => x.rt && x.rt.split(':')[0] === t.ph) || s.rtHidden.some(h => h.startsWith('rt:' + t.ph + ':')))));
      if (tiles.length !== before) changed = true;
      // отметку «удалён пользователем» снимаем тоже после минуты отсутствия: при обновлении приложения она должна выжить
      const hidden = s.rtHidden.filter(id => {
        if (byId.has(id)) { delete this.rtMissing[id]; return true; }
        const since = this.rtMissing[id] || (this.rtMissing[id] = now);
        if (now - since < GRACE) return true;
        delete this.rtMissing[id];
        return false;
      });
      if (changed || hidden.length !== s.rtHidden.length) {
        this.setState({ ...(changed ? { tiles } : {}), ...(hidden.length !== s.rtHidden.length ? { rtHidden: hidden } : {}) });
      }
      if (added.length) this.notify(added.length === 1 ? T('Добавлен ярлык «{name}»', { name: added[0] }) : T('Добавлены ярлыки: {list}', { list: added.join(', ') }));
    },
    // ---------- окно «Новый ярлык»: программа, веб-адрес, скрытые приложения Runtipi ----------
    openAdd(kind) {
      this.idle = 0;
      this.setState({ addOpen: true, aSel: null, aName: '', aSub: '', aUrl: '', aMode: 'app', aErr: '', ...this.addKindState(kind || 'app') });
    },
    // Список программ закрыт: фокус на поле выбора, Enter (OK на пульте) раскрывает список.
    addKindState(kind) { return { aKind: kind, aIcon: kind === 'url' ? 'link' : 'apps', aSel: null, aName: '', aSub: '', aErr: '', aDrop: false }; },
    // Выбор программы заполняет название, описание и значок (их можно поправить) и закрывает список.
    pickApp(a) { this.setState({ aSel: a.target, aName: a.name, aSub: a.sub || '', aIcon: a.icon || 'apps', aErr: '' }); this.closeDrop(); },
    // Открыть список программ: фокус на выбранную программу, иначе на первую.
    openDrop() {
      this.setState({ aDrop: true }, () => {
        const root = this.modalRoot('addOpen');
        const b = root && (root.querySelector('[data-ddi].on') || root.querySelector('[data-ddi]'));
        if (b) focusEl(b);
      });
    },
    // Закрыть список программ и вернуть фокус на поле выбора (выбранная строка исчезает вместе со списком).
    closeDrop() {
      this.setState({ aDrop: false }, () => {
        const b = this.modalRoot('addOpen') && this.modalRoot('addOpen').querySelector('[data-drop]');
        if (b) focusEl(b);
      });
    },
    // Скрытые приложения Runtipi: установлены, но ярлык удалён пользователем (rtHidden).
    hiddenRuntipi() {
      const d = this.state.containers;
      const list = d && d.ok && Array.isArray(d.runtipi) ? d.runtipi : [];
      return list.filter(a => this.state.rtHidden.includes('rt:' + a.urn));
    },
    restoreRuntipi(a) {
      const id = 'rt:' + a.urn;
      this.setState({ rtHidden: this.state.rtHidden.filter(x => x !== id) });
      setTimeout(() => this.syncRuntipi(this.state.containers), 0);   // ярлык создаётся заново по правилам
      if (!a.url) this.notify(T('«{name}» не запущено — ярлык появится после запуска', { name: a.name }));
      if (this.hiddenRuntipi().length <= 1) this.setState({ addOpen: false });
    },
    addConfirm() {
      const s = this.state, name = s.aName.trim();
      if (s.aKind === 'app' && !s.aSel) return this.setState({ aErr: T('Выберите программу') });
      if (!name) return this.setState({ aErr: T('Введите название') });
      let t;
      if (s.aKind === 'app') {
        t = { id: 'u' + Date.now(), name, sub: s.aSub.trim(), kind: 'app', icon: s.aIcon, ws: this.nextWs(), visible: true, target: s.aSel };
      } else {
        const url = s.aUrl.trim();
        if (!/^https?:\/\/\S+$/.test(url)) return this.setState({ aErr: T('Адрес должен начинаться с http:// или https://') });
        const bws = (S.boot.config && S.boot.config.browserWorkspace) || 2;
        const sub = s.aSub.trim() || (s.aMode === 'app' ? 'Киоск' : 'Вкладка Firefox');
        t = { id: 'u' + Date.now(), name, sub, kind: 'url', mode: s.aMode, icon: s.aIcon, ws: s.aMode === 'app' ? this.nextWs() : bws, visible: true, target: url };
      }
      this.setState({ tiles: placeTile(s.tiles, t, null), addOpen: false });
      this.notify(T('Ярлык «{name}» добавлен', { name }));
    },
    // ---------- окно «Ярлык»: название, описание, значок, способ открытия, удаление ----------
    openTileEdit(id) {
      const t = this.state.tiles.find(x => x.id === id);
      if (!t) return;
      this.setState({ tileEdit: id, eName: T(t.name), eSub: T(t.sub || ''), eIcon: t.icon || 'apps', eMode: t.mode || 'app', eTarget: t.target || '', eErr: '' });
    },
    saveTileEdit() {
      const s = this.state, i = s.tiles.findIndex(x => x.id === s.tileEdit);
      if (i < 0) return this.setState({ tileEdit: null });
      const t = s.tiles[i], name = s.eName.trim();
      if (!name) return this.setState({ eErr: T('Введите название') });
      const p = { name, sub: s.eSub.trim(), icon: s.eIcon, edited: true };   // edited: лаунчер больше не меняет значок и подпись сам
      // Адрес меняется только у своих веб-ярлыков: у приложений Runtipi он приходит из Docker, у заготовок — магазин.
      if (t.kind === 'url' && !t.rt && !t.ph) {
        const url = s.eTarget.trim();
        if (!/^https?:\/\/\S+$/.test(url)) return this.setState({ eErr: T('Адрес должен начинаться с http:// или https://') });
        p.target = url;
      }
      if (t.kind === 'url' && s.eMode !== (t.mode || 'app')) {
        const bws = (S.boot.config && S.boot.config.browserWorkspace) || 2, toKiosk = s.eMode === 'app';
        p.mode = s.eMode;
        p.ws = toKiosk ? (t.ws && t.ws !== bws ? t.ws : this.nextWs()) : bws;   // киоск — свой стол, вкладка — стол Firefox
        // подпись, выставленная лаунчером автоматически, меняется вместе со способом открытия
        if (['Киоск', 'Вкладка Firefox', 'Отдельное окно'].includes(p.sub)) p.sub = toKiosk ? 'Киоск' : 'Вкладка Firefox';
      }
      this.patch(i, p);
      this.setState({ tileEdit: null });
      this.notify(T('Ярлык «{name}» сохранён', { name }));
    },
    move(i, d) {
      const a = [...this.state.tiles], j = i + d;
      if (j < 0 || j >= a.length) return;
      [a[i], a[j]] = [a[j], a[i]];
      this.setState({ tiles: a });
    },
    patch(i, p) { const a = [...this.state.tiles]; a[i] = { ...a[i], ...p }; this.setState({ tiles: a }); },
    // Правая кнопка мыши: изменить выбранный ярлык (окно «Ярлык»).
    editCurrentTile() {
      if (!this.topModal() && this.curTileId) this.openTileEdit(this.curTileId);
    },
    // Удаление ярлыка: открытого в окне «Ярлык» или выбранного на главном экране.
    askDeleteTile() {
      const s = this.state, id = s.tileEdit || (!this.topModal() ? this.curTileId : null);
      if (!id) return this.notify(T('Нечего удалять: выберите ярлык'));
      if (isLastOwn(s.tiles.find(x => x.id === id), s.tiles)) return this.notify(T('Ярлык приложения Slimhub удалить нельзя'));
      this.setState({ confirm: 'delete', confirmArg: id, confirmBack: null });
    },
    // Del на главном экране ярлык не удаляет, а отключает (скрывает): вернуть можно в «Настройки → Ярлыки».
    // Удаляют ярлык только кнопкой «Удалить» в окне «Ярлык» (через меню).
    hideCurrentTile() {
      if (this.state.tileEdit) return this.askDeleteTile();   // в окне «Ярлык» клавиша удаления работает как кнопка «Удалить»
      if (this.topModal()) return;
      const id = this.curTileId, i = this.state.tiles.findIndex(x => x.id === id);
      if (i < 0) return this.notify(T('Нечего отключать: выберите ярлык'));
      const t = this.state.tiles[i];
      this.patch(i, { visible: false });
      this.setState({ ci: 0 });
      this.notify(T('Ярлык «{name}» скрыт', { name: T(t.name) }));
    },
    deleteTile(id) {
      const s = this.state, t = s.tiles.find(x => x.id === id);
      if (isLastOwn(t, s.tiles)) return this.setState({ confirm: null, confirmArg: null, confirmBack: null });
      this.setState({ tiles: s.tiles.filter(x => x.id !== id), confirm: null, confirmArg: null, confirmBack: null, tileEdit: null, ci: 0, ...(t && t.rt ? { rtHidden: [...s.rtHidden, t.id] } : {}) });
      if (t) this.notify(T('Ярлык «{name}» удалён', { name: T(t.name) }));
    },

    // Окно «Ярлык»: название, описание, значок, способ открытия, адрес (свои веб-ярлыки), удаление.
    renderTileEdit() {
      const s = this.state, t = s.tiles.find(x => x.id === s.tileEdit);
      if (!t) return null;
      const close = () => this.setState({ tileEdit: null });
      const save = () => this.saveTileEdit();
      const enter = e => { if (e.key === 'Enter') { e.preventDefault(); save(); } };
      const ico = k => html`<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${(I.tile[k] || I.tile.apps)()}</svg>`;
      const lbl = 'display: flex; flex-direction: column; gap: 6px; font-size: 14px; color: #B4C0CC';
      const isUrl = t.kind === 'url', ownUrl = isUrl && !t.rt && !t.ph;
      const kind = t.ph ? T('Установить') : t.rt ? T('Приложение Runtipi') : isUrl ? T('Веб-адрес') : T('Программа');
      const note = t.ph ? T('Открывает {x} в магазине Runtipi.', { x: T(t.sub || 'приложение') })
        : t.rt ? T('Адрес из Runtipi: {x}', { x: t.target.replace(/^https?:\/\//, '') })
        : !isUrl ? T('Команда: {x}', { x: t.target }) : '';
      const modes = [['app', T('Киоск')], ['tab', T('Вкладка Firefox')]];
      return html`
  <div data-modal="tileEdit" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Ярлык')} onClick=${e => e.stopPropagation()} style="width: 680px; max-height: 680px; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 26px 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <div style="display: flex; align-items: baseline; justify-content: space-between; gap: 12px">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Ярлык')}</span>
        <span style="font-size: 13px; color: #8B98A7">${kind}</span>
      </div>
      ${ownUrl ? html`<label style=${lbl}>${T('Адрес')}<input class="in" value=${s.eTarget} onInput=${e => this.setState({ eTarget: e.target.value, eErr: '' })} onKeyDown=${enter} placeholder="http://localhost:8123"/></label>` : null}
      <div data-nav-row style="display: flex; gap: 12px">
        <label style=${lbl + '; flex: 1'}>${T('Название')}<input class="in" value=${s.eName} maxlength="40" onInput=${e => this.setState({ eName: e.target.value, eErr: '' })} onKeyDown=${enter}/></label>
        <label style=${lbl + '; flex: 1.4'}>${T('Описание')}<input class="in" value=${s.eSub} maxlength="80" onInput=${e => this.setState({ eSub: e.target.value })} onKeyDown=${enter} placeholder=${T('Необязательно')}/></label>
      </div>
      <div style=${lbl}>${T('Значок')}
        <div class="icopick" data-nav-row>${I.tileChoices.map(c => html`<button class=${'ib' + (s.eIcon === c[0] ? ' on' : '')} aria-label=${T('Значок: {x}', { x: T(c[1]) })} aria-pressed=${s.eIcon === c[0] ? 'true' : 'false'} title=${T(c[1])} onClick=${() => this.setState({ eIcon: c[0] })}>${ico(c[0])}</button>`)}</div>
      </div>
      ${isUrl && !t.ph ? html`<div style=${lbl}>${T('Открывать')}
        <div data-nav-row style="display: flex; gap: 8px">${modes.map(m => html`<button class=${'pill' + (s.eMode === m[0] ? ' on' : '')} onClick=${() => this.setState({ eMode: m[0] })}>${m[1]}</button>`)}</div>
      </div>` : null}
      ${note ? html`<span style="font-size: 13px; color: #8B98A7; line-height: 1.5; word-break: break-word">${note}</span>` : null}
      ${s.eErr ? html`<span style="font-size: 13px; color: #FCA5A5">${s.eErr}</span>` : null}
      <div data-nav-row style="display: flex; gap: 10px; align-items: center; justify-content: flex-end; margin-top: 4px">
        ${isLastOwn(t, s.tiles) ? html`<span style="margin-right: auto"></span>` : html`<button class="btn" onClick=${() => this.askDeleteTile()} style="margin-right: auto">${T('Удалить')}</button>`}
        <button class="btn" onClick=${close}>${T('Отмена')}</button>
        <button class="btn" onClick=${save}>${T('Сохранить')}</button>
      </div>
    </div>
  </div>`;
    },

    // Окно «Новый ярлык» — в том же виде, что «Ярлык»: программа из списка, веб-адрес или скрытое приложение Runtipi.
    renderAdd() {
      const s = this.state, k = s.aKind;
      const close = () => this.setState({ addOpen: false });
      const add = () => this.addConfirm();
      const enter = e => { if (e.key === 'Enter') { e.preventDefault(); add(); } };
      const ico = n => html`<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${(I.tile[n] || I.tile.apps)()}</svg>`;
      const lbl = 'display: flex; flex-direction: column; gap: 6px; font-size: 14px; color: #B4C0CC';
      const hidden = this.hiddenRuntipi();
      const kinds = [['app', T('Программа')], ['url', T('Веб-адрес')], ...(hidden.length || k === 'rt' ? [['rt', T('Приложения Runtipi')]] : [])];
      const apps = s.apps, selApp = (apps || []).find(a => a.target === s.aSel);
      const fields = html`
      <div data-nav-row style="display: flex; gap: 12px">
        <label style=${lbl + '; flex: 1'}>${T('Название')}<input class="in" value=${s.aName} maxlength="40" onInput=${e => this.setState({ aName: e.target.value, aErr: '' })} onKeyDown=${enter}/></label>
        <label style=${lbl + '; flex: 1.4'}>${T('Описание')}<input class="in" value=${s.aSub} maxlength="80" onInput=${e => this.setState({ aSub: e.target.value })} onKeyDown=${enter} placeholder=${T('Необязательно')}/></label>
      </div>
      <div style=${lbl}>${T('Значок')}
        <div class="icopick" data-nav-row>${I.tileChoices.map(c => html`<button class=${'ib' + (s.aIcon === c[0] ? ' on' : '')} aria-label=${T('Значок: {x}', { x: T(c[1]) })} aria-pressed=${s.aIcon === c[0] ? 'true' : 'false'} title=${T(c[1])} onClick=${() => this.setState({ aIcon: c[0] })}>${ico(c[0])}</button>`)}</div>
      </div>`;
      return html`
  <div data-modal="addOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Новый ярлык')} onClick=${e => e.stopPropagation()} style="width: 680px; max-height: 680px; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 26px 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Новый ярлык')}</span>
      <div data-nav-row style="display: flex; gap: 8px; flex-wrap: wrap">${kinds.map(m => html`<button class=${'pill' + (k === m[0] ? ' on' : '')} data-autofocus=${k === m[0] ? '' : null} onClick=${() => { if (k !== m[0]) this.setState(this.addKindState(m[0])); }}>${m[1]}</button>`)}</div>

      ${k === 'app' ? html`
        <div style=${lbl}>${T('Программа')}
          <button class="in dd" data-drop aria-haspopup="listbox" aria-expanded=${s.aDrop ? 'true' : 'false'} onClick=${() => (s.aDrop ? this.closeDrop() : this.openDrop())}>
            ${selApp ? html`
              <span style="display: flex; flex: none; color: var(--acc-text)">${ico(selApp.icon || 'apps')}</span>
              <span style="flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #E6EDF3">${selApp.name}</span>
              <span style="flex: none; max-width: 220px; font-size: 13px; color: #8B98A7; font-family: ui-monospace, monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${selApp.sub}</span>`
            : html`<span style="flex: 1; color: #8B98A7">${apps ? T('Выберите программу') : T('Ищу программы…')}</span>`}
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style=${'flex: none; transition: transform .2s; transform: rotate(' + (s.aDrop ? 180 : 0) + 'deg)'}><path d="M6 9l6 6 6-6"/></svg>
          </button>
          ${s.aDrop ? html`<div class="ddlist" role="listbox" aria-label=${T('Программы на сервере')}>
            ${!apps ? html`<span style="font-size: 14px; color: #8B98A7; padding: 8px 10px">${T('Ищу программы…')}</span>` : null}
            ${apps && !apps.length ? html`<span style="font-size: 14px; color: #8B98A7; padding: 8px 10px">${T('Программ нет')}</span>` : null}
            ${(apps || []).map(a => html`<button key=${a.target} data-ddi class=${'ddi' + (s.aSel === a.target ? ' on' : '')} role="option" aria-selected=${s.aSel === a.target ? 'true' : 'false'} onClick=${() => this.pickApp(a)}>
              <span style="display: flex; flex: none">${ico(a.icon || 'apps')}</span>
              <span style="flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${a.name}</span>
              <span style="flex: none; max-width: 220px; font-size: 13px; opacity: .7; font-family: ui-monospace, monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${a.sub}</span>
            </button>`)}
          </div>` : null}
        </div>
        ${fields}
        <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Открывается на отдельном рабочем столе.')}</span>` : null}

      ${k === 'url' ? html`
        <label style=${lbl}>${T('Адрес')}<input class="in" value=${s.aUrl} onInput=${e => this.setState({ aUrl: e.target.value, aErr: '' })} onKeyDown=${enter} placeholder="http://localhost:8123"/></label>
        ${fields}
        <div style=${lbl}>${T('Открывать')}
          <div data-nav-row style="display: flex; gap: 8px">${[['app', T('Киоск')], ['tab', T('Вкладка Firefox')]].map(m => html`<button class=${'pill' + (s.aMode === m[0] ? ' on' : '')} onClick=${() => this.setState({ aMode: m[0] })}>${m[1]}</button>`)}</div>
        </div>
        <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Киоск — отдельное окно без панелей, вкладка — в Firefox.')}</span>` : null}

      ${k === 'rt' ? html`
        <span style="font-size: 13px; color: #8B98A7; line-height: 1.5">${T('Установленные приложения без ярлыка.')}</span>
        <div style="display: flex; flex-direction: column; gap: 8px">
          ${hidden.length ? null : html`<span style="font-size: 14px; color: #8B98A7">${T('Таких приложений нет')}</span>`}
          ${hidden.map(a => { const f = autoTile(a, 1); return html`
            <div key=${a.urn} style="display: flex; align-items: center; gap: 12px; padding: 10px 12px; border: 1px solid rgba(255,255,255,.08); border-radius: 14px">
              <span style="display: flex; color: var(--acc-text)">${ico(f.icon)}</span>
              <span style="flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px"><span style="font-weight: 600">${I.appTitle(a.id, a.name)}</span><span style="font-size: 12px; color: #8B98A7">${T(f.icon === 'apps' ? f.sub : f.name)}${a.url ? '' : ' · ' + T('не запущено')}</span></span>
              <button class="btn" onClick=${() => this.restoreRuntipi(a)}>${T('Вернуть')}</button>
            </div>`; })}
        </div>` : null}

      ${s.aErr ? html`<span style="font-size: 13px; color: #FCA5A5">${s.aErr}</span>` : null}
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 4px">
        <button class="btn" onClick=${close}>${k === 'rt' ? T('Закрыть') : T('Отмена')}</button>
        ${k === 'rt' ? null : html`<button class="btn" onClick=${add}>${T('Добавить')}</button>`}
      </div>
    </div>
  </div>`;
    },
  });
})();
