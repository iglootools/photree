"""
Text for album naming issues, failed JPEG conversions and album errors.

Formatters return plain, unindented text: callers indent it, and escape it
when they print with Rich markup on.
"""

from pathlib import Path

from photree.album.browsable import CrossDeviceHardlinkError
from photree.album.fix.rm_upstream import (
    RmUpstreamRebuildNeededError,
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
from photree.album.store.curated import AlbumKind
from photree.album.store.media_source import MediaSourceName
from photree.common.fs import relative_path
from photree.common.kebab import kebab
from photree.foundation.metadata_io import InvalidMetadataError
from photree.foundation.name_rules import find_unportable_characters
from photree.foundation.output import format_metadata_problem

LONE_SERIES = "its series groups no other album"

LONE_SERIES_FIX = (
    "Fine if others follow. Otherwise, put the words of the series in the title or "
    "the location, or write a route as 'Canmore → Banff'."
)


def format_kind(kind: AlbumKind | None) -> str:
    """Return the *kind* of an album, or what it counts as when nobody said."""
    return kebab(kind) if kind is not None else f"{kebab(AlbumKind.EVENT)} (default)"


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
                f'series "{issue.text}" ends with a "[...]" group, which an '
                "event of that name would read as tags: move or remove the "
                "brackets"
            )
        case NamingIssueCode.SEPARATOR_IN_FIELD:
            return (
                f'{issue.field} "{issue.text}" contains " - ", the separator '
                "after the date: a collection name has no part or series"
            )
        case NamingIssueCode.NOT_NORMALIZED:
            return f'name is not normalized (expected "{issue.text}")'
        case NamingIssueCode.SPACED_DASH:
            return (
                f'"{issue.text}" has a long dash beside a space: write " - " to '
                'separate two fields, or "-" without spaces inside one'
            )
        case NamingIssueCode.UNPORTABLE_CHARACTER:
            found = " ".join(
                character if character.isprintable() else repr(character)
                for character in find_unportable_characters(issue.text)
            )
            return (
                f'{issue.field} "{issue.text}" contains {found}, which Windows '
                "drives and some cloud storage refuse: write it another way"
            )
        case NamingIssueCode.UNPORTABLE_ENDING:
            return (
                f'"{issue.text}" ends with a dot or a space, which Windows drops: '
                "remove it"
            )
        case NamingIssueCode.DEVICE_NAME:
            return (
                f'"{issue.text}" is the name of a device on Windows: write it '
                "another way"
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


def format_jpeg_failure(source: MediaSourceName, failure: JpegConversionFailure) -> str:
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
        case RmUpstreamRebuildNeededError(
            media_source=media_source,
            directories=directories,
        ):
            return (
                f"{', '.join(directories)} of media source {media_source!r} "
                "have to be rebuilt: a refresh failed or was interrupted; run "
                "'photree album refresh' before --rm-upstream"
            )
        case InvalidMetadataError(path=path):
            return f"Invalid metadata in {path}: {format_metadata_problem(exc)}"
        case _:
            return str(exc)
