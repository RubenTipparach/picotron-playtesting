"""
textures.py - Quake Lab's wall, floor and trim textures, drawn from height maps

Each texture is a height field (blocks, planks, plates, carvings) plus a tone
and a material (palette ramp) per texel; relief() turns the height into light
from the upper left and dirt in the crevices. The world is 2 units a texel:

  wall_*   128x128 = 256 units: the bottom row stands on the floor, with a
           base course at the bottom and a cornice at the top
  floors   128x128
  trim     64x64, strips by the height of the face they go on (see STRIPS)
  the rest 64x64, made to be fitted to one face (gen_level.py does it)
"""
import math

import numpy as np

STONE, BROWN, STEEL, MOSS, FLESH, BLOOD, FIRE, ARC = range(8)
STRIPS = {8: (24, 28), 16: (0, 8), 32: (8, 24)}      # trim: face height in units -> rows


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


def pack(lum, ramp):
    lum = np.clip(lum, 0.0, 1.0)
    if np.isscalar(ramp):
        ramp = np.full(lum.shape, ramp)
    return (ramp.astype(int) << 5 | np.round(lum * 31).astype(int)).astype(np.uint8)


def blur(a, r):
    for ax in (0, 1):
        a = sum(np.roll(a, k, ax) for k in range(-r, r + 1)) / (2 * r + 1)
    return a


def relief(h, tone, k=0.16, ao=0.12):
    """height (texels) + tone -> albedo: lit from the upper left, dirt in the gaps"""
    hx, hy = h - np.roll(h, 1, 1), h - np.roll(h, 1, 0)
    lit = np.clip(0.45 * hx + 0.9 * hy, -1.6, 1.3)
    return tone + k * lit + ao * np.clip(h - blur(h, 2), -1.5, 0.6)


def lay(n, rects, seed, round_=2.0, gap=0.6, rough=1.2, var=0.1, tone=0.54, tilt=0.35):
    """stones: -> height (0 in the joints), tone, id. rects wrap round the tile"""
    r = np.random.default_rng(seed)
    H, Tn, I = np.zeros((n, n)), np.full((n, n), tone * 0.56), np.full((n, n), -1)
    wob = (fbm(n, 16, seed + 5, 3) - 0.5) * 2 * rough
    for k, (x, y, w, h) in enumerate(rects):
        yy, xx = np.mgrid[0:h, 0:w]
        Y, X = (yy + y) % n, (xx + x) % n
        d = np.minimum(np.minimum(xx, w - 1 - xx), np.minimum(yy, h - 1 - yy)) + 0.5
        corner = np.minimum(xx, w - 1 - xx) + np.minimum(yy, h - 1 - yy)
        d = np.minimum(d, corner * 0.6 + 0.2) + np.where(d < 3, wob[Y, X], 0) * 0.6
        up = np.clip((d - gap) / round_, 0, 1)
        top = 2.0 + r.random() * 0.7 + (r.random() - 0.5) * tilt * (xx / w - 0.5) + (r.random() - 0.5) * tilt * (yy / h - 0.5)
        H[Y, X] = up * top
        t = tone + (r.random() - 0.5) * 2 * var
        Tn[Y, X] = np.where(up > 0.05, t, tone * 0.56)
        I[Y, X] = np.where(up > 0.05, k, -1)
    return H, Tn, I


def crack(h, tone, seed, count, length, depth=0.9):
    r = np.random.default_rng(seed); n = h.shape[0]
    for _ in range(count):
        x, y, d = r.random() * n, r.random() * n, r.random() * 6.28
        for _ in range(int(length * (0.5 + r.random()))):
            i, j = int(y) % n, int(x) % n
            if h[i, j] > 0.8:
                h[i, j] -= depth; tone[i, j] *= 0.62
            d += (r.random() - 0.5) * 1.1; x += math.cos(d); y += math.sin(d)


