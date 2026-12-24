"""The plan and result of the fixes that only delete files."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from photree.common.filechanges import delete_files
from photree.common.fs import list_files


@dataclass(frozen=True)
class RemovedFiles:
    """
    The files a fix removed, per directory.

    *removed_by_dir* pairs each directory name with the files removed from
    it; directories with nothing removed are left out.
    """

    removed_by_dir: tuple[tuple[str, tuple[str, ...]], ...]

    @property
    def total(self) -> int:
        """Return the number of files removed."""
        return sum(len(files) for _, files in self.removed_by_dir)


@dataclass(frozen=True)
class DirectoryFiles:
    """The files of one directory a fix acts on, *directory* album-relative."""

    directory: str
    files: tuple[str, ...]


def removed_files(planned: Iterable[DirectoryFiles]) -> RemovedFiles:
    """Return the files *planned* removes, per directory name, as a run reports them."""
    return RemovedFiles(
        removed_by_dir=tuple((Path(p.directory).name, p.files) for p in planned),
    )


def delete_planned(album_dir: Path, planned: Iterable[DirectoryFiles]) -> None:
    """Delete the files *planned* lists, directory by directory."""
    for p in planned:
        delete_files(album_dir / p.directory, list(p.files))


def list_remaining(
    album_dir: Path,
    subdir: str,
    excluding: frozenset[str],
) -> list[str]:
    """
    List the files of *subdir* (album-relative), minus those in *excluding*.

    *excluding* holds the album-relative paths a fix planned earlier in the
    same run deletes first: a later fix plans against what they leave.
    """
    return [
        f for f in list_files(album_dir / subdir) if f"{subdir}/{f}" not in excluding
    ]


def planned_paths(planned: Iterable[DirectoryFiles]) -> frozenset[str]:
    """Return the album-relative path of every file *planned* lists."""
    return frozenset(f"{p.directory}/{f}" for p in planned for f in p.files)
