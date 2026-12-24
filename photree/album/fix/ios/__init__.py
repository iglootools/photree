"""
Fix operations for iOS albums.

Each function orchestrates a specific fix: deleting stale data, rebuilding
from sources, and returning a structured result. CLI concerns (progress bars,
output formatting, exit codes) are handled by the caller.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.album.fix.ios.miscategorized import (
    MiscategorizedAction,
    MiscategorizedDirResult,
    MiscategorizedMoveConflictError,
    MiscategorizedPlan,
    MiscategorizedResult,
    apply_miscategorized,
    check_miscategorized_plans,
    miscategorized_result,
    plan_miscategorized,
)
from photree.album.fix.ios.prefer_higher_quality import (
    plan_prefer_higher_quality,
    prefer_higher_quality_when_dups,
)
from photree.album.fix.ios.rm_orphan_sidecar import (
    plan_rm_orphan_sidecar,
    rm_orphan_sidecar,
)
from photree.album.fix.removed_files import (
    DirectoryFiles,
    delete_planned,
    planned_paths,
    removed_files,
)
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.partial_import import require_complete_import

__all__ = [
    "FixIosMiscategorizedResult",
    "FixIosPlan",
    "FixIosResult",
    "FixIosValidationError",
    "FixIosValidationErrorKind",
    "MiscategorizedAction",
    "MiscategorizedDirResult",
    "MiscategorizedMoveConflictError",
    "MiscategorizedResult",
    "carry_out_fix_ios",
    "plan_fix_ios",
    "prefer_higher_quality_when_dups",
    "rm_orphan_sidecar",
    "run_fix_ios",
    "validate_fix_flags",
]


class FixIosValidationErrorKind(StrEnum):
    """Why the requested iOS fix options are invalid."""

    MUTUALLY_EXCLUSIVE = "mutually-exclusive"
    NO_FIX_SPECIFIED = "no-fix-specified"


_MISCATEGORIZED_FLAGS = (
    "--rm-miscategorized",
    "--rm-miscategorized-safe",
    "--mv-miscategorized",
)


class FixIosValidationError(ValueError):
    """
    An invalid combination of iOS fix options.

    ``flags`` lists the offending options (for ``MUTUALLY_EXCLUSIVE``). The
    message carries no command advice: each CLI scope suggests its own help.
    """

    def __init__(
        self,
        kind: FixIosValidationErrorKind,
        flags: tuple[str, ...] = (),
    ) -> None:
        """Build the error from its *kind* and, if exclusive, the offending *flags*."""
        self.kind = kind
        self.flags = flags
        super().__init__(
            f"{', '.join(flags)} are mutually exclusive."
            if kind == FixIosValidationErrorKind.MUTUALLY_EXCLUSIVE
            else "No fix specified.",
        )


def _miscategorized_action(
    *,
    rm: bool,
    rm_safe: bool,
    mv: bool,
) -> MiscategorizedAction | None:
    """Map the three mutually exclusive flags to an action (validated first)."""
    match (rm, rm_safe, mv):
        case (True, False, False):
            return MiscategorizedAction.RM
        case (False, True, False):
            return MiscategorizedAction.RM_SAFE
        case (False, False, True):
            return MiscategorizedAction.MV
        case (False, False, False):
            return None
        case _:
            raise FixIosValidationError(
                FixIosValidationErrorKind.MUTUALLY_EXCLUSIVE,
                tuple(
                    flag
                    for flag, on in zip(
                        _MISCATEGORIZED_FLAGS,
                        (rm, rm_safe, mv),
                        strict=True,
                    )
                    if on
                ),
            )


def validate_fix_flags(
    *,
    rm_orphan_sidecar: bool,
    prefer_higher_quality_when_dups: bool,
    rm_miscategorized: bool,
    rm_miscategorized_safe: bool,
    mv_miscategorized: bool,
) -> None:
    """Raise :class:`FixIosValidationError` on invalid combinations."""
    action = _miscategorized_action(
        rm=rm_miscategorized,
        rm_safe=rm_miscategorized_safe,
        mv=mv_miscategorized,
    )
    if not (rm_orphan_sidecar or prefer_higher_quality_when_dups or action is not None):
        raise FixIosValidationError(FixIosValidationErrorKind.NO_FIX_SPECIFIED)


@dataclass(frozen=True)
class FixIosMiscategorizedResult:
    """
    The number of miscategorized files fixed, summed over the iOS sources.

    ``*_from_orig`` counts edited files found in an ``orig-*`` directory,
    ``*_from_rendered`` original files found in an ``edit-*`` directory.
    """

    action: MiscategorizedAction
    heic_from_orig: int
    heic_from_rendered: int
    mov_from_orig: int
    mov_from_rendered: int

    @property
    def total(self) -> int:
        """Return the number of files moved or removed."""
        return (
            self.heic_from_orig
            + self.heic_from_rendered
            + self.mov_from_orig
            + self.mov_from_rendered
        )


@dataclass(frozen=True)
class FixIosResult:
    """
    The outcome of each iOS fix operation.

    ``None`` means the operation was not requested; an empty value means it
    ran and found nothing, which is reported as such.
    """

    rm_orphan_sidecar_removed_by_dir: tuple[tuple[str, tuple[str, ...]], ...] | None = (
        None
    )
    prefer_higher_quality_removed_by_dir: (
        tuple[tuple[str, tuple[str, ...]], ...] | None
    ) = None
    miscategorized_result: FixIosMiscategorizedResult | None = None
    no_ios_media_sources: bool = False

    @property
    def changed(self) -> bool:
        """Return whether any file was moved or removed."""
        misplaced = self.miscategorized_result
        return (misplaced is not None and misplaced.total > 0) or any(
            files
            for _, files in (
                *(self.rm_orphan_sidecar_removed_by_dir or ()),
                *(self.prefer_higher_quality_removed_by_dir or ()),
            )
        )


def _miscategorized_counts(
    action: MiscategorizedAction,
    results: list[MiscategorizedResult],
) -> FixIosMiscategorizedResult:
    return FixIosMiscategorizedResult(
        action=action,
        heic_from_orig=sum(len(r.heic.fixed_from_orig) for r in results),
        heic_from_rendered=sum(len(r.heic.fixed_from_rendered) for r in results),
        mov_from_orig=sum(len(r.mov.fixed_from_orig) for r in results),
        mov_from_rendered=sum(len(r.mov.fixed_from_rendered) for r in results),
    )


def _by_dir(
    planned: tuple[tuple[str, tuple[DirectoryFiles, ...]], ...] | None,
) -> tuple[tuple[str, tuple[str, ...]], ...] | None:
    return (
        tuple(
            entry
            for _, files in planned
            for entry in removed_files(files).removed_by_dir
        )
        if planned is not None
        else None
    )


@dataclass(frozen=True)
class FixIosPlan:
    """
    The files each requested iOS fix acts on, decided before any is touched.

    Per iOS media source name, in the order they run: the orphan sidecars
    deleted, the lower-quality duplicates deleted, then the miscategorized
    files deleted or moved. Each fix is planned against what the ones before
    it leave. ``None`` means the fix was not requested.
    """

    rm_orphan_sidecar: tuple[tuple[str, tuple[DirectoryFiles, ...]], ...] | None = None
    prefer_higher_quality: tuple[tuple[str, tuple[DirectoryFiles, ...]], ...] | None = (
        None
    )
    miscategorized: tuple[tuple[str, MiscategorizedPlan], ...] | None = None
    no_ios_media_sources: bool = False

    def result(self) -> FixIosResult:
        """Return what carrying out the plan does, as a run reports it."""
        return FixIosResult(
            rm_orphan_sidecar_removed_by_dir=_by_dir(self.rm_orphan_sidecar),
            prefer_higher_quality_removed_by_dir=_by_dir(self.prefer_higher_quality),
            miscategorized_result=(
                _miscategorized_counts(
                    self.miscategorized[0][1].action,
                    [miscategorized_result(p) for _, p in self.miscategorized],
                )
                if self.miscategorized is not None and len(self.miscategorized) > 0
                else None
            ),
            no_ios_media_sources=self.no_ios_media_sources,
        )


def _deleted_by(
    planned: tuple[tuple[str, tuple[DirectoryFiles, ...]], ...] | None,
) -> frozenset[str]:
    return frozenset(
        path for _, files in planned or () for path in planned_paths(files)
    )


def plan_fix_ios(
    album_dir: Path,
    *,
    rm_orphan_sidecar: bool = False,
    prefer_higher_quality_when_dups: bool = False,
    rm_miscategorized: bool = False,
    rm_miscategorized_safe: bool = False,
    mv_miscategorized: bool = False,
) -> FixIosPlan:
    """
    Decide what the requested iOS fixes do to one album, touching nothing.

    An album without iOS media sources is reported through
    ``no_ios_media_sources`` rather than an empty plan. Raises
    :class:`MiscategorizedMoveConflictError` when a move would overwrite a
    file, :class:`FixIosValidationError` for exclusive flags, and
    :class:`~photree.album.store.partial_import.PartialImportError` when the
    album's last import did not finish.
    """
    require_complete_import(album_dir)
    media_sources = [ms for ms in discover_media_sources(album_dir) if ms.is_ios]
    if not media_sources:
        return FixIosPlan(no_ios_media_sources=True)
    action = _miscategorized_action(
        rm=rm_miscategorized,
        rm_safe=rm_miscategorized_safe,
        mv=mv_miscategorized,
    )
    sidecars = (
        tuple((ms.name, plan_rm_orphan_sidecar(album_dir, ms)) for ms in media_sources)
        if rm_orphan_sidecar
        else None
    )
    dups = (
        tuple(
            (
                ms.name,
                plan_prefer_higher_quality(
                    album_dir,
                    ms,
                    excluding=_deleted_by(sidecars),
                ),
            )
            for ms in media_sources
        )
        if prefer_higher_quality_when_dups
        else None
    )
    deleted_first = _deleted_by(sidecars) | _deleted_by(dups)
    miscategorized = (
        tuple(
            (
                ms.name,
                plan_miscategorized(
                    album_dir,
                    ms,
                    action=action,
                    excluding=deleted_first,
                ),
            )
            for ms in media_sources
        )
        if action is not None
        else None
    )
    check_miscategorized_plans([p for _, p in miscategorized or ()])
    return FixIosPlan(
        rm_orphan_sidecar=sidecars,
        prefer_higher_quality=dups,
        miscategorized=miscategorized,
    )


def carry_out_fix_ios(album_dir: Path, plan: FixIosPlan) -> FixIosResult:
    """Carry out *plan*'s fixes, in order, and return what they did."""
    for _, files in (
        *(plan.rm_orphan_sidecar or ()),
        *(plan.prefer_higher_quality or ()),
    ):
        delete_planned(album_dir, files)
    for _, misc in plan.miscategorized or ():
        apply_miscategorized(album_dir, misc)
    return plan.result()


def run_fix_ios(
    album_dir: Path,
    *,
    rm_orphan_sidecar: bool = False,
    prefer_higher_quality_when_dups: bool = False,
    rm_miscategorized: bool = False,
    rm_miscategorized_safe: bool = False,
    mv_miscategorized: bool = False,
) -> FixIosResult:
    """Run the requested iOS fixes on one album: plan them, then carry them out."""
    return carry_out_fix_ios(
        album_dir,
        plan_fix_ios(
            album_dir,
            rm_orphan_sidecar=rm_orphan_sidecar,
            prefer_higher_quality_when_dups=prefer_higher_quality_when_dups,
            rm_miscategorized=rm_miscategorized,
            rm_miscategorized_safe=rm_miscategorized_safe,
            mv_miscategorized=mv_miscategorized,
        ),
    )
