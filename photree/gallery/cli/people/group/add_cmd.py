"""The ``photree gallery people group add`` command."""

from typing import Annotated

import typer

from photree.album.people.groups import DEFAULT_AT_LEAST
from photree.album.people.register import is_usable_name
from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_REFRESH_OPTION,
)
from photree.clihelpers.usage import usage_error
from photree.gallery.cli.people.group.app import app
from photree.gallery.cli.people.group.edit_ops import (
    PEOPLE_ARGUMENT,
    format_names,
    run_group_edit,
)
from photree.gallery.people.group_editing import plan_group


@app.command("add")
@logged("gallery people group add", changes_gallery)
def add_cmd(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Name of the new group.")],
    people: PEOPLE_ARGUMENT,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    at_least: Annotated[
        int,
        typer.Option(
            "--at-least",
            min=1,
            help="How many of its people an album of the group has.",
        ),
    ] = DEFAULT_AT_LEAST,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Add a group of people, such as a school or a team.

    It goes in the gallery's .photree/curated/people-groups.yaml. The gallery is
    then refreshed, which shows the albums where enough of them were.
    """
    name = name.strip()
    if not is_usable_name(name):
        msg = f"{name!r} cannot be the name of a directory, which browsable/ needs."
        raise usage_error(msg)
    run_group_edit(
        ctx,
        gallery_dir,
        lambda gallery: plan_group(gallery, name, people, at_least),
        lambda plan: (
            f"{'Would add' if dry_run else 'Added'} the group {plan.group.name}: "
            f"{format_names(plan)}."
        ),
        dry_run=dry_run,
        gallery_refresh=gallery_refresh,
    )
