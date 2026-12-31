"""Lists of commands for tests/scene.npk, made in Python: the fields of FbPrimCmd with their names, in pixels where it has 1/64 of them."""

from dataclasses import dataclass, field, replace
import struct

KINDS = ["OpaqueRect", "RRectSdf", "BoxShadowLut", "SparseStripSpan", "AtlasBlit", "GlyphMaskBlit", "CoverBlit", "PushClip", "PushLayer", "PushMask", "Pop", "ScrollRect"]
BLENDS = ["SrcOver", "Multiply", "Screen", "Overlay", "Darken", "Lighten", "ColorDodge", "ColorBurn", "HardLight", "SoftLight", "Difference", "Exclusion", "Hue", "Saturation", "Color",
          "Luminosity", "Plus"]
EVERYWHERE = -262144, -262144, 262144, 262144
q6 = lambda values: [round(v * 64) for v in values]


@dataclass(frozen=True)
class Cmd:
    kind: str
    box: tuple = (0, 0, 0, 0)
    color: int = 0
    radii: tuple = (0, 0, 0, 0)         # from the upper left one clockwise
    border: tuple = (0, 0, 0, 0)        # from the upper one clockwise
    border_color: int = 0
    clip: tuple = EVERYWHERE
    round_clip: int = -1
    gradient: int | None = None
    inset: bool = False
    sigma: float = 0
    spread: float = 0
    move: tuple = (0, 0)
    strips: tuple = (0, 0)
    page: int = 0
    source: tuple = (0, 0)
    no_alpha: bool = False
    opacity: int = 255
    blend: str = "SrcOver"
    luminance: bool = False

    def packed(self) -> bytes:
        move = self.move if self.kind == "ScrollRect" else q6(self.move)
        return struct.pack("<36q", KINDS.index(self.kind), self.gradient is not None, self.color, self.border_color, *self.clip, self.round_clip, *q6(self.box), *q6(self.radii), *q6(self.border),
                           self.inset, self.gradient or 0, *q6((self.sigma, self.spread)), *move, *self.strips, self.page, self.no_alpha, *self.source, self.opacity, BLENDS.index(self.blend),
                           self.luminance)


@dataclass
class Scene:
    cmds: list = field(default_factory=list)
    gradients: list = field(default_factory=list)       # tuples of the twelve fields of FbGradient
    ramps: list = field(default_factory=list)
    round_clips: list = field(default_factory=list)     # a box and radii
    paths: list = field(default_factory=list)           # the command that it is for, whether by the even-odd rule, and commands with their points in pixels

    def packed(self) -> bytes:
        out = struct.pack("<q", len(self.cmds)) + b"".join(c.packed() for c in self.cmds)
        out += struct.pack("<q", len(self.gradients)) + b"".join(struct.pack("<12q", *g) for g in self.gradients)
        out += struct.pack("<q", len(self.ramps)) + struct.pack(f"<{len(self.ramps)}I", *self.ramps)
        out += struct.pack("<q", len(self.round_clips)) + b"".join(struct.pack("<8q", *q6(box), *q6(radii)) for box, radii in self.round_clips)
        out += struct.pack("<q", len(self.paths))
        for index, even_odd, path in self.paths:
            values = [v for command, *points in path for v in (command, *q6(points))]
            out += struct.pack(f"<3q{len(values)}q", index, even_odd, len(values), *values)
        return out


def moved(c: Cmd, x: float, y: float) -> Cmd:
    return replace(c, box=(c.box[0] + x, c.box[1] + y, c.box[2] + x, c.box[3] + y))
