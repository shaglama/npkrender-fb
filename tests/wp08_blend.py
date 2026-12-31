#!/usr/bin/env python3
"""WP-08 (AT-FB-09, 10): rows of pixels. Blending is compared with the rounded quotient for every pair of bytes, four pixels at a time with one at a time in rows of every length and beginning, text with
light that is mixed in floating point by the curve of sRGB, the blend modes with the formulas of CSS, and gradients with theirs."""

import math
from pathlib import Path
import random
import struct

import suite            # says where numpy is
import numpy as np

from scene import BLENDS
from suite import Program

program = Program(Path(__file__).with_suffix(".npk"))
rng = random.Random(8)
nprng = np.random.default_rng(8)
WHAT = {n: i + 1 for i, n in enumerate(("solid", "cover", "over", "scaled", "covered", "keep", "text", "lcd", "mask", "mode", "fill", "copy"))}


def rows(jobs: list[tuple], both: bool = True) -> list[np.ndarray]:
    """Each: what to do, the row, other pixels, coverage, a colour, and a mode"""
    cases = []
    for what, d, s, cov, value, mode in jobs:
        n = len(d)
        s = np.zeros(n, np.uint32) if s is None else s
        cov = np.zeros(n, np.uint8) if cov is None else cov
        cases.append((WHAT[what], n, int(value), int(mode), d.astype("<u4").tobytes() + s.astype("<u4").tobytes() + cov.astype(np.uint8).tobytes()))
    return [np.frombuffer(data, dtype="<u4") for *_, data in program.batch([], cases, both=both)]


split = lambda w: np.stack([w >> k & 255 for k in (24, 16, 8, 0)], axis=-1).astype(np.int64)       # alpha, red, green, blue
joined = lambda v: (v[..., 0] << 24 | v[..., 1] << 16 | v[..., 2] << 8 | v[..., 3]).astype(np.uint32)
rounded = lambda x: (2 * x + 255) // 510                    # x / 255. No product of whole numbers is just between two
over = lambda d, s: s + rounded(d * (255 - s[..., :1]))
times = lambda c, m: rounded(c * np.asarray(m)[..., None])


def premultiplied(n: int, opaque: float = 0.3) -> np.ndarray:
    a = np.where(nprng.random(n) < opaque, 255, nprng.integers(0, 256, n))
    c = nprng.integers(0, 256, (n, 3)) * a[:, None] // 255
    edge = nprng.random(n) < 0.2
    c[edge] = np.where(nprng.random((edge.sum(), 3)) < 0.5, a[edge][:, None], 0)
    return joined(np.concatenate([a[:, None], c], axis=1))


# --- Every pair of bytes, for some alphas
count = 0
jobs, wants = [], []
for a in (0, 1, 2, 64, 127, 128, 129, 200, 254, 255):
    s = np.arange(a + 1)
    d = np.arange(256)
    ss, dd = (m.ravel() for m in np.meshgrid(s, d))
    source = joined(np.stack([np.full_like(ss, a), ss, ss[::-1], ss], axis=-1))
    below = joined(np.stack([np.full_like(dd, 255), dd, dd, dd[::-1]], axis=-1))
    jobs.append(("over", below, source, None, 0, 0))
    wants.append(joined(over(split(below), split(source))))
for (_, d, s, *_), got, want in zip(jobs, rows(jobs), wants):
    assert (got == want).all(), [hex(int(v[np.flatnonzero(got != want)[0]])) for v in (d, s, got, want)]
    count += len(d)

