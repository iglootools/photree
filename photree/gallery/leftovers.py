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
from photree.common.fs import find_temp_files, matching_subdirectories
from photree.foundation.layout import COLLECTIONS_DIR, PHOTREE_DIR
from photree.gallery.faces.manifest import gallery_faces_dir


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

    temp_files: tuple[Path, ...] = ()
    """
    Temporary files a write killed before its rename left: warnings.

    The file they were replacing is whole, and the next write overwrites
    them, so they are safe to delete.
    """

    @property
    def has_errors(self) -> bool:
        """Return whether a leftover needs fixing before the gallery is sound."""
        return bool(self.stranded_collection_moves)

    @property
    def has_warnings(self) -> bool:
        """Return whether a leftover is safe to delete, or to leave to the next run."""
        return bool(self.interrupted_imports or self.temp_files)


def find_gallery_leftovers(gallery_dir: Path) -> GalleryLeftovers:
    """Return what interrupted runs left in *gallery_dir*, outside its albums."""
    return GalleryLeftovers(
        stranded_collection_moves=find_stranded_collection_moves(gallery_dir),
        interrupted_imports=find_interrupted_imports(gallery_dir),
        temp_files=_find_temp_files(gallery_dir),
    )


def _find_temp_files(gallery_dir: Path) -> tuple[Path, ...]:
    """
    Return the temporary files beside the gallery's and collections' metadata.

    ``gallery.yaml`` and each ``collection.yaml`` are written through a
    temporary file in their ``.photree/``, and the gallery's face index files
    through one beside them in ``.photree/faces/``. A collection is looked for
    by its ``.photree/`` rather than its ``collection.yaml``, which a write
    killed while creating it never put in place.
    """
    collections = matching_subdirectories(
        gallery_dir / COLLECTIONS_DIR,
        lambda d: (d / PHOTREE_DIR).is_dir(),
    )
    return tuple(
        temp
        for directory in (
            gallery_dir / PHOTREE_DIR,
            gallery_faces_dir(gallery_dir),
            *(col_dir / PHOTREE_DIR for col_dir in collections),
        )
        for temp in find_temp_files(directory)
    )
