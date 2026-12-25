"""
Run a command that changes files through the command log.

:func:`logged` turns a Typer command into a logged one: its parameters are the
request the log records, and its body is the handler that carries it out, now or
when an interrupted run is resumed. Everything the commands share is here:
refusing while another command holds the gallery, undoing what a failure leaves,
completing the log. The design is in docs/internals.md, "The command log".
"""

import functools
import importlib.metadata
import inspect
import typing
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import NoReturn

import typer
from pydantic import TypeAdapter

from photree.clihelpers.command_output import (
    format_command_held,
    format_lock_unavailable,
    format_request,
    format_set_aside,
    format_undo_failure,
    format_unreadable_log,
)
from photree.clihelpers.console import err_console
from photree.clihelpers.runtime import runtime_of
from photree.common.journal import UndoError, active_journal, journaling
from photree.foundation.commandlog import (
    CommandHeldError,
    CommandRecord,
    CommandScope,
    CommandState,
    HeldLog,
    LockUnavailableError,
    SetAsideError,
    UnreadableLogError,
    find_all_set_aside,
    find_command,
    hold_log,
    new_command_id,
    require_no_command,
    require_nothing_set_aside,
    resolve_scope,
)
from photree.foundation.gallery_metadata import find_gallery_dir

type Params = Mapping[str, typing.Any]
"""A command's parameters by name, as Typer parsed them."""


@dataclass(frozen=True)
class Changes:
    """
    What a command changes, and what it only reads.

    *targets* are the galleries, albums, collections and directories it changes,
    *base_dir* the directory a batch was given. A command also refuses when one
    of *reads* is half-changed by another.
    """

    targets: tuple[Path, ...]
    base_dir: Path | None = None
    reads: tuple[Path, ...] = ()


type ChangesFn = Callable[[Params, Path], Changes]
"""Say what a command changes, from its parameters and the working directory."""


@dataclass(frozen=True)
class CommandSpec:
    """A logged command: its name, its handler and what it changes."""

    name: str
    handler: Callable[..., object]
    changes: ChangesFn
    applies: Callable[[Params], bool]

    def dump_params(self, params: Params) -> dict[str, object]:
        """Return *params* as the JSON values the log records."""
        adapters = self._adapters()
        return {
            name: adapters[name].dump_python(value, mode="json")
            for name, value in params.items()
        }

    def load_params(self, recorded: Mapping[str, object]) -> dict[str, typing.Any]:
        """
        Return the parameters the log recorded.

        Raises :class:`pydantic.ValidationError`, :class:`KeyError` or
        :class:`TypeError` when they are those of another version of the command.
        """
        adapters = self._adapters()
        params = {
            name: adapters[name].validate_python(value)
            for name, value in recorded.items()
        }
        # A parameter this version requires, and that one did not have.
        inspect.signature(self.handler).bind(None, **params)
        return params

    def _adapters(self) -> dict[str, TypeAdapter[typing.Any]]:
        return {
            name: TypeAdapter(hint)
            for name, hint in typing.get_type_hints(self.handler).items()
            if name not in {"ctx", "return"}
        }


SPEC_ATTRIBUTE = "photree_command"


def logged[**P](
    name: str,
    changes: ChangesFn,
    *,
    applies: Callable[[Params], bool] = lambda _params: True,
) -> Callable[[Callable[P, None]], Callable[P, None]]:
    """
    Run a Typer command through the command log, as *name* (``album import``).

    *changes* says what it holds. A command that only sometimes changes files
    passes *applies*, which says whether these parameters do. A dry run takes no
    lock, and refuses as the real run would.
    """

    def decorate(handler: Callable[P, None]) -> Callable[P, None]:
        spec = CommandSpec(name, handler, changes, applies)

        signature = inspect.signature(handler)

        @functools.wraps(handler)
        def run(*args: P.args, **kwargs: P.kwargs) -> None:
            params = dict(signature.bind(*args, **kwargs).arguments)
            _run(params.pop("ctx"), spec, params)

        setattr(run, SPEC_ATTRIBUTE, spec)
        return run

    return decorate


