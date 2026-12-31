#!/usr/bin/env python3
"""WP-11, WP-12 (AT-FB-02, 05, 14, 15): the buffers of a window, which come back late, in any order and after its size has changed, always show just the frame that was asked for; the file that they are in
can't be cut short; nothing is written to one that is in use; and memory of somebody else gets pixels where its description says, and nothing anywhere else."""

from pathlib import Path
import random
import struct

import suite            # says where numpy is
import numpy as np

from player import FORMATS, Script, changed, play, some_pages, some_scene
from reference import LAYOUTS, OTHERS, expected
from scene import Scene
from suite import Program, spread

program, plain = Program(Path(__file__).with_suffix(".npk")), Program(Path(__file__).with_name("wp16_frames.npk"))
MOST = 268435456


# --- The buffers of a window
class Pool:
    """What the pool should do, by the rules of the blueprint's section 2.5"""

    def __init__(self, w: int, h: int):
        self.size, self.stride, self.capacity = (w, h), (4 * w + 63) // 64 * 64, 0
        self.generation, self.frames, self.current = 1, 0, None
        self.capacity = (self.stride * h + 4095) // 4096 * 4096
        self.busy, self.drawn, self.first, self.gone = [False] * 3, [0] * 3, 1, []

    def acquire(self) -> int:
        if self.current is None:
            free = [i for i in range(3) if not self.busy[i]]
            free = [i for i in free if i < 2] or free
            if not free:
                return -1
            self.current = max(free, key=lambda i: (self.drawn[i], -i))
        i = self.current
        return 100 * i + (self.frames - self.drawn[i] + 1 if self.drawn[i] else 0)

    def resize(self, w: int, h: int) -> None:
        if (w, h) == self.size:
            return
        self.size, self.stride, self.current, self.drawn = (w, h), (4 * w + 63) // 64 * 64, None, [0] * 3
        need = self.stride * h
        if need > self.capacity:
            self.gone.append([self.first, self.generation, sum(self.busy)])
            self.capacity = (need + need // 2 + 4095) // 4096 * 4096
            self.busy, self.first = [False] * 3, self.generation + 1
        self.generation += 1


def window(seed: int) -> tuple[int, int, int]:
    rng = random.Random(seed)
    w, h = rng.randrange(20, 160), rng.randrange(20, 110)
    pool, pages = Pool(w, h), some_pages(rng)
    scene, script, wants, checks = some_scene(rng, 150, 100, pages, blur=seed % 4 == 0), Script(), [], []
    for i, (kind, pixels) in enumerate(pages):
        script.page(kind, pixels, i)
        checks += [0, 0]
    given = []                      # what the window system has: which slot, and of which generation
    skipped = 0

    def ask(want: int, *numbers: int) -> None:
        script.tell(*numbers)
        checks.append(want)

    for k in range(40):
        damage = []
        if k:
            scene, damage = changed(rng, scene)
        if rng.random() < 0.1:
            w, h = rng.choice(((w, h + 1), (w - 1, h), (w + 17, h), (rng.randrange(20, 160), rng.randrange(20, 110)), (w, h)))
            pool.resize(w, h)
            script.resize(w, h)
            checks.append(1)
            ask(3 * pool.capacity, 6)
        ask(pool.acquire(), 4)
        script.frame(scene, damage)
        if pool.current is None:
            checks.append(None)
            skipped += 1
        else:
            fresh = Script()
            for i, (kind, pixels) in enumerate(pages):
                fresh.page(kind, pixels, i)
            fresh.frame(scene, [])
            checks.append((len(wants), w, h))
            wants.append(((w, h, 0, 0, True), fresh))
            pool.frames += 1
            i = pool.current
            pool.drawn[i] = pool.frames
            ask(i * pool.capacity, 7, i)
            ask(pool.stride, 8, i)
            ask(pool.generation, 9, i)
            if rng.random() < 0.9:              # or it is drawn once more before anybody gets it
                ask(0, 1, i)
                pool.busy[i], pool.current = True, None
                given.append((i, pool.generation))
        while given and rng.random() < 0.45:
            i, generation = given.pop(rng.randrange(len(given)))
            ask(0, 2, i, generation)
            if generation >= pool.first:
                pool.busy[i] = False
            for file in pool.gone:
                file[2] -= file[0] <= generation <= file[1]
        if rng.random() < 0.1:
            pool.gone = [file for file in pool.gone if file[2]]
            ask(len(pool.gone), 3)
    ask(7, 10)                      # its size is sealed, and so are the seals
    ask(-1, 11, 0, 0)
    ask(-1, 11, 0, 1 << 30)
    [answers] = play(program, [((0, *w_h(seed), FORMATS.index(rng.choice(("Argb8888", "Bgra8Premul"))), seed & 1), script)], both=seed % 10 == 0)
    pictures = [answers[-1] for answers in play(plain, wants, both=False)]
    for n, (got, want) in enumerate(zip(answers, checks, strict=True)):
        if isinstance(want, tuple):
            assert got.outcome == "Presented" and got.err == "None" and got.data == pictures[want[0]].data, (seed, n, want)
        elif want is None:
            assert got.outcome == "NoFreeSlot" and got.copied == 0 and not got.data, (seed, n, got.outcome)
        else:
            assert got == want, (seed, n, got, want, script.data[n][:32])
    return len(wants), skipped, len(pool.gone)


def w_h(seed: int) -> tuple[int, int]:
    rng = random.Random(seed)
    return rng.randrange(20, 160), rng.randrange(20, 110)


results = spread(window, list(range(120)))
shown, skipped = (sum(r[i] for r in results) for i in (0, 1))
assert shown > 3000 and skipped > 100
# Without a file nothing is drawn, and everything is closed again
assert [a for a, *_ in program.batch([], [(2, 3000, b""), (2, 100, b"")], both=True)] == [3000, 100]
back = Scene([])
for w, h in (0, 5), (-1, 5), (32769, 2), (32768, 32768), (1 << 62, 4), (5, 1 << 62):
    script = Script()
    script.frame(back, [])
    [[answer]] = play(program, [((0, w, h, 2, 1), script)])
    assert answer.err == "BadArgument" and not answer.data, (w, h, answer.err, len(answer.data))
script = Script()
script.resize(32768, 32768)                 # 4 GiB are more than the limits allow, and all is as before
script.tell(6)
[answers] = play(program, [((0, 60, 40, 2, 1), script)])
assert answers == [0, 3 * 12288], answers

# --- Memory of somebody else
rng = random.Random(11)
jobs, plains, given = [], [], []
for i in range(200):
    w, h = rng.randrange(1, 90), rng.randrange(1, 60)
    fmt, layout = rng.choice([*LAYOUTS.items(), *(("Bitfield", v) for v in OTHERS)])
    pitch = w * layout[0] + rng.choice((0, 1, 7, 64))
    offset = rng.choice((0, 3, 100))
    room = offset + (h - 1) * pitch + w * layout[0] + rng.choice((0, 50))
    pages = some_pages(rng)
    scene = some_scene(rng, 90, 60, pages)
    script, plain_script = Script(), Script()
    for s in script, plain_script:
        for k, (kind, pixels) in enumerate(pages):
            s.page(kind, pixels, k)
        s.frame(scene, [])
        if s is script:                     # the second time only a part of it, or all when somebody else was there
            if i % 2:
                s.tell(0)
            s.frame(scene, [(0, 0, 5, 5)])
    head = struct.pack("<13q", *layout, w, h, pitch, offset)
    jobs.append(((1, room, FORMATS.index(fmt), 0, i % 3 != 0, i % 2), head, script))
    plains.append(((w, h, 0, 0, True), plain_script))
    given.append((w, h, fmt, layout, pitch, offset))


class Behind(Script):
    """A script with something before it"""

    def __init__(self, head: bytes, script: Script):
        super().__init__(script.data, script.kinds)
        self.head = head

    def packed(self) -> bytes:
        return self.head + super().packed()


answers = play(program, [(numbers, Behind(head, script)) for numbers, head, script in jobs])
for (w, h, fmt, layout, pitch, offset), answer, want in zip(given, answers, play(plain, plains, both=False)):
    pixels = want[-1].pixels(w, h)
    for frame in (v for v in answer if not isinstance(v, int)):
        got = np.frombuffer(frame.data, np.uint8).copy()
        size = layout[0]
        for y, row in enumerate(expected(fmt, layout, pixels, (0, 0)).reshape(h, w * size)):
            at = offset + y * pitch
            assert (got[at:at + w * size] == row).all(), (fmt, layout, w, h, y)
            got[at:at + w * size] = 170
        assert (got == 170).all()
    assert answer[-1].copied == (((w + 15) // 16) * ((h + 15) // 16) if len(answer) > 10 else 1), (answer[-1].copied, len(answer))
# Descriptions that don't fit, among them those of CVE-2014-9766, CVE-2008-1379 and CVE-2026-143606
script = Script()
script.frame(back, [])
cases = [(8, 8, 32, 0, 255), (8, 8, 31, 0, 4096), (8, 8, 32, -4, 4096), (8, 8, 32, 1 << 62, 4096), (1 << 30, 4, 1 << 32, 0, 4096), (32768, 32768, 131072, 0, 4096), (1 << 32, 1, 0, 0, 4096),
         (0x40000001, 1, 4, 0, 4096), (8, 1 << 31, 32, 0, 4096), (8, 8, (1 << 63) - 1, 0, 4096), (8, 8, -32, 256, 4096), (0, 0, 0, 0, 4096)]
for w, h, pitch, offset, room in cases:
    [[answer]] = play(program, [((1, room, 0, 0, 1), Behind(struct.pack("<13q", *[0] * 9, w, h, pitch, offset), script))])
    assert answer.err == "BadArgument" and not answer.data, (w, h, pitch, offset)           # it has no memory at all then
# 1920 pixels of four bytes, with 20 more behind them
script = Script()
script.frame(some_scene(rng, 1920, 60, some_pages(rng)), [])
[[answer]] = play(program, [((1, 7700 * 60, 1, 0, 1), Behind(struct.pack("<13q", *[0] * 9, 1920, 60, 7700, 0), script))])
assert answer.err == "None" and (np.frombuffer(answer.data, np.uint8).reshape(60, 7700)[:, 7680:] == 170).all()
program.no_floats()
print(f"WP-11 PASS: {shown} frames of windows show what they should, from buffers of every age and after {sum(1 for _ in results)} rows of releases in any order, and {skipped} are left out because all buffers "
      f"are in use; the file is sealed, and 3000 of them leave nothing behind; {len(jobs)} targets in memory of somebody else get their pixels and nothing beside them; {len(cases)} descriptions that don't "
      "fit are refused")
