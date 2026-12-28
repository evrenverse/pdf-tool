<p align="center">
  <img src="assets/social-preview.png" alt="pdf-tool — agent-friendly PDF automation" width="100%">
</p>

# pdf-tool

[![CI](https://github.com/evrenverse/pdf-tool/actions/workflows/ci.yml/badge.svg)](https://github.com/evrenverse/pdf-tool/actions/workflows/ci.yml)
[![CodeQL](https://github.com/evrenverse/pdf-tool/actions/workflows/codeql.yml/badge.svg)](https://github.com/evrenverse/pdf-tool/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/evrenverse/pdf-tool/badge)](https://scorecard.dev/viewer/?uri=github.com/evrenverse/pdf-tool)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An agent-friendly CLI for inspecting, creating, filling, editing, splitting,
merging, and signing PDF files. Commands favor bounded reads, structured JSON,
useful exit codes, upfront validation, and atomic writes.

The repository is also a skills-only Codex plugin. Its portable Agent Skill is
under [`skills/pdf-tool`](skills/pdf-tool).

## Why agent-native

This is not a thin wrapper branded for AI. The executable exposes a versioned,
machine-readable contract; keeps page and field reads bounded; separates JSON
stdout from diagnostics; limits document and batch input; publishes mutations
atomically; and ships a synthetic locate-edit-verify eval that drives the real
CLI. An agent can discover capabilities without opening a user document:

```bash
pdf-tool capabilities --json
pdf-tool doctor --json
pdf-tool schema batch
pdf-tool version --json
```

## Give this repository to an agent

Copy this prompt:

> Inspect https://github.com/evrenverse/pdf-tool and follow `AGENTS.md`.
> Install `pdf-tool`, verify it with `pdf-tool --version`, install the bundled
> `pdf-tool` skill for this project, then use the CLI instead of writing a
> one-off PDF script.

## Install

With [uv](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/evrenverse/pdf-tool
pdf-tool --version
```

This tool is not published to PyPI. Install it from the repository, or from
a wheel attached to a [release](https://github.com/evrenverse/pdf-tool/releases).

From a clone:

```bash
uv sync --all-groups --locked
uv run pdf-tool --version
uv run pytest
```

Python 3.12 or newer is required.

Rendering pages into a directory with `read --image <directory>` additionally
requires Poppler (`pdftoppm`) on `PATH`. For example, install `poppler-utils` on
Debian/Ubuntu or `poppler` with Homebrew. Everything else works without Poppler,
including a single page with `read --page N --image page.png`.

## Install the Agent Skill

For a project-local Agent Skills installation:

```bash
mkdir -p .agents/skills
cp -R skills/pdf-tool .agents/skills/pdf-tool
```

Codex can also load the repository as a skills-only plugin because
`.codex-plugin/plugin.json` is included. Claude Code users can copy the same
folder to `.claude/skills/pdf-tool`.

## Quick start

```bash
# Discover document structure and fields
pdf-tool info form.pdf --json
pdf-tool field-info form.pdf --json

# Find text or fields without dumping every page
pdf-tool find form.pdf "Invoice total" --pages 0-3 --json

# Read plain text, words with their positions, or selected form values
pdf-tool read form.pdf --pages 0-3 --text
pdf-tool read form.pdf --pages 0,2,5 --json
pdf-tool read form.pdf --fields Company,Date,TermsAccepted --values-only

# Validate and fill an AcroForm
echo '{"Company":"Example LLC","TermsAccepted":true}' \
  | pdf-tool fill form.pdf - --validate-only --json
echo '{"Company":"Example LLC"}' | pdf-tool fill form.pdf - --output filled.pdf

# The same for a dynamic XFA form ("Please wait..." in most viewers)
pdf-tool read xfa.pdf
echo '{"Bidder/Name":"Example LLC","Item[1]/Text":"A second row"}' \
  | pdf-tool fill xfa.pdf - --output filled.pdf

# Overlay text, split, merge, or create a new document
echo '[{"page":0,"x":200,"y":150,"text":"Approved"}]' \
  | pdf-tool write form.pdf - --output approved.pdf
pdf-tool split form.pdf --pages 0-2,5 --output extract.pdf
pdf-tool merge a.pdf b.pdf --output merged.pdf
pdf-tool create output.pdf source.md
```

Commands:

| Command | Purpose |
| --- | --- |
| `info` | Show pages, dimensions, metadata, and form fields |
| `field-info` | Show field types, rectangles, and allowed values |
| `find` | Locate text and form fields |
| `read` | Extract text, tables, selected fields, or page images |
| `fill` | Validate and fill AcroForm fields and dynamic XFA forms |
| `write` | Add text overlays |
| `sign` | Add a visual and optional cryptographic signature |
| `batch` | Apply fill, overlay, and signature operations transactionally |
| `merge` | Merge PDFs |
| `split` | Split or extract page selections |
| `create` | Create a PDF with numbered pages from Markdown |
| `capabilities` | Print the versioned agent contract |
| `doctor` | Check runtime and optional dependencies |
| `schema` | List or print bundled JSON Schemas |
| `version` | Print tool and contract versions |

Run `pdf-tool <command> --help` for the complete syntax.

## Dynamic XFA forms

Some authorities publish forms made with Adobe LiveCycle that show "Please
wait..." in every viewer but Adobe Reader: the form is XML inside the PDF, and
the page is a placeholder. `info`, `field-info`, `read`, and `fill` work on that
XML. Field ids are paths (`Bidder/Name`); a value for the next row of a repeated
group (`Item[1]/Text`) adds the row. `fill` appends the new data to the file, so
its encryption and the usage rights for Adobe Reader stay as they are. So does
the state Adobe Reader saved with the form: what the author locked or hid, and
the rows of its tables.

The form's scripts do not run: totals the form calculates and fields it shows on
demand change when a person opens it in Adobe Reader. `read --image`,
`fill --flatten`, and the commands that work on pages refuse such a file.

## Signing without leaking a passphrase

Never put a certificate passphrase directly in command arguments or batch JSON.
Use a private file:

```bash
chmod 600 certificate-passphrase.txt
pdf-tool sign document.pdf \
  --signature signature.png \
  --certificate signer.p12 \
  --passphrase-file certificate-passphrase.txt \
  --page 0 \
  --position 350,650,150,50 \
  --output signed.pdf
```

For automation, provide `PDF_TOOL_CERT_PASSPHRASE` through the agent or CI
secret store. Use `--no-passphrase` only for a certificate that intentionally
has an empty passphrase.

## Overlay coordinates

`write` accepts an array:

```json
[
  {
    "page": 0,
    "x": 100,
    "y": 200,
    "text": "Value",
    "font": "Helvetica",
    "font_size": 11
  }
]
```

Pages are zero-indexed. Coordinates use a top-left origin by default. Add
`image_width` and `image_height` for rendered-image coordinates, or
`pdf_width` and `pdf_height` for bottom-left PDF coordinates; `batch` reads them
the same way. `y` is the text baseline. Rotated pages produce a warning because
viewer and media-box coordinates differ.

Overlay text uses the standard PDF fonts. They lack letters outside WinAnsi, such
as "ğ" or "ł"; text with one of those is written in an embedded font, as is every
document of `create`: the first of Liberation Sans, DejaVu Sans, and ReportLab's
Bitstream Vera that has all its letters. `PDF_TOOL_FONT_DIR` names a directory
with the font files if they are not installed. A letter none of them has is named
in a warning.

## Safe automation contract

- JSON goes to stdout; diagnostics go to stderr.
- Pages are zero-indexed across commands.
- Missing searches and all-missing field reads return exit code `1`.
- Mutating commands validate inputs before writing.
- Destination files are replaced atomically only after successful output.
- The tool has no telemetry and performs no runtime network requests.

PDF parsing and rendering libraries process complex, potentially hostile data.
For untrusted files, use operating-system sandboxing and least-privilege
filesystem access. See [SECURITY.md](SECURITY.md).

## Development

```bash
make install
make check
```

The quality gate includes formatting, linting, mypy, branch coverage, package
build, and the real CLI agent eval. CI additionally tests Python 3.12–3.14,
Linux with and without Poppler, known vulnerabilities, CodeQL, and dependency
changes.

## Project documentation

- [Architecture](docs/architecture.md)
- [Agent contract](docs/agent-contract.md)
- [Threat model](docs/threat-model.md)
- [Compatibility](docs/compatibility.md)
- [Release process](docs/release-process.md)
- [Contributing](CONTRIBUTING.md), [security](SECURITY.md), and
  [support](SUPPORT.md)

## License

[MIT](LICENSE)
