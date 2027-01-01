"""GPS track and recording IDs: generation, and their external form."""

from uuid import uuid7

from photree.foundation.external_id import format_external_id
from photree.foundation.ids import ExternalId, GpsRecordingId, GpsTrackId

GPS_TRACK_ID_PREFIX = "gps-track"
GPS_RECORDING_ID_PREFIX = "gps-recording"


def generate_gps_track_id() -> GpsTrackId:
    """Return a new GPS track ID: a UUIDv7 string."""
    return GpsTrackId(str(uuid7()))


def generate_gps_recording_id() -> GpsRecordingId:
    """Return a new recording ID: a UUIDv7 string."""
    return GpsRecordingId(str(uuid7()))


def format_gps_track_external_id(internal_id: GpsTrackId) -> ExternalId:
    """Return the ``gps-track_<base58>`` external form of a GPS track's UUID."""
    return format_external_id(GPS_TRACK_ID_PREFIX, internal_id)


def format_gps_recording_external_id(internal_id: GpsRecordingId) -> ExternalId:
    """Return the ``gps-recording_<base58>`` external form of a recording's UUID."""
    return format_external_id(GPS_RECORDING_ID_PREFIX, internal_id)
