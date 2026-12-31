"""What the library should draw, by the formulas and in floating point: the kernels' tests compare rows with it, and those of whole frames pictures."""

import math

import suite            # says where numpy is
import numpy as np

# --- Pixels: alpha, red, green, blue
split = lambda w: np.stack([w >> k & 255 for k in (24, 16, 8, 0)], axis=-1).astype(np.int64)       # alpha, red, green, blue
joined = lambda v: (v[..., 0] << 24 | v[..., 1] << 16 | v[..., 2] << 8 | v[..., 3]).astype(np.uint32)
rounded = lambda x: (2 * x + 255) // 510                    # x / 255. No product of whole numbers is just between two
over = lambda d, s: s + rounded(d * (255 - s[..., :1]))
times = lambda c, m: rounded(c * np.asarray(m)[..., None])
light = lambda v: np.where(v / 255 <= 0.04045, v / 255 / 12.92, ((v / 255 + 0.055) / 1.055) ** 2.4)
code = lambda x: 255 * np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.maximum(x, 1e-12) ** (1 / 2.4) - 0.055)


def blend(mode: str, cb: np.ndarray, cs: np.ndarray) -> np.ndarray:
    lum = lambda c: (c @ np.array([0.3, 0.59, 0.11]))[..., None]
    sat = lambda c: c.max(axis=-1, keepdims=True) - c.min(axis=-1, keepdims=True)
    hard = lambda a, b: np.where(a <= 0.5, 2 * a * b, 1 - 2 * (1 - a) * (1 - b))

    def with_lum(c, l):
        c = c + l - lum(c)
        l, n, x = lum(c), c.min(axis=-1, keepdims=True), c.max(axis=-1, keepdims=True)
        c = np.where(n < 0, l + (c - l) * l / np.where(n < 0, l - n, 1), c)
        return np.where(x > 1, l + (c - l) * (1 - l) / np.where(x > 1, x - l, 1), c)

    def with_sat(c, s):
        w = sat(c)
        return np.where(w > 0, (c - c.min(axis=-1, keepdims=True)) * s / np.where(w > 0, w, 1), 0)

    with np.errstate(divide="ignore", invalid="ignore"):
        return {"Multiply": lambda: cb * cs, "Screen": lambda: cb + cs - cb * cs, "Overlay": lambda: hard(cb, cs), "HardLight": lambda: hard(cs, cb), "Darken": lambda: np.minimum(cb, cs),
                "Lighten": lambda: np.maximum(cb, cs), "ColorDodge": lambda: np.where(cb == 0, 0, np.where(cs >= 1, 1, np.minimum(1, cb / np.where(cs < 1, 1 - cs, 1)))),
                "ColorBurn": lambda: np.where(cb >= 1, 1, np.where(cs <= 0, 0, 1 - np.minimum(1, (1 - cb) / np.where(cs > 0, cs, 1)))),
                "SoftLight": lambda: np.where(cs <= 0.5, cb - (1 - 2 * cs) * cb * (1 - cb), cb + (2 * cs - 1) * (np.where(cb <= 0.25, ((16 * cb - 12) * cb + 4) * cb, np.sqrt(cb)) - cb)),
                "Difference": lambda: np.abs(cb - cs), "Exclusion": lambda: cb + cs - 2 * cb * cs, "Hue": lambda: with_lum(with_sat(cs, sat(cb)), lum(cb)),
                "Saturation": lambda: with_lum(with_sat(cb, sat(cs)), lum(cb)), "Color": lambda: with_lum(cs, lum(cb)), "Luminosity": lambda: with_lum(cb, lum(cs))}[mode]()


# --- Rectangles with corners, borders and shadows
K = 15 / 8
FINE = np.linspace(0, 6, 60001)
FINE_ERF = np.array([math.erf(x) for x in FINE])
erfs = lambda x: np.sign(x) * np.interp(np.abs(x), FINE, FINE_ERF)


