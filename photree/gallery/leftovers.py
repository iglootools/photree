"""Find the temporary files killed writes left in the gallery, outside its albums."""

from pathlib import Path

from photree.common.fs import find_temp_files, matching_subdirectories
from photree.foundation.layout import COLLECTIONS_DIR, PHOTREE_DIR
from photree.gallery.faces.manifest import gallery_faces_dir


def find_gallery_temp_files(gallery_dir: Path) -> tuple[Path, ...]:
    """
    Return the temporary files a killed write left beside photree's own.

    The file each was replacing is whole, and the next write overwrites them, so
    they are safe to delete. Those inside an album are the album check's.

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
