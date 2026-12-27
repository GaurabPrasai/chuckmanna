"""Builds the Chuckmanna fonts: Shantell Sans, plus the Greek, maths symbols
and maths layout data (OpenType MATH table) that LaTeX-style formulas need.

Letters come from Shantell Sans, common symbols are drawn as pen strokes
(symbols.py), and rare symbols come from Noto Sans Math, softened to match.
All of it is under the SIL Open Font License (OFL.txt).

Runs the same on Windows and Linux:
    pip install fonttools brotli shapely numpy
    python build_font.py [output folder]
"""
import json
import math
import random
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.otlLib.builder import buildLookup, buildMathTable, buildSingleSubstSubtable
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import otTables
from fontTools.ttLib.tables._g_l_y_f import GlyphCoordinates
import numpy as np
from shapely import affinity as af, transform
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

import symbols

HERE = Path(__file__).resolve().parent
FAMILY = "Chuckmanna"
VERSION = "1.000"
STYLES = ("Regular", "Italic", "Bold", "BoldItalic", "Light", "LightItalic")
# Each weight is a blend of two Shantell Sans weights (lighter, heavier, how far
# between). Light goes a little past Shantell Sans's own lightest weight.
BLENDS = {"Light": (300, 400, -0.6), "Regular": (300, 400, 0.2), "Bold": (500, 600, 0.2)}
AXIS = 335  # height of Shantell Sans's minus sign, which formulas centre on
LEAN = math.tan(math.radians(11))
PEN_ANGLE, PEN_FLAT = 40, 0.88


# ---------------------------------------------------------------- pen strokes
def parse(stroke):
    runs, run = [], []
    for token in stroke.split():
        x, y = (float(v) for v in token.rstrip("!").split(","))
        run.append((x, y))
        if token.endswith("!"):
            runs.append(run)
            run = [(x, y)]
    if len(run) > 1:
        runs.append(run)
    return runs


def smooth(points, steps=10):
    """Centripetal Catmull-Rom curve through the points."""
    if len(points) < 3:
        return points
    a, b, y, z = points[0], points[1], points[-2], points[-1]
    pts = [(2 * a[0] - b[0], 2 * a[1] - b[1]), *points, (2 * z[0] - y[0], 2 * z[1] - y[1])]
    out = [a]

    def mix(p, q, tp, tq, t):
        return tuple(((tq - t) * u + (t - tp) * v) / (tq - tp) for u, v in zip(p, q))

    for p0, p1, p2, p3 in zip(pts, pts[1:], pts[2:], pts[3:]):
        t0 = 0.0
        t1 = t0 + max(math.dist(p0, p1), 1e-6) ** 0.5
        t2 = t1 + max(math.dist(p1, p2), 1e-6) ** 0.5
        t3 = t2 + max(math.dist(p2, p3), 1e-6) ** 0.5
        for i in range(1, steps + 1):
            t = t1 + (t2 - t1) * i / steps
            q1, q2, q3 = mix(p0, p1, t0, t1, t), mix(p1, p2, t1, t2, t), mix(p2, p3, t2, t3, t)
            out.append(mix(mix(q1, q2, t0, t2, t), mix(q2, q3, t1, t3, t), t1, t2, t))
    return out


def ink_lines(lines, width):
    """Ink lines with a slightly flat, tilted, round-ended pen."""
    parts = []
    for line in lines:
        dot = math.dist(line[0], line[-1]) < 5 and len(line) == 2
        turned = af.scale(af.rotate(LineString(line), -PEN_ANGLE, (0, 0)), 1, 1 / PEN_FLAT, origin=(0, 0))
        wet = turned.buffer(width / 2 * (1.2 if dot else 1), 8)
        parts.append(af.rotate(af.scale(wet, 1, PEN_FLAT, origin=(0, 0)), PEN_ANGLE, (0, 0)))
    return unary_union(parts)


def ink(strokes, width, fit=lambda x, y: (x, y)):
    return ink_lines([[fit(x, y) for x, y in smooth(run)] for s in strokes for run in parse(s)], width)


def edit(strokes, change):
    """Mirror or strike through a symbol, working on its strokes."""
    pts = [(p, t.endswith("!")) for s in strokes for t in s.split() for p in [t.rstrip("!").split(",")]]
    xs = [float(p[0]) for p, _ in pts]
    lo, hi = min(xs), max(xs)
    if change == "mirror":
        def flip(t):
            x, y = t.rstrip("!").split(",")
            return f"{lo + hi - float(x)},{y}" + ("!" if t.endswith("!") else "")
        return [" ".join(flip(t) for t in s.split()) for s in strokes]
    mid = (lo + hi) / 2
    return [*strokes, f"{mid + 130},620 {mid + 10},310 {mid - 130},-20"]


# ------------------------------------------------------------- font outlines
def read_shape(font, name, steps=5):
    """A glyph's outline from a TrueType font, as a filled shape."""
    glyphs = font.getGlyphSet()
    pen = DecomposingRecordingPen(glyphs)
    glyphs[name].draw(pen)
    rings, ring = [], []
    for op, args in pen.value:
        if op == "moveTo":
            ring = [args[0]]
        elif op == "lineTo":
            ring.append(args[0])
        elif op == "qCurveTo":
            args = list(args)
            if args[-1] is None:
                args.pop()
                start = ((args[-1][0] + args[0][0]) / 2, (args[-1][1] + args[0][1]) / 2)
                ring, args = [start], args + [start]
            for i, (cx, cy) in enumerate(args[:-1]):
                sx, sy = ring[-1]
                nx, ny = args[i + 1]
                ex, ey = (nx, ny) if i == len(args) - 2 else ((cx + nx) / 2, (cy + ny) / 2)
                for k in range(1, steps + 1):
                    t = k / steps
                    ring.append(((1 - t) ** 2 * sx + 2 * t * (1 - t) * cx + t * t * ex,
                                 (1 - t) ** 2 * sy + 2 * t * (1 - t) * cy + t * t * ey))
        elif op in ("closePath", "endPath") and len(ring) > 2:
            rings.append(ring)
    solid, holes = [], []
    for r in rings:
        area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(r, r[1:] + r[:1]))
        (holes if area > 0 else solid).append(Polygon(r).buffer(0))
    return unary_union(solid).difference(unary_union(holes))


