// Assemble glyphs into joined words: a port of cursive/join.py.
//
// Between each pair that may join, the first glyph's exit hairline
// (lead_out) and the second's entry hairline (lead_in) are cut away and
// replaced by one connector curve. Joins never cross word boundaries.

import * as g from "./geometry.js";
import { canJoin, pairEntry } from "./style.js";

const TANGENT_PROBE = 0.06;

/** Drop the first `s` of arc length. */
export function cutStart(p, s) {
  if (s <= 0) return p;
  const a = g.arcLengths(p);
  if (s >= a[a.length - 1]) return p.slice(-1);
  const i = g.searchsorted(a, s);
  return [g.pointAt(p, s), ...p.slice(i)];
}

/** Drop the last `s` of arc length. */
export function cutEnd(p, s) {
  if (s <= 0) return p;
  const a = g.arcLengths(p);
  const keep = a[a.length - 1] - s;
  if (keep <= 0) return p.slice(0, 1);
  const i = g.searchsorted(a, keep);
  return [...p.slice(0, i), g.pointAt(p, keep)];
}

export function connector(prev, nxt, tension, slant = 0.0, arrive = "auto") {
  const p0 = prev[prev.length - 1];
  const p1 = nxt[0];
  const chord = [p1[0] - p0[0], p1[1] - p0[1]];
  const dist = g.hypot2(chord[0], chord[1]);
  if (dist < 1e-6) return [p0, p1];
  let t0 = prev.length > 1 ? g.endTangent(prev, Math.min(TANGENT_PROBE, 0.5 * g.length(prev))) : g.unit(chord);
  let t1 = nxt.length > 1 ? g.startTangent(nxt, Math.min(TANGENT_PROBE, 0.5 * g.length(nxt))) : g.unit(chord);
  const c = [chord[0] / dist, chord[1] / dist];
  const n = Math.max(8, Math.trunc(dist / 0.02));
  if (g.dot(t0, c) < -0.2) t0 = g.unit(c);
  if (typeof arrive !== "string") return g.hermite(p0, t0, p1, g.unit(arrive), tension, n);
  if (arrive === "glyph") return g.hermite(p0, t0, p1, t1, tension, n);
  if (arrive === "slant") return g.hermite(p0, t0, p1, g.unit([slant, 1.0]), tension, n);
  if (arrive === "retrace") return g.hermite(p0, t0, p1, [-t1[0], -t1[1]], tension, n);
  if (arrive === "chord") return g.hermite(p0, t0, p1, c, tension, n);
  if (arrive === "horizontal") return g.hermite(p0, t0, p1, [1.0, 0.0], tension, n);
  // auto
  if (p1[1] > 1.4 && t1[1] < 0) return g.hermite(p0, t0, p1, t1, tension, n, 0.45);
  if (g.dot(t1, c) < 0.25) {
    t1 = g.unit([slant, 1.0]);
    if (g.dot(t1, c) < 0.2) t1 = g.unit([c[0] + 0.0, c[1] + 0.3]);
    tension = Math.max(tension, 0.55);
  }
  return g.hermite(p0, t0, p1, t1, tension, n);
}

/** Join settings for a->b: defaults, overridden by the style's pairs.json. */
export function pairParams(style, a, b) {
  const p = {
    join: canJoin(style, a, b),
    dx: 0.0,
    lead_out: a.lead_out,
    lead_in: b.lead_in,
    tension: style.tension,
    arrive: "auto",
    over: null,
  };
  const o = pairEntry(style, a, b);
  if (o) {
    for (const k of Object.keys(o)) if (k in p) p[k] = o[k];
    if (!canJoin(style, a, b)) p.join = false;
  }
  return p;
}

export function entryStroke(stroke, gl, prev, prm, slant = 0.0) {
  let over = prm.over;
  if (over === null || over === undefined) over = prev.exit === "high" && !gl.hook_retrace;
  if (over) {
    const mode = over === "corner" || over === "bottom" ? over : "top";
    const v = topStartVariant(stroke, mode, slant);
    if (v !== null) {
      const auto = { top: "horizontal", corner: "slant", bottom: "glyph" }[mode];
      return [v, prm.arrive !== "auto" ? prm.arrive : auto];
    }
  }
  const leadIn = prm.lead_in;
  let cut = cutStart(stroke, leadIn);
  if (gl.hook_retrace && leadIn > 0) {
    const hook = cutEnd(stroke, g.length(stroke) - leadIn);
    cut = [...[...hook].reverse(), ...hook.slice(1), ...cut.slice(1)];
  }
  return [cut, prm.arrive];
}

