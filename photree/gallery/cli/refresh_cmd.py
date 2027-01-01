"""The ``photree gallery refresh`` command."""

from typing import Annotated

import typer

from photree.album.batch.batchcli.resolution import resolve_gallery_albums
from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sysdeps import refresh_deps, require_system_deps
from photree.gallery.cli.app import app
from photree.gallery.cli.refresh_ops import run_gallery_refresh


@app.command("refresh")
@logged("gallery refresh", changes_gallery)
def refresh_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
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
    Refresh a gallery's albums, face clusters, GPS tracks, collections and browsable/.

    The recordings in the to-import-gps-tracks/ of an album become GPS tracks, linked
    to it and to the albums of its series on the same day. The files added to the GPS
    tracks get an ID too, and each track is named after them.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    which = runtime.which
    require_system_deps(refresh_deps(runtime.image_engine), which=which)

    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    albums, display_base = resolve_gallery_albums(resolved)
    run_gallery_refresh(
        resolved,
        albums,
        display_base=display_base,
        dry_run=dry_run,
        force_browsable=refresh_browsable,
        force_jpeg=refresh_jpeg,
        force_exif_cache=refresh_exif_cache,
        redetect_faces=redetect_faces,
        refresh_face_thumbs=refresh_face_thumbs,
        runtime=runtime,
    )
