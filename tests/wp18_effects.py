#!/usr/bin/env python3
"""WP-18, WP-19 (AT-FB-21): what is behind a layer, blurred, next to a Gaussian curve in floating point, in both the ways that it is done; how much memory and work that takes; and a pointer that is drawn
by software and leaves nothing behind."""

import math
from pathlib import Path
import random

import suite            # says where numpy is
import numpy as np

from player import FORMATS, Script, changed, play, premultiplied, some_pages, some_scene
from reference import Picture, joined, over, split
from scene import Cmd, Scene
from suite import Program, spread

program, frames = Program(Path(__file__).with_suffix(".npk")), Program(Path(__file__).with_name("wp16_frames.npk"))
target = lambda w, h, kept=True: (w, h, FORMATS.index("Bgra8Premul"), 0, kept)
MEBI = 1 << 20


def gauss(pixels: np.ndarray, sigma: float) -> np.ndarray:
    """Beyond an edge there is the mirror image"""
    n = math.ceil(5 * sigma) + 1
    k = np.exp(-0.5 * (np.arange(-n, n + 1) / sigma) ** 2)
    k /= k.sum()
    out = pixels.astype(float)
    for axis in 0, 1:
        padded = np.pad(out, [(n, n) if a == axis else (0, 0) for a in range(3)], mode="symmetric")
        # Through the frequencies, which is quicker for wide curves
        size = padded.shape[axis] + 2 * n
        shape = [1, 1, 1]
        shape[axis] = -1
        both = np.fft.irfft(np.fft.rfft(padded, size, axis=axis) * np.fft.rfft(k, size).reshape(shape), size, axis=axis)
        out = np.take(both, range(2 * n, 2 * n + pixels.shape[axis]), axis=axis)
    return out


# --- Three boxes and the curve
rng = random.Random(18)
sharp = np.zeros((90, 120), np.uint32)
sharp[:, 60:] = 0xFFFFFFFF
sharp[45:, :60] = 0x80400080
sharp[20:24, 20:24] = 0xFFFF00FF
sigmas = [0.25, 0.5, 0.8, 1, 1.5, 2, 2.75, 3.98, 5, 8]
cases = [(round(65536 * s * s), 0, 120, 90, sharp.astype("<u4").tobytes()) for s in sigmas]
boxes = 0.0
for s, (radius, full, edge, _, data) in zip(sigmas, program.batch([], cases, both=True)):
    weights = np.array([edge] + [full] * (2 * radius + 1) + [edge]) / (1 << 24)
    places = np.arange(-radius - 1, radius + 2)
    assert abs(weights.sum() - 1) < 1e-5 and abs(3 * (weights * places**2).sum() - s * s) < 1e-4 * max(1, s * s) and edge <= full, (s, radius, full, edge)
    got = split(np.frombuffer(data, "<u4").reshape(90, 120))
    assert (got[..., 1:] <= got[..., :1]).all()
    want = split(sharp).astype(float)
    line = weights
    for _ in range(2):
        line = np.convolve(line, weights)
    n = len(line) // 2
    for axis in 0, 1:
        want = np.rint(np.apply_along_axis(lambda v: np.convolve(np.pad(v, n, mode="symmetric"), line, mode="valid"), axis, want))
    assert np.abs(got - want).max() <= 1, (s, np.abs(got - want).max())
    boxes = max(boxes, float(np.abs(got - gauss(split(sharp), s)).max()))
# One colour stays what it is, however wide the curve
flat = np.full((3, 700), 0xC8641EC8, np.uint32)
assert all(data == flat.astype("<u4").tobytes() for *_, data in program.batch([], [(v, 0, 700, 3, flat.astype("<u4").tobytes()) for v in (0, 1, 5000, 65536, 1 << 20, 1 << 28, 1 << 40, -5)], both=True))


# --- In frames
def layers(seed: int) -> tuple[float, float]:
    rng = random.Random(seed)
    w, h = rng.choice(((150, 100), (97, 131), (64, 64), (201, 50), (98, 63), (99, 34), (17, 5), (3, 2), (1, 70)))
    pages = some_pages(rng)
    scene = some_scene(rng, w, h, pages)
    sigma = rng.choice((0.5, 1, 2, 3.5, 3.98, 4, 4.5, 6, 10, 15, 30))
    clip = tuple(sorted(rng.choices(range(-10, w + 10), k=2)) + sorted(rng.choices(range(-10, h + 10), k=2)))
    clip = (clip[0], clip[2], clip[1] + 9, clip[3] + 9) if rng.random() < 0.7 and h > 40 else (0, 0, w, h)
    at = len(scene.cmds)
    round_one = rng.random() < 0.3
    if round_one:
        scene.cmds.append(Cmd("PushClip", box=clip, radii=(12,) * 4))
        at += 1
    scene.cmds += [Cmd("PushLayer", clip=clip, sigma=sigma, opacity=rng.choice((255, 255, 128))), Cmd("OpaqueRect", box=(20, 20, 60, 50), color=0x80402000), Cmd("Pop")] + [Cmd("Pop")] * round_one
    script = Script()
    for i, (kind, pixels) in enumerate(pages):
        script.page(kind, pixels, i)
    script.frame(scene, [])
    [answers] = play(frames, [(target(w, h), script)], both=seed % 10 == 0)
    behind = Picture(scene, pages, w, h, before=at).out
    want = Picture(scene, pages, w, h, backdrop=lambda i, c: np.rint(gauss(behind, sigma)).astype(int)).out
    off = float(np.abs(split(answers[-1].pixels(w, h)) - want).max())
    return (off, 0.0) if sigma < 4 else (0.0, off)


