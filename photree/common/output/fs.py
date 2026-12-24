"""Rendering of filesystem errors (plain text, unindented)."""

from pathlib import Path

from photree.common.filechanges import FileDeletionError
from photree.common.fs import relative_path


def format_os_error(exc: OSError) -> str:
    """Return why an operating-system call failed: its message, or its type's name."""
    return exc.strerror or type(exc).__name__


def format_file_deletion_error(exc: FileDeletionError, cwd: Path) -> str:
    """Return the line reporting a deletion a command stopped at, then undid."""
    return (
        f"Could not delete {exc.failed} from {relative_path(exc.directory, cwd)}: "
        f"{format_os_error(exc.cause)}. The files deleted before it were put back."
    )
