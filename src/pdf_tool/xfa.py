"""Dynamic XFA forms, as Adobe's form server writes them.

Such a PDF holds one page that says "please wait"; the form itself is XML under /AcroForm /XFA:
the ``template`` packet has what the form prints and asks, the ``datasets`` packet what is filled
in. There is no AcroForm field, so text extraction, widgets and coordinates say nothing about it.

:class:`XfaForm` puts both packets together as a viewer does, as far as reading and filling need
it: a named subform or field takes the next data element of its name, one with
``bind match="none"`` or without a name is transparent, and a repeated subform has one row per
data element. The form's scripts do not run. Filling changes the data packet alone, appended to
the file, so everything else (rights for Adobe Reader included) stays as the author left it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from lxml import etree

_XFA_DATA = "http://www.xfa.org/schema/xfa-data/1.0/"
# /P bits (PDF 32000-1, table 22): change contents, change annotations and fill, fill form fields.
_FILL_PERMISSIONS = 1 << 3 | 1 << 5 | 1 << 8
_POINTS = {"pt": 1.0, "in": 72.0, "mm": 72 / 25.4, "cm": 72 / 2.54}
# Boxes whose tops lie this close stand in one line: labels and inputs are rarely flush.
_LINE_PT = 7.0
_TYPES = {
    "textEdit": "text",
    "passwordEdit": "text",
    "numericEdit": "number",
    "dateTimeEdit": "date",
    "checkButton": "checkbox",
    "choiceList": "choice",
    "imageEdit": "image",
    "signature": "signature",
    "barcode": "barcode",
}
FILLABLE = {"text", "number", "date", "checkbox", "choice", "radio"}


class XfaError(ValueError):
    """The form cannot be read or filled; the message is meant for the user."""


class NotAllowed(ValueError):
    """A field does not take the value; ``allowed`` says what it takes."""

    def __init__(self, *allowed: Any) -> None:
        super().__init__(allowed)
        self.allowed = list(allowed)


@dataclass
class _Group:
    """A place in the data: an element, or where one belongs that is not there yet."""

    path: str
    name: str = ""
    parent: _Group | None = None
    node: Any = None

    def element(self) -> Any:
        if self.node is None:
            assert self.parent is not None
            self.node = etree.SubElement(self.parent.element(), self.name)
        return self.node


@dataclass
class XfaField:
    """One value the form asks for."""

    field_id: str
    type: str
    label: str
    value: str | None
    options: list[dict[str, str]] = field(default_factory=list)
    any_text: bool = True  # a choice that takes free text as well
    max_chars: int | None = None
    date_format: str | None = None  # the bind picture, where it is not ISO
    read_only: bool = False
    hidden: bool = False
    calculated: bool = False
    new_row: bool = False
    place: _Group = field(default_factory=lambda: _Group(""), repr=False)

    def describe(self) -> dict[str, Any]:
        """The field as ``field-info --json`` reports it."""
        info: dict[str, Any] = {
            "field_id": self.field_id,
            "type": self.type,
            "label": self.label,
            "value": self.value,
        }
        if self.type == "checkbox":
            info["checked_value"], info["unchecked_value"] = (o["value"] for o in self.options)
        elif self.type == "radio":
            info["radio_options"] = self.options
        elif self.type == "choice":
            info["choice_options"] = self.options
            info["any_text"] = self.any_text
        if self.max_chars is not None:
            info["max_chars"] = self.max_chars
        for flag in ("read_only", "hidden", "calculated", "new_row"):
            if getattr(self, flag):
                info[flag] = True
        return info

    def line(self) -> str:
        """One field of the printed form: id, value, label and what can be filled in."""
        notes: list[str] = []
        if self.type == "checkbox":
            notes.append(f'checkbox, on "{self.options[0]["value"]}"')
        elif self.type != "text":
            notes.append(self.type)
        notes += [
            text
            for flag, text in (
                (self.read_only, "read-only"),
                (self.calculated, "calculated by the form"),
                (self.new_row, "not on the form yet, filling adds it"),
            )
            if flag
        ]
        line = f'[FORM]  "{self.field_id}": {_quoted(self.value)}'
        line += f"  {self.label}" if self.label else ""
        line += f"  ({'; '.join(notes)})" if notes else ""
        if self.type in {"radio", "choice"}:
            line += "".join(f'\n    "{o["value"]}" = {o["label"]}' for o in self.options)
        return line


@dataclass
class _Rows:
    count: int
    maximum: int  # -1: no limit
    parent: _Group
    name: str


class XfaForm:
    """The merged form: ``fields`` by id, and ``lines``, the form as text when it was loaded.

    :meth:`set` changes the data in memory, :func:`write_form` saves them.
    """

    def __init__(self, packets: dict[str, bytes]) -> None:
        self._template = _parse(packets["template"])
        self._datasets = _parse(packets.get("datasets") or _EMPTY_DATASETS)
        self._data = self._datasets.find(f"{{{_XFA_DATA}}}data")
        if self._data is None:
            self._data = etree.SubElement(self._datasets, f"{{{_XFA_DATA}}}data")
        self._merge()

    def _merge(self) -> None:
        self.fields: dict[str, XfaField] = {}
        self.lines: list[str] = []
        self.rows: dict[str, _Rows] = {}
        self._taken: Counter[tuple[Any, str]] = Counter()
        self._by_node: dict[Any, str] = {}
        root = next(iter(_children(self._template, "subform")), None)
        if root is None:
            raise XfaError("the XFA template holds no form")
        name = root.get("name")
        top = _Group("", node=self._data)
        if name and _match(root) != "none":
            found = [e for e in self._data if _tag(e) == name]
            top = _Group("", name, top, found[0] if found else None)
        self._contents(root, top, _Flags().inside(root))

    # --- reading -------------------------------------------------------------------------

    def _contents(self, container: Any, group: _Group, flags: _Flags) -> None:
        for element in _in_reading_order(container):
            kind = _tag(element)
            if kind == "draw":
                if (text := _printed(element)) and not flags.inside(element).hidden:
                    self.lines.append(text)
            elif kind == "field":
                self._field(element, group, flags.inside(element))
            elif kind == "exclGroup" and element.get("name") and _match(element) != "none":
                self._radio(element, group, flags.inside(element))
            elif kind == "subform" and element.get("name") and _match(element) != "none":
                self._subform(element, group, flags.inside(element))
            else:
                self._contents(element, group, flags.inside(element))

    def _subform(self, element: Any, group: _Group, flags: _Flags) -> None:
        name = element.get("name")
        minimum, maximum = _occurs(element)
        first = self._taken[(group.node, name)] if group.node is not None else 0
        nodes = [] if group.node is None else [e for e in group.node if _tag(e) == name][first:]
        if maximum >= 0:
            nodes = nodes[:maximum]
        if group.node is not None:
            self._taken[(group.node, name)] += max(len(nodes), 1)
        repeats = maximum != 1
        for index, node in enumerate(nodes or [None], start=first):
            path = f"{group.path}{name}{f'[{index}]' if repeats or index else ''}/"
            row = flags.of_new_row() if node is None and minimum == 0 else flags
            self._contents(element, _Group(path, name, group, node), row)
        if repeats:
            self.rows[f"{group.path}{name}"] = _Rows(first + len(nodes), maximum, group, name)
            if nodes and not flags.hidden and (maximum < 0 or len(nodes) < maximum):
                following = f"{group.path}{name}[{first + len(nodes)}]/"
                self.lines.append(f'[ROWS]  a value for "{following}..." adds the next row')

    def _place(self, element: Any, group: _Group) -> _Group:
        """Where the value of a field lies: its own next element, or the shared one."""
        name = element.get("name")
        if _match(element) == "global":
            node = next((e for e in self._data.iter() if _tag(e) == name), None)
            if node is not None and node in self._by_node:
                return _Group(self._by_node[node], name, group, node)
            if node is not None:
                return _Group(name, name, group, node)
        first = self._taken[(group.node, name)] if group.node is not None else 0
        nodes = [] if group.node is None else [e for e in group.node if _tag(e) == name][first:]
        if group.node is not None:
            self._taken[(group.node, name)] += 1
        path = f"{group.path}{name}{f'[{first}]' if first else ''}"
        return _Group(path, name, group, nodes[0] if nodes else None)

    def _add(self, element: Any, place: _Group, flags: _Flags, **details: Any) -> None:
        if place.node is not None:
            self._by_node[place.node] = place.path
        found = XfaField(
            field_id=place.path,
            value=_default(element) if place.node is None else _text(place.node),
            read_only=flags.read_only,
            hidden=flags.hidden,
            calculated=any(_children(c, "script") for c in _children(element, "calculate")),
            new_row=flags.new_row,
            place=place,
            **details,
        )
        # A field printed several times (match="global") is one value: the first place that takes
        # input describes it.
        known = self.fields.get(place.path)
        if known is None or (
            (known.read_only or known.hidden) and not (found.read_only or found.hidden)
        ):
            self.fields[place.path] = found
        if not flags.hidden:
            self.lines.append(found.line())

    def _field(self, element: Any, group: _Group, flags: _Flags) -> None:
        kind = _TYPES.get(_widget(element))
        if kind is None or not element.get("name") or _match(element) == "none":
            return
        details: dict[str, Any] = {"type": kind, "label": _label(element)}
        if kind == "checkbox":
            on, off = ([*(_items(element) or ["1", "0"]), ""])[:2]
            details["options"] = [{"value": on, "label": "on"}, {"value": off, "label": "off"}]
        elif kind == "choice":
            details["options"], details["any_text"] = _choices(element)
        elif kind == "text":
            details["max_chars"] = _max_chars(element)
        elif kind == "date":
            details["date_format"] = _date_format(element)
        self._add(element, self._place(element, group), flags, **details)

    def _radio(self, element: Any, group: _Group, flags: _Flags) -> None:
        options = [
            {"value": (_items(button) or ["1"])[0], "label": _label(button)}
            for button in _in_reading_order(element)
            if _tag(button) == "field"
        ]
        place = self._place(element, group)
        self._add(element, place, flags, type="radio", label=_label(element), options=options)

    def values(self) -> list[dict[str, Any]]:
        """Every visible field with its value, as ``read`` and ``info`` report AcroForm fields."""
        return [_value(found) for found in self.fields.values() if not found.hidden]

    def value(self, field_id: str) -> dict[str, Any] | None:
        """One field with its value, a hidden one too; ``None`` for an unknown id."""
        found = self.fields.get(field_id)
        return None if found is None else _value(found)

    # --- filling -------------------------------------------------------------------------

    def set(self, field_id: str, value: object) -> None:
        """Put a value into the data (``KeyError`` for an unknown field, or :class:`NotAllowed`)."""
        found = self._find(field_id)
        text = _stored(found, value)
        new = found.place.node is None
        element = found.place.element()
        for child in list(element):
            element.remove(child)
        element.text = text
        if new:  # another field may share it
            self._merge()
        else:
            found.value = _text(element)

    def _find(self, field_id: str) -> XfaField:
        """The field; the next row of a repeated group is added when the id names it."""
        while field_id not in self.fields:
            for path, rows in self.rows.items():
                full = 0 <= rows.maximum <= rows.count
                if field_id.startswith(f"{path}[{rows.count}]/") and rows.count and not full:
                    etree.SubElement(rows.parent.element(), rows.name)
                    break
            else:
                raise KeyError(field_id)
            self._merge()
        return self.fields[field_id]

    def datasets(self) -> bytes:
        """The data packet as it is written into the file."""
        data: bytes = etree.tostring(self._datasets, encoding="utf-8")
        return data


@dataclass(frozen=True)
class _Flags:
    """What a container passes on to everything in it."""

    read_only: bool = False
    hidden: bool = False
    new_row: bool = False

    def inside(self, element: Any) -> _Flags:
        return _Flags(
            self.read_only or element.get("access", "open") != "open",
            self.hidden or element.get("presence", "visible") != "visible",
            self.new_row,
        )

    def of_new_row(self) -> _Flags:
        return _Flags(self.read_only, self.hidden, True)


# --- the file ----------------------------------------------------------------------------------


def load_form(file: str | Path) -> XfaForm | None:
    """The dynamic XFA form of ``file``, or ``None`` when the file is none.

    A form that carries AcroForm fields beside its XFA is none (they are on its pages), and
    neither is one whose XFA asks for nothing.
    """
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(file))
        if reader.is_encrypted and not reader.decrypt(""):
            return None
        root: Any = reader.trailer["/Root"].get_object()
        acroform = root.get("/AcroForm")
        acroform = acroform.get_object() if acroform is not None else {}
        fields = acroform.get("/Fields")
        if not acroform.get("/XFA") or (fields is not None and fields.get_object()):
            return None
        packets = {name: bytes(content) for name, content in (reader.xfa or {}).items()}
        form = XfaForm(packets) if packets.get("template") else None
    except Exception:
        return None  # what cannot be read as such a form is left to the command's own handling
    return form if form is not None and form.fields else None


def write_form(file: str | Path, form: XfaForm, output: str | Path) -> None:
    """Save ``file`` with the form's data to ``output``, as an update appended to its bytes."""
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.pdf_utils.misc import PdfError

    try:
        with open(file, "rb") as source:
            writer = IncrementalPdfFileWriter(source, strict=False)
            _put_data(writer, form.datasets())
            with open(output, "wb") as target:
                writer.write(target)
    except PdfError as exc:
        raise XfaError(f"the PDF cannot be updated: {exc}") from exc


