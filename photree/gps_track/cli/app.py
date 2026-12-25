"""The ``photree gps-track`` command group, which its command modules register on."""

import typer

app = typer.Typer(
    name="gps-track",
    help="GPS track management commands.",
    no_args_is_help=True,
)
