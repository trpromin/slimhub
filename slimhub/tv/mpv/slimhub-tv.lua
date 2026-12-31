-- Slimhub «ТВ»: плеер mpv для пульта. Рисует плашку со сведениями, список каналов и шкалу записи эфира.
-- Плеер сам ничего не решает: нажатие уходит приложению сообщением slimhub-tv (tv/player.py), оно переключает канал.
-- Приложение присылает тексты: slimhub-tv-banner (JSON: title, l1, l2, hints, L) и slimhub-tv-channels (JSON: items, at, L).
--
-- Пульт: ← → другой канал · ↑ список каналов (боковая панель) · ↓ сведения и подсказки на 5 с · 1–9 канал по цифре ·
--        OK — сведения (на паузе — продолжить), удержание OK и Menu — потоки ·
--        play/pause — пауза и запись эфира (до 4 часов, дальше старое перезаписывается) ·
--        перемотка записи: ◀◀ ▶▶ на 30 с, клавиши смены трека на 10 с (записи нет — подсказка) · Back к списку каналов.
-- Пока идёт запись, смена канала или потока спрашивает подтверждение: запись при этом теряется.
-- Запись одна. В фоне (пауза, другой экран) она держится не дольше 4 часов: потом просмотр закрывается, запись удаляется.
-- Запись идёт только с паузы: пока паузу не ставили, эфир не пишется. Другой канал начинает всё заново.
-- Home перехватывает sway; на другом экране канал ставится на паузу (slimhub-autopause) и тоже начинает запись.
-- Рисуется в координатах 1280 × 720 и масштабируется под экран, как плеер Фильмотеки (cinema/mpv/slimhub-osc.lua).
local mp = require 'mp'
local utils = require 'mp.utils'
local opt = require 'mp.options'

local o = {
    key_back = 'ESC GO_BACK',
    key_menu = 'MENU F2',
    key_play = 'PLAYPAUSE PLAY p',
    key_forward = 'FORWARD',
    key_rewind = 'REWIND',
    font = 'Inter',
    accent = '#C91D28',          -- тема лаунчера (cinema/themes.py)
    accent_light = '#FF6B73',
    info_secs = 5,               -- сколько секунд видна плашка сведений
    seek_step = 30,              -- шаг перемотки записи кнопками ◀◀ ▶▶, с
    track_step = 10,             -- то же клавишами смены трека
    hold_secs = 0.6,             -- удержание OK
    cap_secs = 4 * 3600,         -- сколько эфира хранить
    idle_secs = 4 * 3600,        -- сколько держать запись, пока канал не смотрят
}
opt.read_options(o, 'slimhub_tv')

local W, H = 1280, 720
local function send(...) mp.commandv('script-message', 'slimhub-tv', ...) end

