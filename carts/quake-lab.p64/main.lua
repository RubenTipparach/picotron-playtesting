--[[pod_format="raw",created="2026-12-22 12:00:00",modified="2026-12-22 12:00:00",revision=1]]
--[[
	Quake Lab - a Quake-style renderer for Picotron 0.3.0e+
	(needs the table form of lerp(), sieve(), strided matmul and vid(1))

	  gfx.lua     palette, textures as albedo + material, skins
	  light.lua   real-time surface cache: styles + moving lights
	  mesh.lua    skinned, lit meshes and their shadows, batched
	  bsp.lua     PVS + BSP world renderer
	  world.lua   collision
	  sound.lua   sampled sound on the synth, placed in 3D
	  level/art/models/sounds.lua   generated (tools/quake-lab/)

	WASD move, mouse (click to lock) or arrows look, click/ctrl fire, space
	jump, 1/2 weapon, L lantern, V resolution, H stats, M mute, R restart
]]

include("level.lua")
include("art.lua")
include("models.lua")
include("gfx.lua")
include("light.lua")
include("world.lua")
include("bsp.lua")
include("mesh.lua")
include("sounds.lua")
include("sound.lua")

local EYE, RAD, BODY = 46, 14, 56
local GRAV, JUMP, SPEED = 800 / 3600, 270 / 60, 300 / 60       -- per 1/60 s frame
show_stats, lantern, god = false, false, false
local tick = 0                                -- 60ths of a second of game time
local locked, msg, msg_t = false, "", 0
local flash_t, hurt_t, kick, shake = 0, 0, 0, 0
local objs = {}
player, mobs, shots, puffs, booms, items, torches = nil, {}, {}, {}, {}, {}, {}
local cpu_avg = 0

local WEAPON = {
	{name = "shotgun", model = "shotgun", rate = 42, ammo = "shells"},
	{name = "rockets", model = "launcher", rate = 48, ammo = "rockets"},
}
local MOB = {
	monster_knight = {model = "knight", hp = 70, speed = 2.5, range = 62, rad = 15, h = 60, hit_at = 0.5},
	monster_warlock = {model = "warlock", hp = 60, speed = 1.5, range = 520, rad = 15, h = 64, hit_at = 0.62},
}

local function say(s) msg, msg_t = s, 150 end

function reset_game()
	mobs, shots, puffs, booms, items, torches = {}, {}, {}, {}, {}, {}
	for t in all(LEVEL.things) do
		local cls, x, y, z, a = t[1], t[2], t[3], t[4], t[5] / 360
		if cls == "info_player_start" then
			player = {x = x, y = y, z = z, yaw = a, pitch = 0, vx = 0, vy = 0, vz = 0, ground = true, hp = 100,
				shells = 25, rockets = 5, gun = 1, has = {true, false}, cd = 0, bob = 0, eye = EYE, kills = 0}
		elseif MOB[cls] then
			local d = MOB[cls]
			add(mobs, {def = d, x = x, y = y, z = z, yaw = a, hp = d.hp, st = "idle", t0 = rnd(2), anim = "idle", at = tick, prev = nil, light = 0,
				mt = flr(rnd(8))})
		elseif cls == "torch" then
			add(torches, {x = x, y = y, z = z, yaw = a, seed = flr(rnd(6))})
		else
			add(items, {kind = cls:sub(6), x = x, y = y, z = z})
		end
	end
	total_mobs = #mobs
end

function _init()
	set_mode(mode_i)
	cls(0)
	print("LIGHTING THE TORCHES...", SW / 2 - 58, SH / 2 - 4, 37)
	flip()
	world_init()
	sound_init()
	gfx_init()
	light_init()
	bsp_init()
	mesh_init()
	LEVEL.surfs, LEVEL.nodes, ART.tex, ART.skin, ART.spr = nil, nil, nil, nil, nil      -- decoded: free the source
	reset_game()
	say("WASD + click, L lantern, V resolution")
end

-- ------------------------------------------------------------- effects ---
local function puff(x, y, z, ramp, n, speed, life)
	if #puffs > 14 then deli(puffs, 1) end
	local p = {x = x, y = y, z = z, n = n, life = life, t = 0, ramp = ramp, p = {}}
	for i = 1, n do
		local a, b, s = rnd(1), rnd(1) - 0.35, speed * (0.4 + rnd(0.6))
		add(p.p, {x, y, z, cos(a) * s, sin(a) * s, b * s * 1.4})
	end
	add(puffs, p)
