"""Embedded fonts for the text this tool draws itself."""

import os
from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path

_SYSTEM = Path("/usr/share/fonts/truetype")
# The faces of each family: upright, bold, italic, bold italic. Vera comes with reportlab.
_FAMILIES = {
    "LiberationSans": (
        "liberation/LiberationSans-Regular.ttf",
        "liberation/LiberationSans-Bold.ttf",
        "liberation/LiberationSans-Italic.ttf",
        "liberation/LiberationSans-BoldItalic.ttf",
    ),
    "DejaVuSans": (
        "dejavu/DejaVuSans.ttf",
        "dejavu/DejaVuSans-Bold.ttf",
        "dejavu/DejaVuSans-Oblique.ttf",
        "dejavu/DejaVuSans-BoldOblique.ttf",
    ),
    "Vera": ("Vera.ttf", "VeraBd.ttf", "VeraIt.ttf", "VeraBI.ttf"),
}
_FACES = ("", "-Bold", "-Italic", "-BoldItalic")


def embedded_font(text: str) -> tuple[str, set[str]]:
    """The first family with every letter of ``text``, else the one that misses fewest.

    Returns its name and the letters it misses. The other faces are registered as
    ``<name>-Bold``, ``<name>-Italic`` and ``<name>-BoldItalic``. ``PDF_TOOL_FONT_DIR`` may
    point to a directory with files of the same names; it comes before the system's fonts.
    """
    letters = {c for c in text if not c.isspace()}
    best: tuple[str, set[str]] | None = None
    for family, known in _registered():
        missing = {c for c in letters if ord(c) not in known}
        if best is None or len(missing) < len(best[1]):
            best = family, missing
        if not missing:
            break
    assert best is not None  # reportlab brings Vera
    return best


def font_file(name: str) -> str:
    """The file of a font :func:`embedded_font` named."""
    from reportlab.pdfbase import pdfmetrics

    return str(pdfmetrics.getFont(name).face.filename)


def _registered() -> Iterator[tuple[str, dict[int, int]]]:
    """Every family that is there, registered, with the characters it knows."""
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFError, TTFont

    for family, names in _FAMILIES.items():
        if family in pdfmetrics.getRegisteredFontNames():
            yield family, pdfmetrics.getFont(family).face.charToGlyph
            continue
        paths = [_find(name) for name in names]
        if not paths[0] or not paths[1]:
            continue
        # An install without the slanted faces shows the upright ones.
        paths = [path or paths[i % 2] for i, path in enumerate(paths)]
        try:
            for i, (face, path) in enumerate(zip(_FACES, paths, strict=True)):
                pdfmetrics.registerFont(TTFont(family + face, path))
                addMapping(family, i % 2, i // 2, family + face)
        except (TTFError, OSError):
            continue
        yield family, pdfmetrics.getFont(family).face.charToGlyph


def _find(name: str) -> str | None:
    own = os.environ.get("PDF_TOOL_FONT_DIR")
    bundled = Path(str(files("reportlab").joinpath("fonts")))
    places = [Path(own) / Path(name).name] if own else []
    return next((str(p) for p in (*places, _SYSTEM / name, bundled / name) if p.is_file()), None)
