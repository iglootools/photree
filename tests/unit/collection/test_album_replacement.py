"""Tests for the albums a collection lists once some are replaced."""

import pytest

from photree.collection.album_replacement import compute_replaced_albums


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
