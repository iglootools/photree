"""
Human-readable rendering of GPS track issues and refreshes.

Formatters return unindented lines, the caller indents.
"""

from collections.abc import Iterable, Sequence
from pathlib import Path

from photree.album.output import format_naming_issue
from photree.common.fs import relative_path
from photree.common.output.formatting import (
    CHECK,
    CROSS,
    WARNING,
    indent,
    markup_escape,
)
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.output import format_metadata_problem
from photree.gps_track.check import (
    GpsTrackCheckResult,
    GpsTrackIssue,
    GpsTrackIssueKind,
)
from photree.gps_track.recordings import GpsTrackRefresh, RefreshStatus
from photree.gps_track.store.protocol import GPS_TRACK_YAML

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
        case GpsTrackIssueKind.MISPLACED_FILE:
            return f"{issue.text} is in a directory inside the track"
        case GpsTrackIssueKind.DATE_COLLISION:
            return f"same day as {others}, with no part number to tell them apart"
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
        'Name the directory "YYYY-MM-DD", "YYYY-MM-DD - Title" or '
        '"YYYY-MM-DD - 01 - Title".'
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
    GpsTrackIssueKind.MISPLACED_FILE: (
        "Move the file into the track's own directory, then run 'photree gps-tracks "
        "refresh'."
    ),
    GpsTrackIssueKind.DATE_COLLISION: (
        'Number the tracks of one day: "YYYY-MM-DD - 01 - Title", '
        '"YYYY-MM-DD - 02 - Title".'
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
    match refresh.status:
        case RefreshStatus.UPDATED:
            return f"{CHECK} {path}: ID given to {files}"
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


def format_gps_refresh_report(
    refreshes: Sequence[GpsTrackRefresh],
    cwd: Path,
) -> str:
    """Return a refresh's summary and the tracks not left unchanged, as Rich markup."""
    added = sum(len(r.files) for r in refreshes if r.status is RefreshStatus.UPDATED)
    return "\n".join(
        [
            f"{len(refreshes)} GPS track(s), {added} new recording(s)",
            *(
                indent(format_gps_track_refresh(r, cwd))
                for r in refreshes
                if r.status is not RefreshStatus.UNCHANGED
            ),
        ],
    )


def format_unfiled_file(file: Path, cwd: Path) -> str:
    """Return the line, as Rich markup, for a file that is in no GPS track."""
    return (
        f"{CROSS} {markup_escape(relative_path(file, cwd))}: not in a GPS track; "
        "move it into a directory of its own"
    )
