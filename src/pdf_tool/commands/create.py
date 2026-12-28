"""pdf-tool create command — generate a new PDF from Markdown content.

Renders CommonMark with pipe tables (headings, paragraphs, emphasis, links, nested
lists, quotes, code, rules) into a clean PDF with numbered pages via reportlab
Platypus, in an embedded font that has the letters of the text.
"""

import html
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from pdf_tool.fonts import embedded_font

if TYPE_CHECKING:
    from markdown_it.tree import SyntaxTreeNode
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Table


def _build_styles(base_font: str) -> dict:
    from reportlab.lib.styles import ParagraphStyle

    bold = f"{base_font}-Bold"

    def style(name: str, font: str, size: float, leading: float, before: float, after: float):
        return ParagraphStyle(
            name,
            fontName=font,
            fontSize=size,
            leading=leading,
            spaceBefore=before,
            spaceAfter=after,
            allowWidows=0,
            allowOrphans=0,
            bulletFontName=font,
            bulletFontSize=size,
        )

    return {
        "body": style("Body", base_font, 10.5, 15, 6, 8),
        "item": style("Item", base_font, 10.5, 15, 3, 3),
        "code": style("Code", "Courier", 9.5, 13, 6, 8),
        "cell": style("Cell", base_font, 10.5, 15, 0, 0),
        "head": style("Head", bold, 10.5, 15, 0, 0),
        "h1": style("H1", bold, 18, 22, 10, 10),
        "h2": style("H2", bold, 14, 18, 10, 6),
        "h3": style("H3", bold, 12, 15, 8, 4),
    }


def _inline(node: "SyntaxTreeNode") -> str:
    """The text of one block, its emphasis and line breaks as reportlab markup."""
    inner = "".join(_inline(child) for child in node.children)
    match node.type:
        case "inline":
            return inner
        case "strong":
            return f"<b>{inner}</b>"
        case "em":
            return f"<i>{inner}</i>"
        case "link":
            return f'<a href="{html.escape(str(node.attrs["href"]))}">{inner}</a>'
        case "code_inline":
            return f'<font face="Courier">{html.escape(node.content, quote=False)}</font>'
        case "softbreak":
            return " "
        case "hardbreak":
            return "<br/>"
    return re.sub(r"&lt;br\s*/?&gt;", "<br/>", html.escape(node.content, quote=False))


