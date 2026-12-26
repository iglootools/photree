"""
Find the event that an album's series names.

A series is read once, when ``gallery import`` brings a new album in: it says
which event the album is part of, and saves listing it there by hand. Nothing
reads it afterwards, so an album moved to another event stays there.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import reduce
from itertools import groupby
from operator import itemgetter
from pathlib import Path

from photree.album.naming import ParsedAlbumName
from photree.collection.id import generate_collection_id
from photree.collection.naming import event_target_dir, parse_collection_name
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionKind, CollectionMetadata
from photree.dates import DateRange, compute_covering_date, date_range
from photree.foundation.layout import COLLECTIONS_DIR
from photree.foundation.metadata_io import read_or_none
from photree.foundation.name_rules import normalize_text

MAX_GAP = timedelta(days=7)
"""How far apart two parts of one event may be: a yearly event is several."""


@dataclass(frozen=True)
class EventToJoin:
    """The event an imported album goes into: its directory, made if it *is_new*."""

    path: Path
    is_new: bool


@dataclass(frozen=True)
class ExistingEvent:
    """An event of the gallery, and the albums it lists."""

    path: Path
    albums: tuple[str, ...]


@dataclass(frozen=True)
class _Cluster:
    """Albums of one series that follow each other closely, and their dates."""

    keys: tuple[Path, ...]
    dates: tuple[str, ...]
    days: DateRange


def _gap(a: DateRange, b: DateRange) -> timedelta:
    """Return the time between two ranges, nothing when they overlap."""
    return max(b[0] - a[1], a[0] - b[1], timedelta(0))


def _add(clusters: tuple[_Cluster, ...], album: _Cluster) -> tuple[_Cluster, ...]:
    """Add *album* to the last of *clusters* when close to it, else after them."""
    match clusters:
        case (*others, last) if _gap(last.days, album.days) <= MAX_GAP:
            joined = replace(
                last,
                keys=(*last.keys, *album.keys),
                dates=(*last.dates, *album.dates),
                days=(last.days[0], max(last.days[1], album.days[1])),
            )
            return (*others, joined)
        case _:
            return (*clusters, album)


def _clusters(albums: Iterable[tuple[Path, str]]) -> tuple[_Cluster, ...]:
    """Split the albums of one series, each with its date, where they are far apart."""
    single = [
        _Cluster((key,), (spec,), days)
        for key, spec in albums
        for days in [date_range(spec)]
        if days is not None
    ]
    by_date = sorted(single, key=lambda c: c.days)
    return reduce(_add, by_date, ())


def _nearest(
    cluster: _Cluster,
    title: str,
    events: Sequence[ExistingEvent],
) -> Path | None:
    """
    Return the event named *title* closest to *cluster*, if one is close enough.

    One without a date holds nothing yet, so it was made for these albums: it is
    taken when no other fits.
    """
    named = [
        (_gap(cluster.days, days) if days is not None else MAX_GAP, days is None, path)
        for path, parsed in (
            (e.path, parse_collection_name(e.path.name)) for e in events
        )
        if normalize_text(parsed.title) == title
        for days in [date_range(parsed.date) if parsed.date is not None else None]
    ]
    near = [candidate for candidate in named if candidate[0] <= MAX_GAP]
    return min(near)[2] if near else None


def plan_series_events(
    gallery_dir: Path,
    albums: Mapping[Path, ParsedAlbumName],
    events: Sequence[ExistingEvent],
) -> dict[Path, EventToJoin]:
    """
    Return the event each of *albums* goes into, for those that have a series.

    It is the event of that title, among *events*, at most :data:`MAX_GAP`
    away. Without one, the albums of a series that are as close to each other
    get a new event, dated after them.
    """
    with_series = sorted(
        (
            (normalize_text(parsed.series), key, parsed.date)
            for key, parsed in albums.items()
            if parsed.series is not None
        ),
        key=itemgetter(0),
    )
    return {
        key: (
            EventToJoin(existing, is_new=False)
            if existing is not None
            else EventToJoin(
                event_target_dir(
                    gallery_dir,
                    f"{compute_covering_date(cluster.dates)} - {title}",
                ),
                is_new=True,
            )
        )
        for title, group in groupby(with_series, key=itemgetter(0))
        for cluster in _clusters((key, spec) for _, key, spec in group)
        for existing in [_nearest(cluster, title, events)]
        for key in cluster.keys
    }


def read_events(gallery_dir: Path) -> tuple[ExistingEvent, ...]:
    """
    Return the events of the gallery.

    One that cannot be read is left out: the refresh that follows an import
    reports it.
    """
    return tuple(
        ExistingEvent(path, tuple(metadata.albums))
        for path in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if find_collection_kind(path.resolve()) is CollectionKind.EVENT
        and (metadata := read_or_none(load_collection_metadata, path)) is not None
    )


def join_event(event: EventToJoin, album_id: str) -> None:
    """List the album in *event*, created when it does not exist yet."""
    metadata = load_collection_metadata(event.path)
    if metadata is None:
        metadata = CollectionMetadata(id=generate_collection_id())
    if album_id not in metadata.albums:
        save_collection_metadata(
            event.path,
            metadata.model_copy(update={"albums": [*metadata.albums, album_id]}),
        )
