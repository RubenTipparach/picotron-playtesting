#!/usr/bin/env python3
"""
gen_level.py - SEED carts/quake-lab.map (Valve 220 .map, TrenchBroom-editable).

One-time seed: re-running it OVERWRITES the .map.

    python3 tools/quake-lab/gen_level.py && python3 tools/quake-lab/compile.py

64u cells drawn as ASCII, one region per letter; brushes that need more than
a floor and a ceiling (pillars, ledge, stairs, vaults, tombs) are added below.
Every face gets its own texture axes (`uv`): walls hang from the floor line of
their room, trims, columns, treads and tombs are fitted to the face they are
on, vaults are unrolled along their slope. In TrenchBroom these are ordinary
Valve 220 faces: align, fit and shift them in the face inspector.
`light` entities take "light" (radius) and "style" (see STYLES in light.lua).
"""
import os

import numpy as np

from textures import STRIPS

CELL, BOTTOM, TOP = 64, -192, 448
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "carts", "quake-lab.map")

MAP = """
###########################
#sssss########yyyyyyyyyy###
#sssss########yyyyyyyyyy###
#ssssscccccccccyyyyyyyyy###
#ssssscccccccccyyyyyyyyy###
#sssss########yyyyyyyyyy###
###cc#########yyyyyyyyyy###
###cc############cc########
###cc############cc########
#HHHHHHHHHHHHHH##cc########
#HHHHHHHHHHHHHH##cc########
#HHHHHHHHHHHHHHcccc########
#HHHLLLHHLLLHHHcccc########
#HHHLLLHHLLLHHH############
#HHHLLLHHLLLHHH###kkkkkkkk#
#HHHLLLHHLLLHHH###kkkkkkkk#
#HHHHHHHHHHHHHH###kkkkkkkk#
#HHHHHHHHHHHHHH123kkkkkkkk#
#HHHHHHHHHHHHHH123kkkkkkkk#
##################kkkkkkkk#
##################kkkkkkkk#
###########################
""".strip("\n").split("\n")

#            floor ceil  floor tex     ceil tex     riser
REGIONS = {
    "s": dict(floor=0, ceil=192, f="floor_slab", c="ceil_wood", r="step"),
    "c": dict(floor=0, ceil=128, f="floor_slab", c="wall_stone", r="step"),
    "H": dict(floor=0, ceil=320, f="floor_slab", c="ceil_wood", r="wall_brick"),
    "L": dict(floor=-40, ceil=320, f="lava", c="ceil_wood", r="wall_brick"),
    "y": dict(floor=0, ceil=384, f="floor_earth", c="sky", r="step"),
    "k": dict(floor=-64, ceil=80, f="crypt_floor", c="crypt_ceil", r="step"),
    "1": dict(floor=-16, ceil=128, f="tread", c="wall_stone", r="step"),
    "2": dict(floor=-32, ceil=112, f="tread", c="wall_stone", r="step"),
    "3": dict(floor=-48, ceil=96, f="tread", c="wall_stone", r="step"),
}
GH, GW = len(MAP), len(MAP[0])
assert all(len(r) == GW for r in MAP), [len(r) for r in MAP]


def at(c, r):
    return MAP[r][c] if 0 <= r < GH and 0 <= c < GW else "#"


def X(c): return c * CELL                    # west edge of column c
def Y(r): return (GH - r) * CELL             # NORTH edge of row r (row 0 = north)


brushes, ents = [], []


Z = np.array([0.0, 0, 1])


def floor_line(tex, lo, hi):
    """height a wall texture's bottom row stands on"""
    if tex == "crypt_wall":
        return -64
    if tex == "wall_brick":                             # plinth on the floor, cornice at 256, plain brick
        return -128 if hi[2] <= 0 else 144 if lo[2] >= 256 else 0       # above it and down in the pits
    return 0


