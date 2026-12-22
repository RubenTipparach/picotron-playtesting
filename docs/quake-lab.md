# Quake Lab

`carts/quake-lab.p64` - a Quake-style renderer built on Picotron 0.3.0e's batch
operations: real-time light on a BSP world, and skinned, lit, shadow-casting
monsters. FPS Render Lab is untouched and stays as the older baseline.

**Controls:** WASD, mouse (click to lock) or arrows, click / ctrl fire, space
jump, 1/2 weapon, L lantern, V resolution (320x180, 240x135, 480x270), H stats,
M mute, R restart.

## How a frame works

| Part | File | Idea |
|---|---|---|
| World | `bsp.lua` | The current 64u cell's PVS is one compact vertex table, transformed, projected and visibility-tested by ~40 userdata calls. A BSP pruned to that cell gives back-to-front order. Each surviving quad: one table `lerp()` for its edges, one `tline3d()`. |
| Light | `light.lua` | Quake's surface cache, relit live. Each surface's texture = albedo x light + ramp. Light = baked layers (one per flicker *style*, so flickering torches keep shadows) + moving lights, `(1 - d2/r2)^2`, one `matmul` for all samples. Overbright: light may exceed 1x, clamped after the texture. |
| Meshes | `mesh.lua` | Pose blend, 2-bone skinning, N.L per vertex, projection, culling, depth sort: all batched, no per-vertex or per-polygon Lua. |
| Shadows | `mesh.lua` | The posed mesh flattened along its strongest light into a 64x64 mask, laid on the floor through a darkening colour table. |
| Sound | `sound.lua` | 27 sampled effects and 3 ambient loops, placed by distance and pan. The synth has no sample player, but a wavetable entry can be 32768 points long: an oscillator at pitch 0 on it is a 16.7 kHz one. |

The palette is 8 material ramps x 8 shades: colour = `ramp*8 + shade`. Ramps 6
(fire) and 7 (arcane) are emissive and ignore light.

Moving-light rebuilds are capped (`RELIT_BUDGET`): past it surfaces refresh every
2nd or 3rd frame.

**Cost** (320x180, real runtime, 100% = the 60 fps budget): most views 45-100%,
the great hall ~105-120%, a rocket crossing it up to ~210%. With a bot playing,
83-88% of frames fit in 60 fps; the rest run at 30 with game speed unchanged.
Memory ~22 MB of Picotron's 32.

Known gaps: walls do not muffle sound, only quieten it; moving lights cast no shadows on the world (as in Quake);
mesh shadows land on flat floor only.

## Regenerating the data (`level.lua`, `models.lua`, `art.lua`, `sounds.lua` are generated)

```bash
python3 tools/quake-lab/compile.py
```

compiles `carts/quake-lab.map` (edit it in TrenchBroom). `light` and `torch`
entities take `light` (radius) and `style` (0 steady, 1-2 torch, 3 lava, 4
failing, 5 arcane). `gen_level.py` only seeds the .map and overwrites it.

```bash
python3 tools/quake-lab/gen_models.py --preview /tmp/models.png
```

```bash
python3 tools/quake-lab/gen_art.py --sheet /tmp/art.png
```

```bash
python3 tools/quake-lab/gen_sounds.py --preview /tmp/sounds.wav
```

## Testing in the real runtime

`scripts/picotron/run-native.sh` boots a cart in the real binary under Xvfb with
a Lua scenario appended, in seconds. Runtime errors end the run with the message.

```bash
PICOTRON_BIN=<bin> scripts/picotron/run-native.sh carts/quake-lab.p64 tools/quake-lab/shots.lua /tmp/shots
```

`shots.lua`: screenshots + frame cost at fixed poses (`SHOT_POSES` to override).
`soak.lua`: a bot plays; reports the cost distribution, memory, any error.
`sounds.lua`: plays every effect; record it with SDL's disk audio driver (see the file).

## 0.3.0e facts found the hard way

- Table lerp is `lerp(params, SRC, DEST)`; the manual lists the last two swapped.
  Upward or flat edges write nothing, so a static table holding every edge in
  both directions sorts left from right by itself.
- Its cost grows with the span written *so far in that call*: batch ~8 quads per
  call, not a whole mesh. Rows clipped off the start of the buffer are charged.
- `tline3d` flag `0x300` with +0.5 on x and y matches lerp's sampling.
- `matmul` steps m1's rows by m1's *width*: a list of 4x3 matrices must live in a
  3-wide userdata. Give it an output: with nil it did not batch.
- `blit` from a userdata onto itself dropped a tile; use separate ones.
- No `pcall`/`xpcall`; `cocreate`/`coresume` catches errors.
- **`note()` never sets a channel's audio base address.** On a channel that has not
  played an `sfx()` it is 0: instruments are read out of screen memory, which is noise
  at best and can crash Picotron (a pixel that spells "echo node" clears a null
  buffer). Play an empty track with `sfx(n, ch)` first, as `start()` in `sound.lua`.
- Custom wavetables: 1024 samples per cycle, up to `w_bits` 15, and a triggered
  oscillator starts half way through the entry.
- Node parameter flags: 1 add to parent, 2 multiply, 4 envelope. 6 with an empty
  envelope is silence.
- `SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=x.raw` records Picotron (s16, stereo, 44.1 kHz).
- Memory is capped: cache decoded data with a limit.
