"""Check GPS tracks: their names, their metadata, and their IDs across a gallery."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from pathlib import Path

from photree.foundation.ids import ExternalId
from photree.foundation.metadata_io import InvalidMetadataError
from photree.foundation.naming import NamingIssue
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.naming import (
    check_gps_track_naming,
    compute_gps_track_name,
    is_named,
)
from photree.gps_track.recordings import find_missing_files, find_unregistered_files
from photree.gps_track.store.discovery import (
    find_misplaced_files,
    is_gps_track_name,
    list_recordings,
)
from photree.gps_track.store.metadata import load_gps_track_metadata
from photree.gps_track.store.protocol import GpsTrackMetadata


class GpsTrackIssueKind(StrEnum):
    """The kinds of problem a GPS track check reports."""

    NAMING = auto()
    NO_METADATA = auto()
    INVALID_METADATA = auto()
    NO_RECORDING = auto()
    MISSING_FILE = auto()
    UNREGISTERED_FILE = auto()
    UNREADABLE_FILE = auto()
    MISPLACED_FILE = auto()
    OTHER_NAME = auto()
    """Its name does not say what its recordings do."""
    DUPLICATE_ID = auto()


@dataclass(frozen=True)
class GpsTrackIssue:
    """
    One problem of a GPS track. Fields beyond *kind* are set for some kinds.

    *text* is the file for the issues about one, the right name for OTHER_NAME and
    the external ID for DUPLICATE_ID. *others* are the other tracks concerned.
    """

    kind: GpsTrackIssueKind
    text: str = ""
    others: tuple[Path, ...] = ()
    naming_issue: NamingIssue | None = None
    metadata_error: InvalidMetadataError | None = None


@dataclass(frozen=True)
class GpsTrackCheckResult:
    """The problems found in the GPS track at *gps_track_dir*, and its external IDs."""

    gps_track_dir: Path
    issues: tuple[GpsTrackIssue, ...]
    external_ids: tuple[ExternalId, ...] = ()

    @property
    def success(self) -> bool:
        """Return whether the check found no problem."""
        return not self.issues


def _file_issues(
    metadata: GpsTrackMetadata,
    files: Sequence[str],
) -> tuple[GpsTrackIssue, ...]:
    return (
        *((GpsTrackIssue(GpsTrackIssueKind.NO_RECORDING),) if not files else ()),
        *(
            GpsTrackIssue(GpsTrackIssueKind.MISSING_FILE, name)
            for name in find_missing_files(metadata, files)
        ),
        *(
            GpsTrackIssue(GpsTrackIssueKind.UNREGISTERED_FILE, name)
            for name in find_unregistered_files(metadata, files)
        ),
        *(
            GpsTrackIssue(GpsTrackIssueKind.UNREADABLE_FILE, recording.file)
            for recording in metadata.recordings.values()
            if recording.start is None
        ),
    )


def _name_issues(name: str, metadata: GpsTrackMetadata) -> tuple[GpsTrackIssue, ...]:
    expected = compute_gps_track_name(metadata)
    return (
        (GpsTrackIssue(GpsTrackIssueKind.OTHER_NAME, expected),)
        if expected is not None
        and is_gps_track_name(name)
        and not is_named(name, expected)
        else ()
    )


def _external_ids(metadata: GpsTrackMetadata) -> tuple[ExternalId, ...]:
    return (
        format_gps_track_external_id(metadata.id),
        *map(format_gps_recording_external_id, metadata.recordings),
    )


def check_gps_track(gps_track_dir: Path) -> GpsTrackCheckResult:
    """Check one GPS track: its name, its metadata and its files."""
    found = (
        *(
            GpsTrackIssue(GpsTrackIssueKind.NAMING, naming_issue=issue)
            for issue in check_gps_track_naming(gps_track_dir.resolve().name)
        ),
        *(
            GpsTrackIssue(GpsTrackIssueKind.MISPLACED_FILE, name)
            for name in find_misplaced_files(gps_track_dir)
        ),
    )
    try:
        metadata = load_gps_track_metadata(gps_track_dir)
    except InvalidMetadataError as exc:
        invalid = GpsTrackIssue(GpsTrackIssueKind.INVALID_METADATA, metadata_error=exc)
        return GpsTrackCheckResult(gps_track_dir, (*found, invalid))
    if metadata is None:
        absent = GpsTrackIssue(GpsTrackIssueKind.NO_METADATA)
        return GpsTrackCheckResult(gps_track_dir, (*found, absent))
    return GpsTrackCheckResult(
        gps_track_dir,
        (
            *found,
            *_name_issues(gps_track_dir.resolve().name, metadata),
            *_file_issues(metadata, list_recordings(gps_track_dir)),
        ),
        _external_ids(metadata),
    )


def _group_by[K](pairs: Iterable[tuple[K, Path]]) -> Mapping[K, tuple[Path, ...]]:
    grouped: defaultdict[K, list[Path]] = defaultdict(list)
    for key, path in pairs:
        grouped[key].append(path)
    return {key: tuple(paths) for key, paths in grouped.items()}


def check_gps_tracks(
    gps_track_dirs: Sequence[Path],
) -> tuple[GpsTrackCheckResult, ...]:
    """Check each GPS track, and that no two share an ID."""
    results = [check_gps_track(d) for d in gps_track_dirs]
    holders = _group_by((i, r.gps_track_dir) for r in results for i in r.external_ids)
    return tuple(
        replace(
            result,
            issues=(
                *result.issues,
                *(
                    GpsTrackIssue(GpsTrackIssueKind.DUPLICATE_ID, external_id, others)
                    for external_id in result.external_ids
                    for others in [
                        tuple(d for d in holders[external_id] if d != track_dir),
                    ]
                    if others
                ),
            ),
        )
        for result in results
        for track_dir in [result.gps_track_dir]
    )
