"""
GPS track naming convention.

Target format::

    YYYYMMDDThhmmssZ[ - ACTIVITY][ - HhMM][ - DISTANCEkm][ - CLIMBm][ - PART]

It starts with the time the outing started, in UTC, in the compact form of ISO
8601: the other one has colons, which some filesystems refuse. What was done,
for how long, how far and how high follow, so that a person finds an outing in
the list. PART is a two-digit number telling apart two tracks that would have
one name. All of it comes from the recordings: a refresh writes it again when
they change, and nothing reads it back.
"""

import re
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from itertools import count

from photree.album.naming import (
    NamingIssue,
    NamingIssueCode,
    check_portable_dir_name,
)
from photree.foundation.name_rules import replace_unportable_characters
from photree.gps_track.store.protocol import GpsTrackMetadata

_START_RE = re.compile(r"^(\d{8}T\d{6}Z)(?: - .+)?$")


def is_gps_track_name(name: str) -> bool:
    """Return whether *name* starts with a time, as that of a GPS track does."""
    match = _START_RE.match(name)
    try:
        return match is not None and bool(datetime.fromisoformat(match[1]))
    except ValueError:
        return False


def check_gps_track_naming(name: str) -> tuple[NamingIssue, ...]:
    """Check a GPS track name against the naming convention."""
    return (
        *(
            ()
            if is_gps_track_name(name)
            else (NamingIssue(NamingIssueCode.UNPARSEABLE),)
        ),
        *check_portable_dir_name(name),
    )


def format_start(start: datetime) -> str:
    """Return *start* as the name of a GPS track gives it."""
    return f"{start.astimezone(UTC):%Y%m%dT%H%M%SZ}"


def _format_duration(duration: timedelta) -> str:
    # With the hours even when there are none: "25m" would read as metres.
    minutes = duration // timedelta(minutes=1)
    return f"{minutes // 60}h{minutes % 60:02}"


def compute_gps_track_name(metadata: GpsTrackMetadata) -> str | None:
    """Return the name the recordings give a track, ``None`` when none was read."""
    first = metadata.find_first()
    if first is None or first.start is None:
        return None
    # An activity the user wrote may hold what a name cannot.
    activity = replace_unportable_characters(
        "+".join(metadata.find_activities()).replace("/", "-"),
        "-",
    ).rstrip(". ")
    return " - ".join(
        [
            format_start(first.start),
            *([activity] if activity != "" else []),
            *(
                [_format_duration(first.end - first.start)]
                if first.end is not None
                else []
            ),
            *([f"{first.distance_km}km"] if first.distance_km is not None else []),
            *([f"{first.climb_m}m"] if first.climb_m is not None else []),
        ],
    )


def is_named(name: str, expected: str) -> bool:
    """Return whether *name* is *expected*, with a part number or without."""
    return re.fullmatch(rf"{re.escape(expected)}(?: - \d{{2}})?", name) is not None


def choose_free_name(name: str, taken: Collection[str]) -> str:
    """Return *name*, with the first free part number when it is among *taken*."""
    return (
        name
        if name not in taken
        else next(
            numbered
            for part in count(2)
            for numbered in [f"{name} - {part:02}"]
            if numbered not in taken
        )
    )
