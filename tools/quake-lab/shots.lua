-- scenario for scripts/picotron/run-native.sh: fixed poses, a screenshot and
-- the cost of a frame at each (stat(1) after _draw: 1.0 = the 60fps budget)
local POSES = SHOT_POSES or {
	{"start"},
	{"start_turn", dyaw = 0.25},
	{"start_back", dyaw = 0.5},
	{"start_left", dyaw = -0.25},
}
SHOT_LOG = {}                       -- extra lines for log.txt
local out, real_draw, real_update = SHOT_LOG, _draw, _update
local pi_, wait_, acc, n, worst = 1, 0, 0, 0, 0
local base
local function shot(name)
	store("/out/" .. name .. ".scr", pod(get_display()))
	local s = {}
	for i = 1, 64 do s[i] = string.format("%06x", ART.pal[i]) end
	store("/out/" .. name .. ".pal", table.concat(s, " "))
end
local function place(p)
	reset_game()
	base = base or {x = player.x, y = player.y, z = player.z, yaw = player.yaw}
	player.x, player.y, player.z = p.x or base.x, p.y or base.y, p.z or base.z
	player.yaw, player.pitch = (p.yaw or base.yaw) + (p.dyaw or 0), p.pitch or 0
	god = true
	if p.setup then p.setup() end
end
function _update()
	local p = POSES[pi_]
	if wait_ == 0 then place(p) acc, n, worst = 0, 0, 0 end
	real_update()
	if p.freeze then player.vx, player.vy = 0, 0 end
	if p.step then p.step(wait_) end
	wait_ = wait_ + 1
end
function _draw()
	local a = stat(1)
	real_draw()
	local c = stat(1) - a
	if wait_ > 8 then acc, n, worst = acc + c, n + 1, max(worst, c) end
	local p = POSES[pi_]
	if wait_ >= (p.frames or 40) then
		add(out, string.format("%-14s avg %5.1f%% worst %5.1f%%  world %d quads %d nodes, relit %d (%dk), %d meshes %d quads %d rows, dl %d",
			p[1], acc / n * 100, worst * 100, bsp_stats.polys, bsp_stats.nodes, light_stats.relit, light_stats.texels // 1000,
			mesh_stats.meshes, mesh_stats.quads, mesh_stats.rows, light_stats.dl or 0))
		shot(p[1])
		pi_, wait_ = pi_ + 1, 0
		if pi_ > #POSES then
			store("/out/log.txt", table.concat(out, "\n"))
			mkdir("/out/done")
			_update, _draw = function() end, function() end
		end
	end
end