def _run(ctx: typer.Context, spec: CommandSpec, params: Params) -> None:
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    changes = spec.changes(params, cwd) if spec.applies(params) else Changes(())
    scope = resolve_scope(changes.targets, base_dir=changes.base_dir)

    def handle() -> None:
        spec.handler(ctx, **params)

    if scope is None:
        # It only reads, or what it changes does not exist, which it says itself.
        with exit_when_held(cwd):
            require_no_command(changes.reads)
        handle()
    elif params.get("dry_run"):
        with exit_when_held(cwd):
            require_no_command((*scope.roots, *changes.reads))
            require_nothing_set_aside(scope)
        handle()
    else:
        record = _new_record(spec, params, scope, now=runtime.now(), cwd=cwd)
        with exit_when_held(cwd), hold_log(record) as held:
            require_no_command(_outside(changes.reads, scope))
            if not held.resuming:
                require_nothing_set_aside(scope)
            run_held(held, handle, cwd=cwd)


def _outside(directories: Iterable[Path], scope: CommandScope) -> list[Path]:
    """Return the *directories* that are not in *scope*, which this command holds."""
    held = {scope.home, *scope.roots}
    return [
        d
        for d in directories
        if d.is_dir() and (find_gallery_dir(d) or d).resolve() not in held
    ]


def _new_record(
    spec: CommandSpec,
    params: Params,
    scope: CommandScope,
    *,
    now: datetime,
    cwd: Path,
) -> CommandRecord:
    return CommandRecord(
        id=new_command_id(),
        command=spec.name,
        params=spec.dump_params(params),
        cwd=cwd,
        home=scope.home,
        roots=scope.roots,
        started_at=now,
        photree_version=importlib.metadata.version("photree"),
    )


@contextmanager
def exit_when_held(cwd: Path) -> Generator[None]:
    """Report that the log cannot be held, and exit 1."""
    try:
        yield
    except CommandHeldError as exc:
        _exit(format_command_held(exc.held, cwd), exc)
    except UnreadableLogError as exc:
        _exit(format_unreadable_log(exc, cwd), exc)
    except SetAsideError as exc:
        _exit(format_set_aside(exc.found, cwd), exc)
    except LockUnavailableError as exc:
        _exit(format_lock_unavailable(exc, cwd), exc)


def _exit(message: str, exc: Exception) -> NoReturn:
    err_console.print(message, markup=False)
    raise typer.Exit(code=1) from exc


def run_held(held: HeldLog, handle: Callable[[], object], *, cwd: Path) -> None:
    """
    Carry out *handle* as the command *held* records, and settle the log.

    A handler that returns, or exits, has reported how each of its items ended:
    the log is emptied. One that raises stopped partway: what it changed since
    its last complete item is undone first. The log stays only when undoing
    fails, or when the process is killed.
    """
    journal = held.journal
    if held.resuming:
        typer.echo(f"Resuming {format_request(held.record)}.\n")
        _undo_or_exit(held, journal.last_item_position, cwd=cwd)
    try:
        with journaling(journal):
            handle()
    except typer.Exit:
        _settle(held, cwd=cwd)
        raise
    except BaseException:
        undone = journal.position > journal.last_item_position
        try:
            journal.undo_to(journal.last_item_position)
        except UndoError as exc:
            err_console.print(format_undo_failure(held.record, exc, cwd), markup=False)
        else:
            held.complete()
            if undone:
                err_console.print("What it was changing was put back.")
        raise
    _settle(held, cwd=cwd)


def _undo_or_exit(held: HeldLog, position: int, *, cwd: Path) -> None:
    try:
        held.journal.undo_to(position)
    except UndoError as exc:
        err_console.print(format_undo_failure(held.record, exc, cwd), markup=False)
        raise typer.Exit(code=1) from exc


def undo_all_or_exit(held: HeldLog, *, cwd: Path) -> None:
    """Undo everything the command changed and empty the log, or exit 1."""
    _undo_or_exit(held, 0, cwd=cwd)
    held.complete()


def _settle(held: HeldLog, *, cwd: Path) -> None:
    failure = held.journal.undo_failure
    if failure is not None:
        err_console.print(format_undo_failure(held.record, failure, cwd), markup=False)
        raise typer.Exit(code=1)
    held.complete()


# ---------------------------------------------------------------------------
# What the commands of each group change
# ---------------------------------------------------------------------------


def changes_param(*names: str) -> ChangesFn:
    """Return the changes of a command to the directories its parameters name."""
    return lambda params, cwd: Changes(tuple(cwd / params[name] for name in names))


