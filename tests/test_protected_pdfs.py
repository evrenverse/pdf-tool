"""Encrypted PDFs: one that opens without a password works everywhere, another says why not."""

import json

import pytest
from typer.testing import CliRunner

from pdf_tool.cli import app

runner = CliRunner()


def run(*args, input="", code=0):
    result = runner.invoke(app, [*map(str, args)], input=input)
    assert result.exit_code == code, result.output
    return result.output


def test_a_form_that_opens_without_a_password_is_read_and_filled(protected_pdf, tmp_path):
    names = {"Company", "Terms"}
    info = json.loads(run("info", protected_pdf, "--json"))
    assert {f["field_id"] for f in info["form_fields"]} == names
    fields = json.loads(run("field-info", protected_pdf, "--json"))
    assert {f["field_id"] for f in fields} == names
    assert "Company:" in run("read", protected_pdf)
    assert "Company:" in run("find", protected_pdf, "company:")

    filled = tmp_path / "filled.pdf"
    run("fill", protected_pdf, "-", "--output", filled, input='{"Company": "New Ltd"}')
    values = json.loads(run("read", filled, "--fields", "Company", "--values-only"))
    assert values == {"Company": "New Ltd"}


def test_its_pages_can_be_split_and_merged(protected_pdf, simple_pdf, tmp_path):
    page, both = tmp_path / "page.pdf", tmp_path / "both.pdf"
    run("split", protected_pdf, "--pages", "0", "--output", page)
    run("merge", protected_pdf, simple_pdf, "--output", both)
    assert "Company:" in run("read", page)
    assert "Company:" in run("read", both, "--page", "0")


@pytest.mark.parametrize(
    "command",
    [
        ["info", "{file}"],
        ["field-info", "{file}"],
        ["read", "{file}"],
        ["find", "{file}", "x"],
        ["fill", "{file}", "-", "--output", "{out}"],
        ["split", "{file}", "--pages", "0", "--output", "{out}"],
        ["merge", "{file}", "{file}", "--output", "{out}"],
        ["write", "{file}", "-", "--output", "{out}"],
        ["batch", "{file}", "-", "--output", "{out}"],
        ["sign", "{file}", "-s", "{png}", "-p", "0", "--position", "9,9,9,9", "-o", "{out}"],
    ],
    ids=lambda command: command[0],
)
def test_one_with_a_password_is_refused_by_name(encrypted_pdf, signature_png, tmp_path, command):
    out = tmp_path / "out.pdf"
    args = [part.format(file=encrypted_pdf, out=out, png=signature_png) for part in command]
    entries = {"write": "[]", "fill": '{"x": "y"}', "batch": '{"write": []}'}
    output = run(*args, input=entries.get(command[0], ""), code=1)
    assert output.strip() == "Error: PDF is encrypted and opens only with a password"
    assert not out.exists()
