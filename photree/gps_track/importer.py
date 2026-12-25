"""Copy a recording into a GPS track, creating the track when it is new."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from photree.album.naming import NamingIssue
from photree.common.filechanges import creating, make_dirs, rename_path
from photree.common.fs import temp_path
from photree.common.unicode import nfc
from photree.gps_track.id import generate_gps_id
from photree.gps_track.naming import check_gps_track_naming
from photree.gps_track.recordings import plan_gps_track_init, with_recordings
from photree.gps_track.store.metadata import (
    load_gps_track_metadata,
    save_gps_track_metadata,
)
from photree.gps_track.store.protocol import GpsRecording, GpsTrackMetadata


class InvalidGpsTrackNameError(ValueError):
    """The GPS track's directory name breaks the naming convention."""

    def __init__(self, gps_track_dir: Path, issues: tuple[NamingIssue, ...]) -> None:
        """Build the error from the track's directory and its naming issues."""
        self.gps_track_dir = gps_track_dir
        self.issues = issues
        super().__init__(f"Invalid GPS track name: {gps_track_dir.name}")


class RecordingExistsError(Exception):
    """The GPS track already has, or lists, a file of that name."""

    def __init__(self, path: Path) -> None:
        """Build the error from the path the recording would take."""
        self.path = path
        super().__init__(f"Recording already exists: {path}")


@dataclass(frozen=True)
class RecordingImportPlan:
    """The file to copy to *target*, the ID it gets, and the metadata to write."""

    file: Path
    target: Path
    recording_id: str
    metadata: GpsTrackMetadata


def plan_recording_import(
    file: Path,
    gps_track_dir: Path,
    source: str,
) -> RecordingImportPlan:
    """
    Decide how *file*, recorded by *source*, joins *gps_track_dir* under its name.

    Raises :class:`InvalidGpsTrackNameError`, :class:`RecordingExistsError`, or
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when the
    track's metadata is unusable.
    """
    issues = check_gps_track_naming(gps_track_dir.resolve().name)
    if issues:
        raise InvalidGpsTrackNameError(gps_track_dir, issues)
    metadata = load_gps_track_metadata(gps_track_dir) or plan_gps_track_init(
        gps_track_dir,
    )
    target = gps_track_dir / file.name
    listed = {nfc(r.file) for r in metadata.recordings.values()}
    # On disk too: a case-insensitive filesystem finds a name in another case.
    if nfc(file.name) in listed or os.path.lexists(target):
        raise RecordingExistsError(target)
    recording = GpsRecording(file=file.name, source=source)
    recording_id = generate_gps_id()
    return RecordingImportPlan(
        file,
        target,
        recording_id,
        with_recordings(metadata, [recording], new_id=lambda: recording_id),
    )


def carry_out_recording_import(plan: RecordingImportPlan) -> None:
    """Copy the file, then write the metadata that gives it its ID."""
    make_dirs(plan.target.parent)
    copy = temp_path(plan.target)
    with creating(copy):
        shutil.copy2(plan.file, copy)
    rename_path(copy, plan.target)
    save_gps_track_metadata(plan.target.parent, plan.metadata)
