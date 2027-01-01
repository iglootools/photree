"""The ``photree gallery people group remove-people`` command."""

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
from photree.gallery.people.group_editing import GroupPlan, plan_group_removal


@app.command("remove-people")
@logged("gallery people group remove-people", changes_gallery)
def remove_people_cmd(
    ctx: typer.Context,
    group: GROUP_ARGUMENT,
    people: PEOPLE_ARGUMENT,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Remove people from a group.

    They stay among the people of the gallery, and in their albums. A group keeps
    at least as many people as its albums need. The gallery is then refreshed.
    """

    def describe(plan: GroupPlan) -> str:
        if not plan.changed:
            return f"{plan.group.name} has none of them."
        verb = "Would remove" if dry_run else "Removed"
        return (
            f"{verb} {format_names(plan)} from {plan.group.name}, "
            f"which {'would have' if dry_run else 'has'} "
            f"{len(plan.group.people)} people."
        )

    run_group_edit(
        ctx,
        gallery_dir,
        lambda gallery: plan_group_removal(gallery, group, people),
        describe,
        dry_run=dry_run,
        gallery_refresh=gallery_refresh,
    )
