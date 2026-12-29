-- Slimhub «Фильмотека»: элементы управления плеера mpv для пульта (вместо встроенного osc).
-- Запуск: mpv --osc=no --osd-bar=no --script=slimhub-osc.lua
--   --script-opts-append=slimhub_osc-meta=2023 · Драма, триллер · 16+
--   --script-opts-append=slimhub_osc-badge=4K HDR
-- Название берётся из --force-media-title.
--
-- Пульт: ←/→ ±10 с · OK пауза · ↑ звук и субтитры · ↓ кнопки · Back выход (к фильму).
-- Позицию просмотра хранит Jellyfin (player.py), поэтому выход — обычный quit, без watch-later.
-- Рисуется в координатах 1280 × (720…800, по пропорциям экрана) и масштабируется под экран.

local mp = require 'mp'
local opt = require 'mp.options'

local o = {
    meta = '',
    badge = '',
    hide_after = 4,      -- секунд до скрытия во время воспроизведения
    seek_step = 10,
    font = 'Inter',
    lang = 'ru',
    accent = '#C91D28',        -- тема лаунчера (cinema/themes.py): акцент, светлый акцент, цвет значков на заливке
    accent_light = '#FF6B73',
    ink = '#FFFFFF',
    -- кнопки из Настройки → Кнопки: имена клавиш mpv через пробел (slimhub/keymap.py)
    key_play = '',
    key_rewind = '',
    key_forward = '',
    key_back = '',
    key_menu = '',
}
opt.read_options(o, 'slimhub_osc')

local T = {
    ru = { sound = 'Звук', subs = 'Субтитры', speed = 'Скорость', off = 'Выключены', sec = 'с',
           left = 'осталось', ends = 'закончится в', h = 'ч', min = 'мин',
           hint_seek = '±10 с', hint_ok = 'пауза', hint_up = 'звук и субтитры', hint_down = 'кнопки',
           hint_back = 'к фильму', panel_hint = '↑/↓ выбрать · OK подтвердить · ←/→ звук/субтитры · Back закрыть',
           track = 'Дорожка', unknown = 'неизвестно' },
    de = { sound = 'Ton', subs = 'Untertitel', speed = 'Tempo', off = 'Aus', sec = 's',
           left = 'noch', ends = 'Ende um', h = 'Std', min = 'Min',
           hint_seek = '±10 s', hint_ok = 'Pause', hint_up = 'Ton und Untertitel', hint_down = 'Tasten',
           hint_back = 'zurück', panel_hint = '↑/↓ wählen · OK bestätigen · ←/→ Ton/Untertitel · Back schließen',
           track = 'Spur', unknown = 'unbekannt' },
    en = { sound = 'Audio', subs = 'Subtitles', speed = 'Speed', off = 'Off', sec = 's',
           left = '', ends = 'ends at', h = 'h', min = 'min',
           hint_seek = '±10 s', hint_ok = 'pause', hint_up = 'audio & subtitles', hint_down = 'buttons',
           hint_back = 'back', panel_hint = '↑/↓ select · OK confirm · ←/→ audio/subtitles · Back close',
           track = 'Track', unknown = 'unknown' },
}
local L = T[o.lang] or T.ru

-- Полотно: ширина 1280, высота по пропорциям экрана (16:9 → 720, 16:10 → 800). Иначе на экране не 16:9 всё
-- растягивается неравномерно: кнопки и круги выглядят сплюснутыми с боков. Нижняя часть (прогресс, кнопки)
-- рисуется со сдвигом B = H − 720, чтобы оставаться у нижнего края.
local W, H, B = 1280, 720, 0
local SPEEDS = { 1.0, 1.25, 1.5, 2.0 }
local LANGS = { rus = 'Русский', ru = 'Русский', eng = 'English', en = 'English', ger = 'Deutsch', deu = 'Deutsch',
                de = 'Deutsch', ukr = 'Українська', fre = 'Français', fra = 'Français', spa = 'Español',
                ita = 'Italiano', jpn = '日本語', jap = '日本語' }

