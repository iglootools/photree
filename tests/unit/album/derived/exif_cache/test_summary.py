from datetime import datetime

import pytest

from photree.album.derived.exif_cache.protocol import ExifCacheEntry
from photree.album.derived.exif_cache.summary import summarize_captures


def _entry(
    timestamp: str | None = None,
    position: tuple[float, float] | None = None,
) -> ExifCacheEntry:
    latitude, longitude = position if position is not None else (None, None)
    return ExifCacheEntry(
        mtime=0.0,
        file_name="main-jpg/a.jpg",
        timestamp=timestamp,
        latitude=latitude,
        longitude=longitude,
    )


class TestSummarizeCaptures:
    def test_no_file_has_neither_dates_nor_position(self) -> None:
        summary = summarize_captures([])

        assert summary.file_count == 0
        assert summary.first is None
        assert summary.last is None
        assert summary.position is None

    def test_dates_are_the_first_and_last_as_wall_clock(self) -> None:
        summary = summarize_captures(
            [
                _entry("2024-07-14T18:00:00"),
                _entry("2024-07-14T09:00:00-06:00"),
                _entry(None),
            ],
        )

        assert summary.file_count == 3
        assert summary.first == datetime(2024, 7, 14, 9)
        assert summary.last == datetime(2024, 7, 14, 18)

    def test_position_is_the_median_and_the_farthest_distance(self) -> None:
        summary = summarize_captures(
            [_entry(position=(51.0, -115.0))] * 3
            + [_entry(position=(52.0, -115.0)), _entry()],
        )

        assert summary.located_count == 4
        assert summary.position is not None
        assert summary.position.center.latitude == pytest.approx(51.0)
        assert summary.position.center.longitude == pytest.approx(-115.0)
        assert summary.position.spread_km == pytest.approx(111.2, abs=0.1)

    def test_position_stays_close_when_files_cross_the_180th_meridian(self) -> None:
        summary = summarize_captures(
            [_entry(position=(-17.0, 179.9)), _entry(position=(-17.0, -179.9))],
        )

        assert summary.position is not None
        assert abs(summary.position.center.longitude) == pytest.approx(180.0)
        assert summary.position.spread_km < 11
