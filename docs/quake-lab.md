# Quake Lab

`carts/quake-lab.p64` - a Quake-style renderer built on Picotron 0.3.0e's batch
operations: real-time light on a BSP world, and skinned, lit, shadow-casting
monsters. FPS Render Lab is untouched and stays as the older baseline.

**Controls:** WASD, mouse (click to lock) or arrows, click / ctrl fire, space
jump, 1/2 weapon, L lantern, V resolution (320x180, 240x135, 480x270), H stats,
R restart.

## How a frame works

| Part | File | Idea |
|---|---|---|
| World | `bsp.lua` | The current 64u cell's PVS is one compact vertex table, transformed, projected and visibility-tested by ~40 userdata calls. A BSP pruned to that cell gives back-to-front order. Each surviving quad: one table `lerp()` for its edges, one `tline3d()`. |
| Light | `light.lua` | Quake's surface cache, relit live. Each surface's texture = albedo x light + ramp. Light = baked layers (one per flicker *style*, so flickering torches keep shadows) + moving lights, `(1 - d2/r2)^2`, one `matmul` for all samples. Overbright: light may exceed 1x, clamped after the texture. |
| Meshes | `mesh.lua` | Pose blend, 2-bone skinning, N.L per vertex, projection, culling, depth sort: all batched, no per-vertex or per-polygon Lua. |
| Shadows | `mesh.lua` | The posed mesh flattened along its strongest light into a 64x64 mask, laid on the floor through a darkening colour table. |

The palette is 8 material ramps x 8 shades: colour = `ramp*8 + shade`. Ramps 6
(fire) and 7 (arcane) are emissive and ignore light.

Moving-light rebuilds are capped (`RELIT_BUDGET`): past it surfaces refresh every
2nd or 3rd frame.

**Cost** (320x180, real runtime, 100% = the 60 fps budget): most views 45-100%,
the great hall ~105-120%, a rocket crossing it up to ~210%. With a bot playing,
83-88% of frames fit in 60 fps; the rest run at 30 with game speed unchanged.
Memory ~22 MB of Picotron's 32.

Known gaps: no sound; moving lights cast no shadows on the world (as in Quake);
mesh shadows land on flat floor only.

## Regenerating the data (`level.lua`, `models.lua`, `art.lua` are generated)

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

## Testing in the real runtime

`scripts/picotron/run-native.sh` boots a cart in the real binary under Xvfb with
a Lua scenario appended, in seconds. Runtime errors end the run with the message.

```bash
PICOTRON_BIN=<bin> scripts/picotron/run-native.sh carts/quake-lab.p64 tools/quake-lab/shots.lua /tmp/shots
```

`shots.lua`: screenshots + frame cost at fixed poses (`SHOT_POSES` to override).
`soak.lua`: a bot plays; reports the cost distribution, memory, any error.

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
- Memory is capped: cache decoded data with a limit.
