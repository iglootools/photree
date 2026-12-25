"""The ``photree gps-track init`` command."""

from pathlib import Path

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.gps_track.cli.app import app
from photree.gps_track.cli.options import GPS_TRACK_DIR_OPTION
from photree.gps_track.id import format_gps_track_external_id
from photree.gps_track.recordings import (
    GpsTrackAlreadyInitializedError,
    init_gps_track,
    plan_gps_track_init,
)
from photree.gps_track.store.metadata import gps_track_metadata_path


@app.command("init")
@logged("gps-track init", changes_param("gps_track_dir"))
def init_cmd(
    ctx: typer.Context,
    gps_track_dir: GPS_TRACK_DIR_OPTION = Path(),
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """Give a GPS track and each of its files an ID (.photree/gps-track.yaml)."""
    cwd = runtime_of(ctx).cwd()
    path = relative_path(gps_track_metadata_path(gps_track_dir), cwd)
    try:
        metadata = (plan_gps_track_init if dry_run else init_gps_track)(gps_track_dir)
    except GpsTrackAlreadyInitializedError as exc:
        err_console.print(
            "GPS track already initialized: "
            f"{format_gps_track_external_id(exc.existing_id)}\n"
            f"{indent(str(path))}\n"
            "Run 'photree gps-track refresh --gps-track-dir "
            f'"{relative_path(gps_track_dir, cwd)}"\' to give new files an ID.',
            markup=False,
        )
        raise typer.Exit(code=1) from exc
    if dry_run:
        typer.echo(format_dry_run(f"Would create {path}", dry_run=dry_run))
    else:
        typer.echo(f"Created {path}")
        typer.echo(f"GPS track ID: {format_gps_track_external_id(metadata.id)}")
    typer.echo(indent(f"recordings: {len(metadata.recordings)}"))
