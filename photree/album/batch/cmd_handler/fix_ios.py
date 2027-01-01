"""Batch fixing of iOS-specific album issues."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from photree.album.batch.cmd_handler import (
    BatchFailure,
    OnEnd,
    OnStart,
    failures_of,
    run_album_step,
)
from photree.album.fix.ios import FixIosResult, carry_out_fix_ios, plan_fix_ios


@dataclass(frozen=True)
class BatchFixIosResult:
    """
    Result of batch iOS fixing: how many albums were fixed, failures, results.

    *album_results* pairs each fixed album's display name with what its fix did.
    *changed* holds the albums whose files were moved or removed (or would be,
    in a dry run).
    """

    fixed: int
    failures: tuple[BatchFailure, ...] = ()
    album_results: tuple[tuple[str, FixIosResult], ...] = ()
    changed: tuple[Path, ...] = ()


def batch_fix_ios(
    albums: list[Path],
    *,
    dry_run: bool = False,
    rm_orphan_sidecar: bool = False,
    prefer_higher_quality_when_dups: bool = False,
    rm_miscategorized: bool = False,
    rm_miscategorized_safe: bool = False,
    mv_miscategorized: bool = False,
    display_fn: Callable[[Path], str] = lambda p: p.name,
    on_start: OnStart = None,
    on_end: OnEnd = None,
) -> BatchFixIosResult:
    """
    Fix iOS-specific issues on multiple albums.

    Calls ``on_start(name)`` before and ``on_end(name, error)`` after
    each album.
    """

    def fix_one(album_dir: Path) -> FixIosResult:
        plan = plan_fix_ios(
            album_dir,
            rm_orphan_sidecar=rm_orphan_sidecar,
            prefer_higher_quality_when_dups=prefer_higher_quality_when_dups,
            rm_miscategorized=rm_miscategorized,
            rm_miscategorized_safe=rm_miscategorized_safe,
            mv_miscategorized=mv_miscategorized,
        )
        return plan.result() if dry_run else carry_out_fix_ios(album_dir, plan)

    outcomes = [
        run_album_step(
            album_dir,
            partial(fix_one, album_dir),
            name=display_fn(album_dir),
            on_start=on_start,
            on_end=on_end,
        )
        for album_dir in albums
    ]
    failures = failures_of(outcomes)
    return BatchFixIosResult(
        fixed=len(albums) - len(failures),
        failures=failures,
        album_results=tuple((o.name, o.value) for o in outcomes if o.value is not None),
        changed=tuple(
            o.album_dir for o in outcomes if o.value is not None and o.value.changed
        ),
    )