def uv(n, tex, lo, hi):
    """texture axes for a face with normal n of a brush spanning lo..hi:
    -> u axis, u offset, v axis, v offset, u scale, v scale"""
    if abs(n[2]) > 0.999:                               # floor, ceiling, top, underside
        U, V = np.array([1.0, 0, 0]), np.array([0, -1.0, 0])
        if tex == "sky":
            return U, 0, V, 0, 8, 8
        if tex == "rune":                               # one glyph per square of the brush's width
            k = min(hi[0] - lo[0], hi[1] - lo[1]) / 64
            return U, -lo[0] / k, V, hi[1] / k, k, k
        if tex == "trim":                               # tread plate along the longer side
            if hi[1] - lo[1] > hi[0] - lo[0]:
                return np.array([0, 1.0, 0]), -lo[1] / 2, U, 32 - lo[0] / 2, 2, 2
            return U, -lo[0] / 2, V, 32 + hi[1] / 2, 2, 2
        if tex == "tread":
            return U, -lo[0] / 2, V, hi[1] / 2, 2, 2
        return U, 0, V, 0, 2, 2
    U = np.cross(-n, Z); U /= np.linalg.norm(U)          # to the right, seen from the front
    V = np.cross(-n, U); V *= -np.sign(V[2])             # down the face
    left, right = sorted((np.dot(lo, U), np.dot(hi, U)))
    w, h, top = right - left, hi[2] - lo[2], hi[2]
    k16 = w / (max(1, round(w / 32)) * 16)               # whole 16 texel panels across
    z = floor_line(tex, lo, hi)
    if tex == "trim":
        a, b = min(STRIPS.items(), key=lambda kv: abs(kv[0] - h))[1]
        return U, -left / 2, V, a + top * (b - a) / h, 2, h / (b - a)
    if tex == "pillar":                                  # one 32 texel fluted side per face, joints from the foot up
        k = w / 32
        return U, -left / k + (32 if abs(n[0]) > 0.5 else 0), V, 64 + lo[2] / k, k, k
    if tex == "post":
        k = k16
        return U, -left / k, V, (64 + lo[2] / k) if h > 64 else top / k, k, k
    if tex == "tomb":
        return U, -left / k16, V, 16 * top / h, k16, h / 16
    if tex == "step":
        return U, -left / 2, V, top / 2, 2, 2
    if n[2] < -0.1:                                      # a vault: carry on from the wall below it, along the slope
        k = 0 if abs(n[0]) > 0.1 else 1
        q = np.array(lo, float)                          # a point on its lower edge
        q[k] = lo[k] if n[k] > 0 else hi[k]
        return U, 0, V, 128 - (lo[2] - z) / 2 - np.dot(q, V) / 2, 2, 2
    u0 = 0
    if tex == "crypt_wall":                              # niches: evenly spaced on each wall, one behind the altar
        u0 = 0 if abs(n[1]) > 0.5 else 32 + (Y(17) - 32) / 2 * (1 if n[0] < 0 else -1)
    return U, u0, V, 128 + z / 2, 2, 2


def face(p0, p1, p2, tex, lo, hi):
    f = lambda p: "( %g %g %g )" % tuple(p)
    P = [np.array(p, float) for p in (p0, p1, p2)]
    n = np.cross(P[2] - P[0], P[1] - P[0]); n /= np.linalg.norm(n)
    U, uo, V, vo, su, sv = uv(n, tex, lo, hi)
    a = lambda v, o: "[ %.6g %.6g %.6g %.6g ]" % (*(v + 0.0), o % 128)
    return "%s %s %s %s %s %s 0 %.6g %.6g" % (f(p0), f(p1), f(p2), tex, a(U, uo), a(V, vo), su, sv)


def prism(base, axis, lo, hi, tex, caps=None, sides=None):
    """extrude a convex 2D polygon (counter-clockwise seen from +axis) along axis"""
    o = {"x": lambda a, b, h: (h, a, b), "y": lambda a, b, h: (b, h, a), "z": lambda a, b, h: (a, b, h)}[axis]
    A = np.array([o(*p, h) for p in base for h in (lo, hi)], float)
    F, box_ = [], (A.min(0), A.max(0))
    n = len(base)
    a, b, c = base[0], base[1], base[2]
    caps = caps or (tex, tex)
    # map2bsp's plane: normal = (p2-p0) x (p1-p0)
    F.append(face(o(*a, hi), o(*c, hi), o(*b, hi), caps[1], *box_))
    F.append(face(o(*a, lo), o(*b, lo), o(*c, lo), caps[0], *box_))
    for i in range(n):
        p, q = base[i], base[(i + 1) % n]
        F.append(face(o(*p, lo), o(*p, hi), o(*q, lo), sides[i] if sides else tex, *box_))
    brushes.append(F)


