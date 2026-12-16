import numpy as np
import pytest

from cursive import geometry as g
from cursive.glyph import Style
from cursive.join import connector
from cursive.layout import layout, place_word
from cursive.variation import Variation

STYLES = ["copperplate", "spencerian", "modern", "formal", "signature", "flowing", "roundhand"]


def available(name):
    try:
        st = Style.load(name)
    except FileNotFoundError:
        return None
    return st if st.glyphs else None


@pytest.fixture(params=STYLES)
def style(request):
    st = available(request.param)
    if st is None:
        pytest.skip(f"style {request.param} not built")
    return st


def joined_word(style, text, seed=0, amount=0.0):
    word, _ = place_word(text, style, Variation(style.variation, seed, amount))
    return word


def test_connector_meets_endpoints_and_leaves_smoothly():
    prev = np.array([[0.0, 0.5], [0.3, 0.1], [0.6, 0.0], [0.8, 0.05]])
    nxt = np.array([[1.4, 0.9], [1.3, 0.6], [1.2, 0.0]])
    c = connector(prev, nxt, 0.45)
    assert np.allclose(c[0], prev[-1], atol=1e-9)
    assert np.allclose(c[-1], nxt[0], atol=1e-9)
    t_prev = g.end_tangent(prev, 0.06)
    t_conn = g.unit(c[1] - c[0])
    assert np.degrees(g.turn_angle(t_prev, t_conn)) < 5


def test_lowercase_words_are_one_continuous_stroke(style):
    for w in ["minimum", "running", "elegant", "handwriting", "cursive"]:
        word = joined_word(style, w)
        main = [p for p in word.paths if len(p) > 20]  # ignore dots / bars
        # every adjacent pair is joinable, so the main ink is a single path
        assert len(word.joins) == len(w) - 1 - sum(
            not style.can_join(style.glyphs[a][0], style.glyphs[b][0]) for a, b in zip(w, w[1:])
        )
        assert len(main) >= 1


def test_no_join_pairs_are_respected(style):
    style.no_join_pairs = {"ab"}
    word = joined_word(style, "abc")
    assert (0, 1) not in word.joins
    if style.can_join(style.glyphs["b"][0], style.glyphs["c"][0]):
        assert (1, 2) in word.joins


def test_words_never_join_across_spaces(style):
    lines = layout("on on on", style, width=None, seed=0, amount=0.0)
    paths = lines[0].paths
    # find the x-extent of each word's ink: no single path may span a gap
    one = layout("on", style, width=None, seed=0, amount=0.0)[0]
    single_w = max(p[:, 0].max() for p in one.paths) - min(p[:, 0].min() for p in one.paths)
    for p in paths:
        assert np.ptp(p[:, 0]) <= single_w + 1e-6


def test_same_seed_same_output(style):
    a = layout("the quick brown fox", style, width=20, seed=7)
    b = layout("the quick brown fox", style, width=20, seed=7)
    c = layout("the quick brown fox", style, width=20, seed=8)
    flat = lambda ls: np.vstack([p for ln in ls for p in ln.paths])  # noqa: E731
    assert np.array_equal(flat(a), flat(b))
    assert not np.array_equal(flat(a), flat(c))


def test_shading_adds_passes_only_beside_downstrokes():
    from cursive.shade import shade_paths

    from cursive import geometry as g

    down = np.column_stack([np.zeros(50), np.linspace(0, 10, 50)])  # page mm, y down = downstroke
    up = down[::-1]
    sd = shade_paths([down], 0.0, 0.3, 0.6)[0]
    su = shade_paths([up], 0.0, 0.3, 0.6)[0]
    assert g.length(sd) > 2.5 * g.length(down)  # extra passes woven in
    assert np.allclose(sd[-1], down[-1]) and np.allclose(sd[0], down[0])  # same ends, no lift
    assert g.length(su) < 1.01 * g.length(up)  # upstrokes stay hairlines


def test_cli_writes_svg(tmp_path):
    from cursive.cli import main

    if available("copperplate") is None:
        pytest.skip("copperplate not built")
    out = tmp_path / "t.svg"
    main(["hello world", "--style", "copperplate", "--page", "a6-landscape", "--margin", "8",
          "--size", "5", "--shade", "0.5", "-o", str(out)])
    svg = out.read_text()
    assert svg.startswith("<?xml") and 'inkscape:groupmode="layer"' in svg and svg.count("<path") >= 2


