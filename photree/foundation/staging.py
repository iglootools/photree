"""
Where photree keeps the directories an operation builds or moves aside.

Every directory an operation builds before renaming it into place, or moves
aside while it renames others, lives under ``<root>/.photree/staging/<kind>/``.
*root* is the gallery, the album whose derived directories are rebuilt, or, for
an album rename outside any gallery, the albums' parent directory. One place,
inside photree's own directory, leaves no hidden sibling in the user's
directories, gives one place to look for what a killed run left, and one naming
scheme for it. Discovery never descends into ``.photree/``, so nothing staged is
mistaken for an album or a collection.

A staged directory is renamed into place, so the staging area has to be on the
filesystem of ``albums/`` and ``collections/``: with either on a volume of its
own, the operation's first rename fails (``EXDEV``) before anything has moved.
"""

from dataclasses import dataclass
from enum import StrEnum, auto
from itertools import pairwise
from pathlib import Path

from photree.dates import DatePrefixError, parse_year_prefix
from photree.foundation.gallery_metadata import GALLERY_YAML
from photree.foundation.layout import (
    ALBUMS_DIR,
    COLLECTIONS_DIR,
    EVENTS_DIR,
    PHOTREE_DIR,
)

STAGING_DIR = "staging"

IMPORT_IN_PROGRESS_DIR = "import-in-progress"
"""Where ``album import`` copies the files it is about to put in the archive."""


class StagingKind(StrEnum):
    """What a staging directory holds, one subdirectory of ``staging/`` each."""

    IMPORT = auto()
    """A gallery import's new album, built under its name."""

    REIMPORT = auto()
    """A gallery reimport's new copy of an album, built under its name."""

    SPLIT = auto()
    """The directory of a new album a split makes, before any photo joins it."""

    REPLACED = auto()
    """The album a reimport replaces, moved aside under its name during the swap."""

    MOVING = auto()
    """An event a refresh renames, under ``<id>/<its name>``."""

    DERIVED = auto()
    """An album's browsable or JPEG directory a refresh rebuilds, under its name."""

    BROWSABLE = auto()
    """The gallery's ``browsable/`` tree, while a refresh renders it."""

    FACES = auto()
    """The gallery's face index, while a refresh saves it."""

    UNDO = auto()
    """What the command in progress deleted or replaced, kept until it completes."""

    RENAMING = auto()
    """An album ``rename-from-csv`` renames, under ``<index>/<its name>``."""


REBUILDABLE = (
    StagingKind.IMPORT,
    StagingKind.REIMPORT,
    StagingKind.SPLIT,
    StagingKind.DERIVED,
    StagingKind.BROWSABLE,
    StagingKind.FACES,
)
"""The kinds that only ever hold a copy being built, never the only one."""


def is_staged(path: Path) -> bool:
    """Return whether *path* is in a staging area, where nothing is final."""
    parents = path.parts[:-1]
    return any(
        parent == PHOTREE_DIR and child in {STAGING_DIR, IMPORT_IN_PROGRESS_DIR}
        for parent, child in pairwise(parents)
    )


def staging_dir(root: Path, kind: StagingKind) -> Path:
    """Return the directory under *root*'s ``.photree/`` that holds *kind*."""
    return root / PHOTREE_DIR / STAGING_DIR / kind


def staged_dirs(root: Path, kind: StagingKind) -> tuple[Path, ...]:
    """Return the directories in *root*'s *kind* staging directory, sorted."""
    directory = staging_dir(root, kind)
    return (
        tuple(sorted(child for child in directory.iterdir() if child.is_dir()))
        if directory.is_dir()
        else ()
    )


def staged_nested_dirs(root: Path, kind: StagingKind) -> tuple[Path, ...]:
    """
    Return the directories one level down in *root*'s *kind* staging directory.

    For the kinds keyed by something other than the name (:attr:`StagingKind.MOVING`,
    :attr:`StagingKind.RENAMING`), whose directory keeps its own name inside its
    key, so that what is left says where it belongs.
    """
    return tuple(
        sorted(
            staged
            for key in staged_dirs(root, kind)
            for staged in key.iterdir()
            if staged.is_dir()
        ),
    )


@dataclass(frozen=True)
class SetAside:
    """An album or a collection hidden at *path*, whose place is *home*."""

    path: Path
    home: Path


def find_set_aside(root: Path) -> tuple[SetAside, ...]:
    """
    Return the albums and collections in *root*'s staging area, moved there.

    Each may be the only copy. A command that completes, or is undone, leaves
    none: what is here was left by a discarded command, or by a version of
    photree older than the command log.
    """
    in_gallery = (root / PHOTREE_DIR / GALLERY_YAML).is_file()
    albums = (
        *staged_dirs(root, StagingKind.REPLACED),
        *staged_nested_dirs(root, StagingKind.RENAMING),
    )
    return (
        *(
            SetAside(
                path,
                _under_year(root / ALBUMS_DIR, path.name)
                if in_gallery
                else root / path.name,
            )
            for path in albums
        ),
        *(
            SetAside(path, _under_year(root / COLLECTIONS_DIR / EVENTS_DIR, path.name))
            for path in staged_nested_dirs(root, StagingKind.MOVING)
        ),
    )


def _under_year(parent: Path, name: str) -> Path:
    """Return where photree puts *name* in *parent*: under its start year."""
    try:
        return parent / parse_year_prefix(name) / name
    except DatePrefixError:
        return parent / name


def _is_empty_dir(directory: Path) -> bool:
    return directory.is_dir() and next(directory.iterdir(), None) is None


def prune_staging_dir(root: Path, kind: StagingKind) -> None:
    """
    Remove what an operation leaves empty in *root*'s *kind* staging directory.

    The empty key directories go, then the *kind* directory, ``staging/`` and
    ``.photree/`` in turn while each is empty, so an album rename outside any
    gallery leaves no ``.photree/`` behind in the albums' parent. Anything
    still holding a directory is left for the check commands to report.
    """
    directory = staging_dir(root, kind)
    for key in staged_dirs(root, kind):
        if _is_empty_dir(key):
            key.rmdir()
    for level in (directory, directory.parent, directory.parent.parent):
        if level.is_dir():
            if not _is_empty_dir(level):
                return
            level.rmdir()
