"""Check the events of a gallery, and name each after the dates of its members."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from photree.album.naming import MAX_NAME_BYTES
from photree.collection.event_dates import compute_event_dates
from photree.collection.membership import closes_cycle, compute_holders
from photree.collection.naming import (
    event_target_dir,
    parse_collection_name,
    reconstruct_collection_name,
)
from photree.collection.refresh.moves import EventMove, check_move_targets
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.protocol import CollectionKind, MemberId
from photree.foundation.ids import AlbumId, CollectionId


@dataclass(frozen=True)
class EventsPlan:
    """The events to rename, and every collection as the renames leave it."""

    moves: tuple[EventMove, ...]
    collections: tuple[ExistingCollection, ...]


def _shared_members(
    events: Mapping[CollectionId, ExistingCollection],
    album_paths: Mapping[AlbumId, Path],
) -> tuple[CollectionRefreshError, ...]:
    """Return an error for each album or event that several events list."""
    holders = compute_holders(
        {
            event_id: (*event.metadata.albums, *event.metadata.collections)
            for event_id, event in events.items()
        },
    )
    paths: dict[MemberId, Path] = {
        **album_paths,
        **{event_id: e.path for event_id, e in events.items()},
    }
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.IN_SEVERAL_EVENTS,
            path=paths[member_id],
            events=tuple(events[event_id].path for event_id in event_ids),
        )
        for member_id, event_ids in holders.items()
        # One missing from the gallery is reported as such by the check.
        if len(event_ids) > 1 and member_id in paths
    )


def _cycles(
    events: Mapping[CollectionId, ExistingCollection],
) -> tuple[CollectionRefreshError, ...]:
    members = {event_id: e.metadata.collections for event_id, e in events.items()}
    return tuple(
        CollectionRefreshError(CollectionRefreshErrorKind.EVENT_CYCLE, path=event.path)
        for event_id, event in events.items()
        if any(
            closes_cycle(event_id, cid, members) for cid in event.metadata.collections
        )
    )


def _dated_name(event: ExistingCollection, event_date: str | None) -> str:
    """Return the event's name with its members' date, its own when it has none."""
    return (
        reconstruct_collection_name(
            replace(parse_collection_name(event.name), date=event_date),
        )
        if event_date is not None
        else event.name
    )


def _too_long(
    renamed: tuple[ExistingCollection, ...],
    events: Mapping[CollectionId, ExistingCollection],
) -> tuple[CollectionRefreshError, ...]:
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.EVENT_NAME_TOO_LONG,
            path=events[event.metadata.id].path,
        )
        for event in renamed
        if len(event.name.encode("utf-8")) > MAX_NAME_BYTES
    )


def plan_events(
    gallery_dir: Path,
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> EventsPlan | tuple[CollectionRefreshError, ...]:
    """
    Plan the renames that name each event after the dates of its members.

    An event that holds no album keeps its name. Returns the errors instead
    when an album or an event is in several events, when an event contains
    itself, or when a new name cannot be taken.
    """
    events = {c.metadata.id: c for c in collections if c.kind is CollectionKind.EVENT}
    errors = (
        *_shared_members(events, {a.album_id: a.path for a in albums}),
        *_cycles(events),
    )
    if errors:
        return errors
    dates = compute_event_dates(
        {event_id: e.metadata for event_id, e in events.items()},
        {a.album_id: a.parsed.date for a in albums},
    )
    renamed = tuple(
        replace(event, name=name, path=event_target_dir(gallery_dir, name))
        for event_id, event in events.items()
        for name in [_dated_name(event, dates.get(event_id))]
    )
    moves = tuple(
        EventMove(event.metadata.id, events[event.metadata.id].path, event.path)
        for event in renamed
        if event.path != events[event.metadata.id].path
    )
    return (*_too_long(renamed, events), *check_move_targets(moves)) or EventsPlan(
        moves=moves,
        collections=(
            *renamed,
            *(c for c in collections if c.kind is not CollectionKind.EVENT),
        ),
    )
