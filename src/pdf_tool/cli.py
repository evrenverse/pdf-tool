"""pdf-tool CLI — Safe PDF reading, filling, and signing for AI agents."""

import logging

import typer

# pypdf lists every harmless flaw of a file (dozens of lines per call for some forms); what stops
# a command is an error message of its own.
logging.getLogger("pypdf").setLevel(logging.ERROR)

app = typer.Typer(
    name="pdf-tool",
    help="Safe PDF reading, filling, and signing for AI agents.",
    no_args_is_help=True,
    rich_markup_mode=None,  # Rich drops "[x0,y0,x1,y1]" from a help text as a style
)


@app.callback(invoke_without_command=True)
def main(
    version: bool = typer.Option(False, "--version", "-v", help="Show version and exit."),
) -> None:
    if version:
        from pdf_tool import __version__

        typer.echo(f"pdf-tool {__version__}")
        raise typer.Exit()


# --- Register subcommands ---

from pdf_tool.commands.info import info as info_cmd  # noqa: E402

app.command(name="info")(info_cmd)

from pdf_tool.commands.read import read as read_cmd  # noqa: E402

app.command(name="read")(read_cmd)

from pdf_tool.commands.find import find as find_cmd  # noqa: E402

app.command(name="find")(find_cmd)

from pdf_tool.commands.field_info import field_info as field_info_cmd  # noqa: E402

app.command(name="field-info")(field_info_cmd)

from pdf_tool.commands.fill import fill as fill_cmd  # noqa: E402

app.command(name="fill")(fill_cmd)

from pdf_tool.commands.write import write as write_cmd  # noqa: E402

app.command(name="write")(write_cmd)

from pdf_tool.commands.sign import sign as sign_cmd  # noqa: E402

app.command(name="sign")(sign_cmd)

from pdf_tool.commands.batch import batch as batch_cmd  # noqa: E402

app.command(name="batch")(batch_cmd)

from pdf_tool.commands.merge import merge as merge_cmd  # noqa: E402

app.command(name="merge")(merge_cmd)

from pdf_tool.commands.split import split as split_cmd  # noqa: E402

app.command(name="split")(split_cmd)

from pdf_tool.commands.create import create as create_cmd  # noqa: E402

app.command(name="create")(create_cmd)

from pdf_tool.commands.system import capabilities as capabilities_cmd  # noqa: E402
from pdf_tool.commands.system import doctor as doctor_cmd  # noqa: E402
from pdf_tool.commands.system import schema as schema_cmd  # noqa: E402
from pdf_tool.commands.system import version as version_cmd  # noqa: E402

app.command(name="capabilities")(capabilities_cmd)
app.command(name="doctor")(doctor_cmd)
app.command(name="schema")(schema_cmd)
app.command(name="version")(version_cmd)
