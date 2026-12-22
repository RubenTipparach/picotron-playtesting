#!/usr/bin/env python3
"""Synthesise Quake Lab's sound effects -> carts/quake-lab.p64/sounds.lua

    python3 tools/quake-lab/gen_sounds.py [--preview all.wav]

Every sound is made from scratch here (noise, filters, formants): no samples.
sound.lua plays each one as a single long entry of a custom wavetable, which
runs at 1024 samples per cycle of the note: 18794 Hz at pitch 2, where
one-shots are written; loops play an octave below pitch 0 (or at it).

Stored as 8-bit, square-law companded, hex. One-shots must fit in 78% of a
power-of-two entry (the rest is silence that hides the wrap).
"""
import argparse
import os
import wave

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
C0 = 16744.04                       # sample rate at pitch 0 (1024 * 16.35 Hz)
R = C0 * 2 ** (2 / 12)              # one-shots
rng = np.random.default_rng(1996)


def T(sec, r=R):
    return np.arange(int(sec * r)) / r


def noise(n):
    return rng.standard_normal(n)


def env(t, attack, decay, hold=0.0):
    """linear attack, hold, exponential decay (time constant)"""
    return np.minimum(1, t / max(attack, 1e-5)) * np.exp(-np.maximum(0, t - attack - hold) / decay)


def curve(t, *pts):
    xs, ys = zip(*pts)
    return np.interp(t, xs, ys)


def osc(freq, r=R, shape="sin"):
    ph = np.cumsum(np.broadcast_to(freq, np.shape(freq))) / r
    if shape == "saw":
        return 2 * (ph % 1) - 1
    if shape == "tri":
        return 4 * abs(ph % 1 - 0.5) - 1
    return np.sin(2 * np.pi * ph)


def svf(x, fc, q=0.8, mode="low", r=R):
    """state-variable filter with a moving cutoff"""
    n = len(x)
    g = np.tan(np.pi * np.minimum(np.broadcast_to(fc, n), r * 0.45) / r)
    k = 1 / q
    a1 = 1 / (1 + g * (g + k))
    out = np.empty(n)
    s1 = s2 = 0.0
    for i, (v0, gi, a) in enumerate(zip(x.tolist(), g.tolist(), a1.tolist())):
        v3 = v0 - s2
        v1 = a * s1 + gi * a * v3
        v2 = s2 + gi * v1
        s1, s2 = 2 * v1 - s1, 2 * v2 - s2
        out[i] = v2 if mode == "low" else v1 * k if mode == "band" else v0 - k * v1 - v2
    return out


def drive(x, g):
    return np.tanh(x * g) / np.tanh(g)


def norm(x):
    return x / (abs(x).max() + 1e-9)


def room(x, amount=0.25, size=1.0, tail=0.15):
    """a few dull early reflections: these are stone rooms"""
    y = np.concatenate([x, np.zeros(int(tail * R))])
    wet = np.zeros_like(y)
    for d, g in ((0.019, 0.8), (0.031, -0.6), (0.047, 0.5), (0.071, -0.38), (0.103, 0.26)):
        k = int(d * size * R)
        wet[k:] += g * y[:-k]
    return y + amount * svf(wet, 2600)


def metal(t, base, decay, ratios=(1, 1.51, 2.27, 2.94, 3.81, 5.13, 6.7)):
    y = 0
    for i, k in enumerate(ratios):
        if base * k < R * 0.45:
            y = y + np.sin(2 * np.pi * base * k * t + i * 1.7) * np.exp(-t / (decay / (1 + i * 0.45))) / (1 + i * 0.35)
    return norm(y)