def _put_data(writer: Any, datasets: bytes) -> None:
    if writer.prev.encrypted:
        encryption = writer.prev.trailer["/Encrypt"].get_object()
        if not int(encryption.get("/P", 0)) & _FILL_PERMISSIONS:
            raise XfaError("the author of this PDF does not permit filling it")
        writer.encrypt("")
    xfa = writer.root["/AcroForm"]["/XFA"]
    names = [str(xfa[index]) for index in range(0, len(xfa), 2)]  # iterating decrypts nothing
    if "datasets" not in names:
        raise XfaError("the form has no data packet to fill")
    packet = xfa.raw_get(2 * names.index("datasets") + 1)
    stream = packet.get_object()
    stream._data, stream._encoded_data = datasets, None
    writer.mark_update(packet.reference)


# --- the template ------------------------------------------------------------------------------

_EMPTY_DATASETS = f'<xfa:datasets xmlns:xfa="{_XFA_DATA}"><xfa:data/></xfa:datasets>'.encode()


def _parse(packet: bytes) -> Any:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        return etree.fromstring(packet, parser)
    except etree.XMLSyntaxError as exc:
        raise XfaError(f"the XFA packet is not well-formed XML: {exc}") from exc


def _tag(element: Any) -> str:
    """The local name; empty for comments and processing instructions."""
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def _children(element: Any, name: str) -> list[Any]:
    return [child for child in element if _tag(child) == name]


