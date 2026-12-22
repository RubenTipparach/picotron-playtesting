#!/usr/bin/env python3
"""
gen_level.py - SEED carts/quake-lab.map (Standard .map, TrenchBroom-editable).

One-time seed: re-running it OVERWRITES the .map.

    python3 tools/quake-lab/gen_level.py && python3 tools/quake-lab/compile.py

64u cells drawn as ASCII, one region per letter; brushes that need more than
a floor and a ceiling (pillars, ledge, stairs, vaults, tombs) are added below.
`light` entities take "light" (radius) and "style" (see STYLES in light.lua).
"""
import os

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
    "k": dict(floor=-64, ceil=80, f="crypt_floor", c="crypt_wall", r="step"),
    "1": dict(floor=-16, ceil=128, f="step", c="wall_stone", r="step"),
    "2": dict(floor=-32, ceil=112, f="step", c="wall_stone", r="step"),
    "3": dict(floor=-48, ceil=96, f="step", c="wall_stone", r="step"),
}
GH, GW = len(MAP), len(MAP[0])
assert all(len(r) == GW for r in MAP), [len(r) for r in MAP]


def at(c, r):
    return MAP[r][c] if 0 <= r < GH and 0 <= c < GW else "#"


def X(c): return c * CELL                    # west edge of column c
def Y(r): return (GH - r) * CELL             # NORTH edge of row r (row 0 = north)


brushes, ents = [], []


def face(p0, p1, p2, tex):
    f = lambda p: "( %g %g %g )" % tuple(p)
    s = 8 if tex == "sky" else 2
    return "%s %s %s %s 0 0 0 %d %d" % (f(p0), f(p1), f(p2), tex, s, s)


def prism(base, axis, lo, hi, tex, caps=None, sides=None):
    """extrude a convex 2D polygon (counter-clockwise seen from +axis) along axis"""
    o = {"x": lambda a, b, h: (h, a, b), "y": lambda a, b, h: (b, h, a), "z": lambda a, b, h: (a, b, h)}[axis]
    F = []
    n = len(base)
    a, b, c = base[0], base[1], base[2]
    caps = caps or (tex, tex)
    # map2bsp's plane: normal = (p2-p0) x (p1-p0)
    F.append(face(o(*a, hi), o(*c, hi), o(*b, hi), caps[1]))
    F.append(face(o(*a, lo), o(*b, lo), o(*c, lo), caps[0]))
    for i in range(n):
        p, q = base[i], base[(i + 1) % n]
        F.append(face(o(*p, lo), o(*p, hi), o(*q, lo), sides[i] if sides else tex))
    brushes.append(F)


def box(x0, y0, z0, x1, y1, z1, tex, top=None, bottom=None):
    prism([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], "z", z0, z1, tex, (bottom or tex, top or tex))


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


# floors, ceilings
for ch, R in REGIONS.items():
    for x0, y0, x1, y1 in rects(lambda c, r: at(c, r) == ch):
        box(x0, y0, BOTTOM, x1, y1, R["floor"], R["r"], top=R["f"])
        box(x0, y0, R["ceil"], x1, y1, TOP, "wall_stone", bottom=R["c"])


# walls: solid cells next to open space, textured by the room they face
def wall_tex(c, r):
    near = [at(c + i, r + j) for i, j in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1))]
    for ch, t in (("k", "crypt_wall"), ("H", "wall_brick"), ("s", "wall_metal"), ("y", "wall_stone")):
        if ch in near:
            return t
    return "wall_stone" if any(n != "#" for n in near) else None


for t in ("crypt_wall", "wall_brick", "wall_metal", "wall_stone"):
    for x0, y0, x1, y1 in rects(lambda c, r: at(c, r) == "#" and wall_tex(c, r) == t):
        box(x0, y0, BOTTOM, x1, y1, TOP, t)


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
    box(HX0, y1 - 32, 0, HX0 + 80, y1, 144 - 16 * (k + 1), "step")
for c in (3, 7, 11, 14):          # ledge supports
    box(X(c) - 12, HY1 - 96, 0, X(c) + 12, HY1 - 72, 128, "pillar")
# roof beams
for r in (11, 14, 17):
    box(HX0, Y(r) - 16, 288, HX1, Y(r) + 16, 320, "trim")
# ---- start room: raised rune dais, corner posts
sx, sy, _ = cell(3, 3)
box(sx - 64, sy - 64, 0, sx + 64, sy + 64, 12, "step", top="rune")
for c, r in ((1, 1), (5, 1), (1, 5), (5, 5)):
    x, y, _ = cell(c, r)
    pillar(x, y, 0, 192, 16, "wall_metal")
# ---- corridors: 45-degree vaults
def vault_x(x0, x1, y0, y1, z, s, tex):
    prism([(y0, z - s), (y0 + s, z), (y0, z)], "x", x0, x1, tex)
    prism([(y1, z - s), (y1, z), (y1 - s, z)], "x", x0, x1, tex)
def vault_y(x0, x1, y0, y1, z, s, tex):
    prism([(z - s, x0), (z, x0), (z, x0 + s)], "y", y0, y1, tex)
    prism([(z - s, x1), (z, x1 - s), (z, x1)], "y", y0, y1, tex)
vault_x(X(6), X(14), Y(5), Y(3), 128, 32, "wall_stone")
vault_y(X(3), X(5), Y(9), Y(6), 128, 32, "wall_stone")
vault_y(X(17), X(19), Y(11), Y(7), 128, 32, "wall_stone")
# ---- courtyard: broken colonnade, central plinth
for c, r, h in ((16, 2, 208), (21, 2, 208), (16, 6, 96), (21, 6, 208)):
    x, y = X(c), Y(r)
    pillar(x, y, 0, h, 24)
px, py = X(19), Y(4)
box(px - 64, py - 64, 0, px + 64, py + 64, 16, "step", top="floor_slab")
box(px - 32, py - 32, 16, px + 32, py + 32, 56, "wall_metal", top="rune")
# ---- crypt: low pillars with vault ribs, tombs
for c in (20, 24):
    for r in (16, 19):
        pillar(X(c), Y(r) + 0, -64, 80, 20, "crypt_wall", "trim")
for c in (20, 24):
    box(X(c) - 12, Y(21), 56, X(c) + 12, Y(14), 80, "trim")
for c, r in ((22, 15), (22, 20)):
    x, y, _ = cell(c, r)
    box(x - 56, y - 24, -64, x + 56, y + 24, -32, "crypt_wall", top="step")
    box(x - 60, y - 28, -32, x + 60, y + 28, -24, "step")
box(X(25), Y(18) - 32, -64, X(26), Y(17) + 32, -40, "step", top="rune")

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
    f.write('// Game: Picotron Quake Lab\n// Format: Standard\n{\n"classname" "worldspawn"\n"_ambient" "72"\n"_angled" "1"\n')
    for b in brushes:
        f.write("{\n" + "\n".join(b) + "\n}\n")
    f.write("}\n")
    for cls, x, y, z, kv in ents:
        f.write('{\n"classname" "%s"\n"origin" "%g %g %g"\n' % (cls, x, y, z))
        f.write("".join('"%s" "%s"\n' % (k, v) for k, v in kv.items()) + "}\n")
print(f"{len(brushes)} brushes, {len(ents)} entities -> {os.path.relpath(OUT)}")
