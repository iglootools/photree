"""The ``photree album fix-exif`` command."""

import shlex
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer

from photree.album import exif as album_exif
from photree.album.cli.app import app
from photree.album.store.album_discovery import find_containing_album
from photree.clihelpers.commands import Changes, Params, logged
from photree.clihelpers.console import console, err_console
from photree.clihelpers.gallery_refresh import AlbumState, GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sysdeps import EXIF_DEPS
from photree.clihelpers.usage import (
    exactly_one_error,
    invalid_value_error,
    mutually_exclusive_error,
    no_files_error,
)
from photree.common import exif as common_exif
from photree.common.exif import ExifDateChange
from photree.common.fs import relative_path
from photree.common.output.formatting import (
    CHECK,
    format_dry_run,
    indent,
    markup_escape,
)


@dataclass(frozen=True)
class _SetDate:
    date: date


@dataclass(frozen=True)
class _SetDateTime:
    timestamp: datetime


@dataclass(frozen=True)
class _ShiftDate:
    days: int


@dataclass(frozen=True)
class _ShiftTime:
    hours: int


type _Operation = _SetDate | _SetDateTime | _ShiftDate | _ShiftTime


_OPERATION_OPTIONS = ("--set-date", "--set-date-time", "--shift-date", "--shift-time")


def _select_operation(
    set_date: str | None,
    set_date_time: str | None,
    shift_date: int | None,
    shift_time: int | None,
) -> _Operation:
    """
    Turn the four mutually exclusive flags into one operation, or a usage error.

    A date or timestamp that names no real moment is a usage error too: it
    would otherwise be written in place into every file given, typically the
    archive originals.
    """
    match (set_date, set_date_time, shift_date, shift_time):
        case (str() as value, None, None, None):
            return _SetDate(_parse_date(value))
        case (None, str() as value, None, None):
            return _SetDateTime(_parse_timestamp(value))
        case (None, None, int() as days, None):
            return _ShiftDate(days)
        case (None, None, None, int() as hours):
            return _ShiftTime(hours)
        case (None, None, None, None):
            raise exactly_one_error(_OPERATION_OPTIONS)
        case _:
            raise mutually_exclusive_error(_OPERATION_OPTIONS)


def _parse_date(value: str) -> date:
    """Parse ``--set-date``, raising a usage error for anything but a real date."""
    match _parse_or_none(date.fromisoformat, value):
        case date() as parsed:
            return parsed
        case None:
            raise invalid_value_error(
                name="date",
                value=value,
                expected="a calendar date as YYYY-MM-DD",
            )


def _parse_timestamp(value: str) -> datetime:
    """
    Parse ``--set-date-time``, raising a usage error unless it is a date and time.

    A bare date parses as an ISO timestamp at midnight; it is refused, since
    a user who means to keep each file's time passes ``--set-date``.
    """
    match _parse_or_none(datetime.fromisoformat, value):
        case datetime() as parsed if _parse_or_none(date.fromisoformat, value) is None:
            return parsed
        case _:
            raise invalid_value_error(
                name="timestamp",
                value=value,
                expected="an ISO date and time, such as 2024-07-20T13:55:20",
            )


def _parse_or_none[T](parse: Callable[[str], T], value: str) -> T | None:
    try:
        return parse(value)
    except ValueError:
        return None


def _iso_timestamp(timestamp: datetime) -> str:
    """Return *timestamp* as ``YYYY-MM-DDTHH:MM:SS``, with its offset if any."""
    return timestamp.isoformat(timespec="seconds")


def _plan(operation: _Operation, files: list[Path]) -> tuple[ExifDateChange, ...]:
    """Read *files* and return what *operation* would change, writing nothing."""
    match operation:
        case _SetDate(day):
            return album_exif.plan_exif_date(files, day.isoformat())
        case _SetDateTime(timestamp):
            return album_exif.plan_exif_date_time(files, _iso_timestamp(timestamp))
        case _ShiftDate(days):
            return album_exif.plan_exif_shift(files, timedelta(days=days))
        case _ShiftTime(hours):
            return album_exif.plan_exif_shift(files, timedelta(hours=hours))


def _format_change(change: ExifDateChange, cwd: Path, *, dry_run: bool) -> str:
    """Return the Rich markup line reporting one file's date change."""
    original = change.original if change.original is not None else "(no date)"
    text = markup_escape(
        f"fix-exif {relative_path(change.path, cwd)}: {original} -> {change.new_value}",
    )
    return (
        format_dry_run(f"Would {text}", dry_run=True, markup=True)
        if dry_run
        else f"{CHECK} {text}"
    )


def _format_summary(count: int, *, dry_run: bool) -> str:
    """Return the closing line: how many files were, or would be, updated."""
    return (
        format_dry_run(f"{count} file(s) would be updated.", dry_run=True)
        if dry_run
        else f"Done. {count} file(s) updated."
    )


def _report_exiftool_error(exc: common_exif.ExifToolError, cwd: Path) -> None:
    err_console.print(f"fix-exif failed: exiftool exited with status {exc.returncode}.")
    err_console.print(
        "\n".join(indent(markup_escape(relative_path(p, cwd))) for p in exc.paths),
    )
    if exc.stderr:
        err_console.print(indent(markup_escape(exc.stderr)))
    first = (
        shlex.quote(str(relative_path(exc.paths[0], cwd))) if exc.paths else "<file>"
    )
    err_console.print(
        "Check that the files exist and are writable media files,"
        f" e.g. run 'exiftool {markup_escape(first)}'.",
    )