def _match(element: Any) -> str:
    return next((bind.get("match", "once") for bind in _children(element, "bind")), "once")


def _occurs(element: Any) -> tuple[int, int]:
    occur = next(iter(_children(element, "occur")), None)
    if occur is None:
        return 1, 1
    minimum = int(occur.get("min", "1"))
    return minimum, int(occur.get("max", str(max(minimum, 1))))


def _widget(element: Any) -> str:
    for ui in _children(element, "ui"):
        for child in ui:
            if (tag := _tag(child)) not in {"", "picture", "extras"}:
                return tag
    return "textEdit"


def _in_reading_order(container: Any) -> list[Any]:
    """What a container prints; boxes placed by coordinates from top to bottom, line by line."""
    shown = {"draw", "field", "exclGroup", "subform", "subformSet", "area"}
    elements = [child for child in container if _tag(child) in shown]
    if container.get("layout", "position") != "position" or _tag(container) == "subformSet":
        return elements
    ordered: list[Any] = []
    line: list[Any] = []
    for element in sorted(elements, key=lambda e: _points(e.get("y"))):
        if line and _points(element.get("y")) - _points(line[0].get("y")) > _LINE_PT:
            ordered += sorted(line, key=lambda e: _points(e.get("x")))
            line = []
        line.append(element)
    return ordered + sorted(line, key=lambda e: _points(e.get("x")))


