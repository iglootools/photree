"""The ``photree gps-tracks import`` command."""

import typer

from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.common.output.formatting import format_dry_run
from photree.gps_track.importer import RecordingImportRefusal
from photree.gps_track.output import (
    format_planned_import,
    format_recording_import,
    format_recording_import_problem,
)
from photree.gps_tracks.cli.app import app
from photree.gps_tracks.cmd_handler import import_staged_recordings


@app.command("import")
@logged("gps-tracks import", changes_gallery)
def import_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Import the to-import-<source>/ directories of the gallery's GPS tracks.

    Nothing is imported when one of them cannot be.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    result = import_staged_recordings(resolved, dry_run=dry_run)
    if isinstance(result, RecordingImportRefusal):
        err_console.print(
            "\n".join(format_recording_import_problem(p, cwd) for p in result.problems),
            markup=False,
        )
        raise typer.Exit(code=1)
    for plan in result:
        typer.echo(
            format_planned_import(plan, cwd)
            if dry_run
            else format_recording_import(plan, cwd),
        )
    count = sum(len(plan.recordings) for plan in result)
    verb = "Would import" if dry_run else "Imported"
    summary = f"{verb} {count} recording(s) into {len(result)} GPS track(s)."
    typer.echo(format_dry_run(summary, dry_run=dry_run))
