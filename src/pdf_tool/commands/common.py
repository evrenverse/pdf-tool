"""Shared helpers for pdf-tool commands.

- :func:`atomic_output` — crash-safe file writes (temp + os.replace)
- :func:`ensure_no_password` — clean error for a PDF that asks for a password
- :func:`ensure_page_content` — clean error for forms that have no pages to work on
- :func:`walk_field_chain` / :func:`resolve_inherited` — cycle-guarded
  AcroForm /Parent tree walks
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import typer

# Malformed PDFs can nest /Parent absurdly deep; cap as a backstop besides
# the visited-set cycle guard.
_MAX_PARENT_DEPTH = 64
MAX_INPUT_BYTES = 512 * 1024 * 1024
MAX_JSON_INPUT_BYTES = 10 * 1024 * 1024
MAX_BATCH_ITEMS = 10_000


def read_utf8(path: Path, kind: str) -> str:
    """Read a text file, exiting cleanly when its bytes are not UTF-8.

    A file saved in a legacy code page would otherwise surface a raw
    UnicodeDecodeError traceback instead of a diagnostic on stderr.
    """
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        typer.echo(f"Error: {kind} is not valid UTF-8: {path} ({e.reason})", err=True)
        raise typer.Exit(code=1)


def ensure_input_size(file: Path) -> None:
    """Reject oversized attacker-controlled PDF inputs before parsing."""
    try:
        size = file.stat().st_size
    except OSError:
        return
    if size > MAX_INPUT_BYTES:
        typer.echo(
            f"Error: PDF input is {size} bytes; maximum is {MAX_INPUT_BYTES} bytes",
            err=True,
        )
        raise typer.Exit(code=2)


def ensure_json_size(raw: str) -> None:
    """Reject oversized JSON before decoding it into nested Python objects."""
    size = len(raw.encode("utf-8"))
    if size > MAX_JSON_INPUT_BYTES:
        typer.echo(
            f"Error: JSON input is {size} bytes; maximum is {MAX_JSON_INPUT_BYTES} bytes",
            err=True,
        )
        raise typer.Exit(code=2)


@contextmanager
def atomic_output(path: str | Path) -> Iterator[Path]:
    """Yield a temp path next to ``path``; atomically replace on success.

    The destination is never left truncated or half-written: consumers write
    to the yielded temp file (the original stays fully intact and readable —
    crucial for in-place operations where a lazy reader still holds the
    source open), then ``os.replace`` swaps it in. On any exception the temp
    file is removed and the destination is untouched.
    """
    target = Path(path)
    original_mode = target.stat().st_mode if target.exists() else None
    fd, tmp_name = tempfile.mkstemp(
        dir=str(target.parent) or ".",
        prefix=f".{target.name}.",
        suffix=".tmp",
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        yield tmp_path
        # Writers have closed the file when control returns. Flush the bytes to
        # disk before publishing the new name, and preserve existing mode bits.
        # Opened read-write because fsync on a read-only handle is not
        # portable, even though only the flush is needed here.
        sync_fd = os.open(tmp_path, os.O_RDWR)
        try:
            os.fsync(sync_fd)
        finally:
            os.close(sync_fd)
        if original_mode is not None:
            os.chmod(tmp_path, original_mode & 0o777)
        os.replace(tmp_path, target)
        if os.name == "posix":
            directory_fd = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        tmp_path.unlink(missing_ok=True)


def ensure_page_content(file: Path) -> None:
    """Exit 1 for a dynamic XFA form, whose one page only asks for Adobe Reader.

    Exit 1 too for a PDF that asks for a password.
    """
    from pdf_tool.xfa import load_form

    if load_form(file) is not None:
        typer.echo(
            "Error: dynamic XFA form — its pages hold no content; "
            "use info, field-info, read and fill",
            err=True,
        )
        raise typer.Exit(code=1)
    ensure_no_password(file)


def ensure_no_password(file: Path) -> None:
    """Exit 1 with a clean message if ``file`` opens only with a password.

    An encrypted PDF with an empty user password is read like any other. What
    is not positively identified passes through — unreadable/corrupt files are
    left to the command's own error handling.
    """
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(file))
        locked = reader.is_encrypted and not reader.decrypt("")
    except Exception:
        return
    if locked:
        typer.echo("Error: PDF is encrypted and opens only with a password", err=True)
        raise typer.Exit(code=1)


def walk_field_chain(annot: Any) -> Iterator[Any]:
    """Yield ``annot`` followed by its resolved /Parent chain, cycle-guarded.

    Stops on revisited nodes (identity-based) or beyond ``_MAX_PARENT_DEPTH``
    — malformed PDFs can contain /Parent cycles that would otherwise hang
    every field walk.
    """
    seen: set[int] = set()
    current = annot
    depth = 0
    while current is not None and depth < _MAX_PARENT_DEPTH:
        if id(current) in seen:
            return
        seen.add(id(current))
        yield current
        parent = current.get("/Parent")
        current = parent.get_object() if parent is not None else None
        depth += 1


def resolve_inherited(annot: Any, key: str) -> Any:
    """Read an (inheritable) field entry, walking the /Parent chain safely."""
    for node in walk_field_chain(annot):
        value = node.get(key)
        if value is not None:
            return value
    return None
