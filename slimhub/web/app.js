/* Slimhub — ТВ-лаунчер. Перенос прототипа «ТВ-лаунчер медиасервера» из шаблонного формата артефакта
 * (<sc-if>, <sc-for>, {{…}}) в обычный JS на Preact + htm (файлы лежат локально в vendor/).
 * Логика компонента повторяет прототип; условные данные заменены живыми из Python (см. bridge.js).
 */
(function () {
  'use strict';
  const { html, render, Component, I, S, T, DEFAULTS, PERSIST, clone, K, stage, STAGE, THEMES, BUILTIN_BG, NOTE, GREEN, YELLOW, GREY, locale, vpnName, KB_LANGS, wall, tempText, FOCUSABLE, MODIFIER_KEYS, isOwnApp, visibleFocusables, moveLinear, center, nearestTo, moveInModal, focusEl, qrBlock, MODALS, scaleMode: startScaleMode } = window.SlimhubUI;
  // Режим масштаба меняется из настроек «Экран»
  let scaleMode = startScaleMode;

  class App extends Component {
    constructor(props) {
      super(props);
      this.idle = 0;
      const saved = (S.boot && S.boot.settings) || {};
      const base = clone(DEFAULTS);
      PERSIST.forEach(k => { if (saved[k] !== undefined) base[k] = saved[k]; });
      if (!window.SlimhubI18n.languages.some(l => l[0] === base.language)) base.language = '';
      if (!THEMES[base.theme]) base.theme = DEFAULTS.theme;
      if (!window.SlimStage.MODES.includes(base.scaleMode)) base.scaleMode = DEFAULTS.scaleMode;
      if (!['auto', 'always', 'off'].includes(base.osk)) base.osk = DEFAULTS.osk;
      base.keys = K.normalize(base.keys);
      // Прежняя опция «Удержание «Удалить»»: теперь удержание любой выбранной кнопки пульта «Закрыть приложение»
      if (saved.delHold && !base.keys.quit[0] && K.quitKeyOk(base.keys.del[0])) base.keys.quit[0] = base.keys.del[0] || null;
      if (!['menu', 'off', 'none', 'devices'].includes(base.powerKey)) base.powerKey = DEFAULTS.powerKey;
      if (!['none', 'menu'].includes(base.cecPower)) base.cecPower = DEFAULTS.cecPower;
      ['cecRemote', 'cecControl', 'cecInput'].forEach(k => { base[k] = base[k] !== false; });
      base.pointerOff = Array.isArray(base.pointerOff) ? base.pointerOff.filter(x => typeof x === 'string') : [];
      base.keyRepeat = base.keyRepeat !== false;
      if (![300, 500, 800].includes(base.keyRepeatDelay)) base.keyRepeatDelay = DEFAULTS.keyRepeatDelay;
      if (![80, 150, 300].includes(base.keyRepeatRate)) base.keyRepeatRate = DEFAULTS.keyRepeatRate;
      base.kbLayouts = KB_LANGS.map(l => l[0]).filter(c => Array.isArray(base.kbLayouts) && base.kbLayouts.includes(c));
      if (!base.kbLayouts.length) base.kbLayouts = DEFAULTS.kbLayouts.slice();
      if (!(typeof base.energyPrice === 'number' && base.energyPrice >= 0 && base.energyPrice <= 1000)) base.energyPrice = DEFAULTS.energyPrice;
      if (typeof base.energyCurrency !== 'string' || !base.energyCurrency.trim()) base.energyCurrency = DEFAULTS.energyCurrency;
      // Прежние заводские ярлыки отдельных Jellyfin (8096) и Immich (2283) из install.sh: эти приложения теперь
      // ставятся через Runtipi и получают ярлыки сами. Убираем, только если адрес не меняли.
      const OBSOLETE = { im: 'http://localhost:2283', jw: 'http://localhost:8096' };
      base.tiles = (base.tiles || []).filter(t => !(OBSOLETE[t.id] && t.target === OBSOLETE[t.id]));
      // Ярлык «Кинотеатр» прежних версий запускал Jellyfin Desktop (Flatpak). Теперь это «Фильмотека» (slimhub-cinema):
      // заводскую команду меняем и показываем ярлык; свою команду пользователя не трогаем.
      base.tiles = base.tiles.map(t => (t.id === 'jf' && t.target === 'flatpak run org.jellyfin.JellyfinDesktop'
        ? Object.assign({}, t, { target: 'slimhub-cinema', sub: t.sub === 'Jellyfin Desktop' ? 'Jellyfin' : t.sub, visible: true }) : t));
      if (!Array.isArray(base.rtHidden)) base.rtHidden = [];
      // Заготовки (ph) появились в этой версии: установке со своими сохранёнными ярлыками добавляем их один раз
      // в начало списка. Удалённые пользователем после этого не возвращаются (phSeeded).
      if (Array.isArray(saved.tiles) && saved.phSeeded === undefined) {
        const ph = DEFAULTS.tiles.filter(t => t.ph && !base.tiles.some(x => x.id === t.id));
        base.tiles = [...clone(ph), ...base.tiles];
        base.phSeeded = true;
      }
      // Пример AdGuard Home появился позже остальных: добавляем один раз после «Музыки».
      if (Array.isArray(saved.tiles) && saved.agSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'ph-adguard' || /^rt:adguard:/.test(t.rt || ''))) {
          const at = base.tiles.findIndex(t => t.id === 'ph-navidrome');
          // стол — следующий свободный: 10-й мог уже достаться приложению пользователя
          const ag = { ...clone(DEFAULTS.tiles.find(t => t.id === 'ph-adguard')), ws: Math.max(9, ...base.tiles.map(t => t.ws || 0)) + 1 };
          base.tiles.splice(at < 0 ? base.tiles.length : at + 1, 0, ag);
        }
        base.agSeeded = true;
      }
      // Ярлык «Фотографии» (slimhub-photos) появился позже: установке со своими ярлыками добавляем его один раз.
      if (Array.isArray(saved.tiles) && saved.pfSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'pf' || t.target === 'slimhub-photos')) {
          const pf = clone(DEFAULTS.tiles.find(t => t.id === 'pf')), at = base.tiles.findIndex(t => t.id === 'jf');
          base.tiles.splice(at < 0 ? 0 : at + 1, 0, pf);
        }
        base.pfSeeded = true;
      }
      // Ярлык «Музыка» (slimhub-music) — так же, один раз; стол — следующий свободный: 11-й мог достаться другой программе.
      if (Array.isArray(saved.tiles) && saved.muSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'mu' || t.target === 'slimhub-music')) {
          const mu = { ...clone(DEFAULTS.tiles.find(t => t.id === 'mu')), ws: Math.max(10, ...base.tiles.map(t => t.ws || 0)) + 1 };
          const at = base.tiles.findIndex(t => t.id === 'pf' || t.target === 'slimhub-photos');
          base.tiles.splice(at < 0 ? 0 : at + 1, 0, mu);
        }
        base.muSeeded = true;
      }
      // Ярлык «SlimTube» (YouTube в лаунчере) появился позже: добавляем один раз после «Музыки», «Фотографий» или «Кинотеатра».
      if (Array.isArray(saved.tiles) && saved.ytSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'yt' || t.target === 'slimtube')) {
          const yt = clone(DEFAULTS.tiles.find(t => t.id === 'yt'));
          const at = Math.max(base.tiles.findIndex(t => t.id === 'mu'), base.tiles.findIndex(t => t.id === 'pf'), base.tiles.findIndex(t => t.id === 'jf'));
          base.tiles.splice(at < 0 ? 0 : at + 1, 0, yt);
        }
        base.ytSeeded = true;
      }
      // Ярлык «ТВ» (slimhub-tv) — так же, один раз, после «SlimTube»; стол — следующий свободный.
      if (Array.isArray(saved.tiles) && saved.tvSeeded === undefined) {
        if (!base.tiles.some(t => t.id === 'tv' || t.target === 'slimhub-tv')) {
          const tv = { ...clone(DEFAULTS.tiles.find(t => t.id === 'tv')), ws: Math.max(11, ...base.tiles.map(t => t.ws || 0)) + 1 };
          const at = Math.max(base.tiles.findIndex(t => t.id === 'yt'), base.tiles.findIndex(t => t.id === 'mu'), base.tiles.findIndex(t => t.id === 'jf'));
          base.tiles.splice(at < 0 ? 0 : at + 1, 0, tv);
        }
        base.tvSeeded = true;
      }
      // Части Slimhub удалить нельзя, только отключить. Удалённые прежними версиями возвращаются отключёнными:
      // включить — «Настройки → Ярлыки».
      for (const own of DEFAULTS.tiles.filter(isOwnApp)) {
        if (base.tiles.some(t => t.id === own.id || (t.kind === 'app' && t.target === own.target))) continue;
        const ws = base.tiles.some(t => t.ws === own.ws && own.ws > 1) ? Math.max(...base.tiles.map(t => t.ws || 0)) + 1 : own.ws;
        base.tiles = [...base.tiles, { ...clone(own), ws, visible: false }];
      }
      this.state = {
        ...base,
        now: new Date(), openId: null, settings: false, side: false, sideClosing: false, tab: 'status', dimmed: false, preview: false, ci: 0,
        learn: null, osd: null, powerRemote: false,
        powerOpen: false, langOpen: false, kbOpen: false, chOpen: null, cityOpen: false, pwStatus: null,
        // дата и время сервера (sysclock.py): состояние, окно «Часовой пояс» (список и поиск), окно «Дата и время» (поля)
        clock: null, tzOpen: false, tzZones: null, tzErr: '', tzQ: '', timeOpen: false, tmD: '', tmM: '', tmY: '', tmH: '', tmMin: '', tmErr: '', tmBusy: false,
        // окно «Физическая клавиатура» (xkb.py): шаг list | add | variant | switch, выбор, список раскладок, поиск
        hwOpen: false, hwStep: 'list', hw: null, hwCat: null, hwCatLang: '', hwQ: '', hwPick: null, hwErr: '', hwBusy: false,
        // размер сцены в точках (stage.js): ширина и высота полотна для раскладки
        stageW: STAGE.w, stageH: STAGE.h, barTight: false,
        // окно «Новый ярлык»: вид (app — программа, url — веб-адрес, rt — скрытые приложения Runtipi) и поля
        addOpen: false, aKind: 'app', aSel: null, aName: '', aSub: '', aIcon: 'apps', aUrl: '', aMode: 'app', aErr: '', aDrop: false,
        confirm: null, confirmArg: null, confirmBack: null, toasts: [], vpnHelp: false, vpnPick: false, vexOpen: false, vex: null, enOpen: false, enInfo: false, smartOpen: false, keyTest: null, raidOpen: false, raidStep: 'home', raidInfo: null, raidSel: [], raidPlan: null, raidLevel: null, raidErr: '', raidTarget: null, raidForce: false, raidJob: null, raidRec: null, vpnLocs: null, vpnLocsErr: '', vpnPremium: 0, vpnLogin: null, vpnQ: '', setQ: '', setCat: null, ctOpen: false, setClosing: false, ctClosing: false,
        // окно «Сети Wi-Fi»: шаг list | pass | connecting | err, список сетей (null — ещё не получен), выбранная сеть и пароль
        wifiOpen: false, wifiStep: 'list', wifiNets: null, wifiScan: false, wifiRadio: true, wifiCur: null, wifiListErr: '', wifiSel: null, wifiPass: '', wifiErr: '', wifiCode: '',
        // окно «Bluetooth»: шаг list | code | connecting | err, устройства (null — ещё не получены), выбранное, код сопряжения
        btOpen: false, btStep: 'list', btDevs: null, btScan: false, btPower: true, btListErr: '', btSel: null, btErr: '', btPass: null, btConfirm: false,
        btAlias: null, btVisible: false,
        // запрос от устройства, которое само начало сопряжение (bt_agent.py): {id, mac, name, kind, type, passkey}
        btReq: null,
        outData: null, outGuard: null, outConfirm: null, cycleOpen: null, irOpen: null, namesOpen: null, devList: null, devOuts: [],   // Настройки → Изображение и звук
        vcOpen: false, vc: null, vcStatus: null,   // голосовой поиск (voice.js)
        stats: null, containers: null, weather: null, music: null, apps: null, fault: 'none',
        enPriceText: null,   // поле «Цена за 1 кВт·ч», пока его правят (null — показывается energyPrice)
        tileEdit: null, eName: '', eSub: '', eIcon: 'apps', eMode: 'app', eTarget: '', eErr: ''   // окно «Ярлык»
      };
      this.rtMissing = {};   // id ярлыка Runtipi → когда приложение пропало из Docker (мс)
      this.stageRef = null;
      this.focusMem = {};   // окно (или 'main') → { el, pt }: где был фокус, куда вернуть
    }

    // ---------- окна и фокус ----------
    topModal(s = this.state) { return MODALS.find(k => s[k]) || null; }
    modalRoot(name) {
      if (!this.stageRef) return null;
      return name ? this.stageRef.querySelector('[data-modal="' + name + '"]') : this.stageRef;
    }
    // С какого элемента начинать в окне: если в нём выбирают (радио-кнопки, вкладки, «пилюли»), то с выбранного сейчас,
    // иначе с data-autofocus.
    prefEl(root) {
      return root.querySelector('[role="radio"][aria-checked="true"],[role="tab"][aria-selected="true"],.pill.on') || root.querySelector('[data-autofocus]');
    }
    // Фокус в окно name: на запомненный элемент, если исчез — на ближайший к его месту, иначе на первый.
    // Для главного экрана (name = null) только возврат на запомненное: без фокуса там работает карусель.
    restoreFocus(name) {
      const root = this.modalRoot(name);
      if (!root) return;
      const mem = this.focusMem[name || 'main'];
      const els = visibleFocusables(root);
      if (mem && mem.el.isConnected && els.includes(mem.el)) return focusEl(mem.el);
      if (!name) return;
      const pref = els.length ? this.prefEl(root) : null;
      const el = mem ? nearestTo(els, mem.pt) : (pref && els.includes(pref) ? pref : els[0]);
      if (el) focusEl(el);
    }
    onFocusIn(e) {
      // фокус на кнопках вверху/внизу гасит выделенный ярлык — это делает CSS (:has([data-zone]:focus)), по реальному фокусу
      // сетка: выделение следует за фокусом (Tab, мышь, стрелки)
      if (e.target.matches && e.target.matches('[data-nav-index]')) {
        const i = Number(e.target.getAttribute('data-nav-index'));
        if (Number.isFinite(i) && i !== this.state.ci) this.setState({ ci: i });
      }
      const top = this.topModal(), root = this.modalRoot(top);
      if (root && root.contains(e.target) && e.target !== root)
        this.focusMem[top || 'main'] = { el: e.target, pt: center(e.target.getBoundingClientRect()) };
      this.liftSoon();
    }
    // Окно с полем ввода поднимается над экранной клавиатурой (slimhub-osk сообщает высоту событием «osk» — долю высоты
    // экрана) и плавно опускается, когда клавиатура скрыта. Сдвиг — свойство translate: оно не мешает анимации появления
    // окна; время и кривая те же, что у окон. Размеры считаются в единицах сцены (offset*), поэтому масштаб не важен.
    liftSoon() {
      cancelAnimationFrame(this.liftR);
      this.liftR = requestAnimationFrame(() => this.liftModals());
    }
    liftModals() {
      const f = document.activeElement, frac = this.oskFrac || 0;
      const field = f && f.matches && f.matches('input, textarea, [contenteditable="true"]') ? f : null;
      const calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      document.querySelectorAll('[data-modal] [role="dialog"]').forEach(d => {
        let y = 0;
        const ov = d.offsetParent;
        if (field && frac > 0 && ov && d.contains(field)) {
          const r = ov.getBoundingClientRect(), k = r.height / (ov.offsetHeight || 1) || 1;
          const kbTop = (window.innerHeight * (1 - frac) - r.top) / k;   // верх клавиатуры в единицах сцены
          const top = d.offsetTop, bottom = top + d.offsetHeight;
          y = Math.max(Math.min(0, kbTop - 16 - bottom), 16 - top);   // над клавиатурой, но не выше края экрана
        }
        const v = y ? '0 ' + Math.round(y) + 'px' : '';
        if ((d.style.translate || '') === v) return;
        d.style.transition = calm ? 'none' : 'translate .3s cubic-bezier(.2,.8,.2,1)';
        d.style.translate = v;
      });
    }
    // На главном экране снятие фокуса (возврат к ярлыкам) — забыть кнопку, чтобы после окна не вернуться на неё.
    onFocusOut(e) {
      this.liftSoon();
      // Кнопка закрывающегося окна при удалении тоже даёт focusout — её не считаем.
      const t = e.target;
      if (!e.relatedTarget && !this.topModal() && t.isConnected && !t.closest('[data-modal]')) delete this.focusMem.main;
    }
    cancelConfirm() {
      this.setState({ confirm: null, confirmArg: null, confirmBack: null, powerOpen: this.state.confirmBack === 'power' });
    }
    // Home / «Домой»: вернуться на главный экран и поставить фокус на ярлыки. sway забирает клавишу себе
    // (переключает на стол 1), поэтому сюда это приходит событием «home» из D-Bus; в браузере (демо) — обычной клавишей.
    // Home всегда ведёт на главный экран к выбранному (центральному) ярлыку: все окна закрываются сразу и без
    // сохранения, как «Назад». Идущая операция RAID при этом продолжается — окно RAID покажет её, если открыть снова.
    goHome() {
      this.wake();
      clearInterval(this.raidTimer); this.raidTimer = null;
      window.SlimhubBackup.stop(this);   // копирование идёт в помощнике и не прерывается
      window.SlimhubStorage.stop(this);  // подключение и сканирование идут в помощнике и в Jellyfin
      window.SlimhubShares.stop(this);
      window.SlimhubFiles.stop(this);    // начатое копирование файлов продолжается
      if (this.state.vcOpen) window.SlimhubVoice.close(this, true);   // запись, поиск и видео с YouTube останавливаются
      this.stopVpnLogin();
      this.irFrom = '';
      if (this.state.irOpen) this.irClose();
      if (this.state.namesOpen) this.namesClose();
      if (this.state.wifiOpen) this.closeWifi();
      if (this.state.btOpen) this.closeBt();
      delete this.focusMem.main;   // не возвращаться на кнопку вверху/внизу, с которой открывали окно
      this.setState({
        openId: null,   // демо: заглушка приложения
        setQ: '',
        learn: null, powerRemote: false,
        confirm: null, confirmArg: null, confirmBack: null, tileEdit: null, addOpen: false, aDrop: false,
        vcOpen: false, vc: null, vpnHelp: false, vpnLogin: null, vpnPick: false, vexOpen: false, vex: null, enOpen: false, enInfo: false, enPriceText: null, smartOpen: false, raidOpen: false, bkOpen: false, bkAsk: false, stOpen: false, stAsk: false, shOpen: false, usbAsk: null, flAsk: false, flOpen: false, fl: null, cfOpen: false, cf: null, langOpen: false, kbOpen: false, chOpen: null, cityOpen: false, powerOpen: false,
        tzOpen: false, timeOpen: false, hwOpen: false,
        ctOpen: false, ctClosing: false, settings: false, side: false, setClosing: false
      }, () => this.focusTiles());
    }
    focusTiles() {
      const stage = this.stageRef;
      if (!stage) return;
      const ae = document.activeElement;
      // фокус на выбранном ярлыке: в карусели и списке он в центре, в сетке — выделенный (roving tabindex)
      const i = this.ciNow || 0;
      const t = stage.querySelector('[data-tile-index="' + i + '"], [data-nav-index="' + i + '"]');
      if (t) { focusEl(t); return; }
      if (ae && ae.dataset && ae.dataset.zone) { ae.blur(); delete this.focusMem.main; }
    }
    // «Назад» — на уровень ниже. true, если что-то закрыто.
    back() {
      const s = this.state;
      if (s.btReq) { this.btAnswer(false); return true; }   // «Назад» на запросе устройства — отклонить
      if (s.vcOpen) { window.SlimhubVoice.back(this); return true; }
      if (s.learn) { this.setState({ learn: null }); return true; }
      if (s.outConfirm) { this.outConfirmAnswer(false); return true; }   // «Назад» — как «Отмена»: откат
      if (s.confirm) { this.cancelConfirm(); return true; }
      if (s.irOpen) { this.irClose(); return true; }
      if (s.namesOpen) { this.namesBack(); return true; }
      if (s.cycleOpen) { this.setState({ cycleOpen: null }); return true; }
      if (s.tileEdit) { this.setState({ tileEdit: null }); return true; }   // без сохранения
      if (s.addOpen && s.aDrop) { this.closeDrop(); return true; }       // сначала закрыть список программ
      if (s.addOpen) { this.setState({ addOpen: false }); return true; }    // без добавления
      if (s.vpnHelp) { this.closeVpnHelp(); return true; }
      if (s.vpnPick) { this.setState({ vpnPick: false }); return true; }
      if (s.enOpen) { this.cancelEnPrice(); return true; }
      if (s.enInfo) { this.setState({ enInfo: false }); return true; }
      if (s.cityOpen) { this.cancelCity(); return true; }
      if (s.tzOpen) { this.setState({ tzOpen: false }); return true; }
      if (s.timeOpen) { this.setState({ timeOpen: false }); return true; }
      if (s.hwOpen) { this.hwBack(); return true; }
      if (s.chOpen) { this.setState({ chOpen: null }); return true; }
      if (s.kbOpen) { this.setState({ kbOpen: false }); return true; }
      if (s.wifiOpen) { this.wifiBack(); return true; }   // с пароля и ошибки — к списку, со списка — закрыть
      if (s.btOpen) { this.btBack(); return true; }       // с кода, подключения и ошибки — к списку, со списка — закрыть
      if (s.stOpen) { window.SlimhubStorage.back(this); return true; }
      if (s.bkOpen) { window.SlimhubBackup.back(this); return true; }
      if (s.cfOpen) { window.SlimhubConflicts.back(this); return true; }
      if (s.usbAsk || s.flOpen) { window.SlimhubFiles.back(this); return true; }
      if (s.shOpen) { window.SlimhubShares.back(this); return true; }
      if (s.vexOpen) { window.SlimhubVpnEx.back(this); return true; }
      if (s.smartOpen) { this.setState({ smartOpen: false }); return true; }
      if (s.raidOpen) { this.raidBack(); return true; }
      if (s.langOpen) { this.setState({ langOpen: false }); return true; }
      if (s.powerOpen) { this.setState({ powerOpen: false }); return true; }
      if (s.ctOpen) { this.toggleCt(); return true; }
      if (s.side) { this.closeSide(); return true; }
      if (s.settings) {
        if (s.setQ) {   // сначала убрать поиск по настройкам
          this.setState({ setQ: '' }, () => { const el = document.querySelector('[data-ssearch]'); if (el) focusEl(el); });
          return true;
        }
        // Из настроек вкладки «Назад» сначала возвращает к её названию в ряду вкладок, оттуда — закрывает меню
        const dlg = document.querySelector('[data-modal="settings"]'), ae = document.activeElement;
        const tab = dlg && dlg.querySelector('[role="tab"].on');
        if (tab && ae && ae !== tab && dlg.contains(ae) && ae.getAttribute('role') !== 'tab') {
          tab.focus();
          tab.scrollIntoView({ block: 'nearest', inline: 'nearest' });
          const body = dlg.querySelector('.sbody');
          if (body) body.scrollTop = 0;
          return true;
        }
        // из списка разделов — обратно в боковую панель, откуда пришли
        if (this.fromSide) { delete this.focusMem.side; this.setState({ settings: false, side: true }); }
        else this.closeSettings();
        return true;
      }
      if (s.openId) { this.setState({ openId: null }); return true; }
      // главный экран: с кнопок вверху и внизу — обратно к ярлыкам
      const ae = document.activeElement;
      if (ae && ae.dataset && ae.dataset.zone) { this.focusTiles(); return true; }
      return false;
    }

    // ---------- жизненный цикл ----------
    componentDidMount() {
      window.__slimhubApp = this;   // files.js: долгое OK и листание снимков
      window.__slimhubStage = (w, h) => this.setState({ stageW: w, stageH: h });
      this.timer = setInterval(() => {
        this.idle += 1;
        const s = this.state;
        const next = { now: new Date() };
        if (this.musicHolds(s)) { this.idle = 0; if (s.dimmed && !s.preview) next.dimmed = false; }
        else if (s.dimAfter > 0 && this.idle >= s.dimAfter && !s.dimmed && !s.confirm) next.dimmed = true;
        this.setState(next);
      }, 1000);
      S.on('stats', d => {
        // Появился новый диск для замены в деградировавшем RAID — сказать один раз, пока такой диск не пропадёт
        const rp = d && d.raid && d.raid.replace > 0;
        if (rp && !this.raidNotified) this.notify(T('Найден новый диск: его можно добавить в RAID (Настройки → Диски и копии → Диски и RAID)'));
        this.raidNotified = !!rp;
        // Новая проблема с диском — сказать один раз; постоянно она видна в нижней строке и в «Требует внимания»
        const bad = ((d && d.smart && d.smart.disks) || []).flatMap(x => x.problems.map(p => x.name + ':' + p.code));
        const added = d && d.stores && d.stores.added;
        if (added && this.stAdded !== added.id) {
          this.stAdded = added.id;
          if (!this.state.stOpen) this.notify(T('Медиатека «{x}» добавлена в Фильмотеку', { x: added.name }));
        }
        const known = this.smartKnown || new Set();
        if (bad.some(k => !known.has(k))) this.notify(T('Проблема с диском: подробности в Настройки → Диски и копии → Диски и RAID'));
        this.smartKnown = new Set(bad);
        // VPN «подключён», но данные через туннель не идут (служба переподключила и не помогло): сказать один раз,
        // а когда связь вернётся — сообщить об этом
        const dead = !!(d && d.vpn && d.vpn.tunnel === 'dead');
        if (dead && !this.vpnDead) this.notify(T('VPN подключён, но интернета через него нет. Выключите VPN или выберите другое место.'));
        if (!dead && this.vpnDead && d && d.vpn && d.vpn.state === 'connected') this.notify(T('Связь через VPN восстановлена'));
        this.vpnDead = dead;
        this.setState({ stats: d }, () => { window.SlimhubFiles.stats(this, d); this.vpnSync(); });   // USB-диск, копирование; место VPN
        // Список мест VPN нужен и без окна выбора: по нему служебное «FRANKFURT» становится «Германия, Frankfurt»
        if (d && d.vpn && d.vpn.logged_in && !this.vpnLocsAsked) { this.vpnLocsAsked = true; this.loadVpnLocs(); }
      });
      S.on('containers', d => { this.trackDown(d); this.setState({ containers: d }); this.syncRuntipi(d); });
      S.on('weather', d => this.setState({ weather: d }));
      S.on('music', d => this.setState({ music: d }));   // что играет в «Музыке»; null — ничего
      S.on('btReq', d => {
        const r = (d && d.req) || null;
        this.setState({ btReq: r });
        if (r) this.wake();   // запрос пришёл, пока работала заставка или экран был выключен
      });
      S.on('wake', () => this.wake());
      S.on('filePlayed', d => window.SlimhubFiles.played(this, d));   // плеер, запущенный из «Файлов», закрылся
      S.on('voice', d => window.SlimhubVoice.event(this, d));   // голосовой поиск: состояние, громкость, картинки, кнопка
      S.on('voiceLevel', d => window.SlimhubVoice.level(this, d));
      S.on('voiceImg', d => window.SlimhubVoice.images(this, d));
      S.on('voicePlayed', d => window.SlimhubVoice.played(this, d));
      S.on('voiceKey', d => window.SlimhubVoice.press(this, d && d.key));
      S.on('outputs', d => {   // выход подключён или отключён; откат картинки без подтверждения
        this.setState({ outData: d });
        if (d && d.reverted) { this.outConfirmStop(); this.notify(T('Настройки выходов возвращены')); }
      });
      S.on('storages', () => { this.wake(); window.SlimhubStorage.open(this, 'lib'); });   // Фильмотека: «Добавить хранилище»
      S.on('home', () => { if (this.state.keyTest) this.keyTestSeen('Home'); else this.goHome(); });   // Home/«Домой» (sway → D-Bus → лаунчер)
      S.on('notify', d => this.notify(d && d.text ? d.text : String(d)));
      S.on('power', () => { if (this.state.keyTest) this.keyTestSeen('Power'); else this.remotePower(); });   // кнопка питания (sway → D-Bus)
      S.on('tvPower', () => { if (this.state.keyTest) this.keyTestSeen('Power'); else this.tvPower(); });   // питание на пульте ТВ (CEC)
      S.on('osk', d => { this.oskFrac = (d && d.h) || 0; this.liftSoon(); });   // высота экранной клавиатуры (slimhub-osk → D-Bus)
      // Клавишу Menu окно забирает до WebKit (app.py, on_key_capture) и присылает сюда: так же, как нажатую в странице.
      S.on('menukey', () => this.onKey({ key: 'ContextMenu', code: 'ContextMenu', keyCode: 93, repeat: false, target: document.activeElement || document.body, preventDefault() {}, stopPropagation() {} }));
      this.onKeyBound = e => this.onKey(e);
      this.wakeBound = () => this.wake();
      document.addEventListener('keydown', this.onKeyBound);
      this.onKeyUpBound = e => { if (this.isOkKey(e)) this.vpnOkUp(e); };   // удержание OK в окне «Страна VPN»
      document.addEventListener('keyup', this.onKeyUpBound);
      this.onFocusInBound = e => this.onFocusIn(e);
      document.addEventListener('focusin', this.onFocusInBound);
      this.onFocusOutBound = e => this.onFocusOut(e);
      document.addEventListener('focusout', this.onFocusOutBound);
      // Кнопка «Назад» мыши и аэромыши-пульта (button 3).
      this.onMouseBackBound = e => {
        if (e.button !== 3) return;
        e.preventDefault();
        if (e.type === 'mouseup') { this.wake(); this.back(); }
      };
      window.addEventListener('mousedown', this.onMouseBackBound);
      window.addEventListener('mouseup', this.onMouseBackBound);
      // Нажатая мышью кнопка получает фокус — от неё и продолжают стрелки (WebKit на части платформ кнопки
      // по клику не фокусирует, и стрелка пошла бы от прежнего, давно покинутого элемента).
      this.onPointerFocusBound = e => {
        if (e.button !== 0) return;
        const el = e.target.closest && e.target.closest(FOCUSABLE);
        if (el && el !== document.activeElement && this.stageRef && this.stageRef.contains(el)) el.focus({ preventScroll: true });
      };
      window.addEventListener('pointerdown', this.onPointerFocusBound);
      window.addEventListener('pointermove', this.wakeBound, { passive: true });
      window.addEventListener('pointerdown', this.wakeBound, { passive: true });
      // Клик мышью в пустое место главного экрана снимает фокус с кнопки вверху/внизу: WebKitGTK сам его не снимает,
      // и стрелки продолжали бы ходить по кнопкам, а выделенный ярлык оставался погашенным.
      this.onPointerEmptyBound = e => {
        if (e.button !== 0 || this.topModal()) return;
        const ae = document.activeElement;
        if (!ae || !ae.dataset || !ae.dataset.zone) return;
        if (e.target.closest && e.target.closest('button,input,a,[tabindex]')) return;
        ae.blur(); delete this.focusMem.main;
      };
      window.addEventListener('pointerdown', this.onPointerEmptyBound);
      window.addEventListener('focus', this.wakeBound);
      S.call('setIdle', { screenOff: this.state.screenOff });
      this.syncPreload();
      window.SlimhubVoice.sync(this);
      this.refreshWeather();
      this.weatherTimer = setInterval(() => this.refreshWeather(), 30 * 60 * 1000);
    }
    componentWillUnmount() {
      clearInterval(this.timer); clearInterval(this.weatherTimer); clearInterval(this.raidTimer); clearInterval(this.bkTimer); clearInterval(this.vpnLoginTimer);
      clearTimeout(this.pv); clearTimeout(this.saveT); clearTimeout(this.wT); clearTimeout(this.preT);
      if (this.state.keyTest) this.closeKeyTest();
      document.removeEventListener('keydown', this.onKeyBound);
      document.removeEventListener('keyup', this.onKeyUpBound);
      document.removeEventListener('focusin', this.onFocusInBound);
      document.removeEventListener('focusout', this.onFocusOutBound);
      window.removeEventListener('mousedown', this.onMouseBackBound);
      window.removeEventListener('mouseup', this.onMouseBackBound);
      window.removeEventListener('pointerdown', this.onPointerFocusBound);
      window.removeEventListener('pointerdown', this.onPointerEmptyBound);
    }
    componentDidUpdate(prev, prevState) {
      const s = this.state;
      if (this.oskFrac) this.liftSoon();   // окно могло открыться или смениться, пока клавиатура на экране
      if (PERSIST.some(k => prevState[k] !== s[k])) {
        clearTimeout(this.saveT);
        this.saveT = setTimeout(() => {
          const out = {};
          PERSIST.forEach(k => { out[k] = this.state[k]; });
          S.call('saveSettings', out).then(r => {
            if (r && r.ok === false) this.notify(T('Настройки не сохранены: {err}', { err: r.error }));
            else if (r && r.quit && r.quit.ok === false && r.quit.error) this.notify(T('Закрыть приложение') + ': ' + r.quit.error);   // привязка кнопки пульта в sway не прошла
            else if (r && r.cec && r.cec.ok === false) this.notify('HDMI-CEC: ' + r.cec.error);
          });
        }, 400);
      }
      // Полные подписи нижней строки не помещаются в одну строку — переходим на короткие (меряем скрытую полную копию)
      if (this.barRef && this.barProbe) {
        const tight = this.barProbe.offsetWidth > this.barRef.clientWidth;
        if (tight !== !!s.barTight) this.setState({ barTight: tight });
      }
      if (prevState.screenOff !== s.screenOff) S.call('setIdle', { screenOff: s.screenOff });
      if (this.musicHolds(prevState) && !this.musicHolds(s)) S.call('setIdle', { screenOff: s.screenOff, restart: true });
      if (prevState.preload !== s.preload || prevState.tiles !== s.tiles) {
        clearTimeout(this.preT);
        this.preT = setTimeout(() => this.syncPreload(), 1500);
      }
      if (prevState.tiles !== s.tiles || prevState.language !== s.language) window.SlimhubVoice.sync(this);
      if (prevState.scaleMode !== s.scaleMode) { scaleMode = s.scaleMode; fit(); }
      if (prevState.city !== s.city || prevState.units !== s.units) {
        clearTimeout(this.wT);
        this.wT = setTimeout(() => this.refreshWeather(), prevState.city !== s.city ? 1500 : 100);
      }
      // Фокус для пульта и клавиатуры. Открылось окно поверх — первая кнопка нового окна (сразу, без задержки,
      // чтобы Enter не попал в кнопку под окном). Закрылось — фокус туда, где он был в окне ниже.
      // Фокус потерян внутри окна (кнопка исчезла, сменилась вкладка) — на ближайшую к прежнему месту.
      const prevTop = this.topModal(prevState), top = this.topModal();
      MODALS.forEach(k => { if (prevState[k] && !s[k]) delete this.focusMem[k]; });   // закрытое окно забывает фокус
      if (prevTop !== top) {
        if (top && (!prevTop || MODALS.indexOf(top) < MODALS.indexOf(prevTop))) {
          delete this.focusMem[top];
          // первая кнопка окна или его главное поле (data-autofocus: адрес, выбор программы)
          const root = this.modalRoot(top), els = root ? visibleFocusables(root) : [];
          const pref = root && this.prefEl(root);
          if (pref && els.includes(pref)) focusEl(pref);
          else if (els.length) focusEl(els[0]);
        } else this.restoreFocus(top);
      } else if (top) {
        const root = this.modalRoot(top), ae = document.activeElement;
        if (root && !(ae && ae !== root && root.contains(ae))) this.restoreFocus(top);
      }
      // мастер RAID: на каждом шаге фокус сразу на кнопке продолжения
      if (s.raidOpen && prevState.raidOpen && s.raidStep !== prevState.raidStep) this.raidFocus();
      // Настройки → Пульт и ввод: список указателей для «Аэромышь» (при каждом открытии вкладки)
      if (s.settings && s.tab === 'input' && !(prevState.settings && prevState.tab === 'input')) { this.ptrLoad(); window.SlimhubVoice.load(this); }
      if (s.settings && s.tab === 'system' && !(prevState.settings && prevState.tab === 'system')) window.SlimhubVoice.load(this);
      // Настройки → Система: часы сервера; Пульт и ввод: выбранные раскладки физической клавиатуры
      if (s.settings && s.tab === 'system' && !(prevState.settings && prevState.tab === 'system')) this.clockLoad();
      if (s.settings && s.tab === 'input' && !(prevState.settings && prevState.tab === 'input')) { this.hwLoad(); this.pwLoad(); this.namesLoad(); }
      // Настройки → Изображение и звук: список выходов, пока вкладка открыта — раз в 4 с (Bluetooth подключили, выход звука сменился)
      const outOn = !!(s.settings && s.tab === 'av');
      if (outOn && !this.outTimer) { this.outLoad(); this.pwLoad(); this.outTimer = setInterval(() => this.outLoad(), 4000); }
      if (!outOn && this.outTimer) { clearInterval(this.outTimer); this.outTimer = null; }
      // окно «Новый ярлык» → «Программа»: список установленных программ (один раз за запуск лаунчера)
      if (s.addOpen && s.aKind === 'app' && !(prevState.addOpen && prevState.aKind === 'app') && !s.apps) this.loadApps();
    }

    refreshWeather() {
      const s = this.state;
      if (!s.city || !s.city.trim()) return;
      S.call('weather', { city: s.city.trim(), units: s.units });
    }
    // Переключатель языка (Настройки → Система → «Язык интерфейса», окно выбора): интерфейс перерисовывается сразу, язык сохраняется в settings.json,
    // ядро Python переключает свои сообщения и название погоды.
    setLang(code) {
      this.setState({ langOpen: false });
      if (code === window.SlimhubI18n.lang && this.state.language === code) return;
      window.SlimhubI18n.set(code);
      // названия избранных мест VPN для быстрого меню (оно вне лаунчера и стран не переводит) — на новом языке
      this.setState(s => ({ language: code, vpnFav: (s.vpnFav || []).map(f => ({ ...f, label: vpnName(f) })) }));
      S.call('setLanguage', { language: code }).then(() => this.refreshWeather());
      this.notify(T('Язык: {name}', { name: (window.SlimhubI18n.languages.find(l => l[0] === code) || [code, code])[1] }));
    }
    loadApps() {
      S.call('listApps', {}).then(r => this.setState({ apps: r && r.ok ? r.apps : [] }));
    }

    // ---------- действия из прототипа ----------
    // «Не гасить экран при воспроизведении музыки»
    musicHolds(s) { return !!(s.keepScreenMusic && s.music && s.music.playing); }
    wake() { this.idle = 0; if (this.state.dimmed && !this.state.preview) this.setState({ dimmed: false }); }
    openSettings(tab) {
      const fromSide = this.state.side || (this.state.settings && this.fromSide);
      this.fromSide = !!fromSide;
      delete this.focusMem.settings;
      this.setState({ setQ: '', side: false, sideClosing: false, settings: true, tab, ctOpen: false, ctClosing: false });
    }
    closeSide() {
      if (!this.state.side || this.state.sideClosing) return;
      delete this.focusMem.main;
      this.setState({ sideClosing: true });
      setTimeout(() => {
        if (!this.state.sideClosing) return;      // за это время открыли настройки
        this.setState({ side: false, sideClosing: false }, () => { const m = this.topModal(); if (!m || m === 'ctOpen') this.focusTiles(); });
      }, 300);
    }
    // Из списка разделов — к первому пункту открытого раздела
    enterSection() {
      const root = this.modalRoot('settings'), col = root && root.querySelector('[data-col="c0"]');
      const el = col && visibleFocusables(col)[0];
      if (el) focusEl(el);
    }
    closeSettings() {
      this.closeSide();
      if (!this.state.settings || this.state.setClosing) return;
      this.setState({ setClosing: true, setQ: '' });
      setTimeout(() => {
        delete this.focusMem.main;   // не возвращаться на кнопку настроек: фокус — на ярлыки
        this.setState({ settings: false, setClosing: false }, () => this.focusTiles());
      }, 300);
    }
    toggleCt() {
      if (this.state.ctClosing) return;
      if (!this.state.ctOpen) {
        if (this.state.settings || this.state.side) this.closeSettings();   // список открывается на главном экране, а не поверх настроек
        return this.setState({ ctOpen: true });
      }
      this.setState({ ctClosing: true });
      setTimeout(() => this.setState({ ctOpen: false, ctClosing: false }), 300);
    }
    // Когда контейнер (или весь Runtipi, ключ '#rt') впервые увиден остановленным. Предупреждение — только через
    // DOWN_GRACE: при загрузке сервера и обновлении приложений контейнеры ненадолго останавливаются сами.
    trackDown(d) {
      const now = Date.now(), was = this.downAt || {}, at = {};
      if (d && d.runtipiDown) at['#rt'] = was['#rt'] || now;
      ((d && d.ok && d.list) || []).filter(c => c.state === 'down').forEach(c => { at[c.name] = was[c.name] || now; });
      this.downAt = at;
    }
    notify(text) {
      const id = (this.toastId = (this.toastId || 0) + 1);
      let list = this.state.toasts;
      let slot = [0, 1, 2, 3].find(k => !list.some(t => t.slot === k));
      if (slot === undefined) { slot = list[0].slot; list = list.slice(1); }
      this.setState({ toasts: [...list, { id, text, out: false, slot }] });
      setTimeout(() => this.setState({ toasts: this.state.toasts.map(t => (t.id === id ? { ...t, out: true } : t)) }), 3500);
      setTimeout(() => this.setState({ toasts: this.state.toasts.filter(t => t.id !== id) }), 3900);
    }
    openTile(id) {
      const t = this.state.tiles.find(x => x.id === id);
      if (!t) return;
      if (t.kind === 'app' && t.target === 'slimtube') return window.SlimhubVoice.tube(this);   // экран в самом лаунчере
      if (!S.native) { this.setState({ openId: id }); return; }  // демо: экран-заглушка из прототипа
      const browserWs = (S.boot.config && S.boot.config.browserWorkspace) || 2;
      S.call('open', { tile: t, browserWorkspace: browserWs }).then(r => {
        if (!r || !r.ok) this.notify(T('Не удалось открыть «{name}»: {err}', { name: T(t.name), err: (r && r.error) || T('ошибка') }));
      });
    }
    // Улучшение быстродействия: уровень и ярлыки главного экрана — ядру (preload.py решает, что готовить заранее).
    syncPreload() {
      if (!S.native) return;
      const tiles = this.state.tiles.filter(t => t.visible !== false)
        .map(t => ({ id: t.id, name: T(t.name), kind: t.kind, mode: t.mode, target: t.target, ws: t.ws, ph: t.ph || null }));
      S.call('preload', { level: this.state.preload, tiles });
    }
    nextWs() { return Math.max(3, ...this.state.tiles.map(t => t.ws || 0)) + 1; }
    // Сохранить настройки сразу, не дожидаясь отложенной записи (400 мс после последнего изменения).
    flushSettings() {
      clearTimeout(this.saveT);
      const out = {};
      PERSIST.forEach(k => { out[k] = this.state[k]; });
      return S.call('saveSettings', out);
    }
    // Выключение, перезагрузка, перезапуск: экран завершения не меньше двух секунд, под ним идёт подготовка,
    // команда питания уходит после неё (подробнее в splash.js).
    power(action) {
      this.setState({ confirm: null });
      this.closeSettings();
      const fail = r => this.notify(T('Не выполнено: {err}', { err: (r && r.error) || T('ошибка') }));
      const sp = window.SlimhubSplash;
      if (!sp) {
        S.call('power', { action }).then(r => { if (!r || !r.ok) fail(r); else if (r.demo) this.notify(T('Готово (в демо-режиме ничего не выполняется)')); });
        return;
      }
      sp.exit(action, {
        tasks: [
          () => this.flushSettings(),
          () => (action === 'relaunch' ? null : S.call('closeApps', {})),   // при перезапуске приложения остаются работать
          () => S.call('stopBackground', {})
        ],
        final: () => S.call('power', { action }),
        onFail: () => { S.call('resumeBackground', {}); S.call('setIdle', { screenOff: this.state.screenOff }); }
      }).then(r => { if (!r || !r.ok) fail(r); });
    }

    isOkKey(e) { const a = K.actionOf(this.state.keys, e); return e.key === 'Enter' || e.key === ' ' || a === 'ok' || a === 'mouseL'; }

    onKey(e) {
      // Из sway кнопки приходят событиями (Home, питание, Menu) и мимо перехвата окна проверки
      if (this.state.keyTest) { e.preventDefault(); if (!e.repeat) this.keyTestSeen(K.norm(e.key)); return; }
      const s = this.state;
      // Затемнённый экран, а музыка играет или на паузе: ↑ ↓ и кнопки громкости — громкость, ← → и перемотка — трек,
      // OK и «Пуск/пауза» — пауза и пуск. Затемнение остаётся; остальные кнопки снимают его, как обычно.
      if (s.dimmed && !s.preview && s.music && !s.confirm) {
        const da = K.actionOf(s.keys, e), dm = { volUp: 'up', up: 'up', volDown: 'down', down: 'down' };
        const dn = { left: 'prev', rewind: 'prev', right: 'next', forward: 'next', ok: 'toggle', play: 'toggle' };
        // Мультимедийные кнопки пульта — всегда, даже если в «Пульт и ввод» им назначено другое: G20S шлёт на перемотках
        // «следующий/предыдущий трек», на Play — «пуск» или «пауза»
        const MEDIA = { MediaPlayPause: 'toggle', MediaPlay: 'toggle', MediaPause: 'toggle', MediaStop: 'toggle', MediaTrackNext: 'next', MediaFastForward: 'next',
          MediaTrackPrevious: 'prev', MediaRewind: 'prev' };
        const mk = MEDIA[e.key] || dn[da];
        if (dm[da] || mk) {
          e.preventDefault(); this.idle = 0;
          // Мультимедийную кнопку в программе уже принял лаунчер (app.py, on_key_capture): второй раз не слать,
          // иначе пауза тут же снимается, а трек перескакивает через один
          const taken = S.native && MEDIA[e.key];
          if (!e.repeat || dm[da]) { if (dm[da]) this.volume(dm[da]); else if (!taken) S.call('musicKey', { action: mk }); }
          return;
        }
      }
      // Затемнение снимается первым нажатием, но само нажатие не теряется: стрелка сразу работает.
      this.wake();
      const inInput = e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA');
      // Окно назначения кнопки: следующая нажатая кнопка становится выбранной.
      // Стрелки и OK не назначаются: в этом окне они ходят по кнопкам («Отмена», «Стандартная», «Убрать»).
      if (s.learn && !K.RESERVED.includes(e.key)) {
        e.preventDefault();
        if (!e.repeat && !MODIFIER_KEYS.has(e.key)) this.assignKey(s.learn, K.norm(e.key));
        return;
      }
      // Буквы и знаки в полях ввода — это текст, а не кнопки управления.
      // (Backspace и Delete стирают символы, даже если их назначили на действие)
      if (inInput && (e.key.length === 1 || e.key === 'Backspace' || e.key === 'Delete')) return;
      const act = K.actionOf(s.keys, e);
      if (this.isOkKey(e) && this.topModal() === 'vpnPick' && this.vpnOkDown(e)) return;
      // Кнопка питания никогда не выключает сразу: окно «Питание», вопрос или ничего (настройка).
      if (act === 'power') { e.preventDefault(); if (!e.repeat) this.remotePower(); return; }
      // «Закрыть приложение»: удержание закрывает программу (sway, quitkey.py), лаунчер не закрывается. Короткое нажатие
      // доходит и сюда; если у кнопки нет другого действия, оно ничего не делает
      if (act === 'quit') { e.preventDefault(); return; }
      // Esc и кнопки пульта работают как «Назад» везде, и из поля ввода тоже.
      // Backspace стирает символ, а не закрывает окно, пока фокус в поле.
      if (act === 'back' && !(inInput && e.key === 'Backspace')) {
        e.preventDefault();
        if (!e.repeat) this.back();   // удержание клавиши не закрывает все уровни подряд
        return;
      }
      // Home — всегда на главный экран, и из поля ввода тоже: на ТВ sway всё равно забирает клавишу себе (событие «home»)
      if (act === 'home') { e.preventDefault(); this.goHome(); return; }
      if (act === 'menu') {
        e.preventDefault();
        if (e.repeat) return;
        // Повторное нажатие закрывает меню; поверх списка контейнеров — закрыть его; под другими окнами настройки не открываем.
        const t = this.topModal();
        if (t === 'settings' || t === 'side') { this.closeSettings(); return; }
        if (t === 'flOpen' || t === 'flAsk') { window.SlimhubFiles.menu(this); return; }   // действия с файлом
        if (t === 'vcOpen') { window.SlimhubVoice.menu(this); return; }                    // SlimTube: фокус на первую кнопку верхней панели
        if (!t || t === 'ctOpen') this.setState({ side: true, ctOpen: false, ctClosing: false });
        return;
      }
      if (act === 'voice') { e.preventDefault(); if (!e.repeat) window.SlimhubVoice.press(this, K.norm(e.key)); return; }
      if (act === 'containers') {
        e.preventDefault();
        if (e.repeat) return;
        // Открыть список контейнеров; повторное нажатие закрывает; поверх других окон не открываем.
        const t = this.topModal();
        if (!t || t === 'ctOpen') this.toggleCt();
        return;
      }
      if (act === 'volUp' || act === 'volDown' || act === 'mute') { e.preventDefault(); this.volume(act === 'volUp' ? 'up' : act === 'volDown' ? 'down' : 'mute'); return; }
      // Пуск/пауза и перемотка: их ловит плеер Фильмотеки (mpv), здесь они не нужны, но клавишу не гасим.
      if (act === 'play' || act === 'rewind' || act === 'forward') return;
      if (act === 'del') { e.preventDefault(); if (!e.repeat) this.hideCurrentTile(); return; }
      if (act === 'mouseR') { e.preventDefault(); if (!e.repeat) this.editCurrentTile(); return; }
      // Левая кнопка мыши и OK на нестандартной кнопке нажимают то, что в фокусе (Enter и пробел работают сами).
      if ((act === 'mouseL' || act === 'ok') && e.key !== 'Enter' && e.key !== ' ') { e.preventDefault(); if (!e.repeat) this.pressOk(); return; }
      let k = e.key;
      if (act === 'up' || act === 'down' || act === 'left' || act === 'right') {
        k = { up: 'ArrowUp', down: 'ArrowDown', left: 'ArrowLeft', right: 'ArrowRight' }[act];
        if (!inInput && !this.repeatOk(e)) { e.preventDefault(); return; }
      }
      const top = this.topModal(), modal = top && this.modalRoot(top);
      if (modal) {
        const ae = document.activeElement, inside = ae && ae !== modal && modal.contains(ae);
        // Фокус ещё не в окне — сначала перевести его, затем выполнить намеренное движение,
        // чтобы первое нажатие не терялось.
        if (!inside && (k === 'Enter' || k === ' ' || k === 'Tab' || k.startsWith('Arrow'))) {
          e.preventDefault(); this.restoreFocus(top);
          if (k.startsWith('Arrow')) moveInModal(modal, k);
          return;
        }
        if (k === 'Tab') { e.preventDefault(); moveLinear(modal, e.shiftKey ? -1 : 1, true); return; }   // Tab не выходит из окна
        // В поле стрелки двигают курсор; дошёл до края текста — следующее нажатие переходит в соседнее поле или кнопку
        if (inInput && (k === 'ArrowLeft' || k === 'ArrowRight')) {
          const el = e.target, a = el.selectionStart, b = el.selectionEnd;
          const edge = a == null || (a === b && (k === 'ArrowLeft' ? a === 0 : a === el.value.length));
          if (!edge) return;
        }
        if (k.startsWith('Arrow')) { e.preventDefault(); moveInModal(modal, k); }
        return;
      }
      if (s.openId) { if (k === 'Enter') { e.preventDefault(); this.setState({ openId: null }); } return; }

      // главный экран: стрелки — пространственная навигация (nav.js), фокус — единственный источник правды
      if (k.startsWith('Arrow')) { e.preventDefault(); this.navMove(k); return; }
      if (k === 'Enter' || k === ' ') {
        const ae = document.activeElement;
        // кнопки верхней/нижней зоны и ярлыки сетки нажимаются сами (родное click кнопки)
        if (ae && ae.matches && ae.matches('[data-zone],[data-nav-index]')) return;
        e.preventDefault(); if (this.curAct) this.curAct();
      }
    }
    // Повтор стрелки при удержании: настройки «Удержание кнопки» (повтор вкл./выкл., задержка, скорость).
    repeatOk(e) {
      const s = this.state, now = performance.now();
      if (!e.repeat) { this._keyAt = now; this._navAt = now; return true; }
      if (!s.keyRepeat || now - (this._keyAt || 0) < s.keyRepeatDelay || now - (this._navAt || 0) < s.keyRepeatRate) return false;
      this._navAt = now;
      return true;
    }
    // «OK» и левая кнопка мыши с нестандартной кнопки: нажать кнопку в фокусе, на главном экране — выбранный ярлык.
    pressOk() {
      const ae = document.activeElement;
      if (ae && ae !== document.body && this.stageRef && this.stageRef.contains(ae) && typeof ae.click === 'function' && ae.tagName !== 'INPUT') { ae.click(); return; }
      if (!this.topModal() && this.curAct) this.curAct();
    }
    // Кнопка питания: действие выбрано в «Управление → Кнопка выключения». Окно «Питание» и вопрос открываются
    // поверх главного экрана: остальные окна закрываются, как по Home.
    remotePower() {
      const s = this.state;
      this.wake();
      if (s.powerKey === 'none') return;
      if (s.powerKey === 'devices') return this.powerDevices();     // ни меню, ни сервера
      if (s.powerOpen || (s.confirm === 'poweroff')) return;
      this.goHome();
      if (s.powerKey === 'off') this.setState({ confirm: 'poweroff', confirmArg: null, confirmBack: null });
      else this.setState({ powerOpen: true, powerRemote: true });
    }
    powerDevices() {
      if (this.powerBusy) return;       // пока прежняя команда не выполнена, повтор переключил бы обратно
      this.powerBusy = true;
      const done = () => { this.powerBusy = false; };
      return this.flushSettings()       // способ и адрес, только что выбранные в настройках
        .then(() => S.call('devPowerToggle', { devices: this.state.powerDevs }))
        .then(r => this.notify(window.SlimhubVoice.powerText((r && r.results) || [], !!(r && r.on))))
        .then(done, done);
    }
    // Кнопка питания на пульте телевизора: только меню, выключение из него — с обычным подтверждением
    tvPower() {
      const s = this.state;
      this.wake();
      if (s.cecPower !== 'menu' || s.powerOpen || s.confirm === 'poweroff') return;
      this.goHome();
      this.setState({ powerOpen: true, powerRemote: true });
    }
    // Плашка сверху по центру: громкость, звук выключен. pct — шкала (null — без шкалы).
    showOsd(o) {
      this.setState({ osd: o });
      clearTimeout(this.osdT);
      this.osdT = setTimeout(() => this.setState({ osd: null }), 1600);
    }
    // Плашку громкости показывает сам лаунчер (Python, outputs/osd.py) — сверху экрана поверх любой программы,
    // одинаково для кнопок пульта и клавиатуры. Здесь — только ошибка (и плашка в демо в браузере, где Python нет).
    volume(action) {
      S.call('volume', { action }).then(r => {
        if (!r || !r.ok) return this.showOsd({ text: (r && r.error) || T('Громкость недоступна'), pct: null });
        if (!S.native) this.showOsd(r.muted ? { text: T('Звук выключен'), pct: 0 } : { text: T('Громкость {x} %', { x: r.level }), pct: Math.max(0, Math.min(100, r.level)) });
      });
    }
    // Стрелка на главном экране: только по ярлыкам (группа content).
    // Карусель и список — одна ось: вдоль неё листается выбор, поперёк стрелки ничего не делают.
    navMove(key) {
      const stage = this.stageRef, dir = SlimNav.KEYS[key];
      if (!stage || !dir) return;
      const layout = this.state.layout, list = layout === 'list';
      // Верхние кнопки (настройки, питание) достижимы стрелкой ↑ с ярлыков; «Контейнеры» внизу вне навигации.
      const cands = visibleFocusables(stage).filter(el => el.dataset.zone !== 'bottom' && (this.state.navTop || el.dataset.zone !== 'top') && (!el.matches('[data-tile-index]') || el.getAttribute('tabindex') === '0'));
      const cur = stage.querySelector('[data-nav-index].sel, [data-tile-index][tabindex="0"]');
      let ae = document.activeElement;
      // Фокуса нет (клик мышью в пустое место, закрытое окно): ставим его на выбранный ярлык и сразу выполняем движение.
      if (!ae || !cands.includes(ae)) {
        if (!cur) return;
        focusEl(cur); ae = cur;
      }
      if (ae.matches('[data-tile-index]')) {
        const [prev, next] = list ? ['up', 'down'] : ['left', 'right'];
        // В списке ↑ на первом ярлыке (без кольца) выходит к верхним кнопкам, а не упирается в край.
        const atTop = list && this.state.navTop && dir === 'up' && !this.state.loop && (this.ciNow || 0) === 0;
        if (!atTop) {
          if (dir === prev) { this.go(-1); return; }
          if (dir === next) { this.go(1); return; }
        }
      }
      // Стрелки ходят по ярлыкам и верхним кнопкам (настройки, питание): ↑ с ярлыков — на кнопки, ↓ — обратно на
      // выбранный ярлык. К «Контейнерам» внизу — мышь.
      const to = SlimNav.move(ae, cands, dir, {
        group: el => el.dataset.zone || 'content',
        // В списке ярлыки идут по вертикали, а кнопки справа вверху: → ведёт к ним, ← обратно.
        exits: this.state.navTop ? (list ? { content: { up: 'top', right: 'top' }, top: { down: 'content', left: 'content' } } : { content: { up: 'top' }, top: { down: 'content' } }) : {},
        enter: g => (g === 'content' ? cur : g === 'top' ? cands.find(el => el.dataset.zone === 'top') : null)
      });
      if (to) { focusEl(to); return; }
      // Край сетки: → в последнем столбце листает вперёд (на первый столбец того же ряда), ← в первом — назад.
      if (ae.matches('[data-nav-index]') && (dir === 'left' || dir === 'right')) {
        const per = this.gridPer, cols = this.gridCols, total = this.gridTotal, i = Number(ae.getAttribute('data-nav-index'));
        const np = Math.floor(i / per) + (dir === 'right' ? 1 : -1);
        if (np < 0 || np * per >= total) return;
        const row = Math.floor((i % per) / cols), rows = Math.ceil(Math.min(per, total - np * per) / cols);
        this.gridFocus(Math.min(np * per + Math.min(row, rows - 1) * cols + (dir === 'right' ? 0 : cols - 1), total - 1));
      }
    }
    // Листание страниц сетки (галочки, колесо): тот же ярлык на соседней странице, а если его там нет — последний.
    gridPage(d) {
      const per = this.gridPer, total = this.gridTotal, ci = this.ciNow || 0;
      const np = Math.floor(ci / per) + d;
      if (!per || np < 0 || np * per >= total) return false;
      this.idle = 0;
      this.gridFocus(Math.min(np * per + (ci % per), total - 1));
      return true;
    }
    gridFocus(i) {
      this.setState({ ci: i }, () => {
        const el = this.stageRef && this.stageRef.querySelector('[data-nav-index="' + i + '"]');
        if (el) focusEl(el);
      });
    }
    go(d) {
      const s = this.state, cn = this.cn || 1;
      const ci = this.ciNow || 0, j = ci + d;
      if (!s.loop && (j < 0 || j >= cn)) return;
      this.idle = 0;
      // Карусель/список: если фокус был на ярлыке, после сдвига оставляем его на выбранном.
      const fromTile = !!(document.activeElement && document.activeElement.dataset && document.activeElement.dataset.tileIndex !== undefined);
      const next = s.loop ? (j + cn) % cn : j;
      this.setState({ ci: next }, () => {
        if (!fromTile) return;
        const el = this.stageRef && this.stageRef.querySelector('[data-tile-index="' + next + '"]');
        if (el) focusEl(el);
      });
    }

    // Голосовой помощник: фокус на настройку item (catalog.py) в открытой вкладке; окно или список — сразу открыть.
    // Вкладка дорисовывается не сразу (выходы, часы), поэтому элемент ищется несколько раз.
    focusSetting(item) {
      let tries = 0;
      const title = T(item.title), section = item.section ? T(item.section) : '';
      const text = el => (el ? (el.textContent || '').trim() : '');
      const find = col => {
        const els = visibleFocusables(col);
        const row = els.find(el => el.getAttribute('aria-label') === title || text(el.querySelector('span')) === title);
        if (row) return row;
        // переключатель: подпись — в соседней части строки
        for (const span of col.querySelectorAll('span')) {
          if (text(span) !== title || span.classList.contains('gh')) continue;
          for (let box = span.parentElement; box && box !== col && !box.classList.contains('grp'); box = box.parentElement) {
            const near = els.find(el => box.contains(el));
            if (near) return near;
          }
        }
        const head = Array.from(col.querySelectorAll('.gh')).find(g => { const x = text(g.firstChild); return x === title || x === section; });
        return head ? els.find(el => head.parentElement.contains(el)) : null;
      };
      const step = () => {
        if (!this.state.settings || this.state.tab !== item.tab) return;      // человек уже ушёл из раздела
        const root = this.modalRoot('settings'), cols = root ? Array.from(root.querySelectorAll('[data-col^="c"]')) : [], col = cols[0];
        const hit = cols.reduce((found, c) => found || find(c), null);
        const el = hit || (tries >= 15 && col && visibleFocusables(col)[0]);
        if (el) {
          focusEl(el);
          if (hit && (item.kind === 'window' || item.kind === 'choice')) el.click();
          return;
        }
        if (++tries <= 15) setTimeout(step, 120);
      };
      setTimeout(step, 120);
    }

    // Общее окно выбора из нескольких вариантов (параметры строки задаёт choice() в renderSettings).
    renderChoice() {
      const def = (this.chDefs || {})[this.state.chOpen];
      if (!def) return null;
      const close = () => this.setState({ chOpen: null });
      // Крупные карточки с описанием («Поведение экранной клавиатуры»): шире, свободнее, «Отмена» внизу
      if (def.cards) return html`
  <div data-modal="chOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${def.title} onClick=${e => e.stopPropagation()} style=${'width: min(' + (def.width || 560) + 'px, calc(100% - 64px)); max-height: 90%; overflow-y: auto; box-sizing: border-box; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 32px; display: flex; flex-direction: column; gap: 22px; animation: zoom .25s both'}>
      <div style="display: flex; flex-direction: column; gap: 8px">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${def.title}</span>
        ${def.sub ? html`<span style="font-size: 14px; line-height: 1.5; color: #8B98A7">${def.sub}</span>` : null}
      </div>
      <div role="radiogroup" aria-label=${def.title} style="display: flex; flex-direction: column; gap: 12px">
        ${def.items.map(o => { const on = /\bon\b/.test(o.cls); return html`
          <button class="btn" role="radio" aria-checked=${on ? 'true' : 'false'} data-autofocus=${on ? 'true' : null} onClick=${() => { o.pick(); this.setState({ chOpen: null }); }}
            style=${'display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; height: auto; min-height: 76px; padding: 16px 20px;'}>
            <span style="display: flex; flex-direction: column; gap: 6px; text-align: left">
              <span style="font-size: 17px; font-weight: 600">${o.label}</span>
              ${o.desc ? html`<span style="font-size: 14px; font-weight: 400; line-height: 1.5; color: #8B98A7">${o.desc}</span>` : null}
            </span>
          </button>`; })}
      </div>
    </div>
  </div>`;
      return html`
  <div data-modal="chOpen" onClick=${close} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${def.title} onClick=${e => e.stopPropagation()} style=${'width: ' + (def.width ? 'min(' + def.width + 'px, calc(100% - 64px))' : '400px') + '; max-height: 90%; overflow-y: auto;' + (def.checks ? ' box-sizing: border-box;' : '') + ' background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both'}>
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${def.title}</span>
      ${def.checks ? html`<span style="font: 600 12px Inter, sans-serif; letter-spacing: .06em; text-transform: uppercase; color: #8B98A7; margin-top: 4px">${def.checks.main}</span>` : null}
      <div role="radiogroup" aria-label=${def.title} style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px">
        ${def.items.map(o => { const on = /\bon\b/.test(o.cls); return html`
          <button class="btn" role="radio" aria-checked=${on ? 'true' : 'false'} data-autofocus=${on && !o.disabled ? 'true' : null} disabled=${!!o.disabled} onClick=${() => { o.pick(); if (!def.checks) this.setState({ chOpen: null }); }}
            style=${'display: flex; justify-content: space-between; align-items: center; gap: 12px;' + (o.desc ? ' padding-top: 10px; padding-bottom: 10px;' : '') + (o.disabled ? ' opacity: .45;' : '')}>
            <span style="display: flex; flex-direction: column; gap: 3px; text-align: left">
              <span style="display: flex; align-items: center; gap: 10px">${o.swatch ? html`<span class="dot" style=${'background: ' + o.swatch}></span>` : null}${o.label}</span>
              ${o.desc ? html`<span style="font-size: 13px; font-weight: 400; color: #8B98A7">${o.desc}</span>` : null}
            </span>
          </button>`; })}
      </div>
      ${def.checks && def.checks.items.length ? html`
      <span style="font: 600 12px Inter, sans-serif; letter-spacing: .06em; text-transform: uppercase; color: #8B98A7; margin-top: 6px">${def.checks.title}</span>
      <div role="group" aria-label=${def.checks.title} style="display: flex; flex-direction: column; gap: 10px">
        ${def.checks.items.map(o => html`<button class="btn" key=${o.id} role="checkbox" aria-checked=${o.on ? 'true' : 'false'} onClick=${o.toggle} style="display: flex; justify-content: space-between; align-items: center; gap: 12px; flex: none; text-align: left">${o.label}</button>`)}
      </div>` : null}
      ${def.note ? html`<span style="font-size: 13px; color: #8B98A7">${def.note}</span>` : null}
      ${def.checks ? html`<button class="btn" onClick=${close} style="flex: none">${T('Готово')}</button>` : null}
    </div>
  </div>`;
    }

    // ---------- отрисовка ----------
    render() {
      const s = this.state, n = s.now, pad = x => String(x).padStart(2, '0');
      const sys = this.sysVals();
      const wc = wall(n, this.clockTz());   // часы в поясе сервера
      let h = wc.h, ampm = '';
      if (!s.h24) { ampm = h < 12 ? 'AM' : 'PM'; h = h % 12 || 12; }
      const hh = pad(h), mm = pad(wc.mi), ss = pad(wc.s);
      let date;
      try { date = n.toLocaleDateString(locale(), { weekday: 'long', day: 'numeric', month: 'long', ...(wc.tz ? { timeZone: wc.tz } : {}) }); }
      catch (e) { date = n.toLocaleDateString(locale(), { weekday: 'long', day: 'numeric', month: 'long' }); }
      const th = THEMES[s.theme] || THEMES.teal;
      const temp = tempText(s.weather, s.units);
      const w = s.weather;
      const wIcon = (w && w.ok && I.weather[w.icon]) || I.weather.cloud;
      // в виджете — только город: «Саратов, Россия» из настройки показывается как «Саратов»
      const wSub = (s.city.split(',')[0].trim() || '—') + (w ? (w.ok ? ' · ' + w.text : ' · ' + T('нет данных')) : '');
      const sw = on => (on ? 'sw on' : 'sw');
      const mk = (opts, cur, key, msg) => opts.map(o => ({ label: o[1], cls: o[0] === cur ? 'pill on' : 'pill', pick: () => { this.idle = 0; this.setState({ [key]: o[0] }); if (msg && o[0] !== cur) this.notify(msg(o)); } }));
      const icon = (k, size) => html`<svg width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${(I.tile[k] || I.tile.apps)()}</svg>`;
      // Значок плитки; у заготовки приглушён. На заготовке — плашка «Установить» (ibadge).
      const pic = (item, size) => (item.ph ? html`<span style="display: flex; opacity: .5">${icon(item.icon, size)}</span>` : icon(item.icon, size));
      const tsub = t => T(t.sub);
      const ibadge = html`<span class="ibadge">${T('Установить')}</span>`;   // плашка на примерах: программа ещё не установлена

      const vis = s.tiles.filter(t => t.visible);
      const citems = [
        ...vis.map(t => ({ name: T(t.name), sub: tsub(t), icon: t.icon, ph: !!t.ph, act: () => this.openTile(t.id) })),
        ...(s.showAddTile ? [{ name: T('Добавить'), sub: T('новый ярлык'), icon: 'add', act: () => this.openAdd('app') }] : [])
      ];
      const cn = Math.max(citems.length, 1);
      const ci = s.loop ? ((s.ci % cn) + cn) % cn : Math.min(Math.max(s.ci, 0), cn - 1);
      this.cn = cn; this.ciNow = ci; this.curAct = citems[ci] ? citems[ci].act : null; this.curTileId = vis[ci] ? vis[ci].id : null;
      // Сетка: колонки считаются из ширины сцены (поля по 150) и размера плитки (200 + промежуток 28),
      // рядов на странице — из высоты (2 при 720, больше на портретном экране).
      // Строки заданы явно — стрелки ходят по ним, без измерения координат.
      const SW = s.stageW, SH = s.stageH, dy = Math.round((SH - 720) / 2);
      const cols = Math.max(1, Math.floor(((SW - 300) + 28) / (200 + 28)));
      const gridRowsPer = Math.max(2, Math.min(4, 2 + Math.floor((SH - 720) / 200)));
      this.gridCols = cols;
      const gridItems = [
        ...vis.map((t, i) => ({ t, i })),
        ...(s.showAddTile ? [{ add: true, i: vis.length }] : [])
      ];
      const gridRows = [];
      for (let i = 0; i < gridItems.length; i += cols) gridRows.push(gridItems.slice(i, i + cols));
      // Сетка листается страницами по gridRowsPer рядов (8 ярлыков при 4×2); страница — та, где выбранный ярлык.
      const gridPer = cols * gridRowsPer, gridPages = [];
      for (let i = 0; i < gridRows.length; i += gridRowsPer) gridPages.push(gridRows.slice(i, i + gridRowsPer));
      const gp = Math.floor(ci / gridPer);
      this.gridPer = gridPer; this.gridTotal = gridItems.length;
      const carousel = citems.map((c, i) => {
        let off = i - ci;
        if (s.loop) { off = ((off % cn) + cn) % cn; if (off > cn / 2) off -= cn; }
        const a = Math.abs(off);
        return {
          ...c, cur: a === 0, x: off * 250, sc: a === 0 ? 1.15 : (a === 1 ? 0.9 : 0.78),
          op: a === 0 ? 1 : (a === 1 ? 0.85 : (a === 2 ? 0.45 : (a === 3 && s.stageW >= 1600 ? 0.2 : 0))), z: 10 - a, pe: a <= 2 ? 'auto' : 'none',
          y: off * 76, ls: a === 0 ? 1 : (a === 1 ? 0.7 : 0.58), lop: a === 0 ? 1 : (a === 1 ? 0.6 : (a === 2 ? 0.28 : 0)), subOp: a === 0 ? 1 : 0,
          bd: 'solid ' + (a === 0 ? 'var(--acc)' : 'transparent'), bg: a === 0 ? 'rgba(0,0,0,.9)' : 'rgba(0,0,0,.32)',
          click: () => (off === 0 ? c.act() : this.go(off))
        };
      });
      const subVis = s.showSub ? 'visible' : 'hidden';

      // фон
      const customBg = (S.boot.wallpapers || []);
      const cb = customBg.find(x => x.id === s.bg);
      const bgCss = cb ? '#000 url("' + cb.url + '") 50% 50%/cover no-repeat' : (BUILTIN_BG[s.bg] || BUILTIN_BG.dark);
      const isPhoto = ['lines', 'cinema', 'wave', 'hex'].includes(s.bg) || !!cb;

      // подтверждения
      const delT = s.tiles.find(t => t.id === s.confirmArg);
      const conf = {
        cecRemoteOff: [T('Отключить пульт телевизора?'), T('Если другого пульта или клавиатуры нет, вернуть настройку будет нечем.'), T('Отключить'), 'btn'],
        keysReset: [T('Сбросить управление?'), T('Кнопки, повтор при удержании и кнопка питания вернутся к стандартным.'), T('Сбросить'), 'btn'],
        delete: delT && delT.ph
          ? [T('Удалить пример «{name}»?', { name: T(delT.name) }), T('Пример больше не появится.'), T('Удалить'), 'btn']
          : [T('Удалить ярлык «{name}»?', { name: delT ? T(delT.name) : '' }), delT && delT.rt ? T('Приложение в Runtipi останется.') : T('Программа на сервере останется.'), T('Удалить'), 'btn'],
        relaunch: [T('Перезапустить лаунчер?'), T('Открытые приложения продолжат работать.'), T('Перезапустить'), 'btn'],
        reboot: [T('Перезагрузить сервер?'), T('Медиатека, фото и сетевые папки будут недоступны около минуты.'), T('Перезагрузить'), 'btn'],
        poweroff: [T('Выключить сервер?'), T('Медиатека, фото и сетевые папки станут недоступны. Включить снова — кнопкой на корпусе.'), T('Выключить'), 'btn pwr']
      }[s.confirm] || ['', '', '', 'btn'];
      const doConfirm = () => (s.confirm === 'cecRemoteOff' ? (this.cancelConfirm(), this.setState({ cecRemote: false }), this.notify(T('Пульт телевизора отключён'))) : s.confirm === 'keysReset' ? this.resetKeys() : s.confirm === 'delete' ? this.deleteTile(s.confirmArg) : this.power(s.confirm));
      // Из меню питания: «Отмена»/«Назад» в подтверждении возвращает в меню питания (на уровень ниже).
      const ask = c => () => this.setState({ confirm: c, confirmBack: this.state.powerOpen ? 'power' : null, powerOpen: false });
      const askRelaunch = ask('relaunch'), askReboot = ask('reboot'), askOff = ask('poweroff');

      // контейнеры
      const stCol = { up: GREEN, restart: YELLOW, down: YELLOW };
      const stTxt = { up: T('работает'), restart: T('перезапуск'), down: T('остановлен') };
      const ctData = s.containers;
      const ct = ctData && ctData.ok ? ctData.list.map(c => ({ name: c.name, app: c.app, color: stCol[c.state] || GREY, state: (stTxt[c.state] || c.state) + (c.uptime ? ' · ' + c.uptime : ''), ok: c.state === 'up' })) : [];
      const ctSummary = !ctData ? '…' : (ctData.ok ? T('{a} из {b}', { a: ct.filter(c => c.ok).length, b: ct.length }) : T('нет доступа'));

      // список ярлыков в настройках
      // Корзина и способ открытия — в окне «Ярлык» (нажатие на название), в строке только порядок и видимость.
      const list = s.tiles.map((t, i) => ({
        ...t,
        name: T(t.name),
        kindLabel: t.ph ? 'Runtipi · ' + T(t.sub || 'приложение')
          : t.rt ? 'Runtipi · ' + t.target.replace(/^https?:\/\//, '')
          : t.kind === 'url' ? (t.mode === 'app' ? T('Киоск') : T('Вкладка')) + ' · ' + t.target.replace(/^https?:\/\//, '')
          : T('Программа') + ' · ' + (T(t.sub) || t.target),
        up: () => this.move(i, -1), down: () => this.move(i, 1),
        toggle: () => { this.patch(i, { visible: !t.visible }); this.notify(t.visible ? T('Ярлык «{name}» скрыт', { name: T(t.name) }) : T('Ярлык «{name}» показан', { name: T(t.name) })); },
        edit: () => this.openTileEdit(t.id)
      }));

      const toasts = [0, 1, 2, 3].map(k => { const t = s.toasts.find(x => x.slot === k); return { id: k, top: (k * 56) + 'px', vis: t ? 'visible' : 'hidden', text: t ? t.text : '', anim: !t ? 'none' : (t.out ? 'toastOut .35s cubic-bezier(.4,0,1,1) both' : 'toastIn .4s cubic-bezier(.2,.8,.2,1) both') }; });

      const info = S.boot.sysinfo || {};
      const cur = s.tiles.find(t => t.id === s.openId);
      const bws = (S.boot.config && S.boot.config.browserWorkspace) || 2;

      const pills = arr => arr.map(o => html`<button class=${o.cls} onClick=${o.pick}>${o.swatch ? html`<span class="dot" style=${'background: ' + o.swatch}></span>` : null}${o.label}</button>`);
      const toggleRow = (title, sub, on, flip, label) => html`
        <div style="display: flex; justify-content: space-between; align-items: center; gap: 16px">
          <div style="display: flex; flex-direction: column; gap: 2px"><span style="font-weight: 600">${title}</span>${sub ? html`<span style="font-size: 13px; color: #8B98A7">${sub}</span>` : null}</div>
          <button class=${sw(on)} aria-label=${label || title} onClick=${flip}></button>
        </div>`;
      const flip = (key, offMsg, onMsg) => () => { const v = this.state[key]; this.setState({ [key]: !v }); this.notify(v ? offMsg : onMsg); };

      const themeOpts = Object.keys(THEMES).map(k => ({ label: T(THEMES[k].label), swatch: THEMES[k].acc, cls: s.theme === k ? 'pill on' : 'pill', pick: () => { this.setState({ theme: k, bg: { red: 'lines', teal: 'wave', blue: 'hex' }[k], bgDim: 50 }); if (k !== s.theme) this.notify(T('Тема: {x}', { x: T(THEMES[k].label) })); } }));
      const bgList = [['lines', T('Заставка: линии')], ['cinema', T('Заставка: кинозал')], ['wave', T('Заставка: волны')], ['hex', T('Заставка: соты')], ['dark', T('Тёмно-синий')], ['black', T('Чёрный')], ...customBg.map(x => [x.id, T('Своя: {name}', { name: x.name })])];
      const bgOpts = mk(bgList, s.bg, 'bg', o => T('Фон: {x}', { x: o[1].replace(T('Заставка: '), '') }));

      const rootStyle = `position: relative; width: ${SW}px; height: ${SH}px; overflow: hidden; background: #000; color: #E6EDF3; font-family: Inter, sans-serif; text-shadow: 0 1px 3px rgba(0,0,0,.55); --acc: ${th.acc}; --acc-text: ${th.accText}; --acc-ink: ${th.accInk}; --acc-soft: ${th.accSoft}; --on-bg: ${th.onBg}; --on-bd: ${th.onBd}; --on-ink: ${th.onInk}`;
      const onWheel = e => { const now = Date.now(); if (now - (this.lastWheel || 0) < 350) return; this.lastWheel = now; this.go(e.deltaY + e.deltaX > 0 ? 1 : -1); };

      const onGridWheel = e => { const now = Date.now(); if (now - (this.lastWheel || 0) < 450) return; this.lastWheel = now; this.gridPage(e.deltaY + e.deltaX > 0 ? 1 : -1); };

      // Нижняя строка: подсказки клавиш слева, статусы справа. Если полные тексты не помещаются в одну строку
      // (barTight, см. componentDidUpdate), «Home» подписывается «главная», а слово «Контейнеры» убирается.
      const kb = (k, label) => html`<span><b style="color: #C9D4DF; font-weight: 500; border: 1px solid #2A3644; border-radius: 6px; padding: 2px 7px">${k}</b> ${label}</span>`;
      const hintsRow = tight => html`
  <div style="display: flex; gap: 18px; align-items: center">
    ${kb('← → ↑ ↓', T('выбор'))}
    ${kb('OK', T('открыть'))}
    ${kb('Back', T('назад'))}
    ${kb('Menu', T('меню'))}
  </div>`;
      const en = this.energyVals();
      const ctIcon = html`<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/></svg>`;
      const statusRow = (tight, probe) => html`
  <div style=${'display: flex; gap: 18px; align-items: center' + (probe ? '' : '; margin-left: auto')}>
    <span>${T('Сеть')} <span style=${'color: ' + sys.netColor + (sys.netColor === GREEN ? '; font-weight: 700' : '')}>● ${sys.netText}</span></span>
    ${sys.vpnShow ? html`<span>VPN <span style=${'color: ' + sys.vpnColor + (sys.vpnColor === GREEN ? '; font-weight: 700' : '')}>● ${sys.vpnShort}</span></span>` : null}
    <span style=${sys.raidAttn || sys.raidColor === YELLOW ? 'cursor: pointer' : ''} onClick=${() => { if (!probe && (sys.raidAttn || sys.raidColor === YELLOW)) this.openRaid(); }}>RAID <span style=${'color: ' + sys.raidColor + (sys.raidColor === GREEN ? '; font-weight: 700' : '')}>● ${sys.raidText}</span></span>
    ${sys.smart && (sys.smart.level === 'warn' || sys.smart.level === 'crit') ? html`<span style="cursor: pointer" onClick=${() => { if (!probe) this.openSmart(); }}>${T('Диски')} <span style=${'color: ' + sys.smartColor}>● ${sys.smartText}</span></span>` : null}
    ${probe
      ? html`<span class="ctb"><b class="ctkey">${ctIcon}</b><span>${ctSummary}</span></span>`
      : html`<button class="ctb" data-nav data-zone="bottom" aria-label=${T('Контейнеры')} onClick=${() => this.toggleCt()}><b class="ctkey">${ctIcon}</b><span>${ctSummary}</span></button>`}
  </div>`;

      return html`
<div class=${s.tileBorder ? '' : 'nb'} ref=${el => { this.stageRef = el; }} style=${rootStyle}>
<div aria-hidden="true" style=${'position: absolute; inset: -2%; transition: opacity .8s; background: ' + bgCss}></div>
<div aria-hidden="true" style=${'position: absolute; inset: 0; transition: background .6s; background: rgba(5,6,9,' + (isPhoto ? (s.bgDim / 100).toFixed(2) : '0') + ')'}></div>

<div style="position: absolute; top: 40px; left: 40px; right: 56px; display: flex; justify-content: space-between; align-items: flex-start; animation: fade .8s both">
  <div style="display: flex; flex-direction: column; gap: 4px; margin-top: -12px">
    <div style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 72px; line-height: 1; letter-spacing: -1px; display: flex; align-items: baseline">
      <span>${hh}</span><span class=${s.blink ? 'colon' : ''}>:</span><span>${mm}</span>
      ${s.showSec ? html`<span style="font-size: 32px; color: #8B98A7; margin-left: 10px">${ss}</span>` : null}
      <span style="font-size: 22px; color: #8B98A7; margin-left: 10px">${ampm}</span>
    </div>
    <div style="font-size: 20px; color: #B4C0CC; text-transform: capitalize">${date}</div>
  </div>
  <div style="display: flex; align-items: center; gap: 20px">
    <div class="wxrow">
    ${this.renderNow()}
    <div class="glass wxbox" style="height: 56px; box-sizing: border-box; display: flex; align-items: center; gap: 12px; padding: 0 18px 0 12px; border: 1px solid transparent; border-radius: 16px; background: rgba(0,0,0,.32)">
      <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#DCE4EC" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${wIcon()}</svg>
      <div style="display: flex; flex-direction: column">
        <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 20px; line-height: 1.1">${temp}</span>
        <span style="font-size: 12px; color: #8B98A7">${wSub}</span>
      </div>
    </div>
    </div>
    <button class="tb" data-nav data-zone="top" aria-label=${T('Настройки') + (sys.attn.length ? '. ' + T('Требует внимания: {n}', { n: sys.attn.length }) : '')} onClick=${() => this.setState({ side: true })}>
      <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>
      ${sys.attn.length ? html`<span class="tbn" aria-hidden="true">${sys.attn.length > 9 ? '9+' : sys.attn.length}</span>` : null}
    </button>
    ${s.showPower ? html`
    <button class="tb" data-nav data-zone="top" aria-label=${T('Питание')} onClick=${() => this.setState({ powerOpen: true, powerRemote: false })}>
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M12 3v9"/><path d="M6.3 7.3a8 8 0 1 0 11.4 0"/></svg>
    </button>` : null}
  </div>
</div>

${s.layout === 'grid' ? html`
<div class="gridwin" onWheel=${onGridWheel} style=${'position: absolute; top: ' + (184 + dy - (gridRowsPer - 2) * 100) + 'px; left: 0; right: 0; height: ' + (gridRowsPer * 200 + 56) + 'px; overflow: hidden'}>
  <div class="gridtrack" style=${'display: flex; width: 100%; height: 100%; transform: translateX(' + (-gp * 100) + '%)'}>
  ${gridPages.map((pageRows, pi) => html`
    <div key=${'gp' + pi} aria-hidden=${pi === gp ? null : 'true'} style="flex: none; width: 100%; box-sizing: border-box; display: flex; flex-direction: column; align-items: center; gap: 28px; padding: 12px 150px">
      ${pageRows.map((row, ri) => html`
    <div key=${'gr' + pi + '-' + ri} data-nav-row style=${'display: flex; justify-content: flex-start; gap: 28px; flex: none; width: ' + (cols * 228 - 28) + 'px'}>
      ${row.map(({ t, add, i }) => add ? html`
        <button key="add" class=${i === ci ? "tile sel" : "tile"} data-nav data-nav-index=${i} tabindex=${i === ci ? 0 : -1}
          onFocus=${() => { if (this.state.ci !== i) this.setState({ ci: i }); }}
          onClick=${() => this.openAdd('app')}
          style=${'animation-delay: ' + (0.1 + 0.07 * (i % gridPer)).toFixed(2) + 's; width: 200px; height: 172px; box-sizing: border-box; border-radius: 22px; border: 1px dashed rgba(255,255,255,.22); background: rgba(0,0,0,.2); color: #B4C0CC; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; font: 500 16px Inter, sans-serif'}>
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
          ${T('Добавить ярлык')}
        </button>` : html`
        <button key=${t.id} class=${i === ci ? "tile sel" : "tile"} data-nav data-nav-index=${i} tabindex=${i === ci ? 0 : -1}
          onFocus=${() => { if (this.state.ci !== i) this.setState({ ci: i }); }}
          onClick=${() => this.openTile(t.id)}
          style=${'animation-delay: ' + (0.1 + 0.07 * (i % gridPer)).toFixed(2) + 's; width: 200px; height: 172px; box-sizing: border-box; border-radius: 22px; border: 1px solid transparent; background: rgba(0,0,0,.32); color: #E6EDF3; display: flex; flex-direction: column; align-items: flex-start; justify-content: space-between; padding: 20px; text-align: left; font-family: Inter, sans-serif'}>
          <div style="width: 100%; display: flex; justify-content: space-between; align-items: flex-start">
            <span style="width: 52px; height: 52px; border-radius: 14px; background: var(--acc-soft); color: var(--acc-text); display: flex; align-items: center; justify-content: center">${pic(t, 28)}</span>
            ${t.ph ? ibadge : null}
          </div>
          <div style="display: flex; flex-direction: column; gap: 3px; width: 100%">
            <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 21px">${T(t.name)}</span>
            <span style=${'visibility: ' + subVis + '; font-size: 13px; color: #8B98A7; white-space: nowrap; overflow: hidden; text-overflow: ellipsis'}>${tsub(t)}</span>
          </div>
        </button>`)}
    </div>`)}
    </div>`)}
  </div>
  ${gp > 0 ? html`<div class="gpg" aria-hidden="true" onClick=${() => this.gridPage(-1)} style="left: 70px"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 6l-6 6 6 6"/></svg></div>` : null}
  ${gp < gridPages.length - 1 ? html`<div class="gpg" aria-hidden="true" onClick=${() => this.gridPage(1)} style="right: 70px"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6l6 6-6 6"/></svg></div>` : null}
  ${gridPages.length > 1 ? html`<div aria-hidden="true" style="position: absolute; bottom: 24px; left: 0; right: 0; display: flex; justify-content: center; gap: 8px">
    ${gridPages.map((_, pi) => html`<span style=${'height: 8px; width: ' + (pi === gp ? 24 : 8) + 'px; border-radius: 4px; background: ' + (pi === gp ? 'var(--acc)' : 'rgba(255,255,255,.3)') + '; transition: width .3s, background .3s'}></span>`)}
  </div>` : null}
</div>` : null}

${s.layout === 'carousel' ? html`
  <div onWheel=${onWheel} style=${'position: absolute; top: ' + (292 + dy) + 'px; left: 0; right: 0; height: 300px; animation: fade .6s both'}>
    ${carousel.map((c, i) => html`
      <button key=${'c' + i} class=${c.cur ? "ctile sel" : "ctile"} data-tile-index=${i} tabindex=${i === ci ? 0 : -1} onClick=${c.click} aria-label=${c.name} style=${`position: absolute; top: 40px; left: 50%; margin-left: -110px; width: 220px; height: 190px; box-sizing: border-box; border-radius: 24px; border: 1px ${c.bd}; background: ${c.bg}; color: #E6EDF3; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 14px; font-family: Inter, sans-serif; transform: translateX(${c.x}px) scale(${c.sc}); opacity: ${c.op}; z-index: ${c.z}; pointer-events: ${c.pe}`}>
        <span style="width: 64px; height: 64px; border-radius: 18px; background: var(--acc-soft); color: var(--acc-text); display: flex; align-items: center; justify-content: center">${pic(c, 34)}</span>
        ${c.ph ? html`<span style="position: absolute; top: 12px; right: 12px">${ibadge}</span>` : null}
        <span style="display: flex; flex-direction: column; align-items: center; gap: 3px">
          <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 21px">${c.name}</span>
          <span style=${'visibility: ' + subVis + '; font-size: 13px; color: #8B98A7'}>${c.sub}</span>
        </span>
      </button>`)}
    <div style="position: absolute; bottom: 0; left: 0; right: 0; display: flex; justify-content: center; gap: 8px">
      ${citems.map((c, i) => html`<span style=${'height: 8px; width: ' + (i === ci ? 24 : 8) + 'px; border-radius: 4px; background: ' + (i === ci ? 'var(--acc)' : 'rgba(255,255,255,.3)') + '; transition: width .3s, background .3s'}></span>`)}
    </div>
  </div>` : null}

${s.layout === 'list' ? html`
  <div onWheel=${onWheel} style=${'position: absolute; top: ' + (190 + dy) + 'px; left: 56px; width: ' + Math.min(720, SW - 112) + 'px; height: 440px; animation: fade .6s both'}>
    <span class="lbar" aria-hidden="true" style="position: absolute; left: 0; top: 196px; width: 4px; height: 48px; border-radius: 2px; background: var(--acc)"></span>
    ${carousel.map((c, i) => html`
      <button key=${'l' + i} class=${c.cur ? "litem sel" : "litem"} data-tile-index=${i} tabindex=${i === ci ? 0 : -1} onClick=${c.click} style=${`position: absolute; left: 24px; top: 190px; height: 60px; box-sizing: border-box; display: flex; align-items: center; gap: 18px; padding: 0 12px; border: 1px solid transparent; background: transparent; color: #E6EDF3; text-align: left; font-family: Inter, sans-serif; transform-origin: left center; transform: translateY(${c.y}px) scale(${c.ls}); opacity: ${c.lop}; pointer-events: ${c.pe}`}>
        <span style="width: 48px; height: 48px; flex: none; border-radius: 14px; background: var(--acc-soft); color: var(--acc-text); display: flex; align-items: center; justify-content: center">${pic(c, 26)}</span>
        <span style="display: flex; align-items: baseline; gap: 16px; white-space: nowrap">
          <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 38px; letter-spacing: -.5px">${c.name}</span>
          ${c.ph ? html`<span style="align-self: center">${ibadge}</span>` : null}
          <span style=${'visibility: ' + subVis + '; font-size: 17px; color: #B4C0CC; opacity: ' + c.subOp + '; transition: opacity .3s'}>${c.sub}</span>
        </span>
      </button>`)}
  </div>` : null}

<div ref=${el => { this.barRef = el; }} style="position: absolute; bottom: 0; height: 52px; left: 40px; right: 56px; display: flex; flex-wrap: wrap-reverse; justify-content: space-between; align-items: center; column-gap: 24px; row-gap: 12px; white-space: nowrap; font-size: 14px; color: #8B98A7; animation: fade 1.2s both">
  ${s.showHints ? hintsRow(s.barTight) : null}
  ${s.showStatus ? statusRow(s.barTight, false) : null}
  ${s.showHints && s.showStatus ? html`<div ref=${el => { this.barProbe = el; }} aria-hidden="true" style="position: absolute; left: 0; bottom: 0; width: max-content; visibility: hidden; pointer-events: none; display: flex; column-gap: 24px">${hintsRow(false)}${statusRow(false, true)}</div>` : null}
</div>

${cur ? this.renderDemoApp(cur, bws) : null}

${s.side ? this.renderSide({ s, sys, askRelaunch, askReboot, askOff }) : null}
${s.settings ? this.renderSettings({ s, sys, sw, mk, pills, toggleRow, flip, list, icon, themeOpts, bgOpts, isPhoto, info, askRelaunch, askReboot, askOff }) : null}

${s.ctOpen ? html`
  <div onClick=${() => this.toggleCt()} style=${'position: absolute; inset: 0; background: rgba(0,0,0,.22); animation: ' + (s.ctClosing ? 'fadeOut .3s ease both' : 'fade .25s both')}></div>
  <div data-modal="ctOpen" class="ctbox" role="dialog" aria-label=${T('Контейнеры')} style=${'position: absolute; right: 56px; bottom: 94px; width: 500px; max-height: 560px; overflow-y: auto; box-sizing: border-box; background: rgba(6,7,10,.6); backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); border: 1px solid rgba(255,255,255,.1); border-radius: 18px; padding: 18px 20px; display: flex; flex-direction: column; gap: 6px; animation: ' + (s.ctClosing ? 'upOut .3s cubic-bezier(.8,0,.8,.2) both' : 'up .3s cubic-bezier(.2,.8,.2,1) both')}>
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 20px">${T('Контейнеры Docker')}</span>
      <button class="schev" data-nonav tabindex="-1" aria-label=${T('Свернуть список')} onClick=${() => this.toggleCt()}><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 9l7 7 7-7"/></svg></button>
    </div>
    <div class="ctcard">
    ${ct.map(c => html`
      <div key=${c.name} class="ctrow" style="display: grid; grid-template-columns: minmax(0, 1fr) 90px 150px; gap: 10px; align-items: center; padding: 7px 0; border-top: 1px solid rgba(255,255,255,.06); font-size: 14px">
        <span style="font-family: ui-monospace, monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${c.name}</span>
        <span style="color: #8B98A7; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">${c.app}</span>
        <span style=${'color: ' + c.color}>● ${c.state}</span>
      </div>`)}
    ${ctData && !ctData.ok ? html`<span style="font-size: 14px; color: #FCA5A5; padding: 7px 0; border-top: 1px solid rgba(255,255,255,.06)">${ctData.error || T('Сокет Docker недоступен')}</span>` : null}
    ${ctData && ctData.ok && !ct.length ? html`<span style="font-size: 14px; color: #8B98A7; padding: 7px 0; border-top: 1px solid rgba(255,255,255,.06)">${T('Контейнеров нет')}</span>` : null}
    </div>
    <span style="font-size: 12px; color: #9FB0C2; margin-top: 8px">${T('Из сокета Docker, обновление каждые 5 с.')}${S.native ? '' : T(' В демо-режиме список и статусы — пример.')}</span>
  </div>` : null}

<div onClick=${() => this.wake()} style=${`position: absolute; inset: 0; z-index: 40; background: rgba(3,5,8,${(s.dimLevel / 100).toFixed(2)}); opacity: ${s.dimmed ? 1 : 0}; pointer-events: ${s.dimmed ? 'auto' : 'none'}; transition: opacity 1.2s ease; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px`}>
  ${s.clockOnDim ? html`
    <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 140px; line-height: 1; color: #C9D4DF"><span>${hh}</span><span class=${s.blink ? 'colon' : ''}>:</span><span>${mm}</span></span>
    <span style="font-size: 24px; color: #8B98A7; text-transform: capitalize">${date} · ${temp}</span>` : null}
  ${s.music ? html`
    <span class="dimnow">${NOTE()}<span>${s.music.title}${s.music.artist ? html` <i>· ${s.music.artist}</i>` : null}${s.music.playing ? null : html` <i>· ${T('пауза')}</i>`}</span></span>
    <span class="dimctl">${[['prev', 'Предыдущий трек', 'M6 5v14M19 5L9 12l10 7z'],
      ['toggle', s.music.playing ? 'пауза' : 'пуск', s.music.playing ? 'M8 5v14M16 5v14' : 'M7 4l13 8-13 8z'],
      ['next', 'Следующий трек', 'M18 5v14M5 5l10 7-10 7z']].map(([act, label, d]) => html`<span role="button" aria-label=${T(label)}
        onClick=${e => { e.stopPropagation(); S.call('musicKey', { action: act }); }}><svg viewBox="0 0 24 24" aria-hidden="true"><path d=${d}/></svg></span>`)}</span>` : null}
  <span style="position: absolute; bottom: 30px; font-size: 14px; color: #8B98A7">${s.preview ? T('Предпросмотр затемнения · {x} %', { x: s.dimLevel }) : T('Нажмите любую клавишу или пошевелите мышью')}</span>
</div>

${s.powerOpen ? html`
  <div data-modal="powerOpen" onClick=${() => this.setState({ powerOpen: false })} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Питание')} onClick=${e => e.stopPropagation()} style="width: 340px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Питание')}</span>
      ${s.powerRemote ? html`<span style="font-size: 14px; color: #8B98A7">${T('Вызвано кнопкой питания. Сервер не выключится, пока вы не подтвердите.')}</span>` : null}
      <div style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px">
        <button class="btn" onClick=${() => this.setState({ powerOpen: false })}>${T('Отмена')}</button>
        <button class="btn" onClick=${askRelaunch}>${T('Перезапустить лаунчер')}</button>
        <button class="btn" onClick=${askReboot}>${T('Перезагрузка')}</button>
        <button class="btn pwr" onClick=${askOff}>${T('Выключение')}</button>
      </div>
    </div>
  </div>` : null}

${s.langOpen ? html`
  <div data-modal="langOpen" onClick=${() => this.setState({ langOpen: false })} style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="dialog" aria-label=${T('Язык интерфейса')} onClick=${e => e.stopPropagation()} style="width: 340px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${T('Язык интерфейса')}</span>
      <div role="radiogroup" aria-label=${T('Язык интерфейса')} style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px">
        ${window.SlimhubI18n.languages.map(l => html`
          <button class="btn" role="radio" data-autofocus=${window.SlimhubI18n.lang === l[0] ? 'true' : null} aria-checked=${window.SlimhubI18n.lang === l[0] ? 'true' : 'false'} onClick=${() => this.setLang(l[0])}
            style="display: flex; justify-content: space-between; align-items: center">
            <span>${l[1]}</span>
          </button>`)}
      </div>
    </div>
  </div>` : null}

${s.vpnHelp ? this.renderVpnHelp() : null}

${s.vpnPick ? this.renderVpnPick() : null}
${s.enOpen ? this.renderEnPrice() : null}
${s.enInfo ? this.renderEnInfo() : null}
${s.cityOpen ? this.renderCity() : null}
${s.kbOpen ? this.renderKb() : null}
${s.hwOpen ? this.renderHw() : null}
${s.tzOpen ? this.renderTz() : null}
${s.timeOpen ? this.renderTime() : null}
${s.chOpen ? this.renderChoice() : null}
${s.cycleOpen ? this.renderOutCycle() : null}
${s.irOpen ? this.renderBroadlink() : null}
${s.namesOpen ? this.renderNames() : null}
${s.outConfirm ? this.renderOutConfirm() : null}
${s.learn ? this.renderLearn() : null}
${s.wifiOpen ? this.renderWifi() : null}
${s.btOpen ? this.renderBt() : null}
${s.raidOpen ? this.renderRaid() : null}
${s.smartOpen ? this.renderSmart() : null}
${s.keyTest ? this.renderKeyTest() : null}
${s.bkOpen ? window.SlimhubBackup.render(this, { qr: qrBlock }) : null}
${s.stOpen ? window.SlimhubStorage.render(this, { qr: qrBlock }) : null}
${s.shOpen ? window.SlimhubShares.render(this, { qr: qrBlock }) : null}
${s.vexOpen ? window.SlimhubVpnEx.render(this) : null}
${s.flOpen ? window.SlimhubFiles.render(this) : null}
${s.flAsk ? window.SlimhubFiles.renderAsk(this) : null}
${s.usbAsk ? window.SlimhubFiles.renderUsb(this) : null}
${s.cfOpen ? window.SlimhubConflicts.render(this) : null}

${s.addOpen ? this.renderAdd() : null}

${s.tileEdit ? this.renderTileEdit() : null}

${s.confirm ? html`
  <div data-modal="confirm" style="position: absolute; inset: 0; background: rgba(0,0,0,.5); display: flex; align-items: center; justify-content: center; animation: fade .2s both">
    <div role="alertdialog" aria-label=${conf[0]} style="width: 480px; background: #000; border: 1px solid rgba(255,255,255,.14); border-radius: 20px; padding: 28px; display: flex; flex-direction: column; gap: 14px; animation: zoom .25s both">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 26px">${conf[0]}</span>
      <span style="font-size: 15px; color: #B4C0CC; line-height: 1.5">${conf[1]}</span>
      <div data-nav-row style="display: flex; gap: 10px; justify-content: flex-end; margin-top: 6px">
        <button class="btn" onClick=${() => this.cancelConfirm()}>${T('Отмена')}</button>
        <button class=${conf[3]} onClick=${doConfirm}>${conf[2]}</button>
      </div>
    </div>
  </div>` : null}

${s.vcOpen ? window.SlimhubVoice.render(this, { qr: qrBlock }) : null}
${s.btReq ? this.renderBtReq() : null}

${s.osd ? html`
  <div role="status" class="osdbox" style="animation: down .25s both">
    ${s.osd.pct != null ? html`
      <span class="osdic"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 5L6 9H3v6h3l5 4V5z"/>${s.osd.pct === 0 ? html`<path d="M16 9l6 6M22 9l-6 6"/>` : html`<path d="M15.5 8.5a5 5 0 010 7"/>${s.osd.pct >= 50 ? html`<path d="M18.5 6a9 9 0 010 12"/>` : null}`}</svg></span>
      <div class="osdbar"><i style=${'width: ' + s.osd.pct + '%'}></i></div>
      <b class="osdpct">${s.osd.pct} %</b>`
      : html`<span style="font: 600 18px Inter, sans-serif; text-align: center">${s.osd.text}</span>`}
  </div>` : null}

${s.toasts.length > 0 ? html`
  <div style="position: absolute; top: 144px; left: 40px; width: 0; height: 0; pointer-events: none">
    ${toasts.map(t => html`<div key=${t.id} style=${`position: absolute; left: 0; top: ${t.top}; visibility: ${t.vis}; height: 46px; box-sizing: border-box; display: flex; align-items: center; white-space: nowrap; background: #3A3F4B; box-shadow: 0 12px 30px rgba(0,0,0,.45); border-radius: 12px; padding: 0 18px; font-size: 15px; animation: ${t.anim}`}>${t.text}</div>`)}
  </div>` : null}
</div>`;
    }

    // Экран-заглушка приложения из прототипа. Показывается только в демо-режиме:
    // в лаунчере программа открывается по-настоящему на своём рабочем столе sway.
    renderDemoApp(cur, bws) {
      const isTab = cur.kind === 'url' && cur.mode !== 'app';
      const app = {
        name: T(cur.name), ws: cur.ws,
        window: cur.kind === 'app' ? T(cur.sub) : (isTab ? 'Firefox' : T('Киоск')),
        detail: cur.kind === 'app'
          ? T('Окно на весь экран на своём рабочем столе. Если программа уже запущена, лаунчер только переключает стол.')
          : (isTab ? T('Firefox работает в фоне на рабочем столе {ws} — открывается новая вкладка с адресом {url}', { ws: bws, url: cur.target }) : T('Киоск: окно без вкладок и адресной строки, на весь экран, на своём рабочем столе. «Назад» — предыдущая страница, с первой — главный экран; Home или Win — сразу на главный экран.')),
        cmd: cur.kind === 'app' ? 'swaymsg workspace number ' + cur.ws + '  ||  ' + cur.target : (isTab ? 'swaymsg workspace number ' + cur.ws + '  &&  firefox --new-tab ' + cur.target : 'swaymsg workspace number ' + cur.ws + '  ||  slimhub-webapp ' + cur.target)
      };
      return html`
  <div style="position: absolute; inset: 0; background: #06080B; display: flex; flex-direction: column; animation: zoom .35s cubic-bezier(.2,.8,.2,1) both">
    <div style="height: 56px; display: flex; align-items: center; justify-content: space-between; padding: 0 24px; border-bottom: 1px solid #1A222C; font-size: 14px; color: #8B98A7">
      <span>${T('sway · рабочий стол {ws} ·', { ws: app.ws })} <span style="color: #E6EDF3">${app.window}</span></span>
      <span>${T('Демо-режим: приложение продолжило бы работать в фоне')}</span>
    </div>
    <div style="flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 18px; text-align: center">
      <span style="font-family: Manrope, sans-serif; font-weight: 700; font-size: 44px">${app.name}</span>
      <span style="font-size: 18px; color: #B4C0CC; max-width: 640px">${app.detail}</span>
      <span style="font-family: ui-monospace, monospace; font-size: 15px; color: var(--acc-text); background: var(--acc-soft); border: 1px solid var(--acc); border-radius: 10px; padding: 10px 16px">${app.cmd}</span>
      <button class="btn" onClick=${() => this.setState({ openId: null })} style="margin-top: 16px; display: flex; align-items: center; gap: 10px; font-size: 17px; padding: 0 24px">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" aria-hidden="true"><path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/></svg>
        ${T('Домой (клавиша Home)')}
      </button>
    </div>
  </div>`;
    }
  }

  // Остальные методы компонента — в app/*.js
  (window.SlimhubAppParts || []).forEach(part => Object.assign(App.prototype, part));

  // Сцена масштабируется на весь экран (1080p, 4K); её размер в точках зависит от режима и пропорций экрана
  // (stage.js). При смене размера интерфейс перестраивает раскладку под новое полотно.
  function fit() {
    const r = window.SlimStage.apply(stage, scaleMode);
    if (r.w !== STAGE.w || r.h !== STAGE.h) {
      STAGE.w = r.w; STAGE.h = r.h;
      if (window.__slimhubStage) window.__slimhubStage(r.w, r.h);
    }
  }
  window.addEventListener('resize', fit);
  // Контекстное меню (правая кнопка мыши, клавиша Menu на пульте) не открываем: в поле ввода оно (Cut, Copy, Paste, Undo…)
  // всплывало в углу экрана и ломало управление. Сигнал WebKit context-menu для этого меню не срабатывает, помогает только
  // отмена события в странице. Клавиша Menu открывает настройки (onKey). В киоск-окнах браузера меню остаётся.
  document.addEventListener('contextmenu', e => e.preventDefault(), true);
  // Сцена никогда не прокручивается целиком (защита от прокрутки при фокусе и колесе).
  document.addEventListener('scroll', e => {
    const t = e.target;
    if (t === document || t === stage || (t.parentElement === stage)) {
      if (t === document) { window.scrollTo(0, 0); } else { t.scrollTop = 0; t.scrollLeft = 0; }
    }
  }, true);
  fit();
  render(html`<${App}/>`, stage);
  if (window.SlimhubSplash) window.SlimhubSplash.step('cfg');   // интерфейс собран, настройки применены
})();