# --- All kinds of rows, of every length and beginning at every place of four
jobs, wants = [], []
for n in range(36):
    for start in range(4):
        d, s = premultiplied(n + start)[start:], premultiplied(n + start)[start:]
        cov = nprng.choice([0, 255, 1, 128, 254, 77], n).astype(np.uint8)
        c = int(premultiplied(1, 0.1)[0])
        m = rng.choice((0, 1, 100, 254, 255))
        D, X, C = split(d), split(s), split(np.array([c]))
        for what, value, want in (("solid", c, over(D, C)), ("cover", c, over(D, times(C, cov))), ("over", 0, over(D, X)), ("scaled", m, over(D, times(X, np.full(n, m)))),
                                  ("covered", 0, over(D, times(X, cov))), ("keep", 0, rounded(X * (255 - cov[:, None].astype(int)) + D * cov[:, None].astype(int))),
                                  ("mask", 0, times(D, X[:, 0])), ("fill", c, np.repeat(C, n, axis=0)), ("copy", 0, X)):
            jobs.append((what, d, s, cov, value, 0))
            wants.append(joined(want))
        lum = (X[:, 1] * 13933 + X[:, 2] * 46871 + X[:, 3] * 4732 + 32768) >> 16
        jobs.append(("mask", d, s, cov, 0, 1))
        wants.append(joined(times(D, lum)))
for job, got, want in zip(jobs, rows(jobs), wants):
    assert (got == want).all(), (job, got, want)
    count += len(want)

# --- Text
light = lambda v: np.where(v / 255 <= 0.04045, v / 255 / 12.92, ((v / 255 + 0.055) / 1.055) ** 2.4)
code = lambda x: 255 * np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.maximum(x, 1e-12) ** (1 / 2.4) - 0.055)
pairs = [(0xFFFFFFFF, 0xFF000000), (0xFF000000, 0xFFFFFFFF)] + [(0xFF000000 | rng.getrandbits(24), 0xFF000000 | rng.getrandbits(24)) for _ in range(64)] + \
        [(rng.randrange(1, 255) << 24 | rng.getrandbits(24), 0xFF000000 | rng.getrandbits(24)) for _ in range(20)]
worst = 0.0
for ink, paper in pairs:
    cov = np.concatenate([np.arange(256)] * 3)          # the second time from what is remembered
    d = np.full(768, paper, np.uint32)
    lcd = nprng.integers(0, 256, (768, 3))
    lcd[:4] = [0] * 3, [255] * 3, [1, 2, 3], [255, 0, 255]
    mixed = d.copy()                                    # no two neighbours alike
    mixed[::2] = 0xFF000000 | nprng.integers(0, 1 << 24, 384).astype(np.uint32)
    plain, other, stripes = rows([("text", d, None, cov, ink, 1), ("text", mixed, None, cov, ink, 1), ("lcd", d, lcd[:, 0] << 16 | lcd[:, 1] << 8 | lcd[:, 2], None, ink, 0)])
    fg, alpha = split(np.array([ink]))[:, 1:], (ink >> 24) / 255
    for got, back, k in (plain, d, cov[:, None]), (other, mixed, cov[:, None]), (stripes, d, lcd):
        want = code(light(split(back)[:, 1:]) * (1 - k * alpha / 255) + light(fg) * k * alpha / 255)
        off = np.abs(split(got)[:, 1:] - want)
        off[np.broadcast_to(k == 0, off.shape)] = 0     # not touched
        worst = max(worst, float(off.max()))
        assert (split(got)[:, 0] == 255).all()
    assert (plain[:256] == plain[256:512]).all() and (plain[1::2] == other[1::2]).all()
assert worst <= 1, worst
# On what isn't opaque text is a colour like any other, and so it is where that is asked for
d, cov = premultiplied(400, 0), nprng.integers(0, 256, 400).astype(np.uint8)
d = np.where(d >> 24 == 255, 0, d).astype(np.uint32)
for ink in 0xFF3050A0, 0x80FFFFFF:
    k = rounded(cov.astype(int) * (ink >> 24))
    want = joined(over(split(d), times(split(np.array([ink | 0xFF000000])), k)))
    assert (rows([("text", d, None, cov, ink, 0)])[0] == want).all()
    a = rows([("text", d, None, cov, ink, 1)])[0]
    assert (a == want).all(), (a, want)


