"""Name each era after its periods, and fill it with what they hold."""

from dataclasses import dataclass, replace

from photree.collection.eras.members import (
    Timeline,
    build_timeline,
    compute_era_date,
    compute_era_members,
)
from photree.collection.naming import dated_name, parse_collection_name
from photree.collection.refresh.moves import CollectionMove, check_moves, plan_moves
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.protocol import CollectionKind


@dataclass(frozen=True)
class ErasPlan:
    """The eras to rename, and those to save once renamed."""

    moves: tuple[CollectionMove, ...]
    updates: tuple[ExistingCollection, ...]
    """The eras whose members change, with the metadata to save."""


def build_refreshed_timeline(
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> Timeline:
    """Return the timeline of *albums* and *collections*, as their events are named."""
    events = {c.metadata.id: c for c in collections if c.kind is CollectionKind.EVENT}
    return build_timeline(
        {event_id: event.metadata for event_id, event in events.items()},
        {album.album_id: album.parsed.date for album in albums},
        {
            event_id: event_date
            for event_id, event in events.items()
            for event_date in [parse_collection_name(event.name).date]
            if event_date is not None
        },
    )


def _renamed(era: ExistingCollection) -> ExistingCollection:
    name = dated_name(era.name, compute_era_date(era.metadata.periods or []))
    return replace(era, name=name, path=era.path.with_name(name))


def _filled(era: ExistingCollection, timeline: Timeline) -> ExistingCollection:
    members = compute_era_members(era.metadata.periods or [], timeline)
    return replace(
        era,
        metadata=era.metadata.model_copy(
            update={
                "albums": list(members.albums),
                "collections": list(members.events),
            },
        ),
    )


def plan_eras(
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> ErasPlan | tuple[CollectionRefreshError, ...]:
    """
    Plan the renames that name each era after its periods, and what it lists.

    From *collections* as their events are named. Returns the errors instead
    when an era has no thread or no period, or when a new name cannot be taken.
    """
    eras = [c for c in collections if c.kind is CollectionKind.ERA]
    incomplete = tuple(
        CollectionRefreshError(CollectionRefreshErrorKind.INCOMPLETE_ERA, path=era.path)
        for era in eras
        if era.metadata.thread is None or era.metadata.periods in (None, [])
    )
    if incomplete:
        return incomplete
    renamed = [_renamed(era) for era in eras]
    moves = plan_moves(zip(eras, renamed, strict=True))
    timeline = build_refreshed_timeline(albums, collections)
    return check_moves(moves) or ErasPlan(
        moves=moves,
        updates=tuple(
            filled
            for era in renamed
            for filled in [_filled(era, timeline)]
            if filled.metadata != era.metadata
        ),
    )
