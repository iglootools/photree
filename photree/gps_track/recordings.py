"""
Give IDs to the files of a GPS track.

Every visible file of the directory is a recording, whatever its format:
photree reads none of them.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.common.fs import list_files
from photree.common.unicode import nfc
from photree.foundation.metadata_io import InvalidMetadataError
from photree.gps_track.id import generate_gps_id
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

    *files* are those given an ID, or gone for MISSING_FILES, and *sourced* the
    files already listed that are given a source.
    """

    gps_track_dir: Path
    status: RefreshStatus
    files: tuple[str, ...] = ()
    sourced: tuple[str, ...] = ()
    metadata: GpsTrackMetadata | None = None
    error: InvalidMetadataError | None = None


class GpsTrackAlreadyInitializedError(Exception):
    """The GPS track already has metadata; its IDs must not be replaced."""

    def __init__(self, gps_track_dir: Path, existing_id: str) -> None:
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
    listed = {nfc(r.file) for r in metadata.recordings.values()}
    return tuple(name for name in files if nfc(name) not in listed)


def with_recordings(
    metadata: GpsTrackMetadata,
    recordings: Sequence[GpsRecording],
    *,
    new_id: Callable[[], str] = generate_gps_id,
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
    new_id: Callable[[], str] = generate_gps_id,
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
        GpsTrackMetadata(id=new_id()),
        [GpsRecording(file=name) for name in list_files(gps_track_dir)],
        new_id=new_id,
    )


def init_gps_track(gps_track_dir: Path) -> GpsTrackMetadata:
    """Write the metadata of *gps_track_dir*; raises as its plan does."""
    metadata = plan_gps_track_init(gps_track_dir)
    save_gps_track_metadata(gps_track_dir, metadata)
    return metadata


def with_source(metadata: GpsTrackMetadata, source: str) -> GpsTrackMetadata:
    """Return *metadata* with *source* on each recording that has none."""
    return metadata.model_copy(
        update={
            "recordings": {
                recording_id: recording
                if recording.source is not None
                else recording.model_copy(update={"source": source})
                for recording_id, recording in metadata.recordings.items()
            },
        },
    )


def plan_gps_track_refresh(
    gps_track_dir: Path,
    *,
    source: str | None = None,
    new_id: Callable[[], str] = generate_gps_id,
) -> GpsTrackRefresh:
    """
    Decide which files of *gps_track_dir* get an ID, writing nothing.

    *source*, when given, is recorded for them, and for the files listed without
    one.
    """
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
    files = list_files(gps_track_dir)
    missing = find_missing_files(metadata, files)
    if missing:
        return GpsTrackRefresh(gps_track_dir, RefreshStatus.MISSING_FILES, missing)
    added = find_unregistered_files(metadata, files)
    sourced = tuple(
        r.file
        for r in metadata.recordings.values()
        if source is not None and r.source is None
    )
    if not added and not sourced:
        return GpsTrackRefresh(gps_track_dir, RefreshStatus.UNCHANGED)
    updated = with_recordings(
        metadata,
        [GpsRecording(file=name) for name in added],
        new_id=new_id,
    )
    return GpsTrackRefresh(
        gps_track_dir,
        RefreshStatus.UPDATED,
        added,
        sourced,
        with_source(updated, source) if source is not None else updated,
    )


def refresh_gps_track(
    gps_track_dir: Path,
    *,
    source: str | None = None,
    dry_run: bool = False,
) -> GpsTrackRefresh:
    """Carry out :func:`plan_gps_track_refresh`, unless *dry_run*."""
    plan = plan_gps_track_refresh(gps_track_dir, source=source)
    if plan.metadata is not None and not dry_run:
        save_gps_track_metadata(gps_track_dir, plan.metadata)
    return plan