def box(x0, y0, z0, x1, y1, z1, tex, top=None, bottom=None, sides=None):
    """sides: textures of the south, east, north and west faces"""
    prism([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], "z", z0, z1, tex, (bottom or tex, top or tex), sides)


def rects(pred):
    done = set()
    for r in range(GH):
        for c in range(GW):
            if (c, r) in done or not pred(c, r):
                continue
            w = 1
            while c + w < GW and pred(c + w, r) and (c + w, r) not in done:
                w += 1
            h = 1
            while r + h < GH and all(pred(c + k, r + h) and (c + k, r + h) not in done for k in range(w)):
                h += 1
            done |= {(c + i, r + j) for i in range(w) for j in range(h)}
            yield X(c), Y(r + h), X(c + w), Y(r)


WALL = {"k": "crypt_wall", "H": "wall_brick", "L": "wall_brick", "s": "wall_metal", "y": "wall_stone"}
CORNICE = 256


def look(cells):
    """the wall texture of the room these cells belong to"""
    t = [WALL.get(at(c, r), "wall_stone") for c, r in cells if at(c, r) != "#"]
    return max(sorted(set(t)), key=t.count) if t else None


def sides_of(x0, y0, x1, y1):
    """what the rooms south, east, north, west of a block look like"""
    c0, c1, r0, r1 = x0 // CELL, x1 // CELL, GH - y1 // CELL, GH - y0 // CELL
    return [look([(c, r1) for c in range(c0, c1)]), look([(c1, r) for r in range(r0, r1)]),
            look([(c, r0 - 1) for c in range(c0, c1)]), look([(c0 - 1, r) for r in range(r0, r1)])]


def wall(x0, y0, z0, x1, y1, z1, sides, bottom="wall_stone"):
    """a block of masonry, each side in the style of the room it faces"""
    s = [t or "wall_stone" for t in sides]
    cuts = [z0, CORNICE, z1] if "wall_brick" in s and z0 < CORNICE < z1 else [z0, z1]
    for a, b in zip(cuts, cuts[1:]):
        box(x0, y0, a, x1, y1, b, "wall_stone", bottom=bottom, sides=s)


# floors, ceilings
for ch, R in REGIONS.items():
    for x0, y0, x1, y1 in rects(lambda c, r: at(c, r) == ch):
        box(x0, y0, BOTTOM, x1, y1, R["floor"], R["r"], top=R["f"])
        wall(x0, y0, R["ceil"], x1, y1, TOP, sides_of(x0, y0, x1, y1), R["c"])


# walls: solid cells next to open space, grouped by the rooms they face
def faces_of(c, r):
    if at(c, r) != "#" or not any(at(c + i, r + j) != "#" for i in (-1, 0, 1) for j in (-1, 0, 1)):
        return None
    return tuple(sides_of(X(c), Y(r + 1), X(c + 1), Y(r)))


for key in sorted({faces_of(c, r) for r in range(GH) for c in range(GW)} - {None}, key=str):
    for x0, y0, x1, y1 in rects(lambda c, r: faces_of(c, r) == key):
        wall(x0, y0, BOTTOM, x1, y1, TOP, key)


def pillar(cx, cy, z0, z1, w=24, tex="pillar", base="trim"):
    box(cx - w, cy - w, z0, cx + w, cy + w, z1, tex)
    box(cx - w - 8, cy - w - 8, z0, cx + w + 8, cy + w + 8, z0 + 16, base)
    box(cx - w - 8, cy - w - 8, z1 - 16, cx + w + 8, cy + w + 8, z1, base)


def ent(cls, x, y, z, **kv):
    ents.append((cls, x, y, z, kv))


def cell(c, r, z=0):       # centre of a cell
    return X(c) + 32, Y(r) - 32, z


def light(x, y, z, r, style=0):
    ent("light", x, y, z, light=r, style=style)