export function topStartVariant(p, mode = "top", slant = 0.0) {
  const a = g.arcLengths(p);
  const total = a[a.length - 1];
  if (total === 0 || p[0][1] > 0.6) return null;
  const lim = Math.max(1.2, 0.2 * total);
  let c = -1;
  for (let i = 0; i < p.length; i++) {
    if (a[i] > lim && g.hypot2(p[i][0] - p[0][0], p[i][1] - p[0][1]) < 0.1) {
      c = i;
      break;
    }
  }
  if (c < 0) return null;
  const loop = p.slice(0, c + 1);
  const loopTop = g.amax(g.ys(loop));
  if (mode === "bottom") {
    let b = -1;
    for (let i = 0; i < loop.length; i++) {
      if (loop[i][1] < 0.45 * loopTop && (b < 0 || loop[i][1] < loop[b][1])) b = i;
    }
    if (b < 0) return null;
    if (b === 0 || b >= c) return null;
    return [...loop.slice(b), ...loop.slice(1, b + 1), ...loop.slice(b).slice(1), ...p.slice(c + 1)];
  }
  let t;
  if (mode === "corner") {
    t = -1;
    let best = -Infinity;
    for (let i = 0; i < loop.length; i++) {
      if (loop[i][1] > 0.55 * loopTop) {
        const x = loop[i][0] - slant * loop[i][1];
        if (x > best) {
          best = x;
          t = i;
        }
      }
    }
  } else {
    t = g.argmax(g.ys(loop));
  }
  if (t === 0 || loop[t][1] < 0.6) return null;
  const rest = p.slice(c + 1);
  if (rest.length) {
    const head = rest.slice(0, Math.max(2, Math.floor(rest.length / 2)));
    let dmin = Infinity;
    for (const q of head) dmin = Math.min(dmin, g.hypot2(q[0] - loop[t][0], q[1] - loop[t][1]));
    if (dmin < 0.12) return [...loop.slice(t), ...rest];
  }
  return [...loop.slice(t), ...loop.slice(1, t + 1), ...loop.slice(0, t).reverse(), ...rest];
}

function rot(v, deg) {
  const a = deg * (Math.PI / 180.0);
  const c = Math.cos(a);
  const s = Math.sin(a);
  return [c * v[0] - s * v[1], s * v[0] + c * v[1]];
}

export function extendFlourish(stroke, len) {
  if (stroke.length < 3 || g.length(stroke) < 0.2) return stroke;
  const t = g.endTangent(stroke, Math.min(TANGENT_PROBE, 0.5 * g.length(stroke)));
  const p0 = stroke[stroke.length - 1];
  if (!(t[0] > 0.25 && t[1] > 0.1 && p0[1] < 1.0)) return stroke;
  const r = rot(t, 15);
  const p1 = [p0[0] + len * r[0], p0[1] + len * r[1]];
  const tail = g.hermite(p0, t, p1, rot(t, 40), 0.45, Math.max(8, Math.trunc(len / 0.02)));
  return [...stroke, ...tail.slice(1)];
}

// Dots and accents keep clear of the word's ink: a flourish that would curl
// up into its own i-dot is shortened, and a mark that lands on a neighbour's
// loop (the grave of cafè under a leaning f) is nudged off it.
const MARK_CLEAR = 0.12;
const FLOURISH_MARK_CLEAR = 0.35;
const MARK_NUDGE = [[0.0, 1.0], [0.6, 0.8], [-0.6, 0.8], [1.0, 0.0], [-1.0, 0.0]];
const MARK_NUDGE_STEPS = 15;

export const sample = (p) => (p.length > 1 ? g.resample(p, 0.02) : p);

/** Squared distance between the closest points of two point sets. */
function gap2(a, b, ox = 0.0, oy = 0.0) {
  let best = Infinity;
  for (const p of a) {
    const px = p[0] + ox;
    const py = p[1] + oy;
    for (const q of b) {
      const dx = px - q[0];
      const dy = py - q[1];
      const d = dx * dx + dy * dy;
      if (d < best) best = d;
    }
  }
  return best;
}

/** For each deferred stroke: a free-standing mark above the letter (i-dot,
 * accent), rather than a stroke drawn across it (t-bar, x, ø)? */
