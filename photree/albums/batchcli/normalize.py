"""``albums fix --normalize-names`` / ``gallery fix --normalize-names`` wrapper."""

from collections.abc import Callable
from pathlib import Path

import typer

from photree.album.naming import MAX_NAME_BYTES
from photree.albums.batchcli.rename import format_rename_failure, print_renames
from photree.albums.renamer import (
    RenameAction,
    RenameCollisionError,
    RenameInterruptedError,
    check_rename_collisions,
    execute_renames,
)
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.runtime import Runtime
from photree.clihelpers.usage import mutually_exclusive_error
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run


def require_only_normalize_names(*, other_fixes: bool) -> None:
    """Exit 2 when ``--normalize-names`` comes with *other_fixes*."""
    if other_fixes:
        raise mutually_exclusive_error(
            ("--normalize-names", "the other fixes"),
            advice="normalize the names first, then run the other fixes",
        )


def run_normalize_names(
    actions: tuple[RenameAction, ...],
    *,
    staging_root_fn: Callable[[Path], Path],
    dry_run: bool,
    refresh_gallery: bool,
    runtime: Runtime,
) -> None:
    """Rename albums and collections to their normalized names, all or none."""
    cwd = runtime.cwd()
    if not actions:
        typer.echo("Every name is normalized already.")
        return
    print_renames(actions, cwd)
    _require_possible(actions, cwd)
    if dry_run:
        typer.echo(
            format_dry_run(
                f"{len(actions)} name(s) would be normalized.",
                dry_run=True,
            ),
        )
    else:
        _rename_or_exit(actions, staging_root_fn, cwd)
        typer.echo(f"Normalized {len(actions)} name(s).")
    GalleryRefresh(runtime, enabled=refresh_gallery, dry_run=dry_run).finish(
        [a.target for a in actions],
    )


def _require_possible(actions: tuple[RenameAction, ...], cwd: Path) -> None:
    too_long = [a for a in actions if len(a.new_name.encode()) > MAX_NAME_BYTES]
    if too_long:
        err_console.print(
            "\n".join(
                [
                    f"Once normalized, these would be over {MAX_NAME_BYTES} bytes:",
                    *(str(relative_path(a.album_path, cwd)) for a in too_long),
                    "Nothing was renamed. Shorten them, then run the command again.",
                ],
            ),
            markup=False,
        )
        raise typer.Exit(code=1)
    try:
        check_rename_collisions(actions)
    except RenameCollisionError as exc:
        err_console.print(
            f"{exc}\nNothing was renamed. Rename one of the two, then run the "
            "command again.",
            markup=False,
        )
        raise typer.Exit(code=1) from exc


def _rename_or_exit(
    actions: tuple[RenameAction, ...],
    staging_root_fn: Callable[[Path], Path],
    cwd: Path,
) -> None:
    try:
        execution = execute_renames(actions, staging_root_fn=staging_root_fn)
    except RenameInterruptedError as exc:
        err_console.print(format_rename_failure(exc.failure, cwd), markup=False)
        raise typer.Exit(code=1) from exc
    if execution.failure is not None:
        err_console.print(format_rename_failure(execution.failure, cwd), markup=False)
        raise typer.Exit(code=1)
