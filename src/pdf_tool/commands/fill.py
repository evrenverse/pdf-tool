"""pdf-tool fill command — fill AcroForm fields by name."""

import json
import re
import sys
from collections.abc import Collection, Iterable, Iterator
from io import BytesIO
from pathlib import Path
from typing import Any, NoReturn, cast

import typer
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject
from PyPDFForm import PdfWrapper

from pdf_tool.commands.common import (
    atomic_output,
    ensure_input_size,
    ensure_json_size,
    ensure_no_password,
    read_utf8,
    resolve_inherited,
    walk_field_chain,
)
from pdf_tool.commands.field_info import (
    _classify_field,
    _get_fully_qualified_name,
    _on_state,
    extract_field_info,
)
from pdf_tool.commands.validation import check_bounding_boxes
from pdf_tool.drawing import cut_off, draw_values, show_fields, undrawn_fields
from pdf_tool.fonts import embedded_font, font_file
from pdf_tool.xfa import NotAllowed, XfaError, XfaForm, load_form, write_form

_BUTTONS = {"checkbox", "radio"}


def open_form(file: str | BytesIO) -> PdfWrapper:
    """The form with every field under the name ``field-info`` reports, its parents included.

    ``generate_appearance_streams`` draws the filled values into the file. Without it they show
    only in a viewer that draws them itself, and a form that carries XFA data beside its fields
    keeps the old data, which Adobe Reader shows instead.
    """
    return PdfWrapper(file, use_full_widget_name=True, generate_appearance_streams=True)


def fill_form(file: str, field_values: dict, target: str, readonly: bool = False) -> list[str]:
    """Write ``file`` with ``field_values``, which :func:`check_field_values` found valid.

    Returns what a reader of the page would miss.
    """
    info = {f["field_id"]: f for f in extract_field_info(file)}
    states: dict[str, str] = {}
    others: dict[str, object] = {}
    for name, value in field_values.items():
        field = info.get(name, {"type": "unknown"})
        if field["type"] in _BUTTONS:
            states[name] = _button_state(field, value) or "Off"
        elif field["type"] == "choice" and value in field["choice_options"]:
            # By its place in the list: the label of one option can be the value of another.
            others[name] = field["choice_options"].index(value)
        else:
            others[name] = str(value) if field["type"] in ("text", "choice") else value
    filled = _fill_text(file, others, readonly)
    undrawn = undrawn_fields(PdfReader(filled))
    # Plain letters are in every font; for others the form's font may be the reason.
    if foreign := [name for name in others if name in undrawn and not str(others[name]).isascii()]:
        filled = _fill_text(file, others, readonly, foreign)
    writer = PdfWriter(clone_from=filled)
    show_fields(writer, field_values)
    draw_values(writer)
    _press_buttons(writer, _pressed(file) | states)
    writer.write(target)
    too_long = '"{}" is too long for its field, the end is cut off'
    return [too_long.format(name) for name in cut_off(writer, others)]


def _fill_text(
    file: str, values: dict[str, object], readonly: bool, in_own_font: Collection[str] = ()
) -> BytesIO:
    source: str | BytesIO = file
    if in_own_font:
        # A field takes another font only where it or the form names one.
        writer = PdfWriter(clone_from=file)
        form = cast(DictionaryObject, writer.root_object["/AcroForm"].get_object())
        form.setdefault(NameObject("/DA"), TextStringObject("/Helv 0 Tf 0 g"))
        source = BytesIO()
        writer.write(source)
        source.seek(0)
    pdf = open_form(source)
    if in_own_font:
        font, _ = embedded_font("".join(str(values[name]) for name in in_own_font))
        pdf.register_font(font, font_file(font))
        for name in in_own_font:
            pdf.widgets[name].font = font
    pdf.fill(values, readonly=readonly)
    filled = BytesIO()
    pdf.write(filled)
    return filled


def _button_state(field: dict, value: object) -> str | None:
    """The state a check box or radio group takes for ``value``; None when it knows no such value.

    A check box takes true, false or the name of its state, a radio group the value or label of
    an option. A number is the option called so; where none is called by a number, it is the index
    in ``radio_options``.
    """
    if field["type"] == "checkbox":
        on, off = field["checked_value"], field["unchecked_value"]
        if isinstance(value, bool):
            return on if value else off
        return value if isinstance(value, str) and value in (on, off) else None
    options = field["radio_options"]
    if isinstance(value, int) and not isinstance(value, bool):
        if _by_index(options):
            return options[value]["value"] if 0 <= value < len(options) else None
        value = str(value)
    for key in ("value", "label"):
        for option in options:
            if isinstance(value, str) and value and option.get(key) == value:
                return option["value"]
    return None


