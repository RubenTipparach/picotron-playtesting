--[[pod_format="raw"]]
--[[
	sound.lua - sampled sound on Picotron's synth

	The synth has no sample player, but a wavetable entry may be up to 32768
	points long and it reads 1024 of them per cycle of the note: an oscillator
	at pitch 0 on such an entry *is* a 16.7 kHz sample player. Every sound is
	one instrument (mixer + oscillator) with its own wavetable. A one-shot has a
	volume envelope that closes before the entry wraps around.

	Mixing is Quake's: volume falls off linearly with distance, pan is the
	direction along the listener's right. Channels:
	  0 weapon, 1 player's voice, 2 pickups and feet, 3-10 the world,
	  11-12 the two nearest torches, 13 lava, 14 wind
]]

local AUDIO, WAVES = 0x30000, 0x200000
local RANGE = 1000
local SND, voice = {}, {}
local loops = {}
local ear = {x = 0, y = 0, z = 0, rx = 0, ry = 1}
local clock, wind_v = 0, 0.1
local LAVA, SKY = {}, {}               -- {x0, y0, x1, y1, z} of every lava pool and sky polygon
sound_on = true

local function sky_over(x, y)
	for i = 1, #SKY do
		local r = SKY[i]
		if x >= r[1] and x <= r[3] and y >= r[2] and y <= r[4] then return true end
	end
	return false
end

local function find_pools()
	for p in all(LEVEL.polys) do
		local tex = LEVEL.textures[LEVEL.surfs[p[1]][1]]
		local out = tex == "lava" and LAVA or tex == "sky" and SKY
		if out then
			local r = {p[3], p[4], p[3], p[4], p[5]}
			for k = 8, 18, 5 do
				r[1], r[2] = min(r[1], p[k]), min(r[2], p[k + 1])
				r[3], r[4] = max(r[3], p[k]), max(r[4], p[k + 1])
			end
			add(out, r)
		end
	end
end

