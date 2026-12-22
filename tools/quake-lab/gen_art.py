#!/usr/bin/env python3
"""
gen_art.py - every pixel of the Quake Lab cart -> carts/quake-lab.p64/art.lua

    python3 tools/quake-lab/gen_art.py [--sheet out.png]

The palette is 8 ramps of 8 shades, like Quake's colormap turned inside out:
colour = ramp*8 + shade. Textures and skins do not store colours but, per
texel, a ramp (material) and a 5-bit albedo: byte = ramp<<5 | albedo. The cart
multiplies albedo by light and dithers the result onto the ramp. Ramps 6
(fire) and 7 (arcane) are emissive: light never touches them.
"""
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "carts", "quake-lab.p64", "art.lua")
RAMPS = [
    "000000 16141c 2a2730 423d47 5f5960 7f7878 a39c94 cfc8b8",   # 0 stone
    "0c0606 24130f 3d2117 5a3320 7a4a2a 9c6638 c08a50 e6bc80",   # 1 brown
    "060810 10182a 1c2a42 2d405c 445c78 647e96 8ea6b6 c4d4d8",   # 2 steel
    "040a06 0c1c10 182f18 2a4620 42602a 627e38 8ca04e c2c878",   # 3 moss
    "0e0608 2c1414 4c2420 743c30 9a5a44 c08060 dca884 f6dcb4",   # 4 flesh, bone
    "0a0204 280408 480810 700c14 9c1418 c82a20 e8583c ff9c70",   # 5 blood
    "200400 5c0c00 a02400 d84c08 f88418 ffb838 ffe478 fffce0",   # 6 fire (emissive)
    "0a0418 1c1040 38206e 5c389c 8a58c8 b484e8 dcb8fc fcf0ff",   # 7 arcane (emissive); shade 0 = transparent
]
PAL = [int(c, 16) for r in RAMPS for c in r.split()]
STONE, BROWN, STEEL, MOSS, FLESH, BLOOD, FIRE, ARC = range(8)
rng = np.random.default_rng(7)


def noise(n, cells, seed):
    """tileable value noise, 0..1"""
    g = np.random.default_rng(seed).random((cells, cells))
    t = np.arange(n) * cells / n
    i = t.astype(int); f = t - i; f = f * f * (3 - 2 * f)
    a, b = g[i][:, i], g[i][:, (i + 1) % cells]
    c, d = g[(i + 1) % cells][:, i], g[(i + 1) % cells][:, (i + 1) % cells]
    fx, fy = f[None, :], f[:, None]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def fbm(n, cells, seed, octs=4):
    out, amp, tot = np.zeros((n, n)), 1.0, 0.0
    for o in range(octs):
        if cells << o > n:
            break
        out += amp * noise(n, cells << o, seed + o * 31); tot += amp; amp *= 0.55
    return out / tot


def blocks(n, rects_, seed, base=0.62, var=0.16, bevel=0.16, mortar=0.2):
    """bevelled blocks with per-block tone; rects wrap round the tile"""
    r = np.random.default_rng(seed)
    a = np.full((n, n), mortar)
    ids = np.full((n, n), -1)
    for k, (x, y, w, h) in enumerate(rects_):
        tone = base + (r.random() - 0.5) * 2 * var
        for j in range(h - 1):
            for i in range(w - 1):
                v = tone
                if j == 0 or i == 0: v += bevel
                elif j == h - 2 or i == w - 2: v -= bevel
                if (i in (0, w - 2)) and (j in (0, h - 2)): v -= bevel * 0.8
                a[(y + j) % n, (x + i) % n] = v; ids[(y + j) % n, (x + i) % n] = k
    return a, ids


def cracks(a, seed, count, length, depth=0.25):
    r = np.random.default_rng(seed); n = a.shape[0]
    for _ in range(count):
        x, y, d = r.random() * n, r.random() * n, r.random() * 6.28
        for _ in range(length):
            a[int(y) % n, int(x) % n] -= depth
            a[int(y + 1) % n, int(x) % n] += depth * 0.35
            d += (r.random() - 0.5) * 1.2; x += math.cos(d); y += math.sin(d)
    return a


def pack(lum, ramp):
    lum = np.clip(lum, 0.0, 1.0)
    if np.isscalar(ramp):
        ramp = np.full(lum.shape, ramp)
    return (ramp.astype(int) << 5 | np.round(lum * 31).astype(int)).astype(np.uint8)


