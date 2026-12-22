"""
Output for ``gallery check``'s leftovers phase.

Formatters return unindented Rich markup, user text (paths) escaped here, so
the caller prints them with markup on.
"""

from pathlib import Path

from photree.common.fs import relative_path
from photree.common.output.formatting import CROSS, WARNING, indent, markup_escape
from photree.gallery.leftovers import GalleryLeftovers


def _problem(icon: str, path: Path, cwd: Path, problem: str, fix: str) -> list[str]:
    """Return a ``<icon> <path>: <problem>`` line, then the fix indented below it."""
    shown = markup_escape(relative_path(path, cwd))
    return [f"{icon} {shown}: {problem}", indent(markup_escape(fix), 2)]


def format_gallery_leftovers(
    leftovers: GalleryLeftovers,
    cwd: Path,
    *,
    gallery_flag: str,
    fatal_warnings: bool,
) -> str:
    """
    Describe each leftover, with what to do about it, as Rich markup.

    *gallery_flag* is the ``--gallery-dir`` flag a suggested command needs
    (see :func:`~photree.clihelpers.resolution.format_gallery_flag`). The
    warnings are marked as failures under *fatal_warnings*.
    """
    warning = CROSS if fatal_warnings else WARNING
    return "\n".join(
        [
            *(
                line
                for stranded in leftovers.stranded_collection_moves
                for line in _problem(
                    CROSS,
                    stranded.path,
                    cwd,
                    "an interrupted 'gallery refresh' left this collection in "
                    "the staging area, hidden from the gallery",
                    f"Rename it back to {relative_path(stranded.target, cwd)}, "
                    f"then run 'photree gallery refresh{gallery_flag}'.",
                )
            ),
            *(
                line
                for path in leftovers.interrupted_imports
                for line in _problem(
                    warning,
                    path,
                    cwd,
                    "a partial album copy an interrupted 'gallery import' left",
                    "Delete it, or leave it: the next import of this album deletes it.",
                )
            ),
            *(
                line
                for path in leftovers.temp_files
                for line in _problem(
                    warning,
                    path,
                    cwd,
                    "a temporary file an interrupted write left",
                    "Delete it: photree never reads it, and the next write "
                    "replaces it.",
                )
            ),
        ],
    )
