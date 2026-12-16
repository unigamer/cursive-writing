"""Flag glyphs whose extracted pen path looks suspicious, and joins that go wrong.

    python tools/audit.py [style ...]

Checks (lowercase unless noted):
  start-low    the pen starts below the baseline (on a descender tip)
  end-low      the pen ends below the baseline (a joining letter should exit right)
  end-left     the main stroke does not finish on the right of the letter
  no-exit      a lowercase letter that never joins onward
  retrace      a large share of the stroke is drawn twice
  tiny         the main stroke is suspiciously short (ink went missing)
  speck        a stray pen dot: one more pen lift for a blob of ink
  near-miss    (capitals) a separate stroke stops just short of the rest of the
               letter: in the font the thick stroke hides it, a pen line shows it
  stub         the pen starts at the top, runs down the lead-in to a dead end
               and back: a join goes to the top and leaves that end hanging

Then every pair that joins is drawn, word-final and word-initial forms and
alternates included (the pair optimiser only scores the main forms):
  through      the connector runs inside or beyond the next letter instead of
               coming up on its near side ("ca", formal "rm")
"""

from __future__ import annotations

import string
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cursive import geometry as g  # noqa: E402
from cursive.glyph import STYLES_DIR, Style  # noqa: E402
from cursive.join import connector, cut_end, entry_stroke, pair_params  # noqa: E402
from cursive.pairs import ASCENDER_LOOPS, wrong_side  # noqa: E402

NEAR_MISS = (0.02, 0.15)  # gaps (x-heights) that read as a stroke meant to touch
THROUGH = {"ascender": 0.6, "other": 0.35}  # most connector length allowed past the next letter's near side


def retrace_share(p: np.ndarray, tol: float = 0.02) -> float:
    """Fraction of the path lying on top of an earlier part of itself."""
    q = g.resample(p, 0.02)
    if len(q) < 10:
        return 0.0
    over = 0
    for i in range(6, len(q)):
        d = np.linalg.norm(q[: i - 5] - q[i], axis=1)
        over += d.min() < tol
    return over / len(q)


def specks(gl) -> bool:
    """Has the letter a dot that is no part of it (only i, j and marks have dots)?"""
    return gl.key.isalpha() and gl.key not in "ij" and not gl.base and any(
        g.length(s.points) < 0.05 for s in gl.deferred)


def near_miss(gl) -> float | None:
    """The gap where a separate stroke stops just short of another, if any."""
    R = [g.resample(s.points, 0.01) for s in gl.strokes if g.length(s.points) > 0.3]
    for i, p in enumerate(R):
        for end in (p[0], p[-1]):
            for j, q in enumerate(R):
                if i != j:
                    d = float(np.linalg.norm(q - end, axis=1).min())
                    if NEAR_MISS[0] < d < NEAR_MISS[1]:
                        return d
    return None


def hanging_stub(gl) -> bool:
    """Does the letter open by running down to a dead end above the baseline
    and back (copperplate and formal r as traced)? In the font the hairline of
    the letter before lies over that piece; here the connector goes to the
    stroke's start instead and the piece is left hanging beside it. The stroke
    should start at the dead end. (Word-initial forms have nothing before them.)"""
    if gl.form == "init" or not gl.key.islower():
        return False
    q = g.resample(gl.main.points, 0.02)
    for i in range(5, min(len(q) - 8, 60)):  # the first 1.2 x-heights
        if 0.25 < q[i, 1] < min(0.95, q[0, 1] - 0.1):
            k = min(8, i)
            if np.dot(g.unit(q[i] - q[i - k]), g.unit(q[i + k] - q[i])) < -0.8:
                return True
    return False


def all_forms(style: Style) -> list[tuple[str, object]]:
    """(name, glyph) of every letter drawn its own way: a, a.alt1, t.fina, r.init."""
    out = [(c + (f".alt{i}" if i else ""), gl) for c, v in style.glyphs.items() for i, gl in enumerate(v)]
    out += [(f"{c}.{form}", gl) for (c, form), v in style.forms.items() for gl in v]
    return sorted((n, gl) for n, gl in out if gl.key.isalpha() and not gl.base)


def through_joins(style: Style) -> list[tuple[float, str]]:
    """Joins whose connector runs through the next letter: [(length, "a b")]."""
    out = []
    forms = all_forms(style)
    for na, a in forms:
        if a.form == "fina":
            continue
        for nb, b in forms:
            if b.form == "init":
                continue
            prm = pair_params(style, a, b)
            if not prm["join"]:
                continue
            B = b.main.points + np.array([a.advance + style.tracking + prm["dx"], 0.0])
            prev = cut_end(a.main.points, prm["lead_out"])
            nxt, arrive = entry_stroke(B, b, a, prm, style.glyph_slant)
            w = wrong_side(connector(prev, nxt, prm["tension"], style.glyph_slant, arrive), nxt)
            if w > THROUGH["ascender" if b.key in ASCENDER_LOOPS else "other"]:
                out.append((round(w, 2), f"{na} {nb}"))
    return sorted(out, reverse=True)


def audit(style: Style) -> list[tuple[str, str, str]]:
    out = []
    k = style.glyph_slant
    for ch, variants in sorted(style.glyphs.items()):
        for n, gl in enumerate(variants + [v for (c, f), vs in style.forms.items() if c == ch for v in vs]):
            name = ch if n == 0 else f"{ch}#{n}"
            p = gl.main.points
            x = p[:, 0] - k * p[:, 1]
            lower = ch in string.ascii_lowercase
            issues = []
            if lower and p[0, 1] < -0.25:
                issues.append("start-low")
            if lower and p[-1, 1] < -0.15:
                issues.append("end-low")
            if lower and gl.exit != "none" and x[-1] < x.min() + 0.6 * (x.max() - x.min()):
                issues.append("end-left")
            if lower and gl.exit == "none":
                issues.append("no-exit")
            r = retrace_share(p)
            if r > 0.35:
                issues.append(f"retrace {r:.0%}")
            if g.length(p) < 0.8:
                issues.append("tiny")
            if specks(gl):
                issues.append("speck")
            if hanging_stub(gl):
                issues.append("stub")
            gap = near_miss(gl) if ch.isupper() and not gl.base else None
            if gap:
                issues.append(f"near-miss {gap:.2f}")
            if issues:
                out.append((style.name, name, ", ".join(issues)))
    return out


def main():
    names = sys.argv[1:] or sorted(p.name for p in STYLES_DIR.iterdir() if (p / "glyphs").is_dir())
    total = 0
    for n in names:
        style = Style.load(n)
        rows = audit(style)
        total += len(rows)
        print(f"== {n}: {len(rows)} suspect glyphs")
        for _, name, issues in rows:
            print(f"   {name:6s} {issues}")
        through = through_joins(style)
        total += len(through)
        print(f"   {len(through)} joins run through the next letter: "
              + ", ".join(f"{pr} {w}" for w, pr in through[:40]))
    print(f"total {total}")


if __name__ == "__main__":
    main()
