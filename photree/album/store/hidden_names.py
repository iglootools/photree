"""
Where albums are staged while an operation moves them, hidden from discovery.

A gallery import builds an album under
``<gallery>/.photree/staging/import/<name>`` (``reimport/<name>`` for a
reimport) before renaming it into place, a gallery reimport moves the live album
aside to ``<gallery>/.photree/staging/replaced/<name>`` while it swaps the
rebuilt copy in, and ``rename-from-csv`` moves every album it renames to
``<root>/.photree/staging/renaming/<i>/<name>`` first. Album discovery never
enters ``.photree/``, so an album an interrupted operation left there is
invisible to every command: the paths are defined here, below every package
that needs to look for them, with :func:`find_stranded_albums`, which finds
the albums left there.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.metadata import load_album_metadata
from photree.dates import parse_year_prefix
from photree.foundation.gallery_metadata import GALLERY_YAML
from photree.foundation.layout import ALBUMS_DIR, PHOTREE_DIR
from photree.foundation.metadata_io import read_or_none
from photree.foundation.staging import (
    StagingKind,
    staged_dirs,
    staged_nested_dirs,
    staging_dir,
)


def gallery_album_dir(gallery_dir: Path, album_name: str) -> Path:
    """
    Return where the album named *album_name* goes in the gallery.

    ``<gallery_dir>/albums/YYYY/<album_name>``, under the start year of its
    date. Raises :class:`~photree.dates.DatePrefixError` (a
    :class:`ValueError`) if the name has no year prefix.
    """
    return gallery_dir / ALBUMS_DIR / parse_year_prefix(album_name) / album_name


def import_staging_dir(gallery_dir: Path, album_dir: Path) -> Path:
    """Return where a gallery import builds *album_dir* before renaming it in."""
    return staging_dir(gallery_dir, StagingKind.IMPORT) / album_dir.name


def reimport_staging_dir(gallery_dir: Path, album_dir: Path) -> Path:
    """Return where a gallery reimport builds the new copy of *album_dir*."""
    return staging_dir(gallery_dir, StagingKind.REIMPORT) / album_dir.name


def reimport_backup_dir(gallery_dir: Path, album_dir: Path) -> Path:
    """Return where a reimport moves the live *album_dir* aside during its swap."""
    return staging_dir(gallery_dir, StagingKind.REPLACED) / album_dir.name


def find_reimport_backups(gallery_dir: Path) -> tuple[Path, ...]:
    """
    Return the gallery albums a reimport moved aside and never removed.

    A reimport moves the live album to ``.photree/staging/replaced/<name>``
    while it swaps the rebuilt copy in. One that is still there means the
    process died during the swap, or the final delete failed: either the album
    exists only as that copy, which album discovery skips, or the copy is a
    stale duplicate.
    """
    return staged_dirs(gallery_dir, StagingKind.REPLACED)


def backed_up_album_dir(gallery_dir: Path, backup: Path) -> Path:
    """Return where the album moved aside to *backup* belongs in the gallery."""
    return gallery_album_dir(gallery_dir, backup.name)


def rename_staging_dir(root: Path, index: int, album_dir: Path) -> Path:
    """
    Return where a rename moves *album_dir*, the *index*-th album it renames.

    *root* is the gallery, or the album's parent outside any gallery. The
    album keeps its name under its index, so one a killed run leaves there
    says where it belongs.
    """
    return staging_dir(root, StagingKind.RENAMING) / str(index) / album_dir.name


def staged_rename_home(root: Path, staged: Path) -> Path:
    """
    Return where the album a rename left at *staged*, under *root*, belongs.

    In a gallery, that is its name under its year in ``albums/``; outside
    one, *root* is the directory the album was renamed in.
    """
    return (
        gallery_album_dir(root, staged.name)
        if (root / PHOTREE_DIR / GALLERY_YAML).is_file()
        else root / staged.name
    )


def find_interrupted_imports(gallery_dir: Path) -> tuple[Path, ...]:
    """
    Return the copies a killed gallery import left in the staging area.

    An import that fails deletes the copy it was building; one still there
    means the process was killed. It is only ever a partial copy, never the
    album itself, and the next import of that album deletes it.
    """
    return tuple(
        sorted(
            (
                *staged_dirs(gallery_dir, StagingKind.IMPORT),
                *staged_dirs(gallery_dir, StagingKind.REIMPORT),
            ),
        ),
    )


class StrandedAlbumKind(StrEnum):
    """Why an album is in the gallery's staging area."""

    INTERRUPTED_REIMPORT = "interrupted-reimport"
    """``path``: the album, hidden by a reimport; ``target``: where it belongs."""

    STALE_REIMPORT_COPY = "stale-reimport-copy"
    """``path``: a copy a reimport left; ``target``: the album holding its ID."""

    INTERRUPTED_RENAME = "interrupted-rename"
    """
    ``path``: an album left in ``rename-from-csv``'s staging area;
    ``target``: where it belongs, under the name it had before the run.
    """


@dataclass(frozen=True)
class StrandedAlbum:
    """An album an interrupted operation left hidden from discovery, and why."""

    kind: StrandedAlbumKind
    path: Path
    target: Path | None = None


def find_stranded_renames(roots: Iterable[Path]) -> tuple[StrandedAlbum, ...]:
    """
    Return the albums a rename run left in the staging area of *roots*.

    A rename run moves each album to ``renaming/<i>/<name>``, then to its new
    name, and moves them back when it fails; one still there means the run
    was killed, or could not put it back. Each belongs back under the name it
    had before the run.
    """
    return tuple(
        StrandedAlbum(
            StrandedAlbumKind.INTERRUPTED_RENAME,
            staged,
            staged_rename_home(root, staged),
        )
        for root in sorted(set(roots))
        for staged in staged_nested_dirs(root, StagingKind.RENAMING)
    )


def _classify_backup(
    gallery_dir: Path,
    backup: Path,
    live_by_id: Mapping[str, Path],
) -> StrandedAlbum:
    """Tell a reimport backup that is the only copy from a stale duplicate."""
    meta = read_or_none(load_album_metadata, backup)
    live = live_by_id.get(meta.id) if meta is not None else None
    return (
        StrandedAlbum(StrandedAlbumKind.STALE_REIMPORT_COPY, backup, live)
        if live is not None
        else StrandedAlbum(
            StrandedAlbumKind.INTERRUPTED_REIMPORT,
            backup,
            backed_up_album_dir(gallery_dir, backup),
        )
    )


def _live_albums_by_id(gallery_dir: Path) -> dict[str, Path]:
    return {
        meta.id: album_dir
        for album_dir in discover_gallery_albums(gallery_dir)
        for meta in [read_or_none(load_album_metadata, album_dir)]
        if meta is not None
    }


def find_stranded_albums(gallery_dir: Path) -> tuple[StrandedAlbum, ...]:
    """
    Return the gallery's albums left in its staging area, which discovery skips.

    A command that went on without them would treat each one as gone: a
    collection refresh would drop it from its collections, and recreate them
    with new IDs once it was renamed back. The gallery's album IDs are read
    only when a reimport backup needs telling apart from a stale copy.
    """
    backups = find_reimport_backups(gallery_dir)
    live_by_id = _live_albums_by_id(gallery_dir) if backups else {}
    return (
        *(_classify_backup(gallery_dir, backup, live_by_id) for backup in backups),
        *find_stranded_renames([gallery_dir]),
    )