end

local function set_anim(m, a)
	if m.anim ~= a or a ~= "walk" then
		m.prev, m.prev_t, m.anim, m.at = m.anim, (tick - m.at) / 60, a, tick
	end
end

-- a monster's voice; quiet = not if it is already making a noise
local function mob_snd(m, what, vol, quiet)
	if quiet and tick < (m.hush or 0) then return end
	m.hush = tick + 24
	snd(m.def.model .. "_" .. what, vol, nil, m.x, m.y, m.z + 50)
end

local function hurt_mob(m, dmg, kx, ky)
	if m.hp <= 0 then return end
	m.hp = m.hp - dmg
	puff(m.x, m.y, m.z + 40, 5, 9, 2, 32)
	if m.st == "idle" then m.st = "chase" end
	mob_snd(m, m.hp <= 0 and "death" or "pain", 1, m.hp > 0)
	if m.hp <= 0 then
		m.st = "dead"
		player.kills = player.kills + 1
		set_anim(m, "death")
		if player.kills == total_mobs then say("the crypt is silent") end
	elseif dmg > 18 and m.st ~= "pain" then
		m.st, m.wait = "pain", 20
		set_anim(m, "pain")
	end
	if kx then slide(m, kx, ky, m.def.rad, m.def.h, 60) end
end

local function hurt_player(dmg)
	if player.hp <= 0 or god then return end
	player.hp = max(0, player.hp - dmg)
	if player.hp <= 0 then
		say("you died - press R")
		snd("death", 1, 1)
	elseif hurt_t < 4 then snd("pain", 0.9, 1) end
	hurt_t = 14
end

local function explode(x, y, z)
	add(booms, {x = x, y = y, z = z, t = 0})
	puff(x, y, z, 6, 16, 4.5, 40)
	snd("explosion", 1.2, nil, x, y, z)
	shake = max(shake, 10)
	for m in all(mobs) do
		local dx, dy, dz = m.x - x, m.y - y, m.z + 30 - z
		local d = sqrt(dx * dx + dy * dy + dz * dz)
		if d < 130 then hurt_mob(m, 120 * (1 - d / 150), dx / (d + 1) * 12, dy / (d + 1) * 12) end
	end
	local dx, dy, dz = player.x - x, player.y - y, player.z + 30 - z
	local d = sqrt(dx * dx + dy * dy + dz * dz)
	if d < 120 then                                -- rocket jumps welcome
		local k = (1 - d / 120) * 9
		hurt_player(35 * (1 - d / 120))
		player.vx, player.vy = player.vx + dx / (d + 1) * k, player.vy + dy / (d + 1) * k
		player.vz = player.vz + max(0.3, dz / (d + 1)) * k
		player.ground = false
	end
end

-- -------------------------------------------------------------- player ---
local function aim() 
	local cp = cos(player.pitch)
	return cp * cos(player.yaw), -cp * sin(player.yaw), -sin(player.pitch)
end

