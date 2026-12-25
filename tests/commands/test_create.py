"""Tests for pdf-tool create command (Markdown -> clean PDF)."""

import pdfplumber
from pypdf import PdfReader
from typer.testing import CliRunner

from pdf_tool.cli import app

runner = CliRunner()


def _text(path) -> str:
    with pdfplumber.open(str(path)) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


def test_create_from_markdown_file(tmp_path):
    """Render a markdown file into a PDF that exists and carries the text."""
    md = tmp_path / "doc.md"
    md.write_text("# Proposal\n\nSehr geehrte Damen und Herren,\n\nwir bieten an.\n")
    out = tmp_path / "doc.pdf"
    result = runner.invoke(app, ["create", str(out), str(md)])
    assert result.exit_code == 0, result.output
    assert out.exists()
    assert len(PdfReader(str(out)).pages) >= 1
    text = _text(out)
    assert "Proposal" in text
    assert "Sehr geehrte Damen und Herren" in text


def test_create_preserves_umlauts_and_euro(tmp_path):
    """The whole point: ä/ö/ü/ß and € survive — never transliterated to ae/oe/ue."""
    md = tmp_path / "u.md"
    md.write_text("# Größe\n\nGeschäftsführer Mörike, Straße 1, Gebühr 1.234,56 €.\n")
    out = tmp_path / "u.pdf"
    result = runner.invoke(app, ["create", str(out), str(md)])
    assert result.exit_code == 0, result.output
    text = _text(out)
    assert "Größe" in text
    assert "Geschäftsführer" in text
    assert "Straße" in text
    assert "€" in text
    # Regression guard: no ASCII transliteration leaked in.
    assert "Geschaeftsfuehrer" not in text
    assert "Strasse" not in text


def test_create_from_stdin(tmp_path):
    """Markdown via stdin ('-') instead of a file."""
    out = tmp_path / "s.pdf"
    result = runner.invoke(app, ["create", str(out), "-"], input="## Titel\n\nInhalt über alles.\n")
    assert result.exit_code == 0, result.output
    assert out.exists()
    assert "Titel" in _text(out)


def test_create_lists_and_table(tmp_path):
    """Bullet list + pipe table render and their cell text is present."""
    md = tmp_path / "t.md"
    md.write_text(
        "## References\n\n"
        "- Project A\n- Project B\n\n"
        "| Customer | Year |\n| --- | --- |\n| Example City | 2025 |\n"
    )
    out = tmp_path / "t.pdf"
    result = runner.invoke(app, ["create", str(out), str(md)])
    assert result.exit_code == 0, result.output
    text = _text(out)
    assert "Project A" in text and "Project B" in text
    assert "Example City" in text and "2025" in text


def test_create_bold_does_not_leak_markup(tmp_path):
    """Inline **bold**/*italic* must not leave literal asterisks in the output."""
    md = tmp_path / "b.md"
    md.write_text("Das ist **wichtig** und *kursiv*.\n")
    out = tmp_path / "b.pdf"
    result = runner.invoke(app, ["create", str(out), str(md)])
    assert result.exit_code == 0, result.output
    text = _text(out)
    assert "wichtig" in text and "kursiv" in text
    assert "**" not in text


def test_create_missing_source(tmp_path):
    """A nonexistent source file is a clean error exit, not a traceback."""
    out = tmp_path / "x.pdf"
    result = runner.invoke(app, ["create", str(out), str(tmp_path / "nope.md")])
    assert result.exit_code == 1
    assert "not found" in result.output.lower() or "error" in result.output.lower()


def test_create_rejects_non_utf8_source(tmp_path):
    """A legacy code-page file exits cleanly instead of raising UnicodeDecodeError."""
    md = tmp_path / "cp1252.md"
    md.write_bytes("# Größe\n\nGebühr 1,50 €.\n".encode("cp1252"))
    result = runner.invoke(app, ["create", str(tmp_path / "out.pdf"), str(md)])
    assert result.exit_code == 1
    assert "not valid UTF-8" in result.output
    assert not (tmp_path / "out.pdf").exists()


def _create(tmp_path, markdown):
    """The pages of ``markdown`` as pdfplumber reads them: a list of (words, chars)."""
    out = tmp_path / "out.pdf"
    result = runner.invoke(app, ["create", str(out), "-"], input=markdown)
    assert result.exit_code == 0, result.output
    with pdfplumber.open(str(out)) as pdf:
        return [
            (page.extract_words(extra_attrs=["fontname"]), page.find_tables()) for page in pdf.pages
        ]


def _word(words, text):
    return next(w for w in words if w["text"] == text)


