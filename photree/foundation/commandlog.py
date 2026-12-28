"""
The command log: the one command changing a gallery or an album at a time.

A command that changes files holds the log of what it changes, records itself
there before its first change, and leaves the record behind only when its
process dies, or when undoing it fails. Every later command refuses until that
one is resumed, rolled back or discarded. The design, and why a file and
``flock(2)`` are enough for it, is in docs/internals.md, "The command log".
"""

import errno
import fcntl
import json
import os
import shutil
import time
import uuid
from collections.abc import Callable, Generator, Iterable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto
from io import FileIO
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from photree.common.journal import (
    Entry,
    Journal,
    JournalFormatError,
    read_journal,
)
from photree.common.replacement import replaced_file
from photree.foundation.gallery_metadata import find_gallery_dir
from photree.foundation.ids import CommandId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.staging import (
    REBUILDABLE,
    SetAside,
    StagingKind,
    find_set_aside,
    is_staged,
    prune_staging_dir,
    staging_dir,
)

LOG_FILE = "command.jsonl"
LOCK_FILE = "command.lock"
POINTER_FILE = "command-elsewhere.json"
DISCARDED_DIR = "discarded-commands"


# Looking at a lock takes it for an instant, so a command starting then retries
# rather than report a command that is not there.
_LOCK_ATTEMPTS = 5
_LOCK_RETRY_SECONDS = 0.02


class CommandRecord(BaseModel):
    """A command as the log holds it: what was asked, and of what."""

    model_config = ConfigDict(frozen=True)

    id: CommandId
    command: str
    """The command's name, such as ``album mv-media``."""
    params: dict[str, object]
    """Its parameters, as JSON values."""
    cwd: Path
    """Where it ran: relative paths among the parameters start there."""
    home: Path
    """The gallery, album or directory whose ``.photree/`` holds the log."""
    roots: tuple[Path, ...]
    """Every gallery or album outside one that the command changes."""
    started_at: datetime
    photree_version: str

    def is_same_request(self, other: CommandRecord) -> bool:
        """Return whether *other* asks for the same thing, from the same place."""
        return (self.command, self.params, self.cwd) == (
            other.command,
            other.params,
            other.cwd,
        )


class CommandState(StrEnum):
    """Whether the command a log holds is still going."""

    RUNNING = auto()
    UNFINISHED = auto()
    """Its process died, or its changes could not be undone."""


@dataclass(frozen=True)
class LoggedCommand:
    """The command that holds a gallery or an album."""

    record: CommandRecord
    state: CommandState
    pid: int | None = None
    """The process running it, ``None`` for an unfinished command."""


class _LockHolder(BaseModel):
    """What the lock file says of the process that holds the lock."""

    pid: int
    command: CommandRecord

    @property
    def running(self) -> LoggedCommand:
        return LoggedCommand(self.command, CommandState.RUNNING, self.pid)


@dataclass(frozen=True)
class CommandScope:
    """What a command changes: the log goes to *home*, one of *roots* or above them."""

    home: Path
    roots: tuple[Path, ...]

    @property
    def others(self) -> tuple[Path, ...]:
        """Return the roots other than the home, which get a pointer to its log."""
        return tuple(root for root in self.roots if root != self.home)


class CommandHeldError(ValueError):
    """Another command holds what this one would change."""

    def __init__(self, held: LoggedCommand) -> None:
        """Build the error from the command that holds it."""
        self.held = held
        super().__init__(f"{held.state}: {held.record.command} on {held.record.home}")


class SetAsideError(ValueError):
    """Albums or collections are hidden in the staging area of what is changed."""

    def __init__(self, found: tuple[SetAside, ...]) -> None:
        """Build the error from what was found."""
        self.found = found
        super().__init__(f"Moved aside and not put back: {len(found)}")


class LockUnavailableError(OSError):
    """The filesystem of *directory* cannot lock a file, or refused to."""

    def __init__(self, directory: Path, cause: OSError) -> None:
        """Build the error from the directory and what locking it raised."""
        self.directory = directory
        self.cause = cause
        super().__init__(f"Cannot lock {directory}: {cause}")


