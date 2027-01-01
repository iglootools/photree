"""Check that an album's media IDs match the media files on disk."""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.store.file_matching import scan_media_keys
from photree.album.store.media_metadata import (
    MediaSourceMediaMetadata,
    load_media_metadata,
)
from photree.album.store.media_source import MediaKey, MediaSource, MediaSourceName
from photree.foundation.external_id import is_valid_id
from photree.foundation.ids import MediaId


class MediaType(StrEnum):
    """Whether a media file is an image or a video."""

    IMAGE = auto()
    VIDEO = auto()


@dataclass(frozen=True)
class UnmatchedKey:
    """A media key present on disk but not in media-ids, or vice versa."""

    media_source: MediaSourceName
    media_type: MediaType
    key: MediaKey


@dataclass(frozen=True)
class DuplicateId:
    """A media UUID that appears more than once within the album."""

    uuid: MediaId
    count: int


@dataclass(frozen=True)
class MediaMetadataCheck:
    """The outcome of comparing ``.photree/media-ids`` with the files on disk."""

    has_media_metadata: bool
    image_count: int = 0
    video_count: int = 0
    new_keys: tuple[UnmatchedKey, ...] = ()
    """Keys on disk but not in media-ids."""
    stale_keys: tuple[UnmatchedKey, ...] = ()
    """Keys in media-ids but not on disk."""
    duplicate_ids: tuple[DuplicateId, ...] = ()
    """UUIDs that appear more than once within the album."""
    invalid_ids: tuple[MediaId, ...] = ()
    """
    IDs that are not valid UUIDs.

    Apart from :attr:`in_sync`: a refresh keeps the ID of a file that is there,
    so it does not fix them.
    """

    @property
    def in_sync(self) -> bool:
        """Return whether media IDs exist, match the files and are all unique."""
        return (
            self.has_media_metadata
            and not self.new_keys
            and not self.stale_keys
            and not self.duplicate_ids
        )


def _diff_keys(
    existing_keys: set[MediaKey],
    disk_keys: set[MediaKey],
    ms_name: MediaSourceName,
    media_type: MediaType,
) -> tuple[tuple[UnmatchedKey, ...], tuple[UnmatchedKey, ...]]:
    """Return ``(new_entries, stale_entries)`` as sorted tuples."""
    new = tuple(
        UnmatchedKey(ms_name, media_type, k) for k in sorted(disk_keys - existing_keys)
    )
    stale = tuple(
        UnmatchedKey(ms_name, media_type, k) for k in sorted(existing_keys - disk_keys)
    )
    return new, stale


@dataclass(frozen=True)
class _SourceCheckResult:
    new: tuple[UnmatchedKey, ...]
    stale: tuple[UnmatchedKey, ...]
    uuids: tuple[MediaId, ...]
    image_count: int
    video_count: int


def _check_media_source(
    album_dir: Path,
    ms: MediaSource,
    existing_ms: MediaSourceMediaMetadata,
) -> _SourceCheckResult:
    img_new, img_stale = _diff_keys(
        set(existing_ms.images.values()),
        scan_media_keys(album_dir / ms.orig_img_dir, ms.img_extensions, ms.key_fn),
        ms.name,
        MediaType.IMAGE,
    )
    vid_new, vid_stale = _diff_keys(
        set(existing_ms.videos.values()),
        scan_media_keys(album_dir / ms.orig_vid_dir, ms.vid_extensions, ms.key_fn),
        ms.name,
        MediaType.VIDEO,
    )

    return _SourceCheckResult(
        new=(*img_new, *vid_new),
        stale=(*img_stale, *vid_stale),
        uuids=(*existing_ms.images.keys(), *existing_ms.videos.keys()),
        image_count=len(existing_ms.images),
        video_count=len(existing_ms.videos),
    )


def _stale_source_result(
    ms_name: MediaSourceName,
    ms_meta: MediaSourceMediaMetadata,
) -> _SourceCheckResult:
    """Build a check result for a media source that no longer exists on disk."""
    return _SourceCheckResult(
        new=(),
        stale=(
            *(
                UnmatchedKey(ms_name, MediaType.IMAGE, k)
                for k in sorted(ms_meta.images.values())
            ),
            *(
                UnmatchedKey(ms_name, MediaType.VIDEO, k)
                for k in sorted(ms_meta.videos.values())
            ),
        ),
        uuids=(*ms_meta.images.keys(), *ms_meta.videos.keys()),
        image_count=len(ms_meta.images),
        video_count=len(ms_meta.videos),
    )


def _find_duplicate_ids(uuids: list[MediaId]) -> tuple[DuplicateId, ...]:
    counts = Counter(uuids)
    return tuple(
        DuplicateId(uuid=uuid, count=count)
        for uuid, count in sorted(counts.items())
        if count > 1
    )


def check_media_metadata(
    album_dir: Path,
    media_sources: list[MediaSource],
) -> MediaMetadataCheck:
    """Compare ``.photree/media-ids`` against actual files on disk."""
    metadata = load_media_metadata(album_dir)
    if metadata is None:
        return MediaMetadataCheck(has_media_metadata=False)

    discovered_names = {ms.name for ms in media_sources}

    source_results = [
        _check_media_source(
            album_dir,
            ms,
            metadata.media_sources.get(ms.name, MediaSourceMediaMetadata()),
        )
        for ms in media_sources
    ]

    # Detect stale media sources (in metadata but no longer on disk)
    stale_source_results = [
        _stale_source_result(ms_name, ms_meta)
        for ms_name, ms_meta in metadata.media_sources.items()
        if ms_name not in discovered_names
    ]

    all_results = [*source_results, *stale_source_results]

    uuids = [uuid for r in all_results for uuid in r.uuids]
    return MediaMetadataCheck(
        has_media_metadata=True,
        image_count=sum(r.image_count for r in all_results),
        video_count=sum(r.video_count for r in all_results),
        new_keys=tuple(entry for r in all_results for entry in r.new),
        stale_keys=tuple(entry for r in all_results for entry in r.stale),
        duplicate_ids=_find_duplicate_ids(uuids),
        invalid_ids=tuple(
            uuid for uuid in dict.fromkeys(uuids) if not is_valid_id(uuid)
        ),
    )
