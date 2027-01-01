"""What the ``photree collection period`` commands share: running and rendering."""

from collections.abc import Callable
from typing import Annotated

import typer

from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import usage_error
from photree.collection.cli.options import settings_usage_error
from photree.collection.eras.period_editing import (
    PeriodEdit,
    PeriodError,
    PeriodErrorKind,
    carry_out_period_edit,
)
from photree.collection.output import format_period
from photree.collection.settings import SettingsError
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent

PERIOD_ARGUMENT = Annotated[
    str,
    typer.Argument(help="The period, by its title or its dates."),
]


def _format_error(error: PeriodError) -> str:
    match error.kind:
        case PeriodErrorKind.NO_SUCH_PERIOD:
            return (
                f"no period of the era has the title or dates '{error.value}'\n"
                "Run 'photree collection show' to list its periods."
            )
        case PeriodErrorKind.TITLE_TAKEN:
            return f"another period of the era has the title '{error.value}'"
        case PeriodErrorKind.LAST_PERIOD:
            return "an era needs at least one period, and this is its last"
        case PeriodErrorKind.IN_USE:
            return (
                f"selections are of this period: {error.value}\n"
                "Set what they are of with 'photree collection metadata set --of'."
            )


def _format_changes(edit: PeriodEdit) -> list[str]:
    before, after = edit.current.periods or [], edit.updated.periods or []
    return [
        *(f"- {format_period(p)}" for p in before if p not in after),
        *(f"+ {format_period(p)}" for p in after if p not in before),
        *(f"selection updated: {path.name}" for path, _ in edit.selections),
    ]


def run_period_edit(
    ctx: typer.Context,
    plan: Callable[[], PeriodEdit],
    *,
    dry_run: bool,
    gallery_refresh: bool,
) -> None:
    """Make the change *plan* returns, print it, and refresh the gallery."""
    runtime = runtime_of(ctx)
    try:
        edit = plan()
    except SettingsError as exc:
        raise settings_usage_error(exc) from exc
    except PeriodError as exc:
        raise usage_error(_format_error(exc), markup=False) from exc
    changes = _format_changes(edit)
    if not changes:
        typer.echo("No changes: the period is already as given.")
        return
    if not dry_run:
        carry_out_period_edit(edit)
    verb = "Would update" if dry_run else "Updated"
    path = relative_path(edit.era_dir, runtime.cwd())
    typer.echo(format_dry_run(f"{verb} the periods of {path}", dry_run=dry_run))
    typer.echo(indent("\n".join(changes)))
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [edit.era_dir],
    )