export function markStrokes(gl) {
  const main = sample(gl.strokes[0].points);
  return gl.strokes.slice(1).map((s) => {
    let lo = Infinity;
    for (const q of s.points) if (q[1] < lo) lo = q[1];
    return lo > 0.75 && gap2(sample(s.points), main) > 0.03 * 0.03;
  });
}

/** The word-final flourish, shortened (or dropped) where it would reach
 * towards the letter's own dot or accent. Never closer than the plain tail. */
function flourishClearOfMarks(stroke, pg) {
  const isMark = markStrokes(pg.glyph);
  const marks = pg.deferred.filter((_, k) => isMark[k]);
  if (!marks.length) return extendFlourish(stroke, pg.flourish);
  const ink = marks.flatMap(sample);
  const want = Math.min(FLOURISH_MARK_CLEAR * FLOURISH_MARK_CLEAR, gap2(sample(stroke), ink));
  for (const f of [1.0, 0.7, 0.4]) {
    const s = extendFlourish(stroke, pg.flourish * f);
    if (gap2(sample(s), ink) >= want) return s;
  }
  return stroke;
}

/** Move a dot or accent the least distance that takes it MARK_CLEAR from
 * `ink`; if nothing in reach does, as far from it as reach allows. */
function nudgeMark(mark, ink) {
  const q = sample(mark);
  const clear2 = MARK_CLEAR * MARK_CLEAR;
  let bestD = gap2(q, ink);
  if (bestD >= clear2) return mark;
  let best = null;
  for (let k = 1; k <= MARK_NUDGE_STEPS; k++) {
    for (const [dx, dy] of MARK_NUDGE) {
      const ox = dx * 0.04 * k;
      const oy = dy * 0.04 * k;
      const d = gap2(q, ink, ox, oy);
      if (d >= clear2) return g.add(mark, [ox, oy]);
      if (d > bestD) {
        best = [ox, oy];
        bestD = d;
      }
    }
  }
  return best ? g.add(mark, best) : mark;
}

// A letter's exit hairline is drawn long enough to reach the next letter, and
// when it joins it is cut away (lead_out) for the connector. At the end of a
// word nothing replaces it, so it is cut short instead: a finishing flick.
export const FINAL_RISE = 0.3;

/** End the unjoined exit hairline once it has risen FINAL_RISE from its
 * lowest point (counted from the baseline when the low point is below it,
 * as in g, y, z). Tails that never climb that far are left whole. */
export function trimFinalTail(stroke, leadOut) {
  if (leadOut <= 0 || stroke.length < 3) return stroke;
  const s = g.arcLengths(stroke);
  const start = g.searchsorted(s, s[s.length - 1] - leadOut);
  if (start >= stroke.length - 1) return stroke;
  let j = start;
  for (let k = start + 1; k < stroke.length; k++) if (stroke[k][1] < stroke[j][1]) j = k;
  const target = Math.max(stroke[j][1], 0.0) + FINAL_RISE;
  for (let k = j + 1; k < stroke.length; k++) {
    if (stroke[k][1] >= target) {
      const a = stroke[k - 1];
      const b = stroke[k];
      const t = (target - a[1]) / (b[1] - a[1]);
      return [...stroke.slice(0, k), [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])]];
    }
  }
  return stroke;
}

/**
 * Join placed glyphs (already positioned) into pen paths.
 * placed: [{glyph, main, deferred, x, flourish, marks}]; marks (optional) are
 * apostrophes inside the word, drawn after it like a dot
 */
const barOnly = (pg) => pg.glyph.key === "t" && pg.deferred.length === 1 && pg.deferred[0].length > 1;

/** Strokes drawn after the word, left to right, as [glyph index, points].
 * Joined t's (tt, ttt) share one crossbar: the first bar is stretched to end
 * where the last one ends. */
export function deferredStrokes(placed, joins) {
  const out = [];
  const joined = new Set(joins.map(([a, b]) => `${a},${b}`));
  let i = 0;
  while (i < placed.length) {
    let k = i;
    while (barOnly(placed[k]) && k + 1 < placed.length && barOnly(placed[k + 1]) && joined.has(`${k},${k + 1}`)) k++;
    if (k > i) {
      const bar = placed[i].deferred[0];
      const a = g.arcLengths(bar);
      const total = a[a.length - 1];
      const end = bar[bar.length - 1];
      const last = placed[k].deferred[0];
      const sx = last[last.length - 1][0] - end[0];
      const sy = last[last.length - 1][1] - end[1];
      out.push([i, bar.map(([x, y], j) => [x + (a[j] / total) * sx, y + (a[j] / total) * sy])]);
      // apostrophes over these letters' joins (matt's) are still drawn
      for (let j = i; j <= k; j++) for (const d of placed[j].marks ?? []) out.push([j, d]);
      i = k + 1;
      continue;
    }
    for (const d of placed[i].deferred) out.push([i, d]);
    for (const d of placed[i].marks ?? []) out.push([i, d]);
    i++;
  }
  return out;
}