def middles(x0: int, y0: int, w: int = 96, h: int = 96) -> tuple[np.ndarray, np.ndarray]:
    return np.meshgrid(x0 + np.arange(w) + 0.5, y0 + np.arange(h) + 0.5)


def shaped(box: tuple, radii: tuple) -> tuple:
    x0, y0, x1, y1 = box
    x1, y1 = max(x0, x1), max(y0, y1)
    half = math.floor(min(x1 - x0, y1 - y0) * 32) / 64
    return (x0, y0, x1, y1), tuple(min(max(r, 0), half) for r in radii)


def distance(px: np.ndarray, py: np.ndarray, box: tuple, rx: tuple, ry: tuple) -> np.ndarray:
    """To the edge of a rectangle whose corners are quarters of ellipses, negative inside. That to an ellipse is the usual first guess, and no less than to the rectangle"""
    x0, y0, x1, y1 = box
    left, top = 2 * px < x0 + x1, 2 * py < y0 + y1
    pick = lambda r: np.where(top, np.where(left, r[0], r[1]), np.where(left, r[3], r[2]))
    a, b = pick(rx), pick(ry)
    a, b = np.where(b == 0, 0, a), np.where(a == 0, 0, b)           # a square corner
    ex, ey = np.where(left, x0 - px, px - x1), np.where(top, y0 - py, py - y1)
    qx, qy = ex + a, ey + b
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.hypot(qx / a, qy / b)
        around = np.where(a == b, np.hypot(qx, qy) - a, np.maximum((k - 1) * k / np.hypot(qx / a**2, qy / b**2), np.maximum(ex, ey)))
    return np.where((qx > 0) & (qy > 0), around, np.maximum(ex, ey))


coverage = lambda d: np.clip(0.5 - d, 0, 1) * 255


def inside_border(px: np.ndarray, py: np.ndarray, box: tuple, radii: tuple, border: tuple) -> np.ndarray:
    (x0, y0, x1, y1), radii = shaped(box, radii)
    t, r, b, l = (max(v, 0) for v in border)
    inner = x0 + l, y0 + t, x1 - r, y1 - b
    if inner[0] >= inner[2] or inner[1] >= inner[3]:
        return np.zeros_like(px)
    rx = [max(radii[i] - s, 0) for i, s in enumerate((l, r, r, l))]
    ry = [max(radii[i] - s, 0) for i, s in enumerate((t, t, b, b))]
    return coverage(distance(px, py, inner, rx, ry))


def shadow(px: np.ndarray, py: np.ndarray, box: tuple, radii: tuple, sigma: float, parts: int = 4) -> np.ndarray:
    """Four parts of the height, or very many for the true integral"""
    (x0, y0, x1, y1), radii = shaped(box, radii)
    if x0 >= x1 or y0 >= y1:
        return np.zeros_like(px)
    e = lambda d: erfs(d / (sigma * math.sqrt(2)))
    low, high = y0 - py, y1 - py
    reach = K * sigma if parts == 4 else 6 * sigma
    a, b = np.clip(-reach, low, high), np.clip(reach, low, high)
    total = 0
    for k in range(parts):
        e0, e1 = a + (b - a) * k / parts, a + (b - a) * (k + 1) / parts
        weight = e(high if k == parts - 1 else e1) - e(low if k == 0 else e0)
        y = py + (e0 + e1) / 2
        def taken(top: float, bottom: float) -> np.ndarray:
            out = 0
            for r, zone in (top, y0 + top - y), (bottom, y - y1 + bottom):
                out = np.maximum(out, r - np.sqrt(np.maximum(r * r - np.clip(zone, 0, r) ** 2, 0)))
            return out
        left, right = x0 + taken(radii[0], radii[3]), x1 - taken(radii[1], radii[2])
        total = total + weight * (e(right - px) - e(left - px)) / 4
    return np.clip(total, 0, 1) * 255


def grown(box: tuple, radii: tuple, sigma: float, dx: float, dy: float, spread: float, inset: bool) -> tuple:
    more = -spread if inset else spread
    return (box[0] + dx - more, box[1] + dy - more, box[2] + dx + more, box[3] + dy + more), tuple(r + more if r > 0 else 0 for r in radii)


