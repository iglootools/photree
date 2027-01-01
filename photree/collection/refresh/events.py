"""Check the events of a gallery, name each after its members, and keep its own."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from photree.collection.events.dates import compute_event_dates
from photree.collection.membership import closes_cycle, compute_holders
from photree.collection.naming import (
    dated_name,
    event_target_dir,
)
from photree.collection.refresh.album_events import plan_album_events
from photree.collection.refresh.moves import CollectionMove, check_moves, plan_moves
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.protocol import CollectionKind, MemberId
from photree.foundation.ids import AlbumId, CollectionId


@dataclass(frozen=True)
class EventsPlan:
    """The events to change, and every collection as the changes leave it."""

    moves: tuple[CollectionMove, ...]
    collections: tuple[ExistingCollection, ...]
    removed: tuple[ExistingCollection, ...] = ()
    """The events without their album to remove, before the renames."""

    updates: tuple[ExistingCollection, ...] = ()
    """The events there already to save, after the renames."""

    created: tuple[ExistingCollection, ...] = ()
    """The events of one album to create, after the renames."""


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


def plan_events(
    gallery_dir: Path,
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> EventsPlan | tuple[CollectionRefreshError, ...]:
    """
    Plan the renames that name each event after the dates of its members.

    An event that holds no album keeps its name. The albums that are in none get
    one: see :func:`plan_album_events`. Returns the errors instead
    when an album or an event is in several events, when an event contains
    itself, or when a new name cannot be taken.
    """
    if cycles := _cycles(
        {c.metadata.id: c for c in collections if c.kind is CollectionKind.EVENT},
    ):
        return cycles
    planned = plan_album_events(gallery_dir, albums, collections)
    events = {event.metadata.id: event for event in planned.events}
    if shared := _shared_members(events, {a.album_id: a.path for a in albums}):
        return shared
    dates = compute_event_dates(
        {event_id: e.metadata for event_id, e in events.items()},
        {a.album_id: a.parsed.date for a in albums},
    )
    renamed = tuple(
        replace(event, name=name, path=event_target_dir(gallery_dir, name))
        for event_id, event in events.items()
        for name in [
            dated_name(event.name, dates[event_id])
            if event_id in dates
            else event.name,
        ]
    )
    moves = plan_moves((events[event.metadata.id], event) for event in renamed)
    created = tuple(e for e in renamed if e.metadata.id in planned.created)
    return check_moves(
        moves,
        created=[event.path for event in created],
        removed=[event.path for event in planned.removed],
    ) or EventsPlan(
        moves=moves,
        removed=planned.removed,
        updates=tuple(e for e in renamed if e.metadata.id in planned.changed),
        created=created,
        collections=(
            *renamed,
            *(c for c in collections if c.kind is not CollectionKind.EVENT),
        ),
    )
