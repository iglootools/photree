import pytest

from photree.common.geo import Box, compute_share_inside

_SQUARE = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
_HOLE = [(4.0, 4.0), (6.0, 4.0), (6.0, 6.0), (4.0, 6.0), (4.0, 4.0)]
_TRIANGLE = [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0)]
_LAST = [(170.0, 0.0), (180.0, 0.0), (180.0, 10.0), (170.0, 10.0)]


@pytest.mark.parametrize(
    ("box", "polygons", "share"),
    [
        (Box(1, 1, 2, 2), [[_SQUARE]], 1),
        (Box(1, 11, 2, 12), [[_SQUARE]], 0),
        (Box(0, 5, 10, 15), [[_SQUARE]], 0.5),
        (Box(-10, -10, 20, 20), [[_SQUARE]], 1 / 9),
        (Box(4, 4, 6, 8), [[_SQUARE, _HOLE]], 0.5),
        (Box(0, 0, 10, 10), [[_TRIANGLE]], 0.5),
        (Box(0, 0, 10, 10), [[list(reversed(_TRIANGLE))]], 0.5),
        (Box(0, 5, 10, 10), [[_SQUARE], [_SQUARE]], 1),
        (Box(0, 175, 10, -175), [[_LAST]], 0.5),
        (Box(0, 0, 1, 1), [], 0),
    ],
    ids=[
        "inside",
        "outside",
        "half",
        "around",
        "hole",
        "triangle",
        "other-way-round",
        "overlapping",
        "180th-meridian",
        "none",
    ],
)
def test_share_of_a_box_inside_polygons(
    box: Box,
    polygons: list[list[list[tuple[float, float]]]],
    share: float,
) -> None:
    assert compute_share_inside(box, polygons) == pytest.approx(share)