def test_table_columns_follow_their_content(tmp_path):
    long = "a sentence that is much longer than the other cells of its row " * 4
    [(words, [table])] = _create(
        tmp_path,
        "| No. | What | Responsible | Maintenancecleaningsupervisor |\n|---|---|---|---:|\n"
        f"| 1 | {long} | Management | 12 |\n",
    )
    number, text, _, long_word = (cell[2] - cell[0] for cell in table.rows[1].cells)
    assert number < 45 and text > 3 * number
    assert _word(words, "Maintenancecleaningsupervisor")
    # `---:` puts numbers to the right edge of their column.
    assert table.rows[1].cells[3][2] - _word(words, "12")["x1"] < 8 < long_word


def test_table_with_more_columns_than_fit_keeps_its_words(tmp_path):
    names = [f"Unterhaltsreinigung{i}" for i in range(5)]
    row = "| " + " | ".join(names) + " |\n"
    [(words, _)] = _create(tmp_path, row + "|---" * 5 + "|\n" + row)
    assert [w["text"] for w in words] == names * 2


def test_a_word_longer_than_the_page_is_broken(tmp_path):
    [(words, _)] = _create(tmp_path, f"| A | B |\n|---|---|\n| {'x' * 200} | y |\n| | |\n")
    assert sum(w["text"].count("x") for w in words) == 200
    assert max(w["x1"] for w in words) < 595 - 56


def test_table_header_is_bold_and_on_every_page(tmp_path):
    rows = "".join(f"| Room {i} | {i} |\n" for i in range(90))
    pages = _create(tmp_path, "| Name | Area |\n|---|---|\n" + rows)
    assert len(pages) > 1
    for words, _ in pages:
        assert "B" in _word(words, "Name")["fontname"].split("+")[-1]


def test_a_table_row_stays_whole_and_below_its_heading(tmp_path):
    row = f"| start {'word ' * 60}end | x |\n"
    for lines in range(22, 34):
        table = "| Text | No. |\n|---|---|\n" + row * 3
        pages = _create(tmp_path, "- Line\n" * lines + "## Heading\n\n" + table)
        marks = [
            (i, w["text"])
            for i, (words, _) in enumerate(pages)
            for w in words
            if w["text"] in {"Heading", "start", "end"}
        ]
        assert [page for page, text in marks if text == "start"] == [
            page for page, text in marks if text == "end"
        ]
        assert marks[0][0] == marks[1][0]


def test_a_cell_longer_than_a_page(tmp_path):
    pages = _create(tmp_path, f"| Part | Text |\n|---|---|\n| A | {'word ' * 3000}|\n")
    assert sum(w["text"] == "word" for words, _ in pages for w in words) == 3000


def test_pages_are_numbered_from_two_on(tmp_path):
    paragraph = "A paragraph of the concept.\n\n"
    [(words, _)] = _create(tmp_path, paragraph)
    assert words[-1]["text"] == "concept."
    pages = _create(tmp_path, paragraph * 60)
    ends = [" ".join(w["text"] for w in words[-3:]) for words, _ in pages]
    assert ends == [f"{i} / {len(pages)}" for i in range(1, len(pages) + 1)]


def test_a_heading_stays_with_its_text(tmp_path):
    for lines in range(30, 40):
        pages = _create(tmp_path, "- Line\n" * lines + "## Heading\n\nBody.\n")
        assert all(words for words, _ in pages)
        where = [i for i, (words, _) in enumerate(pages) for w in words if w["text"] == "Heading"]
        body = [i for i, (words, _) in enumerate(pages) for w in words if w["text"] == "Body."]
        assert where == body


def test_nested_lists_and_lines_that_belong_to_an_item(tmp_path):
    [(words, _)] = _create(
        tmp_path, "- Outer\n  continued\n  - Inner\n\n    More\n3. Third\n4. Fourth\n"
    )
    outer, inner = _word(words, "Outer"), _word(words, "Inner")
    assert _word(words, "continued")["top"] == outer["top"]
    assert inner["x0"] > outer["x0"] + 10
    assert abs(_word(words, "More")["x0"] - inner["x0"]) < 1
    # Numbers stand where bullets do, and so does the text behind them.
    for left, right in (("3.", "•"), ("Third", "Outer")):
        assert abs(_word(words, left)["x0"] - _word(words, right)["x0"]) < 1
    assert _word(words, "3.")["fontname"] == outer["fontname"]
    assert _word(words, "4.")


def test_markup_agents_write_is_not_printed(tmp_path):
    [(words, _)] = _create(
        tmp_path,
        "#### Detail\n\nExample Ltd  \nMain Street 1\n\n> Quoted\n\n"
        "| A | B |\n|---|---|\n| one<br>two | x \\| y |\n\n"
        "[the site](https://example.com) and `code`, 3 < 5 & <b>\n\n```\nplain **text**\n```\n",
    )
    text = " ".join(w["text"] for w in words)
    assert text == (
        "Detail Example Ltd Main Street 1 Quoted A B one x | y two "
        "the site and code , 3 < 5 & <b> plain **text**"
    )
    assert _word(words, "Main")["top"] > _word(words, "Example")["bottom"] - 1
    assert _word(words, "two")["top"] > _word(words, "one")["top"]
