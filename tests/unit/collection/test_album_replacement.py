"""Tests for the albums a collection lists once some are replaced."""

import pytest

from photree.collection.album_replacement import compute_replaced_albums
from photree.foundation.ids import AlbumId

_A, _B, _C, _X, _Y, _Z = map(AlbumId, "abcxyz")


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
