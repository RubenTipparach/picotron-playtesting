#!/usr/bin/env python3
"""
gen_models.py - skinned, animated meshes -> carts/quake-lab.p64/models.lua

    python3 tools/quake-lab/gen_models.py [--preview out.png]

Meshes are lofts (rings of vertices along a path) and boxes, all quads, every
vertex weighted to at most two bones. Animation is forward kinematics posed in
code; each frame is stored as one skin matrix per bone (animated * inverse
bind), so the cart never walks a skeleton: it blends two frames' matrices with
two userdata ops and skins the whole mesh with one matmul.

Model space: +x forward, +y left, +z up, feet at z 0. Quads wind counter-
clockwise seen from outside.
"""
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "carts", "quake-lab.p64", "models.lua")


LOD = False                             # building the far version: fewer sides per loft


class Mesh:
    def __init__(self):
        self.v, self.uv, self.w, self.q = [], [], [], []   # pos, uv, (b0, b1, w0), quads

    def vert(self, p, uv, w):
        self.v.append(np.array(p, float)); self.uv.append(uv); self.w.append(w)
        return len(self.v) - 1

    def loft(self, rings, sides, rect, caps=(True, True), axis=None, a0=0.0):
        """rings: (centre, r1, r2, weights); the cross-section spans the two axes
        perpendicular to `axis` (default: along the path). rect: u0,v0,w,h in texels"""
        u0, v0, uw, vh = rect
        if LOD:
            sides = {8: 5, 6: 4, 5: 3, 4: 3}[sides]
        L = [0.0]
        for i in range(1, len(rings)):
            L.append(L[-1] + np.linalg.norm(np.subtract(rings[i][0], rings[i - 1][0])) + 1e-3)
        base = []
        for i, (c, r1, r2, w) in enumerate(rings):
            c = np.array(c, float)
            d = np.array(axis, float) if axis is not None else np.subtract(rings[min(i + 1, len(rings) - 1)][0], rings[max(i - 1, 0)][0])
            d = d / np.linalg.norm(d)
            ref = np.array([1.0, 0, 0]) if abs(d[0]) < 0.8 else np.array([0, 0, 1.0])
            e1 = ref - d * np.dot(ref, d); e1 /= np.linalg.norm(e1)
            e2 = np.cross(d, e1)
            row = []
            for k in range(sides + 1):
                a = a0 + 2 * math.pi * k / sides          # u = 1/4 faces forward (e1 = +x)
                th = a - math.pi / 2
                p = c + e1 * math.cos(th) * r1 + e2 * math.sin(th) * r2
                row.append(self.vert(p, (u0 + 0.5 + (uw - 1) * k / sides, v0 + 0.5 + (vh - 1) * L[i] / L[-1]), w))
            base.append((row, c, e1, e2, w))
        for i in range(len(rings) - 1):
            a, b = base[i][0], base[i + 1][0]
            for k in range(sides):
                self.q.append((a[k], a[k + 1], b[k + 1], b[k]))
        for end, on in ((0, caps[0]), (len(rings) - 1, caps[1])):
            if not on:
                continue
            row = base[end][0]
            loop = row[:sides] if end else row[:sides][::-1]
            for k in range(1, sides - 1, 2):              # n-gon -> quads
                self.q.append((loop[0], loop[k], loop[k + 1], loop[min(k + 2, sides - 1)]))

    def box(self, lo, hi, w, rect, faces="xXyYzZ", rects=None):
        x0, y0, z0 = lo; x1, y1, z1 = hi
        F = {"X": [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], "x": [(x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)],
             "Y": [(x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)], "y": [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
             "Z": [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], "z": [(x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (x0, y0, z0)]}
        for f in faces:
            u, v, uw, vh = (rects or {}).get(f, rect)
            uvs = [(u + .5, v + vh - .5), (u + uw - .5, v + vh - .5), (u + uw - .5, v + .5), (u + .5, v + .5)]
            self.q.append(tuple(self.vert(p, t, w) for p, t in zip(F[f], uvs)))

    def normals(self):
        """smooth normals, shared between vertices at the same place in one part"""
        N = {}
        V = np.array(self.v)
        key = [(tuple(np.round(p, 2)), self.w[i][0]) for i, p in enumerate(self.v)]
        for a, b, c, d in self.q:
            n = np.cross(V[c] - V[a], V[d] - V[b])
            for i in {a, b, c, d}:
                N[key[i]] = N.get(key[i], np.zeros(3)) + n
        out = np.array([N.get(k, np.array([0, 0, 1.0])) for k in key])
        ln = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.maximum(ln, 1e-9)


def rot(rx=0, ry=0, rz=0):
    """degrees; ry > 0 tips +z towards +x (leans forward)"""
    ax, ay, az = (math.radians(v) for v in (rx, ry, rz))
    X = np.array([[1, 0, 0], [0, math.cos(ax), -math.sin(ax)], [0, math.sin(ax), math.cos(ax)]])
    Y = np.array([[math.cos(ay), 0, math.sin(ay)], [0, 1, 0], [-math.sin(ay), 0, math.cos(ay)]])
    Z = np.array([[math.cos(az), -math.sin(az), 0], [math.sin(az), math.cos(az), 0], [0, 0, 1]])
    return Z @ Y @ X


# ------------------------------------------------------------- humanoid ----
PEL, SPI, CHE, HEAD, UL, FL, HL, UR, FR, HR, TL, SL, FOL, TR, SR, FOR = range(16)
PARENT = [-1, PEL, SPI, CHE, CHE, UL, FL, CHE, UR, FR, PEL, TL, SL, PEL, TR, SR]


def joints(s=1.0, hunch=0.0):
    J = np.array([(0, 0, 31), (0, 0, 35), (0, 0, 42), (1 + hunch, 0, 52),
                  (0, 9.5, 49), (-1, 12, 39.5), (1, 13, 30.5), (0, -9.5, 49), (-1, -12, 39.5), (1, -13, 30.5),
                  (0, 4.2, 30), (1, 4.8, 17), (-1, 5, 3.5), (0, -4.2, 30), (1, -4.8, 17), (-1, -5, 3.5)], float)
    return J * s


def pose_matrices(J, P, root=(0, 0, 0)):
    """P: bone -> (rx, ry, rz); -> 16 x 4 x 3 skin matrices for row vectors"""
    G = [None] * 16; O = [None] * 16
    out = np.zeros((16, 4, 3))
    for b in range(16):
        R = rot(*P.get(b, (0, 0, 0)))
        if PARENT[b] < 0:
            G[b], O[b] = R, J[b] + np.array(root)
        else:
            p = PARENT[b]
            G[b], O[b] = G[p] @ R, O[p] + G[p] @ (J[b] - J[p])
        out[b, :3] = G[b].T
        out[b, 3] = O[b] - G[b] @ J[b]
    return out


def ground(J, P, root, k=1.0):
    """drop/raise the root so the lower foot stands on the floor"""
    M = pose_matrices(J, P, root)
    z = min((np.append(J[f] + np.array([0, 0, -3.5]), 1) @ M[f])[2] for f in (FOL, FOR))
    return (root[0], root[1], root[2] - z * k)


def S(t): return math.sin(2 * math.pi * t)
def C(t): return math.cos(2 * math.pi * t)
def mix(a, b, t): return a + (b - a) * t


def keyed(keys, t):
    """keys: [(time, {bone: angles}, root)] -> interpolated (smoothstep)"""
    for (t0, a, ra), (t1, b, rb) in zip(keys, keys[1:]):
        if t <= t1:
            f = (t - t0) / (t1 - t0); f = f * f * (3 - 2 * f)
            P = {k: tuple(mix(x, y, f) for x, y in zip(a.get(k, (0, 0, 0)), b.get(k, (0, 0, 0)))) for k in set(a) | set(b)}
            return P, tuple(mix(x, y, f) for x, y in zip(ra, rb))
    return keys[-1][1], keys[-1][2]


def anims(J, kind):
    A = {}
    knight = kind == "knight"
    # guard: sword arm half raised / staff planted
    G = {UR: (0, -28, 0), FR: (0, -62, 0), HR: (0, 30, 0), UL: (8, 12, 0), FL: (0, -40, 0), SPI: (0, 6, 0), TL: (4, -10, 0), SL: (0, 16, 0), TR: (-4, 6, 0), SR: (0, 10, 0)} if knight else \
        {UR: (-12, -34, 0), FR: (0, -50, 0), HR: (0, -12, 0), UL: (14, -20, 0), FL: (0, -70, 0), SPI: (0, 8, 0), HEAD: (0, -6, 0)}
    base = lambda **o: {**G}
    fr = []
    for i in range(8):
        t = i / 8; P = dict(G)
        P[CHE] = (0, 2.5 * S(t), 0); P[HEAD] = (0, -2 * S(t + .1), 6 * S(t))
        P[UR] = tuple(np.add(P[UR], (0, 3 * S(t + .15), 0))); P[UL] = tuple(np.add(P[UL], (0, 3 * S(t + .2), 0)))
        fr.append((P, ground(J, P, (0, 0, 0))))
    A["idle"] = (fr, 6, 1)
    fr = []
    for i in range(12):
        t = i / 12; P = dict(G); amp = 34 if knight else 22
        for th, sh, ft, ph in ((TL, SL, FOL, 0), (TR, SR, FOR, .5)):
            P[th] = (0, -amp * S(t + ph) - 6, 0); P[sh] = (0, 12 + 40 * max(0, C(t + ph)), 0); P[ft] = (0, 10 * S(t + ph + .2), 0)
        P[PEL] = (3 * S(t), 5, 9 * S(t)); P[SPI] = (0, 8, 0); P[CHE] = (0, 3, -16 * S(t)); P[HEAD] = (0, -10, 8 * S(t))
        P[UL] = (8, 26 * S(t), 0); P[FL] = (0, -48 - 12 * S(t), 0)
        P[UR] = tuple(np.add(G[UR], (0, -12 * S(t), 0)))
        fr.append((P, ground(J, P, (0, 0, 0))))
    A["walk"] = (fr, 16, 1)
    W = dict(G)
    if knight:            # wind up over the shoulder, cut down across
        up = {**W, UR: (-20, -165, 0), FR: (0, -70, 0), HR: (0, -20, 0), CHE: (0, -14, -34), SPI: (0, -8, -10), UL: (10, -40, 0), TL: (0, -34, 0), SL: (0, 40, 0), HEAD: (0, 8, 24)}
        hit = {**W, UR: (10, -50, 0), FR: (0, -10, 0), HR: (0, 60, 0), CHE: (0, 26, 40), SPI: (0, 18, 12), UL: (20, 40, 0), TL: (0, -46, 0), SL: (0, 46, 0), TR: (0, 34, 0), SR: (0, 14, 0), HEAD: (0, -24, -30)}
        keys = [(0, W, (0, 0, 0)), (.42, up, (-3, 0, 0)), (.6, hit, (9, 0, 0)), (.75, hit, (9, 0, 0)), (1, W, (0, 0, 0))]
    else:                 # gather in both hands, thrust forward
        up = {**W, UL: (30, -120, 0), FL: (0, -80, 0), UR: (-30, -100, 0), FR: (0, -70, 0), HR: (0, 96, 0), CHE: (0, -22, 0), SPI: (0, -12, 0), HEAD: (0, 14, 0)}
        hit = {**W, UL: (0, -95, 0), FL: (0, -4, 0), UR: (0, -80, 0), FR: (0, -14, 0), HR: (0, 30, 0), CHE: (0, 24, 0), SPI: (0, 16, 0), HEAD: (0, -26, 0)}
        keys = [(0, W, (0, 0, 0)), (.5, up, (-2, 0, 4)), (.62, hit, (4, 0, 0)), (.78, hit, (4, 0, 0)), (1, W, (0, 0, 0))]
    fr = []
    for i in range(12):
        P, r = keyed(keys, i / 11); fr.append((P, ground(J, P, r, 1 if knight else .6)))
    A["attack"] = (fr, 14, 0)
    ow = {**W, CHE: (10, -30, 24), SPI: (0, -14, 0), HEAD: (0, -22, -20), UL: (50, -30, 0), UR: (-50, -20, 0), TL: (0, -20, 0), SL: (0, 30, 0)}
    fr = []
    for i in range(5):
        P, r = keyed([(0, W, (0, 0, 0)), (.35, ow, (-4, 0, 0)), (1, W, (0, 0, 0))], i / 4); fr.append((P, ground(J, P, r)))
    A["pain"] = (fr, 14, 0)
    h = J[PEL][2]
    knees = {**W, TL: (6, -30, 0), SL: (0, 116, 0), TR: (-6, -20, 0), SR: (0, 108, 0), SPI: (0, 24, 0), CHE: (0, 22, 10), HEAD: (0, 34, 0), UL: (16, 10, 0), UR: (-16, 0, 0), FR: (0, -20, 0), FL: (0, -20, 0)}
    flat = {PEL: (0, 86, 0), SPI: (0, 4, 0), CHE: (0, -2, 8), HEAD: (0, -8, 40), UL: (30, -130, 0), FL: (0, -30, 0), UR: (-50, -70, 0), FR: (0, -30, 0), HR: (0, 10, 0),
            TL: (12, 4, 0), SL: (0, 10, 0), TR: (-10, -8, 0), SR: (0, 26, 0), FOL: (0, 50, 0), FOR: (0, 50, 0)}
    keys = [(0, W, (0, 0, 0)), (.16, ow, (-3, 0, 0)), (.52, knees, (2, 0, 17 - h)), (.86, flat, (12, 0, 7.5 - h)), (1, flat, (12, 0, 6 - h))]
    fr = [keyed(keys, i / 13) for i in range(14)]
    A["death"] = (fr, 14, 0)
    return A


def limb(m, J, a, b, c, r, rect, parent, sides=5):
    """two-segment limb a -> b -> c with a soft elbow/knee"""
    A, B, D = J[a], J[b], J[c]
    m.loft([(A + (0, 0, 1.5), r[0] * .8, r[0] * .8, (a, parent, .6)), (A * .7 + B * .3, r[0], r[0], (a, a, 1)),
            (B + (A - B) * .12, r[1], r[1], (a, b, .5)), (B * .65 + D * .35, r[1] * 1.12, r[1] * 1.05, (b, b, 1)), (D, r[2], r[2], (b, c, .7))][::-1],
           sides, rect, axis=(0, 0, 1))


ARMS, LEGS, LEATHER, BLADE, CLOTH, TRIM = (0, 32, 32, 32), (32, 32, 32, 32), (64, 32, 32, 32), (96, 0, 32, 32), (96, 32, 32, 32), (64, 24, 32, 8)
BODY, HEADR = (0, 0, 64, 32), (64, 0, 32, 24)


def flipv(r): return (r[0], r[1] + r[3] - 1, r[2], 2 - r[3])   # lofts run upwards: texture row 0 on top


def knight():
    m, J = Mesh(), joints()
    m.loft([((0, 0, 28), 5.2, 6.6, (PEL, PEL, 1)), ((0, 0, 33), 5, 6, (PEL, SPI, .6)), ((0, 0, 38), 5.6, 7, (SPI, CHE, .5)),
            ((0, 0, 45), 7.2, 9.4, (CHE, CHE, 1)), ((0, 0, 50), 5.6, 7.8, (CHE, CHE, 1)), ((.5, 0, 52.5), 2.8, 3, (CHE, HEAD, .6))], 8, flipv(BODY), axis=(0, 0, 1))
    m.loft([((1, 0, 51.5), 3.4, 3, (HEAD, HEAD, 1)), ((1.4, 0, 54.5), 4.9, 4.1, (HEAD, HEAD, 1)), ((1.2, 0, 58), 4.7, 4.2, (HEAD, HEAD, 1)), ((.6, 0, 61.5), 2.4, 2.2, (HEAD, HEAD, 1))], 6, flipv(HEADR), axis=(0, 0, 1))
    m.box((-6, -.7, 59), (3, .7, 66), (HEAD, HEAD, 1), CLOTH, "xXyYZ")                                       # crest
    for u, f, h, s in ((UL, FL, HL, 1), (UR, FR, HR, -1)):
        m.loft([(J[u] + (0, s * .8, -4), 4.6, 4.2, (u, u, 1)), (J[u] + (0, s * .6, .5), 5, 4.4, (u, u, 1)), (J[u] + (0, 0, 3.6), 2.4, 2.2, (u, u, 1))], 6, TRIM, axis=(0, 0, 1))   # pauldron
        limb(m, J, u, f, h, (3, 2.7, 2.2), flipv(ARMS), CHE)
        m.box(tuple(J[h] + (-2, -1.7, -3.6)), tuple(J[h] + (2.4, 1.7, .8)), (h, h, 1), LEATHER)
    for t, sh, ft in ((TL, SL, FOL), (TR, SR, FOR)):
        limb(m, J, t, sh, ft, (4, 3.4, 2.6), flipv(LEGS), PEL)
        m.box(tuple(J[ft] + (-3, -2.3, -3.5)), tuple(J[ft] + (6.5, 2.3, .8)), (ft, ft, 1), LEATHER, "xXyYZ")
    m.box((4.9, -3.4, 15), (5.7, 3.4, 30), (PEL, TL, .8), CLOTH, "xXyY")                                     # tabard
    H = J[HR] + (0, 0, -1.4)
    m.box(tuple(H + (-5, -.8, -.8)), tuple(H + (4, .8, .8)), (HR, HR, 1), LEATHER, "xyYzZ")
    m.box(tuple(H + (3.4, -1, -4.4)), tuple(H + (4.8, 1, 4.4)), (HR, HR, 1), TRIM)
    m.loft([(H + (4.8, 0, 0), 2, .6, (HR, HR, 1)), (H + (30, 0, 0), 1.7, .5, (HR, HR, 1)), (H + (36, 0, 0), .2, .1, (HR, HR, 1))], 4, BLADE, caps=(False, False), axis=(1, 0, 0))
    return m, anims(J, "knight")


def warlock():
    m, J = Mesh(), joints(1.06, 1.5)
    k = 1.06
    m.loft([((-1, 0, 1), 11, 11.5, (PEL, TL, .75)), ((-.5, 0, 12), 8.6, 9, (PEL, TR, .8)), ((0, 0, 24), 6.4, 7, (PEL, PEL, 1)), ((0, 0, 35), 5.2, 6, (PEL, SPI, .5)),
            ((0, 0, 41), 5.8, 7, (SPI, CHE, .5)), ((-.6, 0, 48), 6.6, 9.4, (CHE, CHE, 1)), ((-.4, 0, 53), 5, 6.6, (CHE, CHE, 1)), ((1, 0, 56), 3, 3, (CHE, HEAD, .6))], 8, flipv(BODY), axis=(0, 0, 1))
    m.loft([((2, 0, 54), 4.6, 4.4, (HEAD, HEAD, 1)), ((2.6, 0, 58), 5.8, 5.2, (HEAD, HEAD, 1)), ((1.4, 0, 63), 5, 4.6, (HEAD, HEAD, 1)), ((-2.4, 0, 68), 1.4, 1.4, (HEAD, HEAD, 1))], 6, flipv(HEADR), axis=(0, 0, 1))
    m.loft([((-.5, 0, 50.5), 6.8, 10.6, (CHE, CHE, 1)), ((-.5, 0, 53.5), 5.4, 7.2, (CHE, CHE, 1))], 8, CLOTH, caps=(False, False), axis=(0, 0, 1))
    for u, f, h, s in ((UL, FL, HL, 1), (UR, FR, HR, -1)):
        A, B, D = J[u], J[f], J[h]
        m.loft([(D + (0, 0, 1), 4.6, 4, (f, f, 1)), (B, 3.4, 3.2, (f, u, .5)), (A * .7 + B * .3, 3.6, 3.4, (u, u, 1)), (A + (0, 0, 2), 2.6, 2.4, (u, CHE, .6))], 6, flipv(ARMS), axis=(0, 0, 1))
        m.box(tuple(D + (-1.6, -1.6, -4)), tuple(D + (2, 1.6, 1)), (h, h, 1), LEGS, "xXyYz")
    H = J[HR] + (.2, 0, -1.5)
    m.loft([(H + (-26, 0, 0), .8, .8, (HR, HR, 1)), (H + (30, 0, 0), 1, 1, (HR, HR, 1))], 4, LEATHER, caps=(False, False), axis=(1, 0, 0))
    m.loft([(H + (30, 0, 0), .8, .8, (HR, HR, 1)), (H + (33, 0, 0), 3.4, 3.4, (HR, HR, 1)), (H + (36.5, 0, 0), 3.4, 3.4, (HR, HR, 1)), (H + (40, 0, 0), .4, .4, (HR, HR, 1))], 5, BLADE, caps=(False, False), axis=(1, 0, 0))
    return m, anims(J, "warlock")


# ------------------------------------------------------- weapons, items ----
BARREL, STEELR, WOOD, CROSS, SHELL, ROCKET, FIRER, BORE = [(x, y, 32, 32) for y in (0, 32) for x in (0, 32, 64, 96)]
W0, W1 = (0, 0, 1), (1, 1, 1)


def shotgun():
    m = Mesh()                                          # muzzle +x; bone 1 = pump
    for y in (-1.25, 1.25):
        m.loft([((-2, y, 0), 1.25, 1.25, W0), ((22, y, 0), 1.2, 1.2, W0)], 6, BARREL, caps=(False, True), axis=(1, 0, 0))
        m.loft([((21.9, y, 0), .8, .8, W0), ((22.15, y, 0), .8, .8, W0)], 6, BORE, axis=(1, 0, 0))
    m.box((-10, -2.2, -2.6), (0, 2.2, 1.6), W0, STEELR)
    m.box((4, -2.3, -2.9), (13, 2.3, -.4), W1, WOOD)
    m.box((-22, -1.6, -5), (-10, 1.6, .4), W0, WOOD)
    return m, None


def launcher():
    m = Mesh()
    m.loft([((-12, 0, 0), 2.6, 2.6, W0), ((4, 0, 0), 2.6, 2.6, W0), ((7, 0, 0), 3.4, 3.4, W0), ((17, 0, 0), 3.4, 3.4, W0), ((18, 0, 0), 4, 4, W0), ((20, 0, 0), 4, 4, W0)], 8, STEELR, axis=(1, 0, 0))
    m.loft([((19.9, 0, 0), 3, 3, W0), ((20.1, 0, 0), 3, 3, W0)], 8, BORE, axis=(1, 0, 0))
    m.loft([((-3, 0, -4), 2.6, 3.2, W1), ((4, 0, -4), 2.6, 3.2, W1)], 6, ROCKET, axis=(1, 0, 0))
    m.box((-20, -1.7, -5), (-10, 1.7, .6), W0, WOOD)
    m.box((6, -1, -7), (9, 1, -3), W0, WOOD)
    return m, None


def crate(rect, sz=(9, 9, 14), band=TRIM):
    m = Mesh(); x, y, z = sz
    m.box((-x, -y, 0), (x, y, z), W0, rect, "xXyYZ")
    return m, None


def rocket():
    m = Mesh()
    m.loft([((-7, 0, 0), 1.6, 1.6, W0), ((3, 0, 0), 1.6, 1.6, W0), ((7, 0, 0), .2, .2, W0)], 5, ROCKET, caps=(True, False), axis=(1, 0, 0))
    m.box((-9, -3.6, -.2), (-4, 3.6, .2), W0, FIRER); m.box((-9, -.2, -3.6), (-4, .2, 3.6), W0, FIRER)
    return m, None


def torch():
    m = Mesh()                                          # wall behind at -x
    m.box((-8, -3, -9), (-6, 3, 5), W0, STEELR, "XyYzZ")
    m.box((-6, -.8, -4), (0, .8, -2), W0, STEELR, "yYzZ")
    m.loft([((0, 0, -7), 1, 1, W0), ((0, 0, 0), 2.2, 2.2, W0), ((0, 0, 4), 4, 4, W0)], 6, WOOD, caps=(True, False), axis=(0, 0, 1))
    m.loft([((0, 0, 3.4), 3.8, 3.8, W0), ((0, 0, 3.6), 3.4, 3.4, W0)], 6, FIRER, caps=(False, True), axis=(0, 0, 1))
    return m, None


MODELS = {"knight": (knight, "knight"), "warlock": (warlock, "warlock"), "shotgun": (shotgun, "gear"), "launcher": (launcher, "gear"),
          "health": (lambda: crate(CROSS), "gear"), "shells": (lambda: crate(SHELL, (10, 6, 10)), "gear"), "rockets": (lambda: crate(ROCKET, (10, 7, 12)), "gear"),
          "rocket": (rocket, "gear"), "torch": (torch, "gear")}


def f(v):
    s = ("%.3f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def main():
    L = ['--[[pod_format="raw"]]', "-- GENERATED by tools/quake-lab/gen_models.py - do not edit.", "MODELS={"]
    prev = {}
    global LOD
    for name, (fn, skin) in list(MODELS.items()) + [(k + "_lod", MODELS[k]) for k in ("knight", "warlock")]:
        LOD = name.endswith("_lod")
        m, A = fn()
        N = m.normals()
        # outward check: signed volume of the closed-ish mesh
        V = np.array(m.v)
        vol = sum(np.dot(V[a], np.cross(V[b], V[c])) + np.dot(V[a], np.cross(V[c], V[d])) for a, b, c, d in m.q)
        assert vol > 0, f"{name}: inside out"
        nb = 16 if A or LOD else 2
        frames, tab = [], []
        if LOD:
            A = None
        if A:
            J = joints() if name == "knight" else joints(1.06, 1.5)
            for an, (fr, fps, loop) in A.items():
                tab.append("%s={first=%d,n=%d,fps=%d,loop=%s}" % (an, len(frames), len(fr), fps, "true" if loop else "false"))
                frames += [pose_matrices(J, P, r) for P, r in fr]
            prev[name] = (m, frames, tab)
        L.append('%s={skin="%s",nv=%d,nq=%d,nb=%d,%s' % (name, skin, len(m.v), len(m.q), nb, 'lod_of="%s",' % name[:-4] if LOD else ""))
        # vertex: x,y,z, nx,ny,nz, u,v, bone0,bone1,weight0
        L.append("v={%s}," % ",".join(",".join(f(x) for x in (*p, *n, *t, w[0], w[1], w[2])) for p, n, t, w in zip(m.v, N, m.uv, m.w)))
        L.append("q={%s}," % ",".join("%d,%d,%d,%d" % q for q in m.q))
        L.append("anim={%s}," % ",".join(tab))
        L.append("frames={%s}," % ",".join(f(x) for M in frames for x in M.ravel()))
        L.append("},")
        print(f"{name}: {len(m.v)} verts, {len(m.q)} quads, {len(frames)} frames")
    L.append("}")
    open(OUT, "w").write("\n".join(L) + "\n")
    print(f"wrote {os.path.relpath(OUT)} ({os.path.getsize(OUT)} bytes)")
    if "--preview" in sys.argv:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1500, 760), (40, 38, 46)); d = ImageDraw.Draw(img)
        for row, (name, (m, frames, tab)) in enumerate(prev.items()):
            V = np.c_[np.array(m.v), np.ones(len(m.v))]
            for col, fi in enumerate((0, 8, 11, 14, 17, 25, 27, 32, 34, 39, 45, 50)):
                M = frames[fi]
                P = np.array([w[2] * (v @ M[w[0]]) + (1 - w[2]) * (v @ M[w[1]]) for v, w in zip(V, m.w)])
                R = P @ rot(0, 0, -50).T                               # view from +x-ish
                s = 4.0; ox, oy = 62 + col * 124, 350 + row * 370
                sc = np.c_[ox + R[:, 1] * s * -1, oy - R[:, 2] * s - R[:, 0] * -.6]
                order = sorted(m.q, key=lambda q: R[list(q), 0].mean())
                for q in order:
                    a = sc[list(q)]
                    p, q_ = a[2] - a[0], a[3] - a[1]; e = p[0] * q_[1] - p[1] * q_[0]
                    if e >= 0:
                        continue
                    n = np.cross(P[q[2]] - P[q[0]], P[q[3]] - P[q[1]]); n /= np.linalg.norm(n) + 1e-9
                    c = int(70 + 150 * max(0, n @ np.array([.5, .3, .8])))
                    d.polygon([tuple(x) for x in a], fill=(c, c, c), outline=(c - 25,) * 3)
        img.save(sys.argv[sys.argv.index("--preview") + 1])


if __name__ == "__main__":
    main()
