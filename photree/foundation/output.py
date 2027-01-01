"""Wording for the foundation's errors, settings and naming issues."""

from collections.abc import Mapping

from photree.foundation.metadata_io import InvalidMetadataError, MetadataErrorKind
from photree.foundation.name_rules import (
    UNPORTABLE_CHARACTERS,
    InvalidReplacementError,
    ReplacementProblem,
    find_unportable_characters,
)
from photree.foundation.naming import (
    MAX_NAME_BYTES,
    PART_DIGITS,
    VALID_TAGS,
    NamingIssue,
    NamingIssueCode,
)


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


def format_metadata_problem(exc: InvalidMetadataError) -> str:
    """
    Return what is wrong with the file *exc* is about, without its path.

    The library text the error carries (the YAML parser's, pydantic's, the
    OS's) is printed as it is.
    """
    match exc.kind:
        case MetadataErrorKind.UNREADABLE:
            return f"cannot be read ({exc.detail})"
        case MetadataErrorKind.NOT_UTF8:
            return f"not valid UTF-8 ({exc.detail})"
        case MetadataErrorKind.NOT_YAML:
            return f"not valid YAML ({exc.detail})"
        case MetadataErrorKind.NOT_MAPPING:
            return f"expected a YAML mapping, got {exc.found}"
        case MetadataErrorKind.INVALID_CONTENT:
            return f"{exc.detail}"
        case MetadataErrorKind.MISSING:
            return "file not found"
        case MetadataErrorKind.DISAPPEARED:
            return "file disappeared while reading"
        case MetadataErrorKind.UNREADABLE_FACE_DATA:
            return f"not a readable face data file ({exc.detail})"
        case MetadataErrorKind.LEGACY_FACE_DATA:
            return "written by an older photree in a format it no longer reads"


def format_replacements(replacements: Mapping[str, str]) -> str:
    """Return a gallery's naming replacements on one line, ``none`` without any."""
    return ", ".join(f"{s}={t}" for s, t in replacements.items()) or "none"


def format_invalid_replacement(exc: InvalidReplacementError) -> str:
    """Return why a naming replacement cannot be used."""
    match exc.problem:
        case ReplacementProblem.EMPTY:
            reason = "both sides need text"
        case ReplacementProblem.RESERVED_TEXT:
            reason = 'neither side may hold " - ", "@", "/", "[" or "]"'
        case ReplacementProblem.NOT_NORMALIZED:
            reason = (
                "both sides must be written as names are: single spaces, plain "
                "quotes and dashes, → for an arrow"
            )
        case ReplacementProblem.UNPORTABLE:
            reason = f"names cannot hold any of {' '.join(UNPORTABLE_CHARACTERS)}"
        case ReplacementProblem.UNSTABLE:
            reason = f'another replacement would change "{exc.target}" again'
        case ReplacementProblem.SEVERAL_PLACES:
            reason = "a location replacement stands for one place, without a comma"
    return f'Invalid replacement "{exc.source}={exc.target}": {reason}.'
