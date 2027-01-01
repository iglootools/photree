"""The ``photree album detect-faces`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.cli.app import app
from photree.album.cli.media_source_conflict import exit_on_media_source_conflict
from photree.album.cli.runtime import album_runtime_of
from photree.album.cli.unsupported import warn_unsupported_images
from photree.album.derived.faces.output import format_face_failures
from photree.album.derived.faces.refresh import (
    FaceRefreshResult,
    FaceSourceRefreshResult,
    plan_face_refresh,
    planned_result,
    refresh_face_data,
)
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.sysdeps import face_detection_deps, require_system_deps
from photree.common.output.formatting import format_dry_run, indent


@app.command("detect-faces")
@logged("album detect-faces", changes_param("album_dir"))
def detect_faces_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
    redetect: Annotated[
        bool,
        typer.Option(
            "--redetect",
            help="Re-run face detection on all images (reuses cached thumbnails).",
        ),
    ] = False,
    refresh_thumbs: Annotated[
        bool,
        typer.Option(
            "--refresh-thumbs",
            help=(
                "Regenerate every face thumbnail from its original and re-run "
                "face detection on all images."
            ),
        ),
    ] = False,
) -> None:
    """
    Run face detection on album images.

    Runs even in a gallery with faces-enabled: false, which only keeps face
    detection out of refresh and import.
    """
    runtime = album_runtime_of(ctx)
    require_system_deps(face_detection_deps(runtime.image_engine), which=runtime.which)

    with exit_on_media_source_conflict(runtime.cwd()):
        result = (
            _planned(album_dir, redetect=redetect, refresh_thumbs=refresh_thumbs)
            if dry_run
            else refresh_face_data(
                album_dir,
                analyzer_factory=runtime.face_analyzer_factory,
                redetect=redetect,
                refresh_thumbs=refresh_thumbs,
                max_workers=runtime.cpu_count(),
                make_thumbnail=runtime.make_face_thumbnail,
            )
        )

    if not result.by_media_source:
        typer.echo("No media sources with archives found.")
        raise typer.Exit(code=0)

    for ms_name, ms_result in result.by_media_source:
        typer.echo(
            indent(
                format_dry_run(
                    f"{ms_name}: {_source_summary(ms_result, dry_run=dry_run)}",
                    dry_run=dry_run,
                ),
            ),
        )

    if result.failures:
        err_console.print("\nFailed images:")
        for line in format_face_failures(result.failures):
            err_console.print(indent(line), markup=False)
    if not dry_run:
        warn_unsupported_images([album_dir], runtime.cwd())
    # The faces found are new to the gallery even when some images failed.
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [album_dir],
        failed=bool(result.failures),
    )


def _planned(
    album_dir: Path,
    *,
    redetect: bool,
    refresh_thumbs: bool,
) -> FaceRefreshResult:
    """Return the counts a refresh would report, from its plan: a dry run."""
    plan = plan_face_refresh(
        album_dir,
        redetect=redetect,
        refresh_thumbs=refresh_thumbs,
    )
    return FaceRefreshResult(
        by_media_source=tuple(
            (name, planned_result(source)) for name, source in plan.by_media_source
        ),
    )


def _source_summary(ms_result: FaceSourceRefreshResult, *, dry_run: bool) -> str:
    return ", ".join(
        [
            f"{ms_result.processed} {'would be processed' if dry_run else 'processed'}",
            f"{ms_result.skipped} skipped",
            *(
                [f"{ms_result.faces_detected} face(s)"]
                if ms_result.faces_detected
                else []
            ),
            *([f"{ms_result.failed} failed"] if ms_result.failed else []),
            *(
                [f"{len(ms_result.unsupported)} unsupported"]
                if ms_result.unsupported
                else []
            ),
        ],
    )
