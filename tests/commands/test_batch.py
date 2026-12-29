"""Tests for pdf-tool batch command."""

import json

from typer.testing import CliRunner

from pdf_tool.cli import app

runner = CliRunner()


def test_batch_fill_only(form_pdf, tmp_path):
    output = tmp_path / "batched.pdf"
    ops = json.dumps({"fill": {"Company": "Batch LLC"}})
    result = runner.invoke(app, ["batch", str(form_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 0
    assert output.exists()


def test_batch_write_only(simple_pdf, tmp_path):
    output = tmp_path / "batched.pdf"
    ops = json.dumps({"write": [{"page": 0, "x": 200, "y": 100, "text": "Batch text"}]})
    result = runner.invoke(app, ["batch", str(simple_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 0


def test_batch_sign_only(simple_pdf, signature_png, tmp_path):
    output = tmp_path / "batched.pdf"
    ops = json.dumps(
        {
            "sign": {
                "image": str(signature_png),
                "page": 0,
                "position": [100, 100, 200, 60],
            }
        }
    )
    result = runner.invoke(app, ["batch", str(simple_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 0


def test_batch_combined(form_pdf, signature_png, tmp_path):
    output = tmp_path / "batched.pdf"
    ops = json.dumps(
        {
            "fill": {"Company": "Combined LLC"},
            "write": [{"page": 0, "x": 300, "y": 300, "text": "Extra"}],
            "sign": {
                "image": str(signature_png),
                "page": 0,
                "position": [350, 650, 150, 50],
            },
        }
    )
    result = runner.invoke(app, ["batch", str(form_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 0


def test_batch_empty(simple_pdf, tmp_path):
    output = tmp_path / "batched.pdf"
    ops = json.dumps({})
    result = runner.invoke(app, ["batch", str(simple_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 1
    assert "no operations" in result.output.lower()
    assert not output.exists()


def test_batch_rejects_unknown_key(simple_pdf, tmp_path):
    output = tmp_path / "batched.pdf"
    result = runner.invoke(
        app,
        ["batch", str(simple_pdf), "-", "--output", str(output)],
        input=json.dumps({"ghost": {}}),
    )
    assert result.exit_code == 1
    assert "unknown batch key" in result.output.lower()
    assert not output.exists()


def test_batch_rejects_wrong_operation_shape(simple_pdf, tmp_path):
    output = tmp_path / "batched.pdf"
    result = runner.invoke(
        app,
        ["batch", str(simple_pdf), "-", "--output", str(output)],
        input=json.dumps({"write": {}}),
    )
    assert result.exit_code == 1
    assert "write must be an array" in result.output.lower()
    assert not output.exists()


# --- hardening: batch routes fill through validation + normalization ---


def _read_field(pdf_path, name):
    result = runner.invoke(app, ["read", str(pdf_path), "--fields", name, "--json"])
    assert result.exit_code == 0
    return json.loads(result.output)["fields"][0]


def test_batch_fill_off_string_unchecks(form_pdf, tmp_path):
    """Batch must apply the same checkbox normalization as fill ('Off' unchecks)."""
    output = tmp_path / "out.pdf"
    ops = json.dumps({"fill": {"TermsAccepted": "Off"}})
    result = runner.invoke(app, ["batch", str(form_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 0
    field = _read_field(output, "TermsAccepted")
    assert field["checked"] is False


def test_batch_fill_unknown_field_errors(form_pdf, tmp_path):
    """Unknown fields must abort (formerly exit 0 'Filled: 1')."""
    output = tmp_path / "out.pdf"
    ops = json.dumps({"fill": {"NichtDa": "x"}})
    result = runner.invoke(app, ["batch", str(form_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 1
    assert "unknown field" in result.output.lower()
    assert not output.exists()


def test_batch_fill_invalid_checkbox_value_errors(form_pdf, tmp_path):
    output = tmp_path / "out.pdf"
    ops = json.dumps({"fill": {"TermsAccepted": "Maybe"}})
    result = runner.invoke(app, ["batch", str(form_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 1
    assert "invalid value" in result.output.lower()
    assert "allowed" in result.output.lower()
    assert not output.exists()


def test_batch_sign_missing_position_clean_error(form_pdf, signature_png, tmp_path):
    """Missing 'position' must be a clean error, not a KeyError traceback."""
    output = tmp_path / "out.pdf"
    ops = json.dumps({"sign": {"image": str(signature_png), "page": 0}})
    result = runner.invoke(app, ["batch", str(form_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 1
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "position" in result.output.lower()


def test_batch_write_missing_keys_clean_error(form_pdf, tmp_path):
    """Write ops missing required keys must error cleanly, not traceback."""
    output = tmp_path / "out.pdf"
    ops = json.dumps({"write": [{"page": 0, "x": 100}]})
    result = runner.invoke(app, ["batch", str(form_pdf), "-", "--output", str(output)], input=ops)
    assert result.exit_code == 1
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert '"y"' in result.output or "y" in result.output


def test_batch_json_envelope(form_pdf, tmp_path):
    output = tmp_path / "out.pdf"
    ops = json.dumps({"fill": {"Company": "Batch LLC"}})
    result = runner.invoke(
        app, ["batch", str(form_pdf), "-", "--output", str(output), "--json"], input=ops
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["count"] == 1
    assert any("Filled" in op for op in data["operations"])
    assert data["output"] == "out.pdf"


def test_batch_write_converts_coordinates_like_write(simple_pdf, tmp_path):
    """PDF and image coordinates land where the write command puts them."""
    pdf_coords = {"page": 0, "x": 100, "y": 100, "text": "PDFCOORD"}
    pdf_coords |= {"pdf_width": 595, "pdf_height": 842}
    image_coords = {"page": 0, "x": 500, "y": 500, "text": "IMGCOORD"}
    image_coords |= {"image_width": 1190, "image_height": 1684}
    overlays = [pdf_coords, image_coords]

    def positions(command, payload):
        output = tmp_path / f"{command}.pdf"
        args = [command, str(simple_pdf), "-", "--output", str(output)]
        assert runner.invoke(app, args, input=json.dumps(payload)).exit_code == 0
        found = runner.invoke(app, ["find", str(output), "COORD", "--json"])
        return json.loads(found.output)["matches"]

    written = positions("write", overlays)
    assert len(written) == 2
    assert positions("batch", {"write": overlays}) == written


def test_batch_warns_on_rotated_page_like_write(simple_pdf, tmp_path):
    from tests.commands.test_read import _rotated_pdf

    rotated = _rotated_pdf(simple_pdf, tmp_path / "rot.pdf")
    # Page 0 is rotated, page 1 is not; two texts on a page warn once
    overlays = [{"page": page, "x": 100, "y": 100, "text": "X"} for page in (0, 0, 1)]
    results = [
        runner.invoke(
            app,
            [command, str(rotated), "-", "--output", str(tmp_path / f"{command}.pdf"), *options],
            input=json.dumps(changes),
        )
        for command, options, changes in (
            ("write", [], overlays),
            ("batch", ["--json"], {"write": overlays}),
        )
    ]
    assert [result.exit_code for result in results] == [0, 0]
    assert results[1].stderr.count("page 0 is rotated (90°)") == 1
    assert results[1].stderr == results[0].stderr
    assert json.loads(results[1].stdout)["count"] == 1
