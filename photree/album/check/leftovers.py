"""
Check an album for what an interrupted run left in it.

What these runs leave is under the album's ``.photree/``, which the structure
checks skip, so it is looked for here. The check only reads:
deleting a leftover is the user's call, or the next run's.
"""

from dataclasses import dataclass
from pathlib import Path

from photree.album.exif_cache.store import exif_cache_dir
from photree.album.faces.protocol import FACES_DIR
from photree.album.importer.archive_copy import find_interrupted_import
from photree.album.store.incomplete import find_incomplete_marks
from photree.album.store.partial_import import find_partial_import
from photree.album.store.protocol import MEDIA_IDS_DIR
from photree.common.fs import find_temp_files
from photree.foundation.layout import PHOTREE_DIR


@dataclass(frozen=True)
class AlbumLeftoversCheck:
    """What interrupted runs left in an album."""

    incomplete_dirs: tuple[str, ...] = ()
    """
    Browsable or JPEG directories a refresh left incomplete: errors.

    Their gaps look like files the user removed, so ``album fix
    --rm-upstream`` refuses to trust them until a refresh rebuilds them.
    """

    partial_import: tuple[str, ...] = ()
    """
    Archive directories an import that did not finish copies into: errors.

    The operations that delete, move, rewrite or copy the album's media refuse
    until the import is run again or the album refreshed.
    """

    interrupted_import: str | None = None
    """
    The copies an album import killed while copying left, under
    ``.photree/``, relative to the album: a warning.

    The next import of the album deletes them, and the user may.
    """

    @property
    def success(self) -> bool:
        """Return whether no leftover needs fixing."""
        return not self.incomplete_dirs and not self.partial_import

    temp_files: tuple[str, ...] = ()
    """
    Temporary files a write killed before its rename left, relative to the
    album: a warning.

    The file they were replacing is whole, photree never reads them, and the
    next write of the same file replaces them, so they are safe to delete.
    """

    @property
    def warning_paths(self) -> tuple[str, ...]:
        """Return the album-relative paths of the leftovers that are only warnings."""
        return (
            *(
                (f"{self.interrupted_import}/",)
                if self.interrupted_import is not None
                else ()
            ),
            *self.temp_files,
        )

    @property
    def has_warnings(self) -> bool:
        """Return whether a leftover is safe to delete, or to leave to the next run."""
        return bool(self.warning_paths)

    @property
    def is_clean(self) -> bool:
        """Return whether interrupted runs left nothing at all."""
        return self.success and not self.has_warnings


def check_album_leftovers(album_dir: Path) -> AlbumLeftoversCheck:
    """Return what interrupted runs left in *album_dir*."""
    interrupted_import = find_interrupted_import(album_dir)
    return AlbumLeftoversCheck(
        incomplete_dirs=find_incomplete_marks(album_dir),
        partial_import=find_partial_import(album_dir),
        interrupted_import=(
            str(interrupted_import.relative_to(album_dir))
            if interrupted_import is not None
            else None
        ),
        temp_files=tuple(
            str(temp.relative_to(album_dir)) for temp in _find_temp_files(album_dir)
        ),
    )


def _find_temp_files(album_dir: Path) -> tuple[Path, ...]:
    """
    Return the temporary files under the album's ``.photree/``.

    ``album.yaml``, the media IDs, the EXIF cache and the face state are each
    written through a temporary file beside them under ``.photree/``, and an
    iOS selection CSV through one in ``.photree/`` itself. The album directory
    is the user's, so a ``.tmp`` file there is never photree's.
    """
    photree_dir = album_dir / PHOTREE_DIR
    return tuple(
        temp
        for directory in (
            photree_dir,
            photree_dir / MEDIA_IDS_DIR,
            exif_cache_dir(album_dir),
            photree_dir / FACES_DIR,
        )
        for temp in find_temp_files(directory)
    )