function fire()
	local p = player
	if p.cd > 0 or p.hp <= 0 then return end
	local w = WEAPON[p.gun]
	if p[w.ammo] <= 0 then
		snd("noammo", 0.8, 0)
		p.cd = 20
		if p.gun == 2 then p.gun = 1 end
		return
	end
	p[w.ammo] = p[w.ammo] - 1
	p.cd, kick, flash_t = w.rate, 1, 5
	local fx, fy, fz = aim()
	local ex, ey, ez = p.x, p.y, p.z + p.eye
	snd(p.gun == 2 and "launcher" or "shotgun", 0.9, 0)
	if p.gun == 2 then
		add(shots, {kind = "rocket", x = ex + fx * 14 - fy * -4, y = ey + fy * 14 + fx * -4, z = ez - 6 + fz * 14, vx = fx * 11, vy = fy * 11, vz = fz * 11, yaw = p.yaw, pitch = p.pitch, t = 0, mine = true})
		return
	end
	-- shotgun: one wall trace down the middle, 7 pellets tested against bodies
	local _, wx, wy, wz = trace(ex, ey, ez, ex + fx * 1100, ey + fy * 1100, ez + fz * 1100, 12)
	local wd = (wx - ex) * fx + (wy - ey) * fy + (wz - ez) * fz
	local hits = {}
	for k = 1, 7 do
		local ax, ay, az = fx + (rnd(1) - 0.5) * 0.09, fy + (rnd(1) - 0.5) * 0.09, fz + (rnd(1) - 0.5) * 0.06
		local best, bd = nil, wd + 10
		for m in all(mobs) do
			if m.hp > 0 then
				local dx, dy = m.x - ex, m.y - ey
				local t = dx * ax + dy * ay
				if t > 0 and t < bd then
					local px, py, pz = ex + ax * t - m.x, ey + ay * t - m.y, ez + az * t - m.z
					if px * px + py * py < 17 * 17 and pz > 0 and pz < m.def.h + 4 then best, bd = m, t end
				end
			end
		end
		if best then hits[best] = (hits[best] or 0) + 1 end
	end
	local any = false
	for m, n in pairs(hits) do any = true snd("flesh", 0.7, nil, m.x, m.y, m.z + 40) hurt_mob(m, n * 9, fx * n, fy * n) end
	if not any then
		puff(wx, wy, wz, 0, 6, 1.6, 20)
		snd("ricochet", 0.6, nil, wx, wy, wz)
	end
end

local function control()
	local p = player
	local mx, my, mb = mouse()
	local fired = false
	if mb & 1 == 1 and not locked then locked = true msg_t = 0 elseif mb & 1 == 1 and lock_t > 12 then fired = true end
	if keyp("escape") then locked = false end
	lock_t = locked and (lock_t or 0) + 1 or 0
	if locked then
		local dx, dy = mouselock(true, 0.5, 0)
		if dx then
			p.yaw = p.yaw - dx / 700
			p.pitch = mid(-0.2, p.pitch - dy / 700, 0.2)
		end
	end
	if key("left") then p.yaw = p.yaw + 0.008 end
	if key("right") then p.yaw = p.yaw - 0.008 end
	if key("up") then p.pitch = min(0.2, p.pitch + 0.005) end
	if key("down") then p.pitch = max(-0.2, p.pitch - 0.005) end
	if keyp("1") then p.gun = 1 end
	if keyp("2") and p.has[2] then p.gun = 2 end
	if keyp("l") then lantern = not lantern snd("noammo", 0.5, 2) end
	if p.hp > 0 and (fired or key("ctrl") or key("z")) then fire() end
	local f = (key("w") and 1 or 0) - (key("s") and 1 or 0)
	local s = (key("d") and 1 or 0) - (key("a") and 1 or 0)
	if p.hp <= 0 then f, s = 0, 0 end
	return f, s, p.hp > 0 and key("space")
end

