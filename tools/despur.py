"""Remove barbs (skeleton artefacts at stroke crossings) from a style's glyphs.

    python tools/despur.py copperplate [spencerian ...] [--dry-run]

See cursive/despur.py for what counts as a barb. New extractions are cleaned
as they are traced; this cleans glyph data that already exists, hand-edited
glyphs included (only the barb's points go; nothing else moves).

Cut points stay on the same ink: a glyph's lead_in, lead_out and final_trim,
and the per-pair lead_in / lead_out in pairs.json (manual entries too, so
they keep cutting where they were tuned to), are remapped by the arc length
each barb took out.

Composed letters (é, ñ...) are left alone: run tools/compose_glyphs.py
afterwards, then tools/build_web.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cursive import geometry as g  # noqa: E402
from cursive.despur import despur, remap  # noqa: E402
from cursive.glyph import STYLES_DIR, glyph_name  # noqa: E402
from cursive.pairs import split_pair  # noqa: E402


def from_end(value: float, old_len: float, new_len: float, cuts) -> float:
    """An arc length counted back from the end of the stroke, after despurring."""
    return new_len - remap(old_len - value, cuts)


def clean_style(name: str, dry_run: bool = False) -> int:
    sdir = STYLES_DIR / name
    pfile = sdir / "pairs.json"
    pdata = json.loads(pfile.read_text()) if pfile.exists() else {"pairs": {}}
    pairs = pdata["pairs"]
    removed = 0
    for f in sorted((sdir / "glyphs").glob("*.json")):
        d = json.loads(f.read_text())
        if d.get("base"):
            continue  # composed: rebuilt from its base letter by compose_glyphs.py
        changed = False
        for k, s in enumerate(d["strokes"]):
            if s.get("kind") == "dot":
                continue
            p = np.asarray(s["points"], float)
            q, cuts = despur(p)
            if not cuts:
                continue
            changed = True
            removed += len(cuts)
            s["points"] = q.tolist()
            if k:
                continue  # deferred strokes carry no cut points
            old_len, new_len = g.length(p), g.length(q)
            if d.get("lead_in"):
                d["lead_in"] = round(remap(d["lead_in"], cuts), 4)
            for key in ("lead_out", "final_trim"):
                if d.get(key):
                    d[key] = round(from_end(d[key], old_len, new_len, cuts), 4)
            # the pair table holds cut points for the letter's main glyph and
            # its word-final form ("t.fina")
            name = d["char"] + f.stem[len(glyph_name(d["char"])):]
            if name in (d["char"], d["char"] + ".fina"):
                for pk, e in pairs.items():
                    first, second = split_pair(pk)
                    if first == name and e.get("lead_out"):
                        e["lead_out"] = round(from_end(e["lead_out"], old_len, new_len, cuts), 4)
                    if second == name and e.get("lead_in"):
                        e["lead_in"] = round(remap(e["lead_in"], cuts), 4)
            print(f"  {f.name}: {len(cuts)} barb(s), stroke {old_len:.3f} -> {new_len:.3f}")
        if changed and not dry_run:
            f.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    if removed and not dry_run and pfile.exists():
        pfile.write_text(json.dumps(pdata, indent=1))
    print(f"{name}: {removed} barbs {'found' if dry_run else 'removed'}")
    return removed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("styles", nargs="+")
    ap.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    args = ap.parse_args()
    for name in args.styles:
        clean_style(name, args.dry_run)


if __name__ == "__main__":
    main()
