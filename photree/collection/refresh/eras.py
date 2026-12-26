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
from photree.collection.store.protocol import CollectionKind


@dataclass(frozen=True)
class IncompleteEras:
    """The refusal of a refresh, an error for each era without its settings."""

    errors: tuple[CollectionRefreshError, ...]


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
) -> tuple[ExistingCollection, ...] | IncompleteEras:
    """
    Return the eras whose members change, with the metadata to save.

    From *collections* as their events are named. Returns the errors instead
    when an era has no thread or no period.
    """
    eras = [c for c in collections if c.kind is CollectionKind.ERA]
    incomplete = tuple(
        CollectionRefreshError(CollectionRefreshErrorKind.INCOMPLETE_ERA, path=era.path)
        for era in eras
        if era.metadata.thread is None or era.metadata.periods in (None, [])
    )
    if incomplete:
        return IncompleteEras(incomplete)
    timeline = _timeline(albums, collections)
    return tuple(
        filled
        for era in eras
        for filled in [_filled(era, timeline)]
        if filled.metadata != era.metadata
    )
