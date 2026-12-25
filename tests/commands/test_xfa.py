"""Dynamic XFA forms: a synthetic form as Adobe's form server writes them, through the CLI."""

import base64
import hashlib
import json
from io import BytesIO

import pytest
from lxml import etree
from pypdf import PdfReader, PdfWriter
from pypdf.constants import UserAccessPermissions
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    NameObject,
    StreamObject,
    TextStringObject,
)
from reportlab.pdfgen import canvas
from typer.testing import CliRunner

from pdf_tool.cli import app
from pdf_tool.xfa import _canonical

runner = CliRunner()

TEMPLATE = """<template xmlns="http://www.xfa.org/schema/xfa-template/2.8/">
<subform name="form" layout="tb">
  <draw><value><exData contentType="text/html"><body xmlns="http://www.w3.org/1999/xhtml">
    <p>Declaration <b>of</b></p><p>the bidder</p></body></exData></value></draw>
  <subform>
    <field name="company" x="50mm" y="10.5mm"><ui><textEdit/></ui>
      <value><text maxChars="20"/></value>
      <caption><value><text>Company</text></value></caption></field>
    <draw x="50mm" y="2mm"><value><text>Part A</text></value></draw>
    <draw x="10mm" y="10mm"><value><text>1.</text></value></draw>
  </subform>
  <subform name="data" layout="tb">
    <field name="staff"><ui><numericEdit/></ui>
      <assist><toolTip>Number of employees</toolTip></assist></field>
    <field name="signed"><ui><dateTimeEdit/></ui>
      <bind match="once"><picture>date{DD.MM.YYYY}</picture></bind></field>
    <field name="agreed"><ui><checkButton/></ui>
      <items><text>yes</text><text>no</text></items>
      <caption><value><text>We agree</text></value></caption></field>
    <exclGroup name="size">
      <field><ui><checkButton/></ui><items><text>1</text></items>
        <caption><value><text>small</text></value></caption></field>
      <field><ui><checkButton/></ui><items><text>2</text></items>
        <caption><value><text>large</text></value></caption></field>
    </exclGroup>
    <field name="country"><ui><choiceList/></ui>
      <items><text>Germany</text><text>Austria</text></items>
      <items save="1"><text>DE</text><text>AT</text></items></field>
    <field name="number" access="readOnly"><ui><textEdit/></ui></field>
    <field name="total"><ui><numericEdit/></ui>
      <calculate><script>1 + 1</script></calculate></field>
    <field name="secret" presence="hidden"><ui><textEdit/></ui></field>
    <field name="logo"><ui><imageEdit/></ui></field>
    <field name="company" access="readOnly"><bind match="global"/>
      <ui><textEdit/></ui></field>
    <subform name="group"><bind match="none"/>
      <field name="note"><ui><textEdit/></ui></field></subform>
    <subform name="item" layout="tb"><occur min="1" max="-1"/>
      <field name="text"><ui><textEdit/></ui></field></subform>
  </subform>
</subform></template>"""
DATASETS = """<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/"><xfa:data><form>
<company>Old Ltd</company><data><staff/><signed>2026-01-31</signed><agreed>no</agreed>
<number>A-17</number><logo>/9j/4AAQSkZJRgABAQEBLAEsAAD</logo>
<item><text>first</text></item></data><untouched>stays</untouched>
</form></xfa:data></xfa:datasets>"""
# A form Adobe Reader saved with its state: rows the data do not tell apart, and what is locked.
SAVED_TEMPLATE = """<template xmlns="http://www.xfa.org/schema/xfa-template/2.8/">
<?designer  two  blanks?><subform name='form' restoreState="auto"><variables/>
  <subform name="part">
    <subform name="extra"><occur min="0" max="-1"/><bind match="none"/>
      <field name="more"><ui><textEdit/></ui></field></subform></subform>
  <field name="buyer"><ui><textEdit/></ui></field>
  <draw><value><text>For the office only</text></value></draw>
  <subform name="annex"><occur min="1" max="-1"/><bind match="none"/>
    <field name="no"><ui><textEdit/></ui></field>
    <subform name="what"><field name="text"><ui><textEdit/></ui></field></subform></subform>
  <subformSet name="owners"><occur min="1" max="-1"/>
    <subform name="owner"><field name="name"><ui><textEdit multiLine="1"/></ui></field></subform>
  </subformSet>
  <subform name="fixed"><occur min="1" max="-1"/>
    <field name="line"><ui><textEdit/></ui></field></subform>
  <subform name="note"><draw><value><text>&quot;Note&quot;</text></value></draw></subform>
  <subform name="note"><field name="text"><ui><textEdit/></ui></field></subform>
</subform></template>"""
SAVED_DATASETS = """<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/"><xfa:data><form>
<buyer>The office</buyer><no>1</no><what><text>plan</text></what><no>2</no><what><text/></what>
<owner><name>Ann</name></owner><owner><name>Ben&#xD;Berlin</name></owner>
<fixed><line>price</line></fixed></form></xfa:data></xfa:datasets>"""
SAVED_STATE = """<form checksum="{}" xmlns="http://www.xfa.org/schema/xfa-form/2.8/">
<subform name="form"><variables/><field name="buyer" access="protected"/><draw presence="hidden"/>
<instanceManager name="_annex"/><subform name="annex"><field name="no" access="protected"/></subform
><subform name="annex"/><subform name="heading"/>
<instanceManager name="_owners"/><subformSet name="owners"/><subformSet name="owners"/>
<instanceManager name="_fixed"/><subform name="fixed"><field name="line" access="protected"/>
</subform><pageSet/></subform></form>"""
# Every reserved bit is 1, as the PDF reference asks.
PRINT_ONLY = UserAccessPermissions(0xFFFFF0C0) | UserAccessPermissions.PRINT
MAY_FILL = PRINT_ONLY | UserAccessPermissions.FILL_FORM_FIELDS