def _table(node: "SyntaxTreeNode", styles: dict, width: float) -> "Table":
    """A table as wide as the text, whose columns follow their content.

    Each column gets the width of its longest word and a share of the rest that grows with its
    text, so no word is broken. Where not even the words fit, the type gets smaller.
    """
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import Paragraph, Table

    padding = 10
    cells = [
        [("".join(map(_inline, c.children)), str(c.attrs.get("style", ""))) for c in row.children]
        for part in node.children
        for row in part.children
    ]

    def measure(markup: str, header: bool) -> tuple[float, float]:
        """The widths of the longest word and the longest line."""
        font = styles["head" if header or "<b>" in markup else "cell"]
        text = html.unescape(re.sub(r"<[^>]+>", "", markup.replace("<br/>", "\n")))
        word, line = (
            max((stringWidth(t, font.fontName, font.fontSize) for t in parts), default=0)
            for parts in (text.split(), text.split("\n"))
        )
        return min(word, width), min(line, width)

    sizes = [
        [measure(markup, not row) for row, (markup, _) in enumerate(column)]
        for column in zip(*cells, strict=True)
    ]
    words = [max(word for word, _ in column) + 1 for column in sizes]
    wishes = [max(line for _, line in column) + 2 for column in sizes]
    room = width - padding * len(words)
    scale = min(1, room / sum(words))
    if (spare := room - sum(wishes)) >= 0:
        widths = [wish + spare / len(wishes) + padding for wish in wishes]
    else:
        share = (room - scale * sum(words)) / (sum(wishes) - sum(words))
        widths = [
            scale * w + share * (wish - w) + padding for w, wish in zip(words, wishes, strict=True)
        ]

    # Smaller type is not readable; the longest words break then.
    size = max(scale, 0.6)

    def cell(markup: str, align: str, base: ParagraphStyle) -> Paragraph:
        style = ParagraphStyle(
            base.name,
            parent=base,
            fontSize=size * base.fontSize,
            leading=size * base.leading,
            alignment={"text-align:center": 1, "text-align:right": 2}.get(align, 0),
        )
        return Paragraph(markup, style)

    data = [[cell(*c, styles["cell" if i else "head"]) for c in row] for i, row in enumerate(cells)]
    heights = [
        max(p.wrap(w - padding, 0)[1] for p, w in zip(row, widths, strict=True)) for row in data
    ]
    return Table(
        data,
        colWidths=widths,
        repeatRows=1,
        # A row stays whole unless it is about as long as a page.
        splitInRow=int(max(heights) > 600),
        spaceBefore=6,
        spaceAfter=10,
        style=[
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f0f0")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), padding / 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), padding / 2),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ],
    )


def _flowables(
    parent: "SyntaxTreeNode", styles: dict, width: float, indent: int = 0, bullet: str = ""
) -> list:
    """The blocks below ``parent``, indented; in a list item the first one gets the ``bullet``."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import CondPageBreak, HRFlowable, Paragraph, Preformatted

    # What has to fit below a heading, so that none ends a page: a smaller heading, some text.
    needs = {"h1": 150, "h2": 115, "h3": 75}
    base = styles["item" if bullet else "body"]
    text = ParagraphStyle("Text", parent=base, leftIndent=indent, bulletIndent=max(indent - 18, 0))
    flow: list = []
    for node in parent.children:
        match node.type:
            case "heading":
                name = min(node.tag, "h3")
                flow += [
                    CondPageBreak(needs[name]),
                    Paragraph(_inline(node.children[0]), styles[name]),
                ]
            case "paragraph":
                first = bullet if bullet and not flow else None
                flow.append(Paragraph(_inline(node.children[0]), text, bulletText=first))
            case "bullet_list":
                for item in node.children:
                    flow += _flowables(
                        item, styles, width, indent + 20, "\N{EN DASH}" if indent else "•"
                    )
            case "ordered_list":
                for number, item in enumerate(node.children, int(node.attrs.get("start", 1))):
                    flow += _flowables(item, styles, width, indent + 20, f"{number}.")
            case "blockquote":
                flow += _flowables(node, styles, width, indent + 16)
            case "table":
                table = _table(node, styles, width)
                if len(flow) > 1 and isinstance(flow[-2], CondPageBreak):
                    # The heading stays with the header and the first row.
                    table.wrap(width, 0)
                    rows = 45 + min(sum(table._rowHeights[:2]), 400)
                    flow[-2].height = max(flow[-2].height, rows)
                flow.append(table)
            case "fence":
                flow.append(Preformatted(node.content.rstrip(), styles["code"]))
            case "hr":
                rule = HRFlowable("100%", 0.6, color=colors.grey, spaceBefore=8, spaceAfter=8)
                flow.append(rule)
        if not indent and node.type.endswith("_list"):
            flow[-1].spaceAfter = 8
    return flow


def _numbered_canvas(font: str, right: float) -> type["Canvas"]:
    """A canvas that prints "2 / 5" below each page of a document with several."""
    from reportlab.pdfgen.canvas import Canvas

    class NumberedCanvas(Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._finished: list[dict] = []

        def showPage(self):
            self._finished.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            for number, page in enumerate(finished := self._finished, 1):
                self.__dict__.update(page)
                if len(finished) > 1:
                    self.setFont(font, 8.5)
                    self.drawRightString(right, 34, f"{number} / {len(finished)}")
                super().showPage()
            super().save()

    return NumberedCanvas


def create(
    output: Annotated[Path, typer.Argument(help="Output PDF path.")],
    source: Annotated[str, typer.Argument(help="Markdown source file, or '-' for stdin.")] = "-",
    title: Annotated[str | None, typer.Option("--title", help="PDF title metadata.")] = None,
    page_size: Annotated[str, typer.Option("--page-size", help="Page size: a4 or letter.")] = "a4",
) -> None:
    """Create a new PDF from Markdown content with an embedded font.

    Reads CommonMark with pipe tables: three heading sizes, emphasis, links,
    nested lists, quotes, fenced code and rules. An image is replaced by its
    alternative text; strikethrough and task lists stay as typed, and footnotes
    are not supported.
    """
    from pdf_tool.commands.common import read_utf8

    if source == "-":
        md = sys.stdin.read()
    else:
        src_path = Path(source)
        if not src_path.exists():
            typer.echo(f"Error: source file not found: {source}", err=True)
            raise typer.Exit(code=1)
        md = read_utf8(src_path, "source file")

    if not md.strip():
        typer.echo("Error: source content is empty", err=True)
        raise typer.Exit(code=1)

    from markdown_it import MarkdownIt
    from markdown_it.tree import SyntaxTreeNode
    from reportlab.lib.pagesizes import A4, LETTER
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate

    from pdf_tool.commands.common import atomic_output

    pagesize = LETTER if page_size.lower() == "letter" else A4
    base_font, missing = embedded_font(md)
    if missing:
        typer.echo(f"Warning: no installed font has {''.join(sorted(missing)[:20])}", err=True)
    # No heading by underlining and no code by indenting: both happen by accident.
    parser = MarkdownIt("commonmark", {"html": False}).enable("table").disable(["lheading", "code"])
    with atomic_output(output) as temporary:
        doc = SimpleDocTemplate(
            str(temporary),
            pagesize=pagesize,
            title=title or output.stem,
            leftMargin=2 * cm,
            rightMargin=2 * cm,
            topMargin=2 * cm,
            bottomMargin=2 * cm,
        )
        tree = SyntaxTreeNode(parser.parse(md))
        # The frame keeps 6 pt free on each side.
        flowables = _flowables(tree, _build_styles(base_font), doc.width - 12)
        n_blocks = len(flowables)  # doc.build() drains the story list, so count first.
        canvas = _numbered_canvas(base_font, pagesize[0] - doc.rightMargin - 6)
        doc.build(flowables, canvasmaker=canvas)

        from pypdf import PdfReader

        pages = len(PdfReader(str(temporary)).pages)
    typer.echo(
        f"Created: {output.name} ({pages} page{'s' if pages != 1 else ''}, "
        f"{n_blocks} blocks, font={base_font})"
    )
