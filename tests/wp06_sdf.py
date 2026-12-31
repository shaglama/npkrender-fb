#!/usr/bin/env python3
"""WP-06, WP-07 (AT-FB-07, 08): rectangles with corners, their borders and their shadows, next to the same formulas in floating point, and what these are worth: a circle next to its true area, a shadow
next to the true integral. The table of the error function is made again from its series."""

import math
from pathlib import Path
import random
import struct

import suite            # says where numpy is
import numpy as np

from suite import Program, spread

program = Program(Path(__file__).with_suffix(".npk"))
rng = random.Random(6)
SIZE = 96
K = 15 / 8

# --- Roots and the table
numbers = [0, 1, 2, 3, 4, -1, -(1 << 63), (1 << 63) - 1, 3037000499**2, 3037000499**2 - 1, 3037000500**2 - 1 & (1 << 63) - 1]
numbers += [max(0, rng.getrandbits(rng.randrange(1, 32)) ** 2 + d) for _ in range(40000) for d in (-1, 0, 1)] + [rng.getrandbits(rng.randrange(1, 64)) for _ in range(50000)]
[(*_, data)] = program.batch([], [(0, struct.pack(f"<{len(numbers)}q", *numbers))], both=True)
assert list(struct.unpack(f"<{len(numbers)}q", data)) == [math.isqrt(max(n, 0)) for n in numbers]


def erf(x: float) -> float:
    """By its series, which has no library behind it"""
    total, term, n = 0.0, x, 0
    while abs(term) > 1e-18 * max(abs(total), 1e-300):
        total += term / (2 * n + 1)
        n += 1
        term *= -x * x / n
    return 2 / math.sqrt(math.pi) * total


table = Path(suite.ROOT / "src/kernels/sdf_shadow_q6.npk").read_text()
table = [int(v[:-3]) for v in table[table.index("ERF_LUT = [") + 11:table.index("];", table.index("ERF_LUT = ["))].replace("\n", " ").replace(" ", "").split(",")]
assert len(table) == 257 and all(abs(v - erf(i / 64) * 65536) <= 1 for i, v in enumerate(table))
FINE = np.linspace(0, 6, 60001)
FINE_ERF = np.array([math.erf(x) for x in FINE])
erfs = lambda x: np.sign(x) * np.interp(np.abs(x), FINE, FINE_ERF)


# --- The formulas
def middles(x0: int, y0: int, w: int = SIZE, h: int = SIZE) -> tuple[np.ndarray, np.ndarray]:
    return np.meshgrid(x0 + np.arange(w) + 0.5, y0 + np.arange(h) + 0.5)


def shaped(box: tuple, radii: tuple) -> tuple:
    x0, y0, x1, y1 = box
    x1, y1 = max(x0, x1), max(y0, y1)
    half = math.floor(min(x1 - x0, y1 - y0) * 32) / 64
    return (x0, y0, x1, y1), tuple(min(max(r, 0), half) for r in radii)


def distance(px: np.ndarray, py: np.ndarray, box: tuple, rx: tuple, ry: tuple) -> np.ndarray:
    """To the edge of a rectangle whose corners are quarters of ellipses, negative inside. That to an ellipse is the usual first guess, and no less than to the rectangle"""
    x0, y0, x1, y1 = box
    left, top = 2 * px < x0 + x1, 2 * py < y0 + y1
    pick = lambda r: np.where(top, np.where(left, r[0], r[1]), np.where(left, r[3], r[2]))
    a, b = pick(rx), pick(ry)
    a, b = np.where(b == 0, 0, a), np.where(a == 0, 0, b)           # a square corner
    ex, ey = np.where(left, x0 - px, px - x1), np.where(top, y0 - py, py - y1)
    qx, qy = ex + a, ey + b
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.hypot(qx / a, qy / b)
        around = np.where(a == b, np.hypot(qx, qy) - a, np.maximum((k - 1) * k / np.hypot(qx / a**2, qy / b**2), np.maximum(ex, ey)))
    return np.where((qx > 0) & (qy > 0), around, np.maximum(ex, ey))


