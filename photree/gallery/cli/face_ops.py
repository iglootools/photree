"""Gallery-wide face clustering for gallery commands, and its option check."""

from pathlib import Path
from typing import TYPE_CHECKING

import typer

from photree.clihelpers.console import console
from photree.clihelpers.progress import StageProgressBar
from photree.clihelpers.usage import invalid_value_error
from photree.common.output.formatting import CHECK, format_dry_run
from photree.foundation.gallery_metadata import GALLERY_YAML, load_gallery_metadata
from photree.foundation.layout import PHOTREE_DIR

if TYPE_CHECKING:
    # Annotation only: face_refresh loads numpy, which must stay out of CLI
    # startup; the function that runs it imports it.
    from photree.gallery.faces.face_refresh import GalleryFaceRefreshResult


def require_valid_threshold(threshold: float | None, option: str) -> None:
    """Usage error unless *threshold* is unset or a cosine distance in [0.0, 1.0]."""
    if threshold is not None and not 0.0 <= threshold <= 1.0:
        raise invalid_value_error(
            name=option,
            value=threshold,
            expected="a cosine distance between 0.0 and 1.0 (lower = stricter)",
            command="gallery metadata set",
        )


def run_face_clustering(
    gallery_dir: Path,
    *,
    distance_threshold: float | None = None,
    dry_run: bool = False,
    force_full: bool = False,
) -> None:
    """Run gallery-wide face clustering with progress bar and output."""
    from photree.gallery.faces.face_refresh import (  # noqa: PLC0415 - numpy, kept out of CLI startup
        STAGE_BUILD_INDEX,
        STAGE_CLUSTER,
        STAGE_SAVE,
        STAGE_SCAN_FACE_DATA,
        plan_face_clusters,
        planned_face_cluster_result,
        refresh_face_clusters,
    )

    typer.echo(format_dry_run("\nFace clustering:", dry_run=dry_run))
    with StageProgressBar(
        total=4,
        labels={
            STAGE_SCAN_FACE_DATA: "Scanning face data",
            STAGE_BUILD_INDEX: "Building similarity index",
            STAGE_CLUSTER: "Clustering faces",
            STAGE_SAVE: "Saving results",
        },
    ) as progress:
        result = (
            planned_face_cluster_result(
                plan_face_clusters(
                    gallery_dir,
                    distance_threshold=distance_threshold,
                    force_full=force_full,
                    on_stage_start=progress.on_start,
                    on_stage_end=progress.on_end,
                ),
                on_stage_start=progress.on_start,
                on_stage_end=progress.on_end,
            )
            if dry_run
            else refresh_face_clusters(
                gallery_dir,
                distance_threshold=distance_threshold,
                force_full=force_full,
                on_stage_start=progress.on_start,
                on_stage_end=progress.on_end,
            )
        )

    console.print(_face_clustering_line(result))


def cluster_faces_if_enabled(
    gallery_dir: Path,
    *,
    dry_run: bool = False,
    force_full: bool = False,
) -> None:
    """Run face clustering with the gallery's threshold, if it has faces enabled."""
    gallery_meta = load_gallery_metadata(gallery_dir / PHOTREE_DIR / GALLERY_YAML)
    if gallery_meta.faces_enabled:
        run_face_clustering(
            gallery_dir,
            distance_threshold=gallery_meta.face_cluster_threshold,
            dry_run=dry_run,
            force_full=force_full,
        )


def _face_clustering_line(result: GalleryFaceRefreshResult) -> str:
    from photree.gallery.faces.face_refresh import FaceRefreshMode  # noqa: PLC0415 - numpy, kept out of CLI startup

    counts = f"{result.total_faces} face(s), {result.total_clusters} cluster(s)"
    return (
        f"{CHECK} face clustering (no changes — {counts})"
        if result.mode is FaceRefreshMode.NONE
        else f"{CHECK} face clustering ({counts}, {result.mode})"
    )
