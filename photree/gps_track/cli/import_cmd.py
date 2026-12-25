"""The ``photree gps-track import`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.output import format_naming_issue
from photree.clihelpers.commands import Changes, Params, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import usage_error
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.gps_track.cli.app import app
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.importer import (
    InvalidGpsTrackNameError,
    RecordingExistsError,
    RecordingImportPlan,
    carry_out_recording_import,
    plan_recording_import,
)
from photree.gps_track.naming import is_source_name


def _changes_import(params: Params, cwd: Path) -> Changes:
    """Return the track, or the nearest directory that exists for a new one."""
    track_dir = cwd / params["gps_track_dir"]
    return Changes(
        (next(d for d in (track_dir, *track_dir.parents) if d.is_dir()),),
    )


def _plan_or_exit(
    file: Path,
    gps_track_dir: Path,
    source: str,
    cwd: Path,
) -> RecordingImportPlan:
    try:
        return plan_recording_import(file, gps_track_dir, source)
    except InvalidGpsTrackNameError as exc:
        err_console.print(
            "\n".join(
                [
                    (
                        "GPS track name breaks the naming convention: "
                        f"{relative_path(exc.gps_track_dir, cwd)}"
                    ),
                    *(indent(format_naming_issue(i)) for i in exc.issues),
                    (
                        'Use "YYYY-MM-DD", "YYYY-MM-DD - Title" or '
                        '"YYYY-MM-DD - 01 - Title", with the day the outing started.'
                    ),
                ],
            ),
            markup=False,
        )
        raise typer.Exit(code=1) from exc
    except RecordingExistsError as exc:
        err_console.print(
            f"Recording already exists: {relative_path(exc.path, cwd)}\n"
            "Use another --source, such as "
            f'"{source}-2", for a second recording of the same outing.',
            markup=False,
        )
        raise typer.Exit(code=1) from exc


@app.command("import")
@logged("gps-track import", _changes_import)
def import_cmd(
    ctx: typer.Context,
    file: Annotated[
        Path,
        typer.Argument(
            help="Recording to copy, in any format.",
            dir_okay=False,
            callback=expand_user_path(exists=True, dir_okay=False),
        ),
    ],
    gps_track_dir: Annotated[
        Path,
        typer.Option(
            "--gps-track-dir",
            "-t",
            help="GPS track directory, created if missing.",
            file_okay=False,
            callback=expand_user_path(file_okay=False),
        ),
    ],
    source: Annotated[
        str,
        typer.Option(
            "--source",
            help="Device or app the recording is from, such as oregon-550.",
        ),
    ],
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Copy a recording into a GPS track, named after its source.

    The copy keeps the file's format and content, and the name it had is kept in
    .photree/gps-track.yaml. The file given is left where it is.
    """
    cwd = runtime_of(ctx).cwd()
    if not is_source_name(source):
        message = f'--source "{source}" is not a kebab-case name, such as oregon-550.'
        raise usage_error(message, markup=False)
    plan = _plan_or_exit(file, gps_track_dir, source, cwd)
    target = relative_path(plan.target, cwd)
    if dry_run:
        typer.echo(format_dry_run(f"Would create {target}", dry_run=dry_run))
        return
    carry_out_recording_import(plan)
    typer.echo(f"Created {target}")
    typer.echo(f"GPS track ID: {format_gps_track_external_id(plan.metadata.id)}")
    typer.echo(f"Recording ID: {format_gps_recording_external_id(plan.recording_id)}")