class UnreadableLogError(ValueError):
    """A log exists but this version of photree cannot read it."""

    def __init__(self, path: Path, written_by: str | None = None) -> None:
        """Build the error from the file, and the version that wrote it if known."""
        self.path = path
        self.written_by = written_by
        self.home = path.parent.parent
        self.running = path.name == LOCK_FILE
        """Whether the command is running, by a version that writes locks otherwise."""
        super().__init__(f"Unreadable command log: {path}")


class NoCommandError(ValueError):
    """There is no command to resume, roll back or discard in *directory*."""

    def __init__(self, directory: Path) -> None:
        """Build the error from where the command was looked for."""
        self.directory = directory
        super().__init__(f"No command in {directory}")


def new_command_id() -> CommandId:
    """Return the ID of a new command."""
    return CommandId(str(uuid.uuid7()))


def log_path(home: Path) -> Path:
    """Return the path of the command log kept in *home*."""
    return home / PHOTREE_DIR / LOG_FILE


def _lock_path(home: Path) -> Path:
    return home / PHOTREE_DIR / LOCK_FILE


def _pointer_path(root: Path) -> Path:
    return root / PHOTREE_DIR / POINTER_FILE


def resolve_scope(
    targets: Iterable[Path],
    *,
    base_dir: Path | None = None,
) -> CommandScope | None:
    """
    Return what a command on *targets* holds, ``None`` when none of them exists.

    A target in a gallery stands for the whole gallery; any other for itself.
    The log goes to the first gallery, else to *base_dir*, the directory a batch
    was given, else to the first target.
    """
    resolved = [(t, find_gallery_dir(t)) for t in targets if t.is_dir()]
    roots = tuple(
        dict.fromkeys((gallery or target).resolve() for target, gallery in resolved),
    )
    galleries = [gallery.resolve() for _, gallery in resolved if gallery is not None]
    if not roots:
        return None
    home = (
        galleries[0]
        if galleries
        else base_dir.resolve()
        if base_dir is not None and base_dir.is_dir()
        else roots[0]
    )
    return CommandScope(home=home, roots=roots)


# ---------------------------------------------------------------------------
# The lock
# ---------------------------------------------------------------------------


def _try_lock(path: Path) -> FileIO | None:
    """Lock the file at *path*, creating it; return it open, or ``None``."""
    with ExitStack() as opened:
        file = opened.enter_context(_open_unbuffered(path, os.O_RDWR | os.O_CREAT))
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        except OSError as exc:
            raise LockUnavailableError(path.parent, exc) from exc
        # The holder before deletes the file as it lets go: a lock on a deleted file
        # excludes nobody.
        if _inode(path) == os.fstat(file.fileno()).st_ino:
            opened.pop_all()
            return file
    return _try_lock(path)


def _open_unbuffered(path: Path, flags: int) -> FileIO:
    # As a file object, it closes with a `with` block, and Python warns if none does.
    mode = "r+b" if flags & os.O_RDWR else "rb"
    return os.fdopen(os.open(path, flags, 0o644), mode, buffering=0)


def _inode(path: Path) -> int | None:
    try:
        return path.stat().st_ino
    except FileNotFoundError:
        return None


@contextmanager
def _locked(home: Path, record: CommandRecord) -> Generator[bool]:
    """
    Hold *home*'s lock while the block runs; yield whether it could be taken.

    The kernel lets go of it with the process, however that ends. The file says
    that this process holds it, for *record*.
    """
    content = _LockHolder(pid=os.getpid(), command=record).model_dump_json()
    path = _lock_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = _try_lock(path)
    for _ in range(_LOCK_ATTEMPTS - 1):
        if lock is None:
            time.sleep(_LOCK_RETRY_SECONDS)
            lock = _try_lock(path)
    if lock is None:
        yield False
        return
    try:
        with lock:
            try:
                # A killed command left its file, with what it wrote.
                lock.truncate(0)
                lock.write(content.encode())
                yield True
            finally:
                path.unlink(missing_ok=True)
    finally:
        _remove_if_empty(path.parent)


