"""The ``photree collection decline-suggestions`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_DIR_OPTION
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.collection.cli.app import app
from photree.collection.cli.options import COLLECTION_DIR_OPTION
from photree.collection.importer.output import format_resolution_error
from photree.collection.importer.resolve import scan_gallery
from photree.collection.output import format_not_allowed
from photree.collection.store.protocol import CollectionKind
from photree.collection.suggestion_declining import (
    DeclineError,
    DeclineErrorKind,
    DeclinePlan,
    carry_out_decline,
    plan_decline,
)
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent


def _format_error(error: DeclineError, cwd: Path) -> str:
    path = relative_path(error.collection_dir, cwd)
    match error.kind:
        case DeclineErrorKind.NO_METADATA:
            return (
                f"No collection metadata found in {path}\n"
                f"Run 'photree collection init --collection-dir \"{path}\"' "
                "to initialize."
            )
        case DeclineErrorKind.NOT_A_THEME:
            return f"{path} is not a theme: only themes have suggestions."


def _format_problems(plan: DeclinePlan) -> list[str]:
    return [
        *(format_resolution_error(e) for e in plan.errors),
        *(
            f"[{e.entry}] {format_not_allowed(CollectionKind.THEME, e.member_type)}"
            for e in plan.not_allowed
        ),
    ]


@app.command("decline-suggestions")
@logged("collection decline-suggestions", changes_param("collection_dir"))
def decline_suggestions_cmd(
    ctx: typer.Context,
    members: Annotated[
        list[str],
        typer.Argument(help="Albums and events to decline, by name or ID."),
    ],
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Stop suggesting albums and events for a theme.

    'photree gallery list-theme-suggestions' then leaves them out for this theme.
    What the theme holds does not change.
    """
    cwd = runtime_of(ctx).cwd()
    gallery = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    try:
        plan = run_with_spinner(
            "Finding the albums and events...",
            lambda: plan_decline(
                collection_dir,
                members,
                lambda: scan_gallery(gallery),
            ),
        )
    except DeclineError as exc:
        err_console.print(_format_error(exc, cwd), markup=False)
        raise typer.Exit(code=1) from exc
    if plan.updated is None:
        err_console.print("Nothing declined:")
        err_console.print(
            "\n".join(indent(f"- {line}") for line in _format_problems(plan)),
            markup=False,
        )
        raise typer.Exit(code=1)
    if not dry_run:
        carry_out_decline(plan)
    verb = "Would decline" if dry_run else "Declined"
    typer.echo(
        format_dry_run(
            f"{verb} {len(plan.declined)} suggestion(s) for "
            f"{relative_path(collection_dir, cwd)}",
            dry_run=dry_run,
        ),
    )
