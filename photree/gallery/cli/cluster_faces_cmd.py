"""The ``photree gallery cluster-faces`` command."""

from typing import Annotated

import typer

from photree.album.batch.batchcli.refresh import run_batch_refresh
from photree.album.batch.batchcli.resolution import resolve_gallery_albums
from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sysdeps import (
    face_detection_deps,
    refresh_deps,
    require_system_deps,
)
from photree.foundation.gallery_metadata import GALLERY_YAML, load_gallery_metadata
from photree.foundation.layout import PHOTREE_DIR
from photree.gallery.cli.app import app
from photree.gallery.cli.face_ops import require_valid_threshold, run_face_clustering


@app.command("cluster-faces")
@logged("gallery cluster-faces", changes_gallery)
def cluster_faces_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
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
    threshold: Annotated[
        float | None,
        typer.Option(
            "--threshold",
            help=(
                "Cosine distance threshold for clustering "
                "(0.0-1.0). Overrides gallery.yaml."
            ),
        ),
    ] = None,
) -> None:
    """
    Run face detection and clustering on all albums in the gallery.

    Runs even with faces-enabled: false in gallery.yaml, which only keeps
    faces out of refresh and import.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    which = runtime.which
    # --redetect / --refresh-thumbs run a full album refresh first, which also
    # rebuilds the EXIF cache — so those flags widen the requirement set.
    require_system_deps(
        refresh_deps(runtime.image_engine)
        if (redetect or refresh_thumbs)
        else face_detection_deps(runtime.image_engine),
        which=which,
    )

    require_valid_threshold(threshold, "--threshold")
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)

    if redetect or refresh_thumbs:
        albums, display_base = resolve_gallery_albums(resolved)
        run_batch_refresh(
            albums,
            display_base,
            dry_run=dry_run,
            redetect_faces=redetect,
            refresh_face_thumbs=refresh_thumbs,
            # Asked for by name: detect even when the gallery disables faces.
            faces_enabled_for=lambda _: True,
            runtime=runtime,
        )

    gallery_meta = load_gallery_metadata(resolved / PHOTREE_DIR / GALLERY_YAML)
    run_face_clustering(
        resolved,
        # ``is None``, not ``or``: 0.0 is a valid (strictest) threshold.
        distance_threshold=(
            gallery_meta.face_cluster_threshold if threshold is None else threshold
        ),
        dry_run=dry_run,
        # Every album was detected again: re-cluster from scratch.
        force_full=redetect or refresh_thumbs,
    )
