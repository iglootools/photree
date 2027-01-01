"""Boxes and polygons on a map, in decimal degrees."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import reduce

HALF_TURN = 180
FULL_TURN = 360

type Point = tuple[float, float]  # longitude, then latitude, as GeoJSON has them
type Ring = Sequence[Point]
type Polygon = Sequence[Ring]  # the outline, then the holes in it


@dataclass(frozen=True)
class Box:
    """
    A rectangle on the map.

    One that crosses the 180th meridian has its *west* above its *east*.
    """

    south: float
    west: float
    north: float
    east: float

    def rectangles(self) -> tuple[Box, ...]:
        """Return this box, or its two halves when it crosses the 180th meridian."""
        return (
            (self,)
            if self.west <= self.east
            else (
                Box(self.south, self.west, self.north, HALF_TURN),
                Box(self.south, -HALF_TURN, self.north, self.east),
            )
        )

    def widened(self, degrees: float) -> Box:
        """Return this box with *degrees* more on each side."""
        return Box(
            self.south - degrees,
            self.west - degrees,
            self.north + degrees,
            self.east + degrees,
        )


def unwrap_longitudes(longitudes: Sequence[float]) -> list[float]:
    """Return *longitudes* on one scale, also those on both sides of the 180th."""
    crosses = max(longitudes) - min(longitudes) > HALF_TURN
    return [lon % FULL_TURN for lon in longitudes] if crosses else list(longitudes)


def wrap_longitude(longitude: float) -> float:
    """Return *longitude*, as unwrapped, between -180 and 180."""
    return longitude - FULL_TURN if longitude > HALF_TURN else longitude


def _area(ring: Ring) -> float:
    pairs = zip(ring, [*ring[1:], *ring[:1]], strict=True)
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in pairs)) / 2


def _clip_side(ring: Ring, axis: int, limit: float, sign: int) -> list[Point]:
    """Return the part of *ring* on one side of a line, by Sutherland and Hodgman."""

    def inside(point: Point) -> bool:
        return sign * (point[axis] - limit) >= 0

    def crossing(a: Point, b: Point) -> Point:
        t = (limit - a[axis]) / (b[axis] - a[axis])
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))

    return [
        point
        for a, b in zip([*ring[-1:], *ring[:-1]], ring, strict=True)
        for point in (
            *([crossing(a, b)] if inside(a) != inside(b) else []),
            *([b] if inside(b) else []),
        )
    ]


def _clipped_area(ring: Ring, box: Box) -> float:
    sides = ((0, box.west, 1), (0, box.east, -1), (1, box.south, 1), (1, box.north, -1))
    return _area(reduce(lambda left, side: _clip_side(left, *side), sides, ring))


def compute_share_inside(box: Box, polygons: Sequence[Polygon]) -> float:
    """
    Return how much of *box* is in *polygons*, from 0 to 1.

    The box must have a width and a height. Degrees are taken as equal, since the
    share of a box is barely changed by how the map is drawn.
    """
    parts = box.rectangles()
    area = sum((b.east - b.west) * (b.north - b.south) for b in parts)
    inside = sum(
        _clipped_area(outline, part) - sum(_clipped_area(hole, part) for hole in holes)
        for part in parts
        for outline, *holes in polygons
    )
    return min(1.0, inside / area)
