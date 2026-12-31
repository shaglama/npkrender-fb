"""Scripts for tests/player.npk, and scenes to play."""

from dataclasses import dataclass, field, replace
import math
import random
import struct

import suite            # says where numpy is
import numpy as np

from reference import CLOSE, CUBIC, LINE, MOVE, QUAD, both
from scene import BLENDS, Cmd, Scene
from suite import enum

FORMATS = enum("PixelFormat", "contracts/pixel_scanout.npk")
PAGES = ["R8Unorm", "LcdBgra8", "Bgra8Premul"]
QUALITIES = ["Full", "NoBlur", "NoBlurNoShadow"]
ERRORS = enum("FbError", "api/atlas_shelf_fb.npk")
OUTCOMES = enum("FrameOutcome", "contracts/fb_target.npk")


@dataclass
class Shown:
    err: str
    outcome: str
    tiles: int              # drawn again
    culled: int
    copied: int
    streamed: int
    blurred: int
    missing: int
    scratch: int            # pixels of memory that blurring took
    pending: int            # rectangles that no shown frame has had yet
    data: bytes

    def pixels(self, w: int, h: int) -> np.ndarray:
        """Of a target with four bytes for each and nothing between its rows"""
        return np.frombuffer(self.data, "<u4").reshape(h, w)