def _remove_if_empty(directory: Path) -> None:
    """Remove *directory* when photree made it only for the log."""
    try:
        directory.rmdir()
    except OSError as exc:
        if exc.errno not in {errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT}:
            raise


def _lock_holder(home: Path) -> LoggedCommand | None:
    """Return the command whose process holds *home*'s lock, if any does."""
    path = _lock_path(home)
    try:
        opened = _open_unbuffered(path, os.O_RDONLY)
    except FileNotFoundError:
        return None
    with opened as file:
        try:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return _parse_holder(path, _read_holder(file.fileno())).running
        except OSError as exc:
            raise LockUnavailableError(path.parent, exc) from exc
        else:
            return None


def _read_holder(fd: int) -> bytes:
    """Read who holds the lock, giving it the instant it takes to say so."""
    for _ in range(_LOCK_ATTEMPTS):
        if content := os.pread(fd, os.fstat(fd).st_size, 0):
            return content
        time.sleep(_LOCK_RETRY_SECONDS)
    return b""


def _parse_holder(path: Path, content: bytes) -> _LockHolder:
    try:
        return _LockHolder.model_validate_json(content)
    except ValidationError as exc:
        raise UnreadableLogError(path) from exc


# ---------------------------------------------------------------------------
# Finding a command
# ---------------------------------------------------------------------------


def _load_log(home: Path) -> tuple[CommandRecord, tuple[Entry, ...]] | None:
    path = log_path(home)
    try:
        header, entries = read_journal(path)
        return CommandRecord.model_validate(header), entries
    except FileNotFoundError:
        return None
    except (JournalFormatError, ValidationError) as exc:
        raise UnreadableLogError(path, _version_that_wrote(path)) from exc


def _version_that_wrote(path: Path) -> str | None:
    """Return the version in the first line of a log that cannot be read."""
    try:
        with path.open(encoding="utf-8") as f:
            return str(json.loads(f.readline())["photree_version"])
    except ValueError, KeyError, TypeError:
        return None


def _find_at_home(home: Path) -> LoggedCommand | None:
    holder = _lock_holder(home)
    if holder is not None:
        return holder
    logged = _load_log(home)
    return (
        LoggedCommand(logged[0], CommandState.UNFINISHED)
        if logged is not None
        else None
    )


@dataclass(frozen=True)
class _Pointer:
    home: Path
    id: CommandId


def _read_pointer(root: Path) -> _Pointer | None:
    path = _pointer_path(root)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return _Pointer(Path(raw["home"]), CommandId(str(raw["id"])))
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError) as exc:
        raise UnreadableLogError(path) from exc


def _find_elsewhere(root: Path) -> LoggedCommand | None:
    """
    Return the command *root*'s pointer leads to, if it is still there.

    A pointer whose command is gone was left by one killed before its first
    change, or as it completed.
    """
    pointer = _read_pointer(root)
    found = _find_at_home(pointer.home) if pointer is not None else None
    return (
        found
        if found is not None and pointer is not None and found.record.id == pointer.id
        else None
    )


def find_command(directory: Path) -> LoggedCommand | None:
    """
    Return the command that holds *directory*, changing nothing.

    *directory* is a gallery, anything in one, or an album or a directory outside
    any. Raises :class:`UnreadableLogError` for a log it cannot read.
    """
    scope = resolve_scope([directory])
    return (
        _find_at_home(scope.home) or _find_elsewhere(scope.home)
        if scope is not None
        else None
    )


def find_command_around(directory: Path) -> LoggedCommand | None:
    """Return the command that holds *directory*, or the nearest one above it."""
    return next(
        (
            found
            for d in (directory, *directory.absolute().parents)
            if (found := find_command(d)) is not None
        ),
        None,
    )


def require_no_command(directories: Iterable[Path]) -> None:
    """
    Raise :class:`CommandHeldError` when a command holds one of *directories*.

    For what reads them in a way that a half-done change would mislead.
    """
    for directory in directories:
        found = find_command(directory)
        if found is not None:
            raise CommandHeldError(found)


