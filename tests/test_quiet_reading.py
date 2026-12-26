"""A damaged but readable file gives its content, not a page of the parser's remarks."""

import re
import subprocess
import sys

import pytest


def with_an_unused_entry(data: bytes) -> bytes:
    """The same file, its table naming one more object that lies nowhere, as many tools write."""
    head, table = data.rsplit(b"\nxref\n", 1)
    size = int(re.search(rb"/Size (\d+)", table)[1])
    table = table.replace(b"0 %d\n" % size, b"0 %d\n" % (size + 1), 1)
    table = table.replace(b"trailer", b"0000000000 00000 n \ntrailer", 1)
    return head + b"\nxref\n" + table.replace(b"/Size %d" % size, b"/Size %d" % (size + 1))


@pytest.mark.parametrize("command", [["info"], ["read", "--page", "0"], ["find", "Contact"]])
def test_wrong_offsets_in_the_file_table_are_not_listed(simple_pdf, tmp_path, command):
    damaged = tmp_path / "damaged.pdf"
    damaged.write_bytes(with_an_unused_entry(simple_pdf.read_bytes()))
    name, *rest = command
    shown = subprocess.run(
        [sys.executable, "-c", "from pdf_tool.cli import app; app()", name, str(damaged), *rest],
        capture_output=True,
        text=True,
    )
    assert shown.returncode == 0, shown.stderr
    assert shown.stdout
    assert shown.stderr == ""
