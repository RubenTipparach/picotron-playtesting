--[[pod_format="raw"]]
--[[
	bsp.lua - the world: BSP walked back to front, PVS, batched quads.

	Entering a 64u cell gathers the quads its PVS allows into one compact
	vertex table. Per frame that whole table is transformed, projected and
	bounded with ~30 userdata calls; the BSP walk then only decides order, and
	each quad that survives costs one lerp() (all four edges, x/u/v/w, clipped
	to the screen's rows for free) and one tline3d().

	Mip levels need no second set of texture coordinates: the rasteriser
	divides u/w and v/w by 1/w, so doubling 1/w halves both.
]]

NEAR = 4
local INV_NEAR = 1 / NEAR
local nodes, polys
local NN
local VIS, TV
local VP, C, Q, BB                     -- the cell's quads: world+uv, camera, screen, bounds
local n4, nq = 0, 0
local cells, recent, cell_now = {}, {}, -1       -- decoded cells: a small cache (all of them would be 20 MB)
local MAXCELLS = 10
local SC                               -- scanline table, one row per screen row
local PTAB = {}                        -- lerp table per slot
local QX, PTX = userdata("f64", 5, 8), {}
local V3 = userdata("f64", 3, 4)
local BOX, COEF, NCUT, NCULL, NPL, EYE4, NSIDE, E4
local ex, ey, ez, rx, ry, rz, ux, uy, uz, fx, fy, fz
local planes = {}
view = {}
bsp_stats = {nodes = 0, polys = 0, objs = 0}
local frame = 0
local npoly, nnode = 0, 0
local floor_ = flr

local function edge_table(n, o)
	local t = userdata("i32", 5, n * 8)
	for e = 0, n - 1 do
		local a, b = o + e * 5, o + (e + 1) % n * 5
		t:set(0, e * 8,
			a, b, a + 1, b + 1, 0x30 + 1 * 256, a + 2, b + 2, a + 1, b + 1, 0x30 + 5 * 256,
			a + 3, b + 3, a + 1, b + 1, 0x30 + 6 * 256, a + 4, b + 4, a + 1, b + 1, 0x30 + 9 * 256,
			b, a, b + 1, a + 1, 0x30 + 3 * 256, b + 2, a + 2, b + 1, a + 1, 0x30 + 7 * 256,
			b + 3, a + 3, b + 1, a + 1, 0x30 + 8 * 256, b + 4, a + 4, b + 1, a + 1, 0x30 + 10 * 256)
	end
	return t
end

-- (re)built on every mode switch: rows y0 = y1 = y and the flags never change
function raster_init()
	SC = userdata("f64", 12, SH)
	for y = 0, SH - 1 do SC:set(0, y, 0, 0, y, 0, y, 0, 0, 0, 0, 1, 1, 0x300) end
end

function bsp_init()
	nodes, polys = LEVEL.nodes, LEVEL.polys
	NN = #nodes
	local mq = #polys
	VP, C, Q = userdata("f64", 5, mq * 4), userdata("f64", 3, mq * 4), userdata("f64", 5, mq * 4)
	BB, VIS, TV = userdata("f64", 6, mq), userdata("f64", mq), userdata("f64", mq)
	ALLV = userdata("f64", 20, #polys)
	for i, p in ipairs(polys) do for k = 0, 19 do ALLV[(i - 1) * 20 + k] = p[k + 3] end end
	for n = 3, 6 do PTX[n] = edge_table(n, 0) end
	BOX, NPL = userdata("f64", 6, NN), userdata("f64", 4, NN)
	for i, n in ipairs(nodes) do
		BOX:set(0, i - 1, n[8], n[9], n[10], n[11], n[12], n[13])
		NPL:set(0, i - 1, n[1], n[2], n[3], -n[4])
	end
	COEF, NCUT, NCULL = userdata("f64", 4, 6), userdata("f64", 4, NN), userdata("f64", NN)
	E4, EYE4, NSIDE = userdata("f64", 4), userdata("f64", 1, 4), userdata("f64", 1, NN)
end

local HEXV = {}
for i = 0, 15 do HEXV[ord(string.format("%x", i))] = i end
local function bits(h)                              -- little-endian hex bit string -> {[1-based] = true}
	local t = {}
	for i = 1, #h, 2 do
		local v = HEXV[ord(h, i)] * 16 + HEXV[ord(h, i + 1)]
		if v > 0 then
			local b = (i - 1) * 4
			for k = 1, 8 do if v & (1 << (k - 1)) ~= 0 then t[b + k] = true end end
		end
	end
	return t
end

-- decoded PVS of a cell: polys, cells, the quad list for the gather, and the
-- BSP pruned to it: nodes that neither hold a visible quad nor separate two
-- visible halves are skipped over. A tree node is
--   {node id, plane.., front, back, front-facing quads, back-facing quads}
-- and a quad {slot, poly id, surface id, surface, turb}
function cell_vis(ci)
	local c = cells[ci]
	if c then return c end
	local e = LEVEL.pvs[ci]
	if not e then return nil end
	c = {cells = bits(e[3]), polys = bits(e[2])}
	local nv = bits(e[1])
	local idx, n = {}, 0
	local function build(i)
		if i == 0 or not nv[i] then return nil end
		local nd = nodes[i]
		local f, b = {}, {}
		for pi in all(nd[7]) do
			if c.polys[pi] then
				local p = polys[pi]
				add(p[2] == 1 and f or b, {n, pi, p[1], surfaces[p[1]], surfaces[p[1]].turb})
				n = n + 1
				idx[n] = (pi - 1) * 20
			end
		end
		local cf, cb = build(nd[5]), build(nd[6])
		if #f == 0 and #b == 0 then
			if not cf then return cb end
			if not cb then return cf end
		end
		return {i, nd[1], nd[2], nd[3], nd[4], cf, cb, f, b}
	end
	c.root = build(1)
	c.idx = userdata("i32", max(1, n))
	for i = 1, n do c.idx[i - 1] = idx[i] end
	c.n = n
	cells[ci] = c
	add(recent, ci)
	if #recent > MAXCELLS then cells[deli(recent, 1)] = nil end      -- (view.vis keeps the current one alive)
	return c
end

local root
local function enter_cell(x, y)
	local ci = grid_cell(x, y)
	if ci == cell_now then return end
	local c = cell_vis(ci)
	if not c or not c.root then return end           -- inside a wall: keep the last set
	cell_now = ci
	view.vis = c
	root, nq, n4 = c.root, c.n, c.n * 4
	ALLV:take(c.idx, VP, 0, 0, 20, 1, 20, nq)
end

local function reduce(op, comp, col)
	BB:copy(Q, true, comp, col, 1, 20, 6, nq)
	BB[op](BB, Q, true, comp + 5, col, 1, 20, 6, nq)
	BB[op](BB, Q, true, comp + 10, col, 1, 20, 6, nq)
	BB[op](BB, Q, true, comp + 15, col, 1, 20, 6, nq)
end

local M = userdata("f64", 3, 4)
local function batch()
	M:set(0, 0, rx, ux, fx) M:set(0, 1, ry, uy, fy) M:set(0, 2, rz, uz, fz)
	M:set(0, 3, -(rx * ex + ry * ey + rz * ez), -(ux * ex + uy * ey + uz * ez), -(fx * ex + fy * ey + fz * ez))
	VP:matmul3d(M, C, 1, n4, 0, 0, 0, 5, 0, 3)
	Q:copy(1, true, 0, 4, 1, 0, 5, n4)
	Q:div(C, true, 2, 4, 1, 3, 5, n4)                -- w = 1/z
	Q:copy(C, true, 0, 0, 2, 3, 5, n4)
	Q:mul(Q, true, 4, 0, 1, 5, 5, n4)
	Q:mul(Q, true, 4, 1, 1, 5, 5, n4)
	Q:mul(FOCAL, true, 0, 0, 1, 0, 5, n4)
	Q:mul(-FOCAL, true, 0, 1, 1, 0, 5, n4)
	-- +0.5: lerp and tline3d sample at integer crossings = pixel centres
	Q:add(CX + 0.5, true, 0, 0, 1, 0, 5, n4)
	Q:add(CY + 0.5, true, 0, 1, 1, 0, 5, n4)
	Q:copy(VP, true, 3, 2, 2, 5, 5, n4)
	Q:mul(Q, true, 4, 2, 1, 5, 5, n4)
	Q:mul(Q, true, 4, 3, 1, 5, 5, n4)
	reduce("min", 0, 0) reduce("max", 0, 1) reduce("min", 1, 2) reduce("max", 1, 3)
	reduce("min", 4, 4) reduce("max", 4, 5)
	-- VIS > 0: on screen, or crossing the near plane (clipped later)
	local function col(op, dst, c, sub_from, k)
		TV:copy(BB, true, c, 0, 1, 6, 1, nq)
		if sub_from then TV:mul(-1, true, 0, 0, nq) TV:add(sub_from, true, 0, 0, nq) else TV:sub(k, true, 0, 0, nq) end
		if op == "copy" then dst:copy(TV, true, 0, 0, nq) else dst[op](dst, TV, true, 0, 0, nq) end
	end
	col("copy", VIS, 0, SW)
	col("min", VIS, 1, nil, 1)
	col("min", VIS, 2, SH)
	col("min", VIS, 3, nil, 1)
	for c = 0, 2, 2 do                               -- thinner than a pixel
		TV:copy(BB, true, c + 1, 0, 1, 6, 1, nq) TV:sub(BB, true, c, 0, 1, 6, 1, nq) TV:sub(0.7, true, 0, 0, nq)
		VIS:min(TV, true, 0, 0, nq)
	end
	TV:copy(BB, true, 4, 0, 1, 6, 1, nq) TV:mul(-1e9, true, 0, 0, nq) VIS:max(TV, true, 0, 0, nq)
	TV:copy(BB, true, 5, 0, 1, 6, 1, nq) TV:sub(INV_NEAR, true, 0, 0, nq) TV:mul(1e9, true, 0, 0, nq) VIS:max(TV, true, 0, 0, nq)
	TV:copy(BB, true, 5, 0, 1, 6, 1, nq) TV:mul(1e9, true, 0, 0, nq) VIS:min(TV, true, 0, 0, nq)      -- all behind the eye
	-- node boxes against the 4 frustum planes in one matmul: column k picks the
	-- box corner furthest along plane k's normal
	COEF:mul(0, true)
	for k = 0, 3 do
		local p = planes[k + 1]
		COEF[(p[1] > 0 and 3 or 0) * 4 + k] = p[1]
		COEF[(p[2] > 0 and 4 or 1) * 4 + k] = p[2]
		COEF[(p[3] > 0 and 5 or 2) * 4 + k] = p[3]
		E4[k] = p[1] * ex + p[2] * ey + p[3] * ez
	end
	BOX:matmul(COEF, NCUT)
	NCUT:sub(E4, true, 0, 0, 4, 0, 4, NN)
	NCULL:copy(NCUT, true, 0, 0, 1, 4, 1, NN)
	for k = 1, 3 do NCULL:min(NCUT, true, k, 0, 1, 4, 1, NN) end
	EYE4:set(0, 0, ex) EYE4:set(0, 1, ey) EYE4:set(0, 2, ez) EYE4:set(0, 3, 1)
	NPL:matmul(EYE4, NSIDE)
end

function sphere_visible(x, y, z, r)
	for i = 1, 4 do
		local p = planes[i]
		if p[1] * (x - ex) + p[2] * (y - ey) + p[3] * (z - ez) < -r * p[4] then return false end
	end
	return (x - ex) * fx + (y - ey) * fy + (z - ez) * fz > -r
end

-- ------------------------------------------- polygons that need clipping ---
local qx, qy, qz, qu, qv = {}, {}, {}, {}, {}
local function clip_and_fill(n, spr, wm)
	local m, minz = 0, 1e9
	for i = 1, n do
		local j = i % n + 1
		local zi, zj = qz[i], qz[j]
		if zi >= NEAR then
			local w = 1 / zi
			QX:set(0, m, CX + 0.5 + qx[i] * FOCAL * w, CY + 0.5 - qy[i] * FOCAL * w, qu[i] * w, qv[i] * w, w * wm)
			m = m + 1
		end
		if (zi >= NEAR) ~= (zj >= NEAR) then
			local t = (NEAR - zi) / (zj - zi)
			local w = INV_NEAR
			QX:set(0, m, CX + 0.5 + (qx[i] + (qx[j] - qx[i]) * t) * FOCAL * w, CY + 0.5 - (qy[i] + (qy[j] - qy[i]) * t) * FOCAL * w,
				(qu[i] + (qu[j] - qu[i]) * t) * w, (qv[i] + (qv[j] - qv[i]) * t) * w, w * wm)
			m = m + 1
		end
	end
	if m < 3 then return end
	local y0, cnt = lerp(PTX[m], QX, SC)
	if cnt > 0 then
		SC:copy(spr, true, 0, y0 * 12, 1, 0, 12, cnt)
		tline3d(SC, y0 * 12, cnt)
	end
end

local function to_cam(k, x, y, z, u, v)
	local dx, dy, dz = x - ex, y - ey, z - ez
	qx[k], qy[k], qz[k] = dx * rx + dy * ry + dz * rz, dx * ux + dy * uy + dz * uz, dx * fx + dy * fy + dz * fz
	qu[k], qv[k] = u, v
end

-- one horizontal textured quad (shadows)
function world_quad(spr, x0, y0, u0, v0, x1, y1, u1, v1, x2, y2, u2, v2, x3, y3, u3, v3, z)
	if ez <= z then return end
	to_cam(1, x0, y0, z, u0, v0) to_cam(2, x1, y1, z, u1, v1) to_cam(3, x2, y2, z, u2, v2) to_cam(4, x3, y3, z, u3, v3)
	clip_and_fill(4, spr, 1)
end

-- sky: pushed out along the view rays onto a plane far above the eye, so the
-- clouds only move when you turn (and as they drift)
local SKY_H, SKY_TEXEL = 900, 11
local function draw_sky(p, t)
	for k = 0, 3 do
		local b = 3 + k * 5
		local wx, wy, wz = p[b] - ex, p[b + 1] - ey, max(p[b + 2] - ez, 6)
		local s = SKY_H / wz
		to_cam(k + 1, ex + wx * s, ey + wy * s, ez + wz * s, wx * s / SKY_TEXEL + t * 5, -wy * s / SKY_TEXEL + t * 2)
	end
	poke2(0x5534, 128, 128)
	clip_and_fill(4, SKY_SPR, 1)
	poke2(0x5534, 0, 0)
end

local clock, moving = 0, false
local function draw_poly(q)
	local sl, id, s = q[1], q[3], q[4]
	local minw, maxw = BB:get(4, sl, 2)
	local whole = minw > 0 and maxw <= INV_NEAR
	local spr, mip = LAVA_SPR, 0
	if not whole then                                -- off to one side, or all behind? (the batch can't tell)
		local r, ax, ay = sl * 4, CX / FOCAL, CY / FOCAL
		local lf, rt, up, dn, nr = true, true, true, true, true
		for k = 1, 4 do
			local x, y, z = C:get(0, r + k - 1, 3)
			local zx, zy = z * ax, z * ay
			qx[k], qy[k], qz[k] = x, y, z
			lf, rt = lf and x < -zx, rt and x > zx
			dn, up = dn and y < -zy, up and y > zy
			nr = nr and z < NEAR
		end
		if lf or rt or up or dn or nr then return end
	end
	npoly = npoly + 1
	if q[5] then
		if s.tex == SKY_TEX then draw_sky(polys[q[2]], clock) return end
		if not lava_seen then lava_update(clock) lava_seen = true end
		poke2(0x5534, 64, 64)
	else
		-- mip by the nearest corner's texel size on screen (2 units a texel)
		if whole then
			local d = maxw * FOCAL
			mip = d > 0.31 and 0 or d > 0.155 and 1 or 2
		end
		spr = s.base + mip
		if s.anim or s.at[mip] < 0 or s.dyn[mip] or (moving and SMIN[id - 1] < 0) then surface_update(s, mip, q[2], frame) end
	end
	if whole then
		local t = PTAB[sl]
		if not t then t = edge_table(4, sl * 20) PTAB[sl] = t end
		local y0, n = lerp(t, Q, SC)
		if n > 0 then
			y0 = y0 * 12
			SC:copy(spr, true, 0, y0, 1, 0, 12, n)
			if mip > 0 then SC:mul(1 << mip, true, 0, y0 + 9, 2, 0, 12, n) end
			tline3d(SC, y0, n)
		end
	else
		for k = 0, 3 do
			local r = sl * 4 + k
			qu[k + 1], qv[k + 1] = VP:get(3, r, 2)
		end
		clip_and_fill(4, spr, 1)
	end
	if q[5] then poke2(0x5534, 0, 0) end
end

-- ------------------------------------------------------------ traversal ---
local slots, sub = {}, {}               -- objects per empty leaf / per subtree
local function draw_objs(l)
	for i = 2, #l do                                  -- far to near inside a leaf
		local v, j = l[i], i - 1
		while j >= 1 and l[j]._d < v._d do l[j + 1] = l[j] j = j - 1 end
		l[j + 1] = v
	end
	for o in all(l) do
		bsp_stats.objs = bsp_stats.objs + 1
		o.draw(o)
	end
end

local function walk(t)
	local i = t[1]
	if NCULL[i - 1] < 0 then
		if sub[i] then draw_objs(sub[i]) end
		return
	end
	nnode = nnode + 1
	local fa, ne, l, sf, sn = t[6], t[7], t[9], i, -i
	if NSIDE[i - 1] >= 0 then fa, ne, l, sf, sn = ne, fa, t[8], sn, sf end
	if fa then walk(fa) elseif slots[sf] then draw_objs(slots[sf]) end
	for k = 1, #l do
		local q = l[k]
		if VIS[q[1]] > 0 then draw_poly(q) end
	end
	if ne then walk(ne) elseif slots[sn] then draw_objs(slots[sn]) end
end

function view_set(cam)
	ex, ey, ez = cam.x, cam.y, cam.z
	local cy_, sy_ = cos(cam.yaw), -sin(cam.yaw)
	local cp, sp = cos(cam.pitch), -sin(cam.pitch)
	fx, fy, fz = cp * cy_, cp * sy_, sp
	ux, uy, uz = -sp * cy_, -sp * sy_, cp
	rx, ry, rz = sy_, -cy_, 0
	local r = cam.roll or 0
	if r ~= 0 then
		local c, s = cos(r), sin(r)
		local ax, ay, az = rx, ry, rz
		rx, ry, rz = ax * c + ux * s, ay * c + uy * s, az * c + uz * s
		ux, uy, uz = ux * c - ax * s, uy * c - ay * s, uz * c - az * s
	end
	view[1], view[2], view[3], view[4], view[5], view[6], view[7], view[8], view[9] = rx, ry, rz, ux, uy, uz, fx, fy, fz
	view[10], view[11], view[12] = ex, ey, ez
	local ax, ay = CX / FOCAL, CY / FOCAL
	local lx, ly = sqrt(1 + ax * ax), sqrt(1 + ay * ay)
	planes[1] = {rx + fx * ax, ry + fy * ax, rz + fz * ax, lx}
	planes[2] = {-rx + fx * ax, -ry + fy * ax, -rz + fz * ax, lx}
	planes[3] = {-ux + fx * ay, -uy + fy * ay, -uz + fz * ay, ly}
	planes[4] = {ux + fx * ay, uy + fy * ay, uz + fz * ay, ly}
	enter_cell(ex, ey)
end

-- objs: {x,y,z (centre), rad, draw = function(o)}; call view_set first
function bsp_draw(objs, t)
	frame = frame + 1
	lava_seen = false                                  -- warped on first sight each frame
	clock = t
	batch()
	slots, sub = {}, {}
	bsp_stats.objs = 0
	local vc = view.vis.cells
	for o in all(objs) do
		local x, y, z = o.x, o.y, o.z
		if vc[grid_cell(x, y)] and sphere_visible(x, y, z, o.rad) then
			o._d = (x - ex) * fx + (y - ey) * fy + (z - ez) * fz
			local n = root
			while n do                                    -- file it in every subtree down to its leaf
				local i = n[1]
				if sub[i] then add(sub[i], o) else sub[i] = {o} end
				local f = n[2] * x + n[3] * y + n[4] * z >= n[5]
				local nxt = f and n[6] or n[7]
				if not nxt then
					local k = f and i or -i
					if slots[k] then add(slots[k], o) else slots[k] = {o} end
				end
				n = nxt
			end
		end
	end
	moving = #DL > 0
	npoly, nnode = 0, 0
	walk(root)
	bsp_stats.polys, bsp_stats.nodes = npoly, nnode
end

-- camera-facing billboard: anchored at its centre
function billboard(fx_, x, y, z, w, h, flip)
	local dx, dy, dz = x - ex, y - ey, z - ez
	local cz = dx * fx + dy * fy + dz * fz
	if cz < 8 then return end
	local s = FOCAL / cz
	local sx, sy = CX + (dx * rx + dy * ry + dz * rz) * s, CY - (dx * ux + dy * uy + dz * uz) * s
	sspr(fx_[1], 0, 0, fx_[2], fx_[3], sx - w * s / 2, sy - h * s / 2, w * s, h * s, flip)
end

function to_screen(x, y, z)
	local dx, dy, dz = x - ex, y - ey, z - ez
	local cz = dx * fx + dy * fy + dz * fz
	if cz < 6 then return nil end
	local s = FOCAL / cz
	return CX + (dx * rx + dy * ry + dz * rz) * s, CY - (dx * ux + dy * uy + dz * uz) * s, s
end
