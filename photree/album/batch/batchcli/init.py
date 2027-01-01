"""``albums init`` wrapper."""

from pathlib import Path

import typer

from photree.album.batch.batchcli.failures import (
    exit_if_no_albums,
    finish_batch,
    on_step_end,
)
from photree.album.batch.batchcli.resolution import make_display_fn
from photree.album.batch.cmd_handler.init import batch_init
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.progress import BatchProgressBar
from photree.clihelpers.runtime import Runtime
from photree.common.output.formatting import format_dry_run, format_flags


def run_batch_init(
    albums: list[Path],
    display_base: Path | None,
    *,
    dry_run: bool = False,
    refresh_gallery: bool,
    runtime: Runtime,
) -> None:
    """
    Initialize the metadata of *albums*, print a summary, exit 1 on any failure.

    Albums that already have an ID are skipped, not failed.
    """
    cwd = runtime.cwd()
    exit_if_no_albums(albums, display_base)

    with BatchProgressBar(
        total=len(albums),
        description="Initializing",
        done_description="init",
    ) as progress:
        result = batch_init(
            albums,
            dry_run=dry_run,
            display_fn=make_display_fn(display_base, cwd),
            on_start=progress.on_start,
            on_end=on_step_end(progress),
            on_already_initialized=lambda name, album_id: progress.on_skipped(
                name,
                f"already initialized: {album_id}",
                warn=True,
            ),
        )

    typer.echo(
        format_dry_run(
            (
                f"\n{len(result.initialized)} album(s) would be initialized"
                if dry_run
                else f"\nDone. {len(result.initialized)} album(s) initialized"
            )
            + (
                f", {result.skipped} already initialized (skipped)"
                if result.skipped
                else ""
            )
            + f", {len(result.failures)} failed.",
            dry_run=dry_run,
        ),
    )
    finish_batch(
        result.failures,
        "init",
        cwd,
        extra_flags=format_flags([("--dry-run", dry_run)]),
        changed=result.initialized,
        gallery_refresh=GalleryRefresh(
            runtime,
            enabled=refresh_gallery,
            dry_run=dry_run,
        ),
    )