def _points(measure: str | None) -> float:
    found = re.fullmatch(r"\s*(-?[\d.]+)\s*(pt|in|mm|cm)?\s*", measure or "")
    return float(found[1]) * _POINTS[found[2] or "in"] if found else 0.0


def _printed(element: Any) -> str:
    """The static text of a draw, a caption or a field's default."""
    texts: list[str] = []
    for value in _children(element, "value"):
        for content in value:
            if _tag(content) == "exData":
                texts.append(_rich_text(content))
            elif _tag(content) not in {"", "image", "line", "rectangle", "arc"}:
                texts.append((content.text or "").strip())
    return "\n".join(text for text in texts if text)


def _rich_text(element: Any) -> str:
    """XHTML as plain text, one line per paragraph, list item and forced break."""
    parts: list[str] = []

    def walk(node: Any) -> None:
        if _tag(node) in {"p", "li", "br"}:
            parts.append("\n")
        if _tag(node):
            parts.append(re.sub(r"\s+", " ", node.text or ""))
            for child in node:
                walk(child)
                parts.append(re.sub(r"\s+", " ", child.tail or ""))

    walk(element)
    lines = (re.sub(r" +", " ", line).strip() for line in "".join(parts).split("\n"))
    return "\n".join(line for line in lines if line)


def _label(element: Any) -> str:
    """The caption, else the tool tip a viewer shows for the field."""
    for caption in _children(element, "caption"):
        if text := _printed(caption):
            return " ".join(text.split())
    for assist in _children(element, "assist"):
        for tag in ("toolTip", "speak"):
            for tip in _children(assist, tag):
                if text := " ".join((tip.text or "").split()):
                    return text
    return ""