def courses(n, y0, heights, seed, wmin, wmax, step=2):
    """rows of random-width stones, joints kept off the row below's"""
    r = np.random.default_rng(seed); out, y, last = [], y0, []
    for h in heights:
        best = None
        for _ in range(60):
            cuts, x = [], int(r.integers(0, wmin // step + 1)) * step
            s = x
            while n + s - x > wmax:
                x += int(r.integers(wmin // step, wmax // step + 1)) * step
                if n + s - x < wmin:
                    break
                cuts.append(x)
            xs = [s] + cuts
            ws = [b - a for a, b in zip(xs, xs[1:] + [s + n])]
            if min(ws) < wmin * 0.7 or max(ws) > wmax * 1.25:
                continue
            gap = min((abs((a % n) - (b % n)) for a in xs for b in last), default=99)
            if best is None or gap > best[0]:
                best = (gap, xs, ws)
        _, xs, ws = best
        out += [(x % n, y, w, h) for x, w in zip(xs, ws)]
        last = xs; y += h
    return out


def rivet(h, x, y, r=1.6, up=1.6):
    n = h.shape[0]
    for j in range(-2, 4):
        for i in range(-2, 4):
            d = math.hypot(i - 0.5, j - 0.5)
            if d < r:
                h[(y + j) % n, (x + i) % n] += up * math.sqrt(1 - (d / r) ** 2)


def plate(H, x, y, w, h, up=1.0, edge=1):
    H[y:y + h, x:x + w] += up
    for k in range(edge):
        H[y + k, x:x + w] -= up * (1 - (k + 1) / (edge + 1)); H[y + h - 1 - k, x:x + w] -= up * (1 - (k + 1) / (edge + 1))
        H[y:y + h, x + k] -= up * (1 - (k + 1) / (edge + 1)); H[y:y + h, x + w - 1 - k] -= up * (1 - (k + 1) / (edge + 1))


SKULL = """
..######..
.########.
##########
##########
#oo####oo#
#ooo##ooo#
##oo##oo##
####oo####
.###oo###.
..######..
..#.##.#..
..#.##.#..
""".strip().split("\n")


def textures():
    T, n = {}, 128
    row = np.arange(n)[:, None] * np.ones((1, n))

    # --- hall: narrow bricks on a stone plinth, a dentil cornice on top
    R = [((x + (y // 8 % 2) * 8) % n, y, 16, 8) for y in range(16, 104, 8) for x in range(0, n, 16)]
    H, t, I = lay(n, R, 3, 1.2, 0.5, 0.9, 0.13, 0.5)
    crack(H, t, 9, 9, 16)
    t += (fbm(n, 8, 5) - 0.5) * 0.24
    odd = np.random.default_rng(8).random(len(R))
    burnt = (I >= 0) & (np.where(I >= 0, odd[I], 0) > 0.9)
    t = np.where(burnt, t * 0.72, t)
    out = (I >= 0) & (np.where(I >= 0, odd[I], 1) < 0.035)          # a brick has fallen out
    H = np.where(out, -1.2, H); t = np.where(out, 0.2, t)
    P = courses(n, 104, (24,), 4, 28, 40) + [(x, 0, 32, 7) for x in range(0, n, 32)] + [(x + 2, 7, 6, 7) for x in range(0, n, 10) if x + 8 < n]
    H2, t2, _ = lay(n, P, 14, 1.8, 0.5, 0.9, 0.07, 0.55)
    H2[104:107] += np.array([0.9, 0.9, 0.3])[:, None]
    stone = (row >= 104) | (row < 15)
    H, t = np.where(stone, H2, H), np.where(stone, t2 + (fbm(n, 16, 6) - 0.5) * 0.22, t)
    damp = np.clip((row - 78) / 50, 0, 1) * 0.12 + np.clip((26 - row) / 26, 0, 1) * 0.1        # soot and damp
    ramp = np.where(stone, STONE, BROWN)
    ramp = np.where((I < 0) & ~stone, STONE, ramp)
    ramp = np.where(stone & (row > 104) & (fbm(n, 8, 77) > 0.66), MOSS, ramp)
    T["wall_brick"] = pack(relief(H, t - damp), ramp)

    # --- corridors, courtyard: random ashlar, mossy towards the ground
    R = courses(n, 0, (20, 16, 22, 18, 14, 16, 22), 12, 18, 40)
    H, t, I = lay(n, R, 13, 2.2, 0.6, 1.5, 0.1, 0.52)
    crack(H, t, 19, 12, 22)
    H += (fbm(n, 32, 15, 2) - 0.5) * 0.9 * (H > 0.5)
    t += (fbm(n, 8, 16) - 0.5) * 0.26
    m = fbm(n, 8, 91) + np.clip((row - 60) / 68, 0, 1) * 0.13 + (H < 0.8) * 0.08
    T["wall_stone"] = pack(relief(H, t), np.where(m > 0.68, MOSS, STONE))

    # --- start room: armoured panels, vents, a conduit, status lamps
    H = np.zeros((n, n)); t = np.full((n, n), 0.44)
    for x in (0, 64):
        plate(H, x + 1, 58, 62, 52, 1.4, 2)                              # main panel, its recess
        plate(H, x + 9, 66, 46, 36, -1.1, 2)
        t[68:100, x + 11:x + 53] -= 0.06
        for cx, cy in ((4, 61), (57, 61), (4, 104), (57, 104), (30, 61), (30, 104)):
            rivet(H, x + cx, cy)
        plate(H, x + 1, 1, 62, 42, 1.4, 2)
        for cx in (4, 57):
            for cy in (4, 37): rivet(H, x + cx, cy)
    for k in range(9):                                                   # louvres in the left recess
        H[70 + k * 3, 13:51] += 1.3; H[71 + k * 3, 13:51] -= 0.6; t[71 + k * 3, 13:51] -= 0.16
    plate(H, 77, 70, 38, 13, 0.9, 1); plate(H, 77, 86, 38, 13, 0.9, 1)
    for k, r_ in enumerate((0.5, 1.4, 2.0, 2.2, 2.0, 1.4, 0.4)):         # conduit
        H[46 + k] = r_ * 1.2
    t[45:54] += 0.03
    for x in range(0, n, 32): plate(H, x, 44, 5, 11, 1.4, 1)
    plate(H, 0, 112, n, 16, 1.8, 2)                                      # kick plate
    for x in range(8, n, 16): rivet(H, x, 119)
    t += (fbm(n, 16, 25) - 0.5) * 0.16 + (fbm(n, 4, 26) - 0.5) * 0.12
    streak = fbm(n, 32, 27, 2)[:1].repeat(n, 0) * fbm(n, 4, 29)          # rust runs down from the seams
    rust = (streak > 0.34) & ((row % 58 > 6) | (streak > 0.4))
    a = relief(H, t, 0.15, 0.14)
    ramp = np.where(rust & (fbm(n, 16, 30) > 0.44), BROWN, STEEL)
    haz = ((np.arange(n)[None, :] + row) % 16 < 8) & (row >= 107) & (row < 111)
    a = np.where((row >= 107) & (row < 111), np.where(haz, 0.78, 0.12), a); ramp = np.where((row >= 107) & (row < 111), BROWN, ramp)
    for x, y, f in ((84, 75, 0.95), (92, 75, 0.45), (100, 75, 0.45), (84, 91, 0.45), (92, 91, 0.95), (100, 91, 0.6)):
        a[y:y + 3, x:x + 4] = f; ramp[y:y + 3, x:x + 4] = FIRE; a[y + 3, x:x + 4] = 0.1
    T["wall_metal"] = pack(a, ramp)

    # --- crypt: burial niches between buttresses, 72 rows from floor to vault
    R = courses(n, 0, (18, 18, 20, 14, 14, 14, 14, 16), 71, 14, 30)
    H, t, I = lay(n, R, 72, 2.0, 0.6, 1.5, 0.11, 0.46)
    crack(H, t, 73, 12, 16)
    t += (fbm(n, 8, 74) - 0.5) * 0.3
    ramp = np.where(fbm(n, 8, 75) + (H < 0.8) * 0.06 > 0.56, MOSS, STONE)
    for c, sk in ((32, True), (96, False)):
        yy, xx = np.mgrid[0:n, 0:n]; dx = np.abs(xx - c + 0.5)
        arch = lambda w, top: (yy < 106) & (((yy >= top + w) & (dx < w)) | (np.hypot(dx, yy - (top + w)) < w))
        frame, hole = arch(17, 70), arch(13, 74)
        H = np.where(frame, 3.0 - 0.08 * np.hypot(dx, yy - 88) % 1, H); t = np.where(frame, 0.56, t); ramp = np.where(frame, STONE, ramp)
        joints = frame & ~hole & ((np.abs(np.sin(np.arctan2(yy - 88, dx) * 5)) < 0.16) & (yy < 90) | (yy >= 90) & (yy % 9 == 0))
        H = np.where(joints, 1.6, H)
        H = np.where(hole, -1.5, H); t = np.where(hole, 0.12 + 0.1 * np.clip((yy - 80) / 26, 0, 1), t)
        sill = (yy >= 104) & (yy < 109) & (dx < 20)
        H = np.where(sill, 3.6, H); t = np.where(sill, 0.6, t); ramp = np.where(sill, STONE, ramp)
        if sk:
            for j, l in enumerate(SKULL):
                for i, ch in enumerate(l):
                    if ch != ".":
                        y, x = 92 + j, c - 5 + i
                        t[y, x] = 0.7 - 0.03 * abs(i - 3) if ch == "#" else 0.06; ramp[y, x] = FLESH; H[y, x] = 1.0
        else:
            for k in range(3):                                           # stacked bones
                for x in range(c - 10 + k, c + 10 - k):
                    y = 101 - k * 4
                    t[y:y + 3, x] = (0.66, 0.5, 0.3); ramp[y:y + 3, x] = FLESH; H[y:y + 3, x] = 0.5
                t[101 - k * 4:104 - k * 4, [c - 10 + k, c + 9 - k]] = 0.75
    T["crypt_wall"] = pack(relief(H, t), ramp)
    R = courses(n, 0, (16,) * 8, 171, 12, 26)
    H, t, _ = lay(n, R, 172, 2.4, 0.6, 1.6, 0.1, 0.44)
    t += (fbm(n, 8, 174) - 0.5) * 0.3
    T["crypt_ceil"] = pack(relief(H, t), np.where(fbm(n, 4, 175) + (H < 0.8) * 0.06 > 0.6, MOSS, STONE))

    # --- floors
    R = [(0, 0, 64, 32), (64, 0, 32, 32), (96, 0, 32, 32), (0, 32, 32, 32), (32, 32, 32, 32), (64, 32, 64, 32),
         (0, 64, 32, 32), (32, 64, 64, 32), (96, 64, 32, 64), (0, 96, 64, 32), (64, 96, 32, 32)]
    H, t, I = lay(n, R, 31, 1.3, 0.5, 0.9, 0.07, 0.52, 0.8)
    crack(H, t, 39, 11, 26, 0.7)
    t += (fbm(n, 8, 35) - 0.5) * 0.3 + (np.random.default_rng(3).random((n, n)) - 0.5) * 0.06
    T["floor_slab"] = pack(relief(H, t, 0.13), STONE)
    R = courses(n, 0, (22, 18, 24, 20, 22, 22), 81, 16, 34)
    H, t, I = lay(n, R, 82, 1.9, 0.8, 2.2, 0.1, 0.42, 1.0)
    crack(H, t, 83, 14, 22, 0.8)
    t += (fbm(n, 8, 84) - 0.5) * 0.3
    m = fbm(n, 8, 85) + (H < 0.7) * 0.16
    T["crypt_floor"] = pack(relief(H, t), np.where(m > 0.62, MOSS, STONE))
    grass, dirt = fbm(n, 8, 47), fbm(n, 8, 41)
    speck = np.random.default_rng(4).random((n, n))
    H = dirt * 5 + (speck - 0.5) * 0.7; t = 0.36 + (dirt - 0.5) * 0.35; ramp = np.full((n, n), BROWN)
    g = grass > 0.5
    blades = np.roll(speck, 1, 0) * 0.5 + speck * 0.5
    H = np.where(g, H + 1.2 + blades * 1.6, H); t = np.where(g, 0.36 + (grass - 0.5) * 0.7 + (blades - 0.5) * 0.3, t); ramp[g] = MOSS
    r = np.random.default_rng(44)
    for _ in range(34):                                                  # cobbles showing through
        cx, cy, w, h = r.random() * n, r.random() * n, 2.5 + r.random() * 4, 2 + r.random() * 3
        yy, xx = np.mgrid[0:n, 0:n]
        d = np.hypot(((xx - cx + 64) % n - 64) / w, ((yy - cy + 64) % n - 64) / h)
        if grass[int(cy) % n, int(cx) % n] < 0.54:
            s = d < 1
            H[s] = 4 + 2.4 * np.sqrt(1 - d[s] ** 2); t[s] = 0.5 + r.random() * 0.14; ramp[s] = STONE
    T["floor_earth"] = pack(relief(H, t, 0.11, 0.08), ramp)

    # --- ceiling: planks, and a joist every 128 units
    H, t = np.zeros((n, n)), np.zeros((n, n)); r = np.random.default_rng(55)
    for k in range(8):
        x0 = k * 16; g = fbm(n, 8, 56 + k)
        grain = g[:, (np.arange(16) * 5) % n] * 0.5 + noise(n, 64, 90 + k)[(np.arange(n) // 6) % n][:, :16] * 0.5
        H[:, x0:x0 + 16] = 1.4 + r.random() * 0.8 + grain * 1.1; t[:, x0:x0 + 16] = 0.36 + (r.random() - 0.5) * 0.16 + (grain - 0.5) * 0.26
        H[:, x0] = 0; t[:, x0] = 0.1
        j = int(r.integers(0, n)); H[j, x0:x0 + 16] = 0; t[j, x0:x0 + 16] = 0.1
        for d in (3, -4): t[(j + d) % n, [x0 + 4, x0 + 11]] = 0.08
    for y in (0, 64):
        s = slice(y, y + 12); g = fbm(n, 16, 58 + y)[:12]
        H[s] = 4.5 + g; t[s] = 0.46 + (g - 0.5) * 0.3; H[y] -= 1.2; H[y + 11] -= 1.2; t[y + 12:y + 15] *= 0.6
    T["ceil_wood"] = pack(relief(H, t, 0.13), BROWN)

    # ------------------------------------------------ 64x64, fitted pieces ---
    n = 64
    row = np.arange(n)[:, None] * np.ones((1, n)); col = row.T
    H = np.zeros((n, n)); t = np.full((n, n), 0.46)
    plate(H, 0, 0, 64, 8, 2, 1)
    for x in range(4, 64, 12): rivet(H, x, 3, 1.5, 1.4)
    H[8:24] += 1.0; H[8:11] += 1.4; H[21:24] += 1.4; H[8] -= 1; H[23] -= 1                 # girder with cross bracing
    for x in range(64):
        for y in range(11, 21):
            u = x % 20; v = (y - 11) * 2
            if abs(u - v) < 1.6 or abs(20 - u - v) < 1.6: H[y, x] += 1.3
    for x in range(10, 64, 20): rivet(H, x % 64, 15, 1.9, 1.6)
    H[24:28] += 1.2; H[24] += 0.5; H[27] -= 0.7
    H[32:64] += 0.8                                                                          # tread plate
    for y in range(32, 64):
        for x in range(64):
            if (x + y) % 8 < 2 and (x // 8 + y // 8) % 2 or (x - y) % 8 < 2 and not (x // 8 + y // 8) % 2:
                H[y, x] += 0.9 if 1 < x % 8 < 7 and 1 < y % 8 < 7 else 0
    t += (fbm(n, 16, 62) - 0.5) * 0.2; t[32:] -= 0.04
    T["trim"] = pack(relief(H, t, 0.17), np.where(fbm(n, 8, 66) > 0.6, BROWN, STEEL))

    x = np.arange(n)                                                     # two 32-texel fluted faces
    fl = np.sqrt(np.clip(1 - (((x % 32) - 4) % 8 / 4 - 1) ** 2, 0, 1)) * -1.6
    fl = np.where((x % 32 < 4) | (x % 32 >= 28), 0.4, fl)
    H = np.repeat(fl[None], n, 0) + 2; H[:, ::32] -= 1; H[:, 31::32] -= 1
    t = np.full((n, n), 0.54) + (fbm(n, 8, 121) - 0.5) * 0.26
    H[62:] -= 2; H[60:62] = 2.4; H[0:3] = 2.4; t[62:] = 0.2
    crack(H, t, 122, 5, 14)
    T["pillar"] = pack(relief(H, t), np.where(fbm(n, 8, 123) > 0.7, MOSS, STONE))

    H = np.zeros((n, n)); t = np.full((n, n), 0.46)                      # start room corner posts, 16 texels a face
    for x in range(0, 64, 16):
        plate(H, x, 0, 16, 64, 1.6, 1)
        for y in (0, 32): plate(H, x + 4, y + 5, 8, 22, -1.4, 1)
        for y in (1, 28, 33, 60): rivet(H, x + 7, y, 1.5, 1.4)
    t += (fbm(n, 16, 152) - 0.5) * 0.2
    T["post"] = pack(relief(H, t), np.where(fbm(n, 8, 153) > 0.62, BROWN, STEEL))

    H = np.full((n, n), 1.0); t = np.full((n, n), 0.52) + (fbm(n, 16, 132) - 0.5) * 0.28     # riser: nosing on top
    H[0:2] = 2.6; H[2] = 2.2; t[0:2] += 0.1; t[3:5] -= 0.16
    for x in (0, 32): H[3:, x] -= 1
    crack(H, t, 133, 4, 10)
    T["step"] = pack(relief(H, t), STONE)
    H = np.full((n, n), 2.0) + (fbm(n, 16, 141) - 0.5) * 1.2; t = np.full((n, n), 0.54) + (fbm(n, 8, 142) - 0.5) * 0.26
    H[0] = 0.8; H[:, 0] = 0.8; t[2:4] += 0.05
    crack(H, t, 143, 4, 18, 0.7)
    T["tread"] = pack(relief(H, t, 0.13), STONE)

    H = np.full((n, n), 1.0); t = np.full((n, n), 0.5) + (fbm(n, 16, 162) - 0.5) * 0.24      # tomb side, 64x16
    for y in range(0, 64, 16):
        H[y:y + 2] = 2.6; H[y + 14:y + 16] = 2.4
        for x in range(0, 64, 16):
            H[y + 2:y + 14, x:x + 2] = 2.2; H[y + 2:y + 14, x + 14:x + 16] = 2.2
            H[y + 4:y + 12, x + 7:x + 9] = 2.2; H[y + 6:y + 8, x + 5:x + 11] = 2.2            # a cross in each panel
    T["tomb"] = pack(relief(H, t), np.where(fbm(n, 8, 163) > 0.6, MOSS, STONE))

    c = fbm(n, 4, 91, 4); c = (c - c.min()) / (c.max() - c.min())        # lava: crust islands over glow
    T["lava"] = pack(np.clip(1.05 - np.abs(c - 0.5) * 2.6, 0.18, 1), FIRE)
    c = fbm(128, 4, 101, 5); c = (c - c.min()) / (c.max() - c.min())
    T["sky"] = pack(np.clip(0.16 + c ** 2 * 0.62, 0.15, 1), ARC)

    # rune slab: a glowing glyph cut into a framed stone
    yy, xx = np.mgrid[0:n, 0:n] - 31.5
    rr = np.hypot(xx, yy); th = np.arctan2(yy, xx)
    H = np.full((n, n), 2.0) + (fbm(n, 16, 112) - 0.5); t = np.full((n, n), 0.52) + (fbm(n, 8, 113) - 0.5) * 0.26
    e = np.maximum(abs(xx), abs(yy)); H[e > 30.6] = 0; H[(e > 27) & (e < 28.2)] = 0.8
    ring = (np.abs(rr - 24) < 1.3) | (np.abs(rr - 17) < 0.8)
    star = (rr < 24) & (np.minimum.reduce([np.abs(xx * math.cos(k * 0.6283 * 2) + yy * math.sin(k * 0.6283 * 2) + 7.4) for k in range(5)]) < 0.75)
    ticks = (rr > 18.5) & (rr < 22) & (np.abs(np.sin(th * 10)) < 0.3)
    glyph = ring | star | ticks
    H[blur(glyph.astype(float), 1) > 0.05] = 0.4
    a = relief(H, t); ramp = np.full((n, n), STONE)
    ramp[glyph] = FIRE; a[glyph] = 0.62 + 0.25 * fbm(n, 8, 114)[glyph]
    T["rune"] = pack(a, ramp)
    return T
