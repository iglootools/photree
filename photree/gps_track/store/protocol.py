"""The schema of a GPS track's ``.photree/gps-track.yaml``."""

from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field

from photree.foundation.model import PhotreeModel

GPS_TRACK_YAML = "gps-track.yaml"

SOURCE_NAME_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


def _canonical_uuid(value: str) -> str:
    return str(UUID(value))


type InternalId = Annotated[str, AfterValidator(_canonical_uuid)]
"""A UUID in its canonical form: another one is refused as the file loads."""


class GpsTrackMetadata(PhotreeModel):
    """Per-track metadata stored in ``.photree/gps-track.yaml``."""

    id: InternalId = Field(description="UUID v7 identifying the GPS track.")
    recordings: dict[InternalId, str] = Field(
        default_factory=dict,
        description="Recording UUID -> its file, as <source>/<file name>.",
    )