def write_glyph(shape):
    pen = TTGlyphPen(None)
    shape = shape.simplify(0.8)
    for poly in getattr(shape, "geoms", [shape]):
        if poly.is_empty or poly.area < 60:
            continue
        for ring, outer in ((poly.exterior, True), *((r, False) for r in poly.interiors)):
            pts = [(round(x), round(y)) for x, y in ring.coords[:-1]]
            pts = [p for i, p in enumerate(pts) if p != pts[i - 1]]
            if len(pts) < 3:
                continue
            area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
            if (area > 0) == outer:
                pts.reverse()
            pen.moveTo(pts[0])
            for p in pts[1:]:
                pen.lineTo(p)
            pen.closePath()
    return pen.glyph()


def soften(shape, grow, seed):
    """Round a printed symbol's corners, match the pen weight and add a slight hand wobble."""
    core = shape.buffer(-16, join_style="mitre").buffer(16 + grow, 6)
    shape = unary_union([core, shape.buffer(grow * 0.6 + 1, 4)])
    rnd = random.Random(seed)
    p, q = rnd.uniform(0, 6.28), rnd.uniform(0, 6.28)
    return transform(shape.segmentize(45), lambda x, y: (x + 6 * np.sin(y / 150 + p), y + 6 * np.sin(x / 170 + q)), interleaved=False)


def blend(style):
    """Shantell Sans at a weight between two of its own."""
    light, heavy, t = BLENDS[style.replace("Italic", "") or "Regular"]
    slant = "Italic" if "Italic" in style else ""
    font, other = (TTFont(HERE / "sources" / f"ShantellSans-{w}{slant}.ttf") for w in (light, heavy))
    for name in font.getGlyphOrder():
        a, b = font["glyf"][name], other["glyf"][name]
        if a.isComposite():
            for p, q in zip(a.components, b.components):
                p.x, p.y = round(p.x + (q.x - p.x) * t), round(p.y + (q.y - p.y) * t)
        elif a.numberOfContours > 0:
            a.coordinates = GlyphCoordinates([(x + (u - x) * t, y + (v - y) * t) for (x, y), (u, v) in zip(a.coordinates, b.coordinates)])
            a.coordinates.toInt()
    for name in font.getGlyphOrder():
        glyph = font["glyf"][name]
        glyph.recalcBounds(font["glyf"])
        wide = font["hmtx"][name][0]
        font["hmtx"][name] = (max(0, round(wide + (other["hmtx"][name][0] - wide) * t)), getattr(glyph, "xMin", 0))
    return font


def pen_width(font):
    """How thick the font's own strokes are, so drawn symbols can match."""
    names = font.getBestCmap()
    widths = [2 * s.area / s.length for s in (read_shape(font, names[ord(c)]) for c in "onhlxe")]
    return sum(widths) / len(widths) * 1.05


# ------------------------------------------------------- stretching brackets
def bow(height, width, left=True, n=24):
    pts = [(width * abs(2 * i / n - 1) ** 2.1, height * i / n) for i in range(n + 1)]
    return [pts if left else [(width - x, y) for x, y in pts]]


def brace(height, w):
    h, m = height, height / 2
    half = [(w, 0), (w * .68, h * .012), (w * .50, h * .07), (w * .47, h * .2), (w * .46, h * .36), (w * .34, h * .46), (0, m)]
    return [smooth(half), smooth([(x, h - y) for x, y in reversed(half)])]


def flip_x(lines):
    right = max(x for line in lines for x, _ in line)
    return [[(right - x, y) for x, y in line] for line in lines]


def tall_lines(char, h):
    """The strokes for one bracket at a given height."""
    w = 95 + 0.055 * h
    if char in "()":
        return bow(h, w * 1.15, char == "(")
    if char in "{}":
        lines = brace(h, w * 1.25)
        return lines if char == "{" else flip_x(lines)
    if char in "[⌊⌈":
        lines = [[(4, 0), (0, h / 2), (5, h)]]
        lines += [[(4, 0), (w, 4)]] if char != "⌈" else []
        lines += [[(5, h), (w, h + 3)]] if char != "⌊" else []
        return lines
    if char in "]⌋⌉":
        return flip_x(tall_lines({"]": "[", "⌋": "⌊", "⌉": "⌈"}[char], h))
    if char == "⟦":
        return [*tall_lines("[", h), [(80, 0), (78, h)]]
    if char == "⟧":
        return flip_x(tall_lines("⟦", h))
    if char == "⟨":
        return [[(w * 1.2, 0), (0, h / 2), (w * 1.2, h)]]
    if char == "⟩":
        return flip_x(tall_lines("⟨", h))
    if char == "|":
        return [[(0, 0), (4, h)]]
    if char == "‖":
        return [[(0, 0), (4, h)], [(170, 0), (174, h)]]
    if char == "/":
        return [[(0, 0), (h * 0.42, h)]]
    if char == "\\":
        return flip_x(tall_lines("/", h))
    head = 130
    up = [[(0, h - head), (head, h), (2 * head, h - head)]]
    down = [[(0, head), (head, 0), (2 * head, head)]]
    if char in "↑↓↕":
        return [[(head, 0), (head, h)]] + (up if char != "↓" else []) + (down if char != "↑" else [])
    if char in "⇑⇓⇕":
        lo, hi = (60 if char != "⇑" else 0), (h - 60 if char != "⇓" else h)
        return [[(head - 65, lo), (head - 65, hi)], [(head + 65, lo), (head + 65, hi)]] + \
            (up if char != "⇓" else []) + (down if char != "⇑" else [])
    raise ValueError(char)


TALL = "()[]{}⟨⟩⌊⌋⌈⌉⟦⟧|‖/\\↑↓↕⇑⇓⇕"
TALL_SIZES = (1300, 1550, 1800, 2100, 2400, 2750, 3100)
ALSO_TALL = {"∣": "|", "∥": "‖"}


