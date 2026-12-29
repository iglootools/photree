"""Wording for the foundation's errors and settings."""

from collections.abc import Mapping

from photree.foundation.metadata_io import InvalidMetadataError, MetadataErrorKind
from photree.foundation.name_rules import (
    UNPORTABLE_CHARACTERS,
    InvalidReplacementError,
    ReplacementProblem,
)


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
