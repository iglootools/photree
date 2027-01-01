"""
Change a file that a person wrote, by its text, so that their comments stay.

A rewrite from the values would lose them.
"""

from collections.abc import Mapping
from pathlib import Path

import yaml

from photree.common.filechanges import make_dirs, replacing
from photree.common.replacement import replaced_file


class CuratedLayoutError(ValueError):
    """A curated file that cannot be changed without rewriting it."""

    def __init__(self, path: Path) -> None:
        """Build the error from the path of the file."""
        self.path = path
        super().__init__(f"{path} is laid out in a way photree cannot change")


def check_curated_text(path: Path, text: str, wanted: Mapping[str, object]) -> str:
    """
    Return *text*, the new content of *path*, when it says what is *wanted*.

    The lines of the user are edited as text, to keep their comments, so an
    unusual layout can defeat the edit: it raises :class:`CuratedLayoutError`.
    """
    try:
        after = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise CuratedLayoutError(path) from exc
    if after != wanted:
        raise CuratedLayoutError(path)
    return text


def write_curated_text(path: Path, text: str) -> None:
    """Write *text* to the curated file at *path*, so that the command can undo it."""
    make_dirs(path.parent)
    with replacing(path), replaced_file(path) as f:
        f.write(text.encode())
