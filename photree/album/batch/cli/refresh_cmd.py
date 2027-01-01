"""The ``photree albums refresh`` command."""

from typing import Annotated

import typer

from photree.album.batch.batchcli.refresh import run_batch_refresh
from photree.album.batch.batchcli.resolution import resolve_check_batch_albums
from photree.album.batch.cli.app import app
from photree.album.batch.cli.options import ALBUM_DIR_OPTION, DIR_OPTION
from photree.album.store.album_discovery import discover_albums
from photree.clihelpers.commands import changes_batch, logged
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sysdeps import refresh_deps, require_system_deps


@app.command("refresh")
@logged("albums refresh", changes_batch(discover_albums))
def refresh_cmd(
    ctx: typer.Context,
    base_dir: DIR_OPTION = None,
    album_dirs: ALBUM_DIR_OPTION = None,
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
    Refresh all derived album data for multiple albums.

    The galleries holding them are then refreshed too, once each.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    which = runtime.which
    require_system_deps(refresh_deps(runtime.image_engine), which=which)

    albums, display_base = resolve_check_batch_albums(base_dir, album_dirs, cwd=cwd)
    run_batch_refresh(
        albums,
        display_base,
        dry_run=dry_run,
        force_browsable=refresh_browsable,
        force_jpeg=refresh_jpeg,
        force_exif_cache=refresh_exif_cache,
        redetect_faces=redetect_faces,
        refresh_face_thumbs=refresh_face_thumbs,
        runtime=runtime,
        gallery_refresh=GalleryRefresh(
            runtime,
            enabled=gallery_refresh,
            dry_run=dry_run,
        ),
    )