# --- Blend modes, as CSS says them
def blend(mode: str, cb: np.ndarray, cs: np.ndarray) -> np.ndarray:
    lum = lambda c: (c @ np.array([0.3, 0.59, 0.11]))[..., None]
    sat = lambda c: c.max(axis=-1, keepdims=True) - c.min(axis=-1, keepdims=True)
    hard = lambda a, b: np.where(a <= 0.5, 2 * a * b, 1 - 2 * (1 - a) * (1 - b))

    def with_lum(c, l):
        c = c + l - lum(c)
        l, n, x = lum(c), c.min(axis=-1, keepdims=True), c.max(axis=-1, keepdims=True)
        c = np.where(n < 0, l + (c - l) * l / np.where(n < 0, l - n, 1), c)
        return np.where(x > 1, l + (c - l) * (1 - l) / np.where(x > 1, x - l, 1), c)

    def with_sat(c, s):
        w = sat(c)
        return np.where(w > 0, (c - c.min(axis=-1, keepdims=True)) * s / np.where(w > 0, w, 1), 0)

    with np.errstate(divide="ignore", invalid="ignore"):
        return {"Multiply": lambda: cb * cs, "Screen": lambda: cb + cs - cb * cs, "Overlay": lambda: hard(cb, cs), "HardLight": lambda: hard(cs, cb), "Darken": lambda: np.minimum(cb, cs),
                "Lighten": lambda: np.maximum(cb, cs), "ColorDodge": lambda: np.where(cb == 0, 0, np.where(cs >= 1, 1, np.minimum(1, cb / np.where(cs < 1, 1 - cs, 1)))),
                "ColorBurn": lambda: np.where(cb >= 1, 1, np.where(cs <= 0, 0, 1 - np.minimum(1, (1 - cb) / np.where(cs > 0, cs, 1)))),
                "SoftLight": lambda: np.where(cs <= 0.5, cb - (1 - 2 * cs) * cb * (1 - cb), cb + (2 * cs - 1) * (np.where(cb <= 0.25, ((16 * cb - 12) * cb + 4) * cb, np.sqrt(cb)) - cb)),
                "Difference": lambda: np.abs(cb - cs), "Exclusion": lambda: cb + cs - 2 * cb * cs, "Hue": lambda: with_lum(with_sat(cs, sat(cb)), lum(cb)),
                "Saturation": lambda: with_lum(with_sat(cb, sat(cs)), lum(cb)), "Color": lambda: with_lum(cs, lum(cb)), "Luminosity": lambda: with_lum(cb, lum(cs))}[mode]()


modes = {}
for i, mode in enumerate(BLENDS):
    d, s = premultiplied(60000), premultiplied(60000)
    [got] = rows([("mode", d, s, None, 255, i)])
    D, X, G = split(d) / 255, split(s) / 255, split(got).astype(float)
    ab, a_s, cb, cs = D[:, :1], X[:, :1], D[:, 1:], X[:, 1:]
    if mode == "SrcOver":
        assert (got == joined(over(split(d), split(s)))).all()
        continue
    if mode == "Plus":
        want = np.minimum(np.concatenate([ab + a_s, cb + cs], axis=1), 1) * 255
    else:
        straight = lambda c, a: np.where(a > 0, c / np.where(a > 0, a, 1), 0)
        mixed = blend(mode, straight(cb, ab), straight(cs, a_s))
        want = np.concatenate([a_s + ab - a_s * ab, cs * (1 - ab) + cb * (1 - a_s) + a_s * ab * mixed], axis=1) * 255
    off = np.abs(G - want)
    assert (split(got)[:, 1:] <= split(got)[:, :1]).all() or mode == "Plus"
    # Where a formula jumps, a rounding decides: a colour that is black or white in only one of both
    modes[mode] = float(np.quantile(off, 0.9999)), float(off.max())
    assert modes[mode][0] <= 1.6, (mode, modes[mode])
    [half] = rows([("mode", d[:500], s[:500], None, 100, i)])
    assert (half == rows([("mode", d[:500], joined(times(split(s[:500]), np.full(500, 100))), None, 255, i)])[0]).all()

