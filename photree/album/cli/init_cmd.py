"""The ``photree album init`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.cli.app import app
from photree.album.id import format_album_external_id
from photree.album.store.album_id import (
    AlbumIdAction,
    AlbumIdResult,
    assign_album_id,
    plan_album_id_assignment,
)
from photree.album.store.metadata import album_metadata_path
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent


@app.command("init")
@logged("album init", changes_param("album_dir"))
def init_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """Initialize album metadata (.photree/album.yaml) with a new album ID."""
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    album_yaml = album_metadata_path(album_dir)
    # A corrupt album.yaml raises InvalidMetadataError (reported by the CLI
    # entry point) rather than reading as "not initialized".
    result = (
        plan_album_id_assignment(album_dir).result()
        if dry_run
        else assign_album_id(album_dir)
    )
    match result:
        case AlbumIdResult(action=AlbumIdAction.KEEP, album_id=str() as existing_id):
            err_console.print(
                f"Album already initialized: {format_album_external_id(existing_id)}",
            )
            err_console.print(indent(str(relative_path(album_yaml, cwd))), markup=False)
            raise typer.Exit(code=1)
        case AlbumIdResult(album_id=str() as album_id):
            typer.echo(
                f"Created {relative_path(album_yaml, cwd)}\n"
                f"Album ID: {format_album_external_id(album_id)}",
            )
        case _:
            typer.echo(
                format_dry_run(
                    f"Would create {relative_path(album_yaml, cwd)}",
                    dry_run=dry_run,
                ),
            )
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [album_dir],
    )
