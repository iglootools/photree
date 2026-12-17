"""Create, update, rename and delete implicit collections (refresh phase 3)."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from photree.album.naming import MAX_NAME_BYTES
from photree.collection.naming import collection_target_dir
from photree.collection.refresh.implicit_match import (
    GroupMatch,
    ImplicitIndex,
    match_groups,
)
from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
    filesystem_error,
)
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.refresh.series import SeriesTarget, series_targets
from photree.collection.store.hidden_names import moving_dir
from photree.collection.store.metadata import (
    remove_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    COLLECTION_YAML,
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
)
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.staging import StagingKind, prune_staging_dir

_FINDER_METADATA = ".DS_Store"


@dataclass(frozen=True)
class ImplicitChanges:
    """The implicit collections a refresh created, updated, renamed or deleted."""

    created: tuple[str, ...] = ()
    updated: tuple[str, ...] = ()
    renamed: tuple[tuple[str, str], ...] = ()
    deleted: tuple[str, ...] = ()
    kept_directories: tuple[str, ...] = ()
    """Deleted collections whose directory was kept: it holds other files."""
    errors: tuple[CollectionRefreshError, ...] = ()
    collections: tuple[ExistingCollection, ...] = ()
    """Every collection in the gallery as the stage leaves it."""


def _implicit_metadata(
    base: CollectionMetadata,
    album_ids: tuple[str, ...],
) -> CollectionMetadata:
    return CollectionMetadata(
        id=base.id,
        members=base.members,
        lifecycle=CollectionLifecycle.IMPLICIT,
        strategy=CollectionStrategy.ALBUM_SERIES,
        albums=list(album_ids),
        collections=base.collections,
        images=base.images,
        videos=base.videos,
    )


@dataclass(frozen=True)
class _Update:
    """An existing implicit collection, renamed (date range or title) and/or updated."""

    col: ExistingCollection
    name: str
    path: Path
    metadata: CollectionMetadata

    @property
    def moves(self) -> bool:
        """Whether the collection directory changes."""
        return self.path != self.col.path


@dataclass(frozen=True)
class _Create:
    """A new implicit collection for a series run no existing one matches."""

    name: str
    path: Path
    metadata: CollectionMetadata


@dataclass(frozen=True)
class _Orphan:
    """An implicit collection no album series backs any more."""

    col: ExistingCollection
    empties: bool
    """Removing its metadata leaves the directory empty, so it is removed too."""


def _names(directory: Path) -> set[str]:
    return {child.name for child in directory.iterdir()}


def _plan_orphan(col: ExistingCollection) -> _Orphan:
    """
    Plan the removal of *col*'s metadata, and of its directory if nothing else is in it.

    Finder's ``.DS_Store`` does not count: browsing the directory creates it.
    """
    return _Orphan(
        col=col,
        empties=_names(col.path) <= {PHOTREE_DIR, _FINDER_METADATA}
        and _names(col.path / PHOTREE_DIR) == {COLLECTION_YAML},
    )


@dataclass(frozen=True)
class ImplicitPlan:
    """
    Every change the implicit stage makes, computed before any is applied.

    *existing* holds the collections the plan was made from.
    """

    existing: tuple[ExistingCollection, ...]
    updates: tuple[_Update, ...]
    creates: tuple[_Create, ...]
    orphans: tuple[_Orphan, ...]

    @property
    def changed_updates(self) -> tuple[_Update, ...]:
        """Return the updates whose metadata changes, in plan order."""
        return tuple(u for u in self.updates if u.metadata != u.col.metadata)


def _plan_update(
    gallery_dir: Path,
    col: ExistingCollection,
    target: SeriesTarget,
) -> _Update:
    return _Update(
        col=col,
        name=target.collection_name,
        path=collection_target_dir(gallery_dir, target.collection_name),
        metadata=_implicit_metadata(col.metadata, target.album_ids),
    )


def _plan_create(
    gallery_dir: Path,
    target: SeriesTarget,
    new_id: Callable[[], str],
) -> _Create:
    return _Create(
        name=target.collection_name,
        path=collection_target_dir(gallery_dir, target.collection_name),
        metadata=CollectionMetadata(
            id=new_id(),
            members=CollectionMembers.SMART,
            lifecycle=CollectionLifecycle.IMPLICIT,
            strategy=CollectionStrategy.ALBUM_SERIES,
            albums=list(target.album_ids),
        ),
    )


def _plan(
    gallery_dir: Path,
    existing: tuple[ExistingCollection, ...],
    matches: list[GroupMatch],
    new_id: Callable[[], str],
) -> ImplicitPlan:
    index = ImplicitIndex.build(existing)
    kept = {m.existing.metadata.id for m in matches if m.existing is not None}
    return ImplicitPlan(
        existing=existing,
        updates=tuple(
            _plan_update(gallery_dir, m.existing, m.target)
            for m in matches
            if m.existing is not None
        ),
        creates=tuple(
            _plan_create(gallery_dir, m.target, new_id)
            for m in matches
            if m.existing is None
        ),
        orphans=tuple(
            _plan_orphan(col) for col in index.implicit if col.metadata.id not in kept
        ),
    )


def _vacated(plan: ImplicitPlan) -> tuple[Path, ...]:
    """Return the collection directories the plan moves away or removes."""
    return (
        *(u.col.path for u in plan.updates if u.moves),
        *(o.col.path for o in plan.orphans if o.empties),
    )


def _is_taken(target: Path, vacated: tuple[Path, ...]) -> bool:
    """
    Whether *target* is occupied by something the plan does not vacate.

    Compared with ``samefile`` so that, on a case-insensitive filesystem, a
    case-only rename does not find the collection itself in its way.
    """
    return target.exists() and not any(
        v.exists() and target.samefile(v) for v in vacated
    )


def _target_errors(plan: ImplicitPlan) -> tuple[CollectionRefreshError, ...]:
    vacated = _vacated(plan)
    return (
        *(
            CollectionRefreshError(
                CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS,
                path=u.col.path,
                target=u.path,
            )
            for u in plan.updates
            if u.moves and _is_taken(u.path, vacated)
        ),
        *(
            CollectionRefreshError(
                CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS,
                target=c.path,
            )
            for c in plan.creates
            if _is_taken(c.path, vacated)
        ),
    )


type _Move = tuple[Path, Path]  # source, then destination


def _move_all(moves: list[_Move]) -> tuple[int, OSError | None]:
    """
    Perform the moves in order, stopping at the first failure.

    Returns how many moves were done and the error that stopped the run.
    """
    # Documented exception (docs/guidelines/README.md): a per-item try/except that
    # must stop the run cannot be a comprehension.
    for done, (src, dst) in enumerate(moves):
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
        except OSError as exc:
            return done, exc
    return len(moves), None


def _undo(moves: list[_Move]) -> tuple[_Move, ...]:
    """
    Reverse each move; return those that could not be reversed.

    Each is returned as where the directory is, then where it belongs.
    """
    return tuple(
        (dst, src) for src, dst in moves if _move_all([(dst, src)])[1] is not None
    )


def _move_failed(
    update: _Update,
    exc: OSError,
    stranded: tuple[_Move, ...],
) -> CollectionRefreshError:
    return CollectionRefreshError(
        CollectionRefreshErrorKind.COLLECTION_MOVE_FAILED,
        path=update.col.path,
        target=update.path,
        cause=exc,
        stranded=stranded,
    )


def _move_collections(
    gallery_dir: Path,
    updates: list[_Update],
) -> CollectionRefreshError | None:
    """
    Move each collection to its new path, all or nothing (best effort).

    Moves go through ``.photree/staging/moving/<id>/<name>`` first, so a
    case-only rename and one collection taking another's vacated name both
    work. On a failure, the moves done are rolled back, and the error lists
    what could not be. With ``collections/`` on another filesystem, the first
    move fails, and nothing has moved.
    """
    to_temporary = [
        (u.col.path, moving_dir(gallery_dir, u.col.path, u.metadata.id))
        for u in updates
    ]
    to_final = [
        (temp, u.path) for u, (_, temp) in zip(updates, to_temporary, strict=True)
    ]
    try:
        return _moved_or_rolled_back(updates, to_temporary, to_final)
    finally:
        prune_staging_dir(gallery_dir, StagingKind.MOVING)


def _moved_or_rolled_back(
    updates: list[_Update],
    to_temporary: list[_Move],
    to_final: list[_Move],
) -> CollectionRefreshError | None:
    staged, exc = _move_all(to_temporary)
    if exc is not None:
        return _move_failed(updates[staged], exc, _undo(to_temporary[:staged]))
    done, exc = _move_all(to_final)
    if exc is None:
        return None
    unrestored = {final for final, _ in _undo(to_final[:done])}
    # A collection whose final move could not be undone is not at its
    # temporary name either: it is left at its new name, and belongs back at
    # its old one. Only the others are moved back from their temporary name.
    restorable = [
        move
        for move, (_, final) in zip(to_temporary, to_final, strict=True)
        if final not in unrestored
    ]
    left_at_new_name = tuple(
        (final, original)
        for (original, _), (_, final) in zip(to_temporary, to_final, strict=True)
        if final in unrestored
    )
    return _move_failed(
        updates[done],
        exc,
        (*left_at_new_name, *_undo(restorable)),
    )


@dataclass(frozen=True)
class _Applied:
    """
    How much of a plan was written: a leading part of each step, in order.

    ``orphans`` counts the orphans whose metadata was removed, ``saved`` the
    changed updates (``ImplicitPlan.changed_updates``) whose metadata was
    written, and ``created`` the creations; ``moved`` says whether the moves
    were done (they are rolled back on failure, so it is all or nothing).
    """

    orphans: int
    moved: bool
    saved: int
    created: int
    error: CollectionRefreshError | None = None

    @classmethod
    def all_of(cls, plan: ImplicitPlan) -> _Applied:
        """Return the progress of a plan written in full."""
        return cls(
            orphans=len(plan.orphans),
            moved=True,
            saved=len(plan.changed_updates),
            created=len(plan.creates),
        )


def _run_each[T](
    action: Callable[[T], None],
    items: tuple[T, ...],
) -> tuple[int, OSError | None]:
    """Run *action* on each item in order, stopping at the first failed write."""
    # Documented exception (docs/guidelines/README.md): a per-item try/except that
    # must stop the run and count the items done cannot be a comprehension.
    for done, item in enumerate(items):
        try:
            action(item)
        except OSError as exc:
            return done, exc
    return len(items), None


def _remove_orphan_metadata(orphan: _Orphan) -> None:
    remove_collection_metadata(orphan.col.path)


def _remove_emptied_directory(orphan: _Orphan) -> None:
    (orphan.col.path / _FINDER_METADATA).unlink(missing_ok=True)
    orphan.col.path.rmdir()


def _save_update(update: _Update) -> None:
    save_collection_metadata(update.path, update.metadata)


def _create(create: _Create) -> None:
    create.path.mkdir(parents=True)
    save_collection_metadata(create.path, create.metadata)


def _apply(gallery_dir: Path, plan: ImplicitPlan) -> _Applied:
    """
    Write *plan* to disk: removals, then moves, then metadata and creations.

    An orphan loses only its metadata; its directory goes too only when that
    leaves it empty, so files the user keeps there survive.

    Stops at the first write that fails, and returns how far it got with the
    error: a failed move is rolled back, any other write is left as it is.
    """
    orphans = len(plan.orphans)
    removed, exc = _run_each(_remove_orphan_metadata, plan.orphans)
    if exc is None:
        _, exc = _run_each(
            _remove_emptied_directory,
            tuple(o for o in plan.orphans if o.empties),
        )
    if exc is not None:
        return _Applied(
            removed,
            moved=False,
            saved=0,
            created=0,
            error=filesystem_error(exc),
        )
    move_error = _move_collections(
        gallery_dir,
        [u for u in plan.updates if u.moves],
    )
    if move_error is not None:
        return _Applied(orphans, moved=False, saved=0, created=0, error=move_error)
    saved, exc = _run_each(_save_update, plan.changed_updates)
    if exc is not None:
        return _Applied(
            orphans,
            moved=True,
            saved=saved,
            created=0,
            error=filesystem_error(exc),
        )
    created, exc = _run_each(_create, plan.creates)
    return replace(
        _Applied.all_of(plan),
        created=created,
        error=filesystem_error(exc) if exc is not None else None,
    )


def _planned_collections(plan: ImplicitPlan) -> tuple[ExistingCollection, ...]:
    """Return the collections as the plan leaves them."""
    updated = {
        u.col.metadata.id: ExistingCollection(u.path, u.metadata, u.name)
        for u in plan.updates
    }
    removed = {o.col.metadata.id for o in plan.orphans}
    return (
        *(
            updated.get(col.metadata.id, col)
            for col in plan.existing
            if col.metadata.id not in removed
        ),
        *(ExistingCollection(c.path, c.metadata, c.name) for c in plan.creates),
    )


def _changes(plan: ImplicitPlan, applied: _Applied) -> ImplicitChanges:
    """
    Return the changes *applied* made, and its error.

    A refresh that stops on an error lists only what it wrote, and leaves
    ``collections`` empty: the later stages do not run.
    """
    removed = plan.orphans[: applied.orphans]
    return ImplicitChanges(
        created=tuple(c.name for c in plan.creates[: applied.created]),
        updated=tuple(u.name for u in plan.changed_updates[: applied.saved]),
        renamed=tuple(
            (u.col.name, u.name)
            for u in plan.updates
            if applied.moved and u.col.name != u.name
        ),
        deleted=tuple(o.col.name for o in removed),
        kept_directories=tuple(o.col.name for o in removed if not o.empties),
        errors=(applied.error,) if applied.error is not None else (),
        collections=(_planned_collections(plan) if applied.error is None else ()),
    )


def _too_long_errors(
    targets: list[SeriesTarget],
) -> tuple[CollectionRefreshError, ...]:
    """
    Return an error for each series whose collection name the filesystem refuses.

    The name adds the run's date or date range to the series, so a series
    that fits in its albums' names can still overflow it; caught here, it
    stops the stage before anything is written rather than midway.
    """
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.SERIES_NAME_TOO_LONG,
            name=t.series_title,
            album_names=t.album_names,
        )
        for t in targets
        if len(t.collection_name.encode("utf-8")) > MAX_NAME_BYTES
    )


def plan_implicit_collections(
    gallery_dir: Path,
    albums: tuple[AlbumInfo, ...],
    existing: tuple[ExistingCollection, ...],
    *,
    new_id: Callable[[], str],
) -> ImplicitPlan | tuple[CollectionRefreshError, ...]:
    """
    Plan the implicit collections to create, update, rename, and delete.

    Returns the errors instead when the plan cannot be carried out: series
    name conflicts, collection names over the filesystem's limit, and occupied
    target directories are detected on the whole plan, taking into account the
    directories the plan itself moves away or removes.
    """
    targets = series_targets(albums)
    matches = match_groups(targets, ImplicitIndex.build(existing))
    conflicts = (
        *_too_long_errors(targets),
        *(
            CollectionRefreshError(
                CollectionRefreshErrorKind.SERIES_NAME_CONFLICT,
                name=m.target.collection_name,
            )
            for m in matches
            if m.conflict
        ),
    )
    if conflicts:
        return conflicts
    plan = _plan(gallery_dir, existing, matches, new_id)
    return _target_errors(plan) or plan


def planned_implicit_changes(plan: ImplicitPlan) -> ImplicitChanges:
    """Return the changes carrying out *plan* makes, without making them."""
    return _changes(plan, _Applied.all_of(plan))


def carry_out_implicit_collections(
    gallery_dir: Path,
    plan: ImplicitPlan,
) -> ImplicitChanges:
    """
    Write *plan*, and return the changes made.

    A write that fails stops it, and is returned as an error along with the
    changes written before it.
    """
    return _changes(plan, _apply(gallery_dir, plan))