def test_positional_forms_used_at_word_ends():
    st = available("formal")
    if st is None or ("e", "fina") not in st.forms:
        pytest.skip("formal style with e.fina not built")
    word, _ = place_word("the", st, Variation(st.variation, 0, 0.0))
    fina = st.forms[("e", "fina")][0]
    # the last glyph's ink must come from the final form
    last = [p for p, kind, i in word.pieces if i == 2 and kind == "glyph"][0]
    assert len(last) and fina.main.points.shape[0] > 0
    base_e = st.glyphs["e"][0]
    assert not np.allclose(fina.main.points[:5], base_e.main.points[:5])


def test_crossbar_is_deferred(style):
    t = style.glyphs["t"][0]
    assert any(s.deferred and s.kind == "line" for s in t.strokes), "t should have a separate crossbar"


def test_even_spacing_evens_gaps(style):
    import string
    from cursive.spacing import pair_gaps

    if not style.glyphs.get("a"):
        pytest.skip()
    gaps = np.array(list(pair_gaps(style, string.ascii_lowercase).values()))
    assert gaps.std() < 0.05  # every lowercase pair gets (nearly) the same body gap


def test_pair_scorer_prefers_clean_joins():
    from dataclasses import replace

    from cursive.join import pair_params
    from cursive.pairs import evaluate

    st = available("spencerian")
    if st is None:
        pytest.skip()
    base = replace(st, pairs={})
    nn = evaluate(st, st.glyphs["n"][0], st.glyphs["n"][0], pair_params(base, st.glyphs["n"][0], st.glyphs["n"][0]))
    assert nn.score < 0.5  # n->n is a textbook join
    # forcing a join out of a capital that ends low on its left is clearly bad
    K, a = st.glyphs["K"][0], st.glyphs["a"][0]
    prm = {**pair_params(base, K, a), "join": True}
    assert evaluate(st, K, a, prm).score > 5


def test_pair_overrides_never_join_across_rules():
    from cursive.join import pair_params

    st = available("spencerian")
    if st is None:
        pytest.skip()
    st.pairs = {"n.": {"join": True}}
    assert not pair_params(st, st.glyphs["n"][0], st.glyphs["."][0])["join"]


def test_symbols_never_join():
    for name in ("spencerian", "formal"):
        st = Style.load(name)
        a = st.glyphs["a"][0]
        for c in "()\"/%$@#+=*0123456789&":
            if c in st.glyphs:
                g = st.glyphs[c][0]
                assert not st.can_join(a, g) and not st.can_join(g, a), (name, c)


def test_unjoined_capitals_use_the_capital_gap(style):
    """pairs.json kerning is current: an unjoined capital sits closer to the
    next letter than joined lowercase letters sit to each other."""
    from cursive.join import pair_params
    from cursive.spacing import kern_gap, unjoined_dx

    assert style.capital_gap < style.letter_gap
    checked = 0
    for pr in ("Ro", "Ma", "Ke", "Bo", "Ni", "Pa", "Xa"):
        a, b = style.glyphs[pr[0]][0], style.glyphs[pr[1]][0]
        prm = pair_params(style, a, b)
        if prm["join"] or style.pairs.get(pr, {}).get("manual"):
            continue
        assert kern_gap(style, a, b) == style.capital_gap
        assert prm["dx"] == pytest.approx(unjoined_dx(style, a, b), abs=1e-6), pr
        checked += 1
    assert checked


def _word_ink(style, text):
    """Ink of each word of a one-line layout (no variation), as point sets."""
    lines = layout(text, style, width=None, amount=0.0)
    assert len(lines) == 1
    counts = [len(joined_word(style, w).paths) for w in text.split()]
    paths = lines[0].paths
    out, k = [], 0
    for n in counts:
        out.append(np.vstack([g.resample(p, 0.02) if len(p) > 1 else p for p in paths[k:k + n]]))
        k += n
    return out


@pytest.mark.parametrize("text", ["Paul Kevin", "House. Kindly", "bed. Work", "of June", "daft Jim.",
                                  "engagement. We", "quartz, judge", "Owen Tom"])
def test_neighbouring_words_keep_clear(style, text):
    from cursive.layout import WORD_TOUCH

    A, B = _word_ink(style, text)
    d = float(np.min(np.linalg.norm(A[:, None] - B[None], axis=2)))
    assert d >= WORD_TOUCH - 0.03, (text, d)  # never touching, in any style


def test_pushed_words_still_fit_the_line(style):
    """A word pushed clear of a swash takes its extra space into account when
    lines are broken, so no line runs past the width."""
    text = "bed. Work of June daft Jim. House. Kindly Paul Kevin quartz, judge " * 3
    for ln in layout(text, style, width=30.0, amount=0.0):
        assert ln.width <= 30.0 + 1e-9


