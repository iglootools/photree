"""Tests for the albums a collection lists once some are replaced."""

import pytest

from photree.collection.album_replacement import (
    compute_replaced_albums,
    compute_replaced_lists,
)
from photree.foundation.ids import AlbumId

_A, _B, _C, _D, _M, _X, _Y, _Z = map(AlbumId, "abcdmxyz")


class TestComputeReplacedAlbums:
    @pytest.mark.parametrize(
        ("replacements", "albums"),
        [
            ({_B: (_B, _X, _Y)}, [_A, _B, _X, _Y, _C]),
            ({_B: (_A,), _C: (_A,)}, [_A]),
            ({_Z: (_A,)}, [_A, _B, _C]),
        ],
        ids=["split", "merge", "not-listed"],
    )
    def test_replaces_in_place_listing_none_twice(
        self,
        replacements: dict[AlbumId, tuple[AlbumId, ...]],
        albums: list[AlbumId],
    ) -> None:
        assert compute_replaced_albums([_A, _B, _C], replacements) == albums


class TestComputeReplacedLists:
    def test_albums_of_two_events_merged_stay_in_the_first(self) -> None:
        lists = [[_A, _B], [_C, _D]]

        assert compute_replaced_lists(lists, {_B: (_M,), _C: (_M,)}) == [
            [_A, _M],
            [_D],
        ]

    def test_a_split_album_keeps_its_parts_in_its_event(self) -> None:
        assert compute_replaced_lists([[_A], [_B]], {_B: (_B, _X)}) == [
            [_A],
            [_B, _X],
        ]
