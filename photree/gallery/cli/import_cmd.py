"""The ``photree gallery import`` command."""

from dataclasses import replace
from pathlib import Path
from typing import Annotated

import typer

from photree.album.cli.runtime import album_runtime_of
from photree.clihelpers.commands import Changes, Params, changes_gallery, logged
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_REFRESH_OPTION,
    LINK_MODE_OPTION,
    NORMALIZE_NAMES_IMPORT_OPTION,
    REIMPORT_FORCE_OPTION,
    REIMPORT_OPTION,
)
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.sysdeps import import_deps, require_system_deps
from photree.foundation.gallery_metadata import (
    resolve_faces_enabled,
    resolve_link_mode,
)
from photree.gallery.cli.app import app
from photree.gallery.cli.assignment_ops import (
    ACTIVITY_OPTION,
    EVENT_ACTIVITY_OPTION,
    EVENT_OPTION,
    SELECTION_OPTION,
    refresh_after_import,
    resolve_assignment_or_exit,
)
from photree.gallery.cli.gps_ops import print_planned_recordings
from photree.gallery.cli.import_ops import (
    plan_imports_or_exit,
    post_import_check,
    print_single_import_result,
    print_skipped,
    run_single_import,
)
from photree.gallery.cli.index_ops import build_index_or_exit
from photree.gallery.importing.plan import ImportAction


def _changes(params: Params, cwd: Path) -> Changes:
    return replace(changes_gallery(params, cwd), reads=(cwd / params["album_dir"],))


@app.command("import")
@logged("gallery import", _changes)
def import_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory to import into the gallery.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ],
    gallery_dir: GALLERY_DIR_OPTION = None,
    link_mode: LINK_MODE_OPTION = None,
    *,
    event: EVENT_OPTION = None,
    event_activity: EVENT_ACTIVITY_OPTION = None,
    selection: SELECTION_OPTION = None,
    activity: ACTIVITY_OPTION = None,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
    reimport: REIMPORT_OPTION = False,
    force: REIMPORT_FORCE_OPTION = False,
    normalize_names: NORMALIZE_NAMES_IMPORT_OPTION = False,
) -> None:
    """
    Import an existing album directory into the gallery, then refresh the gallery.

    An album already imported is skipped when its content is the same as in the
    gallery, and refused when it is not, unless --reimport is given.

    The refresh covers what the gallery derives from its albums: face
    clusters, collections and browsable/. It also files the recordings in the album's
    to-import-gps-tracks/ among the GPS tracks.
    """
    runtime = album_runtime_of(ctx)
    cwd = runtime.cwd()
    which = runtime.which
    require_system_deps(import_deps(runtime.image_engine), which=which)
    resolved_gallery = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    resolved_lm = resolve_link_mode(link_mode, resolved_gallery)
    assignment = resolve_assignment_or_exit(
        event,
        selection,
        activity,
        resolved_gallery,
        event_activities=event_activity,
    )
    index = build_index_or_exit(resolved_gallery, cwd)

    import_plan = plan_imports_or_exit(
        [album_dir],
        index,
        resolved_gallery,
        cwd,
        reimport=reimport,
        force=force,
        normalize_names=normalize_names,
        assignment=assignment,
    )
    plan = import_plan.plans[0]

    if plan.action is ImportAction.SKIP:
        print_skipped([plan], resolved_gallery, cwd)
        raise typer.Exit(code=0)

    result = run_single_import(
        plan,
        resolved_gallery,
        resolved_lm,
        dry_run=dry_run,
        analyzer_factory=(
            runtime.face_analyzer_factory
            if resolve_faces_enabled(resolved_gallery)
            else None
        ),
        max_workers=runtime.cpu_count(),
        which=which,
        refresh=runtime.refresh,
        cwd=cwd,
    )
    print_single_import_result(result, cwd, dry_run=dry_run)
    print_planned_recordings([plan], resolved_gallery, cwd, dry_run=dry_run)
    passed = result.complete and (
        dry_run
        or post_import_check(
            result.target_dir,
            cwd,
            link_mode=resolved_lm,
            which=which,
        )
    )
    # The album is in the gallery even when it failed, so refresh the gallery
    # before exiting.
    refreshed = refresh_after_import(
        GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run),
        resolved_gallery,
        [result.target_dir],
    )
    if not passed or not refreshed:
        raise typer.Exit(code=1)
