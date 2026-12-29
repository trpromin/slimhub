-- Slimhub «ТВ»: кнопки пульта в плеере и плашка с названием канала.
-- Плеер сам ничего не решает: нажатие уходит приложению сообщением slimhub-tv (tv/player.py), оно переключает поток.
--
-- Пульт: ↑/↓ другой канал · 1–9 канал по цифре · OK название канала · Menu потоки · Back к списку каналов.
-- Home перехватывает sway; на другом экране канал ставится на паузу, после долгой паузы включается заново.
local mp = require 'mp'
local assdraw = require 'mp.assdraw'
local opt = require 'mp.options'

local o = {
    key_back = 'ESC GO_BACK',
    key_menu = 'MENU F2',
    key_play = 'PLAYPAUSE PLAY p',
    key_forward = 'FORWARD',
    key_rewind = 'REWIND',
}
opt.read_options(o, 'slimhub_tv')

local function send(...) mp.commandv('script-message', 'slimhub-tv', ...) end

local overlay = mp.create_osd_overlay('ass-events')
local hide_timer
local banner = nil

local function esc(s)
    return (tostring(s or ''):gsub('\\', '\\\239\187\191'):gsub('{', '\\{'):gsub('}', '\\}'):gsub('\n', ' '))
end

local function hide()
    overlay:remove()
end

local function draw()
    if not banner then return end
    local ass = assdraw.ass_new()
    -- затемнение снизу
    ass:new_event()
    ass:append('{\\an7\\bord0\\shad0\\1c&H000000&\\1a&H50&}')
    ass:pos(0, 0)
    ass:draw_start()
    ass:rect_cw(0, 540, 1280, 720)
    ass:draw_stop()
    local function text(x, y, size, color, value, bold)
        ass:new_event()
        ass:append(string.format('{\\an7\\bord1\\shad0\\3c&H000000&\\fnInter\\fs%d\\b%d\\1c&H%s&}', size, bold and 1 or 0, color))
        ass:pos(x, y)
        ass:append(esc(value))
    end
    text(48, 560, 40, 'FFFFFF', banner.title, true)
    text(48, 612, 22, 'DFD4C9', banner.sub)
    local line = {}
    for i = 1, #banner.hints, 2 do
        line[#line + 1] = esc(banner.hints[i]) .. ' ' .. esc(banner.hints[i + 1])
    end
    ass:new_event()
    ass:append('{\\an7\\bord1\\shad0\\3c&H000000&\\fnInter\\fs19\\1c&HA7988B&}')
    ass:pos(48, 668)
    ass:append(table.concat(line, '     '))
    overlay.res_x, overlay.res_y = 1280, 720
    overlay.data = ass.text
    overlay:update()
end

local function show(seconds)
    draw()
    if hide_timer then hide_timer:kill() end
    hide_timer = mp.add_timeout(seconds or 5, hide)
end

mp.register_script_message('slimhub-tv-banner', function(title, sub, ...)
    banner = { title = title, sub = sub, hints = { ... } }
    show(6)
end)

local paused_at = nil
mp.observe_property('pause', 'bool', function(_, paused)
    if paused then
        paused_at = mp.get_time()
        show(3600)
    elseif paused_at then
        local long = mp.get_time() - paused_at > 15      -- прямой эфир ушёл вперёд
        paused_at = nil
        show(3)
        if long then send('reload') end
    end
end)

local function bind(keys, name, fn)
    local n = 0
    for k in tostring(keys):gmatch('%S+') do
        n = n + 1
        mp.add_forced_key_binding(k, 'slimhub-tv-' .. name .. n, fn)
    end
end

local function unpause_or(fn)
    return function()
        if mp.get_property_bool('pause') then
            mp.set_property_bool('pause', false)
        else
            fn()
        end
    end
end

bind('UP', 'up', function() send('next') end)
bind('DOWN', 'down', function() send('prev') end)
bind(o.key_forward, 'forward', function() send('next') end)
bind(o.key_rewind, 'rewind', function() send('prev') end)
bind('ENTER KP_ENTER', 'ok', unpause_or(function() send('info') end))
bind(o.key_play, 'play', function() mp.commandv('cycle', 'pause') end)
bind(o.key_back, 'back', function() send('back') end)
bind('CLOSE_WIN', 'close', function() send('back') end)
bind(o.key_menu, 'menu', function() send('menu') end)
for d = 1, 9 do
    bind(d .. ' KP' .. d, 'digit' .. d, function() send('digit', tostring(d)) end)
end
bind('MBTN_LEFT', 'click', function() send('info') end)
