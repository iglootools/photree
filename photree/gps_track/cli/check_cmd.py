"""The ``photree gps-track check`` command."""

from pathlib import Path

import typer

from photree.clihelpers.commands import changes_param, reports_command
from photree.clihelpers.console import console, err_console
from photree.clihelpers.runtime import runtime_of
from photree.gps_track.check import check_gps_track
from photree.gps_track.cli.app import app
from photree.gps_track.cli.options import GPS_TRACK_DIR_OPTION
from photree.gps_track.output import (
    format_gps_track_result,
    format_gps_track_suggestions,
)


@app.command("check")
@reports_command(changes_param("gps_track_dir"))
def check_cmd(
    ctx: typer.Context,
    gps_track_dir: GPS_TRACK_DIR_OPTION = Path(),
) -> None:
    """Check a GPS track: its name, its metadata and its files."""
    result = check_gps_track(gps_track_dir)
    console.print(format_gps_track_result(result, runtime_of(ctx).cwd()))
    if not result.success:
        err_console.print(
            "\n".join(["", *format_gps_track_suggestions(result.issues)]),
            markup=False,
        )
        raise typer.Exit(code=1)
