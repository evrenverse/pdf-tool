# Changelog

All notable changes are documented here. This project follows Semantic
Versioning and keeps an [Unreleased] section.

## [Unreleased]

- `batch` warns when it places text on a rotated page, as `write` does.
- `read --text` prints the plain text of each page without positions, for the
  same pages as the rest of `read`. With `--json` each page has its text under
  `text`. Values of form fields and the hint for a scanned page stay.
- `batch` places text at `pdf_width`/`pdf_height` and `image_width`/
  `image_height` coordinates where `write` does. It accepted them and counted
  from the top left corner all the same.
- `--help` shows the whole description of a command, and `read --help` the shape
  of the boxes that `--overlay` takes. The help no longer has colors and frames.
- A file with harmless flaws no longer prints a line per flaw on stderr with every
  command ("Ignoring wrong pointing object").
- `info`, `field-info`, `read`, and `fill` work on dynamic XFA forms, the ones
  that print "Please wait..." outside Adobe Reader. `read` prints the whole form
  with its fields, `fill` changes its data, adds rows of repeated groups, and
  appends to the file, so encryption and usage rights stay. What Adobe Reader
  saved beside the data (locked fields, hidden parts, rows only it can tell
  apart) is read too, and it stays valid after filling: Adobe Reader drops it
  when its checksum does not fit the data. The commands that need pages say so
  instead of working on the placeholder.
- An encrypted PDF that opens without a password, as many authorities publish
  their forms, works in every command. `info`, `field-info`, `read`, `find`,
  `split`, and `merge` refused it, while `fill` and `write` took it. One that
  asks for a password gets the same clear error everywhere.
- `fill` and `batch` draw the filled values into the file instead of leaving
  that to the viewer, and drop the XFA copy of a form made with Adobe
  LiveCycle: Adobe Reader showed its old, empty data.
- `fill` and `batch` take a nested field under the name `field-info` reports
  (`Bidder.Name`). They knew it by its last part only (`Name`), so the reported
  name was refused, and two fields with one last part could not be told apart.
- `fill` and `batch` tick the option that was named. The index of a radio option
  was counted along the page, while `field-info` lists the options in the order
  of the field, so a value could tick another option without an error. Several
  checkboxes that share one field name are one radio group, as viewers treat
  them. A checkbox printed twice keeps both boxes in step, and one inside a
  nested field is found.
- `fill` and `batch` tick option "1" of a radio group for the number `1` too. It
  was taken for the index, so a group with the options 1, 2 and 3 got "2" without
  a warning. A number is an index only where no option is called by a number.
- `fill` and `batch` draw every value. One set to the right or centred, as prices
  often are, one written in cells, and one with letters the form's font lacks
  ("ğ", "ł") was stored but not drawn, so a viewer could show an empty field, or
  the name without that letter. Such a text now stands in an embedded font.
- `fill` and `batch` warn when a text is too long for its field, so its end is cut
  off on the page.
- `fill` and `batch` refuse a text longer than the form allows and say how long it
  may be; it ended in a traceback, and `--validate-only` had called it valid.
  `field-info` shows the limit as `max_length`.
- `fill` and `batch` show a hidden field that gets a value, as the form's own
  script does once a box is ticked or a sum is not zero. `field-info` marks it
  with `hidden`.
- `fill` refuses a value a checkbox or radio group does not know. Only
  `--validate-only` did.
- `field-info` shows the label of a radio option and marks read-only fields;
  `fill` warns about them. `read` prints a list field as it is shown, not the
  value it exports, and the field's own value where an old copy differs.
- `create` lays documents out for readers. Table columns follow their content
  instead of sharing the width equally, so long words no longer break; the header
  row is bold and repeats on every page; a cell may be longer than a page. Pages
  of a longer document are numbered, no heading ends a page, a table row stays
  whole, and no blank page ends the document. The source is read by a CommonMark parser: nested lists,
  lines that continue an item, `####` headings, quotes, links, line breaks, and
  `\|` in a table cell came out as plain text or in the wrong place.
- `write` prints names with letters outside WinAnsi ("ğ", "ł") in an embedded
  font. It printed a box for each. `create` takes Liberation Sans, the usual look
  of a business letter, and another font when that one lacks a letter; an install
  without the slanted DejaVu faces fell back to a font with few letters.
- `fill` works with PyPDFForm 7. An install without the lock file took the
  current release, whose `fill()` no longer knows `flatten`, and every fill
  ended in an error. The next major version is excluded until it is tested.
- Raise the `pypdf` security floor to 7.2.0 and renew all locked packages.

## [0.1.0] - 2026-07-24

- Prepare the independent public release.
- Add an Agent Skill and Codex plugin manifest.
- Use a current, maintained PDF dependency stack.
- Accept certificate passphrases only through private files, environment
  secrets, or hidden interactive input.
- Use portable embedded fonts and atomic output for PDF creation.
- Add a versioned, machine-readable Agent Contract with capabilities, doctor,
  version, and bundled JSON Schema commands.
- Add explicit document and JSON/batch limits, property tests, mypy, branch
  coverage enforcement, and a real CLI locate-edit-verify eval.
- Add CI, CodeQL, dependency review, OpenSSF Scorecard, SBOMs, and provenance
  attestations with commit-pinned GitHub Actions.
- Add architecture, threat-model, compatibility, release, support, governance,
  and public-publishing documentation.

[Unreleased]: https://github.com/evrenverse/pdf-tool/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/evrenverse/pdf-tool/releases/tag/v0.1.0
