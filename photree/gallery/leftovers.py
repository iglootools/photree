"""Find the temporary files killed writes left in the gallery, outside its albums."""

from pathlib import Path

from photree.common.fs import find_temp_files, matching_subdirectories
from photree.foundation.layout import COLLECTIONS_DIR, GPS_TRACKS_DIR, PHOTREE_DIR
from photree.gallery.faces.manifest import gallery_faces_dir
from photree.gps_track.store.discovery import is_gps_track, list_sources


def find_gallery_temp_files(gallery_dir: Path) -> tuple[Path, ...]:
    """
    Return the temporary files a killed write left beside photree's own.

    The file each was replacing is whole, and the next write overwrites them, so
    they are safe to delete. Those inside an album are the album check's.

    ``gallery.yaml`` and each ``collection.yaml`` are written through a
    temporary file in their ``.photree/``, and the gallery's face index files
    through one beside them in ``.photree/faces/``. A collection is looked for
    by its ``.photree/`` rather than its ``collection.yaml``, which a write
    killed while creating it never put in place. A GPS track has two such places:
    its ``.photree/``, and its source directories, where an import copies a file.
    """
    collections = matching_subdirectories(
        gallery_dir / COLLECTIONS_DIR,
        lambda d: (d / PHOTREE_DIR).is_dir(),
    )
    gps_tracks = matching_subdirectories(
        gallery_dir / GPS_TRACKS_DIR,
        lambda d: is_gps_track(d) or (d / PHOTREE_DIR).is_dir(),
    )
    return tuple(
        temp
        for directory in (
            gallery_dir / PHOTREE_DIR,
            gallery_faces_dir(gallery_dir),
            *(col_dir / PHOTREE_DIR for col_dir in collections),
            *(
                d
                for track in gps_tracks
                for d in (track / PHOTREE_DIR, *_source_dirs(track))
            ),
        )
        for temp in find_temp_files(directory)
    )


def _source_dirs(gps_track_dir: Path) -> tuple[Path, ...]:
    return tuple(gps_track_dir / source for source in list_sources(gps_track_dir))
