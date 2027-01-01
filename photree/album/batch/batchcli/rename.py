"""``albums rename-from-csv`` / ``gallery rename-from-csv`` wrapper."""

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

import typer

from photree.album.batch.cmd_handler.rename import batch_rename_from_csv
from photree.album.batch.renamer import (
    RENAME_CSV_COLUMNS,
    RenameAction,
    RenameCollisionError,
    RenameCsvColumnsError,
    RenameCsvFormatError,
    RenameCsvFormatErrorKind,
    RenameFailure,
    RenameInterruptedError,
    RenamePhase,
    RenamePlanError,
    RenamePlanErrorKind,
    check_rename_collisions,
    execute_renames,
)
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.runtime import Runtime
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.common.output.fs import format_os_error
from photree.foundation.gallery_metadata import (
    GalleryNotFoundError,
    resolve_gallery_dir,
    resolve_name_rules,
)
from photree.foundation.ids import AlbumId
from photree.foundation.output import format_naming_issue


def format_rename_plan_error(error: RenamePlanError) -> str:
    """One line describing an invalid CSV row."""
    match error.kind:
        case RenamePlanErrorKind.EMPTY_ID:
            reason = "empty album ID"
        case RenamePlanErrorKind.INVALID_ID:
            reason = f"invalid album ID format: {error.external_id}"
        case RenamePlanErrorKind.ID_NOT_FOUND:
            reason = f"album ID not found: {error.external_id}"
        case RenamePlanErrorKind.UNPARSEABLE_NAME:
            reason = f"cannot parse current album name: {error.album_name}"
        case RenamePlanErrorKind.EMPTY_TITLE:
            reason = f"{error.external_id}: title is required but empty"
        case RenamePlanErrorKind.DUPLICATE_ID:
            reason = f"album ID appears on more than one row: {error.external_id}"
        case RenamePlanErrorKind.PATH_SEPARATOR:
            reason = (
                f"{error.external_id}: a field contains '/', which a directory"
                f" name cannot hold: {error.new_name}"
            )
        case RenamePlanErrorKind.AMBIGUOUS_NAME:
            reason = (
                f"{error.external_id}: {error.new_name} would read back as"
                " another series, title or location; remove ' - ', ' @ '"
                " and '[...]' from the fields"
            )
        case RenamePlanErrorKind.INVALID_NAME:
            issues = "; ".join(format_naming_issue(i) for i in error.naming_issues)
            reason = f"{error.external_id}: {issues}"
    return f"row {error.row}: {reason}"


def _failure_cause(failure: RenameFailure) -> str:
    match failure.cause:
        case OSError() as exc:
            return format_os_error(exc)
        case KeyboardInterrupt():
            return "interrupted"
        case exc:
            return type(exc).__name__


def format_rename_failure(failure: RenameFailure, cwd: Path) -> str:
    """Describe a failed rename run, listing anything left out of place."""
    action = failure.action
    what = {
        RenamePhase.STAGE: "moving aside",
        RenamePhase.FINALIZE: "renaming",
    }[failure.phase]
    header = (
        f"Rename failed while {what} {relative_path(action.album_path, cwd)} "
        f"→ {action.new_name}: {_failure_cause(failure)}"
    )
    stranded = (
        [
            "These directories could not be restored; rename them back by hand:",
            *(
                indent(f"{relative_path(left, cwd)} → {relative_path(home, cwd)}")
                for left, home in failure.stranded
            ),
        ]
        if failure.stranded
        else ["All renames were rolled back. Nothing was changed."]
    )
    return "\n".join([header, *stranded])


def format_rename_csv_columns_error(
    error: RenameCsvColumnsError,
    csv_file: Path,
    cwd: Path,
) -> str:
    """Describe a rename CSV whose header lacks required columns, and the fix."""
    missing = ", ".join(error.missing)
    return "\n".join(
        [
            f"{relative_path(csv_file, cwd)} has no {missing} column(s).",
            f"Add them (the CSV needs {', '.join(RENAME_CSV_COLUMNS)}) and re-run.",
        ],
    )


def format_rename_csv_format_error(
    error: RenameCsvFormatError,
    csv_file: Path,
    cwd: Path,
) -> str:
    """Describe a rename CSV that cannot be read as CSV, and the fix."""
    shown = relative_path(csv_file, cwd)
    match error.kind:
        case RenameCsvFormatErrorKind.NOT_UTF8:
            return f"{shown} is not UTF-8 text. Save it as CSV UTF-8 and re-run."
        case RenameCsvFormatErrorKind.MALFORMED:
            return (
                f"{shown}, line {error.line}: malformed CSV ({error.cause})."
                " Fix the file and re-run."
            )


