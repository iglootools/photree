"""
Live Photo detection and browsable directory augmentation.

iOS Live Photos consist of an image file coupled with a short .MOV video
file sharing the same image number. Both files are stored together in
``orig-img/`` as a unit.

Live Photos are primarily an iOS feature. This module is only applied to
iOS media sources.
"""

from pathlib import Path

from photree.album.derived.browsable import place_file
from photree.album.store.file_matching import dedup_media_dict
from photree.album.store.media_source import KeyFn, MediaKey
from photree.common.fs import file_ext, list_files
from photree.foundation.linking import LinkMode


def detect_live_photo_keys(
    directory: Path,
    img_extensions: frozenset[str],
    vid_extensions: frozenset[str],
    key_fn: KeyFn,
) -> frozenset[MediaKey]:
    """
    Return the keys in *directory* that have both an image and a video.

    Those are the Live Photos; an absent *directory* has none.
    """
    if not directory.is_dir():
        return frozenset()
    files = list_files(directory)
    img_keys = set(dedup_media_dict(files, img_extensions, key_fn).keys())
    vid_keys = set(dedup_media_dict(files, vid_extensions, key_fn).keys())
    return frozenset(img_keys & vid_keys)


def find_lone_videos(
    directory: Path,
    img_extensions: frozenset[str],
    vid_extensions: frozenset[str],
    key_fn: KeyFn,
) -> tuple[str, ...]:
    """
    Return the videos in *directory* whose key has no image there, sorted.

    In ``orig-img/`` such a video is no Live Photo companion but a standalone
    video in the wrong directory; an absent *directory* has none.
    """
    if not directory.is_dir():
        return ()
    live_keys = detect_live_photo_keys(
        directory,
        img_extensions,
        vid_extensions,
        key_fn,
    )
    return tuple(
        sorted(
            f
            for f in list_files(directory)
            if file_ext(f) in vid_extensions and key_fn(f) not in live_keys
        ),
    )


def compute_live_photo_videos(
    orig_dir: Path,
    edit_dir: Path,
    img_extensions: frozenset[str],
    vid_extensions: frozenset[str],
    key_fn: KeyFn,
) -> list[tuple[str, Path]]:
    """
    Return the Live Photo videos to place in the browsable img dir.

    Only a video whose key also has an image in *orig_dir* is a Live Photo
    companion (:func:`detect_live_photo_keys`): a lone video there is a
    standalone video in the wrong directory, which ``album check`` reports
    (:func:`find_lone_videos`), and is not placed. For each companion, picks
    the edited variant from *edit_dir* when available, otherwise the original.

    Returns ``(filename, source_dir)`` pairs sorted by filename.
    """
    live_keys = detect_live_photo_keys(orig_dir, img_extensions, vid_extensions, key_fn)
    if not live_keys:
        return []

    orig_vids = {
        key: name
        for key, name in dedup_media_dict(
            list_files(orig_dir),
            vid_extensions,
            key_fn,
        ).items()
        if key in live_keys
    }
    edit_vids = (
        dedup_media_dict(list_files(edit_dir), vid_extensions, key_fn)
        if edit_dir.is_dir()
        else {}
    )

    return sorted(
        [
            *((edit_vids[key], edit_dir) for key in orig_vids if key in edit_vids),
            *(
                (orig_name, orig_dir)
                for key, orig_name in orig_vids.items()
                if key not in edit_vids
            ),
        ],
        key=lambda pair: pair[0],
    )


def augment_browsable_img_with_live_photo_videos(
    orig_img_dir: Path,
    edit_img_dir: Path,
    browsable_img_dir: Path,
    *,
    img_extensions: frozenset[str],
    vid_extensions: frozenset[str],
    key_fn: KeyFn,
    link_mode: LinkMode,
    link_dir: Path | None = None,
) -> int:
    """
    Place Live Photo videos in the browsable img dir, returning how many.

    *link_dir* is where that directory ends up when it is built elsewhere (see
    :func:`~photree.album.derived.browsable.place_file`).
    """
    videos = compute_live_photo_videos(
        orig_img_dir,
        edit_img_dir,
        img_extensions,
        vid_extensions,
        key_fn,
    )
    if not videos or not browsable_img_dir.is_dir():
        return 0

    for filename, source_dir in videos:
        place_file(
            source_dir / filename,
            browsable_img_dir / filename,
            link_mode,
            link_dir=link_dir,
        )

    return len(videos)
