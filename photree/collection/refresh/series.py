"""Group albums into contiguous series runs, one implicit collection each."""

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import groupby

from photree.collection.naming import parse_collection_name, reconstruct_collection_name
from photree.collection.refresh.scan import AlbumInfo
from photree.common.unicode import nfc
from photree.dates import date_range
from photree.foundation.ids import AlbumId


def _compute_date_string(dates: list[str]) -> str:
    """
    Compute a date string that covers all given album dates.

    Same date → that date. Different dates → min-max range.
    """
    ranges = [rng for d in dates for rng in [date_range(d)] if rng is not None]
    match dates, ranges:
        case [], _:
            return ""
        case [single], _:
            return single
        case [first, *_], []:
            return first
        case _:
            min_start = min(s for s, _ in ranges)
            max_end = max(e for _, e in ranges)
            return str(min_start) if min_start == max_end else f"{min_start}--{max_end}"


def _build_collection_name(series_title: str, album_dates: list[str]) -> str:
    date_str = _compute_date_string(album_dates)
    raw_name = f"{date_str} - {series_title}" if date_str else series_title
    return reconstruct_collection_name(parse_collection_name(raw_name))


@dataclass(frozen=True)
class _SeriesGroup:
    """A contiguous run of albums sharing the same series."""

    series_title: str
    albums: tuple[AlbumInfo, ...]


def _series_key(album: AlbumInfo) -> str | None:
    series = album.parsed.series
    return nfc(series) if series is not None else None


def _group_contiguous_series(albums: Iterable[AlbumInfo]) -> list[_SeriesGroup]:
    """
    Group albums into contiguous runs of the same series.

    Albums are sorted by name (chronological, since names start with dates).
    A series interrupted by albums without that series (or with a different
    series) produces separate groups. The same series title appearing in
    non-contiguous positions results in multiple groups. A series is the same
    whatever Unicode form its accents take; the group has the first album's.
    """
    by_name = sorted(albums, key=lambda a: a.path.name)
    return [
        _SeriesGroup(series_title=run[0].parsed.series, albums=run)
        for _, albums_of_run in groupby(by_name, key=_series_key)
        for run in [tuple(albums_of_run)]
        if run[0].parsed.series is not None
    ]


@dataclass(frozen=True)
class SeriesTarget:
    """What one series group's implicit collection should look like."""

    series_title: str
    collection_name: str
    album_ids: tuple[AlbumId, ...]
    album_names: tuple[str, ...] = ()


def series_targets(albums: tuple[AlbumInfo, ...]) -> list[SeriesTarget]:
    """One target per contiguous series run; private albums never join one."""
    return [
        SeriesTarget(
            series_title=group.series_title,
            collection_name=_build_collection_name(
                group.series_title,
                [a.parsed.date for a in public],
            ),
            album_ids=tuple(sorted(a.album_id for a in public)),
            album_names=tuple(a.path.name for a in public),
        )
        for group in _group_contiguous_series(albums)
        for public in [[a for a in group.albums if not a.parsed.private]]
        if public
    ]
