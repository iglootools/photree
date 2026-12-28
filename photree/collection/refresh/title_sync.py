"""
Sync album names with collection lifecycles (refresh phase 2).

An explicit collection owns its grouping, so its title is stripped from the
series of its member albums. An implicit collection just converted from
explicit gets its title added back as the series of its series-less members;
once any member carries the series again, a member without it is one the user
took out of the series, and phase 3 drops it from the collection.

So a restore that stopped partway would read as members taken out: the renames
are made all or none, those before a failure being undone.
"""

from dataclasses import dataclass, replace

from photree.album.naming import ParsedAlbumName, reconstruct_name
from photree.collection.naming import parse_collection_name
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
    filesystem_error,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.protocol import CollectionLifecycle
from photree.common.filechanges import rename_path
from photree.common.journal import undone_on_failure
from photree.common.unicode import nfc
from photree.foundation.ids import AlbumId


@dataclass(frozen=True)
class TitleSync:
    """The albums after syncing their series titles, the renames made and the errors."""

    albums: tuple[AlbumInfo, ...]
    """Albums as they are after the sync, its renames applied."""

    collections: tuple[ExistingCollection, ...]
    """The collections the sync was planned from."""

    renames: tuple[tuple[str, str], ...] = ()
    errors: tuple[CollectionRefreshError, ...] = ()


def _title(col: ExistingCollection) -> str:
    return parse_collection_name(col.name).title


def _synced_title(
    album: AlbumInfo,
    explicit_titles: frozenset[str],
    converted_title: str | None,
) -> ParsedAlbumName:
    """
    Return the album name the collection lifecycles call for.

    - An explicit collection holding the album has its series as title →
      strip it from the name.
    - A just-converted implicit collection holds a series-less album → add
      its title.
    """
    match album.parsed.series, converted_title:
        case str() as series, _ if nfc(series) in explicit_titles:
            return replace(album.parsed, series=None)
        case None, str() as title:
            return replace(album.parsed, series=title)
        case _:
            return album.parsed


def _explicit_titles_by_album(
    existing: tuple[ExistingCollection, ...],
) -> dict[AlbumId, frozenset[str]]:
    """Map each album ID to the NFC titles of the explicit collections holding it."""
    explicit = [
        col
        for col in existing
        if col.metadata.lifecycle == CollectionLifecycle.EXPLICIT
    ]
    return {
        album_id: frozenset(
            nfc(_title(col)) for col in explicit if album_id in col.metadata.albums
        )
        for album_id in {a for col in explicit for a in col.metadata.albums}
    }


def _restoring_collections(
    albums: tuple[AlbumInfo, ...],
    existing: tuple[ExistingCollection, ...],
) -> tuple[ExistingCollection, ...]:
    """
    Return the implicit collections whose title goes back into their members' names.

    An implicit collection counts as just converted from explicit when none of
    its members carries its title as their series: the explicit collection had
    them stripped. Phase 3 writes the series into every member's name, so once
    one member carries it, a member without it was taken out by the user.
    """
    series_by_id = {album.album_id: nfc(album.parsed.series or "") for album in albums}
    return tuple(
        col
        for col in existing
        if col.metadata.lifecycle == CollectionLifecycle.IMPLICIT
        and not any(
            series_by_id.get(a) == nfc(_title(col)) for a in col.metadata.albums
        )
    )


def _plan_title_sync(
    albums: tuple[AlbumInfo, ...],
    existing: tuple[ExistingCollection, ...],
) -> list[tuple[AlbumInfo, AlbumInfo]]:
    """Pair each album whose name must change with its renamed self."""
    explicit_titles = _explicit_titles_by_album(existing)
    converted_titles = {
        album_id: _title(col)
        for col in _restoring_collections(albums, existing)
        for album_id in col.metadata.albums
    }
    return [
        (album, replace(album, path=album.path.parent / new_name, parsed=new_parsed))
        for album in albums
        for new_parsed in [
            _synced_title(
                album,
                explicit_titles.get(album.album_id, frozenset()),
                converted_titles.get(album.album_id),
            ),
        ]
        for new_name in [reconstruct_name(new_parsed)]
        if new_name != album.path.name
    ]


def _rename_conflicts(
    plan: list[tuple[AlbumInfo, AlbumInfo]],
) -> tuple[CollectionRefreshError, ...]:
    """Return the renames whose target is taken on disk or by another planned rename."""
    targets = [new.path for _, new in plan]
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.ALBUM_RENAME_CONFLICT,
            path=old.path,
            target=new.path,
        )
        for old, new in plan
        if new.path.exists() or targets.count(new.path) > 1
    )


@dataclass(frozen=True)
class TitleSyncPlan:
    """
    The album renames the title sync makes, before any is made.

    *albums* and *collections* are what the plan was made from.
    """

    albums: tuple[AlbumInfo, ...]
    collections: tuple[ExistingCollection, ...]
    renames: tuple[tuple[AlbumInfo, AlbumInfo], ...] = ()


def plan_title_sync(
    albums: tuple[AlbumInfo, ...],
    existing: tuple[ExistingCollection, ...],
) -> TitleSyncPlan | tuple[CollectionRefreshError, ...]:
    """
    Plan the album renames that sync titles with collection lifecycle changes.

    Returns the errors instead when a rename's target is taken.
    """
    renames = _plan_title_sync(albums, existing)
    return _rename_conflicts(renames) or TitleSyncPlan(
        albums=albums,
        collections=existing,
        renames=tuple(renames),
    )


def planned_title_sync(plan: TitleSyncPlan) -> TitleSync:
    """
    Return the sync carrying out *plan* makes, without making it.

    Its albums are as the sync leaves them, so later stages plan from the names
    the sync gives.
    """
    renamed = {old.path: new for old, new in plan.renames}
    return TitleSync(
        albums=tuple(renamed.get(a.path, a) for a in plan.albums),
        collections=plan.collections,
        renames=tuple((old.path.name, new.path.name) for old, new in plan.renames),
    )


def carry_out_title_sync(plan: TitleSyncPlan) -> TitleSync:
    """
    Rename the albums of *plan*, all or none.

    When one fails, those before it are undone, and the sync returned holds the
    error and no rename.
    """
    try:
        with undone_on_failure():
            for old, new in plan.renames:
                rename_path(old.path, new.path)
    except OSError as exc:
        return TitleSync(
            albums=plan.albums,
            collections=plan.collections,
            errors=(filesystem_error(exc),),
        )
    return planned_title_sync(plan)
