--[[pod_format="raw"]]
--[[
	light.lua - real-time light on the world: Quake's surface cache, relit live.

	Every level surface (<= 128x128 texels) has a cached, fully lit texture.
	When light on it changes, the texture is rebuilt from:

	  * its baked layers, one per light STYLE (steady, torch flicker, lava
	    pulse...): shadowed at compile time, weighted by the styles' current
	    brightness, all summed by one matmul (samples x layers) . (layers x 1)
	  * the moving lights (rockets, muzzle flashes, bolts): falloff is
	    (1 - d2/r2)^2, and d2 is linear in (x,y,z,x2+y2+z2,1), so ONE matmul
	    gives the falloff of every sample to every light

	The 16u samples are then stretched to texels with two batch lerps (one per
	axis) and multiplied into the texture. ~10 userdata calls whatever the
	size; about 0.2 cycles a texel. Rebuilds are per mip level, so distant
	surfaces cost 1/4 or 1/16.
]]

local SF = {}                          -- runtime surfaces
local NS = 0
local L, LS = userdata("f64", 1, 400), userdata("f64", 1, 400)     -- light samples
local F, G = userdata("f64", 144 * 144), userdata("f64", 144 * 144)    -- lit texels; the same, 2^n wide
local VT, VV = {}, {}                                              -- shape-specific scratch
local LXM = {[0] = 8, 4, 2}
MAXDL = 6
RELIT_BUDGET = 45000                       -- texels a frame
LIGHT_GAIN = 8.4 / 235                  -- brightness units -> shades (= UNIT in compile.py)
local DA = userdata("f64", MAXDL * 400)
local DP, DI, DM, DN = {}, {}, {}, {}
local SB, SD, SN, SH_                  -- batch reject: surface spheres / planes vs lights
DL = {}                                -- this frame's moving lights {x,y,z,r,i}
STYLE = {}                             -- current brightness per style
light_stats = {relit = 0, texels = 0}

