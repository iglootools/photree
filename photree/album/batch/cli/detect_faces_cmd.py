"""The ``photree albums detect-faces`` command."""

from typing import Annotated

import typer

from photree.album.batch.batchcli.detect_faces import run_batch_detect_faces
from photree.album.batch.batchcli.resolution import resolve_check_batch_albums
from photree.album.batch.cli.app import app
from photree.album.batch.cli.options import ALBUM_DIR_OPTION, DIR_OPTION
from photree.album.cli.runtime import album_runtime_of
from photree.album.store.album_discovery import discover_albums
from photree.clihelpers.commands import changes_batch, logged
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.sysdeps import face_detection_deps, require_system_deps


@app.command("detect-faces")
@logged("albums detect-faces", changes_batch(discover_albums))
def detect_faces_cmd(
    ctx: typer.Context,
    base_dir: DIR_OPTION = None,
    album_dirs: ALBUM_DIR_OPTION = None,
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
    Run face detection on images in multiple albums.

    Runs even in a gallery with faces-enabled: false, which only keeps face
    detection out of refresh and import.
    """
    runtime = album_runtime_of(ctx)
    cwd = runtime.cwd()
    require_system_deps(face_detection_deps(runtime.image_engine), which=runtime.which)
    albums, display_base = resolve_check_batch_albums(base_dir, album_dirs, cwd=cwd)
    run_batch_detect_faces(
        albums,
        display_base,
        redetect=redetect,
        refresh_thumbs=refresh_thumbs,
        dry_run=dry_run,
        refresh_gallery=gallery_refresh,
        runtime=runtime,
        analyzer_factory=runtime.face_analyzer_factory,
        make_thumbnail=runtime.make_face_thumbnail,
    )