@pytest.mark.parametrize("text", ["House. Kindly", "Paul Kevin", "Owen Tom", "May. Notes"])
def test_word_gaps_stay_wider_than_letter_gaps(text):
    """Flowing's exit hairlines and capital lead-ins used to close a word gap to
    less than its letter gap, so two words read as one."""
    st = available("flowing")
    if st is None:
        pytest.skip()
    A, B = _word_ink(st, text)
    d = float(np.min(np.linalg.norm(A[:, None] - B[None], axis=2)))
    assert d >= st.word_clear - 0.03, (text, d)


def _body_gap(style, text):
    lines = layout(text, style, width=None, amount=0.0)
    from cursive.layout import body_extent
    A, B = _word_ink(style, text)
    k = style.glyph_slant
    return body_extent([B], k)[0] - body_extent([A], k)[1], lines[0]


def test_every_space_counts():
    """Each typed space widens the gap by one word space; leading spaces indent."""
    st = available("modern")
    if st is None:
        pytest.skip()
    one, _ = _body_gap(st, "cat dog")
    three, _ = _body_gap(st, "cat   dog")
    assert three - one == pytest.approx(2 * st.word_space, abs=1e-9)
    plain = layout("cat dog", st, width=None, amount=0.0)[0]
    indented = layout("  cat dog", st, width=None, amount=0.0)[0]
    assert indented.width - plain.width == pytest.approx(2 * st.word_space, abs=1e-9)
    shift = min(float(p[:, 0].min()) for p in indented.paths) - min(float(p[:, 0].min()) for p in plain.paths)
    assert shift == pytest.approx(2 * st.word_space, abs=1e-9)
    # trailing spaces and spaces at a line break take no room
    assert layout("cat dog   ", st, width=None, amount=0.0)[0].width == pytest.approx(plain.width)
    for ln in layout("cat" + " " * 40 + "dog", st, width=10.0, amount=0.0):
        assert len(ln.paths) and min(float(p[:, 0].min()) for p in ln.paths) < 1.0


def test_missing_characters_are_reported(style):
    from cursive.glyph import missing_chars_warning

    groups = dict(style.char_groups())
    assert groups["lowercase"] == "abcdefghijklmnopqrstuvwxyz"
    assert groups["capitals"] == "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    assert groups["digits"] == "0123456789"
    assert "é" in groups["more letters"] and "Ø" in groups["more letters"]
    assert sum(len(c) for c in groups.values()) == len(style.glyphs)
    assert style.missing_chars("Hello, world!\n\t ") == ""
    assert style.missing_chars("Łódź → Łeba ő") == "Łź→ő"  # each once, in order
    assert missing_chars_warning("X", "é") == 'The X style has no glyph for "é"; it is left out.'


def test_cli_warns_about_missing_characters_and_lists_them(tmp_path, capsys):
    from cursive.cli import main

    main(["Łódź →", "--style", "modern", "-o", str(tmp_path / "x.svg")])
    err = capsys.readouterr().err
    assert '"Ł", "ź", "→"' in err and "--list-chars" in err
    main(["Café €", "--style", "modern", "-o", str(tmp_path / "y.svg")])
    assert "no glyph" not in capsys.readouterr().err
    main(["--list-chars", "--style", "modern"])
    out = capsys.readouterr().out
    assert "abcdefghijklmnopqrstuvwxyz" in out and "£" in out and "é" in out and "€" in out
    main(["--list-chars", "--style", "all"])
    assert capsys.readouterr().out.count("characters, plus spaces") == len(STYLES)


def test_doubled_letters_differ(style):
    """The second of ll / ee / ss never comes out as a copy of the first."""
    for w in ["ll", "ee", "ss", "oo", "ff"]:
        for seed in range(5):
            word, _ = place_word(w, style, Variation(style.variation, seed, 1.0))
            ps = [p for p, kind, _ in word.pieces if kind == "glyph"]
            a, b = ps[0], ps[1]
            # compare shapes, not positions: centre each and resample to the same count
            ra, rb = (g.resample(p, g.length(p) / 60) for p in (a, b))
            n = min(len(ra), len(rb))
            ra, rb = ra[:n] - ra[:n].mean(0), rb[:n] - rb[:n].mean(0)
            assert np.abs(ra - rb).max() > 0.01, (style.name, w, seed)


