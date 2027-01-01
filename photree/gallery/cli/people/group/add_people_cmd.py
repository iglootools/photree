"""The ``photree gallery people group add-people`` command."""

import typer

from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_REFRESH_OPTION,
)
from photree.gallery.cli.people.group.app import app
from photree.gallery.cli.people.group.edit_ops import (
    GROUP_ARGUMENT,
    PEOPLE_ARGUMENT,
    format_names,
    run_group_edit,
)
from photree.gallery.people.group_editing import GroupPlan, plan_group_addition


@app.command("add-people")
@logged("gallery people group add-people", changes_gallery)
def add_people_cmd(
    ctx: typer.Context,
    group: GROUP_ARGUMENT,
    people: PEOPLE_ARGUMENT,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Add people to a group.

    Those it has already stay as they are. The gallery is then refreshed, which
    shows the albums the group gained.
    """

    def describe(plan: GroupPlan) -> str:
        if not plan.changed:
            return f"{plan.group.name} has them already."
        verb = "Would add" if dry_run else "Added"
        return (
            f"{verb} {format_names(plan)} to {plan.group.name}, "
            f"which {'would have' if dry_run else 'has'} "
            f"{len(plan.group.people)} people."
        )

    run_group_edit(
        ctx,
        gallery_dir,
        lambda gallery: plan_group_addition(gallery, group, people),
        describe,
        dry_run=dry_run,
        gallery_refresh=gallery_refresh,
    )
