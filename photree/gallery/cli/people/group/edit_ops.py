"""What the commands that change a group of people share."""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from photree.album.people.groups import people_groups_path
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run
from photree.foundation.curated_text import CuratedLayoutError, write_curated_text
from photree.foundation.layout import COLLECTIONS_DIR
from photree.gallery.people.group_editing import (
    GroupPlan,
    GroupTooSmallError,
    KnownGroupError,
    UnknownGroupError,
    WhoError,
)

GROUP_ARGUMENT = Annotated[
    str,
    typer.Argument(help="Name of the group, as 'group list' shows it."),
]

PEOPLE_ARGUMENT = Annotated[
    list[str],
    typer.Argument(
        metavar="PERSON...",
        help="Who, by ID, name or nickname, as 'gallery people list' shows them.",
    ),
]


def run_group_edit(
    ctx: typer.Context,
    gallery_dir: Path | None,
    plan_edit: Callable[[Path], GroupPlan],
    describe: Callable[[GroupPlan], str],
    *,
    dry_run: bool,
    gallery_refresh: bool,
) -> None:
    """Make the change *plan_edit* plans, say it, and refresh the gallery."""
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    try:
        plan = plan_edit(resolved)
    except (
        WhoError,
        KnownGroupError,
        UnknownGroupError,
        GroupTooSmallError,
        CuratedLayoutError,
    ) as exc:
        err_console.print(_format_error(exc, cwd), markup=False)
        raise typer.Exit(code=1) from exc
    if plan.changed and not dry_run:
        write_curated_text(people_groups_path(resolved), plan.text)
    typer.echo(format_dry_run(describe(plan), dry_run=dry_run))
    if plan.changed:
        GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
            [resolved / COLLECTIONS_DIR],
        )


def format_names(plan: GroupPlan) -> str:
    """Return the names of who joins or leaves the group."""
    return ", ".join(p.name for p in plan.changed)


def _format_error(error: ValueError, cwd: Path) -> str:
    match error:
        case WhoError(wanted=wanted, matches=()):
            return (
                f'Nobody of the gallery is called "{wanted}". Run \'photree gallery '
                "people list' to see who is, or 'photree gallery people add' to add "
                "someone."
            )
        case WhoError(wanted=wanted, matches=matches):
            shown = ", ".join(f"{p.name} ({p.id})" for p in matches)
            return f'"{wanted}" may be {shown}. Give the ID.'
        case KnownGroupError(group=group):
            return (
                f'There is a group "{group.name}" already. Run \'photree gallery '
                "people group add-people' to add people to it."
            )
        case UnknownGroupError(name=name):
            return (
                f'There is no group "{name}". Run \'photree gallery people group '
                "list' to see those there are."
            )
        case GroupTooSmallError(name=name, size=size, at_least=at_least):
            return (
                f'"{name}" would have {size} people, and an album of it needs at '
                f"least {at_least}. Name more people, or lower its at-least."
            )
        case CuratedLayoutError(path=path):
            return (
                f"{relative_path(path, cwd)} is laid out in a way photree cannot "
                "change without losing something.\nEdit it by hand."
            )
        case _:
            raise error
