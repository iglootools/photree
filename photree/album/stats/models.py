"""The immutable records that album and albums statistics are made of."""

from dataclasses import dataclass
from enum import StrEnum, auto

from photree.album.store.media_source import MediaSourceName, MediaSourceType


class StorageRole(StrEnum):
    """Which tier of a media source a directory belongs to."""

    ARCHIVE = auto()  # ios-{name}/ or std-{name}/
    BROWSABLE = auto()  # {name}-img/, {name}-vid/
    DERIVED = auto()  # {name}-jpg/


@dataclass(frozen=True)
class SizeStats:
    """File count and size, with inode-dedup awareness."""

    file_count: int
    apparent_bytes: int  # naive sum of st_size (counts hardlinked files multiple times)
    on_disk_bytes: int  # deduped by (st_dev, st_ino)


@dataclass(frozen=True)
class RoleBreakdown:
    """Size stats with archive/derived breakdown."""

    total: SizeStats
    archive: SizeStats
    derived: SizeStats


@dataclass(frozen=True)
class FormatStats:
    """Count and sizes of one extension's files, archive and derived bytes included."""

    extension: str  # e.g. ".heic", ".mov"
    file_count: int
    apparent_bytes: int
    on_disk_bytes: int
    archive_bytes: int
    derived_bytes: int


@dataclass(frozen=True)
class MediaSourceStats:
    """Sizes and media counts of one media source of an album."""

    name: MediaSourceName
    media_source_type: MediaSourceType
    total: SizeStats
    archive: SizeStats  # archive subtree (ios-{name}/ or std-{name}/); zero when absent
    original: SizeStats  # {name}-img/ + {name}-vid/
    derived: SizeStats  # {name}-jpg/
    unique_pictures: int  # unique keys in orig-img (archive) or img (browsable)
    unique_videos: int  # unique keys in orig-vid (archive) or vid (browsable)
    unique_live_photos: int  # keys with both image and video in orig-img (iOS only)
    images: RoleBreakdown
    videos: RoleBreakdown
    sidecars: RoleBreakdown
    by_format: tuple[FormatStats, ...]


@dataclass(frozen=True)
class MediaSourceTypeStats:
    """Totals of every media source of one type (all iOS, or all std)."""

    media_source_type: MediaSourceType
    source_count: int
    total: SizeStats
    archive: SizeStats
    derived: SizeStats


@dataclass(frozen=True)
class AggregateStats:
    """
    Stats summed over albums.

    Extracted so the same aggregation logic and output formatting code can be
    reused at both levels and for per-year breakdowns.
    """

    total: SizeStats
    archive: SizeStats
    original: SizeStats
    derived: SizeStats
    unique_pictures: int
    unique_videos: int
    unique_live_photos: int
    images: RoleBreakdown
    videos: RoleBreakdown
    sidecars: RoleBreakdown
    by_format: tuple[FormatStats, ...]
    media_source_count: int
    by_media_source_type: tuple[MediaSourceTypeStats, ...]


@dataclass(frozen=True)
class AlbumStats:
    """Statistics of one album: per media source, summed, and its cache storage."""

    album_name: str
    album_year: str
    by_media_source: tuple[MediaSourceStats, ...]
    aggregate: AggregateStats
    cache_storage: SizeStats | None = None


@dataclass(frozen=True)
class YearStats:
    """Statistics summed over the albums of one year."""

    year: str
    album_count: int
    aggregate: AggregateStats
    cache_storage: SizeStats | None = None


@dataclass(frozen=True)
class AlbumsStats:
    """
    Aggregated statistics across a set of albums.

    Deliberately knows nothing about galleries or collections: `albums stats
    -d <dir>` produces this for a bare directory of albums with no gallery
    anywhere. The gallery-only additions live on
    :class:`photree.gallery.stats.GalleryStats`, which wraps this.
    """

    album_count: int
    aggregate: AggregateStats
    unique_media_source_names: tuple[MediaSourceName, ...]
    by_year: tuple[YearStats, ...]
    cache_storage: SizeStats | None = None
