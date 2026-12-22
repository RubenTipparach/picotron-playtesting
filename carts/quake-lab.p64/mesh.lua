--[[pod_format="raw"]]
--[[
	mesh.lua - skinned, lit, textured meshes without a single per-vertex or
	per-polygon line of Lua. One mesh is a fixed list of userdata calls:

	  blend    pose = two keyframes' skin matrices, lerped (mul + add)
	  skin     take() a matrix per influence, one strided matmul of all
	           influences, add the pairs up; normals reuse the same matrices
	  light    normals . light directions (matmul), max 0, . intensities
	           (matmul): N dot L of every vertex to every light in 3 calls
	  project  matmul3d + a few strided ops
	  gather   take() the 4 corners of every quad into one row per quad
	  cull     sieve() on winding, near plane and screen
	  order    sort() by depth
	  raster   0.3.0e's table lerp(): all edges of 8 quads a call into one
	           scanline table, then ONE tline3d. Each quad gets its own run of rows
	           (prefix sum of heights), and the true screen y is just one more
	           interpolated value.

	How lerp() tells left from right: it writes nothing for an edge that goes
	up. So the (static) table lists every edge twice, forwards into the left
	columns and backwards into the right ones, and the winding does the rest.
]]

local INFW = 12
local QW = 36                    -- quad row: 4 x (x, y', u, v, y, z, light) + sprite, depth, area, ymin, ymax, zmin, 2 spare
local MAXROWS = 3000
local NL_ = 5                    -- lights per mesh
local SCAN, SHS
local PT, PTS = {}, {}           -- lerp tables: [i] = quads i*8 .. i*8+7
local QB, YF, YI, HB, SB_, TB
local LDIR, LINT = userdata("f64", NL_, 3), userdata("f64", 1, NL_)
local MV = userdata("f64", 3, 4)
mesh_stats = {meshes = 0, quads = 0, rows = 0}

local MAXQ = 256
local function tables(q0, n)
	-- textured: left x,y,u,v,sprite / right x,y,u,v.  (value, y') -> column
	local t = userdata("i32", 5, n * 36)
	local s = userdata("i32", 5, n * 16)
	local r, r2 = 0, 0
	for q = q0, q0 + n - 1 do
		local o = q * QW
		for e = 0, 3 do
			local a, b = o + e * 7, o + (e + 1) % 4 * 7
			t:set(0, r, a, b, a + 1, b + 1, 0x30 + 1 * 256, a + 4, b + 4, a + 1, b + 1, 0x30 + 2 * 256,
				a + 2, b + 2, a + 1, b + 1, 0x30 + 5 * 256, a + 3, b + 3, a + 1, b + 1, 0x30 + 6 * 256,
				o + 28, o + 28, a + 1, b + 1, 0x30,
				b, a, b + 1, a + 1, 0x30 + 3 * 256, b + 4, a + 4, b + 1, a + 1, 0x30 + 4 * 256,
				b + 2, a + 2, b + 1, a + 1, 0x30 + 7 * 256, b + 3, a + 3, b + 1, a + 1, 0x30 + 8 * 256)
			r = r + 9
			-- shadow mask: x and y only, into line() rows
			s:set(0, r2, a, b, a + 1, b + 1, 0x30, a + 4, b + 4, a + 1, b + 1, 0x30 + 1 * 256,
				b, a, b + 1, a + 1, 0x30 + 2 * 256, b + 4, a + 4, b + 1, a + 1, 0x30 + 3 * 256)
			r2 = r2 + 4
		end
	end
	return t, s
end

function mesh_init()
	SCAN = userdata("f64", 12, MAXROWS)
	SCAN:copy(1, true, 0, 9, 2, 0, 12, MAXROWS)            -- affine: w = 1
	SCAN:copy(0x300, true, 0, 11, 1, 0, 12, MAXROWS)       -- sub-pixel uv, skip the last pixel
	SHS = userdata("f64", 5, MAXROWS)
	SHS:copy(57 + 0x800000000, true, 0, 4, 1, 0, 5, MAXROWS)
	QB = userdata("f64", QW, MAXQ)
	YF, YI, HB = userdata("f64", MAXQ * 2), userdata("i32", MAXQ * 2), userdata("f64", MAXQ * 2)
	SB_ = userdata("f64", MAXQ + 1)
	TB = userdata("f64", 4, MAXQ)
	for i = 0, MAXQ // 8 - 1 do PT[i], PTS[i] = tables(i * 8, 8) end
	for _, m in pairs(MODELS) do if not m.lod_of then prepare(m) end end
	for _, m in pairs(MODELS) do if m.lod_of then prepare(m) end end
end

-- pose from anim a at time t (seconds); fade < 1 mixes in the pose `from`
-- ({anim, t}) for smooth transitions. Leaves the result in m.POSE.
local function sample(m, a, t, out)
	local f = t * a.fps
	local i, j
	if a.loop then
		f = f % a.n
		i = flr(f)
		j = (i + 1) % a.n
	else
		f = min(f, a.n - 1)
		i = flr(f)
		j = min(i + 1, a.n - 1)
	end
	local k, n = f - i, m.nb * 12
	out:copy(m.FR, true, (a.first + i) * n, 0, n)
	if k > 0.01 then
		out:mul(1 - k, true)
		m.TMP2 = m.TMP2 or userdata("f64", 12, m.nb)
		m.TMP2:copy(m.FR, true, (a.first + j) * n, 0, n)
		m.TMP2:mul(k, true)
		out:add(m.TMP2, true)
	end
end

function mesh_pose(m, anim, t, from, from_t, fade)
	sample(m, m.anim[anim], t, m.POSE)
	if from and fade < 1 then
		sample(m, m.anim[from], from_t, m.TMP)
		m.POSE:mul(fade, true)
		m.TMP:mul(1 - fade, true)
		m.POSE:add(m.TMP, true)
	end
end

local function skin(m)
	if m.rigid then return end
	local V = m.nv
	m.POSE:take(m.BI, m.MATS, 0, 0, 12, 1, 12, V * 2)
	m.INF:matmul(m.MATS, m.SK, 1, 3, 4, V * 2, 0, 0, 0, 4, 12, 3)
	m.POS:copy(m.SK, true, 0, 0, 3, 6, 3, V)
	m.POS:add(m.SK, true, 3, 0, 3, 6, 3, V)
	m.NRM:matmul(m.MATS, m.NW, 1, 3, 4, V, 0, 0, 0, 4, 24, 3)      -- the dominant bone turns the normal
end

function prepare(m)
	local V, Q = m.nv, m.nq
	m.INF, m.BI = userdata("f64", 4, V * 2), userdata("i32", V * 2)
	m.NRM = userdata("f64", 4, V)
	m.MATS = userdata("f64", 3, V * 8)                       -- matmul steps m1 rows by its width: must be 3
	m.SK, m.POS, m.NW, m.CAM = userdata("f64", 3, V * 2), userdata("f64", 3, V), userdata("f64", 3, V), userdata("f64", 3, V)
	m.NL, m.LV = userdata("f64", NL_, V), userdata("f64", 1, V)
	m.SCR = userdata("f64", 7, V)
	local r = 0
	for i = 0, V - 1 do
		local b = i * 11
		local d = m.v
		local x, y, z, w = d[b + 1], d[b + 2], d[b + 3], d[b + 11]
		m.INF:set(0, i * 2, x * w, y * w, z * w, w)
		m.INF:set(0, i * 2 + 1, x * (1 - w), y * (1 - w), z * (1 - w), 1 - w)
		m.BI[i * 2], m.BI[i * 2 + 1] = d[b + 9] * INFW, d[b + 10] * INFW
		m.NRM:set(0, i, d[b + 4], d[b + 5], d[b + 6], 0)
		m.SCR:set(2, i, d[b + 7], d[b + 8])
	end
	m.QI = {}
	for k = 0, 3 do
		m.QI[k] = userdata("i32", Q)
		for q = 0, Q - 1 do m.QI[k][q] = m.q[q * 4 + k + 1] * 7 end
	end
	m.nf = #m.frames / (m.nb * 12)
	if m.lod_of then m.anim, m.FR = MODELS[m.lod_of].anim, MODELS[m.lod_of].FR
	else
		m.FR = userdata("f64", 12, max(1, m.nf) * m.nb)
		for i = 1, #m.frames do m.FR[i - 1] = m.frames[i] end
	end
	m.v, m.q, m.frames = nil, nil, nil
	m.POSE = userdata("f64", 12, m.nb)
	for b = 0, m.nb - 1 do m.POSE:set(0, b, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0) end
	m.TMP = userdata("f64", 12, m.nb)
	if m.nf == 0 and not m.lod_of then skin(m) m.rigid = true end           -- nothing to animate: skin once
end

-- quad rows from the projected vertex table: gather, cull, order. -> count
local function assemble(m, S, zcol, znear, w, h, ordered)
	local n = m.nq
	for k = 0, 3 do S:take(m.QI[k], QB, 0, k * 7, 7, 1, QW, n) end
	-- winding: (x2-x0)(y3-y1) - (x3-x1)(y2-y0), negative = facing us
	TB:copy(QB, true, 14, 0, 2, QW, 4, n)
	TB:sub(QB, true, 0, 0, 2, QW, 4, n)
	TB:copy(QB, true, 21, 2, 2, QW, 4, n)
	TB:sub(QB, true, 7, 2, 2, QW, 4, n)
	QB:copy(TB, true, 0, 30, 1, 4, QW, n)
	QB:mul(TB, true, 3, 30, 1, 4, QW, n)
	TB:mul(TB, true, 1, 2, 1, 4, 4, n)
	QB:sub(TB, true, 2, 30, 1, 4, QW, n)
	n = QB:sieve(30, nil, -0.02, 0, n)
	if n == 0 then return 0 end
	QB:copy(QB, true, 1, 31, 1, QW, QW, n) QB:copy(QB, true, 1, 32, 1, QW, QW, n)
	for k = 8, 22, 7 do
		QB:min(QB, true, k, 31, 1, QW, QW, n)
		QB:max(QB, true, k, 32, 1, QW, QW, n)
	end
	n = QB:sieve(31, nil, h, 0, n)
	if n > 0 then n = QB:sieve(32, 1, nil, 0, n) end
	if n == 0 or not ordered then return n end
	QB:copy(QB, true, 5, 33, 1, QW, QW, n)
	QB:copy(QB, true, 5, 29, 1, QW, QW, n)
	for k = 12, 26, 7 do
		QB:min(QB, true, k, 33, 1, QW, QW, n)
		QB:add(QB, true, k, 29, 1, QW, QW, n)
	end
	n = QB:sieve(33, znear, nil, 0, n)
	if n > 1 then QB:sort(29, true, 0, n) end
	return n
end

-- give every quad its own run of scanline rows, fill them all with one lerp.
-- -> number of rows
local function raster(n, T, out)
	YF:copy(QB, true, 31, 0, 2, QW, 2, n)                  -- ymin, ymax
	YF:convert(YI, 0, 0, n * 2)
	YI:convert(YF, 0, 0, n * 2)                            -- floored
	-- rows before quad i = sum of the heights before it
	SB_[0] = 0
	SB_:copy(YF, true, 1, 1, 1, 2, 1, n)
	SB_:sub(YF, true, 0, 1, 1, 2, 1, n)
	SB_:add(SB_, true, 0, 1, n)
	local rows = SB_[n]
	if rows < 1 then return 0 end
	HB:copy(SB_, true, 0, 0, n)
	HB:sub(YF, true, 0, 0, 1, 2, 1, n)                     -- what to add to a quad's y'
	for k = 1, 22, 7 do QB:add(HB, true, 0, k, 1, 1, QW, n) end
	local pad = -n % 8
	if pad > 0 then QB:copy(0, true, 0, n * QW, pad * QW) end   -- unused rows of a table: flat edges, no output
	-- a table lerp charges every row for the span written so far in the call:
	-- one call for the whole mesh would be quadratic, 8 quads at a time is not
	for c = 0, (n - 1) // 8 do lerp(T[c], QB, out) end
	return min(rows, MAXROWS)
end

local function project(m, C, ztest)
	local S, V = m.SCR, m.nv
	S:copy(FOCAL, true, 0, 0, 1, 0, 7, V)
	S:div(C, true, 2, 0, 1, 3, 7, V)                       -- focal / z
	S:copy(S, true, 0, 1, 1, 7, 7, V)
	S:mul(C, true, 0, 0, 2, 3, 7, V)
	S:mul(-1, true, 0, 1, 1, 0, 7, V)
	S:add(CX + 0.5, true, 0, 0, 1, 0, 7, V)
	S:add(CY + 0.5, true, 0, 1, 1, 0, 7, V)
	S:copy(S, true, 1, 4, 1, 7, 7, V)
	S:sub(0.5, true, 0, 4, 1, 0, 7, V)
	S:copy(C, true, 2, 5, 1, 3, 7, V)
end

-- v: view {rx,ry,rz, ux,uy,uz, fx,fy,fz, ex,ey,ez}
-- lights: from body_lights (world space); amb: shades; shadow: floor height or nil
function mesh_draw(m, x, y, z, yaw, pitch, scale, v, lights, amb, shadow, znear)
	local c, s = cos(yaw), -sin(yaw)
	local cp, sp = cos(pitch), -sin(pitch)
	skin(m)
	-- light directions into model space
	LINT:mul(0, true)
	for k, l in ipairs(lights) do
		if k > NL_ then break end
		local dx, dy = l[1] * c + l[2] * s, -l[1] * s + l[2] * c
		local dz = l[3]
		dx, dz = dx * cp + dz * sp, -dx * sp + dz * cp
		LDIR:set(k - 1, 0, dx) LDIR:set(k - 1, 1, dy) LDIR:set(k - 1, 2, dz)
		LINT[k - 1] = l[4] * 0.72
		amb = amb + l[4] * 0.28
	end
	local V = m.nv
	m.NW:matmul(LDIR, m.NL)
	m.NL:max(0, true)
	m.NL:matmul(LINT, m.LV)
	-- model -> camera: rows are the images of the model axes, then the origin
	local function row(r, ax, ay, az, tx)
		local gx, gy, gz = (ax * cp - az * sp), ay, (ax * sp + az * cp)
		gx, gy = gx * c - gy * s, gx * s + gy * c
		if tx then gx, gy, gz = x - v[10], y - v[11], z - v[12] else gx, gy, gz = gx * scale, gy * scale, gz * scale end
		MV:set(0, r, gx * v[1] + gy * v[2] + gz * v[3], gx * v[4] + gy * v[5] + gz * v[6], gx * v[7] + gy * v[8] + gz * v[9])
	end
	row(0, 1, 0, 0) row(1, 0, 1, 0) row(2, 0, 0, 1) row(3, 0, 0, 0, true)

	if shadow then draw_shadow(m, x, y, shadow, z, yaw, scale, lights) end

	m.POS:matmul3d(MV, m.CAM, 1)
	project(m, m.CAM)
	local S = m.SCR
	-- light -> skin variant 0..15
	S:copy(m.LV, true, 0, 6, 1, 1, 7, V)
	S:add(amb + 0.2, true, 0, 6, 1, 0, 7, V)
	S:mul(15 / OVERBRIGHT, true, 0, 6, 1, 0, 7, V)
	local n = assemble(m, S, 5, znear or 4, SW, SH, true)
	if n == 0 then return end
	QB:copy(QB, true, 6, 28, 1, QW, QW, n)
	for k = 13, 27, 7 do QB:add(QB, true, k, 28, 1, QW, QW, n) end
	QB:mul(0.25, true, 0, 28, 1, 0, QW, n)
	QB:min(15.4, true, 0, 28, 1, 0, QW, n)
	QB:add(SKIN[m.skin], true, 0, 28, 1, 0, QW, n)
	local rows = raster(n, PT, SCAN)
	if rows > 0 then tline3d(SCAN, 0, rows) end
	mesh_stats.meshes = mesh_stats.meshes + 1
	mesh_stats.quads = mesh_stats.quads + n
	mesh_stats.rows = mesh_stats.rows + rows
end

-- real-time shadow: the posed mesh flattened along its strongest light into a
-- 64x64 mask (same raster path, one batch line()), laid on the floor as one
-- quad that darkens what is under it
local SHM = userdata("f64", 3, 4)
SHADOW_R = 56
function draw_shadow(m, x, y, fz, z, yaw, scale, lights)
	local l = lights[1]
	if not l then return end
	local dx, dy, dz = l[1], l[2], max(l[3], 0.55)
	local c, s = cos(yaw), -sin(yaw)
	local kx, ky = -dx / dz, -dy / dz
	-- model x,y,z -> mask texel (32 = body centre); world axes, so the quad is axis-aligned
	local px, py = kx * 16, ky * 16                         -- centre the mask between feet and head
	local k = 32 / SHADOW_R * scale
	SHM:set(0, 0, c * k, s * k, 0)
	SHM:set(0, 1, -s * k, c * k, 0)
	SHM:set(0, 2, kx * k, ky * k, 0)
	local h0 = (z - fz) * 32 / SHADOW_R
	SHM:set(0, 3, 32.5 + kx * h0 - px * k, 32.5 + ky * h0 - py * k, 1)
	m.POS:matmul3d(SHM, m.CAM, 1)
	local S, V = m.SCR, m.nv
	S:copy(m.CAM, true, 0, 0, 2, 3, 7, V)
	S:copy(S, true, 1, 4, 1, 7, 7, V)
	S:sub(0.5, true, 0, 4, 1, 0, 7, V)
	local n = assemble(m, S, 5, 0, 64, 64, false)
	if n == 0 then return end
	local rows = raster(n, PTS, SHS)
	if rows < 1 then return end
	local mask = get_spr(SHADOW_SPR)
	mask:copy(CLEAR, true)
	set_draw_target(mask)
	line(SHS, 0, rows)
	set_draw_target()
	mask:mul(248, true) mask:add(248, true)                 -- 57 -> DARK, 56 -> CLEAR
	local R, cx, cy = SHADOW_R, x + px * scale, y + py * scale
	world_quad(SHADOW_SPR, cx - R, cy - R, 0, 0, cx + R, cy - R, 64, 0, cx + R, cy + R, 64, 64, cx - R, cy + R, 0, 64, fz + 0.6)
end
