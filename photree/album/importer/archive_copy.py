"""
Copy an import task's files into the archive, all or nothing.

A copy that stops part-way (a full disk, Ctrl-C) must not leave some of the
task's files in the archive: the retry would find them, refuse the import as
a collision, and suggest the wrong recovery. So every file is copied into a
directory under ``.photree/`` first, on the album's filesystem, then renamed
into place, which is quick and does not fail for want of space.
"""

import shutil
from collections.abc import Sequence
from pathlib import Path

from photree.common.filechanges import creating, delete_path, make_dirs, rename_path
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.staging import IMPORT_IN_PROGRESS_DIR

# Beside the copies, which are under the archive dirs' own names (ios-*, std-*).
_REPLACED_DIR = "replaced"


def _in_progress_dir(album_dir: Path) -> Path:
    return album_dir / PHOTREE_DIR / IMPORT_IN_PROGRESS_DIR


def find_interrupted_import(album_dir: Path) -> Path | None:
    """
    Return the in-progress dir an import killed while copying left, if any.

    Only copies the import made are there, so it is safe to delete, and the
    next import of the album deletes it (:func:`clear_interrupted_import`).
    """
    in_progress = _in_progress_dir(album_dir)
    return in_progress if in_progress.is_dir() else None


def _copy_to_in_progress(
    album_dir: Path,
    src: Path,
    dst_dir: Path,
) -> tuple[Path, Path]:
    """Copy *src* beside its peers in the in-progress dir; return (copy, final)."""
    tmp_dir = _in_progress_dir(album_dir) / dst_dir.relative_to(album_dir)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copy(src, tmp_dir / src.name)), dst_dir / src.name


def _move_into_place(staged: Sequence[tuple[Path, Path]]) -> None:
    """
    Rename every copy to its final path; on failure, remove those already moved.

    A copy no longer in the in-progress dir is one this call moved: the
    caller's collision check guarantees no final path existed before.
    """
    try:
        for tmp, final in staged:
            make_dirs(final.parent)
            with creating(final):
                tmp.rename(final)
    except BaseException:
        for tmp, final in staged:
            if not tmp.exists():
                final.unlink(missing_ok=True)
        raise


def _move(path: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    rename_path(path, target)


def _swap_into_place(
    album_dir: Path,
    staged: Sequence[tuple[Path, Path]],
    replacing: Sequence[Path],
) -> None:
    """Move *replacing* aside, then *staged* into place; on failure, move it back."""
    aside = _in_progress_dir(album_dir) / _REPLACED_DIR
    moves = [(path, aside / path.relative_to(album_dir)) for path in replacing]
    try:
        for path, backup in moves:
            _move(path, backup)
        _move_into_place(staged)
    except BaseException:
        for path, backup in moves:
            if backup.exists():
                rename_path(backup, path)
        raise
    for _, backup in moves:
        delete_path(backup)


def clear_interrupted_import(album_dir: Path) -> None:
    """
    Remove what an import killed outright left in *album_dir*'s in-progress dir.

    Only copies the import made itself are there, and the edits it was
    replacing, whose new versions are still staged: the staged files are
    consumed once they are in the archive. The
    import commands call it before validating, since an import refused by
    validation never reaches :func:`copy_into_archive`, which clears it too.
    """
    shutil.rmtree(_in_progress_dir(album_dir), ignore_errors=True)


def copy_into_archive(
    album_dir: Path,
    copies: Sequence[tuple[Path, Path]],
    *,
    replacing: Sequence[Path] = (),
) -> None:
    """
    Copy each ``(source file, archive dir)`` of *copies*, all or nothing.

    The archive dirs must lie under *album_dir*, and must not hold any of the
    files yet (the importers' collision checks), but for those in *replacing*,
    the archived files the copies take the place of, which are removed. Leaves
    the archive as it was when any copy fails, and removes what a run killed
    outright left in the in-progress dir the next time it is called.
    """
    clear_interrupted_import(album_dir)
    try:
        _swap_into_place(
            album_dir,
            [
                _copy_to_in_progress(album_dir, src, dst)
                # A pair listed twice would find its copy already moved.
                for src, dst in dict.fromkeys(copies)
            ],
            replacing,
        )
    finally:
        clear_interrupted_import(album_dir)
