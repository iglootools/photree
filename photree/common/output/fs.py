"""Rendering of filesystem errors (plain text, unindented)."""

from pathlib import Path

from photree.common.fs import FileDeletionError, relative_path
from photree.common.output.formatting import indent


def format_os_error(exc: OSError) -> str:
    """Return why an operating-system call failed: its message, or its type's name."""
    return exc.strerror or type(exc).__name__


def format_file_deletion_error(exc: FileDeletionError, cwd: Path) -> str:
    """Return the lines reporting a deletion that stopped partway, and its state."""
    directory = relative_path(exc.directory, cwd)
    reason = format_os_error(exc.cause)
    return "\n".join(
        [
            f"Could not delete {exc.failed} from {directory}: {reason}.",
            *(
                [
                    f"Already deleted from {directory} before it failed:",
                    *(indent(f) for f in exc.deleted),
                ]
                if exc.deleted
                else []
            ),
            f"Not deleted (still in {directory}):",
            *(indent(f) for f in (exc.failed, *exc.remaining)),
        ],
    )
