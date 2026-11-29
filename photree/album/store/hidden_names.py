"""
Where albums are staged while an operation moves them, hidden from discovery.

A gallery reimport moves the live album aside to
``<gallery>/.photree/staging/replaced/<name>`` while it swaps the rebuilt copy
in, and ``rename-from-csv`` moves every album it renames to
``<root>/.photree/staging/renaming/<i>/<name>`` first. Album discovery never
enters ``.photree/``, so an album an interrupted operation left there is
invisible to every command: the paths are defined here, below every package
that needs to look for them.
"""

from pathlib import Path

from photree.dates import parse_year_prefix
from photree.foundation.gallery_metadata import GALLERY_YAML
from photree.foundation.layout import ALBUMS_DIR, PHOTREE_DIR
from photree.foundation.staging import StagingKind, staged_dirs, staging_dir


def gallery_album_dir(gallery_dir: Path, album_name: str) -> Path:
    """
    Return where the album named *album_name* goes in the gallery.

    ``<gallery_dir>/albums/YYYY/<album_name>``, under the start year of its
    date. Raises :class:`~photree.dates.DatePrefixError` (a
    :class:`ValueError`) if the name has no year prefix.
    """
    return gallery_dir / ALBUMS_DIR / parse_year_prefix(album_name) / album_name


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
