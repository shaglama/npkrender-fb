#!/usr/bin/env python3
"""WP-10 (AT-FB-12, 13, 14): pixels in the formats of screens and windows, with rows of any pitch. Each byte that belongs to a pixel is written and no other one; what the target has is never read, by
what comes out and by the compiled code; and with few colours the mean over the pattern is the colour."""

from pathlib import Path
import random
import re
import struct

import suite            # says where numpy is
import numpy as np

from suite import Program, enum

program = Program(Path(__file__).with_suffix(".npk"))
rng = random.Random(10)
nprng = np.random.default_rng(10)
FORMATS = enum("PixelFormat", "contracts/pixel_scanout.npk")
LAYOUTS = {"Bgra8Premul": (4, 16, 8, 8, 8, 0, 8, 24, 8), "Xrgb8888": (4, 16, 8, 8, 8, 0, 8, 24, 0), "Argb8888": (4, 16, 8, 8, 8, 0, 8, 24, 8), "Abgr8888": (4, 0, 8, 8, 8, 16, 8, 24, 8),
           "Xbgr8888": (4, 0, 8, 8, 8, 16, 8, 24, 0), "Bgr888": (3, 16, 8, 8, 8, 0, 8, 0, 0), "Rgb888": (3, 0, 8, 8, 8, 16, 8, 0, 0), "Rgb565": (2, 11, 5, 5, 6, 0, 5, 0, 0)}
OTHERS = [(4, 20, 10, 10, 10, 0, 10, 30, 2), (4, 0, 10, 10, 10, 20, 10, 0, 0), (2, 10, 5, 5, 5, 0, 5, 15, 1), (2, 8, 4, 4, 4, 0, 4, 12, 4), (4, 24, 8, 16, 8, 8, 8, 0, 8), (3, 16, 8, 8, 8, 0, 8, 0, 0),
          (2, 0, 16, 0, 16, 0, 16, 0, 0), (4, 16, 8, 8, 8, 0, 8, 24, 8), (2, 0, 5, 5, 6, 11, 5, 0, 0), (4, 0, 0, 0, 0, 0, 0, 0, 0)]
BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]])


def case(fmt: str, layout: tuple, size: tuple, pitch: int, offset: int, room: int, pixels: np.ndarray, at: tuple, fill: int, stride: int | None = None) -> tuple:
    h, w = pixels.shape
    stride = stride or w
    padded = np.zeros((h, stride), np.uint32)
    padded[:, :w] = pixels
    return (0, struct.pack("<24q", FORMATS.index(fmt), *layout, *size, pitch, offset, room, stride, w, h, *at, fill, 0, 0, 0) + padded.astype("<u4").tobytes())


def expected(fmt: str, layout: tuple, pixels: np.ndarray, at: tuple) -> np.ndarray:
    """The bytes of every pixel"""
    h, w = pixels.shape
    y, x = np.mgrid[at[1]:at[1] + h, at[0]:at[0] + w]
    p = pixels.astype(np.uint64)
    size, *fields = layout
    word = np.zeros((h, w), np.uint64)
    for k, shift in enumerate((16, 8, 0, 24)):
        place, bits = fields[2 * k:2 * k + 2]
        v = (p >> np.uint64(shift) & np.uint64(255)).astype(np.int64)
        most = (1 << bits) - 1
        if bits < 8 and k < 3:
            v = (v * most * 16 + BAYER[y & 3, x & 3] * 255 + 127) // 4080
        else:                       # rounded, but alpha with few bits is only full when it is
            v = (v * most * 16 + (2040 if bits >= 8 else 127)) // 4080
        word |= (v << place).astype(np.uint64)
    if fmt in ("Xrgb8888", "Xbgr8888"):
        word |= np.uint64(0xFF000000)
    return np.stack([(word >> np.uint64(8 * i) & np.uint64(255)).astype(np.uint8) for i in range(size)], axis=-1)


def some_pixels(w: int, h: int) -> np.ndarray:
    a = np.where(nprng.random((h, w)) < 0.5, 255, nprng.integers(0, 256, (h, w)))
    c = nprng.integers(0, 256, (h, w, 3)) * a[..., None] // 255
    return (a << 24 | c[..., 0] << 16 | c[..., 1] << 8 | c[..., 2]).astype(np.uint32)