def _option_args(operation: _Operation) -> list[str]:
    """Return the command-line option that selects *operation*, with its value."""
    match operation:
        case _SetDate(day):
            return ["--set-date", day.isoformat()]
        case _SetDateTime(timestamp):
            return ["--set-date-time", _iso_timestamp(timestamp)]
        case _ShiftDate(days):
            return ["--shift-date", str(days)]
        case _ShiftTime(hours):
            return ["--shift-time", str(hours)]


def _format_retry(
    operation: _Operation,
    failed: Sequence[Path],
    written_count: int,
    cwd: Path,
) -> str:
    """
    Return the advice after a partly failed write: which files to run again on.

    A shift moves each file from its current date, so running it again on a
    file already written shifts that file twice: the advice names only the
    files that failed. When every file is reported failed, exiftool may have
    stopped partway without saying which files it wrote, so a shift is
    checked with --dry-run first.
    """
    command = shlex.join(
        [
            "photree",
            "album",
            "fix-exif",
            *_option_args(operation),
            *(str(relative_path(p, cwd)) for p in failed),
        ],
    )
    is_shift = isinstance(operation, _ShiftDate | _ShiftTime)
    match (written_count, is_shift):
        case (0, True):
            return (
                "If exiftool stopped partway, some of these files may already be"
                " shifted: check their dates with '--dry-run' before running"
                f" '{markup_escape(command)}' again."
            )
        case (0, False):
            return f"Run '{markup_escape(command)}' again once fixed."
        case _:
            return (
                f"The other {written_count} file(s) were updated. Once fixed, run"
                f" '{markup_escape(command)}' on the failed files only."
            )


def _changes(params: Params, cwd: Path) -> Changes:
    """Return the albums holding the files, and the directory of any other."""
    files = [cwd / f for f in params["files"]]
    return Changes(tuple(find_containing_album(f) or f.parent for f in files))


@app.command("fix-exif")
@logged("album fix-exif", _changes)
def fix_exif_cmd(
    ctx: typer.Context,
    *,
    set_date: Annotated[
        str | None,
        typer.Option(
            "--set-date",
            help="Set EXIF date to YYYY-MM-DD (preserves original time).",
        ),
    ] = None,
    set_date_time: Annotated[
        str | None,
        typer.Option(
            "--set-date-time",
            help="Set EXIF date+time to an ISO timestamp (e.g. 2024-07-20T13:55:20).",
        ),
    ] = None,
    shift_date: Annotated[
        int | None,
        typer.Option(
            "--shift-date",
            help="Shift EXIF date by N days (e.g. -1, +2).",
        ),
    ] = None,
    shift_time: Annotated[
        int | None,
        typer.Option(
            "--shift-time",
            help="Shift EXIF time by N hours (e.g. -6, +3).",
        ),
    ] = None,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
    files: Annotated[
        list[str],
        typer.Argument(
            help="File paths to fix (relative from cwd).",
        ),
    ] = [],  # noqa: B006
) -> None:
    """
    Fix EXIF dates on media files.

    Exactly one of --set-date, --set-date-time, --shift-date, or
    --shift-time must be specified.

    --set-date preserves the original time portion of each file's
    timestamp, only replacing the date.

    --set-date-time sets the full timestamp (date + time) on all files.

    --shift-date shifts all date tags by N days.

    --shift-time shifts all date tags by N hours.

    Each changed file is listed with its date before and after;
    --dry-run lists them without writing. An album in a gallery is then
    refreshed, and its gallery with it.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    operation = _select_operation(set_date, set_date_time, shift_date, shift_time)
    if not files:
        raise no_files_error()
    albums = _albums_of(Path(f) for f in files)
    galleries = GalleryRefresh.prepare(
        runtime,
        albums,
        enabled=gallery_refresh,
        dry_run=dry_run,
        leaves=AlbumState.REWRITTEN,
        deps=EXIF_DEPS,
    )

    try:
        changes = _plan(operation, [Path(f) for f in files])
    except common_exif.ExifToolError as exc:
        _report_exiftool_error(exc, cwd)
        raise typer.Exit(code=1) from exc
    if not dry_run:
        _write_or_exit(operation, changes, cwd, galleries)

    for change in changes:
        console.print(_format_change(change, cwd, dry_run=dry_run))
    console.print(_format_summary(len(changes), dry_run=dry_run), markup=False)
    galleries.finish(_albums_of(c.path for c in changes))


def _albums_of(files: Iterable[Path]) -> list[Path]:
    """Return the albums holding *files*, each once; a file may be in none."""
    return sorted({a for f in files if (a := find_containing_album(f)) is not None})


def _write_or_exit(
    operation: _Operation,
    changes: tuple[ExifDateChange, ...],
    cwd: Path,
    galleries: GalleryRefresh,
) -> None:
    """
    Write *changes*, or report the files written and those that failed, and exit 1.

    Each file is written with its own absolute values, so a file is reported
    as fixed only once exiftool said it was. The albums of the files written
    changed, so their galleries are refreshed before exiting.
    """
    try:
        common_exif.write_exif_date_changes(changes)
    except common_exif.ExifToolError as exc:
        failed = set(exc.paths)
        written = [c for c in changes if c.path not in failed]
        for change in written:
            console.print(_format_change(change, cwd, dry_run=False))
        _report_exiftool_error(exc, cwd)
        err_console.print(_format_retry(operation, exc.paths, len(written), cwd))
        galleries.run(_albums_of(c.path for c in written))
        raise typer.Exit(code=1) from exc
