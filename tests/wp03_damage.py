#!/usr/bin/env python3
"""WP-01, WP-03 to WP-05 (AT-FB-02, 04 to 06): sizes that don't fit their memory, damage as rectangles and as tiles, buffers that are up to three frames old, and the lists of commands for each tile,
without what is hidden. All are compared with sets of pixels and tiles in Python, which know nothing of merging and of bits."""

import math
from pathlib import Path
import random
import struct

from scene import Cmd, Scene
from suite import Program, spread

program = Program(Path(__file__).with_suffix(".npk"))
rng = random.Random(3)
rows = lambda rects: b"".join(struct.pack("<4q", *r) for r in rects)
tiles_of = lambda r: {(x, y) for y in range(r[1] // 16, (r[3] + 15) // 16) for x in range(r[0] // 16, (r[2] + 15) // 16)} if r[0] < r[2] and r[1] < r[3] else set()
cut = lambda r, w, h: (max(r[0], 0), max(r[1], 0), min(r[2], w), min(r[3], h))
area = lambda r: max(r[2] - r[0], 0) * max(r[3] - r[1], 0)
around = lambda a, b: (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def unpacked(data: bytes, w: int, h: int) -> set[tuple[int, int]]:
    columns, stride = (w + 15) // 16, ((w + 15) // 16 + 63) // 64
    words = struct.unpack(f"<{len(data) // 8}Q", data)
    assert len(words) == stride * ((h + 15) // 16)
    found = {(64 * (i % stride) + k, i // stride) for i, v in enumerate(words) for k in range(64) if v >> k & 1}
    assert all(x < columns for x, _ in found)
    return found


def some_rect(w: int, h: int) -> tuple:
    kind = rng.random()
    if kind < 0.05:
        return tuple(rng.choice((-(1 << 63), (1 << 63) - 1, 0, -5, w, h, 1 << 40)) for _ in range(4))
    x, y = rng.randrange(-20, w + 10), rng.randrange(-20, h + 10)
    size = rng.choice((3, 20, 100, max(w, h)))
    return x, y, x + rng.randrange(-1, size), y + rng.randrange(-1, size)


# --- Rectangles
cases, given = [], []
for _ in range(6000):
    w, h = rng.choice(((1, 1), (16, 16), (100, 90), (1920, 1080), (1025, 17), rng.choices(range(1, 2200), k=2)))
    rects = [some_rect(w, h) for _ in range(rng.choice((0, 1, 2, 5, 16, 17, 40)))]
    cases.append((1, w, h, rows(rects)))
    given.append((w, h, rects))
merged = 0
for (w, h, rects), (count, macro, marked, columns, data) in zip(given, program.batch([], cases, both=True)):
    kept = [struct.unpack_from("<4q", data, 32 * i) for i in range(count)]
    wanted = [r for r in (cut(r, w, h) for r in rects) if area(r)]
    assert count <= 16 and all(cut(r, w, h) == r and area(r) for r in kept) and columns == (w + 15) // 16
    # Everything is in one of them, none is larger than what is in it, and no two should have been one
    assert all(any(around(r, k) == k for k in kept) for r in wanted), (rects, kept)
    for k in kept:
        inside = [r for r in wanted if around(r, k) == k]
        edges = inside[0]
        for r in inside:
            edges = around(edges, r)
        assert edges == k
    if len(kept) < 16:
        assert all(area(around(a, b)) > area(a) + area(b) + 1024 for i, a in enumerate(kept) for b in kept[:i]), kept
    want = set().union(*(tiles_of(r) for r in kept))
    assert unpacked(data[32 * count:], w, h) == want and marked == len(want)
    sixty_fourths = sum(1 << (8 * y + x) for y in range(8) for x in range(8) if any(r[0] * 8 < (x + 1) * w and r[2] * 8 > x * w and r[1] * 8 < (y + 1) * h and r[3] * 8 > y * h for r in kept))
    assert macro % (1 << 64) == sixty_fourths, (w, h, kept)
    merged += len(wanted) - len(kept)
# A cursor, a clock and four underlined words
[(count, _, marked, _, _)] = program.batch([], [(1, 1920, 1080, rows([(600, 400, 602, 420), (1800, 1060, 1900, 1076), *((100 + 300 * i, 200 * i + 77, 160 + 300 * i, 200 * i + 80) for i in range(4))]))])
assert (count, marked) == (6, 2 + 2 * 7 + 5 + 4 + 5 + 5) or count == 6 and marked < 40, (count, marked)

# --- Frames
cases, given = [], []
for _ in range(1500):
    w, h = rng.choice(((100, 90), (1920, 1080), (33, 700)))
    most = rng.choice((1, 1, 3))
    frames = [(rng.random() < 0.85, rng.randrange(5), rng.random() < 0.05, [some_rect(w, h) for _ in range(rng.randrange(most + 1))]) for _ in range(rng.choice((3, 10, 60)))]
    cases.append((2, w, h, b"".join(struct.pack("<4q", shown, age, forget, len(rects)) + rows(rects) for shown, age, forget, rects in frames)))
    given.append((w, h, frames))
checked = 0
for (w, h, frames), (*_, data) in zip(given, program.batch([], cases, both=True)):
    size = len(data) // len(frames)
    everything = {(x, y) for y in range((h + 15) // 16) for x in range((w + 15) // 16)}
    before, now = [], set()             # the damage of the frames that were shown, the last one first, and what came since
    for i, (shown, age, forget, rects) in enumerate(frames):
        if forget:
            before = []
        now |= set().union(*(tiles_of(cut(r, w, h)) for r in rects), set())
        want = now.union(*before[:age - 1]) if 1 <= age <= min(len(before), 2) + 1 else everything
        found = unpacked(data[size * i:size * (i + 1)], w, h)
        # Two rectangles that became one may have a few tiles more
        one = all(len(f[3]) < 2 for f in frames)
        assert found == want if one else found >= want, (i, frames[:i + 1], found ^ want)
        checked += one
        if shown:
            before, now = [now, *before], set()
assert checked > 5000


# --- Lists of commands
def pixels(box: tuple) -> tuple:
    return tuple(max(-262144, min(262144, v)) for v in (math.floor(box[0]), math.floor(box[1]), math.ceil(box[2]), math.ceil(box[3])))


both = lambda a, b: (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def touched(c: Cmd) -> tuple:
    if c.kind in ("PushLayer", "PushMask", "Pop"):
        return -262144, -262144, 262144, 262144
    if c.kind == "BoxShadowLut" and not c.inset:
        more = 3 * c.sigma + 1 + c.spread
        return pixels((c.box[0] + c.move[0] - more, c.box[1] + c.move[1] - more, c.box[2] + c.move[0] + more, c.box[3] + c.move[1] + more))
    return pixels(c.box)


def hides(c: Cmd, scene: Scene, tile: tuple) -> bool:
    """Whether every pixel of the tile, as x0, y0, x1, y1, is opaque after the command, by its corners alone"""
    if c.round_clip >= 0 or both(tile, c.clip) != tile:
        return False
    solid = scene.gradients[c.gradient][3] if c.gradient is not None else c.color >> 24 == 255
    if c.kind == "AtlasBlit":
        solid = c.no_alpha and c.opacity == 255
    elif c.kind not in ("OpaqueRect", "RRectSdf") or c.kind == "RRectSdf" and c.inset:
        return False
    x0, y0, x1, y1 = c.box
    if c.kind == "RRectSdf" and c.border_color >> 24 != 255:
        x0, y0, x1, y1 = x0 + c.border[3], y0 + c.border[0], x1 - c.border[1], y1 - c.border[2]
    if not solid or not (x0 <= tile[0] and y0 <= tile[1] and x1 >= tile[2] and y1 >= tile[3]):
        return False
    if c.kind != "RRectSdf":
        return True
    tl, tr, br, bl = c.radii
    wide = tile[1] >= y0 + max(tl, tr) and tile[3] <= y1 - max(bl, br)
    high = tile[0] >= x0 + max(tl, bl) and tile[2] <= x1 - max(tr, br)
    return wide or high


def some_scene(w: int, h: int) -> Scene:
    scene = Scene(gradients=[(0, 0, 0, k, *[0] * 8) for k in (0, 1)])
    colors = 0xFF102030, 0xFFFFFFFF, 0x80402010, 0
    def add(depth: int, layer: bool) -> None:
        for _ in range(rng.randrange(1, 7)):
            kind = rng.choice(["OpaqueRect", "OpaqueRect", "RRectSdf", "RRectSdf", "BoxShadowLut", "AtlasBlit", "GlyphMaskBlit", "Push", "Push"])
            x, y = rng.uniform(-30, w), rng.uniform(-30, h)
            size = lambda: rng.choice((3, 20, 100, 400)) * rng.random()
            box = tuple(round(64 * v) / 64 for v in (x, y, x + size(), y + size()))
            if rng.random() < 0.5 or kind == "AtlasBlit":
                box = tuple(round(v) for v in box)
            clip = Cmd.clip if rng.random() < 0.7 else tuple(sorted(rng.choices(range(-10, w + 10), k=2)) + sorted(rng.choices(range(-10, h + 10), k=2)))
            clip = clip if clip == Cmd.clip else (clip[0], clip[2], clip[1], clip[3])
            more = dict(box=box, clip=clip, color=rng.choice(colors), round_clip=rng.choice((-1, -1, -1, 0)))
            if kind == "RRectSdf":
                more |= dict(radii=tuple(rng.choice((0, 2, 9.5, 30)) for _ in range(4)), border=tuple(rng.choice((0, 0, 1, 3.5)) for _ in range(4)), border_color=rng.choice(colors), inset=rng.random() < 0.1,
                             gradient=rng.choice((None, None, 0, 1)))
            elif kind == "BoxShadowLut":
                more |= dict(sigma=rng.choice((0, 2.5, 8)), spread=rng.choice((0, 3, -2)), move=(rng.randrange(-5, 6), 4), inset=rng.random() < 0.3)
            elif kind == "AtlasBlit":
                more |= dict(no_alpha=rng.random() < 0.7, opacity=rng.choice((255, 255, 100)))
            if kind != "Push":
                scene.cmds.append(Cmd(kind, **more))
            elif depth < 5:
                kind = rng.choice(["PushClip", "PushLayer"] + ["PushMask"] * layer)
                scene.cmds.append(Cmd(kind, box=box if kind == "PushClip" else (0, 0, 0, 0), clip=clip, opacity=rng.choice((255, 99)), sigma=rng.choice((0, 0, 4)) if kind == "PushLayer" else 0))
                if rng.random() < 0.8:
                    add(depth + 1, kind == "PushLayer")
                scene.cmds.append(Cmd("Pop"))
    add(0, False)
    return scene


def expected(w: int, h: int, damage: list, scene: Scene) -> tuple[list[list[int]], int]:
    """For each tile the commands that it needs, in their order"""
    clips, stack, mates = [], [], {}
    for i, c in enumerate(scene.cmds):
        clip = both(c.clip, clips[stack[-1]]) if stack else c.clip
        if c.kind == "PushMask":            # is needed wherever its layer is, and only what is in it is cut
            clip = clips[stack[-1]]
        elif stack and scene.cmds[stack[-1]].kind == "PushMask":
            clip = both(clip, scene.cmds[stack[-1]].clip)
        if c.kind == "Pop":
            mates[i] = stack.pop()
            clip = clips[mates[i]]
        elif c.kind.startswith("Push"):
            clip = both(clip, touched(c)) if c.kind == "PushClip" else clip
            stack.append(i)
        clips.append(clip)
    out, culled = [], 0
    for y in range((h + 15) // 16):
        for x in range((w + 15) // 16):
            tile = 16 * x, 16 * y, min(16 * x + 16, w), min(16 * y + 16, h)
            if not any(area(both(d, tile)) for d in damage):
                out.append([])
                continue
            need = [i for i, c in enumerate(scene.cmds) if area(both(both(clips[i], touched(c)), tile))]
            depth = 0
            for k in range(len(need) - 1, -1, -1):
                c = scene.cmds[need[k]]
                if depth == 0 and hides(c, scene, tile):
                    culled += k
                    need = need[k:]
                    break
                depth += (c.kind == "Pop") - c.kind.startswith("Push")
            # Groups with nothing in them
            again = True
            while again:
                again = False
                for k in range(len(need) - 1):
                    c = scene.cmds[need[k]]
                    if mates.get(need[k + 1]) == need[k] and (c.kind == "PushClip" or c.kind == "PushLayer" and c.sigma <= 0):
                        del need[k:k + 2]
                        again = True
                        break
            out.append(need)
    return out, culled


def lists(job: int) -> tuple[int, int]:
    global rng
    rng = random.Random(job)
    cases, given = [], []
    for _ in range(40):
        w, h = rng.choice(((200, 150), (333, 100), (16, 16), (600, 47)))
        scene = some_scene(w, h)
        damage = [(0, 0, w, h)] if rng.random() < 0.6 else [r for r in [cut(some_rect(w, h), w, h)] if area(r)]
        cases.append((3, w, h, 0, 99, struct.pack("<q", len(damage)) + rows(damage) + scene.packed()))
        given.append((w, h, damage, scene))
    total = hidden = 0
    for (w, h, damage, scene), (good, culled, _, _, data) in zip(given, program.batch([], cases, both=True)):
        assert good
        found = [[]]
        for v in struct.unpack(f"<{len(data) // 8}q", data):
            if v < 0:
                found.append([])
            else:
                found[-1].append(v)
        want, left_out = expected(w, h, damage, scene)
        assert found[:-1] == want, (w, h, damage, [(i, a, b) for i, (a, b) in enumerate(zip(found, want)) if a != b][:3], scene.cmds)
        assert culled == left_out
        total += sum(map(len, want))
        hidden += culled
    return total, hidden


results = spread(lists, list(range(60)))
# An opaque window over half of the screen: nothing that is behind it is drawn in it
back = [Cmd("OpaqueRect", (0, 0, 960, 540), 0xFF000000)] + [Cmd("RRectSdf", (x, y, x + 50, y + 20), 0x80FFFFFF) for x in range(0, 960, 60) for y in range(0, 540, 30)]
scene = Scene(back + [Cmd("RRectSdf", (100, 100, 900, 400), 0xFFFFFFFF, radii=(8,) * 4)])
[(good, culled, _, _, data)] = program.batch([], [(3, 960, 540, 0, 99, struct.pack("<q", 1) + rows([(0, 0, 960, 540)]) + scene.packed())])
found = [[]]
for v in struct.unpack(f"<{len(data) // 8}q", data):
    found.append([]) if v < 0 else found[-1].append(v)
inside = [found[60 * y + x] for y in range(540 // 16 + 1) for x in range(60) if 100 <= 16 * x and 16 * x + 16 <= 900 and 108 <= 16 * y and 16 * y + 16 <= 392]
assert len(inside) > 700 and all(t == [len(back)] for t in inside) and culled > 1000
# What isn't in order is refused
for cmds in [Cmd("Pop")], [Cmd("PushClip")], [Cmd("PushMask"), Cmd("Pop")], [Cmd("PushClip"), Cmd("PushMask"), Cmd("Pop"), Cmd("Pop")], [Cmd("PushLayer")] * 33 + [Cmd("Pop")] * 33:
    assert program.batch([], [(3, 9, 9, 0, 9, struct.pack("<q", 0) + Scene(cmds).packed())])[0][0] == 0, cmds
for level in "O0", "O2":
    program.run(level=level)
program.prove("proof_damage", "proof_bounds", domains="interval")
print(f"WP-03 PASS: {len(given)} lists of rectangles are around everything that changed ({merged} fewer than were given), buffers of any age get {checked} times just the tiles that they lack, and "
      f"{60 * 40} scenes have the right commands in every tile: {sum(r[0] for r in results)}, and {sum(r[1] for r in results)} that are hidden are left out")
