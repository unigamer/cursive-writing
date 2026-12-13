"""The public interface for other programs: text in, pen strokes out.

    import cursive

    w = cursive.write("Dear Alice,", style="copperplate", x_height=5)
    w.paths          # list of (N, 2) float arrays, millimetres
    w.ascent, w.descent, w.width
    svg = w.svg(pen=0.35)

Coordinates are millimetres with y pointing down, as in SVG and on the
plotter's bed. The first line's baseline is y = 0, so ink above it has
negative y. Unwrapped writing starts its ink at x = 0; with `width` given,
each line sits within 0..width as `align` places it.

Everything else in the package (glyph, layout, join, ...) is internal and
may change between releases.
"""

from __future__ import annotations

import functools
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import geometry as g
from .glyph import STYLES_DIR, Style
from .layout import layout
from .render import lines_to_mm, to_svg

CAPS = ("keep", "title")


def styles() -> list[str]:
    """Names of the styles shipped with the package."""
    return sorted(p.name for p in STYLES_DIR.iterdir() if (p / "style.json").exists())


@functools.lru_cache(maxsize=None)
def _load(name: str) -> Style:
    return Style.load(name)


def load_style(style: str | Path | Style) -> Style:
    """A style by name (see `styles()`) or directory. Shipped styles are loaded once and shared,
    so treat the returned Style as read-only."""
    if isinstance(style, Style):
        return style
    if isinstance(style, str) and style in styles():
        return _load(style)
    p = Path(style)
    if not (p / "glyphs").is_dir():
        raise ValueError(f"no style {str(style)!r}: give one of {', '.join(styles())} or a style directory")
    return Style.load(p)


def title_caps(text: str) -> str:
    """Every word written all in capitals (two letters or more) in title case:
    "RIVER AVON" -> "River Avon", "STRATFORD-UPON-AVON" -> "Stratford-Upon-Avon",
    "DON'T" -> "Don't". Script capitals do not join, so a word of them is hard to read."""

    def fix(m: re.Match) -> str:
        word = m.group(0)
        letters = [c for c in word if c.isalpha()]
        if len(letters) < 2 or not all(c.isupper() for c in letters):
            return word
        return "-".join(_cap_first(part.lower()) for part in word.split("-"))

    return re.sub(r"\S+", fix, text)


def _cap_first(s: str) -> str:
    i = next((k for k, c in enumerate(s) if c.isalpha()), None)
    return s if i is None else s[:i] + s[i].upper() + s[i + 1:]


def _metrics(style: Style) -> dict[str, float]:
    """The style's usual heights in x-heights, as medians over its letters:
    capitals' tops, ascenders' tops (b d h k l) and descenders' depth (g j p q y)."""
    if "_metrics" in vars(style):
        return style._metrics

    def ink(chars, f):
        vals = [f(np.vstack([s.points for s in style.glyphs[c][0].strokes])[:, 1])
                for c in chars if c in style.glyphs]
        return float(np.median(vals)) if vals else math.nan

    style._metrics = {
        "cap_height": ink("ABCDEFGHIJKLMNOPQRSTUVWXYZ", np.max),
        "ascender": ink("bdhkl", np.max),
        "descender": -ink("gjpqy", np.min),
    }
    return style._metrics


@dataclass(frozen=True, eq=False)
class Writing:
    """Laid-out text, ready to draw. Lengths are mm, y down, first baseline at y = 0."""

    text: str  # the text as written (after the `caps` policy)
    style: str  # the style's name
    lines: list[list[np.ndarray]]  # each line's pen strokes, in drawing order
    baselines: list[float]  # each line's baseline y
    x_height: float
    cap_height: float  # the style's capitals, ascenders and descenders at this size,
    ascender: float  # as distances from the baseline (median letter, not this text)
    descender: float
    missing: str  # characters the style has no glyph for: they were left out

    @property
    def paths(self) -> list[np.ndarray]:
        """Every pen stroke, in drawing order: one array of points per pen-down."""
        return [p for line in self.lines for p in line]

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        """(x0, y0, x1, y1) of the ink; all zero when nothing is drawn."""
        ps = self.paths
        if not ps:
            return (0.0, 0.0, 0.0, 0.0)
        pts = np.vstack(ps)
        (x0, y0), (x1, y1) = pts.min(axis=0), pts.max(axis=0)
        return (float(x0), float(y0), float(x1), float(y1))

    @property
    def width(self) -> float:
        x0, _, x1, _ = self.bbox
        return x1 - x0

    @property
    def height(self) -> float:
        _, y0, _, y1 = self.bbox
        return y1 - y0

    @property
    def ascent(self) -> float:
        """How far this text's ink reaches above the first baseline."""
        return -self.bbox[1] if self.lines else 0.0

    @property
    def descent(self) -> float:
        """How far this text's ink reaches below the last baseline."""
        return self.bbox[3] - self.baselines[-1] if self.lines else 0.0

    def svg(self, pen: float = 0.35, margin: float = 2.0, title: str | None = None) -> str:
        """An SVG document just big enough for the ink plus `margin` mm all round."""
        x0, y0, x1, y1 = self.bbox
        page = (round(x1 - x0 + 2 * margin, 3), round(y1 - y0 + 2 * margin, 3))
        shift = np.array([margin - x0, margin - y0])
        lines = [[p + shift for p in line] for line in self.lines]
        return to_svg(lines, page, pen, title=self.text[:60] if title is None else title)

    def on_path(self, path, *, align: str = "start", start: float = 0.0, offset: float = 0.0,
                upright: bool = False) -> list[np.ndarray]:
        """The pen strokes bent along `path`, an (M, 2) polyline in the same mm, y-down frame.

        Every point is moved onto the curve, so joins stay joined. The baseline
        follows the path; `offset` raises the writing off it (mm, negative to hang
        below). `align` puts the ink's start, centre or end at `start` mm along the
        path ("start"), or about the path's midpoint ("center") or end ("end").
        Past either end the path carries on straight. `upright` reverses a path
        that runs right to left, so the writing never comes out upside down.
        """
        return on_path(self.paths, path, x_height=self.x_height, align=align, start=start,
                       offset=offset, upright=upright)


