"""Computation of storage and media statistics for albums and sets of them."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

from photree.album.naming import parse_album_name
from photree.album.stats.aggregate import (
    aggregate_media_sources,
    merge_aggregates,
    merge_format_stats,
    merge_role_breakdowns,
    merge_size_stats,
)
from photree.album.stats.models import (
    AggregateStats,
    AlbumsStats,
    AlbumStats,
    FormatStats,
    MediaSourceStats,
    RoleBreakdown,
    SizeStats,
    StorageRole,
    YearStats,
)
from photree.album.stats.scan import (
    DirStats,
    FileInfo,
    categorize_size_stats,
    count_live_photos,
    count_unique_pictures,
    count_unique_videos,
    list_file_infos,
    scan_directory_size,
    storage_owners,
    tag_format_role,
)
from photree.album.store.media_source import MediaSource
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.protocol import CACHE_DIR
from photree.foundation.layout import PHOTREE_DIR

__all__ = [
    "AggregateStats",
    "AlbumStats",
    "AlbumsStats",
    "FormatStats",
    "MediaSourceStats",
    "RoleBreakdown",
    "SizeStats",
    "StorageRole",
    "UnparseableAlbumNameError",
    "YearStats",
    "albums_stats_from_album_stats",
    "compute_album_stats",
    "compute_media_source_stats",
]

_ZERO = SizeStats(file_count=0, apparent_bytes=0, on_disk_bytes=0)


@dataclass(frozen=True)
class _RoleStats:
    """Stats of the directories of one storage role (archive/browsable/derived)."""

    role: StorageRole
    dirs: tuple[DirStats, ...]

    @property
    def total(self) -> SizeStats:
        return merge_size_stats(d.total for d in self.dirs)

    def breakdown(self, category: Callable[[DirStats], SizeStats]) -> RoleBreakdown:
        """Merge one media category across dirs, attributed to this role."""
        s = merge_size_stats(category(d) for d in self.dirs)
        return RoleBreakdown(
            total=s,
            archive=s if self.role == StorageRole.ARCHIVE else _ZERO,
            derived=s if self.role == StorageRole.DERIVED else _ZERO,
        )

    @property
    def by_format(self) -> tuple[tuple[FormatStats, ...], ...]:
        return tuple(tag_format_role(d.by_format, role=self.role) for d in self.dirs)


@dataclass(frozen=True)
class _RoleFiles:
    """The files of the directories of one storage role, one tuple per directory."""

    role: StorageRole
    dirs: tuple[tuple[FileInfo, ...], ...]

    def stats(self, owners: frozenset[Path]) -> _RoleStats:
        return _RoleStats(
            role=self.role,
            dirs=tuple(categorize_size_stats(infos, owners) for infos in self.dirs),
        )


@dataclass(frozen=True)
class _MediaSourceFiles:
    """The files of one media source, by role."""

    media_source: MediaSource
    has_archive: bool
    archive: _RoleFiles
    browsable: _RoleFiles
    derived: _RoleFiles

    @property
    def infos(self) -> tuple[FileInfo, ...]:
        """
        Return every file, the archive's first.

        A file hardlinked between roles counts on disk for the first of them.
        """
        return tuple(
            info
            for role in (self.archive, self.browsable, self.derived)
            for infos in role.dirs
            for info in infos
        )


def _list_media_source_files(album_dir: Path, ms: MediaSource) -> _MediaSourceFiles:
    def files(role: StorageRole, *subdirs: str) -> _RoleFiles:
        return _RoleFiles(role, tuple(list_file_infos(album_dir / d) for d in subdirs))

    has_archive = (album_dir / ms.archive_dir).is_dir()
    archive_dirs = (
        (ms.orig_img_dir, ms.edit_img_dir, ms.orig_vid_dir, ms.edit_vid_dir)
        if has_archive
        else ()
    )
    return _MediaSourceFiles(
        media_source=ms,
        has_archive=has_archive,
        archive=files(StorageRole.ARCHIVE, *archive_dirs),
        browsable=files(StorageRole.BROWSABLE, ms.img_dir, ms.vid_dir),
        derived=files(StorageRole.DERIVED, ms.jpg_dir),
    )


def compute_media_source_stats(
    album_dir: Path,
    media_sources: Sequence[MediaSource],
) -> tuple[MediaSourceStats, ...]:
    """
    Compute the stats of an album's media sources.

    A file hardlinked between several counts on disk for the first only.
    """
    listed = [_list_media_source_files(album_dir, ms) for ms in media_sources]
    owners = storage_owners([info for files in listed for info in files.infos])
    return tuple(_media_source_stats(album_dir, files, owners) for files in listed)


def _media_source_stats(
    album_dir: Path,
    files: _MediaSourceFiles,
    owners: frozenset[Path],
) -> MediaSourceStats:
    ms = files.media_source
    has_archive = files.has_archive
    archive = files.archive.stats(owners)
    browsable = files.browsable.stats(owners)
    derived = files.derived.stats(owners)
    roles = (archive, browsable, derived)

    def merged(category: Callable[[DirStats], SizeStats]) -> RoleBreakdown:
        return merge_role_breakdowns(r.breakdown(category) for r in roles)

    return MediaSourceStats(
        name=ms.name,
        media_source_type=ms.media_source_type,
        total=merge_size_stats(r.total for r in roles),
        archive=archive.total,
        original=browsable.total,
        derived=derived.total,
        unique_pictures=count_unique_pictures(album_dir, ms, has_archive=has_archive),
        unique_videos=count_unique_videos(album_dir, ms, has_archive=has_archive),
        unique_live_photos=count_live_photos(album_dir, ms, has_archive=has_archive),
        images=merged(lambda d: d.images),
        videos=merged(lambda d: d.videos),
        sidecars=merged(lambda d: d.sidecars),
        by_format=merge_format_stats(fmt for r in roles for fmt in r.by_format),
    )


class UnparseableAlbumNameError(ValueError):
    """Stats need the album year, parsed from a name that does not parse."""

    def __init__(self, album_dir: Path) -> None:
        """Build the error from the album's directory."""
        self.album_dir = album_dir
        super().__init__(f"Album name {album_dir.name!r} cannot be parsed")


