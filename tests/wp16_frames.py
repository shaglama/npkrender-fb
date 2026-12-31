#!/usr/bin/env python3
"""WP-16, WP-17, WP-23 (AT-FB-05, 20): whole frames of everything there is, next to a slow renderer that does it by the formulas; frames of which only a part is drawn again, next to the same frames drawn
from nothing; parts that are scrolled; pages that come and go; and commands that make no sense."""

from dataclasses import replace
from pathlib import Path
import random
import struct

import suite            # says where numpy is
import numpy as np

from player import ERRORS, FORMATS, Script, changed, damage_of, play, premultiplied, some_color, some_pages, some_scene
from reference import Picture, both, split
from scene import BLENDS, Cmd, Scene, moved
from suite import Program, spread

program = Program(Path(__file__).with_suffix(".npk"))
W, H = 150, 101
ALL = [(0, 0, W, H)]
target = lambda kept=True, fmt="Bgra8Premul", w=W, h=H: (w, h, FORMATS.index(fmt), 0, kept)


def with_pages(pages: list) -> Script:
    script = Script()
    for i, (kind, pixels) in enumerate(pages):
        script.page(kind, pixels, i)
    return script


# --- Next to the slow renderer
def whole(seed: int) -> list[float]:
    rng = random.Random(seed)
    jobs, wants, given = [], [], []
    for _ in range(12):
        pages = some_pages(rng)
        scene = some_scene(rng, W, H, pages)
        quality = rng.choice(("Full", "Full", "NoBlur", "NoBlurNoShadow"))
        script = with_pages(pages)
        script.quality(quality)
        script.frame(scene, [])
        jobs.append((target(rng.random() < 0.5), script))
        wants.append(Picture(scene, pages, W, H, quality).out)
        given.append(scene)
    offs = []
    for answers, want, scene in zip(play(program, jobs), wants, given):
        shown = answers[-1]
        assert shown.err == "None" and shown.outcome == "Presented" and shown.missing == 0
        got = split(shown.pixels(W, H))
        off = np.abs(got - want).max(axis=-1)
        assert (got[..., 1:] <= got[..., :1]).all()
        offs.append((float(off.max()), float((off > 2).mean()), seed, len(scene.cmds)))
    return offs


offs = [o for result in spread(whole, list(range(100))) for o in result]
worst, seldom = max(o[0] for o in offs), sum(o[1] for o in offs) / len(offs)
assert worst <= 5 and seldom < 1e-5, sorted(offs)[-5:]


# --- Only what has changed
def fresh(pages: list, scene: Scene, quality: str, kept: bool = True) -> tuple:
    script = with_pages(pages)
    script.quality(quality)
    script.frame(scene, [])
    return target(kept), script


def in_parts(seed: int) -> tuple[int, int]:
    """Scenes that change here and there, with layers that blur what is behind them, on both kinds of renderer"""
    rng = random.Random(1000 + seed)
    pages = some_pages(rng)
    scene = some_scene(rng, W, H, pages, blur=True, many=8, modes=tuple(BLENDS))
    quality = rng.choice(("Full", "Full", "Full", "NoBlur", "NoBlurNoShadow"))
    script, wants, given = with_pages(pages), [fresh(pages, scene, quality)], [(scene, [])]
    script.quality(quality)
    script.frame(scene, [])
    for _ in range(14):
        if rng.random() < 0.15:         # another picture in a page, and what is drawn from it
            number = rng.randrange(4)
            kind, old = pages[number]
            new = old.copy()
            x, y = rng.randrange(20), rng.randrange(20)
            part = new[y:y + 9, x:x + 12]
            part[:] = premultiplied(rng, 12, 9, 1) if kind != "R8Unorm" else rng.randrange(256)
            script.write(number, x, y, part)
            pages = [*pages[:number], (kind, new), *pages[number + 1:]]
            damage = [damage_of(scene, i) for i, c in enumerate(scene.cmds) if c.kind in ("AtlasBlit", "GlyphMaskBlit", "CoverBlit") and c.page == number]
        else:
            scene, damage = changed(rng, scene)
        script.frame(scene, damage)
        given.append((scene, damage))
        wants.append(fresh(pages, scene, quality))
    kept, plain, *news = play(program, [(target(), script), (target(False), script), *wants], both=seed % 8 == 0)
    tiles = all_tiles = 0
    for i, new in enumerate(news):
        a, b, c = ([v for v in answers if not isinstance(v, int)] for answers in (kept, plain, new))
        assert a[i].data == c[0].data, (seed, i, "kept", quality, given[i][1])
        assert b[i].data == c[0].data, (seed, i, "not kept", quality, given[i][1])
        tiles += a[i].tiles
        all_tiles += c[0].tiles
    return tiles, all_tiles


