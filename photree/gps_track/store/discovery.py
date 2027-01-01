"""Find the GPS tracks of a gallery, their recordings, and the files out of place."""

import re
from datetime import datetime
from pathlib import Path

from photree.common.fs import (
    list_dirs,
    list_files,
    matching_subdirectories,
    partition_subdirectories,
)
from photree.foundation.layout import GPS_TRACKS_DIR
from photree.gps_track.store.metadata import gps_track_metadata_path

_START_RE = re.compile(r"^(\d{8}T\d{6}Z)(?: - .+)?$")


def is_gps_track_name(name: str) -> bool:
    """Return whether *name* starts with a time, as that of a GPS track does."""
    match = _START_RE.match(name)
    try:
        return match is not None and bool(datetime.fromisoformat(match[1]))
    except ValueError:
        return False


def is_gps_track(directory: Path) -> bool:
    """
    Check if a directory below ``gps-tracks/`` is a GPS track.

    Its name is enough, so that one created by hand is found before it has
    metadata, and its metadata is enough, so that a bad name is reported.
    """
    return gps_track_metadata_path(directory).is_file() or is_gps_track_name(
        directory.name,
    )


def discover_gps_tracks(gallery_dir: Path) -> list[Path]:
    """Return the GPS track directories of the gallery, at any depth."""
    return matching_subdirectories(gallery_dir / GPS_TRACKS_DIR, is_gps_track)


def find_unfiled_files(gallery_dir: Path) -> tuple[Path, ...]:
    """Return the files under ``gps-tracks/`` that are in no GPS track."""
    base_dir = gallery_dir / GPS_TRACKS_DIR
    _, others = partition_subdirectories(base_dir, is_gps_track)
    return tuple(d / name for d in (base_dir, *others) for name in list_files(d))


def list_recordings(gps_track_dir: Path) -> list[str]:
    """Return the names of the track's recordings: every visible file it holds."""
    return list_files(gps_track_dir)


def find_misplaced_files(gps_track_dir: Path) -> list[str]:
    """Return the track's visible files that are in a directory inside it."""
    return [
        path.relative_to(gps_track_dir).as_posix()
        for name in list_dirs(gps_track_dir)
        for path in sorted((gps_track_dir / name).rglob("*"))
        if path.is_file() and not path.name.startswith(".")
    ]
