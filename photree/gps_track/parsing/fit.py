"""Read FIT, the format Garmin and other sport watches record in."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import IO

import fitdecode

from photree.gps_track.parsing.activity_types import parse_activity
from photree.gps_track.parsing.measures import to_local
from photree.gps_track.parsing.protocol import Position, RecordingFacts

FIT_ERRORS = (fitdecode.FitError, ValueError, TypeError, KeyError)
"""What reading a file that is damaged, or no FIT file, raises."""

_DEGREES_PER_UNIT = 180 / 2**31
"""FIT writes a position as a fraction of a half circle."""

_KEPT = frozenset({"file_id", "session", "activity"})

type _Message = Mapping[str, object]


@dataclass(frozen=True)
class _Session:
    """One activity of the file: a multisport outing has several."""

    start: datetime
    end: datetime
    message: _Message

    def number(self, field: str) -> float | None:
        value = self.message.get(field)
        return float(value) if isinstance(value, int | float) else None

    @property
    def position(self) -> Position | None:
        lat = self.number("start_position_lat")
        lon = self.number("start_position_long")
        return (
            Position(lat * _DEGREES_PER_UNIT, lon * _DEGREES_PER_UNIT)
            if lat is not None and lon is not None
            else None
        )


def _read_messages(file: IO[bytes]) -> list[tuple[str, _Message]]:
    with fitdecode.FitReader(file) as reader:
        return [
            (frame.name, {field.name: field.value for field in frame.fields})
            for frame in reader
            if isinstance(frame, fitdecode.FitDataMessage) and frame.name in _KEPT
        ]


def _parse_session(message: _Message) -> _Session | None:
    start = message.get("start_time")
    seconds = message.get("total_elapsed_time")
    return (
        _Session(start, start + timedelta(seconds=float(seconds)), message)
        if isinstance(start, datetime) and isinstance(seconds, int | float)
        else None
    )


def _parse_offset(messages: Sequence[tuple[str, _Message]]) -> timezone | None:
    """Return the UTC offset the watch was set to, ``None`` when it does not say."""
    for name, message in messages:
        utc, local = message.get("timestamp"), message.get("local_timestamp")
        if name == "activity" and isinstance(utc, datetime):
            if not isinstance(local, datetime):
                return None
            quarters = round(
                (local.replace(tzinfo=None) - utc.replace(tzinfo=None))
                / timedelta(minutes=15),
            )
            offset = quarters * timedelta(minutes=15)
            return timezone(offset) if abs(offset) < timedelta(days=1) else None
    return None


def _parse_source(messages: Sequence[tuple[str, _Message]]) -> str | None:
    """Return the name of the watch, or of its maker when it is not known."""
    ids = next((message for name, message in messages if name == "file_id"), {})
    names = (ids.get(f) for f in ("garmin_product", "product_name", "manufacturer"))
    return next(
        (name.replace("_", " ") for name in names if isinstance(name, str)),
        None,
    )


def _total(sessions: Sequence[_Session], field: str) -> float | None:
    values = [v for s in sessions for v in [s.number(field)] if v is not None]
    return sum(values) if values else None


def read_fit(file: IO[bytes]) -> RecordingFacts | None:
    """
    Return what a FIT activity says, ``None`` when it holds none.

    Raises one of :data:`FIT_ERRORS` when it cannot be read.
    """
    messages = _read_messages(file)
    sessions = [
        session
        for name, message in messages
        if name == "session"
        for session in [_parse_session(message)]
        if session is not None
    ]
    if not sessions:
        return None
    first = min(sessions, key=lambda s: s.start)
    offset = _parse_offset(messages)
    start = (
        first.start.astimezone(offset)
        if offset is not None
        else to_local(first.start, first.position)
    )
    distance = _total(sessions, "total_distance")
    climb = _total(sessions, "total_ascent")
    activities = (
        parse_activity(sport)
        for s in sessions
        for sport in [s.message.get("sport")]
        if isinstance(sport, str)
    )
    return RecordingFacts(
        start=start,
        end=max(s.end for s in sessions).astimezone(start.tzinfo),
        activities=tuple(dict.fromkeys(a for a in activities if a is not None)),
        source=_parse_source(messages),
        distance_km=round(distance / 1000, 1) if distance is not None else None,
        climb_m=round(climb) if climb is not None else None,
    )