def extract_year(album_name: str) -> str | None:
    """Return the year of *album_name*, or ``None`` when the name does not parse."""
    parsed = parse_album_name(album_name)
    return parsed.date[:4] if parsed is not None else None


def compute_album_stats(album_dir: Path) -> AlbumStats:
    """
    Compute an album's stats.

    Raises :class:`UnparseableAlbumNameError` when the album name cannot be
    parsed.
    """
    year = extract_year(album_dir.name)
    if year is None:
        raise UnparseableAlbumNameError(album_dir)

    ms_stats = compute_media_source_stats(
        album_dir,
        discover_media_sources(album_dir),
    )
    cache_size = scan_directory_size(album_dir / PHOTREE_DIR / CACHE_DIR)

    return AlbumStats(
        album_name=album_dir.name,
        album_year=year,
        by_media_source=ms_stats,
        aggregate=aggregate_media_sources(ms_stats),
        cache_storage=cache_size if cache_size.file_count > 0 else None,
    )


def albums_stats_from_album_stats(
    album_stats_list: list[AlbumStats],
) -> AlbumsStats:
    """Sum per-album stats into totals for the whole set and for each album year."""
    all_ms_names = sorted(
        {ms.name for a in album_stats_list for ms in a.by_media_source},
    )

    sorted_albums = sorted(album_stats_list, key=lambda a: a.album_year)
    by_year = tuple(
        YearStats(
            year=year,
            album_count=len(group := list(albums)),
            aggregate=merge_aggregates(a.aggregate for a in group),
            cache_storage=_merged_cache(group),
        )
        for year, albums in groupby(sorted_albums, key=lambda a: a.album_year)
    )

    return AlbumsStats(
        album_count=len(album_stats_list),
        aggregate=merge_aggregates(a.aggregate for a in album_stats_list),
        unique_media_source_names=tuple(all_ms_names),
        by_year=by_year,
        cache_storage=_merged_cache(album_stats_list),
    )


def _merged_cache(albums: list[AlbumStats]) -> SizeStats | None:
    """Sum the albums' cache storage; ``None`` when none of them has a cache."""
    caches = [a.cache_storage for a in albums if a.cache_storage]
    return merge_size_stats(caches) if caches else None
