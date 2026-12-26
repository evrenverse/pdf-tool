"""What a filled form shows on the page, not only which value it stores."""

import json
import re

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    StreamObject,
    TextStringObject,
)
from reportlab.pdfbase.pdfmetrics import stringWidth
from typer.testing import CliRunner

from pdf_tool.cli import app

runner = CliRunner()
HIDDEN, PRINT, NO_VIEW = 2, 4, 32


def field_of(pdf, name="Company"):
    fields = (reference.get_object() for reference in pdf.pages[0]["/Annots"])
    return next(field for field in fields if field.get("/T") == name)


def shown(path, name="Company"):
    """The text a viewer finds in the drawing of a field."""
    look = field_of(PdfReader(path), name).get("/AP", {}).get("/N")
    if look is None:
        return None
    writer = PdfWriter()
    page = writer.add_blank_page(600, 100)
    drawn = DictionaryObject({NameObject("/Look"): look.clone(writer).indirect_reference})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): drawn})
    content = StreamObject()
    content.set_data(b"/Look Do")
    page[NameObject("/Contents")] = writer._add_object(content)
    return page.extract_text()


@pytest.fixture
def form(acroform_pdf):
    """Change the text field or the whole form, as authors do; gives the path back."""

    def change(field=None, whole=None):
        writer = PdfWriter(clone_from=acroform_pdf)
        for target, entries in (
            (field_of(writer), field or {}),
            (writer.root_object["/AcroForm"].get_object(), whole or {}),
        ):
            if "/Rect" in entries:
                target.pop("/AP", None)  # its drawing has the old size
            for key, value in entries.items():
                if value is None:
                    target.pop(key, None)
                else:
                    target[NameObject(key)] = value
        writer.write(acroform_pdf)
        return acroform_pdf

    return change


def fill(path, value, command="fill"):
    values = {"Company": value}
    sent = json.dumps(values if command == "fill" else {"fill": values})
    result = runner.invoke(app, [command, str(path), "-"], input=sent)
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize("command", ["fill", "batch"])
@pytest.mark.parametrize(
    "look",
    [
        pytest.param({"/Q": NumberObject(2)}, id="on the right, as prices are"),
        pytest.param({"/Q": NumberObject(1)}, id="centred"),
        pytest.param({"/Ff": NumberObject(1 << 24), "/MaxLen": NumberObject(8)}, id="in cells"),
        pytest.param({"/Ff": NumberObject(1 << 12), "/Q": NumberObject(1)}, id="over lines"),
    ],
)
def test_a_value_is_drawn_wherever_it_stands(form, look, command):
    path = form(look)
    fill(path, "1234,50", command)
    assert "".join(shown(path).split()) == "1234,50"


def placed(path):
    """Every piece of text in the drawing of the field, with the place where it starts."""
    look = field_of(PdfReader(path))["/AP"]["/N"].get_data().decode("latin-1")
    pieces, x, y = [], 0.0, 0.0
    for right, up, text in re.findall(r"(\S+) (\S+) Td\s*\((.*?)\) Tj", look):
        x, y = x + float(right), y + float(up)
        pieces.append((x, y, text))
    return pieces


def test_a_long_text_stays_inside_its_box(form):
    """The author chose a size, and a font the form does not carry."""
    box = ArrayObject(NumberObject(v) for v in (200, 600, 300, 660))
    path = form(
        {
            "/Ff": NumberObject(1 << 12),
            "/DA": TextStringObject("/Arial 9 Tf 0 g"),
            "/Rect": box,
        }
    )
    fill(path, "Example Building Services Ltd, 12 Sample Street\nSpringfield")
    lines = placed(path)
    assert [text.strip() for *_, text in lines][-1] == "Springfield"
    assert len(lines) > 2
    assert all(x >= 0 and x + stringWidth(text, "Helvetica", 9) <= 100 for x, _, text in lines)


