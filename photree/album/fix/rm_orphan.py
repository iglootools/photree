"""The fix that removes browsable and edit files whose original is gone."""

from dataclasses import dataclass
from pathlib import Path

from photree.album.fix.helpers import require_archive
from photree.album.fix.removed_files import RemovedFiles
from photree.album.formats import IMG_EXTENSIONS, VID_EXTENSIONS
from photree.album.store.media_source import KeyFn, MediaSource
from photree.common.fs import delete_files, file_ext, list_files


def _extract_keys(
    directory: Path,
    media_extensions: frozenset[str],
    key_fn: KeyFn,
) -> set[str]:
    return {key_fn(f) for f in list_files(directory) if file_ext(f) in media_extensions}


def _find_orphan_files(
    orig_keys: set[str],
    directory: Path,
    key_fn: KeyFn,
) -> list[str]:
    """Find files whose key is not in the orig set."""
    return sorted(f for f in list_files(directory) if key_fn(f) not in orig_keys)


@dataclass(frozen=True)
class RmOrphanResult:
    """The orphans removed from a media source, for images and videos."""

    heic: RemovedFiles
    mov: RemovedFiles


@dataclass(frozen=True)
class OrphanFiles:
    """The orphan files of one directory, *directory* album-relative."""

    directory: str
    files: tuple[str, ...]


@dataclass(frozen=True)
class RmOrphanPlan:
    """The orphan files rm-orphan deletes from one media source, by directory."""

    heic: tuple[OrphanFiles, ...]
    mov: tuple[OrphanFiles, ...]

    def result(self) -> RmOrphanResult:
        """Return the files removed per directory name, as a run reports them."""
        return RmOrphanResult(heic=_removed(self.heic), mov=_removed(self.mov))


def _removed(orphans: tuple[OrphanFiles, ...]) -> RemovedFiles:
    return RemovedFiles(
        removed_by_dir=tuple((Path(o.directory).name, o.files) for o in orphans),
    )


def _orphans_in_dirs(
    album_dir: Path,
    orig_keys: set[str],
    subdirs: tuple[str, ...],
    key_fn: KeyFn,
    *,
    excluding: frozenset[str],
) -> tuple[OrphanFiles, ...]:
    """
    Return the files of each of *subdirs* whose key has no orig counterpart.

    Directories that do not exist, or hold no orphan, are left out; so are
    the album-relative paths in *excluding*, which another fix deletes first.
    """
    found = (
        (
            subdir,
            tuple(
                f
                for f in _find_orphan_files(orig_keys, album_dir / subdir, key_fn)
                if f"{subdir}/{f}" not in excluding
            ),
        )
        for subdir in subdirs
        if (album_dir / subdir).is_dir()
    )
    return tuple(OrphanFiles(subdir, files) for subdir, files in found if files)


def plan_rm_orphan(
    album_dir: Path,
    ms: MediaSource,
    *,
    excluding: frozenset[str] = frozenset(),
) -> RmOrphanPlan:
    """
    Find the orphan files of media source *ms*, deleting nothing.

    Works for both iOS and std media sources. Images: files in edit-img,
    {name}-img and {name}-jpg whose key is not present in orig-img. Videos:
    files in edit-vid and {name}-vid whose key is not present in orig-vid.
    *excluding* holds album-relative paths another fix of the same run
    deletes first, so they are not deleted twice.

    Raises :class:`~photree.album.fix.helpers.MissingArchiveError` when a
    std source has no archive directory.
    """
    require_archive(album_dir, ms)
    key_fn = ms.key_fn
    return RmOrphanPlan(
        heic=_orphans_in_dirs(
            album_dir,
            _extract_keys(album_dir / ms.orig_img_dir, IMG_EXTENSIONS, key_fn),
            (ms.edit_img_dir, ms.img_dir, ms.jpg_dir),
            key_fn,
            excluding=excluding,
        ),
        mov=_orphans_in_dirs(
            album_dir,
            _extract_keys(album_dir / ms.orig_vid_dir, VID_EXTENSIONS, key_fn),
            (ms.edit_vid_dir, ms.vid_dir),
            key_fn,
            excluding=excluding,
        ),
    )


def apply_rm_orphan(album_dir: Path, plan: RmOrphanPlan) -> None:
    """Delete the orphan files *plan* lists."""
    for orphans in (*plan.heic, *plan.mov):
        delete_files(album_dir / orphans.directory, list(orphans.files), dry_run=False)


def rm_orphan(album_dir: Path, ms: MediaSource) -> RmOrphanResult:
    """Delete media source *ms*'s orphan files, as :func:`plan_rm_orphan` finds them."""
    plan = plan_rm_orphan(album_dir, ms)
    apply_rm_orphan(album_dir, plan)
    return plan.result()
