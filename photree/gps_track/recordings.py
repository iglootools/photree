"""
Give IDs to the files of a GPS track, and keep what they say.

Every visible file of its directory is a recording. One photree cannot read has
an ID too, so that a link can lead to it.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.common.unicode import nfc
from photree.foundation.ids import GpsRecordingId, GpsTrackId
from photree.foundation.metadata_io import InvalidMetadataError
from photree.gps_track.id import generate_gps_recording_id, generate_gps_track_id
from photree.gps_track.parsing import read_recording
from photree.gps_track.parsing.protocol import RecordingError, RecordingFacts
from photree.gps_track.store.discovery import list_recordings
from photree.gps_track.store.metadata import (
    load_gps_track_metadata,
    save_gps_track_metadata,
)
from photree.gps_track.store.protocol import GpsRecording, GpsTrackMetadata


class RefreshStatus(StrEnum):
    """What a refresh does to a GPS track."""

    UPDATED = auto()
    UNCHANGED = auto()
    NOT_INITIALIZED = auto()
    """It has no metadata. Its IDs may have been lost, so only init gives new ones."""
    MISSING_FILES = auto()
    """
    A recording's file is gone. Nothing is added: a new file may be that one,
    renamed, and a new ID would break the links to it.
    """
    INVALID_METADATA = auto()


@dataclass(frozen=True)
class GpsTrackRefresh:
    """
    What a refresh does to the GPS track at *gps_track_dir*.

    *files* are those given an ID, or gone for MISSING_FILES. *read_files* are
    those that had one, and that photree could not read before.
    """

    gps_track_dir: Path
    status: RefreshStatus
    files: tuple[str, ...] = ()
    read_files: tuple[str, ...] = ()
    metadata: GpsTrackMetadata | None = None
    error: InvalidMetadataError | None = None


class GpsTrackAlreadyInitializedError(Exception):
    """The GPS track already has metadata; its IDs must not be replaced."""

    def __init__(self, gps_track_dir: Path, existing_id: GpsTrackId) -> None:
        """Build the error from the track's directory and the ID it already has."""
        self.gps_track_dir = gps_track_dir
        self.existing_id = existing_id
        super().__init__(f"GPS track already initialized: {gps_track_dir}")


def find_missing_files(
    metadata: GpsTrackMetadata,
    files: Sequence[str],
) -> tuple[str, ...]:
    """Return the files *metadata* lists that are not among *files*."""
    present = {nfc(name) for name in files}
    return tuple(
        r.file for r in metadata.recordings.values() if nfc(r.file) not in present
    )


def find_unregistered_files(
    metadata: GpsTrackMetadata,
    files: Sequence[str],
) -> tuple[str, ...]:
    """Return those of *files* that *metadata* gives no ID."""
    listed = {nfc(recording.file) for recording in metadata.recordings.values()}
    return tuple(name for name in files if nfc(name) not in listed)


def build_recording(file: str, facts: RecordingFacts) -> GpsRecording:
    """Return the entry of *file*, which says *facts*."""
    return GpsRecording(
        file=file,
        source=facts.source,
        activities=facts.activities,
        start=facts.start,
        end=facts.end,
        distance_km=facts.distance_km,
        climb_m=facts.climb_m,
    )


def _read(gps_track_dir: Path, file: str) -> GpsRecording:
    """Return the entry of *file*, with nothing but its name when it is unreadable."""
    try:
        return build_recording(file, read_recording(gps_track_dir / file))
    except RecordingError:
        return GpsRecording(file=file)


def with_recordings(
    metadata: GpsTrackMetadata,
    recordings: Sequence[GpsRecording],
    *,
    new_id: Callable[[], GpsRecordingId] = generate_gps_recording_id,
) -> GpsTrackMetadata:
    """Return *metadata* with *recordings* added, each with a new ID."""
    return metadata.model_copy(
        update={
            "recordings": {
                **metadata.recordings,
                **{new_id(): recording for recording in recordings},
            },
        },
    )


def plan_gps_track_init(
    gps_track_dir: Path,
    *,
    new_track_id: Callable[[], GpsTrackId] = generate_gps_track_id,
    new_recording_id: Callable[[], GpsRecordingId] = generate_gps_recording_id,
) -> GpsTrackMetadata:
    """
    Return the metadata initializing *gps_track_dir* writes, writing nothing.

    Raises :class:`GpsTrackAlreadyInitializedError` when it has some, and
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when it is
    unusable.
    """
    existing = load_gps_track_metadata(gps_track_dir)
    if existing is not None:
        raise GpsTrackAlreadyInitializedError(gps_track_dir, existing.id)
    return with_recordings(
        GpsTrackMetadata(id=new_track_id()),
        [_read(gps_track_dir, file) for file in list_recordings(gps_track_dir)],
        new_id=new_recording_id,
    )


def init_gps_track(gps_track_dir: Path) -> GpsTrackMetadata:
    """Write the metadata of *gps_track_dir*; raises as its plan does."""
    metadata = plan_gps_track_init(gps_track_dir)
    save_gps_track_metadata(gps_track_dir, metadata)
    return metadata


def plan_gps_track_refresh(
    gps_track_dir: Path,
    *,
    new_id: Callable[[], GpsRecordingId] = generate_gps_recording_id,
) -> GpsTrackRefresh:
    """Decide which files of *gps_track_dir* get an ID or are read, writing nothing."""
    try:
        metadata = load_gps_track_metadata(gps_track_dir)
    except InvalidMetadataError as exc:
        return GpsTrackRefresh(
            gps_track_dir,
            RefreshStatus.INVALID_METADATA,
            error=exc,
        )
    if metadata is None:
        return GpsTrackRefresh(gps_track_dir, RefreshStatus.NOT_INITIALIZED)
    files = list_recordings(gps_track_dir)
    missing = find_missing_files(metadata, files)
    if missing:
        return GpsTrackRefresh(gps_track_dir, RefreshStatus.MISSING_FILES, missing)
    added = find_unregistered_files(metadata, files)
    read_now = {
        recording_id: read
        for recording_id, recording in metadata.recordings.items()
        if recording.start is None
        for read in [_read(gps_track_dir, recording.file)]
        if read.start is not None
    }
    if not added and not read_now:
        return GpsTrackRefresh(
            gps_track_dir,
            RefreshStatus.UNCHANGED,
            metadata=metadata,
        )
    return GpsTrackRefresh(
        gps_track_dir,
        RefreshStatus.UPDATED,
        added,
        tuple(recording.file for recording in read_now.values()),
        with_recordings(
            metadata.model_copy(
                update={"recordings": {**metadata.recordings, **read_now}},
            ),
            [_read(gps_track_dir, file) for file in added],
            new_id=new_id,
        ),
    )


def refresh_gps_track(
    gps_track_dir: Path,
    *,
    dry_run: bool = False,
) -> GpsTrackRefresh:
    """Carry out :func:`plan_gps_track_refresh`, unless *dry_run*."""
    plan = plan_gps_track_refresh(gps_track_dir)
    if (
        plan.status is RefreshStatus.UPDATED
        and plan.metadata is not None
        and not dry_run
    ):
        save_gps_track_metadata(gps_track_dir, plan.metadata)
    return plan