local function move_player(f, s, jump)
	local p = player
	local c, sn = cos(p.yaw), -sin(p.yaw)
	-- Quake movement: friction, then accelerate towards the wish direction
	-- (only up to SPEED along it: which is what makes strafe jumping work)
	local wx, wy = c * f + sn * s, sn * f - c * s
	local wl = sqrt(wx * wx + wy * wy)
	if wl > 0 then wx, wy = wx / wl, wy / wl end
	local v = sqrt(p.vx * p.vx + p.vy * p.vy)
	if p.ground and not jump and v > 0 then
		local k = max(0, v - max(v, 1.7) * 0.1) / v
		p.vx, p.vy = p.vx * k, p.vy * k
	end
	if wl > 0 then
		local along = p.vx * wx + p.vy * wy
		local cap = p.ground and SPEED or 0.8
		local a = min(max(0, cap - along), p.ground and SPEED * 0.17 or 0.8)
		p.vx, p.vy = p.vx + wx * a, p.vy + wy * a
	end
	if jump and p.ground then p.vz = JUMP p.ground = false snd("jump", 0.7, 1) end
	local ox, oy = p.x, p.y
	slide(p, p.vx, p.vy, RAD, BODY)
	p.vx, p.vy = p.x - ox, p.y - oy
	local fl, ce = space_at(p.x, p.y, p.z, RAD, BODY)
	if p.ground then
		if p.z - fl > STEP then p.ground = false
		else
			p.eye = p.eye - (fl - p.z)                  -- smooth stairs: the eye catches up
			p.z = fl
		end
	end
	if not p.ground then
		p.vz = p.vz - GRAV
		p.z = p.z + p.vz
		if p.z <= fl then
			if p.vz < -9 then hurt_player(8) end
			if p.vz < -2.5 then snd("land", min(1, -p.vz / 8), 2) end
			kick = max(kick, min(0.4, -p.vz * 0.05))
			p.z, p.vz, p.ground = fl, 0, true
		elseif p.z + BODY > ce then p.z, p.vz = ce - BODY, min(0, p.vz) end
	end
	local want = p.hp > 0 and EYE or 12
	p.eye = p.eye + (want - p.eye) * 0.18
	v = sqrt(p.vx * p.vx + p.vy * p.vy)
	if p.ground then
		local b = p.bob
		p.bob = b + v * 0.0045
		if flr(b * 2) ~= flr(p.bob * 2) and v > 1.5 then snd("step", 0.6, 2) end        -- twice a bob
	end
	p.speed = v
	if p.z < -30 and p.z > -44 and tick % 12 == 0 then hurt_player(12) snd("sizzle", 0.8, 2) end            -- lava
	for i in all(items) do
		if abs(i.x - p.x) < 28 and abs(i.y - p.y) < 28 and abs(i.z - p.z) < 60 and p.hp > 0 then
			local k = i.kind
			if k == "health" then if p.hp >= 100 then goto skip end p.hp = min(100, p.hp + 25) say("25 health")
			elseif k == "shells" then p.shells = p.shells + 15 say("15 shells")
			elseif k == "rockets" then p.rockets = p.rockets + 5 say("5 rockets")
			else p.has[2] = true p.gun = 2 p.rockets = p.rockets + 5 say("rocket launcher") end
			snd(k == "health" and "health" or k == "launcher" and "weapon" or "ammo", 0.9, 2)
			del(items, i)
		end
		::skip::
	end
end

-- ------------------------------------------------------------ monsters ---
local function turn_to(m, want, rate)
	local d = (want - m.yaw + 0.5) % 1 - 0.5
	m.yaw = m.yaw + mid(-rate, d, rate)
	return abs(d)
end

local function update_mob(m)
	local d, p = m.def, player
	if m.st == "dead" then return end
	local dx, dy = p.x - m.x, p.y - m.y
	local dist = sqrt(dx * dx + dy * dy)
	if (tick + m.mt) % 8 == 0 then
		m.sees = p.hp > 0 and dist < 900 and trace(m.x, m.y, m.z + 50, p.x, p.y, p.z + 40, 22)
	end
	if m.st == "idle" then
		if m.sees and dist < 640 then m.st = "chase" set_anim(m, "walk") mob_snd(m, "sight", 1) end
		return
	end
	if m.st == "pain" then
		m.wait = m.wait - 1
		if m.wait <= 0 then m.st = "chase" set_anim(m, "walk") end
		return
	end
	local want = -atan2(dx, dy) % 1
	if atan2(0, 1) > 0.5 then want = atan2(dx, -dy) end
	if m.st == "attack" then
		turn_to(m, want, 0.01)
		local t = (tick - m.at) / 60 * 14 / 11
		if not m.struck and t >= d.hit_at then
			m.struck = true
			if d.model == "knight" then
				if dist < d.range + 16 and abs(p.z - m.z) < 50 and p.hp > 0 then
					hurt_player(14)
					snd("clang", 0.7, nil, m.x, m.y, m.z + 40)
				end
			else
				local c, s = cos(m.yaw), -sin(m.yaw)
				local x, y, z = m.x + c * 34, m.y + s * 34, m.z + 48
				local tx, ty, tz = p.x - x, p.y - y, p.z + 34 - z
				local l = sqrt(tx * tx + ty * ty + tz * tz) / 6
				add(shots, {kind = "bolt", x = x, y = y, z = z, vx = tx / l, vy = ty / l, vz = tz / l, t = 0})
				snd("cast", 1, nil, x, y, z)
			end
		end
		if t >= 1 then m.st, m.cool = "chase", d.model == "knight" and 10 or 70 set_anim(m, "walk") end
		return
	end
	-- chase
	m.cool = max(0, (m.cool or 0) - 1)
	local off = turn_to(m, m.dodge and m.dodge_yaw or want, 0.014)
	if m.dodge then m.dodge = m.dodge > 1 and m.dodge - 1 or nil end
	if m.sees and dist < d.range and m.cool == 0 and off < 0.09 then
		m.st, m.struck = "attack", false
		set_anim(m, "attack")
		snd(d.model == "knight" and "swing" or "charge", 0.8, nil, m.x, m.y, m.z + 44)
		return
	end
	if dist < d.range * 0.6 and d.model == "warlock" and m.sees then return end
	if dist > 34 then
		local c, s = cos(m.yaw) * d.speed, -sin(m.yaw) * d.speed
		local moved = slide(m, c, s, d.rad, d.h, 24)
		if d.model == "knight" and (tick + m.mt * 5) % 22 == 0 and dist < 700 then snd("clank", 0.7, nil, m.x, m.y, m.z) end
		if not moved and not m.dodge then m.dodge, m.dodge_yaw = 30, (want + rnd({-0.2, 0.2, 0.3, -0.3})) % 1 end
		local fl = space_at(m.x, m.y, m.z, d.rad, d.h)
		if fl > -900 then m.z = m.z + mid(-4, fl - m.z, 6) end
		for o in all(mobs) do                            -- keep bodies apart
			if o ~= m and o.hp > 0 then
				local ax, ay = m.x - o.x, m.y - o.y
				local q = ax * ax + ay * ay
				if q < 900 and q > 0 then q = sqrt(q) slide(m, ax / q * 1.2, ay / q * 1.2, d.rad, d.h, 24) end
			end
		end
	end
