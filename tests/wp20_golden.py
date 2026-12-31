#!/usr/bin/env python3
"""WP-20 (AT-FB-20): sixteen pictures of what user interfaces are made of. Their SHA-256 is in tests/golden.json, next to that of what they are made from: with -O0 and -O2, on every machine and in every
later version they have to be the same, bit for bit. `--pictures FOLDER` writes them as PNG files, and `--update` the sums, after a change that is meant to be seen."""

from dataclasses import replace
import hashlib
import json
from pathlib import Path
import struct
import sys

import suite            # says where numpy is
import numpy as np

from player import FORMATS, Script, play
from reference import CLOSE, CUBIC, LINE, MOVE, QUAD
from scene import BLENDS, Cmd, Scene
from suite import Program

W, H = 320, 200
ALL = (0, 0, W, H)
PAPER, INK, BLUE, RED, GREEN, GREY = 0xFFF6F7F9, 0xFF1C2230, 0xFF2F6FEB, 0xFFD1383D, 0xFF2E9E5B, 0xFFC9CED6
# Everything here is made with whole numbers, so that no library has a say in it

# --- A few letters, as strokes on a grid of 5 x 7, drawn with a round pen
LETTERS = {"n": ["04 07", "04 13 33 44 47"], "p": ["03 09", "03 33 44 46 37 07"], "k": ["00 07", "43 05 47"], "g": ["43 13 04 06 17 47", "43 48 39 09"],
           "u": ["03 06 17 37 46", "43 47"], "i": ["23 27", "21 21"], "a": ["03 33 44 47 17 06 15 45"], "s": ["43 13 04 46 37 07"], "e": ["05 45 44 33 13 04 06 17 47"],
           "t": ["11 16 27 47", "03 33"], "-": ["05 45"], "1": ["12 21 27", "07 47"], "2": ["02 11 31 42 07 47"], "3": ["01 41 24 45 37 07"]}