# --- Ramps
worst_ramp = 0.0
for _ in range(300):
    offsets = sorted(rng.choice((0, 65536, 32768, rng.randrange(65537), rng.randrange(65537))) for _ in range(rng.choice((1, 2, 3, 6))))
    colors = [rng.choice((255, 255, 0, rng.randrange(256))) << 24 | rng.getrandbits(24) for _ in offsets]
    for straight in 0, 1:
        [(good, _, _, _, data)] = program.batch([], [(20, straight, b"".join(struct.pack("<2q", o, c) for o, c in zip(offsets, colors)))], both=True)
        assert good
        got = split(np.frombuffer(data, dtype="<u4")).astype(float)
        c = split(np.array(colors)) / 255
        if not straight:
            c = np.concatenate([c[:, :1], c[:, 1:] * c[:, :1]], axis=1)
        want = []
        for i in range(1024):
            t = (i + 0.5) * 64
            k = sum(o <= t for o in offsets)
            if k in (0, len(offsets)):
                want.append(c[max(k - 1, 0)])
            else:
                f = (t - offsets[k - 1]) / (offsets[k] - offsets[k - 1])
                want.append(c[k - 1] * (1 - f) + c[k] * f)
        want = np.array(want)
        if straight:
            want = np.concatenate([want[:, :1], want[:, 1:] * want[:, :1]], axis=1)
        worst_ramp = max(worst_ramp, float(np.abs(got - want * 255).max()))
assert worst_ramp <= 1, worst_ramp
assert program.batch([], [(20, 0, b"")])[0][0] == 0 and program.batch([], [(20, 0, struct.pack("<4q", 5, 0, 4, 0))])[0][0] == 0

# --- Angles
points = [(rng.choice((0, 1, -1, rng.gauss(0, 1), rng.uniform(-1, 1))) * 10.0 ** rng.randrange(0, 18), rng.choice((0, 1, -1, rng.gauss(0, 1))) * 10.0 ** rng.randrange(0, 18)) for _ in range(30000)]
points = [(int(y), int(x)) for y, x in points]
[(*_, data)] = program.batch([], [(22, b"".join(struct.pack("<2q", *p) for p in points))], both=True)
worst_angle = 0.0
for (y, x), v in zip(points, struct.unpack(f"<{len(points)}q", data)):
    want = math.atan2(y, x) / (2 * math.pi) % 1
    off = abs(v / 2**32 - want)
    worst_angle = max(worst_angle, min(off, 1 - off))
assert worst_angle < 2.5e-6, worst_angle


# --- Gradients: the entry of the ramp at each pixel
def wanted(kind: int, x: np.ndarray, y: np.ndarray, fx: float, fr: float) -> np.ndarray:
    if kind == 0:
        return x
    if kind == 2:
        return np.arctan2(y, x) / (2 * np.pi) % 1
    if fx == fr == 0:
        return np.hypot(x, y)
    a, b, c = fx * fx - (1 - fr) ** 2, fr * (1 - fr) - (x - fx) * fx, (x - fx) ** 2 + y * y - fr * fr
    with np.errstate(divide="ignore", invalid="ignore"):
        if a == 0:
            t = c / (2 * b)
            return np.where(fr + t * (1 - fr) >= 0, t, np.nan)
        root = np.sqrt(b * b - a * c)
        t1, t2 = np.maximum((b + root) / a, (b - root) / a), np.minimum((b + root) / a, (b - root) / a)
        return np.where(fr + t1 * (1 - fr) >= 0, t1, np.where(fr + t2 * (1 - fr) >= 0, t2, np.nan))