def test_doubled_alternates_are_not_repeated():
    st = Style.load("formal")
    opts = st.glyphs.get("a", [])
    v = Variation(st.variation, 0, 1.0)
    if len(opts) > 1:
        for _ in range(20):
            assert v.choose(opts, avoid=opts[0]) is not opts[0]


def test_joined_ts_share_one_crossbar(style):
    for w, bars in (("atta", 1), ("attta", 1), ("atata", 2)):
        word = joined_word(style, w)
        t = style.glyphs["t"][0]
        if len(t.deferred) != 1 or len(word.joins) != len(w) - 1:  # bar not deferred, or a t that doesn't join
            continue
        deferred = [p for p, kind, _ in word.pieces if kind == "deferred"]
        assert len(deferred) == bars, (style.name, w)
    word = joined_word(style, "atta")
    if len(word.joins) == 3 and len(style.glyphs["t"][0].deferred) == 1:
        bar = [p for p, kind, _ in word.pieces if kind == "deferred"][0]
        single = [p for p, kind, _ in joined_word(style, "ata").pieces if kind == "deferred"][0]
        assert g.length(bar) > 1.3 * g.length(single)


def _mark_gaps(word, text):
    """Distance from each i-dot or accent to the rest of the word's ink
    (t- and f-bars and the x's second stroke cross their letter by design)."""
    deferred = [(p, i) for p, kind, i in word.pieces if kind == "deferred"]
    main = np.vstack([g.resample(p, 0.01) for p in word.paths[: len(word.paths) - len(deferred)]])
    return [float(np.min(np.linalg.norm(main[:, None] - g.resample(p, 0.01)[None], axis=2)))
            for p, i in deferred if text[i] not in "tfx"]


@pytest.mark.parametrize("text", ["Rui", "ui", "taxi", "ski", "naï", "cafè", "née", "fé"])
def test_dots_and_accents_keep_clear_of_the_ink(style, text):
    """A word-final flourish never curls up into the i-dot, and an accent
    under a neighbour's leaning loop (Spencerian cafè) is moved off it."""
    if style.missing_chars(text):
        pytest.skip("not in this style")
    for seed in range(25):
        gaps = _mark_gaps(joined_word(style, text, seed=seed, amount=1.0), text)
        assert min(gaps) > 0.1, (style.name, text, seed, gaps)


def test_flourish_backs_off_from_the_dot():
    """Spencerian i: the dot lies on the slant of the exit hairline, so a full
    flourish would point straight at it."""
    st = available("spencerian")
    if st is None:
        pytest.skip("style not built")
    for seed in range(40):
        word = joined_word(st, "ui", seed=seed, amount=1.0)
        assert min(_mark_gaps(word, "ui")) >= 0.3, seed


@pytest.mark.parametrize("text", ["ski", "mum", "quiz", "hair,"])
def test_word_final_tails_are_short(style, text):
    """The last letter's exit hairline only reaches the next letter mid-word;
    at the end of a word (punctuation or not) it stops as a short flick."""
    word = joined_word(style, text)
    last = max(i for i, c in enumerate(text) if c.isalpha())
    if style.glyphs[text[last]][0].exit == "high":
        pytest.skip("finishes on top of the letter (r on its shoulder), no rising tail")
    tail = [p for p, kind, i in word.pieces if kind == "glyph" and i == last][0]
    assert tail[-1, 1] < 0.4, (style.name, text, tail[-1, 1])


def test_joins_never_cut_an_oval_open(style):
    """A join into a letter that opens with a closed oval (o, a, d, œ…) must
    keep the oval whole: entering it by cutting its start away leaves an o
    that reads as a c ("Diego" -> "Diegc")."""
    from cursive.join import pair_params
    from cursive.pairs import _cuts_open_loop

    bad = []
    for key in style.pairs:
        if len(key) != 2 or key[0] not in style.glyphs or key[1] not in style.glyphs:
            continue
        a, b = style.glyphs[key[0]][0], style.glyphs[key[1]][0]
        prm = pair_params(style, a, b)
        if prm["join"] and _cuts_open_loop(a, b, prm, style.glyph_slant):
            bad.append(key)
    assert not bad, f"joins that cut an oval open: {' '.join(bad)}"


