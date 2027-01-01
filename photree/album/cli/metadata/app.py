"""The ``photree album metadata`` command group, which its modules register on."""

import typer

app = typer.Typer(
    name="metadata",
    help="What you say about an album: its kind and its activities.",
    no_args_is_help=True,
)
