"""Check boxes and radio groups as forms of authorities have them, through the CLI."""

import json

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    StreamObject,
    TextStringObject,
)
from typer.testing import CliRunner

from pdf_tool.cli import app

runner = CliRunner()
RADIO = 1 << 15


def fill(path, values, *args, code=0):
    result = runner.invoke(
        app, ["fill", str(path), "-", "--json", *map(str, args)], input=json.dumps(values)
    )
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def fields_of(path):
    result = runner.invoke(app, ["field-info", str(path), "--json"])
    return {field["field_id"]: field for field in json.loads(result.stdout)}


def pressed(path):
    """Per field: its value, and for each widget on the page the state it shows."""
    found = {}
    for widget in (ref.get_object() for ref in PdfReader(path).pages[0]["/Annots"]):
        field = widget if "/T" in widget else widget["/Parent"].get_object()
        if "/AS" in widget:
            states = found.setdefault(field["/T"], [field.get("/V")])
            states.append(widget["/AS"])
    return found


@pytest.fixture
def buttons_pdf(tmp_path):
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    page[NameObject("/Annots")] = ArrayObject()
    fields = ArrayObject()
    form = DictionaryObject({NameObject("/Fields"): fields})
    writer.root_object[NameObject("/AcroForm")] = writer._add_object(form)
    top = 800

    def button(state):
        nonlocal top
        top -= 20
        look = StreamObject()
        look[NameObject("/Subtype")] = NameObject("/Form")
        look[NameObject("/BBox")] = ArrayObject([FloatObject(v) for v in (0, 0, 10, 10)])
        look = writer._add_object(look)
        states = DictionaryObject({NameObject("/" + state): look, NameObject("/Off"): look})
        widget = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Annot"),
                NameObject("/Subtype"): NameObject("/Widget"),
                NameObject("/Rect"): ArrayObject([FloatObject(v) for v in (50, top, 60, top + 10)]),
                NameObject("/AS"): NameObject("/Off"),
                NameObject("/AP"): DictionaryObject({NameObject("/N"): states}),
            }
        )
        return writer._add_object(widget)

    def group(name, states, flags=0, options=(), on_page=None):
        kids = [button(state) for state in states]
        field = DictionaryObject(
            {
                NameObject("/FT"): NameObject("/Btn"),
                NameObject("/T"): TextStringObject(name),
                NameObject("/Kids"): ArrayObject(kids),
            }
        )
        if flags:
            field[NameObject("/Ff")] = NumberObject(flags)
        if options:
            field[NameObject("/Opt")] = ArrayObject([TextStringObject(o) for o in options])
        reference = writer._add_object(field)
        fields.append(reference)
        for kid in kids:
            kid.get_object()[NameObject("/Parent")] = reference
        page["/Annots"].extend(kids[i] for i in on_page or range(len(kids)))

    # The page prints "yes" first, the field lists "no" first.
    group("insolvent", ["no", "yes"], RADIO, on_page=[1, 0])
    group("season", ["0", "1"], RADIO, options=["until April", "all year"])
    # Check boxes of one field with a state each: ticking one clears the others.
    group("part", ["1", "2", "3"])
    # One check box printed twice.
    group("terms", ["Ja", "Ja"])
    path = tmp_path / "buttons.pdf"
    writer.write(path)
    return path


def test_field_info_tells_what_can_be_chosen(buttons_pdf):
    fields = fields_of(buttons_pdf)

    def options(name):
        return [
            {k: v for k, v in option.items() if k != "rect"}
            for option in fields[name]["radio_options"]
        ]

    assert {name: field["type"] for name, field in fields.items()} == {
        "insolvent": "radio",
        "season": "radio",
        "part": "radio",
        "terms": "checkbox",
    }
    assert options("insolvent") == [{"value": "no"}, {"value": "yes"}]
    assert options("season") == [
        {"value": "0", "label": "until April"},
        {"value": "1", "label": "all year"},
    ]
    assert options("part") == [{"value": "1"}, {"value": "2"}, {"value": "3"}]
    result = runner.invoke(app, ["info", str(buttons_pdf), "--json"])
    listed = json.loads(result.stdout)["form_fields"]
    assert {f["field_id"]: f["type"] for f in listed} == {k: f["type"] for k, f in fields.items()}


@pytest.mark.parametrize("answer", ["no", 0])
def test_the_option_named_is_the_one_ticked(buttons_pdf, answer):
    fill(buttons_pdf, {"insolvent": answer})
    assert pressed(buttons_pdf)["insolvent"] == ["/no", "/Off", "/no"]


@pytest.mark.parametrize("answer", ["1", 1])
def test_a_number_ticks_the_option_that_is_called_so(buttons_pdf, answer):
    fill(buttons_pdf, {"part": answer})
    assert pressed(buttons_pdf)["part"] == ["/1", "/1", "/Off", "/Off"]


