# Compatibility

| Area | Supported |
| --- | --- |
| Python | 3.12, 3.13, 3.14 |
| Operating systems | Linux |
| Document format | PDF files supported by the locked parser stack |
| Optional integration | Poppler for `read --image <directory>` |
| Package installation | Git checkout or release wheel through `uv tool` |

CI tests all supported Python minors on Linux, including a job without the
optional integration installed. The primary job installs Poppler and runs formatting, linting, mypy,
branch-coverage enforcement, the agent eval, package build, and metadata check.

Pages are always zero-based. Overlay coordinates default to a top-left origin;
PDF-space coordinates and rendered-image scaling are explicit. PDFs that open
only with a password, OCR, full complex-script font coverage, and preservation
of every proprietary extension are not promised.

Dynamic XFA forms are read and filled in their data, also when they are
encrypted with an empty user password and permit filling. Their pages are not
rendered and their scripts do not run. The saved state of such a form is read
and kept as long as its checksum fits, as in Adobe Reader. A form with AcroForm fields beside its
XFA is filled in those fields, and the XFA copy is dropped.
