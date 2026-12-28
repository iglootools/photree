"""
Output formatting for a check over many albums.

Used by ``albums check`` and ``gallery check``.

Formatters return unindented lines; nested detail lines are indented relative
to their heading with :func:`~photree.common.output.formatting.indent`, and the call
site decides how deep the whole block sits.

Formatters return Rich markup: every user-derived value (album and media
source names, paths, filenames, issue messages) is escaped with
:func:`~photree.common.output.formatting.markup_escape` here, so callers print the
result with markup enabled and must not escape it again.
"""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from photree.common.fs import relative_path
from photree.common.output.formatting import (
    CHECK,
    CROSS,
    indent,
    markup_escape,
)


def batch_check_summary(passed: int, failed: int, warned: int = 0) -> str:
    """Format the closing line of a batch check with its album counts."""
    parts = [
        f"{passed} album(s) passed",
        *([f"{warned} with warnings"] if warned else []),
        f"{failed} failed",
    ]
    return f"\nDone. {', '.join(parts)}."


def duplicate_ids_report[I: str](
    kind: str,
    duplicates: Mapping[I, Sequence[Path]],
    base: Path,
    format_id: Callable[[I], str],
) -> str:
    """Format duplicate-ID findings. *kind* is ``"album"`` or ``"media"``."""
    return "\n".join(
        "\n".join(
            [
                f"{CROSS} duplicate {kind} id: {markup_escape(format_id(dup_id))}",
                *(indent(markup_escape(relative_path(p, base)), 2) for p in paths),
            ],
        )
        for dup_id, paths in duplicates.items()
    )


def no_duplicate_ids_line(kind: str) -> str:
    """Return the success counterpart of :func:`duplicate_ids_report`."""
    return f"{CHECK} no duplicate {kind} ids"
