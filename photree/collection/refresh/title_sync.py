"""
Sync album names with collection lifecycles (refresh phase 2).

An explicit collection owns its grouping, so its title is stripped from the
series of its member albums. An implicit collection just converted from
explicit gets its title added back as the series of its series-less members;
once any member carries the series again, a member without it is one the user
took out of the series, and phase 3 drops it from the collection.

Telling the two apart from the names alone fails when a restore stops
part-way: the members already renamed carry the series, so the others would
read as taken out. The collection is therefore marked ``restoring-series``
before its first member is renamed, and phase 3 clears the mark when it
rewrites the collection's metadata, so an interrupted restore resumes.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from photree.album.naming import ParsedAlbumName, reconstruct_name
from photree.collection.naming import parse_collection_name
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
    filesystem_error,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.metadata import save_collection_metadata
from photree.collection.store.protocol import CollectionLifecycle


@dataclass(frozen=True)
class TitleSync:
    """The albums after syncing their series titles, the renames made and the errors."""

    albums: tuple[AlbumInfo, ...]
    """Albums as they are after the sync, its renames applied."""

    collections: tuple[ExistingCollection, ...]
    """Collections as they are after the sync, its restores marked."""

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
        case str() as series, _ if series in explicit_titles:
            return replace(album.parsed, series=None)
        case None, str() as title:
            return replace(album.parsed, series=title)
        case _:
            return album.parsed


def _explicit_titles_by_album(
    existing: tuple[ExistingCollection, ...],
) -> dict[str, frozenset[str]]:
    """Map each album ID to the titles of the explicit collections holding it."""
    explicit = [
        col
        for col in existing
        if col.metadata.lifecycle == CollectionLifecycle.EXPLICIT
    ]
    return {
        album_id: frozenset(
            _title(col) for col in explicit if album_id in col.metadata.albums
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
    one member carries it, a member without it was taken out by the user,
    unless the collection is marked as part-way through its restore.
    """
    series_by_id = {album.album_id: album.parsed.series for album in albums}
    return tuple(
        col
        for col in existing
        if col.metadata.lifecycle == CollectionLifecycle.IMPLICIT
        and (
            col.metadata.restoring_series
            or not any(series_by_id.get(a) == _title(col) for a in col.metadata.albums)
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
    The album renames and restore marks the title sync makes, before any is made.

    *albums* and *collections* are what the plan was made from.
    """

    albums: tuple[AlbumInfo, ...]
    collections: tuple[ExistingCollection, ...]
    renames: tuple[tuple[AlbumInfo, AlbumInfo], ...] = ()
    to_mark: tuple[ExistingCollection, ...] = ()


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
        to_mark=_unmarked_restores(albums, existing, renames),
    )


def _synced(
    plan: TitleSyncPlan,
    applied: Sequence[tuple[AlbumInfo, AlbumInfo]],
    error: CollectionRefreshError | None,
) -> TitleSync:
    marked = {col.path: _marked(col) for col in plan.to_mark}
    renamed = {old.path: new for old, new in applied}
    return TitleSync(
        albums=tuple(renamed.get(a.path, a) for a in plan.albums),
        collections=tuple(marked.get(col.path, col) for col in plan.collections),
        renames=tuple((old.path.name, new.path.name) for old, new in applied),
        errors=(error,) if error is not None else (),
    )


def planned_title_sync(plan: TitleSyncPlan) -> TitleSync:
    """
    Return the sync carrying out *plan* makes, without making it.

    Its albums and collections are as the sync leaves them, so later stages
    plan from the names the sync gives.
    """
    return _synced(plan, plan.renames, None)


def carry_out_title_sync(plan: TitleSyncPlan) -> TitleSync:
    """
    Mark the restoring collections, then rename the albums of *plan*.

    A write that fails stops the sync, which returns it as an error with the
    renames made before it.
    """
    try:
        _mark_restoring(plan.to_mark)
    except OSError as exc:
        return TitleSync(
            albums=plan.albums,
            collections=plan.collections,
            errors=(filesystem_error(exc),),
        )
    applied, error = _apply_renames(plan.renames)
    return _synced(plan, applied, error)


def _unmarked_restores(
    albums: tuple[AlbumInfo, ...],
    existing: tuple[ExistingCollection, ...],
    plan: list[tuple[AlbumInfo, AlbumInfo]],
) -> tuple[ExistingCollection, ...]:
    """Return the unmarked restoring collections *plan* renames a member of."""
    restored_ids = {
        old.album_id
        for old, new in plan
        if old.parsed.series is None and new.parsed.series is not None
    }
    return tuple(
        col
        for col in _restoring_collections(albums, existing)
        if not col.metadata.restoring_series
        and restored_ids.intersection(col.metadata.albums)
    )


def _marked(col: ExistingCollection) -> ExistingCollection:
    return replace(
        col,
        metadata=col.metadata.model_copy(update={"restoring_series": True}),
    )


def _mark_restoring(collections: tuple[ExistingCollection, ...]) -> None:
    """
    Record on disk that each collection's restore has begun, before any rename.

    Raises :class:`OSError` when a metadata file cannot be written.
    """
    for col in collections:
        save_collection_metadata(col.path, _marked(col).metadata)


def _apply_renames(
    plan: Sequence[tuple[AlbumInfo, AlbumInfo]],
) -> tuple[list[tuple[AlbumInfo, AlbumInfo]], CollectionRefreshError | None]:
    """
    Rename the albums of *plan* in order, stopping at the first that fails.

    Returns the renames done and the failure, so a refresh that stops part-way
    still reports the albums it already renamed.
    """
    # Documented exception (docs/guidelines/README.md): per-item try/except, recording
    # the renames done before a failure.
    done: list[tuple[AlbumInfo, AlbumInfo]] = []
    for old, new in plan:
        try:
            old.path.rename(new.path)
        except OSError as exc:
            return done, filesystem_error(exc)
        done.append((old, new))
    return done, None