// The letter's exit where no join carries it on: its hairline trimmed by
// final_trim, or else ended once it has turned up. A letter with no exit (a
// closed word-final o, a capital O or V) has no hairline to trim.
export function unjoinedTail(stroke, glyph) {
  if (glyph.final_trim > 0) return cutEnd(stroke, glyph.final_trim);
  if (glyph.exit !== "none") return trimFinalTail(stroke, glyph.lead_out);
  return stroke;
}

// Is placed[i] a letter followed by an unjoined mark inside the word (a hyphen,
// a stop in "e.g.")? Its tail is tidied as at a word's end.
function endsBeforeMark(placed, i) {
  return i + 1 < placed.length && /^\p{L}+$/u.test(placed[i].glyph.key)
    && !/^[\p{L}\p{N}]+$/u.test(placed[i + 1].glyph.key);
}

export function assembleWord(placed, style) {
  const w = { paths: [], joins: [], width: 0.0, glyph_x: [], pieces: [], keys: placed.map((pg) => pg.glyph.key) };
  if (!placed.length) return w;
  const params = [];
  for (let i = 0; i + 1 < placed.length; i++) params.push(pairParams(style, placed[i].glyph, placed[i + 1].glyph));
  // the word's last letter, ignoring trailing punctuation ("hair," ends in r)
  let lastLetter = -1;
  placed.forEach((pg, i) => {
    if (/^\p{L}+$/u.test(pg.glyph.key)) lastLetter = i;
  });
  let current = null;
  placed.forEach((pg, i) => {
    let stroke = pg.main;
    const prmIn = i > 0 ? params[i - 1] : null;
    const prmOut = i < placed.length - 1 ? params[i] : null;
    const joinedIn = prmIn !== null && prmIn.join;
    const joinsOut = prmOut !== null && prmOut.join;
    let arrive = "auto";
    if (joinedIn) [stroke, arrive] = entryStroke(stroke, pg.glyph, placed[i - 1].glyph, prmIn, style.glyph_slant);
    if (joinsOut) stroke = cutEnd(stroke, prmOut.lead_out);
    else if (i === lastLetter || endsBeforeMark(placed, i)) {
      // tidy word-final tail, also before trailing punctuation ("Thank,")
      // and before a mark inside the word (the e of "Robbie-Jo")
      stroke = unjoinedTail(stroke, pg.glyph);
      if (i === lastLetter && !(pg.glyph.final_trim > 0) && pg.glyph.exit !== "none" && pg.flourish > 0) {
        stroke = flourishClearOfMarks(stroke, pg);
      }
    }
    if (joinedIn && current !== null) {
      const bridge = connector(current, stroke, prmIn.tension, style.glyph_slant, arrive);
      current = [...current, ...bridge.slice(1, -1), ...stroke];
      w.joins.push([i - 1, i]);
      w.pieces.push([bridge, "conn", i]);
    } else {
      if (current !== null) w.paths.push(current);
      current = stroke;
    }
    w.pieces.push([stroke, "glyph", i]);
    w.glyph_x.push(pg.x);
  });
  if (current !== null) w.paths.push(current);
  // deferred strokes after the word; dots and accents kept clear of the rest
  let later = deferredStrokes(placed, w.joins);
  const isMark = later.map(([i, d]) => {
    const m = markStrokes(placed[i].glyph);
    return placed[i].deferred.some((s, k) => s === d && m[k]) || (placed[i].marks ?? []).some((s) => s === d);
  });
  if (isMark.some(Boolean)) {
    const ink = [...w.paths.flatMap(sample), ...later.filter((_, k) => !isMark[k]).flatMap(([, d]) => sample(d))];
    later = later.map(([i, d], k) => [i, isMark[k] ? nudgeMark(d, ink) : d]);
  }
  for (const [i, d] of later) {
    w.paths.push(d);
    w.pieces.push([d, "deferred", i]);
  }
  let mx = -Infinity;
  for (const p of w.paths) for (const q of p) if (q[0] > mx) mx = q[0];
  w.width = w.paths.length ? mx : 0.0;
  return w;
}