def tall_parts(char, c):
    """Pieces for brackets of any height: (lines, repeats, start overlap, end overlap), bottom to top."""
    w = 270
    e = 700
    ext = [[(0, 0), (0, e)]]
    if char in "(":
        lo = [smooth([(w, 0), (w * .5, 190), (w * .16, 420), (0, 700), (0, 700 + c)])]
        hi = [[(x, 700 + c - y) for x, y in lo[0]]]
        return [(lo, 0, 0, c), (ext, 1, c, c), (hi, 0, c, 0)]
    if char == "{":
        x = 130
        lo = [smooth([(x + 140, 0), (x + 60, 25), (x + 8, 130), (x, 300), (x, 300 + c)])]
        hi = [[(a, 300 + c - b) for a, b in lo[0]]]
        k = c + 260
        mid = [smooth([(x, 0), (x, c), (x - 12, c + 110), (x - 60, c + 215), (0, k)]),
               smooth([(0, k), (x - 60, k + 45), (x - 12, k + 150), (x, k + 260), (x, k + 260 + c)])]
        ext = [[(x, 0), (x, e)]]
        return [(lo, 0, 0, c), (ext, 1, c, c), (mid, 0, c, c), (ext, 1, c, c), (hi, 0, c, 0)]
    if char in "[⌊⌈":
        foot, head = [[(0, 0), (0, e)], [(0, 0), (w, 4)]], [[(0, 0), (0, e)], [(0, e), (w, e + 3)]]
        return [(foot if char != "⌈" else ext, 0, 0, c), (ext, 1, c, c), (head if char != "⌊" else ext, 0, c, 0)]
    if char == "|":
        return [(ext, 0, 0, c), (ext, 1, c, c)]
    if char in "‖⟦":
        two = [[(0, 0), (0, e)], [(170 if char == "‖" else 85, 0), (170 if char == "‖" else 85, e)]]
        if char == "‖":
            return [(two, 0, 0, c), (two, 1, c, c)]
        return [(two + [[(0, 0), (w, 4)]], 0, 0, c), (two, 1, c, c), (two + [[(0, e), (w, e + 3)]], 0, c, 0)]
    if char in ")}]⌋⌉⟧":
        left = tall_parts(dict(zip(")}]⌋⌉⟧", "({[⌊⌈⟦"))[char], c)
        right = max(x for lines, *_ in left for line in lines for x, _ in line)
        return [([[(right - x, y) for x, y in line] for line in lines], *rest) for lines, *rest in left]
    if char in "↑↓↕⇑⇓⇕":
        xs = (130,) if char in "↑↓↕" else (65, 195)
        gap = 0 if char in "↑↓↕" else 60
        stem = [[(x, 0), (x, e)] for x in xs]
        top = [[(x, 0), (x, e - gap)] for x in xs] + [[(0, e - 130), (130, e), (260, e - 130)]]
        low = [[(x, gap), (x, e)] for x in xs] + [[(0, 130), (130, 0), (260, 130)]]
        return [(low if char in "↓↕⇓⇕" else stem, 0, 0, c), (stem, 1, c, c), (top if char in "↑↕⇑⇕" else stem, 0, c, 0)]
    return None


# --------------------------------------------------- widening accents and bars
def wide_lines(char, w):
    if char == "^":
        return [[(0, 0), (w / 2, 75 + w * .06), (w, 0)]]
    if char == "ˇ":
        return [[(0, 75 + w * .06), (w / 2, 0), (w, 75 + w * .06)]]
    if char == "~":
        k = 45 + w * .03
        return [smooth([(0, 0), (w * .22, k), (w * .5, k * .5), (w * .78, 0), (w, k)])]
    if char == "¯":
        return [[(0, 0), (w / 2, 5), (w, 2)]]
    if char in "→←↔":
        head = min(120, w * .24)
        lines = [[(0, head), (w, head)]]
        lines += [[(w - head, 2 * head), (w, head), (w - head, 0)]] if char != "←" else []
        lines += [[(head, 2 * head), (0, head), (head, 0)]] if char != "→" else []
        return lines
    if char in "⇒⇐⇔":
        lo, hi = (70 if char != "⇒" else 0), (w - 70 if char != "⇐" else w)
        lines = [[(lo, 70), (hi, 70)], [(lo, 250), (hi, 250)]]
        lines += [[(w - 180, 340), (w, 160), (w - 180, -20)]] if char != "⇐" else []
        lines += [[(180, 340), (0, 160), (180, -20)]] if char != "⇒" else []
        return lines
    if char in "⏞⏟":
        lines = [[(y, x) for x, y in line] for line in brace(w, 190)]
        return lines if char == "⏟" else [[(x, 190 - y) for x, y in line] for line in lines]
    if char in "⏜⏝":
        line = [(w * i / 24, 170 * (1 - abs(i / 12 - 1) ** 2.1)) for i in range(25)]
        return [line if char == "⏜" else [(x, 170 - y) for x, y in line]]
    if char in "⎴⎵":
        return [[(0, 0), (0, 130), (w, 133), (w, 0)] if char == "⎴" else [(0, 130), (0, 0), (w, 3), (w, 130)]]
    raise ValueError(char)


WIDE = "^ˇ~¯→←↔⇒⇐⇔⏞⏟⏜⏝⎴⎵"
ALSO_WIDE = {"\u02c6": "^", "\u0302": "^", "\u02c7": "ˇ", "\u030c": "ˇ", "\u02dc": "~", "\u0303": "~", "\u203e": "¯",
             "\u0304": "¯", "\u0305": "¯", "\u20d7": "→", "\u20d6": "←", "\u20e1": "↔", "\u23af": "¯", "_": "¯",
             "\u0332": "¯", "\u27f6": "→", "\u27f5": "←", "\u27f7": "↔", "\u27f9": "⇒", "\u27f8": "⇐", "\u27fa": "⇔"}
WIDE_SIZES = {"^": (500, 800, 1200, 1700, 2300), "ˇ": (500, 800, 1200, 1700, 2300), "~": (500, 800, 1200, 1700, 2300),
              "¯": (350, 500, 800)}


def wide_parts(char, c):
    e = 600
    if char == "¯":
        bar = [[(0, 0), (e, 0)]]
        return [(bar, 0, 0, c), (bar, 1, c, c)]
    if char in "→←↔⇒⇐⇔":
        ys, h = ((120,), 120) if char in "→←↔" else ((70, 250), 180)
        mid = h if len(ys) == 1 else 160
        gap = 0 if len(ys) == 1 else 70
        bar = [[(0, y), (e, y)] for y in ys]
        right = [[(0, y), (e - gap, y)] for y in ys] + [[(e - h, mid + h), (e, mid), (e - h, mid - h)]]
        left = [[(gap, y), (e, y)] for y in ys] + [[(h, mid + h), (0, mid), (h, mid - h)]]
        return [(left if char in "←↔⇐⇔" else bar, 0, 0, c), (bar, 1, c, c), (right if char in "→↔⇒⇔" else bar, 0, c, 0)]
    if char in "⏞⏟⏜⏝⎴⎵":
        tall = {"⏞": "}", "⏟": "{", "⏜": ")", "⏝": "(", "⎴": "]", "⎵": "["}[char]
        return [([[(y, x) for x, y in line] for line in lines], *rest) for lines, *rest in tall_parts(tall, c)]
    return None


