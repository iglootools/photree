"""
The ``photree command-log`` group: finish or undo a command that was interrupted.

It lives here because resuming runs the command of any group, which only the
root CLI knows. The mechanism is described in docs/internals.md, "The command
log".
"""

import contextlib
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from photree.clihelpers.command_output import (
    format_discarded,
    format_discarded_unreadable,
    format_logged_command,
    format_no_command,
    format_not_resumable,
    format_rollback,
    format_unreadable_log,
)
from photree.clihelpers.commands import (
    SPEC_ATTRIBUTE,
    CommandSpec,
    exit_when_held,
    run_held,
    undo_all_or_exit,
)
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import usage_error
from photree.common.output.formatting import format_dry_run
from photree.foundation.commandlog import (
    CommandRecord,
    CommandScope,
    HeldLog,
    NoCommandError,
    UnreadableLogError,
    discard_unreadable,
    find_all_set_aside,
    find_command_around,
    hold_unfinished,
)

app = typer.Typer(
    name="command-log",
    help="Finish or undo a command that was interrupted.",
    no_args_is_help=True,
)

_DISCARD_NEEDS_UNSAFE = (
    "This leaves the change half done. Run 'photree command-log resume' or "
    "'photree command-log rollback' instead, or pass --unsafe."
)

_DIR_OPTION = Annotated[
    Path | None,
    typer.Option(
        "--dir",
        "-d",
        help=(
            "Gallery, album or directory the command was changing "
            "(default: the current directory, or the nearest one above it)."
        ),
        file_okay=False,
        callback=expand_user_path(exists=True, file_okay=False),
    ),
]


@app.command("show")
def show_cmd(ctx: typer.Context, directory: _DIR_OPTION = None) -> None:
    """Show the command that is running, or did not finish."""
    cwd = runtime_of(ctx).cwd()
    with exit_when_held(cwd):
        found = find_command_around(directory or cwd)
    typer.echo(
        format_logged_command(found, cwd)
        if found is not None
        else "No command is running, and none is unfinished.",
    )


@app.command("resume")
def resume_cmd(ctx: typer.Context, directory: _DIR_OPTION = None) -> None:
    """
    Run the interrupted command again, from where it stopped.

    What it was changing is put back first. The items of a batch that were
    complete are kept, and not done again.
    """
    cwd = runtime_of(ctx).cwd()
    with _unfinished(directory or cwd, cwd) as held:
        run = _resolve_run_or_exit(ctx, held.record, cwd)
        with contextlib.chdir(held.record.cwd):
            run_held(held, run, cwd=held.record.cwd)


@app.command("rollback")
def rollback_cmd(
    ctx: typer.Context,
    directory: _DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """
    Undo everything the interrupted command changed.

    That includes the items of a batch that were complete.
    """
    cwd = runtime_of(ctx).cwd()
    with _unfinished(directory or cwd, cwd) as held:
        report = format_rollback(
            held.record,
            held.journal.changes,
            cwd,
            dry_run=dry_run,
        )
        if not dry_run:
            undo_all_or_exit(held, cwd=cwd)
        typer.echo(format_dry_run(report, dry_run=dry_run))


@app.command("discard")
def discard_cmd(
    ctx: typer.Context,
    directory: _DIR_OPTION = None,
    *,
    unsafe: Annotated[
        bool,
        typer.Option(
            "--unsafe",
            help="Required: accept that the change is left half done.",
        ),
    ] = False,
) -> None:
    """
    Forget the interrupted command, leaving what it changed as it is.

    For when it can be neither resumed nor rolled back, or its log cannot be
    read. The log, and the files the command deleted or replaced, are kept under
    .photree/.
    """
    if not unsafe:
        raise usage_error(_DISCARD_NEEDS_UNSAFE, markup=False)
    cwd = runtime_of(ctx).cwd()
    try:
        find_command_around(directory or cwd)
    except UnreadableLogError as exc:
        if exc.running:
            err_console.print(format_unreadable_log(exc, cwd), markup=False)
            raise typer.Exit(code=1) from exc
        typer.echo(format_discarded_unreadable(discard_unreadable(exc), cwd))
        return
    with _unfinished(directory or cwd, cwd) as held:
        kept = held.discard()
        record = held.record
        set_aside = find_all_set_aside(CommandScope(record.home, record.roots))
        typer.echo(format_discarded(record, kept, set_aside, cwd))


@contextmanager
def _unfinished(directory: Path, cwd: Path) -> Generator[HeldLog]:
    """Hold the unfinished command's log, or report why not and exit 1."""
    try:
        with exit_when_held(cwd), hold_unfinished(directory) as held:
            yield held
    except NoCommandError as exc:
        err_console.print(format_no_command(exc, cwd), markup=False)
        raise typer.Exit(code=1) from exc


def _resolve_run_or_exit(
    ctx: typer.Context,
    record: CommandRecord,
    cwd: Path,
) -> Callable[[], object]:
    """Return what runs the recorded command again, or exit 1 when none can."""
    spec = find_spec(ctx.find_root().command, record.command)
    try:
        params = spec.load_params(record.params) if spec is not None else None
    except ValidationError, KeyError, TypeError:
        params = None
    if spec is None or params is None:
        err_console.print(format_not_resumable(record, cwd), markup=False)
        raise typer.Exit(code=1)
    handler = spec.handler
    return lambda: handler(ctx, **params)


def find_spec(root: object, name: str) -> CommandSpec | None:
    """Return the logged command *name* (``album import``) of the *root* group."""
    command = root
    for part in name.split():
        command = getattr(command, "commands", {}).get(part)
    spec = getattr(getattr(command, "callback", None), SPEC_ATTRIBUTE, None)
    return spec if isinstance(spec, CommandSpec) else None
