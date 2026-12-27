"""
Follow the links from the albums' ``.photree/curated/activities.yaml`` to GPS tracks.

The file is the user's own. Each entry of its ``recorded`` list links to a GPS
track, or to one recording, by the external ID in its ``gps-track``. Its
``activities``, when it has some, replace those of the track for this album.
"""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.album.store.curated import (
    CuratedLayoutError,
    activities_path,
    add_entries,
    parse_activity_types,
    plan_entries,
)
from photree.foundation.activity import Activity
from photree.foundation.ids import ExternalId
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
from photree.gps_track.store.protocol import GpsTrackMetadata

_RECORDED = "recorded"
_GPS_TRACK = "gps-track"
_ACTIVITIES = "activities"

_ON_THE_WAY = frozenset({"walk"})
"""What a recording says that tells nothing of an album: one walks to a dinner too."""


@dataclass(frozen=True)
class GpsLinkIssue:
    """
    A link of the file at *path* to no GPS track of the gallery.

    *error* is set instead of *link* when the file cannot be read.
    """

    path: Path
    link: str = ""
    error: InvalidMetadataError | None = None


def add_gps_links(album_dir: Path, links: Sequence[str]) -> None:
    """Link *album_dir* to the GPS tracks of *links* it does not link to yet."""
    add_entries(album_dir, _RECORDED, _GPS_TRACK, links)


def find_link_obstacle(
    album_dir: Path,
) -> InvalidMetadataError | CuratedLayoutError | None:
    """Return what keeps links from being added to *album_dir*, if anything."""
    try:
        plan_entries(album_dir, _RECORDED, _GPS_TRACK, ["any"])
    except (InvalidMetadataError, CuratedLayoutError) as exc:
        return exc
    return None


def _linked_entries(activities: dict[str, object]) -> list[dict[str, object]]:
    recorded = activities.get(_RECORDED)
    return (
        [e for e in recorded if isinstance(e, dict) and _GPS_TRACK in e]
        if isinstance(recorded, list)
        else []
    )


def parse_gps_links(activities: dict[str, object]) -> tuple[str, ...]:
    """Return the GPS track IDs *activities* links to, as they are written."""
    return tuple(str(entry[_GPS_TRACK]) for entry in _linked_entries(activities))


def find_album_activities(
    activities: dict[str, object],
    tracks: Mapping[str, Collection[Activity]],
) -> frozenset[Activity]:
    """
    Return what was done in an album, from the content of its ``activities.yaml``.

    That is the types it lists, and the activities of each GPS track it links to:
    those of *tracks*, by link, unless the entry has its own.
    """
    own = [
        (str(entry[_GPS_TRACK]), entry.get(_ACTIVITIES))
        for entry in _linked_entries(activities)
    ]
    return parse_activity_types(activities).union(
        *(
            (Activity(str(a)) for a in written)
            if isinstance(written, list)
            else tracks.get(link, ())
            for link, written in own
        ),
    )


def _check_album(
    album_dir: Path,
    known_ids: Collection[ExternalId],
) -> list[GpsLinkIssue]:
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
    known_ids: Collection[ExternalId],
) -> tuple[GpsLinkIssue, ...]:
    """
    Find the links of *album_dirs* that lead to none of *known_ids*.

    *known_ids* are external IDs, of GPS tracks and of their recordings.
    """
    return tuple(i for d in album_dirs for i in _check_album(d, known_ids))


def _load_tracks(gallery_dir: Path) -> list[tuple[Path, GpsTrackMetadata]]:
    return [
        (track_dir, metadata)
        for track_dir in discover_gps_tracks(gallery_dir)
        if (metadata := read_or_none(load_gps_track_metadata, track_dir)) is not None
    ]


def load_linked_gps_tracks[K](
    gallery_dir: Path,
    albums: Mapping[K, Path],
) -> dict[K, tuple[Path, ...]]:
    """
    Return the directories of the GPS tracks each of *albums* links to, by its key.

    An album without any is left out. So are a link that leads nowhere and a file
    that cannot be read: ``gallery check`` reports them.
    """
    # A link is plain text, which may be no ID.
    tracks: dict[str, Path] = {
        link: track_dir
        for track_dir, metadata in _load_tracks(gallery_dir)
        for link in (
            format_gps_track_external_id(metadata.id),
            *map(format_gps_recording_external_id, metadata.recordings),
        )
    }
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


def _find_telling(
    metadata: GpsTrackMetadata,
    recorded: Iterable[Activity],
) -> tuple[Activity, ...]:
    """Return the activities of a track that count for an album linked to it."""
    return (
        metadata.activities
        if metadata.activities is not None
        else tuple(a for a in recorded if a not in _ON_THE_WAY)
    )


def load_album_activities[K](
    gallery_dir: Path,
    albums: Mapping[K, Path],
) -> dict[K, frozenset[Activity]]:
    """
    Return what was done in each of *albums*, by its key.

    The activities of the GPS tracks it links to count as its own, but for a walk
    that only the recordings tell of. A link that leads nowhere, or a file that
    cannot be read, adds nothing: ``gallery check`` reports them.
    """
    tracks: dict[str, tuple[Activity, ...]] = {
        link: activities
        for _, metadata in _load_tracks(gallery_dir)
        for link, activities in (
            (
                format_gps_track_external_id(metadata.id),
                _find_telling(metadata, metadata.find_activities()),
            ),
            *(
                (
                    format_gps_recording_external_id(recording_id),
                    _find_telling(metadata, recording.activities),
                )
                for recording_id, recording in metadata.recordings.items()
            ),
        )
    }
    return {
        album_id: find_album_activities(
            read_or_none(load_yaml_mapping, activities_path(album_dir)) or {},
            tracks,
        )
        for album_id, album_dir in albums.items()
    }