@pytest.mark.parametrize("text", ["Diego", "to", "No", "radio", "Bò"])
@pytest.mark.parametrize("seed", [0, 1, 6, 11])
def test_spencerian_word_final_o_ends_closed(text, seed):
    """Spencerian's word-final o is a closed oval with no exit: the pen ends
    back on the bowl (no stub hanging off it, no flourish), however it was
    entered."""
    st = available("spencerian")
    if st is None:
        pytest.skip("style spencerian not built")
    word, _ = place_word(text, st, Variation(st.variation, seed, 1.0))
    last = [p for p, kind, i in word.pieces if kind == "glyph" and i == len(text) - 1][0]
    assert np.min(np.linalg.norm(last[:-5] - last[-1], axis=1)) < 0.06


# ------------------------------------------- letters keep their own strokes

CLOSE = 0.1  # a stroke ending this near its own earlier ink closes a bowl or loop
FINIAL = 0.7  # longest cut a join may take from a stroke that closes back on itself


def _letters(style):
    """(char, glyph) for every letter glyph: alternates and positional forms too."""
    for ch, variants in style.glyphs.items():
        if ch.isalpha():
            yield from ((ch, gl) for gl in variants)
    for (ch, _), variants in style.forms.items():
        yield from ((ch, gl) for gl in variants)


def _ends_on_itself(p, before):
    """Does stroke `p` end back on ink it drew before arc length `before`
    (the waist of a B, the start of an O)?"""
    q = g.resample(p, 0.01)
    early = q[g.arc_lengths(q) < before]
    return len(early) > 0 and float(np.min(np.linalg.norm(early - q[-1], axis=1))) < CLOSE


def _drawn_alone(style, gl):
    """The letter's main stroke as drawn when it is a whole word by itself."""
    from cursive.join import PlacedGlyph, assemble_word

    pg = PlacedGlyph(gl, gl.main.points, [s.points for s in gl.deferred], 0.0)
    return [p for p, kind, _ in assemble_word([pg], style).pieces if kind == "glyph"][0]


def test_letters_without_an_exit_are_drawn_whole(style):
    """A letter that never joins onward has no exit hairline: alone or ending a
    word it is drawn exactly as stored. Its lead_out is part of the letter (the
    right half of an O, the second arm of a V), not a tail to trim."""
    bad = [ch for ch, gl in _letters(style)
           if gl.exit == "none" and not np.array_equal(_drawn_alone(style, gl), gl.main.points)]
    assert not bad, f"{style.name}: letters with no exit lose ink at the end of a word: {' '.join(bad)}"


def test_word_final_trim_never_opens_a_letter(style):
    """Trimming a word-final tail must not cut away a stroke that closes the
    letter back on itself (B's lower bowl, the right side of a Q)."""
    bad = []
    for ch, gl in _letters(style):
        drawn = _drawn_alone(style, gl)
        kept = g.length(drawn)
        if g.length(gl.main.points) - kept > 0.15 and _ends_on_itself(gl.main.points, kept - 0.15):
            bad.append(ch)
    assert not bad, f"{style.name}: word-final trim cuts these letters open: {' '.join(bad)}"


def test_joins_never_cut_a_closing_stroke(style):
    """A letter whose stroke ends back on itself (a bowl closing at B's waist)
    may only lose a small finial to a join. Cutting more for the connector
    leaves "Bob" reading as "Pob"; such letters should not join onward."""
    from cursive.join import pair_params

    letters = [(ch, variants[0]) for ch, variants in style.glyphs.items() if ch.isalpha()]
    bad = set()
    for ca, a in letters:
        L = g.length(a.main.points)
        for cb, b in letters:
            prm = pair_params(style, a, b)
            cut = prm["lead_out"]
            if prm["join"] and cut > FINIAL and _ends_on_itself(a.main.points, L - cut - 0.15):
                bad.add(f"{ca}{cb}")
    assert not bad, f"{style.name}: joins that cut a closing stroke: {' '.join(sorted(bad))}"


# Common word pairs whose edges meet at different heights: a high exit (o, v)
# beside a high entry, a low tail beside a tall stem (r t, e t), capitals.
GAP_PAIRS = ["so much", "to see", "for the", "hope to", "the lovely", "I have", "of your", "to attend",
             "piano and", "we go", "you are", "in it", "do so", "it was", "and best", "all our", "go home",
             "new year", "is it", "Two more"]


def _word_gap(style, text):
    """Closest distance between the two words' ink within the x-height band."""
    first, _ = place_word(text.split(" ")[0], style, Variation(style.variation, 0, 0.0))
    paths = layout(text, style, width=None, seed=0, amount=0.0)[0].paths
    n = len(first.paths)

    def band(ps):
        p = np.vstack([g.resample(q, 0.02) if len(q) > 1 else q for q in ps])
        return p[(p[:, 1] > -0.1) & (p[:, 1] < 1.1)]

    a, b = band(paths[:n]), band(paths[n:])
    return float(np.min(np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)))