@pytest.fixture
def make_form(tmp_path):
    def make(
        permissions: UserAccessPermissions | None = MAY_FILL,
        fields: bool = False,
        packets_of=(("template", TEMPLATE), ("datasets", DATASETS)),
    ):
        page = BytesIO()
        c = canvas.Canvas(page)
        c.drawString(72, 700, "Please wait...")
        if fields:
            c.acroForm.textfield(name="Company", x=72, y=600, width=200, height=20)
        c.save()
        writer = PdfWriter(clone_from=page)
        packets = ArrayObject()
        for name, content in packets_of:
            stream = StreamObject()
            stream.set_data(content.encode())
            packets += [TextStringObject(name), writer._add_object(stream.flate_encode())]
        form = writer.root_object.setdefault(NameObject("/AcroForm"), DictionaryObject())
        form = form.get_object()
        form[NameObject("/XFA")] = packets
        if not fields:
            form[NameObject("/Fields")] = ArrayObject()
        if permissions is not None:
            writer.encrypt("", "owner", permissions_flag=permissions, algorithm="AES-128")
        path = tmp_path / "declaration.pdf"
        writer.write(path)
        return path

    return make


@pytest.fixture
def xfa_pdf(make_form):
    return make_form()


@pytest.fixture
def make_saved_form(make_form):
    def make(checksum: str | None = None):
        text = _canonical(SAVED_TEMPLATE.encode()) + _canonical(SAVED_DATASETS.encode())
        checksum = checksum or base64.b64encode(hashlib.sha1(text).digest()).decode()
        state = SAVED_STATE.format(checksum)
        return make_form(
            packets_of=(("template", SAVED_TEMPLATE), ("datasets", SAVED_DATASETS), ("form", state))
        )

    return make


def run_json(*args, code=0, **kwargs):
    result = runner.invoke(app, [*map(str, args), "--json"], **kwargs)
    assert result.exit_code == code, result.output
    return json.loads(result.stdout)


def fill(path, values, *args, code=0):
    return run_json("fill", path, "-", *args, code=code, input=json.dumps(values))


def values_of(path):
    return {f["field_id"]: f["value"] for f in run_json("field-info", path)}


