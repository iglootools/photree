"""The schema of a GPS track's ``.photree/gps-track.yaml``."""

from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, Field

from photree.foundation.model import PhotreeModel

GPS_TRACK_YAML = "gps-track.yaml"


def _canonical_uuid(value: str) -> str:
    return str(UUID(value))


type InternalId = Annotated[str, AfterValidator(_canonical_uuid)]
"""A UUID in its canonical form: another one is refused as the file loads."""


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
    activities: tuple[str, ...] = Field(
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

    id: InternalId = Field(description="UUID v7 identifying the GPS track.")
    title: str | None = Field(
        default=None,
        description="A note of the user's: nothing keeps it up to date.",
    )
    activities: tuple[str, ...] | None = Field(
        default=None,
        description="What was done, written by the user when the recordings are wrong.",
    )
    recordings: dict[InternalId, GpsRecording] = Field(
        default_factory=dict,
        description="Recording UUID -> its file, and what it says.",
    )