def torch(c, r, d, z=72, r_=300, style=1):
    r_ = int(r_ * 1.2)
    """wall torch on the d side ('n','s','e','w') of open cell c,r"""
    x, y, _ = cell(c, r)
    dx, dy = {"n": (0, 1), "s": (0, -1), "e": (1, 0), "w": (-1, 0)}[d]
    ent("torch", x + dx * 24, y + dy * 24, z, angle={"e": 180, "n": 270, "w": 0, "s": 90}[d], light=r_, style=style)


# ---- great hall: pillars, trim, ledge + stairs, bridge
HX0, HX1, HY0, HY1 = X(1), X(15), Y(19), Y(9)
for c in (3, 7, 11):
    for r in (12, 16):
        if c == 7:
            pillar(X(8), Y(r) - (0 if r == 12 else 0), 0, 320, 24)
        else:
            pillar(X(c) if c == 3 else X(c) + 64, Y(r), 0, 320, 24)
# lava kerb
for c0 in (4, 9):
    x0, x1, y0, y1 = X(c0), X(c0 + 3), Y(16), Y(12)
    box(x0 - 16, y0 - 16, 0, x1 + 16, y0, 8, "trim")
    box(x0 - 16, y1, 0, x1 + 16, y1 + 16, 8, "trim")
    box(x0 - 16, y0, 0, x0, y1, 8, "trim")
    box(x1, y0, 0, x1 + 16, y1, 8, "trim")
# ledge along the north wall at z 144, stairs up the west wall
box(HX0, HY1 - 96, 128, HX1, HY1, 144, "trim", top="floor_slab", bottom="ceil_wood")
for k in range(8):
    y1 = HY1 - 96 - 32 * k
    box(HX0, y1 - 32, 0, HX0 + 80, y1, 144 - 16 * (k + 1), "step", top="tread")
for c in (3, 7, 11, 14):          # ledge supports
    box(X(c) - 12, HY1 - 96, 0, X(c) + 12, HY1 - 72, 128, "post")
# roof beams
for r in (11, 14, 17):
    box(HX0, Y(r) - 16, 288, HX1, Y(r) + 16, 320, "trim")
# ---- start room: raised rune dais, corner posts
sx, sy, _ = cell(3, 3)
box(sx - 64, sy - 64, 0, sx + 64, sy + 64, 12, "step", top="rune")
for c, r in ((1, 1), (5, 1), (1, 5), (5, 5)):
    x, y, _ = cell(c, r)
    pillar(x, y, 0, 192, 16, "post")
# ---- corridors: 45-degree vaults
def vault_x(x0, x1, y0, y1, z, s, tex, caps):
    prism([(y0, z - s), (y0 + s, z), (y0, z)], "x", x0, x1, tex, caps)
    prism([(y1, z - s), (y1, z), (y1 - s, z)], "x", x0, x1, tex, caps)
def vault_y(x0, x1, y0, y1, z, s, tex, caps):
    prism([(z - s, x0), (z, x0), (z, x0 + s)], "y", y0, y1, tex, caps)
    prism([(z - s, x1), (z, x1 - s), (z, x1)], "y", y0, y1, tex, caps)
vault_x(X(6), X(14), Y(5), Y(3), 128, 32, "wall_stone", ("wall_metal", "wall_stone"))
vault_y(X(3), X(5), Y(9), Y(6), 128, 32, "wall_stone", ("wall_brick", "wall_metal"))
vault_y(X(17), X(19), Y(11), Y(7), 128, 32, "wall_stone", ("wall_stone", "wall_stone"))
# ---- courtyard: broken colonnade, central plinth
for c, r, h in ((16, 2, 208), (21, 2, 208), (16, 6, 96), (21, 6, 208)):
    x, y = X(c), Y(r)
    pillar(x, y, 0, h, 24)
px, py = X(19), Y(4)
box(px - 64, py - 64, 0, px + 64, py + 64, 16, "step", top="floor_slab")
box(px - 32, py - 32, 16, px + 32, py + 32, 56, "post", top="rune")
# ---- crypt: low pillars with vault ribs, tombs
for c in (20, 24):
    for r in (16, 19):
        pillar(X(c), Y(r) + 0, -64, 80, 20, "pillar", "trim")
for c in (20, 24):
    box(X(c) - 12, Y(21), 56, X(c) + 12, Y(14), 80, "trim")
