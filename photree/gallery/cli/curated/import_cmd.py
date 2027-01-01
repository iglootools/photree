"""The ``photree gallery curated import`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.batch.output import format_duplicate_ids_report
from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.gallery.cli.curated.app import app
from photree.gallery.cli.curated.output import (
    format_curated_import,
    format_curated_refusal,
)
from photree.gallery.cli.index_ops import build_index_or_exit
from photree.gallery.cmd_handler.curated import import_curated
from photree.gallery.curated import CuratedImportRefusal


@app.command("import")
@logged("gallery curated import", changes_gallery)
def import_cmd(
    ctx: typer.Context,
    copy_dir: Annotated[
        Path,
        typer.Argument(
            help="Directory that 'photree gallery curated export' wrote.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ],
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    overwrite: Annotated[
        bool,
        typer.Option(
            "--overwrite",
            help="Replace the curated files the gallery has in another version.",
        ),
    ] = False,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Copy curated files into the gallery, from a directory written by export.

    Each album is found by the ID in its .photree/album.yaml, whatever its name.
    An unknown ID, or a file the gallery has in another version, stops the run
    before anything is written; --overwrite replaces those files. A curated file
    that only the gallery has is kept.
    """
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    index = build_index_or_exit(resolved, cwd)
    if index.duplicates:
        err_console.print(
            format_duplicate_ids_report(index.duplicates, cwd),
            markup=False,
        )
        raise typer.Exit(code=1)

    result = run_with_spinner(
        "Importing curated files...",
        lambda: import_curated(
            copy_dir,
            index.id_to_path,
            overwrite=overwrite,
            dry_run=dry_run,
        ),
    )
    if isinstance(result, CuratedImportRefusal):
        err_console.print(format_curated_refusal(result, cwd), markup=False)
        raise typer.Exit(code=1)
    typer.echo(format_curated_import(result, cwd, dry_run=dry_run))