function light_init()
	NS = #LEVEL.surfs
	SB, SN = userdata("f64", 6, NS), userdata("f64", 4, NS)
	SMIN = userdata("f64", NS)
	SD, SH_ = {}, {}
	for k = 1, MAXDL do
		DP[k], DI[k] = userdata("f64", k, 5), userdata("f64", 1, k)
		DM[k], DN[k] = userdata("f64", k, 6), userdata("f64", k, 4)
		SD[k], SH_[k] = userdata("f64", k, NS), userdata("f64", k, NS)
	end
	for id, e in ipairs(LEVEL.surfs) do
		local lw, lh = e[4], e[5]
		local n = lw * lh
		local s = {id = id, base = SURF_SPR + id * 3, tex = e[1], uo = e[2], vo = e[3], lw = lw, lh = lh, n = n, turb = e[6] == 1,
			org = {e[7], e[8], e[9]}, du = {e[10], e[11], e[12]}, dv = {e[13], e[14], e[15]},
			at = {[0] = -1, -1, -1}, dyn = {[0] = false, false, false}, ud = {}, st = {}, anim = false}
		local nx, ny, nz, d = e[16], e[17], e[18], e[19]
		if not s.turb then
			local ly = e[20]
			s.LM = userdata("f64", #ly, n)
			s.V = userdata("f64", 1, #ly)
			for k, l in ipairs(ly) do
				s.st[k] = l[1]
				if l[1] > 0 then s.anim = true end
				-- samples are kept column by column: the first stretch runs along v
				local u = userdata("u8", lw, lh, l[2]):transpose():convert("f64")
				s.LM:copy(u, true, 0, k - 1, 1, 1, #ly, n)
			end
			s.LM:mul(1 / 16, true)
		end
		SF[id] = s
		-- bounding sphere + plane rows for the batch reject
		local a, b = (lw - 1) / 2, (lh - 1) / 2
		local cx, cy, cz = e[7] + e[10] * a + e[13] * b, e[8] + e[11] * a + e[14] * b, e[9] + e[12] * a + e[15] * b
		local rx, ry, rz = cx - e[7], cy - e[8], cz - e[9]
		local rad = sqrt(rx * rx + ry * ry + rz * rz)
		SB:set(0, id - 1, cx, cy, cz, cx * cx + cy * cy + cz * cz - rad * rad, 1, rad)
		SN:set(0, id - 1, nx, ny, nz, -d)
	end
	surfaces = SF
end

-- Quake-style light animation, as smooth functions of time
function styles_update(t)
	STYLE[0] = 1
	local n = sin(t * 1.7) * 0.5 + sin(t * 4.3 + 0.3) * 0.3 + sin(t * 7.9) * 0.2
	STYLE[1] = 0.88 + n * 0.14
	n = sin(t * 1.3 + 0.4) * 0.4 + sin(t * 5.1 + 0.1) * 0.35 + sin(t * 9.2) * 0.25
	STYLE[2] = 0.88 + n * 0.14
	STYLE[3] = 0.85 + sin(t * 0.33) * 0.15
	local k = flr(t * 9) % 37                              -- failing torch
	STYLE[4] = ((k > 4 and k < 7) or k == 13 or k == 15 or k > 33) and 0.12 or 0.95
	STYLE[5] = 0.68 + sin(t * 0.21) * 0.32
end

-- moving lights: keep the MAXDL strongest, then reject surfaces in one batch
function lights_begin(ex, ey, ez)
	for l in all(DL) do
		local dx, dy, dz = l.x - ex, l.y - ey, l.z - ez
		l.key = l.r - sqrt(dx * dx + dy * dy + dz * dz) * 0.3
	end
	while #DL > MAXDL do
		local w = 1
		for i = 2, #DL do if DL[i].key < DL[w].key then w = i end end
		deli(DL, w)
	end
	local K = #DL
	light_stats.relit, light_stats.texels, light_stats.dl = 0, 0, K
	if K == 0 then return end
	local M, N, P = DM[K], DN[K], DP[K]
	for k, l in ipairs(DL) do
		local ll = l.x * l.x + l.y * l.y + l.z * l.z
		local rr = l.r * l.r
		local c = k - 1
		M:set(c, 0, -2 * l.x) M:set(c, 1, -2 * l.y) M:set(c, 2, -2 * l.z) M:set(c, 3, 1) M:set(c, 4, ll - rr) M:set(c, 5, -2 * l.r)
		N:set(c, 0, l.x) N:set(c, 1, l.y) N:set(c, 2, l.z) N:set(c, 3, 1)
		-- 1 - |p-l|2/r2 as a product with (x,y,z,|p|2,1)
		P:set(c, 0, 2 * l.x / rr) P:set(c, 1, 2 * l.y / rr) P:set(c, 2, 2 * l.z / rr) P:set(c, 3, -1 / rr) P:set(c, 4, 1 - ll / rr)
	end
	SB:matmul(M, SD[K])                                 -- |c-l|2 - (r+rad)2, < 0: in reach
	SN:matmul(N, SH_[K])                                -- light's height over the surface
	SMIN:copy(SD[K], true, 0, 0, 1, K, 1, NS)
	for k = 1, K - 1 do SMIN:min(SD[K], true, k, 0, 1, K, 1, NS) end
end

-- which lights reach surface s (seen through polygon pi)? fills DI[K]
local function reach(s, pi)
	local K, hit = #DL, false
	local I, id = DI[K], s.id - 1
	local q = pi - 1
	for k = 1, K do
		local v, l = 0, DL[k]
		if SD[K]:get(k - 1, id) < 0 then
			local h = SH_[K]:get(k - 1, id)
			if h > 0.5 and (not l.pv or l.pv[pi]) then
				v = l.i * h / (h + 14)
				hit = true
			end
		end
		I[k - 1] = v
	end
	return hit
end

-- world position rows (x,y,z,|p|2,1) of the samples, built on first use:
-- (column, row, 1) of a shared grid through the surface's axes
local GRID, AX = {}, userdata("f64", 3, 3)
local function sample_rows(s)
	local n, k = s.n, s.lh * 256 + s.lw
	local g = GRID[k]
	if not g then
		g = userdata("f64", 3, n)
		local r = 0
		for i = 0, s.lw - 1 do for j = 0, s.lh - 1 do g:set(0, r, i, j, 1) r = r + 1 end end
		GRID[k] = g
	end
	local a, b, o = s.du, s.dv, s.org
	AX:set(0, 0, a[1], a[2], a[3], b[1], b[2], b[3], o[1], o[2], o[3])
	local P, Q = userdata("f64", 5, n), userdata("f64", 3, n)
	g:matmul(AX, Q, 1)
	P:copy(Q, true, 0, 0, 3, 3, 5, n)
	Q:mul(Q, true)
	P:copy(Q, true, 0, 3, 1, 3, 5, n)
	P:add(Q, true, 1, 3, 1, 3, 5, n)
	P:add(Q, true, 2, 3, 1, 3, 5, n)
	P:copy(1, true, 0, 4, 1, 0, 5, n)
	s.P = P
	return P
end

local function relight(s, m, dyn)
	local lw, lh, n, LX, nl = s.lw, s.lh, s.n, LXM[m], #s.st
	local V = s.V
	for k = 1, nl do V[k - 1] = STYLE[s.st[k]] end
	s.LM:matmul(V, L, 1, 1, nl, n, 0, 0, 0, nl, 0, 1)
	if dyn then
		local K = #DL
		local P = s.P or sample_rows(s)
		P:matmul(DP[K], DA, 1, K, 5, n, 0, 0, 0, 5, 0, K)
		local nk = n * K
		DA:max(0, true, 0, 0, nk)
		DA:mul(DA, true, 0, 0, nk)
		if K == 1 then DA:mul(DI[1][0], LS, 0, 0, n)
		else DA:matmul(DI[K], LS, 1, 1, K, n, 0, 0, 0, K, 0, 1) end
		L:add(LS, true, 0, 0, n)
	end
	L:min(dyn and OVERBRIGHT or LIGHT_MAX, true, 0, 0, n)
	-- samples -> texels: scatter + lerp along v, transpose, scatter + lerp along u
	local hh, W = lh * LX, lw * LX
	local H = hh - LX
	local key = hh * 256 + lw
	local vt, vv = VT[key], VV[key]
	if not vt then
		vt, vv = userdata("f64", hh, lw), userdata("f64", lw, hh)
		VT[key], VV[key] = vt, vv
	end
	vt:copy(L, true, 0, 0, 1, 1, LX, n)
	vt:lerp(0, LX, 1, n - 1, LX)
	vt:transpose(vv)
	local rows = H + 1                                   -- (one past the end: an edge can land on it)
	local cnt, tw = lw * rows, TW[m]
	F:copy(vv, true, 0, 0, 1, 1, LX, cnt)
	F:lerp(0, LX, 1, cnt - 1, LX)
	local so = (s.vo >> m) * tw + (s.uo >> m)
	F:mul(LUM[s.tex][m], true, so, 0, W, tw, W, rows)
	if dyn then F:min(LIGHT_MAX, true, 0, 0, W * rows) end
	F:add(BASE[s.tex][m], true, so, 0, W, tw, W, rows)
	-- tline3d masks u and v with size - 1: the sprite must be 2^n each way
	local ud = s.ud[m]
	if not ud then
		local pw, ph = 4, 4
		while pw < W - LX do pw = pw * 2 end
		while ph < H do ph = ph * 2 end
		ud = userdata("u8", pw, ph)
		s.ud[m] = ud
		set_spr(SURF_SPR + s.id * 3 + m, ud)
	end
	local pw, ph = ud:width(), ud:height()
	rows = min(rows, ph)
	G:copy(F, true, 0, 0, min(W, pw), W, pw, rows)
	G:convert(ud, 0, 0, pw * rows)
	light_stats.relit = light_stats.relit + 1
	light_stats.texels = light_stats.texels + W * H
end

-- relight surface s at mip m if its light changed. Styled light refreshes at
-- 6 Hz (staggered; half that in the distance), moving lights every frame.
function surface_update(s, m, pi, frame)
	local at = s.at[m]
	if at == frame then return end
	-- moving lights cost a rebuild a frame: distant surfaces take every other
	-- one, and past the budget even near ones skip up to two
	if s.dyn[m] or #DL > 0 then
		if at >= 0 and frame - at < (m > 0 and 2 or 1) then return end
		if light_stats.texels > RELIT_BUDGET and at >= 0 and frame - at < 3 then return end
	end
	local dyn = #DL > 0 and SMIN[s.id - 1] < 0 and reach(s, pi)
	local every = m == 2 and 20 or 10
	if dyn or s.dyn[m] or at < 0 or (s.anim and ((frame + s.id) % every == 0 or frame - at > every)) then
		relight(s, m, dyn)
		s.dyn[m] = dyn
		s.at[m] = frame
	end
end

-- light on a body at x,y,z, for mesh.lua: up to n {dx,dy,dz (towards the
-- light), intensity in shades}, strongest first, and the light's position.
-- Static ones come from the cell's line-of-sight list.
function body_lights(x, y, z, cell, n)
	local out = {}
	local function try(lx, ly, lz, i)
		if i < 0.12 then return end
		local dx, dy, dz = lx - x, ly - y, lz - z
		local d = sqrt(dx * dx + dy * dy + dz * dz) + 0.01
		local e = {dx / d, dy / d, dz / d, i, lx, ly, lz}
		local k = #out + 1
		while k > 1 and out[k - 1][4] < i do k = k - 1 end
		if k <= n then
			add(out, e, k)
			if #out > n then deli(out) end
		end
	end
	for li in all(LEVEL.cell_lights[cell] or {}) do
		local l = LEVEL.lights[li]
		local dx, dy, dz = l[1] - x, l[2] - y, l[3] - z
		local d = sqrt(dx * dx + dy * dy + dz * dz)
		if d < l[4] then try(l[1], l[2], l[3], (l[4] - d) * LIGHT_GAIN * STYLE[l[5]]) end
	end
	for l in all(DL) do
		local dx, dy, dz = l.x - x, l.y - y, l.z - z
		local q = 1 - (dx * dx + dy * dy + dz * dz) / (l.r * l.r)
		if q > 0 then try(l.x, l.y, l.z, l.i * q * q) end
	end
	return out
end
