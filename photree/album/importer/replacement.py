"""
Replace the edits of photos an archive already holds (``album import --replace``).

A photo edited again is imported over its earlier version. Only the original
tells that both are the same photo: a camera reuses its file numbers, so
another photo can carry the same key. A key is therefore replaced only when
every original the archive holds for it comes back byte for byte, which also
means that no original ever leaves the archive.
"""

import filecmp
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

type Copies = Sequence[tuple[Path, Path]]
"""``(source file, archive dir)`` for each file an import copies."""


@dataclass(frozen=True)
class ArchivedFiles:
    """The files an archive holds for the keys an import brings in."""

    originals: tuple[Path, ...] = ()
    original_sidecars: tuple[Path, ...] = ()
    edits: tuple[Path, ...] = ()

    @property
    def all(self) -> tuple[Path, ...]:
        """Return every file, originals first."""
        return (*self.originals, *self.original_sidecars, *self.edits)


@dataclass(frozen=True)
class ReplacementPlan:
    """
    The files a replacing import copies, and those it first removes.

    Files the archive already holds, byte for byte, are in neither.
    """

    copies: tuple[tuple[Path, Path], ...]
    removed: tuple[Path, ...] = ()


def _unchanged(copies: Copies, archived: ArchivedFiles) -> frozenset[Path]:
    """Return the archived files that *copies* bring back byte for byte."""
    # Looked up by exact name: on a case-insensitive filesystem, a.jpg would
    # otherwise pass for A.jpg, whose key and media ID differ.
    held = frozenset(archived.all)
    return frozenset(
        target
        for src, dst_dir in copies
        if (target := dst_dir / src.name) in held
        and src.is_file()
        and filecmp.cmp(src, target, shallow=False)
    )


def other_originals(copies: Copies, archived: ArchivedFiles) -> tuple[Path, ...]:
    """Return the archived originals *copies* do not bring back byte for byte."""
    unchanged = _unchanged(copies, archived)
    return tuple(f for f in archived.originals if f not in unchanged)


def plan_replacement(copies: Copies, archived: ArchivedFiles) -> ReplacementPlan:
    """
    Return what importing *copies* over *archived* copies and removes.

    Every changed edit is removed, those without a new version included. A
    sidecar of an original is removed only for the new version of itself.
    """
    unchanged = _unchanged(copies, archived)
    changed = tuple(
        (src, dst_dir) for src, dst_dir in copies if dst_dir / src.name not in unchanged
    )
    overwritten = {(dst_dir, src.name.casefold()) for src, dst_dir in changed}
    return ReplacementPlan(
        copies=changed,
        removed=(
            *(
                f
                for f in archived.original_sidecars
                if (f.parent, f.name.casefold()) in overwritten
            ),
            *(f for f in archived.edits if f not in unchanged),
        ),
    )
