"""
Marker for an album import that did not finish.

An import copies each staged media source into the archive, then refreshes the
derived data once. Stopped in between, it leaves originals that the browsable
directories lack, which reads as files the user deleted: ``album fix
--rm-upstream`` would delete them, and their staged copies are already gone.
The import writes the marker before its first copy, and album refresh removes
it once the browsable directories and media IDs match the archive again.

While it is there, the operations that delete, move, rewrite or copy the
album's media refuse (:func:`require_complete_import`). Importing again and
refreshing are the ways out, so neither does.

The marker is ``.photree/partial-import.yaml``.
"""

from pathlib import Path

from pydantic import Field

from photree.album.store.protocol import PARTIAL_IMPORT_YAML
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import (
    load_yaml_mapping,
    validate_metadata,
    write_yaml,
)
from photree.foundation.model import PhotreeModel


class PartialImport(PhotreeModel):
    """The import an album's marker says did not finish."""

    media_sources: tuple[str, ...] = Field(
        description="Archive directories the import copies into.",
    )


class PartialImportError(ValueError):
    """An operation was refused because the album's last import did not finish."""

    def __init__(self, album_dir: Path, archive_dirs: tuple[str, ...]) -> None:
        """Build the error from the album and the archives its import copies into."""
        self.album_dir = album_dir
        self.archive_dirs = archive_dirs
        super().__init__(f"Unfinished import of {album_dir}: {', '.join(archive_dirs)}")


def _marker_path(album_dir: Path) -> Path:
    return album_dir / PHOTREE_DIR / PARTIAL_IMPORT_YAML


def find_partial_import(album_dir: Path) -> tuple[str, ...]:
    """
    Return the archive directories an unfinished import copies into, sorted.

    Empty when the album's last import finished.
    """
    path = _marker_path(album_dir)
    raw = load_yaml_mapping(path)
    return (
        validate_metadata(path, PartialImport, raw).media_sources
        if raw is not None
        else ()
    )


def mark_partial_import(album_dir: Path, archive_dirs: tuple[str, ...]) -> None:
    """
    Mark an import into *archive_dirs* as started; ``.photree/`` must exist.

    Those of an earlier import that did not finish are kept.
    """
    marked = sorted({*find_partial_import(album_dir), *archive_dirs})
    write_yaml(
        _marker_path(album_dir),
        PartialImport(media_sources=tuple(marked)).model_dump(
            by_alias=True,
            mode="json",
        ),
    )


def clear_partial_import(album_dir: Path) -> None:
    """Remove the album's marker, if any."""
    _marker_path(album_dir).unlink(missing_ok=True)


def require_complete_import(album_dir: Path) -> None:
    """Raise :class:`PartialImportError` when the album's last import did not finish."""
    archive_dirs = find_partial_import(album_dir)
    if archive_dirs:
        raise PartialImportError(album_dir, archive_dirs)
