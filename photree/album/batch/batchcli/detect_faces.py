"""``albums detect-faces`` wrapper."""

from pathlib import Path

import typer

from photree.album.batch.batchcli.failures import (
    exit_if_no_albums,
    finish_batch,
    on_step_end,
)
from photree.album.batch.batchcli.resolution import make_display_fn
from photree.album.batch.cmd_handler.detect_faces import batch_detect_faces
from photree.album.cli.unsupported import warn_unsupported_images
from photree.album.derived.faces.detect import FaceAnalyzerFactory, MakeThumbnailFn
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.progress import BatchProgressBar
from photree.clihelpers.runtime import Runtime
from photree.common.output.formatting import format_dry_run, format_flags


def detect_faces_retry_flags(
    *,
    redetect: bool,
    refresh_thumbs: bool,
    dry_run: bool,
) -> list[tuple[str, bool]]:
    """Pair each flag a ``detect-faces`` retry repeats with whether the run used it."""
    return [
        ("--redetect", redetect),
        ("--refresh-thumbs", refresh_thumbs),
        ("--dry-run", dry_run),
    ]


def run_batch_detect_faces(
    albums: list[Path],
    display_base: Path | None,
    *,
    redetect: bool = False,
    refresh_thumbs: bool = False,
    dry_run: bool = False,
    refresh_gallery: bool,
    runtime: Runtime,
    analyzer_factory: FaceAnalyzerFactory,
    make_thumbnail: MakeThumbnailFn,
) -> None:
    """Run face detection on *albums*, print a summary, exit 1 on any failure."""
    cwd = runtime.cwd()
    exit_if_no_albums(albums, display_base)

    with BatchProgressBar(
        total=len(albums),
        description="Detecting faces",
        done_description="detect-faces",
    ) as progress:
        result = batch_detect_faces(
            albums,
            redetect=redetect,
            refresh_thumbs=refresh_thumbs,
            dry_run=dry_run,
            display_fn=make_display_fn(display_base, cwd),
            max_workers=runtime.cpu_count(),
            analyzer_factory=analyzer_factory,
            make_thumbnail=make_thumbnail,
            on_start=progress.on_start,
            on_end=on_step_end(progress),
        )

    tally = (
        f"{result.succeeded} album(s) would be processed"
        if dry_run
        else f"Done. {result.succeeded} album(s) processed"
    )
    typer.echo(
        format_dry_run(f"\n{tally}, {len(result.failures)} failed.", dry_run=dry_run),
    )
    if not dry_run:
        warn_unsupported_images(albums, cwd)
    finish_batch(
        result.failures,
        "detect-faces",
        cwd,
        extra_flags=format_flags(
            detect_faces_retry_flags(
                redetect=redetect,
                refresh_thumbs=refresh_thumbs,
                dry_run=dry_run,
            ),
        ),
        changed=albums,
        gallery_refresh=GalleryRefresh(
            runtime,
            enabled=refresh_gallery,
            dry_run=dry_run,
        ),
    )