# --- Outlines
MOVE, LINE, QUAD, CLOSE, CUBIC = range(5)
Shape = list[tuple]             # commands with their points, in pixels


def lines(path: Shape) -> list[np.ndarray]:
    """Closed polygons with many corners on every curve, from the points as they are packed"""
    out, points = [], []
    q = lambda v: max(-262144, min(262144, round(64 * v) / 64))
    for command, *p in path:
        p = [(q(p[i]), q(p[i + 1])) for i in range(0, len(p), 2)]
        if command == MOVE:
            out.append(points)
            points = [p[0]]
        elif command == CLOSE:
            points.append(points[0])
        elif command == LINE:
            points.append(p[0])
        else:
            a, *rest = (np.array(v) for v in (points[-1], *p))
            around = [a, *rest]
            bend = max(np.abs(u - 2 * v + w).sum() for u, v, w in zip(around, around[1:], around[2:]))
            t = np.linspace(0, 1, 2 + int(min(6000, 25 * math.sqrt(bend))))[1:, None]       # within 1/800 of a pixel
            curve = (1 - t) ** 2 * a + 2 * t * (1 - t) * rest[0] + t * t * rest[1] if command == QUAD else \
                (1 - t) ** 3 * a + 3 * t * (1 - t) ** 2 * rest[0] + 3 * t * t * (1 - t) * rest[1] + t ** 3 * rest[2]
            points += [tuple(v) for v in curve]
    out.append(points)
    return [np.array(v + [v[0]], dtype=float) for v in out if len(v) > 1]


def summed(polygons: list[np.ndarray], x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
    """The sum of the signed areas to the right of every line in every pixel"""
    w, h = x1 - x0, y1 - y0
    total = np.zeros((h, w + 1))
    for p in polygons:
        a, b = p[:-1] - (x0, y0), p[1:] - (x0, y0)
        seen = (a[:, 1] != b[:, 1]) & (np.maximum(a[:, 1], b[:, 1]) > 0) & (np.minimum(a[:, 1], b[:, 1]) < h) & (np.minimum(a[:, 0], b[:, 0]) < w)
        for (ax, ay), (bx, by) in zip(a[seen], b[seen]):
            slope = (bx - ax) / (by - ay)
            sign = 1 if by > ay else -1
            top, bottom = max(min(ay, by), 0), min(max(ay, by), h)
            rows = np.arange(math.floor(top), math.ceil(bottom))
            u, v = np.maximum(rows, top), np.minimum(rows + 1, bottom)
            for row, s, t in zip(rows, u, v):
                # Every column that the part of the line in this row goes through
                xs, xt = ax + (s - ay) * slope, ax + (t - ay) * slope
                low, high = min(xs, xt), max(xs, xt)
                columns = np.arange(max(math.floor(low), 0), min(math.floor(high) + 1, w))
                if low < 0:         # what is to the left covers the whole row
                    part = 1 if high <= 0 else -low / (high - low)
                    total[row, 0] += sign * (t - s) * part
                for c in columns:
                    p0, p1 = max(low, c), min(high, c + 1)
                    height = (t - s) * ((p1 - p0) / (high - low) if high > low else 1)
                    total[row, c] += sign * height * (c + 1 - (p0 + p1) / 2)
                    total[row, c + 1] += sign * height * ((p0 + p1) / 2 - c)
    return np.cumsum(total, axis=1)[:, :w]


def by_rule(area: np.ndarray, even_odd: bool) -> np.ndarray:
    v = np.abs(area)
    return 255 * (1 - np.abs(v % 2 - 1) if even_odd else np.minimum(v, 1))


# --- Gradients
def gradient(kind: int, x: np.ndarray, y: np.ndarray, fx: float, fr: float) -> np.ndarray:
    if kind == 0:
        return x
    if kind == 2:
        return np.arctan2(y, x) / (2 * np.pi) % 1
    if fx == fr == 0:
        return np.hypot(x, y)
    a, b, c = fx * fx - (1 - fr) ** 2, fr * (1 - fr) - (x - fx) * fx, (x - fx) ** 2 + y * y - fr * fr
    with np.errstate(divide="ignore", invalid="ignore"):
        if a == 0:
            t = c / (2 * b)
            return np.where(fr + t * (1 - fr) >= 0, t, np.nan)
        root = np.sqrt(b * b - a * c)
        t1, t2 = np.maximum((b + root) / a, (b - root) / a), np.minimum((b + root) / a, (b - root) / a)
        return np.where(fr + t1 * (1 - fr) >= 0, t1, np.where(fr + t2 * (1 - fr) >= 0, t2, np.nan))


# --- Formats
LAYOUTS = {"Bgra8Premul": (4, 16, 8, 8, 8, 0, 8, 24, 8), "Xrgb8888": (4, 16, 8, 8, 8, 0, 8, 24, 0), "Argb8888": (4, 16, 8, 8, 8, 0, 8, 24, 8), "Abgr8888": (4, 0, 8, 8, 8, 16, 8, 24, 8),
           "Xbgr8888": (4, 0, 8, 8, 8, 16, 8, 24, 0), "Bgr888": (3, 16, 8, 8, 8, 0, 8, 0, 0), "Rgb888": (3, 0, 8, 8, 8, 16, 8, 0, 0), "Rgb565": (2, 11, 5, 5, 6, 0, 5, 0, 0)}
OTHERS = [(4, 20, 10, 10, 10, 0, 10, 30, 2), (4, 0, 10, 10, 10, 20, 10, 0, 0), (2, 10, 5, 5, 5, 0, 5, 15, 1), (2, 8, 4, 4, 4, 0, 4, 12, 4), (4, 24, 8, 16, 8, 8, 8, 0, 8), (3, 16, 8, 8, 8, 0, 8, 0, 0),
          (2, 0, 16, 0, 16, 0, 16, 0, 0), (4, 16, 8, 8, 8, 0, 8, 24, 8), (2, 0, 5, 5, 6, 11, 5, 0, 0), (4, 0, 0, 0, 0, 0, 0, 0, 0)]
BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]])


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


