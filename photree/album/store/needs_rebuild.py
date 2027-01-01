"""
Marks for the derived directories of an album that have to be rebuilt.

A mark says that ``{name}-img/``, ``{name}-vid/`` or ``{name}-jpg/`` does not
hold what the archive says it should: a rebuild failed or was interrupted, or
the archive changed under it. Album refresh marks a directory before rebuilding
it and clears the mark once every file is in place. While the mark is there, a
file missing from the directory is not one the user deleted.

A mark that is not empty records the images of a ``{name}-jpg/`` that this
machine's image engine does not support (:class:`UnsupportedImages`). The rest of
the directory is as it should be, so it is not rebuilt until another engine, or a
later release of the same one, may do better.

The marks are the album's own, in its ``.photree/needs-rebuild/``: one file per
directory, named after it. They are not in the directories, which hold
the user's content, and so survive the user deleting one.
"""

from collections.abc import Iterable
from pathlib import Path

from pydantic import Field

from photree.album.store.protocol import NEEDS_REBUILD_DIR
from photree.common.filechanges import delete_path, derived_change
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    InvalidMetadataError,
    load_yaml_mapping,
    validate_metadata,
    write_yaml,
)
from photree.foundation.model import PhotreeModel


class UnsupportedImages(PhotreeModel):
    """The images of a directory that an image engine could not convert."""

    engine: str = Field(description="The identity of the engine that tried.")
    files: tuple[str, ...] = Field(description="The names of the images.")


def _marks_dir(album_dir: Path) -> Path:
    return album_dir / PHOTREE_DIR / NEEDS_REBUILD_DIR


def _marks(album_dir: Path) -> tuple[Path, ...]:
    """Return every mark of the album."""
    marks_dir = _marks_dir(album_dir)
    return (
        tuple(mark for mark in marks_dir.iterdir() if mark.is_file())
        if marks_dir.is_dir()
        else ()
    )


def mark_for_rebuild(album_dir: Path, subdir: str) -> None:
    """Mark the album's *subdir* (such as ``main-jpg``) as having to be rebuilt."""
    marks_dir = _marks_dir(album_dir)
    derived_change(marks_dir)
    marks_dir.mkdir(parents=True, exist_ok=True)
    # Emptied, should it record the unsupported images of an earlier refresh.
    (marks_dir / subdir).write_bytes(b"")


def mark_unsupported(album_dir: Path, subdir: str, images: UnsupportedImages) -> None:
    """Record, in the mark of the album's *subdir*, the images it lacks for good."""
    write_yaml(
        _marks_dir(album_dir) / subdir,
        images.model_dump(by_alias=True, mode="json"),
        derived=True,
    )


def mark_rebuilt(album_dir: Path, subdir: str) -> None:
    """
    Clear the mark of the album's *subdir*, if any.

    Undoing the command puts the mark back, and with it the next refresh rebuilds
    *subdir*, made from an archive that is no longer there.
    """
    delete_path(_marks_dir(album_dir) / subdir, missing_ok=True)


def needs_rebuild(album_dir: Path, subdir: str) -> bool:
    """
    Return whether the album's *subdir* lacks files the archive says it should hold.

    Also true of one that only lacks unsupported images: none of them is a
    deletion either.
    """
    return (_marks_dir(album_dir) / subdir).is_file()


def rebuild_is_due(album_dir: Path, subdir: str, *, engine: str) -> bool:
    """
    Return whether the image engine *engine* should rebuild the album's *subdir*.

    False when that engine has done all it can, and some images are left.
    """
    unsupported = read_unsupported(album_dir, subdir)
    return needs_rebuild(album_dir, subdir) and (
        unsupported is None or unsupported.engine != engine
    )


def read_unsupported(album_dir: Path, subdir: str) -> UnsupportedImages | None:
    """
    Return the unsupported images the mark of the album's *subdir* records, if any.

    A mark that cannot be read is taken for an ordinary one, so the next refresh
    rebuilds the directory.
    """
    mark = _marks_dir(album_dir) / subdir
    try:
        if not mark.is_file() or mark.stat().st_size == 0:
            return None
        raw = load_yaml_mapping(mark)
        return validate_metadata(mark, UnsupportedImages, raw)
    except InvalidMetadataError, OSError:
        return None


def find_unsupported(album_dir: Path) -> tuple[tuple[str, UnsupportedImages], ...]:
    """Return each directory whose mark records unsupported images, sorted."""
    return tuple(
        (name, images)
        for name in sorted(mark.name for mark in _marks(album_dir))
        if (images := read_unsupported(album_dir, name)) is not None
    )


def find_dirs_to_rebuild(album_dir: Path) -> tuple[str, ...]:
    """
    Return the directories the next refresh of the album has to rebuild, sorted.

    Refresh drops the marks of directories no media source owns before it
    rebuilds anything, so any mark left means the album's last refresh did
    not complete, unless it records unsupported images.
    """
    return tuple(
        sorted(
            mark.name
            for mark in _marks(album_dir)
            if read_unsupported(album_dir, mark.name) is None
        ),
    )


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
