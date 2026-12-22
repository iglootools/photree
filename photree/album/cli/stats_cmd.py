"""The ``photree album stats`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album import stats as album_stats
from photree.album.cli import stats_output
from photree.album.cli.app import app
from photree.album.cli.media_source_conflict import exit_on_media_source_conflict
from photree.clihelpers.console import console, err_console
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path


@app.command("stats")
def stats_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory to analyze.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
) -> None:
    """Show disk usage and content statistics for a single album."""
    cwd = runtime_of(ctx).cwd()
    with exit_on_media_source_conflict(cwd):
        try:
            result = album_stats.compute_album_stats(album_dir)
        except album_stats.UnparseableAlbumNameError as exc:
            err_console.print(
                f'Album name "{exc.album_dir.name}" cannot be parsed.',
                markup=False,
            )
            err_console.print(
                "Run 'photree album check --album-dir "
                f'"{relative_path(exc.album_dir, cwd)}"\' to identify naming issues.',
                markup=False,
            )
            raise typer.Exit(code=1) from None

    console.print(stats_output.format_album_stats(result))
