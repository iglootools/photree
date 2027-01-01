"""The ``photree gps-tracks refresh`` command."""

import typer

from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.console import console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.common.output.formatting import format_dry_run
from photree.gps_track.batch.cli.app import app
from photree.gps_track.batch.cmd_handler import refresh_gps_tracks
from photree.gps_track.batch.output import format_gps_refresh_report
from photree.gps_track.recordings import RefreshStatus


@app.command("refresh")
@logged("gps-tracks refresh", changes_gallery)
def refresh_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Give an ID to the files added to the gallery's GPS tracks, and read them.

    A track not named after its recordings is renamed.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    refresh = refresh_gps_tracks(resolved, dry_run=dry_run)
    report = format_gps_refresh_report(refresh, cwd)
    console.print(format_dry_run(report, dry_run=dry_run, markup=True))
    if any(r.status is RefreshStatus.INVALID_METADATA for r in refresh.tracks):
        raise typer.Exit(code=1)
