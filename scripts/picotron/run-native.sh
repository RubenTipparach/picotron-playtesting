#!/usr/bin/env bash
# Run a cart in the real Picotron binary, headless, and collect what it writes.
#
#   PICOTRON_BIN=<bin> scripts/picotron/run-native.sh <cart.p64> <scenario.lua> <out dir> [timeout s]
#
# The scenario is appended to a copy of main.lua, so it sees the cart's globals
# and can wrap _init/_update/_draw. It reports with
#   store("/out/name.txt", str)      (gets a pod header line)
#   store("/out/name.scr", pod(ud))  (converted to name.png with the live palette
#                                     if it also stores name.pal: "rrggbb " x 64)
# and must end with mkdir("/out/done"). printh() goes to this script's stdout.
# Unlike `picotron -x`, this has a display, real frame timing and stat(1).
set -euo pipefail
cart=$1 scenario=$2 out=$3 secs=${4:-40}
: "${PICOTRON_BIN:?set PICOTRON_BIN to the picotron binary}"
home=$(mktemp -d)
trap 'rm -rf "$home"' EXIT
rm -f "$out/error.txt" "$out/log.txt"
mkdir -p "$home/drive/appdata/system" "$home/drive/out" "$home/desktop" "$out"
printf 'mount / %s/drive\n' "$home" > "$home/picotron_config.txt"
cp -r "$cart" "$home/drive/game.p64"
{ echo; cat "$scenario"; cat <<'LUA'

-- run-native.sh: a runtime error ends the run at once
for _, n in pairs({"_init", "_update", "_draw"}) do
	local f = _ENV[n]
	if f then
		_ENV[n] = function()
			local co = cocreate(f)                    -- (Picotron has no pcall)
			local ok, e = coresume(co)
			if not ok then
				store("/out/error.txt", n .. ": " .. tostr(e))
				mkdir("/out/done")
				_update, _draw = function() end, function() end
			end
		end
	end
end
LUA
} >> "$home/drive/game.p64/main.lua"
printf -- '--[[pod_format="raw"]]\ncreate_process("/game.p64")\n' > "$home/drive/appdata/system/startup.lua"
xvfb-run -a -s "-screen 0 1024x700x24 -fbdir $home" "$PICOTRON_BIN" -home "$home" > "$home/log" 2>&1 &
pid=$!
for _ in $(seq $((secs * 5))); do
	[ -d "$home/drive/out/done" ] && break
	kill -0 $pid 2>/dev/null || break
	sleep 0.2
done
ok=0; [ -d "$home/drive/out/done" ] || { ok=1
	echo "TIMEOUT: scenario never reached /out/done (screen: $out/timeout.png)"
	cp "$home/Xvfb_screen0" "$out/timeout.xwd" || true; }
pkill -f -- "^$PICOTRON_BIN -home $home" 2>/dev/null || true
wait $pid 2>/dev/null || true
grep -av ALSA "$home/log" | tail -${LOG_LINES:-60} || true
cp -r "$home/drive/out/." "$out/"
if [ -f "$out/error.txt" ]; then ok=1; echo "RUNTIME ERROR"; cat "$out/error.txt"; echo; fi
python3 -I "$(dirname "$0")/scr2png.py" "$out" || true
exit $ok
