#!/usr/bin/env python3
"""WP-13 (AT-FB-16, 19): the old frame buffer of Linux, played by the test: pixels of any layout, with one picture in its memory or with two, of which the other one is shown when it is finished; devices
that have no such pixels, or say more than they have; and a console that gets its text back."""

from pathlib import Path
import random
import struct

import suite            # says where numpy is
import numpy as np

from player import FORMATS, Script, changed, play, some_scene
from reference import LAYOUTS, OTHERS, expected
from scene import Scene
from suite import Program, spread

program, frames = Program(Path(__file__).with_suffix(".npk")), Program(Path(__file__).with_name("wp16_frames.npk"))
ROW, FAULT, CONSOLE, CLOSE, ODD, PANS, WAITS, HELD, TWO, FORGET = range(1, 11)
NO_PAN, NO_WAIT, NO_MAP, NO_VAR, NO_FIX = 1, 2, 4, 8, 16
NOTHING = [("R8Unorm", np.zeros((40, 60), np.uint8)), ("LcdBgra8", np.zeros((40, 60), np.uint32))] + [("Bgra8Premul", np.zeros((40, 60), np.uint32))] * 2


def device(layout: tuple, w: int, h: int, pitch: int, size: int, all_h: int | None = None, at: tuple = (0, 0), kind: int = 0, visual: int = 2, grey: int = 0, other_way: int = 0, bits: int | None = None) -> bytes:
    """fb_var_screeninfo and fb_fix_screeninfo"""
    size_, ra, rb, ga, gb, ba, bb, aa, ab = layout
    var = struct.pack("<8I", w, h, w, all_h or h, *at, bits or 8 * size_, grey) + struct.pack("<12I", ra, rb, other_way, ga, gb, 0, ba, bb, 0, aa, ab, 0)
    var += struct.pack("<20I", 0, 0, *range(1002, 1020))           # timings, which stay as they are
    fix = b"old and slow\0\0\0\0" + struct.pack("<QIIIIHHHxxIQII", 0xE0000000, size, kind, 0, visual, 0, 1, 0, pitch, 0, 0, 0)
    fix = fix.ljust(80, b"\0")
    assert len(var) == 160 and len(fix) == 80 and struct.unpack_from("<I", fix, 48)[0] == pitch and struct.unpack_from("<I", fix, 24)[0] == size
    return var + fix


class On(Script):
    def __init__(self, head: bytes, script: Script):
        super().__init__(script.data, script.kinds)
        self.head = head

    def packed(self) -> bytes:
        return self.head + super().packed()


