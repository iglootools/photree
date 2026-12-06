"""The fix for iOS files in the wrong archive directory (orig vs edit)."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.album.fix.helpers import require_ios
from photree.album.fix.removed_files import list_remaining
from photree.album.store.file_matching import ios_file_prefix
from photree.album.store.media_source import MediaSource
from photree.common.fs import delete_files, move_files


class MiscategorizedAction(StrEnum):
    """What to do with a file found in the wrong archive directory."""

    RM = "rm"  # delete it
    RM_SAFE = "rm-safe"  # delete it only if it already exists in the right dir
    MV = "mv"  # move it to the right dir


class MiscategorizedMoveConflictError(FileExistsError):
    """
    Moving miscategorized files would overwrite files in the target dir.

    Raised before anything is moved. ``target_dir`` is album-relative (e.g.
    ``ios-main/edit-img``); ``conflicts`` are filenames present in both
    directories, which ``--rm-miscategorized-safe`` removes.
    """

    def __init__(self, target_dir: str, conflicts: tuple[str, ...]) -> None:
        """Build the error from the album-relative target dir and the clashing files."""
        self.target_dir = target_dir
        self.conflicts = conflicts
        super().__init__(
            f"Moving into {target_dir} would overwrite {len(conflicts)} "
            f"existing file(s): {', '.join(conflicts)}",
        )


def _find_miscategorized(
    orig_files: list[str],
    edit_files: list[str],
) -> tuple[list[str], list[str]]:
    """
    Return ``(edited_in_orig, orig_in_edit)``: the files that are in the wrong dir.

    Edited files are those with IMG_E or IMG_O prefix.
    Original files are those without E/O prefix.
    """
    edited_in_orig = sorted(f for f in orig_files if ios_file_prefix(f) in ("E", "O"))
    orig_in_edit = sorted(f for f in edit_files if ios_file_prefix(f) == "")

    return edited_in_orig, orig_in_edit


@dataclass(frozen=True)
class MiscategorizedDirResult:
    """
    The files fixed in one orig/edit directory pair.

    *fixed_from_orig* holds the edited files found in the orig directory,
    *fixed_from_rendered* the original files found in the edit directory.
    """

    fixed_from_orig: tuple[str, ...]
    fixed_from_rendered: tuple[str, ...]


@dataclass(frozen=True)
class MiscategorizedResult:
    """The miscategorized files fixed in a media source, for images and videos."""

    heic: MiscategorizedDirResult
    mov: MiscategorizedDirResult

    @property
    def total(self) -> int:
        """Return the number of files fixed across both pairs."""
        return (
            len(self.heic.fixed_from_orig)
            + len(self.heic.fixed_from_rendered)
            + len(self.mov.fixed_from_orig)
            + len(self.mov.fixed_from_rendered)
        )


def _in(files: list[str], target_files: list[str]) -> tuple[str, ...]:
    """Keep only the *files* that already exist among *target_files*."""
    present = set(target_files)
    return tuple(f for f in files if f in present)


@dataclass(frozen=True)
class _PairPlan:
    """
    The files to fix in one orig/edit directory pair, decided without moving.

    The directories are album-relative. *move_conflicts* pairs each directory
    a move would overwrite files in with those files.
    """

    orig_dir: str
    edit_dir: str
    from_orig: tuple[str, ...]
    from_edit: tuple[str, ...]
    move_conflicts: tuple[tuple[str, tuple[str, ...]], ...]

    def apply(self, album_dir: Path, action: MiscategorizedAction) -> None:
        """Delete or move the planned files, as *action* says."""
        orig, edit = album_dir / self.orig_dir, album_dir / self.edit_dir
        match action:
            case MiscategorizedAction.RM | MiscategorizedAction.RM_SAFE:
                delete_files(orig, list(self.from_orig), dry_run=False)
                delete_files(edit, list(self.from_edit), dry_run=False)
            case MiscategorizedAction.MV:
                move_files(orig, edit, list(self.from_orig), dry_run=False)
                move_files(edit, orig, list(self.from_edit), dry_run=False)

    def result(self) -> MiscategorizedDirResult:
        """Return the files this pair's fix acts on."""
        return MiscategorizedDirResult(
            fixed_from_orig=self.from_orig,
            fixed_from_rendered=self.from_edit,
        )


