"""The ``photree collection period add`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.collection.cli.options import COLLECTION_DIR_OPTION
from photree.collection.cli.period.app import app
from photree.collection.cli.period.edit_ops import run_period_edit
from photree.collection.eras.period_editing import plan_period_addition


@app.command("add")
@logged("collection period add", changes_param("collection_dir"))
def add_cmd(
    ctx: typer.Context,
    period: Annotated[
        str,
        typer.Argument(
            help="DATES or DATES - Title, such as '2024-07-- - Second flat'.",
        ),
    ],
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Add a period to an era, and keep the others.

    The gallery holding the era is then refreshed, which lists what starts during
    the period.
    """
    run_period_edit(
        ctx,
        lambda: plan_period_addition(collection_dir, period),
        dry_run=dry_run,
        gallery_refresh=gallery_refresh,
    )