def find_all_set_aside(scope: CommandScope) -> tuple[SetAside, ...]:
    """
    Return the albums and collections left in the staging areas *scope* covers.

    An album outside any gallery is renamed through its parent's.
    """
    directories = {
        scope.home,
        *scope.roots,
        *(root.parent for root in scope.roots),
    }
    return tuple(hidden for d in sorted(directories) for hidden in find_set_aside(d))


def require_nothing_set_aside(scope: CommandScope) -> None:
    """
    Raise :class:`SetAsideError` when an album or a collection is hidden there.

    Discovery skips it, so a command would take it as deleted: a refresh would
    drop it from its collections, an import would give it a new ID.
    """
    found = find_all_set_aside(scope)
    if found:
        raise SetAsideError(found)


# ---------------------------------------------------------------------------
# Holding the log
# ---------------------------------------------------------------------------


def _undo_dir_for(scope: CommandScope) -> Callable[[Path], Path]:
    """Return the function giving where what a path held is kept: in its own root."""

    def undo_dir(path: Path) -> Path:
        owners = [
            root
            for root in {scope.home, *scope.roots}
            if path.is_relative_to(root) and path != root
        ]
        return staging_dir(
            max(owners, key=lambda r: len(r.parts), default=scope.home),
            StagingKind.UNDO,
        )

    return undo_dir


def _write_pointer(root: Path, record: CommandRecord) -> None:
    path = _pointer_path(root)
    path.parent.mkdir(exist_ok=True)
    with replaced_file(path) as f:
        f.write(json.dumps({"home": str(record.home), "id": record.id}).encode())


def _drop_pointer(root: Path, command_id: CommandId) -> None:
    """Remove *root*'s pointer, when it leads to this command."""
    pointer = _read_pointer(root) if root.is_dir() else None
    if pointer is not None and pointer.id == command_id:
        _pointer_path(root).unlink()
        _remove_if_empty(root / PHOTREE_DIR)


def _claim(root: Path, record: CommandRecord) -> None:
    """
    Point *root* at *record*'s log, or raise when another command holds it.

    The lock is held only for as long as that takes: a batch can change more
    albums than a process may hold files open.
    """
    with _locked(root, record) as locked:
        # Not find_command: this process now holds the lock it looks at.
        held = (
            _unfinished_at(root) or _find_elsewhere(root)
            if locked
            else _find_at_home(root)
        )
        if held is not None and held.record.id != record.id:
            raise CommandHeldError(held)
        _write_pointer(root, record)


def _unfinished_at(home: Path) -> LoggedCommand | None:
    logged = _load_log(home)
    return LoggedCommand(logged[0], CommandState.UNFINISHED) if logged else None


@dataclass(frozen=True)
class HeldLog:
    """
    The log, held by this process for *record*.

    *resuming* says that it holds an unfinished run of the same command.
    """

    record: CommandRecord
    journal: Journal
    resuming: bool

    @property
    def _all_roots(self) -> tuple[Path, ...]:
        return tuple(dict.fromkeys((self.record.home, *self.record.roots)))

    def complete(self) -> None:
        """
        Empty the log: the command's changes are final.

        Deleting the file is the instant that makes them so. What it kept to undo
        them goes afterwards; a kill in between leaves it to the next command.
        """
        self.journal.path.unlink(missing_ok=True)
        for root in self._all_roots:
            # The command may have renamed an album, with what is kept in it.
            _purge(self.journal.location_of(root))

    def discard(self) -> tuple[Path, ...]:
        """
        Empty the log without undoing anything; return where its files went.

        The log, and what the command deleted or replaced, are kept under
        ``.photree/discarded-commands/``: they may be the only copy.
        """
        kept = tuple(_keep_undo_files(root, self.record.id) for root in self._all_roots)
        self.journal.path.replace(kept[0] / LOG_FILE)
        return tuple(d for d in kept if _remove_unless_used(d))


def _keep_undo_files(root: Path, command_id: CommandId) -> Path:
    """Move what a command deleted or replaced in *root* out of the next one's way."""
    directory = root / PHOTREE_DIR / DISCARDED_DIR / command_id
    directory.mkdir(parents=True, exist_ok=True)
    undo_dir = staging_dir(root, StagingKind.UNDO)
    if undo_dir.is_dir():
        undo_dir.rename(directory / undo_dir.name)
        prune_staging_dir(root, StagingKind.UNDO)
    return directory


