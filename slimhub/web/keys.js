/* Slimhub: кнопки управления (пульт и клавиатура). Вкладка «Управление» в настройках.
 *
 * У каждого действия две кнопки: «Пульт» и «Клавиатура» (0 и 1). Значение — e.key нажатой клавиши
 * (ArrowUp, Enter, F2, AudioVolumeUp…); буквы хранятся строчными; null — кнопка не назначена.
 * Назначенные кнопки хранятся в settings.json (ключ keys). Те же значения по умолчанию лежат в slimhub/keymap.py:
 * тест tests/test_keys.py проверяет, что списки совпадают.
 *
 * Кнопки, которые перехватывает sway (Home, громкость XF86Audio*, кнопка питания), лаунчер получает событием
 * от sway или не получает совсем: здесь они нужны для плееров и для клавиатуры в самом лаунчере.
 */
(function () {
  // Порядок — как на экране. [id, название, подпись] — подпись короткая.
  const GROUPS = [
    ['Навигация', [
      ['back', 'Назад', 'Закрыть окно'],
      ['home', 'Домой', 'На главный экран'],
      ['quit', 'Закрыть приложение', 'Удержание или Win+Q'],
      ['menu', 'Меню', 'Настройки'],
      ['containers', 'Контейнеры', 'Список контейнеров'],
      ['voice', 'Голосовой поиск', 'Кнопка микрофона']
    ]],
    ['Звук и воспроизведение', [
      ['volUp', 'Громкость +', 'Громче'],
      ['volDown', 'Громкость −', 'Тише'],
      ['mute', 'Без звука', 'Вкл. и выкл. звук'],
      ['play', 'Пуск / пауза', 'Старт или пауза'],
      ['rewind', 'Перемотка назад', 'На минуту назад'],
      ['forward', 'Перемотка вперёд', 'На минуту вперёд']
    ]],
    ['Мышь и правка', [
      ['mouseL', 'Левая кнопка мыши', 'Нажать'],
      ['mouseR', 'Правая кнопка мыши', 'Изменить ярлык'],
      ['del', 'Удалить', 'Удалить ярлык']
    ]]
  ];
  const POWER = ['power', 'Кнопка питания', 'Пульт и клавиатура'];
  // Стрелки и OK в настройках не показываются (переназначать их нельзя), но нужны для названий в проверке кнопок.
  const FIXED_ACTIONS = [
    ['up', 'Вверх', 'Выше'], ['down', 'Вниз', 'Ниже'], ['left', 'Влево', 'Предыдущий ярлык'],
    ['right', 'Вправо', 'Следующий ярлык'], ['ok', 'OK', 'Открыть']
  ];
  const ACTIONS = GROUPS.reduce((a, g) => a.concat(g[1]), [POWER]).concat(FIXED_ACTIONS);

  const DEFAULT_KEYS = {
    up: ['ArrowUp', null], down: ['ArrowDown', null], left: ['ArrowLeft', null], right: ['ArrowRight', null],
    ok: ['Enter', null], back: ['Escape', 'BrowserBack'], home: ['Home', null], menu: ['F2', 'ContextMenu'],
    volUp: ['AudioVolumeUp', '+'], volDown: ['AudioVolumeDown', '-'], mute: ['AudioVolumeMute', 'm'],
    play: ['MediaPlayPause', 'p'], rewind: ['MediaRewind', 'j'], forward: ['MediaFastForward', 'l'],
    mouseL: [null, null], mouseR: [null, null], del: [null, 'Delete'], containers: [null, null],
    voice: ['BrowserSearch', null],
    power: ['PowerOff', null], quit: [null, 'Super+q']
  };

  // «Закрыть приложение»: кнопка клавиатуры всегда Win+Q (её держит sway, system/sway.conf), её не меняют. Кнопка пульта —
  // почти любая (slimhub/quitkey.py): программа закрывается её удержанием, а короткое нажатие доходит до программы,
  // поэтому она может быть и кнопкой другого действия («Назад», «Удалить»…). Не годятся буквы и цифры, Backspace, Tab
  // и стрелки (их держат, чтобы стирать, набирать и листать), Home, громкость, «Выкл. звук» и питание (их держит sway).
  const LOCKED = { quit: [1] };
  const QUIT_BLOCKED = ['Backspace', 'Tab', 'Home', 'Enter', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight',
    'Power', 'PowerOff', 'XF86PowerOff', 'AudioVolumeUp', 'AudioVolumeDown', 'AudioVolumeMute', 'Super+q'];
  const locked = (act, slot) => !!(LOCKED[act] && LOCKED[act].includes(slot));
  const quitKeyOk = k => !k || (k.length > 1 && !QUIT_BLOCKED.includes(k));

  // Стрелки и OK переназначать нельзя: на них держится всё управление. Их кнопки нельзя отдать и другому действию.
  const FIXED = ['up', 'down', 'left', 'right', 'ok'];
  const RESERVED = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter'];

  // Встроенные кнопки, которые работают, пока их не отдали другому действию: стрелки, «Назад» пультов, Home.
  const FALLBACK = {
    ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right',
    Escape: 'back', BrowserBack: 'back', GoBack: 'back', Back: 'back', Exit: 'back', Home: 'home'
  };
  // Коды «Назад» на пультах webOS и Tizen и кнопка питания, у которой e.key бывает разным.
  const BACK_CODES = [166, 461, 10009];
  const POWER_KEYS = ['Power', 'PowerOff', 'XF86PowerOff'];

  const NAMES = {
    ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→', Enter: 'OK', Escape: 'Esc', Backspace: '⌫', ' ': 'Space',
    ContextMenu: 'Menu', Power: 'Power', PowerOff: 'Power', BrowserBack: 'Back', GoBack: 'Back',
    AudioVolumeUp: 'Vol +', AudioVolumeDown: 'Vol −', AudioVolumeMute: 'Mute',
    MediaPlayPause: 'Play/Pause', MediaRewind: 'Rewind', MediaFastForward: 'Fast fwd', Delete: 'Del', BrowserSearch: 'Search', '-': '−', 'Super+q': 'Win + Q'
  };

  const norm = k => (typeof k === 'string' && k.length === 1 ? k.toLowerCase() : k);
  const name = k => (!k ? '—' : (NAMES[k] || (k.length === 1 ? k.toUpperCase() : k)));
  const defaults = () => JSON.parse(JSON.stringify(DEFAULT_KEYS));

  // Из сохранённого: нет действия или кнопка не строка — берём заводское; лишнее отбрасываем.
  // Стрелки и OK всегда заводские, их кнопки у остальных действий убираются.
  function normalize(raw) {
    const out = defaults();
    if (!raw || typeof raw !== 'object') return out;
    Object.keys(DEFAULT_KEYS).forEach(a => {
      const v = raw[a];
      if (FIXED.includes(a) || !Array.isArray(v)) return;
      out[a] = [0, 1].map(i => {
        const k = typeof v[i] === 'string' && v[i] && v[i].length <= 32 ? norm(v[i]) : null;
        return RESERVED.includes(k) ? null : k;
      });
    });
    // Win+Q — всегда; в кнопку пульта не годится буква и клавиши, нужные всем программам
    const win = DEFAULT_KEYS.quit[1];
    Object.keys(out).forEach(a => { if (a !== 'quit') out[a] = out[a].map(k => (k === win ? null : k)); });
    if (!quitKeyOk(out.quit[0])) out.quit[0] = null;
    out.quit[1] = win;
    return out;
  }

  // Действие для события клавиши (или null). map — нормализованные кнопки.
  function actionOf(map, e) {
    const k = norm(e.key);
    if (!k) return null;
    if (POWER_KEYS.includes(e.key) && !Object.keys(map).some(a => map[a].includes(k))) return 'power';
    for (const a of Object.keys(map)) if (map[a].includes(k)) return a;
    if (FALLBACK[e.key]) return FALLBACK[e.key];
    if (BACK_CODES.includes(e.keyCode)) return 'back';
    return null;
  }

  // Кнопка занята другим действием? Возвращает [действие, номер] или null. Кнопка пульта «Закрыть приложение» работает
  // удержанием и никому не мешает: её с другими действиями не сравниваем.
  function holder(map, key, act, slot) {
    if (act === 'quit' && slot === 0) return null;
    for (const a of Object.keys(map)) {
      if (a === 'quit' && act !== 'quit') continue;
      for (let i = 0; i < 2; i++) if (map[a][i] === key && !(a === act && i === slot)) return [a, i];
    }
    return null;
  }

  // Назначить кнопку: занятая другим действием меняется местами. Возвращает { map, other, old }.
  // Стрелки и OK не переназначаются, а их кнопки не назначаются другим действиям: { map, rejected: true }.
  function assign(map, act, slot, key) {
    if (FIXED.includes(act) || (key && RESERVED.includes(key))) return { map, other: null, old: null, rejected: true };
    // Win+Q не меняется; кнопка пульта для «Закрыть приложение» — не буква и не клавиша, которую держат (quitKeyOk)
    if (locked(act, slot) || (key && key === DEFAULT_KEYS.quit[1])) return { map, other: null, old: null, rejected: true, reason: 'locked' };
    if (act === 'quit' && key && !quitKeyOk(key)) return { map, other: null, old: null, rejected: true, reason: 'quitKey' };
    const m = JSON.parse(JSON.stringify(map)), old = m[act][slot];
    const other = key ? holder(m, key, act, slot) : null;
    if (other) m[other[0]][other[1]] = old;
    m[act][slot] = key;
    return { map: m, other, old };
  }

  const api = { GROUPS, POWER, ACTIONS, DEFAULT_KEYS, POWER_KEYS, FIXED, RESERVED, QUIT_BLOCKED, locked, quitKeyOk, norm, name, defaults, normalize, actionOf, holder, assign };
  if (typeof window !== 'undefined') window.SlimKeys = api;
  if (typeof module !== 'undefined') module.exports = api;
})();
