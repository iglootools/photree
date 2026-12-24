"""
A journal of the changes a command makes, from which they can be undone.

Each change is written to the journal before it is made, and whatever it
removes or overwrites is kept aside until the command completes. A command
that fails, or whose process died, can then be undone from the journal alone.
The design is in docs/internals.md, "The command log".

:mod:`photree.common.filechanges` changes files through the journal of the
command in progress, found through a context variable: a write that had to be
handed the journal, and was not, would silently be missing from the rollback.
"""

import errno
import json
import os
import shutil
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import cast

from photree.common.fs import temp_path
from photree.common.replacement import replace_dir


@dataclass(frozen=True)
class Moved:
    """A file or directory renamed from *src* to *dst*, on one filesystem."""

    src: Path
    dst: Path


@dataclass(frozen=True)
class Replaced:
    """A file or directory deleted or replaced, whose old content is *backup*."""

    path: Path
    backup: Path


@dataclass(frozen=True)
class Rewritten:
    """A file rewritten in place, keeping its inode; *backup* is a copy of it."""

    path: Path
    backup: Path


@dataclass(frozen=True)
class Created:
    """A file that did not exist before."""

    path: Path


@dataclass(frozen=True)
class MadeDir:
    """A directory that did not exist before, undone only when left empty."""

    path: Path


@dataclass(frozen=True)
class RemovedDir:
    """An empty directory removed."""

    path: Path


@dataclass(frozen=True)
class ItemDone:
    """An item of a batch completed: resuming the command does not redo it."""

    item: str


type Change = Moved | Replaced | Rewritten | Created | MadeDir | RemovedDir
type Entry = Change | ItemDone

_ENTRY_TYPES: dict[str, type[Entry]] = {
    "moved": Moved,
    "replaced": Replaced,
    "rewritten": Rewritten,
    "created": Created,
    "made-dir": MadeDir,
    "removed-dir": RemovedDir,
    "item-done": ItemDone,
}
_TYPE_NAMES = {cls: name for name, cls in _ENTRY_TYPES.items()}
_UNDONE = "undone"


class JournalFormatError(ValueError):
    """A journal holds a line this version of photree cannot read."""

    def __init__(self, path: Path, line_number: int) -> None:
        """Build the error from the journal and the line, counted from 1."""
        self.path = path
        self.line_number = line_number
        super().__init__(f"{path}: line {line_number} cannot be read")


class UndoError(OSError):
    """Undoing a command's changes stopped at *change*; those before it remain."""

    def __init__(self, change: Change, cause: OSError) -> None:
        """Build the error from the change that could not be undone and why."""
        self.change = change
        self.cause = cause
        super().__init__(f"Could not undo {change}: {cause}")


def _dump_entry(entry: Entry) -> str:
    return json.dumps(
        {"type": _TYPE_NAMES[type(entry)]}
        | {name: str(value) for name, value in asdict(entry).items()},
    )


def _load_entry(raw: dict[str, object]) -> Entry:
    cls = _ENTRY_TYPES[str(raw["type"])]
    values = {f.name: str(raw[f.name]) for f in fields(cls)}
    if cls is ItemDone:
        return ItemDone(**values)
    paths = {name: Path(value) for name, value in values.items()}
    build = cast("Callable[..., Entry]", cls)
    return build(**paths)


def read_journal(path: Path) -> tuple[dict[str, object], tuple[Entry, ...]]:
    """
    Return the header of the journal at *path*, and the changes still in place.

    A last line without its newline is a write a kill cut short: the change it
    announced was not made, so it is left out. Raises
    :class:`JournalFormatError` for any other line that cannot be read, and
    :class:`FileNotFoundError` when there is no journal.
    """
    lines = path.read_text(encoding="utf-8").split("\n")[:-1]
    header: dict[str, object] = {}
    entries: list[Entry] = []
    for number, line in enumerate(lines, start=1):
        try:
            raw = json.loads(line)
            if number == 1:
                header = dict(raw)
            else:
                entries = (
                    entries[: int(raw["to"])]
                    if raw["type"] == _UNDONE
                    else [*entries, _load_entry(raw)]
                )
        except (ValueError, KeyError, TypeError) as exc:
            raise JournalFormatError(path, number) from exc
    if not header:
        raise JournalFormatError(path, 1)
    return header, tuple(entries)


