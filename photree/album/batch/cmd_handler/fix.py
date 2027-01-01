"""Batch album fixing."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from photree.album import fix as album_fixes
from photree.album.batch.cmd_handler import (
    BatchFailure,
    OnEnd,
    OnStart,
    failures_of,
    run_album_step,
)
from photree.album.fix import FixResult
from photree.album.id import generate_album_id
from photree.album.store.album_id import (
    AlbumIdAction,
    carry_out_album_id,
    plan_album_id_assignment,
)
from photree.common.journal import is_item_done
from photree.foundation.ids import AlbumId


@dataclass(frozen=True)
class BatchFixResult:
    """
    Result of batch album fixing: how many albums were fixed, failures, results.

    *album_results* pairs each album's display name with what its file fixes
    (``--rm-upstream``, ``--rm-orphan``) did, for every album that ran them.
    *changed* holds the albums given an ID or losing files (or that would be,
    in a dry run), leaving out those that had nothing to fix.
    """

    fixed: int
    failures: tuple[BatchFailure, ...] = ()
    album_results: tuple[tuple[str, FixResult], ...] = ()
    changed: tuple[Path, ...] = ()


@dataclass(frozen=True)
class _FixOptions:
    fix_id: bool
    new_id: bool
    rm_upstream: bool
    rm_orphan: bool
    dry_run: bool
    force: bool
    generate_id: Callable[[], AlbumId]


@dataclass(frozen=True)
class _FixedAlbum:
    """What the fixes did to one album; *files* is ``None`` when no file fix ran."""

    id_written: bool
    files: FixResult | None

    @property
    def changed(self) -> bool:
        return self.id_written or (self.files is not None and self.files.changed)


def _fix_one(album_dir: Path, opts: _FixOptions) -> _FixedAlbum:
    return _FixedAlbum(
        id_written=(opts.fix_id or opts.new_id) and _fix_id(album_dir, opts),
        files=(
            _fix_files(album_dir, opts) if opts.rm_upstream or opts.rm_orphan else None
        ),
    )


def _fix_id(album_dir: Path, opts: _FixOptions) -> bool:
    """Give the album its ID; return whether one was written, or would be."""
    id_plan = plan_album_id_assignment(album_dir, replace=opts.new_id)
    if not opts.dry_run:
        carry_out_album_id(album_dir, id_plan, new_id=opts.generate_id)
    return id_plan.action is not AlbumIdAction.KEEP


def _fix_files(album_dir: Path, opts: _FixOptions) -> FixResult:
    plan = album_fixes.plan_fix(
        album_dir,
        rm_upstream_flag=opts.rm_upstream,
        rm_orphan_flag=opts.rm_orphan,
        force=opts.force,
    )
    return plan.result() if opts.dry_run else album_fixes.carry_out_fix(album_dir, plan)


def batch_fix(
    albums: list[Path],
    *,
    fix_id: bool = False,
    new_id: bool = False,
    rm_upstream: bool = False,
    rm_orphan: bool = False,
    dry_run: bool = False,
    force: bool = False,
    display_fn: Callable[[Path], str] = lambda p: p.name,
    on_start: OnStart = None,
    on_end: OnEnd = None,
    generate_id: Callable[[], AlbumId] = generate_album_id,
) -> BatchFixResult:
    """
    Fix multiple albums and return aggregated results.

    Calls ``on_start(name)`` before and ``on_end(name, error)`` after
    each album. *force* is passed to rm-upstream (see :func:`album.fix.run_fix`).
    """
    opts = _FixOptions(
        fix_id,
        new_id,
        rm_upstream,
        rm_orphan,
        dry_run,
        force,
        generate_id,
    )
    # A second new ID would orphan what the interrupted run's refers to.
    pending = [a for a in albums if not is_item_done(str(a))]
    outcomes = [
        run_album_step(
            album_dir,
            partial(_fix_one, album_dir, opts),
            name=display_fn(album_dir),
            on_start=on_start,
            on_end=on_end,
        )
        for album_dir in pending
    ]
    failures = failures_of(outcomes)
    return BatchFixResult(
        fixed=len(pending) - len(failures),
        failures=failures,
        album_results=tuple(
            (o.name, o.value.files)
            for o in outcomes
            if o.value is not None and o.value.files is not None
        ),
        changed=tuple(
            o.album_dir for o in outcomes if o.value is not None and o.value.changed
        ),
    )
