---
name: pdf-tool
description: Inspect, search, read, render, create, fill, overlay, merge, split, batch-edit, and sign PDF files with the pdf-tool CLI. Use when an agent must work with PDF text, pages, tables, AcroForm fields, dynamic XFA forms ("Please wait..."), coordinates, or signatures while keeping reads bounded, emitting JSON, validating operations, and verifying the result.
---

# PDF Tool

Use `pdf-tool` instead of writing a one-off PDF manipulation script.

## Prepare

1. If `command -v pdf-tool` finds nothing, run `uv tool install .` in a checkout
   of this repository, otherwise
   `uv tool install git+https://github.com/evrenverse/pdf-tool`.
2. Run `pdf-tool schema batch` before you write structured input; it describes
   the JSON of `batch`, `fill`, and `write`.
3. Work on a copy unless the user explicitly wants an in-place edit.
4. `read --image <directory>` needs Poppler. Run `pdf-tool doctor --json` before
   you use it; it shows whether Poppler is installed.

## Inspect before editing

1. Run `pdf-tool info <file>`, without `--json`: on a PDF without form fields the
   JSON also lists every word of the document with its position.
2. For forms, run `pdf-tool field-info <file> --json`.
3. Use `find`, `read --pages`, or `read --fields`; avoid dumping the complete
   document when a scoped read is enough. Read prose with `read --text`; without
   it, `read` prints one line per word with its position.
4. When `info` reports a dynamic XFA form, the pages are a placeholder. Read the
   whole form with `read <file>` and fill it with `fill`; nothing else works on it.

## Edit and verify

1. Use `fill --validate-only` before filling a form.
2. Prefer `batch` when fill, overlay, and signature operations belong in one
   transaction.
3. Never put a certificate passphrase in arguments or JSON. Use
   `--passphrase-file` or the `PDF_TOOL_CERT_PASSPHRASE` secret environment
   variable; `batch` reads only the variable.
4. Check the output: `read --fields` for form values, `find` for added text.
   After placing text or a signature, also render the page with
   `read <output> --page N --image page.png` and look at it: a signature image,
   overlapping text, or a value beside its box shows up nowhere else.
5. Report the output path and any font, rendering, or signature limitation.

Use zero-indexed page numbers. Without `--output`, `fill`, `write`, `sign`, and
`batch` overwrite the input file.

Read [references/cli.md](references/cli.md) when exact syntax, dependencies, or
exit behavior is needed.
