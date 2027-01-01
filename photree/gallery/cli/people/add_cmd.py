"""The ``photree gallery people add`` command."""

from typing import Annotated

import typer

from photree.album.people.register import is_usable_name
from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import usage_error
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run
from photree.foundation.curated_text import CuratedLayoutError
from photree.gallery.cli.people.app import app
from photree.gallery.people.register import KnownPersonError, add_person, plan_person


@app.command("add")
@logged("gallery people add", changes_gallery)
def add_cmd(
    ctx: typer.Context,
    name: Annotated[
        str,
        typer.Argument(help="Name of the person, as you want to read it."),
    ],
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    nicknames: Annotated[
        list[str] | None,
        typer.Option(
            "--nickname",
            help="Another name for the same person (repeatable).",
        ),
    ] = None,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Add someone to the people of the gallery, and print their new ID.

    The ID goes in the .photree/curated/people.yaml of each album they were in.
    Someone who has the name or a nickname already is not added again: correct
    their entry in the gallery's .photree/curated/people.yaml, or give a fuller
    name.
    """
    names = [n.strip() for n in (name, *(nicknames or ()))]
    if not all(names):
        msg = "A name or a nickname cannot be empty."
        raise usage_error(msg)
    if not is_usable_name(names[0]):
        msg = f"{names[0]!r} cannot be the name of a directory, which browsable/ needs."
        raise usage_error(msg)
    cwd = runtime_of(ctx).cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    try:
        plan = plan_person(resolved, names[0], names[1:])
    except KnownPersonError as exc:
        err_console.print(
            f'{exc.person.name} ({exc.person.id}) is already called "{exc.name}". '
            "Give a fuller name, or change their entry.",
            markup=False,
        )
        raise typer.Exit(code=1) from exc
    except CuratedLayoutError as exc:
        err_console.print(
            f"{relative_path(exc.path, cwd)} is laid out in a way photree cannot "
            "change without losing something.\nEdit it by hand.",
            markup=False,
        )
        raise typer.Exit(code=1) from exc
    if dry_run:
        typer.echo(format_dry_run(f"Would add {plan.person.name}.", dry_run=True))
    else:
        add_person(resolved, plan)
        typer.echo(f"{plan.person.id}  {plan.person.name}")
