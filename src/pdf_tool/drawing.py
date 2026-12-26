"""How the value of a form field looks on the page, for the values PyPDFForm leaves undrawn."""

import re
from collections.abc import Iterable, Iterator
from typing import Any, cast

from pypdf import PageObject, PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, NumberObject, TextStringObject

# Not public, but the public call also fills every field whose last name part is the same.
from pypdf.generic._appearance_stream import TextStreamAppearance

from pdf_tool.commands.common import resolve_inherited
from pdf_tool.commands.field_info import (
    HIDDEN_BITS,
    _classify_field,
    _get_field_flags,
    _get_fully_qualified_name,
    choice_label,
)

_MULTILINE = 1 << 12
_COMB = 1 << 24
_LEADING = 1.15
_NO_VALUE = {"", "None", "False", "Off", "/Off"}


def _widgets(pdf: PdfReader | PdfWriter) -> Iterator[tuple[PageObject, Any]]:
    for page in pdf.pages:
        for reference in page.get("/Annots") or []:
            widget = reference.get_object()
            if widget.get("/Subtype") == "/Widget":
                yield page, widget


def _undrawn(pdf: PdfReader | PdfWriter) -> Iterator[tuple[PageObject, Any]]:
    """Every widget of a text or choice field that has a value but shows none."""
    for page, widget in _widgets(pdf):
        if (
            _classify_field(widget) in ("text", "choice")
            and resolve_inherited(widget, "/V") not in (None, "")
            and "/N" not in (widget.get("/AP") or {})
        ):
            yield page, widget


def undrawn_fields(pdf: PdfReader) -> set[str]:
    return {_get_fully_qualified_name(widget) for _, widget in _undrawn(pdf)}


def show_fields(writer: PdfWriter, values: dict) -> None:
    """Take a field that got a value out of hiding.

    A script of the form does that once a box is ticked or a sum is not zero; none runs here.
    """
    for _, widget in _widgets(writer):
        flags = int(widget.get("/F", 0))
        value = values.get(_get_fully_qualified_name(widget))
        if flags & HIDDEN_BITS and str(value) not in _NO_VALUE:
            widget[NameObject("/F")] = NumberObject(flags & ~HIDDEN_BITS)


def draw_values(writer: PdfWriter) -> None:
    """Draw the values PyPDFForm leaves to the viewer: aligned ones, and digits in cells.

    It also takes back the form's request to do so, and Adobe Reader shows an empty field then.
    """
    form = cast(DictionaryObject, writer.root_object["/AcroForm"].get_object())
    for page, widget in _undrawn(writer):
        look = _look(writer, page, form, widget)
        widget[NameObject("/AP")] = DictionaryObject({NameObject("/N"): writer._add_object(look)})


def _look(
    writer: PdfWriter, page: PageObject, form: DictionaryObject, widget: Any
) -> TextStreamAppearance:
    """The drawing pypdf makes of a value, with what it does not do itself."""
    # A copy: what is drawn is not always what the field stores.
    field = DictionaryObject(widget if widget.get("/T") else widget["/Parent"].get_object())
    width, height = _size_of(widget)
    flags = _get_field_flags(widget)
    if "/MaxLen" not in widget:
        flags &= ~_COMB  # without a number of cells there are none
    value = str(resolve_inherited(widget, "/V"))
    size = _font_size(str(resolve_inherited(widget, "/DA") or form.get("/DA") or ""))
    if _classify_field(widget) == "choice":
        # pypdf draws the exported value, and stops at a list that has labels.
        field[NameObject("/FT")] = NameObject("/Tx")
        value, flags = choice_label(widget, value), 0
    elif flags & _MULTILINE and size:
        # It wraps only where it chooses the size.
        while len(lines := _wrapped(value, size, width)) * size * _LEADING > height and size > 4:
            size -= 0.5
        value = "\n".join(lines)
    if not (size or flags & _MULTILINE):
        # It fills the whole field, twice the size of the fields PyPDFForm draws beside it, and
        # puts all digits of a number into the first of its cells.
        size = min(11.0, 0.73 * height)
        if not flags & _COMB:
            size = max(min(size, (width - 4) / _text_width(value, 1)), 4.0)
    field[NameObject("/Ff")] = NumberObject(flags)
    field[NameObject("/V")] = TextStringObject(value)
    look = TextStreamAppearance.from_text_annotation(
        writer, page, False, form, field, widget, user_font_size=size or -1
    )
    if not flags & _MULTILINE:
        look.set_data(_centred(look.get_data(), width, height))
    return look


def _centred(drawing: bytes, width: float, height: float) -> bytes:
    """One line in the middle of its field, and no comma cut off.

    pypdf sets it too low, and clips it inside the border: in a low field "12,50" read "12.50".
    """
    size = _font_size(drawing.decode("latin-1"))
    base = max(height / 2 - 0.36 * size, 0.16 * size)
    drawing = re.sub(rb"\S+ Td", f"{base:.3f} Td".encode(), drawing, count=1)
    whole = f"0 0 {width:.3f} {height:.3f} re W".encode()
    return re.sub(rb"\S+ \S+ \S+ \S+ re\s+W", whole, drawing)


def cut_off(pdf: PdfReader | PdfWriter, names: Iterable[str]) -> list[str]:
    """The filled text fields whose value is longer than the field, so its end is not visible."""
    names, found = set(names), []
    for _, widget in _widgets(pdf):
        name = _get_fully_qualified_name(widget)
        look = (widget.get("/AP") or {}).get("/N")
        if name not in names or look is None or _classify_field(widget) != "text":
            continue
        width, height = _size_of(widget)
        text, size = str(resolve_inherited(widget, "/V") or ""), _font_size(_text_of(look))
        if _get_field_flags(widget) & _MULTILINE:
            # The last line may reach into the margin below it.
            full = (len(_wrapped(text, size, width)) - 0.3) * size * _LEADING > height
        else:
            full = _text_width(text, size) > width
        if full and name not in found:
            found.append(name)
    return found


def _text_of(look: Any) -> str:
    return str(look.get_object().get_data().decode("latin-1"))


def _font_size(source: str) -> float:
    """The size a default appearance or a drawing sets its text in; 0 means as it fits."""
    match = re.search(r"([\d.]+)\s+Tf", source)
    return float(match[1]) if match else 0.0


def _size_of(widget: Any) -> tuple[float, float]:
    x0, y0, x1, y1 = (float(value) for value in widget["/Rect"])
    return abs(x1 - x0), abs(y1 - y0)


def _text_width(text: str, size: float) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    # shortcut: measured as Helvetica, whose widths Arial shares; forms use little else.
    return float(stringWidth(text, "Helvetica", size))


def _wrapped(text: str, size: float, width: float) -> list[str]:
    from reportlab.lib.utils import simpleSplit

    # In bold, the wider face: a line never leaves the box, whichever of the two the form uses.
    return list(simpleSplit(text, "Helvetica-Bold", size, width - 4))
