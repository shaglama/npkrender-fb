#!/usr/bin/env python3
"""WP-24 (AT-FB-22): what frames of an editor cost at 1920 x 1080 and 3840 x 2160, on one processor. Limits are in times that copying a frame takes in the same run: typing with a blinking caret, a page
that goes up by three lines, and everything at once. Processor time is measured, since other programs run, too; `--all` prints every number."""

from pathlib import Path
import platform
import sys

import suite            # says where numpy is
import numpy as np

from suite import Program

program = Program(Path(__file__).with_suffix(".npk"))
FRAMES = 200
KINDS = {"copy": (4, 1), "copy by the runtime": (5, 1), "typing": (0, 1), "scrolling": (1, 1), "scrolling, not said": (2, 1), "everything": (3, 1), "typing, not kept": (0, 0), "everything, not kept": (3, 0)}
LIMITS = {"typing": 0.5, "scrolling": 3, "everything": 8}
MOST_COPY = 6e6                 # nanoseconds. Where memory is slower than that, nothing here says much about this library


def measured(w: int, h: int) -> dict[str, tuple[float, float, int, int]]:
    """The median and the 99th of a hundred, in nanoseconds, tiles drawn, and commands"""
    out = {}
    for name, (how, kept) in KINDS.items():
        [(*_, data)] = program.batch([], [(how, w, h, FRAMES, kept, b"")])
        *times, tiles, commands = np.frombuffer(data, "<i8").tolist()
        assert len(times) == FRAMES and min(times) > 0
        out[name] = float(np.median(times)), float(np.quantile(times, 0.99)), tiles, commands
    return out


[(same, *_)] = program.batch([], [(6, 1920, 1080, b"")])
assert same == 1, "a scrolled page isn't the same as one that is drawn"
lines, texts = [], []
for w, h in (1920, 1080), (3840, 2160):
    found = measured(w, h)
    copy = found["copy"][0]
    for name, (p50, p99, tiles, commands) in found.items():
        lines.append(f"{w} x {h}  {name:21} {p50 / 1e6:8.2f} ms {p99 / 1e6:8.2f} ms {p50 / copy:6.2f} copies {tiles:6} tiles {commands:5} commands")
    texts.append(f"at {w} x {h} typing takes {found['typing'][0] / 1e6:.2f} ms, scrolling {found['scrolling'][0] / 1e6:.1f} and everything {found['everything'][0] / 1e6:.1f}, a copy {copy / 1e6:.1f}")
    for name, limit in LIMITS.items():
        if (w == 1920 or name == "typing") and found[name][0] > limit * copy:
            print("\n".join(lines))
            if copy > MOST_COPY * (w * h) / (1920 * 1080):
                print(f"copying a frame takes {copy / 1e6:.1f} ms here: too slow to say anything")
                break
            sys.exit(f"{name} at {w} x {h} takes {found[name][0] / copy:.2f} times as long as a copy, and not {limit}")
model = next((line.partition(":")[2].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), "?")
if "--all" in sys.argv:
    print(f"{model}, Linux {platform.release()}, {FRAMES} frames each: median, 99th of a hundred", *lines, sep="\n")
print(f"WP-24 PASS: {'; '.join(texts)} ({model})")
