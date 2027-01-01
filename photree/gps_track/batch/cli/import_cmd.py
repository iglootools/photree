"""The ``photree gps-tracks import`` command."""

from dataclasses import replace
from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import Changes, Params, changes_gallery, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.paths import expand_user_paths
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.common.output.formatting import format_dry_run
from photree.gps_track.batch.cli.app import app
from photree.gps_track.batch.importer import carry_out_gps_import, planned_gps_import
from photree.gps_track.batch.output import format_gps_import
from photree.gps_track.output import format_recording_error


def _changes(params: Params, cwd: Path) -> Changes:
    return replace(
        changes_gallery(params, cwd),
        reads=tuple(cwd / file for file in params["files"]),
    )


@app.command("import")
@logged("gps-tracks import", _changes)
def import_cmd(
    ctx: typer.Context,
    files: Annotated[
        list[Path],
        typer.Argument(
            help="Recordings: FIT, GPX, TCX, KML or KMZ, or a ZIP file of them.",
            dir_okay=False,
            callback=expand_user_paths(exists=True, dir_okay=False),
        ),
    ],
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Copy recordings into the gallery's GPS tracks, each named after what it says.

    A recording the gallery has already is left out, and one that starts at the
    same second as another joins its track.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    with planned_gps_import(files, resolved) as plan:
        if not dry_run:
            carry_out_gps_import(plan)
    for done in plan.imports:
        typer.echo(format_dry_run(format_gps_import(done, cwd), dry_run=dry_run))
    if plan.refused:
        err_console.print(
            "\n".join(format_recording_error(error, cwd) for error in plan.refused),
            markup=False,
        )
        raise typer.Exit(code=1)