def write(text: str, style: str | Path | Style = "copperplate", x_height: float = 6.0, *,
          width: float | None = None, align: str = "left", seed: int = 0, variation: float = 1.0,
          caps: str = "keep") -> Writing:
    """Lay `text` out in joined script.

    x_height  height of a lowercase x, mm
    width     wrap lines to this many mm (None: one line per newline, no wrapping)
    align     "left", "center" or "right" within `width`
    seed      the same text, style, seed and variation always give the same strokes
    variation how much letters vary from one copy to the next (0 = every copy identical)
    caps      "keep" writes capitals as typed; "title" writes all-capital words in
              title case (see `title_caps`)
    """
    if caps not in CAPS:
        raise ValueError(f"caps must be one of {CAPS} (got {caps!r})")
    if not (math.isfinite(x_height) and x_height > 0):
        raise ValueError(f"x_height must be more than 0 (got {x_height})")
    if width is not None and not (math.isfinite(width) and width > 0):
        raise ValueError(f"width must be more than 0 or None (got {width})")
    if align not in ("left", "center", "right"):
        raise ValueError(f'align must be "left", "center" or "right" (got {align!r})')
    if not (math.isfinite(variation) and variation >= 0):
        raise ValueError(f"variation must be at least 0 (got {variation})")
    st = load_style(style)
    if caps == "title":
        text = title_caps(text)
    laid = layout(text, st, width=None if width is None else width / x_height, seed=seed,
                  amount=variation, align=align)
    lines = lines_to_mm(laid, x_height, (0.0, 0.0))
    if width is None:  # unwrapped: the ink starts at x = 0
        xs = [float(p[:, 0].min()) for line in lines for p in line]
        if xs:
            left = np.array([min(xs), 0.0])
            lines = [[p - left for p in line] for line in lines]
    m = _metrics(st)
    return Writing(
        text=text,
        style=st.name,
        lines=lines,
        baselines=[0.0 - ln.baseline * x_height for ln in laid],
        x_height=float(x_height),
        cap_height=m["cap_height"] * x_height,
        ascender=m["ascender"] * x_height,
        descender=m["descender"] * x_height,
        missing=st.missing_chars(text),
    )


def on_path(paths: list[np.ndarray], path, *, x_height: float = 6.0, align: str = "start", start: float = 0.0,
            offset: float = 0.0, upright: bool = False) -> list[np.ndarray]:
    """Bend strokes laid out along y = 0 (mm, y down) onto a polyline: see `Writing.on_path`.
    `x_height` sets how finely strokes are resampled and how far the tangent is smoothed."""
    if align not in ("start", "center", "end"):
        raise ValueError(f'align must be "start", "center" or "end" (got {align!r})')
    curve = g.as_array(path)
    if upright and curve[-1, 0] < curve[0, 0]:
        curve = curve[::-1]
    keep = np.r_[True, np.linalg.norm(np.diff(curve, axis=0), axis=1) > 1e-9]
    curve = curve[keep]
    if len(curve) < 2:
        raise ValueError("the path needs two distinct points or more")
    paths = [g.as_array(p) for p in paths]
    if not paths:
        return []
    pts = np.vstack(paths)
    x0, x1 = float(pts[:, 0].min()), float(pts[:, 0].max())
    total = g.length(curve)
    s0 = start - x0 if align == "start" else total / 2 + start - (x0 + x1) / 2 if align == "center" \
        else total + start - x1
    # carry the path on straight past both ends, far enough for the ink
    h = 0.5 * x_height  # tangent from a chord this long either side, so corners do not kink letters
    reach = (x1 - x0) + abs(start) + total + h + 1.0
    t0 = g.start_tangent(curve, min(h, total))
    t1 = g.end_tangent(curve, min(h, total))
    ext = np.vstack([curve[0] - t0 * reach, curve, curve[-1] + t1 * reach])
    d = g.arc_lengths(ext)
    s0 += reach

    def at(u):
        return np.column_stack([np.interp(u, d, ext[:, 0]), np.interp(u, d, ext[:, 1])])

    step = max(0.05, 0.06 * x_height)
    out = []
    for p in paths:
        q = g.resample(p, step) if len(p) > 1 else p
        u = s0 + q[:, 0]
        tan = at(u + h) - at(u - h)
        tan /= np.linalg.norm(tan, axis=1, keepdims=True) + 1e-12
        up = np.column_stack([tan[:, 1], -tan[:, 0]])  # left of travel, y down: "up" on a rightward path
        out.append(at(u) + up * (offset - q[:, 1])[:, None])
    return out
