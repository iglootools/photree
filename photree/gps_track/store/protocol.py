"""The schema of a GPS track's ``.photree/gps-track.yaml``."""

from operator import itemgetter
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, Field

from photree.foundation.activity import Activity
from photree.foundation.ids import GpsRecordingId, GpsTrackId
from photree.foundation.model import PhotreeModel

GPS_TRACK_YAML = "gps-track.yaml"


def _canonical_uuid(value: str) -> str:
    return str(UUID(value))


_CANONICAL_UUID = AfterValidator(_canonical_uuid)
"""Puts an ID in the canonical form of a UUID, refusing what is not one."""


class GpsRecording(PhotreeModel):
    """
    One file of a GPS track, and what photree read in it.

    Without a *start*, photree could not read it.
    """

    file: str = Field(description="Its name, in the directory of the track.")
    source: str | None = Field(
        default=None,
        description="The device or app that made it.",
    )
    activities: tuple[Activity, ...] = Field(
        default=(),
        description="What was done, such as hiking.",
    )
    start: AwareDatetime | None = Field(
        default=None,
        description="When it starts, in the time of the place.",
    )
    end: AwareDatetime | None = Field(default=None, description="When it ends.")
    distance_km: float | None = Field(default=None, description="Its length.")
    climb_m: int | None = Field(
        default=None,
        description="How many metres it goes up in all.",
    )


class GpsTrackMetadata(PhotreeModel):
    """Per-track metadata stored in ``.photree/gps-track.yaml``."""

    id: Annotated[GpsTrackId, _CANONICAL_UUID] = Field(
        description="UUID v7 identifying the GPS track.",
    )
    title: str | None = Field(
        default=None,
        description="A note of the user's: nothing keeps it up to date.",
    )
    activities: tuple[Activity, ...] | None = Field(
        default=None,
        description="What was done, written by the user when the recordings are wrong.",
    )
    recordings: dict[Annotated[GpsRecordingId, _CANONICAL_UUID], GpsRecording] = Field(
        default_factory=dict,
        description="Recording UUID -> its file, and what it says.",
    )

    def find_activities(self) -> tuple[Activity, ...]:
        """Return what was done: as the user wrote it, else as the recordings say."""
        return (
            self.activities
            if self.activities is not None
            else tuple(
                dict.fromkeys(
                    a for r in self.recordings.values() for a in r.activities
                ),
            )
        )

    def find_first(self) -> GpsRecording | None:
        """Return the recording that starts first, ``None`` when none could be read."""
        started = [
            (r.start, r) for r in self.recordings.values() if r.start is not None
        ]
        return min(started, key=itemgetter(0))[1] if started else None
