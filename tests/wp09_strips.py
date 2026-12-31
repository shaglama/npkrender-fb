#!/usr/bin/env python3
"""WP-09 (AT-FB-11): outlines as strips of coverage, next to the same sum of areas in floating point, for lines and curves, both rules, and shapes that go far beyond the clip; what the sum is worth, by
counting 64 x 64 points in every pixel; and numbers that are too large for anything."""

import math
from pathlib import Path
import random
import struct

import suite            # says where numpy is
import numpy as np

from suite import Program, spread

program = Program(Path(__file__).with_suffix(".npk"))
rng = random.Random(9)
MOVE, LINE, QUAD, CLOSE, CUBIC = range(5)
Shape = list[tuple]             # commands with their points, in pixels


def packed(path: Shape) -> bytes:
    values = [v for command, *points in path for v in (command, *(round(64 * p) if abs(p) < 1e15 else int(p) for p in points))]
    return struct.pack(f"<{len(values)}q", *values)


def lines(path: Shape) -> list[np.ndarray]:
    """Closed polygons with many corners on every curve, from the points as they are packed"""
    out, points = [], []
    q = lambda v: max(-262144, min(262144, round(64 * v) / 64))
    for command, *p in path:
        p = [(q(p[i]), q(p[i + 1])) for i in range(0, len(p), 2)]
        if command == MOVE:
            out.append(points)
            points = [p[0]]
        elif command == CLOSE:
            points.append(points[0])
        elif command == LINE:
            points.append(p[0])
        else:
            a, *rest = (np.array(v) for v in (points[-1], *p))
            around = [a, *rest]
            bend = max(np.abs(u - 2 * v + w).sum() for u, v, w in zip(around, around[1:], around[2:]))
            t = np.linspace(0, 1, 2 + int(min(6000, 25 * math.sqrt(bend))))[1:, None]       # within 1/800 of a pixel
            curve = (1 - t) ** 2 * a + 2 * t * (1 - t) * rest[0] + t * t * rest[1] if command == QUAD else \
                (1 - t) ** 3 * a + 3 * t * (1 - t) ** 2 * rest[0] + 3 * t * t * (1 - t) * rest[1] + t ** 3 * rest[2]
            points += [tuple(v) for v in curve]
    out.append(points)
    return [np.array(v + [v[0]], dtype=float) for v in out if len(v) > 1]