def _exists(path: Path) -> bool:
    return os.path.lexists(path)


def _undo_move(src: Path, dst: Path) -> None:
    # On a case-insensitive filesystem, a rename that only changes the case
    # leaves both names resolving to the one file.
    if _exists(dst):
        if _exists(src) and not src.samefile(dst):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(src))
        src.parent.mkdir(parents=True, exist_ok=True)
        dst.rename(src)


def _restore(backup: Path, path: Path) -> None:
    if backup.lstat().st_dev != path.parent.stat().st_dev:
        near = temp_path(path)
        shutil.copy2(backup, near)
        near.replace(path)
        backup.unlink()
    elif backup.is_dir() and not backup.is_symlink():
        replace_dir(backup, path)
    else:
        backup.replace(path)


def _undo_change(change: Change) -> None:
    """
    Undo *change*; do nothing when it was never made, or is undone already.

    A kill can fall between the journal's line and the change, or during an
    earlier undo, so the filesystem says what is left to do.
    """
    match change:
        case Moved(src=src, dst=dst):
            _undo_move(src, dst)
        case Replaced(path=path, backup=backup):
            if _exists(backup):
                path.parent.mkdir(parents=True, exist_ok=True)
                _restore(backup, path)
        case Rewritten(path=path, backup=backup):
            if _exists(backup):
                shutil.copy2(backup, path)
                backup.unlink()
        case Created(path=path):
            path.unlink(missing_ok=True)
        case MadeDir(path=path):
            if path.is_dir() and next(path.iterdir(), None) is None:
                path.rmdir()
        case RemovedDir(path=path):
            path.mkdir(parents=True, exist_ok=True)


class Journal:
    """
    The journal of one command, at *path*, whose first line is *header*.

    The file is created with the first change, so a command that refuses or
    has nothing to do leaves none. *backup_dir_for* gives the directory that
    keeps what the change to a path removes: one on that path's filesystem.
    Nothing under a directory *is_scratch* accepts is recorded: what is built out
    of sight changes nothing until it is moved into place.
    """

    def __init__(
        self,
        path: Path,
        header: dict[str, object],
        *,
        backup_dir_for: Callable[[Path], Path],
        is_scratch: Callable[[Path], bool] = lambda _path: False,
        entries: Sequence[Entry] = (),
    ) -> None:
        """Build a new journal, or with *entries* one continued from *path*."""
        self.path = path
        self._header = header
        self._backup_dir_for = backup_dir_for
        self.is_scratch = is_scratch
        self._entries = list(entries)
        self._resumed_items = frozenset(
            e.item for e in entries if isinstance(e, ItemDone)
        )
        self._backups = len(self._entries)
        self.undo_failure: UndoError | None = None
        """Why the last undo stopped, leaving the command's changes in place."""

    @property
    def started(self) -> bool:
        """Return whether a change was announced: the file exists."""
        return self.path.exists()

    @property
    def position(self) -> int:
        """Return how many entries the journal holds."""
        return len(self._entries)

    @property
    def changes(self) -> tuple[Change, ...]:
        """Return the changes in place, in the order they were made."""
        return tuple(e for e in self._entries if not isinstance(e, ItemDone))

    @property
    def resumed_items(self) -> frozenset[str]:
        """Return the items the interrupted run being resumed had completed."""
        return self._resumed_items

    @property
    def last_item_position(self) -> int:
        """Return where the item in progress starts."""
        return max(
            (i for i, e in enumerate(self._entries, 1) if isinstance(e, ItemDone)),
            default=0,
        )

    def location_of(self, path: Path) -> Path:
        """Return where the changes in place left what was at *path*."""
        for entry in self._entries:
            if isinstance(entry, Moved) and path.is_relative_to(entry.src):
                path = entry.dst / path.relative_to(entry.src)
        return path

    def records(self, *paths: Path) -> bool:
        """
        Return whether a change to one of *paths* has to be undone with the rest.

        Not when all of them are scratch files, unless what is there was moved
        aside from a place that is not.
        """
        return not paths or any(
            not self.is_scratch(path) or self._was_moved_to(path.absolute())
            for path in paths
        )

    def _was_moved_to(self, path: Path) -> bool:
        return any(
            isinstance(e, Moved)
            and path.is_relative_to(e.dst)
            and not self.is_scratch(e.src)
            for e in self._entries
        )

    def start(self) -> None:
        """Create the file, unless it exists: something is about to change."""
        if not self.started:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = temp_path(self.path)
            _write_line(tmp_path, json.dumps(self._header), mode="w")
            tmp_path.replace(self.path)

    def announce(self, *entries: Entry) -> None:
        """Write *entries* to the journal, before the changes they describe."""
        self.start()
        _write_line(self.path, "\n".join(_dump_entry(e) for e in entries))
        self._entries.extend(entries)

    def backup_path(self, path: Path) -> Path:
        """Return a free path to keep *path*'s content at."""
        directory = self._backup_dir_for(path)
        while True:
            self._backups += 1
            backup = directory / str(self._backups) / path.name
            if not backup.parent.exists():
                backup.parent.mkdir(parents=True)
                return backup

    def undo_to(self, position: int) -> None:
        """
        Undo every change after *position*, the last one first.

        Raises :class:`UndoError` at the first that cannot be undone, which
        stays in the journal with those before it. Each is recorded as undone
        before the next one is: an undo killed partway then continues, since
        starting over would undo what it had restored.
        """
        while len(self._entries) > position:
            entry = self._entries[-1]
            if not isinstance(entry, ItemDone):
                try:
                    _undo_change(entry)
                except OSError as exc:
                    self.undo_failure = UndoError(entry, exc)
                    raise self.undo_failure from exc
            self._entries.pop()
            self._record_undone()
        self.undo_failure = None

    def _record_undone(self) -> None:
        if self.started:
            _write_line(
                self.path,
                json.dumps({"type": _UNDONE, "to": len(self._entries)}),
            )


