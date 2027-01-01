"""
Rebuild browsable directories from orig/edited archive sources.

The browsable directories contain the "best" version of each media file:
- If an edited version exists, use it
- Otherwise, use the original

This is the same logic used during import (see importer.image_capture),
extracted here so it can be reused by fix commands.
"""

import errno
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from photree.album.store.file_matching import dedup_media_dict
from photree.album.store.media_source import KeyFn
from photree.common.fs import list_files
from photree.common.progress import FileEnd
from photree.foundation.linking import LinkMode


def compute_browsable_files(
    orig_dir: Path,
    edit_dir: Path,
    media_extensions: frozenset[str],
    key_fn: KeyFn,
) -> list[tuple[str, Path]]:
    """
    Compute which files should populate a browsable dir: (filename, source_dir) pairs.

    For each media key in orig, picks the edited version if available,
    otherwise the original.
    """
    orig_files = list_files(orig_dir)
    edit_files = list_files(edit_dir)

    orig_by_key = dedup_media_dict(orig_files, media_extensions, key_fn)
    edit_by_key = dedup_media_dict(edit_files, media_extensions, key_fn)

    return sorted(
        [
            *(
                (edit_by_key[key], edit_dir)
                for key in orig_by_key
                if key in edit_by_key
            ),
            *(
                (orig_name, orig_dir)
                for key, orig_name in orig_by_key.items()
                if key not in edit_by_key
            ),
        ],
        key=lambda pair: pair[0],
    )


class CrossDeviceHardlinkError(OSError):
    """A hardlink was asked for between two filesystems, which cannot hold one."""

    def __init__(self, src: Path, dst: Path) -> None:
        """Build the error from the file and the link that could not be made."""
        self.src = src
        self.dst = dst
        super().__init__(f"cannot hardlink across filesystems: {src} → {dst}")


def place_file(
    src: Path,
    dst: Path,
    link_mode: LinkMode,
    *,
    link_dir: Path | None = None,
) -> None:
    """
    Create *dst* from *src* as a copy, hardlink or relative symlink.

    A symlink is relative to *link_dir*, the directory it is read from once in
    place, by default *dst*'s own: a directory built elsewhere and then moved
    would otherwise hold broken links.

    Raises :class:`CrossDeviceHardlinkError` when a hardlink is asked for
    across filesystems; other OS errors propagate unchanged.
    """
    match link_mode:
        case LinkMode.COPY:
            shutil.copy(src, dst)
        case LinkMode.HARDLINK:
            try:
                os.link(src, dst)
            except OSError as exc:
                if exc.errno == errno.EXDEV:
                    raise CrossDeviceHardlinkError(src, dst) from exc
                raise
        case LinkMode.SYMLINK:
            rel_src = os.path.relpath(src, link_dir or dst.parent)
            Path(dst).symlink_to(rel_src)


@dataclass(frozen=True)
class RefreshBrowsableDirResult:
    """The outcome of one browsable directory refresh."""

    copied: int


def refresh_browsable_dir(
    orig_dir: Path,
    edit_dir: Path,
    browsable_dir: Path,
    *,
    media_extensions: frozenset[str],
    key_fn: KeyFn,
    link_mode: LinkMode = LinkMode.HARDLINK,
    link_dir: Path | None = None,
    on_file_start: Callable[[str], None] | None = None,
    on_file_end: FileEnd | None = None,
) -> RefreshBrowsableDirResult:
    """
    Rebuild the browsable directory from the archive.

    The directory is cleared even when the archive is empty or missing, so files of
    deleted media do not survive the refresh. *link_dir* is where the directory
    ends up when it is built elsewhere (see :func:`place_file`).
    """
    files_to_copy = compute_browsable_files(
        orig_dir,
        edit_dir,
        media_extensions,
        key_fn,
    )

    _clear_browsable_dir(browsable_dir, create=bool(files_to_copy))

    for filename, source_dir in files_to_copy:
        if on_file_start:
            on_file_start(filename)

        place_file(
            source_dir / filename,
            browsable_dir / filename,
            link_mode,
            link_dir=link_dir,
        )

        if on_file_end:
            on_file_end(filename, success=True)

    return RefreshBrowsableDirResult(copied=len(files_to_copy))


def _clear_browsable_dir(browsable_dir: Path, *, create: bool) -> None:
    """
    Remove every entry of *browsable_dir*; create it when *create* is set.

    An empty archive leaves an existing browsable dir empty rather than
    creating one that never existed.
    """
    if browsable_dir.is_dir():
        for f in browsable_dir.iterdir():
            f.unlink()
    if create:
        browsable_dir.mkdir(parents=True, exist_ok=True)
