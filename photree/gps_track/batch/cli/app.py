"""The ``photree gps-tracks`` command group, which its command modules register on."""

import typer

app = typer.Typer(
    name="gps-tracks",
    help="Batch operations on the GPS tracks of a gallery.",
    no_args_is_help=True,
)
