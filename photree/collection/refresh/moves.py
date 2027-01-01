"""Rename collection directories, all or none."""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.collection.refresh.result import (
    CollectionRefreshError,
    CollectionRefreshErrorKind,
)
from photree.collection.refresh.scan import ExistingCollection
from photree.collection.store.hidden_names import moving_dir
from photree.common.batch import run_until_failure
from photree.common.filechanges import make_dirs, rename_path
from photree.foundation.ids import CollectionId
from photree.foundation.naming import MAX_NAME_BYTES
from photree.foundation.staging import StagingKind, prune_staging_dir


@dataclass(frozen=True)
class CollectionMove:
    """A collection directory to rename: from *path* to *target*."""

    collection_id: CollectionId
    path: Path
    target: Path


type _Move = tuple[Path, Path]  # source, then destination


def _is_taken(target: Path, vacated: tuple[Path, ...]) -> bool:
    """
    Whether *target* is occupied by something the moves do not vacate.

    Compared with ``samefile`` so that, on a case-insensitive filesystem, a
    case-only rename does not find the collection itself in its way.
    """
    return target.exists() and not any(target.samefile(v) for v in vacated)


def plan_moves(
    renamed: Iterable[tuple[ExistingCollection, ExistingCollection]],
) -> tuple[CollectionMove, ...]:
    """Return the moves from each collection to itself *renamed*, if it changed."""
    return tuple(
        CollectionMove(old.metadata.id, old.path, new.path)
        for old, new in renamed
        if old.path != new.path
    )


def check_moves(
    moves: tuple[CollectionMove, ...],
    *,
    created: Sequence[Path] = (),
    removed: Sequence[Path] = (),
) -> tuple[CollectionRefreshError, ...]:
    """
    Return an error for each of *moves* whose target is too long a name, or taken.

    By a directory that is neither moved away nor among those *removed* before, or
    by another move. The directories to be *created* must be free too.
    """
    return (*_too_long(moves), *_taken_targets(moves, created, removed))


def _too_long(
    moves: tuple[CollectionMove, ...],
) -> tuple[CollectionRefreshError, ...]:
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.DATED_NAME_TOO_LONG,
            path=m.path,
        )
        for m in moves
        if len(m.target.name.encode("utf-8")) > MAX_NAME_BYTES
    )


def _taken_targets(
    moves: tuple[CollectionMove, ...],
    created: Sequence[Path],
    removed: Sequence[Path],
) -> tuple[CollectionRefreshError, ...]:
    vacated = (*(m.path for m in moves), *removed)
    wanted = [*((m.path, m.target) for m in moves), *((None, p) for p in created)]
    counts = Counter(target for _, target in wanted)
    return tuple(
        CollectionRefreshError(
            CollectionRefreshErrorKind.COLLECTION_TARGET_EXISTS,
            path=path,
            target=target,
        )
        for path, target in wanted
        if _is_taken(target, vacated) or counts[target] > 1
    )


def _move(move: _Move) -> None:
    src, dst = move
    make_dirs(dst.parent)
    rename_path(src, dst)


def _undo(moves: list[_Move]) -> tuple[_Move, ...]:
    """
    Reverse each move; return those that could not be reversed.

    Each is returned as where the directory is, then where it belongs.
    """
    return tuple(
        (dst, src)
        for src, dst in moves
        if run_until_failure(_move, [(dst, src)])[1] is not None
    )


def _move_failed(
    move: CollectionMove,
    exc: OSError,
    stranded: tuple[_Move, ...],
) -> CollectionRefreshError:
    return CollectionRefreshError(
        CollectionRefreshErrorKind.COLLECTION_MOVE_FAILED,
        path=move.path,
        target=move.target,
        cause=exc,
        stranded=stranded,
    )


def move_collections(
    gallery_dir: Path,
    moves: tuple[CollectionMove, ...],
) -> CollectionRefreshError | None:
    """
    Move each collection to its target, all or nothing (best effort).

    Moves go through ``.photree/staging/moving/<id>/<name>`` first, so a
    case-only rename and one collection taking another's vacated name both
    work. On a failure, the moves done are rolled back, and the error lists
    what could not be. With ``collections/`` on another filesystem, the first
    move fails, and nothing has moved.
    """
    to_temporary = [
        (m.path, moving_dir(gallery_dir, m.path, m.collection_id)) for m in moves
    ]
    to_final = [
        (temp, m.target) for m, (_, temp) in zip(moves, to_temporary, strict=True)
    ]
    try:
        return _moved_or_rolled_back(moves, to_temporary, to_final)
    finally:
        prune_staging_dir(gallery_dir, StagingKind.MOVING)


def _moved_or_rolled_back(
    moves: tuple[CollectionMove, ...],
    to_temporary: list[_Move],
    to_final: list[_Move],
) -> CollectionRefreshError | None:
    staged, exc = run_until_failure(_move, to_temporary)
    if exc is not None:
        return _move_failed(moves[staged], exc, _undo(to_temporary[:staged]))
    done, exc = run_until_failure(_move, to_final)
    if exc is None:
        return None
    unrestored = {final for final, _ in _undo(to_final[:done])}
    # A collection whose final move could not be undone is not at its temporary name
    # either: it is left at its new name, and belongs back at its old one. Only
    # the others are moved back from their temporary name.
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
        moves[done],
        exc,
        (*left_at_new_name, *_undo(restorable)),
    )
