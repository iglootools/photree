"""
Output for ``gallery check``'s temporary files phase.

Formatters return unindented Rich markup, user text (paths) escaped here, so
the caller prints them with markup on.
"""

from collections.abc import Sequence
from pathlib import Path

from photree.common.fs import relative_path
from photree.common.output.formatting import CROSS, WARNING, indent, markup_escape


def format_temp_files(
    temp_files: Sequence[Path],
    cwd: Path,
    *,
    fatal_warnings: bool,
) -> str:
    """
    Describe each temporary file, with what to do about it, as Rich markup.

    They are marked as failures under *fatal_warnings*.
    """
    icon = CROSS if fatal_warnings else WARNING
    return "\n".join(
        line
        for path in temp_files
        for line in (
            (
                f"{icon} {markup_escape(relative_path(path, cwd))}: "
                "a temporary file an interrupted write left"
            ),
            indent(
                "Delete it: photree never reads it, and the next write replaces it.",
                2,
            ),
        )
    )
