"""Find the GPS tracks of a gallery, their recordings, and the files out of place."""

from pathlib import Path

from photree.album.staging import TO_IMPORT_PREFIX
from photree.common.fs import (
    list_dirs,
    list_files,
    matching_subdirectories,
    partition_subdirectories,
)
from photree.foundation.layout import GPS_TRACKS_DIR
from photree.gps_track.naming import parse_gps_track_name
from photree.gps_track.store.metadata import gps_track_metadata_path


def is_gps_track(directory: Path) -> bool:
    """
    Check if a directory below ``gps-tracks/`` is a GPS track.

    Its name is enough, so that one created by hand is found before it has
    metadata, and its metadata is enough, so that a bad name is reported.
    """
    return (
        gps_track_metadata_path(directory).is_file()
        or parse_gps_track_name(directory.name) is not None
    )


def discover_gps_tracks(gallery_dir: Path) -> list[Path]:
    """Return the GPS track directories of the gallery, at any depth."""
    return matching_subdirectories(gallery_dir / GPS_TRACKS_DIR, is_gps_track)


def find_unfiled_files(gallery_dir: Path) -> tuple[Path, ...]:
    """Return the files under ``gps-tracks/`` that are in no GPS track."""
    base_dir = gallery_dir / GPS_TRACKS_DIR
    _, others = partition_subdirectories(base_dir, is_gps_track)
    return tuple(d / name for d in (base_dir, *others) for name in list_files(d))


def list_sources(gps_track_dir: Path) -> list[str]:
    """Return the names of the track's source directories, such as ``oregon-550``."""
    return [
        name
        for name in list_dirs(gps_track_dir)
        if not name.startswith(TO_IMPORT_PREFIX)
    ]


def list_recordings(gps_track_dir: Path) -> list[str]:
    """Return the track's recordings, each as ``<source>/<file name>``."""
    return [
        f"{source}/{name}"
        for source in list_sources(gps_track_dir)
        for name in list_files(gps_track_dir / source)
    ]


def find_misplaced_files(gps_track_dir: Path) -> list[str]:
    """Return the track's files that are not directly in a source directory."""
    nested = (
        gps_track_dir / source / name
        for source in list_sources(gps_track_dir)
        for name in list_dirs(gps_track_dir / source)
    )
    return [
        *list_files(gps_track_dir),
        *(
            path.relative_to(gps_track_dir).as_posix()
            for directory in nested
            for path in sorted(directory.rglob("*"))
            if path.is_file() and not path.name.startswith(".")
        ),
    ]
