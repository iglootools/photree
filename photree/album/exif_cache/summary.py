"""Sum up when and where an album's media were captured, from its EXIF cache."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median

from photree.album.exif_cache.protocol import ExifCacheEntry
from photree.album.exif_cache.store import load_exif_cache
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.common.exif import GpsPosition

_EARTH_RADIUS_KM = 6371.0
_HALF_TURN = 180
_FULL_TURN = 360


@dataclass(frozen=True)
class AlbumPosition:
    """
    Where an album's located files are.

    *center* is the median latitude and longitude, so that a few files located
    elsewhere do not move it. *spread_km* is the distance from it to the
    farthest file.
    """

    center: GpsPosition
    spread_km: float


@dataclass(frozen=True)
class CaptureSummary:
    """
    When and where the browsable photos and videos of an album were captured.

    *first* and *last* are naive wall-clock times, ``None`` when no file is
    dated, and *position* is ``None`` when no file is located.
    """

    file_count: int
    first: datetime | None
    last: datetime | None
    located_count: int
    position: AlbumPosition | None


def load_capture_summary(album_dir: Path) -> CaptureSummary | None:
    """
    Sum up *album_dir*'s EXIF cache, or return ``None`` when it is unusable.

    It is unusable when a media source has no cache file, or one in an older
    layout. Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError`
    for a corrupt cache file.
    """
    caches = [
        load_exif_cache(album_dir, ms.name) for ms in discover_media_sources(album_dir)
    ]
    current = [cache for cache in caches if cache is not None and cache.is_current]
    return (
        summarize_captures(
            [entry for cache in current for entry in cache.files.values()],
        )
        if len(current) == len(caches)
        else None
    )


def summarize_captures(entries: Iterable[ExifCacheEntry]) -> CaptureSummary:
    """Sum up the capture times and positions of *entries*."""
    files = tuple(entries)
    timestamps = [
        datetime.fromisoformat(e.timestamp).replace(tzinfo=None)
        for e in files
        if e.timestamp is not None
    ]
    positions = [
        GpsPosition(latitude=e.latitude, longitude=e.longitude)
        for e in files
        if e.latitude is not None and e.longitude is not None
    ]
    return CaptureSummary(
        file_count=len(files),
        first=min(timestamps, default=None),
        last=max(timestamps, default=None),
        located_count=len(positions),
        position=_compute_album_position(positions) if positions else None,
    )


def _compute_album_position(positions: list[GpsPosition]) -> AlbumPosition:
    center = GpsPosition(
        latitude=median(p.latitude for p in positions),
        longitude=_median_longitude([p.longitude for p in positions]),
    )
    return AlbumPosition(
        center=center,
        spread_km=max(_distance_km(center, p) for p in positions),
    )


def _median_longitude(longitudes: list[float]) -> float:
    """Return the median longitude, also for files on both sides of the 180th."""
    crosses = max(longitudes) - min(longitudes) > _HALF_TURN
    value = (
        median(lon % _FULL_TURN for lon in longitudes)
        if crosses
        else median(longitudes)
    )
    return value - _FULL_TURN if value > _HALF_TURN else value


def _distance_km(a: GpsPosition, b: GpsPosition) -> float:
    """Return the great-circle distance, by the haversine formula."""
    lat_a, lat_b = math.radians(a.latitude), math.radians(b.latitude)
    half_chord = (
        math.sin((lat_b - lat_a) / 2) ** 2
        + math.cos(lat_a)
        * math.cos(lat_b)
        * math.sin(math.radians(b.longitude - a.longitude) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, half_chord)))