def test_field_info_tells_what_each_field_takes(xfa_pdf):
    fields = {f.pop("field_id"): f for f in run_json("field-info", xfa_pdf)}

    assert all(f.pop("page") is None and f.pop("rect") == [] for f in fields.values())
    assert fields == {
        "company": {"type": "text", "label": "Company", "value": "Old Ltd", "max_chars": 20},
        "data/staff": {"type": "number", "label": "Number of employees", "value": None},
        "data/signed": {"type": "date", "label": "", "value": "2026-01-31"},
        "data/agreed": {
            "type": "checkbox",
            "label": "We agree",
            "value": "no",
            "checked_value": "yes",
            "unchecked_value": "no",
        },
        "data/size": {
            "type": "radio",
            "label": "",
            "value": None,
            "radio_options": [{"value": "1", "label": "small"}, {"value": "2", "label": "large"}],
        },
        "data/country": {
            "type": "choice",
            "label": "",
            "value": None,
            "choice_options": [
                {"value": "DE", "label": "Germany"},
                {"value": "AT", "label": "Austria"},
            ],
            "any_text": False,
        },
        "data/number": {"type": "text", "label": "", "value": "A-17", "read_only": True},
        "data/total": {"type": "number", "label": "", "value": None, "calculated": True},
        "data/secret": {"type": "text", "label": "", "value": None, "hidden": True},
        "data/logo": {"type": "image", "label": "", "value": "(image)"},
        "data/note": {"type": "text", "label": "", "value": None},
        "data/item[0]/text": {"type": "text", "label": "", "value": "first"},
    }


def test_read_prints_the_form_in_reading_order(xfa_pdf):
    result = runner.invoke(app, ["read", str(xfa_pdf)])

    assert result.exit_code == 0
    assert result.stdout.splitlines()[:5] == [
        "Declaration of",
        "the bidder",
        "Part A",
        "1.",
        '[FORM]  "company": "Old Ltd"  Company',
    ]
    assert '"data/secret"' not in result.stdout
    assert "4AAQ" not in result.stdout  # a logo is no text
    assert 'a value for "data/item[1]/..." adds the next row' in result.stdout
    [page] = run_json("read", xfa_pdf)
    assert page["page"] is None
    assert "\n".join(page["lines"]) == result.stdout.rstrip("\n")
    assert {"field_id": "company", "value": "Old Ltd", "type": "text", "page": None} in page[
        "form_fields"
    ]


def test_read_named_fields(xfa_pdf):
    values = run_json("read", xfa_pdf, "--fields", "company,data/secret", "--values-only")
    assert values == {"company": "Old Ltd", "data/secret": None}


def test_info_reports_the_form(xfa_pdf):
    data = run_json("info", xfa_pdf)
    assert (data["form_type"], len(data["form_fields"])) == ("xfa", 11)
    assert "dynamic XFA form" in runner.invoke(app, ["info", str(xfa_pdf)]).stdout


@pytest.mark.parametrize("permissions", [MAY_FILL, None], ids=["encrypted", "open"])
def test_fill_changes_the_data_and_nothing_else(make_form, tmp_path, permissions):
    source, output = make_form(permissions), tmp_path / "filled.pdf"
    before = source.read_bytes()

    report = fill(
        source,
        {
            "company": "Müller & Söhne <GmbH>",
            "data/staff": 1234.5,
            "data/signed": "31.12.2026",
            "data/agreed": True,
            "data/size": "large",
            "data/country": "AT",
            "data/note": "one\ntwo",
            "data/item[1]/text": "second",
        },
        "--output",
        output,
        code=1,
    )
    assert report["invalid_value"][0]["allowed"] == ["at most 20 characters"]
    assert not output.exists()

    values = {
        "company": "Müller & <Söhne>",
        "data/staff": 1234.5,
        "data/signed": "31.12.2026",
        "data/agreed": True,
        "data/size": "large",
        "data/country": "AT",
        "data/note": "one\ntwo",
        "data/item[1]/text": "second",
    }
    report = fill(source, values, "--output", output)

    assert report == {"filled": list(values), "missing": [], "invalid_value": [], "warnings": []}
    filled = values_of(output)
    assert filled == values_of(source) | {
        "company": "Müller & <Söhne>",
        "data/staff": "1234.5",
        "data/signed": "31.12.2026",
        "data/agreed": "yes",
        "data/size": "2",
        "data/country": "AT",
        "data/note": "one\ntwo",
        "data/item[1]/text": "second",
    }
    # Appended to the author's file, so the rights in it still hold; it stays as protected.
    assert source.read_bytes() == before
    assert output.read_bytes().startswith(before)
    reader = PdfReader(output)
    assert reader.is_encrypted is (permissions is not None)
    assert b"<untouched>stays</untouched>" in reader.xfa["datasets"]
    assert reader.xfa["template"] == TEMPLATE.encode()


