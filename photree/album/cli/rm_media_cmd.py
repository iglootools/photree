"""The ``photree album rm-media`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album import media
from photree.album.cli.app import app
from photree.album.cli.media_op_output import (
    format_media_op_check_suggestions,
    format_media_op_error,
    format_media_op_summary,
)
from photree.album.cli.media_source_conflict import exit_on_media_source_conflict
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import AlbumState, GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import no_files_error
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run


@app.command("rm-media")
@logged("album rm-media", changes_param("album_dir"))
def rm_media_cmd(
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
    files: Annotated[
        list[str],
        typer.Argument(
            help="Relative file paths to remove (e.g. main-jpg/IMG_E3219.jpg).",
        ),
    ] = [],  # noqa: B006
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Remove media files and all their variants from an album.

    For each specified file, resolves all associated variants by image number
    (iOS) or filename stem (std) across the media source's directory structure
    and removes them all. Any variant file can be used to identify the media.

    An album in a gallery is then refreshed, and its gallery with it.
    """
    if not files:
        raise no_files_error()

    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    galleries = GalleryRefresh.prepare(
        runtime,
        [album_dir],
        enabled=gallery_refresh,
        dry_run=dry_run,
        leaves=AlbumState.STALE,
    )
    with exit_on_media_source_conflict(cwd):
        try:
            result = (
                media.plan_media_removal(album_dir, files).result()
                if dry_run
                else media.rm_media(album_dir, files)
            )
        except media.MediaOpError as exc:
            err_console.print(format_media_op_error(exc, cwd), markup=False)
            raise typer.Exit(code=1) from None

    typer.echo(
        format_dry_run(
            format_media_op_summary("remove", result.files_by_dir, dry_run=dry_run),
            dry_run=dry_run,
        ),
    )
    typer.echo(format_media_op_check_suggestions([str(relative_path(album_dir, cwd))]))
    galleries.finish([album_dir])