def voice(sec, pitch, vowels, growl=0.5, breath=0.2, amp=None, gdiv=2):
    """a throat: rough glottal pulses through three moving formants.
    pitch and amp: [(time 0..1, value)], vowels: [(time 0..1, (f1, f2, f3))]"""
    t = T(sec)
    u = t / sec
    f0 = curve(u, *pitch) * (1 + 0.035 * svf(noise(len(t)), 35) * 6)
    src = osc(f0, shape="saw")
    src = src * (1 - growl * 0.5 * (1 + osc(f0 / gdiv, shape="tri")))         # subharmonic roughness
    src = src + breath * noise(len(t))
    y = 0
    for i, (g, q) in enumerate(((1, 7), (0.75, 9), (0.4, 9))):
        y = y + g * svf(src, curve(u, *[(a, v[i]) for a, v in vowels]), q, "band")
    y = y + 0.12 * svf(src, 500)
    return drive(norm(y) * curve(u, *(amp or [(0, 0), (0.06, 1), (0.6, 0.8), (1, 0)])), 2.2)


AH, OH, UH, EE, ER = (740, 1180, 2500), (480, 850, 2400), (560, 1050, 2300), (330, 2000, 2800), (470, 1350, 1700)


def scale(v, k):
    return tuple(a * k for a in v)


# ---------------------------------------------------------------- weapons ---
def shotgun():
    t = T(1.2)
    crack = svf(noise(len(t)), 900, 0.7, "high") * env(t, 0.0005, 0.018)
    body = svf(noise(len(t)), curve(t, (0, 6000), (0.05, 2200), (0.3, 500), (1, 200)), 0.8) * env(t, 0.001, 0.085)
    thump = osc(curve(t, (0, 170), (0.04, 85), (0.2, 45))) * env(t, 0.001, 0.075)
    y = drive(0.8 * crack + 1.5 * body + 1.3 * thump, 2.0)
    # the pump: back at 0.17 s, forward at 0.34 s, as the model does it
    for at, f in ((0.17, 1500), (0.36, 2100)):
        k = np.maximum(0, t - at)
        on = t >= at
        y = y + on * 0.17 * (svf(noise(len(t)), f, 2.5, "band") * env(k, 0.012, 0.022) + 0.8 * metal(k, f * 0.6, 0.03) * np.exp(-k / 0.03))
    return room(y, 0.3, 1.3)[: len(t)]


def launcher():
    t = T(0.85)
    thunk = osc(curve(t, (0, 210), (0.05, 95), (0.2, 55))) * env(t, 0.001, 0.07)
    whoosh = svf(noise(len(t)), curve(t, (0, 700), (0.1, 2600), (0.8, 500)), 1.6, "band") * env(t, 0.03, 0.2)
    click = metal(t, 900, 0.03) * np.exp(-t / 0.02)
    return room(drive(1.3 * thunk + 1.3 * whoosh + 0.25 * click, 1.8), 0.25)


def explosion():
    t = T(1.36)
    blast = svf(noise(len(t)), curve(t, (0, 5000), (0.07, 1500), (0.4, 420), (1.3, 120)), 0.8) * env(t, 0.002, 0.33, 0.04)
    sub = osc(curve(t, (0, 120), (0.1, 58), (0.6, 32))) * env(t, 0.003, 0.28)
    debris = np.zeros(len(t))
    for _ in range(46):
        a = int((0.12 + rng.random() ** 1.5 * 0.95) * R)
        n = int(R * 0.02)
        if a + n < len(t):
            debris[a:a + n] += svf(noise(n), 1200 + rng.random() * 3000, 3, "band") * np.exp(-np.arange(n) / R / 0.005) * rng.random()
    return room(drive(2.4 * blast + 1.2 * sub, 2.2) + 0.35 * debris * np.exp(-t / 0.6), 0.35, 1.7)[: len(t)]


def noammo():
    t = T(0.09)
    return metal(t, 1300, 0.02) * np.exp(-t / 0.012) + 0.4 * svf(noise(len(t)), 3000, 2, "band") * np.exp(-t / 0.004)


