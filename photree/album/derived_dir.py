"""
Rebuild a derived directory of an album out of sight, then put it in place.

A rebuild that emptied ``{name}-jpg/`` and filled it again left it incomplete
for as long as the conversions took, for whoever was browsing it. Built in the
album's staging area instead, it is replaced in one step.
"""

import shutil
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from photree.common.filechanges import derived_change
from photree.common.replacement import replace_dir
from photree.foundation.staging import StagingKind, prune_staging_dir, staging_dir


@contextmanager
def rebuilt_dir(album_dir: Path, subdir: str) -> Generator[Path]:
    """
    Yield the path to build the album's *subdir* at, put in place at the end.

    The block creates the directory it fills; when it creates none, an existing
    *subdir* is left empty and a missing one is not created. A block that
    raises leaves *subdir* as it was.
    """
    live = album_dir / subdir
    staging = staging_dir(album_dir, StagingKind.DERIVED) / subdir
    _delete(staging)
    staging.parent.mkdir(parents=True, exist_ok=True)
    try:
        yield staging
        if live.is_dir():
            staging.mkdir(exist_ok=True)
        if staging.is_dir():
            _put_in_place(staging, live)
    finally:
        _delete(staging)
        prune_staging_dir(album_dir, StagingKind.DERIVED)


def drop_leftover_builds(album_dir: Path) -> None:
    """Delete the directories a killed rebuild left in the album's staging area."""
    _delete(staging_dir(album_dir, StagingKind.DERIVED))
    prune_staging_dir(album_dir, StagingKind.DERIVED)


def _delete(directory: Path) -> None:
    if directory.is_dir():
        shutil.rmtree(directory)


def _put_in_place(staging: Path, live: Path) -> None:
    """
    Replace *live* with *staging*, or only its files when it is not photree's alone.

    A directory the user made inside *live*, or a *live* that is a link to
    elsewhere, would be lost with the old directory.
    """
    derived_change(live)
    if live.is_symlink() or (live.is_dir() and _holds_a_directory(live)):
        for old in live.iterdir():
            if old.is_symlink() or old.is_file():
                old.unlink()
        for new in staging.iterdir():
            shutil.move(new, live / new.name)
    else:
        replace_dir(staging, live)


def _holds_a_directory(directory: Path) -> bool:
    return any(e.is_dir() and not e.is_symlink() for e in directory.iterdir())
