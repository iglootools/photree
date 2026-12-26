"""
Follow the links from the albums' ``.photree/curated/activities.yaml`` to GPS tracks.

The file is the user's own, and photree reads one thing in it: the
``gps-track`` of each entry of its ``recorded`` list, an external ID.
"""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from photree.album.store.curated import activities_path
from photree.foundation.metadata_io import (
    InvalidMetadataError,
    load_yaml_mapping,
    read_or_none,
)
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.store.discovery import discover_gps_tracks
from photree.gps_track.store.metadata import load_gps_track_metadata

_RECORDED = "recorded"
_GPS_TRACK = "gps-track"


@dataclass(frozen=True)
class GpsLinkIssue:
    """
    A link of the file at *path* to no GPS track of the gallery.

    *error* is set instead of *link* when the file cannot be read.
    """

    path: Path
    link: str = ""
    error: InvalidMetadataError | None = None


def parse_gps_links(activities: dict[str, object]) -> tuple[str, ...]:
    """Return the GPS track IDs *activities* links to, as they are written."""
    recorded = activities.get(_RECORDED)
    return (
        tuple(
            str(entry[_GPS_TRACK])
            for entry in recorded
            if isinstance(entry, dict) and _GPS_TRACK in entry
        )
        if isinstance(recorded, list)
        else ()
    )


def _check_album(album_dir: Path, known_ids: Collection[str]) -> list[GpsLinkIssue]:
    path = activities_path(album_dir)
    try:
        activities = load_yaml_mapping(path)
    except InvalidMetadataError as exc:
        return [GpsLinkIssue(path, error=exc)]
    return [
        GpsLinkIssue(path, link)
        for link in parse_gps_links(activities or {})
        if link not in known_ids
    ]


def check_gps_links(
    album_dirs: Iterable[Path],
    known_ids: Collection[str],
) -> tuple[GpsLinkIssue, ...]:
    """
    Find the links of *album_dirs* that lead to none of *known_ids*.

    *known_ids* are external IDs, of GPS tracks and of their recordings.
    """
    return tuple(i for d in album_dirs for i in _check_album(d, known_ids))


def _tracks_by_link(gallery_dir: Path) -> dict[str, Path]:
    """Map the ID of each GPS track, and of its recordings, to its directory."""
    return {
        link: track_dir
        for track_dir in discover_gps_tracks(gallery_dir)
        if (metadata := read_or_none(load_gps_track_metadata, track_dir)) is not None
        for link in (
            format_gps_track_external_id(metadata.id),
            *map(format_gps_recording_external_id, metadata.recordings),
        )
    }


def load_linked_gps_tracks(
    gallery_dir: Path,
    albums: Mapping[str, Path],
) -> dict[str, tuple[Path, ...]]:
    """
    Return the directories of the GPS tracks each of *albums* links to, by its ID.

    An album without any is left out. So are a link that leads nowhere and a file
    that cannot be read: ``gallery check`` reports them.
    """
    tracks = _tracks_by_link(gallery_dir)
    if not tracks:
        return {}
    linked = {
        album_id: tuple(
            dict.fromkeys(
                tracks[link] for link in parse_gps_links(raw) if link in tracks
            ),
        )
        for album_id, album_dir in albums.items()
        for raw in [read_or_none(load_yaml_mapping, activities_path(album_dir)) or {}]
    }
    return {album_id: found for album_id, found in linked.items() if found}