jobs, checks = [], []
for i in range(1500):
    fmt = rng.choice(FORMATS)
    layout = LAYOUTS.get(fmt) or rng.choice(OTHERS)
    width, height = rng.randrange(1, 90), rng.randrange(1, 40)
    pitch = width * layout[0] + rng.choice((0, 0, 1, 7, 64))
    offset = rng.choice((0, 0, 13, 4096))
    room = offset + (height - 1) * pitch + width * layout[0] + rng.choice((0, 0, 5))
    w, h = rng.randrange(1, width + 1), rng.randrange(1, height + 1)
    at = rng.randrange(width - w + 1), rng.randrange(height - h + 1)
    pixels = some_pixels(w, h)
    for fill in 0, 255:
        jobs.append(case(fmt, layout, (width, height), pitch, offset, room, pixels, at, fill, w + rng.choice((0, 3))))
    checks.append((fmt, layout, pitch, offset, room, pixels, at))
answers = program.batch([], jobs, both=True)
for (fmt, layout, pitch, offset, room, pixels, at), first, second in zip(checks, answers[::2], answers[1::2]):
    want = expected(fmt, layout, pixels, at)
    h, w = pixels.shape
    for (good, fits, _, _, data), fill in (first, 0), (second, 255):
        assert good and fits
        whole = np.full(room, fill, np.uint8)
        for row in range(h):
            start = offset + (at[1] + row) * pitch + at[0] * layout[0]
            whole[start:start + w * layout[0]] = want[row].ravel()
        assert (np.frombuffer(data, np.uint8) == whole).all(), (fmt, layout, pitch, offset, at)

# --- What doesn't fit is refused, and leaves the target as it was
pixel = np.zeros((2, 2), np.uint32)
good = ("Xrgb8888", LAYOUTS["Xrgb8888"], (10, 10), 40, 0, 400, pixel, (0, 0), 7)
assert program.batch([], [case(*good)])[0][0] == 1
wrong = [{3: 39}, {3: 262145}, {5: 399}, {4: 1}, {4: -1}, {2: (0, 10)}, {2: (10, 32769)}, {2: (1 << 62, 10)}, {2: (10, (1 << 31) + 1)}, {3: 1 << 62}, {4: (1 << 63) - 1}, {7: (9, 0)}, {7: (0, 9)}, {7: (-1, 0)},
         {7: ((1 << 63) - 1, 0)}, {9: 1}, {0: "Bitfield", 1: (5, 0, 8, 8, 8, 16, 8, 0, 0)}, {0: "Bitfield", 1: (4, 25, 8, 8, 8, 0, 8, 0, 0)}, {0: "Bitfield", 1: (4, 0, 17, 8, 8, 0, 8, 0, 0)},
         {0: "Bitfield", 1: (2, 0, 8, 9, 8, 0, 8, 0, 0)}, {0: "Bitfield", 1: (4, -1, 8, 8, 8, 0, 8, 0, 0)}]
for change in wrong:
    job = [change.get(i, v) for i, v in enumerate(good)] + ([change[9]] if 9 in change else [])
    if 9 in change:
        kind, data = case(*job[:9])
        data = data[:15 * 8] + struct.pack("<q", change[9]) + data[16 * 8:]
        job = kind, data
    else:
        job = case(*job)
    [(fine, _, _, _, target)] = program.batch([], [job], both=True)
    assert not fine and set(target) <= {7}, change