def changes_regrouped(name: str) -> ChangesFn:
    """
    Return the changes of a command that renames or deletes the albums it is given.

    *name* is the parameter holding the album, or the list of them. Outside any
    gallery the log goes to the parent of the first: in an album, it would be
    renamed or deleted with it.
    """

    def changes(params: Params, cwd: Path) -> Changes:
        given = params[name]
        albums = given if isinstance(given, list) else [given] if given else []
        targets = tuple((cwd / album).resolve() for album in albums)
        return Changes(targets, base_dir=targets[0].parent if targets else None)

    return changes


def changes_gallery(params: Params, cwd: Path) -> Changes:
    """Return the changes of a ``gallery`` command: the one given, or around *cwd*."""
    gallery_dir = params["gallery_dir"] or find_gallery_dir(cwd)
    return Changes((cwd / gallery_dir,) if gallery_dir is not None else ())


def changes_batch(
    discover: Callable[[Path], Iterable[Path]],
    *,
    items: str = "album_dirs",
    base: str = "base_dir",
    renames: bool = False,
) -> ChangesFn:
    """
    Return the changes of a batch on ``--dir``, or on the directories listed.

    *discover* finds the items of a base directory, which matters only outside a
    gallery: in one, the gallery stands for them all. *renames* is for a batch
    that renames its items: see :func:`changes_regrouped`.
    """

    def changes(params: Params, cwd: Path) -> Changes:
        listed, base_dir = params[items], params[base]
        if listed is not None and renames:
            return changes_regrouped(items)(params, cwd)
        if listed is not None:
            return Changes(tuple(cwd / item for item in listed))
        scanned = cwd / base_dir if base_dir is not None else cwd
        in_gallery = find_gallery_dir(scanned) is not None
        return Changes(
            (scanned,)
            if in_gallery or not scanned.is_dir()
            else tuple(discover(scanned)),
            base_dir=scanned,
        )

    return changes


def reads_param(*names: str) -> ChangesFn:
    """Return the changes of a command that only reads the directories named."""
    return lambda params, cwd: Changes(
        (),
        reads=tuple(cwd / params[name] for name in names if params[name] is not None),
    )


def reads_gallery(params: Params, cwd: Path) -> Changes:
    """Return the changes of a ``gallery`` command that only reads the gallery."""
    return Changes((), reads=changes_gallery(params, cwd).targets)


def reads_batch(params: Params, cwd: Path) -> Changes:
    """
    Return the changes of an export of a batch, or of a gallery.

    It changes none of the albums, but a half-done change must not be exported.
    """
    listed = params["album_dirs"]
    base = params["base_dir"] or params.get("gallery_dir") or cwd
    return Changes((), reads=tuple(cwd / d for d in (listed or (base,))))


# ---------------------------------------------------------------------------
# What the check commands say of the log
# ---------------------------------------------------------------------------


def reports_command[**P](
    checked: ChangesFn,
) -> Callable[[Callable[P, None]], Callable[P, None]]:
    """
    End a check command with the command that holds what it checked, if any.

    One still running explains problems that will be gone once it is done. One
    that did not finish is a problem itself, and so is what a discarded one left
    hidden: the check fails.
    """

    def decorate(handler: Callable[P, None]) -> Callable[P, None]:
        signature = inspect.signature(handler)

        @functools.wraps(handler)
        def run(*args: P.args, **kwargs: P.kwargs) -> None:
            params = dict(signature.bind(*args, **kwargs).arguments)
            cwd = runtime_of(params.pop("ctx")).cwd()
            try:
                handler(*args, **kwargs)
            finally:
                unfinished = _report_command(checked(params, cwd), cwd)
            if unfinished:
                raise typer.Exit(code=1)

        return run

    return decorate


def _report_command(checked: Changes, cwd: Path) -> bool:
    """Print what stands in the way of a command; return whether it is a problem."""
    if active_journal() is not None:
        # This very command holds it, as with --refresh-exif-cache.
        return False
    with exit_when_held(cwd):
        found = next(filter(None, map(find_command, checked.targets)), None)
    if found is None:
        scope = resolve_scope(checked.targets, base_dir=checked.base_dir)
        hidden = find_all_set_aside(scope) if scope is not None else ()
        if hidden:
            err_console.print(f"\n{format_set_aside(hidden, cwd)}", markup=False)
        return bool(hidden)
    err_console.print(f"\n{format_command_held(found, cwd)}", markup=False)
    return found.state is CommandState.UNFINISHED
