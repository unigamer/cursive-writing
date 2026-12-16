// Lay out text as lines of joined words: a port of cursive/layout.py.
// Units are x-heights, y up.

import * as g from "./geometry.js";
import { assembleWord, cutEnd, cutStart, pairParams, sample } from "./join.js";
import { isAlnum, isAlpha, isLower, isSpace, options, pairEntry } from "./style.js";
import { Variation } from "./variation.js";

// Neighbouring words keep clear by their ink: style.word_clear with a limited
// push, and WORD_TOUCH always (see layout.py).
const WORD_PUSH_MAX = 1.2;
const WORD_TOUCH = 0.3;
const WORD_TOUCH_MAX = 4.0;

/** Words of a paragraph, each with the number of whitespace characters before it (see split_words). */
export function splitWords(para) {
  const out = [];
  let n = 0;
  let cur = "";
  for (const ch of para) {
    if (isSpace(ch)) {
      if (cur) {
        out.push([n, cur]);
        n = 0;
        cur = "";
      }
      n += 1;
    } else cur += ch;
  }
  if (cur) out.push([n, cur]);
  return out;
}

/** Smallest of the distances between points of A and of B shifted right by d. */
function closestShifted(A, B, d) {
  let best = Infinity;
  for (const b of B) {
    const bx = b[0] + d;
    const by = b[1] + 0.0;
    for (const a of A) {
      const dx = a[0] - bx;
      const dy = a[1] - by;
      const q = dx * dx + dy * dy;
      if (q < best) best = q;
    }
  }
  return Math.sqrt(best);
}

/** How far to move point set B right so no point comes within `clear` of A. */
export function clearancePush(A, B, clear, limit) {
  let bmin = Infinity;
  for (const b of B) if (b[0] < bmin) bmin = b[0];
  A = A.filter((a) => a[0] > bmin - clear - limit);
  let amax = -Infinity;
  for (const a of A) if (a[0] > amax) amax = a[0];
  const closest = (d) => {
    const a = A.filter((q) => q[0] > bmin + d - clear);
    const b = A.length ? B.filter((q) => q[0] + d < amax + clear) : [];
    if (!a.length || !b.length) return Infinity;
    return closestShifted(a, b, d);
  };
  let d = 0.0;
  while (closest(d) < clear && d < limit) d += 0.1;
  return Math.min(d, limit);
}

/** Extra space (beyond `gap`, the typed spaces) before a word so its ink keeps clear of the previous word's. */
export function wordPush(style, prev, ink, lo, gap) {
  const [, [plo, phi], pink] = prev;
  const A = g.add(pink, [-plo, 0.0]);
  const B = g.add(ink, [phi - plo + gap - lo, 0.0]);
  let push = clearancePush(A, B, style.word_clear, WORD_PUSH_MAX);
  if (push >= WORD_PUSH_MAX) push += clearancePush(A, g.add(B, [push, 0.0]), WORD_TOUCH, WORD_TOUCH_MAX - push);
  return push;
}

/** Left/right edge of a word's ink within the x-height band, slant removed. */
export function bodyExtent(paths, slant) {
  const pts = paths.flat();
  let band = pts.filter((q) => q[1] > -0.05 && q[1] < 1.05);
  if (!band.length) band = pts;
  let lo = Infinity;
  let hi = -Infinity;
  for (const q of band) {
    const x = q[0] - slant * q[1];
    if (x < lo) lo = x;
    if (x > hi) hi = x;
  }
  return [lo, hi];
}

/** Where marks above the letters stand: slant removed only up to the x-height (see mark_x). */
const markX = (q, slant) => q[0] - slant * Math.min(Math.max(q[1], 0.0), 1.0);

/** bodyExtent widened to all of any punctuation's ink (see word_extent). */
export function wordExtent(word, slant) {
  let [lo, hi] = bodyExtent(word.paths, slant);
  for (const [p, kind, i] of word.pieces) {
    if (kind === "conn" || isAlnum(word.keys[i])) continue;
    for (const q of p) {
      const x = markX(q, slant);
      if (x < lo) lo = x;
      if (x > hi) hi = x;
    }
  }
  return [lo, hi];
}

// An apostrophe between two letters that join (don't) is drawn above the
// join like an i-dot; between letters that do not (O'Brien) it keeps its place.
const APOSTROPHES = ["'", "\u2019"];
const APOSTROPHE_GAP = 0.25;
const APOSTROPHE_CLEAR = 0.2;
const APOSTROPHE_PUSH = 0.8;

/** How far `right` can move left until some point of it is `clear` from `left` (see _room in layout.py). */
function room(left, right, clear) {
  let best = Infinity;
  for (const [rx, ry] of right) {
    for (const [lx, ly] of left) {
      const dy = ry - ly;
      const d2 = clear * clear - dy * dy;
      if (d2 > 0) {
        const gap = rx - lx - Math.sqrt(d2);
        if (gap < best) best = gap;
      }
    }
  }
  return best;
}

