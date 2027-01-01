"""Where an album import copies files before they take their place, and what it left."""

from pathlib import Path

from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.staging import IMPORT_IN_PROGRESS_DIR


def import_in_progress_dir(album_dir: Path) -> Path:
    """Return where an import copies the files it brings into *album_dir*."""
    return album_dir / PHOTREE_DIR / IMPORT_IN_PROGRESS_DIR


def find_interrupted_import(album_dir: Path) -> Path | None:
    """
    Return the in-progress dir an import killed while copying left, if any.

    Only copies the import made are there, so it is safe to delete, and the
    next import of the album deletes it.
    """
    in_progress = import_in_progress_dir(album_dir)
    return in_progress if in_progress.is_dir() else None