jobs, given = [], []
for _ in range(3000):
    kind, extend = rng.randrange(3), rng.randrange(3)
    size, turn = rng.choice((5, 40, 300, 4000)) * rng.uniform(0.5, 1), rng.uniform(0, 6.3)
    m = [math.cos(turn) / size, math.sin(turn) / size, -math.sin(turn) / size * rng.uniform(0.5, 2), math.cos(turn) / size]        # xx, xy, yx, yy
    x0, y0 = rng.randrange(-100, 4000), rng.randrange(-100, 4000)
    near = x0 + rng.uniform(-size, size), y0 + rng.uniform(-size, size)
    dx, dy = -(m[0] * near[0] + m[2] * near[1]), -(m[1] * near[0] + m[3] * near[1])
    fx, fr = (0, 0) if kind != 1 or rng.random() < 0.4 else (round(rng.choice((0.5, -0.9, 0.99, 1.5, 0, 1)) * 65536), round(rng.choice((0, 0, 0.2, 0.7)) * 65536))
    fixed = [round(v * 2**32) for v in (m[0], m[2], dx, m[1], m[3], dy)]
    jobs.append((21, 16, 16, x0, y0, struct.pack("<12q", kind, extend, 0, 0, *fixed, fx, fr)))
    given.append((kind, extend, [v / 2**32 for v in fixed], x0, y0, fx / 65536, fr / 65536))
same = near_ones = 0
for (kind, extend, (xx, yx, dx, xy, yy, dy), x0, y0, fx, fr), (good, _, _, _, data) in zip(given, program.batch([], jobs, both=True)):
    assert good
    got = np.frombuffer(data, dtype="<u4").reshape(16, 16).astype(int) - 1           # -1 for none
    X, Y = np.meshgrid(x0 + np.arange(16) + 0.5, y0 + np.arange(16) + 0.5)
    t = wanted(kind, xx * X + yx * Y + dx, xy * X + yy * Y + dy, fx, fr)
    none = np.isnan(t)
    t = np.where(none, 0, t)
    u = np.clip(t, 0, 1) if extend == 0 else t % 1 if extend == 1 else 1 - np.abs(t % 2 - 1)
    want = np.where(none, -1, np.minimum(np.floor(u * 1024), 1023)).astype(int)
    off = np.abs(got - want)
    if extend == 1 or kind == 2:
        off = np.where(none, off, np.minimum(off, 1024 - off))
    # At the edge of a cone t changes without end
    steep = np.abs(np.gradient(t, axis=1)) + np.abs(np.gradient(t, axis=0)) > 0.3
    edge = none | np.roll(none, 1, 0) | np.roll(none, -1, 0) | np.roll(none, 1, 1) | np.roll(none, -1, 1) if none.any() else none
    bad = (off > 1) & ~steep & ~edge
    assert not bad.any(), (kind, extend, fx, fr, got[bad][:4], want[bad][:4], t[bad][:4])
    same += int((off == 0).sum())
    near_ones += int((off == 1).sum())
assert near_ones < 0.02 * same
for bad in [1 << 41, 0, 0, 0, 0, 0, 0, 0], [0, 0, 1 << 60, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 1 << 23, 0], [0, 0, 0, 0, 0, 0, 0, -1]:
    assert program.batch([], [(21, 1, 1, 0, 0, struct.pack("<12q", 0, 0, 0, 0, *bad))])[0][0] == 0
for level in "O0", "O2":
    program.run(level=level)
program.no_floats()
program.prove("proof_rows", "proof_modes", "proof_gradients", domains="interval")
print(f"WP-08 PASS: {count} pixels are blended exactly, text is within {worst:.2f} of 255 of light that is mixed exactly, {len(modes)} blend modes within {max(v[0] for v in modes.values()):.2f} but for one "
      f"in 10,000, ramps within {worst_ramp:.2f}, angles within {worst_angle * 1e6:.1f} parts of a million, and {same + near_ones} pixels of gradients take the right entry or, {near_ones} times, the next one")
