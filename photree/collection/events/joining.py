"""
Find the event that an imported album goes into: the one given, or its series'.

Either is read once, when ``gallery import`` brings a new album in. Nothing reads
an album's series afterwards, so an album moved to another event stays there.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import reduce
from itertools import accumulate, groupby
from operator import itemgetter
from pathlib import Path

from photree.album.naming import (
    ParsedAlbumName,
    interrupts_series,
    parse_album_name,
)
from photree.collection.id import generate_collection_id
from photree.collection.membership import closes_cycle, reachable_collections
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
from photree.common.unicode import nfc
from photree.dates import (
    DateRange,
    compute_covering_date,
    date_range,
    ranges_overlap,
)
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId
from photree.foundation.layout import COLLECTIONS_DIR
from photree.foundation.metadata_io import read_or_none
from photree.foundation.name_rules import NameRules, normalize_text

MAX_GAP = timedelta(days=7)
"""How far an event given by its title may be: a yearly event is several."""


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
class _Listed:
    """
    An album in the order of the names, as one series sees it.

    One that *belongs* is of the series, or in an event that has its title: a
    *new* one goes into an event, and the *event* is that of one already in it.
    """

    name: str
    date: str | None
    belongs: bool = False
    new: Path | None = None
    event: ExistingEvent | None = None

    @property
    def interrupts(self) -> bool:
        """Whether it ends the series before it."""
        return (
            not self.belongs and self.date is not None and interrupts_series(self.date)
        )


def _runs(albums: Iterable[_Listed]) -> list[list[_Listed]]:
    """Return the albums that belong, split where another one interrupts them."""
    by_name = sorted(albums, key=lambda a: nfc(a.name))
    ends = accumulate(album.interrupts for album in by_name)
    return [
        run
        for _, group in groupby(zip(ends, by_name, strict=True), key=itemgetter(0))
        for run in [[album for _, album in group if album.belongs]]
        if run
    ]


def _gap(a: DateRange, b: DateRange) -> timedelta:
    """Return the time between two ranges, nothing when they overlap."""
    return max(b[0] - a[1], a[0] - b[1], timedelta(0))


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
    others: Mapping[AlbumId, str],
) -> dict[Path, EventToJoin]:
    """
    Return the event each of *albums* goes into, for those that have a series.

    *others* are the names of the other albums of the gallery. In the order of the
    names, the albums of a series that no other one interrupts are of one event:
    that of its title, among *events*, which has some of them already. Without one,
    it is an event of that title made before its albums, or a new one.
    """
    parsed_others = {i: (name, parse_album_name(name)) for i, name in others.items()}

    def find_runs(title: str) -> tuple[list[list[_Listed]], list[ExistingEvent]]:
        """Return the runs of the series *title*, and its events without albums."""
        named = _find_named(title, events)
        holding = _find_holding(named, events)
        found = _runs(
            [
                *(
                    _Listed(key.name, parsed.date, is_of, new=key if is_of else None)
                    for key, parsed in albums.items()
                    for is_of in [_is_of_series(parsed, title)]
                ),
                *(
                    _Listed(
                        name,
                        parsed.date if parsed is not None else None,
                        album_id in holding or _is_of_series(parsed, title),
                        event=holding.get(album_id),
                    )
                    for album_id, (name, parsed) in parsed_others.items()
                ),
            ],
        )
        with_albums = {event.id for event in holding.values()}
        return found, [event for event in named if event.id not in with_albums]

    titles = {
        normalize_text(parsed.series)
        for parsed in albums.values()
        if parsed.series is not None
    }
    return {
        key: event
        for title in sorted(titles)
        for runs, empty in [find_runs(title)]
        for run in runs
        for new in [
            {a.new: a.date for a in run if a.new is not None and a.date is not None},
        ]
        if new
        for event in [
            _event_of_run(
                gallery_dir,
                title,
                compute_covering_date(tuple(new.values())),
                [a.event for a in run if a.event is not None],
                empty,
            ),
        ]
        for key in new
    }


def _find_named(title: str, events: Sequence[ExistingEvent]) -> list[ExistingEvent]:
    return [
        event
        for event in events
        if normalize_text(parse_collection_name(event.path.name).title) == title
    ]


def _find_holding(
    named: Sequence[ExistingEvent],
    events: Sequence[ExistingEvent],
) -> dict[AlbumId, ExistingEvent]:
    """Return which of *named* each of their albums is in, be it in a nested event."""
    by_id = {event.id: event for event in events}
    nested = {event.id: event.collections for event in events}
    return {
        album_id: event
        for event in named
        for inner in reachable_collections(event.id, nested)
        if inner in by_id
        for album_id in by_id[inner].albums
    }


def find_series_event(
    album_name: str,
    album_id: AlbumId,
    events: Sequence[ExistingEvent],
) -> Path | None:
    """Return the event of the album's series that the album is in, if any."""
    parsed = parse_album_name(album_name)
    if parsed is None or parsed.series is None:
        return None
    named = _find_named(normalize_text(parsed.series), events)
    event = _find_holding(named, events).get(album_id)
    return event.path if event is not None else None


def _is_of_series(parsed: ParsedAlbumName | None, title: str) -> bool:
    return (
        parsed is not None
        and parsed.series is not None
        and normalize_text(parsed.series) == title
    )


def _event_of_run(
    gallery_dir: Path,
    title: str,
    dates: str,
    joined: Sequence[ExistingEvent],
    empty: Sequence[ExistingEvent],
) -> EventToJoin:
    """
    Return the event for the new albums of a run, which cover *dates*.

    It is the nearest of those *joined* by others of the run, else one of the *empty*
    ones, which hold nothing yet: one on those days, or that has no date.
    """
    days = date_range(dates)
    by_gap = sorted(
        (
            (_gap(days, own) if own is not None else timedelta.max, event.path)
            for event in joined or empty
            for parsed in [parse_collection_name(event.path.name)]
            for own in [date_range(parsed.date) if parsed.date is not None else None]
            if days is not None and (joined or own is None or ranges_overlap(days, own))
        ),
    )
    if by_gap:
        return EventToJoin(by_gap[0][1], is_new=False)
    return EventToJoin(event_target_dir(gallery_dir, f"{dates} - {title}"), is_new=True)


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
    add_event_activities(event.path, listed, event.activities)
    if event.within is not None:
        _list_in(event.within, MemberType.COLLECTION, listed.id)


def add_event_activities(
    event_dir: Path,
    metadata: CollectionMetadata,
    activities: Iterable[Activity],
) -> None:
    """Give the event at *event_dir* those of *activities* it lacks."""
    given = metadata.activities or []
    updated = list(dict.fromkeys([*given, *activities]))
    if updated != given:
        save_collection_metadata(
            event_dir,
            metadata.model_copy(update={"activities": updated}),
        )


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