def test_fill_in_place_a_second_time(xfa_pdf):
    fill(xfa_pdf, {"company": "New Ltd"})
    fill(xfa_pdf, {"data/staff": 7, "company": ""})
    assert (values_of(xfa_pdf)["company"], values_of(xfa_pdf)["data/staff"]) == (None, "7")


def test_a_value_printed_in_two_places_is_one_field(xfa_pdf):
    fill(xfa_pdf, {"company": "New Ltd"})
    printed = runner.invoke(app, ["read", str(xfa_pdf)]).stdout.splitlines()
    assert [line for line in printed if '"company"' in line] == [
        '[FORM]  "company": "New Ltd"  Company',
        '[FORM]  "company": "New Ltd"  (read-only)',
    ]


def test_fill_adds_rows_in_their_order(xfa_pdf):
    rows = {f"data/item[{i}]/text": f"row {i}" for i in range(11, 0, -1)}
    fill(xfa_pdf, rows)
    filled = values_of(xfa_pdf)
    assert {name: filled[name] for name in rows} == rows
    assert len([name for name in filled if "item[" in name]) == 12


def test_validate_only_reports_every_field_and_writes_nothing(xfa_pdf):
    before = xfa_pdf.read_bytes()
    values = {
        "company": "New Ltd",
        "unknown": "x",
        "data/item[3]/text": "a gap in the rows",
        "data/staff": "1.234,50",
        "data/signed": "2026-02-30",
        "data/agreed": "maybe",
        "data/size": "3",
        "data/country": "France",
        "data/number": "B-1",
        "data/total": 5,
        "data/secret": "x",
    }
    report = fill(xfa_pdf, values, "--validate-only", code=1)

    assert report["valid"] == ["company", "data/number", "data/total", "data/secret"]
    assert sorted(report["missing"]) == ["data/item[3]/text", "unknown"]
    allowed = {entry["field"]: entry["allowed"] for entry in report["invalid_value"]}
    assert sorted(allowed) == [
        "data/agreed",
        "data/country",
        "data/signed",
        "data/size",
        "data/staff",
    ]
    assert allowed["data/size"] == ["1", "2"]
    assert [w.split('"')[1] for w in report["warnings"]] == [
        "data/number",
        "data/secret",
        "data/total",
    ]
    assert xfa_pdf.read_bytes() == before
    text = runner.invoke(
        app, ["fill", str(xfa_pdf), "-", "--validate-only"], input='{"data/size": "3"}'
    )
    assert (text.exit_code, 'data/size = "3" (allowed: "1", "2")' in text.stdout) == (1, True)


def test_fill_respects_the_authors_permission(make_form):
    source = make_form(PRINT_ONLY)
    before = source.read_bytes()
    result = runner.invoke(app, ["fill", str(source), "-"], input='{"company": "New Ltd"}')
    assert (result.exit_code, "does not permit" in result.output) == (1, True)
    assert source.read_bytes() == before


def test_the_saved_state_tells_rows_and_what_is_locked(make_saved_form):
    form = make_saved_form()
    fields = {f["field_id"]: f for f in run_json("field-info", form)}

    assert {name: f["value"] for name, f in fields.items()} == {
        "part/more": None,
        "buyer": "The office",
        "no": "1",
        "what/text": "plan",
        "no[1]": "2",
        "what[1]/text": None,
        "owner/name": "Ann",
        "owner[1]/name": "Ben\nBerlin",
        "fixed[0]/line": "price",
        "note[1]/text": None,
    }
    assert [name for name, f in fields.items() if f.get("read_only")] == [
        "buyer",
        "no",
        "fixed[0]/line",
    ]
    assert [name for name, f in fields.items() if f.get("new_row")] == ["part/more"]
    text = runner.invoke(app, ["read", str(form)]).stdout
    assert "For the office only" not in text
    assert [line for line in text.splitlines() if line.startswith("[ROWS]")] == [
        '[ROWS]  a value for "no[2]" adds the next row',
        '[ROWS]  a value for "owner[2]/..." adds the next row',
    ]