def summed(polygons: list[np.ndarray], x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
    """The sum of the signed areas to the right of every line in every pixel"""
    w, h = x1 - x0, y1 - y0
    total = np.zeros((h, w + 1))
    for p in polygons:
        a, b = p[:-1] - (x0, y0), p[1:] - (x0, y0)
        seen = (a[:, 1] != b[:, 1]) & (np.maximum(a[:, 1], b[:, 1]) > 0) & (np.minimum(a[:, 1], b[:, 1]) < h) & (np.minimum(a[:, 0], b[:, 0]) < w)
        for (ax, ay), (bx, by) in zip(a[seen], b[seen]):
            slope = (bx - ax) / (by - ay)
            sign = 1 if by > ay else -1
            top, bottom = max(min(ay, by), 0), min(max(ay, by), h)
            rows = np.arange(math.floor(top), math.ceil(bottom))
            u, v = np.maximum(rows, top), np.minimum(rows + 1, bottom)
            for row, s, t in zip(rows, u, v):
                # Every column that the part of the line in this row goes through
                xs, xt = ax + (s - ay) * slope, ax + (t - ay) * slope
                low, high = min(xs, xt), max(xs, xt)
                columns = np.arange(max(math.floor(low), 0), min(math.floor(high) + 1, w))
                if low < 0:         # what is to the left covers the whole row
                    part = 1 if high <= 0 else -low / (high - low)
                    total[row, 0] += sign * (t - s) * part
                for c in columns:
                    p0, p1 = max(low, c), min(high, c + 1)
                    height = (t - s) * ((p1 - p0) / (high - low) if high > low else 1)
                    total[row, c] += sign * height * (c + 1 - (p0 + p1) / 2)
                    total[row, c + 1] += sign * height * ((p0 + p1) / 2 - c)
    return np.cumsum(total, axis=1)[:, :w]


def by_rule(area: np.ndarray, even_odd: bool) -> np.ndarray:
    v = np.abs(area)
    return 255 * (1 - np.abs(v % 2 - 1) if even_odd else np.minimum(v, 1))


def ask(jobs: list[tuple], both: bool = True) -> list[tuple]:
    """Each: a path, whether by the even-odd rule, the clip, how far around it, and whether the strips come behind those of the last one"""
    cases = [(even_odd | behind << 2, *clip, more, packed(path)) for path, even_odd, clip, more, behind in jobs]
    out = []
    for (path, _, (x0, y0, x1, y1), more, _), (good, strips, coverage, _, data) in zip(jobs, program.batch([], cases, both=both)):
        w, h = x1 - x0 + 2 * more, y1 - y0 + 2 * more
        mask = np.frombuffer(data, np.uint8, w * h).reshape(h, w).astype(int)
        at, kinds = w * h, []
        for y in range((y0 - more) // 16 * 16, y1 + more, 16):
            for x in range((x0 - more) // 16 * 16, x1 + more, 16):
                [kind] = struct.unpack_from("<q", data, at)
                at += 8
                tile = np.zeros((16, 16), int)
                if kind:
                    tile = np.frombuffer(data, np.uint8, 256, at).reshape(16, 16).astype(int)
                    at += 256
                assert (kind == 0) == (not tile.any()) and (kind == 2) == (tile == 255).all(), (kind, tile)
                kinds.append(kind)
                ty, tx = max(y, y0 - more), max(x, x0 - more)
                part = mask[ty - y0 + more:y + 16 - y0 + more, tx - x0 + more:x + 16 - x0 + more]
                assert (tile[ty - y:ty - y + part.shape[0], tx - x:tx - x + part.shape[1]] == part).all()
        bounds = struct.unpack_from("<4q", data, at)
        assert good and at + 32 == len(data)
        ys, xs = np.nonzero(mask)
        if len(xs):
            assert bounds[0] <= xs.min() + x0 - more and bounds[2] > xs.max() + x0 - more and bounds[1] <= ys.min() + y0 - more and bounds[3] > ys.max() + y0 - more, bounds
        out.append((mask, strips, coverage, kinds))
    return out


SIZE = 64
CLIP = 0, 0, SIZE, SIZE


def some_path() -> Shape:
    reach = rng.choice((10, 60, 60, 200, 3000))
    whole = rng.random() < 0.2
    point = lambda: [v if not whole else round(v) for v in (32 + rng.uniform(-reach, reach), 32 + rng.uniform(-reach, reach))]
    path = []
    for _ in range(rng.choice((1, 1, 2, 3))):
        path.append((MOVE, *point()))
        for _ in range(rng.randrange(1, 7)):
            kind = rng.choice((LINE, LINE, QUAD, CUBIC))
            path.append((kind, *(v for _ in range({LINE: 1, QUAD: 2, CUBIC: 3}[kind]) for v in point())))
        if rng.random() < 0.5:
            path.append((CLOSE,))
            if rng.random() < 0.2:
                path += [(LINE, *point()), (LINE, *point())]
    return path


def compare(seed: int) -> tuple[float, float]:
    global rng
    rng = random.Random(seed)
    jobs = [(some_path(), i & 1, CLIP if i % 3 else (5, 7, 38, 50), 0 if i % 5 else 9, i % 4 == 3) for i in range(24)]
    worst, mean = 0.0, 0.0
    for (path, even_odd, clip, more, _), (mask, *_) in zip(jobs, ask(jobs)):
        want = by_rule(summed(lines(path), *clip), even_odd)
        got = mask[more:mask.shape[0] - more or None, more:mask.shape[1] - more or None]
        off = np.abs(got - want)
        worst, mean = max(worst, float(off.max())), max(mean, float(off.mean()))
        # Where many lines go through a pixel, what each is off by adds up
        assert off.max() < 10 and (off > 4).sum() <= 12, (path, even_odd, clip, off.max(), np.argwhere(off > 4)[:3], (off > 4).sum())
        # Beside the clip there is nothing, but for the rows that four of them bring with them
        outside = mask.copy()
        outside[more:more + got.shape[0], more:more + got.shape[1]] = 0
        assert not outside[:, :more].any() and (more == 0 or not outside[:, -more:].any() and not outside[:more - 3].any())
    return worst, mean


results = spread(compare, list(range(100)))

# --- Shapes that don't cross themselves cover what they cover
points = (np.arange(SIZE * 64) + 0.5) / 64
gx, gy = np.meshgrid(points, points)
true = 0.0
for i in range(12):
    n = rng.randrange(3, 9)
    turns = sorted(rng.uniform(0, 2 * math.pi) for _ in range(n))
    corners = [(32 + rng.uniform(8, 30) * math.cos(a), 32 + rng.uniform(8, 30) * math.sin(a)) for a in turns]
    path = [(MOVE, *corners[0]), *((LINE, *p) for p in corners[1:]), (CLOSE,)]
    [(mask, *_)] = ask([(path, False, CLIP, 0, False)])
    [p] = lines(path)
    winding = np.zeros_like(gx, dtype=int)
    for (ax, ay), (bx, by) in zip(p[:-1], p[1:]):
        if ay != by:
            crossing = (ay <= gy) != (by <= gy)
            winding += crossing * (ax + (gy - ay) * (bx - ax) / (by - ay) > gx) * (1 if by > ay else -1)
    counted = (winding != 0).reshape(SIZE, 64, SIZE, 64).mean(axis=(1, 3)) * 255
    true = max(true, float(np.abs(mask - counted).max()))
assert true < 5, true

# --- What costs little: whole rows are no pixels
big = [(MOVE, 0, 0), (LINE, 4000, 0), (LINE, 4000, 4000), (LINE, 0, 4000)]
[(good, strips, coverage, _, _)] = program.batch([], [(2, 0, 0, 1920, 1080, packed(big))])
assert good and coverage == 4 * 270 and strips == 2 * 270         # the column with the edge
circle = [(MOVE, 1000, 500), *((LINE, 500 + 500 * math.cos(a), 500 + 500 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 400)[1:-1])]
[(good, strips, coverage, _, _)] = program.batch([], [(2, 0, 0, 1920, 1080, packed(circle))])
assert good and coverage < 4 * 1000 * 8 and strips < 1100, (strips, coverage)

# --- Numbers without an end
HUGE = 1e9, -1e9, 262144, -262144, 1e17, -1e17, 0, 20.5, -20.5, 40
cases = []
for _ in range(4000):
    path = [(MOVE, *rng.choices(HUGE, k=2))]
    for _ in range(rng.randrange(1, 8)):
        kind = rng.choice((LINE, QUAD, CUBIC, CLOSE, MOVE))
        path.append((kind, *rng.choices(HUGE, k={LINE: 2, QUAD: 4, CUBIC: 6, CLOSE: 0, MOVE: 2}[kind])))
    clip = rng.choice((CLIP, (0, 0, 1, 1), (-1 << 62, -5, 1 << 62, 40), (30, 30, 20, 20), (-262144, 0, 262144, 20)))
    cases.append((2 | rng.randrange(2), *clip, packed(path)[:rng.choice((None, None, None, 24, 40))]))
answers = program.batch([], cases, both=True)
assert all(a[0] == 1 for a in answers)
exact = 0
jobs = [([(MOVE, *rng.choices(HUGE, k=2)), *((LINE, *rng.choices(HUGE, k=2)) for _ in range(rng.randrange(2, 5)))], i & 1, CLIP, 0, False) for i in range(300)]
for (path, even_odd, clip, *_), (mask, *_) in zip(jobs, ask(jobs)):
    want = by_rule(summed(lines(path), *clip), even_odd)
    assert np.abs(mask - want).max() < 6, (path, np.abs(mask - want).max())
    exact += 1
# More cells than there may be
zigzag = [(MOVE, 0, 0), *((LINE, 200000 * (i & 1), 200000 * (i >> 1 & 1)) for i in range(1, 24))]
[(good, *_)] = program.batch([], [(2, *CLIP[:2], 200000, 200000, packed(zigzag))])
assert good == 0
program.run()
program.no_floats()
print(f"WP-09 PASS: {100 * 24} outlines have the areas that they should, within {max(r[0] for r in results):.1f} of 255 in any pixel and {max(r[1] for r in results):.2f} on average, simple ones within "
      f"{true:.1f} of what 4096 points in each pixel say; {len(cases) + exact} of any size end")
