"""
Check the links from the albums' ``.photree/curated/activities.yaml`` to GPS tracks.

The file is the user's own, and photree reads one thing in it: the
``gps-track`` of each entry of its ``recorded`` list, an external ID.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

from photree.album.store.protocol import CURATED_DIR
from photree.foundation.ids import ExternalId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import InvalidMetadataError, load_yaml_mapping

ACTIVITIES_YAML = "activities.yaml"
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


def _check_album(
    album_dir: Path,
    known_ids: Collection[ExternalId],
) -> list[GpsLinkIssue]:
    path = album_dir / PHOTREE_DIR / CURATED_DIR / ACTIVITIES_YAML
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