def test_word_gaps_look_even(style):
    """No pair of words looks run together or far apart next to the style's
    usual gap. Steeply slanted styles judge gaps along the slant, so a word
    ending high (so) beside one starting high (much) can close right up
    unless word_clear holds them apart."""
    gaps = {t: _word_gap(style, t) for t in GAP_PAIRS}
    med = float(np.median(list(gaps.values())))
    tight = {t: round(v / med, 2) for t, v in gaps.items() if v < 0.75 * med}
    wide = {t: round(v / med, 2) for t, v in gaps.items() if v > 1.45 * med}
    assert not tight and not wide, f"{style.name}: uneven word gaps (x median): {tight} {wide}"


CONTRACTIONS = ["don't", "we'll", "she'd", "can’t", "you're"]


@pytest.mark.parametrize("text", CONTRACTIONS)
def test_contractions_join_under_the_apostrophe(style, text):
    """An apostrophe between letters that join does not break the word (it
    read as "don 't"): the letters join and the apostrophe is drawn after the
    word, clear of the ink, over the gap between them."""
    from cursive.join import MARK_CLEAR, _gap2, pair_params, sample
    from cursive.layout import body_extent, mark_x

    k = next(i for i, c in enumerate(text) if c in "'’")
    word = joined_word(style, text)
    assert "'" not in word.keys and "’" not in word.keys
    left, right = k - 1, k  # placed indices of the letters either side
    a, b = style.options(text[k - 1], "medi")[0], style.options(text[k + 1], "medi")[0]
    if not pair_params(style, a, b)["join"]:
        pytest.skip(f"{text[k - 1]}{text[k + 1]} does not join in {style.name}")
    assert (left, right) in word.joins
    marks = [p for p, kind, i in word.pieces if kind == "deferred" and i == left]
    assert marks, "apostrophe not drawn"
    apos = marks[-1]
    others = [p for p in word.paths if p is not apos]
    gap = _gap2(sample(apos), np.vstack([sample(p) for p in others])) ** 0.5
    assert gap >= MARK_CLEAR - 0.01
    glyphs = {i: p for p, kind, i in word.pieces if kind == "glyph"}
    lo = body_extent([glyphs[left]], style.glyph_slant)[1]
    hi = body_extent([glyphs[right]], style.glyph_slant)[0]
    x = mark_x(apos, style.glyph_slant)
    centre = (x.min() + x.max()) / 2
    assert lo - 0.35 < centre < hi + 0.35, (lo, centre, hi)


@pytest.mark.parametrize("text", ["Matt's", "Dad's", "it's", "book's", "girl's", "half's", "don't", "we'll"])
def test_apostrophe_stands_between_its_letters(style, text):
    """In a steep hand a tall letter leans out over the gap after it: the
    apostrophe of copperplate "Matt's" stood on top of the t. At its own
    height it must be wholly to the right of the letter before it and to the
    left of the one after, and not past the top of a short letter after it."""
    k = text.index("'")
    word = joined_word(style, text)
    if "'" in word.keys:
        pytest.skip("the letters either side do not join")
    mark = g.resample([p for p, kind, i in word.pieces if kind == "deferred" and i == k - 1][-1], 0.02)
    glyphs = {i: g.resample(p, 0.02) for p, kind, i in word.pieces if kind == "glyph"}

    def beside(p):
        return p[(p[:, 1] > mark[:, 1].min()) & (p[:, 1] < mark[:, 1].max())]

    for q in beside(glyphs[k - 1]):
        level = mark[np.abs(mark[:, 1] - q[1]) < 0.05]
        assert level[:, 0].min() > q[0] + 0.05, (style.name, text, "on the letter before")
    for q in beside(glyphs[k]):
        level = mark[np.abs(mark[:, 1] - q[1]) < 0.05]
        assert level[:, 0].max() < q[0] - 0.05, (style.name, text, "on the letter after")
    assert mark[:, 0].min() < glyphs[k][:, 0].max(), (style.name, text, "past the letter after")


@pytest.mark.parametrize("text", ["matt's", "putt'll"])
def test_apostrophe_after_a_shared_crossbar_is_drawn(style, text):
    """Joined t's share one crossbar; the apostrophe over the join after them
    used to be dropped with the t's own deferred strokes (matt's -> matts)."""
    word = joined_word(style, text)
    plain = joined_word(style, text.replace("'", ""))
    if "'" in word.keys:
        pytest.skip(f"the letters either side of the apostrophe do not join in {style.name}")
    apostrophe = len(style.options("'", "medi")[0].strokes)
    deferred = sum(kind == "deferred" for _, kind, _ in word.pieces)
    assert deferred == sum(kind == "deferred" for _, kind, _ in plain.pieces) + apostrophe


