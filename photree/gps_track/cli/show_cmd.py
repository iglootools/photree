"""The ``photree gps-track show`` command."""

from pathlib import Path

import typer

from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.gps_track.cli.app import app
from photree.gps_track.cli.options import GPS_TRACK_DIR_OPTION
from photree.gps_track.output import format_gps_track_contents
from photree.gps_track.store.metadata import (
    gps_track_metadata_path,
    load_gps_track_metadata,
)


@app.command("show")
def show_cmd(
    ctx: typer.Context,
    gps_track_dir: GPS_TRACK_DIR_OPTION = Path(),
) -> None:
    """Display a GPS track's ID, and what each of its recordings says."""
    cwd = runtime_of(ctx).cwd()
    metadata = load_gps_track_metadata(gps_track_dir)
    if metadata is None:
        err_console.print(
            "No GPS track metadata found: "
            f"{relative_path(gps_track_metadata_path(gps_track_dir), cwd)}\n"
            "Run 'photree gps-track init --gps-track-dir "
            f'"{relative_path(gps_track_dir, cwd)}"\' to initialize.',
            markup=False,
        )
        raise typer.Exit(code=1)
    typer.echo(f"GPS track: {relative_path(gps_track_dir, cwd)}")
    typer.echo(indent("\n".join(format_gps_track_contents(metadata))))
