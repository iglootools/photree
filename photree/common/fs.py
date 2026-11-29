"""Generic file utilities (not photree-specific)."""

import shutil
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path


def display_path(path: Path, cwd: Path) -> Path:
    """Return *path* relative to *cwd* when possible, otherwise unchanged."""
    return path.relative_to(cwd) if path.is_relative_to(cwd) else path


_TEMP_SUFFIX = ".tmp"


def temp_path(path: Path) -> Path:
    """
    Return the hidden file beside *path* that a replacement of it is written to.

    Writing the new content there, then renaming it over *path*, leaves the
    old file whole when the write is interrupted.
    """
    return path.with_name(f".{path.name}{_TEMP_SUFFIX}")


def find_temp_files(directory: Path) -> tuple[Path, ...]:
    """
    Return the temporary files in *directory*, which only a killed write leaves.

    Matches every ``*.tmp`` file, hidden or not, so it covers both
    :func:`temp_path` and writers that name their temporary file
    ``<name>.tmp``. A missing *directory* has none.
    """
    return (
        tuple(
            sorted(
                f
                for f in directory.iterdir()
                if f.name.endswith(_TEMP_SUFFIX) and f.is_file()
            ),
        )
        if directory.is_dir()
        else ()
    )


def list_files(directory: Path) -> list[str]:
    """
    Return regular filenames in *directory*, excluding dotfiles (e.g. .DS_Store).

    Returns an empty list when *directory* does not exist.
    """
    if not directory.is_dir():
        return []
    return sorted(
        f.name
        for f in directory.iterdir()
        if not f.name.startswith(".") and f.is_file()
    )


def list_dirs(directory: Path) -> list[str]:
    """
    Return subdirectory names in *directory*, excluding dotdirs (e.g. .photree).

    Returns an empty list when *directory* does not exist.
    """
    if not directory.is_dir():
        return []
    return sorted(
        f.name for f in directory.iterdir() if not f.name.startswith(".") and f.is_dir()
    )


def file_ext(filename: str) -> str:
    """Return the lowercased file extension (e.g. ``".heic"``)."""
    return Path(filename).suffix.lower()


def count_unique_media_numbers(directory: Path, extensions: frozenset[str]) -> int:
    """Count unique image numbers among media files in *directory*."""
    return len(
        {
            "".join(c for c in f if c.isdigit())
            for f in list_files(directory)
            if Path(f).suffix.lower() in extensions
        },
    )


def _visible_subdirs(directory: Path) -> Iterator[Path]:
    """Yield visible (non-dot) subdirectories of *directory*, sorted by name."""
    return (
        child
        for child in sorted(directory.iterdir())
        if child.is_dir() and not child.name.startswith(".")
    )


def matching_subdirectories(
    base_dir: Path,
    predicate: Callable[[Path], bool],
) -> list[Path]:
    """
    Recursively collect subdirectories of *base_dir* that satisfy *predicate*.

    When a directory matches, it is collected and its subtree is not descended
    into. *base_dir* itself is never returned. Returns an empty list when
    *base_dir* does not exist.
    """

    def walk(directory: Path) -> Iterator[Path]:
        if predicate(directory):
            yield directory
        else:
            for child in _visible_subdirs(directory):
                yield from walk(child)

    return (
        [match for child in _visible_subdirs(base_dir) for match in walk(child)]
        if base_dir.is_dir()
        else []
    )


def partition_subdirectories(
    base_dir: Path,
    predicate: Callable[[Path], bool],
) -> tuple[list[Path], list[Path]]:
    """
    Recursively partition subdirectories of *base_dir* into matched and skipped.

    Walks the tree like :func:`matching_subdirectories`: when a directory
    matches *predicate*, it is collected and its subtree is not descended
    into. Non-matching directories that are traversed (every level above
    a match, plus non-matching leaves) are collected as *skipped*.

    *base_dir* itself is never returned in either list. Returns
    ``([], [])`` when *base_dir* does not exist.
    """

    def walk(directory: Path) -> tuple[list[Path], list[Path]]:
        if predicate(directory):
            return ([directory], [])
        else:
            matched, skipped = _merge_partitions(
                walk(child) for child in _visible_subdirs(directory)
            )
            return (matched, [directory, *skipped])

    return (
        _merge_partitions(walk(child) for child in _visible_subdirs(base_dir))
        if base_dir.is_dir()
        else ([], [])
    )


def _merge_partitions(
    parts: Iterable[tuple[list[Path], list[Path]]],
) -> tuple[list[Path], list[Path]]:
    """Concatenate ``(matched, skipped)`` pairs, preserving walk order."""
    pairs = list(parts)
    return (
        [p for matched, _ in pairs for p in matched],
        [p for _, skipped in pairs for p in skipped],
    )


def move_files(
    src_dir: Path,
    dst_dir: Path,
    filenames: list[str],
    *,
    dry_run: bool,
) -> None:
    """Move *filenames* from *src_dir* to *dst_dir*, creating *dst_dir* if needed."""
    if not filenames:
        return
    if not dry_run:
        dst_dir.mkdir(parents=True, exist_ok=True)
    for f in filenames:
        if not dry_run:
            shutil.move(str(src_dir / f), str(dst_dir / f))


class FileDeletionError(OSError):
    """
    Deleting one of several files failed, after the files before it were deleted.

    Carries the *directory*, the files already *deleted*, the one that
    *failed*, and those never attempted (*remaining*), so the caller can report
    the partial state. The original error is the ``__cause__``.
    """

    def __init__(
        self,
        directory: Path,
        *,
        deleted: tuple[str, ...],
        failed: str,
        remaining: tuple[str, ...],
        reason: str,
    ) -> None:
        """Build the error from where the deletion stopped and why."""
        self.directory = directory
        self.deleted = deleted
        self.failed = failed
        self.remaining = remaining
        self.reason = reason
        super().__init__(
            f"Could not delete {failed} from {directory} ({reason}) after deleting "
            f"{len(deleted)} file(s) there: {', '.join(deleted) or 'none'}",
        )


def delete_files(
    directory: Path,
    filenames: list[str],
    *,
    dry_run: bool,
) -> int:
    """
    Delete *filenames* from *directory*. Returns the number of files deleted.

    Stops at the first file that cannot be deleted, raising
    :class:`FileDeletionError` with the files already deleted.
    """
    if not dry_run:
        for index, f in enumerate(filenames):
            try:
                (directory / f).unlink()
            except OSError as exc:
                raise FileDeletionError(
                    directory,
                    deleted=tuple(filenames[:index]),
                    failed=f,
                    remaining=tuple(filenames[index + 1 :]),
                    reason=exc.strerror or str(exc),
                ) from exc
    return len(filenames)