# ------------------------------------------------------------------ the fonts
LATIN = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
GREEK = "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡϴΣΤΥΦΧΨΩ∇αβγδεζηθικλμνξοπρςστυφχψω∂ϵϑϰϕϱϖ"
LOOKALIKES = dict(zip("ΑΒΕΖΗΙΚΜΝΟΡΤΧο", "ABEZHIKMNOPTXo"), ϴ="Θ")
# Start of each maths alphabet: letters, Greek, digits, and which style draws it.
ALPHABETS = [(0x1D400, 0x1D6A8, 0x1D7CE, "bold"), (0x1D434, 0x1D6E2, None, "italic"), (0x1D468, 0x1D71C, None, "bolditalic"),
             (0x1D5A0, None, 0x1D7E2, "plain"), (0x1D5D4, 0x1D756, 0x1D7EC, "bold"), (0x1D608, None, None, "italic"),
             (0x1D63C, 0x1D790, None, "bolditalic")]
RAISED = {**dict(zip("+−=()abcdefghijklmnoprstuvwxyzABDEGHIJKLMNOPRTUVW", "⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂ")),
          "β": "ᵝ", "γ": "ᵞ", "δ": "ᵟ", "θ": "ᶿ", "φ": "ᵠ", "χ": "ᵡ"}
LOWERED = {**dict(zip("+−=()aehijklmnoprstuvx", "₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")), "β": "ᵦ", "γ": "ᵧ", "ρ": "ᵨ", "φ": "ᵩ", "χ": "ᵪ"}
BIG = {"∑": "∑", "∏": "∏", "∐": "∐", "∫": "∫", "⋃": "⋃", "⋂": "⋂", "⋁": "⋁", "⋀": "⋀", "∬": "∫∫", "∭": "∫∫∫", "∮": "∫o",
       "∯": "∫∫o", "∰": "∫∫∫o", "⨁": "O+", "⨂": "Ox", "⨀": "O.", "⨄": "⋃+", "⨆": "⊔"}


