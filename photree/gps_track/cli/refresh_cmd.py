"""The ``photree gps-track refresh`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import console
from photree.clihelpers.options import DRY_RUN_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.common.output.formatting import format_dry_run
from photree.gps_track.cli.app import app
from photree.gps_track.cli.options import GPS_TRACK_DIR_OPTION, SOURCE_OPTION
from photree.gps_track.output import format_gps_track_refresh
from photree.gps_track.recordings import RefreshStatus, refresh_gps_track


@app.command("refresh")
@logged("gps-track refresh", changes_param("gps_track_dir"))
def refresh_cmd(
    ctx: typer.Context,
    gps_track_dir: GPS_TRACK_DIR_OPTION = Path(),
    source: Annotated[str | None, SOURCE_OPTION] = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Give an ID to the files added to a GPS track.

    --source is recorded for them, and for the files that have no source yet.
    """
    result = refresh_gps_track(gps_track_dir, source=source, dry_run=dry_run)
    line = format_gps_track_refresh(result, runtime_of(ctx).cwd())
    console.print(format_dry_run(line, dry_run=dry_run, markup=True))
    if result.status not in {RefreshStatus.UPDATED, RefreshStatus.UNCHANGED}:
        raise typer.Exit(code=1)