type _Refusal = RenameCsvFormatError | RenameCsvColumnsError | RenameCollisionError


def _format_refusal(error: _Refusal, csv_file: Path, cwd: Path) -> str:
    """Describe why the rename run refused to start, and the fix."""
    match error:
        case RenameCsvFormatError():
            return format_rename_csv_format_error(error, csv_file, cwd)
        case RenameCsvColumnsError():
            return format_rename_csv_columns_error(error, csv_file, cwd)
        case RenameCollisionError():
            return str(error)


def print_renames(actions: Iterable[RenameAction], cwd: Path) -> None:
    """Print each rename: the directory, then its new name."""
    for action in actions:
        typer.echo(
            indent(f"{relative_path(action.album_path, cwd)}\n→ {action.new_name}"),
        )
        typer.echo()


def require_no_collision(actions: tuple[RenameAction, ...]) -> None:
    """Exit 1 when two directories would get one name, before renaming any."""
    try:
        check_rename_collisions(actions)
    except RenameCollisionError as exc:
        err_console.print(
            f"{exc}\nNothing was renamed. Rename one of the two, then run the "
            "command again.",
            markup=False,
        )
        raise typer.Exit(code=1) from exc


def rename_or_exit(
    actions: tuple[RenameAction, ...],
    staging_root_fn: Callable[[Path], Path],
    cwd: Path,
) -> None:
    """Carry out *actions*, all or none, and exit 1 when they were not."""
    try:
        execution = execute_renames(actions, staging_root_fn=staging_root_fn)
    except RenameInterruptedError as exc:
        err_console.print(format_rename_failure(exc.failure, cwd), markup=False)
        raise typer.Exit(code=1) from exc
    if execution.failure is not None:
        err_console.print(format_rename_failure(execution.failure, cwd), markup=False)
        raise typer.Exit(code=1)


def staging_root(album_dir: Path) -> Path:
    """
    Return the directory whose staging area a rename moves *album_dir* through.

    Its gallery, so the albums of a gallery are staged in one place whichever
    command renames them; outside any gallery, the directory it is renamed in.
    """
    try:
        return resolve_gallery_dir(None, start_dir=album_dir)
    except GalleryNotFoundError:
        return album_dir.parent


def run_batch_rename_from_csv(
    index: Mapping[AlbumId, Path],
    csv_file: Path,
    *,
    staging_root_fn: Callable[[Path], Path],
    dry_run: bool = False,
    refresh_gallery: bool,
    runtime: Runtime,
) -> None:
    """
    Shared implementation for gallery rename-from-csv / albums rename-from-csv.

    *staging_root_fn* gives the directory whose ``.photree/staging/`` an album
    moves through: its gallery, or its parent outside any gallery.
    """
    cwd = runtime.cwd()
    try:
        result = batch_rename_from_csv(
            index,
            csv_file,
            staging_root_fn=staging_root_fn,
            name_rules_for=resolve_name_rules,
            dry_run=dry_run,
        )
    except (
        RenameCsvFormatError,
        RenameCsvColumnsError,
        RenameCollisionError,
    ) as exc:
        err_console.print(_format_refusal(exc, csv_file, cwd), markup=False)
        raise typer.Exit(code=1) from exc
    except RenameInterruptedError as exc:
        err_console.print(format_rename_failure(exc.failure, cwd), markup=False)
        raise typer.Exit(code=1) from exc

    if result.errors:
        err_console.print(
            "\n".join(indent(format_rename_plan_error(e)) for e in result.errors),
            markup=False,
        )
        err_console.print(
            f"Fix the rows in {relative_path(csv_file, cwd)} and re-run.",
            markup=False,
        )
        raise typer.Exit(code=1)

    if not result.actions:
        typer.echo(
            "CSV is empty. Nothing to rename."
            if result.row_count == 0
            else f"{result.row_count} row(s) in CSV. Nothing to rename.",
        )
        raise typer.Exit(code=0)

    typer.echo(f"{result.row_count} row(s) in CSV, {len(result.actions)} change(s).\n")
    print_renames(result.actions, cwd)
    if result.failure is not None:
        err_console.print(format_rename_failure(result.failure, cwd), markup=False)
        raise typer.Exit(code=1)

    if dry_run:
        typer.echo(
            format_dry_run(
                f"{len(result.actions)} album(s) would be renamed.",
                dry_run=True,
            ),
        )
    else:
        typer.echo(f"Renamed {result.renamed} album(s).")

    # Each album kept its parent directory, hence its gallery.
    GalleryRefresh(runtime, enabled=refresh_gallery, dry_run=dry_run).finish(
        [a.album_path.with_name(a.new_name) for a in result.actions],
    )
