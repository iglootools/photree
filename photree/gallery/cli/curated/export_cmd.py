"""The ``photree gallery curated export`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import logged, reads_gallery
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run
from photree.gallery.cli.curated.app import app
from photree.gallery.cmd_handler.curated import export_curated


@app.command("export")
@logged("gallery curated export", reads_gallery)
def export_cmd(
    ctx: typer.Context,
    copy_dir: Annotated[
        Path,
        typer.Argument(
            help="Directory to write, which must not exist or be empty.",
            file_okay=False,
            callback=expand_user_path(file_okay=False),
        ),
    ],
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Copy every album's curated files to a new directory, to edit or back them up.

    The directory is laid out as the gallery is, with the .photree/curated/ and
    the .photree/album.yaml of each album that has curated files, and no photos.
    'photree gallery curated import' copies the files back.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    _require_free_dir(copy_dir, resolved, cwd)

    albums = run_with_spinner(
        "Exporting curated files...",
        lambda: export_curated(resolved, copy_dir, dry_run=dry_run),
    )
    if not albums:
        typer.echo("No album has curated files. Nothing to export.")
    else:
        files = sum(len(album.files) for album in albums)
        verb = "Would export" if dry_run else "Exported"
        typer.echo(
            format_dry_run(
                f"{verb} {files} curated file(s) of {len(albums)} album(s) to "
                f"{relative_path(copy_dir, cwd)}.",
                dry_run=dry_run,
            ),
        )


def _require_free_dir(copy_dir: Path, gallery_dir: Path, cwd: Path) -> None:
    """Exit 1 when *copy_dir* holds something, or is in the gallery."""
    if copy_dir.is_dir() and any(copy_dir.iterdir()):
        problem = "is not empty"
    elif copy_dir.is_relative_to(gallery_dir.resolve()):
        problem = "is in the gallery"
    else:
        return
    err_console.print(
        f"{relative_path(copy_dir, cwd)} {problem}.\nGive a new directory.",
        markup=False,
    )
    raise typer.Exit(code=1)
