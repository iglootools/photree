"""The Typer app of the ``photree album`` command group."""

import typer

from photree.album.cli import metadata

app = typer.Typer(
    name="album",
    help="Album management commands.",
    no_args_is_help=True,
)

app.add_typer(metadata.app)