for c, r in ((22, 15), (22, 20)):
    x, y, _ = cell(c, r)
    box(x - 56, y - 24, -64, x + 56, y + 24, -32, "tomb")
    box(x - 60, y - 28, -32, x + 60, y + 28, -24, "step", top="tread")
box(X(25), Y(18) - 32, -64, X(26), Y(17) + 32, -40, "tomb", top="rune")

# ------------------------------------------------------------- entities --
ent("info_player_start", sx, sy + 90, 0, angle=270)
torch(1, 3, "w"); torch(5, 2, "e", style=2); torch(3, 1, "n", style=2)
light(sx, sy, 150, 260, 0)
torch(8, 3, "n", 64, 240, 1); torch(12, 4, "s", 64, 240, 2)
torch(3, 7, "w", 64, 220, 2)
torch(17, 8, "w", 64, 230, 1); torch(18, 10, "e", 64, 230, 2); torch(16, 12, "s", 64, 230, 1)
# hall: torches, lava glow (style 3), high fill
torch(1, 16, "w", 88, 340, 1); torch(1, 12, "w", 170, 340, 2); torch(14, 10, "e", 88, 300, 1); torch(14, 14, "e", 88, 340, 2)
torch(5, 18, "s", 88, 320, 2); torch(10, 18, "s", 88, 320, 1)
torch(5, 9, "n", 216, 300, 2); torch(11, 9, "n", 216, 300, 1)
for c in (5, 10):
    x, y = X(c) + 32, Y(14)
    light(x, y, 8, 330, 3)
light(X(8), Y(13), 260, 260, 0)
# courtyard: moonlight
for c, r in ((16, 2), (19, 2), (22, 2), (16, 5), (19, 5), (22, 5)):
    x, y, _ = cell(c, r)
    light(x, y, 330, 420, 0)
torch(14, 6, "w", 72, 240, 2); torch(23, 4, "e", 72, 260, 1)
# crypt: arcane pulse on the altar, one dying torch, darkness between
light(X(25) + 24, Y(17) - 32, 8, 360, 5)
torch(18, 14, "n", 0, 240, 4); torch(23, 20, "s", 0, 240, 1)
light(X(16) + 32, Y(17), 70, 200, 0)

K = lambda c, r, z=0, a=0, cls="monster_knight": ent(cls, *cell(c, r, z), angle=a)
O = lambda c, r, z=0, a=0: K(c, r, z, a, "monster_warlock")
K(13, 3, 0, 180); K(17, 3, 0, 180); K(21, 5, 0, 180); O(22, 1, 0, 200)
K(8, 14, 0, 90); K(12, 11, 0, 90); K(2, 17, 0, 90); O(12, 9, 144, 250); O(8, 18, 0, 90); K(13, 17, 0, 90)
K(20, 17, -64, 180); K(23, 18, -64, 180); O(25, 15, -64, 200); K(19, 20, -64, 90); O(24, 20, -64, 180)
for c, r, z in ((1, 5, 0), (13, 9, 144), (18, 12, 0), (14, 18, 0), (18, 16, -64), (23, 1, 0)):
    ent("item_health", *cell(c, r, z))
for c, r, z in ((5, 5, 0), (6, 11, 0), (15, 11, 0), (25, 20, -64), (15, 6, 0)):
    ent("item_shells", *cell(c, r, z))
ent("item_launcher", px, py, 56)
for c, r, z in ((17, 1, 0), (1, 9, 144), (14, 13, 0), (25, 14, -64), (19, 15, -64)):
    ent("item_rockets", *cell(c, r, z))

with open(OUT, "w") as f:
    f.write('// Game: Picotron Quake Lab\n// Format: Valve\n{\n"classname" "worldspawn"\n"_ambient" "56"\n"_angled" "1"\n"mapversion" "220"\n')
    for b in brushes:
        f.write("{\n" + "\n".join(b) + "\n}\n")
    f.write("}\n")
    for cls, x, y, z, kv in ents:
        f.write('{\n"classname" "%s"\n"origin" "%g %g %g"\n' % (cls, x, y, z))
        f.write("".join('"%s" "%s"\n' % (k, v) for k, v in kv.items()) + "}\n")
print(f"{len(brushes)} brushes, {len(ents)} entities -> {os.path.relpath(OUT)}")
