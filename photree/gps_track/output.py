"""
Human-readable rendering of GPS track issues and refreshes.

Formatters return unindented lines, the caller indents.
"""

from collections.abc import Iterable
from pathlib import Path

from photree.album.output import format_naming_issue
from photree.album.store.curated import CuratedLayoutError
from photree.common.fs import relative_path
from photree.common.output.formatting import (
    CHECK,
    CROSS,
    WARNING,
    indent,
    markup_escape,
)
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import InvalidMetadataError
from photree.foundation.output import format_metadata_problem
from photree.gps_track.check import (
    GpsTrackCheckResult,
    GpsTrackIssue,
    GpsTrackIssueKind,
)
from photree.gps_track.id import (
    format_gps_recording_external_id,
    format_gps_track_external_id,
)
from photree.gps_track.parsing.protocol import RecordingError, RecordingErrorKind
from photree.gps_track.recordings import GpsTrackRefresh, RefreshStatus
from photree.gps_track.store.protocol import (
    GPS_TRACK_YAML,
    GpsRecording,
    GpsTrackMetadata,
)

_METADATA_FILE = f"{PHOTREE_DIR}/{GPS_TRACK_YAML}"


def format_gps_track_issue(issue: GpsTrackIssue, cwd: Path) -> str:
    """Return the one-line message for a GPS track issue."""
    others = ", ".join(str(relative_path(d, cwd)) for d in issue.others)
    match issue.kind:
        case GpsTrackIssueKind.NAMING:
            return (
                f"name: {format_naming_issue(issue.naming_issue)}"
                if issue.naming_issue is not None
                else "name breaks the naming convention"
            )
        case GpsTrackIssueKind.NO_METADATA:
            return f"missing {_METADATA_FILE}"
        case GpsTrackIssueKind.INVALID_METADATA:
            return (
                f"invalid {_METADATA_FILE}: "
                f"{format_metadata_problem(issue.metadata_error)}"
                if issue.metadata_error is not None
                else f"invalid {_METADATA_FILE}"
            )
        case GpsTrackIssueKind.NO_RECORDING:
            return "no recording in the directory"
        case GpsTrackIssueKind.MISSING_FILE:
            return f"{issue.text} is gone, but {_METADATA_FILE} lists it"
        case GpsTrackIssueKind.UNREGISTERED_FILE:
            return f"{issue.text} has no ID"
        case GpsTrackIssueKind.UNREADABLE_FILE:
            return f"{issue.text} is not a recording photree can read"
        case GpsTrackIssueKind.MISPLACED_FILE:
            return f"{issue.text} is in a directory inside the track"
        case GpsTrackIssueKind.OTHER_NAME:
            return f'its recordings give it the name "{issue.text}"'
        case GpsTrackIssueKind.DUPLICATE_ID:
            return f"{issue.text} is also the ID of {others}"


def format_gps_track_result(result: GpsTrackCheckResult, cwd: Path) -> str:
    """Return a track's check line and its indented issues, as Rich markup."""
    icon = CHECK if result.success else CROSS
    return "\n".join(
        [
            f"{icon} {markup_escape(relative_path(result.gps_track_dir, cwd))}",
            *(
                indent(markup_escape(format_gps_track_issue(issue, cwd)), 2)
                for issue in result.issues
            ),
        ],
    )


_SUGGESTIONS = {
    GpsTrackIssueKind.NAMING: (
        "Run 'photree gps-tracks refresh' to name the tracks after their recordings."
    ),
    GpsTrackIssueKind.NO_METADATA: (
        "Run 'photree gps-tracks init' to give an ID to the tracks that have none."
    ),
    GpsTrackIssueKind.MISSING_FILE: (
        "Restore the missing file. If you moved or renamed it, write its new path in "
        f"{_METADATA_FILE}, which keeps its ID."
    ),
    GpsTrackIssueKind.UNREGISTERED_FILE: (
        "Run 'photree gps-tracks refresh' to give an ID to the new files."
    ),
    GpsTrackIssueKind.UNREADABLE_FILE: (
        "Export the recording again as FIT, GPX, TCX, KML or KMZ, with the times of "
        "its points, then run 'photree gps-tracks refresh'."
    ),
    GpsTrackIssueKind.MISPLACED_FILE: (
        "Move the file into the track's own directory, then run 'photree gps-tracks "
        "refresh'."
    ),
    GpsTrackIssueKind.OTHER_NAME: (
        "Run 'photree gps-tracks refresh' to name the tracks after their recordings."
    ),
    GpsTrackIssueKind.DUPLICATE_ID: (
        f"Delete {_METADATA_FILE} from the copy, then run 'photree gps-tracks init'."
    ),
}