# --- Few colours: a slow gradient goes up at every place of the pattern, and its mean over 4 x 4 pixels is right
width = 1920
ramp = np.minimum(np.arange(width) * 256 // width, 255)
pixels = np.repeat((0xFF000000 | ramp << 16 | ramp << 8 | ramp)[None], 8, axis=0).astype(np.uint32)
[(fine, _, _, _, data)] = program.batch([], [case("Rgb565", LAYOUTS["Rgb565"], (width, 8), 3904, 0, 3904 * 8, pixels, (0, 0), 0xA5)], both=True)
rows = np.frombuffer(data, np.uint8).reshape(8, 3904)
assert fine and (rows[:, 3840:] == 0xA5).all()
words = rows[:, :3840:2].astype(int) | rows[:, 1:3840:2].astype(int) << 8
for shift, bits in (11, 5), (5, 6), (0, 5):
    v = words >> shift & (1 << bits) - 1
    for x in range(4):
        assert (np.diff(v[:, x::4], axis=1) >= 0).all()
    mean = v.reshape(8, 480, 4).reshape(2, 4, 480, 4).mean(axis=(1, 3)) * 255 / ((1 << bits) - 1)
    assert np.abs(mean - ramp.reshape(480, 4).mean(axis=1)).max() < 1
for c in range(0, 256, 5):
    pixels = np.full((4, 4), 0xFF000000 | c << 16 | c << 8 | c, np.uint32)
    [(*_, data)] = program.batch([], [case("Rgb565", LAYOUTS["Rgb565"], (4, 4), 8, 0, 32, pixels, (0, 0), 0)])
    v = np.frombuffer(data, "<u2").astype(int)
    assert abs((v >> 11).mean() * 255 / 31 - c) < 0.3 and abs((v >> 5 & 63).mean() * 255 / 63 - c) < 0.2


# --- The compiled code reads nothing through the pointer of the target
def reads(text: str, name: str, parameter: int, seen: set) -> int:
    """How many instructions were looked at. Every value that comes from the last parameter is followed"""
    body = re.search(rf"^define [^\n]*@{re.escape(name)}\((.*?)\)[^\n]*\{{\n(.*?)^\}}", text, re.S | re.M)
    assert body, name
    if (name, parameter) in seen:
        return 0
    seen.add((name, parameter))
    depth, parts = 0, [""]
    for ch in body[1]:
        depth += (ch in "{([<") - (ch in "})]>")
        if ch == "," and depth == 0:
            parts.append("")
        else:
            parts[-1] += ch
    tainted = {parts[parameter].split()[-1]}
    code = body[2].splitlines()
    count, before = 0, -1
    while before != len(tainted):       # until nothing new comes to it
        before = len(tainted)
        for line in code:
            m = re.match(r"\s*(%[\w.]+) = (\w+)", line)
            used = set(re.findall(r"%[\w.\"$-]+", line.partition("=")[2])) & tainted
            if m and used and m[2] in ("getelementptr", "extractvalue", "insertvalue", "phi", "select", "bitcast", "freeze", "addrspacecast", "ptrtoint", "inttoptr"):
                tainted.add(m[1])
    for line in code:
        used = set(re.findall(r"%[\w.\"$-]+", line)) & tainted
        if not used:
            continue
        count += 1
        assert " = load " not in line, line
        if " call " in line or line.strip().startswith(("call", "tail call")):
            callee, arguments = re.search(r"@([\w.\"$]+)\((.*)\)", line).groups()
            if callee.startswith("llvm.memcpy") or callee.startswith("llvm.memmove") or callee in ("memcpy", "memmove"):
                assert not set(re.findall(r"%[\w.]+", arguments.split(",")[1])) & tainted, line
            elif callee.startswith(("llvm.memset", "llvm.lifetime", "llvm.assume", "memset")):
                continue
            else:
                depth, position = 0, 0
                pieces = [""]
                for ch in arguments:
                    depth += (ch in "{([<") - (ch in "})]>")
                    if ch == "," and depth == 0:
                        pieces.append("")
                    else:
                        pieces[-1] += ch
                for position, piece in enumerate(pieces):
                    if set(re.findall(r"%[\w.]+", piece)) & tainted and "ptr" in piece:
                        count += reads(text, callee, position, seen)
    return count


text = Path(f"{program.prefix}.O2.ll").read_text() if Path(f"{program.prefix}.O2.ll").exists() else program.ir.read_text()
row = re.search(r"^define [^\n]*@(npk\.scanout_convert\.flush_row_to_scanout)\((.*?)\)[^\n]*\{", text, re.M)
followed = 0
if Path(f"{program.prefix}.O2.ll").exists():
    assert row, "flush_row_to_scanout is no function of its own any more"
    parts = len(re.findall(r"%\w+(?=,|$)", re.sub(r"\{[^}]*\}", "x", row[2])))
    followed = reads(text, row[1], parts - 1, set())
    assert followed > 10
    # One that did would be found
    body = text[row.start():text.index("\n}", row.start())]
    place = re.search(r"\n +store i\d+ [^\n]*, ptr (%[\w.]+)", body)
    planted = text.replace(body, body[:place.start()] + f"\n  %planted = load i8, ptr {place[1]}, align 1" + body[place.start():])
    try:
        reads(planted, row[1], parts - 1, set())
    except AssertionError as error:
        assert "%planted" in str(error)
    else:
        raise AssertionError("a planted read isn't found")
for level in "O0", "O2":
    program.run(level=level)
program.no_floats()
program.prove("proof_scanout", domains="interval")
print(f"WP-10 PASS: {len(checks)} rectangles in {len(FORMATS)} formats have every byte where it belongs and touch no other, {len(wrong)} that don't fit are refused, slow gradients keep their mean with few colours, "
      f"and none of {followed} instructions that use the target's address reads from it")
