"""
Check an album for what an interrupted run left in it.

What these runs leave is under the album's ``.photree/``, which the structure
checks skip, so it is looked for here. The check only reads:
deleting a leftover is the user's call, or the next run's.
"""

from dataclasses import dataclass
from pathlib import Path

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

    @property
    def success(self) -> bool:
        """Return whether no leftover needs fixing."""
        return not self.incomplete_dirs


def check_album_leftovers(album_dir: Path) -> AlbumLeftoversCheck:
    """Return what interrupted runs left in *album_dir*."""
    return AlbumLeftoversCheck(incomplete_dirs=find_incomplete_marks(album_dir))