def textures():
    n = 64
    T = {}
    # big bricks in running bond
    R = [(x + (8 if (y // 16) % 2 else 0) * 2, y, 32, 16) for y in range(0, 64, 16) for x in (0, 32)]
    a, _ = blocks(n, R, 3, 0.6, 0.13)
    a += (fbm(n, 8, 5) - 0.5) * 0.42; cracks(a, 9, 5, 16)
    soot = fbm(n, 4, 77)
    T["wall_brick"] = pack(a, np.where((soot > 0.62) & (a < 0.6), STONE, BROWN))
    # large irregular ashlar
    R = [(0, 0, 40, 24), (40, 0, 24, 24), (0, 24, 24, 20), (24, 24, 40, 20), (12, 44, 34, 20), (46, 44, 30, 20)]
    a, _ = blocks(n, R, 12, 0.6, 0.14)
    a += (fbm(n, 8, 15) - 0.5) * 0.4; cracks(a, 19, 6, 18)
    m = fbm(n, 4, 91)
    T["wall_stone"] = pack(a, np.where((m > 0.66), MOSS, STONE))
    # riveted plates
    a, _ = blocks(n, [(0, 0, 32, 40), (32, 0, 32, 40), (0, 40, 64, 24)], 22, 0.52, 0.06, 0.2, 0.12)
    a += (fbm(n, 16, 25) - 0.5) * 0.18
    for x, y in [(3, 3), (27, 3), (3, 35), (27, 35), (35, 3), (59, 3), (35, 35), (59, 35), (3, 43), (3, 59), (59, 43), (59, 59), (31, 43), (31, 59)]:
        a[y:y + 2, x:x + 2] = 0.95; a[y + 2, x:x + 3] = 0.15; a[y:y + 3, x + 2] = 0.2
    a[48:56, 10:54:4] = 0.12; a[48:56, 11:55:4] = 0.75
    rust = fbm(n, 4, 28)
    T["wall_metal"] = pack(a, np.where(rust > 0.6, BROWN, STEEL))
    a, _ = blocks(n, [(x, y, 32, 32) for x in (0, 32) for y in (0, 32)], 31, 0.56, 0.1, 0.13)
    a += (fbm(n, 8, 35) - 0.5) * 0.4; cracks(a, 39, 4, 22)
    T["floor_slab"] = pack(a, STONE)
    a = 0.3 + fbm(n, 4, 41) * 0.6 + (np.random.default_rng(4).random((n, n)) - 0.5) * 0.2
    peb = fbm(n, 16, 44, 1)
    a = np.where(peb > 0.7, a + 0.22, a)
    T["floor_earth"] = pack(a, np.where(fbm(n, 4, 47) > 0.57, MOSS, np.where(peb > 0.7, STONE, BROWN)))
    # planks between beams
    a = np.zeros((n, n))
    for k in range(4):
        x0 = k * 16
        g = noise(n, 32, 50 + k)[:, :1].repeat(16, 1) * 0.0 + fbm(n, 4, 55 + k)[::1, (np.arange(16) * 3) % n]
        a[:, x0:x0 + 16] = 0.36 + 0.25 * g + 0.12 * np.sin(np.arange(16) * 1.7 + k)[None, :] * 0.6
        a[:, x0] = 0.08; a[:, x0 + 1] += 0.15
        a[(k * 23) % 64, x0:x0 + 16] = 0.1
    T["ceil_wood"] = pack(a, BROWN)
    a, _ = blocks(n, [(0, y, 64, 16) for y in range(0, 64, 16)], 61, 0.5, 0.04, 0.24, 0.1)
    a += (fbm(n, 16, 62) - 0.5) * 0.25
    for y in range(0, 64, 16):
        for x in range(4, 64, 16):
            a[y + 6:y + 9, x:x + 3] = 0.95; a[y + 9, x:x + 4] = 0.1; a[y + 6:y + 10, x + 3] = 0.15
    T["trim"] = pack(a, np.where(fbm(n, 8, 66) > 0.56, BROWN, STEEL))
    R = [(x + (y // 16 % 3) * 9, y, 21 + (x == 42), 16) for y in range(0, 64, 16) for x in (0, 21, 42)]
    a, _ = blocks(n, R, 71, 0.52, 0.16, 0.14)
    a += (fbm(n, 8, 72) - 0.5) * 0.5; cracks(a, 73, 7, 14)
    T["crypt_wall"] = pack(a, np.where(fbm(n, 4, 74) + (np.arange(n)[:, None] / n) * 0.0 > 0.5, MOSS, STONE))
    a, _ = blocks(n, [(0, 0, 32, 32), (32, 0, 16, 32), (48, 0, 16, 32), (0, 32, 16, 32), (16, 32, 48, 32)], 81, 0.45, 0.12, 0.12)
    a += (fbm(n, 8, 82) - 0.5) * 0.55; cracks(a, 83, 8, 20)
    T["crypt_floor"] = pack(a, np.where(fbm(n, 4, 84) > 0.55, MOSS, STONE))
    # lava: dark crust islands over glow
    c = fbm(n, 4, 91, 4); c = (c - c.min()) / (c.max() - c.min())
    T["lava"] = pack(np.clip(1.05 - np.abs(c - 0.5) * 2.6, 0.18, 1), FIRE)
    c = fbm(128, 4, 101, 5); c = (c - c.min()) / (c.max() - c.min())
    T["sky"] = pack(np.clip(0.16 + c ** 2 * 0.62, 0.15, 1), ARC)
    # rune slab: glowing glyph cut into stone
    a, _ = blocks(n, [(0, 0, 64, 64)], 111, 0.55, 0.0, 0.2)
    a += (fbm(n, 8, 112) - 0.5) * 0.35
    ramp = np.full((n, n), STONE)
    yy, xx = np.mgrid[0:n, 0:n] - 31.5
    rr = np.hypot(xx, yy); th = np.arctan2(yy, xx)
    glyph = (np.abs(rr - 24) < 1.5) | (np.abs(rr - 17) < 0.9) | ((rr < 24) & (np.abs(np.sin(th * 2.5 + 0.785)) < 0.09)) | (np.abs(rr - 7) < 1.2)
    edge = (np.abs(rr - 24) < 2.6) | (np.abs(rr - 7) < 2.2)
    a[edge] = 0.2; ramp[glyph] = FIRE; a[glyph] = 0.62 + 0.2 * fbm(n, 8, 113)[glyph]
    T["rune"] = pack(a, ramp)
    x = np.arange(n)
    a = 0.5 + 0.22 * np.sin(x / 64 * 2 * np.pi * 4)[None, :].repeat(n, 0) + (fbm(n, 8, 121) - 0.5) * 0.35
    a[0:2] = 0.15; a[2] = 0.85; a[32] = 0.2; a[33] = 0.8
    T["pillar"] = pack(cracks(a, 122, 5, 16), STONE)
    a, _ = blocks(n, [(x, y, 32, 8) for x in (0, 32) for y in range(0, 64, 8)], 131, 0.56, 0.06, 0.16, 0.2)
    a += (fbm(n, 16, 132) - 0.5) * 0.3
    T["step"] = pack(a, STONE)
    return T


# ---------------------------------------------------------------- skins ----
def patch(S, x, y, w, h, ramp, base, seed, var=0.3, fn=None):
    f = fbm(128, 16, seed)[:h, :w]
    a = base + (f - 0.5) * 2 * var
    a[0, :] += 0.12; a[-1, :] -= 0.15
    r = np.full((h, w), ramp)
    if fn:
        fn(a, r)
    S[y:y + h, x:x + w] = pack(a, r)


def skins():
    """128x64 atlases; the rectangles are UV_* in gen_models.py"""
    out = {}

    def ribs(a, r):                       # breastplate: ridges, a belt, a glowing sigil
        a[4::7, :] -= 0.25; a[5::7, :] += 0.15; a[-6:-2] = 0.3; r[-6:-2] = BROWN; a[-5:-3, ::6] = 0.95
        h, w = a.shape; c = w // 4
        for k in range(-4, 5):
            r[8 + abs(k), (c + k) % w] = FIRE; a[8 + abs(k), (c + k) % w] = 0.85

    def helm(a, r):                       # visor slit with burning eyes in front (u = 1/4)
        h, w = a.shape; c = w // 4
        a[h // 2 - 2:h // 2 + 2, c - 7:c + 8] = 0.05
        for s in (-4, 3):
            r[h // 2 - 1:h // 2 + 1, c + s:c + s + 2] = FIRE; a[h // 2 - 1:h // 2 + 1, c + s:c + s + 2] = 0.95
        a[h // 2 + 3:, c - 5:c + 6:2] = 0.1
        a[:, c] += 0.1

    def mail(a, r):
        a[::2, ::2] += 0.2; a[1::2, 1::2] -= 0.2

    def blade(a, r):
        w = a.shape[1]
        a[:, :] = 0.75; a[:, ::4] = 0.45; a[:, 1::4] = 1.0
        a[-3:, :] = 0.4; r[-3:, :] = BLOOD

    S = np.zeros((64, 128), np.uint8)
    patch(S, 0, 0, 64, 32, STEEL, 0.6, 201, 0.25, ribs)
    patch(S, 64, 0, 32, 24, STEEL, 0.68, 202, 0.2, helm)
    patch(S, 0, 32, 32, 32, STONE, 0.5, 203, 0.2, mail)       # arms
    patch(S, 32, 32, 32, 32, STEEL, 0.55, 204, 0.3)           # greaves
    patch(S, 64, 32, 32, 32, BROWN, 0.5, 205, 0.25)           # leather
    patch(S, 96, 0, 32, 32, STEEL, 0.7, 206, 0.2, blade)
    patch(S, 96, 32, 32, 32, BLOOD, 0.55, 207, 0.35)          # tabard, plume
    patch(S, 64, 24, 32, 8, STEEL, 0.8, 208, 0.15)
    out["knight"] = S

    def folds(a, r):
        h, w = a.shape
        a += 0.22 * np.sin(np.arange(w) / w * 2 * np.pi * 7)[None, :] * np.linspace(0.3, 1, h)[:, None]
        a[-3:] = 0.75; r[-3:] = BROWN; a[-2] = 0.95

    def hood(a, r):
        h, w = a.shape; c = w // 4
        yy, xx = np.mgrid[0:h, 0:w]
        face = ((xx - c) / 7.0) ** 2 + ((yy - h * 0.58) / 7.5) ** 2 < 1
        a[face] = 0.06; r[face] = STONE
        for s in (-4, 2):
            r[h // 2:h // 2 + 2, c + s:c + s + 3] = ARC; a[h // 2:h // 2 + 2, c + s:c + s + 3] = 0.9

    def bone(a, r):
        a[::5, :] -= 0.25

    def orb(a, r):
        r[:] = ARC; a[:] = 0.55 + (a - a.mean()) * 2

    S = np.zeros((64, 128), np.uint8)
    patch(S, 0, 0, 64, 32, BLOOD, 0.62, 211, 0.2, folds)
    patch(S, 64, 0, 32, 24, BLOOD, 0.66, 212, 0.2, hood)
    patch(S, 0, 32, 32, 32, BLOOD, 0.55, 213, 0.2, folds)     # sleeves
    patch(S, 32, 32, 32, 32, FLESH, 0.8, 214, 0.2, bone)      # hands
    patch(S, 64, 32, 32, 32, BROWN, 0.55, 215, 0.25)          # staff
    patch(S, 96, 0, 32, 32, ARC, 0.6, 216, 0.3, orb)
    patch(S, 96, 32, 32, 32, BROWN, 0.7, 217, 0.2)            # trim
    patch(S, 64, 24, 32, 8, BROWN, 0.8, 218, 0.15)
    out["warlock"] = S

    def grip(a, r):
        a[::3, :] -= 0.2

    def coil(a, r):
        a[::4, :] = 0.25; a[1::4, :] = 0.95

    def cross(a, r):
        r[:] = FLESH; a[:] = 0.8 + (a - a.mean()) * 0.5
        a[12:20, 4:28] = 0.8; r[12:20, 4:28] = BLOOD; a[4:28, 12:20] = 0.8; r[4:28, 12:20] = BLOOD
        a[0] = a[-1] = 0.3; a[:, 0] = a[:, -1] = 0.3

    def shells(a, r):
        r[:] = BROWN; a[:] = 0.4 + (a - a.mean()) * 0.6
        for k in range(4):
            x = 2 + k * 7
            a[8:26, x:x + 5] = np.array([0.5, 0.9, 0.8, 0.6, 0.35]); r[8:26, x:x + 5] = BLOOD; r[20:26, x:x + 5] = BROWN; a[20:26, x:x + 5] += 0.15

    def rockets(a, r):
        a[14:18] = 0.8; r[14:18] = FIRE
        a[0] = a[-1] = 0.25; a[:, 0] = a[:, -1] = 0.25; a[6:12, 6:26:4] = 0.15

    S = np.zeros((64, 128), np.uint8)
    patch(S, 0, 0, 32, 32, STEEL, 0.6, 221, 0.2, coil)        # barrels
    patch(S, 32, 0, 32, 32, STEEL, 0.55, 222, 0.25)           # body
    patch(S, 64, 0, 32, 32, BROWN, 0.6, 223, 0.25, grip)      # wood
    patch(S, 96, 0, 32, 32, FLESH, 0.8, 224, 0.1, cross)
    patch(S, 0, 32, 32, 32, BROWN, 0.5, 225, 0.2, shells)
    patch(S, 32, 32, 32, 32, STEEL, 0.5, 226, 0.2, rockets)
    patch(S, 64, 32, 32, 32, FIRE, 0.7, 227, 0.25)            # exhaust, muzzles
    patch(S, 96, 32, 32, 32, STEEL, 0.12, 228, 0.1)           # bore
    out["gear"] = S
    return out


# --------------------------------------------- billboards (direct colours) --
CLEAR = 56


def fire_px(v, ramp=FIRE):
    s = np.clip(np.floor(v * 8), 0, 7).astype(int)
    return np.where(v <= 0.02, CLEAR, ramp * 8 + np.maximum(s, 1)).astype(np.uint8)


def sprites():
    out = {}
    for k in range(6):                                      # torch flames 16x32
        yy, xx = np.mgrid[0:32, 0:16]
        nz = fbm(32, 4, 300, 3)
        nz = np.roll(nz, -k * 32 // 6, 0)[:, :16]
        t = (31 - yy) / 31.0
        w = 6.2 * np.sqrt(np.clip(1 - t, 0, 1)) * np.clip(t * 7 + 0.45, 0, 1)
        sway = 2.2 * t * math.sin(k / 6 * 2 * math.pi)
        d = np.abs(xx - 7.5 - sway - (nz - 0.5) * 5 * t) / np.maximum(w, 0.4)
        out[f"flame{k}"] = fire_px(np.clip(1.15 - d, 0, 1) * (1.12 - t * 0.55) * (0.72 + nz * 0.5))
    for k in range(8):                                      # explosion 64x64
        yy, xx = np.mgrid[0:64, 0:64] - 31.5
        nz = fbm(64, 4, 330, 4); p = (k + 1) / 8
        R = 30 * p ** 0.45
        d = np.hypot(xx, yy) / R + (nz - 0.5) * (0.5 + p)
        v = np.clip(1.25 - d, 0, 1) * (1.25 - p * 0.95)
        if k > 3:
            v = np.where(nz < (p - 0.45) * 0.95, 0, v)
        out[f"boom{k}"] = fire_px(v)
    yy, xx = np.mgrid[0:32, 0:32] - 15.5
    th, rr = np.arctan2(yy, xx), np.hypot(xx, yy)
    out["muzzle"] = fire_px(np.clip(1.25 - rr / (9 + 6.5 * np.abs(np.cos(th * 2.5))), 0, 1))
    yy, xx = np.mgrid[0:16, 0:16] - 7.5
    v = np.clip(1.3 - np.hypot(xx, yy) / 7, 0, 1)
    out["bolt"] = fire_px(v, ARC)
    out["glow"] = fire_px(v)
    return out


def main():
    T, S, B = textures(), skins(), sprites()
    L = ['--[[pod_format="raw"]]', "-- GENERATED by tools/quake-lab/gen_art.py - do not edit.", "ART={",
         "pal={%s}," % ",".join("0x%06x" % c for c in PAL)]
    for name, D in (("tex", T), ("skin", S), ("spr", B)):
        L.append(name + "={")
        L += ['%s={%d,%d,"%s"},' % (k, v.shape[1], v.shape[0], v.astype(np.uint8).tobytes().hex()) for k, v in D.items()]
        L.append("},")
    L.append("}")
    open(OUT, "w").write("\n".join(L) + "\n")
    print(f"wrote {os.path.relpath(OUT)} ({os.path.getsize(OUT)} bytes)")
    if "--sheet" in sys.argv:
        from PIL import Image
        pal = np.array([[c >> 16, c >> 8 & 255, c & 255] for c in PAL], np.uint8)
        lit = lambda a: (a >> 5) * 8 + np.minimum(7, ((a & 31) / 31 * 6.9 + np.tile(np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16, (32, 32))[:a.shape[0], :a.shape[1]]).astype(int))
        img = np.zeros((64 * 5 + 40, 128 * 8, 3), np.uint8); x = y = 0
        for a, f in [(v, lit) for v in list(T.values()) + list(S.values())] + [(v, lambda q: q) for v in B.values()]:
            if x + a.shape[1] > img.shape[1]:
                x = 0; y += 66
            h = min(a.shape[0], 64)
            img[y:y + h, x:x + a.shape[1]] = pal[f(a)[:h]]; x += a.shape[1] + 2
        Image.fromarray(img).resize((img.shape[1] * 2, img.shape[0] * 2), 0).save(sys.argv[sys.argv.index("--sheet") + 1])


if __name__ == "__main__":
    main()
