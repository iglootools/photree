"""
Suggest the event an album, or another event, may belong to, from its dates.

These are guesses: an album can fall within a trip and have nothing to do with
it. So no check fails on them, and nothing applies them by itself.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.album.naming import parse_album_name
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.metadata import load_album_metadata
from photree.collection.membership import closes_cycle
from photree.collection.naming import parse_collection_name
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionKind, MemberId, MemberType
from photree.dates import (
    DateRange,
    date_range,
    is_date_range,
    is_day_precision,
    range_contains,
)
from photree.foundation.ids import CollectionId
from photree.foundation.layout import COLLECTIONS_DIR


@dataclass(frozen=True)
class EventSuggestion:
    """An album or an event in no event, and the event whose dates hold its own."""

    member_type: MemberType
    member: Path
    member_id: MemberId
    event: Path
    event_id: CollectionId


def find_narrowest(inner: DateRange, ranges: Mapping[Path, DateRange]) -> Path | None:
    """
    Return the shortest of *ranges* that holds *inner* whole, if any does.

    A nested event is shorter than the one holding it, so the nested one is
    suggested. Between equals, the first.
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
    Return what is in no event and falls within one, by event then by name.

    An event is only suggested for a longer one: two of the same dates are as
    likely two occasions of one day. Nothing is suggested for an event dated by a
    month or a year alone, whose days are not known, nor for the one a refresh
    keeps for a single album: the album is suggested in its place.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when an
    album or a collection cannot be read.
    """
    every_event = {
        d: metadata
        for d in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if find_collection_kind(d.resolve()) is CollectionKind.EVENT
        and (metadata := load_collection_metadata(d)) is not None
    }
    # The event a refresh keeps for an album says no more than the album does.
    events = {d: m for d, m in every_event.items() if not m.follows_its_album}
    nested = {metadata.id: metadata.collections for metadata in events.values()}
    listed = {
        member_id
        for metadata in events.values()
        for member_id in (*metadata.albums, *metadata.collections)
    }
    held = {
        *listed,
        *(a for m in every_event.values() if m.id in listed for a in m.albums),
    }
    event_dates = {d: parse_collection_name(d.name).date for d in events}
    event_ranges = _ranges(list(event_dates.items()))
    # A month alone is the date of an event known roughly, not all of its days.
    holding = {
        d: days
        for d, days in event_ranges.items()
        for spec in [event_dates[d]]
        if spec is not None and (is_date_range(spec) or is_day_precision(spec))
    }
    album_ranges = _ranges(
        [
            (d, parsed.date if parsed is not None else None)
            for d in discover_gallery_albums(gallery_dir)
            for parsed in [parse_album_name(d.name)]
        ],
    )

    def longer_than(event: Path) -> dict[Path, DateRange]:
        first, last = event_ranges[event]
        return {
            other: days
            for other, days in holding.items()
            if days[1] - days[0] > last - first
            and not closes_cycle(events[other].id, events[event].id, nested)
        }

    of_albums = [
        EventSuggestion(MemberType.ALBUM, album, metadata.id, event, events[event].id)
        for album, days in album_ranges.items()
        if (event := find_narrowest(days, holding)) is not None
        and (metadata := load_album_metadata(album)) is not None
        and metadata.id not in held
    ]
    of_events = [
        EventSuggestion(
            MemberType.COLLECTION,
            inner,
            events[inner].id,
            event,
            events[event].id,
        )
        for inner, days in event_ranges.items()
        if events[inner].id not in held
        and (event := find_narrowest(days, longer_than(inner))) is not None
    ]
    return tuple(
        sorted([*of_albums, *of_events], key=lambda s: (s.event.name, s.member.name)),
    )
