"""The ``photree gallery people group`` command group."""

import typer

app = typer.Typer(
    name="group",
    help="The groups of people of a gallery, such as a school or a team.",
    no_args_is_help=True,
)
