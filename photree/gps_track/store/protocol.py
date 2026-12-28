"""The schema of a GPS track's ``.photree/gps-track.yaml``."""

from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field

from photree.foundation.ids import GpsRecordingId, GpsTrackId
from photree.foundation.model import PhotreeModel

GPS_TRACK_YAML = "gps-track.yaml"

SOURCE_NAME_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


def _canonical_uuid(value: str) -> str:
    return str(UUID(value))


_CANONICAL_UUID = AfterValidator(_canonical_uuid)
"""Puts an ID in the canonical form of a UUID, refusing what is not one."""


class GpsTrackMetadata(PhotreeModel):
    """Per-track metadata stored in ``.photree/gps-track.yaml``."""

    id: Annotated[GpsTrackId, _CANONICAL_UUID] = Field(
        description="UUID v7 identifying the GPS track.",
    )
    recordings: dict[Annotated[GpsRecordingId, _CANONICAL_UUID], str] = Field(
        default_factory=dict,
        description="Recording UUID -> its file, as <source>/<file name>.",
    )
