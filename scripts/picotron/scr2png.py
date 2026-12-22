#!/usr/bin/env python3
"""*.scr (a pod()ed u8 userdata) + *.pal ("rrggbb " x 64) -> *.png, for run-native.sh"""
import glob, os, re, struct, sys
from PIL import Image
for p in glob.glob(os.path.join(sys.argv[1], "*.scr")):
    m = re.search(r'userdata\("u8",(\d+),(\d+),"([0-9a-f]+)"', open(p, errors="replace").read())
    if not m:
        print("no image in", p); continue
    w, h = int(m[1]), int(m[2])
    img = Image.frombytes("P", (w, h), bytes(b & 63 for b in bytes.fromhex(m[3])))
    pal = re.findall(r"\b[0-9a-f]{6}\b", open(p[:-4] + ".pal").read())[-64:]
    img.putpalette([int(c[i:i + 2], 16) for c in pal for i in (0, 2, 4)])
    img.convert("RGB").resize((w * 2, h * 2), 0).save(p[:-4] + ".png")
    os.remove(p); os.remove(p[:-4] + ".pal")
for p in glob.glob(os.path.join(sys.argv[1], "*.xwd")):      # the whole X screen, on a timeout
    d = open(p, "rb").read()
    h = struct.unpack(">25I", d[:100])
    off = h[0] + h[19] * 12
    Image.frombytes("RGB", (h[4], h[5]), d[off:off + h[12] * h[5]], "raw", "BGRX", h[12]).save(p[:-4] + ".png")
    os.remove(p)
