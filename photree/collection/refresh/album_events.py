"""
Keep an event for each album that is one by itself, and is in no other.

An album is of something that happened, unless the user says it is miscellaneous,
so it has an event: one the user made, or one kept here, which has the album's
name. The latter *follows its album*: it is made, renamed and removed as its album is,
until the user makes something of it. From then on it is theirs, and only its date
is kept.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from itertools import groupby
from pathlib import Path

from photree.album.naming import ParsedAlbumName
from photree.album.store.curated import AlbumKind
from photree.collection.events.dates import compute_event_dates
from photree.collection.id import generate_collection_id
from photree.collection.naming import (
    ParsedCollectionName,
    dated_name,
    event_target_dir,
    reconstruct_collection_name,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.protocol import (
    COLLECTION_YAML,
    CollectionKind,
    CollectionMetadata,
)
from photree.common.fs import is_system_file
from photree.common.unicode import nfc
from photree.dates import compute_covering_date
from photree.foundation.ids import AlbumId, CollectionId
from photree.foundation.layout import PHOTREE_DIR


@dataclass(frozen=True)
class AlbumEventsPlan:
    """The events of a gallery once each album that needs its own has it."""

    events: tuple[ExistingCollection, ...]
    """Every event, the new ones included, by the name its album gives it."""

    created: frozenset[CollectionId]
    """The IDs of the events to create."""

    changed: frozenset[CollectionId]
    """The IDs of the events there already whose metadata changes."""

    removed: tuple[ExistingCollection, ...]
    """The events whose album needs none anymore."""


@dataclass(frozen=True)
class _Wanted:
    """An event that some albums need: several when only their part or tag differs."""

    name: str
    albums: tuple[AlbumId, ...]


def album_event_name(albums: Iterable[ParsedAlbumName]) -> str:
    """
    Return the name of the event of *albums*, which differ by part and tag only.

    A series goes in the title, since a collection has none. The event is private
    when all of its albums are.
    """
    first, *others = albums
    return reconstruct_collection_name(
        ParsedCollectionName(
            compute_covering_date([first.date]),
            ", ".join(p for p in (first.series, first.title) if p is not None),
            first.location,
            private=all(p.private for p in (first, *others)),
        ),
    )


def _key(name: str) -> str:
    """Return *name* as a filesystem that ignores case and accent forms sees it."""
    return nfc(name).casefold()


def _album_key(album: AlbumInfo) -> str:
    return _key(album_event_name([replace(album.parsed, private=False)]))


def _find_wanted(
    albums: Iterable[AlbumInfo],
    taken: frozenset[str],
) -> tuple[_Wanted, ...]:
    """Return the event each of *albums* needs, but for those whose name is *taken*."""
    by_key = sorted(albums, key=lambda a: (_album_key(a), a.path.name))
    return tuple(
        _Wanted(name, tuple(a.album_id for a in group))
        for _, found in groupby(by_key, key=_album_key)
        for group in [list(found)]
        for name in [album_event_name(a.parsed for a in group)]
        if _key(name) not in taken
    )


def _follows_album(
    event: ExistingCollection,
    albums: Mapping[AlbumId, AlbumInfo],
) -> bool:
    """Whether *event* is still what a refresh made: the event of a single album."""
    names = {_album_key(albums[a]) for a in event.metadata.albums if a in albums}
    return (
        event.metadata.follows_its_album
        and not event.metadata.collections
        and event.metadata.activities in (None, [])
        and len(names) <= 1
    )


def _holds_other_files(event_dir: Path) -> bool:
    own = event_dir / PHOTREE_DIR / COLLECTION_YAML
    return any(
        path.is_file() and path != own and not is_system_file(path.name)
        for path in event_dir.rglob("*")
    )


def _find_used(collections: Iterable[ExistingCollection]) -> frozenset[CollectionId]:
    """Return the collections the user put in another, or made a selection of."""
    return frozenset(
        used
        for c in collections
        if c.kind is not CollectionKind.ERA
        for used in (
            *c.metadata.collections,
            *([c.metadata.of.collection] if c.metadata.of is not None else []),
        )
    )


def _as_users(event: ExistingCollection) -> ExistingCollection:
    return replace(
        event,
        metadata=event.metadata.model_copy(update={"follows_album": None}),
    )


def _created(gallery_dir: Path, wanted: _Wanted) -> ExistingCollection:
    return ExistingCollection(
        path=event_target_dir(gallery_dir, wanted.name),
        kind=CollectionKind.EVENT,
        metadata=CollectionMetadata(
            id=generate_collection_id(),
            follows_album=True,
            albums=list(wanted.albums),
        ),
        name=wanted.name,
    )


def _following(event: ExistingCollection, wanted: _Wanted) -> ExistingCollection:
    return replace(
        event,
        name=wanted.name,
        metadata=event.metadata.model_copy(update={"albums": list(wanted.albums)}),
    )


def plan_album_events(
    gallery_dir: Path,
    albums: tuple[AlbumInfo, ...],
    collections: tuple[ExistingCollection, ...],
) -> AlbumEventsPlan:
    """
    Plan the events that follow an album: those to make, to change and to remove.

    An album needs one when it is not miscellaneous and no event of the user lists
    it. None is made with the name of an event of the user. One that follows an album
    whose album needs none is removed, unless the user put it in a collection, or
    files in its directory: it is then theirs. *collections* must hold no
    membership cycle.
    """
    by_id = {album.album_id: album for album in albums}
    events = [c for c in collections if c.kind is CollectionKind.EVENT]
    flagged = [e for e in events if _follows_album(e, by_id)]
    kept_ids = {e.metadata.id for e in flagged}
    users = [_as_users(e) for e in events if e.metadata.id not in kept_ids]
    dates = compute_event_dates(
        {e.metadata.id: e.metadata for e in events},
        {a.album_id: a.parsed.date for a in albums},
    )
    held = {album_id for e in users for album_id in e.metadata.albums}
    wanted = _find_wanted(
        (
            album
            for album in albums
            if album.kind is AlbumKind.EVENT and album.album_id not in held
        ),
        taken=frozenset(
            _key(dated_name(e.name, dates[i]) if i in dates else e.name)
            for e in users
            for i in [e.metadata.id]
        ),
    )
    used = _find_used(collections)
    # The first event of an album follows it: one the user made use of, if any.
    event_of = {
        album_id: event
        for event in sorted(flagged, key=lambda e: e.metadata.id in used)
        for album_id in event.metadata.albums
    }
    following = [
        _following(event, w)
        for w in wanted
        for event in [next((event_of[a] for a in w.albums if a in event_of), None)]
        if event is not None
    ]
    followed = {e.metadata.id for e in following}
    created = [
        _created(gallery_dir, w)
        for w in wanted
        if not any(a in event_of for a in w.albums)
    ]
    left = [e for e in flagged if e.metadata.id not in followed]
    adopted = [e for e in left if e.metadata.id in used or _holds_other_files(e.path)]
    adopted_ids = {e.metadata.id for e in adopted}
    before = {e.metadata.id: e.metadata for e in events}
    after = (*users, *following, *(_as_users(e) for e in adopted))
    return AlbumEventsPlan(
        events=(*after, *created),
        created=frozenset(e.metadata.id for e in created),
        changed=frozenset(
            e.metadata.id for e in after if e.metadata != before[e.metadata.id]
        ),
        removed=tuple(e for e in left if e.metadata.id not in adopted_ids),
    )
