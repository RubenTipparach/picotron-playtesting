#!/usr/bin/env python3
"""
compile.py - carts/quake-lab.map -> carts/quake-lab.p64/level.lua

    python3 tools/quake-lab/compile.py [in.map] [out.lua]

qbsp + light + vis for the Quake Lab cart. Parsing, CSG, outside fill, polygon
BSP and PVS are tools/fps-lab/map2bsp.py's; what differs is everything the
real-time lighting needs:

  * faces are chopped where their own texture coordinates cross a multiple of
    128, whatever way the texture lies on them: one surface is at most 128x128
    texels (cheap enough to relight in a frame) and never leaves one tile
  * light is baked per light STYLE (steady, torch flicker, lava pulse...), one
    shadowed layer each, summed at runtime with the styles' current
    brightness: flickering torches keep correct shadows. bake.py does it: soft
    shadows, one bounce, ambient occlusion
  * each surface stores where its light samples are in the world, so the cart
    can add moving lights to them
  * every 64u cell lists the static lights that reach a body standing in it
    (with line of sight): what the skinned meshes are lit by
"""
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(HERE, "..", "fps-lab"))
sys.path.insert(0, HERE)
import map2bsp as mb                                                 # noqa: E402
import bake                                                          # noqa: E402

TURB = ("lava", "sky")
TEX, LUX = 128, 8                      # texture tile (64 ones repeat in it), texels per light sample
STYLE_MEAN = {4: 0.6, 5: 0.68}         # average brightness of the styles in light.lua (others: 0.88)
UNIT = 8.4 * 16 / 235.0                # brightness -> 1/16ths of a shade (LIGHT_GAIN in light.lua)


def chop(poly, n, ti):
    """split a face where u or v crosses a multiple of TEX -> [(poly, tile)]"""
    s, so, t, to = mb.tex_axes(n, ti)
    out = [(poly, ())]
    for ax, off in ((s, so), (t, to)):
        L = np.linalg.norm(ax)
        nxt = []
        for p, id_ in out:
            c = [np.dot(q, ax) + off for q in p]
            g0, g1 = int(math.floor(min(c) / TEX + 1e-3)), int(math.ceil(max(c) / TEX - 1e-3))
            rest = p
            for g in range(g0 + 1, g1):
                r = mb.split(rest, ax / L, (g * TEX - off) / L)
                f, b = r if not isinstance(r[0], str) else (None, rest)
                if b is not None:
                    nxt.append((b, id_ + (g - 1,)))
                rest = f
                if rest is None:
                    break
            if rest is not None:
                nxt.append((rest, id_ + (g1 - 1,)))
        out = nxt
    return out


def tex_key(n, ti):
    """equal for faces of one plane whose textures line up"""
    s, so, t, to = mb.tex_axes(n, ti)
    return tuple(np.round(np.concatenate([s, t, [so % TEX, to % TEX]]), 3) % TEX)