parts = spread(in_parts, list(range(400)))
drawn, all_of_them = (sum(p[i] for p in parts) for i in (0, 1))
assert 0.1 < drawn / all_of_them < 0.6


# --- Parts that move
PANE = 20, 13, 121, 90


def shifted(scene: Scene, x: int, y: int) -> Scene:
    """Everything of it, the pane that it is seen in excepted"""
    move = lambda b: (b[0] + x, b[1] + y, b[2] + x, b[3] + y)
    inside = lambda clip: both(PANE, clip if clip == Cmd.clip else move(clip))
    gradients = [(*g[:6], g[6] - g[4] * x - g[5] * y, *g[7:9], g[9] - g[7] * x - g[8] * y, *g[10:]) for g in scene.gradients]
    return Scene([replace(moved(c, x, y), clip=inside(c.clip)) for c in scene.cmds], gradients, scene.ramps, [(move(b), r) for b, r in scene.round_clips],
                 [(i, rule, [(k, *(v + (x, y)[j % 2] for j, v in enumerate(p))) for k, *p in path]) for i, rule, path in scene.paths])


def scrolled(seed: int) -> tuple[int, int]:
    rng = random.Random(2000 + seed)
    pages = some_pages(rng)
    paper = Cmd("OpaqueRect", box=PANE, clip=PANE, color=some_color(rng) | 0xFF000000)
    content = some_scene(rng, W, H, pages, blur=seed % 5 == 0, area=(-60, -60, 210, 160), paper=0)
    beside = Cmd("RRectSdf", box=(125, 20, 145, 60), radii=(5,) * 4, color=some_color(rng))
    x = y = 0
    script, wants = with_pages(pages), []
    for k in range(12):
        dx, dy = rng.choice(((0, 3), (0, -16), (0, -1), (0, 40), (7, 0), (-20, 0), (5, -9), (-3, 2), (0, 0), (200, 0), (0, -77)))
        x, y = x + dx, y + dy
        if abs(x) > 60 or abs(y) > 60:
            x, y, dx, dy = 0, 0, -(x - dx), -(y - dy)
        inside = shifted(content, x, y)
        damage = []
        if rng.random() < 0.4:
            beside = replace(beside, color=some_color(rng))
            damage = [beside.box]
        scene = Scene([Cmd("ScrollRect", clip=PANE, move=(dx, dy)), beside, paper, *inside.cmds], inside.gradients, inside.ramps, inside.round_clips, [(i + 3, *p) for i, *p in inside.paths])
        script.frame(scene, damage)
        wants.append(fresh(pages, scene, "Full"))
    kept, plain, *news = play(program, [(target(), script), (target(False), script), *wants], both=seed % 8 == 0)
    tiles = all_tiles = 0
    for i, new in enumerate(news):
        a, b, c = ([v for v in answers if not isinstance(v, int)] for answers in (kept, plain, new))
        assert a[i].data == c[0].data, (seed, i, "kept")
        assert b[i].data == c[0].data, (seed, i, "not kept")
        tiles += a[i].tiles
        all_tiles += c[0].tiles
    return tiles, all_tiles


