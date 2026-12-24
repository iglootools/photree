"""Word the command log: who holds it, and what to do about it."""

from collections.abc import Sequence
from pathlib import Path
from typing import assert_never

from photree.common.fs import relative_path
from photree.common.journal import (
    Change,
    Created,
    MadeDir,
    Moved,
    RemovedDir,
    Replaced,
    Rewritten,
    UndoError,
)
from photree.common.output.formatting import indent
from photree.foundation.commandlog import (
    CommandRecord,
    CommandState,
    LockUnavailableError,
    LoggedCommand,
    NoCommandError,
    UnreadableLogError,
)
from photree.foundation.staging import SetAside


def format_dir_flag(directory: Path, cwd: Path) -> str:
    """Return the ``--dir`` a suggested command needs, with a leading space."""
    return (
        ""
        if cwd.is_relative_to(directory)
        else f' --dir "{relative_path(directory, cwd)}"'
    )


def format_request(record: CommandRecord) -> str:
    """Return the command *record* holds, and when it started."""
    started = record.started_at.astimezone()
    return f"'photree {record.command}', started {started:%Y-%m-%d %H:%M}"


def format_recovery(record: CommandRecord, cwd: Path) -> str:
    """Return the commands that finish *record*, or undo it."""
    flag = format_dir_flag(record.home, cwd)
    return (
        f"Run 'photree command-log resume{flag}' to finish it, "
        f"or 'photree command-log rollback{flag}' to undo it."
    )


def format_command_held(held: LoggedCommand, cwd: Path) -> str:
    """Word why a command is refused: another one holds what it would change."""
    where = relative_path(held.record.home, cwd)
    request = format_request(held.record)
    match held.state:
        case CommandState.RUNNING:
            return (
                f"Another command is changing {where}: {request}.\n"
                "Run this one again once it is done."
                f"{_format_stuck(held)}"
            )
        case CommandState.UNFINISHED:
            return (
                f"A command on {where} did not finish: {request}.\n"
                f"{format_recovery(held.record, cwd)}"
            )


def _format_stuck(held: LoggedCommand) -> str:
    """Say how to stop a command that no longer moves, on a line of its own."""
    return (
        f"\nIf it is stuck, press Ctrl-C where it runs, or run 'kill {held.pid}'. "
        "Running this command again then says how to finish or undo it."
        if held.pid is not None
        else ""
    )


def format_logged_command(held: LoggedCommand, cwd: Path) -> str:
    """Describe the command that holds a gallery, and what can be done about it."""
    record = held.record
    return "\n".join(
        [
            f"Command: photree {record.command}",
            f"State: {held.state}"
            + (f" (process {held.pid})" if held.pid is not None else ""),
            f"Started: {record.started_at.astimezone():%Y-%m-%d %H:%M}",
            f"In: {relative_path(record.home, cwd)}",
            f"Run from: {record.cwd}",
            "With:",
            *(indent(line) for line in _param_lines(record)),
            *(
                ["", format_recovery(record, cwd)]
                if held.state is CommandState.UNFINISHED
                else []
            ),
        ],
    )


def _param_lines(record: CommandRecord) -> list[str]:
    """Return the parameters that were given a value."""
    return [
        f"{name.replace('_', '-')}: {_format_value(value)}"
        for name, value in record.params.items()
        if value is not None and value is not False
    ] or ["(defaults)"]


def _format_value(value: object) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def format_rollback(
    record: CommandRecord,
    changes: Sequence[Change],
    cwd: Path,
    *,
    dry_run: bool,
) -> str:
    """List the *changes* a rollback undoes, the last one first."""
    return "\n".join(
        [
            (
                f"{'Would undo' if dry_run else 'Undid'} {format_request(record)}: "
                f"{len(changes)} change(s)."
            ),
            *(indent(format_change(c, cwd)) for c in reversed(changes)),
            *(
                []
                if dry_run
                else [
                    (
                        "Derived files, such as JPEGs, were not: run 'photree gallery "
                        "refresh', or 'photree album refresh' outside a gallery."
                    ),
                ]
            ),
        ],
    )


def format_set_aside(found: Sequence[SetAside], cwd: Path) -> str:
    """Name the albums and collections hidden in a staging area, and the fix."""
    return "\n".join(
        [
            (
                "Moved aside by a command that was discarded, or by an older photree, "
                "and hidden from the gallery:"
            ),
            *(
                line
                for hidden in found
                for line in (
                    indent(str(relative_path(hidden.path, cwd))),
                    indent(_format_set_aside_fix(hidden, cwd), 2),
                )
            ),
            "No command changes files here until this is done.",
        ],
    )


def _format_set_aside_fix(hidden: SetAside, cwd: Path) -> str:
    home = relative_path(hidden.home, cwd)
    return (
        f"{home} exists too: keep the complete one there, and delete the other."
        if hidden.home.exists()
        else f"Move it to {home}, or delete it if the gallery holds a complete copy "
        "under another name."
    )


