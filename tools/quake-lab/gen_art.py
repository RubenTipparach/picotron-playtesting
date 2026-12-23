#!/usr/bin/env python3
"""
gen_art.py - every pixel of the Quake Lab cart -> carts/quake-lab.p64/art.lua
(the world textures are drawn in textures.py)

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

from textures import (ARC, BLOOD, BROWN, FIRE, FLESH, MOSS, STEEL, STONE, fbm, noise, pack, textures)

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
rng = np.random.default_rng(7)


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
        img = np.zeros((900, 128 * 8, 3), np.uint8); x = y = 0; tall = 0
        for a, f in [(v, lit) for v in list(T.values()) + list(S.values())] + [(v, lambda q: q) for v in B.values()]:
            if x + a.shape[1] > img.shape[1]:
                x = 0; y += tall + 2; tall = 0
            h = a.shape[0]; tall = max(tall, h)
            img[y:y + h, x:x + a.shape[1]] = pal[f(a)]; x += a.shape[1] + 2
        img = img[:y + tall]
        Image.fromarray(img).resize((img.shape[1] * 2, img.shape[0] * 2), 0).save(sys.argv[sys.argv.index("--sheet") + 1])


if __name__ == "__main__":
    main()