def _write_line(path: Path, text: str, *, mode: str = "a") -> None:
    with path.open(mode, encoding="utf-8") as f:
        f.write(f"{text}\n")
        f.flush()
        os.fsync(f.fileno())


_ACTIVE: ContextVar[Journal | None] = ContextVar("photree_journal", default=None)


def active_journal(*paths: Path) -> Journal | None:
    """
    Return the journal that a change to *paths* goes to, ``None`` for no journal.

    That is when no command is in progress, or when all of them are being built
    out of sight.
    """
    journal = _ACTIVE.get()
    return journal if journal is not None and journal.records(*paths) else None


@contextmanager
def journaling(journal: Journal) -> Generator[None]:
    """Record the changes the block makes in *journal*."""
    token = _ACTIVE.set(journal)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


@contextmanager
def undone_on_failure() -> Generator[None]:
    """
    Undo what the block changed when it raises, then re-raise.

    For an item that fails while the command goes on, so that a failed item is
    one that did not change. An undo that fails is kept in the journal's
    :attr:`Journal.undo_failure`, and the command stays unfinished.
    """
    journal = _ACTIVE.get()
    start = journal.position if journal is not None else 0
    try:
        yield
    except BaseException:
        if journal is not None:
            _undo_quietly(journal, start)
        raise


def _undo_quietly(journal: Journal, position: int) -> None:
    """Undo to *position*; a failure stays in the journal, not over the first error."""
    try:
        journal.undo_to(position)
    except UndoError:
        return


def item_done(item: str) -> None:
    """Record that *item* of the command's batch is complete."""
    journal = _ACTIVE.get()
    if journal is not None and journal.started:
        journal.announce(ItemDone(item))


def is_item_done(item: str) -> bool:
    """Return whether the interrupted run being resumed had completed *item*."""
    return item in resumed_items()


def resumed_items() -> frozenset[str]:
    """Return the items that the interrupted run being resumed had completed."""
    journal = _ACTIVE.get()
    return journal.resumed_items if journal is not None else frozenset()
