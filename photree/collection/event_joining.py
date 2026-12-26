"""
Find the event that an imported album goes into: the one given, or its series'.

Either is read once, when ``gallery import`` brings a new album in. Nothing reads
an album's series afterwards, so an album moved to another event stays there.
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
from photree.collection.membership import closes_cycle
from photree.collection.naming import (
    event_target_dir,
    normalize_collection_name,
    parse_collection_name,
    reconstruct_collection_name,
)
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionKind,
    CollectionMetadata,
    MemberId,
    MemberType,
)
from photree.dates import DateRange, compute_covering_date, date_range
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId
from photree.foundation.layout import COLLECTIONS_DIR
from photree.foundation.metadata_io import read_or_none
from photree.foundation.name_rules import NameRules, normalize_text

MAX_GAP = timedelta(days=7)
"""How far apart two parts of one event may be: a yearly event is several."""


@dataclass(frozen=True)
class EventToJoin:
    """
    The event an imported album goes into: its directory, made if it *is_new*.

    It is nested in the event *within*, when one is given, and gets *activities*
    beside its own.
    """

    path: Path
    is_new: bool
    within: EventToJoin | None = None
    activities: tuple[Activity, ...] = ()

    def with_activities(self, activities: tuple[Activity, ...]) -> EventToJoin:
        """Return this event with *activities* given to the outermost one."""
        return (
            replace(self, activities=activities)
            if self.within is None
            else replace(self, within=self.within.with_activities(activities))
        )


@dataclass(frozen=True)
class NestedElsewhere:
    """An event that cannot be nested where asked: *holder* holds it."""

    event: Path
    holder: Path


@dataclass(frozen=True)
class ExistingEvent:
    """An event of the gallery, and the albums and events it lists."""

    path: Path
    id: CollectionId
    albums: tuple[AlbumId, ...] = ()
    collections: tuple[CollectionId, ...] = ()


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
    days: DateRange,
    title: str,
    events: Sequence[ExistingEvent],
) -> ExistingEvent | None:
    """
    Return the event named *title* closest to *days*, if one is close enough.

    One without a date holds nothing yet, so it was made for these albums: it is
    taken when no other fits.
    """
    named = [
        (_gap(days, own) if own is not None else MAX_GAP, own is None, event)
        for event in events
        for parsed in [parse_collection_name(event.path.name)]
        if normalize_text(parsed.title) == title
        for own in [date_range(parsed.date) if parsed.date is not None else None]
    ]
    near = [candidate for candidate in named if candidate[0] <= MAX_GAP]
    return min(near, key=lambda c: (*c[:2], c[2].path))[2] if near else None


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
            EventToJoin(existing.path, is_new=False)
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
        for existing in [_nearest(cluster.days, title, events)]
        for key in cluster.keys
    }


def plan_given_event(
    gallery_dir: Path,
    given: Sequence[str | Path],
    dates: Sequence[str],
    events: Sequence[ExistingEvent],
    rules: NameRules,
) -> EventToJoin | NestedElsewhere:
    """
    Return the last event of *given*, each nested in the one before.

    The directory of one of *events* is that event. A title is the event that has
    it, at most :data:`MAX_GAP` away from the *dates* of the albums that go into
    it. Without one, it is a new event, dated after them.
    """
    covering = compute_covering_date(dates)
    nested = {event.id: event.collections for event in events}
    by_path = {event.path: event for event in events}

    def find(title: str) -> ExistingEvent | None:
        days = date_range(covering)
        return _nearest(days, title, events) if days is not None else None

    def nest(
        outer: EventToJoin | NestedElsewhere | None,
        wanted: str | Path,
    ) -> EventToJoin | NestedElsewhere:
        if isinstance(outer, NestedElsewhere):
            return outer
        if isinstance(wanted, Path):
            return join(outer, by_path[wanted])
        parsed = parse_collection_name(wanted)
        found = find(normalize_text(parsed.title))
        if found is None:
            name = reconstruct_collection_name(replace(parsed, date=covering))
            path = event_target_dir(gallery_dir, normalize_collection_name(name, rules))
            return EventToJoin(path, is_new=True, within=outer)
        return join(outer, found)

    def join(
        outer: EventToJoin | None,
        found: ExistingEvent,
    ) -> EventToJoin | NestedElsewhere:
        if outer is not None:
            holder = next((e.path for e in events if found.id in e.collections), None)
            if holder is not None and holder != outer.path:
                return NestedElsewhere(found.path, holder)
            existing = by_path.get(outer.path)
            if existing is not None and closes_cycle(existing.id, found.id, nested):
                return NestedElsewhere(outer.path, found.path)
        return EventToJoin(found.path, is_new=False, within=outer)

    first, *others = given
    return reduce(nest, others, nest(None, first))


def read_events(gallery_dir: Path) -> tuple[ExistingEvent, ...]:
    """
    Return the events of the gallery.

    One that cannot be read is left out: the refresh that follows an import
    reports it.
    """
    return tuple(
        ExistingEvent(
            path,
            metadata.id,
            tuple(metadata.albums),
            tuple(metadata.collections),
        )
        for path in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if find_collection_kind(path.resolve()) is CollectionKind.EVENT
        and (metadata := read_or_none(load_collection_metadata, path)) is not None
    )


def join_event(event: EventToJoin, album_id: AlbumId) -> None:
    """List the album in *event*, created and nested in its own when needed."""
    _list_in(event, MemberType.ALBUM, album_id)


def _list_in(event: EventToJoin, member_type: MemberType, member_id: MemberId) -> None:
    metadata = load_collection_metadata(event.path)
    if metadata is None:
        metadata = CollectionMetadata(id=generate_collection_id())
    listed = list_member(event.path, metadata, member_type, member_id)
    activities = list(dict.fromkeys([*(listed.activities or []), *event.activities]))
    if activities != (listed.activities or []):
        save_collection_metadata(
            event.path,
            listed.model_copy(update={"activities": activities}),
        )
    if event.within is not None:
        _list_in(event.within, MemberType.COLLECTION, listed.id)


def list_member(
    collection_dir: Path,
    metadata: CollectionMetadata,
    member_type: MemberType,
    member_id: MemberId,
) -> CollectionMetadata:
    """List a member in a collection, unless it is there, and return the result."""
    field = "albums" if member_type is MemberType.ALBUM else "collections"
    members = (
        metadata.albums if member_type is MemberType.ALBUM else (metadata.collections)
    )
    if member_id in members:
        return metadata
    updated = metadata.model_copy(update={field: [*members, member_id]})
    save_collection_metadata(collection_dir, updated)
    return updated
