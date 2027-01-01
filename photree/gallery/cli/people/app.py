"""The ``photree gallery people`` command group, which its modules register on."""

import typer

app = typer.Typer(
    name="people",
    help="The people of a gallery.",
    no_args_is_help=True,
)
