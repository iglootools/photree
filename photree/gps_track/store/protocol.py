"""The schema of a GPS track's ``.photree/gps-track.yaml``."""

from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field

from photree.foundation.model import PhotreeModel

GPS_TRACK_YAML = "gps-track.yaml"


def _canonical_uuid(value: str) -> str:
    return str(UUID(value))


type InternalId = Annotated[str, AfterValidator(_canonical_uuid)]
"""A UUID in its canonical form: another one is refused as the file loads."""


class GpsRecording(PhotreeModel):
    """One file recording the outing, named after the device or app it is from."""

    file: str = Field(description="File name in the GPS track's directory.")
    original_name: str | None = Field(
        default=None,
        description="Name the file had before it was imported, when it differs.",
    )


class GpsTrackMetadata(PhotreeModel):
    """Per-track metadata stored in ``.photree/gps-track.yaml``."""

    id: InternalId = Field(description="UUID v7 identifying the GPS track.")
    recordings: dict[InternalId, GpsRecording] = Field(
        default_factory=dict,
        description="Recording UUID -> the file it identifies.",
    )
