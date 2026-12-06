"""The fix that removes iOS sidecars (AAE) whose media file is gone."""

from pathlib import Path

from photree.album.fix.helpers import require_ios
from photree.album.fix.removed_files import (
    DirectoryFiles,
    RemovedFiles,
    delete_planned,
    list_remaining,
    removed_files,
)
from photree.album.formats import IOS_SIDECAR_EXTENSIONS
from photree.album.store.file_matching import ios_is_media
from photree.album.store.media_source import MediaSource, ios_img_number
from photree.common.fs import file_ext


def _find_orphan_sidecars(files: list[str]) -> tuple[str, ...]:
    """Find the AAE files among *files* whose image number has no media file."""
    media_numbers = {ios_img_number(f) for f in files if ios_is_media(f)}
    return tuple(
        sorted(
            f
            for f in files
            if file_ext(f) in IOS_SIDECAR_EXTENSIONS
            and ios_img_number(f) not in media_numbers
        ),
    )


def plan_rm_orphan_sidecar(
    album_dir: Path,
    ms: MediaSource,
    *,
    excluding: frozenset[str] = frozenset(),
) -> tuple[DirectoryFiles, ...]:
    """
    Find the orphan sidecars of orig-img/, edit-img/, orig-vid/ and edit-vid/.

    Deletes nothing. *excluding* holds the album-relative paths a fix
    planned earlier in the same run deletes first. Raises
    :class:`~photree.album.fix.helpers.NotAnIosMediaSourceError` for a std
    source.
    """
    require_ios(ms)
    found = (
        (subdir, _find_orphan_sidecars(list_remaining(album_dir, subdir, excluding)))
        for subdir in (
            ms.orig_img_dir,
            ms.edit_img_dir,
            ms.orig_vid_dir,
            ms.edit_vid_dir,
        )
        if (album_dir / subdir).is_dir()
    )
    return tuple(DirectoryFiles(subdir, files) for subdir, files in found if files)


def rm_orphan_sidecar(album_dir: Path, ms: MediaSource) -> RemovedFiles:
    """Remove the orphan sidecars :func:`plan_rm_orphan_sidecar` finds."""
    planned = plan_rm_orphan_sidecar(album_dir, ms)
    delete_planned(album_dir, planned)
    return removed_files(planned)
