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

Use bundled schemas instead of inferring structured input. The contract reports
hard input limits and whether each command mutates files.

## Inspect

```bash
pdf-tool info document.pdf --json
pdf-tool field-info form.pdf --json
pdf-tool find document.pdf "Invoice total" --pages 0-3 --json
pdf-tool read document.pdf --pages 0,2,5 --json
pdf-tool read form.pdf --fields Company,Date --values-only
```

`read --image` needs Poppler. Page numbers are zero-indexed.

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

A dynamic XFA form (`info` reports `form_type: "xfa"`) takes the same `fill`.
Its field ids are paths; the next row of a repeated group is added by naming it,
as the `[ROWS]` lines of `read` tell:

```bash
pdf-tool read xfa.pdf
echo '{"Bidder/Name": "Example LLC", "Item[1]/Text": "A second row"}' \
  | pdf-tool fill xfa.pdf - --output filled.pdf --json
```

`warnings` name fields that are read-only, hidden, or calculated by the form.

Mutating commands default to the input path when `--output` is omitted and use
atomic replacement.

## Create and sign

```bash
pdf-tool create output.pdf source.md
pdf-tool sign document.pdf --signature signature.png --page 0 \
  --position 350,650,150,50
pdf-tool sign document.pdf --signature signature.png --certificate signer.p12 \
  --passphrase-file private.txt --page 0 --position 350,650,150,50
```

`create` reads CommonMark with pipe tables: three heading sizes, emphasis, links,
nested lists, quotes, fenced code, and rules. Lines of one paragraph run
together; two spaces or a backslash at the end of a line break it, `<br>` does in
a table cell. Table columns follow their content, `---:` aligns a column to the
right, and the header row repeats on every page.

Do not pass secrets in command arguments or batch JSON.
