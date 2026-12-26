"""Tests for the albums a collection lists once some are replaced."""

import pytest

from photree.collection.album_replacement import (
    compute_replaced_albums,
    compute_replaced_lists,
)


class TestComputeReplacedAlbums:
    @pytest.mark.parametrize(
        ("replacements", "albums"),
        [
            ({"b": ("b", "x", "y")}, ["a", "b", "x", "y", "c"]),
            ({"b": ("a",), "c": ("a",)}, ["a"]),
            ({"z": ("a",)}, ["a", "b", "c"]),
        ],
        ids=["split", "merge", "not-listed"],
    )
    def test_replaces_in_place_listing_none_twice(
        self,
        replacements: dict[str, tuple[str, ...]],
        albums: list[str],
    ) -> None:
        assert compute_replaced_albums(["a", "b", "c"], replacements) == albums


class TestComputeReplacedLists:
    def test_albums_of_two_events_merged_stay_in_the_first(self) -> None:
        lists = [["a", "b"], ["c", "d"]]

        assert compute_replaced_lists(lists, {"b": ("m",), "c": ("m",)}) == [
            ["a", "m"],
            ["d"],
        ]

    def test_a_split_album_keeps_its_parts_in_its_event(self) -> None:
        assert compute_replaced_lists([["a"], ["b"]], {"b": ("b", "x")}) == [
            ["a"],
            ["b", "x"],
        ]