def _items(element: Any) -> list[str]:
    """The values a check box or an option stores: on, off."""
    return [
        "" if item.text is None else item.text
        for items in _children(element, "items")[:1]
        for item in items
        if _tag(item)
    ]


def _choices(element: Any) -> tuple[list[dict[str, str]], bool]:
    """The options with what is stored for each, and whether free text is taken as well."""
    lists = [
        (items.get("save") == "1", [(item.text or "").strip() for item in items if _tag(item)])
        for items in _children(element, "items")
    ]
    shown = next((values for save, values in lists if not save), lists[0][1] if lists else [])
    stored = next((values for save, values in lists if save), shown)
    if len(stored) != len(shown):
        stored = shown
    edit = next(e for ui in _children(element, "ui") for e in _children(ui, "choiceList"))
    options = [{"value": v, "label": s} for v, s in zip(stored, shown, strict=True)]
    # An empty list is filled by a script that does not run here.
    return options, edit.get("textEntry") == "1" or not options


def _max_chars(element: Any) -> int | None:
    for value in _children(element, "value"):
        for content in value:
            if (limit := int(content.get("maxChars") or 0)) > 0:
                return limit
    return None


def _date_format(element: Any) -> str | None:
    """``strftime`` format of the bind picture; ``None`` for the neutral ISO notation."""
    for bind in _children(element, "bind"):
        for picture in _children(bind, "picture"):
            found = re.fullmatch(r"(?:date(?:\([^)]*\))?\{)?([DMY.\-/ ]+)\}?", picture.text or "")
            if found:
                pattern = re.sub("Y{4}", "%Y", found[1])
                return pattern.replace("DD", "%d").replace("MM", "%m")
    return None


def _default(element: Any) -> str | None:
    return _printed(element) or None


def _text(node: Any) -> str | None:
    text = "".join(node.itertext())
    return text if text.strip() else None


# --- values ------------------------------------------------------------------------------------


def _stored(found: XfaField, value: object) -> str:
    """The value as the data hold it."""
    if found.type not in FILLABLE:
        raise NotAllowed()
    if value is None or value == "":
        return ""
    if found.type == "checkbox":
        on, off = (option["value"] for option in found.options)
        if isinstance(value, bool):
            return on if value else off
        if value in (on, off):
            return str(value)
        raise NotAllowed(True, False, on, off)
    if found.type in {"radio", "choice"}:
        for option in found.options:
            if value == option["value"]:
                return option["value"]
        labelled = [o["value"] for o in found.options if value == o["label"]]
        if len(labelled) == 1:
            return labelled[0]
        if found.type == "choice" and found.any_text and isinstance(value, str):
            return value
        raise NotAllowed(*(option["value"] for option in found.options))
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise NotAllowed(_EXPECTED[found.type])
    text = str(value)
    if found.type == "number":
        return _number(text)
    if found.type == "date":
        return _date(text, found.date_format)
    if not _XML_TEXT.fullmatch(text):
        raise NotAllowed("text without control characters")
    if found.max_chars is not None and len(text) > found.max_chars:
        raise NotAllowed(f"at most {found.max_chars} characters")
    return text


_EXPECTED = {
    "text": "text",
    "number": "a number with a point as decimal mark, no thousands separator: 1234.5",
    "date": "a date as 2026-12-31 or 31.12.2026",
}
_XML_TEXT = re.compile(r"[\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]*")


def _number(text: str) -> str:
    try:
        number = Decimal(text) if re.fullmatch(r"-?[\d.]+(e[-+]?\d+)?", text) else None
    except InvalidOperation:
        number = None
    if number is None:
        raise NotAllowed(_EXPECTED["number"])
    return f"{number:f}"


def _date(text: str, date_format: str | None) -> str:
    found = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", text)
    parts = found.groups() if found else None
    if parts is None and (found := re.fullmatch(r"(\d\d?)\.(\d\d?)\.(\d{4})", text)):
        parts = found.groups()[::-1]
    try:
        day = date(*(int(part) for part in parts or ()))
    except (TypeError, ValueError):
        raise NotAllowed(_EXPECTED["date"]) from None
    return day.strftime(date_format) if date_format else day.isoformat()


def _value(found: XfaField) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "field_id": found.field_id,
        "value": found.value,
        "type": found.type,
        "page": None,
    }
    if found.type == "checkbox":
        entry["checked"] = None if found.value is None else found.value == found.options[0]["value"]
    return entry


def _quoted(value: str | None) -> str:
    return f'"{value or ""}"'