def build(style, out):
    bold, italic = style.startswith("Bold"), style.endswith("Italic")
    weight = "Light" if style.startswith("Light") else ""
    lean = LEAN if italic else 0.0
    sources = {s: blend(s) for s in STYLES}
    pens = {s: pen_width(f) for s, f in sources.items()}
    pen = pens[style]
    font = sources[style]
    font_cmap = font.getBestCmap()
    noto = TTFont(HERE / "sources" / "NotoSansMath.ttf")
    noto_cmap = noto.getBestCmap()
    order, cmap = list(font.getGlyphOrder()), dict(font_cmap)
    glyf, hmtx = font["glyf"], font["hmtx"]
    glyphs = {}
    italics, accents, extended = {}, {}, set()

    def put(name, shape, advance=None, side=None, code=None, slant=None):
        """Add a glyph. With `side`, its width is worked out from the shape."""
        if side is not None:
            flat = af.affine_transform(shape, [1, -(lean if slant is None else slant), 0, 1, 0, 0])
            x0, _, x1, _ = flat.bounds
            shape, advance = af.translate(shape, side - x0), x1 - x0 + 2 * side
        glyphs[name] = write_glyph(shape)
        glyphs[name].recalcBounds(glyf)
        hmtx[name] = (round(advance), 0)
        order.append(name)
        if code is not None:
            cmap[code] = name
        return shape

    def slanted(shape, k=None):
        return af.affine_transform(shape, [1, lean if k is None else k, 0, 1, 0, 0])

    # 1. Greek and other letters, drawn upright or slanted, regular or bold.
    lo, hi = pen / 2 - 12, 498 - pen / 2

    def letter(char, slant, width):
        a, b = width / 2 - 12, 498 - width / 2
        k = (b - a) / 490
        wide = 1 + max(0, width - 90) * 0.0013
        return ink(symbols.LETTERS[char], width, lambda x, y: (x * wide + slant * (a + y * k), a + y * k))

    for char in symbols.LETTERS:
        if ord(char) not in cmap:
            put(f"u{ord(char):04X}", letter(char, lean, pen), side=48, code=ord(char))
    for char, same in LOOKALIKES.items():
        cmap.setdefault(ord(char), cmap[ord(same)])
    cmap[0x3BC] = cmap.get(0x3BC, cmap[0xB5])
    for a, b in ((0x3A3, 0x2211), (0x394, 0x2206), (0x3A9, 0x2126), (0x3F4, 0x398), (0x3D2, 0x3A5)):
        if b in cmap and a not in cmap:
            cmap[a] = cmap[b]
    # Sigma the letter is cap height; the sum sign is taller.
    sigma = ink(["500,715 280,705 70,700! 190,530 330,360! 180,180 40,10! 280,8 530,30"], pen,
                lambda x, y: (x + lean * (lo + y * .93), lo + y * (hi - lo) / 490))
    put("u03A3", sigma, side=48, code=0x3A3)

    # 2. Common symbols, centred on the maths axis.
    strokes = dict(symbols.SYMBOLS)
    for new, base, change in symbols.DERIVED:
        strokes[new] = edit(strokes[base] if base in strokes else symbols.LETTERS[base], change)
    strokes["∄"] = edit(strokes["∃"], "slash")
    op_pen = pen * (0.88 if bold else 0.93)

    def symbol(char):
        return ink(strokes[char], op_pen, lambda x, y: (x + lean * (y + AXIS - 300), y + AXIS - 300))

    for char in strokes:
        name = f"u{ord(char):04X}"
        put(name, symbol(char), side=60, code=ord(char))

    # 3. Raised and lowered letters, and circled numbers.
    small = 0.62
    for table, dy in ((RAISED, 330), (LOWERED, -150)):
        for char, code in table.items():
            if ord(code) in font_cmap:
                continue
            shape = read_shape(font, font_cmap[ord(char)]) if ord(char) in font_cmap else letter(char, lean, pen)
            shape = af.scale(shape, small, small, origin=(0, 0)).buffer(pen * 0.13)
            put(f"u{ord(code):04X}", af.translate(shape, lean * dy, dy), side=26, code=ord(code))
    for n in range(1, 21):
        parts, x = None, 0
        for d in str(n):
            shape = af.scale(read_shape(font, font_cmap[ord(d)]), .60 if n < 10 else .46, .60, origin=(0, 0))
            shape = shape if parts is None else af.translate(shape, parts.bounds[2] - shape.bounds[0] + 25)
            parts = shape if parts is None else parts.union(shape)
        x0, y0, x1, y1 = parts.bounds
        ring = ink(["455,770 200,690 45,420 85,130 310,-60 600,-20 790,220 765,530 610,720 440,772"], pen * .8)
        parts = af.translate(parts, 418 - (x0 + x1) / 2, 355 - (y0 + y1) / 2)
        put(f"u{0x245F + n:04X}", ring.union(parts), side=50, code=0x245F + n, slant=0)

    # 4. Rare symbols, from Noto Sans Math.
    grow = (op_pen - 64) / 2
    skip = (range(0x600, 0x700), range(0x400, 0x530), range(0x1EE00, 0x1EF00), range(0xFB00, 0xFE00))
    alphabets = {}
    for start, greek, digits, look in ALPHABETS:
        for i, ch in enumerate(LATIN):
            alphabets[start + i] = (ch, look)
        for i, ch in enumerate(GREEK if greek else ""):
            alphabets[greek + i] = (ch, look)
        for i in range(10 if digits else 0):
            alphabets[digits + i] = (str(i), look)
    del alphabets[0x1D455]
    alphabets[0x210E] = ("h", "italic")
    for code, name in noto_cmap.items():
        if code in cmap or code in alphabets or any(code in r for r in skip) or code < 0x300:
            continue
        shape = read_shape(noto, name)
        width = noto["hmtx"][name][0]
        if shape.is_empty:
            put(f"u{code:04X}", shape, width, code=code)
            continue
        alphabet = code >= 0x1D400 or 0x2100 <= code < 0x2150
        operator = 0x2190 <= code < 0x2300 or 0x27C0 <= code < 0x2C00
        doubled = "DOUBLE-STRUCK" in unicodedata.name(chr(code), "")
        shape = soften(shape, (3 if bold else 0) if doubled else (8 if bold else 2) if alphabet else grow, code)
        if operator:
            shape = af.translate(af.scale(shape, 1.1, 1.1, origin=(0, 277)), 0, AXIS - 277)
            width *= 1.1
        put(f"u{code:04X}", slanted(shape), width + 14, code=code)

    # 5. Maths alphabets: bold, italic and so on, in the handwriting itself.
    def master(look):
        return ("Bold" if bold or "bold" in look else weight) + ("Italic" if italic or "italic" in look else "") or "Regular"

    made = {}
    for code, (char, look) in alphabets.items():
        source = master(look)
        char = LOOKALIKES.get(char, char)
        if source == style:
            cmap[code] = cmap[ord(char)]
            continue
        if (char, source) not in made:
            name = f"u{ord(char):04X}.{source.lower()}"
            other = sources[source]
            in_source = other.getBestCmap().get(ord(char))
            if in_source and char not in "Σ∑":
                put(name, read_shape(other, in_source), other["hmtx"][in_source][0])
            else:
                s, w = (LEAN if "Italic" in source else 0), pens[source]
                if char in symbols.LETTERS:
                    put(name, letter(char, s, w), side=48, slant=s)
                elif char == "∇":
                    put(name, ink(strokes["∇"], w * .9, lambda x, y: (x + s * y, y)), side=48, slant=s)
                else:
                    put(name, ink(["500,715 280,705 70,700! 190,530 330,360! 180,180 40,10! 280,8 530,30"], w,
                                  lambda x, y: (x + s * y, w / 2 - 12 + y * .9)), side=48, slant=s)
            made[char, source] = name
        cmap[code] = made[char, source]

    # 6. Shapes that stretch: brackets, roots, arrows, braces and accents.
    vert, vert_parts, horiz, horiz_parts = {}, {}, {}, {}
    stretch_pen = pen * 0.92
    join = round(pen * 1.2)

    def bounds(name):
        g = glyphs.get(name) or glyf[name]
        if name not in glyphs:
            g.recalcBounds(glyf)
        return g.xMin, g.yMin, g.xMax, g.yMax

    def up_down(name):
        _, y0, _, y1 = bounds(name)
        return y1 - y0

    def assembly(parts, tag, tall):
        pieces = []
        drawn = [ink_lines(lines, stretch_pen) for lines, *_ in parts]
        x0 = min(s.bounds[0 if tall else 1] for s in drawn)
        x1 = max(s.bounds[2 if tall else 3] for s in drawn)
        for i, (shape, (_, repeat, start, end)) in enumerate(zip(drawn, parts)):
            bx0, by0, bx1, by1 = shape.bounds
            # Repeated pieces must be the same glyph, or WebKit ignores them all.
            first = next(j for j, (lines, *_) in enumerate(parts) if lines == parts[i][0])
            name = f"{tag}.part{first}"
            if first != i:
                size = pieces[first][4]
            elif tall:
                put(name, af.translate(shape, 45 - x0, -by0), x1 - x0 + 90)
                size = by1 - by0
            else:
                put(name, af.translate(shape, -bx0, -x0), bx1 - bx0)
                size = bx1 - bx0
            pieces.append((name, repeat, start, end, round(size)))
        return pieces

    for char in TALL:
        if ord(char) not in cmap or char in "⇑⇓⇕⟦⟧⌊⌋⌈⌉":
            lines = tall_lines(char, 960)
            k = min(lean, .2)
            shape = ink_lines([[(x + k * y, y + AXIS - 480) for x, y in line] for line in lines], stretch_pen)
            put(f"u{ord(char):04X}.tall0", shape, side=50, code=ord(char), slant=k)
        base = cmap[ord(char)]
        sizes = [(base, up_down(base))]
        for i, h in enumerate(TALL_SIZES, 1):
            k = min(lean, 190 / h) if lean and char not in "/\\" else 0
            shape = ink_lines([[(x + k * y, y + AXIS - h / 2) for x, y in line] for line in tall_lines(char, h)], stretch_pen)
            name = f"u{ord(char):04X}.tall{i}"
            put(name, shape, side=50, slant=k)
            sizes.append((name, up_down(name)))
        vert[base] = sizes
        extended.update(n for n, _ in sizes)
        parts = tall_parts(char, join)
        if parts:
            vert_parts[base] = (assembly(parts, f"u{ord(char):04X}", True), 0)
    for char, same in ALSO_TALL.items():
        base = cmap[ord(char)]
        same = cmap[ord(same)]
        vert[base] = [(base, up_down(base)), *vert[same][1:]]
        vert_parts[base] = vert_parts[same]

    # The root sign ends flat at its top right, where the bar over the root begins.
    bar = round(pen * 0.86)

    def root(h, k):
        pts = [(0, h * .40), (62, h * .46), (175, 0), (330 + .03 * h, h - bar), (520 + .03 * h, h - bar)]
        shape = ink_lines([[(x + k * y, y) for x, y in pts]], stretch_pen)
        edge = 395 + .03 * h + k * h
        shape = shape.intersection(box(-1e4, -1e4, edge + 12, 1e4))
        x0 = shape.bounds[0]
        top = shape.bounds[3]
        return af.translate(shape, 45 - x0, -top), edge + 45 - x0

    base = cmap[0x221A]
    sizes = []
    for i, h in enumerate((760, 1000, 1300, 1550, 1800, 2100, 2400, 2750, 3100)):
        shape, width = root(h, min(lean, 190 / h) if lean else 0)
        name = f"u221A.tall{i}"
        put(name, af.translate(shape, 0, AXIS + (shape.bounds[3] - shape.bounds[1]) / 2), width)
        sizes.append((name, up_down(name)))
    cmap[0x221A] = sizes[0][0]
    vert[sizes[0][0]] = sizes
    foot = [[(0, 560), (70, 630), (215, 0), (300, 520), (300, 1000)]]
    stem = [[(300, 0), (300, 700)]]
    top = [[(300, 0), (300, 500), (520, 500)]]
    drawn = [ink_lines(p, stretch_pen) for p in (foot, stem, top)]
    drawn[2] = drawn[2].intersection(box(-1e4, -1e4, 402, 1e4))
    pieces = []
    for i, (shape, repeat, start, end) in enumerate(zip(drawn, (0, 1, 0), (0, join, join), (join, join, 0))):
        shape = af.translate(shape, 45 - drawn[0].bounds[0], -shape.bounds[1])
        put(f"u221A.part{i}", shape, 390 + 45 - drawn[0].bounds[0])
        pieces.append((f"u221A.part{i}", repeat, start, end, round(shape.bounds[3])))
    vert_parts[sizes[0][0]] = (pieces, 0)

    # Big operators have a second, larger drawing for formulas on their own line.
    for char, recipe in BIG.items():
        lines, x = [], 0.0

        def add(key, scale=1.0):
            got = [smooth(run) for s in symbols.BIG_OPERATORS[key] for run in parse(s)]
            lines.extend([(px + x, py) for px, py in line] for line in got)

        if recipe[0] == "∫":
            for c in recipe:
                if c == "∫":
                    add("∫")
                    x += 290
            if recipe[-1] == "o":
                mid, wide = (x - 290) / 2 + 228, (x - 290) / 2 + 190
                lines.append([(mid + wide * math.cos(t / 12 * math.pi), 500 + 170 * math.sin(t / 12 * math.pi)) for t in range(25)])
        elif recipe[0] == "O":
            add("O")
            lines += {"+": [[(70, 495), (910, 505)], [(485, 960), (490, 40)]], "x": [[(190, 190), (800, 810)], [(800, 190), (190, 810)]],
                      ".": [[(490, 501), (491, 500)]]}[recipe[1]]
        elif recipe == "⊔":
            lines.append([(60, 980), (65, 15), (745, 18), (750, 985)])
        else:
            add(recipe[0])
            if recipe[1:] == "+":
                lines += [[(230, 500), (580, 505)], [(405, 680), (405, 320)]]
        # Every size is drawn with the same pen, so bigger ones don't look bolder.
        def at(scale, width):
            around = [[(px * scale, (py - 500) * scale + AXIS) for px, py in line] for line in lines]
            return ink_lines([[(px + lean * py, py) for px, py in line] for line in around], width)

        if ord(char) not in font_cmap:
            put(f"u{ord(char):04X}.text", at(0.88, op_pen), side=50, code=ord(char))
        base = cmap[ord(char)]
        names = [base]
        for i, scale in enumerate((1.22, 1.65, 2.2), 1):
            names.append(f"u{ord(char):04X}.big{i}")
            put(names[-1], at(scale, pen * 1.12), side=55)
        vert[base] = [(n, up_down(n)) for n in names]
        extended.update(names)
        if recipe[0] == "∫":
            for n in names:  # limits go right of the top, and tuck in at the bottom
                old, new = hmtx[n][0], max(hmtx[n][0], bounds(n)[2] + 35)
                hmtx[n] = (new, hmtx[n][1])
                italics[n] = new - old + (70 if italic else 40)

    for char in WIDE:
        sizes = []
        code = {"^": 0x2C6, "ˇ": 0x2C7, "~": 0x2DC}.get(char, ord(char))
        accent = char in "^ˇ~¯"
        flat = {"⏞": 750, "⏜": 750, "⎴": 750, "⏟": -330, "⏝": -330, "⎵": -330}.get(char, 590 if accent else AXIS - (120 if char in "→←↔" else 160))
        if code not in cmap or char in "⏞⏟⏜⏝⎴⎵":
            put(f"u{code:04X}.wide0", ink_lines([[(x, y + flat) for x, y in line] for line in wide_lines(char, 900)], stretch_pen), side=20, code=code, slant=0)
        base = cmap[code]
        x0, _, x1, _ = bounds(base)
        sizes = [(base, x1 - x0)]
        for i, w in enumerate(WIDE_SIZES.get(char, (*range(1200, 4600, 300), 5000, 5600, 6300, 7100, 8000)), 1):
            shape = ink_lines([[(x, y + flat) for x, y in line] for line in wide_lines(char, w)], stretch_pen * (.9 if accent else 1))
            name = f"u{code:04X}.wide{i}"
            put(name, af.translate(shape, -shape.bounds[0]), shape.bounds[2] - shape.bounds[0])
            sizes.append((name, round(shape.bounds[2] - shape.bounds[0])))
        parts = wide_parts(char, join)
        pieces = None
        if parts:
            pieces = assembly(parts, f"u{code:04X}.h", False)
            for n in {p[0] for p in pieces}:  # sit at the same height as the fixed sizes
                g = glyphs[n]
                g.coordinates.translate((0, round(flat - stretch_pen / 2)))
                g.recalcBounds(glyf)
        for other in (code, *(ord(o) for o, c in ALSO_WIDE.items() if c == char), *([ord(char)] if accent else [])):
            if other not in cmap:
                # A combining mark: zero width, sitting over the letter before it.
                shape = ink_lines([[(x - 170, y + (610 if char in "→←↔" else flat)) for x, y in line] for line in wide_lines(char, 340)], stretch_pen * .85)
                put(f"u{other:04X}.mark", shape, 0, code=other)
            b = cmap[other]
            horiz[b] = [(b, sizes[0][1] if b == base else bounds(b)[2] - bounds(b)[0]), *(s for s in sizes[1:])]
            if pieces:
                horiz_parts[b] = (pieces, 0)

    # Primes get a larger drawing for when a layout engine shrinks and raises them.
    primes = {}
    for code, n in ((0x2032, 1), (0x2033, 2), (0x2034, 3)):
        lines = [[(i * 190 + 80 + lean * 560, 560), (i * 190 + lean * 60, 60)] for i in range(n)]
        name = f"u{code:04X}.script"
        put(name, ink_lines(lines, pen * 1.25), side=30)
        primes[cmap[code]] = name

    # 7. Where accents sit, and how far slanted letters lean out.
    letters = {cmap[c] for c in alphabets if c in cmap} | {cmap[ord(c)] for c in LATIN} | {cmap[ord(c)] for c in symbols.LETTERS}
    slanted_names = {n for n in letters if italic or n.endswith("italic")}
    for n in letters:
        x0, _, x1, y1 = bounds(n)
        k = LEAN if n in slanted_names else 0
        accents[n] = round((x0 + x1 - k * max(y1, 0)) / 2 + k * y1 if k else (x0 + x1) / 2)
        over = x1 - hmtx[n][0] + 12
        if k and over > 0:
            italics[n] = round(over)
    for n in {b for c in ("\u0302", "\u0303", "\u0304", "\u0305", "\u0307", "\u0308", "\u20d7", "\u20d6", "\u030c", "\u0306", "\u0301", "\u0300", "\u030a") if (b := cmap.get(ord(c)))}:
        x0, _, x1, _ = bounds(n)
        accents[n] = round((x0 + x1) / 2)

    # Give every size its own private character too, for apps that place symbols
    # themselves and can't read the MATH table. sizes.json lists them.
    sizes = {}
    spare = 0xE000
    for table in (vert, horiz):
        for chars in (*BIG, "√", *TALL, *WIDE):
            base = cmap.get({"^": 0x2C6, "ˇ": 0x2C7, "~": 0x2DC}.get(chars, ord(chars)))
            if base not in table or (table is horiz) != (chars in WIDE):
                continue
            run = []
            for n, _ in table[base][1:]:
                cmap[spare] = n
                run.append(chr(spare))
                spare += 1
            sizes[chars] = run
    if style == "Regular":
        out.mkdir(parents=True, exist_ok=True)
        text = ",\n".join(f'  {json.dumps(c, ensure_ascii=False)}: {json.dumps(r)}' for c, r in sizes.items())
        (out / "sizes.json").write_text("{\n" + text + "\n}\n", encoding="utf-8")

    # Put it together: TrueType first, then the OpenType (CFF) version.
    font.setGlyphOrder(order)
    glyf.glyphOrder = order
    for n, g in glyphs.items():
        glyf.glyphs[n] = g
        g.recalcBounds(glyf)
        hmtx[n] = (hmtx[n][0], getattr(g, "xMin", 0))
    font["maxp"].numGlyphs = len(order)
    for tag in ("STAT", "vhea", "vmtx", "DSIG"):
        if tag in font:
            del font[tag]
    fb = FontBuilder(font=font)
    fb.setupCharacterMap(cmap)
    label = {"BoldItalic": "Bold Italic", "LightItalic": "Light Italic"}.get(style, style)
    owners = ("Copyright 2022 The Shantell Sans Project Authors (https://github.com/arrowtype/shantell-sans). "
              "Copyright 2022 The Noto Project Authors (https://github.com/notofonts/math). Copyright 2026 The Chuckmanna Project Authors (https://github.com/GaurabPrasai/chuckmanna).")
    font["name"].names = []
    fb.setupNameTable({"copyright": owners, "familyName": FAMILY, "styleName": label, "uniqueFontIdentifier": f"{FAMILY} {label} {VERSION}",
                       "fullName": f"{FAMILY} {label}", "version": f"Version {VERSION}", "psName": f"Chuckmanna-{style}",
                       "licenseDescription": "This Font Software is licensed under the SIL Open Font License, Version 1.1.",
                       "licenseInfoURL": "https://openfontlicense.org"}, mac=False)
    if weight:  # older Windows apps group fonts in fours, so Light gets a family of its own there
        names = font["name"]
        names.setName(f"{FAMILY} Light", 1, 3, 1, 0x409)
        names.setName("Italic" if italic else "Regular", 2, 3, 1, 0x409)
        names.setName(FAMILY, 16, 3, 1, 0x409)
        names.setName(label, 17, 3, 1, 0x409)
    font["OS/2"].usWeightClass = 700 if bold else 300 if weight else 400
    font["OS/2"].fsSelection = (font["OS/2"].fsSelection & ~0x61) | (0x20 if bold else 0) | (1 if italic else 0) | (0 if bold or italic else 0x40)
    font["head"].macStyle = (1 if bold else 0) | (2 if italic else 0)
    font["head"].fontRevision = float(VERSION)
    buildMathTable(font, constants=constants(bar, bold), italicsCorrections=italics, topAccentAttachments=accents,
                   extendedShapes=extended, minConnectorOverlap=join - 10, vertGlyphVariants=vert, horizGlyphVariants=horiz,
                   vertGlyphAssembly=vert_parts, horizGlyphAssembly=horiz_parts)
    add_math_script(font, primes)
    font["OS/2"].recalcUnicodeRanges(font)
    font["post"].formatType = 3.0
    folder = {k: out / k for k in ("ttf", "otf", "woff2")}
    for f in folder.values():
        f.mkdir(parents=True, exist_ok=True)
    ttf = folder["ttf"] / f"Chuckmanna-{style}.ttf"
    font.save(ttf)
    web = TTFont(ttf)
    web.flavor = "woff2"
    web.save(folder["woff2"] / f"Chuckmanna-{style}.woff2")
    write_otf(ttf, folder["otf"] / f"Chuckmanna-{style}.otf", style, label, owners)
    return f"{style}: {len(order)} glyphs, {len(cmap)} characters"


