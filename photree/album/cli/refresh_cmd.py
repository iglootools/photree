"""The ``photree album refresh`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.check.output.derived import derived_failures_report
from photree.album.cli.app import app
from photree.album.cli.media_source_conflict import exit_on_media_source_conflict
from photree.album.cli.runtime import album_runtime_of
from photree.album.cli.unsupported import warn_unsupported_images
from photree.album.refresh import (
    AlbumRefreshResult,
    FaceRefreshStep,
    plan_album_refresh,
    refresh_album_derived_data,
)
from photree.album.store.album_discovery import has_media_sources
from photree.album.store.metadata import album_metadata_path
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import console, err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.sysdeps import refresh_deps, require_system_deps
from photree.common.exif import exiftool_session
from photree.common.fs import relative_path
from photree.common.output.formatting import CHECK, format_dry_run
from photree.foundation.gallery_metadata import (
    resolve_faces_enabled,
    resolve_link_mode,
)


@app.command("refresh")
@logged("album refresh", changes_param("album_dir"))
def refresh_cmd(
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
    refresh_browsable: Annotated[
        bool,
        typer.Option(
            "--refresh-browsable",
            help="Force rebuild all browsable dirs and JPEGs (skip check gate).",
        ),
    ] = False,
    refresh_jpeg: Annotated[
        bool,
        typer.Option(
            "--refresh-jpeg",
            help="Force rebuild all JPEG directories (skip check gate).",
        ),
    ] = False,
    refresh_exif_cache: Annotated[
        bool,
        typer.Option(
            "--refresh-exif-cache",
            help="Force re-read all EXIF timestamps.",
        ),
    ] = False,
    redetect_faces: Annotated[
        bool,
        typer.Option(
            "--redetect-faces",
            help="Re-run face detection on all images (reuses cached thumbnails).",
        ),
    ] = False,
    refresh_face_thumbs: Annotated[
        bool,
        typer.Option(
            "--refresh-face-thumbs",
            help=(
                "Regenerate every face thumbnail from its original and re-run "
                "face detection on all images."
            ),
        ),
    ] = False,
) -> None:
    """
    Refresh derived album data (browsable, JPEG, media IDs, EXIF cache, faces).

    The gallery holding the album is then refreshed too.
    """
    runtime = album_runtime_of(ctx)
    cwd = runtime.cwd()
    which = runtime.which
    _require_album(album_dir, cwd)
    require_system_deps(refresh_deps(runtime.image_engine), which=which)

    galleries = GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run)
    link_mode = resolve_link_mode(None, album_dir)
    faces_enabled = resolve_faces_enabled(album_dir)
    if dry_run:
        with exit_on_media_source_conflict(cwd):
            run_with_spinner(
                "Refreshing album...",
                lambda: plan_album_refresh(
                    album_dir,
                    link_mode=link_mode,
                    force_browsable=refresh_browsable,
                    force_jpeg=refresh_jpeg,
                    force_exif_cache=refresh_exif_cache,
                    faces=(
                        FaceRefreshStep(
                            redetect=redetect_faces,
                            refresh_thumbs=refresh_face_thumbs,
                        )
                        if faces_enabled
                        else None
                    ),
                ),
            )
        console.print(
            format_dry_run(f"{CHECK} album refresh planned", dry_run=True, markup=True),
        )
        galleries.run([album_dir])
        return

    with exiftool_session(which=which) as exiftool, exit_on_media_source_conflict(cwd):
        result = run_with_spinner(
            "Refreshing album...",
            lambda: refresh_album_derived_data(
                album_dir,
                link_mode=link_mode,
                exiftool=exiftool,
                analyzer_factory=(
                    runtime.face_analyzer_factory if faces_enabled else None
                ),
                force_browsable=refresh_browsable,
                force_jpeg=refresh_jpeg,
                force_exif_cache=refresh_exif_cache,
                redetect_faces=redetect_faces,
                refresh_face_thumbs=refresh_face_thumbs,
                max_workers=runtime.cpu_count(),
            ),
        )

    if result.success:
        console.print(f"{CHECK} album refresh complete")
    else:
        _report_failures(result, album_dir=relative_path(album_dir, cwd))
    warn_unsupported_images([album_dir], cwd)
    galleries.finish([album_dir], failed=not result.success)


def _require_album(album_dir: Path, cwd: Path) -> None:
    """
    Exit 1 unless *album_dir* has an ``album.yaml`` or a media source.

    A refresh writes ``.photree/`` into the directory it is given, so run on
    the wrong one (a gallery root, an empty directory) it would report
    success having turned that directory into a broken album.
    """
    album_yaml = album_metadata_path(album_dir)
    if not (album_yaml.is_file() or has_media_sources(album_dir)):
        shown = relative_path(album_dir, cwd)
        err_console.print(
            f"Not an album: {shown} has no {relative_path(album_yaml, cwd)}"
            " and no media source (ios-<name>/ or std-<name>/).\n"
            f"Run 'photree album init --album-dir \"{shown}\"' to make it one,"
            " or pass an album with --album-dir.",
            markup=False,
        )
        raise typer.Exit(code=1)


def _report_failures(result: AlbumRefreshResult, *, album_dir: Path) -> None:
    """Print every JPEG and face-detection failure, each with its retry command."""
    err_console.print(
        derived_failures_report(
            result.jpeg_failures,
            result.face_failures,
            str(album_dir),
        ),
    )