results = spread(layers, list(range(500)))
fine, reduced = (max(r[i] for r in results) for i in (0, 1))
assert boxes < 16 and fine <= 7 and reduced <= 7, (boxes, fine, reduced)


# --- What it costs
def cost(w: int, h: int, sigma: float) -> tuple[int, float]:
    """Pixels that are blurred by a frame in which something else changes, and by one in which a part of what is behind does; and the memory for all of it"""
    back = [Cmd("OpaqueRect", box=(0, 0, w, h), color=0xFF203040), Cmd("RRectSdf", box=(w / 4, h / 4, w / 2, h / 2), color=0xFFFFFFFF, radii=(9,) * 4)]
    layer = [Cmd("PushLayer", clip=(-4000, -4000, 6000, 6000) if w > 1000 else (100, 20, 200, 90), sigma=sigma), Cmd("Pop")]
    over_it = lambda color: [Cmd("OpaqueRect", box=(10, h - 12, 20, h - 4), color=color)]
    script = Script()
    script.frame(Scene(back + layer + over_it(0xFFFF0000)), [])
    script.frame(Scene(back + layer + over_it(0xFF00FF00)), [(10, h - 12, 20, h - 4)])
    script.frame(Scene([back[0], back[1], Cmd("OpaqueRect", box=(120, 40, 130, 50), color=0xFF0000FF), *layer, *over_it(0xFF00FF00)]), [(120, 40, 130, 50)])
    [(first, beside, behind)] = play(frames, [(target(w, h), script)], both=False)
    reach = 3 * sigma + 24
    assert beside.blurred == (0 if w <= 1000 else min(beside.blurred, (2 * reach + 10) * (reach + 12))) and behind.blurred <= (10 + 2 * reach) ** 2, (sigma, beside.blurred, behind.blurred)
    assert first.blurred == (w * h if w > 1000 else 100 * 70)
    return first.blurred, 4 * first.scratch / MEBI


for sigma in 1, 3.9, 4, 12, 40:
    cost(400, 300, sigma)
memory = {sigma: cost(1920, 1080, sigma)[1] for sigma in (0.5, 3.9, 4, 15)}
assert max(memory.values()) <= 9, memory


# --- A pointer
def pointer(seed: int) -> int:
    rng = random.Random(500 + seed)
    w, h = 150, 101
    pages = some_pages(rng)
    scene = some_scene(rng, w, h, pages, blur=seed % 4 == 0)
    script, plain = Script(), Script()
    for i, (kind, pixels) in enumerate(pages):
        script.page(kind, pixels, i)
        plain.page(kind, pixels, i)
    sprite, hot, at, on = np.zeros((0, 0), np.uint32), (0, 0), (0, 0), False
    pointers = []
    for k in range(12):
        damage = []
        if k and rng.random() < 0.4:
            scene, damage = changed(rng, scene)
        if rng.random() < 0.3 or k == 1:
            sw, sh = rng.choice(((12, 19), (32, 32), (1, 1), (60, 50)))
            sprite, hot = premultiplied(rng, sw, sh), (rng.randrange(sw + 1), rng.randrange(sh + 1))
            script.cursor(sprite, hot)
        if rng.random() < 0.8:
            at, on = (rng.randrange(-40, w + 40), rng.randrange(-40, h + 40)), rng.random() < 0.85
            script.move_cursor(*at, on)
        script.frame(scene, damage)
        plain.frame(scene, damage)
        pointers.append((sprite, hot, at, on, damage))
    kept, not_kept, without = play(frames, [(target(w, h), script), (target(w, h, False), script), (target(w, h), plain)], both=seed % 10 == 0)
    seen = 0
    for (sprite, (hx, hy), (x, y), on, damage), a, b, c in zip(pointers, *([v for v in answers if not isinstance(v, int)] for answers in (kept, not_kept, without)), strict=True):
        want = split(c.pixels(w, h))
        if on:
            for sy in range(sprite.shape[0]):
                for sx in range(sprite.shape[1]):
                    px, py = x - hx + sx, y - hy + sy
                    if 0 <= px < w and 0 <= py < h:
                        want[py, px] = over(want[py, px], split(sprite[sy, sx]))
                        seen += 1
        assert (a.pixels(w, h) == joined(want)).all() and a.data == b.data, seed
        assert a.tiles == c.tiles               # nothing is drawn again for it
    return seen


seen = sum(spread(pointer, list(range(150))))
assert seen > 100000
script = Script()
paper = Scene([Cmd("OpaqueRect", box=(0, 0, 640, 480), color=0xFF808080)])
script.frame(paper, [])
script.cursor(np.full((16, 16), 0xFFFF0000, np.uint32))
script.move_cursor(300, 200)
script.frame(paper, [])
script.move_cursor(303, 201)
script.frame(paper, [])
script.frame(paper, [])
script.cursor(np.full((257, 2), 0xFFFF0000, np.uint32))
script.cursor(np.full((2, 2), 0x01FF0000, np.uint32))
script.frame(paper, [])
[(first, good, drawn, moved_, still, large, wrong, same)] = play(frames, [(target(640, 480), script)])
assert (good, large, wrong) == (1, 0, 0) and drawn.copied == 4 and moved_.copied == 4 and moved_.tiles == 0 and still.copied == 0 and same.data == still.data, (drawn.copied, moved_.copied, still.copied)
for level in "O0", "O2":
    program.run(level=level)
program.no_floats()
program.prove("proof_blur", domains="interval")
print(f"WP-18 PASS: backdrops are within {fine:.0f} of 255 of a Gaussian curve in any pixel, and within {reduced:.0f} where they are blurred in a small picture; at 1920 x 1080 they take up to "
      f"{max(memory.values()):.1f} MiB, and what doesn't lie under them costs nothing; {seen} pixels of a pointer are where they should be, and nothing of it stays")
