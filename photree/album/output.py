"""
Text for album naming issues, failed JPEG conversions and album errors.

Formatters return plain, unindented text: callers indent it, and escape it
when they print with Rich markup on.
"""

from pathlib import Path

from photree.album.browsable import CrossDeviceHardlinkError
from photree.album.fix.rm_upstream import (
    RmUpstreamIncompleteSignalError,
    RmUpstreamRefusedError,
)
from photree.album.jpeg import JpegConversionFailure
from photree.album.naming import (
    MAX_NAME_BYTES,
    PART_DIGITS,
    VALID_TAGS,
    NamingIssue,
    NamingIssueCode,
)
from photree.album.store.partial_import import PartialImportError
from photree.common.fs import relative_path
from photree.foundation.metadata_io import InvalidMetadataError
from photree.foundation.output import format_metadata_problem


def format_naming_issue(issue: NamingIssue) -> str:
    """Return the sentence describing *issue* to the user."""
    match issue.code:
        case NamingIssueCode.NAME_TOO_LONG:
            return f"name is {issue.name_bytes} bytes (max {MAX_NAME_BYTES})"
        case NamingIssueCode.INVALID_DATE_FORMAT:
            return (
                "legacy date format; use YYYY, YYYY-MM, YYYY-MM-DD, "
                "or ranges with -- (e.g. YYYY-MM-DD--YYYY-MM-DD)"
            )
        case NamingIssueCode.INVALID_DATE:
            return (
                f'date "{issue.text}" is not a valid calendar date '
                "or its range ends before it starts"
            )
        case NamingIssueCode.UNPARSEABLE:
            return "name does not match expected format"
        case NamingIssueCode.INVALID_TAG_FORMAT:
            return f'tag "{issue.text}" is not a valid kebab-case slug'
        case NamingIssueCode.INVALID_TAG:
            allowed = ", ".join(sorted(VALID_TAGS))
            return f'tag "{issue.text}" is not allowed (allowed: {allowed})'
        case NamingIssueCode.PART_REQUIRES_DAY_DATE:
            return (
                "part number is only allowed for single-day dates "
                f'(YYYY-MM-DD), got date "{issue.text}"'
            )
        case NamingIssueCode.MALFORMED_PART:
            return _format_malformed_part(issue.text)
        case NamingIssueCode.NON_CANONICAL_SPACING:
            return f'name is not in canonical form (expected "{issue.text}")'
        case NamingIssueCode.MALFORMED_SEPARATOR:
            return (
                f'"{issue.text}" looks like a " - " separator missing a space '
                "(part number or series would be read as title text)"
            )
        case NamingIssueCode.MULTIPLE_TAG_GROUPS:
            return (
                f'"{issue.text}" reads as a second tag group: put every tag in '
                'one group at the end of the name, e.g. "[private]"'
            )
        case NamingIssueCode.SERIES_ENDS_WITH_TAG_GROUP:
            return (
                f'series "{issue.text}" ends with a "[...]" group, which its '
                "implicit collection would read as tags: move or remove the "
                "brackets"
            )
        case NamingIssueCode.SEPARATOR_IN_FIELD:
            return (
                f'{issue.field} "{issue.text}" contains " - ", the separator '
                "after the date: a collection name has no part or series"
            )
        case NamingIssueCode.EMPTY_TITLE:
            return "title is required but empty"
        case NamingIssueCode.RESERVED_AT_SIGN:
            return (
                f'{issue.field} "{issue.text}" contains "@", which is reserved for '
                'the location: write " @ " once, between the title and the '
                "location"
            )


def _format_malformed_part(digits: str) -> str:
    """Explain a part number of the wrong length, suggesting its padded form."""
    fix = f'; write "{digits.zfill(PART_DIGITS)}"' if len(digits) < PART_DIGITS else ""
    return f'part number "{digits}" must be exactly two digits (01, 02, ...){fix}'


def format_jpeg_failure(source: str, failure: JpegConversionFailure) -> str:
    """Return the ``source/file: reason`` line for a JPEG that failed to convert."""
    reason = str(failure.cause) if failure.cause is not None else "unknown error"
    return f"{source}/{failure.filename}: {reason}"


def format_os_error(exc: OSError, cwd: Path) -> str:
    """Return *exc*'s reason, naming the file it concerns relative to *cwd*."""
    match exc.strerror, exc.filename:
        case str() as reason, str() | Path() as filename:
            return f"{reason}: {relative_path(Path(filename), cwd)}"
        case str() as reason, _:
            return reason
        case _:
            return format_album_error(exc)


def format_partial_import(exc: PartialImportError, cwd: Path) -> str:
    """Word the refusal of an album whose import did not finish, with the way out."""
    album = relative_path(exc.album_dir, cwd)
    return (
        f"The last import of {album} into {', '.join(exc.archive_dirs)} did not "
        "finish: its archive holds media the rest of the album does not show yet.\n"
        f"Run 'photree album import --album-dir \"{album}\"' to import what is "
        "still staged, or 'photree album refresh --album-dir "
        f'"{album}"\' to keep what was imported, then try again.'
    )


def format_album_error(exc: BaseException) -> str:
    """
    Return the one-line message for an error an album operation raised.

    Names the option that gets past it, where there is one; any other error
    is shown as raised.
    """
    match exc:
        case CrossDeviceHardlinkError(src=src, dst=dst):
            return (
                f"Cannot create hardlink across filesystems: {src} → {dst}. "
                "Use --link-mode symlink instead."
            )
        case RmUpstreamRefusedError(
            media_source=media_source,
            kind=kind,
            key_count=key_count,
        ):
            return (
                f"rm-upstream would delete all {key_count} {kind} of media source "
                f"{media_source!r}; refusing without --force"
            )
        case RmUpstreamIncompleteSignalError(
            media_source=media_source,
            directories=directories,
        ):
            return (
                f"{', '.join(directories)} of media source {media_source!r} "
                "were left incomplete by a failed or interrupted refresh; run "
                "'photree album refresh' before --rm-upstream"
            )
        case PartialImportError(archive_dirs=archive_dirs):
            return (
                f"its import into {', '.join(archive_dirs)} did not finish; run "
                "'photree album import' again, or 'photree album refresh', first"
            )
        case InvalidMetadataError(path=path):
            return f"Invalid metadata in {path}: {format_metadata_problem(exc)}"
        case _:
            return str(exc)
