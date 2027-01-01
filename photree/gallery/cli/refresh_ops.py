"""
The gallery refresh cycle: the albums, then what the gallery derives from them.

``gallery refresh`` runs it on every album, and the commands that change albums
on those they changed (``photree/cli/gallery_refresh.py``).
"""

from collections.abc import Sequence
from pathlib import Path

import typer

from photree.albums.batchcli.refresh import run_batch_refresh
from photree.clihelpers.console import console, err_console
from photree.clihelpers.progress import StageProgressBar, run_with_spinner
from photree.clihelpers.runtime import Runtime
from photree.collection.refresh import (
    STAGE_IMPLICIT_REFRESH,
    STAGE_SCAN_ALBUMS,
    STAGE_SMART_REFRESH,
    STAGE_TITLE_SYNC,
    CollectionRefreshPlan,
    plan_collection_refresh,
    planned_refresh_result,
    refresh_collections,
)
from photree.collection.refresh.result import CollectionRefreshResult
from photree.common.output.formatting import CHECK, format_dry_run, indent
from photree.gallery.browsable_refresh import (
    BrowsablePlan,
    BrowsableRefreshResult,
    plan_browsable,
    refresh_browsable,
)
from photree.gallery.cli.face_ops import cluster_faces_if_enabled
from photree.gallery.cli.gps_ops import take_in_staged_recordings
from photree.gallery.cli.refresh_output import (
    format_browsable_error,
    format_collection_changes,
    format_collection_refresh_error,
    format_dangling_members,
)
from photree.gps_track.recordings import RefreshStatus
from photree.gps_tracks.cmd_handler import refresh_gps_tracks
from photree.gps_tracks.output import format_gps_refresh_report


def run_gallery_refresh(
    gallery_dir: Path,
    albums: Sequence[Path] | None,
    *,
    display_base: Path | None = None,
    dry_run: bool = False,
    force_browsable: bool = False,
    force_jpeg: bool = False,
    force_exif_cache: bool = False,
    redetect_faces: bool = False,
    refresh_face_thumbs: bool = False,
    runtime: Runtime,
) -> None:
    """
    Refresh *albums*, the face clusters, GPS tracks, collections and ``browsable/``.

    In that order, each being built from the ones before, and the recordings staged
    in the albums filed among the GPS tracks first; exits 1 at the first that
    fails, except that a recording that cannot be filed, or a track that cannot be
    read, stops nothing, and exits 1 at the end. ``None`` for *albums* means that
    they are fresh already.
    """
    if albums is not None:
        run_batch_refresh(
            list(albums),
            display_base,
            dry_run=dry_run,
            force_browsable=force_browsable,
            force_jpeg=force_jpeg,
            force_exif_cache=force_exif_cache,
            redetect_faces=redetect_faces,
            refresh_face_thumbs=refresh_face_thumbs,
            runtime=runtime,
        )
    cwd = runtime.cwd()
    # Face clustering runs before the collection refresh so cluster data is
    # available to it.
    cluster_faces_if_enabled(
        gallery_dir,
        dry_run=dry_run,
        force_full=redetect_faces or refresh_face_thumbs,
    )
    taken_in = take_in_staged_recordings(gallery_dir, cwd, dry_run=dry_run)
    tracks_read = _refresh_gps_tracks(gallery_dir, cwd, dry_run=dry_run)
    _refresh_collections(gallery_dir, cwd, dry_run=dry_run)
    _refresh_browsable(gallery_dir, cwd, dry_run=dry_run)
    if not taken_in or not tracks_read:
        raise typer.Exit(code=1)


def _refresh_gps_tracks(gallery_dir: Path, cwd: Path, *, dry_run: bool) -> bool:
    """Read the new recordings and name the tracks; return whether all could be."""
    refresh = refresh_gps_tracks(gallery_dir, dry_run=dry_run)
    if refresh.tracks:
        typer.echo(format_dry_run("\nGPS tracks:", dry_run=dry_run))
        console.print(format_gps_refresh_report(refresh, cwd))
    return all(r.status is not RefreshStatus.INVALID_METADATA for r in refresh.tracks)


def _refresh_collections(gallery_dir: Path, cwd: Path, *, dry_run: bool) -> None:
    """Implicit detection + smart materialization; exit 1 on any error."""
    typer.echo(format_dry_run("\nCollections:", dry_run=dry_run))
    with StageProgressBar(
        total=4,
        labels={
            STAGE_SCAN_ALBUMS: "Scanning albums",
            STAGE_TITLE_SYNC: "Syncing album titles",
            STAGE_IMPLICIT_REFRESH: "Refreshing implicit collections",
            STAGE_SMART_REFRESH: "Refreshing smart collections",
        },
    ) as progress:
        result = (
            _planned_collection_refresh(gallery_dir, progress)
            if dry_run
            else refresh_collections(
                gallery_dir,
                on_stage_start=progress.on_start,
                on_stage_end=progress.on_end,
            )
        )

    # Report what was applied even on failure: a later stage's error does
    # not undo an earlier stage's changes.
    typer.echo(indent("\n".join(format_collection_changes(result))))
    if not result.success:
        err_console.print(
            "\n".join(
                indent(format_collection_refresh_error(error, cwd, gallery_dir))
                for error in result.errors
            ),
            markup=False,
        )
        raise typer.Exit(code=1)


def _planned_collection_refresh(
    gallery_dir: Path,
    progress: StageProgressBar,
) -> CollectionRefreshResult:
    match plan_collection_refresh(
        gallery_dir,
        on_stage_start=progress.on_start,
        on_stage_end=progress.on_end,
    ):
        case CollectionRefreshPlan() as plan:
            return planned_refresh_result(
                plan,
                on_stage_start=progress.on_start,
                on_stage_end=progress.on_end,
            )
        case refused:
            return refused


def _planned_browsable(gallery_dir: Path) -> BrowsableRefreshResult:
    match plan_browsable(gallery_dir):
        case BrowsablePlan() as plan:
            return plan.result()
        case refused:
            return refused


def _refresh_browsable(gallery_dir: Path, cwd: Path, *, dry_run: bool) -> None:
    """Re-render the browsable/ tree; exit 1 on any error."""
    typer.echo(format_dry_run("\nBrowsable:", dry_run=dry_run))
    result = run_with_spinner(
        "Rendering browsable structure...",
        lambda: (
            _planned_browsable(gallery_dir)
            if dry_run
            else refresh_browsable(gallery_dir)
        ),
    )
    if result.dangling_members:
        err_console.print(
            indent(
                format_dangling_members(result.dangling_members, cwd, gallery_dir),
            ),
            markup=False,
        )
    if not result.success:
        err_console.print(
            "\n".join(
                indent(format_browsable_error(e, cwd, gallery_dir))
                for e in result.errors
            ),
            markup=False,
        )
        raise typer.Exit(code=1)

    console.print(
        f"{CHECK} browsable "
        f"({result.albums_rendered} album(s), "
        f"{result.collections_rendered} collection(s), "
        f"{result.symlinks_created} symlink(s))",
    )
