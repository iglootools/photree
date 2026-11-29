"""
Check an album for what an interrupted run left in it.

What these runs leave is under the album's ``.photree/``, which the structure
checks skip, so it is looked for here. The check only reads:
deleting a leftover is the user's call, or the next run's.
"""

from dataclasses import dataclass
from pathlib import Path

from photree.album.importer.archive_copy import find_interrupted_import
from photree.album.store.incomplete import find_incomplete_marks


@dataclass(frozen=True)
class AlbumLeftoversCheck:
    """What interrupted runs left in an album."""

    incomplete_dirs: tuple[str, ...] = ()
    """
    Browsable or JPEG directories a refresh left incomplete: errors.

    Their gaps look like files the user removed, so ``album fix
    --rm-upstream`` refuses to trust them until a refresh rebuilds them.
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
        return not self.incomplete_dirs

    @property
    def warning_paths(self) -> tuple[str, ...]:
        """Return the album-relative paths of the leftovers that are only warnings."""
        return (
            (f"{self.interrupted_import}/",)
            if self.interrupted_import is not None
            else ()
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
        interrupted_import=(
            str(interrupted_import.relative_to(album_dir))
            if interrupted_import is not None
            else None
        ),
    )
