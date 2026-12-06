"""Wording for the foundation's errors: a metadata file that cannot be used."""

from photree.foundation.metadata_io import InvalidMetadataError, MetadataErrorKind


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