/** [the apostrophe's strokes moved to stand between the letters, extra push for the second letter] (see over_join). */
function overJoin(strokes, left, right, slant) {
  const a = bodyExtent([cutEnd(left.main, left.glyph.lead_out)], slant)[1];
  const b = bodyExtent([cutStart(right.main, right.glyph.lead_in)], slant)[0];
  let lo = Infinity;
  let hi = -Infinity;
  for (const s of strokes) {
    for (const q of s) {
      const x = markX(q, slant);
      if (x < lo) lo = x;
      if (x > hi) hi = x;
    }
  }
  let dx = (a + b) / 2 - (lo + hi) / 2;
  const mark = strokes.flatMap(sample);
  const ink = sample(right.main);
  let push = 0.0;
  const over = -room(sample(left.main), mark, APOSTROPHE_CLEAR);
  if (over > dx) {
    dx = over;
    let shoulder = Infinity;
    for (const q of ink) if (q[1] > 0.8 && q[0] < shoulder) shoulder = q[0];
    let mlo = Infinity;
    let mhi = -Infinity;
    for (const [qx] of mark) {
      if (qx < mlo) mlo = qx;
      if (qx > mhi) mhi = qx;
    }
    push = (mlo + mhi) / 2 + dx - shoulder;
  }
  push = Math.max(push, dx - room(mark, ink, APOSTROPHE_CLEAR), 0.0);
  return [strokes.map((s) => s.map(([x, y]) => [x + dx, y + 0.0])), Math.min(push, APOSTROPHE_PUSH)];
}

const transform = (p, m, o) => p.map(([x, y]) => [x * m[0][0] + y * m[0][1] + o[0], x * m[1][0] + y * m[1][1] + o[1]]);

/** [word, advance width]; `overrides` maps a char to a glyph to use instead. */
export function placeWord(text, style, v, overrides = null) {
  const placed = [];
  let x = 0.0;
  const chars = Array.from(text);
  const letters = [];
  chars.forEach((c, i) => {
    if (isAlpha(c)) letters.push(i);
  });
  const [first, last] = letters.length ? [letters[0], letters[letters.length - 1]] : [-1, -1];
  let apostrophe = null; // [glyph, m, off, dadv] of an apostrophe waiting for the letter after it

  const put = (gl, m, off, dadv, warp, flourish) => {
    if (placed.length) {
      const pair = pairEntry(style, placed[placed.length - 1].glyph, gl);
      if (pair && pair.dx) x += Number(pair.dx);
    }
    const o = [x + off[0], 0.0 + off[1]];
    const shape = warp ?? ((p) => p);
    placed.push({
      glyph: gl,
      main: transform(shape(gl.strokes[0].points), m, o),
      deferred: gl.strokes.slice(1).map((s) => transform(shape(s.points), m, o)),
      x,
      flourish,
      marks: [],
    });
    x += gl.advance * m[0][0] + style.tracking + dadv;
  };

  chars.forEach((ch, i) => {
    const pos = first === last && last === i ? "isol" : i === first ? "init" : i === last ? "fina" : "medi";
    const opts = overrides && ch in overrides ? [overrides[ch]] : options(style, ch, pos);
    if (!opts.length) {
      x += style.word_space * 0.5;
      return;
    }
    // the second of a doubled letter (ll, ee) must not look stamped from the first
    v.repeat = placed.length > 0 && i > 0 && chars[i - 1] === ch;
    const gl = v.choose(opts, v.repeat ? placed[placed.length - 1].glyph : null);
    const [m, off, dadv] = v.glyphTransform();
    const warp = isLower(ch) ? v.loopWarp(gl.strokes[0].points, style.glyph_slant) : null;
    if (APOSTROPHES.includes(ch) && placed.length && isAlpha(placed[placed.length - 1].glyph.key)
        && i + 1 < chars.length && isAlpha(chars[i + 1])) {
      apostrophe = [gl, m, off, dadv];
      return;
    }
    let mark = null;
    if (apostrophe !== null) {
      const [agl, am, aoff, adadv] = apostrophe;
      apostrophe = null;
      if (pairParams(style, placed[placed.length - 1].glyph, gl).join) {
        const o = [x + aoff[0], 0.0 + aoff[1]];
        mark = agl.strokes.map((s) => transform(s.points, am, o));
        x += APOSTROPHE_GAP;
      } else put(agl, am, aoff, adadv, null, 0.0);
    }
    put(gl, m, off, dadv, warp, i === last && last === chars.length - 1 && isLower(ch) ? v.flourish() : 0.0);
    if (mark !== null) {
      const n = placed.length;
      const [moved, push] = overJoin(mark, placed[n - 2], placed[n - 1], style.glyph_slant);
      placed[n - 2].marks.push(...moved);
      const pg = placed[n - 1];
      pg.main = g.add(pg.main, [push, 0.0]);
      pg.deferred = pg.deferred.map((d) => g.add(d, [push, 0.0]));
      pg.x += push;
      x += push;
    }
  });
  if (apostrophe !== null) put(...apostrophe, null, 0.0); // the letter after it had no glyph
  return [assembleWord(placed, style), x];
}