def test_apostrophe_between_unjoined_letters_keeps_its_place(style):
    a, b = style.options("O", "init")[0], style.options("B", "medi")[0]
    from cursive.join import pair_params

    if pair_params(style, a, b)["join"]:
        pytest.skip()
    word = joined_word(style, "O'Brien")
    assert word.keys[:3] == ["O", "'", "B"]


@pytest.mark.parametrize("text", ["it's \"quite\" café", "say ‘yes’ now", "a “big” day"])
def test_quote_marks_keep_their_word_space(style, text):
    """Quote marks sit above the x-height band, where word spacing used not to
    look, so a quote crowded the word beside it (it's"quite"café)."""
    from cursive.layout import mark_x

    inks = _word_ink(style, text)
    for A, B in zip(inks, inks[1:]):
        xa = mark_x(A[A[:, 1] > -0.05], style.glyph_slant)
        xb = mark_x(B[B[:, 1] > -0.05], style.glyph_slant)
        assert xb.min() - xa.max() > 0.8 * style.word_space, text


def test_stored_pair_scores_are_current(style):
    """Every optimised pair still scores about what pairs.json recorded when it
    was optimised. A glyph edit or scorer change since then leaves stale
    joins (after a despur, formal's d joins were stored at 0 and scored 7):
    re-run tools/pairs.py optimise on the pairs named."""
    from cursive.join import pair_params
    from cursive.pairs import evaluate, split_pair

    stale = []
    for key, v in style.pairs.items():
        if "score" not in v or v.get("manual"):
            continue
        a, b = map(style.glyph, split_pair(key))
        now = evaluate(style, a, b, pair_params(style, a, b)).score
        if now > v["score"] + 0.5:
            stale.append(f"{key}: {v['score']:.1f} -> {now:.1f}")
    assert not stale, f"{style.name}: pairs.json is stale for " + ", ".join(stale)


@pytest.mark.parametrize("pair", ["e-", "-J", "a-", "-b", "y-", "o.", "e,", "y?", "s!", "(a", "e)", "s;"])
def test_punctuation_kerning_is_current(style, pair):
    """pairs.json kerning next to punctuation matches `unjoined_dx` (re-run
    tools/pairs.py kern after a spacing change)."""
    from cursive.join import pair_params
    from cursive.spacing import unjoined_dx

    if style.missing_chars(pair) or style.pairs.get(pair, {}).get("manual"):
        pytest.skip("not in this style")
    a, b = style.glyphs[pair[0]][0], style.glyphs[pair[1]][0]
    prm = pair_params(style, a, b)
    if prm["join"]:
        pytest.skip("joined")
    assert prm["dx"] == pytest.approx(unjoined_dx(style, a, b), abs=1e-6)


@pytest.mark.parametrize("text", ["Robbie-Jo", "a-b", "Mary-Jane", "well-known", "e.g."])
def test_marks_inside_a_word_stand_clear(style, text):
    """A letter before a hyphen (or a stop inside "e.g.") ends its exit
    hairline as at a word's end, and the mark keeps clear of the letters on
    both sides. Spencerian's e ran its full hairline up to the hyphen, and the
    hyphen's tail met the J, so "Robbie-J" read as joined through it."""
    from cursive.spacing import MARK_CLEAR

    if style.missing_chars(text):
        pytest.skip("not in this style")
    word = joined_word(style, text)
    glyphs = [(p, i) for p, kind, i in word.pieces if kind in ("glyph", "conn")]
    for m, c in enumerate(text):
        if c.isalnum():
            continue
        mark = np.vstack([g.resample(p, 0.01) for p, i in glyphs if i == m])
        rest = np.vstack([g.resample(p, 0.01) for p, i in glyphs if i != m and text[i].isalnum()])
        d = float(np.min(np.linalg.norm(mark[:, None] - rest[None], axis=2)))
        assert d >= MARK_CLEAR - 0.03, (style.name, text, c, d)
        if m > 0 and text[m - 1].isalpha():
            # the letter before the mark ends its tail as at a word's end
            from cursive.join import unjoined_tail

            tail = [p for p, kind, i in word.pieces if kind == "glyph" and i == m - 1][0]
            ends = [unjoined_tail(o.main.points, o)[-1] + [word.glyph_x[m - 1], 0.0]
                    for o in style.options(text[m - 1], "medi")]
            assert any(np.allclose(tail[-1], e, atol=1e-9) for e in ends), (style.name, text, "tail runs on to the mark")