def add_math_script(font, primes):
    """Tell apps this is a maths font, and which drawings to use in small raised text."""
    gsub = font["GSUB"].table
    lookup = buildLookup([buildSingleSubstSubtable(primes)])
    gsub.LookupList.Lookup.append(lookup)
    gsub.LookupList.LookupCount = len(gsub.LookupList.Lookup)
    feature = otTables.FeatureRecord()
    feature.FeatureTag = "ssty"
    feature.Feature = otTables.Feature()
    feature.Feature.FeatureParams = None
    feature.Feature.LookupListIndex = [gsub.LookupList.LookupCount - 1]
    feature.Feature.LookupCount = 1
    gsub.FeatureList.FeatureRecord.append(feature)
    gsub.FeatureList.FeatureCount = len(gsub.FeatureList.FeatureRecord)
    for record in gsub.ScriptList.ScriptRecord:
        for lang in (record.Script.DefaultLangSys, *(r.LangSys for r in record.Script.LangSysRecord)):
            if lang is not None:
                lang.FeatureIndex.append(gsub.FeatureList.FeatureCount - 1)
                lang.FeatureCount = len(lang.FeatureIndex)
    script = otTables.ScriptRecord()
    script.ScriptTag = "math"
    script.Script = otTables.Script()
    script.Script.LangSysRecord, script.Script.LangSysCount = [], 0
    script.Script.DefaultLangSys = lang = otTables.DefaultLangSys()
    lang.LookupOrder, lang.ReqFeatureIndex = None, 0xFFFF
    lang.FeatureIndex, lang.FeatureCount = [gsub.FeatureList.FeatureCount - 1], 1
    gsub.ScriptList.ScriptRecord.append(script)
    gsub.ScriptList.ScriptRecord.sort(key=lambda r: r.ScriptTag)
    gsub.ScriptList.ScriptCount = len(gsub.ScriptList.ScriptRecord)