function sound_init()
	find_pools()
	-- index: 32 instruments at +0x10000, tracks at +0x20000
	poke2(AUDIO, #SOUNDS, 1, 1, 1)
	poke4(AUDIO + 8, 0x10000, 0x20000, 0x100, 0)
	poke2(AUDIO + 24, 0, 16)
	poke(AUDIO + 28, 16)
	memset(AUDIO + 0x20000, 0, 8)                         -- track 0: one row that changes nothing
	poke2(AUDIO + 0x20000, 1)
	poke(AUDIO + 0x20002, 1)
	memset(AUDIO + 0x20008, 255, 192)
	memset(AUDIO + 0x200c8, 0, 128)
	local lut = userdata("i16", 256)                      -- 8 bit square law -> 16 bit
	for i = 0, 255 do
		local v = (i - 128) / 127
		lut[i] = flr(mid(-1, v * abs(v), 1) * 32000)
	end
	local at = WAVES
	for i = 1, #SOUNDS do
		local name, bits, loop, n, hex = unpack(SOUNDS[i])
		local size = 1 << bits
		local pcm = userdata("i16", size)
		-- a triggered oscillator starts half way through its waveform (phase 0 is
		-- the middle), so the sample is stored rotated by half
		local src, half = userdata("u8", n, hex):convert("i32"), size // 2
		lut:take(src, pcm, 0, half, 1, 1, 1, min(n, half))
		if n > half then lut:take(src, pcm, half, 0, 1, 1, 1, n - half) end
		pcm:poke(at)
		local I = AUDIO + 0x10000 + (i - 1) * 512
		memset(I, 0, 512)
		-- node: parent/op, kind/wavetable, flags, -; then per knob: flags
		-- (1 add, 2 multiply by parent, 4 envelope), value, value 2, envelope
		poke(I, 0, 1, 0, 0, 2, 64, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
		poke(I + 32, 0, 2, 0, 0, loop and 2 or 6, 64, 0, 0, 1, 0, 0, 0, 1, (loop or 0) & 255, 0, 0, 1, 0, 0, 0)
		-- envelope 0 (DATA, lerped): 15 steps open, then shut
		poke(I + 256, 2, 1, bits == 15 and 12 or bits == 14 and 6 or 3)
		memset(I + 264, 255, 15)
		poke(I + 480, (at >> 8) & 255, at >> 16, bits, 1)
		SND[name] = {inst = i - 1, frames = flr(size / 16744 * 60 * 0.95)}
		at = at + size * 2
	end
	SOUNDS = nil
	for c = 11, 14 do loops[c] = {vol = -1} end
end

-- how a point sounds from here -> volume 0..1, pan -100..100
local function hear(x, y, z)
	local dx, dy, dz = x - ear.x, y - ear.y, z - ear.z
	local d = sqrt(dx * dx + dy * dy + dz * dz)
	local side = d > 1 and (dx * ear.rx + dy * ear.ry) / d or 0
	return max(0, 1 - d / RANGE), side * min(1, d / 60) * 100
end

-- note() uses the channel's audio base address but never sets it: on a channel
-- that has not played an sfx() it is 0, and the synth takes instruments out of
-- screen memory (noise; if the pixels spell "echo node", Picotron crashes). So
-- every start goes through the empty track 0 first.
local function start(c, s, vol, pan, pitch)
	sfx(0, c)
	sfx(-1, c)
	note(pitch, s.inst, flr(vol * 64), 0, 0, c, true, flr(pan))
end

-- play a sound; with a position it is placed in the world, else at the player
-- on channel c. vary: random pitch either side, in semitones
function snd(name, vol, c, x, y, z)
	local s = SND[name]
	vol = vol or 1
	local pitch = 1 + flr(rnd(3))
	if not x then
		voice[c] = {left = s.frames}
		start(c, s, vol, 0, pitch)
		return
	end
	local v, pan = hear(x, y, z)
	-- behind a wall: duller is not on offer, quieter is
	if v < 0.85 and not trace(ear.x, ear.y, ear.z, x, y, z, 24) then v = v * 0.6 end
	v = v * vol
	if v < 0.02 then return end
	-- a free world channel, or steal the quietest if this one is louder
	local best, bv = nil, v
	for i = 3, 10 do
		local o = voice[i]
		if not o then best = i break end
		local loud = o.v * min(1, o.left / 20)
		if loud < bv then best, bv = i, loud end
	end
	if not best then return end
	voice[best] = {left = s.frames, x = x, y = y, z = z, v = v, k = v / max(0.01, (hear(x, y, z)))}
	start(best, s, v, pan, pitch)
end

local function loop(c, name, vol, pan, pitch)
	local l = loops[c]
	local q, s = flr(vol * 64), SND[name]
	pan = flr(pan)
	if stat(400 + c, 1) ~= s.inst then                    -- first time, or another program had the synth
		l.vol, l.pan = q, pan
		start(c, s, vol, pan, pitch)
		return
	end
	vol = q
	if vol ~= l.vol or pan ~= l.pan then
		l.vol, l.pan = vol, pan
		note(0xff, 0xff, vol, 0, 0, c, false, pan)
	end
end

-- once per game tick: move the ears, track sounding voices, run the ambience
function sound_update(p, torches)
	clock = clock + 1
	ear.x, ear.y, ear.z = p.x, p.y, p.z + p.eye
	ear.rx, ear.ry = -sin(p.yaw), -cos(p.yaw)
	poke(0x5538, sound_on and 0x40 or 0)
	for c = 0, 10 do
		local o = voice[c]
		if o then
			o.left = o.left - 1
			if o.left <= 0 then
				sfx(-2, c)
				voice[c] = nil
			elseif o.x and clock % 3 == 0 then
				local v, pan = hear(o.x, o.y, o.z)
				note(0xff, 0xff, flr(v * o.k * 64), 0, 0, c, false, flr(pan))
			end
		end
	end
	if clock % 4 ~= 1 then return end
	local a, b, da, db = nil, nil, 1e9, 1e9
	for t in all(torches) do
		local d = (t.x - ear.x) ^ 2 + (t.y - ear.y) ^ 2 + (t.z - ear.z) ^ 2
		if d < da then a, b, da, db = t, a, d, da elseif d < db then b, db = t, d end
	end
	for i, t in pairs({a, b}) do
		local q = max(0, 1 - sqrt(i == 1 and da or db) / 330)
		local _, pan = hear(t.x, t.y, t.z)
		loop(10 + i, "fire", q * q * 0.55, pan, i == 1 and 0 or 2)
	end
	local lava, lp = 0, 0
	for i = 1, #LAVA do
		local r = LAVA[i]
		local x, y = mid(r[1], ear.x, r[3]), mid(r[2], ear.y, r[4])
		local d = sqrt((x - ear.x) ^ 2 + (y - ear.y) ^ 2 + (r[5] - ear.z) ^ 2)
		local v = max(0, 1 - d / 520)
		if v > lava then lava = v local _, q = hear(x, y, r[5]) lp = q * 0.7 end
	end
	loop(13, "lava", lava * lava * 0.9, lp, 0)
	-- wind: under the open sky, and a draught everywhere else
	local sky = sky_over(ear.x, ear.y) and 0.55 or 0.13
	wind_v = wind_v + (sky - wind_v) * 0.06
	loop(14, "wind", wind_v * (0.8 + 0.2 * sin(clock / 700)), sin(clock / 1100) * 30, 0)
end
