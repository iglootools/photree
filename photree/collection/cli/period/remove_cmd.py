"""The ``photree collection period remove`` command."""

from pathlib import Path

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.collection.cli.options import COLLECTION_DIR_OPTION
from photree.collection.cli.period.app import app
from photree.collection.cli.period.edit_ops import PERIOD_ARGUMENT, run_period_edit
from photree.collection.eras.period_editing import plan_period_removal


@app.command("remove")
@logged("collection period remove", changes_param("collection_dir"))
def remove_cmd(
    ctx: typer.Context,
    period: PERIOD_ARGUMENT,
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Remove one period of an era, and keep the others.

    Refused for the last period, and for one that a selection is of. The gallery
    holding the era is then refreshed.
    """
    run_period_edit(
        ctx,
        lambda: plan_period_removal(collection_dir, period),
        dry_run=dry_run,
        gallery_refresh=gallery_refresh,
    )