def _by_index(options: list[dict]) -> bool:
    """Whether a number can only be an index: no option has one as its value or label."""
    return not any((o.get(key) or "").isdecimal() for o in options for key in ("value", "label"))


def _button_widgets(pages: Iterable[Any]) -> Iterator[tuple[str, Any, Any]]:
    """Every widget of a check box or radio group: field name, widget and field."""
    for page in pages:
        for reference in page.get("/Annots") or []:
            widget = reference.get_object()
            if widget.get("/Subtype") == "/Widget" and _classify_field(widget) in _BUTTONS:
                field = widget if widget.get("/T") else widget["/Parent"].get_object()
                yield _get_fully_qualified_name(widget), widget, field


def _pressed(file: str) -> dict[str, str]:
    """The state every check box and radio group of ``file`` has now."""
    states = {
        name: resolve_inherited(field, "/V")
        for name, _, field in _button_widgets(PdfReader(file).pages)
    }
    return {name: str(state).lstrip("/") for name, state in states.items() if state is not None}


def _press_buttons(writer: PdfWriter, states: dict[str, str]) -> None:
    """Set check boxes and radio groups by the name of their state.

    PyPDFForm takes an option by its place on the page, which is not its place in the field: it
    ticked another one than ``field-info`` had listed there. It also takes a check box printed
    twice for a radio group, clears one of the two whatever it fills, and does not find every
    box of a nested field.
    """
    for name, widget, field in _button_widgets(writer.pages):
        if (state := states.get(name)) is not None:
            field[NameObject("/V")] = NameObject(f"/{state}")
            shown = state if _on_state(widget) in (state, None) else "Off"
            widget[NameObject("/AS")] = NameObject(f"/{shown}")


def fillable_names(pdf: PdfWrapper, file_path: str) -> set[str]:
    buttons = (f["field_id"] for f in extract_field_info(file_path) if f["type"] in _BUTTONS)
    return {*pdf.widgets, *buttons}


def check_field_values(file_path: str, field_values: dict, missing: list[str]) -> list[dict]:
    """The values the form does not take, with what it takes instead.

    Returns a list of ``{"field": ..., "value": ..., "allowed": [...]}`` dicts.
    A choice field accepts any text.
    """
    info = {f["field_id"]: f for f in extract_field_info(file_path)}
    invalid: list[dict] = []
    for name, value in field_values.items():
        field = info.get(name)
        if name in missing or field is None:
            continue
        if field["type"] in ("text", "choice"):
            longest = field.get("max_length")
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                invalid.append({"field": name, "value": value, "allowed": ["text or a number"]})
            elif longest is not None and len(str(value)) > longest:
                limit = f"at most {longest} characters"
                invalid.append({"field": name, "value": value, "allowed": [limit]})
        elif field["type"] in _BUTTONS and _button_state(field, value) is None:
            if field["type"] == "checkbox":
                allowed = [True, False, field["checked_value"], field["unchecked_value"]]
            else:
                options = field["radio_options"]
                allowed = [option["value"] for option in options]
                if _by_index(options):
                    allowed += range(len(options))
            invalid.append({"field": name, "value": value, "allowed": allowed})
    return invalid


def _extract_field_boxes(file_path: str) -> list[dict]:
    """Extract bounding boxes from PDF form field annotations via pypdf."""
    fields: list[dict] = []
    reader = PdfReader(file_path)
    for page_num, page in enumerate(reader.pages):
        for annot_ref in page.get("/Annots", []):
            annot = annot_ref.get_object()
            if annot.get("/Subtype") != "/Widget":
                continue
            rect = annot.get("/Rect")
            if not rect or len(rect) != 4:
                continue
            bbox = [float(v) for v in rect]
            parts = [str(node.get("/T")) for node in walk_field_chain(annot) if node.get("/T")]
            parts.reverse()
            fields.append(
                {
                    "name": ".".join(parts),
                    "entry_bounding_box": bbox,
                    "page_number": page_num,
                }
            )
    return fields