def glyph(letter: str, size: int, shift: int = 0) -> np.ndarray:
    """Coverage of a letter with 12 x 24 cells of `size` / 4 pixels, `shift` thirds of a pixel to the right. Distances are in 1/64 of a pixel, squared"""
    h, w = 6 * size, 3 * size + 2
    out = np.zeros((h, w), np.int64)
    pen = 14 * size                             # half its width
    y, x = np.mgrid[:h, :w] * 64 + 32
    x = x - shift * 64 // 3
    for stroke in LETTERS[letter]:
        points = [((int(p[0]) + 1) * size * 32, (int(p[1]) + 1) * size * 32) for p in stroke.split()]
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            dx, dy = bx - ax, by - ay
            long = max(dx * dx + dy * dy, 1)
            t = np.clip((x - ax) * dx + (y - ay) * dy, 0, long)
            ex, ey = (x - ax) * long - t * dx, (y - ay) * long - t * dy
            # The distance, from its square by the whole-number root of each
            square = (ex // long) ** 2 + (ey // long) ** 2
            root = np.floor(np.sqrt(square.astype(np.float64))).astype(np.int64)
            root -= root * root > square
            out = np.maximum(out, np.clip((pen + 32 - root) * 4, 0, 255))
    return out.astype(np.uint8)


def pages() -> list[tuple[str, np.ndarray]]:
    text = "npkgui-stae123"
    grey, stripes = np.zeros((48, 256), np.uint8), np.zeros((48, 256), np.uint32)
    for i, letter in enumerate(text):
        for row, size in (0, 3), (20, 4):
            g = glyph(letter, size)
            grey[row:row + g.shape[0], 18 * i:18 * i + g.shape[1]] = g
            for channel, shift in (16, 1), (8, 0), (0, -1):
                g = glyph(letter, size, shift)
                stripes[row:row + g.shape[0], 18 * i:18 * i + g.shape[1]] |= g.astype(np.uint32) << channel
    y, x = np.mgrid[:80, :120]
    photo = 0xFF000000 | (x * 2 + 10) << 16 | (y * 3) << 8 | (255 - x - y)
    photo[(x - 85) ** 2 + (y - 24) ** 2 < 200] = 0xFFFFE9A0
    photo[y > 50 + (x * 7 % 40) // 4] = 0xFF23402A
    a = np.clip(255 - ((x[:32, :32] - 16) ** 2 + (y[:32, :32] - 16) ** 2), 0, 255)
    spot = a << 24 | (a * 230 // 255) << 16 | (a * 80 // 255) << 8 | a * 40 // 255
    return [("R8Unorm", grey), ("LcdBgra8", stripes), ("Bgra8Premul", photo.astype(np.uint32)), ("Bgra8Premul", spot.astype(np.uint32))]


def write(text: str, x: int, y: int, color: int, page: int = 0, big: bool = False, **more) -> list[Cmd]:
    letters, out = "npkgui-stae123", []
    size = 4 if big else 3
    for letter in text:
        if letter != " ":
            out.append(Cmd("GlyphMaskBlit", box=(x, y, x + 3 * size + 2, y + 6 * size), page=page, source=(18 * letters.index(letter), 20 if big else 0), color=color, **more))
        x += 3 * size - 1
    return out


def ramp(*stops: tuple[int, int]) -> list[int]:
    """1024 colours between those at places from 0 to 1023, which are not translucent or black in between"""
    out = []
    for i in range(1024):
        k = max(n for n, (at, _) in enumerate(stops) if at <= i)
        (a, p), (b, q) = stops[k], stops[min(k + 1, len(stops) - 1)]
        f = b - a or 1
        out.append(sum(((p >> s & 255) * (f - (i - a)) + (q >> s & 255) * (i - a) + f // 2) // f << s for s in (24, 16, 8, 0)))
    return out


def linear(x0: int, y0: int, x1: int, y1: int, extend: int = 0, ramp_at: int = 0, opaque: int = 1) -> tuple:
    dx, dy = x1 - x0, y1 - y0
    n, one = dx * dx + dy * dy, 1 << 32
    return 0, extend, ramp_at, opaque, dx * one // n, dy * one // n, -(x0 * dx + y0 * dy) * one // n, 0, 0, 0, 0, 0


def around(kind: int, x: int, y: int, r: int, extend: int = 0, ramp_at: int = 0, focus: tuple = (0, 0)) -> tuple:
    one = (1 << 32) // r
    return kind, extend, ramp_at, 1, one, 0, -x * one, 0, one, -y * one, *focus


back = Cmd("OpaqueRect", box=ALL, color=PAPER)
card = lambda x, y, w, h, **more: Cmd("RRectSdf", **(dict(box=(x, y, x + w, y + h), radii=(8,) * 4, color=0xFFFFFFFF, border=(1,) * 4, border_color=GREY) | more))


def dialog(move: int = 0, blur: float = 0) -> list[Cmd]:
    x, y = 70 + move, 46
    layer = [Cmd("PushClip", box=(x, y, x + 180, y + 104), radii=(12,) * 4), Cmd("PushLayer", clip=(x, y, x + 180, y + 104), sigma=blur, color=0xE6CFD2D5), Cmd("OpaqueRect", box=(x, y, x + 180, y + 104), color=0x78787878)] if blur else []
    return [Cmd("BoxShadowLut", box=(x, y, x + 180, y + 104), radii=(12,) * 4, sigma=9, move=(0, 6), color=0x50000000), *layer, *([Cmd("Pop"), Cmd("Pop")] if blur else [card(x, y, 180, 104, radii=(12,) * 4)]),
            *write("npkgui", x + 16, y + 12, INK, big=True), *write("a nit in a tin", x + 16, y + 42, 0xFF5A6373),
            Cmd("RRectSdf", box=(x + 90, y + 70, x + 166, y + 92), radii=(6,) * 4, color=BLUE), *write("test", x + 112, y + 73, 0xFFFFFFFF),
            Cmd("RRectSdf", box=(x + 14, y + 70, x + 82, y + 92), radii=(6,) * 4, color=0xFFEDEFF2, border=(1,) * 4, border_color=GREY), *write("in", x + 40, y + 73, INK)]


HEART = [(MOVE, 40, 70), (CUBIC, 10, 48, 4, 20, 24, 14), (CUBIC, 34, 11, 40, 20, 40, 26), (CUBIC, 40, 20, 46, 11, 56, 14), (CUBIC, 76, 20, 70, 48, 40, 70), (CLOSE,)]
STAR = [(MOVE, 40, 6), *((LINE, *p) for p in ((60, 70), (6, 30), (74, 30), (20, 70))), (CLOSE,)]
RING = [(MOVE, 70, 40), (CUBIC, 70, 57, 57, 70, 40, 70), (CUBIC, 23, 70, 10, 57, 10, 40), (CUBIC, 10, 23, 23, 10, 40, 10), (CUBIC, 57, 10, 70, 23, 70, 40), (CLOSE,),
        (MOVE, 56, 40), (CUBIC, 56, 49, 49, 56, 40, 56), (CUBIC, 31, 56, 24, 49, 24, 40), (CUBIC, 24, 31, 31, 24, 40, 24), (CUBIC, 49, 24, 56, 31, 56, 40), (CLOSE,)]
LEAF = [(MOVE, 8, 72), (QUAD, 8, 8, 72, 8), (QUAD, 72, 72, 8, 72), (CLOSE,)]
at = lambda path, x, y: [(k, *(v + (x, y)[i % 2] for i, v in enumerate(p))) for k, *p in path]


def scenes() -> dict[str, tuple[str, list]]:
    """For each picture its format, and what is done: frames with their damage, and other calls of a script"""
    out: dict[str, tuple[str, list]] = {}
    add = lambda name, *steps, fmt="Bgra8Premul": out.__setitem__(name, (fmt, list(steps)))
    warm, sky = ramp((0, 0xFFFFE08A), (512, 0xFFF0506E), (1023, 0xFF4B2A8C)), ramp((0, 0xFF0B2A4A), (400, 0xFF2F6FEB), (1023, 0xFFE8F4FF))
    wheel = ramp((0, 0xFFE53935), (170, 0xFFFDD835), (341, 0xFF43A047), (512, 0xFF00ACC1), (682, 0xFF3949AB), (853, 0xFF8E24AA), (1023, 0xFFE53935))
    glass = ramp((0, 0x00000000), (300, 0x40404040), (1023, 0xFFFFFFFF))

    add("01 window", (Scene([Cmd("OpaqueRect", box=ALL, color=0xFF3C4759), Cmd("BoxShadowLut", box=(20, 14, 300, 186), radii=(10,) * 4, sigma=8, move=(0, 5), color=0x70000000),
                            card(20, 14, 280, 172, radii=(10,) * 4, color=PAPER), Cmd("RRectSdf", box=(21, 15, 299, 40), radii=(9, 9, 0, 0), color=0xFFE4E7EC), Cmd("OpaqueRect", box=(21, 40, 299, 41), color=GREY),
                            *(Cmd("RRectSdf", box=(32 + 16 * i, 22, 43 + 16 * i, 33), radii=(5.5,) * 4, color=c) for i, c in enumerate((RED, 0xFFE0A030, GREEN))), *write("npkgui", 130, 18, INK),
                            *(Cmd("RRectSdf", box=(34, 54 + 22 * i, 104, 72 + 22 * i), radii=(5,) * 4, color=BLUE if i == 1 else 0) for i in range(5)),
                            *(c for i, t in enumerate(("test", "paint", "tune", "tint", "ink")) for c in write(t, 42, 54 + 22 * i, 0xFFFFFFFF if i == 1 else INK)),
                            card(116, 54, 170, 118), *write("anti-1-2-3", 128, 64, INK, big=True), Cmd("RRectSdf", box=(128, 100, 274, 106), radii=(3,) * 4, color=0xFFE1E5EA),
                            Cmd("RRectSdf", box=(128, 100, 210.5, 106), radii=(3,) * 4, color=BLUE), Cmd("RRectSdf", box=(203, 95, 219, 111), radii=(8,) * 4, color=0xFFFFFFFF, border=(2,) * 4, border_color=BLUE)]), []))
    add("02 shadows", (Scene([back, *(c for i, (sigma, spread, move, inset) in enumerate(((2, 0, (0, 1), False), (6, 0, (0, 4), False), (12, 2, (0, 8), False), (0.1, 0, (5, 5), False), (4, 0, (0, 3), True), (3, 6, (0, 0), False)))
                                    for x, y in [(24 + 100 * (i % 3), 24 + 92 * (i // 3))] for radii in [((10,) * 4, (0,) * 4, (30, 4, 30, 4))[i % 3]]
                                    for c in ([Cmd("BoxShadowLut", box=(x, y, x + 72, y + 60), radii=radii, sigma=sigma, spread=spread, move=move, color=0x80000000 if spread < 5 else 0x80204060, inset=False)] if not inset else []) +
                                    [Cmd("RRectSdf", box=(x, y, x + 72, y + 60), radii=radii, color=0xFFFFFFFF)] + ([Cmd("BoxShadowLut", box=(x, y, x + 72, y + 60), radii=radii, sigma=sigma, move=move, color=0xA0000000, inset=True)] if inset else []))]), []))
    add("03 linear gradients", (Scene([Cmd("RRectSdf", box=(8, 8, 156, 92), radii=(10,) * 4, gradient=0), Cmd("RRectSdf", box=(164, 8, 312, 92), radii=(10,) * 4, gradient=1), Cmd("OpaqueRect", box=(8, 108, 156, 192), gradient=2),
                                      Cmd("RRectSdf", box=(164, 108, 312, 192), radii=(42,) * 4, color=0, border=(9,) * 4, border_color=BLUE), Cmd("RRectSdf", box=(180, 124, 296, 176), radii=(26,) * 4, gradient=3)],
                                     [linear(8, 8, 156, 92), linear(200, 0, 224, 10, 2, 1024), linear(20, 108, 40, 108, 1), linear(180, 0, 296, 0, 0, 2048, 0)], warm + sky + glass), []))
    add("04 circles of colour", (Scene([Cmd("OpaqueRect", box=(0, 0, 160, 200), gradient=0), Cmd("OpaqueRect", box=(160, 0, 320, 100), gradient=1), Cmd("OpaqueRect", box=(160, 100, 320, 200), gradient=2)],
                                      [around(1, 80, 100, 110), around(1, 240, 50, 60, 2, 1024, (32768, 6554)), around(1, 240, 150, 30, 1, 0, (0, 16384))], warm + sky), []))
    add("05 sweeps", (Scene([back, Cmd("RRectSdf", box=(10, 10, 190, 190), radii=(90,) * 4, gradient=0), Cmd("RRectSdf", box=(60, 60, 140, 140), radii=(40,) * 4, color=PAPER), Cmd("RRectSdf", box=(204, 14, 306, 116), radii=(12,) * 4, gradient=1)],
                           [around(2, 100, 100, 1), around(2, 255, 65, 1, 0, 1024)], wheel + sky), []))
    add("06 few colours", (Scene([Cmd("OpaqueRect", box=(0, 0, 320, 100), gradient=0), Cmd("OpaqueRect", box=(0, 100, 320, 200), gradient=1), *write("tint", 130, 88, 0xFFFFFFFF, big=True)],
                                [linear(0, 0, 320, 0), around(1, 160, 150, 160, 0, 1024)], sky + warm), []), fmt="Rgb565")
    add("07 outlines", (Scene([back, *(Cmd("SparseStripSpan", color=c) for c in (RED, INK, 0xFFE0A030, 0xFF8E24AA)), Cmd("SparseStripSpan", gradient=0), Cmd("SparseStripSpan", color=0x80177748)],
                             [linear(170, 100, 250, 190)], warm, [], [(1, 0, at(HEART, 8, 8)), (2, 1, at(STAR, 92, 10)), (3, 0, at(STAR, 176, 10)), (4, 1, at(RING, 8, 104)), (5, 0, at(LEAF, 100, 104)), (6, 1, at(RING, 200, 80) + at(LEAF, 230, 100))]), []))
    add("08 text", (Scene([back, Cmd("OpaqueRect", box=(0, 100, 320, 200), color=INK), Cmd("OpaqueRect", box=(160, 0, 320, 200), gradient=0),
                          *(c for i, color in enumerate((INK, 0xFFFFFFFF, BLUE, RED, 0x80000000)) for c in write("ink-paint-123", 10, 4 + 19 * i, color) + write("ink-paint-123", 10, 104 + 19 * i, color ^ 0x00FFFFFF) + write("paint", 180, 4 + 19 * i, color, big=True)),
                          *write("gas", 200, 130, 0xFFFFFFFF, big=True, round_clip=0)], [linear(160, 0, 320, 200)], sky, [((205, 130, 226, 160), (9,) * 4)]), []))
    add("09 text in stripes", (Scene([back, Cmd("OpaqueRect", box=(0, 100, 320, 200), color=INK), *(c for i, color in enumerate((INK, BLUE, RED, 0xFF000000)) for c in write("ink-paint-123", 10, 8 + 22 * i, color, 1) + write("npkgui", 170, 4 + 22 * i, color, 1, True)),
                                     *(c for i, color in enumerate((PAPER, 0xFFFFD54F, 0xFFFFFFFF, 0xA0FFFFFF)) for c in write("ink-paint-123", 10, 108 + 22 * i, color, 1) + write("npkgui", 170, 104 + 22 * i, color, 1, True))]), []))
    add("10 clips", (Scene([back, Cmd("PushClip", box=(10, 10, 310, 190), radii=(40,) * 4), Cmd("OpaqueRect", box=ALL, gradient=0), Cmd("PushClip", box=(40, 30, 280, 170), radii=(0, 60, 0, 60)), Cmd("OpaqueRect", box=ALL, color=0xFFFFFFFF),
                           Cmd("PushClip"), Cmd("OpaqueRect", box=ALL, gradient=1), Cmd("AtlasBlit", box=(130, 60, 250, 140), page=2), Cmd("Pop"), *write("paint", 200, 40, INK, big=True), Cmd("Pop"),
                           Cmd("RRectSdf", box=(20, 150, 130, 186), color=RED, round_clip=0), Cmd("Pop")], [linear(0, 0, 320, 200), linear(0, 200, 320, 0, 0, 1024)], sky + warm, [((30, 140, 90, 200), (30,) * 4)], [(5, 1, at([(k, *(2 * v for v in p)) for k, *p in STAR], 60, 25))]), []))
    squares = [c for i, mode in enumerate(BLENDS[:16]) for x, y in [(6 + 78 * (i % 4), 4 + 49 * (i // 4))] for c in (
        Cmd("AtlasBlit", box=(x, y, x + 70, y + 44), page=2, source=(20, 10)), Cmd("PushLayer", clip=(x, y, x + 70, y + 44), blend=mode, opacity=255 if i % 3 else 200),
        Cmd("RRectSdf", box=(x + 8, y + 6, x + 44, y + 38), radii=(10,) * 4, color=0xFFE07030), Cmd("RRectSdf", box=(x + 28, y + 10, x + 64, y + 34), radii=(12,) * 4, color=0x80204080), Cmd("Pop"))]
    add("11 blend modes", (Scene([back, *squares]), []))
    add("12 masks", (Scene([Cmd("OpaqueRect", box=ALL, color=0xFF2A3140), Cmd("PushLayer", clip=(10, 10, 155, 190)), Cmd("OpaqueRect", box=(10, 10, 155, 190), gradient=0), Cmd("PushMask"), Cmd("RRectSdf", box=(20, 20, 145, 180), radii=(50,) * 4, gradient=1), Cmd("Pop"),
                          Cmd("Pop"), Cmd("PushLayer", clip=(165, 10, 310, 190)), Cmd("OpaqueRect", box=(165, 10, 310, 190), gradient=0), Cmd("PushMask", luminance=True), Cmd("OpaqueRect", box=(165, 10, 310, 190), color=0xFF000000),
                          Cmd("SparseStripSpan", color=0xFFFFFFFF), Cmd("RRectSdf", box=(180, 110, 295, 180), radii=(20,) * 4, color=RED), Cmd("Pop"), Cmd("Pop")],
                         [linear(0, 0, 320, 200), linear(20, 20, 145, 180, 0, 1024, 0)], warm + glass, [], [(11, 0, at(HEART, 195, 20))]), []))
    busy = [Cmd("OpaqueRect", box=ALL, color=0xFF243B55), *(Cmd("RRectSdf", box=(9 * i % 300, 41 * i % 180, 9 * i % 300 + 40, 41 * i % 180 + 30), radii=(i % 12,) * 4, color=(BLUE, RED, GREEN, 0xFFE0A030, 0xFFFFFFFF)[i % 5]) for i in range(1, 60)), *write("npkgui-npkgui-npkgui", 8, 90, INK, big=True)]
    add("13 glass", (Scene([*busy, *dialog(blur=12), Cmd("PushLayer", clip=(0, 0, 320, 26), sigma=2.5, opacity=255), Cmd("OpaqueRect", box=(0, 0, 320, 26), color=0x90909090), *write("npkgui", 8, 4, INK), Cmd("Pop")]), []))
    add("14 pictures", (Scene([back, *(Cmd("AtlasBlit", box=(12 + 104 * i, 14, 112 + 104 * i, 88), page=2, source=(10, 4), opacity=o, radii=r) for i, (o, r) in enumerate(((255, (0,) * 4), (255, (14,) * 4), (110, (37,) * 4)))),
                              *(Cmd("AtlasBlit", box=(20 + 24 * i, 110 + 13 * (i % 3), 52 + 24 * i, 142 + 13 * (i % 3)), page=3, opacity=255 - 18 * i) for i in range(11))]), []))
    # What is typed, letter by letter, with a caret, and lines that go up: the same picture as at once
    page = [Cmd("OpaqueRect", box=ALL, color=0xFF1E222B)]
    lines = [("ink-paint", "in-tint", "a-1-2-3", "test-ink")[i % 4] for i in range(16)]
    listing = lambda first, up=0: [c for i in range(first, first + 10) for c in write(lines[i], 12, 10 + 20 * (i - first) - up, (0xFFC8D0DC, 0xFF7FB2FF, 0xFFE5A060, 0xFF8FD08F)[i % 4])]
    typed, steps = "test-paint-ink", [(Scene([*page, *listing(0)]), [])]
    for k in range(len(typed) + 1):
        steps.append((Scene([*page, *listing(0), *write(typed[:k], 160, 90, 0xFFFFFFFF), Cmd("OpaqueRect", box=(161 + 8 * k, 92, 163 + 8 * k, 106), color=BLUE)]), [(160 + 8 * max(k - 1, 0), 88, 176 + 8 * k, 110)]))
    add("15 typing", *steps)
    steps = [(Scene([*page, *listing(0)]), [])]
    for k in range(1, 7):
        steps.append((Scene([Cmd("ScrollRect", clip=ALL, move=(0, -20)), *page, *listing(k)]), []))
    add("16 scrolling", *steps, ("quality", "NoBlur"), (Scene([*page, *listing(6), *dialog(-50, 12)]), []), ("quality", "NoBlurNoShadow"), (Scene([*page, *listing(6), *dialog(-50, 12), *dialog(40)]), [ALL]))
    return out


def script_of(steps: list) -> Script:
    script = Script()
    for i, (kind, pixels) in enumerate(pages()):
        script.page(kind, pixels, i)
    for what, more in steps:
        if what == "quality":
            script.quality(more)
        else:
            script.frame(what, more)
    return script


if __name__ == "__main__":
    program = Program(Path(__file__).with_name("wp16_frames.npk"))
    every = scenes()
    assert len(every) == 16
    scripts = {name: script_of(steps) for name, (_, steps) in every.items()}
    answers = play(program, [((W, H, FORMATS.index(fmt), 0, 1), scripts[name]) for name, (fmt, _) in every.items()])
    sums = {}
    for (name, (fmt, _)), said in zip(every.items(), answers):
        shown = [v for v in said if not isinstance(v, int)]
        assert all(v.err == "None" and v.outcome == "Presented" and v.missing == 0 for v in shown), name
        sums[name] = {"of what": hashlib.sha256(scripts[name].packed()).hexdigest()[:16], "picture": hashlib.sha256(shown[-1].data).hexdigest()}
        if "--pictures" in sys.argv:
            from PIL import Image
            folder = Path(sys.argv[sys.argv.index("--pictures") + 1])
            folder.mkdir(parents=True, exist_ok=True)
            if fmt == "Rgb565":
                v = np.frombuffer(shown[-1].data, "<u2").reshape(H, W).astype(int)
                rgb = np.stack([(v >> 11) * 255 // 31, (v >> 5 & 63) * 255 // 63, (v & 31) * 255 // 31], axis=-1)
            else:
                v = shown[-1].pixels(W, H)
                rgb = np.stack([v >> 16 & 255, v >> 8 & 255, v & 255], axis=-1)
            Image.fromarray(rgb.astype(np.uint8)).save(folder / f"{name.replace(' ', '-')}.png")
    # Drawn in parts and at once
    for name in "15 typing", "16 scrolling":
        fmt, steps = every[name]
        *_, last = [s for s in steps if s[0] != "quality"]
        whole = [*([("quality", "NoBlurNoShadow")] if name.startswith("16") else []), (replace(last[0], cmds=[c for c in last[0].cmds if c.kind != "ScrollRect"]), [])]
        [said] = play(program, [((W, H, 0, 0, 1), script_of(whole))])
        assert hashlib.sha256(said[-1].data).hexdigest() == sums[name]["picture"], name
    kept = Path(__file__).with_name("golden.json")
    if "--update" in sys.argv:
        kept.write_text(json.dumps(sums, indent=2) + "\n")
    golden = json.loads(kept.read_text())
    for name in sums:
        assert sums[name]["of what"] == golden[name]["of what"], f"{name}: another picture is asked for. If that is meant, --update"
        assert sums[name]["picture"] == golden[name]["picture"], f"{name} looks different. --pictures FOLDER shows it"
    assert set(golden) == set(sums)
    print(f"WP-20 PASS: {len(sums)} pictures have the sums that they should, at -O0 and at -O2, and two of them however they are drawn")