def ricochet():
    t = T(0.3)
    zing = osc(curve(t, (0, 3300), (0.25, 1700)) * (1 + 0.012 * np.sin(2 * np.pi * 37 * t))) * env(t, 0.004, 0.06)
    return svf(noise(len(t)), 2400, 0.9, "band") * env(t, 0.0005, 0.02) * 1.6 + 0.35 * zing


def flesh():
    t = T(0.22)
    return drive(svf(noise(len(t)), curve(t, (0, 1700), (0.1, 350)), 1.2) * env(t, 0.001, 0.04) * 2 + osc(curve(t, (0, 150), (0.1, 60))) * env(t, 0.001, 0.045), 1.8)


# ----------------------------------------------------------------- player ---
def pain():
    return voice(0.3, [(0, 165), (0.15, 205), (1, 120)], [(0, AH), (1, UH)], 0.35, 0.22, [(0, 0), (0.05, 1), (0.45, 0.7), (1, 0)])


def death():
    return room(voice(1.05, [(0, 190), (0.12, 225), (0.5, 130), (1, 68)], [(0, AH), (0.5, OH), (1, UH)], 0.6, 0.3,
                      [(0, 0), (0.03, 1), (0.4, 0.8), (0.75, 0.4), (1, 0)]), 0.25)


def jump():
    return voice(0.19, [(0, 120), (0.4, 158), (1, 135)], [(0, UH), (1, OH)], 0.25, 0.3, [(0, 0), (0.12, 1), (0.5, 0.5), (1, 0)])


def land():
    t = T(0.2)
    return osc(curve(t, (0, 110), (0.1, 50))) * env(t, 0.002, 0.045) + 0.8 * svf(noise(len(t)), 700) * env(t, 0.001, 0.03)


def step():
    t = T(0.13)
    return svf(noise(len(t)), curve(t, (0, 1500), (0.06, 400)), 1.0) * env(t, 0.002, 0.018) + 0.5 * osc(curve(t, (0, 95), (0.08, 55))) * env(t, 0.002, 0.03)


def sizzle():
    t = T(0.6)
    crackle = np.where(rng.random(len(t)) > 0.985, noise(len(t)) * 3, 0)
    return (0.6 * svf(noise(len(t)), 2600, 0.7, "high") + svf(crackle, 3000, 1.5, "band")) * env(t, 0.02, 0.17)


# ------------------------------------------------------------------ items ---
def chime(notes, gap, dec, tone):
    t = T(gap * (len(notes) - 1) + dec * 3.2)
    y = np.zeros(len(t))
    for i, n in enumerate(notes):
        k = np.maximum(0, t - i * gap)
        f = 440 * 2 ** ((n - 69) / 12)
        for h, g in tone:
            y += (t >= i * gap) * g * np.sin(2 * np.pi * f * h * k) * np.exp(-k / (dec / h ** 0.5)) * np.minimum(1, k / 0.004)
    return y


def health():
    return chime((67, 72, 76), 0.07, 0.13, ((1, 1), (2, 0.35), (3, 0.12)))


def ammo():
    t = T(0.32)
    y = np.zeros(len(t))
    for at, f in ((0, 820), (0.07, 1130), (0.115, 960)):
        k = np.maximum(0, t - at)
        y += (t >= at) * (metal(k, f, 0.05) * np.exp(-k / 0.035) + 0.5 * svf(noise(len(t)), 2200, 1.5, "band") * np.exp(-k / 0.007))
    return y


def weapon():
    t = T(0.68)
    y = np.zeros(len(t))
    for at, f, g in ((0, 420, 0.9), (0.13, 640, 1)):
        k = np.maximum(0, t - at)
        y += (t >= at) * g * (metal(k, f, 0.1) + svf(noise(len(t)), 1700, 1.2, "band") * np.exp(-k / 0.012))
    c = chime((48, 55, 60, 64), 0.05, 0.14, ((1, 1), (2, 0.5), (3, 0.3), (4, 0.15)))[: len(t)]
    y[: len(c)] += 0.7 * c * (np.arange(len(c)) / R > 0.0)
    return y


