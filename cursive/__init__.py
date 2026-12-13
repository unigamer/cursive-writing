"""Text to joined, single-line cursive script for pen plotters.

    import cursive
    w = cursive.write("Hello", style="copperplate", x_height=5)

See `cursive.api` for what `write` returns. The names below are the public,
stable interface; the modules behind them are internals.
"""

from __future__ import annotations

from pathlib import Path as _Path


def _version() -> str:
    # a source checkout (or editable install) reports its own pyproject.toml,
    # whatever else is installed; an installed wheel reports its metadata
    pyproject = _Path(__file__).resolve().parent.parent / "pyproject.toml"
    if pyproject.exists():
        import re

        text = pyproject.read_text()
        m = re.search(r'^version = "([^"]+)"', text, re.M)
        if m and re.search(r'^name = "cursive-writing"', text, re.M):
            return m.group(1)
    try:
        from importlib.metadata import version

        return version("cursive-writing")
    except Exception:
        return "0+unknown"


__version__ = _version()

from .api import Writing, load_style, on_path, styles, title_caps, write  # noqa: E402
from .glyph import Style  # noqa: E402

__all__ = ["Style", "Writing", "__version__", "load_style", "on_path", "styles", "title_caps", "write"]