moves = spread(scrolled, list(range(200)))
assert sum(v[0] for v in moves) < 0.45 * sum(v[1] for v in moves)
# Three lines of a page of text: only the new ones are drawn
rows = [Cmd("GlyphMaskBlit", box=(0, 20 * i, 60, 20 * i + 20), page=0, color=0xFFFFFFFF) for i in range(60)]
pages = some_pages(random.Random(5))
script = with_pages(pages)
size = 640, 800
for k in range(3):
    script.frame(Scene([Cmd("ScrollRect", clip=(0, 0, *size), move=(0, -60)), Cmd("OpaqueRect", box=(0, 0, *size), color=0xFF101010), *(moved(c, 0, -60 * k) for c in rows)]), [])
[answers] = play(program, [(target(w=size[0], h=size[1]), script)])
first, second, third = answers[-3:]
assert first.tiles == 40 * 50 and second.tiles == third.tiles == 40 * 4 and second.copied == 40 * 50 and second.streamed == 4 * 640 * 800

# --- Every format, and rows with something between them
rng = random.Random(6)
pages, jobs = some_pages(rng), []
scene = some_scene(rng, W, H, pages, blur=True)
assert scene.cmds[0].color >> 24 == 255 or scene.cmds.insert(0, Cmd("OpaqueRect", box=ALL[0], color=0xFF334455)) is None and not scene.paths
for fmt in FORMATS[:8]:
    script = with_pages(pages)
    script.frame(scene, [])
    jobs.append((target(fmt=fmt), script))
shown = {fmt: answers[-1].data for fmt, answers in zip(FORMATS, play(program, jobs))}
want = split(np.frombuffer(shown["Bgra8Premul"], "<u4").reshape(H, W))
for fmt, order in ("Xrgb8888", (3, 2, 1)), ("Argb8888", (3, 2, 1)), ("Abgr8888", (1, 2, 3)), ("Xbgr8888", (1, 2, 3)), ("Bgr888", (3, 2, 1)), ("Rgb888", (1, 2, 3)):
    got = np.frombuffer(shown[fmt], np.uint8).reshape(H, W, -1)[..., :3]
    assert (got == want[..., order]).all(), fmt
got = np.frombuffer(shown["Rgb565"], "<u2").reshape(H, W).astype(int)
assert np.abs((got >> 11) * 255 / 31 - want[..., 1]).max() <= 9 and np.abs((got >> 5 & 63) * 255 / 63 - want[..., 2]).max() <= 5

# --- Pages: what is refused, and what a page that is gone draws
rng = random.Random(7)
pages = some_pages(rng)
script = with_pages(pages)
picture = Cmd("AtlasBlit", box=(0, 0, 40, 25), page=3, no_alpha=True)
back = Cmd("OpaqueRect", box=ALL[0], color=0xFF445566)
script.frame(Scene([back, picture]), ALL)
script.write(3, 45, 0, pages[3][1][:9, :6])                    # one column too many
script.write(3, -1, 0, pages[3][1][:9, :6])
script.write(3, 0, 29, pages[3][1][:2, :6])
script.write(0, 0, 0, pages[0][1][:4, :6], 5)                   # rows that overlap
script.write(3, 0, 0, np.full((4, 4), 0x10200000, np.uint32))   # more red than alpha
script.add(1, 0, 9000, 5, answers="number")
script.add(1, 0, 0, 5, answers="number")
script.destroy(3)
script.destroy(3)
script.write(3, 0, 0, pages[3][1][:9, :6])
script.frame(Scene([back, picture]), ALL)
script.page("Bgra8Premul", pages[3][1][:, ::-1], 6)             # it gets the place of the one that is gone, and another id
script.frame(Scene([back, picture, replace(picture, page=6, box=(60, 0, 100, 25))]), ALL)
[answers] = play(program, [(target(), script)])
before, *codes, gone, id6, _, last = answers[2 * len(pages):]
assert codes == [ERRORS.index(e) for e in ("BadArgument",) * 4 + ("NotPremultiplied", "TooLarge", "BadArgument", "None", "NoSuchPage", "NoSuchPage")], codes
assert before.missing == 0 and (before.pixels(W, H)[:25, :40] == pages[3][1][:25, :40]).all()
assert gone.missing == 1 and (gone.pixels(W, H) == 0xFF445566).all()
assert last.missing == 1 and (last.pixels(W, H)[:25, :60] == 0xFF445566).all() and (last.pixels(W, H)[:25, 60:100] == pages[3][1][:25, ::-1][:, :40]).all()