# ----------------------------------------------------------------- knight ---
def knight_sight():
    v = voice(0.8, [(0, 78), (0.2, 108), (0.6, 92), (1, 60)], [(0, scale(OH, 0.85)), (0.35, scale(AH, 0.85)), (1, scale(ER, 0.8))], 0.85, 0.3)
    t = np.arange(len(v)) / R
    return room(v + 0.5 * svf(np.roll(v, int(R * 0.004)), 420, 5, "band") + 0.12 * metal(t, 610, 0.12), 0.35)     # inside a helmet


def swing():
    t = T(0.32)
    return svf(noise(len(t)), curve(t, (0, 500), (0.13, 2500), (0.3, 600)), 2.4, "band") * np.sin(np.pi * np.minimum(1, t / 0.3)) ** 2 + 0.05 * metal(t, 2100, 0.12)


def clang():
    t = T(0.6)
    return room(metal(t, 730, 0.16) + svf(noise(len(t)), 2700, 1, "band") * np.exp(-t / 0.008) + 0.7 * osc(curve(t, (0, 170), (0.1, 70))) * env(t, 0.001, 0.05), 0.2)[: len(t)]


def knight_pain():
    v = voice(0.4, [(0, 118), (0.2, 142), (1, 82)], [(0, scale(AH, 0.85)), (1, scale(UH, 0.85))], 0.8, 0.3, [(0, 0), (0.05, 1), (0.5, 0.7), (1, 0)])
    return v + 0.3 * metal(np.arange(len(v)) / R, 880, 0.08)


def knight_death():
    t = T(1.3)
    v = voice(0.85, [(0, 125), (0.15, 135), (1, 48)], [(0, scale(AH, 0.82)), (0.6, scale(OH, 0.8)), (1, scale(UH, 0.75))], 0.9, 0.35)
    y = np.zeros(len(t))
    y[: len(v)] = v
    for at, f, g in ((0.62, 330, 1), (0.71, 520, 0.6), (0.8, 410, 0.7), (0.93, 690, 0.35), (1.01, 560, 0.2)):   # armour hits the floor
        k = np.maximum(0, t - at)
        y += (t >= at) * g * 0.55 * (metal(k, f, 0.09) + svf(noise(len(t)), 1300, 1, "band") * np.exp(-k / 0.014))
    return room(y, 0.25)[: int(1.35 * R)]


def clank():
    t = T(0.15)
    return metal(t, 540, 0.03) * np.exp(-t / 0.03) * 0.7 + svf(noise(len(t)), 900, 1) * env(t, 0.001, 0.02) + 0.6 * osc(curve(t, (0, 120), (0.1, 60))) * env(t, 0.002, 0.03)


# ---------------------------------------------------------------- warlock ---
def spectral(v, f=31, depth=0.6, up=1.335):
    """two detuned, ring-modulated copies: not quite one voice"""
    t = np.arange(len(v)) / R
    u = np.interp(np.arange(len(v)) * up, np.arange(len(v)), v, right=0)
    return norm(v * (1 - depth * 0.5 * (1 + np.sin(2 * np.pi * f * t))) + 0.55 * u)


def warlock_sight():
    v = voice(0.95, [(0, 150), (0.3, 118), (0.7, 175), (1, 105)], [(0, EE), (0.35, AH), (0.7, OH), (1, EE)], 0.35, 0.9, [(0, 0), (0.2, 0.8), (0.65, 1), (1, 0)])
    return room(spectral(v), 0.5, 1.6)


def warlock_pain():
    return spectral(voice(0.38, [(0, 240), (0.2, 300), (1, 170)], [(0, EE), (0.5, AH), (1, ER)], 0.5, 0.7, [(0, 0), (0.05, 1), (0.5, 0.7), (1, 0)]), 43)


