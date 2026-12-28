"""
Move the curated files of a gallery's albums out of it and back.

A copy is a directory laid out as the gallery is. For each album with curated
files, it holds the ``.photree/curated/`` and the ``.photree/album.yaml``, whose
ID finds the album again when either side was renamed since.
"""

import shutil
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from itertools import groupby
from pathlib import Path

from photree.album.store.curated import (
    find_curated_files,
    read_curated_files,
    write_curated_files,
)
from photree.album.store.metadata import (
    album_metadata_path,
    load_album_metadata,
    save_album_metadata,
)
from photree.album.store.protocol import AlbumMetadata
from photree.common.filechanges import make_dirs, replacing
from photree.common.fs import matching_subdirectories, temp_path
from photree.common.replacement import replaced_file
from photree.foundation.ids import AlbumId


@dataclass(frozen=True)
class CuratedAlbum:
    """The curated files of the album at *album_dir*, by path relative to it."""

    album_dir: Path
    album_id: AlbumId | None
    files: Mapping[Path, bytes]


class CuratedChangeKind(StrEnum):
    """What importing one curated file does to the album's."""

    ADD = auto()
    REPLACE = auto()


@dataclass(frozen=True)
class CuratedChange:
    """A curated file to write at *path*, and whether one is there already."""

    kind: CuratedChangeKind
    path: Path
    content: bytes


@dataclass(frozen=True)
class CuratedImportPlan:
    """The files an import writes, and how many are in the gallery as they are."""

    changes: tuple[CuratedChange, ...]
    unchanged: int


class CuratedImportErrorKind(StrEnum):
    """Why an album's curated files, or one of them, cannot be imported."""

    NO_ID = auto()
    """The directory holds curated files, and no album ID."""
    UNKNOWN_ALBUM = auto()
    """The gallery has no album of that ID."""
    DUPLICATE_ID = auto()
    """Several directories of the copy have that ID."""
    DIFFERENT = auto()
    """The gallery has another version of the file."""


@dataclass(frozen=True)
class CuratedImportProblem:
    """One reason to refuse an import, and the *path* it is about."""

    kind: CuratedImportErrorKind
    path: Path


@dataclass(frozen=True)
class CuratedImportRefusal:
    """Every reason an import is refused."""

    problems: tuple[CuratedImportProblem, ...]


def read_curated_albums(album_dirs: Iterable[Path]) -> list[CuratedAlbum]:
    """
    Read the curated files of *album_dirs*, leaving out the albums with none.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when
    the ``album.yaml`` of one of them cannot be read.
    """
    return [
        CuratedAlbum(
            album_dir,
            metadata.id if metadata is not None else None,
            files,
        )
        for album_dir in album_dirs
        if (files := read_curated_files(album_dir))
        for metadata in [load_album_metadata(album_dir)]
    ]


def find_curated_dirs(copy_dir: Path) -> list[Path]:
    """
    Find the album directories of *copy_dir* that hold curated files.

    Unlike an album, one needs no media, and may lack its ``album.yaml``.
    """
    return matching_subdirectories(
        copy_dir,
        lambda d: album_metadata_path(d).is_file() or bool(find_curated_files(d)),
    )


def plan_curated_import(
    albums: Sequence[CuratedAlbum],
    current: Mapping[AlbumId, CuratedAlbum],
    *,
    overwrite: bool,
) -> CuratedImportPlan | CuratedImportRefusal:
    """
    Decide what importing *albums* writes, given the gallery's own by ID.

    Without *overwrite*, a file the gallery has in another version refuses the
    import: it may have been edited there since the copy was made. A file only
    the gallery has stays.
    """
    duplicates = _find_duplicate_ids(albums)
    problems = tuple(
        problem
        for album in albums
        for problem in _check_album(album, current, duplicates, overwrite=overwrite)
    )
    if problems:
        return CuratedImportRefusal(problems)
    files = [
        (target, path, content)
        for album in albums
        if album.album_id is not None
        for target in [current[album.album_id]]
        for path, content in album.files.items()
    ]
    changes = tuple(
        CuratedChange(
            CuratedChangeKind.REPLACE
            if path in target.files
            else CuratedChangeKind.ADD,
            target.album_dir / path,
            content,
        )
        for target, path, content in files
        if target.files.get(path) != content
    )
    return CuratedImportPlan(changes, unchanged=len(files) - len(changes))


def _find_duplicate_ids(albums: Sequence[CuratedAlbum]) -> frozenset[AlbumId]:
    ids = sorted(a.album_id for a in albums if a.album_id is not None)
    return frozenset(i for i, group in groupby(ids) if len(list(group)) > 1)


def _check_album(
    album: CuratedAlbum,
    current: Mapping[AlbumId, CuratedAlbum],
    duplicates: frozenset[AlbumId],
    *,
    overwrite: bool,
) -> list[CuratedImportProblem]:
    match album.album_id:
        case None:
            kind = CuratedImportErrorKind.NO_ID
        case album_id if album_id in duplicates:
            kind = CuratedImportErrorKind.DUPLICATE_ID
        case album_id if album_id not in current:
            kind = CuratedImportErrorKind.UNKNOWN_ALBUM
        case album_id:
            target = current[album_id]
            return [
                CuratedImportProblem(
                    CuratedImportErrorKind.DIFFERENT,
                    target.album_dir / path,
                )
                for path, content in album.files.items()
                if not overwrite and target.files.get(path, content) != content
            ]
    return [CuratedImportProblem(kind, album.album_dir)]


def write_curated_changes(changes: Iterable[CuratedChange]) -> None:
    """Write each of *changes* in its album, so that the command can undo them."""
    for change in changes:
        make_dirs(change.path.parent)
        with replacing(change.path), replaced_file(change.path) as f:
            f.write(change.content)


def write_curated_copy(
    albums: Iterable[CuratedAlbum],
    gallery_dir: Path,
    copy_dir: Path,
) -> None:
    """
    Write *albums*, of the gallery *gallery_dir*, to the new directory *copy_dir*.

    *copy_dir* must be missing or empty. It is built hidden beside its final
    place, so a copy that stops halfway is never taken for a whole one.
    """
    copy_dir.parent.mkdir(parents=True, exist_ok=True)
    building = temp_path(copy_dir)
    if building.exists():
        shutil.rmtree(building)
    building.mkdir()
    try:
        for album in albums:
            target = building / album.album_dir.relative_to(gallery_dir)
            target.mkdir(parents=True)
            write_curated_files(target, album.files)
            if album.album_id is not None:
                save_album_metadata(target, AlbumMetadata(id=album.album_id))
        building.replace(copy_dir)
    except BaseException:
        shutil.rmtree(building, ignore_errors=True)
        raise
