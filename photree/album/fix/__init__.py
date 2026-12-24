"""
Generic fix operations for all album media source types.

Unlike :mod:`fix.ios` which requires iOS media sources, these operations
work with both iOS and std media sources.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.album.fix.helpers import MissingArchiveError
from photree.album.fix.removed_files import RemovedFiles
from photree.album.fix.rm_orphan import (
    RmOrphanPlan,
    RmOrphanResult,
    apply_rm_orphan,
    plan_rm_orphan,
    rm_orphan,
)
from photree.album.fix.rm_upstream import (
    RmUpstreamHeicResult,
    RmUpstreamIncompleteSignalError,
    RmUpstreamMovResult,
    RmUpstreamRefusedError,
    RmUpstreamResult,
    RmUpstreamSkip,
    SignalSkipReason,
    apply_rm_upstream,
    plan_rm_upstream_all,
    rm_upstream,
    rm_upstream_paths,
)
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.partial_import import require_complete_import
from photree.foundation.linking import LinkMode

__all__ = [
    "FixPlan",
    "FixResult",
    "FixRmUpstreamResult",
    "FixValidationError",
    "FixValidationErrorKind",
    "LinkMode",
    "MissingArchiveError",
    "RemovedFiles",
    "RmOrphanPlan",
    "RmOrphanResult",
    "RmUpstreamHeicResult",
    "RmUpstreamIncompleteSignalError",
    "RmUpstreamMovResult",
    "RmUpstreamRefusedError",
    "RmUpstreamResult",
    "RmUpstreamSkip",
    "SignalSkipReason",
    "plan_fix",
    "plan_rm_orphan",
    "rm_orphan",
    "rm_upstream",
    "run_fix",
    "validate_fix_flags",
]


class FixValidationErrorKind(StrEnum):
    """Why the requested fix options are invalid."""

    NO_FIX_SPECIFIED = "no-fix-specified"


class FixValidationError(ValueError):
    """
    No fix was requested.

    The message carries no command advice: each CLI scope (album, albums,
    gallery) suggests its own ``--help``.
    """

    def __init__(self, kind: FixValidationErrorKind) -> None:
        """Build the error from its *kind*."""
        self.kind = kind
        super().__init__("No fix specified.")


def validate_fix_flags(
    *,
    fix_id: bool = False,
    new_id: bool = False,
    rm_upstream: bool,
    rm_orphan: bool,
) -> None:
    """Raise :class:`FixValidationError` when no fix is specified."""
    if not (fix_id or new_id or rm_upstream or rm_orphan):
        raise FixValidationError(FixValidationErrorKind.NO_FIX_SPECIFIED)


@dataclass(frozen=True)
class FixRmUpstreamResult:
    """The number of files rm-upstream removed per directory, summed over sources."""

    heic_jpeg: int
    heic_browsable: int
    heic_rendered: int
    heic_orig: int
    mov_rendered: int
    mov_orig: int
    skipped: tuple[RmUpstreamSkip, ...] = ()

    @property
    def total(self) -> int:
        """Return the number of files removed."""
        return (
            self.heic_jpeg
            + self.heic_browsable
            + self.heic_rendered
            + self.heic_orig
            + self.mov_rendered
            + self.mov_orig
        )

    @staticmethod
    def from_results(results: Sequence[RmUpstreamResult]) -> FixRmUpstreamResult:
        """Sum the per-media-source *results* and collect every skipped signal."""
        return FixRmUpstreamResult(
            heic_jpeg=sum(len(r.heic.removed_jpeg) for r in results),
            heic_browsable=sum(len(r.heic.removed_browsable) for r in results),
            heic_rendered=sum(len(r.heic.removed_rendered) for r in results),
            heic_orig=sum(len(r.heic.removed_orig) for r in results),
            mov_rendered=sum(len(r.mov.removed_rendered) for r in results),
            mov_orig=sum(len(r.mov.removed_orig) for r in results),
            skipped=tuple(skip for r in results for skip in r.skipped),
        )


@dataclass(frozen=True)
class FixResult:
    """
    The outcome of each fix operation.

    ``None`` means the operation was not requested; an empty value means it
    ran and found nothing, which is reported as such.
    """

    rm_upstream_result: FixRmUpstreamResult | None = None
    rm_orphan_removed_by_dir: tuple[tuple[str, tuple[str, ...]], ...] | None = None
    no_media_sources: bool = False

    @property
    def changed(self) -> bool:
        """Return whether any file was removed."""
        upstream = self.rm_upstream_result
        return (upstream is not None and upstream.total > 0) or any(
            files for _, files in self.rm_orphan_removed_by_dir or ()
        )


@dataclass(frozen=True)
class FixPlan:
    """
    The files each requested fix of one album deletes, decided before any is.

    Per media source name: what rm-upstream deletes, then the orphans
    rm-orphan deletes once rm-upstream has run. ``None`` means the fix was
    not requested.
    """

    rm_upstream: tuple[tuple[str, RmUpstreamResult], ...] | None = None
    rm_orphan: tuple[tuple[str, RmOrphanPlan], ...] | None = None
    no_media_sources: bool = False

    def result(self) -> FixResult:
        """Return what carrying out the plan removes, as a run reports it."""
        return FixResult(
            rm_upstream_result=(
                FixRmUpstreamResult.from_results(
                    [files for _, files in self.rm_upstream],
                )
                if self.rm_upstream is not None
                else None
            ),
            rm_orphan_removed_by_dir=(
                tuple(
                    entry
                    for _, plan in self.rm_orphan
                    for result in [plan.result()]
                    for entry in (
                        *result.heic.removed_by_dir,
                        *result.mov.removed_by_dir,
                    )
                )
                if self.rm_orphan is not None
                else None
            ),
            no_media_sources=self.no_media_sources,
        )


def plan_fix(
    album_dir: Path,
    *,
    rm_upstream_flag: bool = False,
    rm_orphan_flag: bool = False,
    force: bool = False,
) -> FixPlan:
    """
    Decide what the requested fixes delete from one album, deleting nothing.

    *force* lets rm-upstream use empty browsable dirs as deletion signals and
    delete every item of an archive (see :mod:`photree.album.fix.rm_upstream`).
    rm-orphan leaves out the files rm-upstream deletes before it.

    Raises :class:`~photree.album.store.partial_import.PartialImportError` when
    the album's last import did not finish, *force* or not.
    """
    require_complete_import(album_dir)
    media_sources = discover_media_sources(album_dir)
    if not media_sources:
        return FixPlan(no_media_sources=True)
    upstream = (
        tuple(
            zip(
                (ms.name for ms in media_sources),
                plan_rm_upstream_all(album_dir, media_sources, force=force),
                strict=True,
            ),
        )
        if rm_upstream_flag
        else None
    )
    by_name = {ms.name: ms for ms in media_sources}
    deleted_first = frozenset(
        path
        for name, files in upstream or ()
        for path in rm_upstream_paths(by_name[name], files)
    )
    return FixPlan(
        rm_upstream=upstream,
        rm_orphan=(
            tuple(
                (ms.name, plan_rm_orphan(album_dir, ms, excluding=deleted_first))
                for ms in media_sources
            )
            if rm_orphan_flag
            else None
        ),
    )


def carry_out_fix(album_dir: Path, plan: FixPlan) -> FixResult:
    """Delete what *plan* lists, rm-upstream first, and return what was removed."""
    by_name = {ms.name: ms for ms in discover_media_sources(album_dir)}
    for name, files in plan.rm_upstream or ():
        apply_rm_upstream(album_dir, by_name[name], files)
    for _, orphans in plan.rm_orphan or ():
        apply_rm_orphan(album_dir, orphans)
    return plan.result()


def run_fix(
    album_dir: Path,
    *,
    rm_upstream_flag: bool = False,
    rm_orphan_flag: bool = False,
    force: bool = False,
) -> FixResult:
    """Run the requested fixes on one album: :func:`plan_fix`, then carry it out."""
    return carry_out_fix(
        album_dir,
        plan_fix(
            album_dir,
            rm_upstream_flag=rm_upstream_flag,
            rm_orphan_flag=rm_orphan_flag,
            force=force,
        ),
    )