def write_otf(ttf, path, style, label, owners):
    font = TTFont(ttf)
    order, glyphs = font.getGlyphOrder(), font.getGlyphSet()
    charstrings = {}
    for name in order:
        pen = T2CharStringPen(font["hmtx"][name][0], glyphs)
        glyphs[name].draw(pen)
        charstrings[name] = pen.getCharString()
    metrics = dict(font["hmtx"].metrics)
    for tag in ("glyf", "loca", "prep", "cvt ", "fpgm", "gasp"):
        if tag in font:
            del font[tag]
    font.sfntVersion = "OTTO"
    fb = FontBuilder(font=font)
    fb.isTTF = False
    font["maxp"].tableVersion = 0x00005000
    font["maxp"].__dict__ = {"tableTag": "maxp", "tableVersion": 0x00005000, "numGlyphs": len(order)}
    fb.setupCFF(f"Chuckmanna-{style}", {"FullName": f"{FAMILY} {label}", "FamilyName": FAMILY, "Weight": "Bold" if "Bold" in style else "Regular",
                                        "Notice": owners.encode("ascii", "ignore").decode()}, charstrings, {})
    font["hmtx"].metrics = metrics
    font.save(path)


def constants(bar, bold):
    gap = 70 if bold else 60
    return {
        "ScriptPercentScaleDown": 70, "ScriptScriptPercentScaleDown": 55, "DelimitedSubFormulaMinHeight": 1300,
        "DisplayOperatorMinHeight": 1150, "MathLeading": 150, "AxisHeight": AXIS, "AccentBaseHeight": 498,
        "FlattenedAccentBaseHeight": 711, "SubscriptShiftDown": 170, "SubscriptTopMax": 390, "SubscriptBaselineDropMin": 160,
        "SuperscriptShiftUp": 390, "SuperscriptShiftUpCramped": 320, "SuperscriptBottomMin": 130, "SuperscriptBaselineDropMax": 280,
        "SubSuperscriptGapMin": 160, "SuperscriptBottomMaxWithSubscript": 390, "SpaceAfterScript": 45, "UpperLimitGapMin": 110,
        "UpperLimitBaselineRiseMin": 200, "LowerLimitGapMin": 120, "LowerLimitBaselineDropMin": 640, "StackTopShiftUp": 480,
        "StackTopDisplayStyleShiftUp": 700, "StackBottomShiftDown": 380, "StackBottomDisplayStyleShiftDown": 700, "StackGapMin": 160,
        "StackDisplayStyleGapMin": 320, "StretchStackTopShiftUp": 250, "StretchStackBottomShiftDown": 600, "StretchStackGapAboveMin": 100,
        "StretchStackGapBelowMin": 100, "FractionNumeratorShiftUp": 460, "FractionNumeratorDisplayStyleShiftUp": 720,
        "FractionDenominatorShiftDown": 400, "FractionDenominatorDisplayStyleShiftDown": 700, "FractionNumeratorGapMin": gap,
        "FractionNumDisplayStyleGapMin": 2 * gap, "FractionRuleThickness": bar, "FractionDenominatorGapMin": gap,
        "FractionDenomDisplayStyleGapMin": 2 * gap, "SkewedFractionHorizontalGap": 350, "SkewedFractionVerticalGap": 90,
        "OverbarVerticalGap": 110, "OverbarRuleThickness": bar, "OverbarExtraAscender": bar, "UnderbarVerticalGap": 110,
        "UnderbarRuleThickness": bar, "UnderbarExtraDescender": bar, "RadicalVerticalGap": 130, "RadicalDisplayStyleVerticalGap": 150,
        "RadicalRuleThickness": bar, "RadicalExtraAscender": 60, "RadicalKernBeforeDegree": 90, "RadicalKernAfterDegree": -290,
        "RadicalDegreeBottomRaisePercent": 58,
    }


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    with ProcessPoolExecutor() as pool:
        for line in pool.map(build, STYLES, [target] * len(STYLES)):
            print(line)
