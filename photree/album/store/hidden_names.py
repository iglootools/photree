"""
Where albums are staged while an operation moves them, hidden from discovery.

A gallery import builds an album under
``<gallery>/.photree/staging/import/<name>`` (``reimport/<name>`` for a
reimport) before renaming it into place, a gallery reimport moves the live album
aside to ``<gallery>/.photree/staging/replaced/<name>`` while it swaps the
rebuilt copy in, and ``rename-from-csv`` moves every album it renames to
``<root>/.photree/staging/renaming/<i>/<name>`` first.
"""

from pathlib import Path

from photree.dates import parse_year_prefix
from photree.foundation.layout import ALBUMS_DIR
from photree.foundation.staging import StagingKind, staging_dir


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


def rename_staging_dir(root: Path, index: int, album_dir: Path) -> Path:
    """
    Return where a rename moves *album_dir*, the *index*-th album it renames.

    *root* is the gallery, or the album's parent outside any gallery. The
    album keeps its name under its index, so one left there says where it
    belongs.
    """
    return staging_dir(root, StagingKind.RENAMING) / str(index) / album_dir.name
