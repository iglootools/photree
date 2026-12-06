"""The fix that keeps only the best format of each iOS image number."""

from pathlib import Path

from photree.album.fix.helpers import require_ios
from photree.album.fix.removed_files import (
    DirectoryFiles,
    RemovedFiles,
    delete_planned,
    list_remaining,
    removed_files,
)
from photree.album.formats import IOS_IMG_EXTENSIONS, PICTURE_PRIORITY_EXTENSIONS
from photree.album.store.file_matching import group_by_key, pick_media_priority
from photree.album.store.media_source import MediaSource, ios_img_number
from photree.common.fs import file_ext


def _find_lower_quality_dups(
    files: list[str],
    media_extensions: frozenset[str],
) -> tuple[str, ...]:
    """
    Find the files among *files* outranked by another format of their number.

    Only numbers with at least one priority format (DNG, HEIC) are
    touched: between equal-rank formats (JPG vs PNG) there is no
    higher-quality file to prefer. Within such a group, everything but the
    single best file (:func:`pick_media_priority`) is returned — including a
    HEIC that sits next to a DNG.
    """
    groups = group_by_key(files, media_extensions, ios_img_number)
    return tuple(
        sorted(
            f
            for candidates in groups.values()
            if len(candidates) > 1
            and any(file_ext(c) in PICTURE_PRIORITY_EXTENSIONS for c in candidates)
            for f in candidates
            if f != pick_media_priority(candidates)
        ),
    )


def plan_prefer_higher_quality(
    album_dir: Path,
    ms: MediaSource,
    *,
    excluding: frozenset[str] = frozenset(),
) -> tuple[DirectoryFiles, ...]:
    """
    Find the lower-quality variants of each image number, deleting nothing.

    Scans all image subdirectories. For each image number that has multiple
    format variants, every file but the highest-quality one (DNG > HEIC >
    others) is listed. *excluding* holds the album-relative paths a fix
    planned earlier in the same run deletes first. Raises
    :class:`~photree.album.fix.helpers.NotAnIosMediaSourceError` for a std
    source.
    """
    require_ios(ms)
    found = (
        (
            subdir,
            _find_lower_quality_dups(
                list_remaining(album_dir, subdir, excluding),
                IOS_IMG_EXTENSIONS,
            ),
        )
        for subdir in (ms.orig_img_dir, ms.edit_img_dir, ms.img_dir, ms.jpg_dir)
        if (album_dir / subdir).is_dir()
    )
    return tuple(DirectoryFiles(subdir, files) for subdir, files in found if files)


def prefer_higher_quality_when_dups(album_dir: Path, ms: MediaSource) -> RemovedFiles:
    """Delete the lower-quality variants :func:`plan_prefer_higher_quality` finds."""
    planned = plan_prefer_higher_quality(album_dir, ms)
    delete_planned(album_dir, planned)
    return removed_files(planned)