coverage = lambda d: np.clip(0.5 - d, 0, 1) * 255


def inside_border(px: np.ndarray, py: np.ndarray, box: tuple, radii: tuple, border: tuple) -> np.ndarray:
    (x0, y0, x1, y1), radii = shaped(box, radii)
    t, r, b, l = (max(v, 0) for v in border)
    inner = x0 + l, y0 + t, x1 - r, y1 - b
    if inner[0] >= inner[2] or inner[1] >= inner[3]:
        return np.zeros_like(px)
    rx = [max(radii[i] - s, 0) for i, s in enumerate((l, r, r, l))]
    ry = [max(radii[i] - s, 0) for i, s in enumerate((t, t, b, b))]
    return coverage(distance(px, py, inner, rx, ry))


def shadow(px: np.ndarray, py: np.ndarray, box: tuple, radii: tuple, sigma: float, parts: int = 4) -> np.ndarray:
    """Four parts of the height, or very many for the true integral"""
    (x0, y0, x1, y1), radii = shaped(box, radii)
    if x0 >= x1 or y0 >= y1:
        return np.zeros_like(px)
    e = lambda d: erfs(d / (sigma * math.sqrt(2)))
    low, high = y0 - py, y1 - py
    reach = K * sigma if parts == 4 else 6 * sigma
    a, b = np.clip(-reach, low, high), np.clip(reach, low, high)
    total = 0
    for k in range(parts):
        e0, e1 = a + (b - a) * k / parts, a + (b - a) * (k + 1) / parts
        weight = e(high if k == parts - 1 else e1) - e(low if k == 0 else e0)
        y = py + (e0 + e1) / 2
        def taken(top: float, bottom: float) -> np.ndarray:
            out = 0
            for r, zone in (top, y0 + top - y), (bottom, y - y1 + bottom):
                out = np.maximum(out, r - np.sqrt(np.maximum(r * r - np.clip(zone, 0, r) ** 2, 0)))
            return out
        left, right = x0 + taken(radii[0], radii[3]), x1 - taken(radii[1], radii[2])
        total = total + weight * (e(right - px) - e(left - px)) / 4
    return np.clip(total, 0, 1) * 255


def grown(box: tuple, radii: tuple, sigma: float, dx: float, dy: float, spread: float, inset: bool) -> tuple:
    more = -spread if inset else spread
    return (box[0] + dx - more, box[1] + dy - more, box[2] + dx + more, box[3] + dy + more), tuple(r + more if r > 0 else 0 for r in radii)


sixty_fourth = lambda v: round(v * 64) / 64


def some_box() -> tuple:
    w, h = (rng.choice((1, 4, 20, 60, 200, 700)) * rng.uniform(0.02, 1) for _ in range(2))
    x, y = rng.uniform(-w, SIZE), rng.uniform(-h, SIZE)
    box = x, y, x + w, y + h
    return tuple(round(v) if rng.random() < 0.5 else sixty_fourth(v) for v in box)


def packed(kind: int, box: tuple, radii: tuple, border: tuple = (0, 0, 0, 0), last: tuple = (0, 0, 0, 0), at: tuple = (0, 0)) -> tuple:
    return kind, SIZE, SIZE, *at, struct.pack("<16q", *(round(v * 64) for v in (*box, *radii, *border, *last)))


def compared(jobs: list[tuple], both: bool = True) -> list[np.ndarray]:
    return [np.frombuffer(data, dtype=np.uint8).reshape(SIZE, SIZE).astype(float) for *_, data in program.batch([], jobs, both=both)]