def test_a_state_that_does_not_belong_to_the_data_counts_for_nothing(make_saved_form):
    fields = {f["field_id"]: f for f in run_json("field-info", make_saved_form("c3RhbGU="))}
    assert not any(f.get("read_only") for f in fields.values())
    assert list(fields) == [
        "part/more",
        "buyer",
        "no",
        "what/text",
        "owner/name",
        "fixed[0]/line",
        "note[1]/text",
    ]


def test_fill_keeps_the_saved_state_and_lists_new_rows_in_it(make_saved_form):
    form = make_saved_form()
    before = values_of(form)
    values = {
        "part/more": "x",
        "no[2]": "3",
        "what[3]/text": "table > 2",
        "owner[2]/name": "Cid\nCologne",
        "note[1]/text": "last",
    }
    fill(form, values)
    fill(form, {"buyer": "Another"})

    fields = {f["field_id"]: f for f in run_json("field-info", form)}
    filled = {name: f["value"] for name, f in fields.items()}
    added = {"what[2]/text": None, "no[3]": None}
    assert filled == before | values | added | {"buyer": "Another"}
    # Still locked, so the checksum fits the new data: Adobe Reader drops the state otherwise.
    assert [name for name, f in fields.items() if f.get("read_only")] == [
        "buyer",
        "no",
        "fixed[0]/line",
    ]
    packets = PdfReader(form).xfa
    assert b"Cid&#xD;Cologne" in packets["datasets"]
    [state] = etree.fromstring(packets["form"])
    listed = [(etree.QName(e).localname, e.get("name")) for e in state]
    assert listed == [
        ("variables", None),
        ("instanceManager", "_part"),
        ("subform", "part"),
        ("field", "buyer"),
        ("draw", None),
        ("instanceManager", "_annex"),
        *[("subform", "annex")] * 4,
        ("subform", "heading"),
        ("instanceManager", "_owners"),
        *[("subformSet", "owners")] * 3,
        ("instanceManager", "_fixed"),
        ("subform", "fixed"),
        ("pageSet", None),
    ]
    assert [(etree.QName(e).localname, e.get("name")) for e in state[2]] == [
        ("instanceManager", "_extra"),
        ("subform", "extra"),
    ]


def test_the_checksum_is_taken_of_the_packet_without_its_layout():
    packet = b"""<?xml version='1.0'?>
<a  b = 'x &quot;y&quot;'
   c="&amp;"><?pi  two  blanks?>  <!-- kept -->
  <d/> text &apos;1&apos; <e> </e><![CDATA[<raw>]]></a >
"""
    assert _canonical(packet) == (
        b"""<?xml version='1.0'?><a b="x "y"" c="&amp;"><?pi two  blanks?>  <!-- kept -->"""
        b"""<d></d> text '1' <e> </e><![CDATA[<raw>]]></a>"""
    )


@pytest.mark.parametrize(
    "command",
    [
        ["read", "{file}", "--page", "0"],
        ["read", "{file}", "--image", "{out}"],
        ["fill", "{file}", "-", "--flatten"],
        ["find", "{file}", "wait"],
        ["split", "{file}", "--pages", "0", "--output", "{out}"],
        ["merge", "{file}", "{file}", "--output", "{out}"],
        ["write", "{file}", "-", "--output", "{out}"],
        ["batch", "{file}", "-", "--output", "{out}"],
        ["sign", "{file}", "-s", "{png}", "-p", "0", "--position", "9,9,9,9", "-o", "{out}"],
    ],
    ids=lambda command: " ".join(command[:1] + command[2:3]),
)
def test_what_needs_pages_says_why_it_cannot(xfa_pdf, signature_png, tmp_path, command):
    out = tmp_path / "out.pdf"
    args = [part.format(file=xfa_pdf, out=out, png=signature_png) for part in command]
    result = runner.invoke(app, args, input="{}")
    assert result.exit_code == 1, result.output
    assert "dynamic XFA form" in result.output
    assert not out.exists()


def test_a_form_with_fields_on_its_pages_is_read_from_them(make_form):
    fields = run_json("field-info", make_form(permissions=None, fields=True))
    assert [(f["field_id"], f["page"]) for f in fields] == [("Company", 0)]
