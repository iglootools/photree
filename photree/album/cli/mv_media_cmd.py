"""The ``photree album mv-media`` command."""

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
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run


@app.command("mv-media")
@logged("album mv-media", changes_param("source_album", "dest_album"))
def mv_media_cmd(
    ctx: typer.Context,
    source_album: Annotated[
        Path,
        typer.Option(
            "--source-album",
            "-s",
            help="Source album directory.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ],
    dest_album: Annotated[
        Path,
        typer.Option(
            "--dest-album",
            "-d",
            help="Destination album directory.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ],
    files: Annotated[
        list[str],
        typer.Argument(
            help="Relative file paths to move (e.g. main-jpg/IMG_E3219.jpg).",
        ),
    ],
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Move media files and all their variants from one album to another.

    For each specified file, resolves all associated variants by image number
    (iOS) or filename stem (std) across the media source's directory structure
    and moves them all. Any variant file can be used to identify the media.

    An album in a gallery is then refreshed, and its gallery with it.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    galleries = GalleryRefresh.prepare(
        runtime,
        [source_album, dest_album],
        enabled=gallery_refresh,
        dry_run=dry_run,
        leaves=AlbumState.STALE,
    )
    with exit_on_media_source_conflict(cwd):
        try:
            result = (
                media.plan_media_move(source_album, dest_album, files).result()
                if dry_run
                else media.move_media(source_album, dest_album, files)
            )
        except media.MediaOpError as exc:
            err_console.print(format_media_op_error(exc, cwd), markup=False)
            raise typer.Exit(code=1) from None

    typer.echo(
        format_dry_run(
            format_media_op_summary("move", result.files_by_dir, dry_run=dry_run),
            dry_run=dry_run,
        ),
    )
    typer.echo(
        format_media_op_check_suggestions(
            [
                str(relative_path(source_album, cwd)),
                str(relative_path(dest_album, cwd)),
            ],
        ),
    )
    galleries.finish([source_album, dest_album])
