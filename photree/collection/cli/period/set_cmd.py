"""The ``photree collection period set`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.collection.cli.options import COLLECTION_DIR_OPTION
from photree.collection.cli.period.app import app
from photree.collection.cli.period.edit_ops import PERIOD_ARGUMENT, run_period_edit
from photree.collection.eras.period_editing import plan_period_change


@app.command("set")
@logged("collection period set", changes_param("collection_dir"))
def set_cmd(
    ctx: typer.Context,
    period: PERIOD_ARGUMENT,
    new: Annotated[
        str,
        typer.Argument(help="DATES or DATES - Title, such as '2024-07--2025-01'."),
    ],
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Change the dates of one period of an era, its title, or both.

    Dates alone keep the title. The selections of the period follow its new title.
    The gallery holding the era is then refreshed.
    """
    run_period_edit(
        ctx,
        lambda: plan_period_change(collection_dir, period, new),
        dry_run=dry_run,
        gallery_refresh=gallery_refresh,
    )
