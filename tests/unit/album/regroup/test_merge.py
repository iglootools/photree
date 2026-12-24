"""Tests for the name a merged album takes."""

import pytest

from photree.album.naming import ParsedAlbumName, parse_album_name, reconstruct_name
from photree.album.regroup.merge import compute_merged_name
from photree.album.regroup.rules import NamedPeer


def _parsed(name: str) -> ParsedAlbumName:
    parsed = parse_album_name(name)
    assert parsed is not None
    return parsed


class TestComputeMergedName:
    @pytest.mark.parametrize(
        ("names", "peers", "merged"),
        [
            (["2024-07-14 - 01 - A", "2024-07-14 - 02 - B"], [], "2024-07-14 - A"),
            (
                ["2024-07-14 - 02 - A", "2024-07-14 - 01 - B"],
                ["2024-07-14 - 03 - C"],
                "2024-07-14 - 01 - A",
            ),
            (
                ["2024-07-14 - 01 - A", "2024-07-14 - 02 - B"],
                ["2024-07-15 - C"],
                "2024-07-14 - A",
            ),
            (
                ["2024-07-14 - 01 - A", "2024-07-15 - B"],
                ["2024-07-14 - 02 - C"],
                "2024-07-14--2024-07-15 - A",
            ),
            (
                ["2024-07-15 - Trip - A @ Paris", "2024-07-14 - B"],
                [],
                "2024-07-14--2024-07-15 - Trip - A @ Paris",
            ),
        ],
        ids=["part-dropped", "part-kept", "other-day", "several-days", "first-wins"],
    )
    def test_takes_the_first_name_and_the_covering_date(
        self,
        names: list[str],
        peers: list[str],
        merged: str,
    ) -> None:
        name = compute_merged_name(
            [_parsed(n) for n in names],
            [NamedPeer(p, _parsed(p)) for p in peers],
        )

        assert reconstruct_name(name) == merged
