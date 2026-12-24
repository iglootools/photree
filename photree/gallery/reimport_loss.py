"""
What a reimport would destroy in the gallery copy it replaces.

A reimport replaces every file of the gallery album with the source's, so
whatever was added or changed in the gallery since the first import is gone
afterwards. The importer refuses such a reimport unless forced; see
docs/internals.md, Reimport.
"""

import filecmp
from dataclasses import dataclass
from pathlib import Path

from photree.album.store.media_sources_discovery import browsable_dir_names


@dataclass(frozen=True)
class ReimportLoss:
    """
    The files of a gallery album that reimporting *source* over it would lose.

    Album-relative, sorted. *deleted* are the files *source* does not have,
    *replaced* those it has with another content.
    """

    source: Path
    existing: Path
    deleted: tuple[Path, ...]
    replaced: tuple[Path, ...]


def _kept_files(album_dir: Path) -> list[Path]:
    """
    Return the album's files that no refresh can rebuild, relative to it.

    Leaves out the browsable and JPEG directories, which are derived, and
    everything hidden: ``.photree/``, whose IDs a reimport keeps, and what
    Finder leaves behind.
    """
    derived = browsable_dir_names(album_dir)
    return sorted(
        relative
        for path in album_dir.rglob("*")
        if path.is_file()
        and (relative := path.relative_to(album_dir)).parts[0] not in derived
        and not any(part.startswith(".") for part in relative.parts)
    )


def _has_same_content(a: Path, b: Path) -> bool:
    return a.samefile(b) or filecmp.cmp(a, b, shallow=False)


def find_reimport_loss(source: Path, existing: Path) -> ReimportLoss | None:
    """
    Return what reimporting *source* over *existing* would lose, if anything.

    ``None`` when the reimport only adds files, or brings back ones removed
    from the gallery copy. Files are compared byte by byte: a date fixed in the
    gallery can leave a file's size unchanged.
    """
    files = _kept_files(existing)
    deleted = tuple(f for f in files if not (source / f).is_file())
    replaced = tuple(
        f
        for f in files
        if (source / f).is_file() and not _has_same_content(source / f, existing / f)
    )
    return (
        ReimportLoss(source, existing, deleted, replaced)
        if deleted or replaced
        else None
    )
