"""The ``photree albums list-media`` command."""

import typer

from photree.album.batch.batchcli.listmedia import run_batch_list_media
from photree.album.batch.batchcli.resolution import resolve_check_batch_albums
from photree.album.batch.cli.app import app
from photree.album.batch.cli.options import ALBUM_DIR_OPTION, DIR_OPTION
from photree.clihelpers.options import (
    OUTPUT_FILE_OPTION,
    OUTPUT_FORMAT_OPTION,
    OutputFormat,
)
from photree.clihelpers.runtime import runtime_of


@app.command("list-media")
def list_media_cmd(
    ctx: typer.Context,
    base_dir: DIR_OPTION = None,
    album_dirs: ALBUM_DIR_OPTION = None,
    output_format: OUTPUT_FORMAT_OPTION = OutputFormat.HUMAN,
    output_file: OUTPUT_FILE_OPTION = None,
) -> None:
    """List all media items across multiple albums."""
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    albums, display_base = resolve_check_batch_albums(base_dir, album_dirs, cwd=cwd)
    run_batch_list_media(
        albums,
        display_base,
        output_format=output_format,
        output_file=output_file,
        cwd=cwd,
    )
