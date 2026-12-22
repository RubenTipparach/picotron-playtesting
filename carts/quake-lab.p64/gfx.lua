--[[pod_format="raw"]]
--[[
	gfx.lua - palette, textures, skins, screen modes.

	The palette is 8 material ramps of 8 shades: colour = ramp*8 + shade.
	A texel is a ramp and an albedo, so lighting one is
		ramp*8 + floor(albedo * light + dither),   light in 0..6.95 shades
	For the whole-surface version (light.lua) each texture is kept as two f64
	tiles: LUM (albedo; 0 for emissive ramps) and BASE (ramp*8 + ordered
	dither, + the fixed shade for emissive ones). Lighting any rectangle of it
	is then ONE mul and ONE add.
]]

-- screen modes (V): 0.3.0e added vid(1) = 320x180
MODES = {{0, 480, 270}, {1, 320, 180}, {3, 240, 135}}
mode_i = 2
LIGHT_MAX = 6.95                 -- brightest shade
OVERBRIGHT = 11                  -- light itself may go past it: dark texels keep brightening
CLEAR = 56                       -- transparent colour (arcane ramp, shade 0)
DARK = 48                        -- draws as "darken what is there": shadows, HUD panels

TW = {[0] = 136, 68, 34}         -- LUM/BASE tile width per mip (surfaces are <= 128 texels + padding)
LUM, BASE = {}, {}               -- [texture][mip]
SKY_TEX, LAVA_TEX = 0, 0
SKY_SPR, LAVA_SPR, SHADOW_SPR, FX_SPR, SKIN_SPR, SURF_SPR = 1000, 1001, 1002, 1010, 1100, 1200
FX, SKIN = {}, {}

local BAYER = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5}
local function dither(x, y) return (BAYER[(y & 3) * 4 + (x & 3) + 1] + 0.5) / 16.4 end

function set_mode(i)
	mode_i = i
	local m = MODES[i]
	vid(m[1])
	SW, SH = m[2], m[3]
	CX, CY, FOCAL = SW / 2, SH / 2, SW * 0.52
	palette_init()
	raster_init()
end

function palette_init()
	for i = 0, 63 do pal(i, ART.pal[i + 1], 2) end
	palt(0, false)                              -- black is a colour here
	palt(CLEAR, true)
	-- row DARK of colour table 0: 45% darker on the same ramp; emissive ramps pass
	for t = 0, 63 do
		local v = t
		if t < 48 then v = (t & 0x38) | flr((t & 7) * 0.55) end
		if t == 0 then v = DARK end             -- (shapes look up target 0: keep DARK itself there)
		poke(0x8000 + DARK * 64 + t, v | 0xc0)
	end
end

local function decode(e) return userdata("u8", e[1], e[2], e[3]) end

-- f64 LUM/BASE of a packed (ramp<<5 | albedo) image, tiled to w x h
local function light_pair(src, w, h, mip, dith)
	local sw, sh = src:width() >> mip, src:height() >> mip
	local l, b = userdata("f64", sw, sh), userdata("f64", sw, sh)
	local st, k = 1 << mip, 1 << (mip * 2)
	for y = 0, sh - 1 do
		for x = 0, sw - 1 do
			local c = src:get(x * st, y * st)
			local a = 0
			for j = 0, st - 1 do for i = 0, st - 1 do a = a + (src:get(x * st + i, y * st + j) & 31) end end
			a = a / k / 31
			local r = c >> 5
			local d = (dither(x, y) - 0.5) * dith + 0.5
			if r >= 6 then b:set(x, y, r * 8 + max(1, a * 6.9) + d * 0.95)
			else l:set(x, y, a) b:set(x, y, r * 8 + d) end
		end
	end
	local L, B = userdata("f64", w, h), userdata("f64", w, h)
	for y = 0, h - 1, sh do
		for x = 0, w - 1, sw do blit(l, L, 0, 0, x, y, sw, sh) blit(b, B, 0, 0, x, y, sw, sh) end
	end
	return L, B
end

function gfx_init()
	for i, name in ipairs(LEVEL.textures) do
		local src = decode(ART.tex[name])
		if name == "sky" or name == "lava" then
			local _, B = light_pair(src, src:width(), src:height(), 0, 0.8)
			local s = userdata("u8", src:width(), src:height())
			B:convert(s)
			if name == "sky" then SKY_TEX = i - 1 set_spr(SKY_SPR, s)
			else
				LAVA_TEX = i - 1
				LAVA_SRC = s
				set_spr(LAVA_SPR, s:copy())
			end
		else
			LUM[i - 1], BASE[i - 1] = {}, {}
			for m = 0, 2 do LUM[i - 1][m], BASE[i - 1][m] = light_pair(src, TW[m], TW[m], m, 0.75) end
		end
	end
	-- skins: 16 light levels each, so a face's light is just a sprite index
	local n = 0
	for name, e in pairs(ART.skin) do
		local src = decode(e)
		local L, B = light_pair(src, e[1], e[2], 0, 0.3)
		SKIN[name] = SKIN_SPR + n
		for k = 0, 15 do
			local s = userdata("u8", e[1], e[2])
			L:mul(k / 15 * OVERBRIGHT):min(LIGHT_MAX):add(B, true):convert(s)
			set_spr(SKIN_SPR + n + k, s)
		end
		n = n + 16
	end
	n = 0
	for name, e in pairs(ART.spr) do
		set_spr(FX_SPR + n, decode(e))
		FX[name] = {FX_SPR + n, e[1], e[2]}
		n = n + 1
	end
	set_spr(SHADOW_SPR, userdata("u8", 64, 64))
end

-- lava: Quake's warp, one batch of 64 wobbling rows (then again down the columns)
local LROW, LTMP
function lava_update(t)
	if not LROW then
		LROW = userdata("f64", 12, 64)
		LTMP = userdata("u8", 64, 64)
	end
	palt(CLEAR, false)
	poke2(0x5534, 64, 64)
	for i = 0, 63 do
		local o = sin(i / 64 + t * 0.13) * 5 + t * 3
		LROW:set(0, i, LAVA_SPR, 0, i, 64, i, o, i, o + 64, i, 1, 1, 0x100)
	end
	set_spr(LAVA_SPR, LAVA_SRC)
	set_draw_target(LTMP)
	tline3d(LROW)
	set_spr(LAVA_SPR, LTMP)
	local out = LOUT or userdata("u8", 64, 64)
	LOUT = out
	for i = 0, 63 do
		local o = sin(i / 64 * 2 + t * 0.09) * 4 + t * 2
		LROW:set(1, i, i, 0, i, 64, i, o, i, o + 64)
	end
	set_draw_target(out)
	tline3d(LROW)
	set_draw_target()
	set_spr(LAVA_SPR, out)
	poke2(0x5534, 0, 0)
	palt(CLEAR, true)
end