def format_gps_track_suggestions(issues: Iterable[GpsTrackIssue]) -> list[str]:
    """Return how to fix *issues*, one line each, without repeats."""
    kinds = {issue.kind for issue in issues}
    return [text for kind, text in _SUGGESTIONS.items() if kind in kinds]


def format_gps_track_refresh(refresh: GpsTrackRefresh, cwd: Path) -> str:
    """Return the line, as Rich markup, saying what a refresh did to one track."""
    path = markup_escape(relative_path(refresh.gps_track_dir, cwd))
    files = markup_escape(", ".join(refresh.files))
    changes = [
        *([f"ID given to {files}"] if refresh.files else []),
        *(
            [f"read {markup_escape(', '.join(refresh.read_files))}"]
            if refresh.read_files
            else []
        ),
    ]
    match refresh.status:
        case RefreshStatus.UPDATED:
            return f"{CHECK} {path}: {', '.join(changes)}"
        case RefreshStatus.UNCHANGED:
            return f"{CHECK} {path}"
        case RefreshStatus.NOT_INITIALIZED:
            return f"{WARNING} {path}: no ID, run 'photree gps-tracks init'"
        case RefreshStatus.MISSING_FILES:
            return f"{WARNING} {path}: left as it is, {files} is gone"
        case RefreshStatus.INVALID_METADATA:
            problem = (
                format_metadata_problem(refresh.error)
                if refresh.error is not None
                else "unusable"
            )
            return f"{CROSS} {path}: {_METADATA_FILE} {markup_escape(problem)}"


def format_unfiled_file(file: Path, cwd: Path) -> str:
    """Return the line, as Rich markup, for a file that is in no GPS track."""
    return (
        f"{CROSS} {markup_escape(relative_path(file, cwd))}: not in a GPS track; "
        "import it with 'photree gps-tracks import', then delete it"
    )


def format_recording_facts(recording: GpsRecording) -> str:
    """Return what a recording says, on one line, empty when it was not read."""
    if recording.start is None or recording.end is None:
        return ""
    return ", ".join(
        [
            f"{recording.start:%Y-%m-%d %H:%M} to {recording.end:%Y-%m-%d %H:%M}",
            *([" and ".join(recording.activities)] if recording.activities else []),
            *(
                [f"{recording.distance_km} km"]
                if recording.distance_km is not None
                else []
            ),
            *([f"{recording.climb_m} m up"] if recording.climb_m is not None else []),
            *([recording.source] if recording.source is not None else []),
        ],
    )


def format_gps_track_contents(metadata: GpsTrackMetadata) -> list[str]:
    """Return the lines that describe a track: its ID, its recordings and its notes."""
    return [
        f"id: {format_gps_track_external_id(metadata.id)}",
        *([f"title: {metadata.title}"] if metadata.title is not None else []),
        *(
            [f"activities: {', '.join(metadata.activities)}"]
            if metadata.activities is not None
            else []
        ),
        *(
            line
            for recording_id, recording in metadata.recordings.items()
            for facts in [format_recording_facts(recording)]
            for line in (
                f"{recording.file}: {format_gps_recording_external_id(recording_id)}",
                *([indent(facts)] if facts else []),
            )
        ),
    ]


def format_recording_error(error: RecordingError, cwd: Path) -> str:
    """Return the one-line message for a file that is no recording, with its fix."""
    path = relative_path(error.path, cwd)
    match error.kind:
        case RecordingErrorKind.UNKNOWN_FORMAT:
            return f"{path}: not a FIT, GPX, TCX, KML or KMZ file"
        case RecordingErrorKind.MALFORMED:
            return f"{path}: damaged, or not what its extension says; export it again"
        case RecordingErrorKind.NO_TIME:
            return (
                f"{path}: does not say when it was recorded, as a planned route; "
                "export the activity itself"
            )
        case RecordingErrorKind.OTHER_FILES:
            return (
                f"{path}: holds files that are not recordings; extract it, and "
                "import the recordings"
            )


def format_link_obstacle(
    error: InvalidMetadataError | CuratedLayoutError,
    cwd: Path,
) -> str:
    """Return why an album cannot get a link to a GPS track, with the fix."""
    path = relative_path(error.path, cwd)
    return (
        f"{path}: {format_metadata_problem(error)}; fix it, then refresh the gallery"
        if isinstance(error, InvalidMetadataError)
        else f"{path}: no link can be added to its 'recorded' list without rewriting "
        "it; write one entry per line, then refresh the gallery"
    )