def warlock_death():
    v = voice(1.15, [(0, 290), (0.1, 330), (0.6, 150), (1, 55)], [(0, AH), (0.4, EE), (1, OH)], 0.5, 0.8, [(0, 0), (0.04, 1), (0.5, 0.75), (1, 0)])
    return room(spectral(v, 23, 0.8), 0.45, 1.5)[: int(1.35 * R)]


def charge():
    t = T(0.62)
    f = curve(t, (0, 130), (0.6, 620))
    y = osc(f) * (0.6 + 0.4 * osc(curve(t, (0, 14), (0.6, 46)))) + 0.5 * osc(f * 1.503) + 0.4 * svf(noise(len(t)), f * 3, 5, "band")
    return y * curve(t, (0, 0), (0.45, 1), (0.6, 0.7), (0.62, 0))


def cast():
    t = T(0.55)
    f = curve(t, (0, 900), (0.08, 420), (0.5, 110))
    fm = osc(f + 260 * np.exp(-t / 0.12) * osc(f * 1.41))
    return room(drive((fm + 0.8 * svf(noise(len(t)), f * 3, 1.6, "band")) * env(t, 0.004, 0.14), 1.6), 0.3)[: int(0.67 * R)]


def bolt_hit():
    t = T(0.55)
    f = curve(t, (0, 520), (0.12, 160), (0.5, 60))
    return drive(osc(f + 340 * np.exp(-t / 0.07) * osc(f * 2.76)) * env(t, 0.001, 0.1) + 1.2 * svf(noise(len(t)), f * 5, 1.2) * env(t, 0.001, 0.07), 1.8)


# ------------------------------------- loops: circular, so they are seamless ---
def ring(n, r, lo, hi, tilt=0.0):
    """periodic noise between lo and hi Hz"""
    f = np.fft.rfftfreq(n, 1 / r)
    a = 1 / np.sqrt(1 + (f / hi) ** 6) * (f / (f + lo)) * (np.maximum(f, 1) ** -tilt)
    return norm(np.fft.irfft(np.fft.rfft(noise(n)) * a, n))


def wobble(n, cycles):
    """slow periodic 0..1"""
    u = np.arange(n) / n * 2 * np.pi
    y = sum(np.sin(u * c + rng.random() * 6.3) / (1 + i * 0.5) for i, c in enumerate(cycles))
    return 0.5 + 0.5 * y / abs(y).max()


def splat(y, at, s):
    np.add.at(y, (at + np.arange(len(s))) % len(y), s)


def fire(n=32768, r=C0):
    y = 0.42 * ring(n, r, 60, 420, 0.4) * (0.5 + 0.5 * wobble(n, (3, 7, 11))) + 0.09 * ring(n, r, 900, 5000)
    for _ in range(34):
        m = int(r * (0.002 + 0.006 * rng.random()))
        splat(y, rng.integers(n), noise(m) * np.exp(-np.arange(m) / m * 4) * 0.33 * rng.random() ** 2.0)
    return y


def lava(n=32768, r=C0 / 2):
    y = 0.6 * ring(n, r, 20, 130, 0.5) * (0.6 + 0.4 * wobble(n, (2, 3, 5))) + 0.05 * ring(n, r, 500, 2500)
    for _ in range(17):                                                   # bubbles: rising blips
        d = 0.05 + 0.13 * rng.random()
        t = np.arange(int(d * r)) / r
        f = (70 + 150 * rng.random()) * (1 + 1.3 * t / d)
        splat(y, rng.integers(n), np.sin(2 * np.pi * np.cumsum(f) / r) * np.sin(np.pi * t / d) ** 2 * (0.25 + 0.4 * rng.random()))
    return y


def wind(n=32768, r=C0 / 2):
    k = wobble(n, (1, 2, 3))
    return 0.8 * ring(n, r, 60, 240, 0.3) * (0.4 + 0.6 * k) + 0.5 * ring(n, r, 380, 620) * k ** 2 + 0.2 * ring(n, r, 700, 1100) * wobble(n, (1, 3, 4)) ** 3