def test_every_kind_of_button_is_filled(buttons_pdf):
    fill(buttons_pdf, {"season": "all year", "part": "2", "terms": True})
    state = pressed(buttons_pdf)
    assert state["season"] == ["/1", "/Off", "/1"]
    assert state["part"] == ["/2", "/Off", "/2", "/Off"]
    assert state["terms"] == ["/Ja", "/Ja", "/Ja"]
    assert state["insolvent"] == [None, "/Off", "/Off"]

    fill(buttons_pdf, {"insolvent": "no"})
    assert pressed(buttons_pdf) == state | {"insolvent": ["/no", "/Off", "/no"]}

    fill(buttons_pdf, {"season": "0", "part": "3", "terms": False})
    state = pressed(buttons_pdf)
    assert state["season"] == ["/0", "/0", "/Off"]
    assert state["part"] == ["/3", "/Off", "/Off", "/3"]
    assert state["terms"] == ["/Off", "/Off", "/Off"]


def test_the_value_read_is_the_fields_own(buttons_pdf):
    writer = PdfWriter(clone_from=buttons_pdf)
    for reference in writer.pages[0]["/Annots"]:
        reference.get_object()[NameObject("/V")] = NameObject("/stale")
    writer.write(buttons_pdf)
    fill(buttons_pdf, {"insolvent": "no"})
    result = runner.invoke(
        app, ["read", str(buttons_pdf), "--fields", "insolvent,terms", "--values-only"]
    )
    assert json.loads(result.stdout) == {"insolvent": "no", "terms": None}


def test_batch_ticks_the_same_option(buttons_pdf):
    operations = json.dumps({"fill": {"insolvent": "no", "terms": True}})
    result = runner.invoke(app, ["batch", str(buttons_pdf), "-"], input=operations)
    assert result.exit_code == 0, result.output
    state = pressed(buttons_pdf)
    assert (state["insolvent"][0], state["terms"][0]) == ("/no", "/Ja")


def test_an_answer_the_form_does_not_know_is_refused(buttons_pdf):
    before = buttons_pdf.read_bytes()
    values = {"insolvent": "maybe", "part": 0, "season": 2, "terms": "yes"}
    report = fill(buttons_pdf, values, "--validate-only", code=1)
    allowed = {entry["field"]: entry["allowed"] for entry in report["invalid_value"]}
    assert allowed == {
        "insolvent": ["no", "yes", 0, 1],
        "part": ["1", "2", "3"],
        "season": ["0", "1"],
        "terms": [True, False, "Ja", "Off"],
    }
    report = fill(buttons_pdf, values, code=1)
    assert sorted(entry["field"] for entry in report["invalid_value"]) == sorted(values)
    assert buttons_pdf.read_bytes() == before


def test_a_choice_whose_label_is_the_value_of_another(tmp_path, acroform_pdf):
    writer = PdfWriter(clone_from=acroform_pdf)
    field = next(
        ref.get_object()
        for ref in writer.pages[0]["/Annots"]
        if ref.get_object().get("/T") == "Company"
    )
    field[NameObject("/FT")] = NameObject("/Ch")
    field[NameObject("/Ff")] = NumberObject(1 << 17)
    field[NameObject("/Opt")] = ArrayObject(
        ArrayObject([TextStringObject(value), TextStringObject(label)])
        for value, label in (("0", " "), ("3", "2"), ("2", "3"))
    )
    path = tmp_path / "choice.pdf"
    writer.write(path)

    fill(path, {"Company": "3"})
    [value] = [
        ref.get_object().get("/V")
        for ref in PdfReader(path).pages[0]["/Annots"]
        if ref.get_object().get("/T") == "Company"
    ]
    assert value == "2"
    # Read as it was filled and as field-info lists it, not as the form exports it.
    result = runner.invoke(app, ["read", str(path), "--fields", "Company", "--values-only"])
    assert json.loads(result.stdout) == {"Company": "3"}


def test_a_field_the_author_locked_is_named(acroform_pdf):
    writer = PdfWriter(clone_from=acroform_pdf)
    for reference in writer.pages[0]["/Annots"]:
        if (field := reference.get_object()).get("/T") == "Company":
            field[NameObject("/Ff")] = NumberObject(1)
    writer.write(acroform_pdf)

    locked = {name: field.get("read_only") for name, field in fields_of(acroform_pdf).items()}
    assert locked == {"Company": True, "Terms": None}
    report = fill(acroform_pdf, {"Company": "New Ltd", "Terms": True})
    assert '"Company" is read-only' in report["warnings"]
    assert not any("Terms" in warning for warning in report["warnings"])