-- цвета ASS: &HBBGGRR& (из #RRGGBB)
local function ass(hex)
    local r, g, b = tostring(hex):match('^#?(%x%x)(%x%x)(%x%x)$')
    if not r then return '&HFFFFFF&' end
    return '&H' .. (b .. g .. r):upper() .. '&'
end
local C = {
    accent = ass(o.accent), white = '&HFFFFFF&', black = '&H000000&',
    soft = '&HDFD4C9&', dim = '&HA7988B&',                 -- #C9D4DF, #8B98A7
    -- цвета окон проекта: #262932 окно, #181A20 карточка, #2E313B карточка в фокусе, #4ADE80 выбор, #FFE600 внимание
    win = '&H322926&', card = '&H201A18&', cardFocus = '&H3B312E&', green = '&H80DE4A&', red = '&H303BFF&',
}

local S = {
    banner = nil,      -- {title, l1, l2, hints, L} от приложения
    info = false,      -- плашка сведений видна
    panel = nil,       -- список каналов: {items, L}
    pidx = 1,          -- выбранная строка списка
    rec = false,       -- запись эфира идёт (началась с паузы)
    toast = nil,
    confirm = nil,     -- подтверждение смены канала во время записи: {run, at: 1 отмена | 2 переключить}
}
local info_timer, toast_timer, idle_timer
local overlay = mp.create_osd_overlay('ass-events')
overlay.res_x, overlay.res_y = W, H

local function L(key, default)
    local panel, banner = S.panel and S.panel.L, S.banner and S.banner.L
    return (panel and panel[key]) or (banner and banner[key]) or default or key
end

------------------------------------------------------------------------
-- рисование

local buf
local function add(s) buf[#buf + 1] = s end
local function esc(s)
    return (tostring(s or ''):gsub('\\', '\\\226\129\160'):gsub('{', '\\{'):gsub('}', '\\}'):gsub('\n', ' '))
end
-- непрозрачность 0..1 → альфа ASS (00 — непрозрачно)
local function op(x) return string.format('&H%02X&', math.max(0, math.min(255, math.floor(255 * (1 - x) + 0.5)))) end

local function rrect_path(x, y, w, h, r)
    r = math.min(r, w / 2, h / 2)
    local k = r * 0.4477
    local x2, y2 = x + w, y + h
    return string.format(
        'm %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d %d %d %d %d',
        x + r, y, x2 - r, y, x2 - k, y, x2, y + k, x2, y + r, x2, y2 - r, x2, y2 - k, x2 - k, y2, x2 - r, y2,
        x + r, y2, x + k, y2, x, y2 - k, x, y2 - r, x, y + r, x, y + k, x + k, y, x + r, y)
end

local function shape(c, alpha, x, y, w, h, r)
    add(string.format('{\\an7\\pos(0,0)\\bord0\\shad0\\1c%s\\1a%s\\p1}%s{\\p0}', c, op(alpha), rrect_path(x, y, w, h, r)))
end

-- скруглённый прямоугольник; border — цвет рамки (толщина bw), fill поверх неё
local function box(x, y, w, h, r, fill, fo, border, bo, bw)
    if border then
        bw = bw or 1
        shape(border, bo or 1, x, y, w, h, r)
        shape(C.win, 1, x + bw, y + bw, w - 2 * bw, h - 2 * bw, math.max(0, r - bw))
        shape(fill, fo, x + bw, y + bw, w - 2 * bw, h - 2 * bw, math.max(0, r - bw))
    else
        shape(fill, fo, x, y, w, h, r)
    end
end

local function rect(x, y, w, h, fill, fo)
    add(string.format('{\\an7\\pos(0,0)\\bord0\\shad0\\1c%s\\1a%s\\p1}m %d %d l %d %d %d %d %d %d{\\p0}',
        fill, op(fo), x, y, x + w, y, x + w, y + h, x, y + h))
end

local function circle(cx, cy, r, fill, fo) box(cx - r, cy - r, 2 * r, 2 * r, r, fill, fo) end

-- текст: an — выравнивание ASS (7 левый верх, 4 левый центр, 5 центр, 6 правый центр)
local function text(x, y, s, size, color, bold, an, alpha)
    add(string.format('{\\an%d\\pos(%d,%d)\\fn%s\\fs%d\\b%d\\bord0\\shad0\\1c%s\\1a%s}%s',
        an or 7, x, y, o.font, size, bold and 1 or 0, color or C.white, op(alpha or 1), esc(s)))
end

local function icon(x, y, s, path, color, alpha)
    add(string.format('{\\an7\\pos(%d,%d)\\fscx%d\\fscy%d\\bord0\\shad0\\1c%s\\1a%s\\p1}%s{\\p0}',
        x, y, s * 100, s * 100, color, op(alpha or 1), path))
end
local CHEVRON = 'm 8 5.500 l 9.500 4 l 17.500 12 l 9.500 20 l 8 18.500 l 14.500 12'     -- стрелка вправо: свернуть

local function chars(s) return select(2, tostring(s):gsub('[%z\1-\127\194-\244][\128-\191]*', '')) end
-- примерная ширина текста Inter (для раскладки подсказок)
local function tw(s, size) return chars(s) * size * 0.56 end
local function cut(s, n)
    s = tostring(s or '')
    if chars(s) <= n then return s end
    local out, count = {}, 0
    for ch in s:gmatch('[%z\1-\127\194-\244][\128-\191]*') do
        count = count + 1
        if count > n then break end
        out[#out + 1] = ch
    end
    return table.concat(out) .. '…'
end
local function hms(sec)
    sec = math.max(0, math.floor((sec or 0) + 0.5))
    return string.format('%d:%02d:%02d', math.floor(sec / 3600), math.floor(sec % 3600 / 60), sec % 60)
end

-- строка подсказок, как в «Музыке» и Фильмотеке: клавиша в тонкой рамке, рядом действие
local function foot(x, y, hints, right)
    rect(x, y, right - x, 1, C.white, 0.08)
    local cx, cy = x, y + 26
    for _, h in ipairs(hints) do
        local kw = math.floor(tw(h[1], 14) + 16)
        box(cx, cy - 12, kw, 24, 6, C.black, 0, C.white, 0.2, 1)
        text(cx + math.floor(kw / 2), cy, h[1], 14, C.soft, false, 5)
        text(cx + kw + 6, cy, h[2], 14, C.dim, false, 4)
        cx = cx + kw + 6 + math.floor(tw(h[2], 14)) + 20
    end
end

------------------------------------------------------------------------
-- запись эфира: кэш mpv на диске, лимит по размеру подбирается под битрейт канала

local function MiB(n) return string.format('%dMiB', n) end
local function set_cache_limits(fwd_mib, back_mib)
    mp.set_property('demuxer-max-bytes', MiB(fwd_mib))
    mp.set_property('demuxer-max-back-bytes', MiB(back_mib))
end
local IDLE_FWD, IDLE_BACK = 64, 32       -- пока не пишем: как у обычного плеера
local MAX_MIB = 8 * 1024                 -- не больше 8 ГБ на каждый предел

-- записанный отрезок: (начало, конец) в секундах потока
local function span()
    local st = mp.get_property_native('demuxer-cache-state')
    local rs = st and st['seekable-ranges']
    if not rs or #rs == 0 then return nil end
    local r = rs[#rs]
    return r.start, r['end'], st
end

local function recorded()
    local s, e = span()
    if not s then return 0, 0 end
    local pos = mp.get_property_number('time-pos') or e
    return math.min(o.cap_secs, math.max(0, e - s)), math.max(0, e - pos)
end

-- пределы под 4 часа: по измеренному битрейту, пока он неизвестен — по 2 ГБ
local function fit_limits()
    if not S.rec then return end
    local s, e, st = span()
    local bytes = st and st['total-bytes']
    local mib = 2048
    if s and bytes and e - s > 10 then
        mib = math.ceil(bytes / (e - s) * o.cap_secs * 1.08 / 1048576)
    end
    mib = math.max(256, math.min(MAX_MIB, mib))
    set_cache_limits(mib, mib)
end

local function start_rec()
    S.rec = true
    fit_limits()
end

-- канал не смотрят (пауза, в том числе после ухода на другой экран): по истечении срока закрыть просмотр
local function watch_idle(paused)
    if idle_timer then idle_timer:kill(); idle_timer = nil end
    if paused then idle_timer = mp.add_timeout(o.idle_secs, function() idle_timer = nil; send('back') end) end
end

local function reset_rec()
    S.rec = false
    set_cache_limits(IDLE_FWD, IDLE_BACK)
end

------------------------------------------------------------------------
-- экран

local function draw_hints_foot(x, right)
    local hints = {}
    local paused = mp.get_property_native('pause')
    for _, h in ipairs((S.banner and S.banner.hints) or {}) do
        local label = h[2]
        if h[1] == 'Play' then label = paused and L('resume', label) or L('pause', label) end
        hints[#hints + 1] = { h[1], label }
    end
    foot(x, H - 52, hints, right)
end

local function draw_info()
    local b = S.banner
    if not b then return end
    -- затемнение снизу
    local y0, steps = 430, 20
    local hh = (H - y0) / steps
    for i = 0, steps - 1 do
        local t = (i + 0.5) / steps
        rect(0, math.floor(y0 + i * hh), W, math.ceil(hh) + 1, C.black, math.min(0.86, 0.86 * t / 0.4))
    end
    local len, behind = recorded()
    if S.rec and len > 0 then
        -- шкала записи: слева начало записи, справа прямой эфир
        local x, w, y = 48, W - 96, 462
        local p = len > 0 and math.max(0, math.min(1, (len - behind) / len)) or 1
        box(x, y, w, 8, 4, C.white, 0.22)
        box(x, y, math.max(8, math.floor(w * p)), 8, 4, C.accent, 1)
        circle(x + math.floor(w * p), y + 4, 9, C.white, 1)
        if behind > 1 then
            text(x, y + 28, '−' .. hms(behind), 16, C.white, true, 7)
            text(x + w, y + 28, string.format(L('rec_from', 'запись с −%s'), hms(len)) .. '    ' .. L('to_live', 'к прямому эфиру') .. ' ▶▶',
                16, C.green, false, 9)
        else
            text(x, y + 28, L('now', 'сейчас'), 16, C.white, true, 7)
            text(x + w, y + 28, L('live', 'прямой эфир'), 16, C.green, true, 9)
        end
    end
    text(48, 548, cut(b.title, 60), 40, C.white, true, 7)
    text(48, 598, cut(b.l1, 90), 21, C.soft, false, 7)
    local l2 = b.l2 or ''
    if S.rec and len > 0 then
        l2 = l2 .. ' · ' .. string.format(L('rec_of', 'запись %s из %s'), hms(len), hms(o.cap_secs))
        if len >= o.cap_secs then l2 = l2 .. ', ' .. L('overwrite', 'старое перезаписывается') end
    end
    text(48, 630, cut(l2, 120), 19, C.dim, false, 7)
    draw_hints_foot(48, W - 48)
end

-- идёт запись: сверху только красная точка
local function draw_rec_dot()
    if S.rec then circle(62, 54, 9, C.red, 1) end
end

-- кнопки подтверждения: «Отмена» слева
local BTN_W, BTN_H, BTN_Y = 220, 52, 400
local BTN_X = { W / 2 - BTN_W - 8, W / 2 + 8 }

local function draw_confirm()
    rect(0, 0, W, H, C.black, 0.6)
    box(W / 2 - 320, 236, 640, 248, 18, C.win, 1)
    text(W / 2, 292, L('rec_title', 'Идёт запись эфира'), 28, C.white, true, 5)
    text(W / 2, 346, L('rec_text', 'При переключении запись будет остановлена и удалена.'), 18, C.soft, false, 5)
    local labels = { L('cancel', 'Отмена'), L('switch', 'Переключить') }
    for i, label in ipairs(labels) do
        if S.confirm.at == i then
            box(BTN_X[i], BTN_Y, BTN_W, BTN_H, 14, C.card, 1, C.accent, 1, 2)
        else
            box(BTN_X[i], BTN_Y, BTN_W, BTN_H, 14, C.card, 1)
        end
        text(BTN_X[i] + BTN_W / 2, BTN_Y + BTN_H / 2, label, 18, C.white, true, 5)
    end
end

local VISIBLE = 7
local function draw_panel()
    local p = S.panel
    rect(0, 0, W, H, C.black, 0.5)
    local px, pw = W - 440, 440
    rect(px, 0, pw, H, C.win, 1)
    text(px + 32, 51, p.L and p.L.title or 'Каналы', 26, C.white, true, 4)
    box(W - 76, 28, 44, 44, 12, C.card, 1)                      -- стрелка «свернуть» для мыши; с пульта — Back
    icon(W - 66, 38, 1, CHEVRON, C.soft, 1)
    local n = #p.items
    if S.pidx > n then S.pidx = n end
    if S.pidx < 1 then S.pidx = 1 end
    local top = math.max(0, math.min(n - VISIBLE, S.pidx - 1 - math.floor(VISIBLE / 2)))
    local y = 96
    for i = top + 1, math.min(n, top + VISIBLE) do
        local r = p.items[i]
        local foc = i == S.pidx
        if foc then box(px + 32, y, pw - 64, 60, 14, C.cardFocus, 1, C.accent, 1, 2) else box(px + 32, y, pw - 64, 60, 14, C.card, 1) end
        -- радиокнопка: текущий канал — зелёная точка
        circle(px + 62, y + 30, 9, r.cur and C.green or C.white, r.cur and 1 or 0.35)
        circle(px + 62, y + 30, 7, foc and C.cardFocus or C.card, 1)
        if r.cur then circle(px + 62, y + 30, 5, C.green, 1) end
        text(px + 88, y + 21, cut(r.n, 24), 17, r.cur and C.white or C.soft, true, 4)
        text(px + 88, y + 42, cut(r.sub or '', 34), 13, C.dim, false, 4)
        if r.fav and r.fav ~= '' then
            box(px + pw - 32 - 18 - 26, y + 17, 26, 26, 7, C.win, 1)
            text(px + pw - 32 - 18 - 13, y + 30, r.fav, 15, C.white, true, 5)
        end
        y = y + 70
    end
    local l = p.L or {}
    foot(px + 32, H - 52, { { '↑ ↓', l.select or 'выбор' }, { 'OK', l.play or 'включить' }, { 'Back', l.close or 'закрыть' } }, px + pw - 32)
end

local function render()
    buf = {}
    if S.panel then
        draw_panel()
    else
        if S.info or mp.get_property_native('pause') then draw_info() end
        draw_rec_dot()
    end
    if S.confirm then draw_confirm() end
    if S.toast then
        local w = math.floor(tw(S.toast, 17) + 44)
        box(math.floor((W - w) / 2), 40, w, 44, 14, C.win, 1)
        text(math.floor(W / 2), 62, S.toast, 17, C.white, false, 5)
    end
    if #buf == 0 then
        overlay:remove()
    else
        overlay.data = table.concat(buf, '\n')
        overlay:update()
    end
end

local function show_info(seconds)
    S.info = true
    if info_timer then info_timer:kill() end
    info_timer = mp.add_timeout(seconds or o.info_secs, function() S.info = false; render() end)
    render()
end

local function toast(msg)
    S.toast = msg
    if toast_timer then toast_timer:kill() end
    toast_timer = mp.add_timeout(2.2, function() S.toast = nil; render() end)
    render()
end

mp.register_script_message('slimhub-tv-banner', function(json)
    local b = utils.parse_json(json or '')
    if type(b) ~= 'table' then return end
    S.banner = b
    show_info()
end)

mp.register_script_message('slimhub-tv-channels', function(json)
    local p = utils.parse_json(json or '')
    if type(p) ~= 'table' or type(p.items) ~= 'table' or #p.items == 0 then return end
    S.panel = p
    S.pidx = tonumber(p.at) or 1
    S.info = false
    render()
end)

mp.register_script_message('slimhub-tv-toast', function(msg) toast(msg) end)

-- другой канал: запись начинается заново, пауза снимается
mp.register_event('start-file', function()
    reset_rec()
    S.panel, S.confirm = nil, nil
    mp.set_property_native('pause', false)
    render()
end)

mp.observe_property('pause', 'bool', function(_, paused)
    watch_idle(paused)
    if paused then
        if not S.rec then start_rec() end
        show_info(3600)
    else
        show_info(3)
    end
end)

mp.add_periodic_timer(1, function()
    if S.panel then return end
    if S.info or S.rec then render() end
end)
mp.add_periodic_timer(10, fit_limits)

------------------------------------------------------------------------
-- кнопки

local function toggle_pause()
    if mp.get_property_native('pause') then
        mp.set_property_native('pause', false)
    else
        mp.set_property_native('pause', true)     -- запись начнёт observe_property
    end
end

local function seek(dir, step)
    if not S.rec then return toast(L('no_rec', 'Записи пока нет: нажмите Play/Pause, чтобы начать запись')) end
    local s, e = span()
    local pos = mp.get_property_number('time-pos')
    if not s or not pos then return end
    local target = pos + dir * (step or o.seek_step)
    if dir > 0 and target >= e - 2 then
        mp.commandv('seek', math.max(s, e - 1), 'absolute+exact')       -- дошли до прямого эфира
        mp.set_property_native('pause', false)
    else
        mp.commandv('seek', math.max(s, target), 'absolute+exact')
    end
    show_info()
end

local function close_panel() S.panel = nil; render() end

-- смена канала или потока обрывает запись: пока она идёт, сначала спросить (фокус на «Отмена»)
local function guard(run)
    if not S.rec then return run() end
    S.confirm = { run = run, at = 1 }
    render()
end

local function answer(at)
    local c = S.confirm
    if not c then return end
    S.confirm = nil
    render()
    if at == 2 then c.run() end
end

local function switch(...)
    local args = { ... }
    guard(function() send((table.unpack or unpack)(args)) end)
end

local function bind(keys, name, fn, repeatable)
    local n = 0
    for k in tostring(keys):gmatch('%S+') do
        n = n + 1
        mp.add_forced_key_binding(k, 'slimhub-tv-' .. name .. n, fn, { repeatable = repeatable or false })
    end
end

bind('LEFT', 'left', function()
    if S.confirm then S.confirm.at = 1; return render() end
    if S.panel then return end
    switch('prev')
end)
bind('RIGHT', 'right', function()
    if S.confirm then S.confirm.at = 2; return render() end
    if S.panel then return end
    switch('next')
end)
bind('UP', 'up', function()
    if S.confirm then return end
    if S.panel then S.pidx = math.max(1, S.pidx - 1); return render() end
    send('channels')                          -- приложение пришлёт список (slimhub-tv-channels)
end, true)
bind('DOWN', 'down', function()
    if S.confirm then return end
    if S.panel then S.pidx = math.min(#S.panel.items, S.pidx + 1); return render() end
    show_info()
end, true)

-- OK: коротко (по отпусканию) — сведения или «продолжить», удержание — потоки
local hold
local function ok_short()
    if mp.get_property_native('pause') then
        mp.set_property_native('pause', false)
    else
        show_info()
    end
end
local function ok_down()
    if S.confirm then return answer(S.confirm.at) end
    if S.panel then
        local at, item = S.pidx, S.panel.items[S.pidx]
        S.panel = nil
        render()
        if item and item.cur then return end
        return switch('pick', tostring(at - 1))
    end
    return true
end
local function ok_key(t)
    if t.event == 'down' then
        if hold then hold:kill(); hold = nil end
        if ok_down() then
            hold = mp.add_timeout(o.hold_secs, function() hold = nil; switch('menu') end)
        end
    elseif t.event == 'up' then
        if hold then hold:kill(); hold = nil; ok_short() end
    elseif t.event == 'press' then            -- пульт без отпускания клавиши
        if ok_down() then ok_short() end
    end
end
for i, k in ipairs({ 'ENTER', 'KP_ENTER' }) do
    mp.add_forced_key_binding(k, 'slimhub-tv-ok' .. i, ok_key, { complex = true })
end

local function idle() return not S.panel and not S.confirm end
-- кнопка «Пуск/пауза/стоп» пульта приходит под разными именами, а настройки дают не все: эти привязаны всегда
bind(o.key_play .. ' PLAYPAUSE PLAY PAUSE PLAYONLY PAUSEONLY STOP', 'play', function() if idle() then toggle_pause() end end)
bind(o.key_rewind, 'rewind', function() if idle() then seek(-1) end end)
bind(o.key_forward, 'forward', function() if idle() then seek(1) end end)
bind('PREV', 'track-back', function() if idle() then seek(-1, o.track_step) end end)
bind('NEXT', 'track-forward', function() if idle() then seek(1, o.track_step) end end)
bind(o.key_back, 'back', function()
    if S.confirm then return answer(1) end
    if S.panel then return close_panel() end
    send('back')
end)
bind('CLOSE_WIN', 'close', function() send('back') end)
bind(o.key_menu, 'menu', function() if idle() then switch('menu') end end)
for d = 1, 9 do
    bind(d .. ' KP' .. d, 'digit' .. d, function() if not S.confirm then switch('digit', tostring(d)) end end)
end
-- мышь и палец: кнопки подтверждения, стрелка в списке сворачивает его, в остальном щелчок показывает сведения
bind('MBTN_LEFT', 'click', function()
    local m = mp.get_mouse_pos()
    local ow, oh = mp.get_osd_size()
    local x, y = -1, -1
    if m and ow and ow > 0 then x, y = m.x * W / ow, m.y * H / oh end
    if S.confirm then
        for i = 1, 2 do
            if x >= BTN_X[i] and x <= BTN_X[i] + BTN_W and y >= BTN_Y and y <= BTN_Y + BTN_H then return answer(i) end
        end
        return
    end
    if S.panel then
        if x >= W - 76 and x <= W - 32 and y >= 28 and y <= 72 then close_panel() end
        return
    end
    show_info()
end)