def _plan_pair(
    album_dir: Path,
    orig_dir: str,
    edit_dir: str,
    action: MiscategorizedAction,
    *,
    excluding: frozenset[str],
) -> _PairPlan:
    orig_files = list_remaining(album_dir, orig_dir, excluding)
    edit_files = list_remaining(album_dir, edit_dir, excluding)
    edited_in_orig, orig_in_edit = _find_miscategorized(orig_files, edit_files)
    safe = action == MiscategorizedAction.RM_SAFE
    return _PairPlan(
        orig_dir=orig_dir,
        edit_dir=edit_dir,
        from_orig=_in(edited_in_orig, edit_files) if safe else tuple(edited_in_orig),
        from_edit=_in(orig_in_edit, orig_files) if safe else tuple(orig_in_edit),
        move_conflicts=tuple(
            (target, conflicts)
            for files, target, target_files in (
                (edited_in_orig, edit_dir, edit_files),
                (orig_in_edit, orig_dir, orig_files),
            )
            if (conflicts := _in(files, target_files))
        ),
    )


@dataclass(frozen=True)
class MiscategorizedPlan:
    """The miscategorized files of one media source, and the action to take."""

    action: MiscategorizedAction
    heic: _PairPlan
    mov: _PairPlan

    def move_conflict(self) -> MiscategorizedMoveConflictError | None:
        """Return the error a move would raise for overwriting files, if any."""
        conflicts = (
            [*self.heic.move_conflicts, *self.mov.move_conflicts]
            if self.action == MiscategorizedAction.MV
            else []
        )
        return (
            MiscategorizedMoveConflictError(conflicts[0][0], conflicts[0][1])
            if conflicts
            else None
        )


def plan_miscategorized(
    album_dir: Path,
    ms: MediaSource,
    *,
    action: MiscategorizedAction,
    excluding: frozenset[str] = frozenset(),
) -> MiscategorizedPlan:
    """
    Find the files of *ms* in the wrong archive directory, without touching them.

    *excluding* holds the album-relative paths a fix planned earlier in the
    same run deletes first. Raises
    :class:`~photree.album.fix.helpers.NotAnIosMediaSourceError` for std
    sources.
    """
    require_ios(ms)
    return MiscategorizedPlan(
        action=action,
        heic=_plan_pair(
            album_dir,
            ms.orig_img_dir,
            ms.edit_img_dir,
            action,
            excluding=excluding,
        ),
        mov=_plan_pair(
            album_dir,
            ms.orig_vid_dir,
            ms.edit_vid_dir,
            action,
            excluding=excluding,
        ),
    )


def check_miscategorized_plans(plans: list[MiscategorizedPlan]) -> None:
    """Raise the first :class:`MiscategorizedMoveConflictError` among *plans*."""
    conflict = next(
        (err for plan in plans if (err := plan.move_conflict()) is not None),
        None,
    )
    if conflict is not None:
        raise conflict


def miscategorized_result(plan: MiscategorizedPlan) -> MiscategorizedResult:
    """Return the files *plan* fixes, as a run reports them."""
    return MiscategorizedResult(heic=plan.heic.result(), mov=plan.mov.result())


def apply_miscategorized(album_dir: Path, plan: MiscategorizedPlan) -> None:
    """
    Delete or move the planned files.

    Does not check for move conflicts: run :func:`check_miscategorized_plans`
    on every plan first, so a conflict leaves all of them untouched.
    """
    plan.heic.apply(album_dir, plan.action)
    plan.mov.apply(album_dir, plan.action)


def fix_miscategorized(
    album_dir: Path,
    media_sources: list[MediaSource],
    *,
    action: MiscategorizedAction,
) -> tuple[MiscategorizedResult, ...]:
    """
    Delete or move the files of *media_sources* in the wrong archive directory.

    Every source is planned first, so a move conflict leaves the whole album
    untouched. Raises
    :class:`~photree.album.fix.helpers.NotAnIosMediaSourceError` for a std
    source, and :class:`MiscategorizedMoveConflictError`, before touching any
    file, when a move would overwrite one.
    """
    plans = [plan_miscategorized(album_dir, ms, action=action) for ms in media_sources]
    check_miscategorized_plans(plans)
    for plan in plans:
        apply_miscategorized(album_dir, plan)
    return tuple(miscategorized_result(plan) for plan in plans)
