"""Tests for the rules splitting and merging share."""

from pathlib import Path

import pytest

from photree.album.naming import parse_album_name
from photree.album.regroup.rules import (
    NamedPeer,
    find_date_collisions,
    sibling_album_dir,
)


class TestFindDateCollisions:
    @pytest.mark.parametrize(
        ("new", "peer", "collides"),
        [
            ("2024-07-14 - 01 - A", "2024-07-14 - 01 - B", True),
            ("2024-07-14 - 01 - A", "2024-07-14 - 02 - B", False),
            ("2024-07-14 - 01 - A", "2024-07-14 - B", True),
            ("2024-07-14 - 01 - A", "2024-07-15 - 01 - B", False),
            ("2024-07-14 - 01 - A", "2024-07-14 - B [private]", False),
            ("2024-07-14--2024-07-15 - A", "2024-07-14--2024-07-15 - B", False),
        ],
    )
    def test_only_albums_of_a_day_not_told_apart_collide(
        self,
        new: str,
        peer: str,
        *,
        collides: bool,
    ) -> None:
        name, other = parse_album_name(new), parse_album_name(peer)
        assert name is not None
        assert other is not None

        found = find_date_collisions([name], [NamedPeer(peer, other)])

        assert found == ((peer,) if collides else ())


class TestSiblingAlbumDir:
    def test_album_filed_by_year_moves_to_its_new_year(self) -> None:
        album = Path("/g/albums/2024/2024-12-31--2025-01-02 - Trip")

        target = sibling_album_dir(album, "2025-01-01 - Trip")

        assert target == Path("/g/albums/2025/2025-01-01 - Trip")

    def test_album_not_filed_by_year_stays_beside(self) -> None:
        target = sibling_album_dir(Path("/a/2024-07-14 - Trip"), "2025-01-01 - Trip")

        assert target == Path("/a/2025-01-01 - Trip")
