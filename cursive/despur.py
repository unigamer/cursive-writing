"""Remove barbs from traced pen paths.

Skeletonizing a glyph leaves small hooks where a stroke meets or crosses
another: the traced path turns off the line, runs a few hundredths of an
x-height out and comes straight back before carrying on. On paper each one is
a visible tick on the line (up to about twice a 0.35 mm pen at a 6 mm
x-height) and a jiggle of the pen.

A barb is a short stretch of the path that goes out and comes back: it
reaches out between MIN_OUT and MAX_OUT, returns closer to where it left
than it reached (OUT_AND_BACK; a wiggle through a junction does not), encloses
almost no area (unlike a small loop or eyelet, which goes round), and the
path goes on the way it came on both sides, so a straight step replaces it.

    python tools/despur.py <style>   # clean a style's glyphs (see there)
"""

from __future__ import annotations

import numpy as np

from . import geometry as g

MAX_PATH = 0.35  # longest stretch of path (x-heights) a barb may span
MIN_OUT = 0.015  # barbs reaching out less than this are invisible: left alone
MAX_OUT = 0.12  # anything reaching further is a real stroke, not a barb
OUT_AND_BACK = 0.8  # the step back across a barb is at most this x its reach
MIN_DETOUR = 0.02  # path saved by the straight step, at least
THIN = 0.3  # enclosed area / reach^2 above this is a loop, not a barb
PROBE = 0.06  # arc length over which the direction either side is measured
SAME_WAY = 0.5  # cosine: the path must go on the way it came


def _seg_dist(q: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Distance from each point of q to the segment a-b."""
    ab = b - a
    L2 = float(ab @ ab)
    if L2 < 1e-12:
        return np.linalg.norm(q - a, axis=1)
    t = np.clip((q - a) @ ab / L2, 0.0, 1.0)
    return np.linalg.norm(q - (a + t[:, None] * ab), axis=1)


def _area(q: np.ndarray) -> float:
    x, y = q[:, 0], q[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def find_spurs(p: np.ndarray) -> list[tuple[int, int, float]]:
    """Barbs on path `p` as (i, j, reach): the points strictly between i and j
    are the barb, and p[i] -> p[j] is the straight step that replaces it."""
    p = np.asarray(p, float)
    n = len(p)
    if n < 5:
        return []
    arc = g.arc_lengths(p)
    total = float(arc[-1])
    out = []
    i = 1
    while i < n - 2:
        best = None
        j = i + 2
        while j < n - 1 and arc[j] - arc[i] <= MAX_PATH:
            a, b = p[i], p[j]
            L = float(np.linalg.norm(b - a))
            detour = float(arc[j] - arc[i]) - L
            if detour >= MIN_DETOUR and (best is None or detour > best[1] + 1e-9):
                inner = p[i + 1 : j]
                reach = float(np.max(_seg_dist(inner, a, b)))
                if (MIN_OUT <= reach <= MAX_OUT and L <= OUT_AND_BACK * reach
                        and _area(p[i : j + 1]) <= THIN * reach * reach):
                    before = a - g.point_at(p, max(0.0, float(arc[i]) - PROBE))
                    after = g.point_at(p, min(total, float(arc[j]) + PROBE)) - b
                    nb, na = np.linalg.norm(before), np.linalg.norm(after)
                    if nb > 1e-6 and na > 1e-6:
                        before, after = before / nb, after / na
                        ok = float(before @ after) > SAME_WAY
                        if ok and L > 0.01:
                            d = (b - a) / L
                            ok = float(before @ d) > 0.3 and float(d @ after) > 0.3
                        if ok:
                            best = (j, detour, reach)
            j += 1
        if best is not None:
            out.append((i, best[0], best[2]))
            i = best[0]
        else:
            i += 1
    return out


def despur(p: np.ndarray) -> tuple[np.ndarray, list[tuple[float, float, float]]]:
    """`p` without its barbs, and the cuts made as (start, end, new length):
    the stretch of old arc length start..end became a straight step of new
    length (see `remap`)."""
    p = np.asarray(p, float)
    spans = find_spurs(p)
    if not spans:
        return p, []
    arc = g.arc_lengths(p)
    keep = np.ones(len(p), bool)
    cuts = []
    for i, j, _ in spans:
        keep[i + 1 : j] = False
        cuts.append((float(arc[i]), float(arc[j]), float(np.linalg.norm(p[j] - p[i]))))
    return p[keep], cuts


def remap(s: float, cuts: list[tuple[float, float, float]]) -> float:
    """Old arc length position `s` on a path -> position on the despurred path.
    A position inside a removed barb moves to the start of its step."""
    shift = 0.0
    for a, b, step in cuts:
        if s >= b:
            shift += (b - a) - step
        elif s > a:
            return a - shift
    return s - shift