# --- Whole pictures
def mix(a: np.ndarray, b: np.ndarray, k: np.ndarray) -> np.ndarray:
    k = np.asarray(k)[..., None]
    return rounded(a * (255 - k) + b * k)


def both(a: tuple, b: tuple) -> tuple:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


class Picture:
    """A scene (tests/scene.py) on a target of w x h pixels, command by command and pixel by pixel. `pages` are pictures of coverage, of coverage for three stripes, or of colours, with their
    formats. `behind` may give the pixels that a layer with a sigma lies on instead of a blur."""

    def __init__(self, scene, pages: list, w: int, h: int, quality: str = "Full", backdrop=None, before: int | None = None):
        self.scene, self.pages, self.w, self.h, self.quality, self.backdrop = scene, pages, w, h, quality, backdrop
        self.px, self.py = middles(0, 0, w, h)
        self.paths = {i: (even_odd, path) for i, even_odd, path in scene.paths}
        self.mates, open_ones = {}, []
        for i, c in enumerate(scene.cmds):
            if c.kind == "Pop":
                self.mates[open_ones.pop()] = i
            elif c.kind.startswith("Push"):
                open_ones.append(i)
        self.before = len(scene.cmds) if before is None else before
        self.out = np.zeros((h, w, 4), np.int64)
        self.run(0, self.before, self.out, (0, 0, w, h), True)

    def pixels(self) -> np.ndarray:
        return joined(self.out)

    def box(self, box: tuple, radii: tuple) -> np.ndarray:
        b, r = shaped(box, radii)
        return np.rint(coverage(distance(self.px, self.py, b, r, r))).astype(int)

    def outline(self, i: int) -> np.ndarray:
        even_odd, path = self.paths[i]
        return np.rint(by_rule(summed(lines(path), 0, 0, self.w, self.h), even_odd)).astype(int)

    def colours(self, c) -> np.ndarray:
        if c.gradient is None:
            return split(np.array([[c.color]]))
        kind, extend, ramp, _, xx, yx, dx, xy, yy, dy, fx, fr = self.scene.gradients[c.gradient]
        one = 2.0**32
        t = gradient(kind, (xx * self.px + yx * self.py + dx) / one, (xy * self.px + yy * self.py + dy) / one, fx / 65536, fr / 65536)
        none = np.isnan(t)
        t = np.where(none, 0, t)
        u = np.clip(t, 0, 1) if extend == 0 else t % 1 if extend == 1 else 1 - np.abs(t % 2 - 1)
        colours = split(np.array(self.scene.ramps[ramp:ramp + 1024], np.uint32)[np.minimum(np.floor(u * 1024), 1023).astype(int)])
        return np.where(none[..., None], 0, colours)

    def run(self, i: int, end: int, d: np.ndarray, clip: tuple, linear: bool) -> None:
        while i < end:
            c = self.scene.cmds[i]
            if c.kind.startswith("Push") and self.mates[i] < self.before:
                mate = self.mates[i]
                self.group(i, c, mate, d, both(clip, c.clip), linear)
                i = mate
            elif not c.kind.startswith("Push") and c.kind != "Pop":
                self.one(i, c, d, both(clip, c.clip), linear)
            i += 1

    def group(self, i: int, c, mate: int, d: np.ndarray, clip: tuple, linear: bool) -> None:
        if c.kind == "PushClip":
            was = d.copy()
            self.run(i + 1, mate, d, clip, linear)
            x0, y0, x1, y1 = max(clip[0], 0), max(clip[1], 0), max(clip[2], 0), max(clip[3], 0)
            covered = np.zeros((self.h, self.w), int)
            covered[y0:y1, x0:x1] = (self.outline(i) if i in self.paths else self.box(c.box, c.radii))[y0:y1, x0:x1]
            d[:] = mix(was, d, covered)
            return
        x0, y0, x1, y1 = (max(v, 0) for v in clip)
        opacity = c.opacity
        if c.kind == "PushLayer" and c.sigma > 0:
            if self.quality == "Full":
                d[y0:y1, x0:x1] = mix(d, self.backdrop(i, c), np.full(d.shape[:2], opacity))[y0:y1, x0:x1]
            else:
                tint = times(split(np.array([[c.color]])), np.array([[opacity]]))
                d[y0:y1, x0:x1] = over(d[y0:y1, x0:x1], tint)
        layer = np.zeros_like(d)
        self.run(i + 1, mate, layer, clip, False)
        if c.kind == "PushMask":
            v = layer
            left = (v[..., 1] * 13933 + v[..., 2] * 46871 + v[..., 3] * 4732 + 32768) >> 16 if c.luminance else v[..., 0]
            d[:] = times(d, left)
            return
        s = times(layer, np.full(d.shape[:2], opacity))
        if c.blend == "SrcOver":
            d[:] = over(d, s)
            return
        ab, a_s, cb, cs = d[..., :1] / 255, s[..., :1] / 255, d[..., 1:] / 255, s[..., 1:] / 255
        straight = lambda v, a: np.where(a > 0, v / np.where(a > 0, a, 1), 0)
        if c.blend == "Plus":
            new = np.minimum(np.concatenate([ab + a_s, cb + cs], axis=-1), 1)
        else:
            new = np.concatenate([a_s + ab - a_s * ab, cs * (1 - ab) + cb * (1 - a_s) + a_s * ab * blend(c.blend, straight(cb, ab), straight(cs, a_s))], axis=-1)
        seen = s.any(axis=-1)
        d[seen] = np.rint(new * 255).astype(int)[seen]

    def one(self, i: int, c, d: np.ndarray, clip: tuple, linear: bool) -> None:
        w, h = self.w, self.h
        inside = (self.px > clip[0]) & (self.px < clip[2]) & (self.py > clip[1]) & (self.py < clip[3])
        cut = np.full((h, w), 255) if c.round_clip < 0 else self.box(*self.scene.round_clips[c.round_clip])
        whole = [math.floor(v) for v in c.box]
        on = (self.px > whole[0]) & (self.px < whole[2]) & (self.py > whole[1]) & (self.py < whole[3])
        colours = self.colours(c) if c.kind in ("OpaqueRect", "RRectSdf", "SparseStripSpan", "CoverBlit") else split(np.array([[c.color]]))
        if c.kind == "OpaqueRect":
            cov = np.where(on, 255, 0)
        elif c.kind == "RRectSdf":
            cov = self.box(c.box, c.radii)
            if c.border_color and any(v > 0 for v in c.border):
                ring = over(colours, split(np.array([[c.border_color]])))
                colours = mix(ring, colours, np.rint(inside_border(self.px, self.py, c.box, c.radii, c.border)).astype(int))
        elif c.kind == "BoxShadowLut":
            if self.quality == "NoBlurNoShadow":
                return
            box, radii = grown(c.box, c.radii, c.sigma, *c.move, c.spread, c.inset)
            some = box[0] < box[2] and box[1] < box[3]
            cov = np.zeros((h, w)) if not some else self.box(box, radii) if c.sigma < 20 / 64 else shadow(self.px, self.py, box, radii, c.sigma)
            cov = np.rint(cov).astype(int)
            if c.inset:
                cov = rounded((255 - cov) * self.box(c.box, c.radii))
        elif c.kind == "SparseStripSpan":
            cov = self.outline(i)
        elif c.kind in ("AtlasBlit", "GlyphMaskBlit", "CoverBlit"):
            if c.page is None or self.pages[c.page] is None:
                return
            kind, page = self.pages[c.page]
            if (kind == "Bgra8Premul") != (c.kind == "AtlasBlit") or c.kind == "CoverBlit" and kind != "R8Unorm":
                return
            x, y = (self.px - 0.5).astype(int) - whole[0] + c.source[0], (self.py - 0.5).astype(int) - whole[1] + c.source[1]
            there = on & (x < page.shape[1]) & (y < page.shape[0])
            taken = page[np.where(there, y, 0), np.where(there, x, 0)]
            cov = np.where(there, 255, 0)
            if c.kind == "AtlasBlit":
                colours = split(taken)
                if any(c.radii):
                    cov = np.where(there, self.box(c.box, c.radii), 0)
                cov = rounded(cov * c.opacity) if c.round_clip < 0 else cov
            elif c.kind == "CoverBlit":
                cov = np.where(there, taken, 0).astype(int)
            else:
                self.text(c, d, taken, np.where(inside & there, cut, 0), kind, linear)
                return
        else:
            return
        cov = np.where(inside, rounded(cov * cut), 0)
        if c.kind == "AtlasBlit" and c.round_clip >= 0:
            cov = rounded(cov * c.opacity)
        d[:] = np.where((cov > 0)[..., None], over(d, times(np.broadcast_to(colours, d.shape), cov)), d)

    def text(self, c, d: np.ndarray, taken: np.ndarray, cut: np.ndarray, kind: str, linear: bool) -> None:
        ink = split(np.array([[c.color | 0xFF000000]]))
        alpha = c.color >> 24
        if kind == "R8Unorm":
            cov = np.repeat(rounded(taken.astype(int) * cut)[..., None], 3, axis=-1)
        else:
            cov = rounded(np.stack([taken >> 16 & 255, taken >> 8 & 255, taken & 255], axis=-1).astype(int) * cut[..., None])
        k = cov * alpha / 65025
        lit = np.concatenate([np.full((*d.shape[:2], 1), 255), np.rint(code(light(d[..., 1:]) * (1 - k) + light(ink[..., 1:]) * k)).astype(int)], axis=-1)
        plain = over(d, times(np.broadcast_to(ink, d.shape), rounded(cov[..., 1] * alpha)))
        new = np.where((d[..., :1] == 255) & linear, lit, plain)
        d[:] = np.where(cov.any(axis=-1, keepdims=True), new, d)