/**
 * Break text into lines no wider than `width` (x-heights, null = no wrap).
 * Returns [{paths, width, baseline}].
 */
export function layout(text, style, { width = null, seed = 0, amount = 1.0, align = "left" } = {}) {
  const v = new Variation(style.variation, seed, amount);
  const shear = Math.tan(style.slant * (Math.PI / 180.0));
  const lines = [];
  let y = 0.0;
  for (const para of text.split("\n")) {
    let cur = []; // [word, [lo, hi], ink, gap, push]
    let curW = 0.0;
    // the line's final ink (slanted) from its left edge: lines break on it, so
    // ink stays inside both margins (see layout.py)
    let inkLo = 0.0;
    let inkHi = 0.0;
    let lead = 0.0; // indent of the line being built (leading spaces of the paragraph)
    let firstLine = true;
    const flush = () => {
      const paths = [];
      let x = lead;
      cur.forEach(([word, [lo, hi], , gap, push], k) => {
        if (k) x += gap + push; // spaces at a line break are dropped
        const sx = x - lo;
        for (const p of word.paths) paths.push(g.add(p, [sx, y]));
        x += hi - lo;
      });
      lines.push({ paths, width: x, baseline: y });
      y -= style.line_height;
      cur = [];
      curW = 0.0;
      lead = 0.0;
      firstLine = false;
    };
    let spaces = 0;
    for (const [n, wtext] of splitWords(para)) {
      spaces += n;
      const [word] = placeWord(wtext, style, v);
      if (!word.paths.length) continue; // nothing drawn: its spaces carry over to the next word
      const gap = style.word_space * spaces;
      spaces = 0;
      const [lo, hi] = wordExtent(word, style.glyph_slant);
      const ink = word.paths.flatMap((p) => (p.length > 1 ? g.resample(p, 0.03) : p));
      // the word's slanted ink, measured from its body's left edge
      let xmin = Infinity;
      let xmax = -Infinity;
      for (const p of word.paths) {
        for (const q of p) {
          const x = q[0] + q[1] * shear;
          if (x < xmin) xmin = x;
          if (x > xmax) xmax = x;
        }
      }
      const reachLo = xmin - lo;
      const reachHi = xmax - lo;
      if (!cur.length && firstLine) {
        lead = gap;
        curW = lead;
      }
      let push = cur.length ? wordPush(style, cur[cur.length - 1], ink, lo, gap) : 0.0;
      let addW = !cur.length ? hi - lo : gap + push + (hi - lo);
      const start = curW + (cur.length ? gap + push : 0.0);
      let newLo = cur.length ? Math.min(inkLo, start + reachLo) : start + reachLo;
      let newHi = cur.length ? Math.max(inkHi, start + reachHi) : start + reachHi;
      if (width !== null && cur.length && newHi - Math.min(0.0, newLo) > width) {
        flush();
        push = 0.0;
        addW = hi - lo;
        newLo = reachLo;
        newHi = reachHi;
      }
      cur.push([word, [lo, hi], ink, gap, push]);
      curW += addW;
      inkLo = newLo;
      inkHi = newHi;
    }
    flush();
  }

  // slant, wobble, then align on the final ink (see layout.py); ln.width stays
  // the advance width, only the paths move
  for (const ln of lines) {
    const field = v.lineField();
    let out = ln.paths.map((p) => {
      let q = p;
      if (shear) q = q.map(([qx, qy]) => [qx + (qy - ln.baseline) * shear, qy + 0.0]);
      q = q.length > 1 ? g.resample(q, 0.02) : q;
      return field(q);
    });
    if (width !== null && out.length && (align === "center" || align === "right")) {
      let lo = Infinity, hi = -Infinity;
      for (const p of out) for (const q of p) { if (q[0] < lo) lo = q[0]; if (q[0] > hi) hi = q[0]; }
      const dx = align === "center" ? width / 2 - (lo + hi) / 2 : width - hi;
      out = out.map((p) => g.add(p, [dx, 0.0]));
    }
    let minx = Infinity;
    for (const p of out) for (const q of p) if (q[0] < minx) minx = q[0];
    if (!out.length) minx = 0.0;
    if (width !== null && minx < 0) out = out.map((p) => g.add(p, [-minx, 0.0]));
    ln.paths = out;
  }
  return lines;
}
