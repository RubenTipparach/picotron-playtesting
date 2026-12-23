-- scenario for scripts/picotron/run-native.sh: plays every sound effect in
-- turn, SND_GAP ticks apart, with the ambience off (SND_FROM, SND_TO: a range). Record it with
--   SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=out.raw   (s16le, stereo, 44.1 kHz)
local names = {}
for i, s in ipairs(SOUNDS) do
	if not s[3] and i >= (SND_FROM or 1) and i <= (SND_TO or 99) then add(names, s[1]) end
end
local t, gap = 0, SND_GAP or 96
local real_torches = {}
function _update()
	t = t + 1
	local k = t - 120
	if k >= 0 and k % gap == 0 then
		local n = names[k // gap + 1]
		if n then snd(n, 1, k // gap % 3) else mkdir("/out/done") end
	end
	local v = note
	note = function(p, i, vol, a, b, c, ...) if c < 11 then v(p, i, vol, a, b, c, ...) end end
	sound_update(player, real_torches)
	note = v
end
