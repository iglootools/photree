"""Tests for how a split cuts an album: group sizes, times and parts."""

from collections.abc import Sequence
from datetime import date, datetime

import pytest

from photree.album.regroup.split import (
    MediaItem,
    TimedItem,
    compute_group_lengths,
    compute_parts,
    compute_placed_items,
)
from photree.album.store.media_source import (
    DEFAULT_MEDIA_SOURCE,
    MediaKey,
    MediaSourceName,
)


def _item(key: str, source: str = DEFAULT_MEDIA_SOURCE) -> MediaItem:
    return MediaItem(MediaSourceName(source), MediaKey(key), is_video=False)


def _timed(
    key: str,
    at: str,
    source: str = DEFAULT_MEDIA_SOURCE,
) -> TimedItem:
    timestamp = datetime.fromisoformat(at)
    return TimedItem(_item(key, source), timestamp, timestamp)


def _keys(parts: Sequence[Sequence[TimedItem]]) -> list[str]:
    return ["".join(t.item.key for t in part) for part in parts]


class TestComputeGroupLengths:
    @pytest.mark.parametrize(
        ("sizes", "limit", "lengths"),
        [
            ([1] * 81, 80, (41, 40)),
            ([1] * 80, 80, (80,)),
            ([1] * 7, 3, (3, 3, 1)),
            ([1] * 4, 1, (1, 1, 1, 1)),
            ([30, 30, 30, 30], 80, (2, 2)),
            ([10, 200, 10], 80, (1, 1, 1)),
            ([200], 80, (1,)),
            ([], 80, ()),
        ],
    )
    def test_uses_the_fewest_groups_evenly_filled(
        self,
        sizes: list[int],
        limit: int,
        lengths: tuple[int, ...],
    ) -> None:
        assert compute_group_lengths(sizes, limit) == lengths


class TestComputePlacedItems:
    def _placed(
        self,
        captured: list[str | None],
        days: tuple[date, date] | None = None,
    ) -> list[str]:
        items = [
            (_item(str(n)), datetime.fromisoformat(c) if c is not None else None)
            for n, c in enumerate(captured)
        ]
        return [t.placed.isoformat() for t in compute_placed_items(items, days)]

    def test_undated_item_takes_the_time_of_the_one_before(self) -> None:
        assert self._placed(["2024-07-14T10:00:00", None, "2024-07-14T12:00:00"]) == [
            "2024-07-14T10:00:00",
            "2024-07-14T10:00:00",
            "2024-07-14T12:00:00",
        ]

    def test_leading_undated_item_takes_the_first_time(self) -> None:
        assert self._placed([None, "2024-07-14T10:00:00"]) == [
            "2024-07-14T10:00:00",
            "2024-07-14T10:00:00",
        ]

    def test_time_outside_the_days_counts_as_the_nearest(self) -> None:
        days = (date(2024, 7, 14), date(2024, 7, 16))

        placed = self._placed(["2020-01-01T10:00:00", "2024-08-01T10:00:00"], days)

        assert [p[:10] for p in placed] == ["2024-07-14", "2024-07-16"]

    def test_no_dated_item_starts_with_the_album(self) -> None:
        days = (date(2024, 7, 14), date(2024, 7, 16))

        assert self._placed([None], days) == ["2024-07-14T00:00:00"]


class TestComputeParts:
    def test_cuts_by_capture_time_not_by_name(self) -> None:
        counted = [
            _timed("a", "2024-07-14T12:00:00"),
            _timed("b", "2024-07-14T10:00:00"),
            _timed("c", "2024-07-14T11:00:00"),
        ]

        parts = compute_parts(counted, [], max_media=2, by_day=False)

        assert _keys(parts) == ["bc", "a"]

    def test_others_follow_the_time_ranges(self) -> None:
        counted = [
            _timed("a", "2024-07-14T10:00:00"),
            _timed("b", "2024-07-14T12:00:00"),
        ]
        others = [
            _timed("early", "2024-07-14T08:00:00", "nelu"),
            _timed("before", "2024-07-14T11:59:00", "nelu"),
            _timed("same", "2024-07-14T12:00:00", "nelu"),
            _timed("late", "2024-07-14T20:00:00", "nelu"),
        ]

        parts = compute_parts(counted, others, max_media=1, by_day=False)

        assert _keys(parts) == ["aearlybefore", "bsamelate"]

    def test_by_day_keeps_each_day_whole(self) -> None:
        counted = [
            _timed("a", "2024-07-14T10:00:00"),
            _timed("b", "2024-07-15T09:00:00"),
            _timed("c", "2024-07-15T12:00:00"),
            _timed("d", "2024-07-15T13:00:00"),
        ]
        # Before the first counted photo of its day, but on that day.
        others = [_timed("x", "2024-07-15T07:00:00", "nelu")]

        parts = compute_parts(counted, others, max_media=2, by_day=True)

        assert _keys(parts) == ["a", "bcdx"]
