"""
Markers for the derived directories a refresh left incomplete.

Refresh empties ``{name}-img/``, ``{name}-vid/`` and ``{name}-jpg/`` before
filling them again, so an interrupted or failed rebuild leaves gaps that look
like files the user deleted. Album refresh marks a directory before emptying it
and clears the mark only once every file is in place: while the mark is there,
the directory's gaps say nothing about the user's curation.

The marks live in ``.photree/incomplete/``, one empty file per directory, named
after it, rather than in the directory itself: the browsable directories hold
the user's content, and a mark outside them survives the user deleting one.
"""

from collections.abc import Iterable
from pathlib import Path

from photree.album.store.protocol import INCOMPLETE_DIR
from photree.common.filechanges import delete_path, derived_change
from photree.foundation.layout import PHOTREE_DIR


def _marks_dir(album_dir: Path) -> Path:
    return album_dir / PHOTREE_DIR / INCOMPLETE_DIR


def mark_incomplete(album_dir: Path, subdir: str) -> None:
    """Mark the album's *subdir* (such as ``main-jpg``) as being rebuilt."""
    marks = _marks_dir(album_dir)
    derived_change(marks)
    marks.mkdir(parents=True, exist_ok=True)
    (marks / subdir).touch()


def mark_complete(album_dir: Path, subdir: str) -> None:
    """
    Clear the mark of the album's *subdir*, if any.

    Undoing the command puts the mark back, and with it the next refresh rebuilds
    *subdir*, made from an archive that is no longer there.
    """
    delete_path(_marks_dir(album_dir) / subdir, missing_ok=True)


def is_incomplete(album_dir: Path, subdir: str) -> bool:
    """Return whether the last rebuild of the album's *subdir* did not complete."""
    return (_marks_dir(album_dir) / subdir).is_file()


def find_incomplete_marks(album_dir: Path) -> tuple[str, ...]:
    """
    Return the directories the album's marks name, sorted.

    Refresh drops the marks of directories no media source owns before it
    rebuilds anything, so any mark left means the album's last refresh did
    not complete.
    """
    marks = _marks_dir(album_dir)
    return (
        tuple(sorted(mark.name for mark in marks.iterdir() if mark.is_file()))
        if marks.is_dir()
        else ()
    )


def drop_stale_marks(album_dir: Path, subdirs: Iterable[str]) -> None:
    """
    Clear the marks of every directory but *subdirs*.

    A mark whose media source has since been removed would otherwise stay
    forever, since no refresh rebuilds its directory.
    """
    marks = _marks_dir(album_dir)
    if marks.is_dir():
        keep = frozenset(subdirs)
        for mark in marks.iterdir():
            if mark.name not in keep:
                mark.unlink()