def _report_validation(
    field_values: dict,
    missing: list[str],
    invalid: list[dict],
    warnings: list[str],
    output_json: bool,
) -> NoReturn:
    """Print the verdict of ``--validate-only``; exit 0 only when every field is valid."""
    invalid_names = {entry["field"] for entry in invalid}
    valid = [n for n in field_values if n not in missing and n not in invalid_names]
    if output_json:
        envelope = {
            "valid": valid,
            "missing": missing,
            "invalid_value": invalid,
            "warnings": warnings,
        }
        typer.echo(json.dumps(envelope, indent=2, ensure_ascii=False))
    else:
        by_name = {entry["field"]: entry for entry in invalid}
        for name in field_values:
            if name in missing:
                typer.echo(f"Missing: {name}")
            elif name in by_name:
                typer.echo(f"Invalid value: {_refused(by_name[name])}")
            else:
                typer.echo(f"Valid: {name}")
        typer.echo(
            f"Validated {len(field_values)} fields: {len(valid)} valid, "
            f"{len(missing)} missing, {len(invalid)} invalid — nothing written"
        )
    raise typer.Exit(code=1 if missing or invalid else 0)


def _refused(entry: dict) -> str:
    allowed = ", ".join(json.dumps(a, ensure_ascii=False) for a in entry["allowed"])
    value = json.dumps(entry["value"], ensure_ascii=False)
    return f"{entry['field']} = {value} (allowed: {allowed})"


def _fill_dynamic_form(
    file: Path,
    form: XfaForm,
    field_values: dict,
    output: Path | None,
    validate_only: bool,
    output_json: bool,
) -> None:
    """Fill a dynamic XFA form: its data change, everything else in the file stays."""
    missing: list[str] = []
    invalid: list[dict] = []
    warnings: list[str] = []
    # Rows in their order, or the second new row would name one that is not there yet.
    for name in sorted(field_values, key=_natural):
        try:
            form.set(name, field_values[name])
        except KeyError:
            missing.append(name)
            continue
        except NotAllowed as refused:
            invalid.append({"field": name, "value": field_values[name], "allowed": refused.allowed})
            continue
        found = form.fields[name]
        if found.calculated:
            warnings.append(f'"{name}" is calculated by the form, which may overwrite the value')
        elif found.read_only or found.hidden:
            warnings.append(f'"{name}" is {"read-only" if found.read_only else "hidden"}')
    if not output_json:
        for warning in warnings:
            typer.echo(f"Warning: {warning}", err=True)
    if validate_only:
        _report_validation(field_values, missing, invalid, warnings, output_json)
    if missing or invalid:
        if output_json:
            _emit_filled([], missing, invalid, warnings)
        elif missing:
            typer.echo(f'Error: unknown field: "{missing[0]}" (see field-info)', err=True)
        else:
            typer.echo(f"Error: invalid value: {_refused(invalid[0])}", err=True)
        raise typer.Exit(code=1)

    target = output or file
    try:
        with atomic_output(target) as tmp:
            write_form(file, form, tmp)
            written = load_form(tmp)
            if written is None or written.values() != form.values():
                raise XfaError("the written form does not hold the values")
    except (XfaError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1)
    if output_json:
        _emit_filled(list(field_values), [], [], warnings)
    else:
        _print_filled(field_values, target)


def _natural(name: str) -> list[str | int]:
    """``row[10]`` after ``row[9]``."""
    return [int(p) if i % 2 else p for i, p in enumerate(re.split(r"(\d+)", name))]


def _emit_filled(
    filled: list[str], missing: list[str], invalid: list[dict], warnings: list[str]
) -> None:
    envelope = {
        "filled": filled,
        "missing": missing,
        "invalid_value": invalid,
        "warnings": warnings,
    }
    typer.echo(json.dumps(envelope, indent=2, ensure_ascii=False))


def _print_filled(field_values: dict, target: Path) -> None:
    typer.echo(f"Filled: {len(field_values)} fields in {target.name}")
    for name, value in field_values.items():
        typer.echo(f"  - {name} = {json.dumps(value, ensure_ascii=False)}")


