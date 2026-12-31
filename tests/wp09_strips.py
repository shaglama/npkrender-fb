#!/usr/bin/env python3
"""WP-09 (AT-FB-11): outlines as strips of coverage, next to the same sum of areas in floating point, for lines and curves, both rules, and shapes that go far beyond the clip; what the sum is worth, by
counting 64 x 64 points in every pixel; and numbers that are too large for anything."""

import math
from pathlib import Path
import random
import struct

import suite            # says where numpy is
import numpy as np

from reference import CLOSE, CUBIC, LINE, MOVE, QUAD, Shape, by_rule, lines, summed
from suite import Program, spread

program = Program(Path(__file__).with_suffix(".npk"))
rng = random.Random(9)


def packed(path: Shape) -> bytes:
    values = [v for command, *points in path for v in (command, *(round(64 * p) if abs(p) < 1e15 else int(p) for p in points))]
    return struct.pack(f"<{len(values)}q", *values)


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

# --- Parts that lie over each other are said to
def overlaps(seed: int) -> tuple[int, int, float, int]:
    """What isn't said to have any is what the same sum says of 256 parts of every pixel. Small shapes, whose parts are thinner than a pixel. Only where two parts smaller than one go around it in opposite directions
    nothing shows that"""
    global rng
    rng = random.Random(seed)
    paths = []
    for _ in range(60):
        x, y, reach = rng.uniform(4, 28), rng.uniform(4, 28), rng.choice((0.7, 2, 6, 15))
        path = [(MOVE, x, y)]
        for _ in range(rng.randrange(2, 6)):
            kind = rng.choice((LINE, LINE, QUAD, CUBIC))
            path.append((kind, *(v + rng.uniform(-reach, reach) * rng.choice((1, 1, 0.1)) for _ in range({LINE: 1, QUAD: 2, CUBIC: 3}[kind]) for v in (x, y))))
        paths.append(path + [(CLOSE,)])
    clip, most, said, missed = (0, 0, 32, 32), 0.0, 0, 0
    for i, (path, (good, _, _, some, data)) in enumerate(zip(paths, program.batch([], [(i & 1, *clip, 0, packed(p)) for i, p in enumerate(paths)]))):
        assert good
        said += some
        if not some:
            mask = np.frombuffer(data, np.uint8, 1024).reshape(32, 32)
            fine = by_rule(summed([8 * p for p in lines(path)], 0, 0, 256, 256), i & 1).reshape(32, 8, 32, 8).mean(axis=(1, 3))
            off = np.abs(mask - fine)
            missed += int((off > 12).any())
            assert (off > 12).sum() <= 3, (path, i & 1, off.max())
            most = max(most, float(off[off <= 12].max()))
    return said, len(paths), most, missed


crossed = spread(overlaps, list(range(24)))
assert sum(r[3] for r in crossed) <= 0.05 * sum(r[1] for r in crossed), crossed
around = [(32 + 20.2 * math.cos(a), 30 + 20.2 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 60)[:-1]]
simple = [[(MOVE, *around[0]), *((LINE, *p) for p in around[1::k]), (CLOSE,)] for k in (1, 7, 20)]
simple += [[(MOVE, 5, 5), (LINE, 5.4, 5), (LINE, 5.4, 50), (LINE, 5, 50)], [(MOVE, 9, 9), (LINE, 9, 40), (LINE, 40, 40), (LINE, 40, 9), (CLOSE,), (MOVE, 12, 12), (LINE, 30, 12), (LINE, 30, 30), (LINE, 12, 30)]]
assert not any(a[3] for a in program.batch([], [(2, *CLIP, 0, packed(p)) for p in simple]))         # nothing is drawn finer for nothing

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
      f"{true:.1f} of what 4096 points in each pixel say; {sum(r[0] for r in crossed)} of {sum(r[1] for r in crossed)} small ones have parts over each other, and but for {sum(r[3] for r in crossed)} the others are within {max(r[2] for r in crossed):.1f}; {len(cases) + exact} of any size end")
