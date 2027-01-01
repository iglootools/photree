"""The ``photree gps-tracks check`` command."""

import typer

from photree.clihelpers.commands import changes_gallery, reports_command
from photree.clihelpers.console import console, err_console
from photree.clihelpers.options import GALLERY_DIR_OPTION
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.gps_track.batch.cli.app import app
from photree.gps_track.check import check_gps_tracks
from photree.gps_track.output import (
    format_gps_track_result,
    format_gps_track_suggestions,
    format_unfiled_file,
)
from photree.gps_track.store.discovery import discover_gps_tracks, find_unfiled_files


@app.command("check")
@reports_command(changes_gallery)
def check_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
) -> None:
    """Check all GPS tracks in the gallery."""
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    results = check_gps_tracks(discover_gps_tracks(resolved))
    unfiled = find_unfiled_files(resolved)
    if not results and not unfiled:
        typer.echo("No GPS tracks found.")
        return
    for line in (
        *(format_gps_track_result(r, cwd) for r in results),
        *(format_unfiled_file(f, cwd) for f in unfiled),
    ):
        console.print(line)
    failed = [r for r in results if not r.success]
    typer.echo(f"\n{len(results)} GPS track(s) checked, {len(failed)} with issues.")
    if failed or unfiled:
        issues = [issue for r in failed for issue in r.issues]
        err_console.print(
            "\n".join(["", *format_gps_track_suggestions(issues)]),
            markup=False,
        )
        raise typer.Exit(code=1)
