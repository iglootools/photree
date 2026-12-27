"""Work out what a recording covers from its points."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, timezone
from functools import reduce
from itertools import pairwise
from math import asin, cos, radians, sin, sqrt
from zoneinfo import ZoneInfo

from tzfpy import get_tz

from photree.gps_track.parsing.protocol import Position, TrackPoint

_EARTH_RADIUS_KM = 6371.0

_MIN_CLIMB_M = 5.0
"""How far the elevation has to move to count: a receiver's wanders all the time."""


def to_local(time: datetime, position: Position | None) -> datetime:
    """Return *time* with the UTC offset *position* had then, UTC without one."""
    zone = ZoneInfo(get_tz(position.lon, position.lat)) if position is not None else UTC
    offset = time.astimezone(zone).utcoffset() or timedelta(0)
    # The offset alone: it is what a file name and the metadata keep.
    return time.astimezone(timezone(offset))


def _distance_km(a: Position, b: Position) -> float:
    lat_a, lat_b = radians(a.lat), radians(b.lat)
    half = (
        sin((lat_b - lat_a) / 2) ** 2
        + cos(lat_a) * cos(lat_b) * sin(radians(b.lon - a.lon) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_KM * asin(sqrt(half))


def compute_distance_km(points: Sequence[TrackPoint]) -> float | None:
    """Return the length of the line through *points*, ``None`` without two."""
    positions = [p.position for p in points if p.position is not None]
    return (
        round(sum(_distance_km(a, b) for a, b in pairwise(positions)), 1)
        if len(positions) > 1
        else None
    )


def compute_climb_m(points: Sequence[TrackPoint]) -> int | None:
    """Return how many metres *points* go up in all, ``None`` without elevations."""
    elevations = [p.elevation_m for p in points if p.elevation_m is not None]
    if not elevations:
        return None

    def step(state: tuple[float, float], elevation: float) -> tuple[float, float]:
        climb, reference = state
        moved = elevation - reference
        return (
            (climb + max(moved, 0), elevation) if abs(moved) >= _MIN_CLIMB_M else state
        )

    climb, _ = reduce(step, elevations, (0.0, elevations[0]))
    return round(climb)
