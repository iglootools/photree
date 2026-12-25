"""The ``photree gps-track import`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import Changes, Params, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import usage_error
from photree.common.output.formatting import format_dry_run
from photree.gps_track.cli.app import app
from photree.gps_track.cli.options import SOURCE_OPTION
from photree.gps_track.importer import (
    RecordingImportRefusal,
    carry_out_recording_import,
    plan_file_import,
    plan_staged_import,
)
from photree.gps_track.output import (
    format_planned_import,
    format_recording_import,
    format_recording_import_problem,
)


def _changes_import(params: Params, cwd: Path) -> Changes:
    """Return the track, or the nearest directory that exists for a new one."""
    track_dir = cwd / params["gps_track_dir"]
    return Changes(
        (next(d for d in (track_dir, *track_dir.parents) if d.is_dir()),),
    )


@app.command("import")
@logged("gps-track import", _changes_import)
def import_cmd(
    ctx: typer.Context,
    file: Annotated[
        Path | None,
        typer.Argument(
            help="Recording to copy, in any format. Needs --source.",
            dir_okay=False,
            callback=expand_user_path(exists=True, dir_okay=False),
        ),
    ] = None,
    gps_track_dir: Annotated[
        Path,
        typer.Option(
            "--gps-track-dir",
            "-t",
            help="GPS track directory. With a file, it is created if missing.",
            file_okay=False,
            callback=expand_user_path(file_okay=False),
        ),
    ] = Path(),
    source: Annotated[str | None, SOURCE_OPTION] = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Import recordings into a GPS track, under their own names.

    Without a file, it imports what the track's to-import-<source>/ directories
    hold, such as to-import-oregon-550/, and removes them. A file given with
    --source is copied instead, and left where it is.
    """
    cwd = runtime_of(ctx).cwd()
    match file, source:
        case Path(), str():
            plan = plan_file_import(file, gps_track_dir, source)
        case None, None:
            plan = plan_staged_import(gps_track_dir)
        case _:
            message = (
                "Give a file and its --source together, or neither to import the "
                "track's to-import-<source>/ directories."
            )
            raise usage_error(message, markup=False)
    if isinstance(plan, RecordingImportRefusal):
        err_console.print(
            "\n".join(format_recording_import_problem(p, cwd) for p in plan.problems),
            markup=False,
        )
        raise typer.Exit(code=1)
    if dry_run:
        text = f"Would import into {format_planned_import(plan, cwd)}"
        typer.echo(format_dry_run(text, dry_run=dry_run))
    else:
        carry_out_recording_import(plan)
        typer.echo(f"Imported into {format_recording_import(plan, cwd)}")
