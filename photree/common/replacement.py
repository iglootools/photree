"""
Replace a file or a directory in one step, so a reader never sees it half written.

The new content is built somewhere hidden on the same filesystem, then takes
the name of the old. Why, and where it cannot be done:
"Keep reads working during a write" in docs/internals.md.
"""

import ctypes
import errno
import os
import shutil
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from photree.common.fs import temp_path

type ExchangeFn = Callable[[Path, Path], bool]
"""Exchange two paths atomically, returning whether the platform could."""

# RENAME_SWAP in macOS's <sys/stdio.h>, and RENAME_EXCHANGE in Linux's
# <linux/fs.h>: the same value by coincidence.
_EXCHANGE_FLAG = 2
_AT_FDCWD = -100

# What the call fails with when the filesystem (exFAT, some network shares) or
# the kernel cannot exchange two paths.
_UNSUPPORTED = frozenset(
    {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL, errno.ENOSYS},
)


@contextmanager
def replaced_file(path: Path) -> Generator[IO[bytes]]:
    """
    Yield a file to write *path*'s new content to, renamed over *path* at the end.

    The content is flushed to disk before the rename, so a kill or a crash
    leaves either the old file or the new one, whole. When the block raises,
    *path* is left as it was.
    """
    tmp_path = temp_path(path)
    try:
        with tmp_path.open("wb") as f:
            yield f
            f.flush()
            os.fsync(f.fileno())
        tmp_path.replace(path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


# Called through ctypes, as the one library doing it (atomicswap) also is: it would
# save a few lines, and does not import on every platform photree runs on.
def exchange_paths(a: Path, b: Path, *, platform: str = sys.platform) -> bool:
    """
    Exchange what *a* and *b* name, atomically; both must exist.

    Returns ``False``, with nothing changed, where the platform or the
    filesystem cannot. Raises :class:`OSError` for any other failure.
    """
    libc = ctypes.CDLL(None, use_errno=True)
    names = (os.fsencode(a), os.fsencode(b))
    match platform:
        case "darwin" if hasattr(libc, "renamex_np"):
            failed = libc.renamex_np(*names, ctypes.c_uint(_EXCHANGE_FLAG))
        case "linux" if hasattr(libc, "renameat2"):
            failed = libc.renameat2(
                _AT_FDCWD,
                names[0],
                _AT_FDCWD,
                names[1],
                ctypes.c_uint(_EXCHANGE_FLAG),
            )
        case _:
            return False
    if not failed:
        return True
    code = ctypes.get_errno()
    if code in _UNSUPPORTED:
        return False
    raise OSError(code, os.strerror(code), str(a), None, str(b))


def read_whole[T](
    directory: Path,
    read: Callable[[], T],
    *,
    attempts: int = 3,
) -> T:
    """
    Return what *read* reads from several files of *directory*, all of one version.

    Each file is opened by its path, so a *directory* replaced meanwhile gives
    some of the old files and some of the new, or fails to find one: *read* then
    runs again, up to *attempts* times in all.
    """
    for _ in range(attempts - 1):
        before = _inode(directory)
        try:
            result = read()
        except Exception:
            if _inode(directory) == before:
                raise
        else:
            if _inode(directory) == before:
                return result
    return read()


def _inode(path: Path) -> int | None:
    try:
        return path.stat().st_ino
    except FileNotFoundError:
        return None


def replace_dir(
    new: Path,
    live: Path,
    *,
    exchange: ExchangeFn = exchange_paths,
) -> None:
    """
    Put the directory *new* in place of *live*, then delete the old content.

    Both are on one filesystem. A reader of *live* finds the old directory or
    the new one, whole, except where the filesystem cannot exchange two paths:
    *live* is then missing between two renames, and moves back if the second
    fails.
    """
    if not live.exists():
        new.rename(live)
    elif exchange(new, live):
        shutil.rmtree(new)
    else:
        aside = new.with_name(f"{new.name}.old")
        live.rename(aside)
        try:
            new.rename(live)
        except BaseException:
            aside.rename(live)
            raise
        shutil.rmtree(aside)