def _remove_unless_used(directory: Path) -> bool:
    """Remove *directory* when it is empty; return whether it stays."""
    if next(directory.iterdir(), None) is not None:
        return True
    directory.rmdir()
    _remove_if_empty(directory.parent)
    return False


def discard_unreadable(error: UnreadableLogError) -> Path:
    """
    Put aside the file that raised *error*; return where it went.

    With it goes what the command deleted or replaced beside it. What it changed
    elsewhere is unknown.
    """
    kept = _keep_undo_files(error.home, new_command_id())
    error.path.replace(kept / error.path.name)
    return kept


def _purge(root: Path) -> None:
    """Delete what a command that is over, or was killed, no longer needs."""
    for kind in (StagingKind.UNDO, *REBUILDABLE):
        # Best effort: the command is complete, and the next one tries again.
        if staging_dir(root, kind).is_dir():
            shutil.rmtree(staging_dir(root, kind), ignore_errors=True)
            prune_staging_dir(root, kind)
    # An album may still be in there: only what is empty goes.
    prune_staging_dir(root, StagingKind.RENAMING)


@contextmanager
def hold_log(record: CommandRecord) -> Generator[HeldLog]:
    """
    Hold the log for *record* while the block runs.

    Nothing is written to it until the journal's first change. Raises
    :class:`CommandHeldError`, before the block runs, when another command holds
    one of the record's roots, except an unfinished run of the very same request:
    the block then continues it.
    """
    unfinished = _unfinished_at(record.home)
    if unfinished is not None and unfinished.record.is_same_request(record):
        # Its pointers, in the other roots, carry its ID.
        record = record.model_copy(update={"id": unfinished.record.id})
    with _locked(record.home, record) as locked:
        if not locked:
            holder = _lock_holder(record.home)
            raise CommandHeldError(
                holder or LoggedCommand(record, CommandState.RUNNING),
            )
        elsewhere = _find_elsewhere(record.home)
        if elsewhere is not None and elsewhere.record.id != record.id:
            raise CommandHeldError(elsewhere)
        logged = _load_log(record.home)
        if logged is not None and logged[0].id != record.id:
            raise CommandHeldError(
                LoggedCommand(logged[0], CommandState.UNFINISHED),
            )
        with _held(record, logged) as held:
            yield held


@contextmanager
def _held(
    record: CommandRecord,
    logged: tuple[CommandRecord, tuple[Entry, ...]] | None,
) -> Generator[HeldLog]:
    recorded, entries = logged if logged is not None else (record, ())
    # The albums of a batch may have changed since: hold both sets.
    current = recorded.model_copy(
        update={"roots": tuple(dict.fromkeys((*recorded.roots, *record.roots)))},
    )
    scope = CommandScope(home=current.home, roots=current.roots)
    journal = Journal(
        log_path(current.home),
        current.model_dump(mode="json"),
        backup_dir_for=_undo_dir_for(scope),
        is_scratch=is_staged,
        entries=entries,
    )
    if logged is None:
        for root in (current.home, *scope.others):
            _purge(root)
    try:
        # An interrupted rename may have moved some: their pointers went along.
        for root in map(journal.location_of, scope.others):
            if root.is_dir():
                _claim(root, current)
        yield HeldLog(current, journal, resuming=logged is not None)
    finally:
        if not journal.started:
            for root in scope.others:
                for place in {root, journal.location_of(root)}:
                    _drop_pointer(place, current.id)


@contextmanager
def hold_unfinished(directory: Path) -> Generator[HeldLog]:
    """
    Hold the log of the unfinished command that holds *directory*.

    Raises :class:`NoCommandError` when there is none, and
    :class:`CommandHeldError` when it is still running.
    """
    found = find_command_around(directory)
    if found is None:
        raise NoCommandError(directory)
    if found.state is CommandState.RUNNING:
        raise CommandHeldError(found)
    with hold_log(found.record) as held:
        yield held
