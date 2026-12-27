"""
Suggest what the user may want to say about albums: their activities, their kind.

The activities of the GPS tracks an album links to count as its own, as they do for
the themes. An album that lasts a week or more is often pictures only kept together. Its
dates cannot tell, so photree asks, and an answer written in the album ends it.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.curating import CuratedState, load_curated_state
from photree.album.naming import parse_album_name
from photree.dates import date_range, is_date_range
from photree.foundation.activity import Activity
from photree.gps_track.links import load_album_activities

LONG_ALBUM_DAYS = 7
"""How many days an album lasts at least for its kind to be asked."""


class MetadataSuggestionKind(StrEnum):
    """What may be worth saying about an album."""

    NO_ACTIVITIES = auto()
    """It has none, nor does a GPS track of it, so no theme with a filter shows it."""

    LONG_WITHOUT_KIND = auto()
    """It lasts long, and nothing says whether it is miscellaneous."""


@dataclass(frozen=True)
class MetadataSuggestion:
    """Something to say about the album at *album_dir*."""

    kind: MetadataSuggestionKind
    album_dir: Path


def _is_long(album_name: str) -> bool:
    parsed = parse_album_name(album_name)
    days = date_range(parsed.date) if parsed is not None else None
    # A month or a year alone is a date known roughly, not a length.
    return (
        parsed is not None
        and days is not None
        and is_date_range(parsed.date)
        and (days[1] - days[0]).days + 1 >= LONG_ALBUM_DAYS
    )


def _suggest(
    album_name: str,
    state: CuratedState,
    activities: frozenset[Activity],
) -> list[MetadataSuggestionKind]:
    return [
        *([] if activities else [MetadataSuggestionKind.NO_ACTIVITIES]),
        *(
            [MetadataSuggestionKind.LONG_WITHOUT_KIND]
            if state.kind is None and _is_long(album_name)
            else []
        ),
    ]


def suggest_metadata(
    gallery_dir: Path,
    album_dirs: Iterable[Path],
) -> tuple[MetadataSuggestion, ...]:
    """
    Return what may be worth saying about *album_dirs*, of the gallery, in their order.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when a
    curated file cannot be read.
    """
    albums = {str(album_dir): album_dir for album_dir in album_dirs}
    activities = load_album_activities(gallery_dir, albums)
    return tuple(
        MetadataSuggestion(kind, album_dir)
        for key, album_dir in albums.items()
        for kind in _suggest(
            album_dir.name,
            load_curated_state(album_dir),
            activities[key],
        )
    )
