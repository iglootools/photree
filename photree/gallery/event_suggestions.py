"""
Suggest the event an album may belong to, from its dates.

These are guesses: an album can fall within a trip and have nothing to do with
it. So no check fails on them, and nothing applies them by itself.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.album.naming import parse_album_name
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.metadata import load_album_metadata
from photree.collection.naming import parse_collection_name
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionKind
from photree.dates import DateRange, date_range, range_contains
from photree.foundation.layout import COLLECTIONS_DIR


@dataclass(frozen=True)
class EventSuggestion:
    """An album that is in no event, and the event whose dates hold its own."""

    album: Path
    album_id: str
    event: Path
    event_id: str


def find_narrowest(inner: DateRange, ranges: Mapping[Path, DateRange]) -> Path | None:
    """
    Return the shortest of *ranges* that holds *inner* whole, if any does.

    A nested event is shorter than the one holding it, so the album is suggested
    for the nested one. Between equals, the first.
    """
    return min(
        (path for path, outer in ranges.items() if range_contains(outer, inner)),
        key=lambda path: ranges[path][1] - ranges[path][0],
        default=None,
    )


def _ranges(dates: Sequence[tuple[Path, str | None]]) -> dict[Path, DateRange]:
    return {
        path: rng
        for path, spec in dates
        if spec is not None and (rng := date_range(spec)) is not None
    }


def suggest_events(gallery_dir: Path) -> tuple[EventSuggestion, ...]:
    """
    Return the albums in no event that fall within one, by event then by album.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when an
    album or a collection cannot be read.
    """
    events = {
        d: metadata
        for d in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if find_collection_kind(d.resolve()) is CollectionKind.EVENT
        and (metadata := load_collection_metadata(d)) is not None
    }
    in_an_event = {a for metadata in events.values() for a in metadata.albums}
    event_ranges = _ranges([(d, parse_collection_name(d.name).date) for d in events])
    album_ranges = _ranges(
        [
            (d, parsed.date if parsed is not None else None)
            for d in discover_gallery_albums(gallery_dir)
            for parsed in [parse_album_name(d.name)]
        ],
    )
    found = [
        EventSuggestion(album, metadata.id, event, events[event].id)
        for album, rng in album_ranges.items()
        if (event := find_narrowest(rng, event_ranges)) is not None
        and (metadata := load_album_metadata(album)) is not None
        and metadata.id not in in_an_event
    ]
    return tuple(sorted(found, key=lambda s: (s.event.name, s.album.name)))