@dataclass
class Script:
    data: list = field(default_factory=list)
    kinds: list = field(default_factory=list)

    def add(self, what: int, *numbers: int, data: bytes = b"", answers: str = "") -> None:
        self.data.append(struct.pack(f"<{1 + len(numbers)}q", what, *map(int, numbers)) + data)
        if answers:
            self.kinds.append(answers)

    def page(self, kind: str, pixels: np.ndarray, number: int) -> None:
        h, w = pixels.shape
        self.add(1, PAGES.index(kind), w, h, answers="number")
        self.write(number, 0, 0, pixels)

    def write(self, number: int, x: int, y: int, pixels: np.ndarray, stride: int | None = None) -> None:
        h, w = pixels.shape
        data = pixels.astype("<u4" if pixels.dtype != np.uint8 else np.uint8).tobytes()
        self.add(2, number, x, y, w, h, stride or w * (len(data) // max(1, w * h)), len(data), data=data, answers="number")

    def destroy(self, number: int) -> None:
        self.add(3, number, answers="number")

    def quality(self, name: str) -> None:
        self.add(4, QUALITIES.index(name))

    def cursor(self, pixels: np.ndarray, hot: tuple = (0, 0)) -> None:
        self.add(5, pixels.shape[1], pixels.shape[0], *hot, data=pixels.astype("<u4").tobytes(), answers="number")

    def move_cursor(self, x: int, y: int, shown: bool = True) -> None:
        self.add(6, x, y, shown)

    def resize(self, w: int, h: int) -> None:
        self.add(7, w, h, answers="number")

    def tell(self, *numbers: int) -> None:
        self.add(8, *numbers, *[0] * (3 - len(numbers)), answers="number")

    def frame(self, scene: Scene, damage: list) -> None:
        self.add(9, len(damage), data=b"".join(struct.pack("<4q", *map(int, d)) for d in damage) + scene.packed(), answers="frame")

    def packed(self) -> bytes:
        return b"".join(self.data) + struct.pack("<q", 0)


def play(program, jobs: list[tuple], both: bool = True) -> list[list]:
    """Each: five numbers for the target, and a script. For each script the answers: a number, or what was shown"""
    answers = iter(program.batch([], [(*numbers, script.packed()) for numbers, script in jobs], both=both, many=True))
    out = []
    for _, script in jobs:
        out.append([])
        for kind, (a, b, _, _, data) in zip(script.kinds, answers):
            if kind == "number":
                out[-1].append(a)
            else:
                out[-1].append(Shown(ERRORS[a], OUTCOMES[b], *struct.unpack_from("<8q", data), data[64:]))
        assert len(out[-1]) == len(script.kinds)
    assert next(answers, None) is None
    return out


EVERYTHING = (-262144, -262144, 262144, 262144)
sixty_fourth = lambda v: round(v * 64) / 64


# --- Pages
def premultiplied(rng: random.Random, w: int, h: int, opaque: float = 0.3) -> np.ndarray:
    n = np.random.default_rng(rng.getrandbits(32))
    a = np.where(n.random((h, w)) < opaque, 255, n.integers(0, 256, (h, w)))
    c = n.integers(0, 256, (3, h, w)) * a // 255
    return (a << 24 | c[0] << 16 | c[1] << 8 | c[2]).astype(np.uint32)


def some_pages(rng: random.Random) -> list[tuple]:
    n = np.random.default_rng(rng.getrandbits(32))
    y, x = np.mgrid[:40, :60]
    round_one = np.clip(20 - np.hypot(x % 20 - 9.5, y % 20 - 9.5) * 2, 0, 1)
    glyphs = np.where(n.random((40, 60)) < 0.1, n.integers(0, 256, (40, 60)), round_one * 255).astype(np.uint8)
    stripes = [np.roll(glyphs, k, axis=1).astype(np.uint32) for k in (0, 1, 2)]
    clear = premultiplied(rng, 50, 30, 1)
    return [("R8Unorm", glyphs), ("LcdBgra8", stripes[0] << 16 | stripes[1] << 8 | stripes[2]), ("Bgra8Premul", premultiplied(rng, 64, 48)), ("Bgra8Premul", clear)]


def some_color(rng: random.Random, premultiply: bool = True) -> int:
    a = rng.choice((255, 255, 255, 128, rng.randrange(256)))
    c = [rng.choice((0, 255, rng.randrange(256))) for _ in range(3)]
    if premultiply:
        c = [v * a // 255 for v in c]
    return a << 24 | c[0] << 16 | c[1] << 8 | c[2]


def some_path(rng: random.Random, box: tuple) -> list[tuple]:
    point = lambda: [sixty_fourth(rng.uniform(box[0], box[2])), sixty_fourth(rng.uniform(box[1], box[3]))]
    path = [(MOVE, *point())]
    for _ in range(rng.randrange(2, 6)):
        kind = rng.choice((LINE, LINE, QUAD, CUBIC))
        path.append((kind, *(v for _ in range({LINE: 1, QUAD: 2, CUBIC: 3}[kind]) for v in point())))
    return path + [(CLOSE,)]


STEADY = "SrcOver", "SrcOver", "SrcOver", "Multiply", "Screen", "Darken", "Lighten", "Difference", "Exclusion", "Plus", "HardLight"      # those that a small difference stays small in


def some_scene(rng: random.Random, w: int, h: int, pages: list, blur: bool = False, many: int = 9, area: tuple | None = None, modes: tuple = STEADY,
               paper: float = 0.7) -> Scene:
    """Of everything a little, mostly within the area, and often with something opaque behind it all"""
    scene = Scene()
    x0, y0, x1, y1 = area or (0, 0, w, h)
    for _ in range(3):
        kind, extend = rng.randrange(3), rng.randrange(3)
        size, turn = rng.uniform(10, 1.5 * max(w, h)), rng.uniform(0, 6.3)
        m = [math.cos(turn) / size, math.sin(turn) / size, -math.sin(turn) / size, math.cos(turn) / size]
        at = rng.uniform(x0, x1), rng.uniform(y0, y1)
        dx, dy = -(m[0] * at[0] + m[2] * at[1]), -(m[1] * at[0] + m[3] * at[1])
        a, b = np.array([(some_color(rng) >> k & 255) for k in (24, 16, 8, 0)]), np.array([(some_color(rng) >> k & 255) for k in (24, 16, 8, 0)])
        t = np.linspace(0, 1, 1024)[:, None]
        ramp = np.rint(a * (1 - t) + b * t).astype(int)
        ramp[:, 1:] = np.minimum(ramp[:, 1:], ramp[:, :1])
        scene.gradients.append((kind, extend, len(scene.ramps), int((ramp[:, 0] == 255).all()), *(round(v * 2**32) for v in (m[0], m[2], dx, m[1], m[3], dy)), 0, 0))
        scene.ramps += [int(v[0]) << 24 | int(v[1]) << 16 | int(v[2]) << 8 | int(v[3]) for v in ramp]
    corners = lambda: rng.choice(((0,) * 4, (6,) * 4, tuple(rng.choice((0, 3, 9.5, 30)) for _ in range(4))))

    def some_rect(whole: float = 0.5) -> tuple:
        x, y = rng.uniform(x0 - 20, x1), rng.uniform(y0 - 20, y1)
        size = lambda: rng.choice((8, 30, 60, 60, max(w, h))) * rng.uniform(0.2, 1)
        box = x, y, x + size(), y + size()
        return tuple((round if rng.random() < whole else sixty_fourth)(v) for v in box)

    for _ in range(2):
        scene.round_clips.append((some_rect(), corners()))

    def add(depth: int, layer: bool) -> None:
        for _ in range(rng.randrange(1, many)):
            kind = rng.choice(["OpaqueRect", "OpaqueRect", "RRectSdf", "RRectSdf", "BoxShadowLut", "AtlasBlit", "GlyphMaskBlit", "GlyphMaskBlit", "CoverBlit", "SparseStripSpan", "Push", "Push"])
            clip = EVERYTHING if rng.random() < 0.8 else tuple(round(v) for v in some_rect())
            if area:
                clip = both(clip, area)
            paint = dict(gradient=rng.randrange(3)) if rng.random() < 0.3 else dict(color=some_color(rng))
            more = dict(box=some_rect(), clip=clip, round_clip=rng.choice((-1, -1, -1, 0, 1)))
            if kind == "OpaqueRect":
                more |= paint | dict(box=some_rect(1))
            elif kind == "RRectSdf":
                more |= paint | dict(radii=corners())
                if rng.random() < 0.5:
                    more |= dict(border=tuple(rng.choice((0, 1, 3.5)) for _ in range(4)) if rng.random() < 0.4 else (rng.choice((1, 2, 4)),) * 4, border_color=some_color(rng))
            elif kind == "BoxShadowLut":
                more |= dict(color=some_color(rng), radii=corners(), sigma=rng.choice((0.2, 1, 3, 8)), spread=rng.choice((0, 0, 2, -3)), move=(rng.randrange(-4, 5), rng.randrange(-2, 7)), inset=rng.random() < 0.3)
            elif kind == "AtlasBlit":
                page = rng.choice((2, 3))
                x, y = more["box"][:2]
                x, y, sx, sy = round(x), round(y), rng.randrange(20), rng.randrange(20)
                ph, pw = pages[page][1].shape
                size = rng.randrange(1, pw + 8), rng.randrange(1, ph + 8)
                more |= dict(box=(x, y, x + size[0], y + size[1]), page=page, source=(sx, sy), no_alpha=page == 3 and rng.random() < 0.7, opacity=rng.choice((255, 255, 90)),
                             radii=corners() if rng.random() < 0.3 else (0,) * 4)
                if more["no_alpha"] and any(more["radii"]):
                    more["no_alpha"] = rng.random() < 0.5
            elif kind == "GlyphMaskBlit":
                x, y = more["box"][:2]
                x, y, page = round(x), round(y), rng.randrange(2)
                more |= dict(box=(x, y, x + rng.randrange(5, 60), y + rng.randrange(5, 40)), page=page, source=(rng.randrange(20), rng.randrange(20)), color=some_color(rng, False))
            elif kind == "CoverBlit":
                x, y = more["box"][:2]
                x, y = round(x), round(y)
                more |= paint | dict(box=(x, y, x + rng.randrange(5, 60), y + rng.randrange(5, 40)), page=rng.choice((0, 0, 0, 1)), source=(rng.randrange(20), rng.randrange(20)))
            elif kind == "SparseStripSpan":
                more |= paint
                scene.paths.append((len(scene.cmds), rng.randrange(2), some_path(rng, more["box"])))
            if kind != "Push":
                scene.cmds.append(Cmd(kind, **more))
            elif depth < 4:
                kind = rng.choice(["PushClip", "PushClip", "PushLayer"] + ["PushMask"] * layer)
                if kind == "PushClip":
                    if rng.random() < 0.4:
                        scene.paths.append((len(scene.cmds), rng.randrange(2), some_path(rng, more["box"])))
                    scene.cmds.append(Cmd(kind, box=more["box"], radii=corners(), clip=clip))
                elif kind == "PushLayer":
                    sigma = rng.choice((1.5, 3, 5, 10)) if blur and rng.random() < 0.6 else 0
                    scene.cmds.append(Cmd(kind, clip=clip, opacity=rng.choice((255, 255, 100)), blend="SrcOver" if sigma else rng.choice(modes), sigma=sigma, color=some_color(rng)))
                else:
                    scene.cmds.append(Cmd(kind, clip=clip, luminance=rng.random() < 0.5))
                add(depth + 1, kind == "PushLayer")
                scene.cmds.append(Cmd("Pop"))
    if rng.random() < paper:
        scene.cmds.append(Cmd("OpaqueRect", box=tuple(area or (0, 0, w, h)), color=some_color(rng) | 0xFF000000))
    add(0, False)
    return scene


# --- What changes when one command is replaced
def pixels(box: tuple) -> tuple:
    return tuple(max(-262144, min(262144, v)) for v in (math.floor(box[0]), math.floor(box[1]), math.ceil(box[2]), math.ceil(box[3])))


def touched(c: Cmd) -> tuple:
    if c.kind in ("PushLayer", "PushMask", "Pop"):
        return EVERYTHING
    if c.kind == "BoxShadowLut" and not c.inset:
        more = 3 * c.sigma + 1 + c.spread
        return pixels((c.box[0] + c.move[0] - more, c.box[1] + c.move[1] - more, c.box[2] + c.move[0] + more, c.box[3] + c.move[1] + more))
    return pixels(c.box)


def damage_of(scene: Scene, i: int) -> tuple:
    """Where the command may be seen: within all groups around it, and all of a layer when it is in a mask"""
    path_box = EVERYTHING
    for index, _, path in scene.paths:
        if index == i:
            points = [(p[k], p[k + 1]) for _, *p in path for k in range(0, len(p), 2)]
            path_box = pixels((min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points)))
    open_ones, area = [], EVERYTHING
    for k, c in enumerate(scene.cmds[:i + 1]):
        if c.kind == "Pop":
            open_ones.pop()
        elif k == i:
            area = both(path_box if any(p[0] == i for p in scene.paths) else touched(c), c.clip)
        elif c.kind.startswith("Push"):
            open_ones.append(k)
    masked = [k for k in open_ones if scene.cmds[k].kind == "PushMask"]
    if scene.cmds[i].kind == "PushMask":
        masked.append(i)
    if masked:
        area = EVERYTHING
        open_ones = [k for k in open_ones if k < masked[0]]
    for k in open_ones:
        if not any(p[0] == k for p in scene.paths):
            area = both(area, touched(scene.cmds[k]))
        area = both(area, scene.cmds[k].clip)
    return area


def changed(rng: random.Random, scene: Scene) -> tuple[Scene, list]:
    """A few commands have moved or got another colour, and where that can be seen"""
    new = replace(scene, cmds=list(scene.cmds), paths=list(scene.paths))
    damage = []
    for _ in range(rng.choice((1, 1, 2, 4))):
        i = rng.randrange(len(new.cmds))
        c = new.cmds[i]
        if c.kind == "Pop" or not new.cmds:
            continue
        damage.append(damage_of(new, i))
        x, y = rng.randrange(-9, 10), rng.randrange(-9, 10)
        c = replace(c, box=(c.box[0] + x, c.box[1] + y, c.box[2] + x, c.box[3] + y))
        if c.kind in ("PushLayer", "GlyphMaskBlit"):
            c = replace(c, opacity=rng.randrange(256))
        elif c.gradient is None:
            c = replace(c, color=some_color(rng))
        new.cmds[i] = c
        new.paths = [(k, rule, [(v[0], *(p + (x, y)[j % 2] for j, p in enumerate(v[1:]))) for v in path] if k == i else path) for k, rule, path in new.paths]
        damage.append(damage_of(new, i))
    return new, damage
