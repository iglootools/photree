"""``albums fix`` / ``albums fix-ios`` wrappers."""

from collections.abc import Callable, Sequence
from pathlib import Path

import typer

from photree.album.batch.batchcli.failures import (
    album_reports_block,
    exit_if_no_albums,
    finish_batch,
    on_step_end,
)
from photree.album.batch.batchcli.resolution import make_display_fn
from photree.album.batch.cmd_handler.fix import batch_fix
from photree.album.batch.cmd_handler.fix_ios import batch_fix_ios
from photree.album.fix.ios.output import format_fix_ios_result
from photree.album.fix.output import batch_fix_summary, format_fix_result
from photree.clihelpers.console import console
from photree.clihelpers.gallery_refresh import AlbumState, GalleryRefresh
from photree.clihelpers.progress import BatchProgressBar
from photree.clihelpers.runtime import Runtime
from photree.common.output.formatting import format_dry_run, format_flags


def _print_reports[R](
    album_results: Sequence[tuple[str, R]],
    format_result: Callable[[R], list[str]],
) -> None:
    """Print each album's fix result, leaving out those with nothing to say."""
    reports = [
        (name, "\n".join(lines))
        for name, result in album_results
        if (lines := format_result(result))
    ]
    if reports:
        typer.echo("")
        typer.echo(album_reports_block(reports), color=True)


def fix_retry_flags(
    *,
    fix_id: bool,
    new_id: bool,
    rm_upstream: bool,
    rm_orphan: bool,
    force: bool,
    dry_run: bool,
) -> list[tuple[str, bool]]:
    """
    Pair each flag a ``fix`` retry repeats with whether the run used it.

    The single-album retry must carry the same fixes, or it only prints
    "No fix specified".
    """
    return [
        ("--id", fix_id),
        ("--new-id", new_id),
        ("--rm-upstream", rm_upstream),
        ("--rm-orphan", rm_orphan),
        ("--force", force),
        ("--dry-run", dry_run),
    ]


def fix_ios_retry_flags(
    *,
    rm_orphan_sidecar: bool,
    prefer_higher_quality_when_dups: bool,
    rm_miscategorized: bool,
    rm_miscategorized_safe: bool,
    mv_miscategorized: bool,
    dry_run: bool,
) -> list[tuple[str, bool]]:
    """Pair each flag a ``fix-ios`` retry repeats with whether the run used it."""
    return [
        ("--rm-orphan-sidecar", rm_orphan_sidecar),
        ("--prefer-higher-quality-when-dups", prefer_higher_quality_when_dups),
        ("--rm-miscategorized", rm_miscategorized),
        ("--rm-miscategorized-safe", rm_miscategorized_safe),
        ("--mv-miscategorized", mv_miscategorized),
        ("--dry-run", dry_run),
    ]


def run_batch_fix(
    albums: list[Path],
    display_base: Path | None,
    *,
    fix_id: bool = False,
    new_id: bool = False,
    rm_upstream: bool = False,
    rm_orphan: bool = False,
    dry_run: bool = False,
    force: bool = False,
    refresh_gallery: bool,
    runtime: Runtime,
) -> None:
    """Shared implementation for gallery fix / albums fix."""
    cwd = runtime.cwd()
    galleries = GalleryRefresh.prepare(
        runtime,
        albums,
        enabled=refresh_gallery,
        dry_run=dry_run,
        leaves=AlbumState.STALE if rm_upstream or rm_orphan else AlbumState.FRESH,
    )
    exit_if_no_albums(albums, display_base)

    with BatchProgressBar(
        total=len(albums),
        description="Fixing",
        done_description="fix",
    ) as progress:
        result = batch_fix(
            albums,
            fix_id=fix_id,
            new_id=new_id,
            rm_upstream=rm_upstream,
            rm_orphan=rm_orphan,
            dry_run=dry_run,
            force=force,
            display_fn=make_display_fn(display_base, cwd),
            on_start=progress.on_start,
            on_end=on_step_end(progress),
        )

    _print_reports(
        result.album_results,
        lambda fix_result: format_fix_result(fix_result, dry_run=dry_run),
    )
    console.print(
        format_dry_run(
            batch_fix_summary(result.fixed, len(result.failures), dry_run=dry_run),
            dry_run=dry_run,
            markup=True,
        ),
    )
    retry_flags = format_flags(
        fix_retry_flags(
            fix_id=fix_id,
            new_id=new_id,
            rm_upstream=rm_upstream,
            rm_orphan=rm_orphan,
            force=force,
            dry_run=dry_run,
        ),
    )
    finish_batch(
        result.failures,
        "fix",
        cwd,
        extra_flags=retry_flags,
        changed=result.changed,
        gallery_refresh=galleries,
    )


def run_batch_fix_ios(
    albums: list[Path],
    display_base: Path | None,
    *,
    dry_run: bool = False,
    rm_orphan_sidecar: bool = False,
    prefer_higher_quality_when_dups: bool = False,
    rm_miscategorized: bool = False,
    rm_miscategorized_safe: bool = False,
    mv_miscategorized: bool = False,
    refresh_gallery: bool,
    runtime: Runtime,
) -> None:
    """Shared implementation for gallery fix-ios / albums fix-ios."""
    cwd = runtime.cwd()
    galleries = GalleryRefresh.prepare(
        runtime,
        albums,
        enabled=refresh_gallery,
        dry_run=dry_run,
        leaves=AlbumState.STALE,
    )
    exit_if_no_albums(albums, display_base, noun="iOS album")

    with BatchProgressBar(
        total=len(albums),
        description="Fixing",
        done_description="fix-ios",
    ) as progress:
        result = batch_fix_ios(
            albums,
            dry_run=dry_run,
            rm_orphan_sidecar=rm_orphan_sidecar,
            prefer_higher_quality_when_dups=prefer_higher_quality_when_dups,
            rm_miscategorized=rm_miscategorized,
            rm_miscategorized_safe=rm_miscategorized_safe,
            mv_miscategorized=mv_miscategorized,
            display_fn=make_display_fn(display_base, cwd),
            on_start=progress.on_start,
            on_end=on_step_end(progress),
        )

    _print_reports(
        result.album_results,
        lambda fix_result: format_fix_ios_result(fix_result, dry_run=dry_run),
    )
    console.print(
        format_dry_run(
            batch_fix_summary(result.fixed, len(result.failures), dry_run=dry_run),
            dry_run=dry_run,
            markup=True,
        ),
    )
    finish_batch(
        result.failures,
        "fix-ios",
        cwd,
        extra_flags=format_flags(
            fix_ios_retry_flags(
                rm_orphan_sidecar=rm_orphan_sidecar,
                prefer_higher_quality_when_dups=prefer_higher_quality_when_dups,
                rm_miscategorized=rm_miscategorized,
                rm_miscategorized_safe=rm_miscategorized_safe,
                mv_miscategorized=mv_miscategorized,
                dry_run=dry_run,
            ),
        ),
        changed=result.changed,
        gallery_refresh=galleries,
    )
