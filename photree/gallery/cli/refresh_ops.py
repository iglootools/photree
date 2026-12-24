"""The refresh of a gallery's own derived data, once its albums are refreshed."""

from pathlib import Path

import typer

from photree.clihelpers.console import console, err_console
from photree.clihelpers.progress import StageProgressBar, run_with_spinner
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
from photree.gallery.cli.refresh_output import (
    format_browsable_error,
    format_collection_changes,
    format_collection_refresh_error,
    format_dangling_members,
)


def refresh_gallery_data(
    gallery_dir: Path,
    cwd: Path,
    *,
    dry_run: bool = False,
    force_full_clustering: bool = False,
) -> None:
    """
    Refresh the face clusters, the collections and ``browsable/``, in order.

    Exits 1 at the first of them that fails.
    """
    # Face clustering runs before the collection refresh so cluster data is
    # available to it.
    cluster_faces_if_enabled(
        gallery_dir,
        dry_run=dry_run,
        force_full=force_full_clustering,
    )
    _refresh_collections(gallery_dir, cwd, dry_run=dry_run)
    _refresh_browsable(gallery_dir, cwd, dry_run=dry_run)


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