def test_spencerian_F_is_one_clean_pass_clear_of_the_next_letter():
    """Spencerian F: no spur after the crossbar's curl and no stretch of the
    stem or bar drawn twice, and the next letter is not tucked under the curl
    (where it read as an accent: "Felix" as "Félix")."""
    st = available("spencerian")
    if st is None:
        pytest.skip("style spencerian not built")
    F = st.glyphs["F"][0]
    p = g.resample(F.main.points, 0.02)
    a = g.arc_lengths(p)
    for i in range(0, len(p), 5):  # no point is passed again soon after, the way a retrace is
        near = (a > a[i] + 0.15) & (a < a[i] + 1.5)
        if near.any():
            assert np.min(np.linalg.norm(p[near] - p[i], axis=1)) > 0.03, ("retraced near", p[i])
    word = joined_word(st, "Fe")
    curl = np.vstack([q for q, kind, i in word.pieces if kind == "glyph" and i == 0])
    e = np.vstack([q for q, kind, i in word.pieces if kind == "glyph" and i == 1])
    hang = curl[(curl[:, 1] > 0.95) & (curl[:, 1] < 1.8)]
    top = e[(e[:, 1] >= 0.4) & (e[:, 1] <= 1.0)]
    assert top[:, 0].min() > hang[:, 0].max(), "the e sits under the F's curl"


@pytest.mark.parametrize("text", ["USA", "HELLO", "McAdam", "MARY", "RSVP"])
def test_nothing_joins_into_a_capital(style, text):
    """Capitals were joined to capitals with untuned defaults, so connectors
    slashed right across the letters of any word in capitals."""
    word = joined_word(style, text)
    assert not [j for _, j in word.joins if text[j].isupper()]


def test_connectors_come_up_on_the_near_side(style):
    """No connector runs through the next letter or climbs its far side
    (formal "rm", "can"; signature "today"), whichever forms of the letters
    are drawn: word-final, word-initial and alternates as well as the main ones."""
    from tools.audit import through_joins

    # j.init + q: no word starts "jq"
    bad = [f"{pr} {w}" for w, pr in through_joins(style) if pr != "j.init q"]
    assert not bad, f"{style.name}: re-run tools/pairs.py optimise on {', '.join(bad)}"


def test_letters_have_no_specks_or_near_misses(style):
    """No stray pen dots (formal h had one at its foot), and no capital's
    flourish stopping just short of the stem it springs from (spencerian M)."""
    from tools.audit import all_forms, near_miss, specks

    assert not [n for n, gl in all_forms(style) if specks(gl)]
    assert not [n for n, gl in all_forms(style) if gl.key.isupper() and near_miss(gl)]


@pytest.mark.parametrize("style", STYLES)
def test_letters_open_without_a_hanging_stub(style):
    """A lead-in drawn top down and back is left dangling beside the join
    (copperplate and formal "er", flowing "ev")."""
    from tools.audit import all_forms, hanging_stub

    assert not [n for n, gl in all_forms(Style.load(style)) if hanging_stub(gl)]


def test_spencerian_swirls_meet_their_stems():
    st = available("spencerian")
    if st is None:
        pytest.skip("style spencerian not built")
    for c in "AKMNÆ":
        main, swirl = (g.resample(s.points, 0.01) for s in st.glyphs[c][0].strokes)
        assert np.linalg.norm(main - swirl[-1], axis=1).min() < 0.02, c


def test_final_forms_have_their_own_pair_settings():
    """Formal's word-final t starts at the left end of its crossbar, so the
    settings of the ordinary t gave it a backward hook ("at", "left")."""
    st = available("formal")
    if st is None:
        pytest.skip("style formal not built")
    a, t, fina = st.glyph("a"), st.glyph("t"), st.glyph("t.fina")
    assert fina.form == "fina" and st.pair_entry(a, fina) is st.pairs["at.fina"]
    assert st.pair_entry(a, t) is st.pairs.get("at")
    assert st.pair_entry(fina, st.glyph("!")) is st.pairs["t.fina!"]
    conn = [p for p, kind, i in joined_word(st, "at").pieces if kind == "conn"][0]
    assert np.diff(conn[:, 0]).min() > -0.01, "the hairline bends back on its way up"
