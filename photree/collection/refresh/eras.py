"""Fill each era with what the gallery holds from its periods."""

from dataclasses import dataclass, replace

from photree.collection.era_members import (
    Timeline,
    build_timeline,
    compute_era_members,
)
from photree.collection.naming import parse_collection_name
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.metadata import save_collection_metadata
from photree.collection.store.protocol import CollectionKind
from photree.common.batch import run_until_failure


@dataclass(frozen=True)
class ErasPlan:
    """The eras whose members change, with the metadata to save."""

    updates: tuple[ExistingCollection, ...]


def _timeline(
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> Timeline:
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
    Plan the members of each era, from *collections* as their events are named.

    Returns the errors instead when an era has no thread or no period.
    """
    eras = [c for c in collections if c.kind is CollectionKind.ERA]
    timeline = _timeline(albums, collections)
    return tuple(
        CollectionRefreshError(CollectionRefreshErrorKind.INCOMPLETE_ERA, path=era.path)
        for era in eras
        if era.metadata.thread is None or era.metadata.periods in (None, [])
    ) or ErasPlan(
        updates=tuple(
            filled
            for era in eras
            for filled in [_filled(era, timeline)]
            if filled.metadata != era.metadata
        ),
    )


def write_eras(
    updates: tuple[ExistingCollection, ...],
) -> tuple[int, CollectionRefreshError | None]:
    """Save each of *updates*; return how many were saved, and what stopped it."""
    done, exc = run_until_failure(
        lambda era: save_collection_metadata(era.path, era.metadata),
        updates,
    )
    return done, (
        CollectionRefreshError(
            CollectionRefreshErrorKind.ERA_NOT_WRITTEN,
            path=updates[done].path,
            cause=exc,
        )
        if exc is not None
        else None
    )
