# Changelog

All notable changes are documented here. This project follows Semantic
Versioning and keeps an [Unreleased] section.

## [Unreleased]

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
- `fill` refuses a value a checkbox or radio group does not know. Only
  `--validate-only` did.
- `field-info` shows the label of a radio option and marks read-only fields;
  `fill` warns about them. `read` prints a list field as it is shown, not the
  value it exports, and the field's own value where an old copy differs.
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