# --- Commands that make no sense: nothing is drawn, and the next frame is as if they had not been there
bad = {"BadCommands": [Scene([Cmd("Pop")]), Scene([Cmd("PushClip", box=ALL[0])]), Scene([Cmd("PushMask"), Cmd("Pop")]), Scene([back, Cmd("ScrollRect", clip=ALL[0])]), Scene([replace(back, gradient=0)]),
                       Scene([replace(back, round_clip=0)]), Scene([Cmd("SparseStripSpan", box=ALL[0], strips=(0, 5))]), Scene([Cmd("SparseStripSpan", box=ALL[0], strips=(-1, 1))]),
                       Scene([*[Cmd("PushClip", box=ALL[0])] * 33, *[Cmd("Pop")] * 33]), Scene([back], [(0, 0, 0, 0, 1 << 50, 0, 0, 0, 0, 0, 0, 0)], [0] * 1024),
                       Scene([back], [(0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0)], [0] * 1024)],
       "NotPremultiplied": [Scene([replace(back, color=0x80FF0000)]), Scene([Cmd("RRectSdf", border_color=0x00000001)])]}
script, expects = with_pages(pages), []
script.frame(Scene([back]), ALL)
for err, scenes in bad.items():
    for scene in scenes:
        script.frame(scene, ALL)
        script.frame(Scene([back]), [])
        expects.append(err)
[answers] = play(program, [(target(), script)])
start, *rest = answers[2 * len(pages):]
for err, a, b in zip(expects, rest[::2], rest[1::2], strict=True):
    assert a.err == err and b.err == "None" and b.tiles == 0 and a.data == b.data == start.data, (err, a.err)


# --- Any numbers at all
def nonsense(seed: int) -> tuple[int, int]:
    rng = random.Random(3000 + seed)
    number = lambda: rng.choice((0, 1, -1, 5, 64, 100, 1 << 20, -(1 << 20), 1 << 31, 1 << 40, (1 << 63) - 1, -(1 << 63), rng.getrandbits(63), -rng.getrandbits(40), rng.randrange(-5000, 5000), rng.randrange(-300, 300)))
    pages = some_pages(rng)
    jobs = []
    for _ in range(40):
        script = with_pages(pages)
        script.quality(rng.choice(("Full", "Full", "NoBlurNoShadow")))
        script.frame(Scene([back]), ALL)
        for _ in range(4):
            data = bytearray(some_scene(rng, W, H, pages, blur=True).packed())
            count = struct.unpack_from("<q", data)[0]
            for _ in range(rng.choice((1, 2, 5, 40))):
                # Any field but the colours, which are looked at anyway
                at, name = 8 + 288 * rng.randrange(count), rng.choice([k for k in range(36) if k not in (0, 2, 3)])
                struct.pack_into("<q", data, at + 8 * name, number())
            script.add(9, 1, data=struct.pack("<4q", *(number() for _ in range(4))) + data, answers="frame")
        script.frame(Scene([back]), ALL)
        jobs.append((target(rng.random() < 0.5), script))
    good = refused = 0
    for answers in play(program, jobs, both=False):
        frames = [v for v in answers if not isinstance(v, int)]
        assert frames[-1].err == "None" and (frames[-1].pixels(W, H) == 0xFF445566).all()
        good += sum(f.err == "None" for f in frames[1:-1])
        refused += sum(f.err != "None" for f in frames[1:-1])
    return good, refused


odd = spread(nonsense, list(range(100)))
program.no_floats()
print(f"WP-16 PASS: {len(offs)} pictures of everything are within {worst:.0f} of 255 of the formulas, and all but {seldom * 1e6:.1f} of a million pixels within 2; {len(parts) * 15} frames that are drawn in part "
      f"({100 * drawn / all_of_them:.0f}% of their tiles) and {len(moves) * 12} that are scrolled are the same as whole ones, whether the last frame is kept or not; {sum(v[0] for v in odd)} frames with any numbers "
      f"end well, and {sum(v[1] for v in odd)} are refused")
