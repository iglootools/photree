"""Check GPS tracks: their names, their metadata, and their IDs across a gallery."""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from pathlib import Path

from photree.album.naming import NamingIssue
from photree.foundation.ids import ExternalId
from photree.foundation.metadata_io import InvalidMetadataError
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.naming import check_gps_track_naming, parse_gps_track_name
from photree.gps_track.recordings import find_missing_files, find_unregistered_files
from photree.gps_track.store.discovery import (
    find_misplaced_files,
    list_recordings,
    list_sources,
)
from photree.gps_track.store.metadata import load_gps_track_metadata
from photree.gps_track.store.protocol import SOURCE_NAME_PATTERN, GpsTrackMetadata


class GpsTrackIssueKind(StrEnum):
    """The kinds of problem a GPS track check reports."""

    NAMING = auto()
    NO_METADATA = auto()
    INVALID_METADATA = auto()
    NO_RECORDING = auto()
    MISSING_FILE = auto()
    UNREGISTERED_FILE = auto()
    MISPLACED_FILE = auto()
    SOURCE_NAME = auto()
    DATE_COLLISION = auto()
    DUPLICATE_ID = auto()


@dataclass(frozen=True)
class GpsTrackIssue:
    """
    One problem of a GPS track. Fields beyond *kind* are set for some kinds.

    *text* is the file for the issues about one, the directory for SOURCE_NAME,
    the date for DATE_COLLISION and the external ID for DUPLICATE_ID. *others*
    are the other tracks concerned.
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


def _layout_issues(gps_track_dir: Path) -> tuple[GpsTrackIssue, ...]:
    """Find the files outside a source directory, and the badly named directories."""
    return (
        *(
            GpsTrackIssue(GpsTrackIssueKind.MISPLACED_FILE, name)
            for name in find_misplaced_files(gps_track_dir)
        ),
        *(
            GpsTrackIssue(GpsTrackIssueKind.SOURCE_NAME, source)
            for source in list_sources(gps_track_dir)
            if re.match(SOURCE_NAME_PATTERN, source) is None
        ),
    )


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
        *_layout_issues(gps_track_dir),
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
        (*found, *_file_issues(metadata, list_recordings(gps_track_dir))),
        _external_ids(metadata),
    )


def _group_by[K](pairs: Iterable[tuple[K, Path]]) -> Mapping[K, tuple[Path, ...]]:
    grouped: defaultdict[K, list[Path]] = defaultdict(list)
    for key, path in pairs:
        grouped[key].append(path)
    return {key: tuple(paths) for key, paths in grouped.items()}


def find_date_collisions(gps_track_dirs: Sequence[Path]) -> dict[Path, GpsTrackIssue]:
    """Find the tracks of one day that their part numbers do not tell apart."""
    parsed = {
        d: name
        for d in gps_track_dirs
        if (name := parse_gps_track_name(d.name)) is not None
    }
    by_date = _group_by((name.date, d) for d, name in parsed.items())
    return {
        d: GpsTrackIssue(
            GpsTrackIssueKind.DATE_COLLISION,
            date,
            tuple(other for other in dirs if other != d),
        )
        for date, dirs in by_date.items()
        for parts in [[parsed[d].part for d in dirs]]
        if len(dirs) > 1 and (None in parts or len(set(parts)) != len(parts))
        for d in dirs
    }


def check_gps_tracks(
    gps_track_dirs: Sequence[Path],
) -> tuple[GpsTrackCheckResult, ...]:
    """Check each GPS track, and that no two share a day's part number or an ID."""
    results = [check_gps_track(d) for d in gps_track_dirs]
    collisions = find_date_collisions(gps_track_dirs)
    holders = _group_by((i, r.gps_track_dir) for r in results for i in r.external_ids)
    return tuple(
        replace(
            result,
            issues=(
                *result.issues,
                *([collisions[track_dir]] if track_dir in collisions else []),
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
