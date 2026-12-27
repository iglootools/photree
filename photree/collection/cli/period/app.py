"""The ``photree collection period`` command group, which its commands register on."""

import typer

app = typer.Typer(
    name="period",
    help="Add, change or remove one period of an era.",
    no_args_is_help=True,
)
