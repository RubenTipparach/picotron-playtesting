-- scenario for scripts/picotron/run-native.sh: a bot plays through synthetic
-- input (walk, turn, jump, shoot, die, restart, switch mode) to shake out
-- runtime errors, and logs the frame cost distribution per screen mode
local t, held, pressed = 0, {}, {}
local lines, hist, deaths, dist, maxz, kills = {}, {}, 0, 0, 0, 0
srand(SOAK_SEED or 1)
key = function(k) return held[k] end
keyp = function(k) local v = pressed[k] pressed[k] = nil return v end
mouse = function() return 0, 0, 0 end
mouselock = function() return 0, 0 end
local up, dr = _update, _draw
local lx, ly
function _update()
	t = t + 1
	if t % 300 == 1 then add(lines, string.format("t %.0f: %.1f MB", t, stat(0) / 1048576)) store("/out/log.txt", table.concat(lines, "\n")) end
	if t % 40 == 1 then
		held = {w = rnd(1) < 0.85, a = rnd(1) < 0.2, d = rnd(1) < 0.2, left = rnd(1) < 0.3, right = rnd(1) < 0.3,
			space = rnd(1) < 0.25, ctrl = rnd(1) < 0.6}
	end
	if t % 300 == 0 then player.has[2] = true player.rockets = 9 player.shells = 30 pressed[tostring(1 + t // 300 % 2)] = true end
	if t % 500 == 250 then pressed.l = true end
	if t % 400 == 0 then local m = mobs[flr(rnd(#mobs)) + 1] player.x, player.y, player.z = m.x, m.y, m.z end   -- into the action
	if t % 700 == 0 then pressed.v = true end
	if t % 211 == 0 then pressed.h = true end
	if player.hp <= 0 and t % 90 == 0 then deaths = deaths + 1 pressed.r = true end
	lx, ly = player.x, player.y
	up()
	dist = dist + min(20, abs(player.x - lx) + abs(player.y - ly))
	maxz = max(maxz, player.z)
	kills = max(kills, player.kills)
	assert(player.z > -66, "fell out of the world")
end
function _draw()
	local a = stat(1)
	dr()
	local h = hist[SW] or {}
	hist[SW] = h
	local c = min(30, flr((stat(1) - a) * 10))
	h[c] = (h[c] or 0) + 1
	if t > (SOAK_T or 2100) then
		for w, h in pairs(hist) do
			local n, s = 0, ""
			for i = 0, 30 do n = n + (h[i] or 0) end
			local acc = 0
			for i = 0, 30 do acc = acc + (h[i] or 0) if h[i] then s = s .. string.format("<%.0f%%:%.0f ", (i + 1) * 10, acc / n * 100) end end
			add(lines, string.format("%.0f wide, %.0f frames, cumulative %% by cost  %s", w, n, s))
		end
		add(lines, string.format("walked %.0fu, highest z %.0f, best kills %.0f, deaths %.0f, memory %.1f MB", dist, maxz, kills, deaths, stat(0) / 1048576))
		store("/out/log.txt", table.concat(lines, "\n"))
		mkdir("/out/done")
		_update, _draw = function() end, function() end
	end
end
