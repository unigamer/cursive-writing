"""Lay out text as lines of joined words. All units are x-heights, y up."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import geometry as g
from .glyph import Style
from .join import PlacedGlyph, Word, assemble_word, cut_end, cut_start, pair_params, sample
from .variation import Variation


@dataclass
class Line:
    paths: list[np.ndarray]
    width: float
    baseline: float  # y of this line's baseline


# Neighbouring words are kept apart by their actual ink, so flourishes, long
# t-bars and capital swashes never close up the gap. Two tiers:
#  - the style's `word_clear` (about one letter gap: closer than that and two
#    words read as one), bought with a limited push so spacing stays even;
#  - WORD_TOUCH, never broken: a swash that would cross the previous word is
#    pushed clear however far that takes (up to WORD_TOUCH_MAX).
WORD_PUSH_MAX = 1.2  # most a word is moved right to keep `word_clear`
WORD_TOUCH = 0.3  # hard minimum distance (x-heights) between ink of neighbouring words
WORD_TOUCH_MAX = 4.0  # most a word is moved right to keep WORD_TOUCH


def clearance_push(A: np.ndarray, B: np.ndarray, clear: float, limit: float) -> float:
    """How far to move point set B right so no point comes within `clear` of A."""
    A = A[A[:, 0] > B[:, 0].min() - clear - limit]

    def closest(d):
        a = A[A[:, 0] > B[:, 0].min() + d - clear]
        b = B[B[:, 0] + d < A[:, 0].max() + clear] if len(A) else B[:0]
        if not len(a) or not len(b):
            return np.inf
        return float(np.min(np.linalg.norm(a[:, None, :] - (b + [d, 0])[None, :, :], axis=2)))

    d = 0.0
    while closest(d) < clear and d < limit:
        d += 0.1
    return min(d, limit)


def split_words(para: str) -> list[tuple[int, str]]:
    """Words of a paragraph, each with the number of whitespace characters
    before it. Every space counts, so "a  b" is wider than "a b" and leading
    spaces indent; trailing spaces are dropped."""
    out: list[tuple[int, str]] = []
    n, cur = 0, ""
    for ch in para:
        if ch.isspace():
            if cur:
                out.append((n, cur))
                n, cur = 0, ""
            n += 1
        else:
            cur += ch
    if cur:
        out.append((n, cur))
    return out


def word_push(style: Style, prev, ink: np.ndarray, lo: float, gap: float) -> float:
    """Extra space (beyond `gap`, the typed spaces) before a word so its ink
    keeps clear of the previous word's. `prev` is the previous word's
    (word, (lo, hi), ink, gap, push) entry; `ink`, `lo` are the new word's
    resampled ink and body left edge."""
    _, (plo, phi), pink, _, _ = prev
    A = pink - np.array([plo, 0.0])
    B = ink + np.array([(phi - plo) + gap - lo, 0.0])
    push = clearance_push(A, B, style.word_clear, WORD_PUSH_MAX)
    if push >= WORD_PUSH_MAX:
        push += clearance_push(A, B + np.array([push, 0.0]), WORD_TOUCH, WORD_TOUCH_MAX - push)
    return push


def body_extent(paths, slant: float) -> tuple[float, float]:
    """Left/right edge of a word's ink within the x-height band, slant removed.

    Word gaps are judged here, not at the tips of descender loops, capital
    flourishes or t-bars.
    """
    pts = np.vstack(paths)
    band = pts[(pts[:, 1] > -0.05) & (pts[:, 1] < 1.05)]
    if len(band) == 0:
        band = pts
    x = band[:, 0] - slant * band[:, 1]
    return float(x.min()), float(x.max())


def mark_x(pts: np.ndarray, slant: float) -> np.ndarray:
    """Where marks above the letters (quotes, apostrophes) stand, slant removed
    only up to the x-height: they sit upright over the gap below them, not
    out along the slant line (which would put a closing quote back over its
    own word, and an apostrophe over the next letter)."""
    return pts[:, 0] - slant * np.clip(pts[:, 1], 0.0, 1.0)


def word_extent(word: Word, slant: float) -> tuple[float, float]:
    """body_extent, widened to take in all of any punctuation's ink: quote
    marks sit above the x-height band, and without them a quote crowded the
    word beside it (it's"quite"café)."""
    lo, hi = body_extent(word.paths, slant)
    punct = [p for p, kind, i in word.pieces if kind != "conn" and not word.keys[i].isalnum()]
    if punct:
        x = mark_x(np.vstack(punct), slant)
        lo, hi = min(lo, float(x.min())), max(hi, float(x.max()))
    return lo, hi


# An apostrophe between two letters that join (don't, we'll) does not break
# the word: the letters join as usual, a little further apart, and the
# apostrophe is drawn afterwards above the join, like an i-dot. Between
# letters that do not join (O'Brien) it keeps its own place.
APOSTROPHES = ("'", "\u2019")
APOSTROPHE_GAP = 0.25  # extra room (x-heights) between the letters either side
APOSTROPHE_CLEAR = 0.2  # nearest the apostrophe comes to the letters either side
APOSTROPHE_PUSH = 0.8  # most the letter after it is moved further right to make room


def _room(left: np.ndarray, right: np.ndarray, clear: float) -> float:
    """How far `right` can move left (negative: must move right) until some
    point of it is `clear` from a point of `left`, judged height by height."""
    dy = right[:, 1][:, None] - left[:, 1][None, :]
    d2 = clear * clear - dy * dy
    near = d2 > 0
    if not near.any():
        return np.inf
    gap = right[:, 0][:, None] - left[:, 0][None, :] - np.sqrt(np.where(near, d2, 0.0))
    return float(gap[near].min())


def over_join(strokes: list[np.ndarray], left: PlacedGlyph, right: PlacedGlyph,
              slant: float) -> tuple[list[np.ndarray], float]:
    """(the apostrophe's strokes moved sideways to stand between the letters
    either side, how much further right the second letter must go).

    It stands over the middle of the gap between the letters' bodies
    (hairlines left out, slant removed). A tall letter before it (t, d, l)
    leans out over that gap in a steep hand, so the apostrophe is kept to the
    right of that letter's ink at its own height; if that takes it onto the
    next letter, the next letter makes room."""
    a = body_extent([cut_end(left.main, left.glyph.lead_out)], slant)[1]
    b = body_extent([cut_start(right.main, right.glyph.lead_in)], slant)[0]
    x = mark_x(np.vstack(strokes), slant)
    dx = (a + b) / 2 - (float(x.min()) + float(x.max())) / 2
    mark = np.vstack([sample(s) for s in strokes])
    ink = sample(right.main)
    push = 0.0
    over = -_room(sample(left.main), mark, APOSTROPHE_CLEAR)
    if over > dx:
        dx = over
        # past the tall letter's top: still short of the next letter's top-left
        # shoulder, and clear of its ascender
        tops = ink[ink[:, 1] > 0.8, 0]
        shoulder = float(tops.min()) if len(tops) else np.inf
        mid = (float(mark[:, 0].min()) + float(mark[:, 0].max())) / 2
        push = mid + dx - shoulder
    push = max(push, dx - _room(mark, ink, APOSTROPHE_CLEAR), 0.0)
    return [s + np.array([dx, 0.0]) for s in strokes], min(push, APOSTROPHE_PUSH)


def place_word(text: str, style: Style, var: Variation, overrides: dict | None = None) -> tuple[Word, float]:
    """Return the joined word and its advance width (cursor movement).

    `overrides` maps a character to a Glyph to use instead of the style's own
    (the editor's live preview).
    """
    placed: list[PlacedGlyph] = []
    x = 0.0
    # positions ignore trailing/leading punctuation: "word," still ends in 'd'
    letters = [i for i, c in enumerate(text) if c.isalpha()]
    first, last = (letters[0], letters[-1]) if letters else (-1, -1)
    apostrophe = None  # (glyph, m, off, dadv) of an apostrophe waiting for the letter after it

    def put(gl, m, off, dadv, warp, flourish):
        nonlocal x
        if placed:  # per-pair spacing adjustment from the optimised pair table
            pair = style.pair_entry(placed[-1].glyph, gl)
            if pair and pair.get("dx"):
                x += float(pair["dx"])
        o = np.array([x, 0.0]) + off
        shape = warp or (lambda p: p)
        placed.append(PlacedGlyph(
            glyph=gl,
            main=shape(gl.main.points) @ m.T + o,
            deferred=[shape(s.points) @ m.T + o for s in gl.deferred],
            x=x,
            flourish=flourish,
        ))
        x += gl.advance * m[0, 0] + style.tracking + dadv

    for i, ch in enumerate(text):
        pos = "isol" if first == last == i else "init" if i == first else "fina" if i == last else "medi"
        options = [overrides[ch]] if overrides and ch in overrides else style.options(ch, pos)
        if not options:
            x += style.word_space * 0.5
            continue
        # the second of a doubled letter (ll, ee) must not look stamped from the first
        var.repeat = bool(placed) and i > 0 and text[i - 1] == ch
        gl = var.choose(options, avoid=placed[-1].glyph if var.repeat else None)
        m, off, dadv = var.glyph_transform()
        warp = var.loop_warp(gl.main.points, style.glyph_slant) if ch.islower() else None
        if (ch in APOSTROPHES and placed and placed[-1].glyph.key.isalpha()
                and i + 1 < len(text) and text[i + 1].isalpha()):
            apostrophe = (gl, m, off, dadv)
            continue
        mark = None
        if apostrophe is not None:
            agl, am, aoff, adadv = apostrophe
            apostrophe = None
            if pair_params(style, placed[-1].glyph, gl)["join"]:
                o = np.array([x, 0.0]) + aoff
                mark = [s.points @ am.T + o for s in agl.strokes]
                x += APOSTROPHE_GAP
            else:  # letters that do not join (O'Brien) keep the apostrophe between them
                put(agl, am, aoff, adadv, None, 0.0)
        put(gl, m, off, dadv, warp, var.flourish() if i == last == len(text) - 1 and ch.islower() else 0.0)
        if mark is not None:
            mark, push = over_join(mark, placed[-2], placed[-1], style.glyph_slant)
            placed[-2].marks.extend(mark)
            pg = placed[-1]
            pg.main = pg.main + np.array([push, 0.0])
            pg.deferred = [d + np.array([push, 0.0]) for d in pg.deferred]
            pg.x += push
            x += push
    if apostrophe is not None:  # the letter after it had no glyph
        put(*apostrophe, None, 0.0)
    return assemble_word(placed, style), x


def layout(text: str, style: Style, width: float | None = None, seed: int | None = 0,
           amount: float = 1.0, align: str = "left") -> list[Line]:
    """Break text into lines no wider than `width` (x-heights, None = no wrap).

    Explicit newlines start new lines; blank lines leave a gap.
    """
    var = Variation(style.variation, seed, amount)
    shear = np.tan(np.radians(style.slant))
    lines: list[Line] = []
    y = 0.0
    for para in text.split("\n"):
        # word, body extent, ink, gap (typed spaces before it), push
        cur: list[tuple[Word, tuple[float, float], np.ndarray, float, float]] = []
        cur_w = 0.0
        # the line's final ink (slanted) from its left edge: a line breaks when
        # it would not fit, ink and all, so ascenders leaning past the last
        # word's body, swashes and t-bars stay inside the margins. Ink reaching
        # left of the line counts too: it is moved right onto the margin below.
        ink_lo, ink_hi = 0.0, 0.0
        lead = 0.0  # indent of the line being built (leading spaces of the paragraph)
        first_line = True

        def flush():
            nonlocal cur, cur_w, y, lead, first_line
            paths = []
            x = lead
            for k, (word, (lo, hi), _, gap, push) in enumerate(cur):
                if k:
                    x += gap + push  # spaces at a line break are dropped
                shift = x - lo
                paths.extend(p + np.array([shift, y]) for p in word.paths)
                x += hi - lo
            lines.append(Line(paths, x, y))
            y -= style.line_height
            cur, cur_w, lead, first_line = [], 0.0, 0.0, False

        spaces = 0
        for n, wtext in split_words(para):
            spaces += n
            word, _ = place_word(wtext, style, var)
            if not word.paths:
                continue  # nothing drawn: its spaces carry over to the next word
            gap = style.word_space * spaces
            spaces = 0
            lo, hi = word_extent(word, style.glyph_slant)
            ink = np.vstack([g.resample(p, 0.03) if len(p) > 1 else p for p in word.paths])
            # the word's slanted ink, measured from its body's left edge
            pts = np.vstack(word.paths)
            xs = pts[:, 0] + pts[:, 1] * shear
            reach_lo, reach_hi = float(xs.min()) - lo, float(xs.max()) - lo
            if not cur and first_line:
                lead = gap
                cur_w = lead
            push = word_push(style, cur[-1], ink, lo, gap) if cur else 0.0
            add = (hi - lo) if not cur else gap + push + (hi - lo)
            start = cur_w + (gap + push if cur else 0.0)
            new_lo = min(ink_lo, start + reach_lo) if cur else start + reach_lo
            new_hi = max(ink_hi, start + reach_hi) if cur else start + reach_hi
            if width is not None and cur and new_hi - min(0.0, new_lo) > width:
                flush()
                push = 0.0
                add = hi - lo
                new_lo, new_hi = reach_lo, reach_hi
            cur.append((word, (lo, hi), ink, gap, push))
            cur_w += add
            ink_lo, ink_hi = new_lo, new_hi
        flush()

    # slant, smooth per-line wobble (never breaks joins), then alignment on the
    # final ink: slant and swashes reach past the advance width, so aligning on
    # `ln.width` would push centred and right-aligned text off to the right.
    # `ln.width` keeps meaning the line's advance width; only the paths move.
    for ln in lines:
        field = var.line_field()
        out = []
        for p in ln.paths:
            q = p
            if shear:
                q = q + np.column_stack([(q[:, 1] - ln.baseline) * shear, np.zeros(len(q))])
            q = g.resample(q, 0.02) if len(q) > 1 else q
            out.append(field(q))
        if width is not None and out and align in ("center", "right"):
            minx = min(float(p[:, 0].min()) for p in out)
            maxx = max(float(p[:, 0].max()) for p in out)
            dx = width / 2 - (minx + maxx) / 2 if align == "center" else width - maxx
            out = [p + np.array([dx, 0.0]) for p in out]
        # keep flourishes (descender loops, capital swashes) inside the left margin
        minx = min((float(p[:, 0].min()) for p in out), default=0.0)
        if width is not None and minx < 0:
            out = [p + np.array([-minx, 0.0]) for p in out]
        ln.paths = out
    return lines