@pytest.mark.parametrize("size", [0, 9])
def test_each_digit_stands_in_its_cell(form, size):
    look = {
        "/Ff": NumberObject(1 << 24),
        "/MaxLen": NumberObject(5),
        "/DA": TextStringObject(f"/Helv {size} Tf 0 g"),
    }
    path = form(look)  # 200 wide: five cells of 40
    fill(path, "90402")
    assert [(int(x // 40), text) for x, _, text in placed(path)] == list(enumerate("90402"))


def test_the_comma_of_a_price_stays_in_a_low_field(form):
    low = ArrayObject(NumberObject(v) for v in (200, 600, 300, 609))
    path = form({"/Q": NumberObject(2), "/DA": TextStringObject("/Helv 9 Tf 0 g"), "/Rect": low})
    fill(path, "12,50")
    [(_, y, _)] = placed(path)
    assert y - 0.15 * 9 > 0  # what hangs below the line
    assert y + 0.72 * 9 < 9
    look = field_of(PdfReader(path))["/AP"]["/N"].get_data()
    assert re.search(rb"0 0 \S+ 9.000 re W", look), "clipped inside the border"


@pytest.mark.parametrize("flags", [0, 1 << 12], ids=["one line", "several lines"])
def test_a_text_too_long_for_its_field_is_named(form, flags):
    path = form(
        {"/Ff": NumberObject(flags), "/DA": TextStringObject("/Helv 10 Tf 0 g"), "/MaxLen": None}
    )
    for text, warned in (("Example Ltd", []), ("Example Building Services " * 5, ["Company"])):
        sent = json.dumps({"Company": text})
        report = runner.invoke(app, ["fill", str(path), "-", "--json"], input=sent).stdout
        found = [w.split('"')[1] for w in json.loads(report)["warnings"] if "cut off" in w]
        assert found == warned


@pytest.mark.parametrize("size", [0, 9])
def test_cells_without_a_number_are_none(form, size):
    da = TextStringObject(f"/Arial {size} Tf 0 g")
    path = form({"/Ff": NumberObject(1 << 24), "/MaxLen": None, "/DA": da})
    fill(path, "90402 Sample")
    assert [text for *_, text in placed(path)] == ["90402 Sample"]


@pytest.mark.parametrize("look", [{}, {"/Q": NumberObject(2)}], ids=["left", "right"])
def test_letters_the_font_of_the_form_lacks_are_drawn(form, look):
    path = form(look)
    fill(path, "Łukasz Doğan, Müller")
    assert shown(path).strip() == "Łukasz Doğan, Müller"


def test_a_form_that_names_no_font(form):
    path = form({"/DA": None}, {"/DA": None})
    fill(path, "Doğan")
    assert shown(path).strip() == "Doğan"


def test_a_list_shows_the_label_of_the_choice(form):
    options = ArrayObject(
        ArrayObject([TextStringObject(value), TextStringObject(label)])
        for value, label in (("1", "Limited"), ("2", "Partnership"))
    )
    path = form(
        {
            "/FT": NameObject("/Ch"),
            "/Ff": NumberObject(1 << 17),
            "/Opt": options,
            "/Q": NumberObject(1),
        }
    )
    fill(path, "Partnership")
    assert shown(path).strip() == "Partnership"


def test_a_field_a_script_would_show_is_shown_once_it_has_a_value(form):
    """Forms keep a field hidden until a check box or a sum calls for it; no script runs here."""

    def field():
        info = runner.invoke(app, ["field-info", str(path), "--json"]).stdout
        return next(f for f in json.loads(info) if f["field_id"] == "Company")

    path = form({"/F": NumberObject(HIDDEN | PRINT | NO_VIEW)})
    assert field()["hidden"] is True
    fill(path, "")
    assert field_of(PdfReader(path))["/F"] == HIDDEN | PRINT | NO_VIEW
    fill(path, "1234,50")
    assert field_of(PdfReader(path))["/F"] == PRINT
    assert "hidden" not in field()