def format_discarded(
    record: CommandRecord,
    kept: Sequence[Path],
    set_aside: Sequence[SetAside],
    cwd: Path,
) -> str:
    """Say where a discarded command's log and files went, and what it hides."""
    return "\n".join(
        [
            f"Forgot {format_request(record)}, leaving its changes as they are.",
            "What it deleted or replaced, and its log, are in:",
            *(indent(str(relative_path(d, cwd))) for d in kept),
            "Run the check commands, and delete these directories once all is well.",
            *([format_set_aside(set_aside, cwd)] if set_aside else []),
        ],
    )


def format_not_resumable(record: CommandRecord, cwd: Path) -> str:
    """Word a command this version does not know, or not with these parameters."""
    flag = format_dir_flag(record.home, cwd)
    return (
        f"This version of photree cannot resume {format_request(record)}: version "
        f"{record.photree_version} ran it.\n"
        f"Run 'photree command-log rollback{flag}' to undo it, or "
        f"'{_with_version(record.photree_version, 'resume', record.home, cwd)}' to "
        "finish it with that version."
    )


def format_no_command(exc: NoCommandError, cwd: Path) -> str:
    """Word that there is no command to act on."""
    return f"No unfinished command in {relative_path(exc.directory, cwd)}."


def format_unreadable_log(exc: UnreadableLogError, cwd: Path) -> str:
    """Word a log this version cannot read."""
    path = relative_path(exc.path, cwd)
    return (
        (
            f"Another version of photree is changing {relative_path(exc.home, cwd)}.\n"
            "Run this command again once it is done."
        )
        if exc.running
        else (
            f"The command log {path} cannot be read: it is damaged, or another "
            "version of photree wrote it.\n"
            f"{_other_version_fix(exc, cwd)}"
            f"Otherwise, run '{_discard_command(exc.home, cwd)}', which keeps the "
            "log and what the command deleted, then run the check commands."
        )
    )


def _other_version_fix(exc: UnreadableLogError, cwd: Path) -> str:
    return (
        "If another version did, resume or roll back the command with it. "
        if exc.written_by is None
        else (
            f"Version {exc.written_by} wrote it. If 'photree --version' says another "
            "one, undo the command with "
            f"'{_with_version(exc.written_by, 'rollback', exc.home, cwd)}'. "
        )
    )


def _with_version(version: str, action: str, home: Path, cwd: Path) -> str:
    flag = format_dir_flag(home, cwd)
    return f"uvx photree@{version} command-log {action}{flag}"


def _discard_command(home: Path, cwd: Path) -> str:
    return f"photree command-log discard --unsafe{format_dir_flag(home, cwd)}"


def format_discarded_unreadable(kept: Path, cwd: Path) -> str:
    """Say where a log that cannot be read went."""
    return (
        "Put aside a command log that cannot be read. It is in "
        f"{relative_path(kept, cwd)}, with what the command deleted or replaced.\n"
        "If the command also changed albums outside this directory, what it deleted "
        "there is in their .photree/staging/undo/: copy it before another command "
        "changes them.\n"
        "Run the check commands, and delete this directory once all is well."
    )


def format_lock_unavailable(exc: LockUnavailableError, cwd: Path) -> str:
    """Word a filesystem that cannot keep two commands apart."""
    return (
        f"Cannot lock {relative_path(exc.directory, cwd)}: {exc.cause.strerror}.\n"
        "photree needs a filesystem with file locks, which some network shares "
        "lack, to be sure that no other command changes the same files."
    )


def format_undo_failure(record: CommandRecord, exc: UndoError, cwd: Path) -> str:
    """Word an undo that stopped partway, and how to try again."""
    return (
        f"Could not undo what the command changed: {format_change(exc.change, cwd)} "
        f"({exc.cause.strerror or exc.cause}).\n"
        f"Fix the problem. {format_recovery(record, cwd)}\n"
        f"If you cannot, '{_discard_command(record.home, cwd)}' lets other commands "
        "run, leaves the change half done, and keeps what the command deleted."
    )


def format_change(change: Change, cwd: Path) -> str:
    """Return what *change* did, in a few words."""
    match change:
        case Moved(src=src, dst=dst):
            return f"moved {relative_path(src, cwd)} to {relative_path(dst, cwd)}"
        case Replaced(path=path):
            return f"deleted or replaced {relative_path(path, cwd)}"
        case Rewritten(path=path):
            return f"rewrote {relative_path(path, cwd)}"
        case Created(path=path) | MadeDir(path=path):
            return f"created {relative_path(path, cwd)}"
        case RemovedDir(path=path):
            return f"removed the empty directory {relative_path(path, cwd)}"
        case _ as unreachable:
            assert_never(unreachable)
