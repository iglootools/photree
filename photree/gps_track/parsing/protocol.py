"""What photree reads in a recording, whatever its format."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto
from pathlib import Path

from photree.foundation.activity import Activity


@dataclass(frozen=True)
class RecordingFacts:
    """
    What a recording says of the outing it is of.

    *start* and *end* are in the time of the place it started, with its UTC
    offset. *source* is the device or app that made the file. What the file
    does not say is empty, or ``None``.
    """

    start: datetime
    end: datetime
    activities: tuple[Activity, ...] = ()
    source: str | None = None
    distance_km: float | None = None
    climb_m: int | None = None


@dataclass(frozen=True)
class Position:
    """A place, in degrees."""

    lat: float
    lon: float


@dataclass(frozen=True)
class TrackPoint:
    """One point of a recording that says when it was reached."""

    time: datetime
    position: Position | None = None
    elevation_m: float | None = None


class RecordingErrorKind(StrEnum):
    """Why a file cannot be read as a recording."""

    UNKNOWN_FORMAT = auto()
    MALFORMED = auto()
    """It is not what its extension says, or it is damaged."""
    NO_TIME = auto()
    """No point says when it was reached: it is a route, not an outing."""
    OTHER_FILES = auto()
    """An archive that holds more than recordings."""


class RecordingError(ValueError):
    """The file at *path* is no recording photree can read."""

    def __init__(self, path: Path, kind: RecordingErrorKind) -> None:
        """Build the error from the file and what is wrong with it."""
        self.path = path
        self.kind = kind
        super().__init__(f"{kind}: {path}")
