"""The ``photree gps-tracks init`` command."""

import typer

from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.console import console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import CHECK, format_dry_run, markup_escape
from photree.gps_track.batch.cli.app import app
from photree.gps_track.batch.cmd_handler import init_gps_tracks


@app.command("init")
@logged("gps-tracks init", changes_gallery)
def init_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """Give an ID to the gallery's GPS tracks that have none, and to their files."""
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    done = init_gps_tracks(resolved, dry_run=dry_run)
    for gps_track_dir in done:
        console.print(f"{CHECK} {markup_escape(relative_path(gps_track_dir, cwd))}")
    verb = "Would initialize" if dry_run else "Initialized"
    typer.echo(format_dry_run(f"{verb} {len(done)} GPS track(s).", dry_run=dry_run))
