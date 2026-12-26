"""What a filled form shows on the page, not only which value it stores."""

import json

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
