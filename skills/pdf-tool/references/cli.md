# CLI reference

Use `pdf-tool <command> --help` as the authoritative option reference.

## Agent discovery

```bash
pdf-tool capabilities --json
pdf-tool doctor --json
pdf-tool doctor --json --require poppler
pdf-tool schema
pdf-tool schema batch
pdf-tool version --json
```

`batch` is the only schema for input: its `fill` and `write` values are also what
the `fill` and `write` commands read. `capabilities` reports hard input limits
and whether each command mutates files.

## Inspect

```bash
pdf-tool info document.pdf
pdf-tool field-info form.pdf --json
pdf-tool find document.pdf "Invoice total" --pages 0-3 --json
pdf-tool read document.pdf --pages 0,2,5 --text
pdf-tool read document.pdf --page 0 --json
pdf-tool read form.pdf --fields Company,Date --values-only
```

`read --text` prints the text of each page without positions, the short form for
prose; with `--json` each page has its text under `text`. Without `--text`, `read`
lists every word with its position.

`read --image <directory>` needs Poppler. `read --page N --image page.png` does
not, and one pixel of its image is one PDF point. Page numbers are zero-indexed.

## Coordinates

`find`, `read`, `write`, and `sign` count PDF points from the top left corner.
In `write`, `y` is the text baseline. It lies about a fifth of the font size above
the bottom of a `bbox` from `find` (its fourth number): a value beside an 11 pt
label with the bottom 102 belongs at `y` 100.

`rect` in `field-info` is `[x0, y0, x1, y1]` from the bottom left corner. As
`sign --position` that is `x0, page height - y1, x1 - x0, y1 - y0`.

## Modify

```bash
pdf-tool fill form.pdf values.json --validate-only --json
pdf-tool fill form.pdf values.json --output filled.pdf --json
pdf-tool write document.pdf overlays.json --output annotated.pdf
pdf-tool batch form.pdf operations.json --output result.pdf --json
pdf-tool merge first.pdf second.pdf --output merged.pdf
pdf-tool split merged.pdf --pages 0-2,5 --output extract.pdf
```

A checkbox takes `true`, `false`, or its on/off value. A radio group takes the
value or label of an option. A number is the option called so (`1` ticks "1"); only
where no option is called by a number is it the index in `radio_options`. Any other
value is refused and nothing is written. `field-info` marks a
field the author locked as read-only. It reports checkboxes that belong together,
where ticking one clears the others, as one radio group:

```bash
pdf-tool field-info form.pdf
echo '{"Terms": true, "Payment": "Invoice"}' \
  | pdf-tool fill form.pdf - --output filled.pdf --json
```

A dynamic XFA form (`info` says so) takes the same `fill`.
Its field ids are paths; the next row of a repeated group is added by naming it,
as the `[ROWS]` lines of `read` tell:

```bash
pdf-tool read xfa.pdf
echo '{"Bidder/Name": "Example LLC", "Item[1]/Text": "A second row"}' \
  | pdf-tool fill xfa.pdf - --output filled.pdf --json
```

`warnings` name fields that are read-only, hidden, or calculated by the form.

Without `--output`, `fill`, `write`, `sign`, and `batch` overwrite the input
file. `merge` always needs `--output`; `split` needs `--pages` with `--output`,
or `--output-dir`. Every write is an atomic replacement.

## Create and sign

```bash
pdf-tool create output.pdf source.md
pdf-tool sign document.pdf --signature signature.png --page 0 \
  --position 350,650,150,50 --output signed.pdf
pdf-tool sign document.pdf --signature signature.png --certificate signer.p12 \
  --passphrase-file private.txt --page 0 --position 350,650,150,50 \
  --output signed.pdf
```

`create` reads CommonMark with pipe tables: three heading sizes, emphasis, links,
nested lists, quotes, fenced code, and rules. Lines of one paragraph run
together; two spaces or a backslash at the end of a line break it, `<br>` does in
a table cell. Table columns follow their content, `---:` aligns a column to the
right, and the header row repeats on every page. An image is replaced by its
alternative text; strikethrough and task lists stay as typed, and footnotes are
not supported.

Do not pass secrets in command arguments or batch JSON.

## Exit codes

- `0`: success.
- `1`: `find` matched nothing, none of the requested `--fields` exist,
  `fill --validate-only` found a problem, or the file, an option value, or an
  edit was rejected.
- `2`: unknown option or missing argument, input over a size limit, an unknown
  schema name, or a failed required `doctor` check.
