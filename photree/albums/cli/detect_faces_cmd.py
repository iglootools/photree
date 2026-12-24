"""The ``photree albums detect-faces`` command."""

from typing import Annotated

import typer

from photree.album.cli.runtime import album_runtime_of
from photree.albums.batchcli.detect_faces import run_batch_detect_faces
from photree.albums.batchcli.resolution import resolve_check_batch_albums
from photree.albums.cli.app import app
from photree.albums.cli.options import ALBUM_DIR_OPTION, DIR_OPTION
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.sysdeps import FACE_DETECTION_DEPS, require_system_deps


@app.command("detect-faces")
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
    require_system_deps(FACE_DETECTION_DEPS, which=runtime.which)
    albums, display_base = resolve_check_batch_albums(base_dir, album_dirs, cwd=cwd)
    run_batch_detect_faces(
        albums,
        display_base,
        redetect=redetect,
        refresh_thumbs=refresh_thumbs,
        dry_run=dry_run,
        cwd=cwd,
        max_workers=runtime.cpu_count(),
        analyzer_factory=runtime.face_analyzer_factory,
        make_thumbnail=runtime.make_face_thumbnail,
        gallery_refresh=GalleryRefresh(
            runtime,
            enabled=gallery_refresh,
            dry_run=dry_run,
        ),
    )
