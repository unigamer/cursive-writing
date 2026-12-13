"""The public interface (cursive.write and friends) and what a pip install ships."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import numpy as np
import pytest

import cursive
from cursive import geometry as g
from cursive.glyph import STYLES_DIR
from cursive.layout import layout
from cursive.render import lines_to_mm

ROOT = Path(__file__).resolve().parents[1]


def test_styles_are_the_shipped_directories():
    assert cursive.styles() == sorted(p.name for p in STYLES_DIR.iterdir() if (p / "glyphs").is_dir())
    assert "copperplate" in cursive.styles()


def test_version_is_the_projects():
    m = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M)
    assert cursive.__version__ == m.group(1)


def test_package_data_covers_every_style_file():
    """A pip install ships only what pyproject's package-data names: every file
    Style.load reads must match it, or installed copies lose glyphs."""
    tomllib = pytest.importorskip("tomllib")
    conf = tomllib.loads((ROOT / "pyproject.toml").read_text())
    patterns = conf["tool"]["setuptools"]["package-data"]["cursive"]
    pkg = ROOT / "cursive"
    for f in STYLES_DIR.rglob("*"):
        if f.is_file() and f.name != "extract_hints.json" and ".backup" not in f.parts:
            rel = f.relative_to(pkg).as_posix()
            assert any(fnmatch.fnmatch(rel, p) for p in patterns), f"{rel} would not be installed"


@pytest.mark.parametrize("name", cursive.styles())
def test_write_is_layout_in_millimetres(name):
    """write() draws exactly what the engine lays out, scaled to mm, y down, ink from x = 0."""
    w = cursive.write("Hello world", name, x_height=4.0, seed=3)
    lines = lines_to_mm(layout("Hello world", cursive.load_style(name), seed=3), 4.0, (0.0, 0.0))
    left = min(float(p[:, 0].min()) for line in lines for p in line)
    assert len(w.paths) == sum(len(line) for line in lines)
    for a, b in zip(w.paths, (p for line in lines for p in line)):
        np.testing.assert_allclose(a, b - [left, 0.0])
    x0, y0, x1, y1 = w.bbox
    assert x0 == pytest.approx(0.0, abs=1e-9)
    assert w.width == pytest.approx(x1)
    assert w.ascent == pytest.approx(-y0) and w.ascent > w.x_height  # H and l reach above the x-height
    assert w.baselines == [0.0]
    assert 0 < w.descender and 0 < w.ascender and 0 < w.cap_height
    assert w.missing == ""


def test_metrics_follow_the_lines():
    w = cursive.write("one two three four five six", "copperplate", x_height=3.0, width=30.0)
    assert len(w.lines) > 1
    lh = cursive.load_style("copperplate").line_height * 3.0
    assert w.baselines == pytest.approx([i * lh for i in range(len(w.lines))])
    assert w.descent == pytest.approx(w.bbox[3] - w.baselines[-1])
    assert all(float(p[:, 0].min()) >= -1e-9 and float(p[:, 0].max()) <= 30.0 + 0.5 for p in w.paths)


def test_same_input_same_strokes():
    a = cursive.write("Avon", "spencerian", 5, seed=7)
    b = cursive.write("Avon", "spencerian", 5, seed=7)
    assert all(np.array_equal(p, q) for p, q in zip(a.paths, b.paths))
    c = cursive.write("Avon", "spencerian", 5, seed=8)
    assert not all(np.array_equal(p, q) for p, q in zip(a.paths, c.paths))


def test_missing_and_supports():
    st = cursive.load_style("copperplate")
    assert st.supports("Hello, world!") and not st.supports("snow☃")
    assert "a" in st.chars and " " not in st.chars
    assert cursive.write("snow☃", st).missing == "☃"


def test_min_x_height_grows_with_the_pen():
    st = cursive.load_style("copperplate")
    assert 0 < st.min_x_height(0.2) < st.min_x_height(0.5)


def test_caps():
    assert cursive.title_caps("RIVER AVON at STRATFORD-UPON-AVON, DON'T I O'NEILL") == \
        "River Avon at Stratford-Upon-Avon, Don't I O'neill"
    assert cursive.write("RIVER AVON", caps="title").text == "River Avon"
    assert cursive.write("RIVER AVON").text == "RIVER AVON"
    with pytest.raises(ValueError):
        cursive.write("x", caps="small")


@pytest.mark.parametrize("kw", [{"x_height": 0}, {"x_height": float("nan")}, {"width": -1}, {"align": "middle"},
                                {"variation": -1}, {"style": "no-such-style"}])
def test_bad_arguments(kw):
    with pytest.raises(ValueError):
        cursive.write("x", **kw)


def test_empty_text():
    w = cursive.write("", "copperplate")
    assert w.paths == [] and w.width == 0 and w.ascent == 0 and w.descent == 0
    assert "<svg" in w.svg()


def test_svg_holds_the_ink():
    w = cursive.write("Hello", "formal", 5)
    svg = w.svg(pen=0.3, margin=2)
    assert f'width="{round(w.width + 4, 3)}mm"' in svg and 'stroke-width="0.3"' in svg
    assert svg.count("<path ") == len(w.paths)


def test_on_a_straight_path_nothing_bends():
    w = cursive.write("Hello", "copperplate", 5)
    step = max(0.05, 0.06 * w.x_height)
    bent = w.on_path([[10.0, 20.0], [200.0, 20.0]], start=0.0)
    for p, q in zip(w.paths, bent):
        r = g.resample(p, step) if len(p) > 1 else p
        np.testing.assert_allclose(q, r + [10.0, 20.0], atol=1e-9)


def test_on_path_raises_and_aligns():
    w = cursive.write("Hello", "copperplate", 5)
    line = [[0.0, 0.0], [100.0, 0.0]]
    up = np.vstack(w.on_path(line, offset=2.0))
    assert up[:, 1].max() == pytest.approx(w.bbox[3] - 2.0, abs=0.02)  # y down: raising is -y (resampled)
    mid = np.vstack(w.on_path(line, align="center"))
    assert (mid[:, 0].min() + mid[:, 0].max()) / 2 == pytest.approx(50.0, abs=0.02)
    end = np.vstack(w.on_path(line, align="end"))
    assert end[:, 0].max() == pytest.approx(100.0, abs=0.02)


def test_on_path_follows_a_circle_and_turns_upright():
    w = cursive.write("Avon", "spencerian", 4)
    th = np.linspace(np.pi, 0, 400)
    r = 60.0
    arc = np.column_stack([r * np.cos(th), -r * np.sin(th)])  # over the top, left to right (y down)
    bent = w.on_path(arc, align="center")
    radius = np.hypot(*np.vstack(bent).T)
    # ink above the baseline lies outside the circle, below it inside
    assert radius.max() == pytest.approx(r + w.ascent, rel=0.02)
    assert radius.min() == pytest.approx(r - w.descent, rel=0.05)
    # the same arc given right to left: upright turns it round, so the writing is the same
    again = w.on_path(arc[::-1], align="center", upright=True)
    for p, q in zip(bent, again):
        np.testing.assert_allclose(p, q, atol=1e-6)
    with pytest.raises(ValueError):
        w.on_path([[1.0, 1.0], [1.0, 1.0]])
