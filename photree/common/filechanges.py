"""
Change files so that the command in progress can undo it.

Each function writes what it is about to do to the command's journal
(:mod:`photree.common.journal`), keeps what the change removes, then makes the
change. With no command in progress, it only makes the change. Every change to a
file of a gallery, an album or a collection goes through these: one made
directly is missing from the rollback. docs/guidelines/changing-files.md says
which to use.
"""

import ctypes
import errno
import os
import shutil
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

from photree.common.fs import temp_path
from photree.common.journal import (
    Created,
    MadeDir,
    Moved,
    RemovedDir,
    Replaced,
    Rewritten,
    active_journal,
)


def derived_change(path: Path) -> None:
    """
    Record that derived data at *path* is about to change.

    There is nothing to keep, since a refresh rebuilds it, but a command killed
    now has to be seen as unfinished.
    """
    journal = active_journal(path)
    if journal is not None:
        journal.start()


def make_dirs(directory: Path) -> None:
    """Create *directory* and its missing parents."""
    journal = active_journal(directory)
    if journal is not None:
        target = directory.absolute()
        missing = [d for d in (target, *target.parents) if not d.exists()]
        if missing:
            journal.announce(*(MadeDir(d) for d in reversed(missing)))
    directory.mkdir(parents=True, exist_ok=True)


def remove_empty_dir(directory: Path) -> None:
    """Remove *directory*, which must be empty."""
    journal = active_journal(directory)
    if journal is not None:
        journal.announce(RemovedDir(directory.absolute()))
    directory.rmdir()


def rename_path(src: Path, dst: Path) -> None:
    """
    Rename the file or directory *src* to *dst*, on one filesystem.

    Raises :class:`FileExistsError` when *dst* exists, and :class:`OSError`
    (``EXDEV``) across two filesystems, with nothing moved.
    """
    # A rename that only changes the case finds itself at *dst* on a
    # case-insensitive filesystem.
    if os.path.lexists(dst) and not (src.exists() and src.samefile(dst)):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(dst))
    journal = active_journal(src, dst)
    if journal is not None:
        journal.announce(Moved(src.absolute(), dst.absolute()))
    src.rename(dst)


def move_file(src: Path, dst: Path) -> None:
    """Move the file *src* to *dst*, which must not exist, across filesystems too."""
    if src.lstat().st_dev == dst.parent.stat().st_dev:
        rename_path(src, dst)
    else:
        copy = temp_path(dst)
        with creating(copy):
            shutil.copy2(src, copy)
        rename_path(copy, dst)
        delete_path(src)


def delete_path(path: Path, *, missing_ok: bool = False) -> None:
    """
    Delete the file or directory at *path*.

    A command in progress keeps it aside until it completes. Raises
    :class:`FileNotFoundError` when it is missing, unless *missing_ok*.
    """
    if not os.path.lexists(path):
        path.unlink(missing_ok=missing_ok)
        return
    is_dir = path.is_dir() and not path.is_symlink()
    journal = active_journal(path)
    if journal is not None:
        target = path.absolute()
        backup = journal.backup_path(target)
        if target.lstat().st_dev == backup.parent.stat().st_dev:
            journal.announce(Replaced(target, backup))
            path.rename(backup)
            return
        # An archive directory linked to another volume. A copy takes time, so
        # it is announced once whole.
        _keep(target, backup, link=False)
        journal.announce(Replaced(target, backup))
    if is_dir:
        shutil.rmtree(path)
    else:
        path.unlink()


@contextmanager
def creating(path: Path) -> Generator[None]:
    """Record that the block creates the file *path*, before it does."""
    journal = active_journal(path)
    if journal is not None:
        journal.announce(Created(path.absolute()))
    yield


@contextmanager
def replacing(path: Path) -> Generator[None]:
    """
    Keep *path*'s content while the block puts another in its place.

    The block renames a file over it, or exchanges a directory with it. When
    *path* does not exist, the block creates it.
    """
    journal = active_journal(path)
    if journal is not None:
        target = path.absolute()
        if os.path.lexists(target):
            backup = journal.backup_path(target)
            _keep(target, backup, link=True)
            journal.announce(Replaced(target, backup))
        else:
            journal.announce(Created(target))
    yield


def rewriting(paths: Sequence[Path]) -> None:
    """
    Keep a copy of *paths*, about to be rewritten in place.

    The copy shares its blocks with the original where the filesystem can
    (APFS), and takes as much room again elsewhere.
    """
    for path in paths:
        journal = active_journal(path)
        if journal is not None:
            target = path.absolute()
            backup = journal.backup_path(target)
            _keep(target, backup, link=False)
            journal.announce(Rewritten(target, backup))


def _keep(path: Path, backup: Path, *, link: bool) -> None:
    """Keep *path*'s content at *backup*, whole or not at all: it is announced after."""
    if path.is_dir() and not path.is_symlink():
        shutil.copytree(
            path,
            backup,
            symlinks=True,
            copy_function=_link_or_copy if link else shutil.copy2,
        )
    elif link:
        _link_or_copy(path, backup)
    elif not _cloned(path, backup):
        shutil.copy2(path, backup)


def _link_or_copy(src: Path | str, dst: Path | str) -> None:
    try:
        os.link(src, dst, follow_symlinks=False)
    except OSError:
        shutil.copy2(src, dst, follow_symlinks=False)


def _cloned(path: Path, copy: Path, *, platform: str = sys.platform) -> bool:
    """Clone *path* to *copy* where the filesystem can; return whether it did."""
    if platform != "darwin":
        return False
    failed = ctypes.CDLL(None).clonefile(os.fsencode(path), os.fsencode(copy), 0)
    return not failed


def move_files(
    src_dir: Path,
    dst_dir: Path,
    filenames: list[str],
) -> None:
    """Move *filenames* from *src_dir* to *dst_dir*, creating *dst_dir* if needed."""
    if not filenames:
        return
    make_dirs(dst_dir)
    for f in filenames:
        move_file(src_dir / f, dst_dir / f)


class FileDeletionError(OSError):
    """
    Deleting one of several files, *failed* in *directory*, failed with *cause*.

    The files before it were deleted. In a command, they are put back.
    """

    def __init__(self, directory: Path, failed: str, cause: OSError) -> None:
        """Build the error from where the deletion stopped and why."""
        self.directory = directory
        self.failed = failed
        self.cause = cause
        super().__init__(f"Could not delete {failed} from {directory}: {cause}")


def delete_files(directory: Path, filenames: list[str]) -> int:
    """
    Delete *filenames* from *directory*. Returns the number of files deleted.

    Stops at the first file that cannot be deleted, raising
    :class:`FileDeletionError`.
    """
    for f in filenames:
        try:
            delete_path(directory / f)
        except OSError as exc:
            raise FileDeletionError(directory, f, exc) from exc
    return len(filenames)