# name: (function, peak level 0..1, loop octave shift or None)
SOUNDS = {
    "shotgun": (shotgun, 1.0), "launcher": (launcher, 0.95), "explosion": (explosion, 1.0), "noammo": (noammo, 0.5),
    "ricochet": (ricochet, 0.5), "flesh": (flesh, 0.7),
    "pain": (pain, 0.85), "death": (death, 0.95), "jump": (jump, 0.5), "land": (land, 0.6), "step": (step, 0.32), "sizzle": (sizzle, 0.7),
    "health": (health, 0.5), "ammo": (ammo, 0.6), "weapon": (weapon, 0.75),
    "knight_sight": (knight_sight, 0.95), "swing": (swing, 0.75), "clang": (clang, 0.8), "knight_pain": (knight_pain, 0.85),
    "knight_death": (knight_death, 0.95), "clank": (clank, 0.5),
    "warlock_sight": (warlock_sight, 0.9), "warlock_pain": (warlock_pain, 0.85), "warlock_death": (warlock_death, 0.95),
    "charge": (charge, 0.6), "cast": (cast, 0.85), "bolt_hit": (bolt_hit, 0.8),
    "fire": (fire, 0.8, 0), "lava": (lava, 0.9, -12), "wind": (wind, 0.6, -12),
}


def build():
    out = {}
    for name, spec in SOUNDS.items():
        fn, peak = spec[:2]
        loop = spec[2] if len(spec) > 2 else None
        y = fn()
        if loop is None:
            y = y - np.mean(y)
            edge = min(len(y) // 8, int(0.02 * R))
            y[-edge:] *= np.linspace(1, 0, edge)
            y[:24] *= np.linspace(0, 1, 24)
            y = norm(y)
            last = np.nonzero(abs(y) > 0.004)[0][-1] + 1
            y = y[:last]
            bits = next((b for b in (13, 14, 15) if len(y) <= 0.78 * (1 << b)), None)
            assert bits, f"{name}: {len(y) / R:.2f}s is too long"
        else:
            bits = 15
            assert len(y) == 1 << bits
            y = norm(y)
        y = y * peak
        code = np.round(np.sign(y) * np.sqrt(abs(y)) * 127).astype(int) + 128
        out[name] = (bits, loop, code, y)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", help="write every sound, one after the other, to this wav")
    a = ap.parse_args()
    snd = build()
    path = os.path.join(ROOT, "carts", "quake-lab.p64", "sounds.lua")
    with open(path, "w") as f:
        f.write('--[[pod_format="raw"]]\n-- GENERATED by tools/quake-lab/gen_sounds.py - do not edit.\n')
        f.write("-- {name, wavetable bits, loop tuning (semitones) or false, samples (8 bit, companded)}\nSOUNDS={\n")
        for name, (bits, loop, code, _) in snd.items():
            f.write('{"%s",%d,%s,%d,"%s"},\n' % (name, bits, "false" if loop is None else loop, len(code), bytes(code.tolist()).hex()))
        f.write("}\n")
    print(f"{len(snd)} sounds, {sum(len(s[2]) for s in snd.values()) / 1024:.0f}k samples, {os.path.getsize(path) / 1024:.0f} KB")
    if a.preview:
        parts = []
        for name, (bits, loop, code, y) in snd.items():
            if loop is not None:
                y = np.interp(np.arange(0, len(y), C0 * 2 ** (loop / 12) / R), np.arange(len(y)), y)
            parts += [y, np.zeros(int(0.35 * R))]
        w = wave.open(a.preview, "wb")
        w.setparams((1, 2, int(R), 0, "NONE", ""))
        w.writeframes((np.concatenate(parts) * 30000).astype("<i2").tobytes())


if __name__ == "__main__":
    main()
