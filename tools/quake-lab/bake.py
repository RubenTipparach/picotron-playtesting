"""
bake.py - Quake Lab's lightmaps: what every surface's light samples receive

Three terms, all traced against the real brushes (not voxels), kept in one
layer per light STYLE so the cart can still flicker each of them:

  direct    SOFT rays to points spread over each light -> soft shadow edges
  bounced   GATHER rays over the hemisphere; what they hit returns its own
            direct light times ALBEDO, so torches fill the room around them
            and lava lights the walls over it as the pool it is
  ambient   style 0 only, scaled by how open the hemisphere is (occlusion):
            corners, undersides and the foot of the pillars go dark

The sum is tone mapped (KNEE): light that piles up rolls off towards the
brightest shade instead of clipping, which would flatten every lit room.

A style too weak to be worth a layer on a surface is folded into style 0.
"""
import math
import multiprocessing as mp

import numpy as np

SOFT, LIGHT_R = 9, 11.0          # shadow rays per light, light radius (units)
GATHER, AO_DIST = 64, 88.0       # hemisphere rays; an occluder past AO_DIST no longer counts
ALBEDO, REACH = 0.62, 700.0
LAVA_GLOW = 210.0                # what a lava surface emits (style 3)
KEEP = {4: 8, 5: 12}             # weakest layer kept, 1/16ths of a shade: what is left out would
KEEP_ = 28                       # flicker by less than a quarter of a shade (torches and lava: +-15%)
WHITE, KNEE = 11 * 16, 8.5 * 16 # the brightest light, and how fast it gets there (1/16ths of a shade)
CELL = 32                        # size of the cells bounced light is looked up in

rng = np.random.default_rng(5)
g = (np.arange(SOFT) + 0.5) / SOFT
BALL = np.stack([np.sqrt(1 - (1 - 2 * g) ** 2) * np.cos(g * SOFT * 2.39996), np.sqrt(1 - (1 - 2 * g) ** 2) * np.sin(g * SOFT * 2.39996), 1 - 2 * g], 1) * LIGHT_R
k = np.arange(GATHER) + 0.5
HEMI = np.stack([np.sqrt(k / GATHER) * np.cos(k * 2.39996), np.sqrt(k / GATHER) * np.sin(k * 2.39996), np.sqrt(1 - k / GATHER)], 1)   # cosine weighted


class Scene:
    def __init__(self, brushes):
        bs = [b for b in brushes if not b.textures <= {"trigger", "hint"}]
        self.ax = [b for b in bs if b.axial]
        self.an = [b for b in bs if not b.axial]
        self.lo = np.array([b.mins for b in self.ax]); self.hi = np.array([b.maxs for b in self.ax])

    def near(self, lo, hi):
        a = np.all((self.lo < hi) & (self.hi > lo), 1)
        return self.lo[a], self.hi[a], [b for b in self.an if np.all(b.mins < hi) and np.all(b.maxs > lo)]

    def hits(self, O, D, sub):
        """nearest hit along O + t D (N rays) -> t (inf: none), normal"""
        lo, hi, angled = sub
        best, nrm = np.full(len(O), np.inf), np.zeros((len(O), 3))
        inv = 1.0 / np.where(np.abs(D) < 1e-9, 1e-9, D)
        for i in range(len(lo)):
            a, b = (lo[i] - O) * inv, (hi[i] - O) * inv
            n = np.minimum(a, b); k = n.argmax(1)
            t0, t1 = n.max(1), np.maximum(a, b).min(1)
            m = (t0 < t1 - 1e-6) & (t0 > 0) & (t0 < best)
            if m.any():
                w = np.nonzero(m)[0]
                best[w] = t0[w]; nrm[w] = 0; nrm[w, k[w]] = -np.sign(D[w, k[w]])
        for br in angled:
            t0, t1, no = np.full(len(O), -np.inf), np.full(len(O), np.inf), np.zeros((len(O), 3))
            for n, d, _, _ in br.planes:
                den, num = D @ n, d - O @ n
                t = num / np.where(np.abs(den) < 1e-9, 1e-9, den)
                e = den < -1e-9
                no[e & (t > t0)] = n
                t0 = np.where(e, np.maximum(t0, t), t0); t1 = np.where(den > 1e-9, np.minimum(t1, t), t1)
                t1 = np.where((np.abs(den) <= 1e-9) & (num < 0), -np.inf, t1)
            m = (t0 < t1 - 1e-6) & (t0 > 0) & (t0 < best)
            best[m] = t0[m]; nrm[m] = no[m]
        return best, nrm

    def shadowed(self, O, D, sub):
        """is anything on the segment O .. O + D? (N rays)"""
        lo, hi, angled = sub
        out = np.zeros(len(O), bool)
        inv = 1.0 / np.where(np.abs(D) < 1e-9, 1e-9, D)
        for i in range(len(lo)):
            a, b = (lo[i] - O) * inv, (hi[i] - O) * inv
            t0, t1 = np.minimum(a, b).max(1), np.maximum(a, b).min(1)
            out |= (t0 < t1 - 1e-6) & (t1 > 0) & (t0 < 1)
        if angled:
            t, _ = self.hits(O, D, (lo[:0], hi[:0], angled))
            out |= t < 1
        return out