def fill(
    file: Path = typer.Argument(..., help="Path to the PDF file."),
    changes: str = typer.Argument(
        ..., help="Path to JSON file with field values, or '-' for stdin."
    ),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Output file path. Default: overwrite the input file."
    ),
    flatten: bool = typer.Option(False, "--flatten", help="Lock fields after filling."),
    validate_only: bool = typer.Option(
        False,
        "--validate-only",
        help=(
            "Check the values JSON against the form WITHOUT writing anything, as "
            "a normal fill does before it writes: field names, checkbox and radio "
            "values, text length. A choice field takes any text: compare it with "
            "choice_options from field-info. "
            "--output and --flatten are ignored in this mode. Exit 0 only if "
            "every field is valid. Combine with --json for machine-readable "
            "verdicts."
        ),
    ),
    output_json: bool = typer.Option(
        False,
        "--json",
        help=(
            'Structured JSON result: {"filled"/"valid": [...], "missing": [...], '
            '"invalid_value": [{"field", "value", "allowed"}], "warnings": [...]}.'
        ),
    ),
) -> None:
    """Fill AcroForm fields and dynamic XFA forms by name.

    Use 'pdf-tool field-info' to discover field names, checkbox on-values and
    radio options first, and 'fill --validate-only' to dry-run the values JSON
    before writing. A checkbox takes true, false or its on/off string (e.g.
    "Yes"/"Off"), a radio group the value or label of an option (e.g. "1") or
    its index in radio_options; any other value is refused, nothing written.
    A nested field goes by its full name, parent.child.

    A dynamic XFA form ("Please wait..." on its only page) is filled in its own
    data; a value for the next row of a repeated group adds that row.
    """
    if not file.exists():
        typer.echo(f"Error: file not found: {file}", err=True)
        raise typer.Exit(code=1)
    ensure_input_size(file)
    ensure_no_password(file)

    # Read changes
    if changes == "-":
        raw = sys.stdin.read()
    else:
        changes_path = Path(changes)
        if not changes_path.exists():
            typer.echo(f"Error: changes file not found: {changes}", err=True)
            raise typer.Exit(code=1)
        raw = read_utf8(changes_path, "changes file")
    ensure_json_size(raw)

    try:
        field_values = json.loads(raw)
    except json.JSONDecodeError as e:
        typer.echo(f"Error: invalid JSON: {e}", err=True)
        raise typer.Exit(code=1)

    if not isinstance(field_values, dict):
        typer.echo("Error: JSON must be an object with field names as keys", err=True)
        raise typer.Exit(code=1)

    if (form := load_form(file)) is not None:
        if flatten:
            typer.echo("Error: --flatten does not work on a dynamic XFA form", err=True)
            raise typer.Exit(code=1)
        _fill_dynamic_form(file, form, field_values, output, validate_only, output_json)
        return

    # Open PDF and check for form fields
    try:
        pdf = open_form(str(file))
    except Exception as e:
        typer.echo(f"Error: cannot open PDF: {e}", err=True)
        raise typer.Exit(code=1)

    if not pdf.widgets:
        if output_json:
            envelope = {
                "valid" if validate_only else "filled": [],
                "missing": list(field_values),
                "invalid_value": [],
                "warnings": [],
                "error": "no form fields found in this PDF; "
                'use "pdf-tool write" to place text at coordinates instead',
            }
            typer.echo(json.dumps(envelope, indent=2, ensure_ascii=False))
        else:
            typer.echo(
                "Error: no form fields found in this PDF.\n"
                'Hint: use "pdf-tool write" to place text at coordinates instead.',
                err=True,
            )
        raise typer.Exit(code=1)

    # Pre-validate bounding boxes (warnings only)
    warnings: list[str] = []
    try:
        field_boxes = _extract_field_boxes(str(file))
        warnings = check_bounding_boxes(field_boxes)
    except Exception:
        pass  # Validation is best-effort, never block filling
    locked = {f["field_id"] for f in extract_field_info(str(file)) if f.get("read_only")}
    warnings += [f'"{name}" is read-only' for name in field_values if name in locked]
    if not output_json:
        for warning in warnings:
            typer.echo(f"Warning: {warning}", err=True)

    available = fillable_names(pdf, str(file))
    missing = [name for name in field_values if name not in available]
    invalid = check_field_values(str(file), field_values, missing)

    if validate_only:
        _report_validation(field_values, missing, invalid, warnings, output_json)

    # Any unknown field or value aborts, nothing written
    if missing or invalid:
        if output_json:
            _emit_filled([], missing, invalid, warnings)
        elif invalid:
            typer.echo(f"Error: invalid value: {_refused(invalid[0])}", err=True)
        else:
            typer.echo(f'Error: unknown field: "{missing[0]}"', err=True)
            typer.echo(f"Available fields: {', '.join(sorted(available))}", err=True)
        raise typer.Exit(code=1)

    output_path = str(output) if output else str(file)
    with atomic_output(output_path) as tmp:
        too_long = fill_form(str(file), field_values, str(tmp), readonly=flatten)

    # Output summary
    if output_json:
        _emit_filled(list(field_values), [], [], warnings + too_long)
    else:
        for warning in too_long:
            typer.echo(f"Warning: {warning}", err=True)
        _print_filled(field_values, Path(output_path))
