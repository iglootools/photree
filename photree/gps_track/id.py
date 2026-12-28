"""GPS track and recording IDs: generation, and their external form."""

from uuid import uuid7

from photree.album.id import format_external_id
from photree.foundation.ids import ExternalId

GPS_TRACK_ID_PREFIX = "gps-track"
GPS_RECORDING_ID_PREFIX = "gps-recording"


def generate_gps_id() -> str:
    """Return a new GPS track or recording ID: a UUIDv7 string."""
    return str(uuid7())


def format_gps_track_external_id(internal_id: str) -> ExternalId:
    """Return the ``gps-track_<base58>`` external form of a GPS track's UUID."""
    return format_external_id(GPS_TRACK_ID_PREFIX, internal_id)


def format_gps_recording_external_id(internal_id: str) -> ExternalId:
    """Return the ``gps-recording_<base58>`` external form of a recording's UUID."""
    return format_external_id(GPS_RECORDING_ID_PREFIX, internal_id)
