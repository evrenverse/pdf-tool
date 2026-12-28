"""Reproducible agent workflow eval for pdf-tool."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    NameObject,
    StreamObject,
    TextStringObject,
)
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def run(binary: str, *args: str) -> str:
    result = subprocess.run(
        [binary, *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"{' '.join(args)} exited {result.returncode}: {result.stderr or result.stdout}"
        )
    return result.stdout


def create_fixture(path: Path) -> None:
    document = canvas.Canvas(str(path), pagesize=A4)
    document.drawString(72, 740, "Invoice total")
    document.drawString(220, 740, "1000.00")
    document.save()


def create_form(path: Path) -> None:
    document = canvas.Canvas(str(path), pagesize=A4)
    document.drawString(72, 740, "Company")
    document.acroForm.textfield(name="company", x=220, y=730, width=200, height=20)
    document.save()


def fill_form(binary: str, root: Path) -> None:
    form = root / "form.pdf"
    values = root / "values.json"
    filled = root / "filled.pdf"
    create_form(form)
    values.write_text(json.dumps({"company": "Example Ltd"}), encoding="utf-8")

    fields = json.loads(run(binary, "field-info", str(form), "--json"))
    if [field["field_id"] for field in fields] != ["company"]:
        raise RuntimeError(f"expected the one form field, got {fields}")
    run(binary, "fill", str(form), str(values), "--output", str(filled))
    text = run(binary, "read", str(filled), "--page", "0", "--json")
    if "Example" not in text:
        raise RuntimeError(f"filled value missing from the page: {text}")


def create_xfa_form(path: Path) -> None:
    """A dynamic XFA form with one field: its page prints nothing of it."""
    template = """<template xmlns="http://www.xfa.org/schema/xfa-template/2.8/">
      <subform name="form"><field name="company"><ui><textEdit/></ui>
      <caption><value><text>Company</text></value></caption></field></subform></template>"""
    datasets = """<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/"
      ><xfa:data><form><company/></form></xfa:data></xfa:datasets>"""
    writer = PdfWriter()
    writer.add_blank_page(*A4)
    packets = ArrayObject()
    for name, content in (("template", template), ("datasets", datasets)):
        stream = StreamObject()
        stream.set_data(content.encode())
        packets += [TextStringObject(name), writer._add_object(stream)]
    writer.root_object[NameObject("/AcroForm")] = DictionaryObject(
        {NameObject("/Fields"): ArrayObject(), NameObject("/XFA"): packets}
    )
    writer.write(path)


def fill_xfa_form(binary: str, root: Path) -> None:
    form = root / "xfa.pdf"
    values = root / "xfa.json"
    filled = root / "xfa-filled.pdf"
    create_xfa_form(form)
    values.write_text(json.dumps({"company": "Example Ltd"}), encoding="utf-8")

    printed = run(binary, "read", str(form))
    if '"company": ""  Company' not in printed:
        raise RuntimeError(f"expected the form's one field, got {printed}")
    run(binary, "fill", str(form), str(values), "--output", str(filled))
    kept = json.loads(run(binary, "read", str(filled), "--fields", "company", "--values-only"))
    if kept != {"company": "Example Ltd"}:
        raise RuntimeError(f"filled value missing from the form's data: {kept}")


def main() -> None:
    started = time.monotonic()
    binary = shutil.which("pdf-tool")
    if binary is None:
        raise SystemExit("pdf-tool not found on PATH; run with `uv run python evals/run_evals.py`")

    with tempfile.TemporaryDirectory(prefix="pdf-tool-eval-") as temporary:
        root = Path(temporary)
        source = root / "invoice.pdf"
        output = root / "approved.pdf"
        changes = root / "changes.json"
        create_fixture(source)
        changes.write_text(
            json.dumps([{"page": 0, "x": 72, "y": 140, "text": "Approved"}]),
            encoding="utf-8",
        )

        run(binary, "info", str(source), "--json")
        found = json.loads(run(binary, "find", str(source), "Invoice total", "--json"))
        if found["total"] != 1:
            raise RuntimeError(f"expected one label match, got {found['total']}")
        text = run(binary, "read", str(source), "--page", "0", "--text")
        if "Invoice total 1000.00" not in text:
            raise RuntimeError(f"expected the plain text of the page, got {text}")
        run(binary, "write", str(source), str(changes), "--output", str(output))
        final = json.loads(run(binary, "read", str(output), "--page", "0", "--json"))
        words = {word["text"] for word in final["words"]}
        if "Approved" not in words:
            raise RuntimeError(f"overlay text missing from final PDF: {sorted(words)}")

        fill_form(binary, root)
        fill_xfa_form(binary, root)

    print(
        json.dumps(
            {
                "schema_version": "1",
                "tool": "pdf-tool",
                "evals": ["locate-edit-verify", "fill-form", "fill-xfa-form"],
                "passed": True,
                "commands": 11,
                "duration_ms": round((time.monotonic() - started) * 1000),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