def screen(seed: int) -> tuple[int, int]:
    rng = random.Random(seed)
    w, h = rng.randrange(17, 120), rng.randrange(5, 70)
    _, layout = rng.choice([*LAYOUTS.items(), *(("Bitfield", v) for v in OTHERS)])
    # The one with the same places, for what they mean
    fmt = next((f for f, v in LAYOUTS.items() if v == layout and f != "Bgra8Premul"), "Bitfield")
    pitch = w * layout[0] + rng.choice((0, 4, 64))
    room, lacks = rng.choice((1, 1, 2, 3)), rng.choice((0, 0, 0, NO_PAN, NO_WAIT))
    begin = rng.choice((0, 0, h if room > 1 else 0, 1 if room > 1 else 0))
    size = pitch * h * room + rng.choice((0, 100))
    head = device(layout, w, h, pitch, size, h * room, (0, begin), visual=rng.choice((2, 4)))
    scene = some_scene(rng, w, h, NOTHING)
    script, scenes, kept = Script(), [scene], rng.random() < 0.6
    script.tell(FAULT)
    script.tell(CONSOLE)
    script.tell(TWO)
    for k in range(10):
        script.frame(scene, damage if k else [])
        script.tell(ROW)
        scene, damage = changed(rng, scene)
        scenes.append(scene)
    for what in PANS, WAITS, ODD, CLOSE, ROW, CONSOLE, HELD, ODD:
        script.tell(what)
    console = rng.choice((0, 0, 1, -1))
    [answers] = play(program, [((lacks, console, kept), On(head, script))], both=seed % 8 == 0)
    fault, quiet, two, *rest = answers
    assert fault == 0 and quiet == (1 if console >= 0 else -1) and two == (room > 1), (seed, fault, quiet, two)
    news = []
    for scene in scenes[:10]:
        plain = Script()
        plain.frame(scene, [])
        news.append(((w, h, 0, 0, True), plain))
    wants = [expected(fmt, layout, a[-1].pixels(w, h), (0, 0)).reshape(h, w * layout[0]) for a in play(frames, news, both=False)]
    left_out = 0
    was = begin
    for want, frame, row in zip(wants, rest[:20:2], rest[1:20:2]):
        assert frame.err == "None"
        memory = np.frombuffer(frame.data, np.uint8)
        assert len(memory) == size
        got = memory[row * pitch:row * pitch + pitch * h].reshape(h, pitch)
        if frame.outcome == "NoFreeSlot":           # the screen can't move after all: from the next frame on there is one picture
            assert lacks == NO_PAN and two
            left_out += 1
            continue
        assert frame.outcome == "Presented"
        assert (got[:, :w * layout[0]] == want).all() and (got[:, w * layout[0]:] == 170).all(), (seed, fmt, layout)
        if two and lacks != NO_PAN:
            assert row in (0, h)
        else:
            assert row == was or two
        rest_of_it = memory.copy()
        for first in {row, *((0, h) if two else ())}:
            rest_of_it[first * pitch:first * pitch + pitch * h] = 170
        assert (rest_of_it == 170).all(), seed          # not a byte beside its pictures
    pans, waits, odd, _, row, after, held, odd_too = rest[20:]
    assert odd == odd_too == held == 0 and row == begin and after == console, (seed, odd, held, row, begin, after, console)
    assert left_out <= 1 and pans == (0 if not two or lacks == NO_PAN else pans) and waits <= (1 if lacks == NO_WAIT else pans)
    return 10 - left_out, two


results = spread(screen, list(range(300)))
assert sum(r[1] for r in results) > 80

# --- What can't be used is left as it was
good = dict(layout=LAYOUTS["Xrgb8888"], w=80, h=50, pitch=320, size=16000)
bad = {"characters": (dict(kind=3), 0, 2), "planes": (dict(kind=1), 0, 2), "a palette": (dict(visual=3), 0, 2), "black and white": (dict(visual=0), 0, 2), "grey": (dict(grey=1), 0, 2),
       "eight bits": (dict(bits=8), 0, 2), "bits the other way round": (dict(other_way=1), 0, 2), "less memory than rows": (dict(size=15999), 0, 3), "rows that are too short": (dict(pitch=316), 0, 3),
       "a colour beside the pixel": (dict(layout=(4, 28, 8, 8, 8, 0, 8, 0, 0)), 0, 3), "no pixels": (dict(w=0), 0, 3), "too many": (dict(w=1 << 31, h=1 << 31), 0, 3),
       "an overflow (CVE-2026-143606)": (dict(w=1 << 30, pitch=0), 0, 3), "a beginning beyond the memory": (dict(at=(0, 60)), 0, 3), "no answer": ({}, NO_VAR, 1), "no second answer": ({}, NO_FIX, 1),
       "no memory": ({}, NO_MAP, 3)}
script = Script()
script.frame(Scene([]), [])
for what in FAULT, CONSOLE, HELD, ODD:
    script.tell(what)
for name, (other, lacks, fault) in bad.items():
    [(frame, *said)] = play(program, [((lacks, 0, 1), On(device(**(good | other)), script))])
    assert frame.err == "BadArgument" and said == [fault, 0, 0, 0], (name, frame.err, said)
assert play(program, [((0, 0, 1), On(device(**good), script))])[0][1:] == [0, 1, 1, 0]             # and one that can is open
# Files that are no screens, and paths without an end
[(a, b, c, d, _)] = program.batch([], [(0, 0, 0, 0, 0, 1, b"")], both=True)
assert (a, b, c, d) == (1, 1, -1, -1)
program.no_floats()
print(f"WP-13 PASS: {sum(r[0] for r in results)} frames on {len(results)} old frame buffers with any layout of colours, {sum(r[1] for r in results)} of them with two pictures, are what they should be and touch "
      f"nothing else; {len(bad)} that can't be used are left as they were; and every console has its text again")
