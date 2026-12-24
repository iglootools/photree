"""
Marks for the derived directories of an album that have to be rebuilt.

A mark says that ``{name}-img/``, ``{name}-vid/`` or ``{name}-jpg/`` does not
hold what the archive says it should: a rebuild failed or was interrupted, or
the archive changed under it. Album refresh marks a directory before rebuilding
it and clears the mark once every file is in place. While the mark is there, a
file missing from the directory is not one the user deleted.

The marks are the album's own, in its ``.photree/needs-rebuild/``: one empty
file per directory, named after it. They are not in the directories, which hold
the user's content, and so survive the user deleting one.

Those an older version left in ``.photree/incomplete/`` count too: ignoring one
would let ``fix --rm-upstream`` delete the originals of files never written.
"""

from collections.abc import Iterable
from pathlib import Path

from photree.album.store.protocol import NEEDS_REBUILD_DIR, OLD_NEEDS_REBUILD_DIR
from photree.common.filechanges import delete_path, derived_change
from photree.foundation.layout import PHOTREE_DIR


def _marks(album_dir: Path) -> tuple[Path, ...]:
    """Return every mark of the album."""
    return tuple(
        mark
        for name in (NEEDS_REBUILD_DIR, OLD_NEEDS_REBUILD_DIR)
        for marks_dir in [album_dir / PHOTREE_DIR / name]
        if marks_dir.is_dir()
        for mark in marks_dir.iterdir()
        if mark.is_file()
    )


def mark_for_rebuild(album_dir: Path, subdir: str) -> None:
    """Mark the album's *subdir* (such as ``main-jpg``) as having to be rebuilt."""
    marks_dir = album_dir / PHOTREE_DIR / NEEDS_REBUILD_DIR
    derived_change(marks_dir)
    marks_dir.mkdir(parents=True, exist_ok=True)
    (marks_dir / subdir).touch()


def mark_rebuilt(album_dir: Path, subdir: str) -> None:
    """
    Clear the mark of the album's *subdir*, if any.

    Undoing the command puts the mark back, and with it the next refresh rebuilds
    *subdir*, made from an archive that is no longer there.
    """
    for mark in _marks(album_dir):
        if mark.name == subdir:
            delete_path(mark)


def needs_rebuild(album_dir: Path, subdir: str) -> bool:
    """Return whether the album's *subdir* has to be rebuilt."""
    return subdir in find_dirs_to_rebuild(album_dir)


def find_dirs_to_rebuild(album_dir: Path) -> tuple[str, ...]:
    """
    Return the directories the album's marks name, sorted.

    Refresh drops the marks of directories no media source owns before it
    rebuilds anything, so any mark left means the album's last refresh did
    not complete.
    """
    return tuple(sorted({mark.name for mark in _marks(album_dir)}))


def drop_stale_marks(album_dir: Path, subdirs: Iterable[str]) -> None:
    """
    Clear the marks of every directory but *subdirs*.

    A mark whose media source has since been removed would otherwise stay
    forever, since no refresh rebuilds its directory.
    """
    keep = frozenset(subdirs)
    for mark in _marks(album_dir):
        if mark.name not in keep:
            mark.unlink()