class Surf:
    def __init__(self, pc, n, d, name, ti):
        s, so, t, to = mb.tex_axes(n, ti)
        uv = np.array([(np.dot(q, s) + so, np.dot(q, t) + to) for q in pc])
        # origin snapped to 4 texels so the 1/2 and 1/4 mips line up with it
        self.u0 = int(math.floor(uv[:, 0].min() / 4 + 1e-4)) * 4
        self.v0 = int(math.floor(uv[:, 1].min() / 4 + 1e-4)) * 4
        self.lw = max(1, int(math.ceil((uv[:, 0].max() - self.u0) / LUX - 1e-3))) + 1
        self.lh = max(1, int(math.ceil((uv[:, 1].max() - self.v0) / LUX - 1e-3))) + 1
        self.name, self.s, self.so, self.t, self.to, self.n, self.d = name, s, so, t, to, n, d
        self.turb = name in TURB
        self.sector = 0
        M = np.linalg.inv(np.array([s, t, n]))
        world = lambda u, v: M @ np.array([u - so, v - to, d])
        self.org = world(self.u0, self.v0)
        self.du = world(self.u0 + LUX, self.v0) - self.org
        self.dv = world(self.u0, self.v0 + LUX) - self.org
        self.layers = {}
        I, J = np.meshgrid(np.arange(self.lw), np.arange(self.lh))
        # keep samples inside the face (a hair in from its edges), so walls
        # next to it don't black them out
        lo, hi = uv.min(axis=0) + 0.6, uv.max(axis=0) - 0.6
        U = np.clip(self.u0 + I.ravel() * LUX, lo[0], max(lo[0], hi[0]))
        V = np.clip(self.v0 + J.ravel() * LUX, lo[1], max(lo[1], hi[1]))
        self.P = (M @ np.stack([U - so, V - to, np.full(U.size, d)])).T + n * 1.0


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "carts", "quake-lab.map")
    dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "carts", "quake-lab.p64", "level.lua")
    t0 = time.time()
    TEXTURES = []                                        # in the order the map uses them
    ents = mb.parse_map(src)
    mb.ANGLED = ents[0]["props"].get("_angled", "0") == "1"
    ambient = float(ents[0]["props"].get("_ambient", 14))
    brushes = [mb.Brush(bf, i) for i, bf in enumerate(b for e in ents for b in e["brushes"])]
    faces = mb.csg(brushes)
    vox = mb.Voxels(brushes)
    things, lights, start = [], [], None
    for e in ents[1:]:
        pr = e["props"]
        o = np.array([float(v) for v in pr["origin"].split()])
        cls, ang = pr["classname"], float(pr.get("angle", 0))
        if cls == "info_player_start":
            start = o
        if cls in ("light", "torch"):
            lights.append((o + np.array([0, 0, 14 if cls == "torch" else 0]), float(pr.get("light", 300)), int(pr.get("style", 0))))
        if cls != "light":
            things.append((cls, o, ang))
    vox.flood(start + np.array([0, 0, 8]))
    faces = [f for f in faces if vox.is_open(mb.centroid(f[0]) + f[1] * 6)]
    vox.label_sectors([])
    by_style = {0: []}
    for o, r, st in lights:
        by_style.setdefault(st, []).append((o, r))
    print(f"{len(brushes)} brushes, {len(faces)} faces, {len(lights)} lights ({time.time() - t0:.0f}s)")

    groups = {}
    for poly, n, d, name, ti in faces:
        for pc, tile in chop(poly, n, ti):
            key = (tuple(np.round(n, 4)), round(d, 2), name, tex_key(n, ti), tile)
            groups.setdefault(key, []).append((pc, n, d, name, ti))
    polys, surfs = [], []
    for g in groups.values():
        _, n, d, name, ti = g[0]
        for pc in mb.rect_merge(g, 512):
            surfs.append(Surf(pc, n, d, name, ti))
            polys.append(mb.Poly(pc, n, d, name, len(surfs) - 1, 1))
    lit = [s for s in surfs if not s.turb]
    lava = [s.P for s in surfs if s.name == "lava"]
    B, ambient = bake.bake(brushes, [(s.P, s.n, s.lw, s.lh) for s in lit], np.concatenate(lava) if lava else [], by_style, ambient, UNIT, STYLE_MEAN)
    for s, b in zip(lit, B):
        s.layers = {st: v.hex() for st, v in b.items()}
    lum = sum(s.lw * s.lh * len(s.layers) for s in surfs)
    print(f"{len(surfs)} surfaces, {sum(s.lw * s.lh for s in surfs if not s.turb)} luxels, {lum} layered ({time.time() - t0:.0f}s)")
    TEXTURES += sorted({s.name for s in surfs})
    big = max(max(s.u0 % TEX + (s.lw - 1) * LUX, s.v0 % TEX + (s.lh - 1) * LUX) for s in lit)
    assert big <= TEX + LUX, f"surface leaves its texture tile ({big})"
    root = mb.build_bsp(polys)

    out_polys, out_nodes, pbox = [], [], []

    def emit(node):
        if node is None:
            return 0
        me = len(out_nodes) + 1
        rec = {"p0": len(out_polys), "poly": [], "n": node.n, "d": node.d}
        out_nodes.append(rec)
        lo, hi = np.full(3, 1e9), np.full(3, -1e9)
        for p in node.polys:
            m = len(p.pts); k = 1
            while k < m - 1:                         # convex polygon -> quads (a triangle repeats a vertex)
                q = [p.pts[0]] + list(p.pts[k:k + 3])
                q += [q[-1]] * (4 - len(q)); k += 2
                s = surfs[p.surf]
                vs = []
                for v in q:
                    u, w = np.dot(v, s.s) + s.so, np.dot(v, s.t) + s.to
                    vs += [*v, u - (s.u0 // TEX * TEX if s.turb else s.u0), w - (s.v0 // TEX * TEX if s.turb else s.v0)]
                same = 1 if np.dot(p.n, node.n) > 0 else 0
                rec["poly"].append(len(out_polys) + 1)
                out_polys.append((p.surf + 1, same, vs))
                A = np.array(q); pbox.append((A.min(0), A.max(0)))
                lo, hi = np.minimum(lo, A.min(0)), np.maximum(hi, A.max(0))
        rec["front"], rec["back"] = emit(node.front), emit(node.back)
        for ch in (rec["front"], rec["back"]):
            if ch:
                lo, hi = np.minimum(lo, out_nodes[ch - 1]["lo"]), np.maximum(hi, out_nodes[ch - 1]["hi"])
        rec["lo"], rec["hi"], rec["p1"] = lo, hi, len(out_polys)
        return me
    emit(root)

    op = np.argwhere(vox.reach)
    wmin, wmax = vox.org + op.min(0) * 16, vox.org + (op.max(0) + 1) * 16
    gx0, gy0 = int(wmin[0] // 64) - 1, int(wmin[1] // 64) - 1
    GW, GH = int(math.ceil(wmax[0] / 64)) + 1 - gx0, int(math.ceil(wmax[1] / 64)) + 1 - gy0
    pvs = mb.compute_pvs(vox, pbox, out_nodes, gx0, gy0, GW, GH, rays=1024, step=7.0)
    npv = [sum(bin(b).count("1") for b in v[1]) for v in pvs.values()]
    print(f"bsp {len(out_nodes)} nodes, {len(out_polys)} quads; pvs avg {np.mean(npv):.0f} quads ({time.time() - t0:.0f}s)")

    cell_l = {}
    for gy in range(GH):
        for gx in range(GW):
            cx, cy = (gx0 + gx) * 64 + 32, (gy0 + gy) * 64 + 32
            best = {}
            col = vox.reach[int((cx - vox.org[0]) // 16), int((cy - vox.org[1]) // 16)] if vox.ok(vox.idx((cx, cy, 0))) else np.zeros(1, bool)
            zs = np.nonzero(col)[0]
            if len(zs) == 0:
                continue
            for i, (o, r, st) in enumerate(lights):
                for dz in (40, 184):
                    p = np.array([cx, cy, vox.org[2] + zs[0] * 16 + dz])
                    if vox.is_open(p) and np.linalg.norm(o - p) < r + 32 and not vox.blocked(p, o):
                        best[i] = 1
            cell_l[gy * GW + gx + 1] = sorted(best)

    rmin, rmax = wmin - 64, wmax + 64
    boxes = []
    for b in brushes:
        if np.all(b.mins <= rmax) and np.all(b.maxs >= rmin):
            lo, hi = np.maximum(b.mins, rmin - 64), np.minimum(b.maxs, rmax + 64)
            boxes += [(lo, hi)] if b.axial else mb.angled_boxes(b, lo, hi)

    f = lambda v: ("%.3f" % v).rstrip("0").rstrip(".") if abs(v) > 5e-4 else "0"
    fs = lambda a: ",".join(f(v) for v in a)
    L = ['--[[pod_format="raw"]]', "-- GENERATED by tools/quake-lab/compile.py from carts/quake-lab.map - do not edit.", "LEVEL={",
         "textures={%s}," % ",".join('"%s"' % t for t in TEXTURES)]
    # poly: surface, same-facing as its node, then 4 x (x,y,z,u,v)
    L.append("polys={\n%s}," % ",\n".join("{%d,%d,%s}" % (s, k, fs(v)) for s, k, v in out_polys))
    # surf: texture, u0, v0 (texture phase), lw, lh, turbulent, origin, du, dv (per sample), normal, d, layers {style,"hex"}
    L.append("surfs={\n%s}," % ",\n".join("{%d,%d,%d,%d,%d,%d,%s,%s,%s,%s,%s,{%s}}" % (
        TEXTURES.index(s.name), s.u0 % TEX, s.v0 % TEX, s.lw, s.lh, s.turb, fs(s.org), fs(s.du), fs(s.dv), fs(s.n), f(s.d),
        ",".join('{%d,"%s"}' % kv for kv in s.layers.items())) for s in surfs))
    # node: plane, front, back, polys, box
    L.append("nodes={\n%s}," % ",\n".join("{%s,%s,%d,%d,{%s},%s,%s}" % (
        ",".join("%.6g" % v for v in r["n"]), f(r["d"]), r["front"], r["back"], ",".join(map(str, r["poly"])), fs(r["lo"]), fs(r["hi"]))
        for r in out_nodes))
    L.append("grid={w=%d,h=%d,x0=%d,y0=%d}," % (GW, GH, gx0 * 64, gy0 * 64))
    L.append("lights={%s}," % ",".join("{%s,%s,%d}" % (fs(o), f(r), st) for o, r, st in lights))
    L.append("cell_lights={%s}," % ",".join("[%d]={%s}" % (c, ",".join(str(i + 1) for i in v)) for c, v in cell_l.items() if v))
    L.append("ambient=%s," % f(ambient * UNIT / 16))
    L.append("boxes={%s}," % ",".join(fs(lo) + "," + fs(hi) for lo, hi in boxes))
    L.append("things={%s}," % ",".join('{"%s",%s,%s}' % (c, fs(o), f(a)) for c, o, a in things))
    L.append("pvs={\n%s}}" % ",\n".join('[%d]={"%s","%s","%s"}' % (ci, a.hex(), b.hex(), c.hex()) for ci, (a, b, c) in sorted(pvs.items())))
    open(dst, "w").write("\n".join(L) + "\n")
    print(f"{len(boxes)} boxes, {len(things)} things; wrote {os.path.relpath(dst)} ({os.path.getsize(dst)} bytes, {time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