end

local function update_shot(s)
	s.t = s.t + 1
	local steps = 2
	for k = 1, steps do
		local nx, ny, nz = s.x + s.vx / steps, s.y + s.vy / steps, s.z + s.vz / steps
		local hit = point_solid(nx, ny, nz)
		if s.mine then
			for m in all(mobs) do
				if m.hp > 0 and abs(m.x - nx) < 20 and abs(m.y - ny) < 20 and nz > m.z and nz < m.z + 66 then hit = true end
			end
		elseif abs(player.x - nx) < 18 and abs(player.y - ny) < 18 and nz > player.z and nz < player.z + 60 then
			hurt_player(12)
			hit = true
		end
		if hit or s.t > 400 then
			del(shots, s)
			if s.mine then explode(s.x, s.y, s.z) else
				puff(s.x, s.y, s.z, 7, 12, 2.5, 26)
				snd("bolt_hit", 0.9, nil, s.x, s.y, s.z)
			end
			return
		end
		s.x, s.y, s.z = nx, ny, nz
	end
	if s.mine and s.t % 3 == 0 and #puffs < 12 then puff(s.x - s.vx, s.y - s.vy, s.z - s.vz, 6, 2, 0.5, 16) end
end

function _update()
	tick = tick + 1
	if msg_t > 0 then msg_t = msg_t - 1 end
	if keyp("v") then set_mode(mode_i % #MODES + 1) end
	if keyp("h") then show_stats = not show_stats end
	if keyp("r") then reset_game() end
	if keyp("m") then sound_on = not sound_on say(sound_on and "sound on" or "sound off") end
	local f, s, j = control()
	move_player(f, s, j)
	player.cd = max(0, player.cd - 1)
	flash_t, hurt_t = max(0, flash_t - 1), max(0, hurt_t - 1)
	kick, shake = kick * 0.86, shake * 0.88
	sound_update(player, torches)
	for m in all(mobs) do update_mob(m) end
	for i = #shots, 1, -1 do update_shot(shots[i]) end
	for i = #booms, 1, -1 do
		booms[i].t = booms[i].t + 1
		if booms[i].t > 34 then deli(booms, i) end
	end
	for i = #puffs, 1, -1 do
		local u = puffs[i]
		u.t = u.t + 1
		if u.t > u.life then deli(puffs, i)
		else
			for q in all(u.p) do
				q[1], q[2], q[3] = q[1] + q[4], q[2] + q[5], q[3] + q[6]
				q[6] = q[6] - 0.13
			end
		end
	end
end

-- ---------------------------------------------------------------- draw ---
local function lit_mesh(name, x, y, z, yaw, pitch, scale, shadow, znear, up)
	local cell = grid_cell(x, y)
	local l = body_lights(x, y, z + (up or 30), cell, 5)
	mesh_draw(MODELS[name], x, y, z, yaw, pitch, scale, view, l, LEVEL.ambient + 0.7, shadow, znear)
end

local function draw_mob(o)
	local m = o.m
	local name = o._d > 230 and m.def.model .. "_lod" or m.def.model
	local md = MODELS[name]
	mesh_pose(md, m.anim, (tick - m.at) / 60 + (m.anim == "idle" and m.t0 or 0), m.prev, m.prev_t, min(1, (tick - m.at) / 8))
	lit_mesh(name, m.x, m.y, m.z, m.yaw, 0, 1, o._d < 420 and m.z or nil)
end
local function draw_torch(o)
	local t = o.m
	if o._d < 330 then lit_mesh("torch", t.x, t.y, t.z, t.yaw, 0, 1, nil) end
	local k = (flr(tick / 5) + t.seed) % 6
	billboard(FX["flame" .. k], t.x, t.y, t.z + 17, 14, 28)
end
local function draw_item(o)
	local i = o.m
	if o._d > 800 then return end
	lit_mesh(i.kind, i.x, i.y, i.z + (i.kind == "launcher" and 16 or 0), tick / 240, 0, i.kind == "launcher" and 1.3 or 1, o._d < 260 and i.z or nil)
end
local function draw_shot(o)
	local s = o.m
	if s.kind == "rocket" then
		lit_mesh("rocket", s.x, s.y, s.z, s.yaw, s.pitch, 1, nil, nil, 0)
		billboard(FX.glow, s.x - s.vx * 0.9, s.y - s.vy * 0.9, s.z - s.vz * 0.9, 13, 13)
	else
		local w = 17 + sin(tick / 9) * 3
		billboard(FX.bolt, s.x, s.y, s.z, w, w)
	end
end
local function draw_boom(o)
	local b = o.m
	billboard(FX["boom" .. min(7, b.t // 4)], b.x, b.y, b.z + b.t * 0.4, 120, 120)
end
local function draw_puff(o)
	local u = o.m
	local sh = u.ramp * 8 + max(1, 7 - flr(u.t / u.life * 6))
	for q in all(u.p) do
		local x, y, s = to_screen(q[1], q[2], q[3])
		if x then
			local r = max(0, flr(s * 1.1))
			rectfill(x, y, x + r, y + r, sh)
		end
	end
end

local function push(list, m, rad, zc, fn) add(list, {x = m.x, y = m.y, z = m.z + zc, rad = rad, draw = fn, m = m}) end

local function add_light(x, y, z, r, i, own)
	local c = cell_vis(grid_cell(x, y))
	add(DL, {x = x, y = y, z = z, r = r, i = i, pv = c and c.polys, own = own})
end

function camera()
	local p = player
	local b = p.bob
	local amp = min(1, (p.speed or 0) / SPEED)
	return {x = p.x, y = p.y, z = p.z + p.eye + sin(b * 2) * 1.6 * amp, yaw = p.yaw + (rnd(1) - 0.5) * shake * 0.0009,
		pitch = p.pitch + kick * 0.008 + (rnd(1) - 0.5) * shake * 0.0009, roll = p.hp <= 0 and 0.09 or 0}
end

local function draw_gun(cam)
	if player.hp <= 0 then return end
	local w = WEAPON[player.gun]
	local amp = min(1, (player.speed or 0) / SPEED)
	local sx, sy = sin(player.bob) * 0.9 * amp, abs(cos(player.bob)) * 0.7 * amp
	local ahead, side, down = 17 - kick * 5, 7.5 + sx, 9 + sy
	if w.model == "launcher" then ahead, side, down = 17 - kick * 7, 10 + sx, 12 + sy end
	local v = view
	local x = v[10] + v[7] * ahead + v[1] * side - v[4] * down
	local y = v[11] + v[8] * ahead + v[2] * side - v[5] * down
	local z = v[12] + v[9] * ahead + v[3] * side - v[6] * down
	local md = MODELS[w.model]
	-- the pump / the drum is bone 1
	local t = player.cd / w.rate
	if w.model == "shotgun" then md.rigid = false end
	md.POSE:set(9, 1, (w.model == "shotgun" and t > 0.15 and t < 0.6) and -sin((t - 0.15) / 0.9) * -4 or 0)
	if flash_t > 2 then
		local r = w.model == "shotgun" and 28 or 24
		billboard(FX.muzzle, x + v[7] * r, y + v[8] * r, z + v[9] * r + 1, 16 + rnd(5), 16 + rnd(5), rnd(1) < 0.5)
	end
	lit_mesh(w.model, x, y, z, cam.yaw + 0.008, cam.pitch + 0.004 + kick * 0.02, 1, nil, 1.5, 0)
end

local function big(s, x, y, c)
	print("\6w\6t" .. s, x + 1, y + 1, 1)
	print("\6w\6t" .. s, x, y, c)
end

local function hud()
	local p = player
	if hurt_t > 0 then
		for i = 0, hurt_t // 3 do rect(i, i, SW - 1 - i, SH - 1 - i, 5 * 8 + 5 - i // 2) end
	end
	big(p.hp, 8, SH - 20, p.hp > 30 and 39 or 45)
	print("health", 8, SH - 27, 37)
	local w = WEAPON[p.gun]
	local a = tostring(p[w.ammo])
	big(a, SW - 8 - #a * 10, SH - 20, 15)
	print(w.ammo, SW - 8 - #w.ammo * 5, SH - 27, 14)
	if p.hp > 0 then
		pset(CX - 3, CY, 55) pset(CX + 3, CY, 55) pset(CX, CY - 3, 55) pset(CX, CY + 3, 55)
	end
	if msg_t > 0 then print(msg, CX - #msg * 2.5, SH * 0.24, 54) end
	if show_stats then
		poke(0x550b, 0x3f)
		rectfill(2, 2, 122, 53, DARK) rectfill(2, 2, 122, 53, DARK)
		poke(0x550b, 0)
		cpu_avg = cpu_avg * 0.9 + stat(1) * 0.1
		print(string.format("%.0fx%.0f  %.0f fps  cpu %.0f%%", SW, SH, stat(7), cpu_avg * 100), 5, 5, 7)
		print(string.format("world  %.0f quads %.0f nodes", bsp_stats.polys, bsp_stats.nodes), 5, 14, 6)
		print(string.format("relit  %.0f surfs %.0fk texels", light_stats.relit, light_stats.texels // 1000), 5, 23, 53)
		print(string.format("lights %.0f moving", light_stats.dl), 5, 32, 53)
		print(string.format("meshes %.0f  %.0f quads", mesh_stats.meshes, mesh_stats.quads), 5, 41, 28)
	end
end

function _draw()
	local t = tick / 60
	local cam = camera()
	view_set(cam)
	styles_update(t)
	-- this frame's moving lights
	DL = {}
	for s in all(shots) do
		if s.kind == "rocket" then add_light(s.x, s.y, s.z, 260, 8 + rnd(1.5)) else add_light(s.x, s.y, s.z, 200, 7 + rnd(1)) end
	end
	for b in all(booms) do
		local k = 1 - b.t / 34
		add_light(b.x, b.y, b.z + 12, 380 * (0.55 + 0.45 * k), 17 * k)
	end
	if flash_t > 0 then
		local fx, fy, fz = aim()
		add_light(player.x + fx * 20, player.y + fy * 20, player.z + player.eye + fz * 20, 320, flash_t * 2.4)
	end
	if lantern then add_light(player.x - 6 * sin(player.yaw), player.y, player.z + 40, 230, 3.2) end
	lights_begin(view[10], view[11], view[12])
	mesh_stats.meshes, mesh_stats.quads, mesh_stats.rows = 0, 0, 0

	objs = {}
	for m in all(mobs) do push(objs, m, 48, m.st == "dead" and 12 or 32, draw_mob) end
	for m in all(torches) do push(objs, m, 24, 8, draw_torch) end
	for m in all(items) do push(objs, m, 30, 14, draw_item) end
	for m in all(shots) do push(objs, m, 20, 0, draw_shot) end
	for m in all(booms) do push(objs, m, 60, 0, draw_boom) end
	for m in all(puffs) do push(objs, m, 80, 2, draw_puff) end
	bsp_draw(objs, t)
	draw_gun(cam)
	hud()
end
