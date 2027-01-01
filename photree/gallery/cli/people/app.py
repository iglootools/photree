"""The ``photree gallery people`` command group, which its modules register on."""

import typer

from photree.gallery.cli.people import group

app = typer.Typer(
    name="people",
    help="The people of a gallery, and the groups of them.",
    no_args_is_help=True,
)

app.add_typer(group.app)