-- цвета ASS: &HBBGGRR& (из #RRGGBB)
local function ass(hex)
    local r, g, b = tostring(hex):match('^#?(%x%x)(%x%x)(%x%x)$')
    if not r then return '&HFFFFFF&' end
    return '&H' .. (b .. g .. r):upper() .. '&'
end
local C = {
    accent = ass(o.accent), accentLight = ass(o.accent_light), dark = ass(o.ink),
    text = '&HF3EDE6&', muted = '&HCCC0B4&', dim = '&HA7988B&', soft = '&HDFD4C9&',
    panel = '&H221A14&', black = '&H0A0604&', white = '&HFFFFFF&',
    -- боковое меню звука и субтитров: цвета окон проекта (#262932 окно, #181A20 карточка, #2E313B карточка в фокусе, #4ADE80 выбор)
    win = '&H322926&', card = '&H201A18&', cardFocus = '&H3B312E&', green = '&H80DE4A&',
}

local state = {
    visible = true,      -- элементы видны
    focus = nil,         -- nil — без фокуса на кнопках; иначе индекс кнопки
    panel = nil,         -- nil | 'audio' | 'sub'
    pidx = 1,            -- выбранная строка в панели
    speed_i = 1,
}
local hide_timer
local overlay = mp.create_osd_overlay('ass-events')
overlay.res_x, overlay.res_y = W, H

------------------------------------------------------------------------
-- рисование

local function esc(s)
    s = tostring(s or '')
    return (s:gsub('\\', '\\\226\129\160'):gsub('{', '\\{'):gsub('}', '\\}'):gsub('\n', ' '))
end

local function a(alpha) return string.format('&H%02X&', math.max(0, math.min(255, math.floor(alpha + 0.5)))) end
-- непрозрачность 0..1 → альфа ASS (00 — непрозрачно)
local function op(x) return a(255 * (1 - x)) end

local buf
local function add(s) buf[#buf + 1] = s end

local function rrect_path(x, y, w, h, r)
    r = math.min(r, w / 2, h / 2)
    local k = r * 0.4477
    local x2, y2 = x + w, y + h
    return string.format(
        'm %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d %d %d %d %d',
        x + r, y, x2 - r, y, x2 - k, y, x2, y + k, x2, y + r, x2, y2 - r, x2, y2 - k, x2 - k, y2, x2 - r, y2,
        x + r, y2, x + k, y2, x, y2 - k, x, y2 - r, x, y + r, x, y + k, x + k, y, x + r, y)
end

-- прямоугольник со скруглением; fill — цвет, fo — непрозрачность заливки, border — цвет рамки, bo — её непрозрачность
local function box(x, y, w, h, r, fill, fo, border, bo, bw)
    local function shape(c, alpha, xx, yy, ww, hh, rr)
        add(string.format('{\\an7\\pos(0,0)\\bord0\\shad0\\1c%s\\1a%s\\p1}%s{\\p0}', c, op(alpha),
            rrect_path(xx, yy, ww, hh, rr)))
    end
    if border then
        -- рамка: внешняя фигура цвета рамки, затем «выбитая» середина фоном панели и поверх неё заливка
        bw = bw or 1
        shape(border, bo, x, y, w, h, r)
        local ir = math.max(0, r - bw)
        if fo < 1 then shape(C.panel, 1, x + bw, y + bw, w - 2 * bw, h - 2 * bw, ir) end
        shape(fill, fo, x + bw, y + bw, w - 2 * bw, h - 2 * bw, ir)
    else
        shape(fill, fo, x, y, w, h, r)
    end
end

local function rect(x, y, w, h, fill, fo)
    add(string.format('{\\an7\\pos(0,0)\\bord0\\shad0\\1c%s\\1a%s\\p1}m %d %d l %d %d %d %d %d %d{\\p0}',
        fill, op(fo), x, y, x + w, y, x + w, y + h, x, y + h))
end

local function circle(cx, cy, r, fill, fo)
    box(cx - r, cy - r, 2 * r, 2 * r, r, fill, fo)
end

-- вертикальный градиент полосами
local function vgrad(y0, y1, from, to, steps)
    steps = steps or 24
    local hh = (y1 - y0) / steps
    for i = 0, steps - 1 do
        local t = (i + 0.5) / steps
        local ya, yb = math.floor(y0 + i * hh + 0.5), math.floor(y0 + (i + 1) * hh + 0.5)
        rect(0, ya, W, yb - ya, C.black, from + (to - from) * t)
    end
end

-- текст: an — выравнивание ASS (7 — левый верх, 9 — правый верх, 5 — центр, 4 — левый центр, 6 — правый центр)
local function text(x, y, s, size, color, bold, an, alpha)
    add(string.format('{\\an%d\\pos(%d,%d)\\fn%s\\fs%d\\b%d\\bord0\\shad0\\1c%s\\1a%s}%s',
        an or 7, x, y, o.font, size, bold and 1 or 0, color or C.text, op(alpha or 1), s))
end

-- иконка: путь в квадрате 24×24, масштаб s, цвет
local function icon(x, y, s, path, color, alpha)
    add(string.format('{\\an7\\pos(%d,%d)\\fscx%d\\fscy%d\\bord0\\shad0\\1c%s\\1a%s\\p1}%s{\\p0}',
        x, y, s * 100, s * 100, color, op(alpha or 1), path))
end

-- контурные иконки как набор тонких фигур (ASS рисует только заливку)
local ICON = {
    play = 'm 7 4 l 20 12 l 7 20',
    pause = 'm 6 4 l 10 4 l 10 20 l 6 20 m 14 4 l 18 4 l 18 20 l 14 20',
    rew = 'm 11 6 l 11 18 l 2 12 m 21 6 l 21 18 l 12 12',
    fwd = 'm 13 6 l 13 18 l 22 12 m 3 6 l 3 18 l 12 12',
    speaker = 'm 3 9 l 7 9 l 12 5 l 12 19 l 7 15 l 3 15 m 15 9 l 16 8 b 18.5 10 18.5 14 16 16 l 15 15 b 17 13.5 17 10.5 15 9 m 18 6 l 19 5 b 23 9 23 15 19 19 l 18 18 b 21.5 14.5 21.5 9.5 18 6',
    cc = 'm 3 5 l 21 5 l 21 19 l 3 19 m 5 7 l 5 17 l 19 17 l 19 7 m 7 10 l 11 10 l 11 12 l 7 12 m 13 10 l 17 10 l 17 12 l 13 12 m 7 14 l 9 14 l 9 15.5 l 7 15.5 m 11 14 l 17 14 l 17 15.5 l 11 15.5',
    gauge = 'm 3 18 b 3 8 21 8 21 18 l 19 18 b 19 10.5 5 10.5 5 18 m 11 17 l 15.5 10.5 l 17 11.5 l 13 18',
    back = 'm 15 4 l 17 6 l 11 12 l 17 18 l 15 20 l 7 12',
    chevron = 'm 8 5.500 l 9.500 4 l 17.500 12 l 9.500 20 l 8 18.500 l 14.500 12',   -- стрелка вправо: свернуть панель
}

------------------------------------------------------------------------
-- данные

local function hms(sec)
    sec = math.max(0, math.floor((sec or 0) + 0.5))
    return string.format('%d:%02d:%02d', math.floor(sec / 3600), math.floor(sec % 3600 / 60), sec % 60)
end

local function lang_name(t)
    local l = t.lang and LANGS[t.lang:lower()] or (t.lang and t.lang:upper()) or nil
    return l
end

local function track_label(t)
    local name = t.title
    local lang = lang_name(t)
    if name and lang and not name:lower():find(lang:lower(), 1, true) then name = lang .. ' · ' .. name end
    name = name or lang or (L.track .. ' ' .. t.id)
    return name
end

local function track_sub(t)
    local parts = {}
    if t.codec then parts[#parts + 1] = t.codec:upper():gsub('SUBRIP', 'SRT'):gsub('HDMV_PGS_SUBTITLE', 'PGS') end
    if t['demux-channel-count'] then
        local ch = t['demux-channel-count']
        parts[#parts + 1] = (ch == 6 and '5.1') or (ch == 8 and '7.1') or (ch == 2 and '2.0') or (ch .. ' ch')
    end
    if t.forced then parts[#parts + 1] = 'forced' end
    if t.external then parts[#parts + 1] = 'ext' end
    return table.concat(parts, ' · ')
end

local function tracks(kind)
    local list = {}
    for _, t in ipairs(mp.get_property_native('track-list') or {}) do
        if t.type == kind then list[#list + 1] = t end
    end
    return list
end

local function current(kind)
    for _, t in ipairs(tracks(kind)) do if t.selected then return t end end
end

-- строки панели: для субтитров первой идёт «Выключены»
local function panel_rows()
    local kind = state.panel == 'audio' and 'audio' or 'sub'
    local rows = {}
    if kind == 'sub' then rows[1] = { id = 'no', t = L.off, sub = '', on = current('sub') == nil } end
    for _, t in ipairs(tracks(kind)) do
        rows[#rows + 1] = { id = t.id, t = track_label(t), sub = track_sub(t), on = t.selected }
    end
    return rows
end

local function cut(s, n)
    if #s == 0 then return s end
    local out, count = {}, 0
    for ch in s:gmatch('[%z\1-\127\194-\244][\128-\191]*') do
        count = count + 1
        if count > n then return table.concat(out) .. '…' end
        out[#out + 1] = ch
    end
    return s
end

-- примерная ширина текста Inter (для раскладки кнопок)
local function tw(s, size)
    local n = 0
    for _ in tostring(s):gmatch('[%z\1-\127\194-\244][\128-\191]*') do n = n + 1 end
    return n * size * 0.56
end

------------------------------------------------------------------------
-- кнопки

local buttons -- пересобираются при каждой отрисовке
local function button_defs()
    local au, sb = current('audio'), current('sub')
    local paused = mp.get_property_native('pause')
    return {
        { id = 'audio', label = L.sound, sub = au and cut(track_label(au), 16) or '—', icon = ICON.speaker, side = 'l',
          act = function() state.panel = 'audio' end },
        { id = 'sub', label = L.subs, sub = sb and cut(track_label(sb), 16) or L.off, icon = ICON.cc, side = 'l',
          act = function() state.panel = 'sub' end },
        { id = 'rew', label = '10 ' .. L.sec, icon = ICON.rew, side = 'c', iconFirst = true,
          act = function() mp.commandv('seek', -o.seek_step, 'relative', 'exact') end },
        { id = 'play', big = true, icon = paused and ICON.play or ICON.pause, side = 'c',
          act = function() mp.commandv('cycle', 'pause') end },
        { id = 'fwd', label = '10 ' .. L.sec, icon = ICON.fwd, side = 'c', iconFirst = false,
          act = function() mp.commandv('seek', o.seek_step, 'relative', 'exact') end },
        { id = 'speed', label = L.speed, sub = (string.format('%g', SPEEDS[state.speed_i]):gsub('%.', ',')) .. '×',
          icon = ICON.gauge, side = 'r',
          act = function()
              state.speed_i = state.speed_i % #SPEEDS + 1
              mp.set_property_number('speed', SPEEDS[state.speed_i])
          end },
    }
end

local function button_width(b)
    if b.big then return 80 end
    local w = 22 + 26 + 10 + 22
    local lw = tw(b.label or '', 16)
    if b.sub then lw = math.max(lw, tw(b.sub, 13)) end
    return math.floor(w + lw)
end

local function draw_button(b, x, focused)
    local y, h = 594 + B, 64
    if b.big then
        y, h = 586 + B, 80
        local fill = focused and C.accentLight or C.accent
        if focused then box(x - 4, y - 4, b.w + 8, h + 8, 28, C.white, 0.9) end
        box(x, y, b.w, h, 24, fill, 1)
        icon(x + 21, y + 21, 1.6, b.icon, C.dark)
        return
    end
    if focused then
        box(x, y, b.w, h, 18, C.accent, 0.22, C.accent, 1, 2)
    else
        box(x, y, b.w, h, 18, C.white, 0.16)
        box(x + 1, y + 1, b.w - 2, h - 2, 17, C.panel, 0.78)
    end
    local cy = y + h / 2
    if b.sub then
        icon(x + 22, cy - 13, 1.08, b.icon, C.text)
        text(x + 58, cy - 12, esc(b.label), 16, C.text, false, 4)
        text(x + 58, cy + 10, esc(b.sub), 13, C.muted, false, 4, 0.85)
    elseif b.iconFirst then
        icon(x + 22, cy - 14, 1.15, b.icon, C.text)
        text(x + 60, cy, esc(b.label), 16, C.text, false, 4)
    else
        text(x + 22, cy, esc(b.label), 16, C.text, false, 4)
        icon(x + b.w - 50, cy - 14, 1.15, b.icon, C.text)
    end
end

------------------------------------------------------------------------
-- экран

-- стрелка «свернуть» панели: правый верхний угол панели шириной 440 (отступ 32)
PANEL_X_CLOSE = W - 32 - 44

local function draw_panel()
    -- затемнение и панель справа
    rect(0, 0, W, H, C.black, 0.5)
    local px, pw = W - 440, 440
    rect(px, 0, pw, H, C.win, 1)
    -- вкладки
    local tabs = { { 'audio', L.sound }, { 'sub', L.subs } }
    local tx = px + 32
    for _, tab in ipairs(tabs) do
        local on = state.panel == tab[1]
        local w = math.floor(tw(tab[2], 22) + 28)
        if on then box(tx, 28, w, 44, 12, C.white, 0.12) end
        text(tx + 14, 50, esc(tab[2]), 22, on and C.white or C.dim, true, 4)
        tx = tx + w + 10
    end
    -- стрелка «свернуть» (для мыши и пальца; с пульта до неё не дойти — панель закрывает Back)
    box(PANEL_X_CLOSE, 28, 44, 44, 12, C.card, 1)
    icon(PANEL_X_CLOSE + 10, 38, 1, ICON.chevron, C.soft, 1)
    -- строки
    local rows = panel_rows()
    if state.pidx > #rows then state.pidx = #rows end
    if state.pidx < 1 then state.pidx = 1 end
    local y = 96
    for i, r in ipairs(rows) do
        if y > H - 90 then break end
        local foc = i == state.pidx
        if foc then
            box(px + 32, y, pw - 64, 56, 14, C.cardFocus, 1, C.accent, 1, 2)
        else
            box(px + 32, y, pw - 64, 56, 14, C.card, 1)
        end
        -- радиокнопка: выбранный пункт — зелёная точка
        circle(px + 62, y + 28, 12, r.on and C.green or C.white, r.on and 1 or 0.35)
        circle(px + 62, y + 28, 10, foc and C.cardFocus or C.card, 1)
        if r.on then circle(px + 62, y + 28, 5, C.green, 1) end
        if r.sub ~= '' then
            text(px + 88, y + 19, esc(cut(r.t, 28)), 17, r.on and C.white or C.soft, foc, 4)
            text(px + 88, y + 39, esc(cut(r.sub, 36)), 13, C.dim, false, 4)
        else
            text(px + 88, y + 28, esc(cut(r.t, 28)), 17, r.on and C.white or C.soft, foc, 4)
        end
        y = y + 64
    end
    rect(px, H - 52, pw, 1, C.white, 0.08)
    text(px + 32, H - 26, esc(L.panel_hint), 13, C.dim, false, 4)
end

local function render()
    buf = {}
    local pos = mp.get_property_number('time-pos') or 0
    local dur = mp.get_property_number('duration') or 0
    local paused = mp.get_property_native('pause')
    local title = mp.get_property('media-title') or ''

    if paused then
        circle(W / 2, H / 2 - 42, 56, C.black, 0.6)
        icon(W / 2 - 26, H / 2 - 68, 2.2, ICON.pause, C.text)
    end

    if state.visible or state.panel then
        vgrad(0, 170, 0.85, 0)
        vgrad(390 + B, H, 0, 0.92, 30)

        -- верх
        box(48, 28, 48, 48, 14, C.white, 0.16)
        box(49, 29, 46, 46, 13, C.panel, 0.78)
        icon(60, 40, 1, ICON.back, C.text)
        text(114, 30, esc(cut(title, 60)), 28, C.text, true, 7)
        if o.meta ~= '' then text(114, 66, esc(o.meta), 14, C.muted, false, 7) end
        if o.badge ~= '' then
            local bw = math.floor(tw(o.badge, 13) + 26)
            box(W - 48 - bw, 38, bw, 28, 10, C.white, 0.12)
            text(W - 48 - bw / 2, 52, esc(o.badge), 13, C.soft, true, 5)
        end

        -- прогресс
        local bx, bwid, by = 48, W - 96, 530 + B
        local frac = dur > 0 and math.min(1, pos / dur) or 0
        box(bx, by, bwid, 8, 4, C.white, 0.2)
        local cache = mp.get_property_number('demuxer-cache-time')
        if cache and dur > 0 and cache > pos then
            local cf = math.min(1, cache / dur)
            box(bx, by, math.max(8, bwid * cf), 8, 4, C.white, 0.18)
        end
        if frac > 0 then box(bx, by, math.max(8, bwid * frac), 8, 4, C.accent, 1) end
        local kx = bx + bwid * frac
        circle(kx, by + 4, 14, C.accent, 0.35)
        circle(kx, by + 4, 10, '&HFFF9F0&', 1)
        local bub = hms(pos)
        local bubx = math.max(bx + 34, math.min(bx + bwid - 34, kx))
        box(bubx - 36, by - 36, 72, 26, 8, C.panel, 0.92)
        text(bubx, by - 23, bub, 14, '&HFFF9F0&', true, 5)

        text(48, 552 + B, '{\\b1}' .. hms(pos) .. '{\\b0\\1c' .. C.soft .. '} / ' .. hms(dur), 15, C.white, false, 7)
        if dur > 0 then
            local speed = mp.get_property_number('speed') or 1
            local rest = (dur - pos) / speed
            local rmin = math.floor(rest / 60 + 0.5)
            local rtxt = (rmin >= 60) and string.format('%d %s %02d %s', math.floor(rmin / 60), L.h, rmin % 60, L.min)
                or string.format('%d %s', rmin, L.min)
            local ends = os.date('%H:%M', os.time() + math.floor(rest))
            local s = (L.left ~= '' and (L.left .. ' ') or '') .. rtxt .. ' · ' .. L.ends .. ' ' .. ends
            text(W - 48, 552 + B, esc(s), 15, C.soft, false, 9)
        end

        -- кнопки
        buttons = button_defs()
        for _, b in ipairs(buttons) do b.w = button_width(b) end
        -- одинаковая ширина: боковые кнопки (звук, субтитры, скорость) — по самой широкой, «−10 с» и «+10 с» — между собой
        local sw, cwid = 0, 0
        for _, b in ipairs(buttons) do
            if b.side ~= 'c' then sw = math.max(sw, b.w) elseif not b.big then cwid = math.max(cwid, b.w) end
        end
        for _, b in ipairs(buttons) do
            if b.side ~= 'c' then b.w = sw elseif not b.big then b.w = cwid end
        end
        local lx = 48
        for i, b in ipairs(buttons) do
            if b.side == 'l' then b.x = lx; lx = lx + b.w + 14 end
        end
        local cw = 0
        for _, b in ipairs(buttons) do if b.side == 'c' then cw = cw + b.w + 16 end end
        local cx = math.floor(W / 2 - (cw - 16) / 2)
        for _, b in ipairs(buttons) do if b.side == 'c' then b.x = cx; cx = cx + b.w + 16 end end
        local rx = W - 48
        for i = #buttons, 1, -1 do
            local b = buttons[i]
            if b.side == 'r' then b.x = rx - b.w; rx = b.x - 14 end
        end
        for i, b in ipairs(buttons) do draw_button(b, b.x, state.focus == i and not state.panel) end

        -- подсказки
        local hk = function(k, v) return '{\\b1\\1c' .. C.soft .. '}' .. k .. '{\\b0\\1c' .. C.dim .. '} ' .. v end
        local hints = table.concat({
            hk('←/→', esc(L.hint_seek)), hk('OK', esc(L.hint_ok)), hk('↑', esc(L.hint_up)),
            hk('↓', esc(L.hint_down)), hk('Back', esc(L.hint_back)) }, '      ')
        text(48, H - 21, hints, 14, C.dim, false, 4)
    end

    if state.panel then draw_panel() end

    overlay.data = table.concat(buf, '\n')
    overlay:update()
end

------------------------------------------------------------------------
-- поведение

local function keep_visible()
    return mp.get_property_native('pause') or state.panel ~= nil or state.focus ~= nil
end

local function arm_hide()
    if hide_timer then hide_timer:kill() end
    if keep_visible() then return end
    hide_timer = mp.add_timeout(o.hide_after, function()
        if not keep_visible() then state.visible = false; render() end
    end)
end

local function show()
    state.visible = true
    render()
    arm_hide()
end

local function select_row()
    local rows = panel_rows()
    local r = rows[state.pidx]
    if not r then return end
    if state.panel == 'audio' then mp.set_property('aid', tostring(r.id))
    else mp.set_property('sid', tostring(r.id)) end
end

local function open_panel(kind)
    state.panel = kind
    state.pidx = 1
    for i, r in ipairs(panel_rows()) do if r.on then state.pidx = i end end
end

local keys = {
    LEFT = function()
        if state.panel then open_panel(state.panel == 'audio' and 'sub' or 'audio')
        elseif state.focus then state.focus = math.max(1, state.focus - 1)
        else mp.commandv('seek', -o.seek_step, 'relative', 'exact') end
    end,
    RIGHT = function()
        if state.panel then open_panel(state.panel == 'audio' and 'sub' or 'audio')
        elseif state.focus then state.focus = math.min(#button_defs(), state.focus + 1)
        else mp.commandv('seek', o.seek_step, 'relative', 'exact') end
    end,
    UP = function()
        if state.panel then state.pidx = math.max(1, state.pidx - 1)
        elseif state.focus then state.focus = nil
        else open_panel('audio') end
    end,
    DOWN = function()
        if state.panel then state.pidx = math.min(#panel_rows(), state.pidx + 1)
        elseif not state.focus then state.focus = 4 end
    end,
    ENTER = function()
        if state.panel then select_row()
        elseif state.focus then
            local b = button_defs()[state.focus]
            b.act()
            if b.id == 'audio' or b.id == 'sub' then open_panel(b.id) end
        else mp.commandv('cycle', 'pause') end
    end,
    BACK = function()
        if state.panel then state.panel = nil
        elseif state.focus then state.focus = nil
        else mp.commandv('quit') end
    end,
    SPACE = function() mp.commandv('cycle', 'pause') end,
}

local function bind(name, fn)
    mp.add_forced_key_binding(name, 'slimhub-' .. name, function()
        fn()
        show()
    end, { repeatable = (name == 'LEFT' or name == 'RIGHT' or name == 'UP' or name == 'DOWN') })
end

-- Удержание «Меню» — быстрое меню избранных мест VPN поверх плеера: лаунчер открывает его по действию D-Bus
-- vpnPicker (slimhub/vpnpick.py). Удержание OK ничего не открывает: OK срабатывает сразу.
local VPN_HOLD_S = 0.65     -- как удержание «Меню» в киоске и долгое «Выкл. звук» (outputs.HOLD_MS)
local function vpn_picker()
    mp.command_native_async({ name = 'subprocess', playback_only = false, capture_stdout = true, capture_stderr = true,
        args = { 'gdbus', 'call', '--session', '--dest', 'io.github.trpromin.slimhub',
                 '--object-path', '/io/github/trpromin/slimhub',
                 '--method', 'org.freedesktop.Application.ActivateAction', 'vpnPicker', '[]', '{}' } }, function() end)
end
for _, k in ipairs({ 'LEFT', 'RIGHT', 'UP', 'DOWN' }) do bind(k, keys[k]) end
bind('ENTER', keys.ENTER); bind('KP_ENTER', keys.ENTER)
bind('MBTN_BACK', keys.BACK)   -- кнопка «назад» мыши; клавиатура и пульт — ниже, по настройкам лаунчера
bind('SPACE', keys.SPACE); bind('PLAYPAUSE', keys.SPACE); bind('PLAY', keys.SPACE); bind('PAUSE', keys.SPACE)
-- щелчок по стрелке в панели звука и субтитров сворачивает её; в остальном щелчок — пауза
local function click()
    if state.panel then
        local m, ow, oh = mp.get_mouse_pos(), mp.get_osd_size()
        if m and ow and ow > 0 then
            local x, y = m.x * W / ow, m.y * H / oh
            if x >= PANEL_X_CLOSE and x <= PANEL_X_CLOSE + 44 and y >= 28 and y <= 72 then state.panel = nil end
        end
        return
    end
    keys.SPACE()
end
bind('MBTN_LEFT', click)
bind('STOP', function() mp.commandv('quit') end)
bind('q', function() mp.commandv('quit') end)
bind('REWIND', function() mp.commandv('seek', -60, 'relative') end)
bind('FORWARD', function() mp.commandv('seek', 60, 'relative') end)
bind('XF86_STOP', function() mp.commandv('quit') end)
bind('MOUSE_MOVE', function() end)
-- свои кнопки: пуск/пауза и перемотка на минуту
local function bind_extra(list, fn)
    for name in tostring(list or ''):gmatch('%S+') do bind(name, fn) end
end
-- «Назад»: только кнопки из Настройки → Кнопки (закрыть панель дорожек / скрыть кнопки / выйти к кинотеатру).
-- Backspace и прочие «лишние» кнопки плеер не закрывают. Настроек нет (запуск вне лаунчера) — Esc и Backspace.
if o.key_back ~= '' then
    bind_extra(o.key_back, keys.BACK)
    -- встроенные Esc и Backspace mpv не должны делать своё (выход из полного экрана, сброс скорости)
    local mine = {}
    for name in o.key_back:gmatch('%S+') do mine[name] = true end
    for _, name in ipairs({ 'ESC', 'BS' }) do
        if not mine[name] then bind(name, function() end) end
    end
else
    bind('ESC', keys.BACK); bind('BS', keys.BACK)
end
-- «Меню»: у mpv на ней (и на правой кнопке мыши) своё контекстное меню — его в плеере нет.
-- Удержание «Меню» — быстрое меню VPN ; короткое нажатие ничего не делает.
do
    local used = {}
    for _, list in ipairs({ o.key_back, o.key_play, o.key_rewind, o.key_forward }) do
        for name in tostring(list or ''):gmatch('%S+') do used[name] = true end
    end
    local menu = { MENU = true }
    for name in tostring(o.key_menu or ''):gmatch('%S+') do menu[name] = true end
    for name in pairs(menu) do
        if not used[name] then
            local timer
            mp.add_forced_key_binding(name, 'slimhub-menu-' .. name, function(t)
                if t.event == 'down' then
                    if timer then timer:kill() end
                    timer = mp.add_timeout(VPN_HOLD_S, function() timer = nil; vpn_picker() end)
                elseif t.event == 'up' or t.event == 'press' then
                    -- press: клавиша без отдельного отпускания — удержания не было
                    if timer then timer:kill(); timer = nil end
                end
            end, { complex = true })
        end
    end
    for _, name in ipairs({ 'MBTN_RIGHT', 'MBTN_RIGHT_DBL' }) do
        if not used[name] then mp.add_forced_key_binding(name, 'slimhub-off-' .. name, function() end) end
    end
end
bind_extra(o.key_play, keys.SPACE)
bind_extra(o.key_rewind, function() mp.commandv('seek', -60, 'relative') end)
bind_extra(o.key_forward, function() mp.commandv('seek', 60, 'relative') end)

-- для предпросмотра и управления снаружи: script-message slimhub-osc state <panel|-> <focus|->
mp.register_script_message('state', function(panel, focus)
    state.panel = (panel ~= '-' and panel) or nil
    if state.panel then open_panel(state.panel) end
    state.focus = tonumber(focus)
    show()
end)

mp.observe_property('osd-dimensions', 'native', function(_, d)
    if d and d.w and d.h and d.w > 0 and d.h > 0 then
        H = math.floor(W * d.h / d.w + 0.5)
        B = H - 720
        overlay.res_y = H
        render()
    end
end)
mp.observe_property('pause', 'bool', function() show() end)
mp.observe_property('track-list', 'native', function() if state.visible or state.panel then render() end end)
mp.add_periodic_timer(0.5, function() if state.visible or state.panel then render() end end)
mp.register_event('file-loaded', show)
