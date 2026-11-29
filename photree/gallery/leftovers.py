"""
Find what an interrupted run left in the gallery, outside its albums.

Discovery never enters ``.photree/``, so nothing an interrupted operation
leaves in the gallery's staging area is seen by the album or collection checks.
The albums an interrupted reimport or rename hides there are
:func:`~photree.album.store.hidden_names.find_stranded_albums`'s, and what is
left inside an album is the album check's; this module finds the rest, as
data for ``gallery check`` to render. It only reads: deleting a leftover is
the user's call, or the next run's.
"""

from dataclasses import dataclass
from pathlib import Path

from photree.album.store.hidden_names import find_interrupted_imports
from photree.collection.store.hidden_names import (
    StrandedCollectionMove,
    find_stranded_collection_moves,
)


@dataclass(frozen=True)
class GalleryLeftovers:
    """What interrupted runs left in the gallery, outside its albums."""

    stranded_collection_moves: tuple[StrandedCollectionMove, ...] = ()
    """
    Collections a refresh left in the staging area: errors.

    Each is hidden from every command, and ``gallery refresh`` refuses to run
    until it is renamed back to where it belongs.
    """

    interrupted_imports: tuple[Path, ...] = ()
    """
    Partial album copies a killed gallery import left: warnings.

    The next import of the album deletes its copy, and the user may.
    """

    @property
    def has_errors(self) -> bool:
        """Return whether a leftover needs fixing before the gallery is sound."""
        return bool(self.stranded_collection_moves)

    @property
    def has_warnings(self) -> bool:
        """Return whether a leftover is safe to delete, or to leave to the next run."""
        return bool(self.interrupted_imports)


def find_gallery_leftovers(gallery_dir: Path) -> GalleryLeftovers:
    """Return what interrupted runs left in *gallery_dir*, outside its albums."""
    return GalleryLeftovers(
        stranded_collection_moves=find_stranded_collection_moves(gallery_dir),
        interrupted_imports=find_interrupted_imports(gallery_dir),
    )