def shapes(seed: int) -> tuple[float, float, float]:
    global rng
    rng = random.Random(seed)
    px, py = middles(0, 0)
    jobs = []
    for _ in range(60):
        box = some_box()
        radii = tuple(rng.choice((0, 0, 3, 8, 12.5, 40, 128, sixty_fourth(rng.uniform(0, 60)))) for _ in range(4)) if rng.random() < 0.7 else (rng.choice((2, 6, 10, 999)),) * 4
        border = tuple(rng.choice((0, 1, 2, 5.5, 12)) for _ in range(4)) if rng.random() < 0.6 else (rng.choice((1, 3, 7.25)),) * 4
        jobs.append((box, radii, border))
    # Row by row and pixel by pixel
    rows, single, inner_rows, inner_single = ([m for m in compared([packed(k, *j) for j in jobs])] for k in (1, 2, 3, 4))
    worst = worst_inner = worst_odd = 0.0
    for (box, radii, border), a, b, c, d in zip(jobs, rows, single, inner_rows, inner_single):
        assert (a == b).all() and (c == d).all(), (box, radii, border)
        real, corners = shaped(box, radii)
        worst = max(worst, float(np.abs(a - coverage(distance(px, py, real, corners, corners))).max()))
        off = float(np.abs(c - inside_border(px, py, box, radii, border)).max())
        if len(set(border)) == 1:
            worst_inner = max(worst_inner, off)
        else:
            worst_odd = max(worst_odd, off)
    return worst, worst_inner, worst_odd


def shadows(seed: int) -> tuple[float, float]:
    global rng
    rng = random.Random(1000 + seed)
    jobs, wants = [], []
    for _ in range(24):
        box = some_box()
        radii = tuple(rng.choice((0, 4, 12, 30, 128)) for _ in range(4))
        sigma = rng.choice((0.5, 1, 2, 4.5, 8, 20, 64))
        last = sigma, rng.choice((0, 0, 3, -7.5)), rng.choice((0, 2, 10)), rng.choice((0, 0, 2, -3, 8))
        inset = rng.random() < 0.3
        # Around one of its corners, or in the middle of a side
        at = round(rng.choice((box[0], box[2], (box[0] + box[2]) / 2)) - SIZE / 2), round(rng.choice((box[1], box[3])) - SIZE / 2)
        jobs.append(packed(6 if inset else 5, box, radii, last=last, at=at))
        wants.append(shadow(*middles(*at), *grown(box, radii, *last, inset), sigma))
    return max(float(np.abs(a - w).max()) for a, w in zip(compared(jobs), wants))


results = spread(shapes, list(range(120)))
worst, inner, odd = (max(r[i] for r in results) for i in range(3))
assert worst <= 1 and inner <= 1 and odd <= 2.5, (worst, inner, odd)
dark = max(spread(shadows, list(range(150))))
assert dark <= 2, dark

# --- What the formulas are worth: circles by their true area, and shadows by the true integral
px, py = middles(0, 0)
fine_x, fine_y = np.meshgrid((np.arange(SIZE * 16) + 0.5) / 16, (np.arange(SIZE * 16) + 0.5) / 16)
circles = 0.0
for r in 3, 5.5, 12, 40:
    box = 48.25 - r, 48 - r, 48.25 + r, 48 + r
    [a] = compared([packed(1, box, (r,) * 4)])
    true = (np.hypot(fine_x - 48.25, fine_y - 48) < r).reshape(SIZE, 16, SIZE, 16).mean(axis=(1, 3)) * 255
    circles = max(circles, float(np.abs(a - true).max()))
assert circles < 25, circles
true_dark = 0.0
for r in 0, 4, 12, 30, 40:
    for sigma in 1, 3, 8, 20:
        box = 8, 28, 88, 108
        [a] = compared([packed(5, box, (r,) * 4, last=(sigma, 0, 0, 0))])
        off = float(np.abs(a - shadow(px, py, box, (r,) * 4, sigma, parts=600)).max())
        assert r or off <= 1.5, off
        true_dark = max(true_dark, off)
assert true_dark < 11, true_dark
for level in "O0", "O2":
    program.run(level=level)
program.no_floats()
program.prove("proof_boxes", "proof_shadows", domains="interval")
print(f"WP-06 PASS: {len(numbers)} roots are exact; {120 * 60} rectangles with corners are within {worst:.2f} of 255 of the formula, the insides of their borders within {inner:.2f}, and within {odd:.2f} where "
      f"these are ellipses; {150 * 24} shadows within {dark:.2f}. A circle is off its true area by {circles:.0f} of 255 at most, and a shadow off the true integral by {true_dark:.1f}")
