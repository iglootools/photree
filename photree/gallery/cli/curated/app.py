"""The ``photree gallery curated`` command group, which its modules register on."""

import typer

app = typer.Typer(
    name="curated",
    help="The files you wrote about albums (.photree/curated/): copy them out and in.",
    no_args_is_help=True,
)