def direct(P, n, lights):
    b = np.zeros(len(P))
    for o, r in lights:
        dv = o - P
        dist = np.linalg.norm(dv, axis=1)
        ndl = dv @ n / np.maximum(dist, 1e-3)
        w = np.nonzero((dist < r) & (ndl > 0))[0]
        if not len(w):
            continue
        L = o + BALL
        L = L[(L - P[0]) @ n > 1.0]                       # only the part of the light this surface can see
        L = L if len(L) else o[None]
        O = np.repeat(P[w], len(L), 0); T = np.tile(L, (len(w), 1))
        sub = S.near(np.minimum(P[w].min(0), o - LIGHT_R), np.maximum(P[w].max(0), o + LIGHT_R))
        lit = 1 - S.shadowed(O, T - O, sub).reshape(len(w), -1).mean(1)
        b[w] += lit * (r - dist[w]) * (0.5 + 0.5 * ndl[w])
    return b


def basis(n):
    a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(n, a); u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def key(P, N):
    c = ((P - ORG) // CELL).astype(int)
    ax = np.abs(N).argmax(1)
    f = ax * 2 + (N[np.arange(len(N)), ax] > 0)
    c = np.clip(c, 0, DIM - 1)
    return ((c[:, 0] * DIM[1] + c[:, 1]) * DIM[2] + c[:, 2]) * 6 + f


def job_direct(i):
    P, n = PTS[i]
    return np.stack([direct(P, n, LIGHTS[st]) for st in ST], 1)


def job_gather(i):
    P, n = PTS[i]
    u, v = basis(n)
    a = np.random.default_rng(i).random(len(P)) * 0.5            # a little rotation hides the pattern, more is noise
    ca, sa = np.cos(a)[:, None], np.sin(a)[:, None]
    x, y = HEMI[None, :, 0] * ca - HEMI[None, :, 1] * sa, HEMI[None, :, 0] * sa + HEMI[None, :, 1] * ca
    D = (x[..., None] * u + y[..., None] * v + HEMI[None, :, 2, None] * n).reshape(-1, 3)
    O = np.repeat(P, GATHER, 0)
    t, N = S.hits(O, D, S.near(P.min(0) - REACH, P.max(0) + REACH))
    hit = t < REACH
    E = np.zeros((len(O), len(ST)))
    E[hit] = GRID[key(O[hit] + D[hit] * t[hit, None] + N[hit] * 2, N[hit])]
    open_ = np.where(hit, np.clip(t / AO_DIST, 0, 1) ** 0.7, 1.0)
    return E.reshape(len(P), GATHER, -1).mean(1) * ALBEDO, open_.reshape(len(P), GATHER).mean(1)


def smooth(a, w, h):
    """3x3 tent over a surface's samples: irons out what is left of the noise"""
    a = a.reshape(h, w, -1)
    for ax in (0, 1):
        if a.shape[ax] > 2:
            p = np.concatenate([a.take([0], ax), a, a.take([-1], ax)], ax)
            m = a.shape[ax]
            a = 0.25 * p.take(range(m), ax) + 0.5 * p.take(range(1, m + 1), ax) + 0.25 * p.take(range(2, m + 2), ax)
    return a.reshape(w * h, -1)


def bake(brushes, samples, lava, lights, ambient, unit, style_mean):
    """samples: [(points (h*w,3), normal, w, h)]; lava: points on lava surfaces;
    lights: {style: [(pos, radius)]} -> [{style: bytes}], mean ambient on floors"""
    global S, PTS, LIGHTS, ST, ORG, DIM, GRID
    S = Scene(brushes)
    PTS = [(P, n) for P, n, _, _ in samples]
    LIGHTS, ST = lights, sorted(set(lights) | {0, 3})
    LIGHTS = {st: lights.get(st, []) for st in ST}
    allp = np.concatenate([P for P, _ in PTS])
    ORG = allp.min(0) - CELL
    DIM = np.ceil((allp.max(0) + CELL - ORG) / CELL).astype(int)
    size = int(np.prod(DIM)) * 6
    ids = range(len(PTS))
    with mp.get_context("fork").Pool() as p:
        D = p.map(job_direct, ids, 16)
    K = np.concatenate([key(P, np.repeat(n[None], len(P), 0)) for P, n in PTS])
    V = np.concatenate(D)
    cnt = np.maximum(np.bincount(K, minlength=size), 1)
    GRID = np.stack([np.bincount(K, V[:, j], size) / cnt for j in range(len(ST))], 1)
    if len(lava):
        GRID[key(lava, np.repeat(np.array([[0, 0, 1.0]]), len(lava), 0)), ST.index(3)] = LAVA_GLOW / ALBEDO
    with mp.get_context("fork").Pool() as p:                     # (forked again: the workers need GRID)
        G = p.map(job_gather, ids, 16)
    out, floor = [], []
    for i, (P, n, w, h) in enumerate(samples):
        b = D[i] + smooth(G[i][0], w, h)
        amb = smooth(G[i][1], w, h)[:, 0]
        b[:, 0] += ambient * amb
        if n[2] > 0.9:
            floor.append(float((G[i][0][:, 0] + ambient * amb).mean()))
        b *= unit
        T = b.sum(1, keepdims=True)
        b *= WHITE * (1 - np.exp(-T / KNEE)) / np.maximum(T, 1e-6)
        lay = {}
        for j, st in enumerate(ST):
            if st and b[:, j].max() < KEEP.get(st, KEEP_):
                b[:, 0] += b[:, j] * style_mean.get(st, 0.88)
            elif st:
                lay[st] = np.clip(np.round(b[:, j]), 0, 255).astype(np.uint8).tobytes()
        out.append({0: np.clip(np.round(b[:, 0]), 0, 255).astype(np.uint8).tobytes(), **lay})
    return out, float(np.mean(floor))
